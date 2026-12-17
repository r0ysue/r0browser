"""Regression tests for the fingerprint platform of a new environment.

The server generates the complete Chromium fingerprint for Windows only. Every
other platform takes the snapshot of its own template, and the browser kernel
derives the fingerprint from the seed itself. The client used to ask the
Windows generator for every platform, so selecting the macOS Intel template
failed with "当前指纹生成器仅支持 windows".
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
_DATA_DIRECTORY = tempfile.mkdtemp(prefix='r0browser-fingerprint-test-')
os.environ['CLEARCOTE_MANAGER_DATA'] = _DATA_DIRECTORY

import cloud  # noqa: E402
import platform_compat  # noqa: E402
import server  # noqa: E402
from platform_compat import crypt  # noqa: E402

# The data root is bound when its module is imported. A module that was
# imported earlier still holds the user directory, so the test directory is
# pointed at here as well. Without it the test would write its fingerprint
# files into the real service directory.
platform_compat.DATA = Path(_DATA_DIRECTORY)
platform_compat.DATA_OVERRIDE = _DATA_DIRECTORY
server.DATA = Path(_DATA_DIRECTORY)
server.DB = Path(_DATA_DIRECTORY) / 'manager.sqlite3'

TEMPLATE_ID = '00000000-0000-0000-0000-000000000027'

MACOS_TEMPLATE = {
    'mode': 'smart',
    'platform': 'macos',
    'architecture': 'intel',
    'timezone': {'mode': 'manual', 'value': 'Asia/Shanghai'},
    'languages': {'mode': 'manual', 'value': ['zh-CN', 'zh', 'en-US', 'en']},
}

WINDOWS_CONFIG = {
    'canvas_fp': {'enabled': True, 'seed': '1'},
    'webgl_fp': {'enabled': True, 'seed': '2'},
    'gpu_fp': {'enabled': True},
    'audio_fp': {'enabled': True, 'seed': '3'},
    'useragent_fp': {'enabled': True, 'ua_full_version': '154.0.8033.0'},
    'screen_fp': {'enabled': True, 'width': 1920, 'height': 1080},
    'webgpu_fp': {'enabled': True, 'seed': '4'},
    'timezone_fp': {'enabled': True, 'timezone': 'Asia/Shanghai'},
    'language_fp': {'enabled': True, 'languages': ['zh-CN', 'zh', 'en-US', 'en']},
}


class KernelStub:
    """The kernel manager is not started inside a test."""

    def current_version(self):
        return '154.0.8033.0'


class ReserveRequestTest(unittest.TestCase):
    """The reservation body tells the server which way the fingerprint is made."""

    def _reserve(self, platform):
        account = cloud.CloudAccount(Path(_DATA_DIRECTORY), crypt, online_only=True)
        captured = {}

        def fake_authenticated(path, body=None, **kwargs):
            captured['path'] = path
            captured['body'] = body
            return {'fingerprint_config': {}, 'config_schema': 1}

        account.ensure_device = lambda: None
        account.authenticated = fake_authenticated
        config = {
            'name': 'probe',
            'group': '未分组',
            'tags': '',
            'note': '',
            'fingerprint': '0123456789abcdef0123456789abcdef',
            'fingerprint_template_id': TEMPLATE_ID,
            'platform': platform,
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN,zh,en-US,en',
            'url': 'https://www.browserscan.net/',
            'proxy_server': '',
            'proxy_username': '',
            'proxy_secret': '',
        }
        account.profile_reserve('11111111-1111-1111-1111-111111111111', config, '154.0.8033.0')
        return captured

    def test_windows_asks_the_generator(self):
        captured = self._reserve('windows')
        body = captured['body']
        self.assertIn('fingerprint_generation', body)
        self.assertNotIn('fingerprint_config', body)
        self.assertEqual('windows', body['fingerprint_generation']['platform'])
        self.assertEqual('154.0.8033.0', body['fingerprint_generation']['kernel_version'])
        self.assertEqual(
            '0123456789abcdef0123456789abcdef',
            body['fingerprint_generation']['master_seed'],
        )

    def test_macos_takes_the_template_snapshot(self):
        captured = self._reserve('macos')
        body = captured['body']
        self.assertNotIn('fingerprint_generation', body)
        self.assertEqual(TEMPLATE_ID, body['fingerprint_template_id'])
        policy = body['fingerprint_config']
        self.assertEqual('macos', policy['platform'])
        self.assertEqual('0123456789abcdef0123456789abcdef', policy['seed'])
        # The policy keeps the shape of the template, so the kernel reads it.
        self.assertEqual({'mode': 'manual', 'value': 'Asia/Shanghai'}, policy['timezone'])
        self.assertEqual(
            {'mode': 'manual', 'value': ['zh-CN', 'zh', 'en-US', 'en']},
            policy['languages'],
        )

    def test_the_other_platforms_take_the_snapshot_too(self):
        for platform in ('linux', 'android'):
            with self.subTest(platform=platform):
                captured = self._reserve(platform)
                body = captured['body']
                self.assertNotIn('fingerprint_generation', body)
                self.assertEqual(platform, body['fingerprint_config']['platform'])


class FingerprintConfigTest(unittest.TestCase):
    """A snapshot and a generated configuration are both valid."""

    def test_a_generated_configuration_is_not_a_policy(self):
        self.assertIsNone(server.fingerprint_policy(WINDOWS_CONFIG))

    def test_a_template_snapshot_is_a_policy(self):
        self.assertEqual(MACOS_TEMPLATE, server.fingerprint_policy(MACOS_TEMPLATE))

    def test_both_shapes_are_accepted(self):
        self.assertEqual(WINDOWS_CONFIG, server.normalize_fingerprint_config(WINDOWS_CONFIG))
        self.assertEqual(MACOS_TEMPLATE, server.normalize_fingerprint_config(MACOS_TEMPLATE))

    def test_a_broken_configuration_is_refused(self):
        with self.assertRaises(ValueError):
            server.normalize_fingerprint_config({'mode': 'smart'})


class PolicyModulesTest(unittest.TestCase):
    """The kernel only reads the time zone and the languages as modules."""

    def test_the_policy_becomes_modules(self):
        modules = server.fingerprint_modules_from_policy(MACOS_TEMPLATE)
        self.assertEqual(
            {'enabled': True, 'timezone': 'Asia/Shanghai'},
            modules['timezone_fp'],
        )
        self.assertEqual(
            {
                'enabled': True,
                'languages': ['zh-CN', 'zh', 'en-US', 'en'],
                'accept_language': 'zh-CN,zh,en-US,en',
            },
            modules['language_fp'],
        )

    def test_a_policy_without_a_time_zone_stays_empty(self):
        modules = server.fingerprint_modules_from_policy({'platform': 'linux'})
        self.assertEqual({}, modules)

    def test_an_empty_language_list_is_dropped(self):
        modules = server.fingerprint_modules_from_policy(
            {'platform': 'linux', 'languages': {'mode': 'manual', 'value': []}}
        )
        self.assertNotIn('language_fp', modules)

    def test_a_generated_configuration_is_left_alone(self):
        self.assertEqual({}, server.fingerprint_modules_from_policy(WINDOWS_CONFIG))


class ApplyReservedTest(unittest.TestCase):
    def test_the_time_zone_and_languages_come_from_the_policy(self):
        config = {
            'timezone': 'UTC',
            'language': 'en-US',
            'fingerprint': '0123456789abcdef0123456789abcdef',
        }
        reserved = {
            'fingerprint_config': dict(MACOS_TEMPLATE),
            'config_schema': 1,
            'fingerprint_template_id': TEMPLATE_ID,
        }
        applied = server.apply_reserved_fingerprint(config, reserved)
        self.assertEqual('Asia/Shanghai', applied['timezone'])
        self.assertEqual('zh-CN,zh,en-US,en', applied['language'])
        self.assertEqual(1, applied['fingerprint_config_schema'])
        self.assertEqual(TEMPLATE_ID, applied['fingerprint_template_id'])

    def test_the_snapshot_carries_the_modules_to_the_kernel(self):
        config = {
            'timezone': 'UTC',
            'language': 'en-US',
            'fingerprint': '0123456789abcdef0123456789abcdef',
        }
        reserved = {
            'fingerprint_config': dict(MACOS_TEMPLATE),
            'config_schema': 1,
        }
        applied = server.apply_reserved_fingerprint(config, reserved)
        fingerprint = applied['fingerprint_config']
        # The kernel looks for the modules, so they have to be in the file.
        self.assertEqual(
            {'enabled': True, 'timezone': 'Asia/Shanghai'},
            fingerprint['timezone_fp'],
        )
        self.assertEqual(
            ['zh-CN', 'zh', 'en-US', 'en'],
            fingerprint['language_fp']['languages'],
        )
        # The rest of the snapshot stays as it is.
        self.assertEqual('smart', fingerprint['mode'])
        self.assertEqual('macos', fingerprint['platform'])
        self.assertEqual('intel', fingerprint['architecture'])

    def test_the_generated_modules_win_on_windows(self):
        config = {
            'timezone': 'UTC',
            'language': 'en-US',
            'fingerprint': '0123456789abcdef0123456789abcdef',
        }
        reserved = {
            'fingerprint_config': WINDOWS_CONFIG,
            'config_schema': 2,
            'fingerprint_generator_version': 'chromium-fingerprint-v1',
            'fingerprint_master_seed': 'abcdef0123456789abcdef0123456789',
        }
        applied = server.apply_reserved_fingerprint(config, reserved)
        self.assertEqual('Asia/Shanghai', applied['timezone'])
        self.assertEqual('zh-CN,zh,en-US,en', applied['language'])
        self.assertEqual('abcdef0123456789abcdef0123456789', applied['fingerprint'])
        # The generated modules are written as they came.
        self.assertEqual(WINDOWS_CONFIG, applied['fingerprint_config'])


class BrowserArgumentsTest(unittest.TestCase):
    def test_a_snapshot_is_handed_to_the_kernel_as_a_file(self):
        config = {
            'fingerprint': '0123456789abcdef0123456789abcdef',
            'platform': 'macos',
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN,zh,en-US,en',
            'fingerprint_config': MACOS_TEMPLATE,
        }
        arguments = server.environment_browser_args('probe', config, 12345)
        self.assertTrue(
            any(value.startswith('--fingerprint-config=') for value in arguments),
            arguments,
        )
        self.assertFalse(any(value.startswith('--fingerprint=') for value in arguments))

    def test_an_environment_without_a_configuration_keeps_the_seed_switches(self):
        config = {
            'fingerprint': '0123456789abcdef0123456789abcdef',
            'platform': 'macos',
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN,zh,en-US,en',
        }
        arguments = server.environment_browser_args('probe', config, 12345)
        self.assertIn('--fingerprint=0123456789abcdef0123456789abcdef', arguments)
        self.assertIn('--fingerprint-platform=macos', arguments)

    def test_the_file_for_the_kernel_carries_the_modules(self):
        config = {
            'fingerprint': '0123456789abcdef0123456789abcdef',
            'platform': 'macos',
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN,zh,en-US,en',
            'fingerprint_config': dict(MACOS_TEMPLATE),
        }
        arguments = server.environment_browser_args('probe-modules', config, 12345)
        path = next(value for value in arguments if value.startswith('--fingerprint-config='))
        written = json.loads(Path(path.split('=', 1)[1]).read_text(encoding='utf-8'))
        self.assertEqual(
            {'enabled': True, 'timezone': 'Asia/Shanghai'},
            written['timezone_fp'],
        )
        self.assertEqual(
            ['zh-CN', 'zh', 'en-US', 'en'],
            written['language_fp']['languages'],
        )


class WorkerNumberTest(unittest.TestCase):
    """The number of the worker is handed to the kernel on its command line."""

    def setUp(self):
        self._kernels = server.kernels
        server.kernels = KernelStub()
        self.addCleanup(lambda: setattr(server, 'kernels', self._kernels))

    def base_config(self, **extra):
        config = {
            'name': 'worker-number',
            'fingerprint': '0123456789abcdef0123456789abcdef',
            'platform': 'windows',
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN,zh,en-US,en',
        }
        config.update(extra)
        return config

    def test_the_number_is_handed_to_the_kernel(self):
        arguments = server.environment_browser_args(
            'probe-worker', self.base_config(worker_id=5), 12345
        )
        self.assertIn('--worker-id=5', arguments)

    def test_without_a_number_the_kernel_keeps_the_one_it_chooses(self):
        arguments = server.environment_browser_args(
            'probe-worker-empty', self.base_config(worker_id=0), 12345
        )
        self.assertFalse(any(value.startswith('--worker-id=') for value in arguments))

    def test_the_user_does_not_fill_the_number_in(self):
        # The number is the place of the environment in the order of the
        # creation, so the manager gives it and the client cannot change it.
        config = server.validate(self.base_config(worker_id='12'))
        self.assertEqual(0, config['worker_id'])
        stored = server.validate(self.base_config(worker_id='12'), {'worker_id': 7})
        self.assertEqual(7, stored['worker_id'])

    def test_a_number_outside_the_range_is_refused(self):
        with self.assertRaises(ValueError):
            server.normalize_worker_id(1000)
        with self.assertRaises(ValueError):
            server.normalize_worker_id(-1)
        with self.assertRaises(ValueError):
            server.normalize_worker_id('abc')

    def test_a_number_of_zero_means_that_the_kernel_chooses_one(self):
        config = server.validate(self.base_config(worker_id=0))
        self.assertEqual(0, config['worker_id'])

    def test_the_manager_offers_the_number(self):
        source = (Path(__file__).with_name('src') / 'main.tsx').read_text(encoding='utf-8')
        self.assertIn('worker_id', source)
        self.assertIn('工作序号', source)
        # The number is not a field that the user fills in.
        self.assertNotIn('留空则由内核自行分配', source)


class EditRebuildTest(unittest.TestCase):
    """A change after the creation has to reach the browser as well.

    The fingerprint of an environment was built once, when it was created.
    A change of the seed or of the languages stayed in the record and never
    reached the browser, because the fingerprint was not built again.
    """

    def setUp(self):
        self._kernels = server.kernels
        server.kernels = KernelStub()
        self.addCleanup(lambda: setattr(server, 'kernels', self._kernels))
        server.init()
        with server.db() as c:
            c.execute('DELETE FROM profiles')
        self.calls = []
        original = server.cloud.fingerprint_generate
        server.cloud.fingerprint_generate = self._generate
        self.addCleanup(lambda: setattr(server.cloud, 'fingerprint_generate', original))

    def _generate(self, config):
        """The answer of the service, with the languages that were asked for."""
        self.calls.append(dict(config))
        languages = [
            value.strip() for value in str(config.get('language') or '').split(',') if value.strip()
        ]
        return {
            'config_schema': 2,
            'fingerprint_generator_version': 'chromium-fingerprint-v1',
            'fingerprint_master_seed': config.get('fingerprint', ''),
            'fingerprint_template_id': config.get('fingerprint_template_id', ''),
            'fingerprint_config': {
                **WINDOWS_CONFIG,
                'language_fp': {
                    'enabled': True,
                    'languages': languages,
                    'accept_language': ','.join(languages),
                },
            },
        }

    def stored_config(self, **extra):
        config = {
            'name': 'edit-probe',
            'group': '未分组',
            'tags': '',
            'note': '',
            'fingerprint': '0123456789abcdef0123456789abcdef',
            'fingerprint_template_id': TEMPLATE_ID,
            'fingerprint_generation_mode': 'stable',
            'fingerprint_config': dict(WINDOWS_CONFIG),
            'platform': 'windows',
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN,zh,en-US,en',
            'url': 'https://www.browserscan.net/',
            'proxy_server': '',
            'proxy_username': '',
            'proxy_secret': '',
            'kernel_version': '154.0.8033.0',
            'worker_id': 1,
        }
        config.update(extra)
        return config

    def store(self, config, pid='edit-probe'):
        with server.db() as c:
            c.execute(
                'INSERT INTO profiles(id,config,created) VALUES(?,?,?)',
                (pid, json.dumps(config), 1.0),
            )
        return pid

    def saved_config(self, pid='edit-probe'):
        with server.db() as c:
            row = c.execute('SELECT config FROM profiles WHERE id=?', (pid,)).fetchone()
        return json.loads(row['config'])

    def test_the_language_of_the_file_follows_the_saved_value(self):
        config = self.stored_config(language='en-US,en')
        path = server.write_fingerprint_config('probe-language', config)
        written = json.loads(Path(path).read_text(encoding='utf-8'))
        self.assertEqual(['en-US', 'en'], written['language_fp']['languages'])
        self.assertEqual('en-US,en', written['language_fp']['accept_language'])

    def test_a_changed_language_builds_the_fingerprint_again(self):
        pid = self.store(self.stored_config())
        server.action(pid, 'edit', {**self.stored_config(), 'language': 'en-US,en'})
        self.assertEqual(1, len(self.calls))
        self.assertEqual(['en-US', 'en'], self.calls[0]['language'].split(','))
        saved = self.saved_config(pid)
        self.assertEqual('en-US,en', saved['language'])
        self.assertEqual(['en-US', 'en'], saved['fingerprint_config']['language_fp']['languages'])

    def test_a_changed_seed_builds_the_fingerprint_again(self):
        pid = self.store(self.stored_config())
        server.action(pid, 'edit', {**self.stored_config(), 'fingerprint': 'fedcba9876543210'})
        self.assertEqual(1, len(self.calls))
        self.assertEqual('fedcba9876543210', self.calls[0]['fingerprint'])
        self.assertEqual('fedcba9876543210', self.saved_config(pid)['fingerprint'])

    def test_a_rename_keeps_the_fingerprint(self):
        pid = self.store(self.stored_config())
        server.action(pid, 'edit', {**self.stored_config(), 'name': 'renamed'})
        self.assertEqual([], self.calls)
        self.assertEqual('renamed', self.saved_config(pid)['name'])

    def test_a_template_snapshot_is_changed_in_place(self):
        # A snapshot carries the seed and the languages itself, so the kernel
        # builds the rest of the fingerprint from it. The service is not asked.
        stored = self.stored_config(
            platform='macos',
            fingerprint_config=dict(MACOS_TEMPLATE),
            language='zh-CN,zh,en-US,en',
        )
        pid = self.store(stored)
        server.action(pid, 'edit', {**stored, 'language': 'en-US,en'})
        self.assertEqual([], self.calls)
        saved = self.saved_config(pid)
        self.assertEqual('en-US,en', saved['language'])
        self.assertEqual(
            {'mode': 'manual', 'value': ['en-US', 'en']},
            saved['fingerprint_config']['languages'],
        )
        self.assertEqual(['en-US', 'en'], saved['fingerprint_config']['language_fp']['languages'])

    def test_the_file_of_the_kernel_carries_the_new_language(self):
        pid = self.store(self.stored_config())
        server.action(pid, 'edit', {**self.stored_config(), 'language': 'en-US,en'})
        path = server.fingerprint_config_path(pid)
        written = json.loads(Path(path).read_text(encoding='utf-8'))
        self.assertEqual(['en-US', 'en'], written['language_fp']['languages'])


if __name__ == '__main__':
    unittest.main()
