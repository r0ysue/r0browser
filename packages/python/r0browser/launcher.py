"""Start an R0Browser kernel and drive it over CDP, without the manager.

The manager is a desktop application with a window, a database and one worker
process per environment. This module is the other end of the same kernel: it
resolves the kernel binary, asks the cloud for an API key and a fingerprint,
writes the fingerprint configuration the kernel reads and hands back a
Playwright browser that is connected to the kernel over CDP.

    from r0browser import launch

    browser = launch()
    page = browser.new_page()
    page.goto('https://example.com/')
    browser.close()

Nothing here needs the manager to be running. The manager's own modules are
reused for everything that has to stay identical to the desktop client: the
cloud account, the kernel download and the proxy chain.
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
import platform as _platform
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from . import core

__all__ = [
    'launch',
    'launch_async',
    'connect',
    'connect_async',
    'R0Browser',
    'AsyncR0Browser',
    'R0BrowserError',
    'KernelNotFoundError',
    'ApiKeyError',
    'FingerprintError',
    'LaunchError',
    'resolve_kernel',
    'resolve_api_key',
    'resolve_fingerprint',
    'default_fingerprint_platform',
    'build_fingerprint_config',
    'write_profile_language',
    'fingerprint_markers',
    'fingerprint_in_place',
    'cloud_login',
]

VERSION_RE = re.compile(r'^\d+\.\d+\.\d+\.\d+$')
# The modules a fingerprint has to carry before the kernel reads it as a set of
# modules instead of a template snapshot.
FINGERPRINT_CORE_MODULES = frozenset(
    {
        'canvas_fp',
        'webgl_fp',
        'gpu_fp',
        'audio_fp',
        'useragent_fp',
        'screen_fp',
        'webgpu_fp',
    }
)
# The sampled generator of the service builds desktop fingerprints only.
SAMPLED_PLATFORMS = ('windows', 'macos', 'macos-arm64', 'macos-intel')
FINGERPRINT_PLATFORMS = ('windows', 'macos', 'macos-arm64', 'macos-intel', 'linux', 'android')
WEBRTC_MODES = ('proxy', 'hide')
CDP_STARTUP_TIMEOUT = 90.0
# The kernel hands its configuration to a renderer when that renderer is
# created, and the first document of a window can be rendered before the kernel
# had a say in it. Such a page keeps showing the values of the machine, and
# loading it again does not help: it is the same renderer. A new tab is a new
# renderer, so the page is opened in a new tab until the fingerprint is in
# place. The licence can take a while to arrive, so the tries are generous.
FINGERPRINT_ATTEMPTS = 6
FINGERPRINT_TIMEOUT_SECONDS = 30.0
# A page can show the fingerprint for a moment and fall back to the values of
# the machine afterwards, so the values are read a second time before a page is
# taken for a page of the environment.
FINGERPRINT_SETTLE_SECONDS = 0.4
# The page the fingerprint is read from. The kernel puts its configuration into
# a document when that document is committed, so ``about:blank`` never shows
# it: such a page keeps the values of the machine even in a browser that is
# fully configured. A ``data:`` document is a real document and needs no
# network, which keeps the check independent of the proxy and of the internet.
DEFAULT_VERIFY_URL = 'data:text/html;charset=utf-8,<title>r0browser</title><h1>r0browser</h1>'

ENV_API_KEY = 'R0_API_KEY'
ENV_CDP_URL = 'R0BROWSER_CDP_URL'
ENV_FINGERPRINT = 'R0BROWSER_FINGERPRINT_CONFIG'
ENV_PLATFORM = 'R0BROWSER_PLATFORM'
ENV_EMAIL = 'R0_EMAIL'
ENV_PASSWORD = 'R0_PASSWORD'
ENV_CDP_HOST = 'R0BROWSER_CDP_HOST'
ENV_CDP_PORT = 'R0BROWSER_CDP_PORT'

_MARKER_SCRIPT = (
    '() => ({'
    ' language: navigator.language,'
    ' timezone: (() => { try {'
    "   return Intl.DateTimeFormat().resolvedOptions().timeZone || '';"
    " } catch (e) { return ''; } })(),"
    ' user_agent: navigator.userAgent'
    '})'
)


# ── errors ──────────────────────────────────────────────────────────────────


class R0BrowserError(RuntimeError):
    """Base class of every error this module raises."""


class KernelNotFoundError(R0BrowserError):
    """No usable kernel binary was found and none could be downloaded."""


class ApiKeyError(R0BrowserError):
    """No API key could be resolved. Without one the kernel loads no fingerprint."""


class FingerprintError(R0BrowserError):
    """No fingerprint configuration could be resolved or built."""


class LaunchError(R0BrowserError):
    """The kernel did not start or did not open its DevTools endpoint."""


# ── manager modules ─────────────────────────────────────────────────────────

_MODULES = {}


def _modules():
    """Import the manager modules this launcher shares with the desktop client.

    The manager package puts its own directory on the import path, because its
    modules import each other by their plain name. Importing the package first
    makes those plain imports work here too.
    """
    if _MODULES:
        return _MODULES
    package = core.load_manager()
    import importlib

    for name in ('platform_compat', 'cloud', 'kernel_manager', 'kernel_launch', 'proxy_chain'):
        try:
            _MODULES[name] = importlib.import_module(name)
        except ImportError as exc:  # pragma: no cover - a broken install
            raise R0BrowserError(
                '管理器模块 %s 无法加载：%s。请重新执行 pip install --upgrade r0browser。'
                % (name, exc)
            ) from None
    _MODULES['package'] = package
    return _MODULES


def _account(cloud_enabled=True):
    """Return the cloud account of this machine, or None when it is switched off."""
    if not cloud_enabled:
        return None
    modules = _modules()
    platform_compat = modules['platform_compat']
    return modules['cloud'].CloudAccount(
        platform_compat.DATA, platform_compat.crypt, online_only=True
    )


def cloud_login(email=None, password=None, *, account_dir=None):
    """Sign in to the cloud for this process and return the account.

    A machine that never ran the desktop client has no account: its tokens live
    in a file only that machine can read, so a Linux server or a container can
    neither read nor write them. This signs in over the same endpoints the
    client uses and keeps the tokens in a directory of its own, so a manager
    that runs on the same machine is never signed out and never signed in by
    this.

    ``email`` and ``password`` fall back to ``R0_EMAIL`` and ``R0_PASSWORD``.
    Pass the result as ``account=`` to :func:`launch`.
    """
    email = str(email or os.environ.get(ENV_EMAIL, '')).strip()
    password = str(password or os.environ.get(ENV_PASSWORD, ''))
    if not email or not password:
        raise ApiKeyError(
            '登录云端需要邮箱和密码（参数 email/password 或环境变量 %s、%s）。'
            '已有 API Key 时，设置 R0_API_KEY 并直接调用 launch()。'
            % (ENV_EMAIL, ENV_PASSWORD)
        )
    modules = _modules()
    platform_compat = modules['platform_compat']
    directory = (
        Path(account_dir) if account_dir else Path(tempfile.mkdtemp(prefix='r0browser-account-'))
    )
    directory.mkdir(parents=True, exist_ok=True)
    account = modules['cloud'].CloudAccount(
        directory, platform_compat.crypt, online_only=True, settings_root=platform_compat.DATA
    )
    try:
        account.login({'email': email, 'password': password})
    except Exception as exc:
        raise ApiKeyError('云端登录失败：%s' % exc) from None
    return account


# ── kernel ──────────────────────────────────────────────────────────────────


def _kernel_archive(entry, executable):
    """Return the archive digest, '' for legacy installs, or None if damaged."""
    if not executable.is_relative_to(entry) or executable.resolve(strict=True) != executable:
        return None
    if not executable.is_file():
        return None
    size = executable.stat().st_size
    if not size:
        return None
    marker = entry / '.r0-kernel.json'
    if marker.is_symlink():
        return None
    if not marker.exists():
        return ''
    manifest = json.loads(marker.read_text('utf-8'))
    if not isinstance(manifest, dict) or manifest.get('version') != entry.name:
        return None
    files = manifest.get('files')
    expected = (
        files.get(executable.relative_to(entry).as_posix()) if isinstance(files, dict) else None
    )
    if type(expected) is not int or expected != size:
        return None
    digest = manifest.get('sha256', '')
    return digest.lower() if isinstance(digest, str) else None


def _installed_kernels(root, archives=None):
    """Return ``(version, executable)`` of every kernel installed under ``root``."""
    platform_compat = _modules()['platform_compat']
    found = []
    try:
        channels = sorted(path for path in Path(root).resolve().glob('chrome_*') if path.is_dir())
    except (OSError, RuntimeError):
        return found
    for channel in channels:
        try:
            if channel.resolve(strict=True) != channel:
                continue
            entries = sorted(path for path in channel.iterdir() if path.is_dir())
        except (OSError, RuntimeError):
            continue
        for entry in entries:
            if (
                not VERSION_RE.fullmatch(entry.name)
                or channel.name != 'chrome_' + entry.name.split('.')[0]
            ):
                continue
            try:
                executable = Path(platform_compat.kernel_executable_path(entry))
                digest = _kernel_archive(entry, executable)
            except (OSError, ValueError, RuntimeError):
                continue
            if digest is not None:
                found.append((entry.name, executable))
                if archives is not None:
                    archives[entry.name] = digest
    return found


def _manager_default(platform, installed, archives):
    """Use the index as a preference only. Never execute an index-supplied path."""
    data = Path(platform.DATA)
    root = Path(platform.KERNEL_INSTALL_ROOT).resolve()
    try:
        index = json.loads((data / 'kernels' / 'index.json').read_text('utf-8'))
        version = index['current_version']
        executable = dict(installed)[version]
        item = index['installed'][version]
        if not isinstance(item, dict) or item.get('external'):
            return None
        if item.get('version', version) != version:
            return None
        if 'platform' in item and item['platform'] != platform.KERNEL_PLATFORM_ID:
            return None
        relative = executable.relative_to(root).as_posix()
        recorded = item.get('path', relative)
        if not isinstance(recorded, str) or recorded.replace('\\', '/') != relative:
            return None
        digest = item.get('sha256', '')
        if not isinstance(digest, str):
            return None
        local = archives[version]
        if digest and local and digest.lower() != local:
            return None
        # When only the binary directory was redirected, the default data
        # index can describe another installation. Require a matching archive.
        if root != data / 'cwd_global' and data == Path(platform.ROAMING_DATA) / 'r0browser':
            if not re.fullmatch(r'[a-f0-9]{64}', local) or digest.lower() != local:
                return None
        return version
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return None


def _version_key(value):
    try:
        return tuple(int(part) for part in str(value).split('.'))
    except ValueError:
        return (0,)


def _download_kernel(version, account, timeout=1800.0):
    """Download and install a kernel with the manager's own downloader."""
    modules = _modules()
    platform_compat = modules['platform_compat']
    kernel_manager = modules['kernel_manager']
    if account is None:
        raise KernelNotFoundError(
            '本机没有已安装的内核，且未启用云端（cloud=False），无法下载。'
            '请运行 r0browser install 或传入 kernel=<内核可执行文件路径>。'
        )
    rows = account.releases()
    if not isinstance(rows, list):
        raise KernelNotFoundError('发布服务返回了无效的内核列表')
    candidates = [
        row
        for row in rows
        if isinstance(row, dict)
        and row.get('kind') == 'kernel'
        and row.get('platform') == platform_compat.KERNEL_PLATFORM_ID
        and VERSION_RE.fullmatch(str(row.get('version', '')).strip())
        and row.get('source') == 'software'
    ]
    if version:
        candidates = [row for row in candidates if str(row.get('version')).strip() == version]
    if not candidates:
        raise KernelNotFoundError(
            '官网没有可自动下载的 %s 内核%s。'
            % (platform_compat.KERNEL_PLATFORM_ID, (' ' + version) if version else '')
        )
    candidates.sort(
        key=lambda row: (bool(row.get('recommended')), _version_key(row.get('version'))),
        reverse=True,
    )
    release = candidates[0]
    manager = kernel_manager.KernelManager(
        platform_compat.DATA,
        account,
        platform_compat.KERNEL_INSTALL_ROOT,
        str(release.get('version') or ''),
        auto_download=False,
        read_only=False,
        client_version=_client_version(),
    )
    from .kernels import download
    try:
        download(manager, release['id'], timeout=timeout)
    except ValueError as exc:
        raise KernelNotFoundError(str(exc)) from exc
    return str(release.get('version') or '')


def _client_version():
    from . import __version__

    return __version__


def resolve_kernel(kernel=None, version=None, download=True, cloud=True, account=None):
    """Return ``(executable, version)`` of the kernel this launcher will start.

    An explicit path or version takes priority over the Manager's active
    kernel, followed by the newest usable local version. When
    nothing is installed and ``download`` is true, the manager's downloader
    installs the recommended release.
    """
    modules = _modules()
    platform_compat = modules['platform_compat']
    if kernel:
        executable = Path(kernel).expanduser()
        if not executable.is_file():
            raise KernelNotFoundError('指定的内核不存在：%s' % executable)
        found_version = version or ''
        if not found_version:
            for candidate in executable.parents:
                if VERSION_RE.fullmatch(candidate.name):
                    found_version = candidate.name
                    break
        return executable, found_version

    root = platform_compat.KERNEL_INSTALL_ROOT
    archives = {}
    installed = _installed_kernels(root, archives)
    if version:
        installed = [item for item in installed if item[0] == version]
    if installed:
        preferred = version or _manager_default(platform_compat, installed, archives)
        selected, executable = max(
            installed, key=lambda item: (item[0] == preferred, _version_key(item[0]))
        )
        return executable, selected

    if not download:
        raise KernelNotFoundError(
            '没有找到已安装的内核（%s）。请先在 R0Browser 管理器里安装内核，'
            '或传入 kernel=<内核可执行文件路径>。' % root
        )
    wanted = _download_kernel(
        version, account if account is not None else _account(cloud_enabled=cloud)
    )
    installed = [item for item in _installed_kernels(root) if not wanted or item[0] == wanted]
    if not installed:
        raise KernelNotFoundError('内核 %s 安装完成后仍未找到可执行文件' % (wanted or ''))
    installed.sort(key=lambda item: _version_key(item[0]), reverse=True)
    return installed[0][1], installed[0][0]


# ── api key ─────────────────────────────────────────────────────────────────


def _credentials_fallback():
    """Return ``(key, source)`` from the in-library acquisition, or ``None``.

    The library can obtain a key on its own: a key or an account it saved
    itself, ``R0_EMAIL`` / ``R0_PASSWORD``, or an interactive prompt. It is only
    asked when the account path of this machine did not yield a key, and a
    failure here never replaces the error the caller would have seen anyway.
    """
    try:
        from . import credentials
    except Exception:
        return None
    try:
        found = credentials.obtain()
    except Exception:
        return None
    key = str(getattr(found, 'api_key', '') or '').strip()
    if not key:
        return None
    return key, 'credentials:' + str(getattr(found, 'source', '') or 'unknown')


def resolve_api_key(api_key=None, cloud=True, account=None):
    """Return ``(key, source)``.

    The kernel loads no fingerprint module without a key, so this is the one
    piece that must never be guessed. ``api_key`` wins, then ``R0_API_KEY``,
    then the key an account reveals: the one passed in, or the cloud account of
    this machine. When this machine has no usable account, the in-library
    acquisition is asked before the error is raised.
    """
    if api_key:
        return str(api_key).strip(), 'argument'
    from_env = os.environ.get(ENV_API_KEY, '').strip()
    if from_env:
        return from_env, 'env:' + ENV_API_KEY
    # An account the caller passed in is the caller's decision: never silently
    # replace it with another one.
    allow_fallback = account is None
    if account is not None:
        source = 'account'
    elif not cloud:
        raise ApiKeyError(
            '未提供 API Key（参数 api_key 或环境变量 %s），且已关闭云端（cloud=False）。'
            '没有 Key 内核不会加载任何指纹模块。' % ENV_API_KEY
        )
    else:
        try:
            account = _account(cloud_enabled=True)
        except Exception:
            if allow_fallback:
                fallback = _credentials_fallback()
                if fallback:
                    return fallback
            raise
        source = 'cloud'
    try:
        key = account.browser_api_key()
    except Exception as exc:
        if allow_fallback:
            fallback = _credentials_fallback()
            if fallback:
                return fallback
        raise ApiKeyError(
            '无法从云端账号取得 API Key：%s。'
            '请运行 r0browser login 或设置环境变量 %s。' % (exc, ENV_API_KEY)
        ) from None
    if not key:
        if allow_fallback:
            fallback = _credentials_fallback()
            if fallback:
                return fallback
        raise ApiKeyError('云端账号没有可用的默认 API Key')
    return key, source


# ── fingerprint ─────────────────────────────────────────────────────────────


def fingerprint_policy(value):
    """Return the template snapshot of a configuration, if it is one."""
    if not isinstance(value, dict):
        return None
    if FINGERPRINT_CORE_MODULES.issubset(value):
        return None
    return value if value.get('platform') else None


def fingerprint_modules_from_policy(policy):
    """Turn a template snapshot into the modules the kernel reads."""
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


def align_voice_language(fingerprint, languages):
    """Use the same voice handling as the desktop client and CLI."""
    if not isinstance(fingerprint.get('voices_fp'), dict):
        return
    core.load_manager()
    from locale_map import align_voice_language as align

    align(fingerprint, languages)


def build_fingerprint_config(
    raw,
    *,
    timezone='',
    language='',
    geo=None,
    webrtc='proxy',
    cdp_anti_detection=True,
    cookies=None,
):
    """Return the configuration the kernel reads, with the local settings applied.

    This is the same post-processing the manager does before every launch: the
    time zone, the languages, the position, the cookies, the WebRTC answer and
    the CDP switch of the environment have to reach the kernel as modules,
    because that is where it looks for them.
    """
    if not isinstance(raw, dict):
        raise FingerprintError('指纹配置必须是对象')
    fingerprint = copy.deepcopy(raw)
    if fingerprint_policy(fingerprint):
        fingerprint.update(fingerprint_modules_from_policy(fingerprint))

    cdp = fingerprint.get('cdp_fp')
    if not isinstance(cdp, dict):
        cdp = {}
        fingerprint['cdp_fp'] = cdp
    cdp['enabled'] = bool(cdp_anti_detection)

    timezone = str(timezone or '').strip()
    if timezone and isinstance(fingerprint.get('timezone_fp'), dict):
        fingerprint['timezone_fp'] = {
            **fingerprint['timezone_fp'],
            'enabled': True,
            'timezone': timezone,
        }

    languages = [value.strip() for value in str(language or '').split(',') if value.strip()]
    if languages:
        module = fingerprint.get('language_fp')
        if not isinstance(module, dict):
            module = {}
        fingerprint['language_fp'] = {
            **module,
            'enabled': True,
            'languages': languages,
            'accept_language': ','.join(languages),
        }
    align_voice_language(fingerprint, languages)

    if isinstance(geo, dict) and geo.get('latitude') is not None:
        fingerprint['geolocation_fp'] = {
            'enabled': True,
            'mode': 'custom',
            'latitude': geo['latitude'],
            'longitude': geo['longitude'],
            'accuracy': geo.get('accuracy', 50),
        }

    if cookies:
        fingerprint['cookie_fp'] = {'enabled': True, 'cookies': list(cookies)}

    webrtc_module = fingerprint.get('webrtc_fp')
    if not isinstance(webrtc_module, dict):
        webrtc_module = {}
    exit_ip = str((geo or {}).get('ip') or '').strip()
    mode = str(webrtc or 'proxy').strip()
    if mode == 'hide':
        webrtc_module.update({'enabled': True, 'mode': 'block', 'ip': ''})
    elif exit_ip:
        webrtc_module.update({'enabled': True, 'mode': 'mask', 'ip': exit_ip})
    else:
        webrtc_module.update({'enabled': True, 'mode': 'block', 'ip': ''})
    fingerprint['webrtc_fp'] = webrtc_module
    return fingerprint


def _load_fingerprint_file(path):
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise FingerprintError('无法读取指纹配置文件 %s：%s' % (path, exc)) from None
    if not isinstance(value, dict):
        raise FingerprintError('指纹配置文件 %s 不是对象' % path)
    return value


def _template_policy(platform, timezone, languages, seed):
    """The snapshot the kernel derives a fingerprint from on platforms without a generator."""
    policy = {
        'platform': platform,
        'timezone': {'mode': 'manual', 'value': timezone or 'Asia/Shanghai'},
        'languages': {'mode': 'manual', 'value': languages},
    }
    if seed:
        policy['seed'] = seed
    return policy


def default_fingerprint_platform():
    """The platform a launch asks the cloud for when the caller names none.

    The service samples fingerprints for Windows and macOS only, and the kernel
    reads modules and nothing else: it derives no fingerprint from a template
    snapshot. Windows and macOS hosts use their own platform fingerprint; a
    Linux host takes the sampled macOS fingerprint. Pass ``platform='linux'``
    to get what the manager gives a Linux environment.
    """
    if sys.platform.startswith('win'):
        return 'windows'
    if sys.platform == 'darwin':
        return 'macos'
    return 'macos'


def _cloud_sampled_platform(platform_name, *, host_platform=None, machine=None):
    """Map generic ``macos`` to the architecture-specific cloud platform.

    The cloud generate-v3 endpoint requires ``macos-arm64`` or ``macos-intel``
    when no ``fingerprint_template_id`` is supplied. Intel macOS hosts claim
    ``macos-intel``; Apple Silicon macOS and Linux hosts claim ``macos-arm64``.
    """
    if platform_name != 'macos':
        return platform_name
    host = sys.platform if host_platform is None else host_platform
    arch = (_platform.machine() if machine is None else machine).lower()
    if host == 'darwin' and arch not in ('arm64', 'aarch64'):
        return 'macos-intel'
    return 'macos-arm64'


def resolve_fingerprint(
    fingerprint=None,
    *,
    platform=None,
    timezone='',
    language='',
    seed=None,
    kernel_version='',
    cloud=True,
    account=None,
    api_key=None,
):
    """Return ``(raw_config, source)`` before the local post-processing.

    ``fingerprint`` may be a dict or the path of a JSON file. When it is not
    given, ``R0BROWSER_FINGERPRINT_CONFIG`` is read, and when that is empty too
    a fingerprint is built: the cloud samples one for Windows and macOS, and
    the other platforms take the snapshot of their own template.
    """
    if isinstance(fingerprint, dict):
        return copy.deepcopy(fingerprint), 'argument'
    if fingerprint:
        return _load_fingerprint_file(fingerprint), 'file:%s' % fingerprint
    from_env = os.environ.get(ENV_FINGERPRINT, '').strip()
    if from_env:
        return _load_fingerprint_file(from_env), 'env:%s' % ENV_FINGERPRINT

    platform = str(platform or os.environ.get(ENV_PLATFORM, '') or '').strip().lower()
    if not platform:
        platform = default_fingerprint_platform()
    if platform not in FINGERPRINT_PLATFORMS:
        raise FingerprintError(
            'platform 必须是 %s 之一，收到 %r' % ('、'.join(FINGERPRINT_PLATFORMS), platform)
        )

    seed = str(seed).strip() if seed else secrets.token_hex(12)
    languages = [value.strip() for value in str(language or '').split(',') if value.strip()]

    if platform not in SAMPLED_PLATFORMS:
        return _template_policy(platform, timezone, languages, seed), 'template:' + platform

    if not cloud:
        raise FingerprintError(
            'Windows 与 macOS 的指纹由云端采样生成，已关闭云端（cloud=False）。'
            '请传入 fingerprint=<指纹配置 JSON 路径或字典>，或设置 %s。' % ENV_FINGERPRINT
        )
    auth = {}
    if account is None:
        account = _account(cloud_enabled=True)
        if api_key:
            auth['api_key'] = api_key
    try:
        preview = account.fingerprint_preview(
            {
                'platform': _cloud_sampled_platform(platform),
                'kernel_version': kernel_version,
                'fingerprint': seed,
                'timezone': timezone,
                'language': language,
            },
            **auth,
        )
    except Exception as exc:
        raise FingerprintError(
            '云端未能生成指纹：%s。'
            '请检查 %s 或登录账号的授权。'
            '可改用 fingerprint=<指纹配置 JSON 路径或字典>，或设置 %s。'
            % (exc, ENV_API_KEY, ENV_FINGERPRINT)
        ) from None
    raw = preview.get('fingerprint_config') if isinstance(preview, dict) else None
    if not isinstance(raw, dict):
        raise FingerprintError('云端未返回有效的指纹配置')
    return raw, 'cloud:' + str(preview.get('fingerprint_generator_version') or 'sampled')


def write_profile_language(profile_dir, language):
    """Write the language of the environment into the settings of the profile.

    The browser asks for the document of a page itself, before the kernel has a
    say in it, so the language of the machine would go out with that request.
    """
    languages = [value.strip() for value in str(language or '').split(',') if value.strip()]
    if not languages:
        return None
    path = Path(profile_dir) / 'Default' / 'Preferences'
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
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding='utf-8')
    except OSError:
        return None
    return path


# ── launch ──────────────────────────────────────────────────────────────────


def _free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def _cdp_version(port, timeout=1.0):
    try:
        with urllib.request.urlopen(
            'http://127.0.0.1:%d/json/version' % port, timeout=timeout
        ) as response:
            return json.loads(response.read().decode('utf-8'))
    except Exception:
        return None


def _wait_for_cdp(port, process, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            return False
        if _cdp_version(port):
            return True
        time.sleep(0.25)
    return False


def _normalize_proxy(proxy):
    text = str(proxy or '').strip()
    if not text:
        return ''
    if '://' not in text:
        text = 'http://' + text
    return text


def _kernel_proxy_switch(proxy, modules):
    """The value of ``--proxy-server`` that the kernel can read.

    The table of the schemes the kernel reads belongs to the manager, so the
    launcher asks the manager module it already loads instead of keeping a
    second copy that could drift apart. A kernel that is handed a scheme it
    does not know drops the whole proxy list and every request then fails
    before it leaves the machine. Without the modules the address is handed
    over as it is, so nothing that starts today stops starting.
    """
    kernel_launch = (modules or {}).get('kernel_launch')
    switch = getattr(kernel_launch, 'kernel_proxy_switch', None)
    if switch is None:
        return proxy
    return switch(proxy)


def _kernel_env(api_key):
    """Return the environment the kernel is started with.

    The key travels as ``R0_API_KEY`` and never on the command line: a command
    line is readable by every other process on the machine, and it ends up in
    process listings, crash dumps and support logs. A launch without a key
    removes the variable, so a key that happens to be in the environment of
    this process is not handed to the kernel.
    """
    env = dict(os.environ)
    if api_key:
        env[ENV_API_KEY] = str(api_key)
    else:
        env.pop(ENV_API_KEY, None)
    return env


def _build_command(
    executable,
    port,
    profile_dir,
    *,
    fingerprint_config_path,
    worker_id,
    headless,
    proxy,
    no_sandbox,
    debug,
    extra_args,
    api_base='',
    cdp_host='127.0.0.1',
    modules=None,
):
    command = [
        str(executable),
        '--remote-debugging-port=%d' % port,
        '--remote-debugging-address=%s' % (cdp_host or '127.0.0.1'),
    ]
    if no_sandbox:
        command.append('--no-sandbox')
    if debug:
        command += ['--enable-logging=stderr', '--log-level=0', '--v=1']
    if api_base:
        # Legacy SDK option: a consistency check only. Never forward a URL.
        modules = modules or _modules()
        service = modules['cloud']
        mode = service.selected_mode(modules['platform_compat'].DATA)
        if api_base.rstrip('/') != service.CloudAccount.origins[mode]:
            raise ValueError('api_base cannot override the kernel region. Set R0_REGION instead.')
    if fingerprint_config_path:
        command.append('--fingerprint-config=%s' % fingerprint_config_path)
    if worker_id:
        command.append('--worker-id=%d' % int(worker_id))
    if headless:
        command.append('--headless=new')
    command += [
        '--user-data-dir=%s' % profile_dir,
        '--no-first-run',
        '--no-default-browser-check',
    ]
    if proxy:
        command.append('--proxy-server=%s' % _kernel_proxy_switch(proxy, modules))
    for argument in extra_args or ():
        if str(argument).lower().split('=', 1)[0].strip().lstrip('-/') == 'r0-api-base':
            raise ValueError('The kernel selects its own API endpoint. Remove --r0-api-base.')
        command.append(str(argument))
    return command


class _Session:
    """Everything one launch owns, so closing it releases all of it."""

    def __init__(self):
        self.process = None
        self.chain = None
        self.profile_dir = None
        self.owns_profile_dir = False
        self.cdp_url = ''
        self.kernel_version = ''
        self.fingerprint_config_path = None
        self.fingerprint = None
        self.api_key_source = ''
        self.fingerprint_source = ''
        self.log_path = None
        self.fingerprint_verified = False
        self.fingerprint_attempts = 0

    def close(self, remove_profile_dir=False):
        if self.process is not None:
            try:
                self.process.terminate()
                self.process.wait(timeout=15)
            except Exception:
                try:
                    self.process.kill()
                except Exception:
                    pass
            self.process = None
        if self.chain is not None:
            try:
                self.chain.stop()
            except Exception:
                pass
            self.chain = None
        if remove_profile_dir and self.owns_profile_dir and self.profile_dir:
            shutil.rmtree(self.profile_dir, ignore_errors=True)


# ── fingerprint verification ────────────────────────────────────────────────


def fingerprint_markers(*, timezone='', language='', fingerprint=None):
    """The values a page has to show before the fingerprint counts as applied."""
    wanted = {}
    languages = [value.strip() for value in str(language or '').split(',') if value.strip()]
    if languages:
        wanted['language'] = languages[0]
    timezone = str(timezone or '').strip()
    if timezone:
        wanted['timezone'] = timezone
    agent = (fingerprint or {}).get('user_agent_fp') if isinstance(fingerprint, dict) else None
    if isinstance(agent, dict) and str(agent.get('user_agent') or '').strip():
        wanted['user_agent'] = str(agent['user_agent']).strip()
    # Only a full set of modules replaces the user agent of the machine. A
    # template snapshot does not: the kernel reads modules and nothing else, so
    # a snapshot leaves the browser looking like the machine it runs on.
    wanted['modules'] = isinstance(fingerprint, dict) and fingerprint_policy(fingerprint) is None
    return wanted


def fingerprint_in_place(wanted, seen):
    """Whether a page shows the fingerprint of the environment.

    A page that could not be read says nothing, so it is not a page of the
    environment. A kernel that never loaded its modules answers with the
    headless name of the browser, so that name is never accepted when the
    configuration carries modules.
    """
    if not seen:
        return False
    agent = str(seen.get('user_agent') or '')
    if wanted.get('modules') and 'HeadlessChrome' in agent:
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
    if user_agent and agent != user_agent:
        return False
    return True


def _close_pages(pages):
    for page in pages:
        try:
            page.close()
        except Exception:
            pass


def _ensure_fingerprint_sync(context, wanted, url, attempts, timeout, settle):
    """Return ``(page, attempts, applied)``; a new tab is opened until it holds."""
    deadline = time.monotonic() + timeout
    pages = []
    for attempt in range(1, max(1, int(attempts)) + 1):
        try:
            page = context.new_page()
        except Exception:
            break
        pages.append(page)
        try:
            page.goto(url, wait_until='domcontentloaded', timeout=20000)
            if fingerprint_in_place(wanted, page.evaluate(_MARKER_SCRIPT)):
                time.sleep(settle)
                if fingerprint_in_place(wanted, page.evaluate(_MARKER_SCRIPT)):
                    _close_pages(pages[:-1])
                    return page, attempt, True
        except Exception:
            pass
        if time.monotonic() >= deadline:
            break
        if attempt < int(attempts) and settle > 0:
            time.sleep(min(settle, max(0, deadline - time.monotonic())))
    _close_pages(pages[:-1])
    return (pages[-1] if pages else None), len(pages), False


async def _ensure_fingerprint_async(context, wanted, url, attempts, timeout, settle):
    """``_ensure_fingerprint_sync`` for ``asyncio``."""
    import asyncio

    deadline = time.monotonic() + timeout
    pages = []
    for attempt in range(1, max(1, int(attempts)) + 1):
        try:
            page = await context.new_page()
        except Exception:
            break
        pages.append(page)
        try:
            await page.goto(url, wait_until='domcontentloaded', timeout=20000)
            if fingerprint_in_place(wanted, await page.evaluate(_MARKER_SCRIPT)):
                await asyncio.sleep(settle)
                if fingerprint_in_place(wanted, await page.evaluate(_MARKER_SCRIPT)):
                    for extra in pages[:-1]:
                        try:
                            await extra.close()
                        except Exception:
                            pass
                    return page, attempt, True
        except Exception:
            pass
        if time.monotonic() >= deadline:
            break
        if attempt < int(attempts) and settle > 0:
            await asyncio.sleep(min(settle, max(0, deadline - time.monotonic())))
    for extra in pages[:-1]:
        try:
            await extra.close()
        except Exception:
            pass
    return (pages[-1] if pages else None), len(pages), False


# ── playwright ──────────────────────────────────────────────────────────────

# Playwright's synchronous API supports one instance per thread and its
# asynchronous API one instance per event loop, so an instance is kept per
# owner and is only stopped when the last browser of that owner is closed.
#
# A browser may be closed from a thread other than the one that opened it. An
# instance can only be stopped by the thread (or loop) that started it, so a
# release from somewhere else only takes the reference away: the instance stays
# for its owner to reuse, and it is stopped the next time that owner runs out
# of browsers. That costs a driver process, never a wrong stop.
_SYNC_PLAYWRIGHT = {}
_ASYNC_PLAYWRIGHT = {}


def _acquire_sync_playwright():
    """Return ``(instance, key)``; the key is what a release needs."""
    from playwright.sync_api import sync_playwright

    key = threading.get_ident()
    slot = _SYNC_PLAYWRIGHT.setdefault(key, {'instance': None, 'refs': 0})
    if slot['instance'] is None:
        slot['instance'] = sync_playwright().start()
    slot['refs'] += 1
    return slot['instance'], key


def _release_sync_playwright(key=None):
    key = threading.get_ident() if key is None else key
    slot = _SYNC_PLAYWRIGHT.get(key)
    if slot is None:
        return
    slot['refs'] = max(0, slot['refs'] - 1)
    if slot['refs'] or slot['instance'] is None or key != threading.get_ident():
        return
    instance = slot['instance']
    slot['instance'] = None
    _SYNC_PLAYWRIGHT.pop(key, None)
    try:
        instance.stop()
    except Exception:
        pass


async def _acquire_async_playwright():
    """Return ``(instance, key)``; the key is what a release needs."""
    from playwright.async_api import async_playwright

    key = id(asyncio.get_running_loop())
    slot = _ASYNC_PLAYWRIGHT.setdefault(key, {'instance': None, 'refs': 0})
    if slot['instance'] is None:
        slot['instance'] = await async_playwright().start()
    slot['refs'] += 1
    return slot['instance'], key


async def _release_async_playwright(key=None):
    key = id(asyncio.get_running_loop()) if key is None else key
    slot = _ASYNC_PLAYWRIGHT.get(key)
    if slot is None:
        return
    slot['refs'] = max(0, slot['refs'] - 1)
    if slot['refs'] or slot['instance'] is None:
        return
    try:
        if key != id(asyncio.get_running_loop()):
            return
    except RuntimeError:
        return
    instance = slot['instance']
    slot['instance'] = None
    _ASYNC_PLAYWRIGHT.pop(key, None)
    try:
        await instance.stop()
    except Exception:
        pass


# What a launch asks for when the caller names nothing. ``launch`` writes these
# out in its own signature; ``launch_async`` takes a mapping instead, so it
# needs the same table to fill in what the caller left out.
LAUNCH_DEFAULTS = {
    'headless': True,
    'proxy': None,
    'proxy_username': '',
    'proxy_password': '',
    'preproxy': None,
    'preproxy_username': '',
    'preproxy_password': '',
    'fingerprint': None,
    'timezone': '',
    'language': '',
    'platform': None,
    'seed': None,
    'geo': None,
    'webrtc': 'proxy',
    'cdp_anti_detection': True,
    'cookies': None,
    'api_key': None,
    'kernel': None,
    'kernel_version': None,
    'download': True,
    'user_data_dir': None,
    'worker_id': 1,
    'args': (),
    'debug': False,
    'no_sandbox': True,
    'cloud': True,
    'api_base': None,
    'timeout': CDP_STARTUP_TIMEOUT,
    'account': None,
    'cdp_host': None,
    'cdp_port': None,
}


def _prepare(
    *,
    headless,
    proxy,
    proxy_username,
    proxy_password,
    preproxy,
    preproxy_username,
    preproxy_password,
    fingerprint,
    timezone,
    language,
    platform,
    seed,
    geo,
    webrtc,
    cdp_anti_detection,
    cookies,
    api_key,
    kernel,
    kernel_version,
    download,
    user_data_dir,
    worker_id,
    args,
    debug,
    no_sandbox,
    cloud,
    timeout,
    api_base='',
    account=None,
    cdp_host=None,
    cdp_port=None,
):
    modules = _modules()
    platform_compat = modules['platform_compat']

    modules['cloud'].selected_mode(platform_compat.DATA)
    executable, resolved_version = resolve_kernel(
        kernel=kernel, version=kernel_version, download=download, cloud=cloud, account=account
    )
    key, key_source = resolve_api_key(api_key=api_key, cloud=cloud, account=account)
    raw, fingerprint_source = resolve_fingerprint(
        fingerprint,
        platform=platform,
        timezone=timezone,
        language=language,
        seed=seed,
        kernel_version=resolved_version,
        cloud=cloud,
        account=account,
        api_key=key if key_source != 'account' else None,
    )
    config = build_fingerprint_config(
        raw,
        timezone=timezone,
        language=language,
        geo=geo,
        webrtc=webrtc,
        cdp_anti_detection=cdp_anti_detection,
        cookies=cookies,
    )

    session = _Session()
    session.kernel_version = resolved_version
    session.api_key_source = key_source
    session.fingerprint_source = fingerprint_source
    session.fingerprint = config

    if user_data_dir:
        profile_dir = Path(user_data_dir).expanduser()
        profile_dir.mkdir(parents=True, exist_ok=True)
    else:
        profile_dir = Path(tempfile.mkdtemp(prefix='r0browser-'))
        session.owns_profile_dir = True
    session.profile_dir = profile_dir

    config_path = profile_dir / 'fingerprint_config.json'
    config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding='utf-8')
    session.fingerprint_config_path = config_path
    write_profile_language(profile_dir, language)

    kernel_proxy = _normalize_proxy(proxy)
    if kernel_proxy and (proxy_username or proxy_password or preproxy):
        chain = modules['proxy_chain'].ProxyChain(
            kernel_proxy,
            proxy_username or '',
            proxy_password or '',
            preproxy or '',
            preproxy_username or '',
            preproxy_password or '',
        )
        session.chain = chain
        kernel_proxy = chain.start()

    port = int(cdp_port or os.environ.get(ENV_CDP_PORT, '').strip() or 0) or _free_port()
    cdp_host = str(cdp_host or os.environ.get(ENV_CDP_HOST, '').strip() or '127.0.0.1')
    command = _build_command(
        executable,
        port,
        profile_dir,
        fingerprint_config_path=config_path,
        worker_id=worker_id,
        headless=headless,
        proxy=kernel_proxy,
        no_sandbox=no_sandbox,
        debug=debug,
        extra_args=args,
        api_base=api_base,
        cdp_host=cdp_host,
        modules=modules,
    )

    env = _kernel_env(key)
    log_path = profile_dir / 'kernel.log'
    session.log_path = log_path
    with open(log_path, 'wb') as log:
        process = subprocess.Popen(
            command,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=env,
            cwd=str(profile_dir),
            **platform_compat.background_kwargs(),
        )
    session.process = process
    session.cdp_url = 'http://127.0.0.1:%d' % port

    if not _wait_for_cdp(port, process, timeout):
        tail = ''
        try:
            tail = log_path.read_bytes()[-2000:].decode('utf-8', 'replace')
        except OSError:
            pass
        session.close(remove_profile_dir=session.owns_profile_dir)
        raise LaunchError(
            '内核没有在 %s 秒内打开 DevTools 端口。内核日志：%s\n%s' % (timeout, log_path, tail)
        )
    return session


def _resolve_cdp_url(cdp_url):
    url = str(cdp_url or os.environ.get(ENV_CDP_URL, '') or '').strip()
    if not url:
        return ''
    if url.isdigit():
        return 'http://127.0.0.1:%s' % url
    return url.rstrip('/')


class R0Browser:
    """A Playwright browser that is connected to an R0Browser kernel.

    Everything Playwright's ``Browser`` offers is available, and the few things
    a kernel launch adds are exposed as attributes: the CDP address, the
    process, the profile directory and the fingerprint that was applied.
    """

    def __init__(self, browser, session, playwright=None, playwright_key=None):
        self._browser = browser
        self._session = session
        self._playwright = playwright
        self._playwright_key = playwright_key
        self._closed = False

    # -- what the launch owns ------------------------------------------------
    @property
    def browser(self):
        """The Playwright browser this object wraps."""
        return self._browser

    @property
    def cdp_url(self):
        return self._session.cdp_url

    @property
    def process(self):
        return self._session.process

    @property
    def pid(self):
        return self._session.process.pid if self._session.process else None

    @property
    def profile_dir(self):
        return self._session.profile_dir

    @property
    def kernel_version(self):
        return self._session.kernel_version

    @property
    def fingerprint(self):
        """The fingerprint configuration the kernel was started with."""
        return self._session.fingerprint

    @property
    def fingerprint_config_path(self):
        return self._session.fingerprint_config_path

    @property
    def api_key_source(self):
        return self._session.api_key_source

    @property
    def fingerprint_source(self):
        return self._session.fingerprint_source

    @property
    def log_path(self):
        return self._session.log_path

    @property
    def fingerprint_verified(self):
        """Whether a page was found that actually shows the fingerprint."""
        return self._session.fingerprint_verified

    @property
    def fingerprint_attempts(self):
        """How many tabs were opened before the fingerprint was in place."""
        return self._session.fingerprint_attempts

    # -- convenience ---------------------------------------------------------
    @property
    def contexts(self):
        return self._browser.contexts

    def context(self):
        """Return the default context of the kernel, creating one when needed."""
        return self._browser.contexts[0] if self._browser.contexts else self._browser.new_context()

    def new_page(self, **kwargs):
        """Open a page in the default context of the kernel."""
        return self.context().new_page(**kwargs)

    def new_context(self, **kwargs):
        return self._browser.new_context(**kwargs)

    def close(self, remove_profile_dir=False):
        if self._closed:
            return
        self._closed = True
        # Closing a Playwright CDP connection alone only disconnects the driver.
        if self._session.process is not None:
            try:
                self._browser.new_browser_cdp_session().send('Browser.close')
                self._session.process.wait(timeout=3)
            except Exception:
                pass
        try:
            self._browser.close()
        except Exception:
            pass
        _release_sync_playwright(self._playwright_key)
        self._session.close(remove_profile_dir=remove_profile_dir)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def __getattr__(self, name):
        # Anything this wrapper does not define belongs to Playwright.
        return getattr(self._browser, name)

    def __repr__(self):
        return '<R0Browser cdp=%s kernel=%s fingerprint=%s>' % (
            self.cdp_url,
            self.kernel_version or '?',
            self.fingerprint_source or 'none',
        )


class AsyncR0Browser(R0Browser):
    """The same object for ``playwright.async_api``."""

    async def context(self):
        return (
            self._browser.contexts[0]
            if self._browser.contexts
            else await self._browser.new_context()
        )

    async def new_page(self, **kwargs):
        context = await self.context()
        return await context.new_page(**kwargs)

    async def new_context(self, **kwargs):
        return await self._browser.new_context(**kwargs)

    async def close(self, remove_profile_dir=False):
        if self._closed:
            return
        self._closed = True
        if self._session.process is not None:
            import asyncio

            try:
                cdp = await self._browser.new_browser_cdp_session()
                await asyncio.wait_for(cdp.send('Browser.close'), timeout=3)
                await asyncio.to_thread(self._session.process.wait, timeout=3)
            except Exception:
                pass
        try:
            await self._browser.close()
        except Exception:
            pass
        await _release_async_playwright(self._playwright_key)
        self._session.close(remove_profile_dir=remove_profile_dir)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.close()
        return False


def _humanize_sync(browser, preset, config):
    """Route a sync Playwright browser through the humanized input layer."""
    from .human import patch

    return patch.humanize_browser(browser, preset, config)


def _humanize_async(browser, preset, config):
    """Route an async Playwright browser through the humanized input layer."""
    from .human import patch

    return patch.humanize_browser_async(browser, preset, config)


def launch(
    *,
    headless=True,
    proxy=None,
    proxy_username='',
    proxy_password='',
    preproxy=None,
    preproxy_username='',
    preproxy_password='',
    fingerprint=None,
    timezone='',
    language='',
    platform=None,
    seed=None,
    geo=None,
    webrtc='proxy',
    cdp_anti_detection=True,
    cookies=None,
    api_key=None,
    kernel=None,
    kernel_version=None,
    download=True,
    user_data_dir=None,
    worker_id=1,
    args=(),
    debug=False,
    no_sandbox=True,
    cloud=True,
    api_base=None,
    account=None,
    cdp_host=None,
    cdp_port=None,
    cdp_url=None,
    timeout=CDP_STARTUP_TIMEOUT,
    verify=True,
    verify_url=DEFAULT_VERIFY_URL,
    fingerprint_attempts=FINGERPRINT_ATTEMPTS,
    fingerprint_timeout=FINGERPRINT_TIMEOUT_SECONDS,
    strict=True,
    humanize=False,
    human_preset='default',
    human_config=None,
):
    """Start an R0Browser kernel and return a browser connected to it.

    Parameters
    ----------
    headless:
        Start the kernel without a window. The kernel keeps every fingerprint
        module, only the window is missing.
    proxy, proxy_username, proxy_password, preproxy:
        The proxy of the browser. A proxy that needs a credential, or a proxy
        that is reached over a second hop, is served by a local chain the
        kernel is pointed at.
    fingerprint:
        A dict or the path of a JSON file with a fingerprint configuration.
        Without it a fingerprint is built: sampled by the cloud for Windows and
        macOS, derived by the kernel from a template snapshot otherwise.
    timezone, language, seed, platform:
        The identity of the environment. ``language`` is a comma separated list
        such as ``'de-DE,de'``. ``seed`` makes the fingerprint reproducible.
    geo, webrtc, cdp_anti_detection, cookies:
        The remaining modules the kernel reads. ``geo`` is a dict with
        ``latitude``/``longitude`` and optionally ``ip`` and ``accuracy``.
    api_key:
        The key the kernel needs to load its fingerprint modules. Falls back to
        ``R0_API_KEY`` and then to the cloud account of this machine.
    api_base:
        Deprecated. Only checks that the URL matches the selected service.
        The kernel resolves its own endpoint. Use ``R0_REGION`` for a temporary preference.
    account:
        A cloud account to take the key and the fingerprint from, as returned by
        :func:`cloud_login`. Use it on a machine that has no account of its own,
        such as a server or a container.
    cdp_host, cdp_port:
        The DevTools port the kernel opens, and the address it is asked to
        listen on. ``cdp_port`` defaults to a free port. ``cdp_host`` is
        written to the command line the way the manager writes it, but the
        kernel binds the loopback interface whatever it is given: it is a
        fingerprint browser and does not hand DevTools to the network. A
        container that publishes the port therefore needs something in front
        of it that forwards to ``127.0.0.1:<cdp_port>``; the image does that.
    kernel, kernel_version, download:
        Which kernel to start. ``kernel`` is a path to the executable;
        otherwise the installed kernels are scanned and, when none is there,
        the recommended release is downloaded.
    user_data_dir:
        Keep the profile in this directory instead of a temporary one.
    cdp_url:
        Connect to a kernel that is already running instead of starting one.
    verify, verify_url, fingerprint_attempts, fingerprint_timeout, strict:
        After the kernel is up, open tabs until one really shows the configured
        fingerprint. The kernel hands its configuration to a renderer when that
        renderer is created, so the first document of a window can be rendered
        before the kernel had a say in it; such a page keeps the values of the
        machine and reloading it does not help. With ``strict`` a launch that
        never shows its fingerprint raises instead of handing back a browser
        that looks like the machine it runs on.
    humanize, human_preset, human_config:
        Route every input action of this browser through the humanized input
        layer: Bezier mouse strokes, a typing cadence with key holds and
        mistypes, wheel bursts, and DOM reads through a CDP isolated world.
        ``human_preset`` is ``'default'`` or ``'careful'``; ``human_config`` is
        a mapping of overrides or a ready ``HumanConfig``. The layer is applied
        after the fingerprint check, so the check itself still reads the page
        the plain way.
    """
    url = _resolve_cdp_url(cdp_url)
    playwright, playwright_key = _acquire_sync_playwright()
    if url:
        session = _Session()
        session.cdp_url = url
        session.api_key_source = 'external'
        try:
            browser = playwright.chromium.connect_over_cdp(url)
        except Exception:
            _release_sync_playwright(playwright_key)
            raise
        if humanize:
            _humanize_sync(browser, human_preset, human_config)
        return R0Browser(browser, session, playwright, playwright_key)

    session = _prepare(
        headless=headless,
        proxy=proxy,
        proxy_username=proxy_username,
        proxy_password=proxy_password,
        preproxy=preproxy,
        preproxy_username=preproxy_username,
        preproxy_password=preproxy_password,
        fingerprint=fingerprint,
        timezone=timezone,
        language=language,
        platform=platform,
        seed=seed,
        geo=geo,
        webrtc=webrtc,
        cdp_anti_detection=cdp_anti_detection,
        cookies=cookies,
        api_key=api_key,
        kernel=kernel,
        kernel_version=kernel_version,
        download=download,
        user_data_dir=user_data_dir,
        worker_id=worker_id,
        args=args,
        debug=debug,
        no_sandbox=no_sandbox,
        cloud=cloud,
        timeout=timeout,
        api_base=api_base or '',
        account=account,
        cdp_host=cdp_host,
        cdp_port=cdp_port,
    )
    try:
        browser = playwright.chromium.connect_over_cdp(session.cdp_url)
    except Exception:
        _release_sync_playwright(playwright_key)
        session.close(remove_profile_dir=session.owns_profile_dir)
        raise

    wrapped = R0Browser(browser, session, playwright, playwright_key)
    if verify and session.fingerprint:
        wanted = fingerprint_markers(
            timezone=timezone, language=language, fingerprint=session.fingerprint
        )
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        _page, used, applied = _ensure_fingerprint_sync(
            context,
            wanted,
            verify_url,
            fingerprint_attempts,
            fingerprint_timeout,
            FINGERPRINT_SETTLE_SECONDS,
        )
        session.fingerprint_attempts = used
        session.fingerprint_verified = applied
        if not applied and strict:
            wrapped.close(remove_profile_dir=session.owns_profile_dir)
            raise FingerprintError(
                '内核已启动，但试了 %d 个标签页都没有显示出配置的指纹。'
                '最常见的原因是 API Key 无效或已过期（来源：%s）。'
                '可传入 strict=False 跳过这项检查。' % (used, session.api_key_source)
            )
    if humanize:
        _humanize_sync(browser, human_preset, human_config)
    return wrapped


async def launch_async(**kwargs):
    """``launch`` for ``asyncio``: returns an :class:`AsyncR0Browser`.

    It takes the same arguments as :func:`launch`, as keywords. A name that
    neither of them knows is refused here instead of surfacing as a missing
    argument deep inside the launch.
    """
    url = _resolve_cdp_url(kwargs.pop('cdp_url', None))
    verify = kwargs.pop('verify', True)
    verify_url = kwargs.pop('verify_url', DEFAULT_VERIFY_URL)
    attempts = kwargs.pop('fingerprint_attempts', FINGERPRINT_ATTEMPTS)
    fingerprint_timeout = kwargs.pop('fingerprint_timeout', FINGERPRINT_TIMEOUT_SECONDS)
    strict = kwargs.pop('strict', True)
    humanize = kwargs.pop('humanize', False)
    human_preset = kwargs.pop('human_preset', 'default')
    human_config = kwargs.pop('human_config', None)
    unknown = sorted(set(kwargs) - set(LAUNCH_DEFAULTS))
    if unknown:
        raise TypeError('launch_async() 不认识的参数：%s' % '、'.join(unknown))
    settings = dict(LAUNCH_DEFAULTS)
    settings.update(kwargs)
    settings['api_base'] = settings.get('api_base') or ''
    timezone = settings['timezone']
    language = settings['language']

    playwright, playwright_key = await _acquire_async_playwright()
    if url:
        session = _Session()
        session.cdp_url = url
        session.api_key_source = 'external'
        try:
            browser = await playwright.chromium.connect_over_cdp(url)
        except Exception:
            await _release_async_playwright(playwright_key)
            raise
        if humanize:
            _humanize_async(browser, human_preset, human_config)
        return AsyncR0Browser(browser, session, playwright, playwright_key)

    session = _prepare(**settings)
    try:
        browser = await playwright.chromium.connect_over_cdp(session.cdp_url)
    except Exception:
        await _release_async_playwright(playwright_key)
        session.close(remove_profile_dir=session.owns_profile_dir)
        raise

    wrapped = AsyncR0Browser(browser, session, playwright, playwright_key)
    if verify and session.fingerprint:
        wanted = fingerprint_markers(
            timezone=timezone, language=language, fingerprint=session.fingerprint
        )
        context = browser.contexts[0] if browser.contexts else await browser.new_context()
        _page, used, applied = await _ensure_fingerprint_async(
            context,
            wanted,
            verify_url,
            attempts,
            fingerprint_timeout,
            FINGERPRINT_SETTLE_SECONDS,
        )
        session.fingerprint_attempts = used
        session.fingerprint_verified = applied
        if not applied and strict:
            await wrapped.close(remove_profile_dir=session.owns_profile_dir)
            raise FingerprintError(
                '内核已启动，但试了 %d 个标签页都没有显示出配置的指纹。'
                '最常见的原因是 API Key 无效或已过期（来源：%s）。'
                '可传入 strict=False 跳过这项检查。' % (used, session.api_key_source)
            )
    if humanize:
        _humanize_async(browser, human_preset, human_config)
    return wrapped


def connect(cdp_url=None):
    """Connect to a kernel that is already running, without starting one."""
    return launch(cdp_url=cdp_url)


async def connect_async(cdp_url=None):
    """``connect`` for ``asyncio``."""
    return await launch_async(cdp_url=cdp_url)
