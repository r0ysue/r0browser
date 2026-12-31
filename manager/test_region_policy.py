"""Region policy tests use synthetic OS settings and isolated account stores."""

import gc
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from r0browser import cli
from r0browser import core

core.load_manager()
import cloud
import platform_compat


class RegionPolicyTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # Release sqlite3 statement cycles before Windows removes this directory.
        self.addCleanup(gc.collect)
        self.root = Path(folder.name)
        for fixture in (
            patch.dict(os.environ, {'R0_REGION': '', 'R0_CLOUD_API': '', 'R0_LANG': 'zh-CN'}),
            patch.object(platform_compat, 'DATA', self.root),
        ):
            fixture.start()
            self.addCleanup(fixture.stop)

    def account(self):
        return cloud.CloudAccount(self.root, lambda value, decrypt=False: value, online_only=True)

    def test_both_os_settings_are_required_and_neither_auto_selects_cn(self):
        for zone, language, eligible in (
            ('China Standard Time', 'zh_CN', True),
            ('Asia/Shanghai', 'zh-Hans-CN', True),
            ('PRC', 'zh_CN.UTF-8', True),
            ('Asia/Shanghai', 'en_US', False),
            ('Asia/Shanghai', 'zh-Hant-CN', False),
            ('Asia/Shanghai', 'zh_TW', False),
            ('Asia/Shanghai', '', False),
            ('Asia/Taipei', 'zh_CN', False),
            ('Asia/Hong_Kong', 'zh_CN', False),
            ('Asia/Singapore', 'zh_CN', False),
            ('Etc/GMT-8', 'zh_CN', False),
            ('', 'zh_CN', False),
        ):
            with self.subTest(zone=zone, language=language), patch.object(
                platform_compat, 'system_timezone', return_value=zone
            ), patch.object(platform_compat, 'ui_language', return_value=language):
                info = self.account().mode_info()
                self.assertEqual(info['origin'], 'https://api.r0browser.dev')
                self.assertIs(info['switchable'], eligible)
                self.assertEqual(cloud.selected_mode(self.root), 'global')
                self.assertEqual('--region' in cli.build_parser().format_help(), eligible)

    def test_no_fallback_to_an_older_service(self):
        for file in ('cloud-account-global.json', 'cloud-account-online.json'):
            (self.root / file).write_text('{"installation_id":"legacy","secret":"{}"}')
        (self.root / 'cli-owner.json').write_text('{"installation_id":"old","mode":"global"}')
        account = self.account()
        self.assertNotIn(account.load()['installation_id'], ('legacy', 'old'))
        account.save({'installation_id': 'new', 'tokens': {'access_token': 'fixture'}})
        self.assertEqual(account.path, self.root / 'international' / 'cloud-account-global.json')
        self.assertEqual(self.account().load()['installation_id'], 'new')
        self.assertEqual(json.loads((self.root / 'cloud-account-global.json').read_text())['installation_id'], 'legacy')

    @patch.object(platform_compat, 'system_timezone', return_value='Asia/Shanghai')
    @patch.object(platform_compat, 'ui_language', return_value='zh_CN')
    def test_legacy_files_are_read_only_aliases_and_new_commands_require_cn(self, *_):
        settings = self.root / 'cloud-mode.json'
        settings.write_text('{"mode":"online"}')
        old = self.root / 'cloud-account-online.json'
        old.write_text(json.dumps({'installation_id': 'old', 'secret': '{"access_token":"fixture"}'}))
        account = self.account()
        self.assertEqual(account.mode_info()['mode'], 'cn')
        self.assertEqual(account.load()['tokens']['access_token'], 'fixture')
        with self.assertRaises(ValueError):
            account.set_mode('online')
        with patch.object(core, 'prepare', side_effect=AssertionError('unexpected request')):
            with redirect_stderr(io.StringIO()):
                self.assertNotEqual(cli.main(['--json', 'account', 'mode', 'set', 'online']), 0)
        with patch.dict(os.environ, {'R0_REGION': 'global'}):
            self.assertEqual(self.account().mode, 'global')
            self.assertNotIn('tokens', self.account().load())
        self.assertEqual(json.loads(settings.read_text())['mode'], 'online')
        self.assertEqual(account.set_mode('cn')['mode'], 'cn')
        self.assertEqual(json.loads(settings.read_text()), {'mode': 'cn'})
        account.save({'installation_id': 'old'})
        self.assertEqual(account.path.name, 'cloud-account-cn.json')
        self.assertNotIn('tokens', self.account().load())
        owner = self.root / 'cli-owner.json'
        account.cli_key = 'fake-key'
        owner.write_text(json.dumps({
            'mode': 'online', 'installation_id': 'old', 'workspace_id': 'w', 'user_id': 'u',
            'key_digest': cloud.key_digest(account.cli_key),
        }))
        self.assertTrue(account.cli_matches_local_owner())
        with patch.object(account, 'http', return_value={'workspace_id': 'w', 'user_id': 'u'}):
            account.cli_authorize()
        self.assertEqual(json.loads(owner.read_text())['mode'], 'cn')

    @patch.object(platform_compat, 'system_timezone', side_effect=OSError('unknown'))
    def test_unknown_os_blocks_cli_sdk_and_stale_settings(self, _):
        settings = self.root / 'cloud-mode.json'
        settings.write_text('{"mode":"cn"}')
        self.assertFalse(self.account().mode_info()['switchable'])
        self.assertEqual(self.account().mode, 'global')
        with self.assertRaisesRegex(ValueError, 'China region'):
            self.account().set_mode('cn')
        with patch.object(core, 'prepare', side_effect=AssertionError('unexpected request')):
            for args in (
                ['--region', 'cn', 'account', 'mode'],
                ['account', 'mode', 'set', 'cn'],
                ['account', 'mode', 'set', 'online'],
            ):
                message = io.StringIO()
                with redirect_stderr(message):
                    self.assertNotEqual(cli.main(['--json', '--lang', 'zh-CN', *args]), 0)
                self.assertFalse(json.loads(message.getvalue())['ok'])
            with patch.dict(os.environ, {'R0_REGION': 'cn'}), self.assertRaisesRegex(ValueError, 'China region'):
                self.account()
        self.assertEqual(settings.read_text(), '{"mode":"cn"}')

    @patch.object(platform_compat, 'system_timezone', return_value='Asia/Shanghai')
    @patch.object(platform_compat, 'ui_language', return_value='zh_CN')
    def test_return_to_the_original_workspace(self, *_):
        import server

        account = self.account()
        with (
            patch.object(server, 'cloud', account),
            patch.object(server, 'DB', account.service_dir / 'manager.sqlite3'),
            patch.object(server, 'API_KEY', ''),
            patch.object(server, 'client_updater', create=True) as updater,
            patch.object(server, 'listing', return_value={'profiles': []}),
            patch.object(core, 'prepare', return_value=server),
        ):
            updater.busy.return_value = False

            def run_mode(*args):
                output = io.StringIO()
                with redirect_stdout(output):
                    self.assertEqual(cli.main(['--lang', 'en', 'account', 'mode', *args]), 0)
                return output.getvalue()

            server.init()
            server.event('International', 'fixture')
            self.assertIn('Switched to cn', run_mode('set', 'cn'))
            self.assertIn('Service: cn', run_mode())
            self.assertEqual(json.loads(run_mode('get', '--json'))['mode'], 'cn')
            self.assertEqual(self.account().mode, 'cn')
            self.assertEqual(server.DB, self.root / 'manager.sqlite3')
            self.assertEqual(json.loads((self.root / 'cloud-mode.json').read_text()), {'mode': 'cn'})
            account.check_launch_region()
            with server.db() as conn:
                self.assertEqual(conn.execute('SELECT count(*) FROM events').fetchone()[0], 0)
            conn.close()
            server.event('Domestic', 'fixture')
            self.assertIn('Switched to global', run_mode('set', 'global'))
            self.assertEqual(json.loads((self.root / 'cloud-mode.json').read_text()), {'mode': 'global'})
            self.assertEqual(server.DB, self.root / 'international' / 'manager.sqlite3')
            with server.db() as conn:
                self.assertEqual([row[0] for row in conn.execute('SELECT name FROM events')], ['International'])
            conn.close()
            self.assertIn('Switched to cn', run_mode('set', 'cn'))
            with server.db() as conn:
                self.assertEqual([row[0] for row in conn.execute('SELECT name FROM events')], ['Domestic'])
            conn.close()

    @patch.object(platform_compat, 'system_timezone', return_value='Asia/Shanghai')
    @patch.object(platform_compat, 'ui_language', return_value='zh_CN')
    def test_kernel_has_no_endpoint_switch_and_stale_sessions_stop(self, *_):
        import server

        account = self.account()
        config = dict(fingerprint=1, platform='windows', timezone='Asia/Tokyo', language='en-US')
        with patch.object(server, 'cloud', account):
            for mode in ('global', 'cn'):
                account.set_mode(mode)
                account.check_launch_region()
                args = server.environment_browser_args(1, config, 9000)
                self.assertFalse(any('r0-api-base' in arg or 'api.r0browser.' in arg for arg in args))
        self.account().set_mode('global')
        with self.assertRaisesRegex(ValueError, 'region changed'):
            account.check_launch_region()
