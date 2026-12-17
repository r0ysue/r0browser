"""Regression tests for the sampled fingerprint generator.

The server owns two independent generators. The stable one is the default and
keeps its old contract, the sampled one is opt-in and lives behind its own
transactional reservation entry. The manager has to route the request, keep
the capability discovery honest, and never fall back to the stable generator
when the sampled one fails.
"""

import json
import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

MANAGER_DIRECTORY = Path(__file__).resolve().parent
if str(MANAGER_DIRECTORY) not in sys.path:
    sys.path.insert(0, str(MANAGER_DIRECTORY))

# The service keeps its data in the user directory, so the test gets its own.
# The variable is set unconditionally, because another test module can import
# the data module first and cache the real user directory.
_DATA_DIRECTORY = tempfile.mkdtemp(prefix='r0browser-sampled-test-')
os.environ['CLEARCOTE_MANAGER_DATA'] = _DATA_DIRECTORY

import cloud  # noqa: E402
import platform_compat  # noqa: E402
import server  # noqa: E402
from platform_compat import crypt  # noqa: E402

# The data root is bound when its module is imported. A module that was
# imported earlier still holds the user directory, so the test directory is
# pointed at here as well. Without it the test would write its environments
# into the real service database.
platform_compat.DATA = Path(_DATA_DIRECTORY)
platform_compat.DATA_OVERRIDE = _DATA_DIRECTORY
server.DATA = Path(_DATA_DIRECTORY)
server.DB = Path(_DATA_DIRECTORY) / 'manager.sqlite3'


class KernelStub:
    """The kernel manager is only started by the real server process."""

    def current_version(self):
        return '154.0.8033.0'


_ORIGINAL_KERNELS = server.kernels
server.kernels = KernelStub()
# The service creates its tables when it starts.
server.init()


def tearDownModule():
    server.kernels = _ORIGINAL_KERNELS

TEMPLATE_ID = '00000000-0000-0000-0000-000000000030'
PROFILE_ID = '11111111-1111-1111-1111-111111111111'

SAMPLED_CONFIG = {
    'canvas_fp': {'enabled': True, 'seed': '1'},
    'webgl_fp': {'enabled': True, 'seed': '2'},
    'gpu_fp': {'enabled': True},
    'audio_fp': {'enabled': True, 'seed': '3'},
    'useragent_fp': {'enabled': True, 'ua_full_version': '154.0.8033.0'},
    'screen_fp': {'enabled': True, 'width': 1920, 'height': 1080},
    'webgpu_fp': {'enabled': True, 'seed': '4'},
    'platform_fp': {'enabled': True, 'platform': 'MacIntel'},
    'voices_fp': {'enabled': True, 'voices': ['Alex', 'Samantha']},
}


def base_config(**overrides):
    config = {
        'name': 'probe',
        'group': '未分组',
        'tags': '',
        'note': '',
        'fingerprint': '0123456789abcdef0123456789abcdef',
        'fingerprint_template_id': TEMPLATE_ID,
        'fingerprint_generation_mode': 'stable',
        'platform': 'macos',
        'timezone': 'Asia/Shanghai',
        'language': 'zh-CN,zh,en-US,en',
        'url': 'https://www.browserscan.net/',
        'proxy_server': '',
        'proxy_username': '',
        'proxy_secret': '',
    }
    config.update(overrides)
    return config


class ReserveRequestTest(unittest.TestCase):
    """The reservation body tells the server which way the fingerprint is made."""

    def _account(self, failure=None, capability=True):
        account = cloud.CloudAccount(Path(_DATA_DIRECTORY), crypt, online_only=True)
        captured = {'calls': [], 'capability': []}

        def fake_authenticated(path, body=None, **kwargs):
            if path == 'client/fingerprint-templates':
                # The manager asks the service whether it knows the sampled
                # generator before it reserves an environment with it.
                captured['capability'].append(path)
                return {
                    'items': [],
                    'capabilities': {
                        'sampled_fingerprint_generation_v3': bool(capability),
                    },
                }
            captured['calls'].append((path, body))
            if failure is not None:
                raise failure
            return {'fingerprint_config': {}, 'config_schema': 2}

        account.ensure_device = lambda: None
        account.authenticated = fake_authenticated
        return account, captured

    def _reserve(self, **overrides):
        account, captured = self._account()
        config = base_config(**overrides)
        account.profile_reserve(PROFILE_ID, config, '154.0.8033.0')
        return captured['calls']

    def test_the_stable_mode_keeps_its_entry(self):
        calls = self._reserve(fingerprint_generation_mode='stable')
        self.assertEqual(1, len(calls))
        self.assertEqual('client/profiles/reserve', calls[0][0])

    def test_the_sampled_mode_uses_its_own_entry(self):
        calls = self._reserve(fingerprint_generation_mode='sampled-v1')
        self.assertEqual(1, len(calls))
        self.assertEqual('client/profiles/reserve-sampled', calls[0][0])

    def test_the_sampled_request_carries_the_generation(self):
        calls = self._reserve(fingerprint_generation_mode='sampled-v1')
        body = calls[0][1]
        self.assertEqual(TEMPLATE_ID, body['fingerprint_template_id'])
        generation = body['fingerprint_generation']
        self.assertEqual('macos', generation['platform'])
        self.assertEqual('154.0.8033.0', generation['kernel_version'])
        self.assertEqual(
            '0123456789abcdef0123456789abcdef',
            generation['master_seed'],
        )
        self.assertEqual('Asia/Shanghai', generation['timezone'])
        self.assertEqual(['zh-CN', 'zh', 'en-US', 'en'], generation['languages'])

    def test_the_sampled_request_carries_no_snapshot(self):
        calls = self._reserve(fingerprint_generation_mode='sampled-v1')
        # The sampled entry refuses a non-empty fingerprint_config.
        self.assertNotIn('fingerprint_config', calls[0][1])

    def test_a_template_that_was_not_chosen_is_left_to_the_service(self):
        calls = self._reserve(
            fingerprint_generation_mode='sampled-v1',
            fingerprint_template_id='',
        )
        # The service knows the template of every platform and refuses the
        # platforms whose template cannot be guessed.
        self.assertEqual('client/profiles/reserve-sampled', calls[0][0])
        self.assertIsNone(calls[0][1]['fingerprint_template_id'])

    def test_the_sampled_mode_keeps_the_template_snapshot_for_linux_and_android(self):
        for platform in ('linux', 'android'):
            with self.subTest(platform=platform):
                calls = self._reserve(
                    fingerprint_generation_mode='sampled-v1',
                    platform=platform,
                )
                # The sampled generator does not build these platforms, so
                # they keep the snapshot of their own template and the kernel
                # derives the fingerprint from it.
                self.assertEqual('client/profiles/reserve', calls[0][0])
                self.assertNotIn('fingerprint_generation', calls[0][1])
                self.assertEqual(
                    platform, calls[0][1]['fingerprint_config']['platform']
                )

    def test_the_sampled_mode_accepts_windows(self):
        calls = self._reserve(
            fingerprint_generation_mode='sampled-v1',
            platform='windows',
        )
        self.assertEqual('client/profiles/reserve-sampled', calls[0][0])
        self.assertEqual('windows', calls[0][1]['fingerprint_generation']['platform'])

    def test_the_service_is_asked_whether_it_knows_the_sampled_generator(self):
        account, captured = self._account()
        account.profile_reserve(
            PROFILE_ID,
            base_config(fingerprint_generation_mode='sampled-v1'),
            '154.0.8033.0',
        )
        self.assertEqual(['client/fingerprint-templates'], captured['capability'])

    def test_a_service_without_the_sampled_generator_is_refused(self):
        account, captured = self._account(capability=False)
        with self.assertRaises(ValueError):
            account.profile_reserve(
                PROFILE_ID,
                base_config(fingerprint_generation_mode='sampled-v1'),
                '154.0.8033.0',
            )
        # Nothing is reserved when the service cannot build the fingerprint.
        self.assertEqual([], captured['calls'])

    def test_an_unknown_mode_is_refused(self):
        with self.assertRaises(ValueError):
            self._reserve(fingerprint_generation_mode='sampled-v2')

    def test_a_failed_sampled_reservation_is_not_downgraded(self):
        account, captured = self._account(failure=ValueError('真实样本生成器不可用'))
        config = base_config(fingerprint_generation_mode='sampled-v1')
        with self.assertRaises(ValueError):
            account.profile_reserve(PROFILE_ID, config, '154.0.8033.0')
        # The stable entry is never called behind the user's back.
        self.assertEqual(
            ['client/profiles/reserve-sampled'],
            [path for path, _ in captured['calls']],
        )


class PreviewRequestTest(unittest.TestCase):
    """Sampled fingerprint rebuilds use the v3 preview entry."""

    def test_the_manager_calls_generate_v3(self):
        account = cloud.CloudAccount(Path(_DATA_DIRECTORY), crypt, online_only=True)
        captured = []

        def fake_authenticated(path, body=None, **kwargs):
            captured.append((path, body))
            return {
                'config_schema': 2,
                'generator_version': 'chromium-fingerprint-sampled-v2',
                'catalog_version': 'real-samples-2026-11-11',
                'master_seed': 'preview-seed',
                'fingerprint_template_id': TEMPLATE_ID,
                'fingerprint_config': dict(SAMPLED_CONFIG),
            }

        account.ensure_device = lambda: None
        account.authenticated = fake_authenticated
        result = account.fingerprint_preview(
            base_config(
                fingerprint_generation_mode='sampled-v1',
                kernel_version='154.0.8033.0',
            )
        )
        self.assertEqual('client/fingerprints/generate-v3', captured[0][0])
        self.assertEqual(
            'chromium-fingerprint-sampled-v2',
            result['fingerprint_generator_version'],
        )


class CapabilityTest(unittest.TestCase):
    """The sampled option is only offered when the server announces it."""

    def _payload(self, response):
        original = server.cloud
        server.cloud = type('FakeCloud', (), {'fingerprint_templates': lambda self: response})()
        try:
            return server.fingerprint_templates_payload()
        finally:
            server.cloud = original

    def test_a_server_without_the_capability_keeps_the_stable_generator(self):
        payload = self._payload({'items': [{'id': TEMPLATE_ID}]})
        self.assertFalse(payload['capabilities']['sampled_fingerprint_generation'])
        self.assertEqual('', payload['capabilities']['sampled_generator_version'])

    def test_the_capability_is_passed_on(self):
        payload = self._payload(
            {
                'items': [],
                'capabilities': {
                    'sampled_fingerprint_generation_v3': True,
                    'sampled_v3_generator_version': 'chromium-fingerprint-sampled-v2',
                    'sampled_catalog_version': 'real-samples-2026-11-11',
                },
            }
        )
        self.assertTrue(payload['capabilities']['sampled_fingerprint_generation'])
        self.assertEqual(
            'chromium-fingerprint-sampled-v2',
            payload['capabilities']['sampled_generator_version'],
        )
        self.assertTrue(payload['capabilities']['sampled_fingerprint_generation_v3'])
        self.assertEqual(
            'chromium-fingerprint-sampled-v2',
            payload['capabilities']['sampled_v3_generator_version'],
        )
        self.assertEqual(
            'real-samples-2026-11-11',
            payload['capabilities']['sampled_catalog_version'],
        )

    def test_a_broken_answer_is_refused(self):
        with self.assertRaises(ValueError):
            self._payload(['not', 'a', 'mapping'])

    def test_the_host_platform_names_the_template_of_this_machine(self):
        payload = self._payload({'items': []})
        # A new environment starts from this template, so it has to be the
        # one of the platform the manager runs on.
        self.assertTrue(payload['host_platform'])
        self.assertEqual(server.HOST_TEMPLATE_PLATFORM, payload['host_platform'])
        if platform_compat.IS_MACOS:
            self.assertIn(payload['host_platform'], ('macos-arm64', 'macos-intel'))
        elif platform_compat.IS_WINDOWS:
            self.assertEqual('windows', payload['host_platform'])
        else:
            self.assertEqual('linux', payload['host_platform'])


class ValidationTest(unittest.TestCase):
    """The local configuration carries the generator of the environment."""

    def test_a_new_environment_without_a_mode_is_sampled(self):
        raw = base_config()
        raw.pop('fingerprint_generation_mode')
        config = server.validate(raw)
        self.assertEqual('sampled-v1', config['fingerprint_generation_mode'])

    def test_the_mode_is_kept(self):
        config = server.validate(base_config(fingerprint_generation_mode='sampled-v1'))
        self.assertEqual('sampled-v1', config['fingerprint_generation_mode'])

    def test_an_unknown_mode_is_refused(self):
        with self.assertRaises(ValueError):
            server.validate(base_config(fingerprint_generation_mode='sampled-v2'))

    def test_the_sampled_mode_leaves_the_template_to_the_service(self):
        config = server.validate(
            base_config(fingerprint_generation_mode='sampled-v1', fingerprint_template_id='')
        )
        self.assertEqual('sampled-v1', config['fingerprint_generation_mode'])
        self.assertEqual('', config['fingerprint_template_id'])

    def test_the_sampled_mode_accepts_linux_and_android(self):
        for platform in ('linux', 'android'):
            with self.subTest(platform=platform):
                # These platforms keep the snapshot of their own template, so
                # they are environments of the sampled generator as well.
                config = server.validate(
                    base_config(
                        fingerprint_generation_mode='sampled-v1',
                        platform=platform,
                    )
                )
                self.assertEqual('sampled-v1', config['fingerprint_generation_mode'])

    def test_an_old_environment_keeps_the_stable_generator(self):
        old = base_config()
        old.pop('fingerprint_generation_mode')
        raw = base_config()
        raw.pop('fingerprint_generation_mode')
        edited = server.validate(raw, old)
        self.assertEqual('stable', edited['fingerprint_generation_mode'])

    def test_an_old_environment_keeps_the_stable_generator_on_edit(self):
        old = server.validate(base_config())
        old.pop('fingerprint_generation_mode')
        edited = server.validate(base_config(fingerprint_generation_mode='sampled-v1'), old)
        self.assertEqual('sampled-v1', edited['fingerprint_generation_mode'])


class ApplyReservedTest(unittest.TestCase):
    """The answer of the server is stored as it came."""

    def test_the_generator_decides_the_recorded_mode(self):
        config = {
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN,zh,en-US,en',
            'fingerprint': '0123456789abcdef0123456789abcdef',
            'fingerprint_generation_mode': 'sampled-v1',
        }
        reserved = {
            'fingerprint_config': dict(SAMPLED_CONFIG),
            'config_schema': 2,
            'fingerprint_generator_version': 'chromium-fingerprint-sampled-v2',
            'fingerprint_master_seed': 'abcdef0123456789abcdef0123456789',
            'fingerprint_template_id': TEMPLATE_ID,
        }
        applied = server.apply_reserved_fingerprint(config, reserved)
        self.assertEqual('sampled-v1', applied['fingerprint_generation_mode'])
        self.assertEqual(TEMPLATE_ID, applied['fingerprint_template_id'])
        self.assertEqual(
            'chromium-fingerprint-sampled-v2',
            applied['fingerprint_generator_version'],
        )
        self.assertEqual(
            'abcdef0123456789abcdef0123456789',
            applied['fingerprint_master_seed'],
        )

    def test_the_stable_generator_is_not_recorded_as_the_sampled_one(self):
        config = {
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN,zh,en-US,en',
            'fingerprint': '0123456789abcdef0123456789abcdef',
            'fingerprint_generation_mode': 'stable',
        }
        reserved = {
            'fingerprint_config': dict(SAMPLED_CONFIG),
            'config_schema': 2,
            'fingerprint_generator_version': 'chromium-fingerprint-v1',
        }
        applied = server.apply_reserved_fingerprint(config, reserved)
        self.assertEqual('stable', applied['fingerprint_generation_mode'])

    def test_the_platform_pool_survives(self):
        config = {
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN,zh,en-US,en',
            'fingerprint': '0123456789abcdef0123456789abcdef',
            'fingerprint_generation_mode': 'sampled-v1',
        }
        reserved = {
            'fingerprint_config': dict(SAMPLED_CONFIG),
            'config_schema': 2,
            'fingerprint_generator_version': 'chromium-fingerprint-sampled-v1',
        }
        applied = server.apply_reserved_fingerprint(config, reserved)
        fingerprint = applied['fingerprint_config']
        self.assertEqual(
            {'enabled': True, 'platform': 'MacIntel'},
            fingerprint['platform_fp'],
        )
        self.assertEqual(['Alex', 'Samantha'], fingerprint['voices_fp']['voices'])

    def test_the_time_zone_and_languages_are_added_when_the_server_omits_them(self):
        config = {
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN,zh,en-US,en',
            'fingerprint': '0123456789abcdef0123456789abcdef',
            'fingerprint_generation_mode': 'sampled-v1',
        }
        reserved = {
            'fingerprint_config': {
                key: value
                for key, value in SAMPLED_CONFIG.items()
                if key not in ('platform_fp', 'voices_fp')
            },
            'config_schema': 2,
            'fingerprint_generator_version': 'chromium-fingerprint-sampled-v1',
        }
        applied = server.apply_reserved_fingerprint(config, reserved)
        fingerprint = applied['fingerprint_config']
        self.assertEqual(
            {'enabled': True, 'timezone': 'Asia/Shanghai'},
            fingerprint['timezone_fp'],
        )
        self.assertEqual(
            ['zh-CN', 'zh', 'en-US', 'en'],
            fingerprint['language_fp']['languages'],
        )

    def test_the_file_for_the_kernel_keeps_the_platform_pool(self):
        config = {
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN,zh,en-US,en',
            'fingerprint': '0123456789abcdef0123456789abcdef',
            'fingerprint_generation_mode': 'sampled-v1',
            'fingerprint_config': dict(SAMPLED_CONFIG),
        }
        path = server.write_fingerprint_config('sampled-probe', config)
        written = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(
            {'enabled': True, 'platform': 'MacIntel'},
            written['platform_fp'],
        )
        self.assertEqual(['Alex', 'Samantha'], written['voices_fp']['voices'])
        server.remove_fingerprint_config('sampled-probe')


class CreateProfileTest(unittest.TestCase):
    """A new environment follows the generator it was created with."""

    class FakeCloud:
        def __init__(self, failure=None):
            self.calls = []
            self.failure = failure

        def profile_reserve(self, profile, config, kernel_version):
            self.calls.append(('reserve', profile, config.get('fingerprint_generation_mode')))
            if self.failure:
                raise self.failure
            return {
                'config_schema': 2,
                'fingerprint_generator_version': 'chromium-fingerprint-sampled-v1',
                'fingerprint_master_seed': 'abcdef0123456789abcdef0123456789',
                'fingerprint_template_id': TEMPLATE_ID,
                'fingerprint_config': dict(SAMPLED_CONFIG),
            }

        def profile_confirm(self, profile):
            self.calls.append(('confirm', profile, ''))
            return {'ok': True}

        def profile_cancel(self, profile):
            self.calls.append(('cancel', profile, ''))
            return {'ok': True}

    def _with_cloud(self, fake):
        original = server.cloud
        server.cloud = fake
        self.addCleanup(lambda: setattr(server, 'cloud', original))
        return fake

    def test_a_new_environment_uses_the_sampled_entry(self):
        fake = self._with_cloud(self.FakeCloud())
        created = server.create_profile(
            {
                'name': 'Mac 测试环境',
                'fingerprint_template_id': TEMPLATE_ID,
                'fingerprint_generation_mode': 'sampled-v1',
                'platform': 'macos',
                'timezone': 'Asia/Shanghai',
                'language': 'zh-CN,zh,en-US,en',
            }
        )
        self.assertEqual(
            [('reserve', created['id'], 'sampled-v1'), ('confirm', created['id'], '')],
            fake.calls,
        )
        path = server.fingerprint_config_path(created['id'])
        written = json.loads(path.read_text(encoding='utf-8'))
        self.assertEqual(
            {'enabled': True, 'platform': 'MacIntel'},
            written['platform_fp'],
        )
        server.remove_fingerprint_config(created['id'])

    def test_the_failed_save_cancels_the_reservation(self):
        fake = self._with_cloud(self.FakeCloud(failure=ValueError('服务端拒绝预留')))
        with self.assertRaises(ValueError):
            server.create_profile(
                {
                    'name': 'Mac 测试环境',
                    'fingerprint_template_id': TEMPLATE_ID,
                    'fingerprint_generation_mode': 'sampled-v1',
                    'platform': 'macos',
                }
            )
        self.assertEqual(1, len(fake.calls))
        self.assertEqual('reserve', fake.calls[0][0])


class CopyAndEditTest(unittest.TestCase):
    """A copy keeps the generator, an edit never calls the generator."""

    class FakeCloud:
        def __init__(self):
            self.reservations = []
            self.previews = []

        def profile_reserve(self, profile, config, kernel_version):
            self.reservations.append(
                {
                    'profile': profile,
                    'mode': config.get('fingerprint_generation_mode'),
                    'seed': config.get('fingerprint'),
                    'template': config.get('fingerprint_template_id'),
                }
            )
            return {
                'config_schema': 2,
                'fingerprint_generator_version': 'chromium-fingerprint-sampled-v1',
                'fingerprint_master_seed': 'abcdef0123456789abcdef0123456789',
                'fingerprint_template_id': TEMPLATE_ID,
                'fingerprint_config': dict(SAMPLED_CONFIG),
            }

        def fingerprint_preview(self, config):
            self.previews.append(
                {
                    'seed': config.get('fingerprint'),
                    'template': config.get('fingerprint_template_id'),
                }
            )
            return {
                'config_schema': 2,
                'fingerprint_generator_version': 'chromium-fingerprint-sampled-v1',
                'fingerprint_master_seed': config.get('fingerprint', ''),
                'fingerprint_template_id': config.get('fingerprint_template_id', ''),
                'fingerprint_config': dict(SAMPLED_CONFIG),
            }

        def profile_confirm(self, profile):
            return {'ok': True}

        def profile_cancel(self, profile):
            return {'ok': True}

    def setUp(self):
        self.original_cloud = server.cloud
        self.fake = self.FakeCloud()
        server.cloud = self.fake
        self.addCleanup(lambda: setattr(server, 'cloud', self.original_cloud))

    def _store_profile(self, mode):
        config = server.validate(
            {
                'name': 'Mac 测试环境',
                'fingerprint_template_id': TEMPLATE_ID,
                'fingerprint_generation_mode': mode,
                'platform': 'macos',
                'timezone': 'Asia/Shanghai',
                'language': 'zh-CN,zh,en-US,en',
            }
        )
        pid = uuid.uuid4().hex
        with server.db() as connection:
            connection.execute(
                'INSERT INTO profiles(id,config,created) VALUES(?,?,?)',
                (pid, json.dumps(config), 0),
            )
        self.addCleanup(server.remove_fingerprint_config, pid)
        self.addCleanup(self._delete_profile, pid)
        return pid, config

    def _delete_profile(self, pid):
        with server.db() as connection:
            connection.execute('DELETE FROM profiles WHERE id=?', (pid,))

    def test_a_copy_keeps_the_sampled_generator(self):
        pid, config = self._store_profile('sampled-v1')
        server.action(pid, 'copy', {})
        self.addCleanup(
            server.remove_fingerprint_config,
            self.fake.reservations[0]['profile'],
        )
        self.assertEqual(1, len(self.fake.reservations))
        reservation = self.fake.reservations[0]
        self.assertEqual('sampled-v1', reservation['mode'])
        self.assertEqual(TEMPLATE_ID, reservation['template'])
        # The copy gets its own master seed.
        self.assertNotEqual(config['fingerprint'], reservation['seed'])

    def test_the_copy_of_a_sampled_environment_is_sampled(self):
        pid, _ = self._store_profile('sampled-v1')
        server.action(pid, 'copy', {})
        copied = server.row(
            self.fake.reservations[0]['profile']
        )
        self.addCleanup(
            server.remove_fingerprint_config,
            self.fake.reservations[0]['profile'],
        )
        stored = json.loads(copied['config'])
        self.assertEqual('sampled-v1', stored['fingerprint_generation_mode'])
        self.assertEqual(TEMPLATE_ID, stored['fingerprint_template_id'])

    def test_a_rename_never_calls_the_generator(self):
        from unittest.mock import patch

        pid, _ = self._store_profile('sampled-v1')
        with patch.object(server, 'apply_proxy_geo') as refresh:
            server.action(pid, 'edit', {'name': '改名后的环境'})
        refresh.assert_not_called()
        self.assertEqual([], self.fake.reservations)
        self.assertEqual([], self.fake.previews)

    def test_a_new_seed_asks_the_read_only_preview(self):
        pid, config = self._store_profile('sampled-v1')
        server.action(
            pid,
            'edit',
            {**config, 'fingerprint': 'fedcba9876543210fedcba9876543210'},
        )
        # The sampled generator has no second reservation, so the read-only
        # preview builds the fingerprint of the environment that is there.
        self.assertEqual([], self.fake.reservations)
        self.assertEqual(1, len(self.fake.previews))
        self.assertEqual('fedcba9876543210fedcba9876543210', self.fake.previews[0]['seed'])
        stored = json.loads(server.row(pid)['config'])
        self.assertEqual('fedcba9876543210fedcba9876543210', stored['fingerprint'])
        self.assertEqual('sampled-v1', stored['fingerprint_generation_mode'])
        # The file for the kernel carries the fingerprint that was built.
        path = server.fingerprint_config_path(pid)
        written = json.loads(Path(path).read_text(encoding='utf-8'))
        self.assertEqual('MacIntel', written['platform_fp']['platform'])


class FrontendTest(unittest.TestCase):
    """The manager offers the real-sample generator and nothing else."""

    def _source(self, name='main.tsx'):
        return (MANAGER_DIRECTORY / 'src' / name).read_text(encoding='utf-8')

    def test_the_test_label_is_gone(self):
        self.assertNotIn('真实样本版（测试）', self._source())
        self.assertNotIn('真实样本版（测试）', self._source('translations.ts'))
        self.assertIn('真实样本版', self._source())

    def test_the_stable_generator_is_not_a_choice(self):
        source = self._source()
        # The stable generator stays the value of the environments that were
        # created with it, but it is not something the user can choose.
        self.assertNotIn('selectFingerprintMode', source)
        self.assertIn('fingerprint_generation_mode: FINGERPRINT_MODE_SAMPLED', source)

    def test_the_field_is_locked(self):
        source = self._source()
        # There is one generator to choose from, so the field shows it instead
        # of offering a choice.
        field = source.split('<Field label={tr("指纹生成方式")}>', 1)[1].split('</Field>', 1)[0]
        self.assertIn('className="readonly-value"', field)
        self.assertIn('config.fingerprint_generation_mode', field)
        self.assertNotRegex(field, r'<(select|input|button)\b|onChange=')

    def test_the_other_platforms_stay_available(self):
        source = self._source()
        # The sampled generator does not build Linux and Android, so they keep
        # the snapshot of their own template.
        self.assertIn('<option value="linux">Linux</option>', source)
        self.assertIn('<option value="android">Android</option>', source)


if __name__ == '__main__':
    unittest.main()
