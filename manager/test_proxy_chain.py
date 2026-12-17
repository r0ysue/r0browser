"""Tests for the chained proxy of the kernel.

The chain is checked against small stand-ins for the three parties of a
request: a SOCKS5 proxy that carries the connection, an HTTP proxy that owns
the exit address and a web server that answers at the end.
"""

import base64
import http.client
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

_DATA_DIRECTORY = tempfile.mkdtemp(prefix='r0browser-preproxy-test-')
os.environ.setdefault('CLEARCOTE_MANAGER_DATA', _DATA_DIRECTORY)

from manager.proxy_chain import (  # noqa: E402
    ProxyChain,
    ProxyChainError,
    _read_header,
    _with_proxy_authorization,
)


def _pipe(source, destination):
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


def _pipe_both(first, second):
    """Copy a tunnel in both directions until it ends."""
    forward = threading.Thread(target=_pipe, args=(first, second), daemon=True)
    forward.start()
    _pipe(second, first)
    forward.join(timeout=10)


class _Server(threading.Thread):
    """A small server that keeps the requests it has seen."""

    def __init__(self):
        super().__init__(daemon=True)
        self.requests = []
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(('127.0.0.1', 0))
        self.server.listen(16)
        self.server.settimeout(0.3)

    def address(self):
        return '127.0.0.1:%d' % self.server.getsockname()[1]

    @property
    def port(self):
        return self.server.getsockname()[1]

    def run(self):
        while True:
            try:
                connection, _ = self.server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(
                target=self._handle, args=(connection,), daemon=True
            ).start()

    def _handle(self, connection):
        raise NotImplementedError

    def stop(self):
        try:
            self.server.close()
        except OSError:
            pass


class FakeTarget(_Server):
    """A web server that answers every request with the same text."""

    def __init__(self, body=b'hello from the target'):
        super().__init__()
        self.body = body

    def _handle(self, connection):
        try:
            head, _ = _read_header(connection)
            self.requests.append(head)
            connection.sendall(
                b'HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s'
                % (len(self.body), self.body)
            )
        except (OSError, ValueError):
            pass
        finally:
            connection.close()


def _take(connection, count):
    """Read exactly count bytes from a connection."""
    data = b''
    while len(data) < count:
        chunk = connection.recv(count - len(data))
        if not chunk:
            raise ValueError('the connection ended early')
        data += chunk
    return data


class FakeSocks5(_Server):
    """A SOCKS5 proxy that remembers where it was asked to go.

    A proxy that is given a credential answers with the method of RFC 1929
    and reads the name and the password as two fields that each carry their
    own length.
    """

    def __init__(self, username='', password=''):
        super().__init__()
        self.username = username
        self.password = password
        self.credentials = []

    def url(self):
        return 'socks5://' + self.address()

    def _handle(self, connection):
        try:
            greeting = _take(connection, 2)
            methods = _take(connection, greeting[1])
            if self.username:
                if 2 not in methods:
                    connection.sendall(b'\x05\xff')
                    return
                connection.sendall(b'\x05\x02')
                if _take(connection, 1) != b'\x01':
                    return
                user = _take(connection, _take(connection, 1)[0]).decode('utf-8')
                secret = _take(connection, _take(connection, 1)[0]).decode('utf-8')
                self.credentials.append((user, secret))
                if user != self.username or secret != self.password:
                    connection.sendall(b'\x01\x01')
                    return
                connection.sendall(b'\x01\x00')
            else:
                connection.sendall(b'\x05\x00')
            _take(connection, 4)
            length = _take(connection, 1)[0]
            host = _take(connection, length).decode('utf-8')
            port = int.from_bytes(_take(connection, 2), 'big')
            self.requests.append((host, port))
            connection.sendall(b'\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x00')
            upstream = socket.create_connection((host, port), timeout=5)
            _pipe_both(connection, upstream)
            upstream.close()
        except (OSError, ValueError):
            pass
        finally:
            connection.close()


class FakeHttpProxy(_Server):
    """An HTTP proxy that owns the exit address and may ask for a credential."""

    def __init__(self, username='', password=''):
        super().__init__()
        self.username = username
        self.password = password

    def url(self):
        return 'http://' + self.address()

    def _handle(self, connection):
        try:
            head, rest = _read_header(connection)
            self.requests.append(head)
            if self.username and not self._authorized(head):
                connection.sendall(b'HTTP/1.1 407 Proxy Authentication Required\r\n\r\n')
                return
            parts = head.split(b'\r\n', 1)[0].decode('latin-1').split()
            if len(parts) < 2 or parts[0].upper() != 'CONNECT':
                connection.sendall(b'HTTP/1.1 405 Method Not Allowed\r\n\r\n')
                return
            host, _, port = parts[1].rpartition(':')
            upstream = socket.create_connection((host, int(port)), timeout=5)
            connection.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
            if rest:
                upstream.sendall(rest)
            _pipe_both(connection, upstream)
            upstream.close()
        except (OSError, ValueError):
            pass
        finally:
            connection.close()

    def _authorized(self, head):
        secret = base64.b64encode(
            f'{self.username}:{self.password}'.encode('utf-8')
        ).decode('ascii')
        # The name of the header is read without its case, but the credential
        # itself is compared as it is, because a base64 text is case sensitive.
        for line in head.split(b'\r\n'):
            if line.lower().startswith(b'proxy-authorization:'):
                return line.split(b':', 1)[1].strip() == f'Basic {secret}'.encode('ascii')
        return False


def _get_through(proxy_address, url):
    """Send one request to a proxy and return the body of the answer."""
    host, _, port = proxy_address.rpartition(':')
    connection = http.client.HTTPConnection(host, int(port), timeout=20)
    try:
        connection.request('GET', url)
        response = connection.getresponse()
        return response.read()
    finally:
        connection.close()


class ProxyChainTests(unittest.TestCase):
    def test_the_request_travels_over_the_preproxy_to_the_proxy_of_the_environment(self):
        target = FakeTarget()
        target.start()
        upstream = FakeHttpProxy('user', 'secret')
        upstream.start()
        preproxy = FakeSocks5()
        preproxy.start()
        chain = ProxyChain(
            upstream.url(),
            'user',
            'secret',
            preproxy=preproxy.url(),
        )
        address = chain.start()
        try:
            body = _get_through(address, f'http://127.0.0.1:{target.port}/hello')
        finally:
            chain.stop()

        self.assertEqual(b'hello from the target', body)
        # The preproxy carried the connection to the proxy of the environment.
        self.assertEqual([('127.0.0.1', upstream.port)], preproxy.requests)
        # The proxy of the environment opened the tunnel to the target.
        self.assertIn(b'CONNECT 127.0.0.1:%d' % target.port, upstream.requests[0])
        # The credential of that proxy travelled with the request.
        self.assertIn(b'proxy-authorization:', upstream.requests[0].lower())
        # The target was asked over that tunnel, so the path is the plain one.
        self.assertIn(b'GET /hello', target.requests[0])

    def test_without_a_preproxy_the_proxy_of_the_environment_is_reached_directly(self):
        target = FakeTarget()
        target.start()
        upstream = FakeHttpProxy()
        upstream.start()
        preproxy = FakeSocks5()
        preproxy.start()
        chain = ProxyChain(upstream.url())
        address = chain.start()
        try:
            body = _get_through(address, f'http://127.0.0.1:{target.port}/hello')
        finally:
            chain.stop()

        self.assertEqual(b'hello from the target', body)
        self.assertEqual([], preproxy.requests)

    def test_a_proxy_that_asks_for_a_credential_refuses_a_request_without_one(self):
        target = FakeTarget()
        target.start()
        upstream = FakeHttpProxy('user', 'secret')
        upstream.start()
        chain = ProxyChain(upstream.url())
        address = chain.start()
        try:
            host, _, port = address.rpartition(':')
            connection = http.client.HTTPConnection(host, int(port), timeout=20)
            connection.request('GET', f'http://127.0.0.1:{target.port}/hello')
            response = connection.getresponse()
            # The answer of the proxy itself reaches the kernel, so the kernel
            # sees that the proxy refused the request.
            self.assertGreaterEqual(response.status, 400)
            connection.close()
        finally:
            chain.stop()

    def test_a_socks5_proxy_that_asks_for_a_credential_is_reached(self):
        # The name and the password travel as two fields that each carry
        # their own length, the way RFC 1929 asks for it. A single field that
        # holds "user:password" is read as a name alone, and the proxy then
        # waits for a length that never arrives.
        target = FakeTarget()
        target.start()
        upstream = FakeSocks5('user', 'secret')
        upstream.start()
        chain = ProxyChain(upstream.url(), 'user', 'secret')
        address = chain.start()
        try:
            body = _get_through(address, f'http://127.0.0.1:{target.port}/hello')
        finally:
            chain.stop()

        self.assertEqual(b'hello from the target', body)
        self.assertEqual([('user', 'secret')], upstream.credentials)
        self.assertEqual([('127.0.0.1', target.port)], upstream.requests)

    def test_a_socks5_preproxy_that_asks_for_a_credential_is_reached(self):
        target = FakeTarget()
        target.start()
        upstream = FakeHttpProxy()
        upstream.start()
        preproxy = FakeSocks5('hop', 'hop-secret')
        preproxy.start()
        chain = ProxyChain(
            upstream.url(),
            preproxy=preproxy.url(),
            preproxy_username='hop',
            preproxy_password='hop-secret',
        )
        address = chain.start()
        try:
            body = _get_through(address, f'http://127.0.0.1:{target.port}/hello')
        finally:
            chain.stop()

        self.assertEqual(b'hello from the target', body)
        self.assertEqual([('hop', 'hop-secret')], preproxy.credentials)
        self.assertEqual([('127.0.0.1', upstream.port)], preproxy.requests)

    def test_a_socks5_proxy_refuses_a_credential_that_is_wrong(self):
        target = FakeTarget()
        target.start()
        upstream = FakeSocks5('user', 'secret')
        upstream.start()
        chain = ProxyChain(upstream.url(), 'user', 'wrong')
        address = chain.start()
        try:
            with self.assertRaises((http.client.HTTPException, OSError)):
                _get_through(address, f'http://127.0.0.1:{target.port}/hello')
        finally:
            chain.stop()

        self.assertEqual([('user', 'wrong')], upstream.credentials)
        # The proxy refused the credential, so it was never asked to go
        # anywhere and the target was never reached.
        self.assertEqual([], upstream.requests)
        self.assertEqual([], target.requests)

    def test_a_credential_that_is_too_long_for_socks5_is_refused(self):
        # A length travels in one byte, so a field that does not fit in it
        # is refused before anything is written to the proxy.
        target = FakeTarget()
        target.start()
        upstream = FakeSocks5('user', 'secret')
        upstream.start()
        chain = ProxyChain(upstream.url(), 'user', 'x' * 256)
        address = chain.start()
        try:
            with self.assertRaises((http.client.HTTPException, OSError)):
                _get_through(address, f'http://127.0.0.1:{target.port}/hello')
        finally:
            chain.stop()

        self.assertEqual([], upstream.credentials)
        self.assertEqual([], upstream.requests)

    def test_a_chain_without_the_proxy_of_the_environment_is_refused(self):
        with self.assertRaises(ProxyChainError):
            ProxyChain('')

    def test_a_preproxy_with_an_unknown_protocol_is_refused(self):
        with self.assertRaises(ProxyChainError):
            ProxyChain('http://127.0.0.1:8080', preproxy='ftp://127.0.0.1:1080')

    def test_the_chain_speaks_only_to_this_machine(self):
        chain = ProxyChain('http://127.0.0.1:8080')
        address = chain.start()
        try:
            self.assertTrue(address.startswith('127.0.0.1:'))
        finally:
            chain.stop()

    def test_the_body_that_came_with_the_header_is_not_lost(self):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(('127.0.0.1', 0))
        server.listen(1)
        host, port = server.getsockname()
        client = socket.create_connection((host, port), timeout=5)
        accepted, _ = server.accept()
        try:
            client.sendall(b'GET / HTTP/1.1\r\nHost: a.test\r\n\r\nBODY')
            header, rest = _read_header(accepted)
            self.assertIn(b'Host: a.test', header)
            self.assertEqual(b'BODY', rest)
        finally:
            client.close()
            accepted.close()
            server.close()

    def test_the_credential_survives_the_rewrite_of_the_header(self):
        class FakeProxy:
            username = 'user'
            password = 'secret'

        head = b'GET http://a.test/ HTTP/1.1\r\nHost: a.test\r\n\r\n'
        rewritten = _with_proxy_authorization(head, FakeProxy())
        self.assertTrue(rewritten.endswith(b'\r\n\r\n'))
        secret = base64.b64encode(b'user:secret').decode('ascii')
        self.assertIn(f'Proxy-Authorization: Basic {secret}'.encode('ascii'), rewritten)


class ProfilePreproxyTests(unittest.TestCase):
    """The preproxy of an environment is stored and checked like its proxy."""

    @classmethod
    def setUpClass(cls):
        import manager.server as server

        cls.server = server
        server.DATA = server.DATA_OVERRIDE = Path(_DATA_DIRECTORY)
        server.DB = server.DATA / 'manager.sqlite3'

    def _validate(self, raw, old=None):
        # The kernel manager only exists while the server runs, so the check
        # of the configuration is done with a stand-in for it.
        class _Kernels:
            def current_version(self):
                return ''

        with patch.object(self.server, 'kernels', _Kernels()):
            return self.server.validate(raw, old)

    def test_the_preproxy_is_kept(self):
        config = self._validate(
            {
                'name': 'env',
                'proxy_server': 'http://a.test:8080',
                'proxy_preproxy': 'socks5h://127.0.0.1:1080',
            }
        )
        self.assertEqual('socks5h://127.0.0.1:1080', config['proxy_preproxy'])

    def test_a_preproxy_without_a_proxy_is_refused(self):
        with self.assertRaises(ValueError):
            self._validate(
                {'name': 'env', 'proxy_preproxy': 'socks5h://127.0.0.1:1080'}
            )

    def test_a_preproxy_with_an_unknown_protocol_is_refused(self):
        with self.assertRaises(ValueError):
            self._validate(
                {
                    'name': 'env',
                    'proxy_server': 'http://a.test:8080',
                    'proxy_preproxy': 'ftp://127.0.0.1:1080',
                }
            )

    def test_the_credential_of_the_preproxy_stays_on_this_machine(self):
        config = self._validate(
            {
                'name': 'env',
                'proxy_server': 'http://a.test:8080',
                'proxy_preproxy': 'socks5://127.0.0.1:1080',
                'proxy_preproxy_password': 'the-secret',
            }
        )
        self.assertNotIn('the-secret', json.dumps(config, ensure_ascii=False))
        self.assertTrue(config['proxy_preproxy_secret'])

    def test_a_preproxy_without_a_credential_keeps_the_one_that_is_saved(self):
        first = self._validate(
            {
                'name': 'env',
                'proxy_server': 'http://a.test:8080',
                'proxy_preproxy': 'socks5://127.0.0.1:1080',
                'proxy_preproxy_password': 'the-secret',
            }
        )
        second = self._validate(
            {
                'name': 'env',
                'proxy_server': 'http://a.test:8080',
                'proxy_preproxy': 'socks5://127.0.0.1:1080',
            },
            first,
        )
        self.assertEqual(first['proxy_preproxy_secret'], second['proxy_preproxy_secret'])


class KernelProxyTests(unittest.TestCase):
    """The proxy that the kernel is pointed at.

    The switch of the kernel carries the address of a proxy only, so a proxy
    that needs a name and a password would make the kernel ask for them on
    its own. Such a proxy is therefore reached through a local proxy of the
    manager, which does the authentication, so the kernel is never asked for
    a credential.
    """

    @classmethod
    def setUpClass(cls):
        import manager.server as server

        cls.server = server
        server.DATA = server.DATA_OVERRIDE = Path(_DATA_DIRECTORY)
        server.DB = server.DATA / 'manager.sqlite3'

    def test_a_proxy_without_a_credential_is_handed_to_the_kernel(self):
        address, chain = self.server.build_kernel_proxy(
            {'proxy_server': 'http://a.test:8080'}
        )
        self.assertEqual('http://a.test:8080', address)
        self.assertIsNone(chain)

    def test_an_environment_without_a_proxy_points_at_nothing(self):
        address, chain = self.server.build_kernel_proxy({})
        self.assertEqual('', address)
        self.assertIsNone(chain)

    def test_a_proxy_that_needs_a_credential_goes_through_the_manager(self):
        target = FakeTarget()
        target.start()
        upstream = FakeHttpProxy('user', 'secret')
        upstream.start()
        address, chain = self.server.build_kernel_proxy(
            {'proxy_server': upstream.url(), 'proxy_username': 'user'}, 'secret'
        )
        try:
            # The kernel is pointed at the local proxy, which asks for nothing.
            self.assertTrue(address.startswith('127.0.0.1:'))
            # A request without a credential of its own goes through.
            body = _get_through(address, f'http://127.0.0.1:{target.port}/hello')
        finally:
            chain.stop()
        self.assertEqual(b'hello from the target', body)
        # The credential of the environment travelled to its proxy.
        self.assertIn(b'proxy-authorization:', upstream.requests[0].lower())

    def test_a_proxy_with_a_hop_goes_through_the_manager(self):
        address, chain = self.server.build_kernel_proxy(
            {
                'proxy_server': 'http://a.test:8080',
                'proxy_preproxy': 'socks5h://127.0.0.1:1080',
                'proxy_preproxy_username': 'hop',
                'proxy_preproxy_secret': 'encrypted',
            }
        )
        try:
            self.assertTrue(address.startswith('127.0.0.1:'))
            self.assertEqual('127.0.0.1', chain.preproxy.host)
            self.assertEqual('hop', chain.preproxy.username)
        finally:
            chain.stop()

    def test_the_credential_of_the_hop_is_read_from_its_own_field(self):
        secret = self.server.crypt('the-hop-secret')
        address, chain = self.server.build_kernel_proxy(
            {
                'proxy_server': 'http://a.test:8080',
                'proxy_preproxy': 'socks5h://127.0.0.1:1080',
                'proxy_preproxy_secret': secret,
            }
        )
        try:
            self.assertEqual('the-hop-secret', chain.preproxy.password)
        finally:
            chain.stop()


class SlowTarget(_Server):
    """A web server that waits before it answers."""

    def __init__(self, pause, body=b'answered late'):
        super().__init__()
        self.pause = pause
        self.body = body

    def _handle(self, connection):
        try:
            connection.settimeout(None)
            head, _ = _read_header(connection)
            self.requests.append(head)
            time.sleep(self.pause)
            connection.sendall(
                b'HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s'
                % (len(self.body), self.body)
            )
        except (OSError, ValueError):
            pass
        finally:
            connection.close()


class SilentProxy(_Server):
    """A proxy that takes a connection and never answers it."""

    def url(self):
        return 'http://' + self.address()

    def _handle(self, connection):
        try:
            connection.settimeout(None)
            while connection.recv(4096):
                pass
        except (OSError, ValueError):
            pass
        finally:
            connection.close()


class TunnelLifetimeTests(unittest.TestCase):
    """The timeout of a channel covers its handshake, never its traffic.

    A channel is opened with a timeout so that a proxy which stays silent
    does not hold a request forever. That timeout has to end once the channel
    is whole, otherwise every tunnel that waits longer than it is cut off: a
    page that takes its time to answer, a stream that stays open between two
    messages, a tunnel the kernel keeps between two requests. The kernel then
    sees a connection that ended for no reason, tries again, and is cut off
    again, which is why a page takes a very long time to open.
    """

    # The timeout is made short so that the tests stay quick. The pause of
    # the target is longer than it, and stays under the five seconds that the
    # stand-in proxies wait on their own connections.
    LIMIT = 1.0
    PAUSE = 2.5

    def test_a_tunnel_survives_a_pause_longer_than_the_timeout(self):
        target = SlowTarget(self.PAUSE)
        target.start()
        upstream = FakeHttpProxy()
        upstream.start()
        with patch('manager.proxy_chain.CONNECT_TIMEOUT', self.LIMIT):
            chain = ProxyChain(upstream.url())
            address = chain.start()
            try:
                host, _, port = address.rpartition(':')
                client = socket.create_connection((host, int(port)), timeout=30)
                try:
                    client.sendall(
                        b'CONNECT 127.0.0.1:%d HTTP/1.1\r\nHost: a.test\r\n\r\n'
                        % target.port
                    )
                    head, _ = _read_header(client)
                    self.assertIn(b'200', head.split(b'\r\n')[0])
                    client.sendall(b'GET /slow HTTP/1.1\r\nHost: a.test\r\n\r\n')
                    answer, _ = _read_header(client)
                finally:
                    client.close()
            finally:
                chain.stop()
        self.assertIn(b'200 OK', answer.split(b'\r\n')[0])

    def test_a_plain_request_survives_a_pause_longer_than_the_timeout(self):
        target = SlowTarget(self.PAUSE)
        target.start()
        upstream = FakeHttpProxy()
        upstream.start()
        with patch('manager.proxy_chain.CONNECT_TIMEOUT', self.LIMIT):
            chain = ProxyChain(upstream.url())
            address = chain.start()
            try:
                body = _get_through(address, f'http://127.0.0.1:{target.port}/slow')
            finally:
                chain.stop()
        self.assertEqual(b'answered late', body)

    def test_a_request_over_a_hop_survives_a_pause_longer_than_the_timeout(self):
        # The shape of a proxy of the library: an account on the proxy that
        # owns the exit address, and a hop that carries the way to it.
        target = SlowTarget(self.PAUSE)
        target.start()
        upstream = FakeHttpProxy('user', 'secret')
        upstream.start()
        preproxy = FakeSocks5()
        preproxy.start()
        with patch('manager.proxy_chain.CONNECT_TIMEOUT', self.LIMIT):
            chain = ProxyChain(
                upstream.url(), 'user', 'secret', preproxy=preproxy.url()
            )
            address = chain.start()
            try:
                body = _get_through(address, f'http://127.0.0.1:{target.port}/slow')
            finally:
                chain.stop()
        self.assertEqual(b'answered late', body)

    def test_a_proxy_that_stays_silent_still_ends_the_request(self):
        # The timeout is not gone, it only covers the handshake. A proxy that
        # never answers must not hold the request of the kernel forever.
        target = FakeTarget()
        target.start()
        silent = SilentProxy()
        silent.start()
        with patch('manager.proxy_chain.CONNECT_TIMEOUT', self.LIMIT):
            chain = ProxyChain(silent.url())
            address = chain.start()
            try:
                started = time.time()
                with self.assertRaises((http.client.HTTPException, OSError)):
                    _get_through(address, f'http://127.0.0.1:{target.port}/hello')
                elapsed = time.time() - started
            finally:
                chain.stop()
        self.assertLess(elapsed, self.PAUSE)
        self.assertEqual([], target.requests)

    def test_stopping_the_chain_closes_a_channel_that_is_waiting(self):
        # A channel that waits for traffic has no timeout to end it, so the
        # proxy has to close it when it stops. Otherwise it would stay open
        # for the rest of the life of the manager.
        target = SlowTarget(self.PAUSE)
        target.start()
        upstream = FakeHttpProxy()
        upstream.start()
        with patch('manager.proxy_chain.CONNECT_TIMEOUT', self.LIMIT):
            chain = ProxyChain(upstream.url())
            address = chain.start()
            host, _, port = address.rpartition(':')
            client = socket.create_connection((host, int(port)), timeout=30)
            client.sendall(
                b'CONNECT 127.0.0.1:%d HTTP/1.1\r\nHost: a.test\r\n\r\n' % target.port
            )
            _read_header(client)
            self.assertTrue(chain._channels)
            chain.stop()
            self.assertEqual(set(), chain._channels)
            # The kernel sees the tunnel end, so it is not left waiting.
            client.settimeout(10)
            try:
                self.assertEqual(b'', client.recv(4096))
            except OSError:
                # A reset is an ending as well.
                pass
            client.close()


if __name__ == '__main__':
    unittest.main()
