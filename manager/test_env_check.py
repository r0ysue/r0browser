"""Tests for the check of an environment.

The check reads the fingerprint of the page that is open and gives the score
of two sites. The score of a site is only read when the page says that the
detection is over, because a site shows a middle value until the analysis of
its own side is finished. These tests keep that order in place.
"""

import asyncio
import base64
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

MANAGER_DIRECTORY = Path(__file__).resolve().parent
if str(MANAGER_DIRECTORY) not in sys.path:
    sys.path.insert(0, str(MANAGER_DIRECTORY))

REPOSITORY_ROOT = MANAGER_DIRECTORY.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

# The service keeps its data in the user directory, so the test gets its own.
_DATA_DIRECTORY = tempfile.mkdtemp(prefix='r0browser-env-check-test-')
os.environ['CLEARCOTE_MANAGER_DATA'] = _DATA_DIRECTORY

import env_check  # noqa: E402
import platform_compat  # noqa: E402
import server  # noqa: E402
from r0browser import cli  # noqa: E402

platform_compat.DATA = Path(_DATA_DIRECTORY)
platform_compat.DATA_OVERRIDE = _DATA_DIRECTORY
server.DATA = Path(_DATA_DIRECTORY)
server.DB = Path(_DATA_DIRECTORY) / 'manager.sqlite3'


def run_coroutine(coroutine_factory):
    """Run a coroutine in a thread of its own.

    Another test may leave a running event loop in this thread, and the
    synchronous Playwright API does exactly that.
    """
    failure = []
    result = []

    def runner():
        try:
            loop = asyncio.new_event_loop()
            try:
                result.append(loop.run_until_complete(coroutine_factory()))
            finally:
                loop.close()
        except BaseException as exc:  # noqa: BLE001 - the failure is reported below
            failure.append(exc)

    thread = threading.Thread(target=runner)
    thread.start()
    thread.join(60)
    if failure:
        raise failure[0]
    return result[0] if result else None


class FakePage:
    """A page that answers with the readings that the test prepared."""

    def __init__(self, states=None, body='', fingerprint=None):
        self.url = 'https://example.test/'
        self._states = list(states or [])
        self._last = {'score': None, 'pending': 0, 'analysing': False}
        self._body = body
        self._fingerprint = fingerprint or {}

    async def goto(self, url, wait_until=None, timeout=None):
        self.url = url

    async def wait_for_timeout(self, milliseconds):
        return None

    async def wait_for_load_state(self, state):
        return None

    async def evaluate(self, script):
        if 'pending' in script:
            if self._states:
                self._last = self._states.pop(0)
            return json.dumps(self._last)
        return json.dumps(self._fingerprint)

    def locator(self, selector):
        return self

    async def inner_text(self, timeout=None):
        return self._body


class ScoreReadingTest(unittest.TestCase):
    """The score of a site is only read when the site is done."""

    def test_the_two_sites_are_known(self):
        names = [item[0] for item in env_check.SITES]
        self.assertEqual(names, ['BrowserScan', 'LeakDig'])

    def test_the_score_is_read_after_the_detection_is_over(self):
        action = env_check.score_action(
            'https://www.browserscan.net/',
            env_check.SITES[0][2],
            budget=1,
            interval=0,
        )
        page = FakePage(
            states=[
                {'score': '70', 'pending': 1, 'analysing': True},
                {'score': '90', 'pending': 0, 'analysing': True},
                {'score': '100', 'pending': 0, 'analysing': False},
            ]
        )
        result = run_coroutine(lambda: action(page))
        self.assertEqual(result['score'], '100%')

    def test_a_middle_value_is_not_the_score(self):
        action = env_check.score_action(
            'https://leakdig.com/', env_check.SITES[1][2], budget=1, interval=0
        )
        page = FakePage(
            states=[{'score': '70', 'pending': 1, 'analysing': True}],
            body='浏览器指纹真实度 70% 检测中',
        )
        result = run_coroutine(lambda: action(page))
        self.assertEqual(result['score'], '70%')
        self.assertEqual(result['pending'], 1)

    def test_the_last_reading_of_the_page_wins(self):
        action = env_check.score_action(
            'https://leakdig.com/', env_check.SITES[1][2], budget=1, interval=0
        )
        page = FakePage(
            states=[{'score': '70', 'pending': 1, 'analysing': True}],
            body='浏览器指纹真实度 100%\n检测完成',
        )
        result = run_coroutine(lambda: action(page))
        self.assertEqual(result['score'], '100%')

    def test_a_page_without_a_score_has_no_score(self):
        action = env_check.score_action(
            'https://leakdig.com/', env_check.SITES[1][2], budget=1, interval=0
        )
        result = run_coroutine(lambda: action(FakePage(body='页面还在加载')))
        self.assertEqual(result['score'], '')


class FingerprintCheckTest(unittest.TestCase):
    """The readings of a page become checks with a verdict."""

    def test_a_clean_page_passes_everything(self):
        checks = env_check.fingerprint_checks(
            {
                'ua': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)',
                'user_agent_data': {'platform': 'macOS'},
                'webdriver': False,
                'automation_keys': [],
                'screen': [3024, 1964, 30],
                'device_pixel_ratio': 1,
            }
        )
        self.assertTrue(all(item['ok'] for item in checks))

    def test_a_headless_user_agent_gives_a_warning(self):
        checks = env_check.fingerprint_checks({'ua': 'Mozilla/5.0 HeadlessChrome/154'})
        headless = [item for item in checks if item['name'] == '页面级 UA']
        self.assertEqual(headless[0]['level'], 'warn')
        self.assertFalse(headless[0]['ok'])

    def test_the_pixel_ratio_is_only_a_note(self):
        checks = env_check.fingerprint_checks({'device_pixel_ratio': 1})
        ratio = [item for item in checks if item['name'] == 'devicePixelRatio']
        self.assertEqual(ratio[0]['level'], 'info')
        self.assertTrue(ratio[0]['ok'])

    def test_the_blank_screen_of_the_start_page_gives_a_warning(self):
        checks = env_check.fingerprint_checks({'screen': [800, 600, 24]})
        screen = [item for item in checks if item['name'] == '屏幕']
        self.assertEqual(screen[0]['level'], 'warn')

    def test_the_summary_keeps_the_lines_that_matter(self):
        body = '\n'.join(
            [
                '一行很长的内容' * 30,
                '浏览器指纹真实度 100%',
                '无关的一行',
                'IP 地址 1.2.3.4',
            ]
        )
        lines = env_check.summarize(body, ('真实度', 'IP'))
        self.assertEqual(len(lines), 2)
        self.assertIn('真实度', lines[0])


class ProfileIdTest(unittest.TestCase):
    """A command takes the full ID as well as the beginning of it."""

    def setUp(self):
        server.DATA = Path(_DATA_DIRECTORY)
        server.DB = Path(_DATA_DIRECTORY) / 'manager.sqlite3'
        server.init()
        with server.db() as connection:
            connection.execute(
                'INSERT OR REPLACE INTO profiles(id,config,status,created) VALUES(?,?,?,?)',
                ('a' * 32, json.dumps({'name': '测试'}), 'stopped', 0.0),
            )

    def test_the_full_id_is_accepted(self):
        self.assertEqual(server.resolve_profile_id('a' * 32), 'a' * 32)

    def test_the_beginning_of_the_id_is_accepted(self):
        self.assertEqual(server.resolve_profile_id('aaaa'), 'a' * 32)

    def test_an_unknown_id_is_refused(self):
        with self.assertRaises(ValueError):
            server.resolve_profile_id('bbbb')

    def test_an_empty_id_is_refused(self):
        with self.assertRaises(ValueError):
            server.resolve_profile_id('')

    def test_a_beginning_that_is_not_a_number_is_refused(self):
        with self.assertRaises(ValueError):
            server.resolve_profile_id('zz')


class ScreenshotTest(unittest.TestCase):
    """A picture that cannot be taken must not stop the check."""

    def setUp(self):
        self.original = server.mcp_tool_call
        self.calls = []

    def tearDown(self):
        server.mcp_tool_call = self.original

    def _fake(self, answers):
        def fake(name, arguments):
            self.calls.append(arguments.get('full_page'))
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        server.mcp_tool_call = fake

    def test_the_whole_page_is_tried_first(self):
        self._fake(
            [{'content': [{'type': 'image', 'data': base64.b64encode(b'png').decode()}]}]
        )
        with tempfile.TemporaryDirectory() as folder:
            path = server.save_check_screenshot('s', 'leakdig', 'p', folder)
        self.assertTrue(path.endswith('leakdig.png'))
        self.assertEqual(self.calls, [True])

    def test_a_page_that_is_too_long_falls_back_to_the_visible_part(self):
        self._fake(
            [
                RuntimeError('the page is too long'),
                {'content': [{'type': 'image', 'data': base64.b64encode(b'png').decode()}]},
            ]
        )
        with tempfile.TemporaryDirectory() as folder:
            path = server.save_check_screenshot('s', 'leakdig', 'p', folder)
        self.assertTrue(path.endswith('leakdig.png'))
        self.assertEqual(self.calls, [True, False])

    def test_a_page_that_cannot_be_caught_at_all_gives_no_path(self):
        self._fake([RuntimeError('no'), RuntimeError('no')])
        self.assertEqual(server.save_check_screenshot('s', 'leakdig', 'p', ''), '')


class CommandSurfaceTest(unittest.TestCase):
    """The check is a command of the environment."""

    def test_the_check_is_a_command_of_the_environment(self):
        parser = cli.build_parser()
        args = parser.parse_args(['env', 'check', 'aaaa'])
        self.assertEqual(args.id, 'aaaa')
        self.assertEqual(args.budget, 300)
        self.assertFalse(args.strict)

    def test_the_check_can_be_asked_to_be_strict(self):
        parser = cli.build_parser()
        args = parser.parse_args(['env', 'check', 'aaaa', '--strict'])
        self.assertTrue(args.strict)

    def test_the_check_can_write_the_screenshots_where_it_is_told(self):
        parser = cli.build_parser()
        args = parser.parse_args(['env', 'check', 'aaaa', '--output-dir', '/tmp/check'])
        self.assertEqual(args.output_dir, '/tmp/check')


if __name__ == '__main__':
    unittest.main()
