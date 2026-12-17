"""Read the position of the exit address of a proxy.

The lookup travels through the proxy itself, so the answer describes the
address the world sees for the environment and not the address of this
computer. The public services answer without an account and without a key,
and every one of them reports the time zone and the coordinates of the
address it sees.

The client speaks to the proxy itself instead of handing the address to a
library, so HTTP, HTTPS and SOCKS5 proxies all work and the manager keeps
its two runtime dependencies.
"""

from __future__ import annotations

import base64
import http.client
import json
import socket
import ssl
import threading
import time
from urllib import request as urlrequest
from urllib.parse import urlsplit

USER_AGENT = 'R0Browser-Manager/0.2.0'

# The services are tried in this order. The two that answer over HTTPS come
# first, so the proxy credential never travels in the clear, and the plain
# HTTP service is the last resort.
SERVICES = (
    ('ipwho.is', 'https://ipwho.is/', 'ipwho'),
    ('ipinfo.io', 'https://ipinfo.io/json', 'ipinfo'),
    (
        'ip-api.com',
        'http://ip-api.com/json/?fields=status,message,country,countryCode,regionName,city,timezone,lat,lon,accuracy,isp,org,query',
        'ip-api',
    ),
)

# A position that is read once is reused for a while, so a batch of new
# environments does not ask the services over and over.
CACHE_SECONDS = 600
_CACHE: dict[str, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()


class ProxyLocationError(ValueError):
    """The position of the proxy could not be read."""


class Proxy:
    """The address of a proxy and the credentials it needs."""

    def __init__(self, scheme, host, port, username='', password=''):
        self.scheme = scheme
        self.host = host
        self.port = port
        self.username = username
        self.password = password

    @property
    def key(self):
        secret = f'{self.username}:{self.password}'.encode('utf-8')
        return f'{self.scheme}://{self.host}:{self.port}@' + base64.b64encode(secret).decode()


def parse_proxy(server, username='', password=''):
    """Return the proxy of a configuration, or None when there is none."""
    text = str(server or '').strip()
    if not text:
        return None
    parts = urlsplit(text if '://' in text else 'http://' + text)
    scheme = (parts.scheme or 'http').lower()
    if scheme not in ('http', 'https', 'socks5', 'socks5h'):
        raise ProxyLocationError('代理协议只支持 HTTP、HTTPS 与 SOCKS5')
    if not parts.hostname:
        raise ProxyLocationError('代理地址缺少主机')
    if not parts.port:
        raise ProxyLocationError('代理地址缺少端口')
    # A proxy that carries a name in its address keeps it, because the name
    # belongs to the proxy. The name that is given apart wins over it.
    return Proxy(
        scheme,
        parts.hostname,
        int(parts.port),
        str(username or parts.username or ''),
        str(password or parts.password or ''),
    )


def locate(
    proxy_server,
    proxy_username='',
    proxy_password='',
    timeout=8.0,
    preproxy='',
    preproxy_username='',
    preproxy_password='',
    fresh=False,
):
    """Return the position of the exit address of the proxy.

    The request goes through the proxy, so the answer belongs to the proxy
    and not to this computer. Every service is tried in turn and the first
    one that answers with a usable position wins.

    A preproxy carries the connection to the proxy, the way curl reaches a
    proxy over a second hop. The lookup goes over it as well, because the
    proxy itself may not be reachable without it. The exit address of the
    answer does not change: it still belongs to the proxy of the environment.

    A position that was read once is reused for a while. A check of the proxy
    asks for a fresh answer, because the point of a check is to see the proxy
    as it is now.
    """
    proxy = parse_proxy(proxy_server, proxy_username, proxy_password)
    if proxy is None:
        raise ProxyLocationError('请先填写代理地址')
    hop = parse_proxy(preproxy, preproxy_username, preproxy_password) if str(preproxy or '').strip() else None
    if hop is not None and timeout < 15.0:
        # The request travels over two hops now, so it needs more time.
        timeout = 15.0
    key = proxy.key + ('via=' + hop.key if hop is not None else '')
    if not fresh:
        with _CACHE_LOCK:
            cached = _CACHE.get(key)
            if cached and time.time() - cached[0] < CACHE_SECONDS:
                return dict(cached[1])
    problems = []
    for name, url, kind in SERVICES:
        try:
            status, body = _fetch(url, proxy, timeout, hop)
        except Exception as exc:
            problems.append(f'{name}: {_reason(exc)}')
            continue
        if status != 200:
            problems.append(f'{name}: HTTP {status}')
            continue
        try:
            payload = json.loads(body.decode('utf-8', 'replace'))
        except ValueError:
            problems.append(f'{name}: 返回内容不是 JSON')
            continue
        place = normalize(payload, kind)
        if place is None:
            problems.append(f'{name}: 返回内容无法识别')
            continue
        if not place.get('timezone'):
            problems.append(f'{name}: 未返回时区')
            continue
        with _CACHE_LOCK:
            _CACHE[key] = (time.time(), dict(place))
        return place
    raise ProxyLocationError('无法通过代理获取位置：' + '；'.join(problems))


def locate_direct(timeout=8.0):
    """Return the position of the public address of this machine.

    An environment without a proxy leaves the machine itself, so the position
    of the machine is the position of the environment. The lookup goes out
    over the same connection that the browser uses, so the answer belongs to
    the address the sites see.
    """
    with _CACHE_LOCK:
        cached = _CACHE.get('direct')
        if cached and time.time() - cached[0] < CACHE_SECONDS:
            return dict(cached[1])
    problems = []
    for name, url, kind in SERVICES:
        try:
            status, body = _fetch_direct(url, timeout)
        except Exception as exc:  # noqa: BLE001 - a service of a third party may fail in any way
            problems.append(f'{name}: {_reason(exc)}')
            continue
        if status != 200:
            problems.append(f'{name}: HTTP {status}')
            continue
        try:
            payload = json.loads(body.decode('utf-8', 'replace'))
        except ValueError:
            problems.append(f'{name}: 返回内容不是 JSON')
            continue
        place = normalize(payload, kind)
        if place is None:
            problems.append(f'{name}: 返回内容无法识别')
            continue
        if not place.get('timezone'):
            problems.append(f'{name}: 未返回时区')
            continue
        with _CACHE_LOCK:
            _CACHE['direct'] = (time.time(), dict(place))
        return place
    raise ProxyLocationError('无法获取本机出口位置：' + '；'.join(problems))


def fetch(
    url,
    proxy_server='',
    proxy_username='',
    proxy_password='',
    timeout=10.0,
    preproxy='',
    preproxy_username='',
    preproxy_password='',
):
    """Read a URL over a proxy, with an optional hop in front of it.

    The status and the body of the answer are returned, so the caller can
    read what the page says. A URL without a proxy is read over the
    connection of this machine.
    """
    parts = urlsplit(url if '://' in str(url or '') else 'http://' + str(url or ''))
    host = parts.hostname
    if not host:
        raise ProxyLocationError('地址无效')
    proxy = None
    if str(proxy_server or '').strip():
        proxy = parse_proxy(proxy_server, proxy_username, proxy_password)
    hop = None
    if str(preproxy or '').strip():
        hop = parse_proxy(preproxy, preproxy_username, preproxy_password)
    if proxy is None and hop is None:
        return _fetch_direct(url, timeout)
    if proxy is None:
        # Only a hop is given, so the hop is the proxy of the request.
        proxy = hop
        hop = None
    return _fetch(url, proxy, timeout, hop)


def _fetch_direct(url, timeout):
    """Read a URL over the connection of this machine."""
    request = urlrequest.Request(
        url,
        headers={
            'User-Agent': USER_AGENT,
            'Accept': 'application/json',
            'Connection': 'close',
        },
    )
    with urlrequest.urlopen(request, timeout=timeout) as response:
        return response.status, response.read()


def normalize(payload, kind):
    """Bring the answer of a service into one shape."""
    if not isinstance(payload, dict):
        return None
    place = {}
    if kind == 'ip-api':
        if payload.get('status') != 'success':
            return None
        place = {
            'ip': payload.get('query'),
            'timezone': payload.get('timezone'),
            'latitude': payload.get('lat'),
            'longitude': payload.get('lon'),
            'accuracy': payload.get('accuracy'),
            'country': payload.get('country'),
            'country_code': payload.get('countryCode'),
            'city': payload.get('city'),
            'isp': payload.get('isp') or payload.get('org'),
        }
    elif kind == 'ipwho':
        if payload.get('success') is not True:
            return None
        zone = payload.get('timezone')
        connection = payload.get('connection') or {}
        place = {
            'ip': payload.get('ip'),
            'timezone': zone.get('id') if isinstance(zone, dict) else zone,
            'latitude': payload.get('latitude'),
            'longitude': payload.get('longitude'),
            'country': payload.get('country'),
            'country_code': payload.get('country_code'),
            'city': payload.get('city'),
            'isp': connection.get('isp') or connection.get('org'),
        }
    elif kind == 'ipinfo':
        if not payload.get('ip'):
            return None
        coordinates = str(payload.get('loc') or '').split(',')
        place = {
            'ip': payload.get('ip'),
            'timezone': payload.get('timezone'),
            'latitude': coordinates[0] if len(coordinates) == 2 else None,
            'longitude': coordinates[1] if len(coordinates) == 2 else None,
            'country': payload.get('country'),
            'country_code': payload.get('country'),
            'city': payload.get('city'),
            'isp': payload.get('org'),
        }
    else:
        return None
    return _clean(place)


def _clean(place):
    """Keep the values that are usable and drop the rest."""
    result = {}
    try:
        latitude = round(float(place.get('latitude')), 4)
        longitude = round(float(place.get('longitude')), 4)
    except (TypeError, ValueError):
        return None
    if not (-90.0 <= latitude <= 90.0) or not (-180.0 <= longitude <= 180.0):
        return None
    result['latitude'] = latitude
    result['longitude'] = longitude
    try:
        accuracy = int(float(place.get('accuracy')))
    except (TypeError, ValueError):
        accuracy = 50
    result['accuracy'] = max(1, min(accuracy, 10000))
    for key in ('timezone', 'ip', 'country', 'country_code', 'city', 'isp'):
        value = str(place.get(key) or '').strip()
        if value:
            result[key] = value[:200]
    return result


def _reason(exc):
    """A short reason that never carries the credential of the proxy."""
    text = str(exc).strip()
    if not text:
        return type(exc).__name__
    return text[:120]


def _fetch(url, proxy, timeout, preproxy=None):
    """Read a URL through the proxy."""
    parts = urlsplit(url)
    host = parts.hostname
    if not host:
        raise ProxyLocationError('服务地址无效')
    port = parts.port or (443 if parts.scheme == 'https' else 80)
    path = parts.path or '/'
    if parts.query:
        path += '?' + parts.query
    sock = _tunnel(proxy, host, port, timeout, preproxy)
    try:
        if parts.scheme == 'https':
            context = ssl.create_default_context()
            sock = context.wrap_socket(sock, server_hostname=host)
            connection = http.client.HTTPSConnection(host, port, timeout=timeout)
        else:
            connection = http.client.HTTPConnection(host, port, timeout=timeout)
        connection.sock = sock
        connection.request(
            'GET',
            path,
            headers={
                'Host': host,
                'User-Agent': USER_AGENT,
                'Accept': 'application/json',
                'Connection': 'close',
            },
        )
        response = connection.getresponse()
        body = response.read()
        connection.close()
        return response.status, body
    except Exception:
        sock.close()
        raise


def _tunnel(proxy, host, port, timeout, preproxy=None):
    """Open a tunnel to the target through the proxy.

    A preproxy carries the connection to the proxy of the environment, so the
    proxy itself is reached over it. The target is still reached through the
    proxy, so the address the world sees does not change.
    """
    if preproxy is None:
        try:
            sock = socket.create_connection((proxy.host, proxy.port), timeout=timeout)
        except OSError:
            raise ProxyLocationError(f'无法连接代理 {proxy.host}:{proxy.port}') from None
    else:
        sock = _reach_proxy(proxy, preproxy, timeout)
    try:
        sock.settimeout(timeout)
        if proxy.scheme.startswith('socks'):
            _socks5_handshake(sock, proxy, host, port)
            return sock
        if proxy.scheme == 'https':
            context = ssl.create_default_context()
            sock = context.wrap_socket(sock, server_hostname=proxy.host)
        _http_connect(sock, proxy, host, port)
        return sock
    except Exception:
        sock.close()
        raise


def _reach_proxy(proxy, preproxy, timeout):
    """Reach the proxy of the environment over the preproxy."""
    try:
        sock = socket.create_connection((preproxy.host, preproxy.port), timeout=timeout)
    except OSError:
        raise ProxyLocationError(
            f'无法连接前置代理 {preproxy.host}:{preproxy.port}'
        ) from None
    try:
        sock.settimeout(timeout)
        if preproxy.scheme.startswith('socks'):
            _socks5_handshake(sock, preproxy, proxy.host, proxy.port)
            return sock
        if preproxy.scheme == 'https':
            context = ssl.create_default_context()
            sock = context.wrap_socket(sock, server_hostname=preproxy.host)
        _http_connect(sock, preproxy, proxy.host, proxy.port)
        return sock
    except Exception:
        sock.close()
        raise


def _http_connect(sock, proxy, host, port):
    """Ask an HTTP proxy for a tunnel to the target."""
    target = f'{host}:{port}'
    lines = [f'CONNECT {target} HTTP/1.1', f'Host: {target}']
    if proxy.username:
        secret = base64.b64encode(f'{proxy.username}:{proxy.password}'.encode('utf-8')).decode()
        lines.append(f'Proxy-Authorization: Basic {secret}')
    lines += ['Proxy-Connection: Keep-Alive', '', '']
    sock.sendall('\r\n'.join(lines).encode('utf-8'))
    head = _read_head(sock)
    status = head.split('\r\n', 1)[0]
    if ' 200 ' not in status:
        raise ProxyLocationError(f'代理拒绝建立隧道（{status.strip()}）')


def _socks5_handshake(sock, proxy, host, port):
    """Speak the SOCKS5 protocol of the proxy."""
    methods = b'\x00\x02' if proxy.username else b'\x00'
    sock.sendall(b'\x05' + bytes([len(methods)]) + methods)
    version, method = _recv_exact(sock, 2)
    if version != 5:
        raise ProxyLocationError('代理不是 SOCKS5 服务')
    if method == 2:
        user = proxy.username.encode('utf-8')
        secret = proxy.password.encode('utf-8')
        sock.sendall(b'\x01' + bytes([len(user)]) + user + bytes([len(secret)]) + secret)
        reply, status = _recv_exact(sock, 2)
        if reply != 1 or status != 0:
            raise ProxyLocationError('代理认证失败')
    elif method != 0:
        raise ProxyLocationError('代理要求客户端不支持的认证方式')
    sock.sendall(b'\x05\x01\x00' + _address(host) + port.to_bytes(2, 'big'))
    version, code, _, address_type = _recv_exact(sock, 4)
    if code != 0:
        raise ProxyLocationError(f'代理拒绝连接（代码 {code}）')
    if address_type == 1:
        _recv_exact(sock, 4)
    elif address_type == 3:
        _recv_exact(sock, _recv_exact(sock, 1)[0])
    else:
        _recv_exact(sock, 16)
    _recv_exact(sock, 2)


def _address(host):
    """The target address in the form the SOCKS5 protocol wants."""
    try:
        return b'\x01' + socket.inet_aton(host)
    except OSError:
        pass
    try:
        encoded = host.encode('idna')
    except UnicodeError:
        encoded = host.encode('utf-8')
    return b'\x03' + bytes([len(encoded)]) + encoded


def _recv_exact(sock, count):
    data = b''
    while len(data) < count:
        try:
            chunk = sock.recv(count - len(data))
        except OSError:
            raise ProxyLocationError('代理在握手过程中断开了连接') from None
        if not chunk:
            raise ProxyLocationError('代理在握手过程中关闭了连接')
        data += chunk
    return data


def _read_head(sock):
    """Read the header of a HTTP answer from the proxy."""
    data = b''
    while b'\r\n\r\n' not in data and len(data) < 8192:
        try:
            chunk = sock.recv(1024)
        except socket.timeout:
            # A proxy that stays quiet did not answer in time. It says so,
            # because it is a different problem than a proxy that refused.
            raise ProxyLocationError('代理没有在规定时间内回应') from None
        except OSError:
            raise ProxyLocationError('代理没有返回有效的回应') from None
        if not chunk:
            break
        data += chunk
    if not data:
        raise ProxyLocationError('代理关闭了连接，没有返回回应')
    return data.split(b'\r\n\r\n', 1)[0].decode('utf-8', 'replace')
