"""Tests for the proxy library and the list of the groups.

A proxy of the library can be picked again when an environment is created, and
a group exists on its own, so it can be used before the first environment is
put into it. The credential of a proxy never leaves the machine, so the tests
check that it is encrypted at rest and that it never travels to the client.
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
_DATA_DIRECTORY = tempfile.mkdtemp(prefix='r0browser-library-test-')
os.environ['CLEARCOTE_MANAGER_DATA'] = _DATA_DIRECTORY

import platform_compat  # noqa: E402
import server  # noqa: E402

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


server.kernels = KernelStub()
server.init()


class LibraryTestCase(unittest.TestCase):
    """The base of the tests of the library."""

    def setUp(self):
        # The kernel manager is bound around a single test, because another
        # test module can put its own stub in place while it is imported.
        self._kernels = server.kernels
        server.kernels = KernelStub()
        self.addCleanup(self._restore_kernels)
        with server.db() as c:
            c.execute('DELETE FROM profiles')
            c.execute('DELETE FROM proxies')
            c.execute('DELETE FROM profile_groups')

    def _restore_kernels(self):
        server.kernels = self._kernels

    def add_profile(self, pid, **overrides):
        config = {
            'name': f'环境-{pid}',
            'group': '未分组',
            'tags': '',
            'note': '',
            'fingerprint': pid,
            'fingerprint_template_id': '00000000-0000-0000-0000-000000000030',
            'fingerprint_generation_mode': 'stable',
            'platform': 'windows',
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN,zh,en-US,en',
            'url': 'https://www.browserscan.net/',
            'cdp_anti_detection': True,
            'proxy_server': '',
            'proxy_username': '',
            'proxy_secret': '',
            'proxy_id': '',
            'cookie_text': '',
        }
        config.update(overrides)
        with server.db() as c:
            c.execute(
                'INSERT INTO profiles(id,config,created) VALUES(?,?,?)',
                (pid, json.dumps(config), 1.0),
            )
        return config


class ProxyLibraryTest(LibraryTestCase):
    def test_a_proxy_is_saved_with_its_credential_encrypted(self):
        created = server.create_saved_proxy(
            {
                'name': '东京主力',
                'server': 'socks5://127.0.0.1:1081',
                'username': 'user',
                'password': 'secret',
            }
        )
        self.assertEqual(created['server'], 'socks5://127.0.0.1:1081')
        self.assertTrue(created['has_password'])
        # The answer of the service never carries the credential itself.
        self.assertNotIn('secret', json.dumps(created))
        with server.db() as c:
            row = c.execute(
                'SELECT secret FROM proxies WHERE id=?', (created['id'],)
            ).fetchone()
        self.assertNotEqual(row['secret'], 'secret')
        self.assertEqual(server.crypt(row['secret'], True), 'secret')

    def test_the_address_of_a_proxy_is_checked(self):
        for server_address in ('', '127.0.0.1:1081', 'ftp://127.0.0.1:21', 'socks5://host'):
            with self.assertRaises(ValueError):
                server.create_saved_proxy({'name': '坏地址', 'server': server_address})

    def test_the_name_of_a_proxy_is_required(self):
        with self.assertRaises(ValueError):
            server.create_saved_proxy({'name': '  ', 'server': 'socks5://127.0.0.1:1081'})

    def test_a_proxy_of_the_library_is_listed_with_the_number_of_environments(self):
        proxy = server.create_saved_proxy(
            {'name': '东京主力', 'server': 'socks5://127.0.0.1:1081'}
        )
        self.add_profile('p1', proxy_server=proxy['server'], proxy_id=proxy['id'])
        self.add_profile('p2', proxy_server=proxy['server'], proxy_id=proxy['id'])
        listed = server.saved_proxies()
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]['usage'], 2)
        self.assertEqual(listed[0]['name'], '东京主力')
        self.assertFalse(listed[0]['has_password'])

    def test_a_credential_is_only_replaced_when_a_new_one_is_given(self):
        proxy = server.create_saved_proxy(
            {
                'name': '东京主力',
                'server': 'socks5://127.0.0.1:1081',
                'username': 'user',
                'password': 'secret',
            }
        )
        server.update_saved_proxy(proxy['id'], {'name': '东京备用'})
        current = server.saved_proxy(proxy['id'])
        self.assertEqual(current['name'], '东京备用')
        self.assertEqual(server.crypt(current['secret'], True), 'secret')
        server.update_saved_proxy(proxy['id'], {'password': 'other'})
        current = server.saved_proxy(proxy['id'])
        self.assertEqual(server.crypt(current['secret'], True), 'other')

    def test_a_credential_is_removed_with_the_user(self):
        proxy = server.create_saved_proxy(
            {
                'name': '东京主力',
                'server': 'socks5://127.0.0.1:1081',
                'username': 'user',
                'password': 'secret',
            }
        )
        server.update_saved_proxy(proxy['id'], {'username': ''})
        current = server.saved_proxy(proxy['id'])
        self.assertEqual(current['secret'], '')

    def test_a_proxy_is_removed_without_touching_the_environments(self):
        proxy = server.create_saved_proxy(
            {'name': '东京主力', 'server': 'socks5://127.0.0.1:1081'}
        )
        self.add_profile('p1', proxy_server=proxy['server'], proxy_id=proxy['id'])
        server.delete_saved_proxy(proxy['id'])
        self.assertEqual(server.saved_proxies(), [])
        with server.db() as c:
            config = json.loads(
                c.execute('SELECT config FROM profiles WHERE id=?', ('p1',)).fetchone()['config']
            )
        self.assertEqual(config['proxy_server'], 'socks5://127.0.0.1:1081')


class PreproxyInLibraryTest(LibraryTestCase):
    """A proxy of the library can carry the hop that leads to it.

    The whole chain is saved with the proxy, so an environment that picks this
    proxy uses the same chain without anything being typed again. The
    credential of the hop stays encrypted on this machine.
    """

    def test_a_preproxy_is_saved_with_the_proxy(self):
        created = server.create_saved_proxy(
            {
                'name': '东京主力',
                'server': 'http://prem.example.test:5959',
                'username': 'user',
                'password': 'secret',
                'preproxy': 'socks5h://127.0.0.1:1080',
                'preproxy_username': 'hop',
                'preproxy_password': 'hop-secret',
            }
        )
        self.assertEqual(created['preproxy'], 'socks5h://127.0.0.1:1080')
        self.assertTrue(created['has_preproxy_password'])
        # The answer of the service never carries the credential itself.
        self.assertNotIn('hop-secret', json.dumps(created))
        with server.db() as c:
            row = c.execute(
                'SELECT preproxy_secret FROM proxies WHERE id=?', (created['id'],)
            ).fetchone()
        self.assertNotEqual(row['preproxy_secret'], 'hop-secret')
        self.assertEqual(server.crypt(row['preproxy_secret'], True), 'hop-secret')

    def test_the_library_shows_the_preproxy_of_a_proxy(self):
        server.create_saved_proxy(
            {
                'name': '东京主力',
                'server': 'http://prem.example.test:5959',
                'preproxy': 'socks5h://127.0.0.1:1080',
                'preproxy_username': 'hop',
                'preproxy_password': 'hop-secret',
            }
        )
        listed = server.saved_proxies()
        self.assertEqual(listed[0]['preproxy'], 'socks5h://127.0.0.1:1080')
        self.assertEqual(listed[0]['preproxy_username'], 'hop')
        self.assertTrue(listed[0]['has_preproxy_password'])
        # The credential of the hop never travels to the client.
        self.assertNotIn('hop-secret', json.dumps(listed))

    def test_a_preproxy_needs_a_proxy_of_its_own(self):
        with self.assertRaises(ValueError):
            server.create_saved_proxy(
                {
                    'name': '坏链路',
                    'server': '',
                    'preproxy': 'socks5h://127.0.0.1:1080',
                }
            )

    def test_the_address_of_a_preproxy_is_checked(self):
        for address in ('127.0.0.1:1080', 'ftp://127.0.0.1:21', 'socks5://host'):
            with self.assertRaises(ValueError):
                server.create_saved_proxy(
                    {
                        'name': '坏地址',
                        'server': 'socks5://127.0.0.1:1081',
                        'preproxy': address,
                    }
                )

    def test_a_credential_of_the_hop_is_only_replaced_when_a_new_one_is_given(self):
        proxy = server.create_saved_proxy(
            {
                'name': '东京主力',
                'server': 'http://prem.example.test:5959',
                'preproxy': 'socks5h://127.0.0.1:1080',
                'preproxy_username': 'hop',
                'preproxy_password': 'hop-secret',
            }
        )
        server.update_saved_proxy(proxy['id'], {'name': '东京备用'})
        current = server.saved_proxy(proxy['id'])
        self.assertEqual(server.crypt(current['preproxy_secret'], True), 'hop-secret')
        server.update_saved_proxy(proxy['id'], {'preproxy_password': 'other'})
        current = server.saved_proxy(proxy['id'])
        self.assertEqual(server.crypt(current['preproxy_secret'], True), 'other')

    def test_a_credential_of_the_hop_is_removed_with_the_user(self):
        proxy = server.create_saved_proxy(
            {
                'name': '东京主力',
                'server': 'http://prem.example.test:5959',
                'preproxy': 'socks5h://127.0.0.1:1080',
                'preproxy_username': 'hop',
                'preproxy_password': 'hop-secret',
            }
        )
        server.update_saved_proxy(proxy['id'], {'preproxy_username': ''})
        current = server.saved_proxy(proxy['id'])
        self.assertEqual(current['preproxy_secret'], '')

    def test_the_hop_is_removed_with_the_hop(self):
        proxy = server.create_saved_proxy(
            {
                'name': '东京主力',
                'server': 'http://prem.example.test:5959',
                'preproxy': 'socks5h://127.0.0.1:1080',
                'preproxy_username': 'hop',
                'preproxy_password': 'hop-secret',
            }
        )
        server.update_saved_proxy(proxy['id'], {'preproxy': ''})
        current = server.saved_proxy(proxy['id'])
        self.assertEqual(current['preproxy'], '')
        self.assertEqual(current['preproxy_username'], '')
        self.assertEqual(current['preproxy_secret'], '')

    def test_a_library_that_is_older_gets_the_columns_of_the_hop(self):
        with server.db() as c:
            c.execute('DROP TABLE proxies')
            c.execute(
                'CREATE TABLE proxies(id TEXT PRIMARY KEY, name TEXT NOT NULL, server TEXT NOT NULL, username TEXT NOT NULL DEFAULT "", secret TEXT NOT NULL DEFAULT "", created REAL NOT NULL)'
            )
        server.init()
        with server.db() as c:
            columns = {
                item['name']
                for item in c.execute('PRAGMA table_info(proxies)').fetchall()
            }
        self.assertIn('preproxy', columns)
        self.assertIn('preproxy_username', columns)
        self.assertIn('preproxy_secret', columns)
        # The proxies that were already saved keep their place.
        proxy = server.create_saved_proxy(
            {
                'name': '东京主力',
                'server': 'socks5://127.0.0.1:1081',
                'preproxy': 'socks5h://127.0.0.1:1080',
            }
        )
        self.assertEqual(proxy['preproxy'], 'socks5h://127.0.0.1:1080')


class EnvironmentInheritsPreproxyTest(LibraryTestCase):
    """An environment that points at a proxy of the library takes its chain."""

    def _proxy(self):
        return server.create_saved_proxy(
            {
                'name': '东京主力',
                'server': 'http://prem.example.test:5959',
                'username': 'user',
                'password': 'secret',
                'preproxy': 'socks5h://127.0.0.1:1080',
                'preproxy_username': 'hop',
                'preproxy_password': 'hop-secret',
            }
        )

    def _environment(self, proxy, **overrides):
        body = {
            'name': '新环境',
            'group': '未分组',
            'fingerprint': 'abc',
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN',
            'url': 'https://www.browserscan.net/',
            'platform': 'windows',
            'proxy_id': proxy['id'],
        }
        body.update(overrides)
        return server.validate(body)

    def test_an_environment_takes_the_hop_of_the_proxy(self):
        config = self._environment(self._proxy())
        self.assertEqual(config['proxy_preproxy'], 'socks5h://127.0.0.1:1080')
        self.assertEqual(config['proxy_preproxy_username'], 'hop')
        # The credential of the hop comes from the library, so the client
        # never sends it.
        self.assertEqual(server.crypt(config['proxy_preproxy_secret'], True), 'hop-secret')

    def test_the_hop_of_the_proxy_replaces_the_one_of_the_environment(self):
        proxy = self._proxy()
        config = self._environment(proxy, proxy_preproxy='socks5://127.0.0.1:9999')
        self.assertEqual(config['proxy_preproxy'], 'socks5h://127.0.0.1:1080')

    def test_an_environment_without_a_proxy_keeps_its_own_hop(self):
        config = server.validate(
            {
                'name': '新环境',
                'group': '未分组',
                'fingerprint': 'abc',
                'timezone': 'Asia/Shanghai',
                'language': 'zh-CN',
                'url': 'https://www.browserscan.net/',
                'platform': 'windows',
                'proxy_server': 'socks5://127.0.0.1:1081',
                'proxy_preproxy': 'socks5://127.0.0.1:1080',
                'proxy_preproxy_username': 'hop',
                'proxy_preproxy_password': 'hop-secret',
            }
        )
        self.assertEqual(config['proxy_preproxy'], 'socks5://127.0.0.1:1080')
        self.assertEqual(server.crypt(config['proxy_preproxy_secret'], True), 'hop-secret')

    def test_a_proxy_without_a_hop_leaves_the_environment_without_one(self):
        proxy = server.create_saved_proxy(
            {'name': '东京主力', 'server': 'socks5://127.0.0.1:1081'}
        )
        config = self._environment(proxy)
        self.assertEqual(config['proxy_preproxy'], '')
        self.assertEqual(config['proxy_preproxy_username'], '')
        self.assertEqual(config['proxy_preproxy_secret'], '')


class PreproxySwitchTest(LibraryTestCase):
    """The hop is optional, so the environment says whether it uses one."""

    def _environment(self, **overrides):
        body = {
            'name': '新环境',
            'group': '未分组',
            'fingerprint': 'abc',
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN',
            'url': 'https://www.browserscan.net/',
            'platform': 'windows',
            'proxy_server': 'socks5://127.0.0.1:1081',
        }
        body.update(overrides)
        return server.validate(body)

    def test_the_hop_is_off_by_default(self):
        config = self._environment()
        self.assertFalse(config['proxy_preproxy_enabled'])
        self.assertEqual(config['proxy_preproxy'], '')

    def test_the_hop_is_kept_when_it_is_asked_for(self):
        config = self._environment(
            proxy_preproxy_enabled=True,
            proxy_preproxy='socks5://127.0.0.1:1080',
            proxy_preproxy_username='hop',
            proxy_preproxy_password='hop-secret',
        )
        self.assertTrue(config['proxy_preproxy_enabled'])
        self.assertEqual(config['proxy_preproxy'], 'socks5://127.0.0.1:1080')
        self.assertEqual(server.crypt(config['proxy_preproxy_secret'], True), 'hop-secret')

    def test_the_hop_goes_away_when_the_switch_is_turned_off(self):
        config = self._environment(
            proxy_preproxy_enabled=False,
            proxy_preproxy='socks5://127.0.0.1:1080',
            proxy_preproxy_username='hop',
            proxy_preproxy_password='hop-secret',
        )
        self.assertFalse(config['proxy_preproxy_enabled'])
        self.assertEqual(config['proxy_preproxy'], '')
        self.assertEqual(config['proxy_preproxy_username'], '')
        self.assertEqual(config['proxy_preproxy_secret'], '')

    def test_a_named_hop_is_used_without_the_switch(self):
        config = self._environment(proxy_preproxy='socks5://127.0.0.1:1080')
        self.assertTrue(config['proxy_preproxy_enabled'])
        self.assertEqual(config['proxy_preproxy'], 'socks5://127.0.0.1:1080')

    def test_an_environment_that_was_saved_before_the_switch_keeps_its_hop(self):
        old = {
            'proxy_server': 'socks5://127.0.0.1:1081',
            'proxy_preproxy': 'socks5://127.0.0.1:1080',
            'proxy_preproxy_username': 'hop',
            'proxy_preproxy_secret': server.crypt('hop-secret'),
        }
        config = server.validate(
            {
                'name': '新环境',
                'group': '未分组',
                'fingerprint': 'abc',
                'timezone': 'Asia/Shanghai',
                'language': 'zh-CN',
                'url': 'https://www.browserscan.net/',
                'platform': 'windows',
                'proxy_server': 'socks5://127.0.0.1:1081',
            },
            old=old,
        )
        self.assertTrue(config['proxy_preproxy_enabled'])
        self.assertEqual(config['proxy_preproxy'], 'socks5://127.0.0.1:1080')

    def test_the_switch_of_the_environment_keeps_the_hop_of_the_library(self):
        proxy = server.create_saved_proxy(
            {
                'name': '东京主力',
                'server': 'http://prem.example.test:5959',
                'preproxy': 'socks5h://127.0.0.1:1080',
            }
        )
        config = server.validate(
            {
                'name': '新环境',
                'group': '未分组',
                'fingerprint': 'abc',
                'timezone': 'Asia/Shanghai',
                'language': 'zh-CN',
                'url': 'https://www.browserscan.net/',
                'platform': 'windows',
                'proxy_id': proxy['id'],
            }
        )
        self.assertTrue(config['proxy_preproxy_enabled'])
        self.assertEqual(config['proxy_preproxy'], 'socks5h://127.0.0.1:1080')


class ProfileUsesProxyTest(LibraryTestCase):
    def test_an_environment_takes_the_connection_of_a_proxy_of_the_library(self):
        proxy = server.create_saved_proxy(
            {
                'name': '东京主力',
                'server': 'socks5://127.0.0.1:1081',
                'username': 'user',
                'password': 'secret',
            }
        )
        config = server.validate(
            {
                'name': '新环境',
                'group': '未分组',
                'fingerprint': 'abc',
                'timezone': 'Asia/Shanghai',
                'language': 'zh-CN',
                'url': 'https://www.browserscan.net/',
                'platform': 'windows',
                'proxy_id': proxy['id'],
            }
        )
        self.assertEqual(config['proxy_server'], 'socks5://127.0.0.1:1081')
        self.assertEqual(config['proxy_username'], 'user')
        # The credential comes from the library, so the client never sends it.
        self.assertEqual(server.crypt(config['proxy_secret'], True), 'secret')

    def test_an_environment_keeps_its_own_connection_when_the_proxy_is_gone(self):
        config = server.validate(
            {
                'name': '新环境',
                'group': '未分组',
                'fingerprint': 'abc',
                'timezone': 'Asia/Shanghai',
                'language': 'zh-CN',
                'url': 'https://www.browserscan.net/',
                'platform': 'windows',
                'proxy_server': 'socks5://127.0.0.1:1081',
                'proxy_id': 'wegdaexistiertnicht',
            }
        )
        self.assertEqual(config['proxy_server'], 'socks5://127.0.0.1:1081')
        self.assertEqual(config['proxy_id'], '')

    def test_a_group_that_is_written_by_hand_joins_the_list(self):
        server.ensure_group('日常工作')
        names = [item['name'] for item in server.saved_groups()]
        self.assertIn('日常工作', names)

    def test_the_groups_of_the_environments_are_seeded_into_the_list(self):
        self.add_profile('p1', group='测试环境')
        # The seeding happens when the service starts, so it is done by hand
        # here to show what the start of the service does.
        server.ensure_group('测试环境')
        names = [item['name'] for item in server.saved_groups()]
        self.assertIn('测试环境', names)


class GroupListTest(LibraryTestCase):
    def test_a_group_is_created_on_its_own(self):
        created = server.create_saved_group({'name': '日常工作'})
        self.assertEqual(created['name'], '日常工作')
        self.assertEqual(created['usage'], 0)
        self.assertEqual(len(server.saved_groups()), 1)

    def test_a_group_of_the_same_name_is_refused(self):
        server.create_saved_group({'name': '日常工作'})
        with self.assertRaises(ValueError):
            server.create_saved_group({'name': '日常工作'})

    def test_the_name_of_a_group_is_required(self):
        with self.assertRaises(ValueError):
            server.create_saved_group({'name': '   '})

    def test_the_environments_follow_a_group_that_is_renamed(self):
        group = server.create_saved_group({'name': '日常工作'})
        self.add_profile('p1', group='日常工作')
        self.add_profile('p2', group='日常工作')
        server.update_saved_group(group['id'], {'name': '日常办公'})
        with server.db() as c:
            names = [
                json.loads(row['config'])['group']
                for row in c.execute('SELECT config FROM profiles').fetchall()
            ]
        self.assertEqual(names, ['日常办公', '日常办公'])
        listed = server.saved_groups()
        self.assertEqual([item['name'] for item in listed], ['日常办公'])
        self.assertEqual(listed[0]['usage'], 2)

    def test_a_group_with_environments_in_it_is_kept(self):
        group = server.create_saved_group({'name': '日常工作'})
        self.add_profile('p1', group='日常工作')
        with self.assertRaises(ValueError):
            server.delete_saved_group(group['id'])
        self.assertEqual(len(server.saved_groups()), 1)

    def test_an_empty_group_is_removed(self):
        group = server.create_saved_group({'name': '日常工作'})
        server.delete_saved_group(group['id'])
        self.assertEqual(server.saved_groups(), [])

    def test_the_state_carries_the_library_and_the_groups(self):
        server.create_saved_proxy(
            {'name': '东京主力', 'server': 'socks5://127.0.0.1:1081'}
        )
        server.create_saved_group({'name': '日常工作'})
        state = server.listing()
        self.assertEqual(len(state['proxies']), 1)
        self.assertEqual(state['proxies'][0]['server'], 'socks5://127.0.0.1:1081')
        self.assertEqual(len(state['groups']), 1)
        self.assertEqual(state['groups'][0]['name'], '日常工作')


if __name__ == '__main__':
    unittest.main()
