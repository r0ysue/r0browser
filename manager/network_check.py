"""Read-only connectivity checks for Manager sign-in and the standalone support tool."""

import hashlib
import http.client
import ipaddress
import json
import socket
import ssl
import sys
import tempfile
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib import request
from urllib.parse import urlsplit

from secure_tls import client_context

HOST = 'api.r0browser.com'
READY = '/api/v1/public/ready'
TIMEOUT = 10
_check_lock = threading.Lock()

STAGES = {
    'route': '连接方式',
    'dns': 'DNS 解析',
    'tcp': 'TCP 连接',
    'tunnel': '代理隧道',
    'tls': 'TLS 握手与证书',
    'http': 'HTTP 响应',
    'api': '云端服务',
    'clock': '系统时间',
}
HINTS = {
    'route': '请检查系统代理和 HTTPS_PROXY 设置。',
    'dns': '请检查 DNS 和 hosts 设置，或切换网络后重试。',
    'tcp': '请检查网络连接及防火墙的出站规则，或换用手机热点重试。',
    'tunnel': '请检查代理是否可用，以及是否允许连接目标域名的 443 端口。',
    'tls': '请核对电脑时间，检查证书信任链和 HTTPS 代理设置。',
    'http': '请检查网络是否需要网页登录，或换用手机热点重试。',
    'api': '请稍后重试。如果问题持续，请将报告发给技术支持。',
    'clock': '请同步电脑日期和时间后重试。',
}


def display_time(value):
    try:
        value = value.astimezone()
    except (ValueError, OSError, OverflowError):
        pass  # Some private CAs set notAfter to the last day of year 9999.
    return value.strftime('%Y-%m-%d %H:%M:%S %z')


def common_name(name):
    fields = {key: text for group in name for key, text in group}
    text = fields.get('commonName') or fields.get('organizationName') or '（没有通用名）'
    # Certificate subjects are remote input. Keep the report single-line and readable.
    return ''.join(c for c in text if not unicodedata.category(c).startswith('C'))[:180]


@dataclass
class Certificate:
    name: str
    issuer: str
    serial: str
    fingerprint: str
    start: datetime
    end: datetime

    @classmethod
    def read(cls, cert):
        info = cert.get_info()
        der = ssl.PEM_cert_to_DER_cert(cert.public_bytes())

        def date(key):
            return datetime.fromtimestamp(ssl.cert_time_to_seconds(info[key]), timezone.utc)

        return cls(
            common_name(info['subject']),
            common_name(info['issuer']),
            info['serialNumber'],
            hashlib.sha256(der).hexdigest().upper(),
            date('notBefore'),
            date('notAfter'),
        )

    def validity(self, now):
        if self.end <= now:
            return '已过期'
        if self.start > now:
            return '尚未生效'
        return '在有效期内'


@dataclass
class Check:
    now: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    route: str = '未确定'
    verified: bool = False
    error: str = ''
    code: int | None = None
    chain: list[Certificate] = field(default_factory=list)
    sent: list[Certificate] = field(default_factory=list)
    stores: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    steps: dict = field(default_factory=dict)
    stage: str = 'route'
    started: float = field(default_factory=time.monotonic)
    advice: str = ''
    via_proxy: bool = False
    host: str = HOST

    def begin(self, stage):
        self.stage = stage
        self.started = time.monotonic()

    def finish(self, detail, state='ok'):
        self.steps[self.stage] = {
            'state': state,
            'detail': detail,
            'ms': round((time.monotonic() - self.started) * 1000),
        }

    def fail(self, error, advice=''):
        self.error = error
        self.advice = advice or HINTS[self.stage]
        self.finish(error, 'failed')

    def rows(self):
        for key, name in STAGES.items():
            if not self.via_proxy and key == 'tunnel':
                continue
            if self.via_proxy and key in ('dns', 'tcp'):
                name = '代理地址解析' if key == 'dns' else '连接代理'
            step = self.steps.get(key, {'state': 'skipped', 'detail': '未检测', 'ms': None})
            yield {'id': key, 'name': name, **step}

    def state(self):
        if self.error:
            return 'failed'
        if any(step['state'] == 'warning' for step in self.steps.values()):
            return 'warning'
        return 'ok'

    def summary(self):
        if self.code == 10:
            expired = [c.name for c in self.chain if c.end <= self.now]
            if expired:
                return '已过期  ·  ' + '、'.join(expired)
            return '证书过期，未取得具体证书'
        if self.code == 9:
            return '证书尚未生效，请核对电脑时间'
        if self.code is not None:
            return f'证书校验失败，错误码 {self.code}'
        if self.error:
            return f'{STAGES[self.stage]}失败 · {self.error}'
        return '网络连接正常' if self.state() == 'ok' else '已连接，部分项目需要检查'

    def report(self):
        lines = [
            'R0Browser  |  登录服务网络检测',
            f'检测结果    {self.summary()}',
            f'检测时间    {display_time(self.now)}（电脑时间）',
            f'检测目标    https://{self.host}{READY}',
            f'网络路径    {self.route}',
            f'检测环境    Python {sys.version.split()[0]} / {ssl.OPENSSL_VERSION}',
        ]
        if self.advice:
            lines.append(f'处理建议    {self.advice}')
        if self.code is not None:
            lines.append(f'verify_code = {self.code}')
        lines.extend(self.notes)
        lines.append('')
        states = {'ok': '通过', 'warning': '注意', 'failed': '失败', 'skipped': '未检测'}
        for row in self.rows():
            timing = '' if row['ms'] is None else f'  ({row["ms"]} ms)'
            detail = '' if row['state'] == 'skipped' else '  ' + row['detail']
            lines.append(f'【{states[row["state"]]}】 {row["name"]}{detail}{timing}')
        lines.append('本次只访问公开接口，未提交登录信息。')
        if not self.chain and not self.sent:
            return '\n'.join(lines) + '\n'

        sent_ids = [c.fingerprint for c in self.sent]
        chain_ids = [c.fingerprint for c in self.chain]
        lines.extend(['', '一、OpenSSL 本次校验使用的证书链（从站点证书开始）'])
        if not self.chain:
            lines.append('未取得校验链，无法据此判定具体过期证书。')
        for group, certs in [('校验链', self.chain), ('对端', self.sent)]:
            if group == '对端':
                lines.extend(['', '二、对端在握手时发送的证书（未被选用的证书不代表故障原因）'])
                if not certs:
                    lines.append('未取得对端证书。')
            for depth, cert in enumerate(certs):
                if group == '对端' and cert.fingerprint in chain_ids:
                    idx = chain_ids.index(cert.fingerprint)
                    lines.append(f'对端 #{depth}  {cert.name}  →  校验链 #{idx}')
                    continue
                source = []
                if cert.fingerprint in sent_ids:
                    source.append('对端发送')
                source.extend(self.stores.get(cert.fingerprint, []))
                lines.extend(
                    [
                        '',
                        f'{group} #{depth}  【{cert.validity(self.now)}】  {cert.name}',
                        f'  颁发者    {cert.issuer}',
                        f'  生效时间  {display_time(cert.start)}',
                        f'  到期时间  {display_time(cert.end)}',
                        f'  匹配位置  {"、".join(source) or "未识别"}',
                        f'  序列号    {cert.serial}',
                        f'  SHA-256   {cert.fingerprint}',
                    ]
                )
        return '\n'.join(lines) + '\n'


def open_route(result):
    # Match urllib's proxy selection. Never log the URL or forward proxy credentials.
    proxy = request.getproxies().get('https')
    if not proxy or request.proxy_bypass(result.host):
        result.route = '直连（按客户端设置）'
        return http.client.HTTPConnection(result.host, 443, timeout=TIMEOUT)
    result.via_proxy = True
    result.route = '环境变量代理' if request.getproxies_environment().get('https') else '系统代理'
    parts = urlsplit(proxy if '://' in proxy else '//' + proxy)
    if not parts.hostname or parts.scheme not in ('', 'http', 'https'):
        raise ValueError('unsupported proxy')
    if parts.username is not None:
        result.notes.append('代理配置包含身份信息，本次检测不发送代理凭据。')
    conn = http.client.HTTPConnection(parts.hostname, parts.port or 443, timeout=TIMEOUT)
    conn.set_tunnel(result.host, 443)
    return conn


def connect(conn, result):
    # Resolve only the actual next hop. For CONNECT, the proxy resolves the API host.
    result.begin('dns')
    addresses = socket.getaddrinfo(conn.host, conn.port, 0, socket.SOCK_STREAM)
    if not addresses:
        raise socket.gaierror()
    families = sorted({'IPv6' if a[0] == socket.AF_INET6 else 'IPv4' for a in addresses})
    suspicious = not result.via_proxy and any(
        ipaddress.ip_address(a[4][0]).is_loopback or ipaddress.ip_address(a[4][0]).is_unspecified
        for a in addresses
    )
    if suspicious:
        result.finish('解析到了本机或未指定地址', 'warning')
        result.advice = HINTS['dns']
    else:
        result.finish(' / '.join(families))
    result.begin('tcp')
    deadline = time.monotonic() + TIMEOUT
    for index, (family, kind, protocol, _, address) in enumerate(addresses):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError()
        sock = socket.socket(family, kind, protocol)
        try:
            sock.settimeout(min(remaining, 4) if index + 1 < len(addresses) else remaining)
            sock.connect(address)
        except OSError as exc:
            sock.close()
            if index + 1 == len(addresses):
                raise
            result.notes.append(f'候选地址 #{index + 1} 连接失败  {type(exc).__name__}')
            continue
        conn.sock = sock
        sock.settimeout(TIMEOUT)
        result.finish('已连接代理' if result.via_proxy else 'TCP 443')
        break
    if result.via_proxy:
        result.begin('tunnel')
        conn._tunnel()
        result.finish('CONNECT 200')


def read_chain(tls, method, result):
    # On CPython 3.11 these are exposed on _sslobj. After a failed handshake
    # get_verified_chain returns the attempted validation path, not proof of trust.
    try:
        getter = getattr(tls._sslobj, method)
        return [Certificate.read(cert) for cert in getter() or ()]
    except (AttributeError, KeyError, ValueError, TypeError, OSError, OverflowError):
        result.notes.append(f'无法读取完整证书信息（{method}）。')
        return []


def match_stores(result):
    if sys.platform != 'win32':
        return
    wanted = {c.fingerprint for c in result.chain + result.sent}
    for store in ('CA', 'ROOT'):
        try:
            for der, encoding, _ in ssl.enum_certificates(store):
                if encoding == 'x509_asn':
                    digest = hashlib.sha256(der).hexdigest().upper()
                    if digest in wanted:
                        result.stores.setdefault(digest, []).append('Windows ' + store)
        except OSError:
            result.notes.append(f'无法对照 Windows {store} 证书库。')


def note_excluded_cas(result, skipped):
    if not skipped:
        return
    result.notes.append(f'已从本次校验中排除 Windows CA 库中过期的中间证书（{len(skipped)} 张）。')
    # Decode offline. Do not list unrelated local CA names in a support report.
    issuers = {(cert.name, cert.issuer) for cert in result.chain[1:]}
    try:
        decoder = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        decoder.load_verify_locations(cadata=b''.join(skipped))
        for info in decoder.get_ca_certs():
            name = common_name(info['subject'])
            if (name, common_name(info['issuer'])) in issuers:
                expiry = datetime.fromtimestamp(ssl.cert_time_to_seconds(info['notAfter']), timezone.utc)
                result.notes.append(f'已排除同名旧证书    {name}  ·  到期时间 {display_time(expiry)}')
    except (KeyError, OSError, ValueError, OverflowError):
        pass  # Optional metadata must not change the handshake result.


def check_api(tls, result):
    # Only use the fixed anonymous endpoint. Never follow redirects or include response text.
    result.begin('http')
    tls.settimeout(6)
    tls.sendall(
        (
            f'GET {READY} HTTP/1.1\r\nHost: {result.host}\r\n'
            'Accept: application/json\r\nX-R0-Client: desktop\r\nConnection: close\r\n\r\n'
        ).encode('ascii')
    )
    with http.client.HTTPResponse(tls) as response:
        response.begin()
        status = response.status
        result.finish(f'HTTP {status}')
        server_date = response.getheader('Date', '')
        result.begin('api')
        if status not in (200, 503):
            if status == 429:
                advice = '请求过于频繁，请稍后重试。'
            elif status == 403:
                advice = '请求被拒绝，请检查网络访问限制或联系技术支持。'
            elif 300 <= status < 400:
                advice = HINTS['http']
            else:
                advice = HINTS['api']
            result.fail(f'HTTP {status}', advice)
        else:
            raw = response.read(8193)
            try:
                data = json.loads(raw) if len(raw) <= 8192 else None
            except (ValueError, UnicodeError, RecursionError):
                data = None
            checks = data.get('checks') if isinstance(data, dict) else None
            if not isinstance(checks, dict):
                result.fail(
                    '服务暂不可用' if status == 503 else '接口响应格式异常',
                    HINTS['api'] if status == 503 else HINTS['http'],
                )
            elif checks.get('database') == 'error':
                result.fail('云端数据库未就绪')
            elif checks.get('signing') == 'error':
                result.fail('云端签名服务未就绪')
            elif (
                status != 200
                or data.get('status') != 'ready'
                or any(checks.get(k) != 'ok' for k in ('database', 'signing'))
            ):
                result.fail('服务暂不可用')
            else:
                result.finish('服务已就绪')

    try:
        server = parsedate_to_datetime(server_date)
        delta = round((datetime.now(timezone.utc) - server).total_seconds())
        state = 'warning' if abs(delta) > 300 else 'ok'
        result.steps['clock'] = {'state': state, 'detail': f'{delta:+d} s', 'ms': None}
        result.notes.append('时间差为本机时间减去服务端 HTTP Date，仅供参考。')
        if state == 'warning' and not result.error:
            result.advice = HINTS['clock']
    except (ValueError, TypeError, OverflowError, IndexError):
        result.notes.append('未取得可比对的 HTTP Date。')


def handshake(tls, result):
    try:
        tls.do_handshake()
        result.verified = True
        result.finish(tls.version() or 'TLS')
    except ssl.SSLCertVerificationError as exc:
        result.code = exc.verify_code
        result.fail(exc.verify_message)
    finally:
        result.now = datetime.now(timezone.utc)
        result.chain = read_chain(tls, 'get_verified_chain', result)
        result.sent = read_chain(tls, 'get_unverified_chain', result)
    match_stores(result)
    if result.verified:
        check_api(tls, result)


def check(*, international=False):
    result = Check(host='api.r0browser.dev' if international else HOST)
    conn = None
    try:
        conn = open_route(result)
        result.finish(result.route)
        connect(conn, result)
        result.begin('tls')
        context, skipped = client_context()
        with context.wrap_socket(
            conn.sock, server_hostname=result.host, do_handshake_on_connect=False
        ) as tls:
            handshake(tls, result)
        note_excluded_cas(result, skipped)
    except socket.gaierror:
        result.fail('域名解析失败')
    except TimeoutError:
        result.fail('网络连接超时')
    except ConnectionRefusedError:
        result.fail('连接被拒绝')
    except (ConnectionResetError, ConnectionAbortedError, http.client.RemoteDisconnected):
        result.fail('连接被中断')
    except ssl.SSLError as exc:
        result.fail(exc.reason or 'SSL_ERROR')
    except http.client.HTTPException:
        result.fail('HTTP 响应不完整或格式错误')
    except ValueError:
        result.fail('无法解析网络或代理设置')
    except OSError as exc:
        if str(exc).startswith('Tunnel connection failed:'):
            if str(exc).startswith('Tunnel connection failed: 407'):
                result.fail(
                    '代理隧道连接失败（407，代理要求身份验证）',
                    '检测不会发送代理凭据，请核对代理认证设置。',
                )
            else:
                result.fail('代理隧道连接失败')
        else:
            result.fail(f'OS error {getattr(exc, "winerror", None) or exc.errno}')
    except Exception as exc:
        # Never put raw exceptions (which can contain proxy URLs and paths) in a support report.
        result.fail(type(exc).__name__)
    finally:
        if conn:
            conn.close()
    if result.via_proxy and result.stage in ('tcp', 'dns') and result.error:
        result.advice = '无法连接代理，请检查代理地址、端口和代理程序是否运行。'
    return result


def recent_login_failure(log_dir, now, mode='cn'):
    """Show the last actual sign-in separately from the anonymous probe; never echo free text."""
    try:
        with (log_dir / 'auth-network.json').open('rb') as handle:
            log = json.loads(handle.read(512 * 1024))
        records = log.get('records', []) if isinstance(log, dict) else log
        if not isinstance(records, list):
            return ''
        for row in reversed(records):
            if (
                not isinstance(row, dict)
                or row.get('operation') != 'login'
                or (row.get('mode') != mode and not (mode == 'cn' and row.get('mode') == 'online'))
            ):
                continue
            path = row.get('path')
            if path == '/api/v1/auth/logout':
                continue  # Cleanup after a failed device registration.
            if path not in (
                '/api/v1/auth/login',
                '/api/v1/me',
                '/api/v1/client/register',
                '/api/v1/auth/refresh',
            ):
                return ''
            stamp = datetime.fromisoformat(row['time'])
            if not 0 <= (now - stamp).total_seconds() <= 86400:
                return ''
            outcome = row.get('outcome')
            if outcome not in (
                'dns',
                'timeout',
                'tls_certificate',
                'tls_handshake',
                'connection_closed',
                'connection_refused',
                'proxy_tunnel',
                'network_error',
                'http_error',
                'invalid_json',
                'response_error',
            ):
                return ''
            parts = [display_time(stamp), path, outcome]
            for key in ('http_status', 'verify_code', 'winerror', 'errno'):
                if type(row.get(key)) is int:
                    parts.append(f'{key}={row[key]}')
            return ' · '.join(parts)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
        pass
    return ''


def manager_report(log_dir: Path, *, international=False):
    """Keep only the most recent local report, outside the diagnostic upload allowlist."""
    if not _check_lock.acquire(blocking=False):
        raise ValueError('正在检测网络，请稍后重试。')
    try:
        result = check(international=True) if international else check()
        previous = recent_login_failure(log_dir, result.now, 'global' if international else 'cn')
        if previous:
            result.notes.append(f'最近一次登录失败（历史记录）    {previous}')
        report = result.report()
        path = log_dir / 'network-check.txt'
        saved = ''
        temp = None
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode='w', encoding='utf-8-sig', dir=log_dir, delete=False
            ) as handle:
                temp = Path(handle.name)
                handle.write(report)
            temp.replace(path)
            saved = str(path)
        except OSError:
            if temp:
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass
        return {
            'state': result.state(),
            'steps': list(result.rows()),
            'advice': result.advice,
            'previous_failure': previous,
            'verified': result.verified,
            'verify_code': result.code,
            'error': result.error,
            'host': result.host,
            'checked_at': result.now.isoformat(),
            'chain': [
                {
                    'name': c.name,
                    'issuer': c.issuer,
                    'expires': c.end.isoformat(),
                    'validity': c.validity(result.now),
                }
                for c in result.chain
            ],
            'path': saved,
            'report': report,
        }
    finally:
        _check_lock.release()
