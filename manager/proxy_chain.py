"""Chained proxy for the kernel of an environment.

curl carries a request over two hops: the proxy that owns the exit address
(``--proxy``) and the hop that is used to reach that proxy (``--preproxy``).
The manager offers the same for the kernel. The kernel is pointed at a local
proxy of the manager, that proxy reaches the proxy of the environment over the
preproxy, and the address the world sees stays the one of the proxy of the
environment. The preproxy only carries the connection to it, so it never
changes where the environment appears to come from.

The chain lives inside the manager, so the kernel needs no new switch, the
desktop stays free of an extra program and the credential of the preproxy
never leaves this machine.
"""

from __future__ import annotations

import base64
import socket
import ssl
import struct
import threading
from urllib.parse import urlsplit

from proxy_geo import parse_proxy, ProxyLocationError

CONNECT_TIMEOUT = 30.0
BUFFER_SIZE = 65536
MAX_HEADER = 65536


class ProxyChainError(ValueError):
    """The chain of proxies could not be built or used."""


def _recv_exact(sock, count):
    """Read exactly count bytes from a socket."""
    data = b''
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise ProxyChainError('连接在回应之前就断了')
        data += chunk
    return data


def _read_header(sock, initial=b''):
    """Read a message that ends with an empty line.

    The header and the bytes that came after it are returned apart, because a
    socket hands over the body of a message together with its header and
    neither part may be lost.
    """
    data = initial
    while b'\r\n\r\n' not in data:
        chunk = sock.recv(4096)
        if not chunk:
            raise ProxyChainError('连接在回应之前就断了')
        data += chunk
        if len(data) > MAX_HEADER:
            raise ProxyChainError('回应的头部过长')
    head, _, rest = data.partition(b'\r\n\r\n')
    return head + b'\r\n\r\n', rest


def _tcp_connect(host, port, timeout=None):
    """Open a plain connection to an address.

    The timeout covers the opening of the connection and the handshake that
    follows it, never the traffic that the connection carries afterwards.
    """
    if timeout is None:
        timeout = CONNECT_TIMEOUT
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
    except OSError as exc:
        raise ProxyChainError(f'无法连接到 {host}:{port}（{exc}）') from None
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return sock


def _is_ip_literal(host):
    text = str(host or '')
    if ':' in text:
        return all(part in '0123456789abcdefABCDEF:.' for part in text)
    return text.replace('.', '').isdigit()


def _socks5_connect(sock, host, port, username='', password=''):
    """Turn a socket into a tunnel to one address over SOCKS5."""
    methods = b'\x00\x02' if username else b'\x00'
    sock.sendall(b'\x05' + bytes([len(methods)]) + methods)
    reply = _recv_exact(sock, 2)
    if reply[0] != 5:
        raise ProxyChainError('SOCKS5 代理的回应不正确')
    if reply[1] == 2:
        # The credential travels as two fields that each carry their own
        # length, the way RFC 1929 asks for it. One field that holds
        # "user:password" is read by the proxy as a user name alone, and the
        # proxy then waits for a length that never arrives.
        uname = username.encode('utf-8')
        passwd = password.encode('utf-8')
        if len(uname) > 255 or len(passwd) > 255:
            raise ProxyChainError('SOCKS5 代理的账号或密码过长')
        sock.sendall(b'\x01' + bytes([len(uname)]) + uname + bytes([len(passwd)]) + passwd)
        if _recv_exact(sock, 2)[1] != 0:
            raise ProxyChainError('SOCKS5 代理拒绝了账号密码')
    elif reply[1] != 0:
        raise ProxyChainError('SOCKS5 代理要求了不支持的认证方式')
    name = host.encode('ascii') if _is_ip_literal(host) else host.encode('idna')
    if len(name) > 255:
        raise ProxyChainError('SOCKS5 代理的主机名过长')
    sock.sendall(b'\x05\x01\x00\x03' + bytes([len(name)]) + name + struct.pack('>H', port))
    reply = _recv_exact(sock, 4)
    if reply[1] != 0:
        raise ProxyChainError('SOCKS5 代理拒绝了这次连接')
    kind = reply[3]
    if kind == 1:
        _recv_exact(sock, 4)
    elif kind == 3:
        _recv_exact(sock, _recv_exact(sock, 1)[0])
    elif kind == 4:
        _recv_exact(sock, 16)
    else:
        raise ProxyChainError('SOCKS5 代理的回应里没有地址')
    _recv_exact(sock, 2)
    return sock


def _http_connect(sock, host, port, username='', password=''):
    """Turn a socket into a tunnel to one address over an HTTP proxy."""
    request = f'CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n'
    if username:
        secret = base64.b64encode(f'{username}:{password}'.encode('utf-8')).decode('ascii')
        request += f'Proxy-Authorization: Basic {secret}\r\n'
    request += 'Proxy-Connection: Keep-Alive\r\n\r\n'
    sock.sendall(request.encode('utf-8'))
    header, _ = _read_header(sock)
    status = header.split(b'\r\n', 1)[0].split(b' ')[1:2]
    if not status or status[0] != b'200':
        code = status[0].decode('ascii', 'replace') if status else '未知'
        raise ProxyChainError(f'代理拒绝了这次连接（HTTP {code}）')
    return sock


def _split_host_port(target):
    """Return the host and the port of a CONNECT target."""
    text = str(target or '').strip()
    if text.startswith('['):
        host, _, port = text[1:].partition(']')
        port = port.lstrip(':')
    else:
        host, _, port = text.rpartition(':')
    if not host or not port.isdigit():
        raise ProxyChainError(f'无法理解连接目标 {target}')
    return host, int(port)


def _split_absolute_url(target):
    """Return the host, the port and the path of an absolute url."""
    parts = urlsplit(str(target or ''))
    if not parts.hostname:
        raise ProxyChainError(f'无法理解请求目标 {target}')
    port = parts.port or (443 if parts.scheme == 'https' else 80)
    path = parts.path or '/'
    if parts.query:
        path += '?' + parts.query
    return parts.hostname, port, path


def _pump(source, destination):
    """Copy one direction of a tunnel until it ends."""
    try:
        while True:
            data = source.recv(BUFFER_SIZE)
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


def _relay_chunked(upstream, client, rest=b''):
    """Carry a message that is divided into chunks."""
    buffer = rest
    while True:
        while b'\r\n' not in buffer:
            data = upstream.recv(4096)
            if not data:
                if buffer:
                    client.sendall(buffer)
                return
            buffer += data
        line, _, buffer = buffer.partition(b'\r\n')
        client.sendall(line + b'\r\n')
        size = int(line.strip().split(b';')[0] or b'0', 16)
        if size == 0:
            break
        while len(buffer) < size + 2:
            data = upstream.recv(4096)
            if not data:
                client.sendall(buffer)
                return
            buffer += data
        client.sendall(buffer[:size + 2])
        buffer = buffer[size + 2:]
    while b'\r\n\r\n' not in buffer:
        data = upstream.recv(4096)
        if not data:
            break
        buffer += data
    client.sendall(buffer)


def _relay_response(upstream, client, rest=b''):
    """Send the answer of the proxy to the kernel and read it to its end."""
    header, rest = _read_header(upstream, rest)
    client.sendall(header)
    length = None
    chunked = False
    for line in header.lower().split(b'\r\n'):
        if line.startswith(b'content-length:'):
            length = int(line.split(b':', 1)[1].strip() or b'0')
        elif b'transfer-encoding:' in line and b'chunked' in line:
            chunked = True
    if length is not None:
        remaining = length - len(rest)
        if rest:
            client.sendall(rest)
        while remaining > 0:
            data = upstream.recv(min(BUFFER_SIZE, remaining))
            if not data:
                break
            client.sendall(data)
            remaining -= len(data)
    elif chunked:
        _relay_chunked(upstream, client, rest)
    else:
        if rest:
            client.sendall(rest)
        while True:
            data = upstream.recv(BUFFER_SIZE)
            if not data:
                break
            client.sendall(data)


def _split_lines(head):
    """Split a header into its lines, without the empty line at its end."""
    body = head[:-4] if head.endswith(b'\r\n\r\n') else head
    return body.split(b'\r\n')


def _join_lines(lines):
    """Build a header out of its lines, with the empty line at its end."""
    return b'\r\n'.join(lines) + b'\r\n\r\n'


def _replace_request_line(head, path):
    """Rewrite the request line of a header for a tunnel of a SOCKS5 proxy."""
    lines = _split_lines(head)
    parts = lines[0].split(b' ')
    if len(parts) >= 3:
        lines[0] = b' '.join([parts[0], path.encode('latin-1'), parts[2]])
    return _join_lines(lines)


def _with_proxy_authorization(head, proxy):
    """Add the credential of an HTTP proxy to the header of a request."""
    lines = [
        line
        for line in _split_lines(head)
        if not line.lower().startswith(b'proxy-authorization:')
    ]
    if proxy.username:
        secret = base64.b64encode(
            f'{proxy.username}:{proxy.password}'.encode('utf-8')
        ).decode('ascii')
        lines.append(f'Proxy-Authorization: Basic {secret}'.encode('ascii'))
    return _join_lines(lines)


class ProxyChain:
    """A local proxy that reaches the proxy of an environment over a second hop.

    The kernel is pointed at the address of this proxy. Every request of the
    kernel travels over the preproxy to the proxy of the environment, so the
    exit address of the environment does not change.
    """

    def __init__(
        self,
        upstream,
        upstream_username='',
        upstream_password='',
        preproxy='',
        preproxy_username='',
        preproxy_password='',
    ):
        try:
            self.upstream = parse_proxy(upstream, upstream_username, upstream_password)
            self.preproxy = (
                parse_proxy(preproxy, preproxy_username, preproxy_password)
                if str(preproxy or '').strip()
                else None
            )
        except ProxyLocationError as exc:
            raise ProxyChainError(str(exc)) from None
        if self.upstream is None:
            raise ProxyChainError('缺少环境代理')
        self._server = None
        self._thread = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._connections = set()
        self._channels = set()

    @property
    def address(self):
        """The address the kernel is pointed at."""
        if self._server is None:
            raise ProxyChainError('代理链还没有启动')
        host, port = self._server.getsockname()
        return f'{host}:{port}'

    def start(self):
        """Listen on a free port of this machine and return the address."""
        if self._server is not None:
            return self.address
        self._stop.clear()
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(('127.0.0.1', 0))
        server.listen(64)
        server.settimeout(0.5)
        self._server = server
        self._thread = threading.Thread(
            target=self._accept_loop, name='proxy-chain', daemon=True
        )
        self._thread.start()
        return self.address

    def stop(self):
        """Close the proxy and every connection it still holds."""
        self._stop.set()
        server, self._server = self._server, None
        if server is not None:
            try:
                server.close()
            except OSError:
                pass
        with self._lock:
            sockets = list(self._connections) + list(self._channels)
            self._connections.clear()
            self._channels.clear()
        for sock in sockets:
            try:
                sock.close()
            except OSError:
                pass
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)

    def _carry(self, channel):
        """Remember a channel while it carries traffic.

        A channel that carries traffic waits for as long as that traffic
        needs, so nothing ends it by itself. It is closed from here when the
        proxy stops, otherwise a channel that is left waiting would stay open
        for the rest of the life of the manager.
        """
        with self._lock:
            self._channels.add(channel)
        return channel

    def _release(self, channel):
        """Forget a channel that has ended."""
        with self._lock:
            self._channels.discard(channel)

    def _accept_loop(self):
        while not self._stop.is_set():
            try:
                connection, _ = self._server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            with self._lock:
                self._connections.add(connection)
            threading.Thread(
                target=self._handle, args=(connection,), name='proxy-chain-conn', daemon=True
            ).start()

    def _handle(self, connection):
        try:
            connection.settimeout(CONNECT_TIMEOUT)
            head, body = _read_header(connection)
            connection.settimeout(None)
            parts = head.split(b'\r\n', 1)[0].decode('latin-1').split()
            if len(parts) < 3:
                raise ProxyChainError('请求行不正确')
            method = parts[0].upper()
            target = parts[1]
            if method == 'CONNECT':
                self._tunnel(connection, target)
            else:
                self._forward(connection, head, body, target)
        except Exception:
            try:
                connection.close()
            except OSError:
                pass
        finally:
            with self._lock:
                self._connections.discard(connection)
            try:
                connection.close()
            except OSError:
                pass

    def _open_to_upstream(self):
        """Open a channel that ends at the proxy of the environment."""
        if self.preproxy is None:
            return self._secure(_tcp_connect(self.upstream.host, self.upstream.port), self.upstream)
        base = self._secure(
            _tcp_connect(self.preproxy.host, self.preproxy.port), self.preproxy
        )
        if self.preproxy.scheme in ('socks5', 'socks5h'):
            return _socks5_connect(
                base,
                self.upstream.host,
                self.upstream.port,
                self.preproxy.username,
                self.preproxy.password,
            )
        return _http_connect(
            base,
            self.upstream.host,
            self.upstream.port,
            self.preproxy.username,
            self.preproxy.password,
        )

    def _secure(self, sock, proxy):
        """Wrap a connection of a proxy that speaks TLS."""
        if proxy.scheme != 'https':
            return sock
        try:
            context = ssl.create_default_context()
            return context.wrap_socket(sock, server_hostname=proxy.host)
        except Exception:
            try:
                sock.close()
            except OSError:
                pass
            raise

    def _open_to_target(self, host, port):
        """Open a channel that ends at the target of the request."""
        channel = self._open_to_upstream()
        try:
            if self.upstream.scheme in ('socks5', 'socks5h'):
                channel = _socks5_connect(
                    channel, host, port, self.upstream.username, self.upstream.password
                )
            else:
                channel = _http_connect(
                    channel, host, port, self.upstream.username, self.upstream.password
                )
            # The channel is whole, so from here on it only carries traffic.
            # The timeout that guarded the handshake must not stay on it: a
            # page that takes its time to answer, a stream that waits between
            # two messages and a tunnel the kernel keeps between two requests
            # would all be cut off, and the kernel would then wait for an
            # answer that can never arrive.
            channel.settimeout(None)
            return channel
        except Exception:
            try:
                channel.close()
            except OSError:
                pass
            raise

    def _tunnel(self, connection, target):
        """Carry a CONNECT request of the kernel to the target."""
        host, port = _split_host_port(target)
        channel = self._carry(self._open_to_target(host, port))
        try:
            connection.sendall(b'HTTP/1.1 200 Connection established\r\n\r\n')
            forward = threading.Thread(
                target=_pump, args=(connection, channel), name='proxy-chain-up', daemon=True
            )
            forward.start()
            _pump(channel, connection)
            forward.join(timeout=5.0)
        finally:
            self._release(channel)
            try:
                channel.close()
            except OSError:
                pass

    def _forward(self, connection, head, body, target):
        """Carry a plain request of the kernel to the target.

        The request travels over a tunnel to the target, the same way a
        secure page does, because a proxy of the library often only serves
        tunnels. A proxy that refuses a tunnel to a plain page is asked again
        in the plain way of an HTTP proxy.
        """
        host, port, path = _split_absolute_url(target)
        try:
            channel = self._open_to_target(host, port)
        except ProxyChainError:
            channel = self._carry(self._open_to_upstream())
            try:
                # Nothing is left to shake hands about, so the channel only
                # waits for the answer of the proxy.
                channel.settimeout(None)
                channel.sendall(_with_proxy_authorization(head, self.upstream) + body)
                _relay_response(channel, connection)
            finally:
                self._release(channel)
                try:
                    channel.close()
                except OSError:
                    pass
            return
        self._carry(channel)
        try:
            channel.sendall(_replace_request_line(head, path) + body)
            _relay_response(channel, connection)
        finally:
            self._release(channel)
            try:
                channel.close()
            except OSError:
                pass
