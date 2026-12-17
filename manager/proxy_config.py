"""Read the proxy of an environment out of what the user pasted, and work out
how to reach it.

Two things live here.

The first is the reading of what the user pasted. The providers of proxies
hand out their address in many shapes - with the user name before the
address, with it behind the address, with the name of the protocol in front,
with the address of a new proxy behind a square bracket - and the user should
not have to know which shape it is. One line of text is enough.

The second is the way to the proxy. A proxy of a provider often sits behind
another proxy: the machine of the user has a proxy of its own, and the
address of the provider is only reachable through it. The user should not have
to know that either, so the manager works it out. The proxy is tried directly
first, and when that does not work the proxies of the machine are tried until
one of them carries the connection. The way that was found is written into
the environment, so the kernel reaches the proxy over the same way.
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import urllib.request
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from urllib.parse import urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from proxy_geo import ProxyLocationError, parse_proxy  # noqa: E402
from proxy_geo import fetch as proxy_geo_fetch  # noqa: E402
from proxy_geo import locate as proxy_geo_locate  # noqa: E402

# The protocols the manager offers. The host of a SOCKS5 proxy is resolved by
# the proxy itself when the scheme carries the "h", so the name of the target
# never leaves the machine of the user.
SCHEMES = ('socks5h', 'socks5', 'http', 'https')

# A host with a port, with or without brackets around an IPv6 address.
HOST_PORT = re.compile(r'^(?:\[[0-9A-Fa-f:.]+\]|[0-9A-Za-z._-]+):(\d{1,5})$')

# An address of a proxy in the page of an IPv4 or an IPv6 address.
IPV4 = re.compile(r'\b(?:\d{1,3}\.){3}\d{1,3}\b')
IPV6 = re.compile(r'\b(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}\b')

# The ports a proxy of the machine listens on most of the time. They are only
# used when the machine does not name its proxy anywhere.
COMMON_LOCAL_PORTS = (
    1080, 1081, 1086, 10808, 10809, 7890, 7891, 7892, 7897,
    8888, 8889, 20170, 20171, 3128, 8080,
)

# The places a machine can name its proxy in.
PROXY_ENVIRONMENT = (
    'ALL_PROXY', 'all_proxy',
    'HTTP_PROXY', 'http_proxy',
    'HTTPS_PROXY', 'https_proxy',
)

# The sites the proxy can be checked with. Every one of them answers with the
# address the world sees, so the answer belongs to the proxy.
#
# cip.cc comes first, because it answers over plain HTTP and with the plain
# address of the exit in a line of its own, so a site that is slow to answer
# over HTTPS does not hold the check up. It is also the site that a proxy of
# a provider is known to serve well.
CHECK_SITES = (
    {'id': 'cip', 'name': 'cip.cc', 'url': 'http://www.cip.cc/'},
    {'id': 'ip123', 'name': 'IP123.in', 'url': 'https://ip123.in/'},
    {'id': 'ipinfo', 'name': 'ipinfo.io', 'url': 'https://ipinfo.io/ip'},
    {'id': 'ipwho', 'name': 'ipwho.is', 'url': 'https://ipwho.is/'},
)


class ProxyTextError(ValueError):
    """The text of the user could not be read as a proxy."""


def format_proxy(scheme, host, port):
    """Put the parts of a proxy back into one address.

    An IPv6 address is put in brackets, because a colon inside an address
    would be read as the separator of the port.
    """
    name = str(host or '').strip()
    if not name:
        raise ProxyTextError('代理地址缺少主机')
    if ':' in name and not name.startswith('['):
        name = f'[{name}]'
    try:
        number = int(port)
    except (TypeError, ValueError):
        raise ProxyTextError('代理地址缺少端口') from None
    if not 0 < number < 65536:
        raise ProxyTextError('代理端口不在范围内')
    return f'{str(scheme or "http").lower()}://{name}:{number}'


def ip_version(host):
    """Whether an address is an IPv4 address, an IPv6 address or a name."""
    text = str(host or '').strip().strip('[]')
    if ':' in text:
        return 'ipv6'
    if IPV4.fullmatch(text):
        return 'ipv4'
    return ''


def _split_host_port(text):
    """Take the host and the port out of an address, or None when it has none."""
    value = str(text or '').strip()
    if not value:
        return None, None
    match = re.match(r'^\[([0-9A-Fa-f:.]+)\]:(\d{1,5})$', value)
    if match:
        return match.group(1), int(match.group(2))
    if value.count(':') >= 2:
        # An IPv6 address without brackets. The last colon separates the port.
        host, _, port = value.rpartition(':')
        if host and port.isdigit():
            return host, int(port)
        return None, None
    if ':' not in value:
        return None, None
    host, _, port = value.partition(':')
    if not port.isdigit():
        return None, None
    return host, int(port)


def _looks_like_host_port(text):
    """Whether a text is an address with a port."""
    value = str(text or '').strip()
    if not value or '://' in value:
        return False
    return bool(HOST_PORT.match(value))


def parse_proxy_text(text):
    """Read a proxy out of the text the user pasted.

    The shapes that are understood are the ones the providers of proxies hand
    out:

    - ``192.168.0.1:8000:user:pass@https://provider/api``
    - ``user:pass@192.168.0.1:8000[https://provider/api]``
    - ``socks5://user:pass@192.168.0.1:8000``
    - ``user:pass@192.168.0.1:8000``
    - ``192.168.0.1:8000:user:pass``
    - ``192.168.0.1:8000``
    - ``[2001:db8::1]:8000``

    The address of a new proxy behind a square bracket at the end, or behind
    an "@", is kept apart, because it is the address the user refreshes the
    proxy with.
    """
    raw = str(text or '').strip()
    if not raw:
        raise ProxyTextError('没有内容')
    rest = raw
    refresh_url = ''

    # The address of the refresh is written in square brackets at the end.
    # A bracket that stands around an IPv6 address is not one of them, so
    # only a bracket that ends the text is taken.
    match = re.search(r'\[([^\[\]]+)\]\s*$', rest)
    if match:
        refresh_url = match.group(1).strip()
        rest = (rest[: match.start()] + rest[match.end():]).strip()
    elif rest.endswith(']'):
        # A bracket without its beginning, which some providers write.
        rest = rest[:-1].strip()

    # A refresh address behind an "@" that is not the user name of a proxy.
    if '@' in rest:
        left, _, right = rest.rpartition('@')
        if _looks_like_host_port(right):
            # The user name is in front of the address, the way a URL writes it.
            rest = f'{left}@{right}'
        else:
            refresh_url = refresh_url or right.strip()
            rest = left.strip()

    scheme = 'http'
    username = ''
    password = ''
    host = ''
    port = 0

    if '://' in rest:
        parts = urlsplit(rest)
        scheme = (parts.scheme or 'http').lower()
        if scheme not in SCHEMES:
            raise ProxyTextError('代理协议只支持 SOCKS5、HTTP 与 HTTPS')
        username = parts.username or ''
        password = parts.password or ''
        host = parts.hostname or ''
        try:
            port = int(parts.port) if parts.port else 0
        except ValueError:
            port = 0
        if not host:
            raise ProxyTextError('代理地址缺少主机')
        if not port:
            raise ProxyTextError('代理地址缺少端口')
    elif '@' in rest:
        # The user name and the password in front of the address.
        userinfo, _, address = rest.rpartition('@')
        host, port = _split_host_port(address)
        if not host or not port:
            raise ProxyTextError('代理地址缺少主机或端口')
        if ':' in userinfo:
            username, _, password = userinfo.partition(':')
        else:
            username = userinfo
    else:
        parts = rest.split(':')
        if len(parts) == 2:
            host, port = _split_host_port(rest)
        elif len(parts) == 3:
            host = parts[0]
            port = int(parts[1]) if parts[1].isdigit() else 0
            username = parts[2]
        elif len(parts) == 4:
            host = parts[0]
            port = int(parts[1]) if parts[1].isdigit() else 0
            username = parts[2]
            password = parts[3]
        else:
            # An IPv6 address has more colons than that.
            host, port = _split_host_port(rest)
            if not host:
                raise ProxyTextError('无法识别代理地址')

    if not host:
        raise ProxyTextError('代理地址缺少主机')
    if not port:
        raise ProxyTextError('代理地址缺少端口')

    return {
        'scheme': scheme,
        'host': host,
        'port': int(port),
        'username': username,
        'password': password,
        'refresh_url': refresh_url,
        'ip_version': ip_version(host),
        'server': format_proxy(scheme, host, port),
    }


def system_proxy_candidates():
    """The proxies of this machine that could carry a connection.

    A machine names its proxy in more than one place: in the variables of the
    environment, in the settings of the system, in the registry of Windows,
    and in the settings of the network of macOS. All of them are read, and a
    few usual ports of the machine itself are looked at as well, because a
    proxy that only listens on the machine is often not named anywhere.

    The settings of a machine do not say which protocol a proxy speaks, so
    every candidate keeps its address and the protocol is worked out later by
    asking the proxy itself.
    """
    candidates = []
    seen = set()

    def add(address, source, scheme=''):
        text = str(address or '').strip()
        if not text:
            return
        if '://' in text:
            text = text.split('://', 1)[1]
        text = text.split('/', 1)[0]
        if not text:
            return
        if ':' not in text:
            return
        key = text.lower()
        if key in seen:
            return
        seen.add(key)
        candidates.append({
            # A proxy that carries a name of its own keeps it, because the hop
            # has to answer with the same name.
            'address': text,
            'scheme': str(scheme or '').lower(),
            'source': source,
        })

    for name in PROXY_ENVIRONMENT:
        add(os.environ.get(name), f'环境变量 {name}')

    try:
        for name, value in (urllib.request.getproxies() or {}).items():
            if name == 'no':
                continue
            add(value, f'系统代理 {name}')
    except Exception:  # noqa: BLE001 - the settings of the machine may be broken
        pass

    if sys.platform == 'win32':
        add(_windows_proxy(), '系统代理 注册表')
        add(_windows_socks(), '系统代理 注册表 SOCKS', 'socks5')
    elif sys.platform == 'darwin':
        add(_macos_proxy(), '系统代理 scutil')
        add(_macos_socks(), '系统代理 scutil SOCKS', 'socks5')

    for port in COMMON_LOCAL_PORTS:
        add(f'127.0.0.1:{port}', f'本机端口 {port}')

    return candidates


def _windows_proxy():
    """The proxy of the machine, as the settings of Windows name it."""
    try:
        import winreg
    except ImportError:
        return ''
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r'Software\Microsoft\Windows\CurrentVersion\Internet Settings',
        )
    except OSError:
        return ''
    try:
        enabled, _ = winreg.QueryValueEx(key, 'ProxyEnable')
        if not int(enabled or 0):
            # The proxy of the machine is switched off, so it carries nothing.
            return ''
        value, _ = winreg.QueryValueEx(key, 'ProxyServer')
    except OSError:
        return ''
    text = str(value or '').strip()
    if '=' in text or ';' in text:
        # A list of proxies for the protocols. The first one that is not a
        # SOCKS proxy is taken, because it is the one a browser would use.
        for part in re.split(r'[;=]', text):
            part = part.strip()
            if not part or part.lower().startswith('socks'):
                continue
            return part
        return ''
    return text


def _windows_socks():
    """The SOCKS proxy of the machine, as the settings of Windows name it."""
    try:
        import winreg
    except ImportError:
        return ''
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r'Software\Microsoft\Windows\CurrentVersion\Internet Settings',
        )
        value, _ = winreg.QueryValueEx(key, 'ProxyServer')
    except OSError:
        return ''
    for part in re.split(r'[;=]', str(value or '')):
        part = part.strip()
        if part.lower().startswith('socks='):
            return 'socks5://' + part.split('=', 1)[1].strip()
    return ''


def _macos_proxy():
    """The proxy of the machine, as the settings of macOS name it."""
    values = _macos_proxy_settings()
    if not values.get('HTTPEnable'):
        return ''
    return f'{values.get("HTTPProxy")}:{values.get("HTTPPort")}'


def _macos_socks():
    """The SOCKS proxy of the machine, as the settings of macOS name it."""
    values = _macos_proxy_settings()
    if not values.get('SOCKSEnable'):
        return ''
    return f'socks5://{values.get("SOCKSProxy")}:{values.get("SOCKSPort")}'


def _macos_proxy_settings():
    """The proxy settings of macOS, read with the tool of the system."""
    try:
        result = subprocess.run(
            ['scutil', '--proxy'],
            capture_output=True,
            text=True,
            timeout=8,
        )
    except Exception:  # noqa: BLE001 - the tool may not be there
        return {}
    values = {}
    for line in (result.stdout or '').splitlines():
        if ':' not in line:
            continue
        name, _, value = line.partition(':')
        name = name.strip()
        value = value.strip()
        if value in ('0', '1'):
            values[name + 'Enable'] = value == '1'
        elif value:
            values[name] = value
    return values


def _hop_schemes(candidate):
    """The protocols a candidate can speak, the one it is named with first.

    The settings of a machine do not say which protocol a proxy speaks. The
    proxy is asked with the protocol it was named with first, and with the
    other one when that does not answer.

    A candidate that names no protocol at all is asked with SOCKS5 first,
    because that is what the usual programs of this kind listen with: the
    default port of Shadowsocks and of the other clients of the family is a
    SOCKS5 port. A port that speaks HTTP only still answers, because the other
    protocol is asked as well.
    """
    named = str(candidate.get('scheme') or '').lower()
    if named.startswith('socks'):
        return ('socks5', 'http')
    if named:
        return ('http', 'socks5')
    return ('socks5', 'http')


def routes(
    proxy_server,
    proxy_username='',
    proxy_password='',
    preproxy='',
    preproxy_username='',
    preproxy_password='',
    candidates=None,
):
    """Every way the proxy of the environment could be reached.

    The direct way comes first, the way the user would expect. The proxies
    of the machine come after it, one for every protocol they could speak.
    A hop that was asked for is the only way, because the user named it.
    """
    if str(preproxy or '').strip():
        try:
            hop = parse_proxy(preproxy, preproxy_username, preproxy_password)
        except ProxyLocationError as exc:
            raise ProxyTextError(str(exc)) from None
        if hop is not None:
            return [{
                'preproxy': format_proxy(hop.scheme, hop.host, hop.port),
                'preproxy_username': hop.username,
                'preproxy_password': hop.password,
                'source': '指定的前置代理',
            }]
    result = [{
        'preproxy': '',
        'preproxy_username': '',
        'preproxy_password': '',
        'source': '直连',
    }]
    for item in candidates if candidates is not None else system_proxy_candidates():
        address = str(item.get('address') or '').strip()
        if not address:
            continue
        for scheme in _hop_schemes(item):
            try:
                hop = parse_proxy(f'{scheme}://{address}')
            except ProxyLocationError:
                continue
            if hop is None:
                continue
            result.append({
                'preproxy': format_proxy(scheme, hop.host, hop.port),
                'preproxy_username': hop.username,
                'preproxy_password': hop.password,
                'source': f'经系统代理 {format_proxy(scheme, hop.host, hop.port)}',
            })
    return result


def _port_open(host, port, timeout=3.0):
    """Whether something listens on an address.

    It is a cheap question, asked before a request is made, so a proxy that
    is not there is passed over without waiting.
    """
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
    except OSError:
        return False
    try:
        sock.close()
    except OSError:
        pass
    return True


def _route_open(proxy, route, timeout=3.0):
    """Whether the way of the route is open at all."""
    hop = route.get('preproxy') or ''
    if not hop:
        return _port_open(proxy.host, proxy.port, timeout)
    try:
        parsed = parse_proxy(hop)
    except ProxyLocationError:
        return False
    if parsed is None:
        return False
    return _port_open(parsed.host, parsed.port, timeout)


def extract_ip(text):
    """The address the world sees, out of the answer of a site."""
    body = str(text or '')
    match = IPV4.search(body)
    if match:
        return match.group(0)
    for candidate in IPV6.findall(body):
        value = candidate.strip(':')
        if value.count(':') >= 2 and len(value) > 3:
            return value
    return ''


def site_by_id(site_id):
    """The site the proxy can be checked with."""
    wanted = str(site_id or 'cip').strip()
    for item in CHECK_SITES:
        if item['id'] == wanted:
            return item
    return CHECK_SITES[0]


def _address_in(text):
    """The address of a proxy out of the answer of a refresh.

    The providers answer in many ways: a plain address, an address in a
    field of a JSON, or a page that mentions the address somewhere.
    """
    body = str(text or '').strip()
    if not body:
        return '', 0
    try:
        payload = json.loads(body)
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        for key in ('proxy', 'server', 'ip', 'host', 'address'):
            value = str(payload.get(key) or '').strip()
            if not value:
                continue
            host, port = _split_host_port(value)
            if host:
                return host, port
            found = extract_ip(value)
            if found:
                return found, 0
    host, port = _split_host_port(body)
    if host:
        return host, port
    found = extract_ip(body)
    return found, 0


def _refresh_ways(preproxy, preproxy_username, preproxy_password, candidates):
    """The ways the refresh address can be read.

    The address of the refresh belongs to the provider, so it is read the way
    the provider itself is reached: over the hop when there is one, and over
    the connection of this machine when there is none. When the machine has a
    proxy of its own and the address cannot be reached directly, the proxies
    of the machine are tried as well.
    """
    if str(preproxy or '').strip():
        try:
            hop = parse_proxy(preproxy, preproxy_username, preproxy_password)
        except ProxyLocationError as exc:
            raise ProxyTextError(str(exc)) from None
        return [hop] if hop is not None else []
    ways = [None]
    for item in candidates if candidates is not None else system_proxy_candidates():
        address = str(item.get('address') or '').strip()
        if not address:
            continue
        for scheme in _hop_schemes(item):
            try:
                hop = parse_proxy(f'{scheme}://{address}')
            except ProxyLocationError:
                continue
            if hop is not None:
                ways.append(hop)
    return ways


def refresh_proxy_ip(
    refresh_url,
    proxy_server='',
    proxy_username='',
    proxy_password='',
    preproxy='',
    preproxy_username='',
    preproxy_password='',
    timeout=15.0,
    candidates=None,
):
    """Ask the provider of the proxy for a new address of it.

    The address of the refresh belongs to the provider, so it is read the way
    the proxy itself is reached: over the hop when there is one, and over the
    connection of this machine when there is none. The answer is read as an
    address, and the port of the proxy is kept when the answer only names an
    address.
    """
    url = str(refresh_url or '').strip()
    if not url:
        raise ProxyTextError('没有刷新地址')
    if '://' not in url:
        url = 'http://' + url
    problems = []
    body = b''
    status = 0
    for hop in _refresh_ways(preproxy, preproxy_username, preproxy_password, candidates):
        try:
            if hop is None:
                status, body = proxy_geo_fetch(url, '', '', '', timeout)
            else:
                status, body = proxy_geo_fetch(
                    url,
                    f'{hop.scheme}://{hop.host}:{hop.port}',
                    hop.username,
                    hop.password,
                    timeout,
                )
        except Exception as exc:  # noqa: BLE001 - a site of a third party may fail in any way
            problems.append(str(exc)[:120])
            continue
        if status == 200:
            break
        problems.append(f'HTTP {status}')
        body = b''
    if not body:
        raise ProxyTextError(
            '刷新地址没有回答：' + ('；'.join(problems[-3:]) if problems else '没有内容')
        )
    text = body.decode('utf-8', 'replace')
    host, port = _address_in(text)
    if not host:
        raise ProxyTextError('刷新地址没有返回代理地址')
    current = None
    try:
        current = parse_proxy(proxy_server, proxy_username, proxy_password)
    except ProxyLocationError:
        current = None
    if not port and current is not None:
        # The answer only names an address, so the port of the proxy is kept.
        port = current.port
    scheme = current.scheme if current is not None else 'http'
    return {
        'host': host,
        'port': int(port),
        'ip': host,
        'ip_version': ip_version(host),
        'server': format_proxy(scheme, host, port),
    }


def _worth_another_try(problem):
    """Whether a way that failed is worth asking a second time.

    A proxy that refuses the request has made a decision, and asking again
    changes nothing. A proxy whose own tunnel broke, or that did not answer
    in time, is a different story: the next request often goes through, and
    a check that gives up at the first hiccup is no use to anyone.
    """
    text = str(problem or '')
    if '代理拒绝建立隧道' in text:
        # A 4xx is a decision of the proxy, a 5xx is a fault of it.
        return ' 5' in text
    return '没有在规定时间内回应' in text or 'timed out' in text


def probe_route(proxy, route, url, timeout, server):
    """Ask a site what address it sees, over one way of reaching the proxy.

    The request travels over the proxy, so the answer belongs to the proxy and
    not to this computer. A way that answers with an address works, and a way
    that does not is told apart from a way that was never there.

    The proxy has to answer with a real page of the site. A proxy that refuses
    the request, because it does not like the address the request comes from or
    because the credential is wrong, is not a way that works.
    """
    if not _route_open(proxy, route):
        return '', f"{route['source']}：连不上"
    try:
        status, body = proxy_geo_fetch(
            url,
            server,
            proxy.username,
            proxy.password,
            timeout,
            preproxy=route['preproxy'],
            preproxy_username=route['preproxy_username'],
            preproxy_password=route['preproxy_password'],
        )
    except Exception as exc:  # noqa: BLE001 - a site of a third party may fail in any way
        return '', f"{route['source']}：{str(exc)[:120]}"
    if status != 200:
        return '', f"{route['source']}：{urlsplit(url).hostname or '检测站'} 返回 HTTP {status}"
    ip = extract_ip(body.decode('utf-8', 'replace'))
    if not ip:
        return '', f"{route['source']}：{urlsplit(url).hostname or '检测站'} 的页面上没有出口地址"
    return ip, ''


def _summary(problems):
    """The reasons of a failure, in a few words.

    The first ways that were tried are the ones the user thinks of, so they
    are kept. The ways of the machine are many, so only the last of them is
    kept as well.
    """
    if len(problems) <= 6:
        return '；'.join(problems)
    return '；'.join(problems[:3] + ['…'] + problems[-2:])


def _probe_batch(proxy, batch, url, timeout, server):
    """Ask the ways of one batch at the same time and take the first answer.

    The way that answers first wins. Among the ways that answer in the same
    moment, the one that comes first in the list wins, so the way the user
    expects - the proxy on its own, before the proxies of the machine - is
    still the one that is kept.
    """
    problems = []
    answers = []
    pool = ThreadPoolExecutor(max_workers=min(12, len(batch)))
    try:
        jobs = {}
        for index, route in enumerate(batch):
            future = pool.submit(probe_route, proxy, route, url, timeout, server)
            jobs[future] = (index, route)
        pending = set(jobs)
        while pending:
            done, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                index, route = jobs[future]
                try:
                    ip, problem = future.result()
                except Exception as exc:  # noqa: BLE001 - a proxy of a third party may fail in any way
                    ip, problem = '', str(exc)[:120]
                if ip:
                    answers.append((index, route, ip))
                else:
                    problems.append((index, problem))
            if answers:
                answers.sort(key=lambda item: item[0])
                index, route, ip = answers[0]
                return route, ip, problems
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return None, '', problems


def _probe_routes(proxy, all_routes, url, timeout, server):
    """Ask every route and take the one that answers first.

    The routes are asked in parallel, because that is the only way this stays
    quick: a machine names a dozen local ports that nothing listens on, and a
    route that does not answer would otherwise make every route behind it
    wait for the whole timeout before it is even tried. Asked at the same
    time, the route that carries the connection answers in the seconds it
    needs, and the others do not hold it up.

    The ways are asked in two rounds. The first one carries the proxy on its
    own and the SOCKS5 ways of the machine, because that is what the usual
    programs of this kind listen with. The second one carries the ways that
    speak HTTP, and it is only asked when the first round found nothing. A
    way that was found this way is therefore a way that really works, and
    not one that happened to answer first.

    A way that failed because its own tunnel broke is asked a second time,
    because the next request often goes through.
    """
    if not all_routes:
        return None, '', []
    socks = [
        (index, route) for index, route in enumerate(all_routes)
        if not route['preproxy'] or route['preproxy'].startswith('socks')
    ]
    http = [
        (index, route) for index, route in enumerate(all_routes)
        if route['preproxy'] and not route['preproxy'].startswith('socks')
    ]
    problems = {}

    def remember(found):
        for index, text in found:
            problems.setdefault(index, text)

    for batch in (socks, http):
        if not batch:
            continue
        for attempt in range(2):
            route, ip, found = _probe_batch(
                proxy, [item[1] for item in batch], url, timeout, server
            )
            if route is not None:
                return route, ip, [problems[key] for key in sorted(problems)]
            remember(found)
            if attempt == 0 and not any(_worth_another_try(text) for _, text in found):
                break
    return None, '', [problems[key] for key in sorted(problems)]


def resolve_route(
    proxy_server,
    proxy_username='',
    proxy_password='',
    site='cip',
    preproxy='',
    preproxy_username='',
    preproxy_password='',
    timeout=20.0,
    candidates=None,
):
    """Find the way the proxy of the environment can be reached.

    The proxy is tried directly first, because that is the way the user
    expects. When that does not work, the proxies of the machine are tried one
    after the other, and the first one that carries a request through the
    proxy of the environment is the way that works.

    The way is returned with the answer, so the caller can keep it: the kernel
    reaches the proxy over the same way.
    """
    try:
        proxy = parse_proxy(proxy_server, proxy_username, proxy_password)
    except ProxyLocationError as exc:
        raise ProxyTextError(str(exc)) from None
    if proxy is None:
        raise ProxyTextError('请先填写代理地址')

    chosen = site_by_id(site)
    server = format_proxy(proxy.scheme, proxy.host, proxy.port)
    all_routes = routes(
        proxy_server,
        proxy_username,
        proxy_password,
        preproxy=preproxy,
        preproxy_username=preproxy_username,
        preproxy_password=preproxy_password,
        candidates=candidates,
    )
    route, ip, problems = _probe_routes(
        proxy, all_routes, chosen['url'], timeout, server
    )
    if route is not None:
        return {
            'ok': True,
            'ip': ip,
            'site': chosen['id'],
            'site_name': chosen['name'],
            'route': route['source'],
            'preproxy': route['preproxy'],
            'preproxy_username': route['preproxy_username'],
            'preproxy_password': route['preproxy_password'],
            'problems': problems,
        }
    return {
        'ok': False,
        'ip': '',
        'site': chosen['id'],
        'site_name': chosen['name'],
        'route': '',
        'preproxy': '',
        'preproxy_username': '',
        'preproxy_password': '',
        'problems': problems,
        'error': _summary(problems),
    }


def _known_route(preproxy, preproxy_username, preproxy_password):
    """The way the user named, or nothing when the user named none.

    A way that is named is the only way that is tried, so the check does not
    have to look for one. That makes the two questions of a check - the exit
    address and the place of that address - independent of each other, and
    they can travel at the same time.
    """
    if not str(preproxy or '').strip():
        return None
    try:
        hop = parse_proxy(preproxy, preproxy_username, preproxy_password)
    except ProxyLocationError as exc:
        raise ProxyTextError(str(exc)) from None
    if hop is None:
        return None
    return {
        'preproxy': format_proxy(hop.scheme, hop.host, hop.port),
        'preproxy_username': hop.username,
        'preproxy_password': hop.password,
        'source': '指定的前置代理',
    }


def check_proxy(
    proxy_server,
    proxy_username='',
    proxy_password='',
    site='cip',
    preproxy='',
    preproxy_username='',
    preproxy_password='',
    timeout=20.0,
    candidates=None,
):
    """Ask a site what address it sees, and where that address is.

    The request goes through the proxy, so the answer belongs to the proxy and
    not to this computer. When the proxy does not work directly, the proxies
    of the machine are tried one after the other, and the hop that carries the
    connection is used for the whole check.

    The way that was found is written into the environment by the caller, so
    the kernel reaches the proxy over the same way.

    The exit address and the place of that address are two questions, and
    when the way is already known both of them can be asked at the same time.
    One round trip is then enough for the whole check.
    """
    known = _known_route(preproxy, preproxy_username, preproxy_password)
    place = {}
    place_problem = ''
    if known is not None:
        # The way is known, so the two questions travel at the same time and
        # one round trip is enough for the whole check.
        with ThreadPoolExecutor(max_workers=2) as pool:
            route_job = pool.submit(
                resolve_route,
                proxy_server,
                proxy_username,
                proxy_password,
                site=site,
                preproxy=preproxy,
                preproxy_username=preproxy_username,
                preproxy_password=preproxy_password,
                timeout=timeout,
                candidates=candidates,
            )
            place_job = pool.submit(
                proxy_geo_locate,
                proxy_server,
                proxy_username,
                proxy_password,
                timeout,
                preproxy=known['preproxy'],
                preproxy_username=known['preproxy_username'],
                preproxy_password=known['preproxy_password'],
                fresh=True,
            )
            found = route_job.result()
            try:
                place = place_job.result()
            except Exception as exc:  # noqa: BLE001 - a service of a third party may fail in any way
                place_problem = str(exc)[:120]
        if not found['ok']:
            raise ProxyTextError('代理检测失败：' + found['error'])
    else:
        # The way is not known yet, so the position can only be read after the
        # way that carries the connection has been found.
        found = resolve_route(
            proxy_server,
            proxy_username,
            proxy_password,
            site=site,
            preproxy=preproxy,
            preproxy_username=preproxy_username,
            preproxy_password=preproxy_password,
            timeout=timeout,
            candidates=candidates,
        )
        if not found['ok']:
            raise ProxyTextError('代理检测失败：' + found['error'])
        try:
            place = proxy_geo_locate(
                proxy_server,
                proxy_username,
                proxy_password,
                timeout=timeout,
                preproxy=found['preproxy'],
                preproxy_username=found['preproxy_username'],
                preproxy_password=found['preproxy_password'],
                fresh=True,
            )
        except Exception as exc:  # noqa: BLE001 - a service of a third party may fail in any way
            place_problem = str(exc)[:120]
    if place_problem:
        found['problems'] = list(found['problems']) + [place_problem]

    return {
        **found,
        'ip': found['ip'] or str(place.get('ip') or ''),
        'country': str(place.get('country') or ''),
        'country_code': str(place.get('country_code') or ''),
        'city': str(place.get('city') or ''),
        'isp': str(place.get('isp') or ''),
        'timezone': str(place.get('timezone') or ''),
    }


def detect_preproxy(
    proxy_server,
    proxy_username='',
    proxy_password='',
    site='cip',
    timeout=15.0,
    candidates=None,
):
    """The hop that the proxy of the environment needs, or nothing.

    The proxy is tried directly first. When it does not answer that way, the
    proxies of the machine are tried, and the one that carries the connection
    is returned. An empty answer means that the proxy can be reached without
    a hop.
    """
    found = resolve_route(
        proxy_server,
        proxy_username,
        proxy_password,
        site=site,
        timeout=timeout,
        candidates=candidates,
    )
    if not found['ok']:
        return {
            'ok': False,
            'preproxy': '',
            'preproxy_username': '',
            'preproxy_password': '',
            'route': '',
            'problems': found['problems'],
            'error': found['error'],
        }
    return {
        'ok': True,
        'preproxy': found['preproxy'],
        'preproxy_username': found['preproxy_username'],
        'preproxy_password': found['preproxy_password'],
        'route': found['route'],
        'ip': found['ip'],
        'problems': found['problems'],
        'error': '',
    }
