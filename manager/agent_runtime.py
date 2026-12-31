"""One short-lived browser session host per data directory, shared by CLI and desktop.

Only JSON bytes cross the authenticated loopback connection. Never unpickle a peer's data.
"""

import hashlib
import hmac
import json
import os
import secrets
import shutil
import re
import subprocess
import sys
import threading
import time
from multiprocessing import AuthenticationError
from multiprocessing.connection import Client, Listener

from platform_compat import ProcessFileLock


def status(server):
    # Only inspect the Manager process environment, never assume that a remote agent shares it.
    binary = next(
        (
            str(path)
            for folder in os.get_exec_path()
            if os.path.isabs(folder)
            if (path := shutil.which('r0browser', path=folder))
            and os.path.normcase(os.path.abspath(os.path.dirname(path)))
            == os.path.normcase(os.path.abspath(folder))
        ),
        None,
    )
    version = ''
    compatible = False
    if binary and os.path.isabs(binary) and (os.name != 'nt' or binary.lower().endswith('.exe')):
        safe_env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in (
                'PATH',
                'SYSTEMROOT',
                'WINDIR',
                'TEMP',
                'TMP',
                'HOME',
                'USERPROFILE',
                'LOCALAPPDATA',
                'APPDATA',
                'LANG',
            )
        }
        try:

            def probe(*args):
                return subprocess.run(
                    [binary, *args],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=6,
                    env=safe_env,
                    cwd=server.DATA,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )

            info = probe('--version')
            match = re.fullmatch(rb'R0Browser CLI ([0-9.]+)', info.stdout.strip())
            if match:
                version = match.group(1).decode()
                compatible = probe('agent', '--help').returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            pass
    current = server.kernels.current_version()
    auth = 'manager'
    if server.API_KEY:
        auth = (
            'api_key'
            if server.cloud.authenticated(
                'me/api-keys/default/validate', {'api_key': server.API_KEY}
            ).get('valid')
            else 'mismatch'
        )
    return {
        'cli_installed': bool(binary),
        'cli_version': version,
        'compatible': compatible,
        'auth': auth,
        'kernel_version': current if current and server.kernels.has_version(current) else '',
    }


def endpoint(server):
    return server.cloud.service_dir / 'agent-runtime.json'


def _secret(server, key, nonce):
    context = f'agent:v1:{server.DATA.resolve()}:{server.cloud.mode}:{nonce}:{server.CONTROL_TOKEN}'
    return hmac.digest(key.encode(), context.encode(), hashlib.sha256)


def _manager_secret(server, nonce):
    # Avoid revealing the default key on every task status poll. The cached proof is
    # specific to this runtime, account and local session, never an account credential.
    with server.cloud.lock:
        data = server.cloud.load()
        if not data.get('tokens'):
            raise ValueError('AUTH_REQUIRED')
        identity = (
            nonce,
            server.cloud.mode,
            data.get('user_id'),
            data.get('installation_id'),
            server.api_key_fingerprint(),
            hashlib.sha256(data['tokens']['access_token'].encode()).digest(),
        )
        previous, proof = getattr(server.cloud, '_agent_proof', (None, None))
        if previous != identity:
            if server.API_KEY and not server.cloud.authenticated(
                'me/api-keys/default/validate', {'api_key': server.API_KEY}
            ).get('valid'):
                raise ValueError('ACCOUNT_MISMATCH')
            proof = _secret(server, server.mcp_api_key(), nonce)
            server.cloud._agent_proof = (identity, proof)
        return proof


def _client(server, key):
    try:
        peer = json.loads(endpoint(server).read_text('utf8'))
        if peer.get('schema_version') != 1:
            raise ValueError('RUNTIME_VERSION_MISMATCH')
        address = ('127.0.0.1', int(peer['port']))
        secret = (
            _secret(server, key, peer['nonce']) if key else _manager_secret(server, peer['nonce'])
        )
        return Client(address, authkey=secret)
    except AuthenticationError:
        raise ValueError('RUNTIME_OWNER_MISMATCH') from None
    except (FileNotFoundError, ConnectionRefusedError):
        return None


def call(server, operation, arguments):
    start = operation == 'browser_connect'
    if not endpoint(server).exists() and operation == 'tasks':
        return []
    manager = operation in ('tasks', 'pause', 'continue', 'handoff', 'takeover', 'end')
    key = None if manager else server.mcp_api_key()
    conn = _client(server, key)
    if conn is None and start:
        # Serialize competing cold starts. The child holds a distinct lifetime lock.
        with ProcessFileLock(server.cloud.service_dir / 'agent-start.lock', timeout=20):
            conn = _client(server, key)
            if conn is None:
                command = [sys.executable]
                if not getattr(sys, 'frozen', False):
                    command += ['-m', 'r0browser']
                options = {'start_new_session': True}
                if os.name == 'nt':
                    options = {
                        'creationflags': subprocess.CREATE_NO_WINDOW
                        | subprocess.CREATE_NEW_PROCESS_GROUP
                    }
                server.cloud.check_launch_region()
                proc = subprocess.Popen(
                    command + ['--agent-runtime'],
                    env=dict(os.environ, R0_API_KEY=key),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    **options,
                )
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline and proc.poll() is None:
                    time.sleep(0.12)
                    conn = _client(server, key)
                    if conn is not None:
                        break
                if conn is None:
                    raise ValueError('RUNTIME_START_FAILED')
    if conn is None:
        if operation == 'tasks':
            return []
        raise ValueError('SESSION_EXPIRED')
    with conn:
        request = {'operation': operation, 'arguments': arguments}
        conn.send_bytes(json.dumps(request, ensure_ascii=False).encode())
        if not conn.poll(70):
            raise ValueError('RESULT_UNKNOWN')
        try:
            response = json.loads(conn.recv_bytes(64 * 1024 * 1024))
        except (EOFError, OSError):
            raise ValueError('RESULT_UNKNOWN') from None
    if 'error' in response:
        raise ValueError(response['error'])
    return response['data']


def _tasks(server):
    server.cleanup_mcp_sessions()
    for sid, session in list(server.MCP_BROWSER_SESSIONS.items()):
        try:
            server.get_mcp_browser_session(sid)
        except ValueError:
            server.MCP_BROWSER_SESSIONS.pop(sid, None)
            continue
        yield sid, session


def _dispatch(server, operation, args):
    tasks = list(_tasks(server))
    if operation == 'tasks':
        return [
            {k: task[k] for k in ('task_id', 'profile_id', 'state', 'last_action', 'updated_at')}
            for _, task in tasks
        ]
    if operation in ('pause', 'continue', 'handoff', 'takeover', 'end', 'resume'):
        for sid, task in tasks:
            if task['task_id'] != args.get('task_id'):
                continue
            if operation == 'resume':
                if task['state'] != 'handoff':
                    raise ValueError('HANDOFF_REQUIRED')
                new_id = secrets.token_urlsafe(24)
                server.MCP_BROWSER_SESSIONS[new_id] = server.MCP_BROWSER_SESSIONS.pop(sid)
                task.update(
                    state='active',
                    updated_at=time.time(),
                    expires_at=time.monotonic() + server.MCP_BROWSER_SESSION_TTL,
                )
                return {
                    'session_id': new_id,
                    'profile_id': task['profile_id'],
                    'task_id': task['task_id'],
                    'last_action': task['last_action'],
                }
            if operation == 'pause' and task['state'] != 'active':
                raise ValueError('TASK_PAUSED')
            if operation == 'end':
                server.MCP_BROWSER_SESSIONS.pop(sid)
            else:
                states = {
                    'continue': 'active',
                    'pause': 'paused',
                    'takeover': 'manual',
                    'handoff': 'handoff',
                }
                if operation == 'continue' and task['state'] != 'paused':
                    raise ValueError('HANDOFF_REQUIRED')
                task.update(state=states[operation], updated_at=time.time())
            return {'ok': True}
        raise ValueError('SESSION_EXPIRED')
    if operation not in {t['name'] for t in server.MCP_TOOLS if t['name'].startswith('browser_')}:
        raise ValueError('UNKNOWN_OPERATION')
    if operation == 'browser_connect':
        if any(t['profile_id'] == args['profile_id'] for _, t in tasks):
            raise ValueError('PROFILE_BUSY')
        result = server.create_mcp_browser_session(args['profile_id'])
        task = server.MCP_BROWSER_SESSIONS[result['session_id']]
        task.update(
            task_id=secrets.token_hex(8),
            state='active',
            last_action='browser.connect',
            updated_at=time.time(),
        )
        return {**result, 'task_id': task['task_id']}
    task = server.MCP_BROWSER_SESSIONS.get(args.get('session_id'))
    if not task:
        raise ValueError('SESSION_EXPIRED')
    if task['state'] != 'active':
        raise ValueError('TASK_PAUSED')
    try:
        result = server.mcp_tool_call(operation, args)
    except Exception:
        task.update(last_action='result_unknown', updated_at=time.time())
        raise
    task.update(last_action='browser.' + operation[8:].replace('_', '-'), updated_at=time.time())
    return result


def run(server):
    path = endpoint(server)
    nonce = secrets.token_hex(16)
    key = server.mcp_api_key()
    server.cloud.cli_key = key
    secret = _secret(server, key, nonce)
    with (
        ProcessFileLock(server.cloud.service_dir / 'agent.lock', timeout=0),
        Listener(('127.0.0.1', 0), backlog=12, authkey=secret) as listener,
    ):
        temp = path.with_suffix('.tmp')
        temp.write_text(
            json.dumps({'schema_version': 1, 'nonce': nonce, 'port': listener.address[1]}),
            encoding='utf8',
        )
        temp.replace(path)
        last = time.monotonic()
        busy = threading.Lock()

        def idle_exit():
            # A blocked accept must not leave the process alive after the last session expires.
            checked = time.monotonic()
            while True:
                time.sleep(5)
                with busy:
                    active = list(_tasks(server))
                    if active and time.monotonic() - max(last, checked) > 25:
                        checked = time.monotonic()
                        try:
                            server.cloud.cli_authorize(inspect=True, has_profiles=True)
                        except ValueError as exc:
                            if str(exc) in {
                                'ACCOUNT_MISMATCH',
                                'API_KEY_INVALID',
                                'KEY_OR_PLAN_INACTIVE',
                                'DEVICE_REVOKED',
                                'OWNER_CONFIRMATION_REQUIRED',
                            }:
                                active = []
                    if time.monotonic() - last > 25 and not active:
                        path.unlink(missing_ok=True)
                        os._exit(0)

        threading.Thread(target=idle_exit, daemon=True).start()
        try:
            while True:
                try:
                    conn = listener.accept()
                except (EOFError, OSError, AuthenticationError):
                    continue
                with conn, busy:
                    if not conn.poll(5):
                        continue
                    op = None
                    try:
                        request = json.loads(conn.recv_bytes(512 * 1024))
                        op = request['operation']
                        if op not in ('tasks', 'end', 'takeover', 'pause'):
                            server.cloud.cli_authorize(inspect=True, has_profiles=True)
                        response = {'data': _dispatch(server, op, request['arguments'])}
                    except ValueError as exc:
                        response = {'error': str(exc).replace(key, '[redacted]')}
                    except Exception:
                        response = {'error': 'RESULT_UNKNOWN'}
                    try:
                        conn.send_bytes(json.dumps(response, ensure_ascii=False).encode())
                    except OSError:
                        pass  # Never repeat an operation after a lost response.
                    if op != 'tasks':
                        last = time.monotonic()
        finally:
            path.unlink(missing_ok=True)
