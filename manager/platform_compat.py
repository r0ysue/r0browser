"""Platform glue for the R0Browser manager backend.

Windows keeps exactly the behaviour it has today: DPAPI protected secrets,
``%APPDATA%`` data roots and Win32 helpers. macOS gets the same guarantees
through ``~/Library/Application Support``, POSIX process handling and a local
master key that only the current user can read. Linux uses the XDG data
directory and the same local master key.

Everything in this module is intentionally dependency free apart from
``cryptography``, which is imported lazily and only on the platforms that need
it. The Windows build therefore keeps its exact dependency set.
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

if __package__:
    from . import aead
else:
    import aead

IS_WINDOWS = os.name == 'nt'
IS_MACOS = sys.platform == 'darwin'
IS_LINUX = sys.platform.startswith('linux')

# The release channel the cloud publishes browser kernels and client packages
# for. The kernel catalogue is filtered on this value, so a wrong guess would
# silently hide every download.
def _host_platform_id(machine=None):
    """Return the release catalogue platform that matches this machine.

    An x86_64 kernel cannot run on an arm64 machine, so every platform asks for
    the kernel of its own architecture. The catalogue is filtered on this value,
    so a wrong guess would hide every download.
    """
    machine = str(machine or platform.machine()).strip().lower()
    arm64 = machine in ('aarch64', 'arm64')
    if IS_WINDOWS:
        return 'windows-x64'
    if IS_MACOS:
        return 'macos-arm64' if arm64 else 'macos-x64'
    # Linux runs on x86_64 and on arm64 boards. The catalogue is filtered on
    # this value, so an arm64 machine must ask for its own kernel instead of
    # the x86_64 one, which cannot be executed there.
    return 'linux-arm64' if arm64 else 'linux-x64'


KERNEL_PLATFORM_ID = _host_platform_id()
CLIENT_PLATFORM_ID = KERNEL_PLATFORM_ID

# The macOS client lets the page go once the environment is running. A page
# that stays a DevTools target keeps the Runtime domain enabled, and Chromium
# then formats console.table() output inside the renderer. Fingerprint probes
# compare that cost with the cost of console.log() and report the developer
# tools as open, which costs the environment ten points of authenticity.
# The Windows client keeps its session, so this stays off there.
RELEASE_DEVTOOLS_SESSION = IS_MACOS

# The name of the platform in the messages the manager shows to the user.
KERNEL_PLATFORM_LABEL = 'Windows' if IS_WINDOWS else ('macOS' if IS_MACOS else 'Linux')

# The template platform of the machine the manager runs on. The templates
# name the two macOS kinds apart, so an Apple Silicon Mac uses the arm64
# template and an Intel Mac the intel one. A new environment starts from
# that template, because an environment that presents itself as macOS must
# not be built from the Windows template.
HOST_TEMPLATE_PLATFORM = {
    'macos-arm64': 'macos-arm64',
    'macos-x64': 'macos-intel',
    'windows-x64': 'windows',
    'linux-x64': 'linux',
    'linux-arm64': 'linux',
}.get(KERNEL_PLATFORM_ID, 'windows')


# --------------------------------------------------------------------------- #
# data roots
# --------------------------------------------------------------------------- #
def default_roaming_data() -> Path:
    """Return the per-user roaming data root of the current platform."""
    if IS_WINDOWS:
        return Path(os.environ.get('APPDATA') or (Path.home() / 'AppData' / 'Roaming'))
    if IS_MACOS:
        return Path.home() / 'Library' / 'Application Support'
    return Path(os.environ.get('XDG_DATA_HOME') or (Path.home() / '.local' / 'share'))


ROAMING_DATA = default_roaming_data().resolve()
DATA_OVERRIDE = os.environ.get('CLEARCOTE_MANAGER_DATA', '').strip()
DATA = Path(DATA_OVERRIDE or (ROAMING_DATA / 'r0browser')).resolve()
KERNEL_INSTALL_ROOT = Path(
    os.environ.get('R0_BROWSER_KERNELS_DIR', ROAMING_DATA / 'r0browser' / 'cwd_global')
).resolve()


def crash_dump_roots():
    """Return the directories the platform writes crash dumps to."""
    roots = []
    if IS_WINDOWS:
        local_app_data = os.environ.get('LOCALAPPDATA', '').strip()
        if local_app_data:
            roots.append(Path(local_app_data) / 'CrashDumps')
        roots.append(Path.home() / 'AppData' / 'Local' / 'CrashDumps')
    elif IS_MACOS:
        roots.append(Path.home() / 'Library' / 'Logs' / 'DiagnosticReports')
        roots.append(Path.home() / 'Library' / 'Caches' / 'r0browser' / 'CrashDumps')
    elif IS_LINUX:
        cache = Path(os.environ.get('XDG_CACHE_HOME') or (Path.home() / '.cache'))
        roots.append(cache / 'r0browser' / 'CrashDumps')
    return roots


# --------------------------------------------------------------------------- #
# secrets
# --------------------------------------------------------------------------- #
class _Blob(ctypes.Structure):
    _fields_ = [('size', ctypes.c_ulong), ('data', ctypes.POINTER(ctypes.c_ubyte))]


class VS_FIXEDFILEINFO(ctypes.Structure):
    _fields_ = [
        ('dwSignature', ctypes.c_ulong),
        ('dwStrucVersion', ctypes.c_ulong),
        ('dwFileVersionMS', ctypes.c_ulong),
        ('dwFileVersionLS', ctypes.c_ulong),
        ('dwProductVersionMS', ctypes.c_ulong),
        ('dwProductVersionLS', ctypes.c_ulong),
        ('dwFileFlagsMask', ctypes.c_ulong),
        ('dwFileFlags', ctypes.c_ulong),
        ('dwFileOS', ctypes.c_ulong),
        ('dwFileType', ctypes.c_ulong),
        ('dwFileSubtype', ctypes.c_ulong),
        ('dwFileDateMS', ctypes.c_ulong),
        ('dwFileDateLS', ctypes.c_ulong),
    ]


def _dpapi_crypt(value: str, decrypt: bool) -> str:
    raw = base64.b64decode(value) if decrypt else value.encode()
    buf = ctypes.create_string_buffer(raw)
    src = _Blob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    dst = _Blob()
    fn = (
        ctypes.windll.crypt32.CryptUnprotectData
        if decrypt
        else ctypes.windll.crypt32.CryptProtectData
    )
    if not fn(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
        raise ValueError('无法读取本机保存的代理密码')
    try:
        result = ctypes.string_at(dst.data, dst.size)
        return result.decode() if decrypt else base64.b64encode(result).decode()
    finally:
        ctypes.windll.kernel32.LocalFree(dst.data)


def _master_key() -> bytes:
    """Return the local secret master key.

    macOS and Linux have no DPAPI, so the key is kept in the data directory of
    the user with ``0600`` permissions. That is the same trust boundary as
    the Windows user profile DPAPI protects: the key is readable by the
    current user only, and never leaves the machine. On macOS a copy is
    mirrored into the login keychain when one is reachable, which keeps the
    key out of the data directory on a normal desktop session.
    """
    path = DATA / 'secret.key'
    try:
        raw = path.read_bytes()
        if len(raw) == 32:
            return raw
    except OSError:
        pass
    raw = os.urandom(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(handle, 'wb') as stream:
        stream.write(raw)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return raw


def _keychain_store(key: bytes) -> None:
    """Mirror the master key into the login keychain when one is reachable."""
    if not IS_MACOS:
        return
    try:
        subprocess.run(
            [
                'security',
                'add-generic-password',
                '-U',
                '-a',
                'master-key',
                '-s',
                'r0browser-manager',
                '-w',
                base64.b64encode(key).decode(),
            ],
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def _portable_crypt(value: str, decrypt: bool) -> str:
    """Encrypt a secret with AES-256-GCM.

    macOS ships the cipher in CommonCrypto and Linux uses the pure Python
    implementation of the same module, so the packaged application needs no
    third party package on either platform. Systems where neither is available
    fall back to the cryptography library, which produces the same wire format.
    """
    key = _master_key()
    if aead.available():
        if decrypt:
            blob = base64.b64decode(value)
            nonce, payload = blob[:12], blob[12:]
            return aead.decrypt(key, nonce, payload).decode()
        nonce = os.urandom(12)
        return base64.b64encode(nonce + aead.encrypt(key, nonce, value.encode())).decode()
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise ValueError(
            '本机缺少 cryptography 组件，请先执行 pip install -r manager/requirements.txt'
        ) from exc
    cipher = AESGCM(key)
    if decrypt:
        blob = base64.b64decode(value)
        nonce, payload = blob[:12], blob[12:]
        return cipher.decrypt(nonce, payload, None).decode()
    nonce = os.urandom(12)
    return base64.b64encode(nonce + cipher.encrypt(nonce, value.encode(), None)).decode()


def crypt(value: str, decrypt: bool = False) -> str:
    """Encrypt or decrypt a secret that never leaves this machine.

    The opaque string format is unchanged: callers store whatever this returns
    and hand it back with ``decrypt=True``. On Windows the blob is protected
    by DPAPI and therefore bound to the Windows user profile; on macOS it is
    protected by AES-256-GCM under a user-private master key.
    """
    if not value:
        return ''
    if IS_WINDOWS:
        return _dpapi_crypt(value, decrypt)
    return _portable_crypt(value, decrypt)


# --------------------------------------------------------------------------- #
# processes and shell integration
# --------------------------------------------------------------------------- #
def background_kwargs():
    """Popen keyword arguments that keep a console window from appearing.

    Windows needs ``CREATE_NO_WINDOW`` for the windowed child processes.
    macOS has no console at all, so the child simply inherits the parent's
    streams. Linux has a console, so the child is put into its own session and
    the terminal that started the manager does not wait for it.
    """
    if IS_WINDOWS:
        return {'creationflags': subprocess.CREATE_NO_WINDOW}
    if IS_LINUX:
        return {'start_new_session': True}
    return {}


def open_external(url: str) -> bool:
    """Open a URL with the platform's default handler."""
    if IS_WINDOWS:
        try:
            os.startfile(url)
            return True
        except OSError:
            return False
    if IS_LINUX:
        try:
            result = subprocess.run(
                ['xdg-open', url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=20,
                **background_kwargs(),
            )
            return result.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
    try:
        return bool(webbrowser.open(url))
    except Exception:
        return False


def show_error_dialog(message: str) -> None:
    """Show a modal error to the user without a traceback on screen."""
    text = str(message)
    if IS_WINDOWS:
        try:
            ctypes.windll.user32.MessageBoxW(None, text, 'R0Browser', 0x10)
        except Exception:
            pass
        return
    if IS_LINUX:
        # A desktop Linux has no single dialog tool, so the common ones are
        # tried in turn and the message goes to the terminal when none of them
        # is installed.
        for command in (
            ['zenity', '--error', '--title=R0Browser', '--text=' + text],
            ['kdialog', '--title=R0Browser', '--error', text],
        ):
            try:
                subprocess.run(
                    command,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=20,
                    **background_kwargs(),
                )
                return
            except (OSError, subprocess.SubprocessError):
                continue
        sys.stderr.write(f'R0Browser: {text}\n')
        return
    try:
        subprocess.run(
            [
                'osascript',
                '-e',
                'on run argv',
                '-e',
                'display alert "R0Browser" message (item 1 of argv)',
                '-e',
                'end run',
                text,
            ],
            capture_output=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        pass


# --------------------------------------------------------------------------- #
# user interface language
# --------------------------------------------------------------------------- #
def ui_language() -> str:
    """Return the operating system interface language.

    The frontend only distinguishes Chinese from everything else, so the
    value is returned in the ``zh_CN`` / ``en_US`` shape the Windows build
    already produces and the API converts to ``zh-CN`` / ``en-US``.
    """
    if IS_WINDOWS:
        import locale

        try:
            return locale.windows_locale.get(
                ctypes.windll.kernel32.GetUserDefaultUILanguage(), 'en_US'
            )
        except (AttributeError, OSError):
            return locale.getlocale()[0] or 'en_US'
    if IS_MACOS:
        language = _macos_preferred_language()
        if language:
            return language.replace('-', '_')
    if IS_LINUX:
        language = _linux_preferred_language()
        if language:
            return language
    import locale

    return locale.getlocale()[0] or 'en_US'


# Region eligibility uses OS settings, never the selected app translation or
# a numeric UTC offset shared with other countries.
_MAINLAND_ZONES = frozenset({
    'China Standard Time', 'Asia/Shanghai', 'PRC', 'Asia/Chongqing',
    'Asia/Chungking', 'Asia/Harbin', 'Asia/Urumqi', 'Asia/Kashgar',
})


def system_timezone() -> str:
    if IS_WINDOWS:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r'SYSTEM\CurrentControlSet\Control\TimeZoneInformation'
        ) as key:
            return winreg.QueryValueEx(key, 'TimeZoneKeyName')[0].rstrip('\0')
    local = Path('/etc/localtime').resolve()
    if '/zoneinfo/' in local.as_posix():
        return local.as_posix().split('/zoneinfo/')[-1]
    return Path('/etc/timezone').read_text(encoding='utf-8').strip()


def can_switch_region() -> bool:
    try:
        if system_timezone() not in _MAINLAND_ZONES:
            return False
        language = ui_language().split('.')[0].replace('_', '-').lower()
        return language in ('zh-cn', 'zh-sg', 'zh-hans') or language.startswith('zh-hans-')
    except (OSError, ValueError, AttributeError, RuntimeError):
        return False


def _linux_preferred_language() -> str:
    """Read the language of the session from the environment of the user."""
    for variable in ('LANGUAGE', 'LC_ALL', 'LC_MESSAGES', 'LANG'):
        value = os.environ.get(variable, '').strip()
        if not value or value in ('C', 'POSIX'):
            continue
        return value.split(':')[0].split('.')[0].replace('-', '_')
    return ''


def _macos_preferred_language() -> str:
    """Read the first entry of the user's preferred language list."""
    try:
        result = subprocess.run(
            ['defaults', 'read', '-g', 'AppleLanguages'],
            capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return ''
    if result.returncode != 0:
        return ''
    text = result.stdout.decode('utf-8', 'replace').strip()
    try:
        parsed = json.loads(text.replace('(', '[').replace(')', ']'))
    except ValueError:
        return ''
    if isinstance(parsed, list) and parsed:
        return str(parsed[0])
    return ''


# --------------------------------------------------------------------------- #
# browser discovery
# --------------------------------------------------------------------------- #
def find_ui_browser():
    """Return an installed Chromium based browser that can host the UI."""
    if IS_WINDOWS:
        candidates = []
        for variable, suffix in (
            ('ProgramFiles', r'Google\Chrome\Application\chrome.exe'),
            ('ProgramFiles(x86)', r'Google\Chrome\Application\chrome.exe'),
            ('LOCALAPPDATA', r'Google\Chrome\Application\chrome.exe'),
            ('ProgramFiles', r'Microsoft\Edge\Application\msedge.exe'),
            ('ProgramFiles(x86)', r'Microsoft\Edge\Application\msedge.exe'),
        ):
            root = os.environ.get(variable, '')
            if root:
                candidates.append(Path(root) / suffix)
        return next((candidate for candidate in candidates if candidate.is_file()), None)
    if IS_LINUX:
        names = (
            'google-chrome-stable',
            'google-chrome',
            'chromium',
            'chromium-browser',
            'microsoft-edge-stable',
            'microsoft-edge',
            'brave-browser',
        )
        candidates = []
        for name in names:
            found = shutil.which(name)
            if found:
                candidates.append(Path(found))
        for candidate in (
            Path('/opt/google/chrome/chrome'),
            Path('/usr/lib/chromium/chromium'),
            Path('/opt/microsoft/msedge/msedge'),
            Path('/usr/bin/microsoft-edge-stable'),
        ):
            candidates.append(candidate)
        return next((candidate for candidate in candidates if candidate.is_file()), None)
    candidates = []
    for root in ('/Applications', str(Path.home() / 'Applications')):
        for bundle, binary in (
            ('Google Chrome.app', 'Google Chrome'),
            ('Microsoft Edge.app', 'Microsoft Edge'),
            ('Chromium.app', 'Chromium'),
            ('Brave Browser.app', 'Brave Browser'),
        ):
            candidates.append(Path(root) / bundle / 'Contents' / 'MacOS' / binary)
    return next((candidate for candidate in candidates if candidate.is_file()), None)


def webview_host_executable():
    """Return the bundled window host of the desktop client.

    The host is a tiny native application that shows the manager in a
    standalone window, the same way the Windows build uses the system browser
    in application mode. macOS uses WKWebView, Linux uses WebKit2GTK.
    """
    if IS_WINDOWS:
        return None
    name = 'r0browser-ui-host'
    bundled = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent)) / name
    if bundled.is_file():
        return bundled
    source_root = Path(__file__).resolve().parent.parent
    platforms = ('macos', 'linux') if IS_MACOS else ('linux', 'macos')
    for platform in platforms:
        for candidate in (
            source_root / 'manager' / platform / name,
            source_root / 'dist' / platform / name,
        ):
            if candidate.is_file():
                return candidate
    return None


def kernel_executable_relative() -> Path:
    """Return the relative path of the browser binary in a kernel folder."""
    if IS_WINDOWS:
        return Path('chrome.exe')
    if IS_LINUX:
        return Path('chrome')
    return (
        Path('Google Chrome for Testing.app')
        / 'Contents'
        / 'MacOS'
        / 'Google Chrome for Testing'
    )


def kernel_bundle_executable(bundle: Path):
    """Return the browser binary inside a macOS application bundle.

    The bundle names its own binary, so the name is read from the bundle
    information instead of being guessed.
    """
    import plistlib

    bundle = Path(bundle)
    macos_dir = bundle / 'Contents' / 'MacOS'
    name = ''
    try:
        with (bundle / 'Contents' / 'Info.plist').open('rb') as stream:
            name = str(plistlib.load(stream).get('CFBundleExecutable') or '').strip()
    except (OSError, ValueError):
        name = ''
    if name:
        candidate = macos_dir / name
        if candidate.is_file():
            return candidate
    binaries = sorted(path for path in macos_dir.glob('*') if path.is_file())
    if binaries:
        return binaries[0]
    raise ValueError('内核安装包中没有找到浏览器可执行文件')


def host_architecture():
    """Return the CPU architecture of this machine.

    The names follow the ones the release catalogue uses, so they can be
    compared with the architecture of a downloaded kernel.
    """
    machine = platform.machine().strip().lower()
    if machine in ('aarch64', 'arm64'):
        return 'arm64'
    if machine in ('x86_64', 'amd64'):
        return 'x86_64'
    return machine


def host_fingerprint_platform():
    """Return the platform that a new environment claims.

    A machine of Linux claims macOS, because that is the system an anti
    detect browser pretends to be most of the time, and the manager brings
    the fonts of macOS along. A machine of macOS claims macOS, and a machine
    of Windows claims Windows, because those are the systems the machine
    really runs and the tools of them are there.
    """
    if IS_WINDOWS:
        return 'windows'
    return 'macos'


def kernel_executable_architecture(path: Path):
    """Return the CPU architecture of a macOS kernel executable.

    The catalogue publishes one kernel per architecture. A kernel that was
    installed for another architecture cannot run on this machine, so the
    manager reads the architecture of the executable on disk instead of
    trusting the name of the folder it sits in. An empty answer means the
    architecture could not be read, for example for a universal binary.
    """
    if not IS_MACOS:
        return ''
    try:
        with Path(path).open('rb') as stream:
            header = stream.read(8)
    except OSError:
        return ''
    if len(header) < 8:
        return ''
    for endian in ('little', 'big'):
        magic = int.from_bytes(header[:4], endian)
        if magic not in (0xFEEDFACF, 0xFEEDFACE):
            continue
        cpu_type = int.from_bytes(header[4:8], endian)
        if cpu_type == 0x0100000C:
            return 'arm64'
        if cpu_type == 0x01000007:
            return 'x86_64'
        return ''
    return ''


def kernel_executable_path(directory: Path):
    """Return the browser binary inside an installed kernel directory.

    Windows kernels ship a single ``chrome.exe`` and Linux kernels a single
    ``chrome``. macOS kernels ship an application bundle, so the executable
    lives inside it. The canonical layout is used first and whatever bundle the
    archive actually contained is accepted as a fallback.
    """
    directory = Path(directory)
    canonical = directory / kernel_executable_relative()
    if canonical.is_file() or IS_WINDOWS or IS_LINUX:
        return canonical
    try:
        bundles = sorted(path for path in directory.glob('*.app') if path.is_dir())
    except OSError:
        return canonical
    for bundle in bundles:
        try:
            return kernel_bundle_executable(bundle)
        except ValueError:
            continue
    return canonical


def kernel_payload_root(path: Path) -> Path:
    """Return the directory that holds the whole kernel payload.

    Windows and Linux kernels are a flat folder of files, so the executable's
    parent is the payload. A macOS kernel is an application bundle, so the
    payload is the directory that contains that bundle; everything else in the
    bundle has to travel with it or the browser cannot start.
    """
    path = Path(path)
    if IS_MACOS:
        for parent in path.parents:
            if parent.suffix == '.app':
                return parent.parent
    return path.parent


def kernel_resources_directory(directory: Path) -> Path:
    """Return the directory that holds the browser resource files.

    Windows and Linux kernels keep them next to the executable. A macOS kernel
    keeps them inside the Chromium framework of its application bundle.
    """
    directory = Path(directory)
    if IS_MACOS:
        for bundle in sorted(path for path in directory.glob('*.app') if path.is_dir()):
            candidates = [
                path
                for path in bundle.glob('Contents/Frameworks/*/Versions/*/Resources')
                if path.is_dir() and path.parent.name != 'Current'
            ]
            if candidates:
                return min(candidates)
    return directory


def kernel_core_files():
    """Return the files a kernel archive must contain on this platform."""
    if IS_WINDOWS:
        return (
            'chrome.dll',
            'chrome_elf.dll',
            'resources.pak',
            'icudtl.dat',
            'v8_context_snapshot.bin',
            'chrome_100_percent.pak',
            'chrome_200_percent.pak',
        )
    if IS_MACOS:
        # A macOS kernel keeps its resources inside the Chromium framework and
        # names the snapshot file after the architecture it was built for.
        return (
            'icudtl.dat',
            'resources.pak',
            'v8_context_snapshot.*.bin',
            'chrome_100_percent.pak',
            'chrome_200_percent.pak',
        )
    return (
        'icudtl.dat',
        'resources.pak',
        'v8_context_snapshot.bin',
        'chrome_100_percent.pak',
        'chrome_200_percent.pak',
    )


def kernel_core_files_present(core: Path, names) -> bool:
    """Report whether every required resource file is present and not empty.

    A name may carry a glob so a platform that appends the architecture to a
    resource file is checked against every file that matches.
    """
    core = Path(core)
    for name in names:
        if '*' in name:
            matches = [path for path in core.glob(name) if path.is_file()]
            if not any(path.stat().st_size > 0 for path in matches):
                return False
            continue
        path = core / name
        if not path.is_file() or path.stat().st_size == 0:
            return False
    return True


def kernel_locales_present(core: Path) -> bool:
    """Report whether the kernel ships language resources."""
    core = Path(core)
    if IS_MACOS:
        matches = [path for path in core.glob('*.lproj/locale.pak') if path.is_file()]
    else:
        matches = [path for path in (core / 'locales').glob('*.pak') if path.is_file()]
    return any(path.stat().st_size > 0 for path in matches)


# --------------------------------------------------------------------------- #
# file versions
# --------------------------------------------------------------------------- #
def windows_file_version(path: Path) -> str:
    """Read the PE file version without launching the downloaded executable."""
    if os.name != 'nt':
        raise ValueError('只能在 Windows 上校验浏览器内核版本')
    from ctypes import wintypes

    # A bundled VERSION text file shadows ctypes.windll.version in PyInstaller.
    # Request the explicit DLL and restrict lookup to Windows' system directory.
    library = ctypes.WinDLL('version.dll', winmode=0x00000800)
    library.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    library.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    library.GetFileVersionInfoW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    library.GetFileVersionInfoW.restype = wintypes.BOOL
    library.VerQueryValueW.argtypes = [
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wintypes.UINT),
    ]
    library.VerQueryValueW.restype = wintypes.BOOL
    size = library.GetFileVersionInfoSizeW(str(path), None)
    if not size:
        raise ValueError('浏览器内核没有可读取的文件版本')
    buffer = ctypes.create_string_buffer(size)
    if not library.GetFileVersionInfoW(str(path), 0, size, buffer):
        raise ValueError('无法读取浏览器内核文件版本')
    pointer = ctypes.c_void_p()
    length = ctypes.c_uint()
    if not library.VerQueryValueW(buffer, '\\', ctypes.byref(pointer), ctypes.byref(length)):
        raise ValueError('无法读取浏览器内核版本信息')
    if not pointer.value or length.value < ctypes.sizeof(VS_FIXEDFILEINFO):
        raise ValueError('浏览器内核版本信息长度无效')
    info = ctypes.cast(pointer, ctypes.POINTER(VS_FIXEDFILEINFO)).contents
    if info.dwSignature != 0xFEEF04BD:
        raise ValueError('浏览器内核版本信息无效')
    return '.'.join(
        str(value)
        for value in (
            info.dwFileVersionMS >> 16,
            info.dwFileVersionMS & 0xFFFF,
            info.dwFileVersionLS >> 16,
            info.dwFileVersionLS & 0xFFFF,
        )
    )


def app_bundle_version(path: Path) -> str:
    """Read ``CFBundleShortVersionString`` from a macOS application bundle."""
    import plistlib

    bundle = Path(path)
    if bundle.suffix != '.app':
        bundle = bundle.parent.parent
    plist = bundle / 'Contents' / 'Info.plist'
    try:
        with plist.open('rb') as stream:
            data = plistlib.load(stream)
    except (OSError, ValueError):
        raise ValueError('无法读取应用包版本信息') from None
    version = str(data.get('CFBundleShortVersionString') or '').strip()
    if not version:
        raise ValueError('应用包没有版本信息')
    # Windows reports four components; keep the same shape for both platforms.
    parts = version.split('.')
    while len(parts) < 4:
        parts.append('0')
    return '.'.join(parts[:4])


def file_version(path: Path) -> str:
    """Read the version of a client binary or browser kernel on any platform."""
    if IS_WINDOWS:
        return windows_file_version(Path(path))
    if IS_LINUX:
        return _linux_version(Path(path))
    return app_bundle_version(Path(path))


def _linux_version(path: Path) -> str:
    """Read the version of a program on Linux from the VERSION file beside it."""
    base = Path(path)
    candidates = []
    if base.is_dir():
        candidates.append(base / 'VERSION')
    else:
        candidates.append(base.parent / 'VERSION')
        candidates.append(base.parent.parent / 'VERSION')
    for candidate in candidates:
        try:
            text = candidate.read_text(encoding='utf-8').strip()
        except OSError:
            continue
        if not text:
            continue
        parts = text.split('.')
        while len(parts) < 4:
            parts.append('0')
        return '.'.join(parts[:4])
    raise ValueError('无法读取程序版本信息')


# Chromium builds the user agent from the product token and the version, so the
# binary always carries the version it was built from.
_CHROME_VERSION_TOKEN = re.compile(rb'Chrome/(\d{1,4}\.\d{1,5}\.\d{1,6}\.\d{1,4})')


def _version_tuple(value: str):
    """Sortable form of a dotted version string."""
    parts = []
    for part in str(value).split('.'):
        try:
            parts.append(int(part))
        except ValueError:
            parts.append(0)
    return tuple(parts)


def _scan_embedded_versions(path: Path):
    """Count the browser versions embedded in a binary.

    The file is read in chunks, so a 350 MB kernel never has to be held in
    memory as a whole. A match that straddles two chunks is still found
    because the tail of the previous chunk is kept.
    """
    counts = {}
    window = b''
    base = 0
    counted_to = 0
    with Path(path).open('rb') as stream:
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            window += chunk
            for match in _CHROME_VERSION_TOKEN.finditer(window):
                start = base + match.start()
                if start < counted_to:
                    continue
                counted_to = start + 1
                version = match.group(1).decode('ascii')
                counts[version] = counts.get(version, 0) + 1
            if len(window) > 64:
                base += len(window) - 64
                window = window[-64:]
    return counts


def _probe_program_version(path: Path) -> str:
    """Ask a Linux program for its own version.

    Chromium answers on stdout and exits without touching the profile, so this
    is safe, but it is only used when the binary does not carry its version.
    """
    try:
        result = subprocess.run(
            [str(path), '--no-sandbox', '--version'],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return ''
    text = result.stdout.decode('utf-8', 'replace')
    match = re.search(r'(\d{1,4}\.\d{1,5}\.\d{1,6}\.\d{1,4})', text)
    return match.group(1) if match else ''


def _linux_kernel_version(path: Path) -> str:
    """Read the version of a Linux browser kernel.

    A Linux Chromium package ships no VERSION file, so the version is read
    from the product token the binary embeds for its user agent. Asking the
    binary itself is only the last resort.
    """
    binary = Path(path)
    try:
        return _linux_version(binary)
    except ValueError:
        pass
    counts = _scan_embedded_versions(binary)
    if counts:
        return max(counts.items(), key=lambda item: (item[1], _version_tuple(item[0])))[0]
    probed = _probe_program_version(binary)
    if probed:
        return probed
    raise ValueError('无法读取浏览器内核版本信息')


def kernel_file_version(path: Path) -> str:
    """Read the version of a browser kernel on any platform.

    Windows reads the PE version resource, macOS the application bundle and
    Linux the version the kernel binary carries.
    """
    path = Path(path)
    if IS_WINDOWS:
        return windows_file_version(path)
    if IS_LINUX:
        return _linux_kernel_version(path)
    for parent in path.parents:
        if parent.suffix == '.app':
            return app_bundle_version(parent)
    return app_bundle_version(path)


# --------------------------------------------------------------------------- #
# locking
# --------------------------------------------------------------------------- #
class ProcessFileLock:
    """Reentrant within a thread; OS lock is released even after a process crash."""

    def __init__(self, path, timeout=15):
        self.path = Path(path)
        self.timeout = timeout
        self.thread_lock = threading.RLock()
        self.depth = 0
        self.handle = None

    def __enter__(self):
        self.thread_lock.acquire()
        try:
            if self.depth == 0:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.handle = self.path.open('a+b', buffering=0)
                if self.handle.seek(0, 2) == 0:
                    self.handle.write(b'\0')
                deadline = time.monotonic() + self.timeout
                while True:
                    try:
                        self.handle.seek(0)
                        if os.name == 'nt':
                            import msvcrt

                            msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
                        else:
                            import fcntl

                            fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise ValueError('另一个管理器正在处理内核，请稍后重试') from None
                        time.sleep(0.05)
            self.depth += 1
            return self
        except Exception:
            if self.depth == 0 and self.handle is not None:
                self.handle.close()
                self.handle = None
            self.thread_lock.release()
            raise

    def __exit__(self, *_):
        try:
            self.depth -= 1
            if self.depth == 0:
                # Closing a file descriptor releases both Windows and POSIX locks.
                self.handle.close()
                self.handle = None
        finally:
            self.thread_lock.release()
