import base64
import json
import os
from pathlib import Path
import tempfile
import unittest

from manager.kernel_signature import (
    DEFAULT_POLICY,
    KEYS_ENV,
    OUTCOME_SKIPPED,
    OUTCOME_UNSIGNED,
    OUTCOME_VERIFIED,
    PAYLOAD_DOMAIN,
    POLICY_ENV,
    POLICY_OFF,
    POLICY_REQUIRE,
    POLICY_VERIFY_IF_PRESENT,
    KernelSignatureError,
    canonical_payload,
    ed25519_sign,
    ed25519_verify,
    key_id_for_public_key,
    load_public_keys,
    public_key_from_seed,
    public_key_to_der,
    resolve_policy,
    sign_release,
    verify_release,
)


VERSION = '154.0.8033.0'
SHA256 = 'ab' * 32
FILENAME = f'R0Browser-{VERSION}-windows-x64.zip'
SEED = bytes(range(32))


def make_release(**changes):
    release = {
        'id': 'f503906a-ecde-43a7-8c26-291cf31c1e9c',
        'version': VERSION,
        'sha256': SHA256,
        'size_bytes': 123456,
        'filename': FILENAME,
    }
    release.update(changes)
    return release


def make_key():
    public_key = public_key_from_seed(SEED)
    return key_id_for_public_key(public_key), public_key


def sign(release, seed=SEED):
    return sign_release(release, base64.b64encode(seed).decode('ascii'))


class CanonicalPayloadTests(unittest.TestCase):
    def test_the_signed_payload_is_exactly_the_documented_string(self):
        self.assertEqual(
            canonical_payload(VERSION, SHA256.upper(), 123456, FILENAME),
            (f'{PAYLOAD_DOMAIN}\n{VERSION}\n{SHA256}\n123456\n{FILENAME}').encode('utf-8'),
        )

    def test_a_field_with_a_line_break_cannot_forge_another_payload(self):
        for changes in (
            {'version': '154.0.8033.0\n154.0.8033.1'},
            {'filename': 'kernel.zip\nother.zip'},
            {'version': ''},
        ):
            with self.subTest(changes=changes):
                release = {**make_release(), **changes}
                with self.assertRaises(KernelSignatureError):
                    canonical_payload(
                        release['version'],
                        release['sha256'],
                        release['size_bytes'],
                        release['filename'],
                    )

    def test_an_invalid_hash_or_size_is_refused(self):
        with self.assertRaises(KernelSignatureError):
            canonical_payload(VERSION, 'not-a-hash', 123456, FILENAME)
        with self.assertRaises(KernelSignatureError):
            canonical_payload(VERSION, SHA256, 0, FILENAME)


class Ed25519Tests(unittest.TestCase):
    def test_the_implementation_matches_the_first_rfc_8032_vector(self):
        seed = bytes.fromhex('9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60')
        public_key = bytes.fromhex(
            'd75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a'
        )
        signature = bytes.fromhex(
            'e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc6'
            '1e39701cf9b46bd25bf5f0595bbe24655141438e7a100b'
        )
        self.assertEqual(public_key_from_seed(seed), public_key)
        self.assertEqual(ed25519_sign(seed, b''), signature)
        self.assertTrue(ed25519_verify(public_key, b'', signature))

    def test_a_modified_message_or_signature_does_not_verify(self):
        key_id, public_key = make_key()
        self.assertTrue(key_id)
        signature = ed25519_sign(SEED, b'payload')
        self.assertFalse(ed25519_verify(public_key, b'payloae', signature))
        broken = bytearray(signature)
        broken[0] ^= 0x01
        self.assertFalse(ed25519_verify(public_key, b'payload', bytes(broken)))
        self.assertFalse(ed25519_verify(public_key, b'payload', signature[:-1]))


class VerifyReleaseTests(unittest.TestCase):
    def setUp(self):
        self.key_id, self.public_key = make_key()
        self.keys = {self.key_id: self.public_key}
        self.release = make_release(**sign(make_release()))

    def test_a_valid_signature_is_accepted(self):
        self.assertEqual(verify_release(self.release, keys=self.keys), OUTCOME_VERIFIED)
        self.assertEqual(self.release['signing_key_id'], self.key_id)

    def test_a_tampered_payload_is_rejected(self):
        for field, value in (
            ('sha256', 'cd' * 32),
            ('version', '154.0.8033.1'),
            ('size_bytes', 123457),
            ('filename', 'other.zip'),
        ):
            with self.subTest(field=field):
                tampered = {**self.release, field: value}
                with self.assertRaises(KernelSignatureError):
                    verify_release(tampered, keys=self.keys)

    def test_a_signature_of_another_release_is_rejected(self):
        other = make_release(sha256='ef' * 32)
        replay = {**self.release, **sign(other)}
        with self.assertRaises(KernelSignatureError):
            verify_release(replay, keys=self.keys)

    def test_an_unknown_key_id_fails_closed_in_every_policy_that_checks(self):
        unknown = {**self.release, 'signing_key_id': 'not-a-pinned-key'}
        for policy in (POLICY_VERIFY_IF_PRESENT, POLICY_REQUIRE):
            with self.subTest(policy=policy):
                with self.assertRaises(KernelSignatureError):
                    verify_release(unknown, policy=policy, keys=self.keys)

    def test_a_signature_without_a_key_id_fails_closed(self):
        without = {**self.release, 'signing_key_id': ''}
        with self.assertRaises(KernelSignatureError):
            verify_release(without, keys=self.keys)

    def test_a_malformed_signature_fails_closed(self):
        for value in ('not base64 !!', base64.b64encode(b'short').decode('ascii')):
            with self.subTest(value=value):
                with self.assertRaises(KernelSignatureError):
                    verify_release({**self.release, 'signature': value}, keys=self.keys)

    def test_a_missing_signature_under_each_policy(self):
        unsigned = make_release()
        self.assertEqual(
            verify_release(unsigned, policy=POLICY_OFF, keys=self.keys), OUTCOME_SKIPPED
        )
        self.assertEqual(
            verify_release(unsigned, policy=POLICY_VERIFY_IF_PRESENT, keys=self.keys),
            OUTCOME_UNSIGNED,
        )
        with self.assertRaises(KernelSignatureError):
            verify_release(unsigned, policy=POLICY_REQUIRE, keys=self.keys)

    def test_the_off_policy_does_not_check_a_present_signature(self):
        self.assertEqual(
            verify_release(
                {**self.release, 'sha256': 'cd' * 32}, policy=POLICY_OFF, keys=self.keys
            ),
            OUTCOME_SKIPPED,
        )


class PolicyTests(unittest.TestCase):
    def test_the_default_policy_verifies_a_signature_that_is_present(self):
        self.assertEqual(DEFAULT_POLICY, POLICY_VERIFY_IF_PRESENT)
        self.assertEqual(resolve_policy(environ={}), POLICY_VERIFY_IF_PRESENT)

    def test_the_environment_selects_the_policy(self):
        for value in ('off', 'require', 'VERIFY-IF-PRESENT'):
            with self.subTest(value=value):
                self.assertEqual(resolve_policy(environ={POLICY_ENV: value}), value.strip().lower())

    def test_an_explicit_argument_wins_over_the_environment(self):
        self.assertEqual(
            resolve_policy(POLICY_REQUIRE, environ={POLICY_ENV: POLICY_OFF}), POLICY_REQUIRE
        )

    def test_an_unknown_policy_is_refused_instead_of_softened(self):
        for policy in ('maybe', 'verify', ''):
            with self.subTest(policy=policy):
                with self.assertRaises(KernelSignatureError):
                    resolve_policy(policy)
        with self.assertRaises(KernelSignatureError):
            resolve_policy(environ={POLICY_ENV: 'maybe'})

    def test_an_empty_environment_variable_keeps_the_default(self):
        self.assertEqual(resolve_policy(environ={POLICY_ENV: ''}), DEFAULT_POLICY)


class KeySourceTests(unittest.TestCase):
    def setUp(self):
        self.key_id, self.public_key = make_key()
        self.encoded = base64.b64encode(public_key_to_der(self.public_key)).decode('ascii')

    def test_a_key_can_be_added_through_the_environment(self):
        keys = load_public_keys(environ={KEYS_ENV: json.dumps({self.key_id: self.encoded})})
        self.assertEqual(keys, {self.key_id: self.public_key})

    def test_a_key_can_be_added_through_a_file_next_to_the_module(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'kernel_signing_keys.json'
            path.write_text(json.dumps({self.key_id: self.encoded}), encoding='utf-8')
            keys = load_public_keys(environ={}, keys_file=path)
        self.assertEqual(keys, {self.key_id: self.public_key})

    def test_a_key_id_that_does_not_name_its_key_is_refused(self):
        with self.assertRaises(KernelSignatureError):
            load_public_keys(environ={KEYS_ENV: json.dumps({'renamed': self.encoded})})

    def test_a_malformed_key_source_fails_closed(self):
        with self.assertRaises(KernelSignatureError):
            load_public_keys(environ={KEYS_ENV: '{not json'})
        with self.assertRaises(KernelSignatureError):
            load_public_keys(environ={KEYS_ENV: json.dumps({self.key_id: 'AAAA'})})

    def test_a_release_signed_with_an_added_key_verifies_end_to_end(self):
        release = make_release(**sign(make_release()))
        environ = {KEYS_ENV: f'{self.key_id}={self.encoded}'}
        self.assertEqual(verify_release(release, environ=environ), OUTCOME_VERIFIED)

    def test_the_environment_of_the_process_is_used_by_default(self):
        previous = os.environ.get(KEYS_ENV)
        os.environ[KEYS_ENV] = json.dumps({self.key_id: self.encoded})
        try:
            self.assertEqual(load_public_keys(), {self.key_id: self.public_key})
        finally:
            if previous is None:
                os.environ.pop(KEYS_ENV, None)
            else:
                os.environ[KEYS_ENV] = previous


if __name__ == '__main__':
    unittest.main()
