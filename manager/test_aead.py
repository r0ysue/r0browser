"""Local secret cipher tests. No cloud account, install or user interaction."""

import os
import unittest

from manager import aead

# Test cases 13 and 14 of the GCM specification: AES-256 with an all zero key
# and nonce.
VECTOR_KEY = b'\x00' * 32
VECTOR_NONCE = b'\x00' * 12
VECTOR_EMPTY_TAG = bytes.fromhex('530f8afbc74536b9a963b4f1c4cb738b')
VECTOR_ZERO_CIPHERTEXT = bytes.fromhex('cea7403d4d606b6e074ec5d3baf39d18')
VECTOR_ZERO_TAG = bytes.fromhex('d0d1c8a799996bf0265b98b5d48ab919')

# Appendix C of the AES specification: one block of ECB encryption per key
# size. The pure Python block cipher is the one that runs on the platforms
# without CommonCrypto, so it is checked on its own.
FIPS_197_VECTORS = (
    (
        '000102030405060708090a0b0c0d0e0f',
        '69c4e0d86a7b0430d8cdb78070b4c55a',
    ),
    (
        '000102030405060708090a0b0c0d0e0f1011121314151617',
        'dda97ca4864cdfe06eaf70a0ec0d7191',
    ),
    (
        '000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f',
        '8ea2b7ca516745bfeafc49904b496089',
    ),
)
FIPS_197_PLAINTEXT = bytes.fromhex('00112233445566778899aabbccddeeff')


class AeadTest(unittest.TestCase):
    def test_pure_python_block_cipher_matches_the_specification(self):
        for key_hex, cipher_hex in FIPS_197_VECTORS:
            block = aead._python_aes_encrypt(
                bytes.fromhex(key_hex), FIPS_197_PLAINTEXT
            )
            self.assertEqual(block.hex(), cipher_hex)

    def test_pure_python_backend_encrypts_like_the_system_cipher(self):
        # The two block ciphers have to agree, because a secret written on one
        # platform is read on another one.
        try:
            system = aead._aes_ecb_encrypt(
                VECTOR_KEY, FIPS_197_PLAINTEXT
            )
        except (OSError, ValueError):
            self.skipTest('this machine has no system block cipher')
        pure = aead._python_aes_encrypt(VECTOR_KEY, FIPS_197_PLAINTEXT)
        self.assertEqual(pure, system)

    def test_round_trip(self):
        key = os.urandom(32)
        nonce = os.urandom(12)
        secret = '本地密钥材料'.encode()
        blob = aead.encrypt(key, nonce, secret)
        self.assertEqual(aead.decrypt(key, nonce, blob), secret)

    def test_round_trip_with_additional_data(self):
        key = os.urandom(32)
        nonce = os.urandom(12)
        aad = os.urandom(8)
        blob = aead.encrypt(key, nonce, b'secret', aad)
        self.assertEqual(aead.decrypt(key, nonce, blob, aad), b'secret')
        with self.assertRaises(ValueError):
            aead.decrypt(key, nonce, blob, b'other')

    def test_specification_vector_with_empty_message(self):
        blob = aead.encrypt(VECTOR_KEY, VECTOR_NONCE, b'')
        self.assertEqual(blob, VECTOR_EMPTY_TAG)

    def test_specification_vector_with_zero_block(self):
        blob = aead.encrypt(VECTOR_KEY, VECTOR_NONCE, b'\x00' * 16)
        self.assertEqual(blob[:-aead.TAG_SIZE], VECTOR_ZERO_CIPHERTEXT)
        self.assertEqual(blob[-aead.TAG_SIZE :], VECTOR_ZERO_TAG)
        self.assertEqual(
            aead.decrypt(VECTOR_KEY, VECTOR_NONCE, blob), b'\x00' * 16
        )

    def test_tampered_ciphertext_is_rejected(self):
        key = os.urandom(32)
        nonce = os.urandom(12)
        blob = bytearray(aead.encrypt(key, nonce, b'secret payload'))
        blob[0] ^= 0x01
        with self.assertRaises(ValueError):
            aead.decrypt(key, nonce, bytes(blob))

    def test_tampered_tag_is_rejected(self):
        key = os.urandom(32)
        nonce = os.urandom(12)
        blob = bytearray(aead.encrypt(key, nonce, b'secret payload'))
        blob[-1] ^= 0x01
        with self.assertRaises(ValueError):
            aead.decrypt(key, nonce, bytes(blob))

    def test_wrong_key_is_rejected(self):
        nonce = os.urandom(12)
        blob = aead.encrypt(os.urandom(32), nonce, b'secret payload')
        with self.assertRaises(ValueError):
            aead.decrypt(os.urandom(32), nonce, blob)

    def test_matches_the_reference_implementation(self):
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        except ImportError:
            self.skipTest('cryptography is not installed')
        for _ in range(32):
            key = os.urandom(32)
            nonce = os.urandom(12)
            aad = os.urandom(os.urandom(1)[0])
            plaintext = os.urandom(os.urandom(1)[0])
            reference = AESGCM(key).encrypt(nonce, plaintext, aad)
            self.assertEqual(aead.encrypt(key, nonce, plaintext, aad), reference)
            self.assertEqual(aead.decrypt(key, nonce, reference, aad), plaintext)


if __name__ == '__main__':
    unittest.main()
