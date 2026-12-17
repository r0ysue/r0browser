"""Tests for the headless mode and for the command line of the manager.

The headless mode belongs to the environment, so an environment that was
created before the choice existed keeps its window. The command line reaches
the same code as the window of the desktop client, so the tests check that
every group of the window has a command and that the options of the command
line reach the configuration of the environment.
"""

import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

MANAGER_DIRECTORY = Path(__file__).resolve().parent
if str(MANAGER_DIRECTORY) not in sys.path:
    sys.path.insert(0, str(MANAGER_DIRECTORY))

# The command line lives next to the manager, so the test finds it.
REPOSITORY_ROOT = MANAGER_DIRECTORY.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

# The service keeps its data in the user directory, so the test gets its own.
_DATA_DIRECTORY = tempfile.mkdtemp(prefix='r0browser-headless-test-')
os.environ['CLEARCOTE_MANAGER_DATA'] = _DATA_DIRECTORY

import platform_compat  # noqa: E402
import server  # noqa: E402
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

ENVIRONMENT = {
    'name': '测试环境',
    'group': '未分组',
    'tags': '',
    'note': '',
    'url': 'https://www.browserscan.net/',
    'fingerprint': '0123456789abcdef0123456789abcdef',
    'platform': 'windows',
    'timezone': 'Asia/Shanghai',
    'language': 'zh-CN,zh,en-US,en',
}


def store_environment(pid, **fields):
    """Put an environment into the database without asking the cloud."""
    config = dict(ENVIRONMENT)
    config.update(fields)
    with server.db() as connection:
        connection.execute(
            'INSERT OR REPLACE INTO profiles(id,config,status,created) VALUES(?,?,?,?)',
            (pid, json.dumps(config), 'stopped', 0.0),
        )
    return config


class ManagerTestCase(unittest.TestCase):
    """The base of the tests of the headless manager.

    Every test file of the service shares the one module of the manager, so
    the folder of the data of this file is claimed again before each test.
    """

    def setUp(self):
        server.DATA = Path(_DATA_DIRECTORY)
        server.DB = Path(_DATA_DIRECTORY) / 'manager.sqlite3'
        server.kernels = KernelStub()
        server.init()


class HeadlessArgumentsTest(ManagerTestCase):
    """The switch of the headless mode belongs to the environment."""

    def test_headless_switch_reaches_the_kernel(self):
        args = server.environment_browser_args(
            'pid', dict(ENVIRONMENT, headless=True), 4321
        )
        self.assertIn('--headless=new', args)

    def test_an_environment_without_the_choice_keeps_its_window(self):
        args = server.environment_browser_args('pid', dict(ENVIRONMENT), 4321)
        self.assertNotIn('--headless=new', args)

    def test_the_switch_does_not_change_the_other_arguments(self):
        with_window = server.environment_browser_args('pid', dict(ENVIRONMENT), 4321)
        without_window = server.environment_browser_args(
            'pid', dict(ENVIRONMENT, headless=True), 4321
        )
        self.assertEqual(
            [item for item in without_window if item != '--headless=new'],
            with_window,
        )


class HeadlessConfigurationTest(ManagerTestCase):
    """The choice of the user is saved with the environment."""

    def test_the_switch_defaults_to_off(self):
        config = server.validate({'name': '测试'})
        self.assertFalse(config['headless'])

    def test_the_switch_can_be_turned_on(self):
        config = server.validate({'name': '测试', 'headless': True})
        self.assertTrue(config['headless'])

    def test_the_switch_must_be_a_boolean(self):
        with self.assertRaises(ValueError):
            server.validate({'name': '测试', 'headless': 'yes'})

    def test_an_old_environment_keeps_its_window(self):
        config = server.validate({'name': '测试'}, {'headless': False})
        self.assertFalse(config['headless'])

    def test_the_list_tells_the_choice(self):
        store_environment('a' * 32, headless=True)
        profiles = {item['id']: item for item in server.listing()['profiles']}
        self.assertTrue(profiles['a' * 32]['headless'])

    def test_the_public_profile_tells_the_choice(self):
        config = store_environment('e' * 32, headless=True)
        profile = server.public_profile(
            {
                **config,
                'id': 'e' * 32,
                'status': 'stopped',
                'last_open': 0.0,
                'error': '',
            }
        )
        self.assertTrue(profile['headless'])

    def test_the_export_carries_the_choice(self):
        store_environment('b' * 32, headless=True)
        exported = server.export_profiles(['b' * 32])
        with open(exported['path'], encoding='utf-8') as handle:
            items = json.load(handle)
        self.assertTrue(items[0]['headless'])


class HeadlessToolsTest(ManagerTestCase):
    """The MCP tool of the manager creates environments as well."""

    def test_the_schema_of_the_tool_carries_the_switch(self):
        tools = {tool['name']: tool for tool in server.MCP_TOOLS}
        properties = tools['profile_create']['inputSchema']['properties']
        self.assertIn('headless', properties)
        self.assertEqual(properties['headless']['type'], 'boolean')


class CommandLineSurfaceTest(ManagerTestCase):
    """Every group of the window has a command."""

    def test_every_group_of_the_window_has_a_command(self):
        parser = cli.build_parser()
        groups = [
            action
            for action in parser._actions
            if getattr(action, 'choices', None) and hasattr(action, '_name_parser_map')
        ]
        self.assertTrue(groups)
        names = set(groups[0].choices)
        for expected in (
            'account',
            'env',
            'proxy',
            'group',
            'log',
            'mcp',
            'billing',
            'expansion',
            'kernel',
            'client',
            'status',
            'serve',
        ):
            self.assertIn(expected, names)

    def test_the_command_of_the_environment_takes_the_switch(self):
        parser = cli.build_parser()
        args = parser.parse_args(['env', 'create', '--name', '测试', '--headless'])
        self.assertTrue(args.headless)
        self.assertEqual(args.name, '测试')

    def test_the_group_of_the_environment_is_not_the_group_of_the_command(self):
        parser = cli.build_parser()
        args = parser.parse_args(['env', 'create', '--name', '测试', '--group', '一组'])
        self.assertEqual(args.group, '一组')
        self.assertEqual(args.group_name, 'env')

    def test_the_filter_of_the_list_is_a_group_of_its_own(self):
        parser = cli.build_parser()
        args = parser.parse_args(['env', 'list', '--group', '一组'])
        self.assertEqual(args.group, '一组')

    def test_the_table_prints_a_line_for_every_row(self):
        rows = [{'name': '一', 'status': 'stopped'}, {'name': '二', 'status': 'running'}]
        lines = cli._render_table(rows, [('名称', 'name'), ('状态', 'status')])
        self.assertEqual(len(lines), 3)
        self.assertIn('一', lines[1])

    def test_an_empty_table_has_no_lines(self):
        self.assertEqual(cli._render_table([], [('名称', 'name')]), [])


class ManagerRuntimeTest(ManagerTestCase):
    """The manager of the command line is prepared like the one of the window."""

    def test_worker_consumes_options_without_mutating_the_profile(self):
        data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, CLEARCOTE_MANAGER_DATA=str(data)))

        kernels = mock.MagicMock()
        kernels.resolve.return_value = {'executable': 'browser.exe'}
        process = mock.MagicMock()
        database = sqlite3.connect(':memory:')
        database.row_factory = sqlite3.Row
        self.addCleanup(database.close)
        self.enterContext(
            mock.patch.multiple(
                server,
                DATA=data,
                db=lambda: database,
                kernels=kernels,
                cloud=mock.MagicMock(),
                API_KEY='test-key',
                subprocess=process,
                threading=mock.MagicMock(),
                auto_preproxy=lambda _pid, cfg, _secret: (cfg, ''),
                refresh_proxy_geo=lambda *_: '',
            )
        )
        server.init()
        pid = 'abcd' + '1' * 28
        saved = {'name': 'A', 'url': 'about:blank', 'headless': False}
        with server.db() as connection:
            connection.execute(
                'INSERT INTO profiles(id,config,created) VALUES(?,?,?)', (pid, json.dumps(saved), 0)
            )
        url = 'https://example.com/临时'
        server.action(pid, 'start', {}, open_url=url, open_headless=True)
        argv = process.Popen.call_args.args[0]
        self.assertEqual(argv[-2:], ['--worker', pid])
        self.assertNotIn(url, argv)
        with mock.patch.dict(os.environ, process.Popen.call_args.kwargs['env'], clear=True):
            self.assertEqual(server._worker_profile(pid), dict(saved, url=url, headless=True))
            self.assertNotIn('_R0_OPEN_URL', os.environ)
            self.assertNotIn('_R0_OPEN_HEADLESS', os.environ)
            self.assertEqual(server._worker_profile(pid), saved)
        self.assertEqual(json.loads(server.row(pid)['config']), saved)
        self.assertTrue(server.action(pid, 'start', {}, open_headless=True)['already_active'])
        self.assertEqual(server.action(pid, 'start', {}), {'ok': True})
        process.Popen.assert_called_once()

    def test_the_preparation_is_shared(self):
        self.assertTrue(callable(server.bootstrap_runtime))

    def test_the_version_of_the_manager_is_known(self):
        self.assertTrue(server.MANAGER_VERSION)
        self.assertTrue(server.MANAGER_RESOURCES.is_dir())

    def test_the_log_of_the_manager_can_be_read(self):
        store_environment('c' * 32)
        server.event('测试', '一条记录', '详情')
        records = server.recent_events(5)
        self.assertTrue(records)
        self.assertEqual(records[0]['action'], '一条记录')
        self.assertIn('time', records[0])

    def test_the_limit_of_the_log_is_kept(self):
        store_environment('d' * 32)
        for index in range(5):
            server.event('测试', f'记录{index}')
        self.assertEqual(len(server.recent_events(2)), 2)


class ProxyCommandTest(ManagerTestCase):
    """The commands of the library of proxies reach the code of the panel."""

    class FakeServer:
        """The manager is not started inside a test, so its answers are given here."""

        def __init__(self):
            self.calls = []

        def proxy_sites(self):
            self.calls.append(('proxy_sites', {}))
            return {'sites': [{'id': 'cip', 'name': 'cip.cc', 'url': 'http://www.cip.cc/'}]}

        def proxy_parse(self, body):
            self.calls.append(('proxy_parse', body))
            return {
                'scheme': 'socks5',
                'host': '1.2.3.4',
                'port': 1080,
                'username': 'user',
                'password': 'secret',
                'refresh_url': '',
                'ip_version': 'ipv4',
                'server': 'socks5://1.2.3.4:1080',
            }

        def proxy_check(self, body):
            self.calls.append(('proxy_check', body))
            return {
                'ok': True,
                'ip': '52.198.63.61',
                'site': 'cip',
                'site_name': 'cip.cc',
                'route': '指定的前置代理',
                'preproxy': 'socks5://127.0.0.1:1080',
                'preproxy_username': 'hop',
                'preproxy_password': 'hop-secret',
                'problems': [],
                'country': 'Japan',
                'city': 'Tokyo',
                'isp': 'Amazon',
                'timezone': 'Asia/Tokyo',
            }

        def proxy_refresh(self, body):
            self.calls.append(('proxy_refresh', body))
            return {
                'host': '5.6.7.8',
                'port': 1080,
                'ip': '5.6.7.8',
                'ip_version': 'ipv4',
                'server': 'socks5://5.6.7.8:1080',
            }

        def saved_proxy(self, pid):
            self.calls.append(('saved_proxy', pid))
            return {'id': pid, 'refresh_url': 'http://provider/refresh'}

        def saved_proxies(self):
            return [
                {
                    'id': 'a' * 32,
                    'name': 'jp',
                    'server': 'socks5://1.2.3.4:1080',
                    'username': '',
                    'preproxy': '',
                    'refresh_url': 'http://provider/refresh',
                    'usage': 1,
                }
            ]

        def create_saved_proxy(self, body):
            self.calls.append(('create_saved_proxy', body))
            return {'id': 'b' * 32, 'name': body['name']}

        def update_saved_proxy(self, pid, body):
            self.calls.append(('update_saved_proxy', body))
            return {'id': pid}

        def delete_all_saved_proxies(self):
            self.calls.append(('delete_all_saved_proxies', {}))
            return {'ok': True, 'deleted': 3}

    def run_command(self, argv, server=None):
        """Run a command of the command line and return what it printed."""
        args = cli.build_parser().parse_args(argv)
        server = server or self.FakeServer()
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            args.run(args, server)
        return server, printed.getvalue()

    def test_the_sites_command_lists_the_sites(self):
        server, printed = self.run_command(['proxy', 'sites'])
        self.assertEqual(server.calls[0][0], 'proxy_sites')
        self.assertIn('cip.cc', printed)

    def test_the_parse_command_sends_the_text(self):
        server, printed = self.run_command(['proxy', 'parse', 'socks5://1.2.3.4:1080'])
        self.assertEqual(server.calls[0][1]['text'], 'socks5://1.2.3.4:1080')
        self.assertIn('1.2.3.4', printed)

    def test_the_parse_command_does_not_print_the_password(self):
        _, printed = self.run_command(['proxy', 'parse', 'socks5://1.2.3.4:1080'])
        self.assertNotIn('secret', printed)

    def test_the_check_command_carries_the_site(self):
        server, _ = self.run_command(
            ['proxy', 'check', '--proxy-server', 'socks5://1.2.3.4:1080', '--site', 'ipinfo']
        )
        body = server.calls[0][1]
        self.assertEqual(body['site'], 'ipinfo')
        self.assertEqual(body['proxy_server'], 'socks5://1.2.3.4:1080')

    def test_the_check_command_carries_the_whole_chain(self):
        server, _ = self.run_command(
            [
                'proxy',
                'check',
                '--proxy-server',
                'socks5://1.2.3.4:1080',
                '--preproxy',
                'socks5://127.0.0.1:1080',
                '--preproxy-password',
                'hop-secret',
            ]
        )
        body = server.calls[0][1]
        self.assertEqual(body['proxy_preproxy'], 'socks5://127.0.0.1:1080')
        self.assertEqual(body['proxy_preproxy_password'], 'hop-secret')

    def test_the_check_command_does_not_print_the_credential(self):
        _, printed = self.run_command(['proxy', 'check', '--proxy-server', 'socks5://1.2.3.4:1080'])
        self.assertIn('52.198.63.61', printed)
        self.assertNotIn('hop-secret', printed)

    def test_the_check_command_needs_a_proxy(self):
        with self.assertRaises(SystemExit):
            self.run_command(['proxy', 'check'])

    def test_the_refresh_command_uses_the_address_of_the_library(self):
        server, printed = self.run_command(['proxy', 'refresh', '--proxy-id', 'a' * 32])
        self.assertEqual(server.calls[0][0], 'saved_proxy')
        self.assertEqual(server.calls[1][1]['refresh_url'], 'http://provider/refresh')
        self.assertIn('5.6.7.8', printed)

    def test_the_refresh_command_takes_an_address_of_its_own(self):
        server, _ = self.run_command(
            ['proxy', 'refresh', '--proxy-server', 'socks5://1.2.3.4:1080', '--refresh-url', 'http://x']
        )
        self.assertEqual(server.calls[0][1]['refresh_url'], 'http://x')

    def test_the_refresh_command_needs_an_address(self):
        with self.assertRaises(SystemExit):
            self.run_command(['proxy', 'refresh', '--proxy-server', 'socks5://1.2.3.4:1080'])

    def test_delete_all_asks_before_it_removes(self):
        server = self.FakeServer()
        stdin = mock.Mock()
        stdin.isatty.return_value = False
        with mock.patch.object(cli.sys, 'stdin', stdin):
            with self.assertRaises(cli.cli_setup.CliError) as error:
                self.run_command(['proxy', 'delete-all'], server)
        self.assertEqual(error.exception.code, 'CONFIRMATION_REQUIRED')
        self.assertEqual(server.calls, [])

    def test_delete_all_removes_with_the_confirmation(self):
        server, printed = self.run_command(['proxy', 'delete-all', '--yes'])
        self.assertEqual(server.calls[0][0], 'delete_all_saved_proxies')
        self.assertIn('3', printed)

    def test_the_library_keeps_the_refresh_address(self):
        server, _ = self.run_command(
            [
                'proxy',
                'add',
                '--name',
                'jp',
                '--server',
                'socks5://1.2.3.4:1080',
                '--refresh-url',
                'http://provider/refresh',
            ]
        )
        self.assertEqual(server.calls[0][1]['refresh_url'], 'http://provider/refresh')

    def test_the_refresh_address_can_be_cleared(self):
        server, _ = self.run_command(['proxy', 'update', 'a' * 32, '--clear-refresh-url'])
        self.assertEqual(server.calls[0][1]['refresh_url'], '')

    def test_the_list_shows_the_refresh_address(self):
        _, printed = self.run_command(['proxy', 'list'])
        self.assertIn('刷新地址', printed)
        self.assertIn('http://provider/refresh', printed)

    def test_the_environment_takes_the_refresh_address(self):
        args = cli.build_parser().parse_args(
            ['env', 'create', '--name', '测试', '--proxy-refresh-url', 'http://provider/refresh']
        )
        body = cli._profile_body(args, self.FakeServer())
        self.assertEqual(body['proxy_refresh_url'], 'http://provider/refresh')

    def test_the_environment_keeps_the_refresh_address(self):
        config = server.validate({'name': '测试', 'proxy_refresh_url': 'http://provider/refresh'})
        self.assertEqual(config['proxy_refresh_url'], 'http://provider/refresh')


if __name__ == '__main__':
    unittest.main()
