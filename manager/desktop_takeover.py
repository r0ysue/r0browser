"""Recover a superseded Windows manager without stopping its browser processes."""

from contextlib import closing
from datetime import datetime
import http.client
import json
from pathlib import Path
import re
import sqlite3

from platform_compat import IS_WINDOWS, ProcessFileLock

if IS_WINDOWS:
    import psutil


def _older_version(candidate, current):
    if not isinstance(candidate, str) or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', candidate):
        return False
    return tuple(map(int, candidate.split('.'))) < tuple(map(int, current.split('.')))


def refresh_manager_app(hwnd, pid, data, port):
    """Send a browser refresh to one verified Windows app, never the active tab."""
    if not IS_WINDOWS:
        return False
    import ctypes
    from ctypes import wintypes

    try:
        args = psutil.Process(pid).cmdline()[1:]
        if f'--app=http://127.0.0.1:{port}/' not in args:
            return False
        if not any(
            f'--user-data-dir={data / folder}' in args
            for folder in ('manager-ui-browser', 'manager-ui-kernel')
        ):
            return False
        user32 = ctypes.windll.user32
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value != pid:
            return False
        post = user32.PostMessageW
        post.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        # WM_APPCOMMAND / APPCOMMAND_BROWSER_REFRESH, with no global keyboard input.
        return bool(post(hwnd, 0x0319, hwnd, 3 << 16))
    except (OSError, psutil.Error):
        return False


def _listener_pid(port):
    return next(
        (
            entry.pid
            for entry in psutil.net_connections(kind='tcp4')
            if entry.status == psutil.CONN_LISTEN and entry.laddr == ('127.0.0.1', port)
        ),
        None,
    )


def _matches_manager(process, executable):
    if not executable:
        return False
    expected = Path(executable).resolve()
    actual = Path(process.exe()).resolve()
    if actual == expected:
        return actual.name.lower() == 'r0browser.exe'
    if (
        actual.name.lower() not in ('python.exe', 'pythonw.exe')
        or expected.name != 'server.py'
        or expected.parent.name != 'manager'
    ):
        return False
    arguments = iter(process.cmdline()[1:])
    script = next((argument for argument in arguments if argument not in ('-B', '-u')), '')
    return bool(script) and (Path(process.cwd()) / script).resolve() == expected


def _recorded_manager(data, process, port):
    """Corroborate an unresponsive listener against its own startup record."""
    try:
        with (data / 'workers.log').open('rb') as log:
            for line in log:
                if b'"manager_started"' not in line:
                    continue
                try:
                    record = json.loads(line)
                    if (
                        record['event'] == 'manager_started'
                        and record['manager_pid'] == process.pid
                        and record['listen'] == f'127.0.0.1:{port}'
                        and Path(record['data_dir']).resolve() == data.resolve()
                        and datetime.fromisoformat(record['time']).timestamp()
                        >= process.create_time()
                    ):
                        return record
                except (KeyError, TypeError, ValueError):
                    continue
    except OSError:
        pass
    return None


def _require_idle(data, database, kernel_root):
    """Check on-disk activity when the old server cannot run its own checks."""
    try:
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
            if db.execute(
                "SELECT 1 FROM profiles WHERE status IN ('starting','running','stopping') LIMIT 1"
            ).fetchone():
                raise ValueError('旧管理器仍有浏览器环境在运行，请先关闭环境。')
        if any((data / 'client-updates').glob('**/*.part')):
            raise ValueError('旧管理器还有未完成的客户端更新，请先处理该更新。')
        for lock in (kernel_root / '.install-locks').glob('*.lock'):
            with ProcessFileLock(lock, timeout=0):
                pass
    except (OSError, sqlite3.Error) as exc:
        raise ValueError('无法确认旧管理器是否空闲，请先检查旧后台。') from exc


def _request_shutdown(port, process):
    with closing(http.client.HTTPConnection('127.0.0.1', port, timeout=3)) as connection:
        # Older installed managers only support the original shutdown handshake.
        for endpoint in ('/api/manager/control', '/api/mcp/config'):
            connection.request('GET', endpoint)
            response = connection.getresponse()
            raw = response.read(256 * 1024)
            if response.status != 404:
                break
        config = json.loads(raw)
        token = config.get('token') if isinstance(config, dict) else None
        if response.status != 200 or not isinstance(token, str) or not token:
            raise ValueError('旧管理器未能验证本机退出请求。')
        if not process.is_running() or _listener_pid(port) != process.pid:
            raise ValueError('管理器后台已切换，请重新打开客户端。')
        connection.request(
            'POST', '/api/manager/shutdown', '{}',
            {'Content-Type': 'application/json', 'r0-api-key': token},
        )
        response = connection.getresponse()
        result = json.loads(response.read(16 * 1024))
        if (
            response.status != 202
            or not isinstance(result, dict)
            or result.get('ok') is not True
            or result.get('shutting_down') is not True
        ):
            message = result.get('error') if isinstance(result, dict) else ''
            raise ValueError(message or '旧管理器未同意退出，请先检查旧后台。')


def take_over_old_manager(port, data, database, kernel_root, version, peer=None):
    """Try graceful exit first. Force only the identified, superseded manager."""
    try:
        pid = _listener_pid(port)
    except psutil.AccessDenied:
        return False
    if not pid:
        return False
    try:
        process = psutil.Process(pid)
        if process.username().casefold() != psutil.Process().username().casefold():
            return False
        identity = peer if peer is not None else _recorded_manager(data, process, port)
        if (
            not identity
            or identity.get('manager_pid') != pid
            or not _older_version(identity.get('manager_version'), version)
            or not _matches_manager(process, identity.get('manager_executable'))
        ):
            return False

        try:
            _request_shutdown(port, process)
        except (OSError, http.client.HTTPException):
            # An incomplete shutdown request is not proof that the manager was idle.
            if not process.is_running():
                return True
            record = _recorded_manager(data, process, port)
            if (
                not record
                or record['manager_version'] != identity['manager_version']
                or not _matches_manager(process, record.get('manager_executable'))
                or not record.get('kernel_root')
                or Path(record['kernel_root']).resolve() != kernel_root.resolve()
            ):
                return False
            _require_idle(data, database, kernel_root)
        else:
            try:
                process.wait(timeout=8)
                return True
            except psutil.TimeoutExpired:
                pass

        if process.is_running():
            # psutil's Process also checks for PID reuse before sending the signal.
            process.kill()
            process.wait(timeout=5)
        return True
    except psutil.NoSuchProcess:
        return True
    except (psutil.AccessDenied, psutil.TimeoutExpired) as exc:
        raise ValueError('无法安全结束旧管理器后台，请重新打开旧版处理。') from exc
