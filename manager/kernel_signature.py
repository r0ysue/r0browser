"""Detached Ed25519 signatures for published browser-kernel packages.

The release API hands the manager a SHA-256 over TLS. A compromised API or CDN
can serve a package together with the hash of that package, so the hash alone
proves nothing. A detached signature made offline by the release pipeline does:
the manager verifies it against a public key it already knows, before anything
is extracted or installed.

Signed payload
--------------
The bytes that are signed are, exactly and in this order::

    r0browser-kernel-release-v1\\n{version}\\n{sha256}\\n{size}\\n{filename}

encoded as UTF-8 without a trailing newline. ``version`` is the four part
kernel version, ``sha256`` is the lower case hexadecimal digest of the package,
``size`` is the package size in bytes as a decimal integer and ``filename`` is
the published file name. No field may contain a line break, because the fields
are separated by one: a field with a line break would make two different
payloads look the same.

Keys
----
The public keys are pinned here and can be extended without a code change by a
JSON file next to this module (``kernel_signing_keys.json``) or by the
``R0_KERNEL_SIGNING_KEYS`` environment variable. A key is identified the same
way the API key tokens of the project are: ``base64url(sha256(DER)[:12])``
without padding, where ``DER`` is the X.509 ``SubjectPublicKeyInfo`` encoding
of the raw Ed25519 public key. A pinned identifier that does not match the key
it names is rejected, so a key can never be silently relabelled.

The Ed25519 implementation is pure Python, so the packaged manager verifies a
release on a machine that has nothing but the standard library.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
from pathlib import Path
import re

PAYLOAD_DOMAIN = 'r0browser-kernel-release-v1'
SHA256_RE = re.compile(r'[0-9a-f]{64}')

POLICY_OFF = 'off'
POLICY_VERIFY_IF_PRESENT = 'verify-if-present'
POLICY_REQUIRE = 'require'
POLICIES = (POLICY_OFF, POLICY_VERIFY_IF_PRESENT, POLICY_REQUIRE)
# Published releases carry no signature yet, so the default cannot require one.
# The release pipeline has to start signing before `require` can become the
# default; see docs/SOFTWARE-RELEASES.md.
DEFAULT_POLICY = POLICY_VERIFY_IF_PRESENT
POLICY_ENV = 'R0_KERNEL_SIGNATURE_POLICY'
KEYS_ENV = 'R0_KERNEL_SIGNING_KEYS'
KEYS_FILE = Path(__file__).resolve().with_name('kernel_signing_keys.json')

OUTCOME_VERIFIED = 'verified'
OUTCOME_UNSIGNED = 'unsigned'
OUTCOME_SKIPPED = 'skipped'

# The production signing key of the release pipeline is pinned here. The value
# is the base64 of the X.509 SubjectPublicKeyInfo of the Ed25519 public key and
# the identifier is `base64url(sha256(DER)[:12])`; `scripts/sign-kernel-release.py
# --generate-key` prints both. A key may also be added without touching this
# file through `kernel_signing_keys.json` or `R0_KERNEL_SIGNING_KEYS`.
PINNED_PUBLIC_KEYS: dict[str, str] = {}

# X.509 SubjectPublicKeyInfo and PKCS#8 prefixes of an Ed25519 key. Both are
# fixed, so a DER encoded key is recognised without a full ASN.1 parser.
_SPKI_PREFIX = bytes.fromhex('302a300506032b6570032100')
_PKCS8_PREFIX = bytes.fromhex('302e020100300506032b657004220420')
_KEY_BYTES = 32
_SIGNATURE_BYTES = 64


class KernelSignatureError(ValueError):
    """A kernel release may not be installed because of its signature.

    The signature is absent where it is required, names an unknown key or does
    not match the release record. Callers must never treat this as a transient
    failure and must never fall back to another kernel.
    """


# --------------------------------------------------------------------------- #
# canonical payload
# --------------------------------------------------------------------------- #
def canonical_payload(version, sha256, size_bytes, filename) -> bytes:
    """Return the exact bytes a kernel release signature covers."""
    fields = (
        ('version', str(version or '').strip()),
        ('sha256', str(sha256 or '').strip().lower()),
        ('filename', str(filename or '')),
    )
    for name, value in fields:
        if not value or '\n' in value or '\r' in value:
            raise KernelSignatureError(f'签名载荷字段无效：{name}')
    if not SHA256_RE.fullmatch(fields[1][1]):
        raise KernelSignatureError('签名载荷字段无效：sha256')
    try:
        size = int(size_bytes)
    except (TypeError, ValueError):
        raise KernelSignatureError('签名载荷字段无效：size') from None
    if size <= 0:
        raise KernelSignatureError('签名载荷字段无效：size')
    return '\n'.join((PAYLOAD_DOMAIN, fields[0][1], fields[1][1], str(size), fields[2][1])).encode(
        'utf-8'
    )


def release_payload(release) -> bytes:
    """Return the signed bytes of a release record of the release API."""
    if not isinstance(release, dict):
        raise KernelSignatureError('发布记录无效，无法校验签名')
    return canonical_payload(
        release.get('version'),
        release.get('sha256'),
        release.get('size_bytes'),
        release.get('filename'),
    )


# --------------------------------------------------------------------------- #
# keys
# --------------------------------------------------------------------------- #
def _decode_base64(value) -> bytes:
    text = str(value or '').strip()
    if not text:
        raise KernelSignatureError('密钥或签名不是有效的 base64')
    padded = text + '=' * (-len(text) % 4)
    # The standard and the URL safe alphabet are both accepted; anything else
    # is refused instead of being silently ignored.
    for candidate in (padded, padded.replace('-', '+').replace('_', '/')):
        try:
            return base64.b64decode(candidate, validate=True)
        except (binascii.Error, ValueError):
            continue
    raise KernelSignatureError('密钥或签名不是有效的 base64')


def public_key_to_der(public_key: bytes) -> bytes:
    """Return the X.509 SubjectPublicKeyInfo of a raw Ed25519 public key."""
    if len(public_key) != _KEY_BYTES:
        raise KernelSignatureError('Ed25519 公钥长度无效')
    return _SPKI_PREFIX + public_key


def decode_public_key(value) -> bytes:
    """Return the 32 raw bytes of a base64 Ed25519 public key.

    Both the X.509 ``SubjectPublicKeyInfo`` encoding used by the project and a
    bare 32 byte key are accepted.
    """
    raw = _decode_base64(value)
    if len(raw) == _KEY_BYTES:
        return raw
    if len(raw) == len(_SPKI_PREFIX) + _KEY_BYTES and raw.startswith(_SPKI_PREFIX):
        return raw[len(_SPKI_PREFIX) :]
    raise KernelSignatureError('Ed25519 公钥编码无效')


def decode_private_key(value) -> bytes:
    """Return the 32 byte seed of a base64 Ed25519 private key.

    Both the PKCS#8 encoding produced by ``KeyPairGenerator.getInstance(
    "Ed25519")`` and a bare 32 byte seed are accepted.
    """
    raw = _decode_base64(value)
    if len(raw) == _KEY_BYTES:
        return raw
    if len(raw) == len(_PKCS8_PREFIX) + _KEY_BYTES and raw.startswith(_PKCS8_PREFIX):
        return raw[len(_PKCS8_PREFIX) :]
    raise KernelSignatureError('Ed25519 私钥编码无效')


def key_id_for_public_key(public_key: bytes) -> str:
    """Return the identifier of a raw Ed25519 public key."""
    digest = hashlib.sha256(public_key_to_der(public_key)).digest()[:12]
    return base64.urlsafe_b64encode(digest).decode('ascii').rstrip('=')


def _parse_key_table(text, source) -> dict[str, bytes]:
    """Return the keys of a JSON object or of ``id=base64`` pairs."""
    text = str(text or '').strip()
    if not text:
        return {}
    entries: dict[str, str] = {}
    if text.startswith('{'):
        try:
            loaded = json.loads(text)
        except ValueError as exc:
            raise KernelSignatureError(f'签名公钥配置无效：{source}') from exc
        if not isinstance(loaded, dict):
            raise KernelSignatureError(f'签名公钥配置无效：{source}')
        entries = {str(key): value for key, value in loaded.items()}
    else:
        for pair in text.replace(';', ',').split(','):
            if not pair.strip():
                continue
            name, separator, value = pair.partition('=')
            if not separator:
                raise KernelSignatureError(f'签名公钥配置无效：{source}')
            entries[name.strip()] = value.strip()
    table = {}
    for name, value in entries.items():
        public_key = decode_public_key(value)
        derived = key_id_for_public_key(public_key)
        if name != derived:
            raise KernelSignatureError(
                f'签名公钥标识与密钥不一致：{source} 中的 {name} 应为 {derived}'
            )
        table[derived] = public_key
    return table


def load_public_keys(environ=None, keys_file=None) -> dict[str, bytes]:
    """Return every trusted signing key, keyed by its identifier.

    The pinned keys of this module come first, then the JSON file next to the
    module, then ``R0_KERNEL_SIGNING_KEYS``. A malformed source fails closed.
    """
    environ = os.environ if environ is None else environ
    keys_file = KEYS_FILE if keys_file is None else keys_file
    table = _parse_key_table(
        json.dumps(PINNED_PUBLIC_KEYS) if PINNED_PUBLIC_KEYS else '', 'kernel_signature.py'
    )
    path = Path(keys_file) if keys_file else None
    if path is not None and path.is_file():
        try:
            table.update(_parse_key_table(path.read_text(encoding='utf-8'), path.name))
        except OSError as exc:
            raise KernelSignatureError(f'无法读取签名公钥文件：{path.name}') from exc
    table.update(_parse_key_table(environ.get(KEYS_ENV, ''), KEYS_ENV))
    return table


# --------------------------------------------------------------------------- #
# policy
# --------------------------------------------------------------------------- #
def resolve_policy(policy=None, environ=None) -> str:
    """Return the signature policy to apply.

    An explicit argument wins over ``R0_KERNEL_SIGNATURE_POLICY``. An unknown
    value is refused instead of being softened, so a typo can never turn the
    verification off by accident.
    """
    if policy is None:
        environ = os.environ if environ is None else environ
        policy = str(environ.get(POLICY_ENV, '') or '').strip() or DEFAULT_POLICY
    value = str(policy).strip().lower()
    if value not in POLICIES:
        raise KernelSignatureError(f'未知的内核签名策略：{policy}')
    return value


def verify_release(release, *, policy=None, keys=None, environ=None) -> str:
    """Verify the detached signature of a release record.

    Returns ``verified``, ``unsigned`` or ``skipped`` and raises
    :class:`KernelSignatureError` when the release may not be installed.
    """
    mode = resolve_policy(policy, environ=environ)
    if mode == POLICY_OFF:
        return OUTCOME_SKIPPED
    if not isinstance(release, dict):
        raise KernelSignatureError('发布记录无效，无法校验签名')
    signature = str(release.get('signature') or '').strip()
    if not signature:
        if mode == POLICY_REQUIRE:
            raise KernelSignatureError('内核发布记录缺少签名，已拒绝安装')
        return OUTCOME_UNSIGNED
    key_id = str((release or {}).get('signing_key_id') or '').strip()
    if not key_id:
        raise KernelSignatureError('内核发布记录的签名缺少密钥标识，已拒绝安装')
    table = load_public_keys(environ=environ) if keys is None else keys
    public_key = table.get(key_id)
    if public_key is None:
        raise KernelSignatureError(f'内核发布记录使用了未知的签名密钥 {key_id}，已拒绝安装')
    payload = release_payload(release)
    raw = _decode_base64(signature)
    if len(raw) != _SIGNATURE_BYTES:
        raise KernelSignatureError('内核发布记录的签名长度无效，已拒绝安装')
    if not ed25519_verify(public_key, payload, raw):
        raise KernelSignatureError('内核发布记录签名校验失败，发布内容可能被篡改，已拒绝安装')
    return OUTCOME_VERIFIED


def sign_release(release, private_key) -> dict[str, str]:
    """Return the ``signing_key_id`` and ``signature`` of a release record."""
    seed = decode_private_key(private_key)
    public_key = public_key_from_seed(seed)
    signature = ed25519_sign(seed, release_payload(release))
    return {
        'signing_key_id': key_id_for_public_key(public_key),
        'signature': base64.b64encode(signature).decode('ascii'),
    }


# --------------------------------------------------------------------------- #
# Ed25519 (RFC 8032), pure Python
# --------------------------------------------------------------------------- #
_P = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_SQRT_M1 = pow(2, (_P - 1) // 4, _P)


def _recover_x(y: int, sign: int) -> int:
    if y >= _P:
        raise ValueError('invalid point')
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    if x2 == 0:
        if sign:
            raise ValueError('invalid point')
        return 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = x * _SQRT_M1 % _P
    if (x * x - x2) % _P != 0:
        raise ValueError('invalid point')
    if (x & 1) != sign:
        x = _P - x
    return x


_BASE_Y = 4 * pow(5, _P - 2, _P) % _P
_BASE_X = _recover_x(_BASE_Y, 0)
_BASE = (_BASE_X, _BASE_Y, 1, _BASE_X * _BASE_Y % _P)
_IDENTITY = (0, 1, 1, 0)


def _point_add(left, right):
    """Add two points in extended coordinates; the formula also doubles."""
    x1, y1, z1, t1 = left
    x2, y2, z2, t2 = right
    a = (y1 - x1) * (y2 - x2) % _P
    b = (y1 + x1) * (y2 + x2) % _P
    c = 2 * t1 * _D * t2 % _P
    d = 2 * z1 * z2 % _P
    e = b - a
    f = d - c
    g = d + c
    h = b + a
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _scalar_mult(point, scalar: int):
    result = _IDENTITY
    addend = point
    while scalar > 0:
        if scalar & 1:
            result = _point_add(result, addend)
        addend = _point_add(addend, addend)
        scalar >>= 1
    return result


def _encode_point(point) -> bytes:
    x, y, z, _ = point
    inverse = pow(z, _P - 2, _P)
    x = x * inverse % _P
    y = y * inverse % _P
    return (y | ((x & 1) << 255)).to_bytes(32, 'little')


def _decode_point(data: bytes):
    if len(data) != _KEY_BYTES:
        raise ValueError('invalid point')
    value = int.from_bytes(data, 'little')
    y = value & ((1 << 255) - 1)
    x = _recover_x(y, value >> 255)
    return (x, y, 1, x * y % _P)


def _expand_seed(seed: bytes):
    if len(seed) != _KEY_BYTES:
        raise ValueError('invalid Ed25519 seed')
    digest = hashlib.sha512(seed).digest()
    scalar = int.from_bytes(digest[:32], 'little')
    scalar &= (1 << 254) - 8
    scalar |= 1 << 254
    return scalar, digest[32:]


def public_key_from_seed(seed: bytes) -> bytes:
    """Return the raw public key of an Ed25519 private seed."""
    scalar, _ = _expand_seed(seed)
    return _encode_point(_scalar_mult(_BASE, scalar))


def ed25519_sign(seed: bytes, message: bytes) -> bytes:
    """Return the 64 byte Ed25519 signature of a message."""
    scalar, prefix = _expand_seed(seed)
    public_key = _encode_point(_scalar_mult(_BASE, scalar))
    r = int.from_bytes(hashlib.sha512(prefix + message).digest(), 'little') % _L
    r_bytes = _encode_point(_scalar_mult(_BASE, r))
    k = int.from_bytes(hashlib.sha512(r_bytes + public_key + message).digest(), 'little') % _L
    return r_bytes + ((r + k * scalar) % _L).to_bytes(32, 'little')


def ed25519_verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """Return whether a detached Ed25519 signature authenticates a message."""
    if len(public_key) != _KEY_BYTES or len(signature) != _SIGNATURE_BYTES:
        return False
    try:
        key_point = _decode_point(public_key)
        r_point = _decode_point(signature[:32])
    except ValueError:
        return False
    s = int.from_bytes(signature[32:], 'little')
    if s >= _L:
        # A non canonical scalar would make one signature verify in two forms.
        return False
    k = int.from_bytes(hashlib.sha512(signature[:32] + public_key + message).digest(), 'little')
    k %= _L
    return _encode_point(_scalar_mult(_BASE, s)) == _encode_point(
        _point_add(r_point, _scalar_mult(key_point, k))
    )
