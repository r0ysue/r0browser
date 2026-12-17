"""AES-256-GCM for the local secret store on macOS and Linux.

Windows protects the manager's local secrets with DPAPI, which the operating
system ties to the Windows user profile. macOS and Linux have no equivalent, so
the manager encrypts the same secrets with AES-256-GCM under a key file that
only the current user can read.

On macOS the cipher is built from CommonCrypto, the cryptography library the
system ships with: the AES block cipher comes from the public ``CCCrypt`` API
and the GCM mode is assembled on top of it. Every other platform uses a small
pure Python AES implementation instead, so the packaged application runs on a
machine that has nothing installed besides the Python standard library.

The wire format matches the AES-GCM produced by other libraries - a 96 bit
nonce followed by the ciphertext and a 128 bit tag - so secrets written by
earlier builds stay readable.
"""

import ctypes
import hmac
import os

BLOCK_SIZE = 16
TAG_SIZE = 16
NONCE_SIZE = 12

_KCC_ENCRYPT = 0
_KCC_ALGORITHM_AES = 0
_KCC_OPTION_ECB_MODE = 0x0002

# The reduction polynomial of GCM, x^128 + x^7 + x^2 + x + 1, in the bit
# order the mode uses.
_GCM_R = 0xE1 << 120

_library = None


def _common_crypto():
    """Return the CommonCrypto entry points used for the block cipher."""
    global _library
    if _library is None:
        library = ctypes.CDLL('/usr/lib/libSystem.B.dylib')
        library.CCCrypt.restype = ctypes.c_int
        library.CCCrypt.argtypes = [
            ctypes.c_int,  # operation
            ctypes.c_int,  # algorithm
            ctypes.c_int,  # options
            ctypes.c_void_p,  # key
            ctypes.c_size_t,  # key length
            ctypes.c_void_p,  # iv
            ctypes.c_void_p,  # input
            ctypes.c_size_t,  # input length
            ctypes.c_void_p,  # output
            ctypes.c_size_t,  # output capacity
            ctypes.POINTER(ctypes.c_size_t),  # bytes written
            ctypes.c_void_p,  # second key
            ctypes.c_size_t,  # second key length
        ]
        _library = library
    return _library


# --------------------------------------------------------------------------- #
# pure Python AES
#
# The block cipher is only used for the few hundred bytes of a local secret,
# so a straightforward implementation is fast enough and keeps the application
# free of any third party package on the platforms that have no system cipher.
# --------------------------------------------------------------------------- #
def _gf_multiply(left: int, right: int) -> int:
    """Multiply two numbers in the field AES uses."""
    product = 0
    for _ in range(8):
        if right & 1:
            product ^= left
        high = left & 0x80
        left = (left << 1) & 0xFF
        if high:
            left ^= 0x1B
        right >>= 1
    return product


def _gf_power(value: int, exponent: int) -> int:
    """Raise a number to a power inside the field AES uses."""
    result = 1
    for _ in range(exponent):
        result = _gf_multiply(result, value)
    return result


def _build_sbox():
    """Build the substitution table of AES from its definition.

    The table is derived instead of being written out, so there is no chance of
    a typo in a hundred and sixty lines of hexadecimal.
    """
    table = []
    for value in range(256):
        inverse = 0 if value == 0 else _gf_power(value, 254)
        result = inverse
        for shift in (1, 2, 3, 4):
            result ^= ((inverse << shift) | (inverse >> (8 - shift))) & 0xFF
        table.append(result ^ 0x63)
    return table


_SBOX = _build_sbox()


def _shift_rows(state):
    """Rotate the rows of the state to the left."""
    result = list(state)
    for row in range(1, 4):
        for column in range(4):
            result[4 * column + row] = state[4 * ((column + row) % 4) + row]
    return result


def _mix_columns(state):
    """Mix the columns of the state."""
    result = list(state)
    for column in range(4):
        a = state[4 * column : 4 * column + 4]
        result[4 * column + 0] = (
            _gf_multiply(a[0], 2) ^ _gf_multiply(a[1], 3) ^ a[2] ^ a[3]
        )
        result[4 * column + 1] = (
            a[0] ^ _gf_multiply(a[1], 2) ^ _gf_multiply(a[2], 3) ^ a[3]
        )
        result[4 * column + 2] = (
            a[0] ^ a[1] ^ _gf_multiply(a[2], 2) ^ _gf_multiply(a[3], 3)
        )
        result[4 * column + 3] = (
            _gf_multiply(a[0], 3) ^ a[1] ^ a[2] ^ _gf_multiply(a[3], 2)
        )
    return result


def _expand_key(key: bytes):
    """Expand the key into the round words of the cipher."""
    words = len(key) // 4
    rounds = words + 6
    schedule = [list(key[4 * index : 4 * index + 4]) for index in range(words)]
    constant = 1
    for index in range(words, 4 * (rounds + 1)):
        word = list(schedule[index - 1])
        if index % words == 0:
            word = word[1:] + word[:1]
            word = [_SBOX[byte] for byte in word]
            word[0] ^= constant
            constant = _gf_multiply(constant, 2)
        elif words > 6 and index % words == 4:
            word = [_SBOX[byte] for byte in word]
        schedule.append([schedule[index - words][i] ^ word[i] for i in range(4)])
    return schedule, rounds


def _python_aes_encrypt(key: bytes, block: bytes) -> bytes:
    """Encrypt a single block with the pure Python implementation."""
    schedule, rounds = _expand_key(key)
    state = list(block)
    for column in range(4):
        for row in range(4):
            state[4 * column + row] ^= schedule[column][row]
    for round_number in range(1, rounds):
        state = [_SBOX[byte] for byte in state]
        state = _shift_rows(state)
        state = _mix_columns(state)
        for column in range(4):
            for row in range(4):
                state[4 * column + row] ^= schedule[4 * round_number + column][row]
    state = [_SBOX[byte] for byte in state]
    state = _shift_rows(state)
    for column in range(4):
        for row in range(4):
            state[4 * column + row] ^= schedule[4 * rounds + column][row]
    return bytes(state)


def available() -> bool:
    """True when this machine can encrypt with the built-in cipher."""
    try:
        _aes_ecb_encrypt(b'\x00' * 32, b'\x00' * BLOCK_SIZE)
    except (OSError, ValueError):
        return False
    return True


def _aes_ecb_encrypt(key: bytes, data: bytes) -> bytes:
    """Encrypt whole AES blocks with the raw block cipher."""
    if len(key) not in (16, 24, 32):
        raise ValueError('invalid AES key length')
    if len(data) % BLOCK_SIZE:
        raise ValueError('AES input must be a multiple of the block size')
    if os.path.exists('/usr/lib/libSystem.B.dylib'):
        library = _common_crypto()
        output = ctypes.create_string_buffer(len(data))
        moved = ctypes.c_size_t(0)
        status = library.CCCrypt(
            _KCC_ENCRYPT,
            _KCC_ALGORITHM_AES,
            _KCC_OPTION_ECB_MODE,
            key,
            len(key),
            None,
            data,
            len(data),
            output,
            len(data),
            ctypes.byref(moved),
            None,
            0,
        )
        if status != 0:
            raise OSError(f'CommonCrypto failed with status {status}')
        return output.raw[: moved.value]
    return b''.join(
        _python_aes_encrypt(key, data[offset : offset + BLOCK_SIZE])
        for offset in range(0, len(data), BLOCK_SIZE)
    )


def _multiply(x: int, y: int) -> int:
    """Multiply two blocks in the field GCM uses."""
    product = 0
    value = y
    for bit in range(127, -1, -1):
        if (x >> bit) & 1:
            product ^= value
        if value & 1:
            value = (value >> 1) ^ _GCM_R
        else:
            value >>= 1
    return product


def _ghash(hash_subkey: int, data: bytes) -> bytes:
    """Authenticate a block sequence with the GCM hash function."""
    state = 0
    for offset in range(0, len(data), BLOCK_SIZE):
        block = data[offset : offset + BLOCK_SIZE].ljust(BLOCK_SIZE, b'\x00')
        state = _multiply(state ^ int.from_bytes(block, 'big'), hash_subkey)
    return state.to_bytes(BLOCK_SIZE, 'big')


def _pad(data: bytes) -> bytes:
    """Extend a sequence to a whole number of blocks."""
    remainder = len(data) % BLOCK_SIZE
    return data if remainder == 0 else data + b'\x00' * (BLOCK_SIZE - remainder)


def _increment(counter: bytes) -> bytes:
    """Advance the 32 bit counter of a block."""
    prefix = counter[:12]
    value = (int.from_bytes(counter[12:], 'big') + 1) & 0xFFFFFFFF
    return prefix + value.to_bytes(4, 'big')


def _gctr(key: bytes, counter: bytes, data: bytes) -> bytes:
    """Encrypt data with the counter mode GCM uses."""
    if not data:
        return b''
    prefix = counter[:12]
    value = int.from_bytes(counter[12:], 'big')
    output = bytearray()
    for offset in range(0, len(data), BLOCK_SIZE):
        block = data[offset : offset + BLOCK_SIZE]
        stream = _aes_ecb_encrypt(key, prefix + value.to_bytes(4, 'big'))
        output.extend(bytes(a ^ b for a, b in zip(block, stream)))
        value = (value + 1) & 0xFFFFFFFF
    return bytes(output)


def _tag(key: bytes, nonce: bytes, aad: bytes, ciphertext: bytes) -> bytes:
    """Compute the authentication tag of a message."""
    hash_subkey = int.from_bytes(_aes_ecb_encrypt(key, b'\x00' * BLOCK_SIZE), 'big')
    initial_counter = nonce + b'\x00\x00\x00\x01'
    authenticated = (
        _pad(aad)
        + _pad(ciphertext)
        + (len(aad) * 8).to_bytes(8, 'big')
        + (len(ciphertext) * 8).to_bytes(8, 'big')
    )
    digest = _ghash(hash_subkey, authenticated)
    mask = _aes_ecb_encrypt(key, initial_counter)
    return bytes(a ^ b for a, b in zip(digest, mask))


def encrypt(key: bytes, nonce: bytes, plaintext: bytes, aad: bytes = b'') -> bytes:
    """Return the ciphertext followed by its authentication tag."""
    if len(nonce) != NONCE_SIZE:
        raise ValueError('invalid nonce length')
    initial_counter = nonce + b'\x00\x00\x00\x01'
    ciphertext = _gctr(key, _increment(initial_counter), plaintext)
    return ciphertext + _tag(key, nonce, aad, ciphertext)


def decrypt(key: bytes, nonce: bytes, blob: bytes, aad: bytes = b'') -> bytes:
    """Return the plaintext of a ciphertext and tag pair."""
    if len(nonce) != NONCE_SIZE:
        raise ValueError('invalid nonce length')
    if len(blob) < TAG_SIZE:
        raise ValueError('密文长度不足')
    ciphertext, tag = blob[:-TAG_SIZE], blob[-TAG_SIZE:]
    if not hmac.compare_digest(_tag(key, nonce, aad, ciphertext), tag):
        raise ValueError('本机密文校验失败，文件可能已损坏')
    initial_counter = nonce + b'\x00\x00\x00\x01'
    return _gctr(key, _increment(initial_counter), ciphertext)
