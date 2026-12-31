"""Tests of the in-library credential acquisition. No network, no real store."""

import base64
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cloud import CloudAccount  # noqa: E402

from r0browser import credentials  # noqa: E402

# Every secret of these tests is a fixture. Nothing here reads a real
# credential file of this machine.
FIXTURE_API_KEY = 'R0AKfixture0000000000000000'
FIXTURE_PASSWORD = 'Fixture-Password-2026'
FIXTURE_EMAIL = 'fixture-user@example.test'
FIXTURE_CODE = '123456'
FIXTURE_ACCESS = 'fixture-access-token'
FIXTURE_REFRESH = 'fixture-refresh-token'
FIXTURE_DEVICE_ACCESS = 'fixture-device-access-token'
FIXTURE_DEVICE_REFRESH = 'fixture-device-refresh-token'
FIXTURE_INSTALLATION = '00000000-0000-4000-8000-000000000001'

SECRETS = (
    FIXTURE_API_KEY,
    FIXTURE_PASSWORD,
    FIXTURE_ACCESS,
    FIXTURE_REFRESH,
    FIXTURE_DEVICE_ACCESS,
    FIXTURE_DEVICE_REFRESH,
)

# The only entries the cloud API offers for what this module does. A claim or a
# device-code flow does not exist, so a request outside this set fails the test.
DOCUMENTED_ENDPOINTS = frozenset(
    {
        'auth/register-code',
        'auth/register',
        'auth/login',
        'auth/refresh',
        'auth/logout',
        'me',
        'client/register',
        'me/api-keys/default/reveal',
    }
)

ENVIRONMENT = (
    credentials.ENV_API_KEY,
    credentials.ENV_EMAIL,
    credentials.ENV_PASSWORD,
    'R0_CLOUD_REQUIRED',
    'R0_CLOUD_API',
)


def fake_crypt(value, decrypt=False):
    """A reversible stand-in for the DPAPI / AES-256-GCM helper of the manager."""
    if not value:
        return ''
    if decrypt:
        return base64.b64decode(str(value).encode()).decode()[::-1]
    return base64.b64encode(str(value)[::-1].encode()).decode()


class StubAccount(CloudAccount):
    """The real account with the HTTP call replaced by a scripted answer."""

    responses = {}
    calls = []

    def _http(self, path, body=None, token=None, user_agent=None):
        StubAccount.calls.append((path, body, token))
        answer = StubAccount.responses.get(path)
        if answer is None:
            raise ValueError('未预期的云端请求：%s' % path)
        return answer(body, token) if callable(answer) else answer


def scripted_responses():
    return {
        'auth/register-code': {'message': '验证码已发送，请检查邮箱', 'retry_after': 60},
        'auth/register': {'ok': True},
        'auth/login': {
            'access_token': FIXTURE_ACCESS,
            'refresh_token': FIXTURE_REFRESH,
            'expires_in': 900,
        },
        'auth/refresh': {
            'access_token': FIXTURE_ACCESS,
            'refresh_token': FIXTURE_REFRESH,
            'expires_in': 900,
        },
        'auth/logout': {'ok': True},
        'me': {'email': FIXTURE_EMAIL, 'entitlement': {'active': True}},
        'client/register': {
            'access_token': FIXTURE_DEVICE_ACCESS,
            'refresh_token': FIXTURE_DEVICE_REFRESH,
        },
        'me/api-keys/default/reveal': {'api_key': FIXTURE_API_KEY},
    }


class CredentialsTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.modules = {
            'platform_compat': SimpleNamespace(DATA=self.data, crypt=fake_crypt),
            'cloud': SimpleNamespace(CloudAccount=StubAccount),
        }
        self.start(mock.patch.object(credentials, '_modules', lambda: self.modules))
        self.start(mock.patch.object(credentials, '_is_tty', lambda: False))
        StubAccount.responses = scripted_responses()
        StubAccount.calls = []
        saved = {name: os.environ.pop(name, None) for name in ENVIRONMENT}
        self.addCleanup(self.restore_environment, saved)

    def start(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def restore_environment(self, saved):
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def patch_prompts(self, answers=(), secret_answers=()):
        """Answer the prompts in order. An unexpected prompt fails the test."""
        plain = list(answers)
        secret = list(secret_answers)

        def ask(prompt):
            self.assertTrue(plain, '出现了多余的提示：%s' % prompt)
            return plain.pop(0)

        def ask_secret(prompt):
            self.assertTrue(secret, '出现了多余的密文提示：%s' % prompt)
            return secret.pop(0)

        self.start(mock.patch.object(credentials, '_ask', ask))
        self.start(mock.patch.object(credentials, '_ask_secret', ask_secret))

    def save_account(self, directory, tokens=None):
        """Write the account file the way the manager writes it."""
        account = StubAccount(Path(directory), fake_crypt, online_only=True)
        account.save(
            {
                'installation_id': FIXTURE_INSTALLATION,
                'needs_device_registration': False,
                'tokens': tokens
                or {'access_token': FIXTURE_ACCESS, 'refresh_token': FIXTURE_REFRESH},
            }
        )
        return account.path

    def obtain(self, **kwargs):
        """Run ``obtain`` with its output captured, also when it raises."""
        stream = io.StringIO()
        self.output = ''
        try:
            with contextlib.redirect_stdout(stream):
                result = credentials.obtain(**kwargs)
        finally:
            self.output = stream.getvalue()
        return result

    def assert_no_secret_on_disk(self, *roots):
        for root in roots:
            for path in Path(root).rglob('*'):
                if not path.is_file():
                    continue
                raw = path.read_bytes()
                for secret in SECRETS:
                    self.assertNotIn(secret.encode(), raw, '%s 含有明文密钥' % path)

    def assert_only_documented_endpoints(self):
        for path, _body, _token in StubAccount.calls:
            self.assertIn(path, DOCUMENTED_ENDPOINTS)

    def assert_no_secret_in_text(self, text):
        for secret in SECRETS:
            self.assertNotIn(secret, text)


class ResolutionOrderTest(CredentialsTestCase):
    def test_an_explicit_key_wins_and_nothing_is_written(self):
        result = self.obtain(api_key=FIXTURE_API_KEY)

        self.assertEqual(FIXTURE_API_KEY, result.api_key)
        self.assertEqual('argument', result.source)
        self.assertIsNone(result.account)
        self.assertEqual([], StubAccount.calls)
        self.assertEqual([], list(self.data.rglob('*')))

    def test_the_environment_variable_is_used_when_no_key_is_given(self):
        os.environ[credentials.ENV_API_KEY] = FIXTURE_API_KEY

        result = self.obtain(api_key=None)

        self.assertEqual(FIXTURE_API_KEY, result.api_key)
        self.assertEqual('env:' + credentials.ENV_API_KEY, result.source)
        self.assertEqual([], StubAccount.calls)

    def test_a_stored_manager_account_is_reused_without_prompting(self):
        path = self.save_account(self.data)
        before = path.read_bytes()
        listing = sorted(item.name for item in self.data.rglob('*'))
        self.patch_prompts()

        result = self.obtain()

        self.assertEqual(FIXTURE_API_KEY, result.api_key)
        self.assertEqual('manager-account', result.source)
        self.assertEqual(['me/api-keys/default/reveal'], [call[0] for call in StubAccount.calls])
        self.assert_only_documented_endpoints()
        # The store of the manager is opened read-only: same bytes, same files.
        self.assertEqual(before, path.read_bytes())
        self.assertEqual(listing, sorted(item.name for item in self.data.rglob('*')))
        self.assert_no_secret_on_disk(self.data)

    def test_a_key_this_module_saved_is_reused_without_any_request(self):
        library = self.data / credentials.LIBRARY_DIR
        (library / 'international').mkdir(parents=True)
        (library / 'international' / credentials.KEY_FILE).write_text(fake_crypt(FIXTURE_API_KEY), encoding='utf-8')
        StubAccount.responses = {}
        self.patch_prompts()

        result = self.obtain()

        self.assertEqual(FIXTURE_API_KEY, result.api_key)
        self.assertEqual('library-key', result.source)
        self.assertEqual([], StubAccount.calls)

    def test_an_explicit_manager_root_keeps_its_own_region(self):
        alternate = self.data / 'alternate'
        library = alternate / credentials.LIBRARY_DIR
        library.mkdir(parents=True)
        (alternate / 'cloud-mode.json').write_text('{"mode":"cn"}')
        (library / credentials.KEY_FILE).write_text(fake_crypt(FIXTURE_API_KEY), encoding='utf-8')
        with mock.patch.object(sys.modules[CloudAccount.__module__], 'can_switch_region', return_value=True):
            result = credentials.obtain(data_dir=alternate, interactive=False)
        self.assertEqual('library-key', result.source)
        self.assertEqual(FIXTURE_API_KEY, result.api_key)
        self.assertEqual([], StubAccount.calls)

    def test_an_account_this_module_saved_is_reused_without_prompting(self):
        library = self.data / credentials.LIBRARY_DIR
        library.mkdir(parents=True)
        self.save_account(library)
        self.patch_prompts()

        result = self.obtain()

        self.assertEqual(FIXTURE_API_KEY, result.api_key)
        self.assertEqual('library-account', result.source)
        self.assert_no_secret_on_disk(self.data)

    def test_a_malformed_key_is_refused_with_every_option(self):
        with self.assertRaises(credentials.CredentialError) as caught:
            credentials.obtain(api_key='fixture key with spaces')

        message = str(caught.exception)
        self.assertIn(credentials.guidance(), message)
        self.assert_no_secret_in_text(message)


class NonInteractiveTest(CredentialsTestCase):
    def test_without_a_terminal_the_error_names_every_option(self):
        self.patch_prompts()

        with self.assertRaises(credentials.CredentialError) as caught:
            self.obtain()

        message = str(caught.exception)
        self.assertIn(credentials.ENV_API_KEY, message)
        self.assertIn(credentials.ENV_EMAIL, message)
        self.assertIn(credentials.ENV_PASSWORD, message)
        self.assertIn('管理器', message)
        self.assertIn(credentials.SITE_URL, message)
        self.assertIn(credentials.guidance(), message)
        self.assert_no_secret_in_text(message)
        self.assert_no_secret_in_text(self.output)
        self.assertIsNone(caught.exception.__cause__)

    def test_an_interactive_request_without_a_terminal_does_not_prompt(self):
        self.patch_prompts()

        with self.assertRaises(credentials.CredentialError) as caught:
            self.obtain(interactive=True)

        self.assertIn('不是交互式终端', str(caught.exception))
        self.assertEqual([], StubAccount.calls)

    def test_an_email_and_a_password_are_used_without_a_terminal(self):
        self.patch_prompts()

        result = self.obtain(email=FIXTURE_EMAIL, password=FIXTURE_PASSWORD)

        self.assertEqual(FIXTURE_API_KEY, result.api_key)
        self.assertEqual('account', result.source)
        self.assert_only_documented_endpoints()
        self.assertEqual('auth/login', StubAccount.calls[0][0])
        self.assert_no_secret_on_disk(self.data)
        self.assert_no_secret_in_text(self.output)

    def test_the_environment_supplies_an_email_and_a_password(self):
        os.environ[credentials.ENV_EMAIL] = FIXTURE_EMAIL
        os.environ[credentials.ENV_PASSWORD] = FIXTURE_PASSWORD
        self.patch_prompts()

        result = self.obtain()

        self.assertEqual('account', result.source)
        self.assert_no_secret_on_disk(self.data)

    def test_a_failed_sign_in_ends_in_an_actionable_error(self):
        StubAccount.responses['auth/login'] = lambda body, token: (_ for _ in ()).throw(
            ValueError('邮箱或密码不正确')
        )
        self.patch_prompts()

        with self.assertRaises(credentials.CredentialError) as caught:
            self.obtain(email=FIXTURE_EMAIL, password=FIXTURE_PASSWORD)

        self.assertIn(credentials.ENV_API_KEY, str(caught.exception))
        self.assert_no_secret_in_text(self.output)

    def test_an_unexpected_failure_is_reported_without_a_traceback(self):
        class Broken:
            def __init__(self, *args, **kwargs):
                raise OSError('磁盘不可写')

        self.modules['cloud'] = SimpleNamespace(CloudAccount=Broken)

        with self.assertRaises(credentials.CredentialError) as caught:
            self.obtain()

        message = str(caught.exception)
        self.assertIn('磁盘不可写', message)
        self.assertIn(credentials.guidance(), message)
        self.assertIsNone(caught.exception.__cause__)

    def test_without_persistence_the_data_directory_stays_empty(self):
        result = self.obtain(email=FIXTURE_EMAIL, password=FIXTURE_PASSWORD, persist=False)

        self.assertEqual('account', result.source)
        self.assertFalse((self.data / credentials.LIBRARY_DIR).exists())
        self.assertEqual([], list(self.data.rglob('*')))
        self.assert_no_secret_on_disk(result.account.data_dir)


class InteractiveTest(CredentialsTestCase):
    def setUp(self):
        super().setUp()
        self.start(mock.patch.object(credentials, '_is_tty', lambda: True))

    def test_a_pasted_key_is_never_shown_and_is_stored_encrypted(self):
        self.patch_prompts(['1'], [FIXTURE_API_KEY])

        result = self.obtain()

        self.assertEqual(FIXTURE_API_KEY, result.api_key)
        self.assertEqual('interactive:api-key', result.source)
        self.assert_no_secret_in_text(self.output)
        self.assert_no_secret_on_disk(self.data)
        self.assertEqual([], StubAccount.calls)
        library = self.data / credentials.LIBRARY_DIR
        self.assertEqual(FIXTURE_API_KEY, credentials._read_stored_key(self.modules, library))
        self.assertEqual(['api-key'], sorted(item.name for item in library.rglob('*') if item.is_file()))

    def test_a_sign_in_reveals_the_default_key(self):
        self.patch_prompts(['2', FIXTURE_EMAIL], [FIXTURE_PASSWORD])

        result = self.obtain()

        self.assertEqual(FIXTURE_API_KEY, result.api_key)
        self.assertEqual('interactive:login', result.source)
        self.assertEqual(
            ['auth/login', 'me', 'client/register', 'me', 'me/api-keys/default/reveal'],
            [call[0] for call in StubAccount.calls],
        )
        self.assert_only_documented_endpoints()
        self.assert_no_secret_in_text(self.output)
        self.assert_no_secret_on_disk(self.data)

    def test_a_registration_uses_the_documented_entries(self):
        self.patch_prompts(['3', FIXTURE_EMAIL, '', FIXTURE_CODE], [FIXTURE_PASSWORD])

        result = self.obtain()

        self.assertEqual(FIXTURE_API_KEY, result.api_key)
        self.assertEqual('interactive:register', result.source)
        self.assertEqual(
            [
                'auth/register-code',
                'auth/register',
                'auth/login',
                'me',
                'client/register',
                'me',
                'me/api-keys/default/reveal',
            ],
            [call[0] for call in StubAccount.calls],
        )
        self.assert_only_documented_endpoints()
        body = StubAccount.calls[1][1]
        self.assertEqual(FIXTURE_EMAIL, body['email'])
        self.assertEqual(FIXTURE_CODE, body['code'])
        self.assertEqual(FIXTURE_PASSWORD, body['password'])
        self.assert_no_secret_in_text(self.output)
        self.assert_no_secret_on_disk(self.data)

    def test_a_registration_code_must_have_six_digits(self):
        self.patch_prompts(['3', FIXTURE_EMAIL, '', '12'], [FIXTURE_PASSWORD])

        with self.assertRaises(credentials.CredentialError) as caught:
            self.obtain()

        self.assertIn('6 位数字', str(caught.exception))
        self.assertEqual(['auth/register-code'], [call[0] for call in StubAccount.calls])

    def test_a_cancelled_prompt_ends_in_an_actionable_error(self):
        self.patch_prompts([''])

        with self.assertRaises(credentials.CredentialError) as caught:
            self.obtain()

        self.assertIn(credentials.guidance(), str(caught.exception))
        self.assertEqual([], StubAccount.calls)

    def test_a_short_registration_password_is_refused_before_any_request(self):
        self.patch_prompts(['3', FIXTURE_EMAIL], ['short'])

        with self.assertRaises(credentials.CredentialError) as caught:
            self.obtain()

        self.assertIn('12', str(caught.exception))
        self.assertEqual([], StubAccount.calls)


class SecretHygieneTest(CredentialsTestCase):
    def test_the_text_of_the_result_never_carries_the_key(self):
        result = credentials.Credentials(FIXTURE_API_KEY, 'argument')

        self.assertNotIn(FIXTURE_API_KEY, repr(result))
        self.assertNotIn(FIXTURE_API_KEY, str(result))
        self.assertIn('argument', repr(result))

    def test_the_stored_key_file_is_not_the_key(self):
        self.obtain(email=FIXTURE_EMAIL, password=FIXTURE_PASSWORD)

        path = self.data / credentials.LIBRARY_DIR / 'international' / credentials.KEY_FILE
        raw = path.read_text(encoding='utf-8')
        self.assertNotIn(FIXTURE_API_KEY, raw)
        self.assertEqual(FIXTURE_API_KEY, fake_crypt(raw, True))

    def test_the_stored_account_file_carries_no_plaintext_token(self):
        self.obtain(email=FIXTURE_EMAIL, password=FIXTURE_PASSWORD)

        path = self.data / credentials.LIBRARY_DIR / 'international' / 'cloud-account-global.json'
        stored = path.read_text(encoding='utf-8')
        self.assertIn('secret', stored)
        for secret in SECRETS:
            self.assertNotIn(secret, stored)

    def test_the_guidance_names_every_option_without_a_secret(self):
        text = credentials.guidance()

        self.assertIn(credentials.ENV_API_KEY, text)
        self.assertIn(credentials.ENV_EMAIL, text)
        self.assertIn(credentials.ENV_PASSWORD, text)
        self.assertIn('管理器', text)
        self.assertIn(credentials.SITE_URL, text)
        self.assert_no_secret_in_text(text)


if __name__ == '__main__':
    unittest.main()
