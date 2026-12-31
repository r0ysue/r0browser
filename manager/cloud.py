"""R0 cloud account bridge. Tokens stay DPAPI-encrypted on this computer."""

import json
import os
import platform
import ssl
import threading
import time
import uuid
from http.client import HTTPException
from pathlib import Path
from urllib import request, error, parse
from auth_network_log import AuthNetworkLog
import cn_transport
from secure_tls import open_request
from platform_compat import IS_WINDOWS, IS_MACOS, IS_LINUX, KERNEL_PLATFORM_ID, ProcessFileLock, can_switch_region
from denial import describe as describe_denial
from entitlement_cache import EntitlementCache, key_digest

DEVICE_NAMES = {
    'windows': 'Windows PC',
    'macos': 'Mac',
    'linux': 'Linux PC',
}
DEVICE_NAME = DEVICE_NAMES.get(
    'windows' if IS_WINDOWS else 'macos' if IS_MACOS else 'linux' if IS_LINUX else '',
    'Unknown Device',
)

# The fingerprint generator has two independent implementations. The manager
# offers the sampled one, because it uses the weights of real devices. The
# stable one keeps its old contract for the environments that were created
# with it, and the old entries of the service still speak for it.
FINGERPRINT_GENERATION_STABLE = 'stable'
FINGERPRINT_GENERATION_SAMPLED = 'sampled-v1'
FINGERPRINT_GENERATION_MODES = (
    FINGERPRINT_GENERATION_STABLE,
    FINGERPRINT_GENERATION_SAMPLED,
)
SAMPLED_GENERATOR_VERSION = 'chromium-fingerprint-sampled-v2'
# The sampled generator only builds fingerprints for desktop Chromium. Linux
# and Android keep the snapshot of their own template, and the kernel derives
# the fingerprint from that snapshot and the seed itself.
SAMPLED_PLATFORMS = ('windows', 'macos')
# How long the answer of the service about the sampled generator is kept. The
# template list is asked for every time an environment is created, and the
# capability of the service does not change between two of them.
SAMPLED_CAPABILITY_TTL = 600

# The service reports the seats of an account through the entitlement entry.
# It has no dedicated seat endpoint, so this is the source of the report.
SEAT_SOURCE = 'me/entitlement'


class CloudUnreachable(ValueError):
    """The service could not be reached, or could not answer at all.

    It stays a ValueError, so every caller that already handles a failed cloud
    call keeps working. The launch check tells it apart from a refusal, which
    is the one distinction the offline fallback needs.
    """

    unreachable = True
    no_failover = False


def _number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def normalize_seats(payload):
    """Shape the seat report of an entitlement answer.

    The service exposes the concurrent instance seats of the workspace
    (``used_instances`` against ``total_instances``) and the number of active
    API key leases (``active_connections``). It exposes no per-user seat
    endpoint, and ``device_limit`` is 0 for every plan, which means the number
    of registered devices is not capped.
    """
    data = payload if isinstance(payload, dict) else {}
    used = _number(data.get('used_instances'))
    total = _number(data.get('total_instances'))
    device_limit = _number(data.get('device_limit'))
    return {
        'available': bool(data),
        'source': SEAT_SOURCE if data else 'none',
        'used': used,
        'limit': total,
        'remaining': None if used is None or total is None else max(total - used, 0),
        'base_instances': _number(data.get('base_instances')),
        'extra_instances': _number(data.get('extra_instances')),
        'active_connections': _number(data.get('active_connections')),
        'device_limit': device_limit,
        'devices_unlimited': device_limit is None or device_limit <= 0,
        'plan_name': str(data.get('plan_name') or '')[:100],
        'expires_at': str(data.get('expires_at') or '')[:100],
        'code': '',
        'error': '',
    }


REGION_RESTRICTED = (
    '国内线路仅适用于中国大陆时区且系统界面语言为简体中文的电脑。'
    ' The China region requires a mainland China time zone and Simplified Chinese system language.'
)


def selected_mode(root, *, online_only=True):
    region = os.getenv('R0_REGION', '').strip().lower()
    if region not in ('', 'cn', 'global'):
        raise ValueError('R0_REGION must be cn or global')
    configured = os.environ.get('R0_CLOUD_API', '').rstrip('/')
    eligible = can_switch_region()
    if not eligible and (region == 'cn' or configured == CloudAccount.origins['cn']):
        raise ValueError(REGION_RESTRICTED)
    if region:
        return region
    default = 'global'
    if not online_only and configured:
        if configured not in CloudAccount.origins.values():
            raise ValueError('R0_CLOUD_API must be a supported server URL')
        default = next(key for key, url in CloudAccount.origins.items() if url == configured)
    if not eligible:
        return 'global'
    try:
        saved = json.loads((Path(root) / 'cloud-mode.json').read_text(encoding='utf-8'))
    except FileNotFoundError:
        return default
    except (ValueError, OSError):
        return 'global'
    mode = saved.get('mode') if isinstance(saved, dict) else None
    if mode == 'online':  # Legacy files only. Never accept this as a switch command.
        return 'cn'
    if mode in ('cn', 'global') or (mode == 'local' and not online_only):
        return mode
    return 'global'


class CloudAccount:
    origins = {
        'local': 'http://127.0.0.1:8088',
        'cn': cn_transport.MAINLAND,
        'global': 'https://api.r0browser.dev',
    }

    def __init__(self, data: Path, crypt, *, online_only=False, settings_root=None):
        self.data_dir = data
        self.settings_path = (settings_root or data) / 'cloud-mode.json'
        self.crypt = crypt
        self.lock = threading.RLock()
        self.auth_network_log = AuthNetworkLog(data)
        self.cli_key = ''
        self._cli_grant = {}
        self._cli_until = 0.0
        self._cli_binding = None
        self.online_only = bool(online_only)
        self._select_mode(selected_mode(self.settings_path.parent, online_only=self.online_only))
        self.required = os.environ.get('R0_CLOUD_REQUIRED', 'true').lower() != 'false'
        # What the service said about the sampled generator, and when it said
        # it. The answer is kept for a while, because it is asked for every
        # time an environment is created.
        self._sampled_capability = None
        self._sampled_capability_at = 0.0

    def directory_for(self, mode):
        return self.data_dir / 'international' if mode == 'global' else self.data_dir

    def check_launch_region(self):
        """Avoid using a stale account key after another process changes the region."""
        if self.mode in ('global', 'cn') and self.mode != selected_mode(self.settings_path.parent):
            raise ValueError('线路已变更，请重新打开管理器或重新运行命令。 Service region changed, please restart.')

    def _select_mode(self, mode):
        if mode not in self.origins:
            raise ValueError('无效的服务模式')
        self.mode = mode
        self.origin = self.origins[mode]
        self._cn_transport = cn_transport.ChinaTransport() if mode == 'cn' else None
        # The old global endpoint shared the domestic database. Never send its
        # root-level cloud-account-global.json to the independent .dev service.
        self.service_dir = self.directory_for(mode)
        self.path = self.service_dir / (
            'cloud-account.json' if mode == 'local' else f'cloud-account-{mode}.json'
        )

    def _same_service(self, mode):
        # Existing CLI bindings predate the cn name.
        return mode == self.mode or (self.mode == 'cn' and mode == 'online')

    def _clear_diagnostic_queue(self):
        try:
            (self.data_dir / 'logs' / 'diagnostic-upload-queue.jsonl').unlink(missing_ok=True)
        except OSError:
            pass

    def mode_info(self):
        with self.lock:
            return {
                'mode': self.mode, 'origin': self.origin,
                'switchable': can_switch_region() and not os.getenv('R0_REGION', '').strip(),
                'allow_local': not self.online_only,
            }

    def validate_mode(self, mode):
        if self.online_only and mode not in ('cn', 'global'):
            raise ValueError('发布版本仅支持上线模式')
        if not isinstance(mode, str) or mode not in self.origins:
            raise ValueError('无效的服务模式')
        if mode != 'global' and not can_switch_region():
            raise ValueError(REGION_RESTRICTED)
        if mode != self.mode and os.getenv('R0_REGION', '').strip():
            raise ValueError('Unset R0_REGION before switching service regions')

    def set_mode(self, mode):
        with self.lock:
            self.validate_mode(mode)
            # An explicit "set cn" upgrades a legacy preference even when the
            # account is already selected. A temporary override never persists.
            if mode == self.mode and (mode != 'cn' or os.getenv('R0_REGION', '').strip()):
                return self.mode_info()
            temp = self.settings_path.with_suffix(f'.{os.getpid()}.tmp')
            temp.write_text(json.dumps({'mode': mode}), encoding='utf-8')
            temp.replace(self.settings_path)
            if mode == self.mode:
                return self.mode_info()
            self._clear_diagnostic_queue()
            self._select_mode(mode)
            self.cli_key = ''
            self._cli_binding = None
            self._cli_grant = {}
            self._cli_until = 0.0
            self._sampled_capability = None
            return self.mode_info()

    def _account_for_read(self):
        # Do not move a file opened by a read-only SDK. The next save always
        # uses the canonical name, even after logout or token invalidation.
        if self.mode == 'cn' and not self.path.exists():
            return self.service_dir / 'cloud-account-online.json'
        return self.path

    def load(self):
        path = self._account_for_read()
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                data = {}
            if data.get('secret'):
                try:
                    data['tokens'] = json.loads(self.crypt(data['secret'], decrypt=True))
                except Exception:
                    # The stored secret was written with another key - a
                    # different user profile, another machine or a restored
                    # data directory. It cannot be read any more, so the
                    # session is dropped instead of breaking every request.
                    data.pop('secret', None)
                    data['tokens'] = {}
                    data['needs_device_registration'] = True
            return data
        binding = self.service_dir / 'cli-owner.json'
        if binding.is_file():
            owner = json.loads(binding.read_text(encoding='utf8'))
            if self._same_service(owner['mode']):
                return {'installation_id': owner['installation_id']}
        return {'installation_id': str(uuid.uuid4())}

    def save(self, data):
        disk = {k: v for k, v in data.items() if k not in ('tokens', 'secret')}
        if data.get('tokens'):
            disk['secret'] = self.crypt(json.dumps(data['tokens']))
        self.service_dir.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(disk), encoding='utf-8')
        temp.replace(self.path)

    def public_plans(self):
        with self.lock:
            path = 'public/global-passes' if self.mode == 'global' else 'public/plans'
            return self.http(path)

    def http(self, path, body=None, token=None, user_agent=None):
        with self.lock:
            return self._http(path, body, token, user_agent)

    def _http(self, path, body=None, token=None, user_agent=None):
        with self.lock:
            origin, mode = self.origin, self.mode
            router = self._cn_transport if cn_transport.uses_china_transport(path) else None
            if router:
                origin = router.select()
        try:
            return self._send(origin, mode, path, body, token, user_agent)
        except CloudUnreachable as exc:
            if not router or exc.no_failover:
                raise
            alternate = router.failover()
            # A login, token exchange, reservation or other write might have
            # already committed. Only repeat queries known to be safe.
            if path not in cn_transport.READ_ONLY:
                raise
            return self._send(alternate, mode, path, body, token, user_agent)

    def _send(self, origin, mode, path, body, token, user_agent):
        headers = {'Content-Type': 'application/json', 'X-R0-Client': 'desktop'}
        headers['User-Agent'] = (user_agent or 'R0Browser-Manager/1')[:1000]
        if token:
            headers['Authorization'] = 'Bearer ' + token
        req = request.Request(
            origin + '/api/v1/' + path,
            headers=headers,
            data=None if body is None else json.dumps(body).encode(),
        )
        started = time.monotonic()
        phase = 'request'
        status = None
        outcome = 'response_error'
        network_failure = None
        try:
            timeout = 5 if mode == 'cn' and path in cn_transport.READ_ONLY else 10
            with open_request(req, timeout=timeout) as res:
                status = getattr(res, 'status', None)
                phase = 'response_body'
                value = json.load(res)
                outcome = 'success'
                return value
        except error.HTTPError as exc:
            status = exc.code
            phase = 'response_headers'
            outcome = 'http_error'
            try:
                message = json.load(exc).get('error', '云端请求失败')
            except Exception:
                message = '云端请求失败'
            # An HTTP timeout is not an entitlement denial.
            unavailable = exc.code >= 500 or exc.code == 408
            failure = CloudUnreachable(message) if unavailable else ValueError(message)
            failure.status = exc.code
            failure.no_failover = bool(exc.headers and exc.headers.get('Retry-After'))
            raise failure from None
        except (error.URLError, TimeoutError, OSError, HTTPException) as exc:
            network_failure = exc
            reason = exc.reason if isinstance(exc, error.URLError) else exc
            if isinstance(reason, ssl.SSLCertVerificationError):
                message = {
                    9: '云端连接的证书尚未生效，请核对电脑日期和时间。',
                    10: '云端连接的证书已过期，请核对电脑日期和时间。',
                }.get(getattr(reason, 'verify_code', None), '云端连接的证书校验失败。')
                failure = CloudUnreachable(message)
                failure.no_failover = True
                raise failure from None
            raise CloudUnreachable('无法连接云端服务，请检查网络后重试') from None
        except (UnicodeError, json.JSONDecodeError):
            outcome = 'invalid_json'
            raise
        finally:
            self.auth_network_log.record(
                path, origin, mode, req.get_method(), started, phase,
                status if type(status) is int else None, outcome, network_failure,
            )

    def cli_matches_local_owner(self):
        # Only used for stopping local workers after the plan expires or the service goes offline.
        path = self.service_dir / 'cli-owner.json'
        if not path.is_file() or not self.cli_key:
            return False
        owner = json.loads(path.read_text('utf8'))
        data = self.load()
        return (
            self._same_service(owner.get('mode'))
            and owner.get('key_digest') == key_digest(self.cli_key)
            and (not data.get('tokens') or data.get('user_id') == owner.get('user_id'))
        )

    def cli_authorize(self, *, inspect=False, has_profiles=False):
        """Only the installation and its owner persist. Never persist a key or CLI token."""
        with self.lock:
            if not self.cli_key:
                raise ValueError('AUTH_REQUIRED')
            current = (self.mode, key_digest(self.cli_key))
            if not inspect and self._cli_binding == current and time.monotonic() < self._cli_until:
                return self._cli_grant
            self.service_dir.mkdir(parents=True, exist_ok=True)
            with ProcessFileLock(self.service_dir / 'cli-owner.lock', timeout=15):
                owner_path = self.service_dir / 'cli-owner.json'
                owner = json.loads(owner_path.read_text('utf8')) if owner_path.exists() else {}
                if owner and not self._same_service(owner['mode']):
                    raise ValueError('ACCOUNT_MISMATCH')
                data = self.load()
                expected = owner.get('user_id')
                if data.get('tokens'):
                    signed = data.get('user_id')
                    if not signed:
                        # Older installations only saved tokens. Never refresh/replace them here.
                        signed = self.http('me', None, data['tokens']['access_token'])['id']
                    if expected and signed != expected:
                        raise ValueError('ACCOUNT_MISMATCH')
                    expected = signed
                if not expected and (has_profiles or data.get('needs_device_registration')):
                    raise ValueError('OWNER_CONFIRMATION_REQUIRED')
                installation = owner.get('installation_id') or data['installation_id']
                body = {
                    'api_key': self.cli_key, 'expected_user': expected,
                    'installation_id': installation, 'platform': KERNEL_PLATFORM_ID,
                    'name': platform.node()[:100] or DEVICE_NAME,
                }
                result = self.http('auth/cli/key-status' if inspect else 'auth/cli/key-exchange', body)
                if inspect:
                    return result
                if owner and (
                    owner['workspace_id'] != result['workspace_id']
                    or owner['user_id'] != result['user_id']
                ):
                    raise ValueError('ACCOUNT_MISMATCH')
                if owner.get('mode') != self.mode or owner.get('key_digest') != key_digest(self.cli_key):
                    binding = {'mode': self.mode, 'user_id': result['user_id'],
                               'key_digest': key_digest(self.cli_key),
                               'installation_id': installation, 'workspace_id': result['workspace_id']}
                    tmp = owner_path.with_suffix('.tmp')
                    tmp.write_text(json.dumps(binding), encoding='utf8')
                    tmp.replace(owner_path)
                self._cli_binding = current
                self._cli_grant = result
                self._cli_until = time.monotonic() + 540
                return result

    def authenticated(self, path, body=None):
        with self.lock:
            if self.cli_key:
                grant = self.cli_authorize()
                try:
                    return self.http(path, body, grant['access_token'])
                except ValueError as exc:
                    if getattr(exc, 'status', None) in (401, 403):
                        self._cli_until = 0
                    raise
            data = self.load()
            tokens = data.get('tokens')
            if not tokens:
                raise ValueError('请先在“云端账号”页登录')
            try:
                return self.http(path, body, tokens['access_token'])
            except ValueError as exc:
                if getattr(exc, 'status', None) != 401:
                    raise
            try:
                data['tokens'] = self.http(
                    'auth/refresh', {'refresh_token': tokens['refresh_token']}
                )
            except ValueError as exc:
                if getattr(exc, 'status', None) == 401:
                    data.pop('tokens', None)
                    self.save(data)
                    self._clear_diagnostic_queue()
                raise
            self.save(data)
            return self.http(path, body, data['tokens']['access_token'])

    def diagnostic_automatic(self, body):
        self.ensure_device()
        return self.authenticated('client/diagnostics/automatic', body)

    def analytics(self, event_type, client_version, properties=None, asset_id=None):
        """Send a bounded, non-sensitive product event.

        Analytics is deliberately best-effort. Callers run it in a daemon
        thread so a slow or unavailable service never delays the manager.
        """
        with self.lock:
            data = self.load()
            if not self._account_for_read().exists() and not self.cli_key:
                self.save(data)
            first_start = event_type == 'MANAGER_START' and not data.get(
                'analytics_first_start_at'
            )
            body = {
                'event_id': str(uuid.uuid4()),
                'event_type': 'MANAGER_FIRST_START' if first_start else str(event_type),
                'installation_id': data['installation_id'],
                'client_version': str(client_version)[:40],
                'platform': platform.system().lower()[:80] or 'unknown',
                'architecture': platform.machine().lower()[:40] or 'unknown',
                'properties': dict(properties or {}),
                'occurred_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
            }
            if asset_id:
                body['asset_id'] = str(asset_id)
            token = None if self.cli_key else (data.get('tokens') or {}).get('access_token')
            try:
                result = self.http('public/analytics/client-events', body, token)
            except ValueError as exc:
                if token and getattr(exc, 'status', None) == 401:
                    result = self.http('public/analytics/client-events', body)
                else:
                    raise
            if first_start:
                data['analytics_first_start_at'] = body['occurred_at']
                self.save(data)
            return result

    def diagnostic_prepare(self, body):
        self.ensure_device()
        return self.authenticated('client/diagnostics/uploads', body)

    def diagnostic_complete(self, body):
        return self.authenticated('client/diagnostics/uploads/complete', body)

    def register(self, body, user_agent=None):
        return self.http(
            'auth/register',
            {
                'email': body.get('email', ''),
                'password': body.get('password', ''),
                'name': body.get('name', ''),
                'code': body.get('code', ''),
            },
            user_agent=user_agent,
        )

    def register_code(self, body):
        return self.http('auth/register-code', {'email': body.get('email', '')})

    def recovery_code(self, body):
        return self.http('auth/recovery-code', {'email': body.get('email', '')})

    def recovery_reset(self, body):
        return self.http(
            'auth/recovery-reset', {key: body.get(key, '') for key in ('email', 'code', 'password')}
        )

    def login(self, body):
        return self._sign_in(
            'auth/login', {'email': body.get('email', ''), 'password': body.get('password', '')}
        )

    def login_cli_code(self, code):
        """Redeem a one-use website approval through normal device registration."""
        return self._sign_in('auth/cli/exchange', {'code': code})

    def _sign_in(self, endpoint, payload):
        with self.lock:
            self._clear_diagnostic_queue()
            data = self.load()
            # Persist installation identity even when registration is rejected by the quota.
            self.save(data)
            tokens = self.http(endpoint, payload)
            try:
                account = self.http('me', None, tokens['access_token'])
                if account.get('id'):
                    data['user_id'] = account['id']
                if not account['entitlement']['active']:
                    data['tokens'] = tokens
                    data['needs_device_registration'] = True
                    self.save(data)
                    return self.info()
                device = self.http(
                    'client/register',
                    {
                        'installation_id': data['installation_id'],
                        'name': platform.node()[:100] or DEVICE_NAME,
                        'platform': KERNEL_PLATFORM_ID,
                    },
                    tokens['access_token'],
                )
            except Exception:
                try:
                    self.http(
                        'auth/logout',
                        {'refresh_token': tokens['refresh_token']},
                        tokens['access_token'],
                    )
                except Exception:
                    pass
                raise
            data['needs_device_registration'] = False
            data['tokens'] = device
            self.save(data)
            return self.info()

    def logout(self):
        with self.lock:
            data = self.load()
            tokens = data.get('tokens')
            if tokens:
                self.http(
                    'auth/logout',
                    {'refresh_token': tokens['refresh_token']},
                    tokens['access_token'],
                )
            data.pop('tokens', None)
            self.save(data)
            self._clear_diagnostic_queue()
            return {'ok': True}

    def info(self):
        with self.lock:
            if self.cli_key:
                grant = self.cli_authorize()
                entitlement = self.authenticated('me/entitlement')
                return {'signed_in': True, 'required': True, 'auth_source': 'api_key',
                        'user': {'id': grant['user_id'], 'entitlement': entitlement},
                        **self.mode_info()}
            signed_in = bool(self.load().get('tokens'))
            result = {'signed_in': signed_in, 'required': self.required, **self.mode_info()}
            if signed_in:
                try:
                    result['user'] = self.authenticated('me')
                except ValueError as exc:
                    result['error'] = str(exc)
                    result['signed_in'] = bool(self.load().get('tokens'))
            return result

    def ensure_device(self):
        with self.lock:
            if self.cli_key:
                self.cli_authorize()
                return
            data = self.load()
            if data.get('needs_device_registration'):
                device = self.authenticated(
                    'client/register',
                    {
                        'installation_id': data['installation_id'],
                        'name': platform.node()[:100] or DEVICE_NAME,
                        'platform': KERNEL_PLATFORM_ID,
                    },
                )
                data = self.load()
                data['tokens'] = device
                data['needs_device_registration'] = False
                self.save(data)

    def entitlement_identity(self):
        """A stable, non-secret identity of the entitlement holder.

        The API key is used when one is known, so the cache entry belongs to
        that key. Only the digest of the identity is ever written, never the
        key itself.
        """
        key = str(os.environ.get('R0_API_KEY') or '').strip()
        if key:
            return 'api-key:' + key_digest(key)
        with self.lock:
            data = self.load()
            if not self._account_for_read().exists():
                # An account that was never saved gets a new installation id
                # from every load, which would make the cache entry unreachable.
                # The identity is persisted once, the way analytics does it.
                self.save(data)
            return 'installation:' + key_digest(str(data.get('installation_id') or ''))

    def check_launch(self):
        if self.cli_key:
            result = self.authenticated('client/launch-check', {})
            entitlement = result.get('entitlement') or {}
            # Older APIs report live leases for trials only via me/entitlement.
            # Profile count is independent. The kernel still owns admission.
            if entitlement.get('registration_trial') and 'active_connections' not in entitlement:
                try:
                    entitlement = self.authenticated(SEAT_SOURCE)
                except CloudUnreachable:
                    # The mandatory launch check already succeeded. A missing
                    # snapshot cannot establish that the account is full.
                    return result
            seats = normalize_seats(entitlement)
            active, limit = seats['active_connections'], seats['limit']
            if active is not None and limit is not None and 0 < limit <= active:
                raise ValueError('CONNECTION_LIMIT_REACHED')
            return result
        if not self.required:
            return None
        cache = EntitlementCache(self.service_dir)
        identity = self.entitlement_identity()
        try:
            self.ensure_device()
            result = self.authenticated('client/launch-check', {})
        except CloudUnreachable as exc:
            return self._launch_from_cache(cache, identity, exc)
        except ValueError as exc:
            # A refusal is authoritative. It replaces any older allow in the
            # cache, and it is never usable while the service is unreachable.
            cache.record_denial(identity, str(exc), getattr(exc, 'status', None))
            exc.code = describe_denial(exc)[0]
            raise
        entitlement = result.get('entitlement') if isinstance(result, dict) else None
        cache.record_allow(identity, entitlement)
        return result

    def _launch_from_cache(self, cache, identity, failure):
        """Decide a launch the service could not answer for."""
        decision = cache.evaluate(identity)
        entry = decision['entry'] or {}
        if decision['state'] == 'denied':
            # A cached denial stays a denial, whatever its age.
            code, message = describe_denial(
                {'reason': entry.get('reason', ''), 'status': entry.get('status')}
            )
            raise self._launch_failure(code, message, status=entry.get('status'))
        if not decision['usable']:
            code = 'NO_CACHE' if decision['state'] == 'missing' else 'CACHE_EXPIRED'
            raise self._launch_failure(code, describe_denial({'code': code})[1])
        return {
            'allowed': True,
            'cached': True,
            'stale': decision['stale'],
            'age_seconds': decision['age_seconds'],
            'entitlement': entry.get('entitlement') or {},
            'unreachable_reason': str(failure),
        }

    @staticmethod
    def _launch_failure(code, message, *, status=None):
        failure = ValueError(message)
        failure.code = code
        failure.cached = True
        if status is not None:
            failure.status = status
        return failure

    def seats(self):
        """Report the seats in use against the cap. It never raises."""
        if not self.required:
            report = normalize_seats(None)
            report['code'] = 'CLOUD_NOT_REQUIRED'
            report['error'] = describe_denial({'code': 'CLOUD_NOT_REQUIRED'})[1]
            return report
        try:
            payload = self.authenticated('me/entitlement')
        except ValueError as exc:
            report = normalize_seats(None)
            report['code'], report['error'] = describe_denial(exc)
            return report
        return normalize_seats(payload)

    def default_key_info(self):
        # Keep account credentials out of generic state, diagnostics and MCP config.
        with self.lock:
            user = self.authenticated('me')
            key = self.authenticated('me/api-keys/default').get('item')
            fields = ('id', 'key_prefix', 'key_last4', 'can_reveal', 'expires_at', 'status')
            return {
                'user_id': user['id'],
                'entitlement': user['entitlement'],
                'item': {field: key.get(field) for field in fields} if key else None,
            }

    def reveal_account_key(self, key_id):
        if not isinstance(key_id, str) or not key_id:
            raise ValueError('请先刷新 API Key')
        with self.lock:
            current = self.authenticated('me/api-keys/default').get('item')
            if not current or current.get('id') != key_id or not current.get('can_reveal'):
                raise ValueError('API Key 已更新或无法查看，请刷新后重试')
            result = self.authenticated('me/api-keys/default/reveal', {})
            if result.get('id') != key_id or not result.get('api_key'):
                raise ValueError('API Key 已更新，请刷新后重试')
            return {'id': key_id, 'api_key': result['api_key']}

    def browser_api_key(self):
        if self.cli_key:
            return self.cli_key
        if not self.required:
            raise ValueError('离线开发模式启动浏览器需设置 R0_API_KEY')
        self.ensure_device()
        result = self.authenticated('me/api-keys/default/reveal', {})
        value = str(result.get('api_key', '')).strip() if isinstance(result, dict) else ''
        if not value:
            raise ValueError('当前账号没有可用的默认 API Key')
        return value

    def instance(self, profile, action):
        if self.required:
            self.ensure_device()
            return self.authenticated(
                'client/instances', {'profile_id': str(uuid.UUID(profile)), 'action': action}
            )
        return {'ok': True}

    def profile_reserve(self, profile, config, kernel_version):
        mode = str(config.get('fingerprint_generation_mode') or '').strip()
        mode = mode or FINGERPRINT_GENERATION_STABLE
        if mode not in FINGERPRINT_GENERATION_MODES:
            raise ValueError('无效的指纹生成方式')
        if not self.required:
            fixture = os.environ.get('R0_FINGERPRINT_TEST_FIXTURE', '')
            if not fixture:
                raise ValueError('离线开发模式新建环境需配置 R0_FINGERPRINT_TEST_FIXTURE')
            try:
                fingerprint = json.loads(Path(fixture).read_text(encoding='utf-8'))
            except (OSError, ValueError):
                raise ValueError('无法读取离线测试指纹配置') from None
            return {
                'config_schema': 2,
                'fingerprint_generator_version': 'offline-test-fixture',
                'fingerprint_master_seed': config.get('fingerprint', ''),
                'fingerprint_template_id': config.get('fingerprint_template_id') or None,
                'fingerprint_config': fingerprint,
            }
        self.ensure_device()
        proxy = parse.urlparse(config.get('proxy_server', ''))
        tags = [
            value.strip()
            for value in str(config.get('tags', '')).replace('，', ',').split(',')
            if value.strip()
        ]
        languages = [
            value.strip() for value in str(config.get('language', '')).split(',') if value.strip()
        ]
        platform = str(config.get('platform', 'windows')).strip() or 'windows'
        seed = str(config.get('fingerprint', '')).strip()
        body = {
            'profile_id': str(uuid.UUID(profile)),
            'request_id': str(uuid.UUID(profile)),
            'name': config.get('name', ''),
            'group_name': config.get('group', '未分组'),
            'tags': tags[:20],
            'remark': config.get('note', ''),
            'fingerprint_template_id': config.get('fingerprint_template_id') or None,
            'network_config': {
                'mode': 'custom' if config.get('proxy_server') else 'local',
                'protocol': proxy.scheme if proxy.scheme else '',
                'host': proxy.hostname if proxy.hostname else '',
                'port': proxy.port if proxy.port else None,
                'username': config.get('proxy_username', ''),
                'has_password': bool(config.get('proxy_secret')),
            },
            'startup_config': {'urls': [config.get('url', 'https://www.browserscan.net/')]},
        }
        if mode == FINGERPRINT_GENERATION_SAMPLED:
            # The sampled generator has its own transactional entry. It
            # refuses a non-empty fingerprint_config, so the request only
            # carries the generation request and the template that decides
            # the exact platform. A template that was not chosen is resolved
            # by the service, which knows the template of every platform.
            if platform in SAMPLED_PLATFORMS:
                if not self.sampled_capable():
                    raise ValueError('服务端未开放真实样本版指纹生成器')
                body['fingerprint_generation'] = {
                    'platform': platform,
                    'kernel_version': kernel_version,
                    'master_seed': seed or None,
                    'timezone': config.get('timezone', 'Asia/Shanghai'),
                    'languages': languages,
                }
                # A failed sampled reservation is reported as it is. Falling
                # back to the stable generator would hand the user another
                # identity than the one they asked for.
                return self.authenticated('client/profiles/reserve-sampled', body)
            # The sampled generator builds desktop fingerprints only, and it
            # refuses the other platforms. Linux and Android keep the
            # snapshot of their own template, and the kernel derives the
            # fingerprint from that snapshot and the seed itself. This is the
            # way these platforms have always worked, so it is not a
            # downgrade of a failed sampled call.
            body['fingerprint_config'] = self._template_policy(
                config, platform, languages, seed
            )
            return self.authenticated('client/profiles/reserve', body)
        if platform == 'windows':
            # The server generates the complete Chromium fingerprint for
            # Windows, and the kernel reads it as a set of modules.
            body['fingerprint_generation'] = {
                'platform': 'windows',
                'kernel_version': kernel_version,
                'master_seed': seed or None,
                'timezone': config.get('timezone', 'Asia/Shanghai'),
                'languages': languages,
            }
        else:
            # The generator only knows Windows. Every other platform takes the
            # snapshot of its own template, and the kernel derives the
            # fingerprint from the seed itself.
            body['fingerprint_config'] = self._template_policy(
                config, platform, languages, seed
            )
        return self.authenticated('client/profiles/reserve', body)

    @staticmethod
    def _template_policy(config, platform, languages, seed):
        """Build the snapshot of a template for a platform without a generator.

        The client may override the seed, the time zone and the languages of
        the template, every other field of the template is the one of the
        service.
        """
        policy = {
            'platform': platform,
            'timezone': {'mode': 'manual', 'value': config.get('timezone', 'Asia/Shanghai')},
            'languages': {'mode': 'manual', 'value': languages},
        }
        if seed:
            policy['seed'] = seed
        return policy

    def fingerprint_generate(self, config):
        """Build a fingerprint for the settings of an environment.

        The service builds the same fingerprint that the creation builds, so
        the same seed with the same settings gives the same fingerprint. The
        request carries no profile, so nothing is reserved and no room of the
        account is used.
        """
        if not self.required:
            fixture = os.environ.get('R0_FINGERPRINT_TEST_FIXTURE', '')
            if not fixture:
                raise ValueError('离线开发模式修改指纹需配置 R0_FINGERPRINT_TEST_FIXTURE')
            try:
                fingerprint = json.loads(Path(fixture).read_text(encoding='utf-8'))
            except (OSError, ValueError):
                raise ValueError('无法读取离线测试指纹配置') from None
            return {
                'config_schema': 2,
                'fingerprint_generator_version': 'offline-test-fixture',
                'fingerprint_master_seed': config.get('fingerprint', ''),
                'fingerprint_template_id': config.get('fingerprint_template_id') or None,
                'fingerprint_config': fingerprint,
            }
        self.ensure_device()
        languages = [
            value.strip() for value in str(config.get('language') or '').split(',') if value.strip()
        ]
        body = {
            'platform': str(config.get('platform') or 'windows').strip() or 'windows',
            'kernel_version': str(config.get('kernel_version') or '').strip(),
            'master_seed': str(config.get('fingerprint') or '').strip() or None,
            'timezone': str(config.get('timezone') or '').strip() or None,
            'languages': languages or None,
        }
        template = str(config.get('fingerprint_template_id') or '').strip()
        if template:
            body['fingerprint_template_id'] = template
        result = self.authenticated('client/fingerprints/generate', body)
        if not isinstance(result, dict):
            raise ValueError('服务端未返回有效的浏览器指纹配置')
        # The answer of the generation entry names the generator differently
        # from the answer of the reservation, so the shape is the same here.
        return {
            'config_schema': result.get('config_schema') or 2,
            'fingerprint_generator_version': result.get('generator_version') or '',
            'fingerprint_master_seed': result.get('master_seed') or config.get('fingerprint', ''),
            'fingerprint_template_id': result.get('fingerprint_template_id')
            or config.get('fingerprint_template_id')
            or '',
            'fingerprint_config': result.get('fingerprint_config'),
        }

    def _sdk_access_token(self, api_key):
        """Exchange a key for one SDK launch, without touching Manager/CLI sessions."""
        # All SDKs publish the same UUID atomically, even on concurrent first runs.
        self.service_dir.mkdir(parents=True, exist_ok=True)
        identity = self.service_dir / 'sdk-installation.id'
        if not identity.exists():
            installation = str(uuid.uuid4())
            tmp = identity.with_suffix('.' + installation + '.tmp')
            try:
                tmp.write_text(installation, encoding='ascii')
                os.link(tmp, identity)
            except FileExistsError:
                pass
            finally:
                tmp.unlink(missing_ok=True)
        body = {
            'api_key': api_key,
            'installation_id': str(uuid.UUID(identity.read_text(encoding='ascii').strip())),
            'name': platform.node()[:100] or DEVICE_NAME,
            'platform': KERNEL_PLATFORM_ID,
        }
        grant = self.http('auth/cli/key-exchange', body)
        token = grant.get('access_token') if isinstance(grant, dict) else None
        if not token or grant.get('scope') != 'browser':
            raise ValueError('云端未返回有效的浏览器授权')
        # Lease admission stays with the kernel. Catch a full workspace early.
        seats = normalize_seats(self.http(SEAT_SOURCE, token=token))
        active, limit = seats['active_connections'], seats['limit']
        if active is not None and limit is not None and 0 < limit <= active:
            raise ValueError('CONNECTION_LIMIT_REACHED')
        return token

    def fingerprint_preview(self, config, *, api_key=None):
        """Build a sampled fingerprint for an environment that is already there.

        The sampled generator has no second reservation, because a reservation
        belongs to a profile and a profile is reserved once. It has a read-only
        preview instead: the request of the generation entry without a profile.
        Nothing is reserved, no room of the account is used, and the answer is
        the fingerprint that the reservation would have given for the same
        seed.
        """
        if not self.required:
            return self.fingerprint_generate(config)
        if not api_key:
            self.ensure_device()
        languages = [
            value.strip()
            for value in str(config.get('language') or '').split(',')
            if value.strip()
        ]
        body = {
            'platform': str(config.get('platform') or 'windows').strip() or 'windows',
            'kernel_version': str(config.get('kernel_version') or '').strip(),
            'master_seed': str(config.get('fingerprint') or '').strip() or None,
            'timezone': str(config.get('timezone') or '').strip() or None,
            'languages': languages or None,
        }
        template = str(config.get('fingerprint_template_id') or '').strip()
        if template:
            body['fingerprint_template_id'] = template
        endpoint = 'client/fingerprints/generate-v3'
        if api_key:
            result = self.http(endpoint, body, self._sdk_access_token(api_key))
        else:
            result = self.authenticated(endpoint, body)
        if not isinstance(result, dict):
            raise ValueError('服务端未返回有效的浏览器指纹配置')
        # The answer of the preview names the generator differently from the
        # answer of the reservation, so the shape is the same here.
        return {
            'config_schema': result.get('config_schema') or 2,
            'fingerprint_generator_version': result.get('generator_version') or '',
            'fingerprint_catalog_version': result.get('catalog_version') or '',
            'fingerprint_master_seed': result.get('master_seed')
            or config.get('fingerprint', ''),
            'fingerprint_template_id': result.get('fingerprint_template_id')
            or config.get('fingerprint_template_id')
            or '',
            'fingerprint_config': result.get('fingerprint_config'),
        }

    def sampled_capable(self):
        """Whether the service announces the v3 sampled generator.

        The manager must not assume that the service knows the sampled
        generator, so the capability block of the template list decides it.
        The answer is kept for a while, because the template list is asked for
        every time an environment is created.
        """
        if (
            self._sampled_capability is not None
            and time.time() - self._sampled_capability_at < SAMPLED_CAPABILITY_TTL
        ):
            return self._sampled_capability
        payload = self.fingerprint_templates()
        capabilities = payload.get('capabilities') if isinstance(payload, dict) else None
        capable = bool(
            isinstance(capabilities, dict)
            and capabilities.get('sampled_fingerprint_generation_v3')
        )
        self._sampled_capability = capable
        self._sampled_capability_at = time.time()
        return capable

    def fingerprint_templates(self):
        self.ensure_device()
        return self.authenticated('client/fingerprint-templates')

    def profile_confirm(self, profile):
        if self.required:
            return self.authenticated(f'client/profiles/{uuid.UUID(profile)}/confirm', {})
        return {'ok': True}

    def profile_cancel(self, profile):
        if self.required:
            return self.authenticated(f'client/profiles/{uuid.UUID(profile)}/cancel', {})
        return {'ok': True}

    def expansions(self, action=None, body=None):
        if self.mode == 'global':
            raise ValueError('Billing is unavailable on the international site')
        path = 'me/expansions' + ('/' + action if action else '')
        return self.authenticated(path, body)

    def releases(self):
        # This public lookup does not mutate account state or need to serialize with login.
        return self._http('public/releases')

    def payments(self, action='', body=None):
        if self.mode == 'global':
            raise ValueError('Billing is unavailable on the international site')
        if action in ('options', 'orders'):
            if action == 'options' and body is not None:
                raise ValueError('无效操作')
            return self.authenticated('me/payments/' + action, body)
        parts = action.split('/')
        if (
            len(parts) != 3
            or parts[0] != 'orders'
            or parts[2] not in ('check', 'open', 'checkout', 'account')
            or body is None
        ):
            raise ValueError('无效支付操作')
        order_id = str(uuid.UUID(parts[1]))
        if parts[2] == 'account':
            import webbrowser

            order = self.authenticated('me/payments/orders/' + order_id + '/check', {})
            if not (
                order.get('kind') == 'PLAN' and order.get('status') == 'PAID'
                and order.get('environment') == 'PRODUCTION' and order.get('fulfilled_at')
            ):
                raise ValueError('套餐尚未开通')
            site = 'http://localhost:3000' if self.mode == 'local' else 'https://www.r0browser.com'
            if not webbrowser.open(site + '/account#plan-order=' + order_id):
                raise ValueError('无法打开个人中心，请在官网查看。')
            return {'opened': True}
        action = 'check' if parts[2] == 'check' else 'checkout'
        order = self.authenticated('me/payments/orders/' + order_id + '/' + action, {})
        if parts[2] == 'open':
            import webbrowser

            url = order.get('payment_url', '')
            parsed = parse.urlparse(url)
            if (
                parsed.scheme != 'https'
                or parsed.hostname not in ('openapi.alipay.com', 'openapi-sandbox.dl.alipaydev.com')
                or parsed.path != '/gateway.do'
                or parsed.username
                or parsed.password
            ):
                raise ValueError('订单不可支付，请刷新状态或重新下单')
            try:
                if not webbrowser.open(url):
                    raise ValueError('无法打开支付宝收银台，请检查默认浏览器')
            except OSError:
                raise ValueError('无法打开支付宝收银台，请检查默认浏览器') from None
        return order
