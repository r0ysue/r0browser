"""Tests of the standalone launcher that need neither a kernel nor the cloud."""

import asyncio
import inspect
import json
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import platform_compat  # noqa: E402
from r0browser import launcher  # noqa: E402


def modules(**overrides):
    """The module table the launcher builds, with the real platform glue."""
    table = {
        'platform_compat': platform_compat,
        'package': None,
    }
    table.update(overrides)
    return table


class KeyLaunchTests(unittest.TestCase):
    def test_sdk_key_is_scoped_and_reuses_only_the_device_id(self):
        from cloud import CloudAccount

        with tempfile.TemporaryDirectory() as directory:
            account = CloudAccount(Path(directory), None, online_only=True)
            grant = {'access_token': 'preview', 'scope': 'browser'}
            seats = {'total_instances': 1, 'active_connections': 0}
            preview = {'fingerprint_config': {'sample': True}}
            with patch.object(launcher, '_account', return_value=account), patch.object(
                account, 'http', side_effect=[grant, seats, preview, grant, dict(seats, active_connections=1)]
            ) as http:
                raw, _ = launcher.resolve_fingerprint(platform='windows', api_key='fixture-key')
                self.assertEqual(raw, preview['fingerprint_config'])
                with self.assertRaisesRegex(launcher.FingerprintError, 'CONNECTION_LIMIT_REACHED'):
                    launcher.resolve_fingerprint(platform='macos', api_key='fixture-key')
                calls = http.call_args_list
                self.assertEqual(calls[0].args[0], 'auth/cli/key-exchange')
                self.assertEqual(calls[0].args[1]['api_key'], 'fixture-key')
                self.assertEqual(calls[2].args[2], 'preview')
                self.assertNotIn('api_key', calls[2].args[1])
                self.assertEqual(calls[0].args[1]['installation_id'], calls[3].args[1]['installation_id'])
                self.assertEqual(len(calls), 5)
            identity = account.service_dir / 'sdk-installation.id'
            self.assertEqual(identity.read_text(), calls[0].args[1]['installation_id'])
            self.assertFalse((account.service_dir / 'cli-owner.json').exists())
            self.assertFalse(account.path.exists())

    def test_explicit_config_does_not_exchange_the_key(self):
        with patch.object(launcher, '_account', side_effect=AssertionError('unexpected cloud')):
            self.assertEqual(launcher.resolve_fingerprint({'sample': True}, api_key='key')[1], 'argument')


class PolicyTests(unittest.TestCase):
    """A template snapshot is not a set of modules until the kernel reads it."""

    def test_a_full_set_of_modules_is_not_a_policy(self):
        raw = {name: {'enabled': True} for name in launcher.FINGERPRINT_CORE_MODULES}
        self.assertIsNone(launcher.fingerprint_policy(raw))

    def test_a_snapshot_with_a_platform_is_a_policy(self):
        policy = {'platform': 'linux', 'timezone': {'mode': 'manual', 'value': 'Asia/Tokyo'}}
        self.assertIs(policy, launcher.fingerprint_policy(policy))

    def test_a_snapshot_without_a_platform_is_not_a_policy(self):
        self.assertIsNone(launcher.fingerprint_policy({'timezone': {'value': 'Asia/Tokyo'}}))
        self.assertIsNone(launcher.fingerprint_policy('not a dict'))

    def test_a_policy_becomes_the_modules_the_kernel_reads(self):
        policy = {
            'platform': 'linux',
            'timezone': {'mode': 'manual', 'value': 'Asia/Tokyo'},
            'languages': {'mode': 'manual', 'value': ['ja-JP', 'ja']},
        }
        self.assertEqual(
            launcher.fingerprint_modules_from_policy(policy),
            {
                'timezone_fp': {'enabled': True, 'timezone': 'Asia/Tokyo'},
                'language_fp': {
                    'enabled': True,
                    'languages': ['ja-JP', 'ja'],
                    'accept_language': 'ja-JP,ja',
                },
            },
        )

    def test_a_policy_without_values_adds_nothing(self):
        self.assertEqual(launcher.fingerprint_modules_from_policy({'platform': 'linux'}), {})
        self.assertEqual(
            launcher.fingerprint_modules_from_policy(
                {'platform': 'linux', 'languages': {'value': []}}
            ),
            {},
        )


class VoiceTests(unittest.TestCase):
    """The default voice has to speak the language of the browser."""

    def test_saved_english_locale_merges_aliases_without_reselecting_the_default(self):
        raw = {
            'language_fp': {'languages': ['EN-gb', 'zh-CN']},
            'voices_fp': {
                'voices': [
                    {'name': 'Fred', 'lang': 'en-GB', 'default': False},
                    {'name': 'Flo (English (United States))', 'lang': 'en-US'},
                    {'name': 'Flo (英语（美国）)', 'lang': 'en-US', 'default': True},
                    {'name': 'Eddy (中文（中国大陆）)', 'lang': 'zh-CN', 'localService': False},
                    {'name': 'Google 普通话（中国大陆）', 'lang': 'zh-CN'},
                    'Samantha',
                ]
            },
        }
        output = launcher.build_fingerprint_config(raw)
        self.assertEqual(
            output['voices_fp']['voices'],
            [
                {'name': 'Fred', 'lang': 'en-GB', 'default': False},
                {'name': 'Flo (English (United States))', 'lang': 'en-US', 'default': True},
                {'name': 'Eddy (Chinese (China mainland))', 'lang': 'zh-CN', 'localService': False},
                {'name': 'Google 普通话（中国大陆）', 'lang': 'zh-CN'},
                'Samantha',
            ],
        )
        self.assertEqual(output, launcher.build_fingerprint_config(output))
        self.assertEqual(len(raw['voices_fp']['voices']), 6)
        for language in ('zh-CN,en-US', 'fr-FR,en', 'eng'):
            unchanged = launcher.build_fingerprint_config(raw, language=language)
            self.assertEqual(unchanged['voices_fp']['voices'][2]['name'], 'Flo (英语（美国）)')
        raw['platform_fp'] = {'platform': 'Win32'}
        self.assertEqual(launcher.build_fingerprint_config(raw)['voices_fp'], raw['voices_fp'])

    def test_voice_suffixes_match_the_javascript_and_dotnet_catalog(self):
        from locale_map import MACOS_VOICE_LABELS

        path = Path(__file__).resolve().parents[1] / 'packages/js/src/macos-voice-labels.json'
        labels = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual({k: list(v) for k, v in MACOS_VOICE_LABELS.items()}, labels)
        for lang, (chinese, english) in labels.items():
            raw = {'voices_fp': {'voices': [{'lang': lang, 'name': 'Flo' + chinese}]}}
            output = launcher.build_fingerprint_config(raw, language='en-AU')
            self.assertEqual(output['voices_fp']['voices'][0]['name'], 'Flo' + english)

    def _fingerprint(self):
        return {
            'voices_fp': {
                'enabled': True,
                'voices': [
                    {'lang': 'zh-CN', 'default': True},
                    {'lang': 'ja-JP', 'default': False},
                    {'lang': 'en-US', 'default': False},
                ],
            }
        }

    def test_the_voice_of_the_language_becomes_the_default_one(self):
        fingerprint = self._fingerprint()
        launcher.align_voice_language(fingerprint, ['ja-JP', 'ja'])
        voices = fingerprint['voices_fp']['voices']
        self.assertEqual([voice['default'] for voice in voices], [False, True, False])

    def test_the_base_language_is_enough(self):
        # The fallback of the manager compares the language of a voice with the
        # base of a wanted language, so it only reaches a voice that carries no
        # region of its own.
        fingerprint = self._fingerprint()
        fingerprint['voices_fp']['voices'] = [
            {'lang': 'zh-CN', 'default': True},
            {'lang': 'en', 'default': False},
        ]
        launcher.align_voice_language(fingerprint, ['en-GB'])
        voices = fingerprint['voices_fp']['voices']
        self.assertEqual([voice['default'] for voice in voices], [False, True])

    def test_a_voice_with_another_region_of_the_language_is_left_alone(self):
        fingerprint = self._fingerprint()
        launcher.align_voice_language(fingerprint, ['en-GB'])
        voices = fingerprint['voices_fp']['voices']
        self.assertEqual([voice['default'] for voice in voices], [True, False, False])

    def test_a_language_that_is_not_in_the_list_leaves_the_voices_alone(self):
        fingerprint = self._fingerprint()
        launcher.align_voice_language(fingerprint, ['de-DE'])
        voices = fingerprint['voices_fp']['voices']
        self.assertEqual([voice['default'] for voice in voices], [True, False, False])

    def test_nothing_happens_without_voices_or_without_a_language(self):
        launcher.align_voice_language({}, ['ja-JP'])
        fingerprint = self._fingerprint()
        launcher.align_voice_language(fingerprint, [])
        self.assertTrue(fingerprint['voices_fp']['voices'][0]['default'])


class BuildFingerprintConfigTests(unittest.TestCase):
    """The local settings have to reach the kernel as modules."""

    def _raw(self):
        return {
            'canvas_fp': {'enabled': True, 'seed': 'a'},
            'timezone_fp': {'enabled': False, 'timezone': 'Asia/Shanghai'},
            'language_fp': {'enabled': False, 'languages': ['zh-CN']},
            'webrtc_fp': {'enabled': False},
            'user_agent_fp': {'user_agent': 'Mozilla/5.0 test'},
        }

    def test_the_input_is_not_changed(self):
        raw = self._raw()
        launcher.build_fingerprint_config(raw, timezone='Europe/Berlin', language='de-DE')
        self.assertEqual(raw['timezone_fp'], {'enabled': False, 'timezone': 'Asia/Shanghai'})
        self.assertEqual(raw['language_fp'], {'enabled': False, 'languages': ['zh-CN']})

    def test_the_timezone_of_the_environment_reaches_the_kernel(self):
        result = launcher.build_fingerprint_config(self._raw(), timezone='Europe/Berlin')
        self.assertEqual(result['timezone_fp'], {'enabled': True, 'timezone': 'Europe/Berlin'})

    def test_a_fingerprint_without_a_timezone_module_keeps_none(self):
        raw = self._raw()
        raw.pop('timezone_fp')
        result = launcher.build_fingerprint_config(raw, timezone='Europe/Berlin')
        self.assertNotIn('timezone_fp', result)

    def test_the_languages_of_the_environment_reach_the_kernel(self):
        result = launcher.build_fingerprint_config(self._raw(), language='de-DE, de')
        self.assertEqual(
            result['language_fp'],
            {'enabled': True, 'languages': ['de-DE', 'de'], 'accept_language': 'de-DE,de'},
        )

    def test_the_language_module_is_added_when_the_fingerprint_has_none(self):
        raw = self._raw()
        raw.pop('language_fp')
        result = launcher.build_fingerprint_config(raw, language='ja-JP')
        self.assertEqual(result['language_fp']['languages'], ['ja-JP'])

    def test_the_cdp_switch_follows_the_argument(self):
        self.assertTrue(launcher.build_fingerprint_config(self._raw())['cdp_fp']['enabled'])
        self.assertFalse(
            launcher.build_fingerprint_config(self._raw(), cdp_anti_detection=False)['cdp_fp'][
                'enabled'
            ]
        )

    def test_the_position_of_the_environment_reaches_the_kernel(self):
        result = launcher.build_fingerprint_config(
            self._raw(), geo={'latitude': 52.52, 'longitude': 13.4, 'ip': '203.0.113.9'}
        )
        self.assertEqual(
            result['geolocation_fp'],
            {
                'enabled': True,
                'mode': 'custom',
                'latitude': 52.52,
                'longitude': 13.4,
                'accuracy': 50,
            },
        )

    def test_the_cookies_of_the_environment_reach_the_kernel(self):
        cookies = [{'name': 'a', 'value': 'b'}]
        result = launcher.build_fingerprint_config(self._raw(), cookies=cookies)
        self.assertEqual(result['cookie_fp'], {'enabled': True, 'cookies': cookies})

    def test_webrtc_masks_the_exit_address(self):
        result = launcher.build_fingerprint_config(
            self._raw(), geo={'latitude': 1, 'longitude': 2, 'ip': '203.0.113.9'}
        )
        self.assertEqual(
            result['webrtc_fp'], {'enabled': True, 'mode': 'mask', 'ip': '203.0.113.9'}
        )

    def test_webrtc_blocks_when_the_user_hides_the_address(self):
        result = launcher.build_fingerprint_config(
            self._raw(), geo={'latitude': 1, 'longitude': 2, 'ip': '203.0.113.9'}, webrtc='hide'
        )
        self.assertEqual(result['webrtc_fp'], {'enabled': True, 'mode': 'block', 'ip': ''})

    def test_webrtc_blocks_without_a_proxy(self):
        result = launcher.build_fingerprint_config(self._raw())
        self.assertEqual(result['webrtc_fp'], {'enabled': True, 'mode': 'block', 'ip': ''})

    def test_a_policy_keeps_its_own_values(self):
        policy = {
            'platform': 'linux',
            'timezone': {'mode': 'manual', 'value': 'Asia/Tokyo'},
            'languages': {'mode': 'manual', 'value': ['ja-JP']},
            'seed': 'abc',
        }
        result = launcher.build_fingerprint_config(policy)
        self.assertEqual(result['platform'], 'linux')
        self.assertEqual(result['seed'], 'abc')
        self.assertEqual(result['timezone_fp'], {'enabled': True, 'timezone': 'Asia/Tokyo'})
        self.assertEqual(result['language_fp']['languages'], ['ja-JP'])

    def test_a_value_that_is_not_an_object_is_refused(self):
        with self.assertRaises(launcher.FingerprintError):
            launcher.build_fingerprint_config(['not', 'a', 'dict'])


class MarkerTests(unittest.TestCase):
    """The values a page has to show before the fingerprint counts as applied."""

    def test_the_wanted_values_come_from_the_environment(self):
        wanted = launcher.fingerprint_markers(
            timezone='Europe/Berlin',
            language='de-DE,de',
            fingerprint={'user_agent_fp': {'user_agent': 'Mozilla/5.0 test'}},
        )
        self.assertEqual(wanted['language'], 'de-DE')
        self.assertEqual(wanted['timezone'], 'Europe/Berlin')
        self.assertEqual(wanted['user_agent'], 'Mozilla/5.0 test')

    def test_a_fingerprint_without_a_user_agent_asks_for_none(self):
        wanted = launcher.fingerprint_markers(timezone='Europe/Berlin', language='de-DE')
        self.assertNotIn('user_agent', wanted)

    def test_a_set_of_modules_expects_the_user_agent_to_change(self):
        raw = {name: {'enabled': True} for name in launcher.FINGERPRINT_CORE_MODULES}
        self.assertTrue(launcher.fingerprint_markers(fingerprint=raw)['modules'])

    def test_a_template_snapshot_does_not_expect_the_user_agent_to_change(self):
        policy = {'platform': 'linux', 'timezone': {'mode': 'manual', 'value': 'Asia/Tokyo'}}
        self.assertFalse(launcher.fingerprint_markers(fingerprint=policy)['modules'])
        self.assertFalse(launcher.fingerprint_markers()['modules'])

    def test_a_page_that_could_not_be_read_is_not_a_page_of_the_environment(self):
        self.assertFalse(launcher.fingerprint_in_place({'timezone': 'Europe/Berlin'}, {}))
        self.assertFalse(launcher.fingerprint_in_place({'timezone': 'Europe/Berlin'}, None))

    def test_a_headless_user_agent_is_never_accepted_when_modules_are_expected(self):
        seen = {
            'language': 'de-DE',
            'timezone': 'Europe/Berlin',
            'user_agent': 'Mozilla/5.0 HeadlessChrome/154.0.0.0',
        }
        wanted = {'language': 'de-DE', 'timezone': 'Europe/Berlin', 'modules': True}
        self.assertFalse(launcher.fingerprint_in_place(wanted, seen))

    def test_a_headless_user_agent_is_accepted_for_a_template_snapshot(self):
        seen = {
            'language': 'de-DE',
            'timezone': 'Europe/Berlin',
            'user_agent': 'Mozilla/5.0 HeadlessChrome/154.0.0.0',
        }
        wanted = {'language': 'de-DE', 'timezone': 'Europe/Berlin', 'modules': False}
        self.assertTrue(launcher.fingerprint_in_place(wanted, seen))

    def test_the_timezone_has_to_be_the_one_of_the_environment(self):
        wanted = {'timezone': 'Europe/Berlin'}
        self.assertTrue(
            launcher.fingerprint_in_place(
                wanted, {'timezone': 'Europe/Berlin', 'user_agent': 'Chrome'}
            )
        )
        self.assertFalse(
            launcher.fingerprint_in_place(
                wanted, {'timezone': 'Asia/Shanghai', 'user_agent': 'Chrome'}
            )
        )

    def test_the_language_only_has_to_start_with_the_same_base(self):
        wanted = {'language': 'de-DE'}
        self.assertTrue(
            launcher.fingerprint_in_place(wanted, {'language': 'de-AT', 'user_agent': 'Chrome'})
        )
        self.assertFalse(
            launcher.fingerprint_in_place(wanted, {'language': 'fr-FR', 'user_agent': 'Chrome'})
        )

    def test_the_user_agent_has_to_be_the_one_of_the_fingerprint(self):
        wanted = {'user_agent': 'Mozilla/5.0 test'}
        self.assertTrue(launcher.fingerprint_in_place(wanted, {'user_agent': 'Mozilla/5.0 test'}))
        self.assertFalse(launcher.fingerprint_in_place(wanted, {'user_agent': 'Mozilla/5.0 other'}))


class ProfileLanguageTests(unittest.TestCase):
    """The browser asks for the document itself, before the kernel has a say."""

    def test_the_language_is_written_into_the_settings_of_the_profile(self):
        with tempfile.TemporaryDirectory() as folder:
            path = launcher.write_profile_language(folder, 'de-DE,de')
            self.assertEqual(path, Path(folder) / 'Default' / 'Preferences')
            settings = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(settings['intl']['accept_languages'], 'de-DE,de')
            self.assertEqual(settings['intl']['selected_languages'], 'de-DE,de')

    def test_the_other_settings_of_the_profile_are_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'Default' / 'Preferences'
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({'intl': {'other': 1}, 'keep': True}), encoding='utf-8')
            launcher.write_profile_language(folder, 'ja-JP')
            settings = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(settings['intl']['other'], 1)
            self.assertTrue(settings['keep'])

    def test_nothing_is_written_without_a_language(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(launcher.write_profile_language(folder, ''))
            self.assertFalse((Path(folder) / 'Default' / 'Preferences').exists())


class CommandTests(unittest.TestCase):
    """The command line the kernel is started with."""

    def _command(self, **overrides):
        arguments = dict(
            fingerprint_config_path='/tmp/fingerprint_config.json',
            worker_id=1,
            headless=True,
            proxy='',
            no_sandbox=True,
            debug=False,
            extra_args=(),
        )
        arguments.update(overrides)
        return launcher._build_command('/kernel/chrome', 1234, '/tmp/profile', **arguments)

    def test_the_key_and_the_fingerprint_reach_the_kernel(self):
        command = self._command()
        self.assertIn('--fingerprint-config=/tmp/fingerprint_config.json', command)
        self.assertEqual(launcher._kernel_env('KEY')[launcher.ENV_API_KEY], 'KEY')

    def test_the_key_is_nowhere_on_the_command_line(self):
        command = self._command()
        self.assertFalse([argument for argument in command if 'r0-api-key' in argument])
        self.assertFalse([argument for argument in command if 'KEY' in argument])

    def test_the_debugging_port_stays_on_this_machine(self):
        command = self._command()
        self.assertIn('--remote-debugging-port=1234', command)
        self.assertIn('--remote-debugging-address=127.0.0.1', command)

    def test_the_profile_is_the_one_of_the_launch(self):
        command = self._command()
        self.assertIn('--user-data-dir=/tmp/profile', command)
        self.assertIn('--no-first-run', command)
        self.assertIn('--no-default-browser-check', command)

    def test_a_headless_launch_asks_for_the_new_headless_mode(self):
        self.assertIn('--headless=new', self._command())
        self.assertNotIn('--headless=new', self._command(headless=False))

    def test_the_worker_number_is_only_written_when_there_is_one(self):
        self.assertIn('--worker-id=1', self._command())
        self.assertNotIn('--worker-id=1', self._command(worker_id=0))

    def test_the_proxy_is_only_written_when_there_is_one(self):
        self.assertNotIn('--proxy-server=127.0.0.1:9', self._command())
        self.assertIn('--proxy-server=127.0.0.1:9', self._command(proxy='127.0.0.1:9'))

    def test_the_verbose_logging_is_only_asked_for_in_debug(self):
        self.assertNotIn('--v=1', self._command())
        self.assertIn('--v=1', self._command(debug=True))

    def test_the_sandbox_is_only_kept_when_it_is_asked_for(self):
        self.assertIn('--no-sandbox', self._command())
        self.assertNotIn('--no-sandbox', self._command(no_sandbox=False))

    def test_the_extra_arguments_are_appended(self):
        command = self._command(extra_args=['--window-size=1280,720'])
        self.assertEqual(command[-1], '--window-size=1280,720')

    def test_a_key_that_is_missing_is_not_written(self):
        self.assertNotIn(launcher.ENV_API_KEY, launcher._kernel_env(''))

    def test_no_service_endpoint_can_be_passed_to_the_kernel(self):
        with patch.dict('os.environ', {'R0_REGION': 'global', 'R0_CLOUD_API': ''}):
            self.assertEqual(self._command(), self._command(api_base='https://api.r0browser.dev'))
            self.assertNotIn('r0-api-base', ' '.join(self._command()))
            with self.assertRaisesRegex(ValueError, 'R0_REGION'):
                self._command(api_base='https://example.test')
        with self.assertRaisesRegex(ValueError, 'r0-api-base'):
            self._command(extra_args=['--r0-api-base=https://example.test'])

    def test_the_debugging_address_is_written_the_way_the_manager_writes_it(self):
        # The kernel binds the loopback interface whatever it is told, so this
        # only records what the command line asks for.
        self.assertIn('--remote-debugging-address=0.0.0.0', self._command(cdp_host='0.0.0.0'))
        self.assertIn('--remote-debugging-address=127.0.0.1', self._command(cdp_host=''))


class ProxyTests(unittest.TestCase):
    def test_a_bare_address_becomes_an_http_proxy(self):
        self.assertEqual(launcher._normalize_proxy('127.0.0.1:1080'), 'http://127.0.0.1:1080')

    def test_a_scheme_is_kept(self):
        self.assertEqual(
            launcher._normalize_proxy('socks5://127.0.0.1:1080'), 'socks5://127.0.0.1:1080'
        )

    def test_nothing_stays_nothing(self):
        self.assertEqual(launcher._normalize_proxy(None), '')
        self.assertEqual(launcher._normalize_proxy('   '), '')


class ResolveFingerprintTests(unittest.TestCase):
    """Where a fingerprint comes from when the caller does not bring one."""

    def test_a_dict_is_taken_as_it_is(self):
        raw = {'canvas_fp': {'enabled': True}}
        result, source = launcher.resolve_fingerprint(raw)
        self.assertEqual(result, raw)
        self.assertIsNot(result, raw)
        self.assertEqual(source, 'argument')

    def test_a_file_is_read(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'fingerprint.json'
            path.write_text(json.dumps({'canvas_fp': {'enabled': True}}), encoding='utf-8')
            result, source = launcher.resolve_fingerprint(str(path))
            self.assertEqual(result, {'canvas_fp': {'enabled': True}})
            self.assertEqual(source, 'file:%s' % path)

    def test_a_file_that_cannot_be_read_is_reported(self):
        with self.assertRaises(launcher.FingerprintError):
            launcher.resolve_fingerprint('/does/not/exist.json')

    def test_a_platform_without_a_generator_takes_the_snapshot_of_its_template(self):
        raw, source = launcher.resolve_fingerprint(
            None, platform='linux', timezone='Asia/Tokyo', language='ja-JP', seed='abc'
        )
        self.assertEqual(source, 'template:linux')
        self.assertEqual(raw['platform'], 'linux')
        self.assertEqual(raw['timezone'], {'mode': 'manual', 'value': 'Asia/Tokyo'})
        self.assertEqual(raw['languages'], {'mode': 'manual', 'value': ['ja-JP']})
        self.assertEqual(raw['seed'], 'abc')

    def test_a_seed_is_made_when_the_caller_brings_none(self):
        raw, _ = launcher.resolve_fingerprint(None, platform='linux')
        self.assertTrue(raw['seed'])

    def test_an_unknown_platform_is_refused(self):
        with self.assertRaises(launcher.FingerprintError):
            launcher.resolve_fingerprint(None, platform='plan9')

    def test_a_desktop_fingerprint_needs_the_cloud(self):
        with self.assertRaises(launcher.FingerprintError):
            launcher.resolve_fingerprint(None, platform='windows', cloud=False)

    def test_a_linux_host_asks_for_a_sampled_fingerprint(self):
        # Windows and macOS use their own sampled platform; Linux defaults to macOS.
        with patch.object(launcher.sys, 'platform', 'win32'):
            self.assertEqual(launcher.default_fingerprint_platform(), 'windows')
        with patch.object(launcher.sys, 'platform', 'darwin'):
            self.assertEqual(launcher.default_fingerprint_platform(), 'macos')
        with patch.object(launcher.sys, 'platform', 'linux'):
            self.assertEqual(launcher.default_fingerprint_platform(), 'macos')

    def test_macos_maps_to_cloud_arch_platform(self):
        self.assertEqual(
            launcher._cloud_sampled_platform('macos', host_platform='linux', machine='x86_64'),
            'macos-arm64',
        )
        self.assertEqual(
            launcher._cloud_sampled_platform('macos', host_platform='darwin', machine='arm64'),
            'macos-arm64',
        )
        self.assertEqual(
            launcher._cloud_sampled_platform('macos', host_platform='darwin', machine='x86_64'),
            'macos-intel',
        )
        self.assertEqual(launcher._cloud_sampled_platform('windows'), 'windows')
        self.assertEqual(launcher._cloud_sampled_platform('macos-intel'), 'macos-intel')


class InstalledKernelTests(unittest.TestCase):
    """The kernels that are already on the machine."""

    def test_only_four_part_versions_with_an_executable_are_found(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            good = root / 'chrome_154' / '154.0.8033.0'
            good.mkdir(parents=True)
            executable = good / platform_compat.kernel_executable_relative()
            # On macOS the binary lives inside the application bundle, so the
            # folders above it have to exist as well.
            executable.parent.mkdir(parents=True, exist_ok=True)
            executable.write_bytes(b'x')
            (root / 'chrome_154' / 'not-a-version').mkdir()
            (root / 'chrome_154' / '153.0.1.2').mkdir()
            original = launcher._modules
            launcher._modules = lambda: modules()
            try:
                found = launcher._installed_kernels(root)
            finally:
                launcher._modules = original
            self.assertEqual([version for version, _ in found], ['154.0.8033.0'])

    def test_the_newest_version_wins(self):
        self.assertGreater(
            launcher._version_key('154.0.8033.0'), launcher._version_key('153.9.9.9')
        )
        self.assertEqual(launcher._version_key('nonsense'), (0,))


class ErrorTests(unittest.TestCase):
    def test_every_error_of_the_launcher_is_one_error(self):
        for name in ('KernelNotFoundError', 'ApiKeyError', 'FingerprintError', 'LaunchError'):
            self.assertTrue(issubclass(getattr(launcher, name), launcher.R0BrowserError), name)

    def test_the_public_names_are_exported(self):
        for name in launcher.__all__:
            self.assertTrue(hasattr(launcher, name), name)

    def test_the_package_exports_the_launcher_lazily(self):
        import r0browser

        self.assertTrue(callable(r0browser.launch))
        self.assertTrue(issubclass(r0browser.FingerprintError, r0browser.R0BrowserError))


class FakeInstance:
    def __init__(self):
        self.stopped = 0

    def stop(self):
        self.stopped += 1


class FakeAsyncInstance:
    def __init__(self):
        self.stopped = 0

    async def stop(self):
        self.stopped += 1


class PlaywrightSlotTests(unittest.TestCase):
    """The instances are kept per thread and per loop, never shared."""

    def setUp(self):
        self.saved = dict(launcher._SYNC_PLAYWRIGHT)
        launcher._SYNC_PLAYWRIGHT.clear()
        self.addCleanup(self._restore)

    def _restore(self):
        launcher._SYNC_PLAYWRIGHT.clear()
        launcher._SYNC_PLAYWRIGHT.update(self.saved)

    def test_a_thread_that_never_opened_a_browser_releases_nothing(self):
        launcher._release_sync_playwright(4242)

    def test_the_last_browser_of_a_thread_stops_the_instance(self):
        instance = FakeInstance()
        key = threading.get_ident()
        launcher._SYNC_PLAYWRIGHT[key] = {'instance': instance, 'refs': 2}

        launcher._release_sync_playwright(key)
        self.assertEqual(instance.stopped, 0)

        launcher._release_sync_playwright(key)
        self.assertEqual(instance.stopped, 1)
        self.assertNotIn(key, launcher._SYNC_PLAYWRIGHT)

    def test_a_release_from_another_thread_leaves_the_instance_alone(self):
        instance = FakeInstance()
        key = threading.get_ident() + 1
        launcher._SYNC_PLAYWRIGHT[key] = {'instance': instance, 'refs': 1}

        launcher._release_sync_playwright(key)
        self.assertEqual(instance.stopped, 0)
        self.assertEqual(launcher._SYNC_PLAYWRIGHT[key]['refs'], 0)
        self.assertIs(launcher._SYNC_PLAYWRIGHT[key]['instance'], instance)

    def test_every_thread_gets_its_own_instance(self):
        started = []

        class FakeContext:
            def start(self):
                instance = FakeInstance()
                started.append(instance)
                return instance

        fake = types.ModuleType('playwright.sync_api')
        fake.sync_playwright = FakeContext
        saved = sys.modules.get('playwright.sync_api')
        sys.modules['playwright.sync_api'] = fake
        self.addCleanup(
            lambda: (
                sys.modules.__setitem__('playwright.sync_api', saved)
                if saved is not None
                else sys.modules.pop('playwright.sync_api', None)
            )
        )

        first, first_key = launcher._acquire_sync_playwright()
        second, second_key = launcher._acquire_sync_playwright()
        self.assertIs(first, second)
        self.assertEqual(first_key, second_key)

        result = {}

        def other_thread():
            result['instance'], result['key'] = launcher._acquire_sync_playwright()

        thread = threading.Thread(target=other_thread)
        thread.start()
        thread.join()

        self.assertIsNot(result['instance'], first)
        self.assertNotEqual(result['key'], first_key)
        self.assertEqual(len(started), 2)

    def test_the_last_browser_of_a_loop_stops_the_instance(self):
        instance = FakeAsyncInstance()

        async def run():
            key = id(asyncio.get_running_loop())
            launcher._ASYNC_PLAYWRIGHT[key] = {'instance': instance, 'refs': 1}
            await launcher._release_async_playwright(key)
            return key

        key = asyncio.run(run())
        self.assertEqual(instance.stopped, 1)
        self.assertNotIn(key, launcher._ASYNC_PLAYWRIGHT)

    def test_a_loop_that_is_gone_cannot_stop_the_instance(self):
        instance = FakeAsyncInstance()
        launcher._ASYNC_PLAYWRIGHT[987654] = {'instance': instance, 'refs': 1}

        asyncio.run(launcher._release_async_playwright(987654))
        self.assertEqual(instance.stopped, 0)


class AsyncSignatureTests(unittest.TestCase):
    """``launch_async`` takes a mapping, so its defaults cannot drift."""

    def test_the_defaults_cover_everything_the_launch_needs(self):
        required = {
            name
            for name, parameter in inspect.signature(launcher._prepare).parameters.items()
            if parameter.kind is parameter.KEYWORD_ONLY and parameter.default is parameter.empty
        }
        self.assertEqual(required - set(launcher.LAUNCH_DEFAULTS), set())

    def test_the_defaults_name_nothing_the_launch_does_not_take(self):
        accepted = set(inspect.signature(launcher._prepare).parameters)
        self.assertEqual(set(launcher.LAUNCH_DEFAULTS) - accepted, set())

    def test_the_defaults_are_the_ones_of_launch(self):
        parameters = inspect.signature(launcher.launch).parameters
        for name, value in launcher.LAUNCH_DEFAULTS.items():
            self.assertEqual(parameters[name].default, value, name)

    def test_the_cdp_address_and_port_are_accepted_by_launch(self):
        parameters = inspect.signature(launcher.launch).parameters
        self.assertIn('cdp_host', parameters)
        self.assertIn('cdp_port', parameters)
        self.assertIsNone(parameters['cdp_host'].default)
        self.assertIsNone(parameters['cdp_port'].default)

    def test_an_unknown_argument_is_refused_before_anything_is_started(self):
        with self.assertRaises(TypeError) as caught:
            asyncio.run(launcher.launch_async(nonsense=1))
        self.assertIn('nonsense', str(caught.exception))


class CloudLoginTests(unittest.TestCase):
    """Signing in keeps its tokens away from the account of the machine."""

    def setUp(self):
        self.saved = dict(launcher._MODULES)
        launcher._MODULES.clear()
        self.addCleanup(self._restore)

    def _restore(self):
        launcher._MODULES.clear()
        launcher._MODULES.update(self.saved)

    def _install_fake_modules(self, account_class):
        launcher._MODULES['platform_compat'] = types.SimpleNamespace(
            DATA=Path.cwd(), crypt=lambda *args, **kwargs: ''
        )
        launcher._MODULES['cloud'] = types.SimpleNamespace(CloudAccount=account_class)
        launcher._MODULES['package'] = None

    def test_a_login_without_credentials_is_refused_before_anything_is_asked(self):
        with self.assertRaises(launcher.ApiKeyError) as caught:
            launcher.cloud_login()
        self.assertIn(launcher.ENV_EMAIL, str(caught.exception))

    def test_a_login_uses_a_directory_of_its_own(self):
        seen = {}

        class FakeAccount:
            def __init__(self, data_dir, crypt, online_only=False, settings_root=None):
                seen['dir'] = Path(data_dir)
                seen['online_only'] = online_only

            def login(self, body):
                seen['body'] = body
                return {'signed_in': True}

        self._install_fake_modules(FakeAccount)
        with tempfile.TemporaryDirectory() as directory:
            account = launcher.cloud_login('a@example.test', 'secret', account_dir=directory)
            self.assertIsInstance(account, FakeAccount)
            self.assertEqual(seen['dir'], Path(directory))
            self.assertTrue(seen['online_only'])
            self.assertEqual(seen['body'], {'email': 'a@example.test', 'password': 'secret'})

    def test_a_login_that_the_service_refuses_is_an_api_key_error(self):
        class FakeAccount:
            def __init__(self, *args, **kwargs):
                pass

            def login(self, body):
                raise ValueError('账号或密码错误')

        self._install_fake_modules(FakeAccount)
        with self.assertRaises(launcher.ApiKeyError) as caught:
            launcher.cloud_login('a@example.test', 'wrong')
        self.assertIn('账号或密码错误', str(caught.exception))

    def test_a_key_is_taken_from_the_account_that_was_passed_in(self):
        class FakeAccount:
            def browser_api_key(self):
                return 'KEY-FROM-ACCOUNT'

        key, source = launcher.resolve_api_key(account=FakeAccount())
        self.assertEqual((key, source), ('KEY-FROM-ACCOUNT', 'account'))

    def test_an_argument_still_wins_over_the_account(self):
        class FakeAccount:
            def browser_api_key(self):
                raise AssertionError('the account must not be asked')

        key, source = launcher.resolve_api_key('KEY-FROM-ARGUMENT', account=FakeAccount())
        self.assertEqual((key, source), ('KEY-FROM-ARGUMENT', 'argument'))

    def test_an_account_without_a_key_is_an_api_key_error(self):
        class FakeAccount:
            def browser_api_key(self):
                raise ValueError('请先登录')

        with self.assertRaises(launcher.ApiKeyError):
            launcher.resolve_api_key(account=FakeAccount())


if __name__ == '__main__':
    unittest.main()
