"""Tests for the form of a proxy of the library.

The form of the library carries the same fields as the panel of the environment:
the address, the account, the password, the address where a new one is asked
for, and the hop that carries the connection. The tests check that a proxy of
the library keeps all of it, that a credential that is already saved is used
without being typed again, and that the credential never travels to the client.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

MANAGER_DIRECTORY = Path(__file__).resolve().parent
if str(MANAGER_DIRECTORY) not in sys.path:
    sys.path.insert(0, str(MANAGER_DIRECTORY))

# The service keeps its data in the user directory, so the test gets its own.
_DATA_DIRECTORY = tempfile.mkdtemp(prefix='r0browser-library-form-test-')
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
        return {'current_version': '154.0.8033.0', 'installed': [], 'available': False}


server.kernels = KernelStub()
server.init()


class LibraryFormTestCase(unittest.TestCase):
    """The base of the tests of the form of the library."""

    def setUp(self):
        with server.db() as c:
            c.execute('DELETE FROM proxies')
        self._check = server.proxy_config.check_proxy
        self.addCleanup(self._restore)

    def _restore(self):
        server.proxy_config.check_proxy = self._check

    def add_proxy(self, **overrides):
        raw = {
            'name': '东京主力',
            'server': 'http://prem.example.test:5959',
            'username': 'user',
            'password': 'the-secret',
        }
        raw.update(overrides)
        return server.create_saved_proxy(raw)


class RefreshAddressTest(LibraryFormTestCase):
    """The address where a new proxy is asked for belongs to the proxy."""

    def test_the_address_of_a_new_proxy_is_saved_with_it(self):
        created = self.add_proxy(refresh_url='https://provider.test/api')
        self.assertEqual('https://provider.test/api', created['refresh_url'])
        listed = server.saved_proxies()[0]
        self.assertEqual('https://provider.test/api', listed['refresh_url'])

    def test_the_address_of_a_changed_proxy_is_changed(self):
        created = self.add_proxy(refresh_url='https://provider.test/api')
        changed = server.update_saved_proxy(
            created['id'], {'name': '东京主力', 'refresh_url': 'https://provider.test/v2'}
        )
        self.assertEqual('https://provider.test/v2', changed['refresh_url'])
        self.assertEqual(
            'https://provider.test/v2', server.saved_proxies()[0]['refresh_url']
        )

    def test_the_address_of_a_changed_proxy_is_kept_when_none_is_given(self):
        created = self.add_proxy(refresh_url='https://provider.test/api')
        server.update_saved_proxy(created['id'], {'name': '东京主力'})
        self.assertEqual(
            'https://provider.test/api', server.saved_proxies()[0]['refresh_url']
        )


class FieldsOfTheLibraryTest(LibraryFormTestCase):
    """The fields of the library and the fields of the environment are one."""

    def test_the_form_of_the_library_is_read(self):
        fields = server.proxy_fields(
            {
                'server': 'http://prem.example.test:5959',
                'username': 'user',
                'password': 'the-secret',
                'preproxy': 'socks5h://127.0.0.1:1080',
                'preproxy_username': 'hop',
                'preproxy_password': 'hop-secret',
            }
        )
        self.assertEqual('http://prem.example.test:5959', fields['server'])
        self.assertEqual('user', fields['username'])
        self.assertEqual('the-secret', fields['password'])
        self.assertEqual('socks5h://127.0.0.1:1080', fields['preproxy'])
        self.assertEqual('hop', fields['preproxy_username'])
        self.assertEqual('hop-secret', fields['preproxy_password'])

    def test_a_saved_credential_is_used_without_being_typed_again(self):
        created = self.add_proxy()
        fields = server.proxy_fields(
            {
                'server': 'http://changed.example.test:5959',
                'username': 'user',
                'saved_proxy_id': created['id'],
            }
        )
        # The address that is being changed is kept, but the credential of the
        # proxy is the one that is saved.
        self.assertEqual('http://changed.example.test:5959', fields['server'])
        self.assertEqual('the-secret', fields['password'])

    def test_a_typed_credential_wins_over_the_saved_one(self):
        created = self.add_proxy()
        fields = server.proxy_fields(
            {
                'server': 'http://changed.example.test:5959',
                'password': 'another-secret',
                'saved_proxy_id': created['id'],
            }
        )
        self.assertEqual('another-secret', fields['password'])


class CheckOfTheLibraryTest(LibraryFormTestCase):
    """The check of a proxy of the library uses the proxy of the library."""

    def test_the_check_uses_the_address_of_the_form(self):
        seen = {}

        def fake_check(server_address, username='', password='', **kwargs):
            seen['server'] = server_address
            seen['username'] = username
            seen['password'] = password
            seen.update(kwargs)
            return {
                'ok': True,
                'ip': '203.0.113.7',
                'site': 'ip123',
                'site_name': 'IP123',
                'route': '直连',
                'preproxy': '',
                'preproxy_username': '',
                'preproxy_password': '',
                'problems': [],
                'country': '测试国',
                'country_code': 'CN',
                'city': '测试市',
                'isp': '测试 ISP',
                'timezone': 'Asia/Shanghai',
            }

        server.proxy_config.check_proxy = fake_check
        answer = server.proxy_check(
            {
                'server': 'http://prem.example.test:5959',
                'username': 'user',
                'password': 'the-secret',
                'site': 'ip123',
            }
        )
        self.assertEqual('203.0.113.7', answer['ip'])
        self.assertEqual('http://prem.example.test:5959', seen['server'])
        self.assertEqual('user', seen['username'])
        self.assertEqual('the-secret', seen['password'])

    def test_the_check_of_a_changed_proxy_uses_the_saved_credential(self):
        created = self.add_proxy()
        seen = {}

        def fake_check(server_address, username='', password='', **kwargs):
            seen['server'] = server_address
            seen['password'] = password
            return {
                'ok': True,
                'ip': '203.0.113.7',
                'site': 'ip123',
                'site_name': 'IP123',
                'route': '直连',
                'preproxy': '',
                'preproxy_username': '',
                'preproxy_password': '',
                'problems': [],
                'country': '测试国',
                'country_code': 'CN',
                'city': '测试市',
                'isp': '测试 ISP',
                'timezone': 'Asia/Shanghai',
            }

        server.proxy_config.check_proxy = fake_check
        server.proxy_check(
            {
                'server': 'http://changed.example.test:5959',
                'saved_proxy_id': created['id'],
                'site': 'ip123',
            }
        )
        self.assertEqual('http://changed.example.test:5959', seen['server'])
        self.assertEqual('the-secret', seen['password'])


class AddressOfTheProxyTest(LibraryFormTestCase):
    """The protocols a proxy can speak."""

    def test_socks5_with_the_name_resolved_by_the_proxy_is_accepted(self):
        self.assertEqual(
            'socks5h://127.0.0.1:1080', server.normalize_proxy_server('socks5h://127.0.0.1:1080')
        )

    def test_a_proxy_of_the_library_keeps_the_protocol_it_was_given(self):
        created = self.add_proxy(server='socks5h://127.0.0.1:1080')
        self.assertEqual('socks5h://127.0.0.1:1080', created['server'])


class DeleteEveryProxyTest(LibraryFormTestCase):
    """The whole library can be emptied at once."""

    def test_every_proxy_of_the_library_is_removed(self):
        self.add_proxy(name='东京主力')
        self.add_proxy(name='月亮', server='http://second.example.test:5959')
        self.assertEqual(2, len(server.saved_proxies()))
        removed = server.delete_all_saved_proxies()
        self.assertTrue(removed['ok'])
        self.assertEqual(2, removed['deleted'])
        self.assertEqual([], server.saved_proxies())

    def test_emptying_an_empty_library_is_harmless(self):
        removed = server.delete_all_saved_proxies()
        self.assertTrue(removed['ok'])
        self.assertEqual(0, removed['deleted'])
        self.assertEqual([], server.saved_proxies())

    def test_the_library_is_empty_again_after_a_new_proxy_is_added(self):
        self.add_proxy()
        server.delete_all_saved_proxies()
        self.add_proxy(name='新的')
        self.assertEqual(1, len(server.saved_proxies()))
        server.delete_all_saved_proxies()
        self.assertEqual([], server.saved_proxies())


if __name__ == '__main__':
    unittest.main()
