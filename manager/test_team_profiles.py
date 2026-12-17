import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock

from manager import team_profiles
from manager.test_environment_start import load_function


class TeamProfileTests(unittest.TestCase):
    def setUp(self):
        self.browser_config = {
            'kernel_version': '154.0.8033.0',
            'platform': 'windows-x64',
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN',
            'url': 'https://example.com/',
        }

    def test_only_portable_configuration_is_published(self):
        self.assertEqual(
            team_profiles.portable_configuration(
                {**self.browser_config, 'other_private_field': 'local only'}
            ),
            self.browser_config,
        )

    def test_portable_platform_uses_the_distribution_identifier(self):
        with self.assertRaises(ValueError):
            team_profiles.portable_configuration({**self.browser_config, 'platform': 'windows'})

    def test_embedded_site_authorization_is_rejected(self):
        for url in ('https://alice@example.com/', 'https://example.com/?secret=1'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                team_profiles.portable_configuration({**self.browser_config, 'url': url})

    def test_same_team_profile_is_isolated_between_employees(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            team, member_a, member_b = (str(uuid.uuid4()) for _ in range(3))
            profile = uuid.uuid4().hex
            member_a = team_profiles.member_directory(base, 'https://example.com', member_a)
            member_b = team_profiles.member_directory(base, 'https://example.com', member_b)
            root_a = team_profiles.runtime_directory(member_a, team)
            root_b = team_profiles.runtime_directory(member_b, team)
            team_profiles.prepare_runtime(root_a, profile, self.browser_config, 45, lambda _: 1)
            self.assertEqual(team_profiles.runtime_status(root_a, profile, 45), 'starting')
            self.assertEqual(team_profiles.runtime_status(root_b, profile, 45), 'stopped')
            self.assertFalse((base / 'manager.sqlite3').exists())
            with self.assertRaises(ValueError):
                team_profiles.prepare_runtime(root_a, profile, self.browser_config, 45, lambda _: 1)
            team_profiles.close_runtime(root_a, profile)
            self.assertEqual(team_profiles.runtime_status(root_a, profile, 45), 'stopping')

    def test_failed_spawn_can_retry_the_same_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            profile = uuid.uuid4().hex
            team_profiles.prepare_runtime(root, profile, self.browser_config, 45, lambda _: 1)
            team_profiles.fail_runtime(root, profile)
            self.assertEqual(team_profiles.runtime_status(root, profile, 45), 'error')
            team_profiles.prepare_runtime(root, profile, self.browser_config, 45, lambda _: 2)
            with team_profiles.runtime_db(root) as connection:
                count = connection.execute('SELECT COUNT(*) FROM profiles').fetchone()[0]
            self.assertEqual(count, 1)

    def test_device_registration_uses_the_team_api_response(self):
        team = str(uuid.uuid4())
        device = str(uuid.uuid4())
        installation = str(uuid.uuid4())
        cloud = Mock()
        cloud.load.return_value = {'installation_id': installation}
        cloud.authenticated.return_value = {'device_id': device}
        register = load_function('register_team_device', {
            'cloud': cloud,
            'KERNEL_PLATFORM_ID': 'windows-x64',
            'platform': Mock(node=lambda: 'Test PC'),
            'team_profiles': team_profiles,
        })

        self.assertEqual(register(team), device)
        cloud.authenticated.assert_called_once_with(f'teams/{team}/devices/register', {
            'installation_id': installation, 'name': 'Test PC', 'platform': 'windows-x64',
        })

    def test_missing_kernel_does_not_register_device_or_reserve_team_launch(self):
        with tempfile.TemporaryDirectory() as directory:
            team = str(uuid.uuid4())
            profile = str(uuid.uuid4())
            metadata = f'teams/{team}/profiles/{profile}/launch-metadata'
            cloud = Mock()
            cloud.authenticated.return_value = self.browser_config
            kernels = Mock()
            kernels.resolve.side_effect = ValueError('测试内核未安装')
            register = Mock()
            start = load_function('start_team_profile', {
                'ACTIVE': team_profiles.ACTIVE,
                'cloud': cloud,
                'HEARTBEAT_STOP_STALE_SECONDS': 45,
                'kernels': kernels,
                'KERNEL_PLATFORM_ID': 'windows-x64',
                'reap_team_workers': Mock(),
                'register_team_device': register,
                'team_member_directory': lambda: Path(directory),
                'team_profiles': team_profiles,
                'uuid': uuid,
            })

            with self.assertRaisesRegex(ValueError, '测试内核未安装'):
                start(team, profile)
            kernels.resolve.assert_called_once_with(self.browser_config['kernel_version'])
            cloud.authenticated.assert_called_once_with(metadata)
            register.assert_not_called()


if __name__ == '__main__':
    unittest.main()
