"""Isolated local records for interactive team browser workers."""

import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from urllib.parse import urlsplit

PORTABLE_FIELDS = ('kernel_version', 'platform', 'timezone', 'language', 'url')
TEAM_HOST_PLATFORMS = {
    'windows-x64': 'windows',
    'macos-x64': 'macos',
    'macos-arm64': 'macos',
    'linux-x64': 'linux',
}
ACTIVE = ('starting', 'running', 'stopping')


def canonical_uuid(value):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError('团队环境参数无效') from exc


def portable_configuration(values):
    if not isinstance(values, dict):
        raise ValueError('团队环境配置无效')
    config = {field: values.get(field) for field in PORTABLE_FIELDS}
    if not all(isinstance(value, str) and value.strip() for value in config.values()):
        raise ValueError('团队环境配置不完整')
    config = {field: value.strip() for field, value in config.items()}
    if any(len(value) > 2048 for value in config.values()):
        raise ValueError('团队环境配置过长')
    if config['platform'] not in TEAM_HOST_PLATFORMS:
        raise ValueError('团队环境的平台不受支持')
    url = config['url']
    if url != 'about:blank':
        parsed = urlsplit(url)
        if (
            parsed.scheme != 'https'
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError('团队环境的启动网址须为不含账号、参数或片段的 HTTPS 网址')
    return config


def member_directory(base, origin, user):
    service = hashlib.sha256(origin.encode('utf-8')).hexdigest()[:24]
    parent = (base / 'team-workspaces').resolve()
    path = (parent / service / canonical_uuid(user)).resolve()
    if not path.is_relative_to(parent):
        raise ValueError('团队环境目录无效')
    return path


def runtime_directory(member, team):
    path = (member / canonical_uuid(team)).resolve()
    if not path.is_relative_to(member):
        raise ValueError('团队环境目录无效')
    return path


def create_profile_table(connection):
    connection.execute(
        "CREATE TABLE IF NOT EXISTS profiles("
        "id TEXT PRIMARY KEY, config TEXT NOT NULL, "
        "status TEXT NOT NULL DEFAULT 'stopped', heartbeat REAL DEFAULT 0, "
        "cdp TEXT DEFAULT '', error TEXT DEFAULT '', created REAL NOT NULL, "
        "last_open REAL DEFAULT 0)"
    )


@contextmanager
def runtime_db(path, create=False):
    if not create and not (path / 'manager.sqlite3').is_file():
        yield None
        return
    path.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path / 'manager.sqlite3', timeout=15)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            if create:
                create_profile_table(connection)
            yield connection
    finally:
        connection.close()


def _state(connection, profile):
    return connection.execute(
        'SELECT config,status,heartbeat FROM profiles WHERE id=?', (profile,)
    ).fetchone()


def runtime_status(path, profile, stale_seconds):
    with runtime_db(path) as connection:
        if connection is None:
            return 'stopped'
        state = _state(connection, profile)
    if state is not None and (
        state['status'] not in ACTIVE or time.time() - state['heartbeat'] <= stale_seconds
    ):
        return state['status']
    return 'stopped'


def prepare_runtime(path, profile, config, stale_seconds, next_worker_id):
    now = time.time()
    with runtime_db(path, create=True) as connection:
        connection.execute('BEGIN IMMEDIATE')
        state = _state(connection, profile)
        if state is not None and state['status'] in ACTIVE:
            if now - state['heartbeat'] <= stale_seconds:
                raise ValueError('此团队环境已在当前设备运行')
        old_config = json.loads(state['config']) if state is not None else {}
        config = {
            **config,
            'worker_id': old_config.get('worker_id') or next_worker_id(connection),
        }
        connection.execute(
            "INSERT INTO profiles(id,config,status,heartbeat,created,last_open) "
            "VALUES(?,?,'starting',?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET config=excluded.config,status='starting',"
            "heartbeat=excluded.heartbeat,cdp='',error='',last_open=excluded.last_open",
            (profile, json.dumps(config), now, now, now),
        )


def close_runtime(path, profile=None):
    with runtime_db(path) as connection:
        if connection is None:
            return
        statement = (
            "UPDATE profiles SET status='stopping',heartbeat=? "
            "WHERE status IN ('starting','running')"
        )
        if profile is None:
            connection.execute(statement, (time.time(),))
        else:
            connection.execute(statement + ' AND id=?', (time.time(), profile))


def fail_runtime(path, profile):
    with runtime_db(path) as connection:
        if connection is not None:
            connection.execute(
                "UPDATE profiles SET status='error',cdp='' WHERE id=? AND status='starting'",
                (profile,),
            )
