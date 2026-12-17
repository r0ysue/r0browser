"""Regression tests for reading the position of a proxy.

The lookup has to travel through the proxy itself, so the position belongs
to the environment and not to the computer the manager runs on. The tests
use a proxy of their own instead of a real one, so they never reach the
network.
"""

import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

MANAGER_DIRECTORY = Path(__file__).resolve().parent
if str(MANAGER_DIRECTORY) not in sys.path:
    sys.path.insert(0, str(MANAGER_DIRECTORY))

# The service keeps its data in the user directory, so the test gets its own.
# The variable is set unconditionally, because another test module can import
# the data module first and cache the real user directory.
_DATA_DIRECTORY = tempfile.mkdtemp(prefix='r0browser-geo-test-')
os.environ['CLEARCOTE_MANAGER_DATA'] = _DATA_DIRECTORY

import platform_compat  # noqa: E402
import proxy_geo  # noqa: E402
import server  # noqa: E402

# The data root is bound when its module is imported. A module that was
# imported earlier still holds the user directory, so the test directory is
# pointed at here as well.
platform_compat.DATA = Path(_DATA_DIRECTORY)
platform_compat.DATA_OVERRIDE = _DATA_DIRECTORY
server.DATA = Path(_DATA_DIRECTORY)
server.DB = Path(_DATA_DIRECTORY) / 'manager.sqlite3'


class KernelStub:
    """The kernel manager is not started inside a test."""

    def current_version(self):
        return '154.0.8033.0'


# The service creates its tables when it starts.
server.init()


class GeoTestCase(unittest.TestCase):
    """The base of the tests that need the kernel manager.

    The stub is bound around a single test and the previous value is put
    back afterwards, so another test module that reads the kernel manager
    while it is imported still finds what it expects.
    """

    def setUp(self):
        self._kernels = server.kernels
        server.kernels = KernelStub()

    def tearDown(self):
        server.kernels = self._kernels


IP_API_PAYLOAD = {
    'status': 'success',
    'country': 'Germany',
    'countryCode': 'DE',
    'city': 'Frankfurt',
    'lat': 50.1109,
    'lon': 8.6821,
    'timezone': 'Europe/Berlin',
    'accuracy': 20,
    'isp': 'Example ISP',
    'query': '203.0.113.7',
}


class FakeSocks5(threading.Thread):
    """A SOCKS5 proxy that accepts the handshake and answers one request."""

    def __init__(self, username='', password='', answer=None):
        super().__init__(daemon=True)
        self.username = username
        self.password = password
        self.answer = answer if answer is not None else json.dumps(IP_API_PAYLOAD).encode()
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.credentials = None
        self.request = b''

    def run(self):
        try:
            connection, _ = self.sock.accept()
        except OSError:
            return
        with connection:
            try:
                self._serve(connection)
            except OSError:
                pass

    def _serve(self, connection):
        header = connection.recv(2)
        count = header[1]
        connection.recv(count)
        if self.username:
            connection.sendall(b'\x05\x02')
            connection.recv(1)
            user_length = connection.recv(1)[0]
            user = connection.recv(user_length)
            secret_length = connection.recv(1)[0]
            secret = connection.recv(secret_length)
            self.credentials = (user.decode(), secret.decode())
            connection.sendall(b'\x01\x00')
        else:
            connection.sendall(b'\x05\x00')
        request = connection.recv(4)
        address_type = request[3]
        if address_type == 1:
            connection.recv(4)
        elif address_type == 3:
            length = connection.recv(1)[0]
            connection.recv(length)
        else:
            connection.recv(16)
        connection.recv(2)
        connection.sendall(b'\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00')
        self.request = connection.recv(4096)
        body = self.answer
        connection.sendall(
            b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: '
            + str(len(body)).encode()
            + b'\r\n\r\n'
            + body
        )

    def stop(self):
        try:
            self.sock.close()
        except OSError:
            pass


class FakeConnectProxy(threading.Thread):
    """An HTTP proxy that opens a tunnel and answers one request."""

    def __init__(self, answer=None, expect_credential=None):
        super().__init__(daemon=True)
        self.answer = answer if answer is not None else json.dumps(IP_API_PAYLOAD).encode()
        self.expect_credential = expect_credential
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.head = b''

    def run(self):
        try:
            connection, _ = self.sock.accept()
        except OSError:
            return
        with connection:
            try:
                self._serve(connection)
            except OSError:
                pass

    def _serve(self, connection):
        data = b''
        while b'\r\n\r\n' not in data and len(data) < 8192:
            chunk = connection.recv(1024)
            if not chunk:
                break
            data += chunk
        self.head = data
        connection.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
        connection.recv(4096)
        body = self.answer
        connection.sendall(
            b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: '
            + str(len(body)).encode()
            + b'\r\n\r\n'
            + body
        )

    def stop(self):
        try:
            self.sock.close()
        except OSError:
            pass


class ParseProxyTest(GeoTestCase):
    def test_an_address_without_a_scheme_is_http(self):
        proxy = proxy_geo.parse_proxy('127.0.0.1:8080')
        self.assertEqual('http', proxy.scheme)
        self.assertEqual('127.0.0.1', proxy.host)
        self.assertEqual(8080, proxy.port)

    def test_a_socks_address_is_kept(self):
        proxy = proxy_geo.parse_proxy('socks5://127.0.0.1:1080')
        self.assertEqual('socks5', proxy.scheme)
        self.assertEqual(1080, proxy.port)

    def test_an_address_without_a_port_is_refused(self):
        with self.assertRaises(proxy_geo.ProxyLocationError):
            proxy_geo.parse_proxy('http://127.0.0.1')

    def test_an_unknown_scheme_is_refused(self):
        with self.assertRaises(proxy_geo.ProxyLocationError):
            proxy_geo.parse_proxy('ftp://127.0.0.1:21')

    def test_nothing_at_all_is_refused(self):
        self.assertIsNone(proxy_geo.parse_proxy(''))


class NormalizeTest(GeoTestCase):
    def test_the_answer_of_every_service_is_brought_into_one_shape(self):
        cases = [
            (
                'ip-api',
                {
                    'status': 'success',
                    'country': 'Germany',
                    'countryCode': 'DE',
                    'city': 'Frankfurt',
                    'lat': 50.1109,
                    'lon': 8.6821,
                    'timezone': 'Europe/Berlin',
                    'accuracy': 20,
                    'isp': 'Example ISP',
                    'query': '203.0.113.7',
                },
            ),
            (
                'ipwho',
                {
                    'success': True,
                    'ip': '203.0.113.7',
                    'country': 'Germany',
                    'country_code': 'DE',
                    'city': 'Frankfurt',
                    'latitude': 50.1109,
                    'longitude': 8.6821,
                    'timezone': {'id': 'Europe/Berlin'},
                    'connection': {'isp': 'Example ISP'},
                },
            ),
            (
                'ipinfo',
                {
                    'ip': '203.0.113.7',
                    'country': 'DE',
                    'city': 'Frankfurt',
                    'loc': '50.1109,8.6821',
                    'timezone': 'Europe/Berlin',
                    'org': 'AS64496 Example',
                },
            ),
        ]
        for kind, payload in cases:
            with self.subTest(kind=kind):
                place = proxy_geo.normalize(payload, kind)
                self.assertEqual('Europe/Berlin', place['timezone'])
                self.assertEqual(50.1109, place['latitude'])
                self.assertEqual(8.6821, place['longitude'])
                self.assertEqual('203.0.113.7', place['ip'])
                self.assertEqual('Frankfurt', place['city'])

    def test_a_failed_answer_is_refused(self):
        self.assertIsNone(proxy_geo.normalize({'status': 'fail'}, 'ip-api'))
        self.assertIsNone(proxy_geo.normalize({'success': False}, 'ipwho'))
        self.assertIsNone(proxy_geo.normalize({}, 'ipinfo'))

    def test_coordinates_out_of_the_world_are_refused(self):
        payload = dict(IP_API_PAYLOAD)
        payload['lat'] = 120.0
        self.assertIsNone(proxy_geo.normalize(payload, 'ip-api'))

    def test_the_accuracy_gets_a_sane_value(self):
        payload = dict(IP_API_PAYLOAD)
        payload.pop('accuracy')
        place = proxy_geo.normalize(payload, 'ip-api')
        self.assertEqual(50, place['accuracy'])


class Socks5Test(GeoTestCase):
    def test_the_request_travels_through_the_socks_proxy(self):
        proxy = FakeSocks5()
        proxy.start()
        try:
            status, body = proxy_geo._fetch(
                'http://location.test/json',
                proxy_geo.parse_proxy(f'socks5://127.0.0.1:{proxy.port}'),
                5,
            )
        finally:
            proxy.stop()
        self.assertEqual(200, status)
        self.assertEqual(IP_API_PAYLOAD['query'], json.loads(body)['query'])
        self.assertIn(b'GET /json', proxy.request)

    def test_the_credential_reaches_the_proxy(self):
        proxy = FakeSocks5(username='agent', password='secret')
        proxy.start()
        try:
            proxy_geo._fetch(
                'http://location.test/json',
                proxy_geo.parse_proxy(f'socks5://127.0.0.1:{proxy.port}', 'agent', 'secret'),
                5,
            )
        finally:
            proxy.stop()
        self.assertEqual(('agent', 'secret'), proxy.credentials)


class HttpProxyTest(GeoTestCase):
    def test_the_request_travels_through_the_tunnel(self):
        proxy = FakeConnectProxy()
        proxy.start()
        try:
            status, body = proxy_geo._fetch(
                'http://location.test/json',
                proxy_geo.parse_proxy(f'http://127.0.0.1:{proxy.port}'),
                5,
            )
        finally:
            proxy.stop()
        self.assertEqual(200, status)
        self.assertEqual(IP_API_PAYLOAD['timezone'], json.loads(body)['timezone'])
        self.assertIn(b'CONNECT location.test:80', proxy.head)

    def test_the_credential_travels_in_the_connect_header(self):
        proxy = FakeConnectProxy()
        proxy.start()
        try:
            proxy_geo._fetch(
                'http://location.test/json',
                proxy_geo.parse_proxy(f'http://127.0.0.1:{proxy.port}', 'agent', 'secret'),
                5,
            )
        finally:
            proxy.stop()
        self.assertIn(b'Proxy-Authorization: Basic ', proxy.head)

    def test_the_credential_is_not_in_the_error(self):
        proxy = proxy_geo.parse_proxy('http://127.0.0.1:1', 'agent', 'secret')
        with self.assertRaises(proxy_geo.ProxyLocationError) as caught:
            proxy_geo._fetch('http://location.test/json', proxy, 2)
        self.assertNotIn('secret', str(caught.exception))


class LocateTest(GeoTestCase):
    def setUp(self):
        super().setUp()
        proxy_geo._CACHE.clear()
        self.services = proxy_geo.SERVICES
        proxy_geo.SERVICES = ()
        self.addCleanup(lambda: setattr(proxy_geo, 'SERVICES', self.services))

    def test_the_next_service_is_used_when_the_first_one_fails(self):
        proxy_geo.SERVICES = (
            ('broken', 'http://location.test/json', 'ip-api'),
            ('working', 'http://location.test/json', 'ip-api'),
        )
        calls = []

        def fake_fetch(url, proxy, timeout, preproxy=None):
            calls.append(url)
            if len(calls) == 1:
                raise OSError('no answer')
            return 200, json.dumps(IP_API_PAYLOAD).encode()

        original = proxy_geo._fetch
        proxy_geo._fetch = fake_fetch
        try:
            place = proxy_geo.locate('127.0.0.1:1080')
        finally:
            proxy_geo._fetch = original
        self.assertEqual('Europe/Berlin', place['timezone'])
        self.assertEqual(2, len(calls))

    def test_an_answer_without_a_time_zone_is_refused(self):
        proxy_geo.SERVICES = (('working', 'http://location.test/json', 'ip-api'),)
        payload = dict(IP_API_PAYLOAD)
        payload.pop('timezone')
        original = proxy_geo._fetch
        proxy_geo._fetch = lambda url, proxy, timeout: (200, json.dumps(payload).encode())
        try:
            with self.assertRaises(proxy_geo.ProxyLocationError):
                proxy_geo.locate('127.0.0.1:1080')
        finally:
            proxy_geo._fetch = original

    def test_a_position_is_reused_for_a_while(self):
        proxy_geo.SERVICES = (('working', 'http://location.test/json', 'ip-api'),)
        calls = []

        def fake_fetch(url, proxy, timeout, preproxy=None):
            calls.append(url)
            return 200, json.dumps(IP_API_PAYLOAD).encode()

        original = proxy_geo._fetch
        proxy_geo._fetch = fake_fetch
        try:
            proxy_geo.locate('127.0.0.1:1080')
            proxy_geo.locate('127.0.0.1:1080')
        finally:
            proxy_geo._fetch = original
        self.assertEqual(1, len(calls))

    def test_a_proxy_is_needed(self):
        with self.assertRaises(proxy_geo.ProxyLocationError):
            proxy_geo.locate('')


class NormalizeGeoTest(GeoTestCase):
    def test_a_position_is_kept(self):
        place = server.normalize_geo(
            {
                'latitude': 50.11091,
                'longitude': 8.68213,
                'accuracy': 20,
                'timezone': 'Europe/Berlin',
                'ip': '203.0.113.7',
                'city': 'Frankfurt',
            }
        )
        self.assertEqual(50.1109, place['latitude'])
        self.assertEqual(8.6821, place['longitude'])
        self.assertEqual('Europe/Berlin', place['timezone'])
        self.assertEqual('203.0.113.7', place['ip'])

    def test_a_position_out_of_the_world_is_dropped(self):
        self.assertEqual({}, server.normalize_geo({'latitude': 120, 'longitude': 8}))
        self.assertEqual({}, server.normalize_geo({'latitude': 50, 'longitude': 200}))
        self.assertEqual({}, server.normalize_geo({'latitude': 'x', 'longitude': 'y'}))
        self.assertEqual({}, server.normalize_geo(None))

    def test_an_unknown_time_zone_is_dropped(self):
        place = server.normalize_geo({'latitude': 50, 'longitude': 8, 'timezone': 'Mars/Olympus'})
        self.assertNotIn('timezone', place)
        self.assertEqual(50, place['latitude'])


class GeoInConfigTest(GeoTestCase):
    def test_the_position_is_part_of_the_configuration(self):
        config = server.validate(
            {
                'name': 'geo',
                'fingerprint_template_id': '00000000-0000-0000-0000-000000000026',
                'geo': {
                    'latitude': 50.1109,
                    'longitude': 8.6821,
                    'timezone': 'Europe/Berlin',
                },
            }
        )
        self.assertEqual(50.1109, config['geo']['latitude'])
        self.assertEqual('Europe/Berlin', config['geo']['timezone'])

    def test_an_edit_keeps_the_position(self):
        old = server.validate(
            {
                'name': 'geo',
                'fingerprint_template_id': '00000000-0000-0000-0000-000000000026',
                'geo': {'latitude': 50.1109, 'longitude': 8.6821},
            }
        )
        config = server.validate({'name': 'geo'}, old)
        self.assertEqual(50.1109, config['geo']['latitude'])

    def test_the_position_reaches_the_kernel(self):
        config = {
            'timezone': 'Europe/Berlin',
            'cdp_anti_detection': True,
            'geo': {
                'latitude': 50.1109,
                'longitude': 8.6821,
                'accuracy': 20,
            },
            'fingerprint_config': {
                'canvas_fp': {'enabled': True},
                'webgl_fp': {'enabled': True},
                'gpu_fp': {'enabled': True},
                'audio_fp': {'enabled': True},
                'useragent_fp': {'enabled': True},
                'screen_fp': {'enabled': True},
                'webgpu_fp': {'enabled': True},
                'timezone_fp': {'enabled': True, 'timezone': 'Asia/Shanghai'},
                'geolocation_fp': {'enabled': False, 'mode': 'custom'},
            },
        }
        path = server.write_fingerprint_config('geo-probe', config)
        written = json.loads(Path(path).read_text(encoding='utf-8'))
        self.assertTrue(written['geolocation_fp']['enabled'])
        self.assertEqual('custom', written['geolocation_fp']['mode'])
        self.assertEqual(50.1109, written['geolocation_fp']['latitude'])
        self.assertEqual(8.6821, written['geolocation_fp']['longitude'])
        self.assertEqual(20, written['geolocation_fp']['accuracy'])
        # The time zone of the environment reaches the kernel as well.
        self.assertEqual('Europe/Berlin', written['timezone_fp']['timezone'])

    def test_without_a_position_the_module_stays_as_it_came(self):
        config = {
            'timezone': 'Europe/Berlin',
            'cdp_anti_detection': True,
            'fingerprint_config': {
                'canvas_fp': {'enabled': True},
                'webgl_fp': {'enabled': True},
                'gpu_fp': {'enabled': True},
                'audio_fp': {'enabled': True},
                'useragent_fp': {'enabled': True},
                'screen_fp': {'enabled': True},
                'webgpu_fp': {'enabled': True},
                'geolocation_fp': {'enabled': False, 'mode': 'custom'},
            },
        }
        path = server.write_fingerprint_config('geo-empty', config)
        written = json.loads(Path(path).read_text(encoding='utf-8'))
        self.assertFalse(written['geolocation_fp']['enabled'])

    def test_the_webrtc_address_is_the_address_of_the_proxy(self):
        config = {
            'timezone': 'Europe/Berlin',
            'cdp_anti_detection': True,
            'geo': {
                'latitude': 50.1109,
                'longitude': 8.6821,
                'timezone': 'Europe/Berlin',
                'ip': '203.0.113.7',
            },
            'fingerprint_config': {
                'canvas_fp': {'enabled': True},
                'webgl_fp': {'enabled': True},
                'gpu_fp': {'enabled': True},
                'audio_fp': {'enabled': True},
                'useragent_fp': {'enabled': True},
                'screen_fp': {'enabled': True},
                'webgpu_fp': {'enabled': True},
                'webrtc_fp': {'enabled': True, 'mode': 'block', 'ip': ''},
            },
        }
        path = server.write_fingerprint_config('webrtc-proxy', config)
        written = json.loads(Path(path).read_text(encoding='utf-8'))
        self.assertEqual(
            {'enabled': True, 'mode': 'mask', 'ip': '203.0.113.7'},
            written['webrtc_fp'],
        )

    def test_without_a_proxy_the_webrtc_address_is_not_answered_at_all(self):
        config = {
            'timezone': 'Europe/Berlin',
            'cdp_anti_detection': True,
            'fingerprint_config': {
                'canvas_fp': {'enabled': True},
                'webgl_fp': {'enabled': True},
                'gpu_fp': {'enabled': True},
                'audio_fp': {'enabled': True},
                'useragent_fp': {'enabled': True},
                'screen_fp': {'enabled': True},
                'webgpu_fp': {'enabled': True},
                'webrtc_fp': {'enabled': True, 'mode': 'mask', 'ip': '198.51.100.4'},
            },
        }
        path = server.write_fingerprint_config('webrtc-empty', config)
        written = json.loads(Path(path).read_text(encoding='utf-8'))
        self.assertEqual(
            {'enabled': True, 'mode': 'block', 'ip': ''},
            written['webrtc_fp'],
        )


class AutoGeoTest(GeoTestCase):
    """The position of an environment is read when the environment is saved.

    The lookup travels through the proxy of the environment, so the answer
    belongs to the environment and not to the computer of the manager.
    """

    def setUp(self):
        super().setUp()
        proxy_geo._CACHE.clear()
        self.services = proxy_geo.SERVICES
        proxy_geo.SERVICES = (('working', 'http://location.test/json', 'ip-api'),)
        self.addCleanup(lambda: setattr(proxy_geo, 'SERVICES', self.services))
        self.calls = []
        original = proxy_geo._fetch

        def fake_fetch(url, proxy, timeout, preproxy=None):
            self.calls.append(url)
            return 200, json.dumps(IP_API_PAYLOAD).encode()

        proxy_geo._fetch = fake_fetch
        self.addCleanup(lambda: setattr(proxy_geo, '_fetch', original))

    def base_config(self, **extra):
        config = {
            'proxy_server': 'socks5://127.0.0.1:1080',
            'proxy_username': '',
            'timezone': 'Asia/Shanghai',
        }
        config.update(extra)
        return config

    def test_the_position_and_the_time_zone_come_from_the_proxy(self):
        config = self.base_config()
        error = server.apply_proxy_geo(config)
        self.assertEqual('', error)
        self.assertEqual('Europe/Berlin', config['timezone'])
        self.assertEqual(50.1109, config['geo']['latitude'])
        self.assertEqual(8.6821, config['geo']['longitude'])
        self.assertEqual('203.0.113.7', config['geo']['ip'])
        self.assertEqual(1, len(self.calls))

    def test_a_position_that_is_known_is_not_read_again(self):
        old = self.base_config(
            geo={'latitude': 1.0, 'longitude': 2.0, 'ip': '198.51.100.4'},
        )
        config = self.base_config(geo=dict(old['geo']))
        error = server.apply_proxy_geo(config, old=old)
        self.assertEqual('', error)
        self.assertEqual([], self.calls)
        self.assertEqual(1.0, config['geo']['latitude'])

    def test_a_known_position_keeps_the_time_zone_of_the_exit_address(self):
        old = self.base_config(
            geo={
                'latitude': 1.0,
                'longitude': 2.0,
                'ip': '198.51.100.4',
                'timezone': 'Europe/Berlin',
            },
        )
        config = self.base_config(geo=dict(old['geo']), timezone='Asia/Shanghai')
        error = server.apply_proxy_geo(config, old=old)
        self.assertEqual('', error)
        self.assertEqual([], self.calls)
        # A time zone that was picked by hand would tell a site that the
        # machine sits somewhere else than the address it sees.
        self.assertEqual('Europe/Berlin', config['timezone'])

    def test_a_moved_proxy_is_read_again(self):
        old = self.base_config(
            geo={'latitude': 1.0, 'longitude': 2.0, 'ip': '198.51.100.4'},
        )
        config = self.base_config(
            proxy_server='socks5://127.0.0.1:1081', geo=dict(old['geo'])
        )
        server.apply_proxy_geo(config, old=old)
        self.assertEqual(1, len(self.calls))
        self.assertEqual('203.0.113.7', config['geo']['ip'])

    def test_without_a_proxy_the_position_of_the_machine_is_used(self):
        # Without a proxy the environment leaves the machine itself, so the
        # position of the machine is the position of the environment. The
        # time zone and the language follow that address, because a browser
        # that answers with the time of another place tells a site that the
        # machine sits somewhere else.
        config = self.base_config(proxy_server='', geo={'latitude': 1.0, 'longitude': 2.0})
        direct = self.patch_direct_lookup()
        error = server.apply_proxy_geo(config)
        self.assertEqual('', error)
        self.assertEqual(1, len(direct))
        self.assertEqual('203.0.113.7', config['geo']['ip'])
        self.assertEqual('Europe/Berlin', config['timezone'])
        self.assertEqual('de-DE,de,en-US,en', config['language'])
        self.assertEqual([], self.calls)

    def test_a_language_that_the_user_named_is_kept(self):
        # A language that the user named is the choice of the user, so the
        # place of the exit does not take it away. The choice is written down
        # with the language, so the place is written after it.
        config = self.base_config(
            proxy_server='', language='zh-CN,zh,en-US,en', language_auto=False
        )
        self.patch_direct_lookup()
        error = server.apply_proxy_geo(config)
        self.assertEqual('', error)
        self.assertEqual('zh-CN,zh,en-US,en', config['language'])
        # The time zone was not named, so it still follows the address.
        self.assertEqual('Europe/Berlin', config['timezone'])

    def test_the_default_of_the_form_is_not_a_language_of_the_user(self):
        # The form of the manager is filled with the default of the manager,
        # and a form that was not touched is not a choice of the user, so the
        # language follows the place of the exit.
        config = self.base_config(proxy_server='', language='zh-CN,zh,en-US,en')
        self.patch_direct_lookup()
        error = server.apply_proxy_geo(config)
        self.assertEqual('', error)
        self.assertEqual('de-DE,de,en-US,en', config['language'])
        self.assertEqual('Europe/Berlin', config['timezone'])

    def test_a_known_position_of_the_machine_is_not_read_again(self):
        old = self.base_config(
            proxy_server='',
            geo={
                'latitude': 1.0,
                'longitude': 2.0,
                'ip': '198.51.100.4',
                'timezone': 'Europe/Berlin',
            },
        )
        config = self.base_config(proxy_server='', geo=dict(old['geo']))
        direct = self.patch_direct_lookup()
        error = server.apply_proxy_geo(config, old=old)
        self.assertEqual('', error)
        self.assertEqual([], direct)
        self.assertEqual(1.0, config['geo']['latitude'])

    def patch_direct_lookup(self):
        """Answer the lookup of the machine instead of the one of a proxy."""
        direct = []

        def fake_direct(url, timeout):
            direct.append(url)
            return 200, json.dumps(IP_API_PAYLOAD).encode()

        original = proxy_geo._fetch_direct
        proxy_geo._fetch_direct = fake_direct
        self.addCleanup(lambda: setattr(proxy_geo, '_fetch_direct', original))
        return direct

    def test_a_service_that_does_not_answer_keeps_the_stored_position(self):
        def broken(url, proxy, timeout, preproxy=None):
            raise OSError('no answer')

        original = proxy_geo._fetch
        proxy_geo._fetch = broken
        try:
            config = self.base_config(
                geo={'latitude': 1.0, 'longitude': 2.0, 'ip': '198.51.100.4'}
            )
            error = server.apply_proxy_geo(config, old=self.base_config())
        finally:
            proxy_geo._fetch = original
        self.assertTrue(error)
        self.assertEqual(1.0, config['geo']['latitude'])
        self.assertEqual('Asia/Shanghai', config['timezone'])


def _pump(source, destination):
    """Copy one direction of a tunnel until it ends."""
    try:
        while True:
            data = source.recv(65536)
            if not data:
                break
            destination.sendall(data)
    except OSError:
        pass
    finally:
        try:
            destination.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def _pump_both(first, second):
    """Copy a tunnel in both directions until it ends."""
    forward = threading.Thread(target=_pump, args=(first, second), daemon=True)
    backward = threading.Thread(target=_pump, args=(second, first), daemon=True)
    forward.start()
    backward.start()
    # Both directions are waited for, so no thread is still at work when the
    # sockets are closed.
    forward.join(timeout=10)
    backward.join(timeout=10)


class FakeRelaySocks5(threading.Thread):
    """A SOCKS5 proxy that carries the connection to another proxy."""

    def __init__(self):
        super().__init__(daemon=True)
        self.requests = []
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(4)
        self.port = self.sock.getsockname()[1]

    def run(self):
        while True:
            try:
                connection, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(connection,), daemon=True).start()

    def _serve(self, connection):
        try:
            header = connection.recv(2)
            connection.recv(header[1])
            connection.sendall(b'\x05\x00')
            request = connection.recv(4)
            address_type = request[3]
            if address_type == 1:
                host = socket.inet_ntoa(connection.recv(4))
            elif address_type == 3:
                length = connection.recv(1)[0]
                host = connection.recv(length).decode()
            else:
                host = socket.inet_ntop(socket.AF_INET6, connection.recv(16))
            port = int.from_bytes(connection.recv(2), 'big')
            self.requests.append((host, port))
            connection.sendall(b'\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00')
            upstream = socket.create_connection((host, port), timeout=5)
            _pump_both(connection, upstream)
            upstream.close()
        except OSError:
            pass
        finally:
            try:
                connection.close()
            except OSError:
                pass

    def stop(self):
        try:
            self.sock.close()
        except OSError:
            pass


class PreproxyLookupTest(GeoTestCase):
    """The lookup goes over the preproxy.

    A proxy that is only reachable over the preproxy would answer nothing
    without it, so the position of the environment would stay unknown and its
    time zone would not follow the place of the exit address.
    """

    def test_the_request_reaches_the_proxy_over_the_preproxy(self):
        relay = FakeRelaySocks5()
        relay.start()
        proxy = FakeConnectProxy()
        proxy.start()
        try:
            status, _ = proxy_geo._fetch(
                'http://location.test/json',
                proxy_geo.parse_proxy(f'http://127.0.0.1:{proxy.port}'),
                5,
                proxy_geo.parse_proxy(f'socks5://127.0.0.1:{relay.port}'),
            )
        finally:
            relay.stop()
            proxy.stop()
        self.assertEqual(200, status)
        # The preproxy carried the connection to the proxy of the environment.
        self.assertEqual([('127.0.0.1', proxy.port)], relay.requests)
        # And that proxy opened the tunnel to the service.
        self.assertIn(b'CONNECT location.test:80', proxy.head)

    def test_the_preproxy_is_given_to_the_lookup(self):
        proxy_geo._CACHE.clear()
        services = proxy_geo.SERVICES
        proxy_geo.SERVICES = (('working', 'http://location.test/json', 'ip-api'),)
        self.addCleanup(lambda: setattr(proxy_geo, 'SERVICES', services))
        seen = []
        original = proxy_geo._fetch

        def fake_fetch(url, proxy, timeout, preproxy=None):
            seen.append(preproxy)
            return 200, json.dumps(IP_API_PAYLOAD).encode()

        proxy_geo._fetch = fake_fetch
        self.addCleanup(lambda: setattr(proxy_geo, '_fetch', original))
        place = proxy_geo.locate('127.0.0.1:1080', preproxy='socks5://127.0.0.1:1081')
        self.assertEqual('Europe/Berlin', place['timezone'])
        self.assertEqual(1, len(seen))
        self.assertIsNotNone(seen[0])
        self.assertEqual('127.0.0.1', seen[0].host)
        self.assertEqual(1081, seen[0].port)

    def test_a_lookup_without_a_preproxy_keeps_the_way_it_was(self):
        proxy_geo._CACHE.clear()
        services = proxy_geo.SERVICES
        proxy_geo.SERVICES = (('working', 'http://location.test/json', 'ip-api'),)
        self.addCleanup(lambda: setattr(proxy_geo, 'SERVICES', services))
        seen = []
        original = proxy_geo._fetch

        def fake_fetch(url, proxy, timeout, preproxy=None):
            seen.append(preproxy)
            return 200, json.dumps(IP_API_PAYLOAD).encode()

        proxy_geo._fetch = fake_fetch
        self.addCleanup(lambda: setattr(proxy_geo, '_fetch', original))
        proxy_geo.locate('127.0.0.1:1080')
        self.assertEqual([None], seen)

    def test_the_position_of_an_environment_goes_over_its_preproxy(self):
        seen = {}
        original = server.locate_proxy_exit

        def fake_locate(address, username, password, **kwargs):
            seen.update(kwargs)
            seen['address'] = address
            return {
                'latitude': 34.05,
                'longitude': -118.24,
                'ip': '203.0.113.7',
                'timezone': 'America/Los_Angeles',
            }

        server.locate_proxy_exit = fake_locate
        try:
            place = server.proxy_exit_place(
                {
                    'proxy_server': 'http://a.test:8080',
                    'proxy_preproxy': 'socks5://127.0.0.1:1080',
                    'proxy_preproxy_username': 'hop',
                },
                'the-secret',
                'the-hop-secret',
            )
        finally:
            server.locate_proxy_exit = original
        self.assertEqual('America/Los_Angeles', place['timezone'])
        self.assertEqual('socks5://127.0.0.1:1080', seen['preproxy'])
        self.assertEqual('hop', seen['preproxy_username'])
        self.assertEqual('the-hop-secret', seen['preproxy_password'])

    def test_the_time_zone_of_an_environment_follows_the_place_over_the_preproxy(self):
        proxy_geo._CACHE.clear()
        services = proxy_geo.SERVICES
        proxy_geo.SERVICES = (('working', 'http://location.test/json', 'ip-api'),)
        self.addCleanup(lambda: setattr(proxy_geo, 'SERVICES', services))
        original = proxy_geo._fetch

        def fake_fetch(url, proxy, timeout, preproxy=None):
            if preproxy is None:
                raise OSError('the proxy is not reachable without the preproxy')
            return 200, json.dumps(IP_API_PAYLOAD).encode()

        proxy_geo._fetch = fake_fetch
        self.addCleanup(lambda: setattr(proxy_geo, '_fetch', original))
        config = {
            'proxy_server': 'http://a.test:8080',
            'proxy_preproxy': 'socks5://127.0.0.1:1080',
        }
        error = server.apply_proxy_geo(config)
        self.assertEqual('', error)
        self.assertEqual('Europe/Berlin', config['timezone'])
        self.assertEqual('203.0.113.7', config['geo']['ip'])

    def test_the_position_of_one_chain_is_not_used_by_another(self):
        proxy_geo._CACHE.clear()
        services = proxy_geo.SERVICES
        proxy_geo.SERVICES = (('working', 'http://location.test/json', 'ip-api'),)
        self.addCleanup(lambda: setattr(proxy_geo, 'SERVICES', services))
        seen = []
        original = proxy_geo._fetch

        def fake_fetch(url, proxy, timeout, preproxy=None):
            seen.append(preproxy.port if preproxy is not None else None)
            return 200, json.dumps(IP_API_PAYLOAD).encode()

        proxy_geo._fetch = fake_fetch
        self.addCleanup(lambda: setattr(proxy_geo, '_fetch', original))
        # The same proxy over two different preproxies reaches two different
        # places, so the second lookup must not read the position of the
        # first one.
        proxy_geo.locate('127.0.0.1:1080', preproxy='socks5://127.0.0.1:1081')
        proxy_geo.locate('127.0.0.1:1080', preproxy='socks5://127.0.0.1:1082')
        self.assertEqual([1081, 1082], seen)
        # And a lookup without a preproxy keeps its own place as well.
        proxy_geo.locate('127.0.0.1:1080')
        self.assertEqual([1081, 1082, None], seen)


class LocateEndpointTest(GeoTestCase):
    """The endpoint of the manager that reads the position of a proxy.

    The form of the manager does not carry the credential of an environment
    that is edited, because the credential is never handed back to the
    browser. The endpoint therefore reads the one that is saved on this
    machine, and the preproxy of the environment is part of the lookup.
    """

    def setUp(self):
        super().setUp()
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        self.port = self.httpd.server_port
        self.worker = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.worker.start()
        # The cleanups run in the reverse order, so the thread that watches the
        # socket is stopped and waited for before the socket is closed.
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.worker.join, 10)
        self.addCleanup(self.httpd.shutdown)
        self.seen = {}
        original = server.locate_proxy_exit

        def fake_locate(address, username, password, **kwargs):
            self.seen.update(kwargs)
            self.seen['address'] = address
            self.seen['username'] = username
            self.seen['password'] = password
            return {
                'latitude': 34.05,
                'longitude': -118.24,
                'ip': '203.0.113.7',
                'timezone': 'America/Los_Angeles',
            }

        server.locate_proxy_exit = fake_locate
        self.addCleanup(lambda: setattr(server, 'locate_proxy_exit', original))

    def _post(self, body):
        connection = HTTPConnection('127.0.0.1', self.port, timeout=10)
        try:
            connection.request(
                'POST',
                '/api/proxy-locate',
                json.dumps(body).encode('utf-8'),
                {'Content-Type': 'application/json'},
            )
            response = connection.getresponse()
            payload = response.read().decode('utf-8')
            return response.status, json.loads(payload)
        finally:
            connection.close()

    def _environment(self, name, config):
        """Save an environment with the given configuration."""
        profile_id = f'geo-{name}-{int(time.time() * 1000)}'
        with server.db() as connection:
            connection.execute(
                'INSERT INTO profiles(id, config, status, created) VALUES(?,?,?,?)',
                (profile_id, json.dumps(config), 'stopped', time.time()),
            )
        self.addCleanup(
            lambda: self._remove(profile_id)
        )
        return profile_id

    def _remove(self, profile_id):
        with server.db() as connection:
            connection.execute('DELETE FROM profiles WHERE id=?', (profile_id,))

    def test_the_saved_credential_is_used_when_the_form_has_none(self):
        profile_id = self._environment(
            'saved',
            {
                'proxy_server': 'http://a.test:8080',
                'proxy_username': 'user',
                'proxy_secret': platform_compat.crypt('the-secret'),
                'proxy_preproxy': 'socks5://127.0.0.1:1080',
                'proxy_preproxy_username': 'hop',
                'proxy_preproxy_secret': platform_compat.crypt('the-hop-secret'),
            },
        )
        status, payload = self._post(
            {
                'profile_id': profile_id,
                'proxy_server': 'http://a.test:8080',
                'proxy_username': 'user',
            }
        )
        self.assertEqual(200, status)
        self.assertEqual('America/Los_Angeles', payload['timezone'])
        # The credential of the environment comes from this machine, not from
        # the form of the manager.
        self.assertEqual('the-secret', self.seen['password'])
        self.assertEqual('the-hop-secret', self.seen['preproxy_password'])
        self.assertEqual('socks5://127.0.0.1:1080', self.seen['preproxy'])
        self.assertEqual('hop', self.seen['preproxy_username'])

    def test_the_credential_of_the_form_wins_over_the_saved_one(self):
        profile_id = self._environment(
            'given',
            {
                'proxy_server': 'http://a.test:8080',
                'proxy_username': 'user',
                'proxy_secret': platform_compat.crypt('the-secret'),
                'proxy_preproxy_secret': platform_compat.crypt('the-hop-secret'),
            },
        )
        status, _ = self._post(
            {
                'profile_id': profile_id,
                'proxy_server': 'http://a.test:8080',
                'proxy_username': 'user',
                'proxy_password': 'the-new-secret',
                'proxy_preproxy_password': 'the-new-hop-secret',
            }
        )
        self.assertEqual(200, status)
        self.assertEqual('the-new-secret', self.seen['password'])
        self.assertEqual('the-new-hop-secret', self.seen['preproxy_password'])

    def test_a_new_environment_needs_no_saved_credential(self):
        status, payload = self._post(
            {
                'proxy_server': 'http://a.test:8080',
                'proxy_username': 'user',
                'proxy_password': 'the-secret',
                'proxy_preproxy': 'socks5://127.0.0.1:1080',
                'proxy_preproxy_password': 'the-hop-secret',
            }
        )
        self.assertEqual(200, status)
        self.assertEqual('the-secret', self.seen['password'])
        self.assertEqual('the-hop-secret', self.seen['preproxy_password'])

    def test_the_chain_of_a_proxy_of_the_library_is_used(self):
        proxy = server.create_saved_proxy(
            {
                'name': '东京主力',
                'server': 'http://prem.example.test:5959',
                'username': 'user',
                'password': 'the-secret',
                'preproxy': 'socks5h://127.0.0.1:1080',
                'preproxy_username': 'hop',
                'preproxy_password': 'the-hop-secret',
            }
        )
        self.addCleanup(lambda: server.delete_saved_proxy(proxy['id']))
        status, payload = self._post({'proxy_id': proxy['id']})
        self.assertEqual(200, status)
        self.assertEqual('America/Los_Angeles', payload['timezone'])
        # The whole chain of the library comes with it, so the lookup does not
        # need a credential that the client never holds.
        self.assertEqual('http://prem.example.test:5959', self.seen['address'])
        self.assertEqual('user', self.seen['username'])
        self.assertEqual('the-secret', self.seen['password'])
        self.assertEqual('socks5h://127.0.0.1:1080', self.seen['preproxy'])
        self.assertEqual('hop', self.seen['preproxy_username'])
        self.assertEqual('the-hop-secret', self.seen['preproxy_password'])


if __name__ == '__main__':
    unittest.main()
