"""Bounded, redacted diagnostic reporting for the desktop manager."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import threading
import time
import traceback
from urllib import request
import uuid
import zipfile

from platform_compat import KERNEL_PLATFORM_ID
from secure_tls import open_request
from denial import describe as describe_denial
from entitlement_cache import EntitlementCache, key_digest


AUTOMATIC_TAIL_BYTES = 12 * 1024
AUTOMATIC_SUMMARY_BYTES = 48 * 1024
FULL_BUNDLE_BYTES = 8 * 1024 * 1024
FULL_UNCOMPRESSED_BYTES = 6 * 1024 * 1024
FULL_FILE_BYTES = 2 * 1024 * 1024
FULL_MAX_FILES = 16
RECENT_SECONDS = 30 * 60
_RECENT = {}
_RECENT_LOCK = threading.Lock()
_QUEUE_LOCK = threading.Lock()
_UPLOADER_LOCK = threading.Lock()
_UPLOADER_STARTED = False
_TOKEN_RE = re.compile(r'(?i)(bearer\s+|(?:api[_ -]?key|authorization)\s*[:=]\s*)\S+')
_URL_AUTH_RE = re.compile(r'(?i)((?:https?|socks5)://)[^/@\s:]+:[^/@\s]+@')
_SIGNED_QUERY_RE = re.compile(r'(?i)([?&](?:token|e|signature|authorization)=)[^&\s]+')
_USER_PATH_RE = re.compile(r'(?i)(?:[A-Z]:\\Users\\|/Users/|/home/)[^\\/\s]+')


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def redact(value):
    text = str(value or '')
    text = _TOKEN_RE.sub(lambda match: match.group(1) + '<redacted>', text)
    text = _URL_AUTH_RE.sub(lambda match: match.group(1) + '<redacted>@', text)
    text = _SIGNED_QUERY_RE.sub(lambda match: match.group(1) + '<redacted>', text)
    return _USER_PATH_RE.sub('<user-home>', text)


def sanitize(value):
    if isinstance(value, dict):
        return {str(key): sanitize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [sanitize(item) for item in value]
    if isinstance(value, Path):
        return redact(value)
    if isinstance(value, str):
        return redact(value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return redact(value)


def _tail(path, limit=AUTOMATIC_TAIL_BYTES):
    path = Path(path)
    try:
        with path.open('rb') as source:
            source.seek(0, os.SEEK_END)
            source.seek(max(0, source.tell() - limit))
            return redact(source.read().decode('utf-8', errors='replace'))
    except OSError:
        return ''


def error_fingerprint(source, stage, error_type, error):
    first_line = redact(error).splitlines()[0][:500] if str(error or '') else ''
    canonical = '\n'.join((str(source), str(stage), str(error_type), first_line)).lower()
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def _compact_summary(summary):
    encoded = json.dumps(summary, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(encoded) <= AUTOMATIC_SUMMARY_BYTES:
        return summary
    logs = summary.get('logs', {})
    for name in list(logs):
        logs[name] = logs[name][-2048:]
    summary['traceback'] = str(summary.get('traceback', ''))[-4096:]
    encoded = json.dumps(summary, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(encoded) <= AUTOMATIC_SUMMARY_BYTES:
        return summary
    summary['logs'] = {}
    summary['context'] = {'truncated': True}
    return summary


def automatic_payload(
    data_dir,
    client_version,
    source,
    stage,
    error,
    *,
    kernel_version='',
    context=None,
    log_paths=(),
):
    error_type = type(error).__name__ if isinstance(error, BaseException) else 'Error'
    message = redact(error)
    fingerprint = error_fingerprint(source, stage, error_type, message)
    logs = {}
    for path in log_paths:
        path = Path(path)
        tail = _tail(path)
        if tail:
            try:
                name = str(path.resolve().relative_to(Path(data_dir).resolve())).replace('\\', '/')
            except ValueError:
                name = path.name
            logs[name] = tail
    summary = _compact_summary(
        {
            'time': _now(),
            'error': message[:4000],
            'traceback': redact(traceback.format_exc())[-12000:]
            if isinstance(error, BaseException)
            else '',
            'context': sanitize(context or {}),
            'logs': logs,
        }
    )
    return {
        'source': source,
        'stage': str(stage or '')[:80],
        'error_type': error_type[:160],
        'error_fingerprint': fingerprint,
        'client_version': str(client_version or '')[:40],
        'kernel_version': str(kernel_version or '')[:80],
        'platform': KERNEL_PLATFORM_ID[:80],
        'architecture': platform.machine()[:40],
        'summary': summary,
    }


def _queue_path(data_dir):
    return Path(data_dir) / 'logs' / 'diagnostic-upload-queue.jsonl'


def _enqueue(data_dir, payload):
    path = _queue_path(data_dir)
    encoded = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8') + b'\n'
    if len(encoded) > 64 * 1024:
        return False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size >= 2 * 1024 * 1024:
            return False
        # One append write keeps records intact when a browser worker and the manager fail together.
        descriptor = os.open(path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
        try:
            os.write(descriptor, encoded)
        finally:
            os.close(descriptor)
        return True
    except OSError:
        return False


def _restore_queue(path, lines):
    if not lines:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('ab') as target:
            for line in lines[-20:]:
                target.write(line.rstrip(b'\r\n') + b'\n')
    except OSError:
        pass


def drain_queue_once(cloud, data_dir):
    """Atomically take the pending queue, preserving records written during upload."""
    try:
        if not cloud.load().get('tokens'):
            return 0
    except Exception:
        return 0
    path = _queue_path(data_dir)
    sending = path.with_name(f'{path.name}.sending-{os.getpid()}')
    with _QUEUE_LOCK:
        try:
            if not path.is_file():
                return 0
            sending.unlink(missing_ok=True)
            path.replace(sending)
            lines = sending.read_bytes().splitlines()[-20:]
        except OSError:
            return 0
    sent = 0
    for index, line in enumerate(lines):
        try:
            payload = json.loads(line)
            if not isinstance(payload, dict):
                continue
            cloud.diagnostic_automatic(payload)
            sent += 1
        except Exception as exc:
            # Invalid or forbidden payloads will never succeed after retrying.
            if getattr(exc, 'status', None) in (400, 403, 404, 413):
                continue
            _restore_queue(path, lines[index:])
            break
    sending.unlink(missing_ok=True)
    return sent


def start_uploader(cloud, data_dir):
    global _UPLOADER_STARTED
    with _UPLOADER_LOCK:
        if _UPLOADER_STARTED:
            return False
        _UPLOADER_STARTED = True

    def run():
        while True:
            drain_queue_once(cloud, data_dir)
            time.sleep(15)

    threading.Thread(target=run, name='diagnostic-queue', daemon=True).start()
    return True


def report_failure(
    cloud,
    data_dir,
    client_version,
    source,
    stage,
    error,
    *,
    kernel_version='',
    context=None,
    log_paths=(),
):
    try:
        if not cloud.load().get('tokens'):
            return False
    except Exception:
        return False
    payload = automatic_payload(
        data_dir,
        client_version,
        source,
        stage,
        error,
        kernel_version=kernel_version,
        context=context,
        log_paths=log_paths,
    )
    fingerprint = payload['error_fingerprint']
    now = time.monotonic()
    with _RECENT_LOCK:
        previous = _RECENT.get(fingerprint)
        if previous is not None and now - previous < RECENT_SECONDS:
            return False
        _RECENT[fingerprint] = now
    return _enqueue(data_dir, payload)


def _bounded_file(path, limit):
    with Path(path).open('rb') as source:
        source.seek(0, os.SEEK_END)
        size = source.tell()
        source.seek(max(0, size - limit))
        return redact(source.read().decode('utf-8', errors='replace')).encode('utf-8')


def create_full_bundle(data_dir, client_version, *, kernel_version=''):
    """Create a safe log-only ZIP. Browser data and crash dumps are never included."""
    data_dir = Path(data_dir)
    output_dir = data_dir / 'diagnostics'
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f'diagnostic-{uuid.uuid4().hex}.zip'
    manifest = {
        'created_at': _now(),
        'client_version': client_version,
        'kernel_version': kernel_version,
        'platform': KERNEL_PLATFORM_ID,
        'architecture': platform.machine(),
        'limits': {
            'bundle_bytes': FULL_BUNDLE_BYTES,
            'uncompressed_bytes': FULL_UNCOMPRESSED_BYTES,
            'files': FULL_MAX_FILES,
        },
    }
    candidates = [
        data_dir / 'workers.log',
        data_dir / 'workers.log.1',
        data_dir / 'kernel.log',
        data_dir / 'kernel.log.1',
        data_dir / 'logs' / 'kernel-install.log',
        data_dir / 'logs' / 'kernel-install.log.1',
        data_dir / 'logs' / 'client-update.log',
        data_dir / 'logs' / 'client-update.log.1',
        data_dir / 'recovery.log',
    ]
    used = 0
    included = []
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        archive.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
        for path in candidates[: FULL_MAX_FILES - 1]:
            if not path.is_file() or used >= FULL_UNCOMPRESSED_BYTES:
                continue
            allowed = min(FULL_FILE_BYTES, FULL_UNCOMPRESSED_BYTES - used)
            contents = _bounded_file(path, allowed)
            if not contents:
                continue
            name = str(path.relative_to(data_dir)).replace('\\', '/')
            archive.writestr(name, contents)
            used += len(contents)
            included.append({'name': name, 'bytes': len(contents)})
    if output.stat().st_size > FULL_BUNDLE_BYTES:
        output.unlink(missing_ok=True)
        raise ValueError('完整诊断包超过 8 MiB，请清理旧日志后重试')
    return output, included


def _sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _qiniu_upload(url, token, key, path):
    boundary = '----r0diagnostic' + uuid.uuid4().hex
    prefix = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="token"\r\n\r\n{token}\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="key"\r\n\r\n{key}\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="diagnostic.zip"\r\n'
        'Content-Type: application/zip\r\n\r\n'
    ).encode('utf-8')
    suffix = f'\r\n--{boundary}--\r\n'.encode('ascii')
    body = prefix + Path(path).read_bytes() + suffix
    req = request.Request(
        url,
        method='POST',
        data=body,
        headers={'Content-Type': f'multipart/form-data; boundary={boundary}'},
    )
    with open_request(req, timeout=120) as response:
        result = json.load(response)
    if result.get('key') != key or not result.get('hash'):
        raise ValueError('七牛返回的诊断包校验信息无效')
    return result


def upload_full_bundle(cloud, data_dir, client_version, *, kernel_version=''):
    path, included = create_full_bundle(data_dir, client_version, kernel_version=kernel_version)
    try:
        size = path.stat().st_size
        fingerprint = error_fingerprint('MANAGER', 'manual', 'ManualDiagnostic', included)
        prepared = cloud.diagnostic_prepare(
            {
                'source': 'MANAGER',
                'stage': 'manual',
                'error_type': 'ManualDiagnostic',
                'error_fingerprint': fingerprint,
                'client_version': client_version,
                'kernel_version': kernel_version,
                'platform': KERNEL_PLATFORM_ID,
                'architecture': platform.machine(),
                'size': size,
                'sha256': _sha256(path),
            }
        )
        uploaded = _qiniu_upload(prepared['upload_url'], prepared['token'], prepared['key'], path)
        completed = cloud.diagnostic_complete(
            {'upload_id': prepared['upload_id'], 'storage_hash': uploaded['hash']}
        )
        return {**completed, 'size': size, 'files': included}
    finally:
        path.unlink(missing_ok=True)


def entitlement_report(cloud, data_dir, *, identity=None, now=None, include_seats=True):
    """Read-only view of the cached entitlement and of the seats in use.

    Nothing is written and nothing raises. ``seats`` asks the service, so pass
    ``include_seats=False`` when a diagnostic bundle must stay offline.
    """
    if identity is None:
        try:
            identity = cloud.entitlement_identity()
        except Exception:
            identity = ''
    location = getattr(cloud, 'service_dir', None)
    cache = EntitlementCache(location if isinstance(location, Path) else data_dir)
    decision = cache.evaluate(identity, now=now)
    entry = decision.get('entry') or {}
    denial = {'code': '', 'message': ''}
    if decision['state'] == 'denied':
        denial['code'], denial['message'] = describe_denial(
            {'reason': entry.get('reason', ''), 'status': entry.get('status')},
            entitlement=entry.get('entitlement'),
        )
    elif decision['state'] == 'expired':
        denial['code'], denial['message'] = describe_denial({'code': 'CACHE_EXPIRED'})
    seats = None
    if include_seats and cloud is not None:
        try:
            seats = sanitize(cloud.seats())
        except Exception as exc:
            code, message = describe_denial(exc)
            seats = {'available': False, 'source': 'none', 'code': code, 'error': message}
    return {
        'cache': {
            'present': decision['state'] != 'missing',
            'state': decision['state'],
            'usable': decision['usable'],
            'allowed': decision['allowed'],
            'stale': decision['stale'],
            'age_seconds': decision['age_seconds'],
            'checked_at': entry.get('checked_at'),
            'status': entry.get('status'),
            'reason': redact(entry.get('reason', '')),
            'entitlement': sanitize(entry.get('entitlement') or {}),
            'identity_digest': key_digest(identity)[:12] if identity else '',
        },
        'denial': denial,
        'seats': seats,
    }
