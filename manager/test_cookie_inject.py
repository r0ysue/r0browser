"""Regression tests for the cookies of an environment.

The server refuses a fingerprint that carries cookies, because they are the
session of the environment. They stay on the client and are written into the
file the kernel reads.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

MANAGER_DIRECTORY = Path(__file__).resolve().parent
if str(MANAGER_DIRECTORY) not in sys.path:
    sys.path.insert(0, str(MANAGER_DIRECTORY))

# The service keeps its data in the user directory, so the test gets its own.
# The variable is set unconditionally, because another test module can import
# the data module first and cache the real user directory.
_DATA_DIRECTORY = tempfile.mkdtemp(prefix='r0browser-cookie-test-')
os.environ['CLEARCOTE_MANAGER_DATA'] = _DATA_DIRECTORY

import platform_compat  # noqa: E402
import server  # noqa: E402

# The data root is bound when its module is imported. A module that was
# imported earlier still holds the user directory, so the test directory is
# pointed at here as well.
platform_compat.DATA = Path(_DATA_DIRECTORY)
platform_compat.DATA_OVERRIDE = _DATA_DIRECTORY
server.DATA = Path(_DATA_DIRECTORY)
server.DB = Path(_DATA_DIRECTORY) / 'manager.sqlite3'


class KernelStub:
    """The kernel manager is not started inside a test."""

    def current_version(self):
        return '154.0.8033.0'


# The service creates its tables when it starts.
server.init()


class CookieTestCase(unittest.TestCase):
    """The base of the tests that need the kernel manager.

    The stub is bound around a single test and the previous value is put
    back afterwards, so another test module that reads the kernel manager
    while it is imported still finds what it expects.
    """

    def setUp(self):
        self._kernels = server.kernels
        server.kernels = KernelStub()

    def tearDown(self):
        server.kernels = self._kernels


COOKIE_TEXT = json.dumps(
    [
        {
            'name': 'session',
            'value': 'abc',
            'domain': '.example.com',
            'path': '/',
            'session': False,
            'httpOnly': True,
            'secure': True,
            'sameSite': 'None',
        },
        {
            'name': 'visitor',
            'value': '2',
            'domain': '.example.com',
            'path': '/',
            'session': True,
            'httpOnly': False,
            'secure': False,
            'sameSite': 'Lax',
        },
    ]
)

CORE_MODULES = {
    'canvas_fp': {'enabled': True},
    'webgl_fp': {'enabled': True},
    'gpu_fp': {'enabled': True},
    'audio_fp': {'enabled': True},
    'useragent_fp': {'enabled': True},
    'screen_fp': {'enabled': True},
    'webgpu_fp': {'enabled': True},
}


class NormalizeCookiesTest(CookieTestCase):
    def test_the_cookies_are_brought_into_one_shape(self):
        cookies = server.normalize_cookies(COOKIE_TEXT)
        self.assertEqual(2, len(cookies))
        self.assertEqual('session', cookies[0]['name'])
        self.assertEqual('abc', cookies[0]['value'])
        self.assertEqual('.example.com', cookies[0]['domain'])
        self.assertEqual('/', cookies[0]['path'])
        self.assertFalse(cookies[0]['session'])
        self.assertTrue(cookies[0]['httpOnly'])
        self.assertTrue(cookies[0]['secure'])
        self.assertEqual('None', cookies[0]['sameSite'])
        self.assertTrue(cookies[1]['session'])

    def test_nothing_at_all_is_no_cookies(self):
        self.assertEqual([], server.normalize_cookies(''))
        self.assertEqual([], server.normalize_cookies(None))
        self.assertEqual([], server.normalize_cookies('   '))

    def test_a_broken_text_is_refused(self):
        with self.assertRaises(ValueError):
            server.normalize_cookies('{not json')
        with self.assertRaises(ValueError):
            server.normalize_cookies('["not a cookie"]')

    def test_a_cookie_without_a_name_is_refused(self):
        with self.assertRaises(ValueError):
            server.normalize_cookies(json.dumps([{'value': '1'}]))

    def test_the_same_site_is_limited_to_the_three_known_values(self):
        cookies = server.normalize_cookies(json.dumps([{'name': 'a', 'sameSite': 'weird'}]))
        self.assertEqual('None', cookies[0]['sameSite'])
        cookies = server.normalize_cookies(json.dumps([{'name': 'a', 'sameSite': 'strict'}]))
        self.assertEqual('Strict', cookies[0]['sameSite'])

    def test_too_many_cookies_are_refused(self):
        text = json.dumps([{'name': f'c{index}'} for index in range(201)])
        with self.assertRaises(ValueError):
            server.normalize_cookies(text)


class ShortCookieTest(CookieTestCase):
    """A cookie needs a name and a value; the rest of it is optional."""

    def test_a_cookie_with_a_name_and_a_value_is_accepted(self):
        cookies = server.normalize_cookies(
            json.dumps(
                {'name': 'CCC', 'value': '3123123213', 'domain': 'https://baidu.com'}
            )
        )
        self.assertEqual(1, len(cookies))
        self.assertEqual('CCC', cookies[0]['name'])
        self.assertEqual('3123123213', cookies[0]['value'])
        self.assertEqual('baidu.com', cookies[0]['domain'])
        self.assertEqual('/', cookies[0]['path'])

    def test_the_fields_that_are_not_written_stay_out_of_the_cookie(self):
        cookies = server.normalize_cookies(
            json.dumps([{'name': 'CCC', 'value': '1', 'domain': 'baidu.com'}])
        )
        for key in ('session', 'httpOnly', 'secure', 'sameSite'):
            self.assertNotIn(key, cookies[0])

    def test_a_flag_that_is_written_as_a_word_is_read_as_a_word(self):
        cookies = server.normalize_cookies(
            json.dumps([{'name': 'a', 'secure': 'false', 'httpOnly': 'true'}])
        )
        self.assertFalse(cookies[0]['secure'])
        self.assertTrue(cookies[0]['httpOnly'])

    def test_a_domain_with_a_path_keeps_the_host_of_it(self):
        cookies = server.normalize_cookies(
            json.dumps([{'name': 'a', 'domain': 'https://www.baidu.com/path?x=1'}])
        )
        self.assertEqual('www.baidu.com', cookies[0]['domain'])

    def test_a_wildcard_becomes_the_dot_of_a_domain_cookie(self):
        cookies = server.normalize_cookies(
            json.dumps([{'name': 'a', 'domain': '*.example.com'}])
        )
        self.assertEqual('.example.com', cookies[0]['domain'])


class CookiesInConfigTest(CookieTestCase):
    def base_config(self, **extra):
        config = {
            'name': 'cookie-check',
            'fingerprint': 'abc',
            'platform': 'windows',
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN',
            'url': 'about:blank',
        }
        config.update(extra)
        return config

    def test_the_cookies_are_part_of_the_configuration(self):
        config = server.validate(self.base_config(cookie_text=COOKIE_TEXT))
        self.assertIn('session', config['cookie_text'])

    def test_a_broken_text_is_refused_when_the_profile_saves(self):
        with self.assertRaises(ValueError):
            server.validate(self.base_config(cookie_text='{not json'))

    def test_an_edit_keeps_the_cookies(self):
        old = server.validate(self.base_config(cookie_text=COOKIE_TEXT))
        config = server.validate(self.base_config(), old)
        self.assertIn('session', config['cookie_text'])

    def test_the_cookies_reach_the_kernel(self):
        config = server.validate(self.base_config(cookie_text=COOKIE_TEXT))
        config['fingerprint_config'] = dict(CORE_MODULES)
        path = server.write_fingerprint_config('cookie-check', config)
        written = json.loads(Path(path).read_text(encoding='utf-8'))
        self.assertTrue(written['cookie_fp']['enabled'])
        self.assertEqual(2, len(written['cookie_fp']['cookies']))
        self.assertEqual('session', written['cookie_fp']['cookies'][0]['name'])
        self.assertEqual('.example.com', written['cookie_fp']['cookies'][0]['domain'])

    def test_without_cookies_the_module_stays_as_it_came(self):
        config = server.validate(self.base_config())
        config['fingerprint_config'] = {
            **CORE_MODULES,
            'cookie_fp': {'enabled': False, 'cookies': []},
        }
        path = server.write_fingerprint_config('cookie-empty', config)
        written = json.loads(Path(path).read_text(encoding='utf-8'))
        self.assertFalse(written['cookie_fp']['enabled'])
        self.assertEqual([], written['cookie_fp']['cookies'])

    def test_a_broken_text_never_reaches_the_kernel(self):
        config = server.validate(self.base_config())
        config['cookie_text'] = '{not json'
        config['fingerprint_config'] = dict(CORE_MODULES)
        path = server.write_fingerprint_config('cookie-broken', config)
        written = json.loads(Path(path).read_text(encoding='utf-8'))
        self.assertNotIn('cookie_fp', written)

    def test_a_short_cookie_reaches_the_kernel(self):
        config = server.validate(
            self.base_config(
                cookie_text=json.dumps(
                    {'name': 'CCC', 'value': '1', 'domain': 'https://baidu.com'}
                )
            )
        )
        config['fingerprint_config'] = dict(CORE_MODULES)
        path = server.write_fingerprint_config('cookie-short', config)
        written = json.loads(Path(path).read_text(encoding='utf-8'))
        self.assertEqual('baidu.com', written['cookie_fp']['cookies'][0]['domain'])


class InterfaceTest(CookieTestCase):
    def test_the_manager_offers_a_batch_delete(self):
        source = (Path(__file__).with_name('src') / 'main.tsx').read_text(encoding='utf-8')
        self.assertIn('批量删除', source)
        self.assertIn('batchDeleteProfiles', source)
        # The batch delete asks before it removes anything.
        self.assertIn('setBatchDelete(true)', source)

    def test_the_manager_offers_the_cookie_field(self):
        source = (Path(__file__).with_name('src') / 'main.tsx').read_text(encoding='utf-8')
        self.assertIn('cookie_text', source)
        self.assertIn('Cookie 导入格式', source)
        self.assertIn('查看格式', source)

    def test_the_manager_shows_the_short_form_of_a_cookie(self):
        source = (Path(__file__).with_name('src') / 'main.tsx').read_text(encoding='utf-8')
        self.assertIn('"name": "CCC"', source)
        self.assertIn('"domain": "https://baidu.com"', source)


if __name__ == '__main__':
    unittest.main()
