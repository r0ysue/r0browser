"""Local-only manager. Each browser has an independent persistent worker process."""

from __future__ import annotations
import argparse
import asyncio
import base64
import copy
import ctypes

try:
    from ctypes import wintypes
except Exception:  # pragma: no cover - the Windows types are missing off Windows
    # The Windows types are only used by the process tree of the Windows
    # kernel. A manager that runs on macOS or Linux never reaches that code,
    # so the missing module must not stop the import of the whole file.
    wintypes = None
import hashlib
import hmac
import importlib.metadata
import ipaddress
import json
import mimetypes
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from urllib import request as urlrequest
from zoneinfo import ZoneInfo
from cloud import CloudAccount
import team_profiles
from cdp_channel import BrowserChannel, DevToolsChannelError
from kernel_manager import KernelManager
from kernel_launch import kernel_launch_command, wait_for_cdp_endpoint
from lifecycle import ManagerVersionMismatch, validate_peer, installation_check
from desktop_takeover import take_over_old_manager
from lifecycle import recover_interrupted_upgrade as complete_interrupted_upgrade
from client_update import ClientUpdater
from diagnostics import (
    report_failure as report_diagnostic_failure,
    start_uploader as start_diagnostic_uploader,
    upload_full_bundle,
)
from proxy_geo import locate as locate_proxy_exit
from proxy_geo import locate_direct
from proxy_chain import ProxyChain, ProxyChainError
import proxy_config
from locale_map import country_code as country_code_of, language_for_country
import platform_fonts
import env_check
from platform_compat import (
    DATA,
    IS_MACOS,
    DATA_OVERRIDE,
    HOST_TEMPLATE_PLATFORM,
    KERNEL_INSTALL_ROOT,
    KERNEL_PLATFORM_ID,
    RELEASE_DEVTOOLS_SESSION,
    ROAMING_DATA,
    ProcessFileLock,
    background_kwargs,
    crypt,
    crash_dump_roots,
    file_version,
    host_architecture,
    host_fingerprint_platform,
    kernel_executable_path,
    kernel_file_version,
    open_external,
    show_error_dialog,
    ui_language,
    webview_host_executable,
)

FROZEN = bool(getattr(sys, 'frozen', False))
# A packaged application image is a release build as well. It talks to the
# production service only, so the interface of the release client looks the
# same on every platform.
PACKAGED = FROZEN or os.environ.get('R0B_PACKAGED', '').strip() == '1'
RESOURCE_ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent.parent)).resolve()
ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent.parent
# The resources of the manager are the files that live next to its code. A
# frozen build keeps them in a folder of its own, a source checkout in the
# folder of the package, and a wheel in the folder of the installed package.
MANAGER_RESOURCES = (
    RESOURCE_ROOT / 'manager'
    if (RESOURCE_ROOT / 'manager').is_dir()
    else Path(__file__).resolve().parent
)
LEGACY_DATA = (ROOT / 'runtime' / 'manager').resolve()


def _read_manager_version():
    """Return the version of the manager.

    A frozen build carries the file with the version, and a source checkout
    has it next to the package. A wheel that was installed with pip has
    neither of them, so the metadata of the installed distribution answers.
    """
    candidates = (
        RESOURCE_ROOT / 'VERSION',
        ROOT / 'VERSION',
        Path(__file__).resolve().parent.parent / 'VERSION',
    )
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate.read_text(encoding='utf-8').strip()
        except OSError:
            continue
    try:
        return importlib.metadata.version('r0browser')
    except Exception:
        return '0.0.0'


MANAGER_VERSION = _read_manager_version()
MANAGER_EXECUTABLE = Path(sys.executable if FROZEN else __file__).resolve()
UPGRADE_STATE_FILE = '.r0-upgrade-state.json'
INSTALLER_MUTEX = 'Global\\R0BrowserProgramUpgrade'
INSTALLER_LOCK_FILE = DATA / 'installer.lock'
# Environments that wait for a fixed kernel to be installed. The server
# publishes a fixed kernel under the same version number, so the hash of the
# package decides whether the installed copy has to be replaced before an
# environment opens.
PENDING_KERNEL_LAUNCHES = {}


def installer_running():
    """True while an installer owns the program-upgrade lock.

    Windows keeps the named mutex the Inno Setup installer creates. macOS has
    no kernel objects, so the installer holds the same lock file the manager
    uses for its own single-instance guard.
    """
    if os.name == 'nt':
        try:
            handle = ctypes.windll.kernel32.CreateMutexW(None, False, INSTALLER_MUTEX)
            if not handle:
                return False
            try:
                # WAIT_TIMEOUT means the mutex is held by another process.
                return ctypes.windll.kernel32.WaitForSingleObject(handle, 0) == 0x80
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        with ProcessFileLock(INSTALLER_LOCK_FILE, timeout=0):
            return False
    except ValueError:
        return True
    except Exception:
        return False


def recover_interrupted_upgrade():
    """Finish an interrupted upgrade instead of leaving the client unusable.

    The installer writes the upgrade journal before it replaces the program and
    removes it after the new files are verified. A machine that lost power
    mid-upgrade keeps that journal, and the client used to refuse to start
    until the installer was run again. When the staged program still matches
    its release manifest the interrupted commit is completed here instead.
    """
    if installer_running():
        # An installer is working on this directory right now; leave it alone.
        return False
    phase = complete_interrupted_upgrade(ROOT, MANAGER_VERSION)
    if phase is None:
        return False
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        with (DATA / 'recovery.log').open('a', encoding='utf-8', newline='\n') as handle:
            handle.write(
                '%s completed interrupted upgrade (journal phase=%s)\n'
                % (time.strftime('%Y-%m-%dT%H:%M:%S'), phase)
            )
    except Exception:
        pass
    return True


# Installer verification must run before any migration or user-data initialization.
if FROZEN and '--installation-check' in sys.argv:
    try:
        installation_check(ROOT, RESOURCE_ROOT, MANAGER_VERSION, file_version)
    except Exception:
        raise SystemExit(1)
    raise SystemExit(0)
if FROZEN and (ROOT / UPGRADE_STATE_FILE).exists():
    if not recover_interrupted_upgrade():
        show_error_dialog('程序正在升级或上次升级未完成，请重新运行安装包完成恢复。')
        raise SystemExit(1)


def migrate_legacy_data():
    """Move the old project-local manager data into the per-user Windows location."""
    if DATA_OVERRIDE or DATA == LEGACY_DATA or not LEGACY_DATA.is_dir():
        return
    DATA.mkdir(parents=True, exist_ok=True)
    for source in LEGACY_DATA.iterdir():
        destination = DATA / source.name
        if destination.exists():
            continue
        shutil.move(str(source), str(destination))
    try:
        LEGACY_DATA.rmdir()
    except OSError:
        pass


migrate_legacy_data()
DATA.mkdir(parents=True, exist_ok=True)
DB = DATA / 'manager.sqlite3'
FALLBACK_KERNEL_VERSION = '154.0.8033.0'
LEGACY_KERNEL_ROOTS = (ROOT / 'browser-local',)
ACTIVE = ('starting', 'running', 'stopping')
# The worker writes its heartbeat every second. A silence that lasts longer
# than this means the worker is gone. An environment that the user is closing
# is given more room, because the graceful close of the browser takes time.
HEARTBEAT_STALE_SECONDS = 20
HEARTBEAT_STOP_STALE_SECONDS = 45
# The start page of an environment is opened with a bound. A page that never
# answers must not hold the environment in the starting state for minutes.
START_PAGE_TIMEOUT_SECONDS = 20
# The kernel puts its configuration in place after it has opened, because it
# waits for its licence first. The page that was opened before that shows
# the values of the machine the manager runs on, so it is loaded again until
# the fingerprint of the environment is in place. The number of the loads and
# the time they may take are bounded, so a kernel that never puts its
# configuration in place does not hold the environment in the starting state.
# The licence can take a while to come, so the number of tries is generous.
FINGERPRINT_ATTEMPTS = 6
FINGERPRINT_TIMEOUT_SECONDS = 30
# A page can show the fingerprint for a moment and show the values of the
# machine again afterwards, so the values are read a second time before the
# page is taken for the page of the environment.
FINGERPRINT_SETTLE_SECONDS = 0.4
# The kernel opens the window of the environment itself, a moment after its
# debug port is open. The manager waits for that window and uses it, so a
# start does not leave a second window of the browser behind.
START_PAGE_WINDOW_WAIT_SECONDS = 8
# The worker looks for a stop request while the environment starts. The check
# is cheap, but it reads the record of the environment, so it does not run more
# often than this.
STOP_CHECK_SECONDS = 0.5
# A kernel that opens a new renderer for every page it cannot load starts
# hundreds of processes. The machine cannot carry that, and the window of the
# manager dies with it. The navigation is given up when the kernel uses more
# processes than this. A kernel that works uses about ten. Six tabs that all
# load whoer.net take it to about seventy while they load and to about forty
# once they have, so fifty is too low and a hundred still stops a kernel that
# grows without bound.
KERNEL_PROCESS_LIMIT = 100
# The flood is seen by its speed as well: the kernel adds a handful of
# processes every second while a page that loads keeps the same number. The
# speed is only judged while the start page is opened, which is the one place
# where a kernel retries a page it cannot load. A user who opens a handful of
# tabs starts a handful of renderers within a second, and that is no flood.
KERNEL_PROCESS_GROWTH = 4
KERNEL_PROCESS_GROWTH_FLOOR = 20
KERNEL_PROCESS_GROWTH_STAGE = 'opening_start_page'
KERNEL_PROCESS_CHECK_SECONDS = 1
# The number of environments one manager holds. Every environment has a number
# of its own, and the number is handed to the kernel on its command line as
# --worker-id. A machine that has this many environments is full, and the
# number of a deleted environment is given to the next one.
ENVIRONMENT_LIMIT = 99
DEFAULT_START_URL = 'https://www.browserscan.net/'
API_KEY = ''
MCP_TOKEN = ''
MCP_TOKEN_FILE = DATA / 'mcp-token.dat'
MCP_BROWSER_SESSION_TTL = 15 * 60
MCP_BROWSER_SESSIONS = {}
MCP_BROWSER_SESSIONS_LOCK = threading.RLock()
LIFECYCLE_LOCK = threading.RLock()
SHUTTING_DOWN = False
# The port the service listens on. The window of the manager is opened again
# on that port when an environment is closed.
SERVER_PORT = 19740
# The window of the manager itself. On Windows it is a window of a browser of
# the system, and that browser answers a site that asks for the address of
# the machine. The window is closed while an environment is open, so the
# environment is the only browser in front of the user. On macOS the window
# of the manager is the window of the application, so the service cannot
# close it; it only says that the window has to step aside and the window
# host reads that answer.
UI_WINDOW = {
    'process': None,
    'pid': 0,
    'hwnd': 0,
    'closed': False,
    'hidden': False,
    # True while a window host is on its way to show the window of the
    # manager. The browser needs a moment for that, and a start that comes
    # right after the first one must wait for that window instead of opening
    # a second one.
    'opening': False,
    # Every window that is opened gets a number of its own. A watchdog of an
    # older window sees that it is not the current one any more and stops, so
    # a window that was handed over to a browser that was already running
    # cannot open a second manager in the default browser.
    'generation': 0,
}
# The title of the manager page. The window of the manager is a window of a
# browser of the system, so it is looked for by its title and not by the
# process that started it: a browser that is already running takes the
# address over and the process that was started for it leaves at once.
MANAGER_UI_TITLE = 'R0Browser · 浏览器管理器'
# The interface can be in English, and then the page puts that name in the
# title bar of the window. Both names belong to the manager, so both are
# looked for. A window whose title is none of them is a window of the user
# and is never touched.
MANAGER_UI_TITLES = (MANAGER_UI_TITLE, 'R0Browser · Browser Manager')
# A tab of a normal browser shows the name of the page with the name of the
# browser behind it. Such a window belongs to the user and holds their other
# tabs, so it is only used to know that the manager is already open, never to
# close it.
MANAGER_UI_TAB_SUFFIXES = (' — ', ' - ')
FINGERPRINT_CORE_MODULES = {
    'canvas_fp',
    'webgl_fp',
    'gpu_fp',
    'audio_fp',
    'useragent_fp',
    'screen_fp',
    'webgpu_fp',
}
# The fingerprint generator has two independent implementations. The manager
# offers the sampled one, because it uses the weights of real devices. The
# stable one keeps its old contract for the environments that were created
# with it, and it stays a valid value in the record of an environment.
FINGERPRINT_GENERATION_STABLE = 'stable'
FINGERPRINT_GENERATION_SAMPLED = 'sampled-v1'
FINGERPRINT_GENERATION_MODES = (
    FINGERPRINT_GENERATION_STABLE,
    FINGERPRINT_GENERATION_SAMPLED,
)
# A new environment is built with the sampled generator. An environment that
# was created before it existed keeps the stable one.
FINGERPRINT_GENERATION_DEFAULT = FINGERPRINT_GENERATION_SAMPLED
SAMPLED_GENERATOR_VERSION = 'chromium-fingerprint-sampled-v2'
# What the browser answers when a site asks for the address over WebRTC. The
# default is the address of the proxy, so the address of the machine never
# reaches the site. The other choice hides the address completely.
WEBRTC_PROXY = 'proxy'
WEBRTC_HIDE = 'hide'
WEBRTC_MODES = (WEBRTC_PROXY, WEBRTC_HIDE)


def fingerprint_policy(value):
    """Return the template snapshot of a fingerprint configuration, if there is one.

    The server generates the complete Chromium fingerprint for Windows, and
    that result is a set of modules. Every other platform keeps the snapshot
    of its own template, which carries the platform, the optional
    architecture and the time zone and language policy. The browser kernel
    derives the fingerprint from the seed of such a snapshot itself.
    """
    if not isinstance(value, dict):
        return None
    if FINGERPRINT_CORE_MODULES.issubset(value):
        return None
    return value if value.get('platform') else None


def fingerprint_modules_from_policy(policy):
    """Turn the snapshot of a template into the modules the kernel reads.

    The server generates the complete fingerprint for Windows and answers with
    a full set of modules. Every other platform keeps the snapshot of its own
    template, and the kernel derives the rest of the fingerprint from the seed
    of that snapshot. The time zone and the languages still have to reach the
    kernel as modules, because that is where it looks for them.
    """
    if not isinstance(policy, dict):
        return {}
    modules = {}
    timezone = policy.get('timezone')
    if isinstance(timezone, dict) and timezone.get('value'):
        modules['timezone_fp'] = {'enabled': True, 'timezone': str(timezone['value'])}
    languages = policy.get('languages')
    if isinstance(languages, dict) and isinstance(languages.get('value'), list):
        values = [str(value).strip() for value in languages['value'] if str(value).strip()]
        if values:
            modules['language_fp'] = {
                'enabled': True,
                'languages': values,
                'accept_language': ','.join(values),
            }
    return modules


def fingerprint_modules_from_config(config):
    """Build the time zone and the language modules from the local configuration.

    A generated fingerprint normally carries them already. When the server
    left them out, the values the user picked are added, because that is
    where the kernel looks for them.
    """
    modules = {}
    timezone = str(config.get('timezone') or '').strip()
    if timezone:
        modules['timezone_fp'] = {'enabled': True, 'timezone': timezone}
    languages = [
        value.strip() for value in str(config.get('language') or '').split(',') if value.strip()
    ]
    if languages:
        modules['language_fp'] = {
            'enabled': True,
            'languages': languages,
            'accept_language': ','.join(languages),
        }
    return modules


def normalize_api_key(value):
    value = (value or '').strip()
    if len(value) > 500 or any(char.isspace() or char == '"' for char in value):
        raise ValueError('API Key 格式无效：长度须不超过 500，且不能包含空白字符或双引号')
    return value


def configure_api_key(value):
    global API_KEY
    value = normalize_api_key(value)
    API_KEY = value


def api_key_fingerprint():
    return hashlib.sha256(API_KEY.encode()).hexdigest()[:16] if API_KEY else ''


def normalize_mcp_token(value):
    value = (value or '').strip()
    if value and (len(value) < 24 or len(value) > 500 or any(char.isspace() for char in value)):
        raise ValueError('MCP 本地令牌格式无效')
    return value


def browser_args(port):
    args = [
        f'--remote-debugging-port={port}',
        '--remote-debugging-address=127.0.0.1',
        # The kernel runs as the logged in user inside the profile directory of
        # the environment. The sandbox needs a job object that a plain user
        # session cannot create on every machine, so the kernel is started
        # without it.
        '--no-sandbox',
        '--enable-logging=stderr',
        '--log-level=0',
        '--v=1',
    ]
    # The API Key is not written here: it travels in the environment of the
    # kernel (see kernel_api_key_env), because a command line is readable by
    # every other process on the machine.
    return args


def kernel_api_key_env(env):
    """Return the environment of a kernel with the API Key in it.

    The kernel reads the key from ``R0_API_KEY``. Without a key the variable is
    removed, so a key that happens to be in the environment of this process is
    never handed to a kernel that was started without one.
    """
    env = dict(env)
    if API_KEY:
        env['R0_API_KEY'] = API_KEY
    else:
        env.pop('R0_API_KEY', None)
    return env


def db():
    con = sqlite3.connect(DB, timeout=15)
    con.row_factory = sqlite3.Row
    return con


def init():
    with db() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.execute(
            'CREATE TABLE IF NOT EXISTS profiles(id TEXT PRIMARY KEY, config TEXT NOT NULL, status TEXT NOT NULL DEFAULT "stopped", heartbeat REAL DEFAULT 0, cdp TEXT DEFAULT "", error TEXT DEFAULT "", created REAL NOT NULL, last_open REAL DEFAULT 0)'
        )
        c.execute(
            'CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, time REAL NOT NULL, name TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL)'
        )
        # The proxy library holds the connections that are used again and again.
        # The credential stays encrypted on this machine, the same way the
        # credential of an environment does. A proxy can carry a preproxy, so
        # the whole chain is saved with it.
        c.execute(
            'CREATE TABLE IF NOT EXISTS proxies(id TEXT PRIMARY KEY, name TEXT NOT NULL, server TEXT NOT NULL, username TEXT NOT NULL DEFAULT "", secret TEXT NOT NULL DEFAULT "", preproxy TEXT NOT NULL DEFAULT "", preproxy_username TEXT NOT NULL DEFAULT "", preproxy_secret TEXT NOT NULL DEFAULT "", refresh_url TEXT NOT NULL DEFAULT "", created REAL NOT NULL)'
        )
        # A library that was written before the preproxy existed gets the three
        # new columns, so the proxies that are already saved keep their place.
        columns = {
            item['name'] for item in c.execute('PRAGMA table_info(proxies)').fetchall()
        }
        for column in ('preproxy', 'preproxy_username', 'preproxy_secret', 'refresh_url'):
            if column not in columns:
                c.execute(
                    f'ALTER TABLE proxies ADD COLUMN {column} TEXT NOT NULL DEFAULT ""'
                )
        # The groups are a list of their own, so a group can be created before
        # the first environment uses it. The name of a group stays the name on
        # the environment, so an environment keeps its group when the group is
        # renamed.
        c.execute(
            'CREATE TABLE IF NOT EXISTS profile_groups(id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, created REAL NOT NULL)'
        )
        # The counter of the numbers that the environments get. It is kept on
        # its own, so a number is never given to a second environment.
        c.execute(
            'CREATE TABLE IF NOT EXISTS counters(name TEXT PRIMARY KEY, value INTEGER NOT NULL)'
        )
        for profile in c.execute('SELECT id,config FROM profiles').fetchall():
            config = json.loads(profile['config'])
            if not config.get('kernel_version'):
                config['kernel_version'] = FALLBACK_KERNEL_VERSION
                c.execute(
                    'UPDATE profiles SET config=? WHERE id=?', (json.dumps(config), profile['id'])
                )
            # The groups that the environments already use belong to the list
            # of the groups, so they are not lost when the list is used.
            group_name = str(config.get('group') or '').strip()
            if group_name:
                c.execute(
                    'INSERT OR IGNORE INTO profile_groups(id,name,created) VALUES(?,?,?)',
                    (uuid.uuid4().hex, group_name, time.time()),
                )
        # The number of an environment is its place in the list of the machine.
        # The list of the numbers is made once, so the environments of an
        # older version, whose numbers were the order in which they were
        # created, start with 1, 2, 3 ... and a new environment continues
        # after them. From then on a number stays with its environment, and
        # the number of a deleted environment is given to the next one.
        ordered = c.execute('SELECT id,config FROM profiles ORDER BY created ASC').fetchall()
        listed = c.execute(
            'SELECT value FROM counters WHERE name=?', ('worker_id_list',)
        ).fetchone()
        if listed:
            # The numbers stay with their environment. An environment without a
            # number gets the smallest free one.
            taken = set()
            pending = []
            for profile in ordered:
                config = json.loads(profile['config'])
                try:
                    number = normalize_worker_id(config.get('worker_id'))
                except ValueError:
                    number = 0
                if number and number <= ENVIRONMENT_LIMIT and number not in taken:
                    taken.add(number)
                    continue
                pending.append((profile['id'], config, number))
            for pid, config, number in pending:
                if number and number > ENVIRONMENT_LIMIT:
                    # A machine that had more environments than it may hold
                    # keeps the numbers it had, because the kernel knows them.
                    taken.add(number)
                    continue
                slot = first_free_slot(taken)
                if not slot:
                    # Every number is taken. The environment keeps the number
                    # of the kernel for itself.
                    continue
                taken.add(slot)
                config['worker_id'] = slot
                c.execute(
                    'UPDATE profiles SET config=? WHERE id=?', (json.dumps(config), pid)
                )
        else:
            number = 0
            for profile in ordered:
                config = json.loads(profile['config'])
                try:
                    stored = normalize_worker_id(config.get('worker_id'))
                except ValueError:
                    stored = 0
                if stored and stored > ENVIRONMENT_LIMIT:
                    # A machine that had more environments than it may hold
                    # keeps the numbers it had, because the kernel knows them.
                    continue
                number += 1
                if number > ENVIRONMENT_LIMIT:
                    continue
                config['worker_id'] = number
                c.execute(
                    'UPDATE profiles SET config=? WHERE id=?',
                    (json.dumps(config), profile['id']),
                )
            c.execute(
                'INSERT OR REPLACE INTO counters(name,value) VALUES(?,?)',
                ('worker_id_list', number),
            )
        # The counter that kept the numbers apart is not used any more, because
        # the number of a deleted environment is given to the next one.
        c.execute('DELETE FROM counters WHERE name=?', ('worker_id',))


def event(name, action, detail=''):
    with db() as c:
        c.execute(
            'INSERT INTO events(time,name,action,detail) VALUES(?,?,?,?)',
            (time.time(), name, action, detail),
        )


def persist_mcp_token(value):
    temp = MCP_TOKEN_FILE.with_suffix('.tmp')
    temp.write_text(crypt(value), encoding='utf-8')
    temp.replace(MCP_TOKEN_FILE)


def configure_mcp_token(value=''):
    """Load or create the manager-only MCP credential.

    It is deliberately independent from R0_API_KEY / --r0-api-key. The value is
    DPAPI-protected on disk and is never returned by the normal state endpoint.
    """
    global MCP_TOKEN
    supplied = normalize_mcp_token(value)
    if supplied:
        MCP_TOKEN = supplied
        return MCP_TOKEN
    try:
        if MCP_TOKEN_FILE.is_file():
            stored = normalize_mcp_token(crypt(MCP_TOKEN_FILE.read_text(encoding='utf-8'), True))
            if stored:
                MCP_TOKEN = stored
                return MCP_TOKEN
    except Exception:
        # A damaged or user-profile-bound token file is replaced with a new local token.
        pass
    MCP_TOKEN = secrets.token_urlsafe(32)
    persist_mcp_token(MCP_TOKEN)
    return MCP_TOKEN


def rotate_mcp_token():
    global MCP_TOKEN
    MCP_TOKEN = secrets.token_urlsafe(32)
    persist_mcp_token(MCP_TOKEN)
    with MCP_BROWSER_SESSIONS_LOCK:
        MCP_BROWSER_SESSIONS.clear()
    return MCP_TOKEN


cloud = CloudAccount(DATA, crypt, online_only=PACKAGED)
# Initialized only after deciding whether this is the main server or a worker.
kernels = None


def record_manager_event(event_type, properties=None, asset_id=None):
    """Upload analytics without adding latency or a new failure mode."""

    def send():
        try:
            cloud.analytics(event_type, MANAGER_VERSION, properties or {}, asset_id)
        except Exception:
            pass

    threading.Thread(target=send, daemon=True).start()


def row(pid):
    with db() as c:
        r = c.execute('SELECT * FROM profiles WHERE id=?', (pid,)).fetchone()
    if not r:
        raise ValueError('环境不存在')
    return r


def resolve_profile_id(value):
    """Return the full ID of an environment from the beginning of it.

    The list of the environments shows the ID shortened, so that is what the
    user copies. The full ID is therefore accepted as well as the beginning
    of it, and a beginning that fits more than one environment is refused.
    """
    text = str(value or '').strip()
    if not text:
        raise ValueError('缺少环境编号')
    with db() as c:
        found = c.execute('SELECT id FROM profiles WHERE id=?', (text,)).fetchone()
        if found:
            return found['id']
        rows = []
        if all(char in '0123456789abcdefABCDEF' for char in text):
            rows = c.execute(
                'SELECT id FROM profiles WHERE id LIKE ? ORDER BY created LIMIT 2',
                (text + '%',),
            ).fetchall()
    if not rows:
        raise ValueError(f'找不到环境：{text}')
    if len(rows) > 1:
        raise ValueError(f'环境编号不唯一：{text}')
    return rows[0]['id']


def run_check_action(session_id, operation, attempts=3, delay=5):
    """Run an action of the check and try again when the browser is busy.

    The kernel accepts the connection of CDP right after it starts, but it
    answers a little later, because it is still applying the fingerprint and
    loading the fonts. The first attempt can therefore time out.
    """
    failure = None
    for attempt in range(attempts):
        try:
            return run_mcp_browser_action(session_id, None, operation)
        except Exception as exc:  # noqa: BLE001 - the browser may fail in any way
            failure = exc
            if attempt + 1 < attempts:
                time.sleep(delay)
    raise failure


def capture_check_screenshot(session_id, full_page=True):
    """Return the picture of the page as bytes, or empty when there is none."""
    try:
        shot = mcp_tool_call(
            'browser_screenshot',
            {'session_id': session_id, 'full_page': full_page},
        )
    except Exception:  # noqa: BLE001 - the picture is not worth a failed check
        return b''
    for item in (shot.get('content') or []) if isinstance(shot, dict) else []:
        if item.get('type') != 'image':
            continue
        try:
            return base64.b64decode(item['data'])
        except (OSError, ValueError):
            return b''
    return b''


def save_check_screenshot(session_id, name, pid, output_dir=''):
    """Save the picture of a detection site and return where it is.

    A picture is a help, not the result of the check, so a page that is too
    long to be caught in one picture must not stop the check. The whole page
    is tried first, because the score sits above the fold, and the visible
    part is the second try.
    """
    for full_page in (True, False):
        data = capture_check_screenshot(session_id, full_page)
        if not data:
            continue
        target = Path(output_dir) if output_dir else DATA / 'env-checks' / pid
        try:
            target.mkdir(parents=True, exist_ok=True)
            path = target / f'{name.lower()}.png'
            path.write_bytes(data)
            return str(path)
        except (OSError, ValueError):
            return ''
    return ''


def environment_check(pid, budget=300, output_dir=''):
    """Read the fingerprint of a running environment and score the sites.

    The sites are visited one after the other and the fingerprint is read
    afterwards, on the page that is open at that moment. The order matters:
    ``screen.*`` only takes the value of the fingerprint on a real document,
    and the page that the environment opens with can be the blank one.

    The score of a site is only read when the page says that the detection is
    over, because a site shows a middle value until its own analysis has
    finished.
    """
    profile = row(pid)
    if profile['status'] != 'running':
        raise ValueError('环境没有运行，先把它打开')
    session = create_mcp_browser_session(pid)
    session_id = session['session_id']
    result = {
        'profile_id': pid,
        'session_id': session_id,
        'fingerprint': {},
        'checks': [],
        'sites': [],
    }
    for name, url, pattern in env_check.SITES:
        data = run_check_action(
            session_id, env_check.score_action(url, pattern, budget)
        )
        entry = {
            'name': name,
            'url': data.get('url', url),
            'score': data.get('score', ''),
            'pending': data.get('pending', 0),
            'lines': env_check.summarize(
                data.get('body', ''),
                ('真实度', 'authenticity', 'IP', '系统', '浏览器', '地理位置',
                 '时区', '语言', 'WebRTC', 'DNS', '机器人', '开发者', '原生方法'),
            )[:14],
        }
        entry['screenshot'] = save_check_screenshot(session_id, name, pid, output_dir)
        result['sites'].append(entry)
    probe = run_check_action(session_id, env_check.probe_action)
    result['url'] = probe.get('url', '')
    result['fingerprint'] = probe.get('fingerprint') or {}
    result['checks'] = probe.get('checks') or []
    return result


def cdp_anti_detection_enabled(config):
    """Return the per-profile CDP anti-detection setting, including legacy profiles."""
    value = config.get('cdp_anti_detection') if isinstance(config, dict) else None
    if isinstance(value, bool):
        return value
    fingerprint = config.get('fingerprint_config') if isinstance(config, dict) else None
    cdp = fingerprint.get('cdp_fp') if isinstance(fingerprint, dict) else None
    if isinstance(cdp, dict) and isinstance(cdp.get('enabled'), bool):
        return cdp['enabled']
    return True


def normalize_worker_id(value):
    """The number that tells the workers of one machine apart.

    The kernel reads the number from its command line, so it is a plain
    number between 1 and 999. An empty field means that the kernel keeps
    the number it chooses on its own.
    """
    text = str(value if value is not None else '').strip()
    if not text:
        return 0
    try:
        number = int(text)
    except (TypeError, ValueError):
        raise ValueError('工作序号须为 1–999 之间的整数') from None
    if number == 0:
        # A number of zero means that the kernel keeps the number it chooses
        # on its own, so it is not handed to the kernel at all.
        return 0
    if number < 1 or number > 999:
        raise ValueError('工作序号须为 1–999 之间的整数')
    return number


class EnvironmentLimitReached(ValueError):
    """The machine holds as many environments as it may.

    The client shows a dialog of its own for it, so the error carries a code
    that the interface can tell apart from an ordinary failure.
    """

    code = 'environments_full'


def environment_limit_message():
    """The text that tells the user that the machine is full."""
    return f'环境已满（最多 {ENVIRONMENT_LIMIT} 个），请先删除一个环境再新建'


def environment_count(connection):
    """How many environments this manager holds."""
    return connection.execute('SELECT COUNT(*) FROM profiles').fetchone()[0]


def worker_slots_in_use(connection):
    """The numbers that the environments of this manager hold.

    A number belongs to one environment only. The number of an environment
    that was deleted is free again, because the next environment takes it.
    """
    used = set()
    for row in connection.execute('SELECT config FROM profiles').fetchall():
        try:
            config = json.loads(row['config'])
        except (TypeError, ValueError):
            continue
        try:
            number = normalize_worker_id(config.get('worker_id'))
        except ValueError:
            number = 0
        if number:
            used.add(number)
    return used


def first_free_slot(taken):
    """The smallest number of the pool that no environment holds.

    The numbers of the machine are a list without a hole, so the smallest
    free one is the number after the last environment, and it is the number
    of a deleted environment when one was deleted.
    """
    for number in range(1, ENVIRONMENT_LIMIT + 1):
        if number not in taken:
            return number
    return 0


def next_worker_id(connection=None):
    """The number that the next environment of this manager gets.

    The number is the place of the environment in the list of the machine, so
    it is given out of the numbers 1 to 99. A number that was given up when
    its environment was deleted is used again, so the numbers of a machine
    that lost environments stay without a hole.
    """
    if connection is None:
        with db() as own:
            return next_worker_id(own)
    if environment_count(connection) >= ENVIRONMENT_LIMIT:
        raise EnvironmentLimitReached(environment_limit_message())
    used = worker_slots_in_use(connection)
    number = first_free_slot(used)
    if not number:
        raise EnvironmentLimitReached(environment_limit_message())
    return number


def normalize_geo(value):
    """Keep the position of the proxy address in the shape the kernel reads.

    The position is read from the exit address of the proxy, so it belongs
    to the environment and not to the computer the manager runs on. A value
    that cannot be used is dropped instead of reaching the browser.
    """
    if not isinstance(value, dict):
        return {}
    try:
        latitude = round(float(value.get('latitude')), 4)
        longitude = round(float(value.get('longitude')), 4)
    except (TypeError, ValueError):
        return {}
    if not (-90.0 <= latitude <= 90.0) or not (-180.0 <= longitude <= 180.0):
        return {}
    place = {'latitude': latitude, 'longitude': longitude}
    try:
        accuracy = int(float(value.get('accuracy')))
    except (TypeError, ValueError):
        accuracy = 50
    place['accuracy'] = max(1, min(accuracy, 10000))
    timezone = str(value.get('timezone') or '').strip()
    if timezone:
        try:
            ZoneInfo(timezone)
        except Exception:
            timezone = ''
        if timezone:
            place['timezone'] = timezone
    for key in ('ip', 'country', 'country_code', 'city', 'isp'):
        text = str(value.get(key) or '').strip()
        if text:
            place[key] = text[:200]
    return place


def normalize_cookie_domain(value):
    """Bring the domain of a cookie into the form the browser accepts.

    The domain is written the way the user reads it, so a full address such
    as ``https://example.com/path`` is accepted as well and only the host
    of it is kept. A leading dot keeps its meaning, because it is what
    makes a cookie reach every host of a domain.
    """
    text = str(value or '').strip()
    if not text:
        return ''
    if '://' in text:
        text = urlparse(text).hostname or ''
    else:
        text = text.split('/')[0].split('?')[0].split('#')[0]
    text = text.strip().lower()
    if text.startswith('*.'):
        # A wildcard is not a domain the browser knows, but the dot in front
        # of it is what makes a cookie reach every host of the domain.
        text = '.' + text[2:]
    return text[:300]


def cookie_flag(value):
    """Read a flag of a cookie the way the user writes it.

    A flag that arrives as the text of a form field says "false" when it is
    the word false, so the word is read instead of being taken as a truthy
    value.
    """
    if isinstance(value, bool):
        return value
    return str(value or '').strip().lower() in ('true', '1', 'yes', 'on')


def normalize_cookies(value):
    """Bring the cookies of the environment into the shape the kernel reads.

    The server refuses a fingerprint that carries cookies, because they are
    the session of the environment and never leave the client. They are kept
    as text here and written into the file the kernel reads. A text that
    cannot be read is refused instead of reaching the browser.

    A cookie needs a name and a value. Everything else is optional, so a
    flag that the user did not write stays out of the cookie instead of
    being filled with a default: a default of ``sameSite=None`` without a
    secure cookie is a cookie the browser drops again.
    """
    if not value:
        return []
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            value = json.loads(text)
        except ValueError:
            raise ValueError('Cookie 格式无效，请按「查看格式」里的示例填写') from None
    if isinstance(value, dict):
        # The short form of a single cookie is accepted as well.
        value = [value]
    if not isinstance(value, list):
        raise ValueError('Cookie 格式无效，请按「查看格式」里的示例填写')
    cookies = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError('Cookie 格式无效，请按「查看格式」里的示例填写')
        name = str(item.get('name') or '').strip()
        if not name:
            raise ValueError('Cookie 缺少 name')
        cookie = {
            'name': name[:200],
            'value': str(item.get('value') if item.get('value') is not None else '')[:4000],
            'domain': normalize_cookie_domain(item.get('domain')),
            # The path of a cookie has a default in the protocol as well, and
            # the default of that default is the root of the site.
            'path': str(item.get('path') or '/').strip()[:300] or '/',
        }
        for key in ('session', 'httpOnly', 'secure'):
            if key in item:
                cookie[key] = cookie_flag(item.get(key))
        same_site = item.get('sameSite')
        if same_site is not None and str(same_site).strip():
            known = str(same_site).strip().lower()
            if known not in ('none', 'lax', 'strict'):
                known = 'none'
            cookie['sameSite'] = known.capitalize()
        cookies.append(cookie)
    if len(cookies) > 200:
        raise ValueError('Cookie 数量不能超过 200 个')
    return cookies


def safe_cookies(value):
    """The cookies of an environment, or none when the text cannot be read."""
    try:
        return normalize_cookies(value)
    except ValueError:
        return []


def _decrypt_secret(secret):
    """Read a credential that is stored on this machine."""
    text = str(secret or '')
    if not text:
        return ''
    try:
        return crypt(text, True)
    except Exception:
        return ''


def proxy_exit_place(config, password='', preproxy_password=''):
    """Read the position of the exit address of the proxy of an environment.

    The lookup travels through the proxy itself, so the answer describes the
    address the world sees for the environment. A preproxy carries the
    connection to the proxy, so the lookup goes over it as well: a proxy that
    is only reachable over the preproxy would otherwise answer nothing. The
    credential of the proxy is used for the lookup only and is never stored
    by it.
    """
    server = str(config.get('proxy_server') or '').strip()
    if not server:
        return None
    return locate_proxy_exit(
        server,
        str(config.get('proxy_username') or ''),
        str(password or ''),
        preproxy=str(config.get('proxy_preproxy') or ''),
        preproxy_username=str(config.get('proxy_preproxy_username') or ''),
        preproxy_password=str(preproxy_password or ''),
    )


# The language that the form of the manager is filled with. A client that does
# not know the choice sends this language along, because it is what its form
# holds, and it was never chosen by the user.
DEFAULT_LANGUAGE = 'zh-CN,zh,en-US,en'


def stored_language_auto(config):
    """The choice that was saved with the environment.

    An environment that was created before the choice existed follows the
    country, because a language that does not match the exit address tells a
    site that the browser is not what it says it is.
    """
    if isinstance(config, dict) and 'language_auto' in config:
        value = config.get('language_auto')
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() not in ('false', '0', 'no', 'off')
    return True


def language_auto_enabled(raw, old=None):
    """Whether the language of an environment follows the country of its exit.

    A client that knows the choice says what it wants, and that is what
    counts. A client that does not know the choice sends the language of its
    form along, and a form is filled with a language that the user never
    wrote down, so a language that is the same as the one that is saved is
    not a change and the saved choice stays. Only a language that differs
    from the saved one is a language the user wrote down, and then the
    country of the exit address does not take it away.

    A new environment is told by the form of the client. The form of the
    manager is filled with the default of the manager, so a default that is
    sent along is not a choice and the language follows the country.
    """
    if isinstance(raw, dict) and 'language_auto' in raw:
        value = raw.get('language_auto')
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() not in ('false', '0', 'no', 'off')
    if isinstance(raw, dict):
        wanted = str(raw.get('language') or '').strip()
        if wanted:
            saved = str((old or {}).get('language') or '').strip()
            if saved:
                if wanted == saved:
                    # The language was not changed, so the choice that was
                    # saved is the one that counts.
                    return stored_language_auto(old)
                # The user wrote a language down, so the country of the exit
                # address does not take it away.
                return False
            if wanted == DEFAULT_LANGUAGE:
                # The form of the client was not touched, so the language
                # follows the country of the exit address.
                return True
            # A language that was written down is the choice of the user.
            return False
        if isinstance(old, dict):
            # The language was not mentioned, so the choice that was saved is
            # the one that counts.
            return stored_language_auto(old)
    return True


def apply_country_language(config, place=None):
    """Let the language of the environment follow the country of its exit address.

    A site compares the language of the browser with the country it sees the
    address from. An environment that leaves the country through a proxy in
    Tokyo but answers in Chinese tells the site that something is off, so the
    language follows the country of the exit address.

    The user can take the language into their own hands, and then the value
    that was saved is the one that counts. A country that is not known leaves
    the language alone as well, because a language that is made up would tell
    a site something that is not true.
    """
    if not stored_language_auto(config):
        return ''
    if place is None:
        place = config.get('geo')
    if not isinstance(place, dict):
        return ''
    language = language_for_country(
        place.get('country_code') or '', place.get('country') or ''
    )
    if not language:
        return ''
    if str(config.get('language') or '') == language:
        return ''
    config['language'] = language
    return ''


def sync_geo_fields(config, geo):
    """Write the time zone and the language of a known place into the environment.

    The browser and the place of the exit address have to tell the same
    story: the time of the place and the language of the place. A language
    that was typed by hand wins, because the user knows where the environment
    is used, and the choice of the user is written down with it, so the
    language does not start following the country again by itself.

    Whether the language follows the country is decided in one place, when the
    request is read. The request itself is not looked at here, because a
    client that does not know the choice sends the language of its form along
    and a form is not a choice.
    """
    place = geo if isinstance(geo, dict) else {}
    timezone = str(place.get('timezone') or '').strip()
    if timezone:
        config['timezone'] = timezone
    apply_country_language(config, place)
    return ''


def apply_direct_geo(config, old=None, force=False, explicit=None):
    """Fill the position of an environment that leaves the machine itself.

    Without a proxy the browser goes out over the connection of the
    machine, so the public address of the machine is the address the sites
    see. The time zone and the language follow that address, because a
    browser that answers with the time of another place tells a site that
    the machine sits somewhere else.
    """
    explicit = explicit or {}
    previous = old or {}
    old_place = previous.get('geo') or {}
    known = (
        isinstance(old_place, dict)
        and old_place.get('latitude') is not None
        and str(old_place.get('ip') or '').strip()
    )
    if known and not force:
        config['geo'] = normalize_geo(old_place)
        return ''
    try:
        place = locate_direct()
    except Exception as exc:  # noqa: BLE001 - a service of a third party may fail in any way
        # The position of the machine is not known, so the environment keeps
        # the one it has. A save must not fail over a service of a third
        # party.
        return str(exc)
    geo = normalize_geo(place)
    if not geo:
        return '本机出口位置无法使用'
    if str(explicit.get('timezone') or '').strip():
        # A time zone that was picked by hand describes another place, so the
        # position of the machine is not written next to it. The old one is
        # dropped, the way it was before a machine without a proxy.
        config['geo'] = {}
        return ''
    # The position and the time zone describe the same place, so they are
    # written together.
    config['geo'] = geo
    sync_geo_fields(config, geo)
    return ''


def apply_proxy_geo(config, old=None, force=False, explicit=None):
    """Fill the position of the environment from the exit address of its proxy.

    The position belongs to the environment, so it is read through the proxy
    itself and written into the environment together with the time zone of
    that place. A lookup that fails leaves the position that is already
    stored alone, because a save must not fail over the answer of a service
    of a third party. The text of the failure is returned to the caller.
    """
    proxy_server = str(config.get('proxy_server') or '').strip()
    if not proxy_server:
        # Without a proxy the environment leaves the machine itself, so the
        # position of the machine is the position of the environment.
        return apply_direct_geo(config, old=old, force=force, explicit=explicit)
    previous = old or {}
    old_place = previous.get('geo') or {}
    known = (
        isinstance(old_place, dict)
        and old_place.get('latitude') is not None
        and str(old_place.get('ip') or '').strip()
    )
    moved = (
        str(previous.get('proxy_server') or '').strip() != proxy_server
        or str(previous.get('proxy_username') or '')
        != str(config.get('proxy_username') or '')
    )
    if known and not moved and not force:
        config['geo'] = normalize_geo(old_place)
        # The time zone and the language of the environment are the ones of
        # the exit address, so they are kept in step with a position that is
        # known. A time zone that was picked by hand would tell a site that
        # the machine sits somewhere else than the address it sees.
        sync_geo_fields(config, config['geo'])
        return ''
    password = ''
    secret = str(config.get('proxy_secret') or '')
    if secret:
        try:
            password = crypt(secret, True)
        except Exception:
            password = ''
    preproxy_password = ''
    preproxy_secret = str(config.get('proxy_preproxy_secret') or '')
    if preproxy_secret:
        try:
            preproxy_password = crypt(preproxy_secret, True)
        except Exception:
            preproxy_password = ''
    try:
        place = proxy_exit_place(config, password, preproxy_password)
    except Exception as exc:
        return str(exc)
    geo = normalize_geo(place)
    if not geo:
        return '代理返回的位置无法使用'
    config['geo'] = geo
    # The time zone and the language of the environment are the ones of the
    # exit address, so the browser and the site agree on the place.
    sync_geo_fields(config, geo)
    return ''


def refresh_proxy_geo(pid, config):
    """Read the position of the proxy again when the environment opens.

    The mask of the WebRTC address needs the exit address of the proxy, and a
    proxy of a pool may hand out another address every time it is asked, so
    the position is read again on every start and not only when it is
    missing. The time zone of the environment follows the position either
    way, so the browser and the site agree on the time of the place. The new
    position is written into the record of the environment, so the kernel
    reads it from there. A lookup that fails leaves the position that is
    already stored alone, so a start is never lost over the answer of a
    service of a third party.
    """
    if not str(config.get('proxy_server') or '').strip():
        return ''
    error = apply_proxy_geo(config, old=config, force=True)
    if error:
        return error
    with db() as c:
        c.execute('UPDATE profiles SET config=? WHERE id=?', (json.dumps(config), pid))
    return ''


def proxy_locate(body):
    """Look up the exit address of a proxy chain.

    The position is read through the proxy itself, so it belongs to the
    environment and not to this computer. The credential of the proxy is used
    for the lookup only and is never stored by it.
    """
    password = str(body.get('proxy_password') or '')
    preproxy_password = str(body.get('proxy_preproxy_password') or '')
    preproxy = str(body.get('proxy_preproxy') or '')
    preproxy_username = str(body.get('proxy_preproxy_username') or '')
    address = str(body.get('proxy_server') or '')
    username = str(body.get('proxy_username') or '')
    profile_id = str(body.get('profile_id') or '').strip()
    proxy_id = str(body.get('proxy_id') or '').strip()
    if proxy_id:
        # The proxy of the library carries its own chain, so the lookup uses
        # it. The credentials stay on this machine and never travel to the
        # client.
        linked = saved_proxy(proxy_id)
        if linked is not None:
            address = linked['server']
            username = linked['username']
            preproxy = preproxy or linked['preproxy']
            preproxy_username = preproxy_username or linked['preproxy_username']
            password = password or _decrypt_secret(linked['secret'])
            preproxy_password = preproxy_password or _decrypt_secret(
                linked['preproxy_secret']
            )
    if profile_id:
        # An environment that is edited already keeps its credential on this
        # machine, so the lookup uses the saved one when the form does not
        # carry a new password.
        try:
            saved = json.loads(row(profile_id)['config'])
        except Exception:
            saved = {}
        password = password or _decrypt_secret(saved.get('proxy_secret'))
        preproxy_password = preproxy_password or _decrypt_secret(
            saved.get('proxy_preproxy_secret')
        )
        # The preproxy of the environment belongs to it as well, so the
        # saved one is used when the form carries none.
        preproxy = preproxy or str(saved.get('proxy_preproxy') or '')
        preproxy_username = preproxy_username or str(
            saved.get('proxy_preproxy_username') or ''
        )
    place = locate_proxy_exit(
        address,
        username,
        password,
        preproxy=preproxy,
        preproxy_username=preproxy_username,
        preproxy_password=preproxy_password,
    )
    if isinstance(place, dict):
        # The language of the country comes with the position, so the user
        # sees the language the browser answers with before saving.
        place = {
            **place,
            'language': language_for_country(
                place.get('country_code') or '', place.get('country') or ''
            ),
        }
    return place


def proxy_fields(body):
    """The proxy of a request, with the credentials that belong to it.

    The form of the interface carries the address and the name of the user,
    but the password of an environment that is edited stays on this machine,
    so the saved one is used when the form carries none. A proxy of the
    library brings its whole chain with it.

    The library of proxies writes the same fields with their own names, so
    both names are read here and a form of either place works the same way.
    """
    password = str(body.get('proxy_password') or body.get('password') or '')
    preproxy_password = str(
        body.get('proxy_preproxy_password') or body.get('preproxy_password') or ''
    )
    preproxy = str(body.get('proxy_preproxy') or body.get('preproxy') or '')
    preproxy_username = str(
        body.get('proxy_preproxy_username') or body.get('preproxy_username') or ''
    )
    address = str(body.get('proxy_server') or body.get('server') or '')
    username = str(body.get('proxy_username') or body.get('username') or '')
    profile_id = str(body.get('profile_id') or '').strip()
    proxy_id = str(body.get('proxy_id') or '').strip()
    saved_id = str(body.get('saved_proxy_id') or '').strip()
    if proxy_id:
        linked = saved_proxy(proxy_id)
        if linked is not None:
            address = linked['server'] or address
            username = linked['username'] or username
            preproxy = preproxy or linked['preproxy']
            preproxy_username = preproxy_username or linked['preproxy_username']
            password = password or _decrypt_secret(linked['secret'])
            preproxy_password = preproxy_password or _decrypt_secret(
                linked['preproxy_secret']
            )
    if saved_id and not password:
        # A proxy of the library that is being changed keeps the credential
        # that is already stored, so it can be checked without typing the
        # password again. The address of the form is kept, because that is
        # the part that is being changed.
        stored = saved_proxy(saved_id)
        if stored is not None:
            password = _decrypt_secret(stored.get('secret', ''))
            if not preproxy_password:
                preproxy_password = _decrypt_secret(
                    stored.get('preproxy_secret', '')
                )
    if profile_id:
        try:
            saved = json.loads(row(profile_id)['config'])
        except Exception:
            saved = {}
        password = password or _decrypt_secret(saved.get('proxy_secret'))
        preproxy_password = preproxy_password or _decrypt_secret(
            saved.get('proxy_preproxy_secret')
        )
        preproxy = preproxy or str(saved.get('proxy_preproxy') or '')
        preproxy_username = preproxy_username or str(
            saved.get('proxy_preproxy_username') or ''
        )
    return {
        'server': address,
        'username': username,
        'password': password,
        'preproxy': preproxy,
        'preproxy_username': preproxy_username,
        'preproxy_password': preproxy_password,
    }


def proxy_sites():
    """The sites a proxy can be checked with."""
    return {'sites': [dict(item) for item in proxy_config.CHECK_SITES]}


def proxy_parse(body):
    """Read a proxy out of the text the user pasted.

    The providers of proxies hand out their address in many shapes, so the
    user should not have to know which shape it is. One line of text is
    enough.
    """
    try:
        return proxy_config.parse_proxy_text(str(body.get('text') or ''))
    except proxy_config.ProxyTextError as exc:
        raise ValueError(str(exc)) from None


def proxy_refresh(body):
    """Ask the provider of the proxy for a new address of it."""
    fields = proxy_fields(body)
    try:
        return proxy_config.refresh_proxy_ip(
            str(body.get('refresh_url') or ''),
            fields['server'],
            fields['username'],
            fields['password'],
            preproxy=fields['preproxy'],
            preproxy_username=fields['preproxy_username'],
            preproxy_password=fields['preproxy_password'],
        )
    except proxy_config.ProxyTextError as exc:
        raise ValueError(str(exc)) from None
    except Exception as exc:  # noqa: BLE001 - a site of a third party may fail in any way
        raise ValueError(f'刷新失败：{str(exc)[:120]}') from None


def proxy_check(body):
    """Check the proxy of the environment and find the way to it.

    The request travels over the proxy, so the answer belongs to the proxy and
    not to this computer. The way that works is returned with it, so the
    environment can keep that way and the kernel reaches the proxy over it.
    """
    fields = proxy_fields(body)
    try:
        return proxy_config.check_proxy(
            fields['server'],
            fields['username'],
            fields['password'],
            site=str(body.get('site') or 'cip'),
            preproxy=fields['preproxy'],
            preproxy_username=fields['preproxy_username'],
            preproxy_password=fields['preproxy_password'],
        )
    except proxy_config.ProxyTextError as exc:
        raise ValueError(str(exc)) from None
    except Exception as exc:  # noqa: BLE001 - a site of a third party may fail in any way
        raise ValueError(f'代理检测失败：{str(exc)[:120]}') from None


def recent_events(limit=150):
    """Return the latest records of the log of the manager."""
    try:
        limit = max(1, min(int(limit), 2000))
    except (TypeError, ValueError):
        limit = 150
    with db() as c:
        rows = c.execute(
            'SELECT id,time,name,action,detail FROM events ORDER BY id DESC LIMIT ?',
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def validate(raw, old=None):
    defaults = dict(
        name='',
        group='未分组',
        tags='',
        note='',
        fingerprint=uuid.uuid4().hex,
        fingerprint_template_id='',
        fingerprint_generation_mode=FINGERPRINT_GENERATION_DEFAULT,
        platform=host_fingerprint_platform(),
        timezone='Asia/Shanghai',
        language=DEFAULT_LANGUAGE,
        url=DEFAULT_START_URL,
        proxy_server='',
        proxy_username='',
        proxy_secret='',
        proxy_id='',
        proxy_preproxy='',
        proxy_preproxy_username='',
        proxy_preproxy_secret='',
        # The address where the provider of a dynamic proxy hands out a new
        # address of it. It belongs to the environment, because the address of
        # the proxy changes with it.
        proxy_refresh_url='',
        webrtc_mode=WEBRTC_PROXY,
        kernel_version=kernels.current_version(),
    )
    result = {
        k: str(raw.get(k, (old or defaults).get(k, v))).strip()
        for k, v in defaults.items()
        if k not in ('proxy_secret', 'proxy_preproxy_secret')
    }
    if not result['name'] or len(result['name']) > 100:
        raise ValueError('环境名称须为 1–100 个字符')
    if any(len(v) > 4000 for v in result.values()):
        raise ValueError('输入内容过长')
    if not result.get('language'):
        # A language that was not written down keeps the one that is saved,
        # so an empty field does not take the language of the environment
        # away.
        result['language'] = str((old or defaults).get('language') or '').strip()
    # The number of the worker is the order in which the environments of this
    # manager were created. The user does not fill it in, so the number of a
    # stored environment stays and a new one gets the next number.
    result['worker_id'] = normalize_worker_id((old or {}).get('worker_id', ''))
    # The user chooses what the browser answers over WebRTC: the address of
    # the proxy or no address at all.
    webrtc_mode = str(
        raw.get('webrtc_mode', (old or defaults).get('webrtc_mode', WEBRTC_PROXY))
        or WEBRTC_PROXY
    ).strip()
    if webrtc_mode not in WEBRTC_MODES:
        raise ValueError('WebRTC 选项无效')
    result['webrtc_mode'] = webrtc_mode
    cdp_value = raw.get('cdp_anti_detection', cdp_anti_detection_enabled(old or defaults))
    if not isinstance(cdp_value, bool):
        raise ValueError('CDP 反检测开关须为布尔值')
    result['cdp_anti_detection'] = cdp_value
    # An environment can run without a window. The switch belongs to the
    # environment, so an environment that was created before the choice
    # existed keeps its window.
    headless_value = raw.get('headless', (old or defaults).get('headless', False))
    if not isinstance(headless_value, bool):
        raise ValueError('无头模式开关须为布尔值')
    result['headless'] = headless_value
    # The language of the browser follows the country of the exit address
    # unless the user takes it into their own hands. An environment that was
    # created before the choice existed follows the country, because a
    # language that does not match the exit address tells a site that the
    # browser is not what it says it is.
    result['language_auto'] = language_auto_enabled(raw, old)
    if not result['fingerprint'] or result['platform'] not in (
        'windows',
        'macos',
        'linux',
        'android',
    ):
        raise ValueError('指纹种子或操作系统无效')
    # The generator of an environment is the one its fingerprint was built
    # with. An environment that was created before the sampled generator
    # existed keeps the stable one, because that is what built its
    # fingerprint.
    mode = str(raw.get('fingerprint_generation_mode') or '').strip()
    if not mode:
        mode = str((old or {}).get('fingerprint_generation_mode') or '').strip()
    if not mode:
        mode = (
            FINGERPRINT_GENERATION_STABLE if old else FINGERPRINT_GENERATION_DEFAULT
        )
    result['fingerprint_generation_mode'] = mode
    if result['fingerprint_generation_mode'] not in FINGERPRINT_GENERATION_MODES:
        raise ValueError('无效的指纹生成方式')
    try:
        ZoneInfo(result['timezone'])
    except Exception:
        raise ValueError('请输入有效的 IANA 时区，例如 Asia/Shanghai')
    if result['url'] != 'about:blank' and urlparse(result['url']).scheme not in ('http', 'https'):
        raise ValueError('启动网址须为 HTTP、HTTPS 或 about:blank')
    if result['proxy_server']:
        normalize_proxy_server(result['proxy_server'])
    result['group'] = result['group'] or '未分组'
    result['proxy_secret'] = (old or {}).get('proxy_secret', '')
    if 'proxy_password' in raw:
        result['proxy_secret'] = crypt(str(raw['proxy_password']))
    linked = None
    if result['proxy_id']:
        # The environment points at a proxy of the library, so the connection
        # and its credential come from there. The credential never travels
        # through the client.
        linked = saved_proxy(result['proxy_id'])
        if linked is not None:
            result['proxy_server'] = linked['server']
            result['proxy_username'] = linked['username']
            if not str(raw.get('proxy_password') or ''):
                result['proxy_secret'] = linked['secret']
        else:
            # The proxy left the library, so the environment keeps the
            # connection it was given.
            result['proxy_id'] = ''
    if not result['proxy_server']:
        result['proxy_secret'] = ''
        result['proxy_username'] = ''
    # The preproxy is the hop that carries the connection to the proxy of the
    # environment, so it only means something together with that proxy. Its
    # credential stays on this machine, in the same way as the one of the
    # proxy of the environment.
    result['proxy_preproxy_secret'] = (old or {}).get('proxy_preproxy_secret', '')
    if 'proxy_preproxy_password' in raw:
        result['proxy_preproxy_secret'] = crypt(str(raw['proxy_preproxy_password']))
    if linked is not None:
        # The proxy of the library carries its own preproxy, so an environment
        # that points at it inherits the whole chain. Nothing is typed again,
        # and the credential of the hop stays on this machine.
        result['proxy_preproxy'] = linked['preproxy']
        result['proxy_preproxy_username'] = linked['preproxy_username']
        if not str(raw.get('proxy_preproxy_password') or ''):
            result['proxy_preproxy_secret'] = linked['preproxy_secret']
    # The hop is optional, so the environment says whether it uses one. The
    # switch is off by default: an environment that names a hop uses it, and
    # one that was saved before the switch existed keeps the hop it has.
    if 'proxy_preproxy_enabled' in raw:
        result['proxy_preproxy_enabled'] = bool(raw['proxy_preproxy_enabled'])
    elif result['proxy_preproxy']:
        result['proxy_preproxy_enabled'] = True
    else:
        result['proxy_preproxy_enabled'] = bool(
            (old or {}).get('proxy_preproxy_enabled', False)
        )
    if linked is not None and result['proxy_preproxy']:
        # The library brings the hop along, so it is in use.
        result['proxy_preproxy_enabled'] = True
    if not result['proxy_preproxy_enabled']:
        # The hop is not in use, so there is nothing to keep.
        result['proxy_preproxy'] = ''
        result['proxy_preproxy_username'] = ''
        result['proxy_preproxy_secret'] = ''
    if result['proxy_preproxy']:
        normalize_preproxy(result['proxy_preproxy'])
        if not result['proxy_server']:
            raise ValueError('前置代理需要和代理地址一起使用')
    else:
        result['proxy_preproxy_username'] = ''
        result['proxy_preproxy_secret'] = ''
    if old and isinstance(old.get('fingerprint_config'), dict):
        result['fingerprint_config'] = old['fingerprint_config']
    # The position of the proxy address belongs to the environment, so it is
    # kept when the environment is edited.
    place = raw.get('geo')
    if place is None:
        place = (old or {}).get('geo')
    result['geo'] = normalize_geo(place)
    # The cookies are the session of the environment. The server refuses a
    # fingerprint that carries them, so they stay on the client as the text
    # the user typed.
    cookies = raw.get('cookie_text')
    if cookies is None:
        cookies = (old or {}).get('cookie_text')
    text = str(cookies or '').strip()
    if len(text) > 100000:
        raise ValueError('Cookie 内容过长')
    normalize_cookies(text)
    result['cookie_text'] = text
    return result


def normalize_fingerprint_config(value, required=True):
    if (
        isinstance(value, dict)
        and value.get('type') == 'jsonb'
        and isinstance(value.get('value'), str)
    ):
        value = value['value']
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            value = None
    if isinstance(value, dict) and (
        FINGERPRINT_CORE_MODULES.issubset(value) or fingerprint_policy(value)
    ):
        return value
    if required:
        raise ValueError('服务端未返回有效的浏览器指纹配置')
    return None


def fingerprint_config_path(pid):
    return DATA / 'profiles' / pid / 'fingerprint_config.json'


def align_voice_language(fingerprint, languages):
    """Let the default voice of the browser speak the language of the browser.

    The list of voices comes from the device the fingerprint was sampled
    from, so the voice that is marked as the default one is the voice of
    that device. A browser that answers in Japanese but speaks with a
    Chinese voice gives itself away, so the default follows the language of
    the environment. A language that is not in the list leaves the voices
    alone, because a voice that is made up does not exist on a real device.
    """
    voices = fingerprint.get('voices_fp')
    if not isinstance(voices, dict):
        return
    items = voices.get('voices')
    if not isinstance(items, list) or not items:
        return
    wanted = [value.strip().lower() for value in languages if value.strip()]
    if not wanted:
        return
    chosen = None
    for voice in items:
        if not isinstance(voice, dict):
            continue
        lang = str(voice.get('lang') or '').strip().lower()
        if lang == wanted[0]:
            chosen = voice
            break
    if chosen is None:
        for voice in items:
            if not isinstance(voice, dict):
                continue
            lang = str(voice.get('lang') or '').strip().lower()
            if lang and any(lang == value.split('-')[0] for value in wanted):
                chosen = voice
                break
    if chosen is None:
        return
    for voice in items:
        if isinstance(voice, dict):
            voice['default'] = voice is chosen


def write_fingerprint_config(pid, config):
    fingerprint = copy.deepcopy(normalize_fingerprint_config(config.get('fingerprint_config')))
    if fingerprint_policy(fingerprint):
        # A snapshot that was stored before the modules were added still has
        # to reach the kernel with them.
        fingerprint.update(fingerprint_modules_from_policy(fingerprint))
    cdp = fingerprint.get('cdp_fp')
    if not isinstance(cdp, dict):
        cdp = {}
        fingerprint['cdp_fp'] = cdp
    cdp['enabled'] = cdp_anti_detection_enabled(config)
    timezone = str(config.get('timezone') or '').strip()
    if timezone and isinstance(fingerprint.get('timezone_fp'), dict):
        # The time zone of the environment has to reach the kernel as a
        # module, because that is where the browser looks for it.
        fingerprint['timezone_fp'] = {
            **fingerprint['timezone_fp'],
            'enabled': True,
            'timezone': timezone,
        }
    languages = [
        value.strip() for value in str(config.get('language') or '').split(',') if value.strip()
    ]
    if languages:
        # The languages of the environment have to reach the kernel as a
        # module as well. A change of the language after the environment was
        # created has to reach the browser, so the module follows the value
        # that the user saved.
        language_module = fingerprint.get('language_fp')
        if not isinstance(language_module, dict):
            language_module = {}
        fingerprint['language_fp'] = {
            **language_module,
            'enabled': True,
            'languages': languages,
            'accept_language': ','.join(languages),
        }
        # The voice that is the default one has to speak the language of the
        # browser, otherwise the browser contradicts itself.
        align_voice_language(fingerprint, languages)
    place = config.get('geo')
    if isinstance(place, dict) and place.get('latitude') is not None:
        # The kernel reads the position of the browser from this module.
        fingerprint['geolocation_fp'] = {
            'enabled': True,
            'mode': 'custom',
            'latitude': place['latitude'],
            'longitude': place['longitude'],
            'accuracy': place.get('accuracy', 50),
        }
    cookies = safe_cookies(config.get('cookie_text'))
    if cookies:
        # The kernel reads the cookies of the environment from this module.
        fingerprint['cookie_fp'] = {'enabled': True, 'cookies': cookies}
    webrtc = fingerprint.get('webrtc_fp')
    if not isinstance(webrtc, dict):
        webrtc = {}
    exit_ip = str((config.get('geo') or {}).get('ip') or '').strip()
    mode = str(config.get('webrtc_mode') or WEBRTC_PROXY).strip()
    if mode == WEBRTC_HIDE:
        # The user does not want an address at all, so the browser does not
        # answer with one.
        webrtc.update({'enabled': True, 'mode': 'block', 'ip': ''})
    elif exit_ip:
        # The address the browser reports over WebRTC has to be the address
        # of the proxy, so the real address of the machine never reaches a
        # site that asks for it.
        webrtc.update({'enabled': True, 'mode': 'mask', 'ip': exit_ip})
    else:
        # Without a proxy there is no address to show, so the browser does
        # not answer with one at all.
        webrtc.update({'enabled': True, 'mode': 'block', 'ip': ''})
    fingerprint['webrtc_fp'] = webrtc
    path = fingerprint_config_path(pid)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(fingerprint, ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(path)
    return path


def profile_preferences_path(profile_dir):
    """The place where the browser keeps the settings of the profile."""
    return Path(profile_dir) / 'Default' / 'Preferences'


def write_profile_language(profile_dir, language):
    """Write the language of the environment into the settings of the browser.

    The browser asks for the document of a page itself, before the kernel has
    a say in it, so the language of the machine goes out with that request.
    The kernel covers the requests that a page makes for itself, but the
    document is asked for by the browser, and the browser reads the language
    from the settings of the profile. The language of the environment is
    written there, so the first language of the settings is the language of
    the environment and not the language of the machine it runs on.

    The settings belong to the browser, so they are read first and only the
    part that belongs to the language is written back.
    """
    languages = [value.strip() for value in str(language or '').split(',') if value.strip()]
    if not languages:
        return None
    path = profile_preferences_path(profile_dir)
    try:
        settings = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        settings = {}
    if not isinstance(settings, dict):
        settings = {}
    section = settings.get('intl')
    if not isinstance(section, dict):
        section = {}
    value = ','.join(languages)
    section['accept_languages'] = value
    section['selected_languages'] = value
    settings['intl'] = section
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(path)
    return path


def environment_browser_args(pid, config, port):
    args = browser_args(port)
    fingerprint = normalize_fingerprint_config(config.get('fingerprint_config'), required=False)
    if fingerprint:
        args.append(f'--fingerprint-config={write_fingerprint_config(pid, config)}')
    else:
        # Backward compatibility for environments created before server-side generation.
        args.extend(
            [
                f'--fingerprint={config["fingerprint"]}',
                f'--fingerprint-platform={config["platform"]}',
                f'--fingerprint-timezone={config["timezone"]}',
                f'--fingerprint-locale={config["language"].split(",")[0]}',
                f'--accept-lang={config["language"]}',
            ]
        )
    worker_id = normalize_worker_id(config.get('worker_id'))
    if worker_id:
        # The kernel tells the workers of one machine apart with this
        # number. A kernel that does not know the switch yet ignores it, so
        # the number can be written down before the kernel is updated.
        args.append(f'--worker-id={worker_id}')
    if config.get('headless'):
        # A headless environment opens its browser without a window. The
        # kernel keeps every other fingerprint module, so only the window is
        # missing.
        args.append('--headless=new')
    return args


def remove_fingerprint_config(pid):
    path = fingerprint_config_path(pid)
    path.unlink(missing_ok=True)
    path.with_suffix('.tmp').unlink(missing_ok=True)


def apply_reserved_fingerprint(config, reserved):
    if not isinstance(reserved, dict):
        raise ValueError('服务端未返回环境配置')
    fingerprint = normalize_fingerprint_config(reserved.get('fingerprint_config'))
    if fingerprint_policy(fingerprint):
        # A template snapshot carries the time zone and the languages as a
        # policy. The kernel looks for them as modules, so they are moved
        # there before the snapshot reaches the browser.
        fingerprint = {**fingerprint, **fingerprint_modules_from_policy(fingerprint)}
    else:
        # A generated fingerprint is kept as it came, including the extra
        # modules of the sampled generator such as the platform pool. Only
        # the time zone and the languages are added when the server left
        # them out, because that is where the kernel looks for them.
        missing = {
            name: value
            for name, value in fingerprint_modules_from_config(config).items()
            if not isinstance(fingerprint.get(name), dict)
        }
        if missing:
            fingerprint = {**fingerprint, **missing}
    config['fingerprint_config'] = fingerprint
    config['fingerprint_config_schema'] = int(reserved.get('config_schema') or 2)
    generator_version = str(reserved.get('fingerprint_generator_version') or '')
    config['fingerprint_generator_version'] = generator_version
    catalog_version = str(reserved.get('fingerprint_catalog_version') or '')
    if catalog_version:
        config['fingerprint_catalog_version'] = catalog_version
    # The mode is taken from the generator the server actually used, so a
    # sampled environment is never recorded as a stable one.
    mode = str(config.get('fingerprint_generation_mode') or '').strip()
    if generator_version == SAMPLED_GENERATOR_VERSION:
        mode = FINGERPRINT_GENERATION_SAMPLED
    config['fingerprint_generation_mode'] = mode or FINGERPRINT_GENERATION_STABLE
    config['fingerprint_template_id'] = str(
        reserved.get('fingerprint_template_id') or config.get('fingerprint_template_id') or ''
    )
    config['fingerprint'] = str(
        reserved.get('fingerprint_master_seed') or config.get('fingerprint') or ''
    )
    # The master seed is kept under its own name as well, so the record of
    # the environment says which seed the generator used.
    config['fingerprint_master_seed'] = config['fingerprint']
    timezone = fingerprint.get('timezone_fp')
    if isinstance(timezone, dict) and timezone.get('timezone'):
        config['timezone'] = str(timezone['timezone'])
    else:
        # A template snapshot keeps the time zone in the policy of the
        # template, not in a module.
        policy = fingerprint.get('timezone')
        if isinstance(policy, dict) and policy.get('value'):
            config['timezone'] = str(policy['value'])
    languages = fingerprint.get('language_fp')
    if isinstance(languages, dict) and isinstance(languages.get('languages'), list):
        config['language'] = ','.join(str(value) for value in languages['languages'])
    else:
        policy = fingerprint.get('languages')
        if isinstance(policy, dict) and isinstance(policy.get('value'), list):
            config['language'] = ','.join(str(value) for value in policy['value'])
    return config


def fingerprint_needs_rebuild(previous, config):
    """Whether the fingerprint of an environment has to be built again.

    The fingerprint is built from the seed of the environment and from the
    languages that the browser answers with. A new seed is a new identity of
    the browser, and new languages have to change the browser with it, so the
    fingerprint is built again. A rename, a new note or a new proxy does not
    touch the fingerprint.
    """
    for key in ('fingerprint', 'language'):
        if str(previous.get(key) or '') != str(config.get(key) or ''):
            return True
    return False


def rebuild_fingerprint(config, previous):
    """Build the fingerprint of an environment again.

    The build is the one that the creation uses, so the same seed with the
    same settings gives the same fingerprint. A template snapshot carries the
    seed, the time zone and the languages itself, and the kernel builds the
    rest of the fingerprint from it, so such an environment is changed in
    place without asking the service.

    The sampled generator has no second reservation, because a reservation
    belongs to a profile and a profile is reserved once. It has a read-only
    preview instead, and the answer of that preview is the fingerprint that
    the reservation would have given for the same seed. So a new seed gives a
    new identity, and nothing is reserved and no room of the account is used.
    """
    fingerprint = normalize_fingerprint_config(config.get('fingerprint_config'), required=False)
    if fingerprint_policy(fingerprint):
        policy = dict(fingerprint)
        timezone = str(config.get('timezone') or '').strip()
        if timezone:
            policy['timezone'] = {'mode': 'manual', 'value': timezone}
        languages = [
            value.strip() for value in str(config.get('language') or '').split(',') if value.strip()
        ]
        if languages:
            policy['languages'] = {'mode': 'manual', 'value': languages}
        seed = str(config.get('fingerprint') or '').strip()
        if seed:
            policy['seed'] = seed
        config['fingerprint_config'] = {**policy, **fingerprint_modules_from_policy(policy)}
        return config
    language = str(config.get('language') or '').strip()
    timezone = str(config.get('timezone') or '').strip()
    if str(config.get('fingerprint_generation_mode') or '') == FINGERPRINT_GENERATION_SAMPLED:
        config = apply_reserved_fingerprint(config, cloud.fingerprint_preview(config))
    elif str(config.get('platform') or '') == 'windows':
        # The generator of the service knows Windows only. Every other
        # platform keeps the snapshot of its template, which is handled above.
        config = apply_reserved_fingerprint(config, cloud.fingerprint_generate(config))
    else:
        return config
    # The value that the user saved is the one that counts. The answer of the
    # service carries the language of the template when it does not know the
    # one that was asked for, and the browser has to answer with the language
    # of the environment.
    if language:
        config['language'] = language
    if timezone:
        config['timezone'] = timezone
    return config


def fingerprint_templates_payload():
    """Return the template list with a normalized capability block.

    A server that does not know the sampled generator must not make the
    manager offer it, so a missing capability block is answered with the
    stable default.
    """
    payload = cloud.fingerprint_templates()
    if not isinstance(payload, dict):
        raise ValueError('服务端未返回有效的指纹模板列表')
    items = payload.get('items')
    capabilities = payload.get('capabilities')
    if not isinstance(capabilities, dict):
        capabilities = {}
    sampled_v3 = bool(capabilities.get('sampled_fingerprint_generation_v3'))
    sampled_v3_version = str(capabilities.get('sampled_v3_generator_version') or '')
    return {
        'items': items if isinstance(items, list) else [],
        'capabilities': {
            # Keep the manager-facing field names stable while requiring the
            # server's v3 capability and exposing the v3 generator version.
            'sampled_fingerprint_generation': sampled_v3,
            'sampled_generator_version': sampled_v3_version,
            'sampled_catalog_version': str(capabilities.get('sampled_catalog_version') or ''),
            'sampled_fingerprint_generation_v3': sampled_v3,
            'sampled_v3_generator_version': sampled_v3_version,
        },
        # The template of this machine. A new environment starts from it, so
        # the template and the platform of the environment always agree.
        'host_platform': HOST_TEMPLATE_PLATFORM,
        # The system this manager runs on. The wording of the interface
        # follows it, because the way the manager is opened again differs
        # between the systems.
        'host_os': sys.platform,
    }


def mark_interrupted_profiles(now=None):
    """Read the environments whose worker is gone from the heartbeat.

    An environment that the user is closing is never a crash. The worker keeps
    its heartbeat while it closes the browser, so a silence that lasts here
    means the worker is gone and the environment is over. Reporting it as
    interrupted would tell the user that the browser died by itself right
    after the user asked to close it.
    """
    now = time.time() if now is None else float(now)
    with db() as c:
        # The values are written as single quoted strings. SQLite reads a
        # double quoted name as the column of that name, and the table has a
        # column called error and a column called cdp.
        c.execute(
            "UPDATE profiles SET status='stopped',error='',cdp='' WHERE status='stopping' AND heartbeat<?",
            (now - HEARTBEAT_STOP_STALE_SECONDS,),
        )
        c.execute(
            "UPDATE profiles SET status='error',error='浏览器工作进程已中断，请重新启动',cdp=''"
            " WHERE status IN ('starting','running') AND heartbeat<?",
            (now - HEARTBEAT_STALE_SECONDS,),
        )


def listing():
    now = time.time()
    mark_interrupted_profiles(now)
    with db() as c:
        rows = c.execute('SELECT * FROM profiles ORDER BY created DESC').fetchall()
        logs = [dict(r) for r in c.execute('SELECT * FROM events ORDER BY id DESC LIMIT 150')]
    out = []
    for r in rows:
        config = json.loads(r['config'])
        config['cdp_anti_detection'] = cdp_anti_detection_enabled(config)
        # An environment that was created before the choice existed keeps
        # its window.
        config['headless'] = bool(config.get('headless'))
        config['has_password'] = bool(config.pop('proxy_secret', ''))
        # The credential of a preproxy never leaves this machine, so the
        # answer tells only that there is one.
        config['has_preproxy_password'] = bool(config.pop('proxy_preproxy_secret', ''))
        config['tags'] = normalize_profile_text(config.get('tags'))
        # An environment created before the sampled generator existed keeps
        # the stable generator.
        config['fingerprint_generation_mode'] = (
            str(config.get('fingerprint_generation_mode') or '').strip()
            or FINGERPRINT_GENERATION_STABLE
        )
        # The choice of the user for WebRTC. An environment that was created
        # before the choice existed answers with the address of the proxy.
        config['webrtc_mode'] = (
            str(config.get('webrtc_mode') or '').strip() or WEBRTC_PROXY
        )
        # The language follows the country of the exit address unless the
        # user took it into their own hands.
        config['language_auto'] = stored_language_auto(config)
        out.append({**dict(r), **config})
        out[-1].pop('config')
    kernel_state = kernels.state(include_releases=False)
    current_version = kernel_state['current_version']
    current_kernel = next(
        (item for item in kernel_state['installed'] if item['version'] == current_version), None
    )
    return dict(
        profiles=out,
        logs=logs,
        kernel=current_version,
        manager_version=MANAGER_VERSION,
        manager_executable=str(MANAGER_EXECUTABLE),
        manager_pid=os.getpid(),
        shutting_down=SHUTTING_DOWN,
        kernel_available=bool(current_kernel and current_kernel['available']),
        kernel_executable=current_kernel['executable'] if current_kernel else '',
        data_dir=str(DATA),
        api_key_configured=bool(API_KEY),
        api_key_fingerprint=api_key_fingerprint(),
        api_key_auto_on_open=True,
        fingerprint_server_generation=True,
        mcp_available=bool(MCP_TOKEN),
        mcp_url='',
        proxies=saved_proxies(),
        groups=saved_groups(),
        max_environments=ENVIRONMENT_LIMIT,
    )


# ── 代理库与分组 ─────────────────────────────────────────────────────────────


def normalize_proxy_server(value):
    """Check the address of a proxy and return it in one shape.

    The address of a proxy never carries the credential, because the
    credential belongs to its own field. The same rule is used for the
    environment and for the proxy of the library.
    """
    server = str(value or '').strip()
    if not server:
        raise ValueError('请填写代理地址')
    parsed = urlparse(server)
    try:
        port = parsed.port
    except ValueError:
        port = None
    if (
        parsed.scheme not in ('http', 'https', 'socks5', 'socks5h')
        or not parsed.hostname
        or not port
        or parsed.username
        or parsed.password
        or parsed.path not in ('', '/')
    ):
        raise ValueError(
            '代理格式为 http://主机:端口 或 socks5://主机:端口，认证请使用单独字段'
        )
    return server


def normalize_preproxy(value):
    """Check the address of a preproxy and return it in one shape.

    A preproxy carries the connection to the proxy of the environment, so it
    is reached over SOCKS5 or HTTP. The name of the host is resolved by the
    proxy itself, the way curl resolves it with socks5h. The credential never
    travels inside the address, because it belongs to its own field.
    """
    server = str(value or '').strip()
    if not server:
        raise ValueError('请填写前置代理地址')
    parsed = urlparse(server)
    try:
        port = parsed.port
    except ValueError:
        port = None
    if (
        parsed.scheme not in ('http', 'https', 'socks5', 'socks5h')
        or not parsed.hostname
        or not port
        or parsed.username
        or parsed.password
        or parsed.path not in ('', '/')
    ):
        raise ValueError(
            '前置代理格式为 socks5://主机:端口 或 http://主机:端口，认证请使用单独字段'
        )
    return server


def saved_proxies():
    """The proxies of the library, with the number of environments that use them.

    The credential of a proxy never leaves the machine, so the answer tells
    only that there is one.
    """
    usage = {}
    with db() as c:
        rows = c.execute('SELECT * FROM proxies ORDER BY created DESC').fetchall()
        for item in c.execute('SELECT config FROM profiles').fetchall():
            config = json.loads(item['config'])
            linked = str(config.get('proxy_id') or '')
            if linked:
                usage[linked] = usage.get(linked, 0) + 1
    return [
        {
            'id': r['id'],
            'name': r['name'],
            'server': r['server'],
            'username': r['username'],
            'has_password': bool(r['secret']),
            'preproxy': r['preproxy'],
            'preproxy_username': r['preproxy_username'],
            'has_preproxy_password': bool(r['preproxy_secret']),
            # The address where the provider of a dynamic proxy hands out a
            # new address of it. It belongs to the proxy, so a change of it
            # reaches every environment that uses this proxy.
            'refresh_url': r['refresh_url'],
            'created': r['created'],
            'usage': usage.get(r['id'], 0),
        }
        for r in rows
    ]


def saved_proxy(pid):
    """One proxy of the library, with its credential. It stays on the machine."""
    with db() as c:
        r = c.execute('SELECT * FROM proxies WHERE id=?', (str(pid),)).fetchone()
    return dict(r) if r else None


def create_saved_proxy(raw):
    """Save a proxy, so it can be picked again when an environment is created.

    A proxy can carry a preproxy, the hop that leads to it. The whole chain is
    saved with it, so an environment that picks this proxy uses the same chain
    without anything being typed again.
    """
    name = str(raw.get('name') or '').strip()
    if not name or len(name) > 100:
        raise ValueError('代理名称须为 1–100 个字符')
    server = normalize_proxy_server(raw.get('server'))
    username = str(raw.get('username') or '').strip()
    password = str(raw.get('password') or '')
    preproxy, preproxy_username = saved_preproxy_fields(raw, server)
    preproxy_secret = crypt(str(raw.get('preproxy_password') or ''))
    # The address where the provider of a dynamic proxy hands out a new
    # address of it. It belongs to the proxy, so it is saved with it.
    refresh_url = str(raw.get('refresh_url') or '').strip()
    pid = uuid.uuid4().hex
    with db() as c:
        c.execute(
            'INSERT INTO proxies(id,name,server,username,secret,preproxy,preproxy_username,preproxy_secret,refresh_url,created) VALUES(?,?,?,?,?,?,?,?,?,?)',
            (
                pid,
                name,
                server,
                username,
                crypt(password),
                preproxy,
                preproxy_username,
                preproxy_secret,
                refresh_url,
                time.time(),
            ),
        )
    event('代理管理', '新建代理', f'{name} · {server}')
    return {
        'id': pid,
        'name': name,
        'server': server,
        'username': username,
        'has_password': bool(password),
        'preproxy': preproxy,
        'preproxy_username': preproxy_username,
        'has_preproxy_password': bool(preproxy_secret),
        'refresh_url': refresh_url,
        'usage': 0,
    }


def saved_preproxy_fields(raw, server, current=None):
    """Read the address and the user of the preproxy of a proxy of the library.

    The preproxy carries the connection to the proxy, so it only means
    something together with that proxy. An empty field keeps the preproxy that
    is already stored.
    """
    current = current or {}
    value = str(raw.get('preproxy', current.get('preproxy', '')) or '').strip()
    if not value:
        return '', ''
    value = normalize_preproxy(value)
    if not server:
        raise ValueError('前置代理需要和代理地址一起使用')
    username = str(
        raw.get('preproxy_username', current.get('preproxy_username', '')) or ''
    ).strip()
    return value, username


def update_saved_proxy(pid, raw):
    """Change a proxy of the library. The credential is only replaced when a new one is given."""
    current = saved_proxy(pid)
    if current is None:
        raise ValueError('代理不存在')
    name = str(raw.get('name', current['name']) or '').strip()
    if not name or len(name) > 100:
        raise ValueError('代理名称须为 1–100 个字符')
    server = normalize_proxy_server(raw.get('server', current['server']))
    username = str(raw.get('username', current['username']) or '').strip()
    secret = current['secret']
    if str(raw.get('password') or ''):
        secret = crypt(str(raw['password']))
    elif raw.get('clear_password') or not username:
        # A proxy without a user has no credential, and an empty field keeps
        # the credential that is already stored.
        secret = ''
    preproxy, preproxy_username = saved_preproxy_fields(raw, server, current)
    preproxy_secret = current['preproxy_secret']
    if str(raw.get('preproxy_password') or ''):
        preproxy_secret = crypt(str(raw['preproxy_password']))
    elif raw.get('clear_preproxy_password') or not preproxy_username:
        # A preproxy without a user has no credential, and an empty field keeps
        # the credential that is already stored.
        preproxy_secret = ''
    if not preproxy:
        # Without a preproxy there is no hop in front of the proxy, so the
        # credential of the hop has no place any more.
        preproxy_username = ''
        preproxy_secret = ''
    # The address where the provider of a dynamic proxy hands out a new
    # address of it. It belongs to the proxy, so it is saved with it.
    refresh_url = str(
        raw.get('refresh_url', current.get('refresh_url', '')) or ''
    ).strip()
    with db() as c:
        c.execute(
            'UPDATE proxies SET name=?,server=?,username=?,secret=?,preproxy=?,preproxy_username=?,preproxy_secret=?,refresh_url=? WHERE id=?',
            (
                name,
                server,
                username,
                secret,
                preproxy,
                preproxy_username,
                preproxy_secret,
                refresh_url,
                current['id'],
            ),
        )
    event('代理管理', '保存代理', f'{name} · {server}')
    return {
        'id': current['id'],
        'name': name,
        'server': server,
        'username': username,
        'preproxy': preproxy,
        'preproxy_username': preproxy_username,
        'refresh_url': refresh_url,
    }


def delete_saved_proxy(pid):
    """Remove a proxy from the library.

    The environments that used it keep their own connection, so nothing that
    is already running is touched.
    """
    current = saved_proxy(pid)
    if current is None:
        raise ValueError('代理不存在')
    with db() as c:
        c.execute('DELETE FROM proxies WHERE id=?', (current['id'],))
    event('代理管理', '删除代理', f"{current['name']} · {current['server']}")


def delete_all_saved_proxies():
    """Remove every proxy of the library at once.

    The environments that used them keep their own connection, so nothing that
    is already running is touched.
    """
    with db() as c:
        count = c.execute('SELECT COUNT(*) FROM proxies').fetchone()[0]
        c.execute('DELETE FROM proxies')
    event('代理管理', '删除全部代理', f"{count} 条")
    return {'ok': True, 'deleted': count}


def saved_groups():
    """The groups of the list, with the number of environments in them."""
    usage = {}
    with db() as c:
        rows = c.execute('SELECT * FROM profile_groups ORDER BY created').fetchall()
        for item in c.execute('SELECT config FROM profiles').fetchall():
            config = json.loads(item['config'])
            name = str(config.get('group') or '').strip()
            if name:
                usage[name] = usage.get(name, 0) + 1
    return [
        {
            'id': r['id'],
            'name': r['name'],
            'created': r['created'],
            'usage': usage.get(r['name'], 0),
        }
        for r in rows
    ]


def ensure_group(name):
    """Add a group to the list of the groups, when it is not there yet.

    A group that is written by hand in the form of an environment belongs to
    the list as well, so the list never loses a group that is in use.
    """
    group_name = str(name or '').strip()
    if not group_name:
        return ''
    with db() as c:
        c.execute(
            'INSERT OR IGNORE INTO profile_groups(id,name,created) VALUES(?,?,?)',
            (uuid.uuid4().hex, group_name, time.time()),
        )
    return group_name


def create_saved_group(raw):
    """Create a group, so an environment can be put into it right away."""
    name = str(raw.get('name') or '').strip()
    if not name or len(name) > 100:
        raise ValueError('分组名称须为 1–100 个字符')
    with db() as c:
        if c.execute('SELECT id FROM profile_groups WHERE name=?', (name,)).fetchone():
            raise ValueError('同名分组已存在')
        gid = uuid.uuid4().hex
        c.execute(
            'INSERT INTO profile_groups(id,name,created) VALUES(?,?,?)', (gid, name, time.time())
        )
    event('分组管理', '创建分组', name)
    return {'id': gid, 'name': name, 'usage': 0}


def update_saved_group(gid, raw):
    """Rename a group. The environments follow it, because they keep its name."""
    name = str(raw.get('name') or '').strip()
    if not name or len(name) > 100:
        raise ValueError('分组名称须为 1–100 个字符')
    with db() as c:
        current = c.execute('SELECT * FROM profile_groups WHERE id=?', (str(gid),)).fetchone()
        if current is None:
            raise ValueError('分组不存在')
        old_name = current['name']
        if name != old_name:
            if c.execute('SELECT id FROM profile_groups WHERE name=?', (name,)).fetchone():
                raise ValueError('同名分组已存在')
            for item in c.execute('SELECT id,config FROM profiles').fetchall():
                config = json.loads(item['config'])
                if str(config.get('group') or '').strip() == old_name:
                    config['group'] = name
                    c.execute(
                        'UPDATE profiles SET config=? WHERE id=?',
                        (json.dumps(config), item['id']),
                    )
            c.execute('UPDATE profile_groups SET name=? WHERE id=?', (name, current['id']))
    event('分组管理', '重命名分组', f'{old_name} → {name}')
    return {'id': current['id'], 'name': name}


def delete_saved_group(gid):
    """Remove a group from the list. A group with environments in it stays."""
    with db() as c:
        current = c.execute('SELECT * FROM profile_groups WHERE id=?', (str(gid),)).fetchone()
        if current is None:
            raise ValueError('分组不存在')
        name = current['name']
        used = 0
        for item in c.execute('SELECT config FROM profiles').fetchall():
            config = json.loads(item['config'])
            if str(config.get('group') or '').strip() == name:
                used += 1
        if used:
            raise ValueError(f'该分组下还有 {used} 个环境，请先把这些环境移到其它分组')
        c.execute('DELETE FROM profile_groups WHERE id=?', (current['id'],))
    event('分组管理', '删除分组', name)


def resolve_fingerprint_template(config):
    """Choose the template of the platform when the user named none.

    The service knows one template for Windows, one for Linux and one for
    Android, but two for macOS, because the architecture of the machine
    decides which one belongs to it. The template that matches the platform
    and the architecture of the machine is chosen here, so a user who asks
    for a platform does not have to know the identifier of its template.
    """
    if str(config.get('fingerprint_template_id') or '').strip():
        return config
    platform_name = str(config.get('platform') or '').strip().lower()
    if not platform_name:
        return config
    wanted = platform_name
    if platform_name == 'macos':
        # The M series is the Mac that most of the people own, so a machine
        # of Linux claims one of those. A machine of macOS claims the Mac of
        # its own architecture, because the kernel reads the architecture of
        # the machine it runs on.
        if IS_MACOS and host_architecture() != 'arm64':
            wanted = 'macos-intel'
        else:
            wanted = 'macos-arm64'
    try:
        payload = fingerprint_templates_payload()
    except Exception:  # noqa: BLE001 - the templates of the cloud may be missing
        return config
    for item in payload.get('items') or []:
        if not isinstance(item, dict):
            continue
        if str(item.get('platform') or '').strip().lower() != wanted:
            continue
        if not item.get('enabled', True):
            continue
        identifier = str(item.get('id') or '').strip()
        if identifier:
            config['fingerprint_template_id'] = identifier
            return config
    return config


def create_profile(raw):
    """Create a profile through the same reservation workflow as the manager UI."""
    cfg = validate(raw)
    # The template of the platform is chosen here, because the reservation
    # below asks the service for the fingerprint of that template.
    cfg = resolve_fingerprint_template(cfg)
    # The group of an environment belongs to the list of the groups, so a
    # group that is written by hand is not lost.
    ensure_group(cfg['group'])
    # The machine holds a limited number of environments. The room is checked
    # before the environment is reserved in the cloud, so a full machine does
    # not leave a reservation behind.
    with db() as c:
        if environment_count(c) >= ENVIRONMENT_LIMIT:
            raise EnvironmentLimitReached(environment_limit_message())
    pid = uuid.uuid4().hex
    inserted = False
    has_proxy = bool(str(cfg.get('proxy_server') or '').strip())
    # The position of the environment is read before the reservation, because
    # the reservation carries the time zone and the languages of the
    # environment to the service, and the fingerprint is generated for that
    # place. The exit address of a proxy is read the same way as the address
    # of the machine: it is the address the sites see. A bulk import asks for
    # no lookup, because it would ask the services of the internet once for
    # every environment of the file.
    geo_error = ''
    if raw.get('auto_geo', True):
        if has_proxy:
            geo_error = apply_proxy_geo(cfg, explicit=raw)
        else:
            geo_error = apply_direct_geo(cfg, explicit=raw)
    reserved = cloud.profile_reserve(pid, cfg, cfg['kernel_version'])
    cfg = apply_reserved_fingerprint(cfg, reserved)
    if raw.get('auto_geo', True) and has_proxy and geo_error:
        # The position is read again after the reservation, because the
        # template of the reservation can carry a time zone of its own.
        # It is only read again when the first reading did not work, because
        # the position of one proxy is the position of the next reading too,
        # and asking the services of the internet again only makes the
        # creation of the environment slower.
        geo_error = apply_proxy_geo(cfg, explicit=raw)
    # The answer of the service carries the language and the time zone it
    # built the fingerprint for. The language of the environment is the one
    # of the country of its exit address, so it is written again.
    apply_country_language(cfg)
    try:
        with db() as c:
            # The number of the worker is the place of the environment in the
            # list of this machine. It is read inside the write, so two
            # environments that are created at the same moment do not get the
            # same number.
            cfg['worker_id'] = next_worker_id(c)
            c.execute(
                'INSERT INTO profiles(id,config,created) VALUES(?,?,?)',
                (pid, json.dumps(cfg), time.time()),
            )
        inserted = True
        write_fingerprint_config(pid, cfg)
        cloud.profile_confirm(pid)
    except Exception:
        if inserted:
            with db() as c:
                c.execute('DELETE FROM profiles WHERE id=?', (pid,))
        remove_fingerprint_config(pid)
        try:
            cloud.profile_cancel(pid)
        except Exception:
            pass
        raise
    event(cfg['name'], '创建环境')
    analytics_hook = globals().get('record_manager_event')
    if analytics_hook:
        analytics_hook('PROFILE_CREATE')
    return {
        'id': pid,
        'name': cfg['name'],
        'status': 'stopped',
        'worker_id': cfg.get('worker_id') or 0,
        'geo': cfg.get('geo') or {},
        'geo_error': geo_error,
    }


def wait_for_profile(pid, wanted, timeout=45):
    """Wait for a worker state transition without exposing its CDP endpoint."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = row(pid)
        if current['status'] in wanted:
            return current
        if current['status'] == 'error':
            raise ValueError(current['error'] or '环境启动失败')
        time.sleep(0.2)
    raise ValueError('等待环境状态变化超时')


def normalize_profile_text(value):
    """Keep a profile text field renderable when a stored row holds another type.

    Older or hand-edited rows can hold a list where the API contract is a
    string. The manager must still start, so the value is coerced here instead
    of crashing the interface.
    """
    if value is None:
        return ''
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple, set)):
        return ','.join(str(item) for item in value)
    return str(value)


def public_profile(profile):
    """Return data safe for an AI client; CDP and proxy credentials stay local."""
    return {
        'id': profile['id'],
        'name': profile['name'],
        'group': profile['group'],
        'tags': normalize_profile_text(profile.get('tags')),
        'note': profile['note'],
        'platform': profile['platform'],
        'timezone': profile['timezone'],
        'language': profile['language'],
        'url': profile['url'],
        'fingerprint_generation_mode': profile.get(
            'fingerprint_generation_mode', FINGERPRINT_GENERATION_STABLE
        ),
        'cdp_anti_detection': cdp_anti_detection_enabled(profile),
        'headless': bool(profile.get('headless')),
        'language_auto': stored_language_auto(profile),
        'proxy_configured': bool(profile.get('proxy_server')),
        'status': profile['status'],
        'last_open': profile['last_open'],
        'error': profile['error'],
        'kernel_version': profile.get('kernel_version', FALLBACK_KERNEL_VERSION),
    }


def mcp_log(pid, action_name, detail=''):
    try:
        cfg = json.loads(row(pid)['config'])
        event(cfg['name'], f'AI MCP：{action_name}', detail)
    except Exception:
        pass


def prepare_kernel_update(pid, version, selected_asset):
    """Offer installation or repair, then wait for the exact package the user chose."""
    waiting_job = PENDING_KERNEL_LAUNCHES.get(pid)
    if waiting_job:
        job = kernels.job(waiting_job)
        if job['status'] not in ('completed', 'failed'):
            return {'kernel_update_started': True, 'kernel_job_id': waiting_job}
        PENDING_KERNEL_LAUNCHES.pop(pid, None)

    version = version or kernels.current_version()
    needs_install = not kernels.has_version(version)
    release = (
        kernels.release_to_install(version)
        if needs_install
        else kernels.pending_repair(version, refresh=selected_asset is not None)
    )
    if not release:
        if selected_asset is None:
            return None
        state = kernels.state(include_releases=False)
        if any(
            entry['version'] == version
            and entry.get('asset_id') == selected_asset
            and entry['available']
            for entry in state['installed']
        ):
            return None
        raise ValueError('内核更新已不可用，请继续使用当前内核或重新检查')
    if selected_asset != release['id']:
        offer = {
            'asset_id': release['id'],
            'version': release['version'],
            'filename': release['filename'],
        }
        if needs_install:
            offer['kind'] = 'install'
        return {'kernel_update': offer}

    with db() as c:
        occupied = any(
            (json.loads(profile['config']).get('kernel_version') or FALLBACK_KERNEL_VERSION)
            == version
            for profile in c.execute(
                "SELECT config FROM profiles WHERE status IN ('starting','running','stopping')"
            )
        )
    if occupied:
        raise ValueError('内核正在使用，请先关闭使用该版本的环境后再更新')
    job = kernels.start_download(selected_asset)
    if job['asset_id'] != selected_asset:
        raise ValueError('同版本的其他内核包正在下载，请完成后再试')
    if job['status'] == 'completed':
        return None
    if job['status'] == 'failed':
        raise ValueError(job['error'] or '内核安装失败')
    PENDING_KERNEL_LAUNCHES[pid] = job['id']
    return {'kernel_update_started': True, 'kernel_job_id': job['id']}


def resume_kernel_launch(job_id):
    """Resolve each launch waiting for this download when the job ends."""
    with LIFECYCLE_LOCK, cloud.lock:
        if SHUTTING_DOWN:
            return
        job = kernels.job(job_id)
        if job['status'] not in ('completed', 'failed'):
            return
        for pid, waiting_job in list(PENDING_KERNEL_LAUNCHES.items()):
            if waiting_job != job_id:
                continue
            PENDING_KERNEL_LAUNCHES.pop(pid, None)
            if job['status'] == 'failed':
                reason = job.get('error') or '未知错误'
                with db() as c:
                    c.execute(
                        "UPDATE profiles SET status='error',error=?,cdp='' WHERE id=?",
                        (f'内核 {job["version"]} 安装失败：{reason}', pid),
                    )
                continue
            try:
                action(pid, 'start', {})
            except Exception as exc:
                log_worker_failure(pid, 'kernel_update_resume', exc)
                with db() as c:
                    c.execute(
                        "UPDATE profiles SET status='error',error=? WHERE id=?",
                        (f'内核已安装，但环境未能自动打开：{exc}', pid),
                    )


def action(pid, op, body, *, open_url=None, open_headless=False):
    r = row(pid)
    cfg = json.loads(r['config'])
    extra = {}
    if op == 'start':
        # Only the local CLI passes one-time options. Keep them out of the
        # manager API request body and out of all persisted profile updates.
        one_time = open_url is not None or open_headless
        if r['status'] in ACTIVE:
            return {'ok': False, 'already_active': True} if one_time else {'ok': True}
        selected_asset = body.get('kernel_update_asset_id')
        if selected_asset is not None:
            if not isinstance(selected_asset, str) or not selected_asset.strip():
                raise ValueError('内核安装包标识无效')
            selected_asset = selected_asset.strip()
        checking_update = selected_asset is not None or body.get('check_kernel_update') is True
        if checking_update:
            cloud.check_launch()
            decision = prepare_kernel_update(pid, cfg.get('kernel_version'), selected_asset)
            if decision is not None:
                return decision
        PENDING_KERNEL_LAUNCHES.pop(pid, None)
        rotated_worker_log = rotate_worker_log()
        # The kernel writes its own log and keeps its own file position in it.
        # The file is therefore rotated before the kernel opens it, so the log
        # of one environment does not grow into the next one.
        rotate_kernel_log()
        preflight_stage = 'start_requested'
        append_worker_diagnostic(
            'browser_start_requested',
            pid=pid,
            stage=preflight_stage,
            manager_pid=os.getpid(),
            manager_version=MANAGER_VERSION,
            kernel_version=cfg.get('kernel_version') or FALLBACK_KERNEL_VERSION,
            proxy_configured=bool(cfg.get('proxy_server')),
            fingerprint_configured=bool(
                normalize_fingerprint_config(cfg.get('fingerprint_config'), required=False)
            ),
            log_rotated=rotated_worker_log,
        )
        try:
            preflight_stage = 'checking_cloud_authorization'
            if not checking_update:
                cloud.check_launch()
            preflight_stage = 'loading_browser_api_key'
            launch_api_key = normalize_api_key(API_KEY or cloud.browser_api_key())
            preflight_stage = 'registering_cloud_instance'
            cloud.instance(pid, 'launch')
            preflight_stage = 'detecting_proxy_route'
            # The hop in front of the proxy is worked out when the environment
            # does not name one, so the user does not have to know that the
            # proxy of the provider sits behind the proxy of the machine.
            proxy_secret = ''
            if cfg.get('proxy_server'):
                proxy_secret = crypt(str(cfg.get('proxy_secret') or ''), True)
            cfg, route_note = auto_preproxy(pid, cfg, proxy_secret)
            if route_note:
                append_worker_diagnostic(
                    'browser_proxy_route_detected',
                    pid=pid,
                    stage=preflight_stage,
                    note=route_note,
                )
                event(cfg.get('name', pid), '代理连接', route_note)
            preflight_stage = 'checking_proxy_location'
            # The mask of the WebRTC address needs the exit address of the
            # proxy, and a pool may hand out another address every time it is
            # asked, so the position is read again on every start.
            location_error = refresh_proxy_geo(pid, cfg)
            if location_error:
                append_worker_diagnostic(
                    'browser_proxy_location_failed',
                    level='WARNING',
                    pid=pid,
                    stage=preflight_stage,
                    error=location_error,
                )
            preflight_stage = 'resolving_kernel'
            kernel = kernels.resolve(cfg.get('kernel_version'))
            preflight_stage = 'updating_profile_status'
            with db() as c:
                changed = c.execute(
                    "UPDATE profiles SET status='starting',heartbeat=?,error='',cdp='',last_open=?"
                    " WHERE id=? AND status NOT IN ('starting','running','stopping')",
                    (time.time(), time.time(), pid),
                ).rowcount
            if not changed:
                append_worker_diagnostic(
                    'browser_start_skipped',
                    pid=pid,
                    stage=preflight_stage,
                    reason='profile_already_active',
                )
                return {'ok': False, 'already_active': True} if one_time else {'ok': True}
            worker_env = dict(
                os.environ,
                R0_API_KEY=launch_api_key,
                _R0_OPEN_URL=open_url or '',
                _R0_OPEN_HEADLESS='1' if open_headless else '',
            )
            preflight_stage = 'spawning_worker'
            # The worker keeps this stream for its whole life, and the stream
            # keeps its own file position. It therefore goes to the native log
            # of the kernel, so the structured log of the manager holds the
            # records alone and nothing can overwrite them.
            with open(DATA / 'kernel.log', 'ab') as log:
                if FROZEN:
                    worker_command = [sys.executable, '--worker', pid]
                elif __package__ == 'r0browser_manager':
                    # Native extensions cannot be executed as Python scripts.
                    worker_command = [sys.executable, '-m', 'r0browser', '--worker', pid]
                else:
                    worker_command = [sys.executable, str(Path(__file__).resolve()), '--worker', pid]
                process = subprocess.Popen(
                    worker_command,
                    cwd=ROOT if FROZEN else DATA,
                    stdout=log,
                    stderr=log,
                    env=worker_env,
                    **background_kwargs(),
                )
            append_worker_diagnostic(
                'browser_worker_spawned',
                pid=pid,
                stage='worker_spawned',
                worker_pid=process.pid,
                cwd=str(ROOT),
                executable=str(worker_command[0]),
                frozen=FROZEN,
                api_key_configured=bool(launch_api_key),
                kernel_executable=kernel.get('executable', ''),
            )
            # The window of the manager stays while the environment runs. The
            # browser of the environment opens in front of it on its own.
            threading.Thread(
                target=prepare_manager_ui_for_environment,
                args=(pid, SERVER_PORT),
                daemon=True,
            ).start()
        except Exception as exc:
            log_worker_failure(pid, f'preflight:{preflight_stage}', exc)
            if preflight_stage in ('updating_profile_status', 'spawning_worker'):
                with db() as c:
                    c.execute(
                        "UPDATE profiles SET status='error',error='无法启动工作进程' WHERE id=?",
                        (pid,),
                    )
            analytics_hook = globals().get('record_manager_event')
            if analytics_hook:
                analytics_hook('PROFILE_START_FAILED', {'stage': preflight_stage[:80]})
            raise
        event(cfg['name'], '启动环境')
        analytics_hook = globals().get('record_manager_event')
        if analytics_hook:
            analytics_hook('PROFILE_START')
    elif op == 'stop':
        PENDING_KERNEL_LAUNCHES.pop(pid, None)
        append_worker_diagnostic(
            'browser_stop_requested', pid=pid, stage='stop_requested', manager_pid=os.getpid()
        )
        with db() as c:
            c.execute(
                "UPDATE profiles SET status='stopping' WHERE id=? AND status IN ('starting','running')",
                (pid,),
            )
    elif op == 'copy':
        cfg['name'] = cfg['name'][:90] + ' · 副本'
        cfg['fingerprint'] = uuid.uuid4().hex
        # The copy is an environment of its own, so it gets a number of its
        # own instead of the number of the environment it was copied from.
        with db() as c:
            if environment_count(c) >= ENVIRONMENT_LIMIT:
                raise EnvironmentLimitReached(environment_limit_message())
        new = uuid.uuid4().hex
        inserted = False
        reserved = cloud.profile_reserve(
            new, cfg, cfg.get('kernel_version') or kernels.current_version()
        )
        cfg = apply_reserved_fingerprint(cfg, reserved)
        try:
            with db() as c:
                cfg['worker_id'] = next_worker_id(c)
                c.execute(
                    'INSERT INTO profiles(id,config,created) VALUES(?,?,?)',
                    (new, json.dumps(cfg), time.time()),
                )
            inserted = True
            write_fingerprint_config(new, cfg)
            cloud.profile_confirm(new)
        except Exception:
            if inserted:
                with db() as c:
                    c.execute('DELETE FROM profiles WHERE id=?', (new,))
            remove_fingerprint_config(new)
            try:
                cloud.profile_cancel(new)
            except Exception:
                pass
            raise
        event(cfg['name'], '复制配置', '使用新指纹和空白用户目录')
    elif op in ('edit', 'delete'):
        if r['status'] in ACTIVE:
            raise ValueError('请先关闭环境，再进行编辑或删除')
        if op == 'edit':
            # The fingerprint is built before the write, because a build that
            # fails must not leave the environment half saved.
            previous = cfg
            cfg = validate(body, cfg)
            ensure_group(cfg['group'])
            # A metadata-only edit must work without a network connection.
            # An explicit auto_geo flag still requests the normal refresh.
            geo_error = ''
            if body.get('auto_geo', True) and not body.keys() <= {'name', 'group', 'tags', 'note'}:
                geo_error = apply_proxy_geo(cfg, old=previous, explicit=body)
            if fingerprint_needs_rebuild(previous, cfg):
                # The user changed the seed or the languages of the
                # environment, so the fingerprint is built again. Without it
                # the change would stay in the record and never reach the
                # browser.
                cfg = rebuild_fingerprint(cfg, previous)
                write_fingerprint_config(pid, cfg)
        with db() as c:
            if op == 'edit':
                extra = {'geo': cfg.get('geo') or {}, 'geo_error': geo_error}
                changed = c.execute(
                    "UPDATE profiles SET config=? WHERE id=? AND status NOT IN ('starting','running','stopping')",
                    (json.dumps(cfg), pid),
                ).rowcount
            else:
                cloud.instance(pid, 'release')
                changed = c.execute(
                    "DELETE FROM profiles WHERE id=? AND status NOT IN ('starting','running','stopping')",
                    (pid,),
                ).rowcount
            if not changed:
                raise ValueError('环境状态已变化，请刷新后再操作')
        PENDING_KERNEL_LAUNCHES.pop(pid, None)
        event(
            cfg['name'],
            '保存配置' if op == 'edit' else '删除环境',
            '' if op == 'edit' else '浏览器数据目录保留在磁盘',
        )
    elif op == 'prioritize':
        cloud.instance(pid, 'prioritize')
    else:
        raise ValueError('未知操作')
    return {'ok': True, **extra}


def reserve_instance(pid):
    # Register legacy local profiles before allocating a new slot.
    with db() as c:
        existing = [r['id'] for r in c.execute('SELECT id FROM profiles ORDER BY created')]
    for old in existing:
        cloud.instance(old, 'reserve')
    cloud.instance(pid, 'reserve')


# ── 导出环境配置 ─────────────────────────────────────────────────────────────


def export_folder():
    """The folder an export is written to.

    The manager always runs as the logged in user, so the downloads folder
    of that user is where a file the user goes looking for belongs. When it
    cannot be written, the data directory of the manager is the fallback.
    """
    for folder in (Path.home() / 'Downloads', DATA):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            return folder
        except OSError:
            continue
    raise ValueError('没有可写入的导出目录')


def export_file(folder):
    """A file name in the folder that does not overwrite an earlier export."""
    name = 'r0browser-environments.json'
    path = folder / name
    index = 2
    while path.exists():
        path = folder / f'r0browser-environments-{index}.json'
        index += 1
    return path


def export_profiles(ids=None):
    """Write the configurations of the environments into a file.

    The interface of the manager runs inside a web view on macOS, and a
    download started by the page cannot be saved there. Writing the file
    from the service keeps the export working on every platform.

    The file holds the same fields the manager shows, without the password
    of the proxy and without the cookies of the environment.
    """
    wanted = {str(item) for item in (ids or []) if str(item)}
    with db() as c:
        rows = c.execute('SELECT id,config FROM profiles ORDER BY created').fetchall()
    items = []
    for pid, raw in rows:
        if wanted and pid not in wanted:
            continue
        cfg = json.loads(raw)
        place = cfg.get('geo')
        items.append({
            'name': cfg.get('name', ''),
            'group': cfg.get('group', ''),
            'tags': cfg.get('tags', ''),
            'note': cfg.get('note', ''),
            'fingerprint': cfg.get('fingerprint', ''),
            # The template and the generator decide the identity of an
            # environment, so an export carries both of them.
            'fingerprint_template_id': cfg.get('fingerprint_template_id', ''),
            'fingerprint_generation_mode': (
                str(cfg.get('fingerprint_generation_mode') or '').strip()
                or FINGERPRINT_GENERATION_STABLE
            ),
            'platform': cfg.get('platform', 'windows'),
            'timezone': cfg.get('timezone', 'Asia/Shanghai'),
            'language': cfg.get('language', DEFAULT_LANGUAGE),
            'url': cfg.get('url', DEFAULT_START_URL),
            'cdp_anti_detection': cdp_anti_detection_enabled(cfg),
            'headless': bool(cfg.get('headless')),
            'proxy_server': cfg.get('proxy_server', ''),
            'proxy_username': cfg.get('proxy_username', ''),
            'proxy_preproxy': cfg.get('proxy_preproxy', ''),
            'proxy_preproxy_username': cfg.get('proxy_preproxy_username', ''),
            # The hop is optional, so the export says whether it is in use.
            'proxy_preproxy_enabled': bool(
                cfg.get('proxy_preproxy_enabled', cfg.get('proxy_preproxy', ''))
            ),
            # The position of the proxy address belongs to the environment,
            # so an export carries it as well.
            'geo': place if isinstance(place, dict) and place.get('latitude') is not None
            else None,
        })
    folder = export_folder()
    path = export_file(folder)
    path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'ok': True, 'path': str(path), 'count': len(items)}


# ── Manager-local MCP ───────────────────────────────────────────────────────
# This is intentionally a small, stateless Streamable HTTP MCP implementation.
# Browser state belongs to an explicit, short-lived `session_id`, never to a
# global "current browser" connection. That keeps parallel profiles isolated.


def _tool(name, description, properties=None, required=None, *, read_only=False, destructive=False):
    return {
        'name': name,
        'description': description,
        'inputSchema': {
            'type': 'object',
            'properties': properties or {},
            'required': required or [],
            'additionalProperties': False,
        },
        'annotations': {
            'readOnlyHint': read_only,
            'destructiveHint': destructive,
            'idempotentHint': read_only,
            'openWorldHint': name.startswith('browser_'),
        },
    }


_PROFILE_ID = {
    'type': 'string',
    'minLength': 1,
    'maxLength': 64,
    'description': 'Manager profile ID.',
}
_SESSION_ID = {
    'type': 'string',
    'minLength': 24,
    'maxLength': 128,
    'description': 'ID returned by browser_connect.',
}
_TAB_INDEX = {
    'type': 'integer',
    'minimum': 0,
    'description': "Optional zero-based tab index. Defaults to this session's active tab.",
}

MCP_TOOLS = [
    _tool(
        'profile_list',
        'List manager browser profiles and their status. CDP addresses and credentials are never returned.',
        read_only=True,
    ),
    _tool(
        'profile_create',
        'Create a new browser profile through the same fingerprint reservation flow as the manager UI.',
        {
            'name': {'type': 'string', 'minLength': 1, 'maxLength': 100},
            'group': {'type': 'string', 'maxLength': 4000},
            'tags': {'type': 'string', 'maxLength': 4000},
            'note': {'type': 'string', 'maxLength': 4000},
            'fingerprint': {'type': 'string', 'maxLength': 4000},
            'fingerprint_template_id': {'type': 'string', 'maxLength': 4000},
            'fingerprint_generation_mode': {
                'type': 'string',
                'enum': [FINGERPRINT_GENERATION_STABLE, FINGERPRINT_GENERATION_SAMPLED],
                'description': (
                    'Fingerprint generator. sampled-v1 is the default and asks the server '
                    'for the sampled generator. stable keeps the old generator for the '
                    'environments that were created with it.'
                ),
            },
            'platform': {'type': 'string', 'enum': ['windows', 'macos', 'linux', 'android']},
            'timezone': {'type': 'string', 'maxLength': 100},
            'language': {'type': 'string', 'maxLength': 1000},
            'language_auto': {
                'type': 'boolean',
                'description': (
                    'Whether the language follows the country of the exit address. '
                    'True is the default. False keeps the language that was given.'
                ),
            },
            'url': {'type': 'string', 'maxLength': 4000},
            'proxy_server': {'type': 'string', 'maxLength': 4000},
            'proxy_username': {'type': 'string', 'maxLength': 4000},
            'proxy_password': {
                'type': 'string',
                'maxLength': 4000,
                'description': 'Stored locally with Windows DPAPI; never returned.',
            },
            'proxy_preproxy': {
                'type': 'string',
                'maxLength': 4000,
                'description': (
                    'The hop that carries the connection to the proxy of the profile. '
                    'The exit address of the profile stays the one of its proxy.'
                ),
            },
            'proxy_preproxy_username': {'type': 'string', 'maxLength': 4000},
            'proxy_preproxy_password': {
                'type': 'string',
                'maxLength': 4000,
                'description': 'Stored locally with Windows DPAPI; never returned.',
            },
            'cdp_anti_detection': {
                'type': 'boolean',
                'description': 'Enable the cdp_fp anti-detection feature for this profile.',
            },
            'headless': {
                'type': 'boolean',
                'description': 'Run the browser of this profile without a window.',
            },
        },
        ['name'],
        destructive=True,
    ),
    _tool(
        'profile_open',
        'Open an existing profile and wait until its browser is ready.',
        {'profile_id': _PROFILE_ID},
        ['profile_id'],
        destructive=True,
    ),
    _tool(
        'profile_close',
        'Close a running profile gracefully and preserve its browser session.',
        {'profile_id': _PROFILE_ID},
        ['profile_id'],
        destructive=True,
    ),
    _tool(
        'browser_connect',
        'Create a short-lived MCP browser session for one already-running profile. The raw CDP URL remains inside the manager.',
        {'profile_id': _PROFILE_ID},
        ['profile_id'],
    ),
    _tool(
        'browser_navigate',
        'Navigate the session tab to an HTTP(S) URL or about:blank.',
        {
            'session_id': _SESSION_ID,
            'url': {'type': 'string', 'minLength': 1, 'maxLength': 4000},
            'tab_index': _TAB_INDEX,
        },
        ['session_id', 'url'],
    ),
    _tool(
        'browser_snapshot',
        'Read the current URL, title, visible text, and a compact list of interactive page elements.',
        {
            'session_id': _SESSION_ID,
            'tab_index': _TAB_INDEX,
        },
        ['session_id'],
        read_only=True,
    ),
    _tool(
        'browser_click',
        'Click an element by CSS selector or visible text.',
        {
            'session_id': _SESSION_ID,
            'selector': {'type': 'string', 'minLength': 1, 'maxLength': 2000},
            'text': {'type': 'string', 'minLength': 1, 'maxLength': 1000},
            'exact': {'type': 'boolean'},
            'tab_index': _TAB_INDEX,
        },
        ['session_id'],
    ),
    _tool(
        'browser_fill',
        'Fill a field by CSS selector or accessible label.',
        {
            'session_id': _SESSION_ID,
            'selector': {'type': 'string', 'minLength': 1, 'maxLength': 2000},
            'label': {'type': 'string', 'minLength': 1, 'maxLength': 1000},
            'value': {'type': 'string', 'maxLength': 100000},
            'tab_index': _TAB_INDEX,
        },
        ['session_id', 'value'],
    ),
    _tool(
        'browser_select',
        'Select one option in a <select> element.',
        {
            'session_id': _SESSION_ID,
            'selector': {'type': 'string', 'minLength': 1, 'maxLength': 2000},
            'value': {'type': 'string', 'maxLength': 4000},
            'tab_index': _TAB_INDEX,
        },
        ['session_id', 'selector', 'value'],
    ),
    _tool(
        'browser_press_key',
        'Press a keyboard key globally or on a selected element.',
        {
            'session_id': _SESSION_ID,
            'key': {'type': 'string', 'minLength': 1, 'maxLength': 100},
            'selector': {'type': 'string', 'minLength': 1, 'maxLength': 2000},
            'tab_index': _TAB_INDEX,
        },
        ['session_id', 'key'],
    ),
    _tool(
        'browser_extract_text',
        'Extract visible text from the current tab.',
        {
            'session_id': _SESSION_ID,
            'tab_index': _TAB_INDEX,
        },
        ['session_id'],
        read_only=True,
    ),
    _tool(
        'browser_screenshot',
        'Capture the current viewport or a full-page PNG screenshot.',
        {
            'session_id': _SESSION_ID,
            'full_page': {'type': 'boolean'},
            'tab_index': _TAB_INDEX,
        },
        ['session_id'],
        read_only=True,
    ),
    _tool(
        'browser_tabs',
        'List tabs in the connected browser profile.',
        {
            'session_id': _SESSION_ID,
        },
        ['session_id'],
        read_only=True,
    ),
]


def mcp_text(value, is_error=False):
    return {
        'content': [{'type': 'text', 'text': json.dumps(value, ensure_ascii=False, indent=2)}],
        'isError': is_error,
    }


def mcp_string(arguments, name, required=True, limit=4000):
    value = arguments.get(name)
    if value is None and not required:
        return None
    if not isinstance(value, str) or (required and not value.strip()) or len(value) > limit:
        raise ValueError(f'参数 {name} 无效')
    return value.strip() if required else value


def mcp_raw_string(arguments, name, limit=4000):
    """Validate user content without changing its intentional whitespace."""
    value = arguments.get(name)
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f'参数 {name} 无效')
    return value


def mcp_tab_index(arguments):
    value = arguments.get('tab_index')
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError('参数 tab_index 无效')
    return value


def cleanup_mcp_sessions():
    now = time.monotonic()
    with MCP_BROWSER_SESSIONS_LOCK:
        expired = [key for key, value in MCP_BROWSER_SESSIONS.items() if value['expires_at'] <= now]
        for key in expired:
            MCP_BROWSER_SESSIONS.pop(key, None)


def invalidate_mcp_profile_sessions(pid):
    with MCP_BROWSER_SESSIONS_LOCK:
        stale = [key for key, value in MCP_BROWSER_SESSIONS.items() if value['profile_id'] == pid]
        for key in stale:
            MCP_BROWSER_SESSIONS.pop(key, None)


def create_mcp_browser_session(pid):
    current = row(pid)
    if current['status'] != 'running' or not current['cdp']:
        raise ValueError('环境尚未运行；请先调用 profile_open')
    parsed = urlparse(current['cdp'])
    if parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or not parsed.port:
        raise ValueError('环境 CDP 地址无效')
    cleanup_mcp_sessions()
    session_id = secrets.token_urlsafe(24)
    with MCP_BROWSER_SESSIONS_LOCK:
        MCP_BROWSER_SESSIONS[session_id] = {
            'profile_id': pid,
            'cdp': current['cdp'],
            'active_tab': 0,
            'expires_at': time.monotonic() + MCP_BROWSER_SESSION_TTL,
        }
    mcp_log(pid, '已连接环境')
    return {
        'session_id': session_id,
        'profile_id': pid,
        'expires_in_seconds': MCP_BROWSER_SESSION_TTL,
    }


def get_mcp_browser_session(session_id):
    cleanup_mcp_sessions()
    with MCP_BROWSER_SESSIONS_LOCK:
        session = MCP_BROWSER_SESSIONS.get(session_id)
        if not session:
            raise ValueError('AI 浏览器会话不存在或已过期；请重新调用 browser_connect')
        session = dict(session)
    current = row(session['profile_id'])
    if current['status'] != 'running' or current['cdp'] != session['cdp']:
        invalidate_mcp_profile_sessions(session['profile_id'])
        raise ValueError('浏览器环境已关闭或重启；请重新调用 browser_connect')
    return session


def update_mcp_active_tab(session_id, tab_index):
    with MCP_BROWSER_SESSIONS_LOCK:
        if session_id in MCP_BROWSER_SESSIONS:
            MCP_BROWSER_SESSIONS[session_id]['active_tab'] = tab_index
            MCP_BROWSER_SESSIONS[session_id]['expires_at'] = (
                time.monotonic() + MCP_BROWSER_SESSION_TTL
            )


def validate_mcp_url(value):
    if value == 'about:blank':
        return value
    parsed = urlparse(value)
    if (
        parsed.scheme not in ('http', 'https')
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise ValueError('仅允许 HTTP、HTTPS 或 about:blank 地址')
    host = parsed.hostname.lower()
    if host in ('localhost', 'localhost.localdomain') or host.endswith('.local'):
        raise ValueError('AI MCP 默认不允许访问本机或私有网络地址')
    try:
        address = ipaddress.ip_address(host)
        if not address.is_global:
            raise ValueError('AI MCP 默认不允许访问本机或私有网络地址')
    except ValueError as exc:
        if str(exc).startswith('AI MCP'):
            raise
    else:
        return value
    # A hostname can be rebound to a private address even when it does not look
    # local. Resolve what this machine will use and reject known non-global IPs.
    try:
        resolved = {item[4][0] for item in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
    except OSError:
        # Let the browser or a configured proxy report ordinary DNS failures.
        resolved = set()
    for candidate in resolved:
        try:
            if not ipaddress.ip_address(candidate).is_global:
                raise ValueError('AI MCP 默认不允许访问本机或私有网络地址')
        except ValueError as exc:
            if str(exc).startswith('AI MCP'):
                raise
    return value


_PAGE_ELEMENTS_JS = r"""() => {
  const items = []; const seen = new Set();
  const selector = (el) => {
    if (el.id) return '#' + CSS.escape(el.id);
    const name = el.getAttribute('name');
    if (name) return el.tagName.toLowerCase() + '[name="' + CSS.escape(name) + '"]';
    const label = el.getAttribute('aria-label');
    if (label) return el.tagName.toLowerCase() + '[aria-label="' + CSS.escape(label) + '"]';
    return null;
  };
  for (const el of document.querySelectorAll('a[href], button, input, textarea, select, [role=button]')) {
    const box = el.getBoundingClientRect(); if (!box.width && !box.height) continue;
    const item = {tag: el.tagName.toLowerCase(), text: (el.innerText || el.value || el.getAttribute('aria-label') || el.getAttribute('placeholder') || '').trim().slice(0, 160), selector: selector(el), type: el.getAttribute('type') || null};
    const key = JSON.stringify(item); if (seen.has(key)) continue; seen.add(key); items.push(item);
    if (items.length >= 120) break;
  }
  return items;
}"""


async def with_mcp_page(session_id, tab_index, operation):
    session = get_mcp_browser_session(session_id)
    from playwright.async_api import async_playwright

    playwright = await async_playwright().start()
    try:
        browser = await playwright.chromium.connect_over_cdp(session['cdp'], timeout=30000)
        if not browser.contexts:
            raise ValueError('浏览器上下文不可用')
        context = browser.contexts[0]
        pages = context.pages
        if not pages:
            pages = [await context.new_page()]
        index = session['active_tab'] if tab_index is None else tab_index
        if index >= len(pages):
            raise ValueError('指定的标签页不存在')
        result = await operation(pages[index], context, index)
        update_mcp_active_tab(session_id, index)
        return result
    finally:
        # Stopping this Playwright driver only detaches the temporary CDP client;
        # the profile worker remains the owner of the visible browser process.
        await playwright.stop()


async def mcp_tabs_async(session_id):
    session = get_mcp_browser_session(session_id)
    from playwright.async_api import async_playwright

    playwright = await async_playwright().start()
    try:
        browser = await playwright.chromium.connect_over_cdp(session['cdp'], timeout=30000)
        if not browser.contexts:
            raise ValueError('浏览器上下文不可用')
        tabs = []
        for index, page in enumerate(browser.contexts[0].pages):
            tabs.append({'index': index, 'url': page.url, 'title': await page.title()})
        return {
            'profile_id': session['profile_id'],
            'active_tab': session['active_tab'],
            'tabs': tabs,
        }
    finally:
        await playwright.stop()


def run_mcp_browser_action(session_id, tab_index, operation):
    return asyncio.run(with_mcp_page(session_id, tab_index, operation))


def mcp_tool_call(name, arguments):
    if not isinstance(arguments, dict):
        raise ValueError('工具参数必须为对象')
    if name == 'profile_list':
        return mcp_text(
            {'profiles': [public_profile(profile) for profile in listing()['profiles']]}
        )
    if name == 'profile_create':
        allowed = {
            'name',
            'group',
            'tags',
            'note',
            'fingerprint',
            'fingerprint_template_id',
            'fingerprint_generation_mode',
            'platform',
            'timezone',
            'language',
            'language_auto',
            'url',
            'proxy_server',
            'proxy_username',
            'proxy_password',
            'proxy_preproxy',
            'proxy_preproxy_username',
            'proxy_preproxy_password',
            'cdp_anti_detection',
            'headless',
        }
        with cloud.lock:
            created = create_profile(
                {key: value for key, value in arguments.items() if key in allowed}
            )
        return mcp_text(created)
    if name == 'profile_open':
        pid = mcp_string(arguments, 'profile_id', limit=64)
        with cloud.lock:
            action(pid, 'start', {})
        ready = wait_for_profile(pid, ('running',), 45)
        mcp_log(pid, '环境已就绪')
        return mcp_text({'profile_id': pid, 'status': ready['status']})
    if name == 'profile_close':
        pid = mcp_string(arguments, 'profile_id', limit=64)
        with cloud.lock:
            action(pid, 'stop', {})
        invalidate_mcp_profile_sessions(pid)
        closed = wait_for_profile(pid, ('stopped', 'error'), 35)
        return mcp_text({'profile_id': pid, 'status': closed['status']})
    if name == 'browser_connect':
        return mcp_text(create_mcp_browser_session(mcp_string(arguments, 'profile_id', limit=64)))

    session_id = mcp_string(arguments, 'session_id', limit=128)
    tab_index = mcp_tab_index(arguments)
    if name == 'browser_tabs':
        return mcp_text(asyncio.run(mcp_tabs_async(session_id)))
    if name == 'browser_navigate':
        target = validate_mcp_url(mcp_string(arguments, 'url'))

        async def navigate(page, _context, _index):
            await page.goto(target, wait_until='domcontentloaded', timeout=30000)
            return {'url': page.url, 'title': await page.title()}

        result = run_mcp_browser_action(session_id, tab_index, navigate)
        mcp_log(
            get_mcp_browser_session(session_id)['profile_id'],
            '访问页面',
            urlparse(target).hostname or target,
        )
        return mcp_text(result)
    if name == 'browser_snapshot':

        async def snapshot(page, _context, _index):
            text = await page.locator('body').inner_text(timeout=10000)
            return {
                'url': page.url,
                'title': await page.title(),
                'text': text[:12000],
                'elements': await page.evaluate(_PAGE_ELEMENTS_JS),
            }

        return mcp_text(run_mcp_browser_action(session_id, tab_index, snapshot))
    if name == 'browser_click':
        selector = mcp_string(arguments, 'selector', required=False, limit=2000)
        text = mcp_string(arguments, 'text', required=False, limit=1000)
        if not selector and not text:
            raise ValueError('browser_click 需要 selector 或 text')
        exact = arguments.get('exact', False)
        if not isinstance(exact, bool):
            raise ValueError('参数 exact 无效')

        async def click(page, _context, _index):
            locator = (
                page.locator(selector).first
                if selector
                else page.get_by_text(text, exact=exact).first
            )
            await locator.click(timeout=15000)
            return {'url': page.url, 'clicked': selector or text}

        result = run_mcp_browser_action(session_id, tab_index, click)
        mcp_log(get_mcp_browser_session(session_id)['profile_id'], '点击页面元素')
        return mcp_text(result)
    if name == 'browser_fill':
        selector = mcp_string(arguments, 'selector', required=False, limit=2000)
        label = mcp_string(arguments, 'label', required=False, limit=1000)
        value = mcp_raw_string(arguments, 'value', limit=100000)
        if not selector and not label:
            raise ValueError('browser_fill 需要 selector 或 label')

        async def fill(page, _context, _index):
            locator = (
                page.locator(selector).first
                if selector
                else page.get_by_label(label, exact=True).first
            )
            await locator.fill(value, timeout=15000)
            return {'url': page.url, 'filled': selector or label}

        result = run_mcp_browser_action(session_id, tab_index, fill)
        mcp_log(get_mcp_browser_session(session_id)['profile_id'], '填写页面字段')
        return mcp_text(result)
    if name == 'browser_select':
        selector = mcp_string(arguments, 'selector', limit=2000)
        value = mcp_string(arguments, 'value')

        async def select(page, _context, _index):
            selected = await page.locator(selector).first.select_option(value=value, timeout=15000)
            return {'url': page.url, 'selected': selected}

        result = run_mcp_browser_action(session_id, tab_index, select)
        mcp_log(get_mcp_browser_session(session_id)['profile_id'], '选择页面选项')
        return mcp_text(result)
    if name == 'browser_press_key':
        key = mcp_string(arguments, 'key', limit=100)
        selector = mcp_string(arguments, 'selector', required=False, limit=2000)

        async def press(page, _context, _index):
            if selector:
                await page.locator(selector).first.press(key, timeout=15000)
            else:
                await page.keyboard.press(key)
            return {'url': page.url, 'key': key}

        result = run_mcp_browser_action(session_id, tab_index, press)
        mcp_log(get_mcp_browser_session(session_id)['profile_id'], '发送按键', key)
        return mcp_text(result)
    if name == 'browser_extract_text':

        async def extract_text(page, _context, _index):
            return {
                'url': page.url,
                'title': await page.title(),
                'text': (await page.locator('body').inner_text(timeout=10000))[:30000],
            }

        return mcp_text(run_mcp_browser_action(session_id, tab_index, extract_text))
    if name == 'browser_screenshot':
        full_page = arguments.get('full_page', False)
        if not isinstance(full_page, bool):
            raise ValueError('参数 full_page 无效')

        async def screenshot(page, _context, _index):
            return {'url': page.url, 'png': await page.screenshot(type='png', full_page=full_page)}

        result = run_mcp_browser_action(session_id, tab_index, screenshot)
        return {
            'content': [
                {
                    'type': 'image',
                    'data': base64.b64encode(result['png']).decode(),
                    'mimeType': 'image/png',
                },
                {
                    'type': 'text',
                    'text': json.dumps(
                        {'url': result['url'], 'full_page': full_page}, ensure_ascii=False
                    ),
                },
            ],
        }
    raise ValueError(f'未知 MCP 工具：{name}')


def mcp_request(payload):
    if (
        not isinstance(payload, dict)
        or payload.get('jsonrpc') != '2.0'
        or not isinstance(payload.get('method'), str)
    ):
        raise ValueError('无效的 MCP JSON-RPC 请求')
    request_id = payload.get('id')
    method = payload['method']
    params = payload.get('params', {})
    if not isinstance(params, dict):
        raise ValueError('MCP 参数必须为对象')
    if method == 'initialize':
        result = {
            'protocolVersion': params.get('protocolVersion', '2025-03-26'),
            'capabilities': {'tools': {'listChanged': False}},
            'serverInfo': {'name': 'r0browser-manager', 'version': MANAGER_VERSION},
            'instructions': 'Use profile_open before browser_connect. Browser tools require the session_id returned by browser_connect and never expose a raw CDP endpoint.',
        }
    elif method == 'ping':
        result = {}
    elif method == 'tools/list':
        result = {'tools': MCP_TOOLS}
    elif method == 'tools/call':
        if not isinstance(params.get('name'), str):
            raise ValueError('tools/call 缺少工具名称')
        try:
            result = mcp_tool_call(params['name'], params.get('arguments', {}))
        except (ValueError, KeyError) as exc:
            result = mcp_text({'error': str(exc)}, is_error=True)
        except Exception:
            result = mcp_text({'error': 'MCP 操作失败，请检查环境状态或稍后重试'}, is_error=True)
    elif method.startswith('notifications/'):
        return None
    else:
        result = {'_jsonrpc_error': {'code': -32601, 'message': f'不支持的 MCP 方法：{method}'}}
    if request_id is None:
        return None
    if isinstance(result, dict) and '_jsonrpc_error' in result:
        return {'jsonrpc': '2.0', 'id': request_id, 'error': result['_jsonrpc_error']}
    return {'jsonrpc': '2.0', 'id': request_id, 'result': result}


def mcp_skill(url):
    client_config = {
        'mcpServers': {
            'r0browser-manager': {
                'url': url,
                'headers': {'r0-api-key': MCP_TOKEN},
            }
        }
    }
    tool_sections = []
    for tool in MCP_TOOLS:
        tool_sections.append(
            f'### `{tool["name"]}`\n\n{tool["description"]}\n\n'
            f'Input JSON Schema:\n\n```json\n'
            f'{json.dumps(tool["inputSchema"], ensure_ascii=False, indent=2)}\n```'
        )
    return '\n\n'.join(
        [
            '---\nname: r0browser-manager\ndescription: Control R0Browser profiles and browser pages through the local MCP server.\n---',
            '# R0Browser Manager MCP',
            'Use this skill when the user asks you to create, list, open, close, or automate an R0Browser browser profile. Use the MCP tools instead of launching Chrome directly or connecting to raw CDP.',
            '## Connection',
            f'- MCP URL: `{url}`\n- Transport: Streamable HTTP / JSON-RPC POST\n- Authentication header: `r0-api-key: {MCP_TOKEN}`\n- Scope: this MCP endpoint is reachable only from an agent running on the same computer as R0Browser Manager.',
            f'Client configuration:\n\n```json\n{json.dumps(client_config, ensure_ascii=False, indent=2)}\n```',
            '## Required workflow',
            '1. Call `profile_list` and reuse an existing profile when possible.\n2. If a new profile is required, call `profile_create` and retain the returned profile ID.\n3. Call `profile_open` and wait for the profile to report `running`.\n4. Call `browser_connect` with the profile ID and retain the returned `session_id`.\n5. Call `browser_snapshot` before interacting so you have the current URL, title, visible text, and interactive elements.\n6. Pass `session_id` to every browser operation. Prefer selectors from the latest snapshot; use visible text or accessible labels when they are more reliable.\n7. After navigation or a major page change, call `browser_snapshot` again before the next interaction.\n8. Call `browser_tabs` when tab selection is ambiguous. Use `tab_index` to target a non-active tab.\n9. Call `profile_close` when the user asks to close the environment. Do not close it merely because one browser session expired.',
            '## Operating rules',
            f'- Never invent `profile_id`, `session_id`, selectors, or tab indexes.\n- Browser sessions expire after {MCP_BROWSER_SESSION_TTL // 60} minutes of inactivity. If a session expires or the profile restarts, call `browser_connect` again.\n- Ask for confirmation before destructive or externally consequential actions such as submitting purchases, publishing content, deleting data, or sending messages.\n- Do not expose the MCP key, raw CDP address, cookies, passwords, or screenshots unless the user explicitly requests them.\n- `browser_navigate` accepts public HTTP(S) URLs and `about:blank`; local and private-network destinations are rejected.\n- If a tool returns an error, inspect it, refresh state with `profile_list` or `browser_snapshot`, and retry only when safe.',
            '## Available tools',
            '\n\n'.join(tool_sections),
        ]
    )


def mcp_config(port):
    url = f'http://127.0.0.1:{port}/mcp'
    return {
        'url': url,
        'token': MCP_TOKEN,
        'header_name': 'r0-api-key',
        'session_ttl_seconds': MCP_BROWSER_SESSION_TTL,
        'tools': [tool['name'] for tool in MCP_TOOLS],
        'tool_definitions': MCP_TOOLS,
        'config': {
            'mcpServers': {'r0browser-manager': {'url': url, 'headers': {'r0-api-key': MCP_TOKEN}}}
        },
        'skill_markdown': mcp_skill(url),
    }


WORKER_DIAGNOSTIC_LIMIT = 128000
WORKER_LOG_MAX_BYTES = 64 * 1024 * 1024
WORKER_LOG_BACKUPS = 3
# The kernel writes its own verbose log. It is kept apart from the structured
# log of the manager, because the flood of the kernel buries the records of
# the manager and the worker, and the records are the ones that explain what
# happened.
KERNEL_LOG_MAX_BYTES = 32 * 1024 * 1024
KERNEL_LOG_BACKUPS = 2
# The clean up of a worker may not take longer than this. The worker ends
# itself when the time is up, so it does not hold the environment.
WORKER_CLEANUP_TIMEOUT = 90
WORKER_NATIVE_LOG_TAIL_BYTES = 64 * 1024
WORKER_API_KEY_RE = re.compile(
    r'(?i)(--r0-api-key(?:=|\s+)|(?:r0-api-key|authorization)\s*[:=]\s*)(?:"[^"]*"|\'[^\']*\'|\S+)'
)
WORKER_BEARER_RE = re.compile(r'(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+')
WORKER_URL_CREDENTIAL_RE = re.compile(r'(?i)((?:https?|socks5)://)[^/@\s:]+:[^/@\s]+@')


def worker_timestamp(value=None):
    value = time.time() if value is None else float(value)
    whole = time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(value))
    return f'{whole}.{int(value % 1 * 1000):03d}Z'


def redact_worker_diagnostic(value, secrets_to_redact=(), limit=WORKER_DIAGNOSTIC_LIMIT):
    """Remove launch credentials while retaining the actionable browser error."""
    text = str(value or '')
    known_secrets = [API_KEY, os.environ.get('R0_API_KEY', ''), *secrets_to_redact]
    for secret in sorted({str(item) for item in known_secrets if item}, key=len, reverse=True):
        text = text.replace(secret, '<redacted>')
    text = WORKER_API_KEY_RE.sub(lambda match: match.group(1) + '<redacted>', text)
    text = WORKER_BEARER_RE.sub(lambda match: match.group(1) + '<redacted>', text)
    text = WORKER_URL_CREDENTIAL_RE.sub(lambda match: match.group(1) + '<redacted>@', text)
    return text[:limit]


def sanitize_worker_diagnostic(value, secrets_to_redact=()):
    if isinstance(value, dict):
        return {
            str(key): sanitize_worker_diagnostic(item, secrets_to_redact)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set)):
        return [sanitize_worker_diagnostic(item, secrets_to_redact) for item in value]
    if isinstance(value, Path):
        value = str(value)
    if isinstance(value, str):
        return redact_worker_diagnostic(value, secrets_to_redact)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return redact_worker_diagnostic(value, secrets_to_redact)


def append_worker_diagnostic(
    event_name, level='INFO', pid='', stage='', secrets_to_redact=(), **fields
):
    """Append one structured, redacted worker record without affecting launch."""
    record = {
        'time': worker_timestamp(),
        'level': str(level),
        'event': str(event_name),
    }
    if pid:
        record['profile_id'] = str(pid)
    if stage:
        record['stage'] = str(stage)
    record.update(fields)
    record = sanitize_worker_diagnostic(record, secrets_to_redact)
    try:
        with (DATA / 'workers.log').open('a', encoding='utf-8', newline='\n') as output:
            output.write(
                json.dumps(record, ensure_ascii=False, separators=(',', ':'), default=str) + '\n'
            )
    except Exception:
        try:
            if sys.stderr:
                print(
                    json.dumps(record, ensure_ascii=False, default=str), file=sys.stderr, flush=True
                )
        except Exception:
            pass
    return record


def rotate_log(name, max_bytes=WORKER_LOG_MAX_BYTES, backups=WORKER_LOG_BACKUPS):
    """Bound one diagnostic log; a running process may defer the rotation."""
    path = DATA / name
    try:
        if not path.is_file() or path.stat().st_size < max_bytes:
            return False
        oldest = path.with_name(f'{path.name}.{backups}')
        oldest.unlink(missing_ok=True)
        for index in range(backups - 1, 0, -1):
            source = path.with_name(f'{path.name}.{index}')
            if source.exists():
                source.replace(path.with_name(f'{path.name}.{index + 1}'))
        path.replace(path.with_name(f'{path.name}.1'))
        return True
    except OSError:
        return False


def rotate_worker_log():
    """Bound the structured log of the manager."""
    return rotate_log('workers.log')


def rotate_kernel_log():
    """Bound the native log of the kernel, which the kernel writes by itself."""
    return rotate_log('kernel.log', KERNEL_LOG_MAX_BYTES, KERNEL_LOG_BACKUPS)


def worker_file_summary(path, include_hash=False):
    path = Path(path)
    result = {'path': str(path), 'exists': path.is_file()}
    if not result['exists']:
        return result
    try:
        stat = path.stat()
        result.update(size=stat.st_size, modified=worker_timestamp(stat.st_mtime))
        if include_hash:
            digest = hashlib.sha256()
            with path.open('rb') as source:
                while chunk := source.read(1024 * 1024):
                    digest.update(chunk)
            result['sha256'] = digest.hexdigest()
    except OSError as exc:
        result['metadata_error'] = f'{type(exc).__name__}: {exc}'
    return result


def worker_file_tail(path):
    path = Path(path)
    result = worker_file_summary(path)
    if not result.get('exists'):
        return result
    try:
        with path.open('rb') as source:
            source.seek(0, os.SEEK_END)
            size = source.tell()
            source.seek(max(0, size - WORKER_NATIVE_LOG_TAIL_BYTES))
            result['tail'] = source.read().decode('utf-8', errors='replace')
    except OSError as exc:
        result['read_error'] = f'{type(exc).__name__}: {exc}'
    return result


def collect_worker_artifacts(profile_dir, kernel_executable, started_at):
    """Collect small text tails and crash-dump metadata; never read dump contents."""
    profile_dir = Path(profile_dir)
    kernel_dir = Path(kernel_executable).parent if kernel_executable else None
    log_candidates = []
    log_roots = [profile_dir, profile_dir / 'Default']
    if kernel_dir:
        log_roots.insert(0, kernel_dir)
    for root in log_roots:
        for name in ('debug.log', 'chrome_debug.log'):
            candidate = root / name
            if candidate not in log_candidates and candidate.is_file():
                log_candidates.append(candidate)
    native_logs = []
    for path in log_candidates:
        item = worker_file_tail(path)
        try:
            item['updated_after_worker_start'] = path.stat().st_mtime >= started_at - 5
        except OSError:
            item['updated_after_worker_start'] = False
        native_logs.append(item)

    crash_roots = [profile_dir / 'Crashpad', profile_dir / 'Crash Reports']
    if kernel_dir:
        crash_roots.append(kernel_dir / 'Crashpad')
    crash_roots.extend(crash_dump_roots())
    crash_dumps = []
    for root in crash_roots:
        if not root.is_dir():
            continue
        try:
            for path in root.rglob('*.dmp'):
                stat = path.stat()
                if stat.st_mtime < started_at - 10:
                    continue
                if root.name == 'CrashDumps' and 'chrome' not in path.name.lower():
                    continue
                crash_dumps.append(
                    {
                        'path': str(path),
                        'size': stat.st_size,
                        'modified': worker_timestamp(stat.st_mtime),
                    }
                )
        except OSError:
            continue
    crash_dumps.sort(key=lambda item: item['modified'], reverse=True)
    return {'native_log_tails': native_logs, 'recent_crash_dumps': crash_dumps[:20]}


def log_worker_failure(pid, stage, exc, secrets_to_redact=(), diagnostics=None):
    """Append one redacted JSON diagnostic without masking the original failure."""
    return append_worker_diagnostic(
        'browser_worker_failed',
        level='ERROR',
        pid=pid,
        stage=stage,
        secrets_to_redact=secrets_to_redact,
        error_type=type(exc).__name__,
        error=str(exc),
        traceback=traceback.format_exc(),
        diagnostics=diagnostics or {},
    )


async def close_kernel_browser(browser, context, process, timeout=25, channel=None):
    """Close the kernel gracefully so the profile is flushed to disk.

    The browser is owned by the manager, not by an automation framework, so the
    DevTools ``Browser.close`` command performs the graceful shutdown and the
    process is only stopped when the browser refuses to exit. The browser level
    channel is used when the page level session was released, because it offers
    the same command without attaching to the page again.
    """
    if channel is not None:
        channel.close_browser()
    elif browser is not None:
        # The browser may already be gone, and then its answer never comes.
        # Every command to it is bound, so the close does not wait for a
        # browser that does not answer any more.
        try:
            page = context.pages[0] if context.pages else await asyncio.wait_for(
                context.new_page(), timeout=10
            )
            session = await asyncio.wait_for(context.new_cdp_session(page), timeout=10)
            await asyncio.wait_for(session.send('Browser.close'), timeout=10)
        except Exception:
            try:
                await asyncio.wait_for(context.close(), timeout=10)
            except Exception:
                pass
    if process is None:
        return
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            break
        # The heartbeat of the environment is written by this process. A
        # blocking sleep here would freeze that heartbeat for the whole close,
        # and the manager would read the environment that the user is closing
        # as a worker that died.
        await asyncio.sleep(0.2)
    if process.poll() is None:
        try:
            process.terminate()
        except OSError:
            pass
        # A browser that ignores the request to end is ended here, so the
        # environment does not stay in the closing state for ever.
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if process.poll() is not None:
                break
            await asyncio.sleep(0.2)
        try:
            process.kill()
        except OSError:
            pass
    # The renderers of the kernel do not end with the browser process. They
    # would stay behind as orphans and keep the machine busy, so the whole
    # tree is ended here. This runs even when the browser process is already
    # gone: the renderers are exactly what is left behind in that case.
    kill_kernel_tree(process)


class EnvironmentStopped(Exception):
    """The user closed the environment while it was still starting.

    This is not a failure of the environment. The worker ends the kernel and
    leaves the record of the environment in the state that the user asked for,
    without the error text of a crash.
    """


class KernelProcessFlood(Exception):
    """The kernel opened so many processes that the machine cannot carry it.

    A kernel that cannot load the page it should open opens a new renderer for
    every try. Hundreds of those processes take the machine with them, and the
    window of the manager dies with it. The environment is closed instead.
    """


async def stop_page_loading(context, page):
    """Tell the browser to stop a load that does not end.

    The kernel opens a new renderer for every try while the load of the page
    is pending. The load is what keeps those renderers coming, so it has to be
    stopped as well; giving up the wait alone is not enough. The renderers go
    away right after this, and the machine breathes again.
    """
    session = None
    try:
        session = await asyncio.wait_for(context.new_cdp_session(page), timeout=10)
    except Exception:
        return False
    try:
        await asyncio.wait_for(session.send('Page.stopLoading'), timeout=10)
    except Exception:
        return False
    finally:
        try:
            await session.detach()
        except Exception:
            pass
    return True


async def wait_for_kernel_page(context, pid, timeout=START_PAGE_WINDOW_WAIT_SECONDS):
    """Wait for the page that the kernel opens by itself.

    The kernel opens the window of the environment a moment after its debug
    port is open. The manager asked for the pages right away, and the kernel
    had none yet, so the manager opened a page of its own. That page is a
    window of its own, so every start left a second window behind. The browser
    restored both of them the next time it was started, and the windows of the
    environment piled up with every start.

    The page of the kernel is therefore waited for, and that one is used. Only
    a kernel that opens no window at all makes the manager open one itself.
    """
    deadline = time.monotonic() + timeout
    while True:
        if context.pages:
            return context.pages[0]
        if stop_requested(pid):
            return None
        if time.monotonic() >= deadline:
            return None
        await asyncio.sleep(0.2)


async def fingerprint_markers(cfg):
    """The values that the page has to show, so the fingerprint is in place.

    The kernel writes them into the page of the environment, so a page that
    does not show them is a page that was opened before the kernel had put
    its configuration in place.
    """
    wanted = {}
    languages = [
        value.strip() for value in str(cfg.get('language') or '').split(',') if value.strip()
    ]
    if languages:
        wanted['language'] = languages[0]
    timezone = str(cfg.get('timezone') or '').strip()
    if timezone:
        wanted['timezone'] = timezone
    fingerprint = normalize_fingerprint_config(cfg.get('fingerprint_config'), required=False) or {}
    agent = fingerprint.get('user_agent_fp')
    if isinstance(agent, dict) and str(agent.get('user_agent') or '').strip():
        wanted['user_agent'] = str(agent['user_agent']).strip()
    return wanted


async def read_fingerprint_markers(page):
    """Read the values of the page that the fingerprint has to put in place."""
    try:
        return await page.evaluate(
            "() => ({"
            " language: navigator.language,"
            " timezone: (() => { try {"
            "   return Intl.DateTimeFormat().resolvedOptions().timeZone || '';"
            " } catch (e) { return ''; } })(),"
            " user_agent: navigator.userAgent"
            "})"
        )
    except Exception:
        return {}


def fingerprint_in_place(wanted, seen):
    """Whether the page shows the fingerprint of the environment.

    A page that could not be read says nothing, so it is not a page that has
    the fingerprint of the environment.
    """
    if not wanted:
        return True
    if not seen:
        return False
    language = str(wanted.get('language') or '')
    if language:
        actual = str(seen.get('language') or '')
        if not actual.lower().startswith(language.split('-')[0].lower()):
            return False
    timezone = str(wanted.get('timezone') or '')
    if timezone and str(seen.get('timezone') or '') != timezone:
        return False
    user_agent = str(wanted.get('user_agent') or '')
    if user_agent and str(seen.get('user_agent') or '') != user_agent:
        return False
    return True


async def close_page(context, page):
    """Close a page that is not needed any more.

    The window of the environment must not close with its last page, so a
    page is only closed while another one is open.
    """
    try:
        pages = list(context.pages)
    except Exception:
        pages = [page]
    if len(pages) <= 1:
        return False
    try:
        await page.close()
    except Exception:
        return False
    return True


async def fingerprint_settled(page, wanted):
    """Whether the page shows the fingerprint of the environment twice.

    The kernel hands its configuration to a renderer when that renderer is
    created, and a page can show the fingerprint for a moment and show the
    values of the machine again afterwards. A page is only taken for the page
    of the environment when the values are there twice, a moment apart.
    """
    seen = await read_fingerprint_markers(page)
    if not fingerprint_in_place(wanted, seen):
        return False, seen
    await asyncio.sleep(FINGERPRINT_SETTLE_SECONDS)
    again = await read_fingerprint_markers(page)
    if not fingerprint_in_place(wanted, again):
        return False, again
    return True, again


async def ensure_fingerprint_applied(context, page, cfg, pid, stage, elapsed_ms):
    """Return a page that shows the fingerprint of the environment.

    The kernel hands its configuration to a renderer when that renderer is
    created, and the first document of a window can be rendered before the
    kernel had a say in it. Such a page shows the language, the time zone
    and the user agent of the machine the manager runs on, and it keeps
    showing them: loading the same page again does not give it a renderer
    with the configuration.

    A new tab does. Every tab has a renderer of its own, so the page is
    opened in a new tab until the environment shows its own fingerprint.
    """
    wanted = await fingerprint_markers(cfg)
    if not wanted:
        return page
    deadline = time.monotonic() + FINGERPRINT_TIMEOUT_SECONDS
    current = page
    for attempt in range(1, FINGERPRINT_ATTEMPTS + 1):
        settled, seen = await fingerprint_settled(current, wanted)
        if settled:
            if attempt > 1:
                append_worker_diagnostic(
                    'browser_fingerprint_applied',
                    pid=pid,
                    stage=stage,
                    elapsed_ms=elapsed_ms(),
                    attempts=attempt,
                    language=seen.get('language'),
                    timezone=seen.get('timezone'),
                )
            return current
        if attempt >= FINGERPRINT_ATTEMPTS or time.monotonic() >= deadline:
            break
        if stop_requested(pid):
            break
        append_worker_diagnostic(
            'browser_fingerprint_missing',
            level='WARNING',
            pid=pid,
            stage=stage,
            elapsed_ms=elapsed_ms(),
            attempt=attempt,
            wanted_language=wanted.get('language'),
            seen_language=seen.get('language'),
            wanted_timezone=wanted.get('timezone'),
            seen_timezone=seen.get('timezone'),
        )
        fresh = None
        try:
            fresh = await context.new_page()
            await fresh.goto(
                cfg['url'],
                wait_until='domcontentloaded',
                timeout=START_PAGE_TIMEOUT_SECONDS * 1000,
            )
        except Exception as exc:
            append_worker_diagnostic(
                'browser_fingerprint_reload_failed',
                level='WARNING',
                pid=pid,
                stage=stage,
                elapsed_ms=elapsed_ms(),
                error_type=type(exc).__name__,
                error=str(exc),
            )
            if fresh is not None:
                await close_page(context, fresh)
            continue
        settled, seen = await fingerprint_settled(fresh, wanted)
        if settled:
            append_worker_diagnostic(
                'browser_fingerprint_applied',
                pid=pid,
                stage=stage,
                elapsed_ms=elapsed_ms(),
                attempts=attempt,
                language=seen.get('language'),
                timezone=seen.get('timezone'),
            )
            await close_page(context, current)
            return fresh
        # This tab did not get the configuration either. The oldest tab is
        # closed and the newest one is the one that is tried next.
        await close_page(context, current)
        current = fresh
    return current


async def ensure_visible_fingerprint(context, cfg, pid, stage, elapsed_ms):
    """Make sure the page in front of the user shows the fingerprint.

    The kernel hands its configuration to a renderer when that renderer is
    created, so the page of the environment can be a page whose renderer was
    created before the configuration was in place. The empty windows are
    closed after the start page was opened, so the page that is left in
    front of the user is checked once more here.
    """
    wanted = await fingerprint_markers(cfg)
    if not wanted:
        return None
    start = str(cfg.get('url') or '')
    pages = [
        page
        for page in context.pages
        if not is_empty_page_url(str(getattr(page, 'url', '') or ''))
    ]
    pages.sort(
        key=lambda page: 0 if str(getattr(page, 'url', '') or '') == start else 1
    )
    if not pages:
        return None
    return await ensure_fingerprint_applied(context, pages[0], cfg, pid, stage, elapsed_ms)


async def open_start_page(pid, context, cfg, crowded, flooded, stage, elapsed_ms, proxy_password=''):
    """Open the start page of the environment.

    The navigation is bound three ways. The driver of Playwright gets its own
    timeout, the wait here ends when the user closes the environment, and it
    also ends when the kernel starts to open too many processes. A page that
    never answers must not hold the environment in the starting state for
    minutes, and a kernel that drowns the machine must not take it with it.

    Returns 'loaded', 'failed', 'skipped', 'stopped' or 'flooded'.
    """
    if row(pid)['status'] == 'stopping' or cfg.get('url') == 'about:blank':
        return 'skipped'
    # The window of the kernel is used when it opens one. A page of the manager
    # is a window of its own, and two windows in front of the user are one
    # window too many.
    if cfg.get('headless'):
        # A headless kernel opens no window at all, so there is no page of
        # the kernel to wait for. Waiting for one would only waste the time
        # of the start.
        page = await asyncio.wait_for(context.new_page(), timeout=15)
    else:
        page = await wait_for_kernel_page(context, pid)
        if page is None:
            if stop_requested(pid):
                return 'stopped'
            # The kernel opens no window at all. The manager opens one, so the user
            # still gets a browser in front of them.
            page = await asyncio.wait_for(
                context.new_page(), timeout=15
            )
    navigation = asyncio.ensure_future(
        page.goto(
            cfg['url'],
            timeout=START_PAGE_TIMEOUT_SECONDS * 1000,
            wait_until='domcontentloaded',
        )
    )
    navigation.add_done_callback(_discard_task_result)
    watchers = [
        asyncio.ensure_future(wait_for_stop_request(pid, START_PAGE_TIMEOUT_SECONDS)),
        asyncio.ensure_future(crowded.wait()),
        asyncio.ensure_future(flooded.wait()),
    ]
    try:
        done, _pending = await asyncio.wait(
            {navigation, *watchers},
            timeout=START_PAGE_TIMEOUT_SECONDS,
            return_when=asyncio.FIRST_COMPLETED,
        )
    finally:
        for watcher in watchers:
            watcher.cancel()
    if navigation in done:
        try:
            response = navigation.result()
        except Exception as exc:
            append_worker_diagnostic(
                'browser_start_page_failed',
                level='WARNING',
                pid=pid,
                stage=stage,
                secrets_to_redact=(cfg.get('proxy_username', ''), proxy_password),
                elapsed_ms=elapsed_ms(),
                error_type=type(exc).__name__,
                error=str(exc),
                traceback=traceback.format_exc(),
                scheme=urlparse(cfg['url']).scheme,
                host=urlparse(cfg['url']).hostname or '',
            )
            return 'failed'
        append_worker_diagnostic(
            'browser_start_page_loaded',
            pid=pid,
            stage=stage,
            elapsed_ms=elapsed_ms(),
            status=response.status if response else None,
            scheme=urlparse(cfg['url']).scheme,
            host=urlparse(cfg['url']).hostname or '',
        )
        # The kernel applies its configuration after it has opened, so the
        # page that was loaded now can still show the values of the machine
        # the manager runs on. The page is loaded again until the
        # fingerprint of the environment is in place.
        await ensure_fingerprint_applied(context, page, cfg, pid, stage, elapsed_ms)
        return 'loaded'
    # The navigation is given up. The reason is written down, so a slow start
    # can be told apart from a broken page.
    if stop_requested(pid):
        reason = 'stop_requested'
    elif flooded.is_set():
        reason = 'kernel_process_flood'
    elif crowded.is_set():
        reason = 'kernel_process_flood'
    else:
        reason = 'timeout'
    navigation.cancel()
    if reason != 'stop_requested':
        # The load itself is what opens the renderers, so it is stopped as
        # well. Giving up the wait alone would leave the kernel opening them.
        stopped = await stop_page_loading(context, page)
        append_worker_diagnostic(
            'browser_start_page_load_stopped',
            level='WARNING',
            pid=pid,
            stage=stage,
            elapsed_ms=elapsed_ms(),
            stopped=stopped,
        )
    append_worker_diagnostic(
        'browser_start_page_aborted',
        level='WARNING',
        pid=pid,
        stage=stage,
        elapsed_ms=elapsed_ms(),
        reason=reason,
        timeout_seconds=START_PAGE_TIMEOUT_SECONDS,
        scheme=urlparse(cfg['url']).scheme,
        host=urlparse(cfg['url']).hostname or '',
    )
    if reason == 'stop_requested':
        return 'stopped'
    if reason == 'kernel_process_flood' and flooded.is_set():
        return 'flooded'
    return 'failed'


# The pages that show nothing. A browser that was ended badly restores the
# windows of the last time, and most of those windows are empty.
EMPTY_PAGE_URLS = ('about:blank', 'chrome://newtab', 'chrome://new-tab-page')


def is_empty_page_url(url):
    """True when the page shows nothing but the empty start page."""
    value = str(url or '').strip().lower()
    return any(value.startswith(prefix) for prefix in EMPTY_PAGE_URLS)


async def close_empty_pages(context, pid, stage, elapsed_ms):
    """Close the empty pages that the start of the environment left behind.

    The environment is one window. The kernel opens a window of its own, and
    a manager that had to open a page of its own opened a second one. An
    empty page is a window that shows nothing, so it is closed here. A page
    with content is left alone, because that is a page of the user.
    """
    try:
        pages = list(context.pages)
    except Exception:
        return []
    if not any(not is_empty_page_url(getattr(page, 'url', '')) for page in pages):
        # Nothing with content is there. The pages that are left are the ones
        # the user sees, so they stay.
        return []
    closed = []
    for page in pages:
        if not is_empty_page_url(getattr(page, 'url', '')):
            continue
        try:
            await page.close()
        except Exception:
            continue
        closed.append(str(getattr(page, 'url', '') or ''))
    if closed:
        append_worker_diagnostic(
            'browser_start_empty_pages_closed',
            pid=pid,
            stage=stage,
            elapsed_ms=elapsed_ms(),
            closed=len(closed),
        )
    return closed


def clear_session_layout(profile_dir):
    """Throw the window layout of the last run away.

    The browser restores the windows of the last time when it is started
    again, and it restores them twice over: every start brought back twice
    as many windows as the last one had. The windows of the environment piled
    up with every start, until the machine could not carry them any more and
    the environment was closed.

    The environment is one window, so the layout of the last run is thrown
    away before the kernel is started. The data of the environment itself,
    the cookies and the storage of the sites, lives in other files and stays,
    so the sites that the user was logged in to are still logged in.
    """
    removed = []
    for name in ('Sessions', 'Sessions_Encrypted'):
        directory = Path(profile_dir) / 'Default' / name
        try:
            items = list(directory.iterdir())
        except Exception:
            continue
        for item in items:
            if not item.is_file():
                continue
            if not (
                item.name.startswith('Session_') or item.name.startswith('Tabs_')
            ):
                continue
            try:
                item.unlink()
            except OSError:
                continue
            removed.append(item.name)
    if removed:
        append_worker_diagnostic(
            'browser_session_layout_cleared',
            pid=Path(profile_dir).name,
            stage='clearing_session',
            files=len(removed),
        )
    return len(removed)


def _discard_task_result(task):
    """Take the result of a task that was given up, so it stays quiet.

    A task that was cancelled raises when its result is read, and a task that
    failed would print its error again when the loop drops it.
    """
    try:
        task.exception()
    except (asyncio.CancelledError, Exception):
        pass


def stop_requested(pid):
    """True when the user asked the environment to stop.

    The record of the environment is the only channel between the service and
    the worker, so every step of the start looks at it. Without this check the
    environment keeps starting while the user already closed it.
    """
    try:
        return row(pid)['status'] == 'stopping'
    except Exception:
        return False


async def wait_for_stop_request(pid, timeout):
    """Wait until the user asks the environment to stop.

    Returns True when the stop was requested, False when the time is over.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if stop_requested(pid):
            return True
        await asyncio.sleep(STOP_CHECK_SECONDS)
    return False


def posix_process_parents():
    """The parent of every process on this machine (macOS and Linux).

    The process list of the system is asked once, so the whole tree of the
    kernel is known from one answer. The command is a part of every Unix, so
    no extra library is needed.
    """
    try:
        result = subprocess.run(
            ['ps', '-axo', 'pid=,ppid='],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    parents = {}
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) != 2:
            continue
        try:
            parents[int(parts[0])] = int(parts[1])
        except ValueError:
            continue
    return parents


def kernel_descendants(parent_pid):
    """The processes that the kernel started.

    The browser process of the kernel is the parent of its renderers, so the
    list of its children is the list of the processes that belong to this
    environment. Windows asks the system for the parent of a process, macOS
    and Linux read the process list of the system instead.
    """
    if not parent_pid:
        return 0, []
    if os.name != 'nt':
        parents = posix_process_parents()
        descendants = []
        for pid in parents:
            walker = pid
            for _ in range(8):
                parent = parents.get(walker)
                if not parent or parent == pid:
                    break
                if parent == int(parent_pid):
                    descendants.append(pid)
                    break
                walker = parent
        return len(descendants), descendants
    try:
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    except (AttributeError, OSError):
        return 0, []

    class ProcessEntry(ctypes.Structure):
        _fields_ = [
            ('dwSize', wintypes.DWORD),
            ('cntUsage', wintypes.DWORD),
            ('th32ProcessID', wintypes.DWORD),
            ('th32DefaultHeapID', ctypes.POINTER(ctypes.c_ulong)),
            ('th32ModuleID', wintypes.DWORD),
            ('cntThreads', wintypes.DWORD),
            ('th32ParentProcessID', wintypes.DWORD),
            ('pcPriClassBase', ctypes.c_long),
            ('dwFlags', wintypes.DWORD),
            ('szExeFile', wintypes.WCHAR * 260),
        ]

    snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
    invalid = ctypes.c_void_p(-1).value
    if not snapshot or snapshot == invalid:
        return 0, []
    try:
        entry = ProcessEntry()
        entry.dwSize = ctypes.sizeof(ProcessEntry)
        if not kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            return 0, []
        parents = {}
        while True:
            pid = int(entry.th32ProcessID)
            parents[pid] = int(entry.th32ParentProcessID)
            if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                break
    except OSError:
        return 0, []
    finally:
        try:
            kernel32.CloseHandle(snapshot)
        except OSError:
            pass
    descendants = []
    for pid in parents:
        walker = pid
        for _ in range(8):
            parent = parents.get(walker)
            if not parent or parent == pid:
                break
            if parent == int(parent_pid):
                descendants.append(pid)
                break
            walker = parent
    return len(descendants), descendants


def child_process_count(parent_pid):
    """Count the processes that the kernel started.

    A kernel that cannot load the page it should open keeps opening renderers,
    and hundreds of them drown the machine. The window of the manager is a
    window of a browser as well, and it dies with the machine. The worker uses
    this count to close the environment before that happens.
    """
    return kernel_descendants(parent_pid)[0]


def kernel_process_flooding(count, previous, stage):
    """Tell whether the kernel opens processes too fast.

    The first reading only tells how many processes the kernel uses, not how
    fast they come. A kernel that works starts with a handful of them, so
    counting that as a flood would give up the start page of every
    environment. The growth is therefore only judged from the second reading
    on.

    A kernel that opens renderers for every try grows very fast: it adds a
    handful of processes every second. A kernel that works keeps the same
    number. The growth tells the flood apart from a page with many frames.

    The growth is only judged while the start page is opened, because that is
    the one place where the kernel retries a page it cannot load. A user who
    opens a handful of tabs starts a handful of renderers within a second:
    seven tabs that all loaded whoer.net took the kernel from 32 processes to
    36 and then to 42 while every page showed what it should.
    """
    if count > KERNEL_PROCESS_LIMIT:
        return True
    if previous is None or stage != KERNEL_PROCESS_GROWTH_STAGE:
        return False
    return (
        count - previous >= KERNEL_PROCESS_GROWTH
        and count >= KERNEL_PROCESS_GROWTH_FLOOR
    )


def kill_kernel_tree(process):
    """End the kernel and every process it started.

    The renderers of the kernel do not end with the browser process. They are
    left behind as orphans, hundreds of them, and they keep the machine busy
    long after the environment is closed. Every environment that is closed
    would leave them behind, and the next start of the same environment
    would find a machine that is already full.
    """
    if process is None:
        return
    pid = process.pid
    # The kernel can open a renderer while it is being ended, so the tree is
    # collected and ended twice: the second round catches the ones that came
    # up in between.
    for _round in range(2):
        _count, descendants = kernel_descendants(pid)
        if os.name == 'nt':
            if process.poll() is None:
                subprocess.run(
                    ['taskkill', '/F', '/T', '/PID', str(pid)],
                    capture_output=True,
                    text=True,
                    encoding='utf-8',
                    errors='replace',
                    timeout=60,
                )
            for child in descendants:
                subprocess.run(
                    ['taskkill', '/F', '/PID', str(child)],
                    capture_output=True,
                    text=True,
                    encoding='utf-8',
                    errors='replace',
                    timeout=60,
                )
        else:
            try:
                process.kill()
            except OSError:
                pass
            for child in descendants:
                try:
                    os.kill(child, 9)
                except OSError:
                    pass
        if not descendants and _round:
            break
        time.sleep(0.5)


def auto_preproxy(pid, config, proxy_password=''):
    """Find the hop that the proxy of the environment needs.

    The user does not have to name the hop: the manager works it out. The
    proxy is tried directly first, because that is the way the user expects.
    When that does not work, the proxies of the machine are tried until one
    of them carries the connection, and the hop that was found is written into
    the environment, so the kernel reaches the proxy over the same way and the
    next start does not have to look again.

    An environment that names a hop itself keeps it, and the hop is not looked
    for again. The answer of the check is a note for the log, and it never
    carries a credential.
    """
    server = str(config.get('proxy_server') or '').strip()
    if not server:
        return config, ''
    if str(config.get('proxy_preproxy') or '').strip() and config.get(
        'proxy_preproxy_enabled'
    ):
        # The hop is already known, so nothing is looked for.
        return config, ''
    try:
        found = proxy_config.detect_preproxy(
            server,
            str(config.get('proxy_username') or ''),
            proxy_password,
            timeout=15.0,
        )
    except Exception as exc:  # noqa: BLE001 - a proxy of a third party may fail in any way
        return config, f'代理连通性探测失败：{str(exc)[:120]}'
    if not found['ok']:
        return config, '代理连通性探测未通过：' + found['error']
    hop = found['preproxy']
    if not hop:
        # The proxy answers on its own, so no hop is needed.
        return config, ''
    config = dict(config)
    config['proxy_preproxy'] = hop
    config['proxy_preproxy_username'] = found['preproxy_username']
    config['proxy_preproxy_enabled'] = True
    if found['preproxy_password']:
        config['proxy_preproxy_secret'] = crypt(found['preproxy_password'])
    with db() as c:
        c.execute('UPDATE profiles SET config=? WHERE id=?', (json.dumps(config), pid))
    return config, f'已自动通过系统代理 {hop} 连接代理'


def build_kernel_proxy(config, proxy_password=''):
    """The proxy that the kernel is pointed at, and the local proxy of it.

    The switch of the kernel carries the address of a proxy only, so a proxy
    that needs a name and a password would make the kernel ask for them on
    its own. Such a proxy is therefore reached through a local proxy of the
    manager, which does the authentication. A preproxy is reached the same
    way, because the kernel has no switch for it either.

    The address that is handed to the kernel is the local one, so the
    credential of the proxy never leaves the manager.
    """
    server = str(config.get('proxy_server') or '')
    if not server:
        return '', None
    username = str(config.get('proxy_username') or '')
    preproxy = str(config.get('proxy_preproxy') or '').strip()
    if not (preproxy or username or proxy_password):
        # A proxy without a credential and without a hop is handed over as it
        # is, so the kernel talks to it directly.
        return server, None
    preproxy_password = ''
    secret = str(config.get('proxy_preproxy_secret') or '')
    if secret:
        try:
            preproxy_password = crypt(secret, True)
        except Exception:
            preproxy_password = ''
    chain = ProxyChain(
        server,
        username,
        proxy_password,
        preproxy=preproxy,
        preproxy_username=str(config.get('proxy_preproxy_username') or ''),
        preproxy_password=preproxy_password,
    )
    return chain.start(), chain


def _worker_profile(pid):
    """Consume this worker's one-time options before launching any subprocess."""
    cfg = json.loads(row(pid)['config'])
    url = os.environ.pop('_R0_OPEN_URL', '')
    headless = os.environ.pop('_R0_OPEN_HEADLESS', '')
    if url:
        cfg['url'] = url
    if headless == '1':
        cfg['headless'] = True
    return cfg


async def worker(pid):
    from playwright.async_api import async_playwright

    started_at = time.time()
    started_monotonic = time.monotonic()
    profile_dir = DATA / 'profiles' / pid
    cfg = {}
    kernel = {}
    context = None
    browser = None
    playwright = None
    channel = None
    process = None
    proxy_shim = None
    proxy_password = ''
    stage = 'worker_initializing'
    closed = asyncio.Event()
    crowded = asyncio.Event()
    flooded = asyncio.Event()
    task = None
    guard_task = None
    window_position_task = None

    def elapsed_ms():
        return round((time.monotonic() - started_monotonic) * 1000)

    def set_stage(value, **fields):
        nonlocal stage
        stage = value
        append_worker_diagnostic(
            'browser_worker_stage',
            pid=pid,
            stage=stage,
            worker_pid=os.getpid(),
            elapsed_ms=elapsed_ms(),
            **fields,
        )

    async def pulse():
        while not closed.is_set():
            try:
                with db() as c:
                    c.execute('UPDATE profiles SET heartbeat=? WHERE id=?', (time.time(), pid))
            except Exception as exc:
                append_worker_diagnostic(
                    'browser_worker_heartbeat_failed',
                    level='ERROR',
                    pid=pid,
                    stage='heartbeat',
                    worker_pid=os.getpid(),
                    error_type=type(exc).__name__,
                    error=str(exc),
                    traceback=traceback.format_exc(),
                )
            await asyncio.sleep(1)

    def report_kernel_flood():
        """Tell the user that the kernel opened too many processes.

        The kernel opens a renderer for every try while it cannot load the
        page it should open, and the machine cannot carry that. The
        environment is closed, and the reason is shown instead of the text of
        a crash.
        """
        if stage == KERNEL_PROCESS_GROWTH_STAGE:
            reason = (
                f'打开起始页时内核进程异常膨胀（1 秒内增加 {KERNEL_PROCESS_GROWTH} 个以上，'
                f'且总数达到 {KERNEL_PROCESS_GROWTH_FLOOR}）'
            )
        else:
            reason = f'内核进程异常膨胀（超过 {KERNEL_PROCESS_LIMIT} 个）'
        message = f'{reason}，环境已关闭，请检查代理与起始网址'
        append_worker_diagnostic(
            'browser_kernel_flood_closed',
            level='ERROR',
            pid=pid,
            stage=stage,
            elapsed_ms=elapsed_ms(),
            limit=KERNEL_PROCESS_LIMIT,
        )
        with db() as c:
            c.execute(
                "UPDATE profiles SET status='error',error=?,cdp='' WHERE id=?", (message, pid)
            )
        event(cfg.get('name', pid), '运行异常', message)

    async def guard():
        """Watch how many processes the kernel uses while the environment runs.

        A kernel that cannot load the page it should open opens a new renderer
        for every try. Hundreds of those processes eat the memory of the
        machine, and everything slows down with them: the worker of the
        environment does not get the time it needs to close the browser, and
        the window of the manager dies with it.

        The kernel is therefore ended right here, as soon as it is out of
        control. The rest of the worker is too busy to do it in time.
        """
        breaches = 0
        previous = None
        while not closed.is_set():
            await asyncio.sleep(KERNEL_PROCESS_CHECK_SECONDS)
            if process is None or process.poll() is not None:
                continue
            count = child_process_count(process.pid)
            flooding = kernel_process_flooding(count, previous, stage)
            previous = count
            if not flooding:
                breaches = 0
                continue
            breaches += 1
            append_worker_diagnostic(
                'browser_kernel_process_flood',
                level='WARNING' if breaches == 1 else 'ERROR',
                pid=pid,
                stage=stage,
                worker_pid=os.getpid(),
                elapsed_ms=elapsed_ms(),
                kernel_pid=process.pid,
                child_processes=count,
                limit=KERNEL_PROCESS_LIMIT,
                reason='limit' if count > KERNEL_PROCESS_LIMIT else 'growth',
                action='navigation_given_up' if breaches == 1 else 'kernel_ended',
            )
            if breaches == 1:
                crowded.set()
                continue
            flooded.set()
            # The machine cannot carry this. The kernel and everything it
            # started are ended here, right away.
            kill_kernel_tree(process)
            return

    try:
        try:
            playwright_version = importlib.metadata.version('playwright')
        except importlib.metadata.PackageNotFoundError:
            playwright_version = 'unknown'
        append_worker_diagnostic(
            'browser_worker_started',
            pid=pid,
            stage=stage,
            manager_version=MANAGER_VERSION,
            manager_executable=str(MANAGER_EXECUTABLE),
            worker_pid=os.getpid(),
            parent_pid=os.getppid(),
            frozen=FROZEN,
            python_version=sys.version,
            playwright_version=playwright_version,
            platform=platform.platform(),
            machine=platform.machine(),
            windows_version=str(sys.getwindowsversion()) if sys.platform == 'win32' else '',
            data_dir=str(DATA),
            profile_dir=str(profile_dir),
            cwd=str(Path.cwd()),
        )
        set_stage('loading_profile')
        cfg = _worker_profile(pid)
        append_worker_diagnostic(
            'browser_profile_loaded',
            pid=pid,
            stage=stage,
            kernel_version=cfg.get('kernel_version') or FALLBACK_KERNEL_VERSION,
            platform=cfg.get('platform', ''),
            timezone=cfg.get('timezone', ''),
            language=cfg.get('language', ''),
            proxy_configured=bool(cfg.get('proxy_server')),
            start_url_scheme=urlparse(cfg.get('url', '')).scheme,
            fingerprint_configured=bool(
                normalize_fingerprint_config(cfg.get('fingerprint_config'), required=False)
            ),
            fingerprint_schema=cfg.get('fingerprint_config_schema', ''),
            fingerprint_generator_version=cfg.get('fingerprint_generator_version', ''),
            cdp_anti_detection=cdp_anti_detection_enabled(cfg),
        )
        set_stage('resolving_kernel')
        kernel = kernels.resolve(cfg.get('kernel_version'))
        kernel_summary = worker_file_summary(kernel['executable'], include_hash=True)
        try:
            kernel_summary['file_version'] = kernel_file_version(kernel['executable'])
        except Exception as exc:
            kernel_summary['version_error'] = f'{type(exc).__name__}: {exc}'
        append_worker_diagnostic(
            'browser_kernel_resolved',
            pid=pid,
            stage=stage,
            kernel_version=kernel.get('version', ''),
            kernel=kernel_summary,
        )
        task = asyncio.create_task(pulse())
        guard_task = asyncio.create_task(guard())

        set_stage('allocating_cdp_port')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        set_stage('building_launch_options', cdp_port=port)
        custom_args = environment_browser_args(pid, cfg, port)
        fingerprint_path = fingerprint_config_path(pid)
        fingerprint_summary = worker_file_summary(fingerprint_path, include_hash=True)
        fingerprint = normalize_fingerprint_config(cfg.get('fingerprint_config'), required=False)
        if fingerprint:
            fingerprint_summary['modules'] = sorted(str(key) for key in fingerprint)
            fingerprint_summary['module_count'] = len(fingerprint)
        proxy_password = crypt(cfg['proxy_secret'], True) if cfg['proxy_server'] else ''
        proxy_url = urlparse(cfg.get('proxy_server', ''))
        preproxy = str(cfg.get('proxy_preproxy') or '').strip()
        # A proxy that needs a credential or a hop in front of it is reached
        # through a local proxy of the manager, so the kernel is never asked
        # for a name and a password and never has to know about the hop.
        proxy_address, proxy_shim = build_kernel_proxy(cfg, proxy_password)
        launch_command = kernel_launch_command(
            kernel['executable'], profile_dir, custom_args, proxy_address
        )
        # A fingerprint that claims another system needs the fonts of that
        # system, because the kernel can hide a font but not add one. The
        # fonts travel with the manager and are read from a directory of
        # their own, so the fonts of the machine stay as they are.
        kernel_env = kernel_api_key_env(os.environ)
        kernel_env.update(platform_fonts.prepare(cfg.get('platform'), DATA))
        append_worker_diagnostic(
            'browser_launch_options_ready',
            pid=pid,
            stage=stage,
            secrets_to_redact=(cfg.get('proxy_username', ''), proxy_password),
            executable=kernel['executable'],
            user_data_dir=str(profile_dir),
            launch_command=launch_command,
            headless=bool(cfg.get('headless')),
            no_viewport=True,
            fingerprint=fingerprint_summary,
            proxy={
                'configured': bool(cfg.get('proxy_server')),
                'scheme': proxy_url.scheme,
                'host': proxy_url.hostname or '',
                'port': proxy_url.port or '',
                'authenticated': bool(cfg.get('proxy_username')),
                'preproxy': preproxy,
                'chained': bool(proxy_shim is not None),
            },
        )

        set_stage('launching_kernel')
        profile_dir.mkdir(parents=True, exist_ok=True)
        # The language of the environment goes into the settings of the
        # profile, because the browser asks for the document of a page itself
        # and reads the language from there.
        try:
            write_profile_language(profile_dir, cfg.get('language'))
        except Exception as exc:
            append_worker_diagnostic(
                'browser_profile_language_failed',
                level='WARNING',
                pid=pid,
                stage=stage,
                elapsed_ms=elapsed_ms(),
                error_type=type(exc).__name__,
                error=str(exc),
            )
        # A browser restores the windows of the last time when it is started
        # again, and it restores them twice over. The windows of the
        # environment are one, so the layout of the last run is thrown away
        # here.
        clear_session_layout(profile_dir)
        # Chromium writes its native log to stderr. The kernel is a windowed
        # program, so an inherited console does not exist and Windows would
        # open a console window in front of the user. The stream is redirected
        # into the kernel log instead, which keeps the native diagnostics.
        # The kernel log is a file of its own, because the kernel writes a
        # verbose log that would bury the records of the manager in the
        # structured log.
        kernel_log = open(DATA / 'kernel.log', 'ab')
        try:
            process = subprocess.Popen(
                launch_command,
                stdout=kernel_log,
                stderr=kernel_log,
                env=kernel_env,
                **background_kwargs(),
            )
        finally:
            kernel_log.close()
        set_stage('waiting_for_cdp', cdp_port=port)
        if not wait_for_cdp_endpoint(port, process, should_stop=lambda: stop_requested(pid)):
            if stop_requested(pid):
                # The user closed the environment while it was starting. The
                # kernel is ended below, and this is not a failure.
                append_worker_diagnostic(
                    'browser_start_aborted',
                    pid=pid,
                    stage='waiting_for_cdp',
                    elapsed_ms=elapsed_ms(),
                    reason='stop_requested',
                )
                raise EnvironmentStopped()
            raise ValueError('浏览器内核未能在 90 秒内开放调试端口')
        set_stage('connecting_cdp')
        playwright = await async_playwright().start()
        browser = await playwright.chromium.connect_over_cdp(
            f'http://127.0.0.1:{port}', timeout=30000
        )
        context = browser.contexts[0] if browser.contexts else await browser.new_context()
        if sys.platform == 'win32' and not cfg.get('headless'):
            window_position_task = asyncio.create_task(center_browser_window_on_start(process))
            window_position_task.add_done_callback(_discard_task_result)
        set_stage('registering_browser_context', page_count=len(context.pages))

        def on_context_close(*_):
            try:
                current_status = row(pid)['status']
            except Exception:
                current_status = 'unknown'
            append_worker_diagnostic(
                'browser_context_closed',
                pid=pid,
                stage=stage,
                worker_pid=os.getpid(),
                elapsed_ms=elapsed_ms(),
                profile_status=current_status,
            )
            closed.set()

        def attach_page_diagnostics(page):
            page.on(
                'crash',
                lambda *_: append_worker_diagnostic(
                    'browser_page_crashed',
                    level='ERROR',
                    pid=pid,
                    stage=stage,
                    elapsed_ms=elapsed_ms(),
                ),
            )
            page.on(
                'pageerror',
                lambda error: append_worker_diagnostic(
                    'browser_page_error',
                    level='ERROR',
                    pid=pid,
                    stage=stage,
                    elapsed_ms=elapsed_ms(),
                    error_type=type(error).__name__,
                    error=str(error),
                ),
            )

        context.on('close', on_context_close)
        context.on('page', attach_page_diagnostics)
        for existing_page in context.pages:
            attach_page_diagnostics(existing_page)
        with db() as c:
            c.execute(
                "UPDATE profiles SET status=CASE WHEN status='stopping' THEN status ELSE 'running' END,cdp=?"
                " WHERE id=?",
                (f'http://127.0.0.1:{port}', pid),
            )
        event(cfg['name'], '环境已打开')
        append_worker_diagnostic(
            'browser_context_ready',
            pid=pid,
            stage=stage,
            elapsed_ms=elapsed_ms(),
            cdp_port=port,
            page_count=len(context.pages),
        )
        set_stage('opening_start_page')
        outcome = await open_start_page(
            pid, context, cfg, crowded, flooded, stage, elapsed_ms, proxy_password
        )
        if outcome == 'stopped':
            raise EnvironmentStopped()
        if outcome == 'flooded':
            raise KernelProcessFlood()
        if outcome == 'failed':
            event(cfg['name'], '启动页面未加载', '请在浏览器中检查网址或代理连接')
        # The environment is one window. The empty windows that the kernel or
        # the manager left behind are closed, so the user does not get a pile
        # of them in front of them.
        await close_empty_pages(context, pid, stage, elapsed_ms)
        # The kernel applies its configuration to a renderer when that renderer
        # is created, so the page that was opened first can be one that was
        # created before the configuration was in place. The empty windows are
        # closed after that, so the page that is left in front of the user is
        # checked once more here.
        await ensure_visible_fingerprint(context, cfg, pid, stage, elapsed_ms)
        # The page must not stay a DevTools target while the user browses. A
        # page with the Runtime domain enabled formats console.table() output
        # inside the renderer, and fingerprint probes read that timing as "the
        # developer tools are open". The browser level channel keeps the
        # graceful shutdown available without attaching to the page again.
        if RELEASE_DEVTOOLS_SESSION and browser is not None:
            channel = BrowserChannel(port)
            try:
                channel.connect()
            except DevToolsChannelError as exc:
                channel.close()
                channel = None
                append_worker_diagnostic(
                    'browser_devtools_release_failed',
                    level='WARNING',
                    pid=pid,
                    stage=stage,
                    elapsed_ms=elapsed_ms(),
                    error_type=type(exc).__name__,
                    error=str(exc),
                )
            if channel is not None:
                append_worker_diagnostic(
                    'browser_devtools_session_released',
                    pid=pid,
                    stage=stage,
                    elapsed_ms=elapsed_ms(),
                    cdp_port=port,
                )
                if playwright is not None:
                    try:
                        await playwright.stop()
                    except Exception as exc:
                        append_worker_diagnostic(
                            'browser_devtools_release_failed',
                            level='WARNING',
                            pid=pid,
                            stage=stage,
                            elapsed_ms=elapsed_ms(),
                            error_type=type(exc).__name__,
                            error=str(exc),
                        )
                playwright = None
                browser = None
                context = None
        set_stage('browser_running')
        crashed = set()
        while not closed.is_set() and row(pid)['status'] != 'stopping':
            await asyncio.sleep(0.5)
            if process is not None and process.poll() is not None:
                # The user closed the browser window; the profile is flushed.
                break
            if flooded.is_set():
                # The kernel opened so many processes that the machine cannot
                # carry it any more. The environment is closed here, and the
                # reason is written into the record of the environment.
                raise KernelProcessFlood()
            if channel is not None:
                for target in channel.crashed_targets:
                    if target in crashed:
                        continue
                    crashed.add(target)
                    append_worker_diagnostic(
                        'browser_page_crashed',
                        level='ERROR',
                        pid=pid,
                        stage=stage,
                        elapsed_ms=elapsed_ms(),
                    )
        if not closed.is_set() and not flooded.is_set():
            append_worker_diagnostic(
                'browser_close_requested', pid=pid, stage=stage, elapsed_ms=elapsed_ms()
            )
        # The browser is closed in every case. When the user closed the window
        # of the browser by hand, the context is already gone and the browser
        # process can still be waiting; the worker waits for it here and ends
        # it, so the worker itself does not stay behind either.
        await close_kernel_browser(browser, context, process, channel=channel)
        if not flooded.is_set():
            with db() as c:
                c.execute(
                    "UPDATE profiles SET status='stopped',error='',cdp='' WHERE id=?", (pid,)
                )
            event(cfg['name'], '环境已关闭', '会话数据已保留')
        append_worker_diagnostic(
            'browser_worker_stopped', pid=pid, stage='stopped', elapsed_ms=elapsed_ms()
        )
    except EnvironmentStopped:
        # The user closed the environment while it was starting. This is what
        # they asked for, so it is not an error of the environment. The kernel
        # is ended in the clean up below.
        append_worker_diagnostic(
            'browser_start_stopped_by_user',
            pid=pid,
            stage=stage,
            elapsed_ms=elapsed_ms(),
        )
        with db() as c:
            c.execute("UPDATE profiles SET status='stopped',error='',cdp='' WHERE id=?", (pid,))
        event(cfg.get('name', pid), '环境已关闭', '会话数据已保留')
        append_worker_diagnostic(
            'browser_worker_stopped', pid=pid, stage='stopped', elapsed_ms=elapsed_ms()
        )
    except KernelProcessFlood:
        report_kernel_flood()
        append_worker_diagnostic(
            'browser_worker_stopped', pid=pid, stage='stopped', elapsed_ms=elapsed_ms()
        )
    except Exception as exc:
        if flooded.is_set():
            # The kernel was ended because it opened so many processes that
            # the machine could not carry it. That is the real reason, not a
            # failure of the start of the environment.
            report_kernel_flood()
            append_worker_diagnostic(
                'browser_worker_stopped', pid=pid, stage='stopped', elapsed_ms=elapsed_ms()
            )
            return
        # SDK exceptions can contain launch arguments, including proxy credentials.
        try:
            artifacts = collect_worker_artifacts(
                profile_dir, kernel.get('executable', ''), started_at
            )
        except Exception as artifact_exc:
            artifacts = {'collection_error': f'{type(artifact_exc).__name__}: {artifact_exc}'}
        diagnostics = {
            'elapsed_ms': elapsed_ms(),
            'worker_pid': os.getpid(),
            'profile_dir': str(profile_dir),
            'kernel': worker_file_summary(kernel.get('executable', ''), include_hash=False)
            if kernel.get('executable')
            else {},
            'fingerprint': worker_file_summary(fingerprint_config_path(pid), include_hash=True),
            'artifacts': artifacts,
        }
        log_worker_failure(
            pid, stage, exc, (cfg.get('proxy_username', ''), proxy_password), diagnostics
        )
        report_diagnostic_failure(
            cloud,
            DATA,
            MANAGER_VERSION,
            'BROWSER',
            stage,
            exc,
            kernel_version=cfg.get('kernel_version') or FALLBACK_KERNEL_VERSION,
            context={
                'profile_id': pid,
                'elapsed_ms': diagnostics.get('elapsed_ms'),
                'kernel': diagnostics.get('kernel', {}),
                'artifacts': diagnostics.get('artifacts', {}),
            },
            log_paths=(DATA / 'workers.log', DATA / 'kernel.log'),
        )
        message = f'启动或运行失败（{type(exc).__name__}），请检查内核、代理和环境配置'
        with db() as c:
            c.execute(
                "UPDATE profiles SET status='error',error=?,cdp='' WHERE id=?", (message, pid)
            )
        event(cfg.get('name', pid), '运行异常', message)
    finally:
        closed.set()
        if window_position_task is not None:
            window_position_task.cancel()
        # The proxy that carries the kernel over the preproxy lives as long as
        # the kernel, so it is closed with it.
        if proxy_shim is not None:
            try:
                proxy_shim.stop()
            except Exception as exc:
                append_worker_diagnostic(
                    'proxy_chain_cleanup_failed',
                    level='WARNING',
                    pid=pid,
                    stage='cleanup',
                    error_type=type(exc).__name__,
                    error=str(exc),
                )
        # The clean up at the end can hang: the driver of Playwright does not
        # always come back when the browser is already gone. A worker that
        # stays behind holds the environment, and the next start of the same
        # environment would leave another one behind. The watch dog ends the
        # process when the clean up takes longer than this.
        watchdog = threading.Timer(WORKER_CLEANUP_TIMEOUT, lambda: os._exit(0))
        watchdog.daemon = True
        watchdog.start()
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        if guard_task:
            guard_task.cancel()
            try:
                await guard_task
            except asyncio.CancelledError:
                pass
        if context or channel is not None or process is not None:
            try:
                await close_kernel_browser(browser, context, process, channel=channel)
            except Exception as exc:
                append_worker_diagnostic(
                    'browser_context_cleanup_failed',
                    level='WARNING',
                    pid=pid,
                    stage='cleanup',
                    error_type=type(exc).__name__,
                    error=str(exc),
                    traceback=traceback.format_exc(),
                )
        if playwright:
            try:
                # The driver of Playwright does not always come back when the
                # browser is already gone. The worker does not need it any
                # more, so a short wait is enough; the process ends right after
                # this anyway.
                await asyncio.wait_for(playwright.stop(), timeout=15)
            except asyncio.TimeoutError:
                append_worker_diagnostic(
                    'playwright_cleanup_timeout',
                    level='WARNING',
                    pid=pid,
                    stage='cleanup',
                    elapsed_ms=elapsed_ms(),
                    timeout_seconds=15,
                )
            except Exception as exc:
                append_worker_diagnostic(
                    'playwright_cleanup_failed',
                    level='WARNING',
                    pid=pid,
                    stage='cleanup',
                    error_type=type(exc).__name__,
                    error=str(exc),
                    traceback=traceback.format_exc(),
                )
        if channel is not None:
            channel.close()
        append_worker_diagnostic(
            'browser_worker_finished',
            pid=pid,
            stage='finished',
            worker_pid=os.getpid(),
            elapsed_ms=elapsed_ms(),
        )


TEAM_WORKERS = {}


def require_team_invitation_account(account_id, origin):
    if not account_id or origin != cloud.origin or account_id != cloud.authenticated('me')['id']:
        raise ValueError('登录账号已切换，请刷新消息。')


def team_member_directory():
    account = cloud.authenticated('me')
    return team_profiles.member_directory(DATA, cloud.origin, account['id'])


def register_team_device(team_id):
    state = cloud.load()
    device = cloud.authenticated(
        f'teams/{team_id}/devices/register',
        {
            'installation_id': state['installation_id'],
            'name': platform.node()[:100] or 'R0Browser',
            'platform': KERNEL_PLATFORM_ID,
        },
    )
    device_id = device.get('device_id')
    if not device_id:
        raise ValueError('团队设备注册失败，请刷新登录后重试')
    return team_profiles.canonical_uuid(device_id)


def team_publish_sources():
    cloud_profiles = cloud.authenticated('client/profiles')['profiles']
    profile_ids = {uuid.UUID(str(item['id'])).hex for item in cloud_profiles}
    with db() as connection:
        return [
            {'id': item['id'], 'name': json.loads(item['config']).get('name', '')}
            for item in connection.execute('SELECT id,config FROM profiles ORDER BY created DESC')
            if item['id'] in profile_ids
        ]


def reap_team_workers():
    for (path, profile), process in tuple(TEAM_WORKERS.items()):
        if process.poll() is not None:
            team_profiles.fail_runtime(path, profile)
            del TEAM_WORKERS[path, profile]


def team_workspace_details(team_id):
    reap_team_workers()
    path = team_profiles.runtime_directory(team_member_directory(), team_id)
    groups = cloud.authenticated(f'teams/{team_id}/groups')
    profiles = cloud.authenticated(f'teams/{team_id}/profiles')
    local_profiles = []
    for item in profiles:
        status = team_profiles.runtime_status(
            path, uuid.UUID(str(item['id'])).hex, HEARTBEAT_STOP_STALE_SECONDS
        )
        local_profiles.append({
            'id': item['id'],
            'group_id': item['group_id'],
            'name': item['name'],
            'revision': item['revision'],
            'status': status,
            'error': '浏览器未能正常运行，请检查本机内核和启动授权。' if status == 'error' else '',
        })
    return {
        'groups': [{'id': item['id'], 'name': item['name']} for item in groups],
        'profiles': local_profiles,
    }


def publish_team_profile(team_id, body):
    source = team_profiles.canonical_uuid(body.get('source_profile_id'))
    local = row(uuid.UUID(source).hex)
    config = json.loads(local['config'])
    allowed = team_profiles.portable_configuration({**config, 'platform': KERNEL_PLATFORM_ID})
    response = cloud.authenticated(
        f'teams/{team_id}/profiles',
        {
            'source_profile_id': source,
            'group_id': team_profiles.canonical_uuid(body.get('group_id')),
            'device_id': register_team_device(team_id),
            'name': str(config.get('name', '')),
            'request_id': team_profiles.canonical_uuid(body.get('request_id')),
            'configuration': allowed,
        },
    )
    return {'id': response['id']}


def start_team_profile(team_id, profile_id):
    path = team_profiles.runtime_directory(team_member_directory(), team_id)
    pid = uuid.UUID(profile_id).hex
    reap_team_workers()
    if team_profiles.runtime_status(path, pid, HEARTBEAT_STOP_STALE_SECONDS) in ACTIVE:
        raise ValueError('此团队环境已在当前设备运行')
    launch_path = f'teams/{team_id}/profiles/{profile_id}'
    metadata = cloud.authenticated(f'{launch_path}/launch-metadata')
    if metadata.get('platform') != KERNEL_PLATFORM_ID:
        raise ValueError('此团队环境不支持当前设备平台')
    kernel_version = metadata.get('kernel_version')
    if not kernel_version:
        raise ValueError('团队环境缺少内核版本，请联系团队负责人')
    kernels.resolve(kernel_version)
    launch = cloud.authenticated(
        f'{launch_path}/launch',
        {'device_id': register_team_device(team_id)},
    )
    portable = team_profiles.portable_configuration(launch['configuration'])
    if portable['platform'] != KERNEL_PLATFORM_ID:
        raise ValueError('此团队环境不支持当前设备平台')
    if portable['kernel_version'] != kernel_version:
        kernels.resolve(portable['kernel_version'])
    config = validate(
        {
            **portable,
            'platform': team_profiles.TEAM_HOST_PLATFORMS[KERNEL_PLATFORM_ID],
            'name': launch['name'],
            'language_auto': False,
        }
    )
    ticket = normalize_api_key(launch['api_key'])
    if not ticket.startswith('r0k_team_'):
        raise ValueError('团队环境启动授权无效')
    team_profiles.prepare_runtime(
        path, pid, config, HEARTBEAT_STOP_STALE_SECONDS, next_worker_id
    )
    try:
        worker_command = (
            [sys.executable, '--worker', pid]
            if FROZEN
            else [sys.executable, str(Path(__file__).resolve()), '--worker', pid]
        )
        # The team launch authorization lives only in the child process.
        with open(path / 'kernel.log', 'ab') as log:
            process = subprocess.Popen(
                worker_command,
                cwd=ROOT if FROZEN else path,
                stdout=log,
                stderr=log,
                env=dict(
                    os.environ,
                    CLEARCOTE_MANAGER_DATA=str(path),
                    R0_TEAM_WORKER='1',
                    R0_API_BASE=cloud.origin,
                    R0_API_KEY=ticket,
                ),
                **background_kwargs(),
            )
    except OSError as exc:
        team_profiles.fail_runtime(path, pid)
        raise ValueError('团队环境工作进程无法启动') from exc
    TEAM_WORKERS[path, pid] = process
    return {'ok': True}


def close_team_profile(team_id, profile_id):
    path = team_profiles.runtime_directory(team_member_directory(), team_id)
    team_profiles.close_runtime(path, uuid.UUID(profile_id).hex)
    return {'ok': True}


def close_team_workers():
    for (path, pid), process in TEAM_WORKERS.items():
        if process.poll() is None:
            team_profiles.close_runtime(path, pid)
    deadline = time.monotonic() + 10
    for process in TEAM_WORKERS.values():
        if process.poll() is None:
            try:
                process.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired as exc:
                raise ValueError('团队环境仍在关闭，请稍后再切换账号') from exc
    TEAM_WORKERS.clear()


class Handler(BaseHTTPRequestHandler):
    AUTH_OPERATIONS = {
        '/api/cloud/register': 'register',
        '/api/cloud/register-code': 'register_code',
        '/api/cloud/recovery-code': 'recovery_code',
        '/api/cloud/recovery-reset': 'recovery_reset',
        '/api/cloud/login': 'login',
    }

    def log_message(self, *_):
        pass

    def reply(self, value, code=200):
        data = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def reply_empty(self, code=202):
        self.send_response(code)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def trusted(self):
        expected = f'127.0.0.1:{self.server.server_port}'
        return (
            self.headers.get('Host') == expected
            and self.headers.get('Origin', f'http://{expected}') == f'http://{expected}'
            and self.headers.get('Sec-Fetch-Site', 'same-origin') not in ('cross-site',)
        )

    def mcp_authorized(self):
        expected = f'127.0.0.1:{self.server.server_port}'
        token = self.headers.get('r0-api-key', '')
        return (
            self.headers.get('Host') == expected
            and bool(MCP_TOKEN)
            and hmac.compare_digest(token, MCP_TOKEN)
        )

    def handle_mcp(self):
        if not self.mcp_authorized():
            return self.reply({'error': 'MCP 本地令牌无效'}, 401)
        content_type = self.headers.get('Content-Type', '').split(';', 1)[0].strip().lower()
        if content_type != 'application/json':
            return self.reply({'error': 'MCP 请求必须使用 application/json'}, 415)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if size <= 0 or size > 200000:
                raise ValueError('MCP 请求内容过大或为空')
            payload = json.loads(self.rfile.read(size))
            response = mcp_request(payload)
            if response is None:
                return self.reply_empty()
            return self.reply(response)
        except (ValueError, json.JSONDecodeError) as exc:
            return self.reply(
                {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32600, 'message': str(exc)}}, 400
            )
        except Exception:
            return self.reply(
                {
                    'jsonrpc': '2.0',
                    'id': None,
                    'error': {'code': -32603, 'message': 'MCP 服务处理失败'},
                },
                500,
            )

    def do_GET(self):
        if self.path == '/mcp':
            return self.reply({'error': 'MCP 仅接受 POST JSON-RPC 请求'}, 405)
        if not self.trusted():
            return self.reply({'error': '拒绝外部来源'}, 403)
        if self.path == '/api/locale':
            return self.reply({'language': ui_language().replace('_', '-')})
        if self.path == '/api/ui-window':
            # The window host of macOS asks whether the window of the manager
            # has to step aside for an environment.
            return self.reply(manager_ui_window_state())
        if self.path == '/api/state':
            state = listing()
            state['mcp_url'] = f'http://127.0.0.1:{self.server.server_port}/mcp'
            return self.reply(state)
        if self.path == '/api/proxies':
            return self.reply({'proxies': saved_proxies()})
        if self.path == '/api/proxy-sites':
            # The sites a proxy can be checked with. They are named here, so
            # the interface does not have to know them.
            return self.reply(proxy_sites())
        if self.path == '/api/groups':
            return self.reply({'groups': saved_groups()})
        if self.path == '/api/client-update':
            return self.reply(client_updater.state())
        if self.path == '/api/client-update/check':
            return self.reply(client_updater.check())
        if self.path == '/api/mcp/config':
            return self.reply(mcp_config(self.server.server_port))
        if self.path == '/api/kernels':
            return self.reply(kernels.state(refresh_releases=False))
        if self.path == '/api/kernels/check':
            return self.reply(kernels.state(refresh_releases=True))
        if self.path.startswith('/api/kernels/jobs/'):
            try:
                return self.reply(kernels.job(self.path.rsplit('/', 1)[1]))
            except ValueError as exc:
                return self.reply({'error': str(exc)}, 404)
        if self.path == '/api/fingerprint-templates':
            try:
                return self.reply(fingerprint_templates_payload())
            except ValueError as exc:
                return self.reply({'error': str(exc)}, 400)
        if self.path == '/api/cloud/expansions':
            try:
                return self.reply(cloud.expansions())
            except ValueError as exc:
                return self.reply({'error': str(exc)}, 400)
        if self.path == '/api/cloud/mode':
            return self.reply(cloud.mode_info())
        if self.path == '/api/team-invitations':
            try:
                with cloud.lock:
                    require_team_invitation_account(
                        self.headers.get('X-R0-Account-Id'), self.headers.get('X-R0-Cloud-Origin')
                    )
                    return self.reply(cloud.authenticated('teams/invitations/inbox'))
            except ValueError as exc:
                return self.reply({'error': str(exc)}, getattr(exc, 'status', 400))
        if self.path == '/api/team-workspaces' or self.path.startswith('/api/team-workspaces/'):
            try:
                with cloud.lock:
                    if self.path == '/api/team-workspaces':
                        return self.reply(cloud.authenticated('teams'))
                    if self.path == '/api/team-workspaces/publish-sources':
                        return self.reply(team_publish_sources())
                    team_id = team_profiles.canonical_uuid(self.path.rsplit('/', 1)[1])
                    return self.reply(team_workspace_details(team_id))
            except (ValueError, KeyError) as exc:
                return self.reply({'error': str(exc)}, 400)
        if self.path == '/api/cloud/info':
            try:
                return self.reply(cloud.info())
            except ValueError as exc:
                return self.reply({'error': str(exc)}, 400)
        if self.path == '/api/cloud/plans':
            try:
                return self.reply(cloud.http('public/plans'))
            except ValueError as exc:
                return self.reply({'error': str(exc)}, 400)
        if self.path == '/api/cloud/registration-trial':
            try:
                return self.reply(cloud.http('public/registration-trial'))
            except ValueError as exc:
                return self.reply({'error': str(exc)}, 400)
        if self.path in ('/api/cloud/payments/options', '/api/cloud/payments/orders'):
            try:
                return self.reply(cloud.payments(self.path.rsplit('/', 1)[1]))
            except ValueError as exc:
                return self.reply({'error': str(exc)}, 400)
        if self.path == '/api/cloud/releases':
            try:
                return self.reply(cloud.releases())
            except ValueError as exc:
                return self.reply({'error': str(exc)}, 400)
        path = urlparse(self.path).path
        base = MANAGER_RESOURCES / 'dist'
        file = (base / path.lstrip('/')).resolve() if path != '/' else base / 'index.html'
        if not file.is_relative_to(base.resolve()) or not file.is_file():
            return self.reply({'error': '文件不存在，请先构建前端'}, 404)
        data = file.read_bytes()
        self.send_response(200)
        # Windows registry MIME associations vary between destination PCs.
        # Serve bundled web assets with their standard types on every machine.
        asset_types = {
            '.svg': 'image/svg+xml',
            '.js': 'text/javascript',
            '.css': 'text/css',
            '.html': 'text/html',
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.ico': 'image/x-icon',
            '.woff': 'font/woff',
            '.woff2': 'font/woff2',
        }
        content_type = (
            asset_types.get(file.suffix.lower())
            or mimetypes.guess_type(str(file))[0]
            or 'application/octet-stream'
        )
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header(
            'Content-Security-Policy',
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        # Serialize shutdown with UI and MCP mutations, including worker creation.
        with LIFECYCLE_LOCK:
            if SHUTTING_DOWN:
                return self.reply({'error': '管理器正在退出，请勿重复操作'}, 503)
            return self._dispatch_post()

    def _dispatch_post(self):
        if self.path == '/mcp':
            return self.handle_mcp()
        # A manual diagnostic spends most of its time sending the bounded ZIP
        # directly to Qiniu. CloudAccount locks its two short authenticated
        # calls itself; do not block unrelated account operations during the upload.
        if self.path in ('/api/diagnostics/full', '/api/kernels/check'):
            return self._post()
        with cloud.lock:
            return self._post()

    def _post(self):
        global SHUTTING_DOWN
        if not self.trusted() or self.headers.get('Content-Type') != 'application/json':
            return self.reply({'error': '拒绝外部来源或无效请求类型'}, 403)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if size > 100000 or size < 0:
                raise ValueError('请求内容过大')
            body = json.loads(self.rfile.read(size) or '{}')
            if not isinstance(body, dict):
                raise ValueError('请求格式错误')
            if self.path == '/api/manager/shutdown':
                if not MCP_TOKEN or not hmac.compare_digest(
                    self.headers.get('r0-api-key', ''), MCP_TOKEN
                ):
                    return self.reply({'error': '退出管理器需要本机令牌'}, 403)
                with db() as c:
                    active = c.execute(
                        "SELECT COUNT(*) FROM profiles WHERE status IN ('starting','running','stopping')"
                    ).fetchone()[0]
                if active:
                    return self.reply(
                        {'error': '请先关闭所有浏览器环境，等待停止后再退出管理器'}, 409
                    )
                client_updater.prepare_shutdown()
                try:
                    kernels.prepare_shutdown()
                except Exception:
                    client_updater.stopping = False
                    raise
                SHUTTING_DOWN = True
                try:
                    self.reply({'ok': True, 'shutting_down': True}, 202)
                finally:
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            if self.path == '/api/manager/show':
                # A second start of the client asks the running manager to
                # show its window, so the window is opened exactly once.
                return self.reply(show_manager_window(body))
            if self.path == '/api/proxy-locate':
                # The position is read through the proxy itself, so it
                # belongs to the environment and not to this computer. The
                # credential of the proxy is used for the lookup only and is
                # never stored by it.
                return self.reply(proxy_locate(body))
            if self.path == '/api/proxy-parse':
                # The text of the user is read as a proxy, so the shape it
                # comes in does not matter.
                return self.reply(proxy_parse(body))
            if self.path == '/api/proxy-refresh':
                # The provider of the proxy is asked for a new address of it.
                return self.reply(proxy_refresh(body))
            if self.path == '/api/proxy-check':
                # The proxy is asked what address the world sees, and the way
                # that works is found on the way.
                return self.reply(proxy_check(body))
            if self.path == '/api/client-update/download':
                result = client_updater.start_download(body.get('asset_id'))
                record_manager_event('CLIENT_UPDATE_DOWNLOAD', asset_id=body.get('asset_id'))
                return self.reply(result, 202)
            if self.path == '/api/client-update/install':
                if not MCP_TOKEN or not hmac.compare_digest(
                    self.headers.get('r0-api-key', ''), MCP_TOKEN
                ):
                    return self.reply({'error': '安装更新需要本机令牌'}, 403)
                with db() as c:
                    active = c.execute(
                        "SELECT COUNT(*) FROM profiles WHERE status IN ('starting','running','stopping')"
                    ).fetchone()[0]
                if active:
                    return self.reply({'error': '请先关闭所有浏览器环境，再安装客户端更新'}, 409)
                kernels.prepare_shutdown()
                try:
                    result = client_updater.launch_install(
                        body.get('job_id'), self.server.server_port
                    )
                except Exception:
                    kernels.shutting_down = False
                    raise
                SHUTTING_DOWN = True
                try:
                    self.reply(result, 202)
                finally:
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            if self.path == '/api/diagnostics/full':
                kernel_state = kernels.state(include_releases=False)
                return self.reply(
                    upload_full_bundle(
                        cloud,
                        DATA,
                        MANAGER_VERSION,
                        kernel_version=kernel_state.get('current_version') or '',
                    )
                )
            if self.path == '/api/cloud/mode':
                if client_updater.busy():
                    raise ValueError('请等待客户端更新下载完成，再切换服务模式')
                if any(
                    p['status'] in ('starting', 'running', 'stopping')
                    for p in listing()['profiles']
                ):
                    raise ValueError('请先关闭正在运行的浏览器环境，再切换服务模式')
                with cloud.lock:
                    close_team_workers()
                    return self.reply(cloud.set_mode(body.get('mode')))
            if self.path in (
                '/api/cloud/expansions/quote',
                '/api/cloud/expansions/orders',
                '/api/cloud/expansions/checkout',
            ):
                return self.reply(cloud.expansions(self.path.rsplit('/', 1)[1], body))
            if self.path.startswith('/api/cloud/payments/'):
                return self.reply(cloud.payments(self.path[len('/api/cloud/payments/') :], body))
            if self.path in self.AUTH_OPERATIONS:
                operation = self.AUTH_OPERATIONS[self.path]
                with cloud.auth_network_log.capture(operation):
                    if operation == 'register':
                        result = cloud.register(body, self.headers.get('User-Agent'))
                    elif operation == 'login':
                        with cloud.lock:
                            close_team_workers()
                            result = cloud.login(body)
                        record_manager_event('MANAGER_LOGIN')
                    elif operation == 'register_code':
                        result = cloud.register_code(body)
                    elif operation == 'recovery_code':
                        result = cloud.recovery_code(body)
                    else:
                        result = cloud.recovery_reset(body)
                return self.reply(result)
            if self.path == '/api/cloud/logout':
                with cloud.lock:
                    close_team_workers()
                    return self.reply(cloud.logout())
            if self.path == '/api/mcp/token/rotate':
                rotate_mcp_token()
                return self.reply(mcp_config(self.server.server_port))
            if self.path == '/api/kernels/check':
                return self.reply(kernels.state(refresh_releases=True))
            if self.path == '/api/kernels/download':
                result = kernels.start_download(body.get('asset_id'))
                record_manager_event('KERNEL_DOWNLOAD', asset_id=body.get('asset_id'))
                return self.reply(result, 202)
            kernel_parts = self.path.strip('/').split('/')
            if len(kernel_parts) == 4 and kernel_parts[:2] == ['api', 'kernels']:
                version, operation = kernel_parts[2], kernel_parts[3]
                if operation == 'activate':
                    kernel = kernels.activate(version)
                    event('浏览器内核', '切换默认内核', version)
                    return self.reply({'ok': True, 'kernel': kernel})
                if operation == 'delete':
                    with db() as c:
                        pinned = [
                            json.loads(item['config']).get(
                                'kernel_version', FALLBACK_KERNEL_VERSION
                            )
                            for item in c.execute('SELECT config FROM profiles')
                        ]
                    return self.reply(kernels.delete(version, pinned))
            if self.path == '/api/profiles/export':
                return self.reply(export_profiles(body.get('ids')))
            if self.path == '/api/proxies':
                return self.reply(create_saved_proxy(body))
            if self.path == '/api/proxies/delete-all':
                return self.reply(delete_all_saved_proxies())
            if self.path == '/api/groups':
                return self.reply(create_saved_group(body))
            library_parts = self.path.strip('/').split('/')
            if len(library_parts) == 4 and library_parts[:2] == ['api', 'proxies']:
                if library_parts[3] == 'update':
                    return self.reply(update_saved_proxy(library_parts[2], body))
                if library_parts[3] == 'delete':
                    return self.reply(delete_saved_proxy(library_parts[2]))
            if len(library_parts) == 4 and library_parts[:2] == ['api', 'groups']:
                if library_parts[3] == 'update':
                    return self.reply(update_saved_group(library_parts[2], body))
                if library_parts[3] == 'delete':
                    return self.reply(delete_saved_group(library_parts[2]))
            if self.path.startswith('/api/team-invitations/'):
                parts = self.path.strip('/').split('/')
                if len(parts) == 4 and parts[3] == 'accept':
                    invite_id = team_profiles.canonical_uuid(parts[2])
                    with cloud.lock:
                        if not isinstance(body, dict):
                            raise ValueError('登录账号已切换，请刷新消息。')
                        require_team_invitation_account(body.get('account_id'), body.get('origin'))
                        return self.reply(
                            cloud.authenticated(f'teams/invitations/{invite_id}/accept', {})
                        )
            if self.path.startswith('/api/team-workspaces/'):
                parts = self.path.strip('/').split('/')
                if len(parts) == 4 and parts[3] == 'publish':
                    team_id = team_profiles.canonical_uuid(parts[2])
                    with cloud.lock:
                        return self.reply(publish_team_profile(team_id, body))
                if len(parts) == 6 and parts[3] == 'profiles':
                    team_id = team_profiles.canonical_uuid(parts[2])
                    profile_id = team_profiles.canonical_uuid(parts[4])
                    if parts[5] == 'open':
                        with cloud.lock:
                            return self.reply(start_team_profile(team_id, profile_id))
                    if parts[5] == 'stop':
                        with cloud.lock:
                            return self.reply(close_team_profile(team_id, profile_id))
                return self.reply({'error': '接口不存在'}, 404)
            if self.path == '/api/profiles':
                return self.reply(create_profile(body))
            parts = self.path.strip('/').split('/')
            if len(parts) == 4 and parts[:2] == ['api', 'profiles']:
                return self.reply(action(parts[2], parts[3], body))
            return self.reply({'error': '接口不存在'}, 404)
        except (ValueError, KeyError) as exc:
            # An error that the client shows a dialog of its own for carries
            # a code, so the interface can tell it apart from a plain failure.
            payload = {'error': str(exc)}
            code = getattr(exc, 'code', '')
            if code:
                payload['code'] = code
            self.reply(payload, 400)
        except Exception:
            self.reply({'error': '操作失败，请检查本地服务状态'}, 500)


def manager_is_running(port, timeout=3, attempts=4):
    """Ask the running manager whether it is there.

    The service can be busy for a while with an environment that starts or
    stops, and a single short answer is then no proof that it is not
    running. A start that gives up too early ends with the message that
    another manager owns the data directory, while the manager of the user is
    busy and comes back a moment later.

    The answer of another program on the port is refused, so a program that
    is not this one is never taken for the manager.
    """
    for attempt in range(max(1, attempts)):
        try:
            with urlrequest.urlopen(
                f'http://127.0.0.1:{port}/api/state', timeout=timeout
            ) as response:
                payload = json.load(response)
        except (OSError, urlrequest.URLError):
            payload = None
        else:
            validate_peer(payload, DATA, MANAGER_VERSION, MANAGER_EXECUTABLE)
            return True
        if attempt + 1 < attempts:
            time.sleep(1.5)
    return False


def desktop_manager_is_running(port):
    try:
        if manager_is_running(port):
            return True
    except ManagerVersionMismatch as exc:
        if sys.platform != 'win32' or not take_over_old_manager(
            port, DATA, DB, KERNEL_INSTALL_ROOT, MANAGER_VERSION, exc.peer
        ):
            raise
        return manager_is_running(port, attempts=1)
    if sys.platform == 'win32' and take_over_old_manager(
        port, DATA, DB, KERNEL_INSTALL_ROOT, MANAGER_VERSION
    ):
        return manager_is_running(port, attempts=1)
    return False


def find_ui_browser():
    """Return an installed Chromium based browser that can host the UI."""
    from platform_compat import find_ui_browser as _find_ui_browser

    return _find_ui_browser()


def kernel_ui_executable():
    """Return the manager's own Chromium kernel when it is installed.

    The kernel index is read directly so a second manager process can open the
    window without touching the kernel registry or starting a download.
    """
    try:
        data = json.loads((DATA / 'kernels' / 'index.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get('installed'), dict):
        return None
    versions = []
    current = str(data.get('current_version') or '')
    if current:
        versions.append(current)
    versions.extend(str(version) for version in data['installed'])
    for version in versions:
        major = version.split('.', 1)[0]
        executable = kernel_executable_path(KERNEL_INSTALL_ROOT / f'chrome_{major}' / version)
        if executable and executable.is_file():
            return executable
    return None


def windows_window_handle(pid, *, class_name=None):
    """Return a visible window of the given process on Windows."""
    if sys.platform != 'win32' or not pid:
        return 0
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return 0
    user32 = ctypes.windll.user32
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    handles = []
    class_buffer = ctypes.create_unicode_buffer(128)

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value != pid or not user32.IsWindowVisible(hwnd):
            return True
        if class_name:
            if not user32.GetClassNameW(hwnd, class_buffer, len(class_buffer)):
                return True
            if class_buffer.value != class_name:
                return True
        handles.append(hwnd)
        return False

    try:
        user32.EnumWindows(visit, 0)
    except Exception:
        return 0
    return handles[0] if handles else 0


def manager_ui_window_kind(title):
    """Tell the own window of the manager from a tab of a browser of the user.

    The own window shows the name of the manager page and nothing else. A tab
    of a normal browser shows the same name with the name of the browser
    behind it, and that window belongs to the user.

    The interface can be in Chinese or in English, and the page puts that name
    in the title of the window. Both names are the manager.
    """
    for known in MANAGER_UI_TITLES:
        if title == known:
            return 'own'
    for known in MANAGER_UI_TITLES:
        for suffix in MANAGER_UI_TAB_SUFFIXES:
            if title.startswith(known + suffix):
                return 'tab'
    return ''


def manager_ui_windows():
    """Return the windows that show the manager.

    The window of the manager is a window of a browser of the system. A
    browser that is already running takes the address of the manager over and
    the process that was started for it leaves at once, so the window does not
    belong to the process that opened it. The title of the window is the name
    of the manager page, and that is the same for every window of the
    manager.

    A tab of a normal browser shows the same name with the name of the browser
    behind it. Such a window is a window of the manager as well, so the
    manager knows that it is already on the screen and does not open a second
    one. It belongs to the user and holds their other tabs, so it is reported
    as a window that must not be closed.

    Every entry is (handle, owner process, may be closed).
    """
    if sys.platform != 'win32':
        return []
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return []
    try:
        user32 = ctypes.windll.user32
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.DWORD),
        ]
    except Exception:
        return []
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length:
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            title = buffer.value
            kind = manager_ui_window_kind(title)
            if not kind:
                return True
            owner = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            found.append((int(hwnd), int(owner.value), kind == 'own'))
        return True

    try:
        user32.EnumWindows(visit, 0)
    except Exception:
        return []
    return found


def window_title(handle):
    """The title of a window (Windows only)."""
    if sys.platform != 'win32' or not handle:
        return ''
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        length = user32.GetWindowTextLengthW(handle)
        if not length:
            return ''
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(handle, buffer, length + 1)
        return buffer.value
    except Exception:
        return ''


def window_is_manager_ui(handle):
    """True when the window is the own window of the manager.

    Only such a window may be closed. A window of a browser of the user holds
    their other tabs, so it is never touched.
    """
    return window_title(handle) in MANAGER_UI_TITLES


def manager_ui_window_state():
    """Say whether the window of the manager has to step aside.

    The window of the manager stays while an environment runs, so the answer
    is always that it does not have to step aside. The window host of macOS
    reads that answer and keeps its window where it is.
    """
    return {'hidden': bool(UI_WINDOW.get('hidden'))}


def prepare_manager_ui_for_environment(pid, port):
    """Keep the window of the manager while an environment runs.

    The window of the manager used to be closed once the environment ran, so
    that only the browser of the environment was in front of the user. The
    user lost the manager while the environment was open, and the window that
    came back afterwards was a new one, so every round of starting and
    stopping an environment left one more window of the browser behind.

    The browser of the environment opens after the window of the manager, so
    it comes in front of it on its own. The window of the manager therefore
    stays where it is, and the user can go back to it at any time.
    """
    try:
        wait_for_profile(pid, {'running'}, timeout=180)
    except Exception:
        # A failed environment keeps the window of the manager as it is, so
        # the reason of the failure stays in front of the user.
        return
    append_worker_diagnostic(
        'manager_window_kept_for_environment',
        stage='environment_running',
        pid=pid,
    )


def primary_windows_work_area():
    """Return the primary display bounds excluding the taskbar."""
    if sys.platform != 'win32':
        return None

    import ctypes
    from ctypes import wintypes

    area = wintypes.RECT()
    if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(area), 0):
        return area.left, area.top, area.right, area.bottom  # SPI_GETWORKAREA
    return None


def center_browser_window(pid):
    """Center a normal Chrome window, and return whether its handle was found."""
    handle = windows_window_handle(pid, class_name='Chrome_WidgetWin_1')
    if not handle:
        return False

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsZoomed.argtypes = [wintypes.HWND]
    if user32.IsIconic(handle) or user32.IsZoomed(handle):
        return True
    area = primary_windows_work_area()
    if area is None:
        return True
    window = wintypes.RECT()
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    if not user32.GetWindowRect(handle, ctypes.byref(window)):
        return True

    left, top, right, bottom = area
    width, height = window.right - window.left, window.bottom - window.top
    x = left + max(right - left - width, 0) // 2
    y = top + max(bottom - top - height, 0) // 2
    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.UINT,
    ]
    # SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE
    user32.SetWindowPos(handle, None, x, y, 0, 0, 0x0015)
    return True


async def center_browser_window_on_start(process):
    # Chrome can expose CDP before opening a native window. Allow time for
    # the startup page to create a window if the kernel doesn't open one.
    deadline = time.monotonic() + START_PAGE_WINDOW_WAIT_SECONDS + 15
    while time.monotonic() < deadline and process.poll() is None:
        if center_browser_window(process.pid):
            return
        await asyncio.sleep(0.2)


def manager_window_arguments():
    """Size and center a new window within the Windows desktop work area."""
    width, height = 1440, 960
    area = primary_windows_work_area()
    if area is None:
        return [f'--window-size={width},{height}']

    left, top, right, bottom = area
    work_width, work_height = right - left, bottom - top
    width, height = min(width, work_width), min(height, work_height)
    x = left + (work_width - width) // 2
    y = top + (work_height - height) // 2
    return [f'--window-size={width},{height}', f'--window-position={x},{y}']


def launch_ui_window(executable, url, profile_name):
    """Open the manager UI in its own application window.

    The window host runs with its sandbox intact: Chromium flags the sandbox
    off as an unsupported command line switch and shows a warning banner, and
    the manager has no reason to weaken the host browser.
    """
    profile = DATA / profile_name
    profile.mkdir(parents=True, exist_ok=True)
    # The window host is a windowed program as well; without a console to
    # write to, Windows would open one in front of the user.
    host_log = open(DATA / 'logs' / 'manager-ui.log', 'ab')
    try:
        process = subprocess.Popen(
            [
                str(executable),
                f'--app={url}',
                f'--user-data-dir={profile}',
                '--no-first-run',
                '--no-default-browser-check',
                *manager_window_arguments(),
            ],
            stdout=host_log,
            stderr=host_log,
            **background_kwargs(),
        )
        UI_WINDOW.update(
            {'process': process, 'pid': process.pid, 'hwnd': 0, 'closed': False}
        )
        # The window of the manager is on its way now. A start that comes
        # right after this one waits for it instead of opening a second one.
        UI_WINDOW['opening'] = True
        # Every window gets a number of its own, so a watchdog of an older
        # window can tell that it is not the window the user sees any more.
        UI_WINDOW['generation'] = int(UI_WINDOW.get('generation') or 0) + 1
        return process
    finally:
        host_log.close()


def wait_for_manager_ui_window(timeout=10):
    """Wait for the window of the manager to appear.

    A browser that is already running takes the address of the manager over
    and opens the window in its own process. That window needs a moment to
    appear, and a window that is missed because of it leaves the user with the
    address of the manager in the default browser next to the window that is
    already there.
    """
    deadline = time.monotonic() + timeout
    while True:
        for handle, _owner, closable in manager_ui_windows():
            if closable:
                UI_WINDOW['hwnd'] = handle
                UI_WINDOW['opening'] = False
                return True
        if manager_ui_window_visible():
            # The manager is a tab of a browser of the user. That window is
            # not closed by the service, so there is no handle to remember.
            UI_WINDOW['opening'] = False
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.2)


def watch_ui_window(process, url, timeout=180):
    """Hand the manager to the default browser when the window host dies.

    Some images refuse to start a window host at all. The manager must still
    open, so the default browser takes over instead of leaving an empty
    desktop behind.

    A browser that was already running takes the address of the manager over
    and the process that was started for it leaves at once. That is a normal
    handover and not a failure, so the default browser does not open a second
    manager next to the window that is already there.

    A window that the user closed is not a failure either. The window host
    leaves with it, so the default browser must not open the address of the
    manager behind the back of the user: that window shows a raw address
    instead of the manager, and it is the extra window the user complains
    about.
    """
    generation = int(UI_WINDOW.get('generation') or 0)
    deadline = time.monotonic() + timeout
    saw_window = False
    while time.monotonic() < deadline:
        # The window belongs to the browser that showed it, which is not
        # always the process that was started for it. Whether the window was
        # on the screen is a question of its own: a window whose handle is
        # already known still is a window the user has seen.
        for handle, owner, closable in manager_ui_windows():
            if not closable:
                continue
            saw_window = True
            if not UI_WINDOW.get('hwnd'):
                UI_WINDOW['hwnd'] = handle
                UI_WINDOW['pid'] = owner
            break
        if process.poll() is not None:
            if UI_WINDOW.get('closed'):
                # The window was closed on purpose, because an environment
                # took its place. The service stays up and opens the window
                # again when that environment is closed.
                return
            if int(UI_WINDOW.get('generation') or 0) != generation:
                # A newer window was opened, so this window is not the one
                # the user sees any more.
                return
            UI_WINDOW['hwnd'] = 0
            if wait_for_manager_ui_window(10):
                # The browser that was already running took the address over,
                # so the manager is on the screen and nothing is missing.
                append_worker_diagnostic(
                    'manager_window_handed_over',
                    stage='ui_host_handover',
                    url=url,
                )
                return
            UI_WINDOW['opening'] = False
            if saw_window:
                # The window was on the screen and is gone.
                if process.poll() == 0:
                    # The host left the way it usually does, so the user
                    # closed the window. Nothing is opened behind their back.
                    append_worker_diagnostic(
                        'manager_window_closed_by_user',
                        stage='ui_host_closed',
                        url=url,
                    )
                    return
                # The host died in a way it should not. The manager comes back
                # in a window of its own instead of as a raw address in the
                # browser of the user.
                append_worker_diagnostic(
                    'manager_window_host_crashed',
                    level='WARNING',
                    stage='ui_host_crashed',
                    url=url,
                )
                try:
                    open_manager_window(urlparse(url).port or SERVER_PORT)
                except Exception:
                    pass
                return
            append_worker_diagnostic(
                'manager_window_host_died',
                level='WARNING',
                stage='ui_host_default_browser',
                url=url,
            )
            try:
                open_external(url)
            except OSError:
                pass
            return
        time.sleep(0.5)
    # The host is still running but showed no window in all that time, so the
    # window is not on its way any more and a later start may open one.
    UI_WINDOW['opening'] = False


def launch_webview_window(executable, url):
    """Open the manager UI in the bundled WKWebView window host (macOS).

    The host is a standalone window, the same shape the Windows build gets
    from the system browser in application mode, and it needs no installed
    browser at all. The interpreter of the running service is handed over, so
    the host restarts the service with the same runtime when it has to.
    """
    host_log = open(DATA / 'logs' / 'manager-ui.log', 'ab')
    try:
        return subprocess.Popen(
            [str(executable), '--server-python', sys.executable, url],
            stdout=host_log,
            stderr=host_log,
            **background_kwargs(),
        )
    finally:
        host_log.close()


def manager_ui_window_visible():
    """True when the manager is on the screen.

    The manager is on the screen when its own window is there, and also when
    the user opened it in a tab of a browser of their own. Both are the same
    manager, so a second window must not be opened next to them.
    """
    if sys.platform != 'win32':
        return False
    return bool(manager_ui_windows())


def bring_manager_ui_to_front():
    """Show the window of the manager again and put it in front."""
    if sys.platform != 'win32':
        return False
    windows = manager_ui_windows()
    own = 0
    other = 0
    for candidate, _owner, closable in windows:
        if closable:
            if not own:
                own = candidate
        elif not other:
            other = candidate
    handle = own or other
    if not handle:
        pid = int(UI_WINDOW.get('pid') or 0)
        handle = int(UI_WINDOW.get('hwnd') or 0) or windows_window_handle(pid)
    if not handle:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.IsWindow.argtypes = [wintypes.HWND]
        if not user32.IsWindow(handle):
            # The window is gone, so there is nothing to bring to the front.
            return False
        user32.ShowWindow(handle, 9)  # SW_RESTORE
        user32.SetForegroundWindow(handle)
        if own:
            # Only the own window of the manager is remembered. A window of a
            # browser of the user holds their other tabs and must never be
            # closed by the service.
            UI_WINDOW['hwnd'] = own
        UI_WINDOW['closed'] = False
        return True
    except Exception:
        return False


def show_manager_window(payload):
    """Show the window of the manager on request of a second start.

    The request carries the same identity that the running manager publishes
    in its state, so only a client of this program and this data directory
    can ask for the window.
    """
    validate_peer(payload, DATA, MANAGER_VERSION, MANAGER_EXECUTABLE)
    try:
        open_manager_window(SERVER_PORT)
    except Exception as exc:
        append_worker_diagnostic(
            'manager_window_show_failed',
            level='WARNING',
            error=str(exc)[:200],
        )
        return {'ok': False, 'visible': False, 'error': str(exc)}
    # The window is opened in the background, so it is not on the screen yet
    # at this moment. That is no failure: the second start only asks for the
    # window, it does not wait for it.
    return {'ok': True, 'visible': manager_ui_window_visible()}


def request_manager_window(port, timeout=8, attempts=3):
    """Ask the running manager to show its window.

    A second start of the client does not open a window of its own. A window
    that is opened a second time belongs to the browser that is already
    running, so the new process would leave the user with a second manager
    window that nothing can close. The running manager shows its own window
    instead, and this process leaves.

    The answer says whether the manager took the request. A second start that
    gets no answer has to tell the user, because a start that ends without a
    window looks like a program that does nothing at all.

    The manager can be busy with an environment that starts, so the question
    is asked more than once before it is given up.
    """
    payload = json.dumps(
        {
            'api_key_auto_on_open': True,
            'data_dir': str(DATA),
            'manager_version': MANAGER_VERSION,
            'manager_executable': str(MANAGER_EXECUTABLE),
        }
    ).encode('utf-8')
    last_error = ''
    for attempt in range(max(1, attempts)):
        request = urlrequest.Request(
            f'http://127.0.0.1:{port}/api/manager/show',
            data=payload,
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        try:
            with urlrequest.urlopen(request, timeout=timeout) as response:
                answer = json.load(response)
            if isinstance(answer, dict) and answer.get('ok'):
                return answer
            last_error = str((answer or {}).get('error') or '管理器没有打开窗口。')
        except (OSError, urlrequest.URLError, ValueError) as exc:
            last_error = str(exc)
        if attempt + 1 < attempts:
            time.sleep(0.8)
    return {'ok': False, 'error': last_error}


def open_manager_window(port):
    """Open the manager as a standalone window.

    macOS uses the bundled WKWebView host, so the client starts as a
    standalone window on a machine that ships no browser at all. Windows uses
    an installed Chrome or Edge, and falls back to its own cloud-delivered
    Chromium kernel when neither is present.
    """
    url = f'http://127.0.0.1:{port}/'
    if manager_ui_window_visible():
        # The window is already open, so it is only put in front instead of
        # opening a second one.
        bring_manager_ui_to_front()
        return
    if UI_WINDOW.get('opening'):
        # A window host is on its way and the browser needs a moment to show
        # its window. A start that comes right after the first one waits for
        # that window instead of opening a second one, so the user is never
        # left with two manager windows.
        if wait_for_manager_ui_window(timeout=10):
            bring_manager_ui_to_front()
            return
        UI_WINDOW['opening'] = False
    webview = webview_host_executable()
    if webview:
        process = launch_webview_window(webview, url)
        append_worker_diagnostic(
            'manager_window_opened', stage='ui_host_webview', host=str(webview), url=url
        )
        threading.Thread(target=watch_ui_window, args=(process, url), daemon=True).start()
        return
    for executable, profile_name, stage in (
        (find_ui_browser(), 'manager-ui-browser', 'ui_host_browser'),
        (kernel_ui_executable(), 'manager-ui-kernel', 'ui_host_kernel'),
    ):
        if not executable:
            continue
        process = launch_ui_window(executable, url, profile_name)
        append_worker_diagnostic(
            'manager_window_opened', stage=stage, host=str(executable), url=url
        )
        threading.Thread(target=watch_ui_window, args=(process, url), daemon=True).start()
        return
    # No window host yet. The kernel downloads automatically, so open the
    # standalone window as soon as it lands instead of handing the manager to
    # the default browser.
    threading.Thread(target=await_kernel_ui_window, args=(port,), daemon=True).start()


def await_kernel_ui_window(port, timeout=900):
    """Wait for the kernel download and open the standalone manager window."""
    url = f'http://127.0.0.1:{port}/'
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(3)
        kernel = kernel_ui_executable()
        if not kernel:
            continue
        process = launch_ui_window(kernel, url, 'manager-ui-kernel')
        append_worker_diagnostic(
            'manager_window_opened',
            stage='ui_host_kernel_after_download',
            host=str(kernel),
            url=url,
        )
        threading.Thread(target=watch_ui_window, args=(process, url), daemon=True).start()
        return
    # The kernel never arrived. Keep the manager reachable in the default browser.
    append_worker_diagnostic(
        'manager_window_fallback', level='WARNING', stage='ui_host_default_browser', url=url
    )
    try:
        open_external(url)
    except OSError:
        pass


def show_desktop_error(message):
    show_error_dialog(str(message))


def bootstrap_runtime(
    worker=False, api_key='', mcp_api_key='', auto_download=True, *, upload_diagnostics=True
):
    """Prepare the manager for its work.

    The desktop client and the headless command line share the same
    preparation: the kernel manager, the client updater, the local secrets
    and the database. Only the window and the listening socket are different
    between them, so they are not part of this function.
    """
    global kernels, client_updater
    kernels = KernelManager(
        DATA,
        cloud,
        KERNEL_INSTALL_ROOT,
        FALLBACK_KERNEL_VERSION,
        legacy_install_roots=LEGACY_KERNEL_ROOTS,
        auto_download=bool(auto_download) and not bool(worker),
        read_only=bool(worker),
        client_version=MANAGER_VERSION,
    )
    kernels.on_kernel_job_finished = resume_kernel_launch
    client_updater = ClientUpdater(
        DATA,
        cloud,
        MANAGER_VERSION,
        MANAGER_EXECUTABLE,
        MANAGER_RESOURCES / 'apply-client-update.ps1',
        packaged=PACKAGED,
    )
    if not worker and upload_diagnostics:
        start_diagnostic_uploader(cloud, DATA)
        cloud.auth_network_log.start_uploader(lambda: cloud.mode, cloud.origins, MANAGER_VERSION)
    configure_api_key(api_key)
    if not (worker and os.environ.get('R0_TEAM_WORKER') == '1'):
        configure_mcp_token(mcp_api_key)
    init()
    return kernels


def run_worker(pid):
    try:
        asyncio.run(worker(pid))
    except BaseException as exc:  # noqa: BLE001 - the failure is written down
        append_worker_diagnostic(
            'browser_worker_crashed',
            level='ERROR',
            pid=pid,
            stage='worker_crashed',
            error_type=type(exc).__name__,
            error=str(exc),
            traceback=traceback.format_exc(),
        )
        os._exit(1)
    # The work of the worker is done and every record is written. The
    # process ends right here, so a thread of the driver that does not
    # come back cannot keep it alive: a worker that stays behind holds
    # the environment, and the next start would leave another one.
    os._exit(0)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--worker')
    parser.add_argument('--desktop', action='store_true')
    parser.add_argument('--port', type=int, default=19740)
    parser.add_argument('--r0-api-key', dest='api_key', default=os.environ.get('R0_API_KEY', ''))
    parser.add_argument(
        '--mcp-api-key', dest='mcp_api_key', default=os.environ.get('R0_MCP_API_KEY', '')
    )
    args = parser.parse_args()
    if not args.worker and args.desktop:
        try:
            if desktop_manager_is_running(args.port):
                # The manager is already running, so it shows its own window.
                # A window that is opened here would belong to the browser
                # that is already running and could not be closed any more.
                answer = request_manager_window(args.port)
                if not answer.get('ok'):
                    # A start that ends without a window looks like a program
                    # that does nothing at all, so the user is told what
                    # happened instead of a window that never appears.
                    show_desktop_error(
                        '管理器后台已经在运行，但它的窗口没有打开。\n'
                        + str(answer.get('error') or '')
                        + '\n请等后台忙完之后，再点一次图标。'
                    )
                raise SystemExit(0)
        except ValueError as exc:
            show_desktop_error(str(exc))
            raise SystemExit(1)
    if not args.worker:
        # One main backend per data directory, even if different ports are used.
        manager_lock = ProcessFileLock(DATA / 'manager.lock', timeout=0)
        try:
            manager_lock.__enter__()
        except ValueError:
            if args.desktop:
                # The manager of the user is holding the data directory, but
                # it did not answer. It is busy with an environment, so the
                # user is asked to try again instead of being told to end a
                # background service that is working.
                show_desktop_error(
                    '管理器后台已经在运行，但它没有回答。\n'
                    '请等后台忙完之后，再点一次图标。'
                )
            raise SystemExit(1)
        # Reserve the listening socket before any auto-download / metadata mutation.
        try:
            httpd = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
        except OSError as exc:
            if args.desktop:
                show_desktop_error(f'管理器无法监听 127.0.0.1:{args.port}\n\n{exc}')
            raise
        # The window of the manager is opened again on that port when an
        # environment is closed.
        SERVER_PORT = httpd.server_port
    try:
        bootstrap_runtime(
            worker=bool(args.worker),
            api_key=args.api_key,
            mcp_api_key=args.mcp_api_key,
        )
    except ValueError as exc:
        parser.error(str(exc))
    if args.worker:
        run_worker(args.worker)
    else:
        kernels.preload_releases()
        rotate_worker_log()
        append_worker_diagnostic(
            'manager_started',
            stage='manager_running',
            manager_pid=os.getpid(),
            manager_version=MANAGER_VERSION,
            manager_executable=str(MANAGER_EXECUTABLE),
            frozen=FROZEN,
            python_version=sys.version,
            platform=platform.platform(),
            windows_version=str(sys.getwindowsversion()) if sys.platform == 'win32' else '',
            data_dir=str(DATA),
            kernel_root=str(KERNEL_INSTALL_ROOT),
            listen=f'127.0.0.1:{args.port}',
        )
        record_manager_event('MANAGER_START')
        if args.desktop:
            threading.Timer(0.35, open_manager_window, args=(args.port,)).start()
        try:
            httpd.serve_forever()
        finally:
            httpd.server_close()
            manager_lock.__exit__(None, None, None)
