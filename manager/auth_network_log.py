"""Local network diagnostics for the desktop sign-in and account forms."""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import errno
from http.client import HTTPException
import json
import random
import socket
import ssl
import threading
import time
from urllib import request
from urllib.error import HTTPError, URLError
from uuid import uuid4

from secure_tls import open_request


MAX_RECORDS = 200
BATCH_SIZE = 10
UPLOAD_INTERVAL = 15
MAX_RETRY_INTERVAL = 300
UPLOAD_PATH = '/api/v1/public/diagnostics/auth-network'
UPLOAD_FIELDS = (
    'time', 'attempt_id', 'operation', 'mode', 'method', 'path', 'phase',
    'elapsed_ms', 'http_status', 'outcome', 'errno', 'winerror', 'verify_code',
)
# Log only fixed endpoints even when a sign-in triggers follow-up requests.
AUTH_PATHS = {
    'auth/login', 'auth/register', 'auth/register-code', 'auth/recovery-code',
    'auth/recovery-reset', 'auth/logout', 'auth/refresh', 'me', 'client/register',
}


def _network_failure(exc):
    reason = exc.reason if isinstance(exc, URLError) else exc
    if isinstance(reason, ssl.SSLCertVerificationError):
        kind = 'tls_certificate'
    elif isinstance(reason, ssl.SSLError):
        kind = 'tls_handshake'
    elif isinstance(reason, socket.gaierror):
        kind = 'dns'
    elif isinstance(reason, TimeoutError) or getattr(reason, 'errno', None) == errno.ETIMEDOUT:
        kind = 'timeout'
    elif isinstance(reason, ConnectionRefusedError):
        kind = 'connection_refused'
    elif isinstance(reason, (ConnectionResetError, ConnectionAbortedError)):
        kind = 'connection_closed'
    elif (
        isinstance(reason, OSError)
        and reason.args
        and isinstance(reason.args[0], str)
        and reason.args[0].startswith('Tunnel connection failed:')
    ):
        kind = 'proxy_tunnel'
    else:
        kind = 'network_error'
    # Exception messages may contain usernames, URLs or other request data.
    details = {}
    if isinstance(reason, OSError):
        for name in ('errno', 'winerror', 'verify_code'):
            value = getattr(reason, name, None)
            if type(value) is int:
                details[name] = value
    return kind, details


class AuthNetworkLog:
    def __init__(self, data_dir):
        self.path = data_dir / 'logs' / 'auth-network.json'
        self.lock = threading.Lock()
        self.attempt = ContextVar('auth_network_attempt', default=None)
        self.uploader_started = False

    @contextmanager
    def capture(self, operation):
        token = self.attempt.set((operation, uuid4().hex))
        try:
            yield
        finally:
            self.attempt.reset(token)

    def record(self, path, origin, mode, method, started, phase, status, outcome, failure=None):
        attempt = self.attempt.get()
        if attempt is None or path not in AUTH_PATHS:
            return
        if failure is not None:
            outcome, details = _network_failure(failure)
        else:
            details = {}
        operation, attempt_id = attempt
        record = {
            'time': datetime.now(timezone.utc).isoformat(timespec='milliseconds'),
            'attempt_id': attempt_id,
            'operation': operation,
            'mode': mode,
            'origin': origin,
            'method': method,
            'path': '/api/v1/' + path,
            'phase': phase,
            'elapsed_ms': round((time.monotonic() - started) * 1000),
            'http_status': status,
            'outcome': outcome,
            **details,
        }
        with self.lock:
            try:
                stored = self._read()
                stored['records'].append({**record, 'record_id': uuid4().hex})
                stored['records'] = stored['records'][-MAX_RECORDS:]
                self._write(stored)
            except OSError:
                # A read-only or full disk must not change an authentication result.
                pass

    def _read(self):
        try:
            value = json.loads(self.path.read_text(encoding='utf-8'))
        except (FileNotFoundError, ValueError, RecursionError):
            value = {}
        # Earlier versions stored a plain list of the same sanitized records.
        if isinstance(value, list):
            value = {
                'records': [
                    {**record, 'record_id': uuid4().hex}
                    for record in value[-MAX_RECORDS:] if isinstance(record, dict)
                ],
                'batches': {},
            }
        if (
            isinstance(value, dict)
            and isinstance(value.get('records'), list)
            and isinstance(value.get('batches'), dict)
        ):
            # Preserve pending report IDs across the region rename.
            batches = value['batches']
            if 'online' in batches and 'cn' not in batches:
                batches['cn'] = batches.pop('online')
            for record in value['records']:
                if isinstance(record, dict) and record.get('mode') == 'online':
                    record['mode'] = 'cn'
            batch = batches.get('cn')
            if isinstance(batch, dict) and isinstance(batch.get('body'), dict):
                for record in batch['body'].get('records', []):
                    if isinstance(record, dict) and record.get('mode') == 'online':
                        record['mode'] = 'cn'
            return value
        return {'records': [], 'batches': {}}

    def _write(self, stored):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(stored, separators=(',', ':')), encoding='utf-8')
        temp.replace(self.path)

    def _pending_batch(self, mode, client_version):
        with self.lock:
            stored = self._read()
            batch = stored['batches'].get(mode)
            if batch:
                return batch
            pending = [
                record for record in stored['records']
                if record.get('mode') == mode and not record.get('uploaded')
            ][:BATCH_SIZE]
            if not pending:
                return None
            batch = {
                'record_ids': [record['record_id'] for record in pending],
                'body': {
                    'report_id': str(uuid4()),
                    'client_version': client_version,
                    'records': [
                        {field: record[field] for field in UPLOAD_FIELDS if field in record}
                        for record in pending
                    ],
                },
            }
            # Persist the exact batch and ID before sending. A crash after
            # the server commits must retry the same report, not create a new one.
            stored['batches'][mode] = batch
            self._write(stored)
            return batch

    def _confirm_upload(self, mode, batch):
        with self.lock:
            stored = self._read()
            if stored['batches'].get(mode) != batch:
                return
            delivered = set(batch['record_ids'])
            for record in stored['records']:
                if record['record_id'] in delivered:
                    record['uploaded'] = True
            del stored['batches'][mode]
            self._write(stored)

    def upload_once(self, mode, origin, client_version):
        """Send one durable batch. None means there was no pending data."""
        try:
            batch = self._pending_batch(mode, client_version)
            if batch is None:
                return None
            body = batch['body']
            endpoint = origin + UPLOAD_PATH
            req = request.Request(
                endpoint,
                data=json.dumps(body, separators=(',', ':')).encode('utf-8'),
                headers={'Content-Type': 'application/json', 'X-R0-Client': 'desktop'},
                method='POST',
            )
            with open_request(req, timeout=5) as response:
                if response.geturl() != endpoint:
                    return False
                reply = json.loads(response.read(4096))
            if (
                not isinstance(reply, dict)
                or reply.get('ok') is not True
                or reply.get('report_id') != body['report_id']
            ):
                return False
            self._confirm_upload(mode, batch)
            return True
        except HTTPError as exc:
            exc.close()
            return False
        except (OSError, HTTPException, ValueError, RecursionError):
            return False

    def start_uploader(self, current_mode, origins, client_version):
        with self.lock:
            if self.uploader_started:
                return
            self.uploader_started = True

        def run():
            delay = UPLOAD_INTERVAL
            previous_mode = None
            while True:
                mode = current_mode()
                if mode != previous_mode:
                    previous_mode = mode
                    delay = UPLOAD_INTERVAL
                result = self.upload_once(mode, origins[mode], client_version)
                delay = min(delay * 2, MAX_RETRY_INTERVAL) if result is False else UPLOAD_INTERVAL
                time.sleep(delay + random.uniform(0, delay / 5))

        threading.Thread(target=run, name='auth-network-log-upload', daemon=True).start()
