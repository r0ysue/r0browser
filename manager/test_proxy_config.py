"""Regression tests for reading a proxy out of a text and for reaching it.

The text of the user comes in many shapes, and the way to the proxy is worked
out by the manager, so the user does not have to know it. The tests use a
proxy and a site of their own instead of real ones, so they never reach the
network.
"""

import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MANAGER_DIRECTORY = Path(__file__).resolve().parent
if str(MANAGER_DIRECTORY) not in sys.path:
    sys.path.insert(0, str(MANAGER_DIRECTORY))

# The service keeps its data in the user directory, so the test gets its own.
_DATA_DIRECTORY = tempfile.mkdtemp(prefix='r0browser-proxy-config-test-')
os.environ['CLEARCOTE_MANAGER_DATA'] = _DATA_DIRECTORY

import proxy_config  # noqa: E402
import proxy_geo  # noqa: E402

# The answer of the service of the test carries a position, the way the
# services of the world do.
TEST_PLACE = (
    '{"ip":"203.0.113.7","city":"测试市","region":"测试州","country":"测试国",'
    '"loc":"31.2,121.5","org":"测试 ISP","timezone":"Asia/Shanghai"}'
)

# The page of a site of the test answers with an address, the way the sites of
# the world do.
TEST_IP = '203.0.113.7'


def _free_port():
    """A port of this machine that nobody listens on."""
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class FakeSite:
    """A site of the test that answers with an address."""

    def __init__(self, body=None):
        self.body = (body if body is not None else f'IP: {TEST_IP}\n').encode('utf-8')
        self.port = _free_port()
        self.server = ThreadingHTTPServer(('127.0.0.1', self.port), _SiteHandler)
        self.server.site_body = self.body
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f'http://127.0.0.1:{self.port}/'

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class _SiteHandler(BaseHTTPRequestHandler):
    """The answer of the site of the test."""

    protocol_version = 'HTTP/1.1'

    def do_GET(self):  # noqa: N802 - the name is the one of the library
        body = self.server.site_body
        self.send_response(200)
        self.send_header('Content-Type', 'text/plain; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        """The test does not need a log of the server."""


class FakeProxy:
    """A proxy of the test that opens a tunnel and carries the connection.

    It behaves like a proxy of the world: the tunnel is carried to the
    address that is asked for, so the answer of the site of the test comes
    back.

    A provider of the world only takes the traffic that comes over a hop. The
    traffic of a hop carries a mark, and a proxy that asks for the mark
    refuses the traffic that comes straight from the machine.
    """

    def __init__(
        self,
        status='200 Connection established',
        refuse_status='',
        needs_mark='',
        adds_mark='',
    ):
        self.status = status
        self.refuse_status = refuse_status
        self.needs_mark = needs_mark
        self.adds_mark = adds_mark
        self.port = _free_port()
        self.socket = socket.socket()
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind(('127.0.0.1', self.port))
        self.socket.listen(8)
        self.running = True
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    @property
    def server(self):
        return f'127.0.0.1:{self.port}'

    def _serve(self):
        while self.running:
            try:
                connection, _ = self.socket.accept()
            except OSError:
                return
            threading.Thread(
                target=self._handle, args=(connection,), daemon=True
            ).start()

    def _handle(self, connection):
        connection.settimeout(10.0)
        try:
            head = self._read_head(connection)
            if head.startswith('CONNECT'):
                target = head.split(' ')[1]
                refusal = self.refuse_status
                if self.needs_mark and self.needs_mark not in head:
                    # The traffic does not come over a hop, so it is refused.
                    refusal = refusal or '403 Forbidden'
                if refusal:
                    connection.sendall(
                        f'HTTP/1.1 {refusal}\r\n\r\n'.encode('utf-8')
                    )
                    return
                connection.sendall(f'HTTP/1.1 {self.status}\r\n\r\n'.encode('utf-8'))
                self._carry(connection, target)
                return
            body = f'IP: {TEST_IP}\n'.encode('utf-8')
            connection.sendall(
                b'HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\n'
                + f'Content-Length: {len(body)}\r\n\r\n'.encode('utf-8')
                + body
            )
        except OSError:
            pass
        finally:
            try:
                connection.close()
            except OSError:
                pass

    def _carry(self, connection, target):
        """Carry the connection to the address that is asked for."""
        host, _, port = target.rpartition(':')
        try:
            upstream = socket.create_connection((host, int(port)), timeout=10.0)
        except (OSError, ValueError):
            return
        try:
            head = self._read_head(connection)
            if self.adds_mark:
                # The traffic of a hop carries the mark of the hop.
                head = head.replace('\r\n', f'\r\n{self.adds_mark}\r\n', 1)
            upstream.sendall(head.encode('utf-8'))
        except OSError:
            return

        def pipe(source, sink):
            try:
                while True:
                    data = source.recv(4096)
                    if not data:
                        break
                    sink.sendall(data)
            except OSError:
                pass
            finally:
                try:
                    sink.shutdown(socket.SHUT_WR)
                except OSError:
                    pass

        threading.Thread(
            target=pipe, args=(connection, upstream), daemon=True
        ).start()
        pipe(upstream, connection)
        try:
            upstream.close()
        except OSError:
            pass

    @staticmethod
    def _read_head(connection):
        data = b''
        try:
            while b'\r\n\r\n' not in data and len(data) < 8192:
                chunk = connection.recv(1024)
                if not chunk:
                    break
                data += chunk
        except OSError:
            return ''
        return data.decode('utf-8', 'replace')

    def stop(self):
        self.running = False
        try:
            self.socket.close()
        except OSError:
            pass


class ParseTextTest(unittest.TestCase):
    """The text of the user is read as a proxy, whatever shape it has."""

    def test_host_port_user_pass_and_refresh_url(self):
        parsed = proxy_config.parse_proxy_text(
            '192.168.0.1:8000:user:pass@[https://provider.example/api]'
        )
        self.assertEqual(parsed['scheme'], 'http')
        self.assertEqual(parsed['host'], '192.168.0.1')
        self.assertEqual(parsed['port'], 8000)
        self.assertEqual(parsed['username'], 'user')
        self.assertEqual(parsed['password'], 'pass')
        self.assertEqual(parsed['refresh_url'], 'https://provider.example/api')
        self.assertEqual(parsed['ip_version'], 'ipv4')

    def test_user_pass_in_front_of_the_address(self):
        parsed = proxy_config.parse_proxy_text(
            'user:pass@192.168.0.1:8000[https://provider.example/api]'
        )
        self.assertEqual(parsed['host'], '192.168.0.1')
        self.assertEqual(parsed['port'], 8000)
        self.assertEqual(parsed['username'], 'user')
        self.assertEqual(parsed['password'], 'pass')
        self.assertEqual(parsed['refresh_url'], 'https://provider.example/api')

    def test_scheme_with_a_credential(self):
        parsed = proxy_config.parse_proxy_text(
            'socks5://user:pass@192.168.0.1:8000'
        )
        self.assertEqual(parsed['scheme'], 'socks5')
        self.assertEqual(parsed['username'], 'user')
        self.assertEqual(parsed['password'], 'pass')
        self.assertEqual(parsed['refresh_url'], '')

    def test_user_pass_in_front_without_a_scheme(self):
        parsed = proxy_config.parse_proxy_text('user:pass@192.168.0.1:8000')
        self.assertEqual(parsed['scheme'], 'http')
        self.assertEqual(parsed['host'], '192.168.0.1')
        self.assertEqual(parsed['port'], 8000)
        self.assertEqual(parsed['username'], 'user')
        self.assertEqual(parsed['password'], 'pass')

    def test_host_port_user_and_password(self):
        parsed = proxy_config.parse_proxy_text('192.168.0.1:8000:user:pass')
        self.assertEqual(parsed['host'], '192.168.0.1')
        self.assertEqual(parsed['port'], 8000)
        self.assertEqual(parsed['username'], 'user')
        self.assertEqual(parsed['password'], 'pass')

    def test_host_and_port_only(self):
        parsed = proxy_config.parse_proxy_text('192.168.0.1:8000')
        self.assertEqual(parsed['host'], '192.168.0.1')
        self.assertEqual(parsed['port'], 8000)
        self.assertEqual(parsed['username'], '')
        self.assertEqual(parsed['password'], '')

    def test_an_address_of_the_next_proxy_behind_an_at_sign(self):
        parsed = proxy_config.parse_proxy_text(
            '192.168.0.1:8000:user:pass@https://provider.example/api'
        )
        self.assertEqual(parsed['host'], '192.168.0.1')
        self.assertEqual(parsed['refresh_url'], 'https://provider.example/api')

    def test_an_address_of_ipv6(self):
        parsed = proxy_config.parse_proxy_text('[2001:db8::1]:8000')
        self.assertEqual(parsed['host'], '2001:db8::1')
        self.assertEqual(parsed['port'], 8000)
        self.assertEqual(parsed['ip_version'], 'ipv6')
        self.assertEqual(parsed['server'], 'http://[2001:db8::1]:8000')

    def test_an_address_of_ipv6_with_a_credential(self):
        parsed = proxy_config.parse_proxy_text(
            'socks5://user:pass@[2001:db8::1]:1080'
        )
        self.assertEqual(parsed['host'], '2001:db8::1')
        self.assertEqual(parsed['port'], 1080)
        self.assertEqual(parsed['username'], 'user')
        self.assertEqual(parsed['password'], 'pass')

    def test_text_without_a_port_is_refused(self):
        with self.assertRaises(proxy_config.ProxyTextError):
            proxy_config.parse_proxy_text('192.168.0.1')

    def test_empty_text_is_refused(self):
        with self.assertRaises(proxy_config.ProxyTextError):
            proxy_config.parse_proxy_text('   ')

    def test_a_protocol_that_is_not_supported_is_refused(self):
        with self.assertRaises(proxy_config.ProxyTextError):
            proxy_config.parse_proxy_text('ftp://192.168.0.1:8000')


class FormatTest(unittest.TestCase):
    """The parts of a proxy are put back into one address."""

    def test_an_address_of_ipv6_is_put_in_brackets(self):
        self.assertEqual(
            proxy_config.format_proxy('socks5', '2001:db8::1', 1080),
            'socks5://[2001:db8::1]:1080',
        )

    def test_a_port_out_of_range_is_refused(self):
        with self.assertRaises(proxy_config.ProxyTextError):
            proxy_config.format_proxy('http', '127.0.0.1', 70000)


class VersionTest(unittest.TestCase):
    """The kind of an address is told apart."""

    def test_the_kinds_of_an_address(self):
        self.assertEqual(proxy_config.ip_version('192.168.0.1'), 'ipv4')
        self.assertEqual(proxy_config.ip_version('2001:db8::1'), 'ipv6')
        self.assertEqual(proxy_config.ip_version('[2001:db8::1]'), 'ipv6')
        self.assertEqual(proxy_config.ip_version('proxy.example'), '')


class RouteTest(unittest.TestCase):
    """The ways to the proxy are worked out by the manager."""

    def test_the_direct_way_comes_first(self):
        routes = proxy_config.routes('192.168.0.1:8000', candidates=[])
        self.assertEqual(len(routes), 1)
        self.assertEqual(routes[0]['preproxy'], '')
        self.assertEqual(routes[0]['source'], '直连')

    def test_a_named_hop_is_the_only_way(self):
        routes = proxy_config.routes(
            '192.168.0.1:8000',
            preproxy='socks5://127.0.0.1:1080',
            candidates=[{'address': '127.0.0.1:7890', 'scheme': '', 'source': '本机'}],
        )
        self.assertEqual(len(routes), 1)
        self.assertEqual(routes[0]['preproxy'], 'socks5://127.0.0.1:1080')
        self.assertEqual(routes[0]['source'], '指定的前置代理')

    def test_a_proxy_of_the_machine_is_tried_with_both_protocols(self):
        routes = proxy_config.routes(
            '192.168.0.1:8000',
            candidates=[{'address': '127.0.0.1:1080', 'scheme': '', 'source': '本机'}],
        )
        self.assertEqual(len(routes), 3)
        # A candidate that names no protocol is asked with SOCKS5 first,
        # because that is what the usual programs of this kind listen with.
        self.assertEqual(routes[1]['preproxy'], 'socks5://127.0.0.1:1080')
        self.assertEqual(routes[2]['preproxy'], 'http://127.0.0.1:1080')

    def test_a_proxy_that_is_named_as_a_socks_proxy_comes_first_that_way(self):
        routes = proxy_config.routes(
            '192.168.0.1:8000',
            candidates=[{'address': '127.0.0.1:1080', 'scheme': 'socks5', 'source': '本机'}],
        )
        self.assertEqual(routes[1]['preproxy'], 'socks5://127.0.0.1:1080')

    def test_the_credential_of_a_proxy_of_the_machine_is_kept(self):
        routes = proxy_config.routes(
            '192.168.0.1:8000',
            candidates=[
                {'address': 'user:pass@127.0.0.1:1080', 'scheme': '', 'source': '本机'}
            ],
        )
        self.assertEqual(routes[1]['preproxy_username'], 'user')
        self.assertEqual(routes[1]['preproxy_password'], 'pass')


class SiteTest(unittest.TestCase):
    """The site of a check is looked up by its name."""

    def test_a_known_site_is_found(self):
        self.assertEqual(proxy_config.site_by_id('cip')['name'], 'cip.cc')

    def test_an_unknown_site_falls_back_to_the_first_one(self):
        self.assertEqual(proxy_config.site_by_id('nonsense')['id'], 'cip')

    def test_cip_is_the_site_a_check_uses_by_default(self):
        self.assertEqual(proxy_config.site_by_id('')['id'], 'cip')
        self.assertEqual(proxy_config.CHECK_SITES[0]['id'], 'cip')


class ExtractTest(unittest.TestCase):
    """The address the world sees is read out of the answer of a site."""

    def test_an_address_of_ipv4(self):
        self.assertEqual(
            proxy_config.extract_ip('IP\t: 203.0.113.7\n地址\t: 日本'),
            '203.0.113.7',
        )

    def test_text_without_an_address(self):
        self.assertEqual(proxy_config.extract_ip('没有地址'), '')


class RefreshTest(unittest.TestCase):
    """The provider is asked for a new address of the proxy."""

    def setUp(self):
        self.site = FakeSite(body='198.51.100.9')
        self.addCleanup(self.site.stop)

    def test_the_port_of_the_proxy_is_kept(self):
        result = proxy_config.refresh_proxy_ip(
            self.site.url,
            'http://192.168.0.1:8000',
            'user',
            'pass',
        )
        self.assertEqual(result['host'], '198.51.100.9')
        self.assertEqual(result['port'], 8000)
        self.assertEqual(result['ip_version'], 'ipv4')
        self.assertEqual(result['server'], 'http://198.51.100.9:8000')

    def test_an_address_without_a_refresh_address_is_refused(self):
        with self.assertRaises(proxy_config.ProxyTextError):
            proxy_config.refresh_proxy_ip('', 'http://192.168.0.1:8000')

    def test_a_page_without_an_address_is_refused(self):
        empty = FakeSite(body='没有地址')
        self.addCleanup(empty.stop)
        with self.assertRaises(proxy_config.ProxyTextError):
            proxy_config.refresh_proxy_ip(empty.url, 'http://192.168.0.1:8000')


class CheckTest(unittest.TestCase):
    """The proxy is checked over the way that works."""

    def setUp(self):
        self.site = FakeSite()
        self.addCleanup(self.site.stop)
        self.place_site = FakeSite(body=TEST_PLACE)
        self.addCleanup(self.place_site.stop)
        self.proxy = FakeProxy()
        self.addCleanup(self.proxy.stop)
        self.saved_sites = proxy_config.CHECK_SITES
        proxy_config.CHECK_SITES = (
            {'id': 'test', 'name': '测试站', 'url': self.site.url},
        )
        self.addCleanup(self.restore_sites)
        # The services of the world are not asked, because a test never
        # reaches the network.
        self.saved_services = proxy_geo.SERVICES
        proxy_geo.SERVICES = (
            ('test', self.place_site.url, 'ipinfo'),
        )
        self.addCleanup(self.restore_services)

    def restore_sites(self):
        proxy_config.CHECK_SITES = self.saved_sites

    def restore_services(self):
        proxy_geo.SERVICES = self.saved_services

    def test_a_proxy_that_works_is_found(self):
        # Only the loopback fixture participates in this direct-route test.
        # A system proxy may otherwise win the parallel probe on a developer PC.
        result = proxy_config.check_proxy(f'http://{self.proxy.server}', candidates=[])
        self.assertTrue(result['ok'])
        self.assertEqual(result['ip'], TEST_IP)
        self.assertEqual(result['route'], '直连')
        self.assertEqual(result['preproxy'], '')
        self.assertEqual(result['country'], '测试国')
        self.assertEqual(result['timezone'], 'Asia/Shanghai')

    def test_a_proxy_that_refuses_is_reported(self):
        refusing = FakeProxy(refuse_status='407 Proxy Authentication Required')
        self.addCleanup(refusing.stop)
        with self.assertRaises(proxy_config.ProxyTextError) as caught:
            proxy_config.check_proxy(f'http://{refusing.server}', candidates=[])
        self.assertIn('直连', str(caught.exception))

    def test_the_hop_that_carries_the_connection_is_returned(self):
        # The provider only takes the traffic that comes over a hop, the way a
        # provider of the world refuses the traffic of a country it does not
        # serve. The hop of the machine is the way that works.
        provider = FakeProxy(needs_mark='X-Test-Hop: 1')
        self.addCleanup(provider.stop)
        hop = FakeProxy(adds_mark='X-Test-Hop: 1')
        self.addCleanup(hop.stop)
        result = proxy_config.check_proxy(
            f'http://{provider.server}',
            candidates=[
                {
                    'address': hop.server,
                    'scheme': 'http',
                    'source': '本机端口',
                }
            ],
        )
        self.assertTrue(result['ok'])
        self.assertEqual(result['preproxy'], f'http://{hop.server}')
        self.assertIn('经系统代理', result['route'])

    def test_the_route_that_does_not_work_is_looked_for_first(self):
        # The direct way is refused, so the proxies of the machine are tried
        # until one of them carries the connection.
        provider = FakeProxy(needs_mark='X-Test-Hop: 1')
        self.addCleanup(provider.stop)
        hop = FakeProxy(adds_mark='X-Test-Hop: 1')
        self.addCleanup(hop.stop)
        found = proxy_config.resolve_route(
            f'http://{provider.server}',
            candidates=[
                {
                    'address': hop.server,
                    'scheme': 'http',
                    'source': '本机端口',
                }
            ],
        )
        self.assertTrue(found['ok'])
        self.assertEqual(found['preproxy'], f'http://{hop.server}')
        self.assertIn('直连', '；'.join(found['problems']))

    def test_a_proxy_that_is_not_there_is_reported(self):
        port = _free_port()
        with self.assertRaises(proxy_config.ProxyTextError):
            proxy_config.check_proxy(f'http://127.0.0.1:{port}', candidates=[])


class DetectPreproxyTest(unittest.TestCase):
    """The hop that the proxy needs is worked out."""

    def setUp(self):
        self.site = FakeSite()
        self.addCleanup(self.site.stop)
        self.place_site = FakeSite(body=TEST_PLACE)
        self.addCleanup(self.place_site.stop)
        self.saved_sites = proxy_config.CHECK_SITES
        proxy_config.CHECK_SITES = (
            {'id': 'test', 'name': '测试站', 'url': self.site.url},
        )
        self.addCleanup(self.restore_sites)
        self.saved_services = proxy_geo.SERVICES
        proxy_geo.SERVICES = (
            ('test', self.place_site.url, 'ipinfo'),
        )
        self.addCleanup(self.restore_services)

    def restore_sites(self):
        proxy_config.CHECK_SITES = self.saved_sites

    def restore_services(self):
        proxy_geo.SERVICES = self.saved_services

    def test_a_proxy_that_works_needs_no_hop(self):
        proxy = FakeProxy()
        self.addCleanup(proxy.stop)
        found = proxy_config.detect_preproxy(f'http://{proxy.server}', candidates=[])
        self.assertTrue(found['ok'])
        self.assertEqual(found['preproxy'], '')

    def test_a_proxy_that_needs_a_hop_is_found(self):
        provider = FakeProxy(needs_mark='X-Test-Hop: 1')
        self.addCleanup(provider.stop)
        hop = FakeProxy(adds_mark='X-Test-Hop: 1')
        self.addCleanup(hop.stop)
        found = proxy_config.detect_preproxy(
            f'http://{provider.server}',
            candidates=[
                {
                    'address': hop.server,
                    'scheme': 'http',
                    'source': '本机端口',
                }
            ],
        )
        self.assertTrue(found['ok'])
        self.assertEqual(found['preproxy'], f'http://{hop.server}')

    def test_a_proxy_that_is_not_there_is_reported(self):
        port = _free_port()
        found = proxy_config.detect_preproxy(f'http://127.0.0.1:{port}', candidates=[])
        self.assertFalse(found['ok'])
        self.assertEqual(found['preproxy'], '')
        self.assertTrue(found['error'])


class QuietProxy:
    """A proxy of the test that accepts a connection and stays quiet."""

    def __init__(self):
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.bind(('127.0.0.1', 0))
        self._server.listen(8)
        self._server.settimeout(0.5)
        self.port = self._server.getsockname()[1]
        self._held = []
        self.accepted = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._accept, daemon=True)
        self._thread.start()

    def _accept(self):
        while not self._stop.is_set():
            try:
                connection, _ = self._server.accept()
            except OSError:
                return
            self._held.append(connection)
            self.accepted.set()

    def stop(self):
        self._stop.set()
        try:
            self._server.close()
        except OSError:
            pass
        for connection in self._held:
            try:
                connection.close()
            except OSError:
                pass

    def hang_up(self):
        """Close the connections that were accepted, without a word."""
        for connection in self._held:
            try:
                connection.close()
            except OSError:
                pass
        self._held = []


class ParallelRouteTest(unittest.TestCase):
    """The ways to the proxy are asked at the same time.

    A machine names a dozen local ports that nothing listens on. Asked one
    after the other, every one of them would make the check wait, and a check
    of a few seconds would become a check of minutes.
    """

    def setUp(self):
        self.saved_probe = proxy_config.probe_route
        self.addCleanup(self.restore_probe)

    def restore_probe(self):
        proxy_config.probe_route = self.saved_probe

    def test_the_ways_are_asked_at_the_same_time(self):
        def probe(proxy, route, url, timeout, server):
            time.sleep(0.4)
            return '', '不行'

        proxy_config.probe_route = probe
        start = time.time()
        found = proxy_config.resolve_route(
            'http://proxy.example.test:8000',
            candidates=[
                {'address': f'127.0.0.1:{port}', 'scheme': '', 'source': f'本机 {port}'}
                for port in (1080, 1081, 1082, 1083)
            ],
        )
        elapsed = time.time() - start
        self.assertFalse(found['ok'])
        # Nine ways of half a second each. Asked together they take half a
        # second, asked one after the other they take four and a half.
        self.assertLess(elapsed, 2.0)

    def test_the_way_that_answers_first_is_kept(self):
        def probe(proxy, route, url, timeout, server):
            if route['preproxy'] == 'socks5://127.0.0.1:1081':
                time.sleep(0.3)
                return '203.0.113.9', ''
            return '', '不行'

        proxy_config.probe_route = probe
        found = proxy_config.resolve_route(
            'http://proxy.example.test:8000',
            candidates=[
                {'address': '127.0.0.1:1080', 'scheme': '', 'source': '本机 1080'},
                {'address': '127.0.0.1:1081', 'scheme': '', 'source': '本机 1081'},
            ],
        )
        self.assertTrue(found['ok'])
        self.assertEqual(found['ip'], '203.0.113.9')
        self.assertEqual(found['preproxy'], 'socks5://127.0.0.1:1081')

    def test_the_way_the_user_expects_wins_when_several_answer(self):
        def probe(proxy, route, url, timeout, server):
            return '203.0.113.9', ''

        proxy_config.probe_route = probe
        found = proxy_config.resolve_route(
            'http://proxy.example.test:8000',
            candidates=[
                {'address': '127.0.0.1:1080', 'scheme': '', 'source': '本机 1080'},
            ],
        )
        self.assertTrue(found['ok'])
        self.assertEqual(found['route'], '直连')
        self.assertEqual(found['preproxy'], '')

    def test_a_way_that_raises_does_not_stop_the_others(self):
        def probe(proxy, route, url, timeout, server):
            if route['preproxy'] == 'socks5://127.0.0.1:1080':
                raise RuntimeError('这条路坏了')
            return '', '不行'

        proxy_config.probe_route = probe
        found = proxy_config.resolve_route(
            'http://proxy.example.test:8000',
            candidates=[
                {'address': '127.0.0.1:1080', 'scheme': '', 'source': '本机 1080'},
            ],
        )
        self.assertFalse(found['ok'])
        self.assertTrue(found['error'])

    def test_the_socks_way_is_asked_before_the_http_one(self):
        asked = []
        lock = threading.Lock()

        def probe(proxy, route, url, timeout, server):
            with lock:
                asked.append(route['preproxy'])
            return '', '不行'

        proxy_config.probe_route = probe
        proxy_config.resolve_route(
            'http://proxy.example.test:8000',
            candidates=[
                {'address': '127.0.0.1:1080', 'scheme': '', 'source': '本机 1080'},
            ],
        )
        # The way that speaks SOCKS5 is asked first, because that is what the
        # usual programs of this kind listen with. The way that speaks HTTP
        # is only asked when the first round found nothing.
        self.assertIn('socks5://127.0.0.1:1080', asked)
        if 'http://127.0.0.1:1080' in asked:
            self.assertLess(
                asked.index('socks5://127.0.0.1:1080'),
                asked.index('http://127.0.0.1:1080'),
            )

    def test_a_way_whose_tunnel_broke_is_asked_again(self):
        counts = {}
        lock = threading.Lock()

        def probe(proxy, route, url, timeout, server):
            with lock:
                counts[route['preproxy']] = counts.get(route['preproxy'], 0) + 1
            if route['preproxy'] == 'socks5://127.0.0.1:1080':
                return '', 'socks5://127.0.0.1:1080：代理拒绝建立隧道（HTTP/1.1 502 Bad Gateway）'
            return '', '不行'

        proxy_config.probe_route = probe
        proxy_config.resolve_route(
            'http://proxy.example.test:8000',
            candidates=[
                {'address': '127.0.0.1:1080', 'scheme': '', 'source': '本机 1080'},
            ],
        )
        self.assertEqual(counts.get('socks5://127.0.0.1:1080'), 2)

    def test_a_way_that_refused_is_not_asked_again(self):
        counts = {}
        lock = threading.Lock()

        def probe(proxy, route, url, timeout, server):
            with lock:
                counts[route['preproxy']] = counts.get(route['preproxy'], 0) + 1
            if route['preproxy'] == 'socks5://127.0.0.1:1080':
                return '', 'socks5://127.0.0.1:1080：代理拒绝建立隧道（HTTP/1.1 403 Forbidden）'
            return '', '不行'

        proxy_config.probe_route = probe
        proxy_config.resolve_route(
            'http://proxy.example.test:8000',
            candidates=[
                {'address': '127.0.0.1:1080', 'scheme': '', 'source': '本机 1080'},
            ],
        )
        self.assertEqual(counts.get('socks5://127.0.0.1:1080'), 1)


class QuietProxyTest(unittest.TestCase):
    """A proxy that says nothing is told apart from one that refuses."""

    def test_a_proxy_that_stays_quiet_is_a_timeout(self):
        quiet = QuietProxy()
        self.addCleanup(quiet.stop)
        sock = socket.create_connection(('127.0.0.1', quiet.port), timeout=5)
        self.addCleanup(sock.close)
        sock.settimeout(0.3)
        with self.assertRaises(proxy_geo.ProxyLocationError) as caught:
            proxy_geo._read_head(sock)
        self.assertIn('没有在规定时间内回应', str(caught.exception))

    def test_a_proxy_that_hangs_up_is_told_apart(self):
        quiet = QuietProxy()
        self.addCleanup(quiet.stop)
        sock = socket.create_connection(('127.0.0.1', quiet.port), timeout=5)
        self.addCleanup(sock.close)
        sock.settimeout(5)
        # connect() can return before the server thread has retained the socket.
        self.assertTrue(quiet.accepted.wait(5), 'fixture did not accept the connection')
        quiet.hang_up()
        with self.assertRaises(proxy_geo.ProxyLocationError) as caught:
            proxy_geo._read_head(sock)
        self.assertIn('关闭了连接', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
