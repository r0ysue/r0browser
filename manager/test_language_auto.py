"""Tests for the language of an environment.

A site compares the language of the browser with the country it sees the
address from, so the language of an environment follows the country of its
exit address. The user can take the language into their own hands, and then
the value that was saved is the one that counts.
"""

import asyncio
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

_DATA_DIRECTORY = tempfile.mkdtemp(prefix='r0browser-language-test-')
os.environ['CLEARCOTE_MANAGER_DATA'] = _DATA_DIRECTORY

import platform_compat  # noqa: E402
import server  # noqa: E402
from locale_map import country_code, language_for_country  # noqa: E402
from r0browser import cli  # noqa: E402

platform_compat.DATA = Path(_DATA_DIRECTORY)
platform_compat.DATA_OVERRIDE = _DATA_DIRECTORY
server.DATA = Path(_DATA_DIRECTORY)
server.DB = Path(_DATA_DIRECTORY) / 'manager.sqlite3'


class KernelStub:
    """The kernel manager is not started inside a test."""

    def current_version(self):
        return '154.0.8033.0'

    def state(self, include_releases=False):
        return {
            'current_version': '154.0.8033.0',
            'installed': [
                {
                    'version': '154.0.8033.0',
                    'available': True,
                    'executable': 'chrome.exe',
                }
            ],
        }

    def pending_repair(self, version=''):
        return None


server.kernels = KernelStub()
server.init()


def run_coroutine(coroutine_factory):
    """Run a coroutine in a thread of its own.

    Another test may leave a running event loop in this thread, and the
    manager works with coroutines of its own.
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

JAPAN = {
    'latitude': 35.6895,
    'longitude': 139.6917,
    'accuracy': 50,
    'timezone': 'Asia/Tokyo',
    'ip': '52.198.63.61',
    'country': 'Japan',
    'country_code': 'JP',
    'city': 'Tokyo',
    'isp': 'Amazon.com, Inc.',
}


class ManagerTestCase(unittest.TestCase):
    """The base of the tests of the language of an environment."""

    def setUp(self):
        server.DATA = Path(_DATA_DIRECTORY)
        server.DB = Path(_DATA_DIRECTORY) / 'manager.sqlite3'
        server.kernels = KernelStub()
        server.init()


class CountryLanguageTest(ManagerTestCase):
    """The table of the countries and their languages."""

    def test_the_language_of_a_country_is_the_one_of_its_place(self):
        self.assertEqual(language_for_country('JP'), 'ja-JP,ja,en-US,en')
        self.assertEqual(language_for_country('DE'), 'de-DE,de,en-US,en')
        self.assertEqual(language_for_country('FR'), 'fr-FR,fr,en-US,en')

    def test_a_country_that_speaks_english_keeps_it(self):
        self.assertEqual(language_for_country('US'), 'en-US,en')
        self.assertEqual(language_for_country('GB'), 'en-GB,en')

    def test_china_keeps_the_language_it_had(self):
        self.assertEqual(language_for_country('CN'), 'zh-CN,zh,en-US,en')

    def test_the_name_of_the_country_is_used_when_the_code_is_missing(self):
        self.assertEqual(country_code('', 'Japan'), 'JP')
        self.assertEqual(country_code('', 'japan'), 'JP')
        self.assertEqual(language_for_country('', 'Japan'), 'ja-JP,ja,en-US,en')

    def test_a_country_that_is_not_known_has_no_language(self):
        # A language that is made up would tell a site something that is not
        # true, so the language of the environment is left alone.
        self.assertEqual(language_for_country('', 'Nowhere'), '')
        self.assertEqual(language_for_country('', ''), '')


class LanguageOfTheEnvironmentTest(ManagerTestCase):
    """The language of an environment follows the country of its exit."""

    def test_the_language_of_the_country_is_written_into_the_environment(self):
        config = {'language': 'zh-CN,zh,en-US,en', 'language_auto': True, 'geo': JAPAN}
        server.apply_country_language(config)
        self.assertEqual(config['language'], 'ja-JP,ja,en-US,en')

    def test_a_language_of_the_user_is_not_touched(self):
        config = {
            'language': 'de-DE,de,en-US,en',
            'language_auto': False,
            'geo': JAPAN,
        }
        server.apply_country_language(config)
        self.assertEqual(config['language'], 'de-DE,de,en-US,en')

    def test_a_country_that_is_not_known_leaves_the_language_alone(self):
        config = {'language': 'zh-CN,zh,en-US,en', 'language_auto': True, 'geo': {}}
        server.apply_country_language(config)
        self.assertEqual(config['language'], 'zh-CN,zh,en-US,en')

    def test_an_environment_without_the_choice_follows_the_country(self):
        # An environment that was created before the choice existed follows
        # the country, because a language that does not match the exit
        # address tells a site that the browser is not what it says it is.
        config = {'language': 'zh-CN,zh,en-US,en', 'geo': JAPAN}
        server.apply_country_language(config)
        self.assertEqual(config['language'], 'ja-JP,ja,en-US,en')

    def test_a_form_that_follows_the_country_carries_no_language(self):
        # The form does not send the language of the field along while the
        # language follows the country, so the country decides the language.
        config = server.validate({'name': '测试', 'language_auto': True})
        self.assertTrue(config['language_auto'])
        config['geo'] = JAPAN
        server.apply_country_language(config)
        self.assertEqual(config['language'], 'ja-JP,ja,en-US,en')

    def test_the_position_is_read_through_the_proxy(self):
        original = server.proxy_exit_place
        server.proxy_exit_place = lambda *args, **kwargs: dict(JAPAN)
        try:
            config = {
                'language': 'zh-CN,zh,en-US,en',
                'language_auto': True,
                'proxy_server': 'socks5://127.0.0.1:1080',
            }
            error = server.apply_proxy_geo(config)
        finally:
            server.proxy_exit_place = original
        self.assertEqual(error, '')
        self.assertEqual(config['language'], 'ja-JP,ja,en-US,en')
        self.assertEqual(config['timezone'], 'Asia/Tokyo')

    def test_a_language_of_the_user_survives_the_position(self):
        original = server.proxy_exit_place
        server.proxy_exit_place = lambda *args, **kwargs: dict(JAPAN)
        try:
            config = {
                'language': 'de-DE,de,en-US,en',
                'language_auto': False,
                'proxy_server': 'socks5://127.0.0.1:1080',
            }
            server.apply_proxy_geo(config)
        finally:
            server.proxy_exit_place = original
        self.assertEqual(config['language'], 'de-DE,de,en-US,en')


class ClientWithoutTheChoiceTest(ManagerTestCase):
    """A client that does not know the choice still gets the right language.

    The form of the manager is filled with a language, and a client that does
    not know the choice sends that language along. The language of a form is
    not a choice of the user, so the country of the exit address still
    decides. This is the client that was in use before the choice existed.
    """

    def test_a_new_environment_follows_the_country(self):
        config = server.validate({'name': '测试', 'language': 'zh-CN,zh,en-US,en'})
        self.assertTrue(config['language_auto'])
        config['geo'] = JAPAN
        server.apply_country_language(config)
        self.assertEqual(config['language'], 'ja-JP,ja,en-US,en')

    def test_a_language_that_is_not_the_default_is_the_choice_of_the_user(self):
        config = server.validate({'name': '测试', 'language': 'ko-KR,ko,en-US,en'})
        self.assertFalse(config['language_auto'])

    def test_a_save_that_does_not_change_the_language_keeps_the_choice(self):
        # The form of the client shows the language that is saved, so a save
        # that changes nothing else sends the same language along. That is
        # not a change, so the choice that was saved stays.
        saved = {
            'name': '测试',
            'language': 'ja-JP,ja,en-US,en',
            'language_auto': True,
        }
        config = server.validate(
            {'name': '测试', 'language': 'ja-JP,ja,en-US,en'}, saved
        )
        self.assertTrue(config['language_auto'])

    def test_a_save_that_changes_the_language_is_the_choice_of_the_user(self):
        saved = {
            'name': '测试',
            'language': 'ja-JP,ja,en-US,en',
            'language_auto': True,
        }
        config = server.validate(
            {'name': '测试', 'language': 'de-DE,de,en-US,en'}, saved
        )
        self.assertFalse(config['language_auto'])

    def test_a_save_that_changes_the_language_keeps_the_manual_language(self):
        saved = {
            'name': '测试',
            'language': 'ja-JP,ja,en-US,en',
            'language_auto': False,
        }
        config = server.validate(
            {'name': '测试', 'language': 'de-DE,de,en-US,en'}, saved
        )
        self.assertFalse(config['language_auto'])
        config['geo'] = JAPAN
        server.apply_country_language(config)
        self.assertEqual(config['language'], 'de-DE,de,en-US,en')


class LanguageChoiceTest(ManagerTestCase):
    """The choice of the user is saved with the environment."""

    def test_the_language_follows_the_country_by_default(self):
        config = server.validate({'name': '测试'})
        self.assertTrue(config['language_auto'])

    def test_the_choice_can_be_taken_over_by_the_user(self):
        config = server.validate({'name': '测试', 'language_auto': False})
        self.assertFalse(config['language_auto'])

    def test_a_language_that_is_written_down_is_the_choice_of_the_user(self):
        config = server.validate(
            {'name': '测试', 'language': 'de-DE,de,en-US,en'},
            {'language': 'zh-CN,zh,en-US,en'},
        )
        self.assertFalse(config['language_auto'])

    def test_a_request_without_a_language_leaves_the_choice_alone(self):
        config = server.validate(
            {'name': '测试'},
            {'language': 'zh-CN,zh,en-US,en', 'language_auto': False},
        )
        self.assertFalse(config['language_auto'])

    def test_a_language_that_is_not_mentioned_follows_the_country(self):
        config = server.validate(
            {'name': '测试', 'language_auto': True},
            {'language': 'zh-CN,zh,en-US,en', 'language_auto': False},
        )
        self.assertTrue(config['language_auto'])

    def test_a_manual_choice_survives_a_save_that_changes_nothing(self):
        config = server.validate(
            {'name': '测试', 'language': 'zh-CN,zh,en-US,en'},
            {'language': 'zh-CN,zh,en-US,en', 'language_auto': False},
        )
        self.assertFalse(config['language_auto'])

    def test_a_new_environment_with_a_language_keeps_that_language(self):
        config = server.validate(
            {'name': '测试', 'language': 'de-DE,de,en-US,en'}
        )
        self.assertFalse(config['language_auto'])
        self.assertEqual(config['language'], 'de-DE,de,en-US,en')

    def test_an_environment_from_before_the_choice_follows_the_country(self):
        with server.db() as connection:
            connection.execute(
                'INSERT OR REPLACE INTO profiles(id,config,status,created) VALUES(?,?,?,?)',
                (
                    'b' * 32,
                    json.dumps({'name': '测试', 'language': 'zh-CN,zh'}),
                    'stopped',
                    0.0,
                ),
            )
        profiles = {item['id']: item for item in server.listing()['profiles']}
        self.assertTrue(profiles['b' * 32]['language_auto'])

    def test_the_list_tells_the_choice(self):
        with server.db() as connection:
            connection.execute(
                'INSERT OR REPLACE INTO profiles(id,config,status,created) VALUES(?,?,?,?)',
                (
                    'a' * 32,
                    json.dumps({'name': '测试', 'language': 'zh-CN,zh', 'language_auto': False}),
                    'stopped',
                    0.0,
                ),
            )
        profiles = {item['id']: item for item in server.listing()['profiles']}
        self.assertFalse(profiles['a' * 32]['language_auto'])


class VoiceOfTheBrowserTest(ManagerTestCase):
    """The voice that is the default one speaks the language of the browser."""

    def test_legacy_snapshot_is_localized_only_in_the_english_launch_file(self):
        raw = {key: {'enabled': True} for key in server.FINGERPRINT_CORE_MODULES}
        raw['language_fp'] = {'languages': ['zh-CN', 'en-US']}
        raw['platform_fp'] = {'platform': 'MacIntel'}
        raw['voices_fp'] = {
            'voices': [
                {'name': '婷婷', 'lang': 'zh-CN', 'default': True},
                {'name': 'Flo (英语（美国）)', 'lang': 'en-US', 'localService': True},
                {'name': 'Flo (English (United States))', 'lang': 'en-US'},
                {'name': 'Eddy (日语（日本）)', 'lang': 'ja-JP'},
                {'name': 'Google 日本語', 'lang': 'ja-JP'},
            ],
        }
        before = json.dumps(raw, ensure_ascii=False)
        config = {'language': 'en-US,en,zh-CN', 'fingerprint_config': raw}
        path = server.write_fingerprint_config('c' * 32, config)
        voices = json.loads(path.read_text(encoding='utf-8'))['voices_fp']['voices']
        self.assertEqual(
            [v['name'] for v in voices],
            [
                '婷婷',
                'Flo (English (United States))',
                'Eddy (Japanese (Japan))',
                'Google 日本語',
            ],
        )
        self.assertEqual([v['default'] for v in voices], [False, True, False, False])
        self.assertTrue(voices[1]['localService'])
        self.assertEqual(voices[2]['lang'], 'ja-JP')
        self.assertEqual(json.dumps(raw, ensure_ascii=False), before)
        config['language'] = 'zh-CN,en-US'
        server.write_fingerprint_config('c' * 32, config)
        restored = json.loads(path.read_text(encoding='utf-8'))['voices_fp']['voices']
        self.assertEqual(
            [v['name'] for v in restored], [v['name'] for v in raw['voices_fp']['voices']]
        )

    def test_the_default_voice_follows_the_language(self):
        fingerprint = {
            'voices_fp': {
                'enabled': True,
                'voices': [
                    {'lang': 'zh-CN', 'name': 'Microsoft Huihui', 'default': True},
                    {'lang': 'ja-JP', 'name': 'Google 日本語', 'default': False},
                    {'lang': 'de-DE', 'name': 'Google Deutsch', 'default': False},
                ],
            }
        }
        server.align_voice_language(fingerprint, ['ja-JP', 'ja'])
        voices = fingerprint['voices_fp']['voices']
        self.assertFalse(voices[0]['default'])
        self.assertTrue(voices[1]['default'])
        self.assertFalse(voices[2]['default'])

    def test_a_language_that_is_not_in_the_list_leaves_the_voices_alone(self):
        fingerprint = {
            'voices_fp': {
                'enabled': True,
                'voices': [
                    {'lang': 'zh-CN', 'name': 'Microsoft Huihui', 'default': True},
                ],
            }
        }
        server.align_voice_language(fingerprint, ['ja-JP'])
        self.assertTrue(fingerprint['voices_fp']['voices'][0]['default'])

    def test_the_file_of_the_kernel_carries_the_voice(self):
        config = {
            'name': '测试',
            'language': 'ja-JP,ja,en-US,en',
            'timezone': 'Asia/Tokyo',
            'fingerprint_config': {
                'canvas_fp': {'enabled': True},
                'webgl_fp': {'enabled': True},
                'gpu_fp': {'enabled': True},
                'audio_fp': {'enabled': True},
                'useragent_fp': {'enabled': True},
                'screen_fp': {'enabled': True},
                'webgpu_fp': {'enabled': True},
                'voices_fp': {
                    'enabled': True,
                    'voices': [
                        {'lang': 'zh-CN', 'name': 'Microsoft Huihui', 'default': True},
                        {'lang': 'ja-JP', 'name': 'Google 日本語', 'default': False},
                    ],
                },
            },
        }
        path = server.write_fingerprint_config('b' * 32, config)
        with open(path, encoding='utf-8') as handle:
            written = json.load(handle)
        voices = written['voices_fp']['voices']
        self.assertTrue(voices[1]['default'])
        self.assertFalse(voices[0]['default'])
        self.assertEqual(written['language_fp']['languages'], ['ja-JP', 'ja', 'en-US', 'en'])


class FingerprintMarkersTest(ManagerTestCase):
    """The page of an environment has to show the fingerprint of the environment.

    The kernel puts its configuration in place after it has opened, so the
    page that was opened before that shows the values of the machine the
    manager runs on. Such a page is loaded again until the fingerprint of the
    environment is in place.
    """

    def test_the_markers_are_the_values_of_the_environment(self):
        config = {
            'language': 'ja-JP,ja,en-US,en',
            'timezone': 'Asia/Tokyo',
            'fingerprint_config': {
                'canvas_fp': {},
                'webgl_fp': {},
                'gpu_fp': {},
                'audio_fp': {},
                'useragent_fp': {},
                'screen_fp': {},
                'webgpu_fp': {},
                'user_agent_fp': {'user_agent': 'Mozilla/5.0 (Windows NT 10.0)'},
            },
        }
        markers = run_coroutine(lambda: server.fingerprint_markers(config))
        self.assertEqual(markers['language'], 'ja-JP')
        self.assertEqual(markers['timezone'], 'Asia/Tokyo')
        self.assertEqual(markers['user_agent'], 'Mozilla/5.0 (Windows NT 10.0)')

    def test_an_environment_without_a_fingerprint_has_no_marker_of_the_agent(self):
        config = {'language': 'ja-JP,ja,en-US,en', 'timezone': 'Asia/Tokyo'}
        markers = run_coroutine(lambda: server.fingerprint_markers(config))
        self.assertEqual(markers['language'], 'ja-JP')
        self.assertNotIn('user_agent', markers)

    def test_a_page_that_shows_the_fingerprint_is_in_place(self):
        wanted = {'language': 'ja-JP', 'timezone': 'Asia/Tokyo'}
        seen = {'language': 'ja-JP', 'timezone': 'Asia/Tokyo'}
        self.assertTrue(server.fingerprint_in_place(wanted, seen))

    def test_a_page_with_the_language_of_the_machine_is_not_in_place(self):
        wanted = {'language': 'ja-JP', 'timezone': 'Asia/Tokyo'}
        seen = {'language': 'zh-CN', 'timezone': 'Asia/Tokyo'}
        self.assertFalse(server.fingerprint_in_place(wanted, seen))

    def test_a_page_with_the_time_zone_of_the_machine_is_not_in_place(self):
        wanted = {'language': 'ja-JP', 'timezone': 'Asia/Tokyo'}
        seen = {'language': 'ja-JP', 'timezone': 'Asia/Shanghai'}
        self.assertFalse(server.fingerprint_in_place(wanted, seen))

    def test_a_page_without_the_user_agent_of_the_environment_is_not_in_place(self):
        wanted = {'user_agent': 'Mozilla/5.0 (Windows NT 10.0)'}
        seen = {'user_agent': 'Mozilla/5.0 (X11; Linux x86_64)'}
        self.assertFalse(server.fingerprint_in_place(wanted, seen))


class FingerprintReloadTest(ManagerTestCase):
    """The page is opened in a new tab when the fingerprint is not in place yet.

    The kernel hands its configuration to a renderer when that renderer is
    created, so a document that was rendered before that keeps the values of
    the machine. A new tab has a renderer of its own.
    """

    class Page:
        """A page that shows the values of the machine until it is loaded again."""

        def __init__(self, values):
            self.values = values
            self.loads = 0
            self.closed = False

        async def evaluate(self, script):
            if 'navigator.language' in script:
                return self.values
            return ''

        async def goto(self, *args, **kwargs):
            self.loads += 1
            self.values = {'language': 'ja-JP', 'timezone': 'Asia/Tokyo'}

        async def close(self):
            self.closed = True

    class Context:
        """The pages of a browser."""

        def __init__(self, page):
            self.first = page
            self.pages = [page]
            self.opened = []

        async def new_page(self):
            page = FingerprintReloadTest.Page(
                {'language': 'zh-CN', 'timezone': 'Asia/Shanghai'}
            )
            self.opened.append(page)
            self.pages.append(page)
            return page

    class FlakyPage(Page):
        """A page that shows the fingerprint for a moment and then forgets it."""

        def __init__(self, values, after):
            super().__init__(values)
            self.after = after
            self.reads = 0

        async def evaluate(self, script):
            if 'navigator.language' in script:
                self.reads += 1
                return self.values if self.reads == 1 else self.after
            return ''

    def setUp(self):
        # The wait between the two reads is not needed in a test.
        self.settle = server.FINGERPRINT_SETTLE_SECONDS
        server.FINGERPRINT_SETTLE_SECONDS = 0

    def tearDown(self):
        server.FINGERPRINT_SETTLE_SECONDS = self.settle

    def test_a_page_that_is_missing_the_fingerprint_is_opened_again(self):
        page = self.Page({'language': 'zh-CN', 'timezone': 'Asia/Shanghai'})
        context = self.Context(page)
        config = {
            'language': 'ja-JP,ja',
            'timezone': 'Asia/Tokyo',
            'url': 'https://example.com/',
        }
        result = run_coroutine(
            lambda: server.ensure_fingerprint_applied(
                context, page, config, 'a' * 32, 'test', lambda: 0
            )
        )
        self.assertIsNot(result, page)
        self.assertEqual(len(context.opened), 1)
        self.assertEqual(context.opened[0].loads, 1)
        self.assertTrue(page.closed)

    def test_a_page_that_already_shows_the_fingerprint_is_left_alone(self):
        page = self.Page({'language': 'ja-JP', 'timezone': 'Asia/Tokyo'})
        context = self.Context(page)
        config = {
            'language': 'ja-JP,ja',
            'timezone': 'Asia/Tokyo',
            'url': 'https://example.com/',
        }
        result = run_coroutine(
            lambda: server.ensure_fingerprint_applied(
                context, page, config, 'a' * 32, 'test', lambda: 0
            )
        )
        self.assertIs(result, page)
        self.assertEqual(context.opened, [])
        self.assertFalse(page.closed)

    def test_a_page_that_cannot_be_read_is_not_the_page_of_the_environment(self):
        page = self.Page({})
        context = self.Context(page)
        config = {
            'language': 'ja-JP,ja',
            'timezone': 'Asia/Tokyo',
            'url': 'https://example.com/',
        }
        result = run_coroutine(
            lambda: server.ensure_fingerprint_applied(
                context, page, config, 'a' * 32, 'test', lambda: 0
            )
        )
        self.assertIsNot(result, page)
        self.assertEqual(len(context.opened), 1)

    def test_the_last_page_of_the_window_stays_open(self):
        page = self.Page({'language': 'ja-JP', 'timezone': 'Asia/Tokyo'})
        context = self.Context(page)
        closed = run_coroutine(lambda: server.close_page(context, page))
        self.assertFalse(closed)
        self.assertFalse(page.closed)

    def test_a_page_beside_another_one_is_closed(self):
        page = self.Page({'language': 'ja-JP', 'timezone': 'Asia/Tokyo'})
        context = self.Context(page)
        context.pages.append(self.Page({}))
        closed = run_coroutine(lambda: server.close_page(context, page))
        self.assertTrue(closed)
        self.assertTrue(page.closed)

    def test_a_page_that_shows_the_fingerprint_for_a_moment_is_opened_again(self):
        # The kernel can put its configuration in place while the page is
        # read, and take it away again afterwards. A page that shows the
        # fingerprint only for a moment is not the page of the environment.
        page = self.FlakyPage(
            {'language': 'ja-JP', 'timezone': 'Asia/Tokyo'},
            {'language': 'ja-JP', 'timezone': 'Asia/Shanghai'},
        )
        context = self.Context(page)
        config = {
            'language': 'ja-JP,ja',
            'timezone': 'Asia/Tokyo',
            'url': 'https://example.com/',
        }
        result = run_coroutine(
            lambda: server.ensure_fingerprint_applied(
                context, page, config, 'a' * 32, 'test', lambda: 0
            )
        )
        self.assertIsNot(result, page)
        self.assertEqual(len(context.opened), 1)

    def test_the_page_in_front_of_the_user_is_checked_again(self):
        page = self.Page({'language': 'zh-CN', 'timezone': 'Asia/Shanghai'})
        page.url = 'https://example.com/'
        empty = self.Page({'language': 'ja-JP', 'timezone': 'Asia/Tokyo'})
        empty.url = 'chrome://new-tab-page/'
        context = self.Context(page)
        context.pages.append(empty)
        config = {
            'language': 'ja-JP,ja',
            'timezone': 'Asia/Tokyo',
            'url': 'https://example.com/',
        }
        result = run_coroutine(
            lambda: server.ensure_visible_fingerprint(
                context, config, 'a' * 32, 'test', lambda: 0
            )
        )
        self.assertIsNot(result, page)
        self.assertEqual(len(context.opened), 1)


class ProfileLanguageTest(ManagerTestCase):
    """The settings of the profile carry the language of the environment.

    The browser asks for the document of a page itself, before the kernel has
    a say in it, and it reads the language from the settings of the profile.
    A profile that keeps the language of the machine sends that language with
    the document of every page.
    """

    def setUp(self):
        super().setUp()
        self.profile = Path(_DATA_DIRECTORY) / 'profile-language'
        (self.profile / 'Default').mkdir(parents=True, exist_ok=True)

    def test_the_language_of_the_environment_is_written_into_the_settings(self):
        path = server.write_profile_language(self.profile, 'ja-JP,ja,en-US,en')
        with open(path, encoding='utf-8') as handle:
            settings = json.load(handle)
        self.assertEqual(settings['intl']['accept_languages'], 'ja-JP,ja,en-US,en')
        self.assertEqual(settings['intl']['selected_languages'], 'ja-JP,ja,en-US,en')

    def test_the_settings_of_the_browser_are_kept(self):
        path = self.profile / 'Default' / 'Preferences'
        path.write_text(
            json.dumps({'browser': {'window_placement': {}}, 'intl': {'selected_languages': 'zh-CN,zh'}}),
            encoding='utf-8',
        )
        server.write_profile_language(self.profile, 'de-DE,de,en-US,en')
        with open(path, encoding='utf-8') as handle:
            settings = json.load(handle)
        self.assertIn('window_placement', settings['browser'])
        self.assertEqual(settings['intl']['accept_languages'], 'de-DE,de,en-US,en')

    def test_a_broken_settings_file_does_not_stop_the_browser(self):
        path = self.profile / 'Default' / 'Preferences'
        path.write_text('{not json', encoding='utf-8')
        server.write_profile_language(self.profile, 'fr-FR,fr,en-US,en')
        with open(path, encoding='utf-8') as handle:
            settings = json.load(handle)
        self.assertEqual(settings['intl']['accept_languages'], 'fr-FR,fr,en-US,en')

    def test_an_environment_without_a_language_leaves_the_settings_alone(self):
        path = self.profile / 'Default' / 'Preferences'
        path.write_text(json.dumps({'intl': {'selected_languages': 'zh-CN,zh'}}), encoding='utf-8')
        self.assertIsNone(server.write_profile_language(self.profile, ''))
        with open(path, encoding='utf-8') as handle:
            settings = json.load(handle)
        self.assertNotIn('accept_languages', settings['intl'])


class CommandLineLanguageTest(ManagerTestCase):
    """The command line reaches the choice as well."""

    def _body(self, *options):
        parser = cli.build_parser()
        args = parser.parse_args(['env', 'create', '--name', '测试', *options])
        return cli._profile_body(args, None)

    def test_a_language_that_is_written_down_is_the_choice_of_the_user(self):
        body = self._body('--language', 'de-DE,de,en-US,en')
        self.assertEqual(body['language'], 'de-DE,de,en-US,en')
        self.assertFalse(body['language_auto'])

    def test_the_language_can_follow_the_country_again(self):
        body = self._body('--language', 'de-DE,de', '--auto-language')
        self.assertTrue(body['language_auto'])

    def test_the_country_can_be_told_to_leave_the_language_alone(self):
        body = self._body('--no-auto-language')
        self.assertFalse(body['language_auto'])


if __name__ == '__main__':
    unittest.main()
