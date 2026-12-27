"""Side-by-side browser-kernel installation and selection."""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import errno
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import platform
import re
import shutil
import ssl
import stat
import subprocess
import sys
import tarfile
import threading
import time
import traceback
from urllib import error as urlerror, request
from urllib.parse import urlparse
import uuid
import zipfile
from platform_compat import (
    IS_LINUX,
    IS_MACOS,
    IS_WINDOWS,
    KERNEL_PLATFORM_ID,
    KERNEL_PLATFORM_LABEL,
    ProcessFileLock,
    kernel_core_files,
    kernel_core_files_present,
    kernel_executable_architecture,
    kernel_executable_path,
    kernel_executable_relative,
    kernel_file_version,
    kernel_locales_present,
    kernel_payload_root,
    kernel_resources_directory,
    host_architecture,
    windows_file_version,
)

if __package__:
    from .kernel_transport import open_download_response, remaining_seconds, tls_error
    from .diagnostics import report_failure as report_diagnostic_failure
    from .kernel_signature import (
        OUTCOME_UNSIGNED,
        KernelSignatureError,
        verify_release,
    )
else:
    from kernel_transport import open_download_response, remaining_seconds, tls_error
    from diagnostics import report_failure as report_diagnostic_failure
    from kernel_signature import (
        OUTCOME_UNSIGNED,
        KernelSignatureError,
        verify_release,
    )


VERSION_RE = re.compile(r'^\d+\.\d+\.\d+\.\d+$')
MAX_PACKAGE_BYTES = 2 * 1024**3
MAX_EXTRACTED_BYTES = 6 * 1024**3
MAX_ARCHIVE_FILES = 50000
TRUSTED_DOWNLOAD_ORIGIN = 'https://download.r0browser.com'
# The server publishes a fixed kernel under the same version number, so the
# version alone cannot tell whether the installed copy is the current one.
# The hash of the package does, and the release list is cached for a short
# while to keep the start of an environment fast.
REPAIR_CHECK_TTL = 60.0
DOWNLOAD_RETRY_LIMIT = 5
DOWNLOAD_READ_BYTES = 1024 * 1024
DOWNLOAD_SEGMENT_BYTES = 8 * 1024 * 1024
DOWNLOAD_DEADLINE_SECONDS = 30 * 60
DOWNLOADER_REVISION = '2026-10-20-segmented-winhttp-v1'
ACTIVE_JOB_STATES = ('queued', 'downloading', 'verifying', 'extracting', 'installing')
INSTALL_MANIFEST = '.r0-kernel.json'
# Chromium may append, rotate or remove these after a successful installation.
# Keep this allowlist narrow: other packaged files still require exact sizes.
RUNTIME_LOG_RE = re.compile(r'^(?:debug|chrome_debug)\.log(?:\.old|\.\d+)?$', re.IGNORECASE)
CORE_FILES = kernel_core_files()
DIAGNOSTIC_LOG_MAX_BYTES = 5 * 1024 * 1024
DIAGNOSTIC_LOG_BACKUPS = 3
# The kernels are published as ZIP on Windows and macOS, as a tar archive or as
# a Debian package on Linux, and a Windows kernel may also be published as 7z,
# so every container format has to be understood.
ZIP_ARCHIVE_SUFFIXES = ('.zip',)
TAR_ARCHIVE_SUFFIXES = ('.tar.gz', '.tgz', '.tar.bz2', '.tbz2', '.tar.xz', '.txz')
DEB_ARCHIVE_SUFFIXES = ('.deb',)
# A Debian package is an ar archive whose payload member holds the files.
AR_MAGIC = b'!<arch>\n'
AR_HEADER_SIZE = 60
DEB_DATA_MEMBER = 'data.tar'
# An update that failed for a reason a later attempt can overcome must not keep
# an environment from starting: the newest installed kernel is launched
# instead. `manager/cloud.py` turns an unreachable API into this message and an
# HTTP status into the `status` attribute of a ValueError.
TRANSIENT_HTTP_STATUSES = (408, 429, 500, 502, 503, 504)
CLOUD_UNREACHABLE_MESSAGE = '无法连接云端服务，请检查网络后重试'


def archive_kind(filename):
    """Return the container format of a kernel package.

    The result is ``zip``, ``tar``, ``deb``, ``7z`` or an empty string for a
    package the manager cannot install automatically.
    """
    name = str(filename or '').lower()
    if name.endswith(ZIP_ARCHIVE_SUFFIXES):
        return 'zip'
    if name.endswith(TAR_ARCHIVE_SUFFIXES):
        return 'tar'
    if name.endswith(DEB_ARCHIVE_SUFFIXES):
        return 'deb'
    if IS_WINDOWS and name.endswith('.7z'):
        return '7z'
    return ''


def archive_suffix(kind):
    """Return the file suffix the downloaded package is cached under."""
    return {'zip': '.zip', 'tar': '.tar.gz', 'deb': '.deb', '7z': '.7z'}[kind]


def _ar_long_names(table):
    """Return the member names of the table a GNU ar archive carries."""
    names = {}
    for line in table.split(b'\n'):
        if not line:
            continue
        names[len(names)] = line.decode('utf-8', 'replace').rstrip('/')
    return names


def _ar_member_name(raw_name, names):
    """Return the real name of a member of an ar archive."""
    if raw_name.startswith('#1/'):
        raise ValueError('内核安装包中的 deb 文件使用了不支持的名称格式')
    if raw_name.startswith('/') and raw_name[1:].isdigit():
        return names.get(int(raw_name[1:]), '')
    return raw_name.rstrip('/')


def _ar_members(stream):
    """Return the members of an ar archive as (name, offset, size) tuples."""
    if stream.read(len(AR_MAGIC)) != AR_MAGIC:
        raise ValueError('内核安装包不是有效的 deb 文件')
    names = {}
    members = []
    while True:
        header = stream.read(AR_HEADER_SIZE)
        if not header:
            break
        if len(header) < AR_HEADER_SIZE:
            raise ValueError('内核安装包中的 deb 文件已损坏')
        raw_name = header[0:16].decode('utf-8', 'replace').rstrip()
        size_text = header[48:58].decode('utf-8', 'replace').strip()
        if not size_text.isdigit():
            raise ValueError('内核安装包中的 deb 文件已损坏')
        size = int(size_text)
        offset = stream.tell()
        if raw_name == '//':
            # Long member names live in a table of their own.
            names = _ar_long_names(stream.read(size))
            stream.seek(offset + size + (size % 2), os.SEEK_SET)
            continue
        members.append((_ar_member_name(raw_name, names), offset, size))
        # Every member is padded to an even number of bytes.
        stream.seek(offset + size + (size % 2), os.SEEK_SET)
    return members


def _deb_data_member(stream):
    """Return the offset and the size of the payload member of a deb file."""
    for name, offset, size in _ar_members(stream):
        if name.startswith(DEB_DATA_MEMBER):
            return offset, size
    raise ValueError('内核安装包中的 deb 文件没有数据成员')


class _ArchiveMember:
    """A read-only view of one member of an ar archive."""

    def __init__(self, stream, offset, size):
        self._stream = stream
        self._offset = offset
        self._size = size
        self._position = 0

    def read(self, amount=-1):
        if amount is None or amount < 0:
            amount = self._size - self._position
        amount = max(0, min(amount, self._size - self._position))
        if not amount:
            return b''
        self._stream.seek(self._offset + self._position)
        data = self._stream.read(amount)
        self._position += len(data)
        return data

    def seek(self, offset, whence=os.SEEK_SET):
        if whence == os.SEEK_SET:
            position = offset
        elif whence == os.SEEK_CUR:
            position = self._position + offset
        else:
            position = self._size + offset
        self._position = max(0, min(position, self._size))
        return self._position

    def tell(self):
        return self._position


SENSITIVE_QUERY_RE = re.compile(
    r'([?&](?:token|access_token|authorization|signature|sign|e)=)[^&\s\"\']+',
    re.IGNORECASE,
)


def _redact_log_value(value):
    if isinstance(value, dict):
        return {str(key): _redact_log_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact_log_value(item) for item in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    text = SENSITIVE_QUERY_RE.sub(r'\1<redacted>', str(value))
    return text[:12000]


def _same_origin(parsed, origin):
    """Compare URL origins while treating omitted default ports as equivalent."""
    expected = urlparse(origin)
    try:
        parsed_port = parsed.port or (
            443 if parsed.scheme == 'https' else 80 if parsed.scheme == 'http' else None
        )
        expected_port = expected.port or (
            443 if expected.scheme == 'https' else 80 if expected.scheme == 'http' else None
        )
    except ValueError:
        return False
    return (
        parsed.scheme.lower() == expected.scheme.lower()
        and (parsed.hostname or '').lower() == (expected.hostname or '').lower()
        and parsed_port == expected_port
        and not parsed.username
        and not parsed.password
    )


def is_trusted_api_download_url(url, api_origin, asset_id):
    """Accept only the authoritative API endpoint for the requested asset."""
    parsed = urlparse(str(url or ''))
    expected_path = f'/api/v1/public/software/assets/{asset_id}/download'
    return (
        _same_origin(parsed, api_origin)
        and parsed.path == expected_path
        and not parsed.query
        and not parsed.fragment
    )


def is_trusted_download_response_url(url, api_origin, asset_id):
    """Accept the API response itself or its exact, HTTPS CDN asset redirect."""
    if is_trusted_api_download_url(url, api_origin, asset_id):
        return True
    parsed = urlparse(str(url or ''))
    return (
        _same_origin(
            parsed,
            'https://download-global.r0browser.com'
            if api_origin == 'https://api-global.r0browser.com'
            else TRUSTED_DOWNLOAD_ORIGIN,
        )
        and parsed.path == f'/software/assets/{asset_id}'
        and not parsed.fragment
    )


class KernelStorageError(ValueError):
    """Local storage errors must not be retried as network failures."""


class _KernelPublishAccessDenied(OSError):
    """Windows refused to move the staged payload into its installed directory."""


class KernelDownloadError(ValueError):
    """A kernel download job failed; ``transient`` says whether a retry can help."""

    def __init__(self, message, *, transient=False):
        super().__init__(message)
        self.transient = bool(transient)


def is_transient_download_failure(exc):
    """Return whether a failed kernel update may be retried later.

    Only a failure that a later attempt can overcome - an unreachable server, a
    timeout or a server side error - keeps an already installed kernel usable.
    A signature failure, a refused certificate or a local storage error never
    does: those must stop the install instead of silently launching something
    else.
    """
    if isinstance(exc, (KernelSignatureError, KernelStorageError)):
        return False
    if isinstance(exc, KernelDownloadError):
        return bool(exc.transient)
    if isinstance(exc, ssl.SSLCertVerificationError):
        return False
    if isinstance(exc, urlerror.HTTPError):
        return exc.code in TRANSIENT_HTTP_STATUSES
    if isinstance(exc, (urlerror.URLError, HTTPException, TimeoutError, ConnectionError)):
        return True
    if isinstance(exc, OSError):
        return True
    status = getattr(exc, 'status', None)
    if isinstance(status, int):
        return status in TRANSIENT_HTTP_STATUSES
    return isinstance(exc, ValueError) and str(exc).startswith(CLOUD_UNREACHABLE_MESSAGE)


class KernelManager:
    def __init__(
        self,
        data: Path,
        cloud,
        install_root: Path,
        fallback_version: str,
        legacy_install_roots=(),
        version_reader=kernel_file_version,
        auto_download=True,
        read_only=False,
        client_version='',
        signature_policy=None,
    ):
        # Browser binaries have one canonical, human-readable location:
        #   %APPDATA%/r0browser/cwd_global/chrome_<major>/<four-part-version>/chrome.exe
        # Runtime-only metadata and temporary files stay under runtime/manager.
        self.metadata_root = data / 'kernels'
        self.root = install_root.resolve()
        self.downloads = self.metadata_root / 'downloads'
        self.staging = self.metadata_root / 'staging'
        self.versions = self.root
        self.index_path = self.metadata_root / 'index.json'
        for directory in (self.metadata_root, self.downloads, self.staging, self.versions):
            directory.mkdir(parents=True, exist_ok=True)
        self.cloud = cloud
        self.data_dir = Path(data)
        self.client_version = str(client_version or '')
        self.fallback_version = fallback_version
        self.legacy_install_roots = tuple(Path(root).resolve() for root in legacy_install_roots)
        self.version_reader = version_reader
        # None means the policy of the environment; it is resolved when a
        # release is verified, so a misconfigured variable refuses the install
        # instead of breaking the manager itself.
        self.signature_policy = signature_policy
        self.lock = ProcessFileLock(self.metadata_root / 'index.lock')
        self.read_only = read_only
        self.log_lock = threading.RLock()
        self.log_path = data / 'logs' / 'kernel-install.log'
        self._logged_diagnostics = set()
        self.jobs = {}
        self.shutting_down = False
        self.download_threads = []
        self.auto_download_job_id = ''
        self.auto_download_error = ''
        self._release_catalog_lock = threading.Lock()
        self._release_catalogs = {}
        # The release list is asked for again only after the cache is old.
        self._repair_cache = {}
        self.on_kernel_job_finished = None
        system_root = os.environ.get('SystemRoot', '')
        system_version_dll = Path(system_root) / 'System32' / 'version.dll' if system_root else None
        self._log(
            'manager_initialized',
            downloader_revision=DOWNLOADER_REVISION,
            frozen=bool(getattr(sys, 'frozen', False)),
            python=platform.python_version(),
            python_executable=sys.executable,
            openssl=ssl.OPENSSL_VERSION,
            platform=platform.platform(),
            architecture=platform.machine(),
            process_id=os.getpid(),
            resource_root=getattr(sys, '_MEIPASS', ''),
            data_root=data.resolve(),
            install_root=self.root,
            metadata_root=self.metadata_root.resolve(),
            api_origin=getattr(self.cloud, 'origin', ''),
            system_version_dll=system_version_dll or '',
            system_version_dll_exists=bool(system_version_dll and system_version_dll.is_file()),
        )
        if not read_only:
            self._ensure_index()
        with self.lock:
            previous = self._load().get('last_jobs', {})
            for job in previous.values():
                if (
                    isinstance(job, dict)
                    and job.get('status') in ('failed', 'completed')
                    and job.get('id')
                ):
                    self.jobs[job['id']] = {**job, 'diagnostic_log': str(self.log_path)}
            if self.jobs:
                self.auto_download_job_id = max(
                    self.jobs.values(), key=lambda job: job.get('created_at', 0)
                )['id']
        if auto_download and not read_only:
            threading.Thread(target=self._ensure_current_available, daemon=True).start()

    def _rotate_log(self):
        if not self.log_path.is_file() or self.log_path.stat().st_size < DIAGNOSTIC_LOG_MAX_BYTES:
            return
        for number in range(DIAGNOSTIC_LOG_BACKUPS, 0, -1):
            source = (
                self.log_path
                if number == 1
                else self.log_path.with_name(f'{self.log_path.name}.{number - 1}')
            )
            destination = self.log_path.with_name(f'{self.log_path.name}.{number}')
            if not source.exists():
                continue
            destination.unlink(missing_ok=True)
            source.replace(destination)

    def _log(self, event, level='INFO', **fields):
        """Append one redacted diagnostic record without affecting manager operation."""
        log_path = getattr(self, 'log_path', None)
        log_lock = getattr(self, 'log_lock', None)
        if log_path is None or log_lock is None:
            return
        record = {
            'time': datetime.now(timezone.utc)
            .isoformat(timespec='milliseconds')
            .replace('+00:00', 'Z'),
            'level': str(level),
            'event': str(event),
            'pid': os.getpid(),
            'thread': threading.current_thread().name,
            **{str(key): _redact_log_value(value) for key, value in fields.items()},
        }
        try:
            with log_lock:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                self._rotate_log()
                with log_path.open('a', encoding='utf-8', newline='\n') as output:
                    output.write(
                        json.dumps(record, ensure_ascii=False, separators=(',', ':')) + '\n'
                    )
        except Exception:
            # Diagnostics must never turn a recoverable download into a failure.
            pass

    def _log_once(self, key, event, level='INFO', **fields):
        marker = tuple(str(part) for part in key)
        with self.log_lock:
            if marker in self._logged_diagnostics:
                return
            self._logged_diagnostics.add(marker)
        self._log(event, level=level, **fields)

    def _canonical_executable(self, version):
        version = str(version or '').strip()
        if not VERSION_RE.fullmatch(version):
            raise ValueError('浏览器内核版本号无效')
        return kernel_executable_path(self._version_directory(version)).resolve()

    def _version_directory(self, version):
        version = str(version or '').strip()
        if not VERSION_RE.fullmatch(version):
            raise ValueError('浏览器内核版本号无效')
        major = version.split('.', 1)[0]
        return (self.versions / f'chrome_{major}' / version).resolve()

    def _canonical_relative_path(self, version):
        major = str(version).split('.', 1)[0]
        base = Path(f'chrome_{major}') / str(version)
        try:
            executable = self._canonical_executable(version)
            return base / executable.relative_to(self._version_directory(version))
        except (OSError, ValueError):
            # The kernel is not installed yet, so the canonical layout is used.
            return base / kernel_executable_relative()

    def _legacy_entry_path(self, entry):
        value = Path(str(entry.get('path', '')))
        return value.resolve() if entry.get('external') else (self.metadata_root / value).resolve()

    def _migrate_legacy_install(self, version, entry):
        """Move an old manager-owned install into the canonical browser-local layout."""
        if entry.get('external'):
            return False
        legacy_executable = self._legacy_entry_path(entry)
        legacy_versions = (self.metadata_root / 'versions').resolve()
        try:
            owned = legacy_executable.is_relative_to(legacy_versions)
        except ValueError:
            owned = False
        if not owned or not legacy_executable.is_file():
            return False
        target_dir = self._version_directory(version)
        if target_dir.exists():
            return False
        target_dir.parent.mkdir(parents=True, exist_ok=True)
        source_dir = legacy_executable.parent
        shutil.move(str(source_dir), str(target_dir))
        # Remove empty legacy version containers, but never remove the metadata root.
        parent = source_dir.parent
        while parent != self.metadata_root and parent.is_relative_to(self.metadata_root):
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent
        return self._canonical_executable(version).is_file()

    def _migrate_previous_standard_install(self, version):
        target_dir = self._version_directory(version)
        if target_dir.exists():
            return False
        for legacy_root in self.legacy_install_roots:
            source_executable = legacy_root / version / kernel_executable_relative()
            if not source_executable.is_file():
                continue
            target_dir.parent.mkdir(parents=True, exist_ok=True)
            source_dir = source_executable.parent
            shutil.move(str(source_dir), str(target_dir))
            return self._canonical_executable(version).is_file()
        return False

    def _ensure_index(self):
        with self.lock:
            data = self._load()
            installed = data.setdefault('installed', {})
            if self.fallback_version not in installed:
                installed[self.fallback_version] = {
                    'version': self.fallback_version,
                    'platform': KERNEL_PLATFORM_ID,
                    'channel': 'stable',
                    'path': str(self._canonical_relative_path(self.fallback_version)),
                    'external': False,
                    'sha256': '',
                    'asset_id': '',
                    'installed_at': 0,
                }
            for version, entry in list(installed.items()):
                if not VERSION_RE.fullmatch(str(version)) or not isinstance(entry, dict):
                    installed.pop(version, None)
                    continue
                recorded_platform = str(entry.get('platform') or '').strip()
                if recorded_platform and recorded_platform != KERNEL_PLATFORM_ID:
                    # The kernel on disk was built for another CPU architecture
                    # and cannot run on this machine. It is dropped from the
                    # index instead of being relabelled, so the manager
                    # downloads the kernel of this architecture.
                    installed.pop(version, None)
                    self._log(
                        'kernel_platform_mismatch',
                        version=version,
                        installed_platform=recorded_platform,
                        required_platform=KERNEL_PLATFORM_ID,
                    )
                    continue
                canonical = self._canonical_executable(version)
                if not canonical.is_file():
                    if not self._migrate_previous_standard_install(version):
                        self._migrate_legacy_install(version, entry)
                entry['version'] = version
                entry['platform'] = KERNEL_PLATFORM_ID
                entry['path'] = str(self._canonical_relative_path(version))
                entry['external'] = False
            data.setdefault('current_version', self.fallback_version)
            data['schema'] = 2
            self._save(data)

    def _load(self):
        if not self.index_path.is_file():
            return {'schema': 2, 'current_version': self.fallback_version, 'installed': {}}
        try:
            data = json.loads(self.index_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            raise ValueError('本地内核注册表损坏') from None
        if not isinstance(data, dict) or not isinstance(data.get('installed', {}), dict):
            raise ValueError('本地内核注册表格式无效')
        data.setdefault('schema', 2)
        return data

    def _save(self, data):
        if self.read_only:
            raise ValueError('浏览器工作进程不能修改内核，请在管理器中操作')
        temp = self.index_path.with_name(f'index.{uuid.uuid4().hex}.tmp')
        try:
            with temp.open('x', encoding='utf-8') as output:
                json.dump(data, output, ensure_ascii=False, indent=2)
                output.flush()
                os.fsync(output.fileno())
            temp.replace(self.index_path)
        finally:
            temp.unlink(missing_ok=True)

    def _validate_payload(self, directory, version):
        """Validate an installed kernel payload rooted at ``directory``.

        ``directory`` is the payload root: the folder that holds the browser
        files on Windows and Linux, and the folder that holds the application
        bundle on macOS.
        """
        directory = Path(directory)
        executable = kernel_executable_path(directory)
        actual = self.version_reader(executable)
        if actual != version:
            raise ValueError(f'内核文件版本 {actual} 与发布版本 {version} 不一致')
        required_files = kernel_core_files()
        core = directory / version if (directory / version / required_files[0]).is_file() else directory
        core = kernel_resources_directory(core)
        if not kernel_core_files_present(core, required_files):
            raise ValueError('内核文件不完整：缺少 DLL 或资源文件，请重新安装')
        if not kernel_locales_present(core):
            raise ValueError('内核语言资源缺失，请重新安装')
        marker = directory / INSTALL_MANIFEST
        if marker.exists():
            manifest = json.loads(marker.read_text(encoding='utf-8'))
            if (
                not isinstance(manifest, dict)
                or manifest.get('version') != version
                or not isinstance(manifest.get('files'), dict)
                or not manifest['files']
            ):
                raise ValueError('内核安装完整性记录无效，请重新安装')
            for name, size in manifest['files'].items():
                relative = PurePosixPath(name)
                if (
                    relative.is_absolute()
                    or '..' in relative.parts
                    or any(':' in part or '\\' in part for part in relative.parts)
                ):
                    raise ValueError('内核安装完整性记录路径无效')
                # Also accept old manifests containing logs; no reinstall is needed.
                # Validate paths first so the exemption cannot hide traversal entries.
                if RUNTIME_LOG_RE.fullmatch(relative.name):
                    continue
                path = directory.joinpath(*relative.parts)
                if not path.is_file() or path.stat().st_size != size:
                    raise ValueError(f'内核文件缺失或大小改变：{name}，请重新安装')
        return actual

    def _entry_path(self, entry, version=''):
        return self._canonical_executable(version or entry.get('version'))

    def _kernel_available(self, version):
        executable = self._canonical_executable(version)
        if not executable.is_file():
            self._log_once(
                ('kernel_missing', version, executable),
                'kernel_unavailable',
                level='WARNING',
                version=version,
                reason='executable_missing',
                executable=executable,
            )
            return False
        architecture = kernel_executable_architecture(executable)
        expected = host_architecture()
        if architecture and expected and architecture != expected:
            # The catalogue publishes one kernel per architecture. A kernel of
            # another architecture cannot run here, so it is not available and
            # the manager downloads the kernel of this machine instead.
            self._log_once(
                ('kernel_architecture_mismatch', version, architecture, expected, executable),
                'kernel_unavailable',
                level='WARNING',
                version=version,
                reason='architecture_mismatch',
                executable=executable,
                kernel_architecture=architecture,
                host_architecture=expected,
            )
            return False
        try:
            actual_version = self._validate_payload(kernel_payload_root(executable), version)
            if actual_version != version:
                self._log_once(
                    ('kernel_version_mismatch', version, actual_version, executable),
                    'kernel_unavailable',
                    level='WARNING',
                    version=version,
                    reason='version_mismatch',
                    executable=executable,
                    actual_version=actual_version,
                )
                return False
            self._log_once(
                ('kernel_available', version, executable),
                'kernel_available',
                version=version,
                executable=executable,
                file_size=executable.stat().st_size,
            )
            return True
        except (OSError, ValueError) as exc:
            self._log_once(
                ('kernel_version_read_failed', version, type(exc).__name__, str(exc)),
                'kernel_version_read_failed',
                level='ERROR',
                version=version,
                executable=executable,
                error_type=type(exc).__name__,
                error=str(exc),
                traceback=traceback.format_exc(),
            )
            return False

    def _fallback_kernel(self, data):
        """Return the newest installed kernel that can still be launched."""
        installed = data.get('installed', {})
        for candidate in sorted(installed, key=self._version_key, reverse=True):
            if not self._kernel_available(candidate):
                continue
            entry = installed[candidate]
            return {
                **entry,
                'version': candidate,
                'executable': str(self._entry_path(entry, candidate)),
            }
        return None

    def resolve(self, version=''):
        with self.lock:
            data = self._load()
            version = str(version or data.get('current_version') or self.fallback_version)
            entry = data.get('installed', {}).get(version)
            if not entry:
                entry = {'version': version}
            executable = self._entry_path(entry, version)
            if not self._kernel_available(version):
                self._log(
                    'kernel_resolve_triggered_download',
                    level='WARNING',
                    version=version,
                    executable=executable,
                )
                try:
                    self._ensure_version_available(version)
                except Exception as exc:
                    # An unreachable release service must not block a launch:
                    # the newest installed kernel is used instead. A release
                    # that failed verification is never replaced by something
                    # else, so the error is raised as it is.
                    if not is_transient_download_failure(exc):
                        raise
                    fallback = self._fallback_kernel(data)
                    if not fallback:
                        raise
                    self._log(
                        'kernel_resolve_fallback',
                        level='WARNING',
                        version=version,
                        fallback_version=fallback['version'],
                        error_type=type(exc).__name__,
                        error=str(exc),
                    )
                    return fallback
                raise ValueError(f'内核 {version} 缺失或版本不符，管理器已开始自动下载，请稍后再试')
        return {**entry, 'version': version, 'executable': str(executable)}

    def current(self):
        return self.resolve('')

    def current_version(self):
        with self.lock:
            data = self._load()
            return str(data.get('current_version') or self.fallback_version)

    @staticmethod
    def _version_key(value):
        try:
            return tuple(int(part) for part in str(value).split('.'))
        except ValueError:
            return (0,)

    def _cloud_releases(self):
        rows = self.cloud.releases()
        if not isinstance(rows, list):
            raise ValueError('发布服务返回了无效的内核列表')
        result = []
        for row in rows:
            if (
                not isinstance(row, dict)
                or row.get('kind') != 'kernel'
                or row.get('platform') != KERNEL_PLATFORM_ID
            ):
                continue
            version = str(row.get('version', '')).strip()
            if not VERSION_RE.fullmatch(version):
                continue
            item = {
                key: row.get(key)
                for key in (
                    'id',
                    'version',
                    'platform',
                    'channel',
                    'notes',
                    'url',
                    'sha256',
                    'filename',
                    'size_bytes',
                    'recommended',
                    'created_at',
                    'source',
                    'signature',
                    'signing_key_id',
                )
            }
            item['id'] = str(item.get('id') or '')
            item['version'] = version
            item['recommended'] = bool(item.get('recommended'))
            item['size_bytes'] = int(item.get('size_bytes') or 0)
            result.append(item)
        result.sort(key=lambda item: self._version_key(item['version']), reverse=True)
        return result

    def preload_releases(self):
        """Warm the release list without delaying the manager's window."""
        threading.Thread(
            target=self._cached_releases, name='kernel-release-catalog', daemon=True
        ).start()

    def _cached_releases(self, *, refresh=False):
        # A window opened during startup waits for the same in-flight fetch.
        with self._release_catalog_lock:
            origin = getattr(self.cloud, 'origin', '')
            cached = self._release_catalogs.get(origin)
            if cached is not None and not refresh:
                return cached
            try:
                catalog = (self._cloud_releases(), '')
            except ValueError as exc:
                catalog = (cached[0] if cached is not None else [], str(exc))
            if getattr(self.cloud, 'origin', '') == origin:
                self._release_catalogs[origin] = catalog
            return catalog

    def state(self, include_releases=True, *, refresh_releases=True):
        with self.lock:
            data = self._load()
            installed = []
            for version, entry in data.get('installed', {}).items():
                executable = self._entry_path(entry, version)
                installed.append(
                    {
                        **entry,
                        'version': version,
                        'available': self._kernel_available(version),
                        'current': version == data.get('current_version'),
                        'executable': str(executable),
                    }
                )
            installed.sort(key=lambda item: self._version_key(item['version']), reverse=True)
        with self.lock:
            auto_job = (
                dict(self.jobs.get(self.auto_download_job_id, {}))
                if self.auto_download_job_id
                else None
            )
        result = {
            'current_version': data.get('current_version'),
            'installed': installed,
            'root': str(self.root),
            'metadata_root': str(self.metadata_root),
            'diagnostic_log': str(self.log_path),
            'releases': [],
            'release_error': '',
            'auto_download_job': auto_job,
            'auto_download_error': self.auto_download_error,
        }
        if include_releases:
            releases = []
            installed_versions = {item['version']: item for item in installed if item['available']}
            try:
                releases, result['release_error'] = self._cached_releases(refresh=refresh_releases)
                result['releases'] = [
                    self._release_state(
                        item, installed_versions.get(item['version']), data.get('current_version')
                    )
                    for item in releases
                ]
            except ValueError as exc:
                result['release_error'] = str(exc)
            # A kernel copied into the standard directory can be used without an index entry.
            candidates = {item['version'] for item in releases}
            current_version = result['current_version']
            if isinstance(current_version, str) and VERSION_RE.fullmatch(current_version):
                candidates.add(current_version)
            available_versions = set(installed_versions)
            with self.lock:
                for version in candidates.difference(data.get('installed', {})):
                    if self._canonical_executable(version).is_file() and self._kernel_available(
                        version
                    ):
                        available_versions.add(version)
            result['available_versions'] = sorted(
                available_versions, key=self._version_key, reverse=True
            )
        return result

    def _release_state(self, release, installed, current_version):
        managed = installed is not None and not installed.get('external')
        update_available = False
        if managed and self._is_update_candidate(release, installed):
            local_sha = self._installed_sha256(release['version'], installed)
            update_available = bool(
                local_sha and local_sha != str(release['sha256']).strip().lower()
            )
        return {
            **release,
            'installed': installed is not None,
            'managed': managed,
            'update_available': update_available,
            'current': release['version'] == current_version,
        }

    def _ensure_current_available(self):
        try:
            with self.lock:
                data = self._load()
                version = str(data.get('current_version') or self.fallback_version)
            self._log('automatic_kernel_check_started', version=version)
            self._ensure_version_available(version)
        except Exception as exc:
            self.auto_download_error = str(exc)[:500]
            self._log(
                'automatic_kernel_check_failed',
                level='ERROR',
                version=locals().get('version', ''),
                error_type=type(exc).__name__,
                error=str(exc),
                traceback=traceback.format_exc(),
            )

    def _installed_sha256(self, version, entry):
        """Return the hash of the package the installed copy came from.

        The index remembers it for every kernel the manager installed. Copies
        that an older manager installed still carry it in their own
        installation manifest.
        """
        recorded = str((entry or {}).get('sha256') or '').strip().lower()
        if re.fullmatch(r'[0-9a-f]{64}', recorded):
            return recorded
        try:
            marker = kernel_payload_root(self._canonical_executable(version)) / INSTALL_MANIFEST
            manifest = json.loads(marker.read_text(encoding='utf-8'))
        except (OSError, ValueError, KeyError):
            return ''
        value = str(manifest.get('sha256') or '').strip().lower() if isinstance(manifest, dict) else ''
        return value if re.fullmatch(r'[0-9a-f]{64}', value) else ''

    @staticmethod
    def _is_update_candidate(release, installed):
        return bool(
            release.get('source') == 'software'
            and (release.get('channel') or 'stable') == (installed.get('channel') or 'stable')
            and archive_kind(release.get('filename'))
            and re.fullmatch(r'[0-9a-fA-F]{64}', str(release.get('sha256') or '').strip())
        )

    def _release_for_version(self, version, installed, *, refresh=False):
        """Return an installable release for the installed version and channel."""
        now = time.monotonic()
        cached = self._repair_cache
        if cached and not refresh and now - cached['at'] < REPAIR_CHECK_TTL:
            rows = list(cached.get('rows') or [])
        else:
            rows = self._cloud_releases()
            self._repair_cache = {'rows': list(rows), 'at': now}
        for row in rows:
            if row.get('version') == version and self._is_update_candidate(row, installed):
                return row
        return None

    def _kernel_in_use(self, version):
        """Return whether a browser still runs from the installed kernel.

        A repair replaces the kernel directory in place. Windows keeps the
        files locked, so the replace fails on its own and the environment
        keeps the kernel it already has. macOS would let the replace succeed
        and then delete the files underneath the running browser, so the busy
        state is looked up before anything is replaced.
        """
        if not IS_MACOS:
            return False
        try:
            directory = str(self._version_directory(version))
        except (OSError, ValueError):
            return False
        if not directory:
            return False
        try:
            result = subprocess.run(
                ['ps', '-axo', 'pid=,command='],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        if result.returncode != 0:
            return False
        prefix = directory + os.sep
        for line in result.stdout.splitlines():
            parts = line.strip().split(None, 1)
            if len(parts) != 2:
                continue
            if parts[1].startswith(prefix):
                return True
        return False

    def pending_repair(self, version='', *, refresh=False):
        """Offer a same-version update for a usable installed kernel."""
        if not (IS_WINDOWS or IS_MACOS) or self.read_only:
            return None
        with self.lock:
            data = self._load()
            version = str(version or data.get('current_version') or self.fallback_version)
            entry = data.get('installed', {}).get(version)
        if not entry or entry.get('external'):
            return None
        local_sha = self._installed_sha256(version, entry)
        if not local_sha:
            return None
        try:
            release = self._release_for_version(version, entry, refresh=refresh)
        except Exception as exc:
            self._log(
                'kernel_repair_check_failed',
                level='WARNING',
                version=version,
                error_type=type(exc).__name__,
                error=str(exc),
            )
            return None
        if not release:
            return None
        remote_sha = str(release['sha256']).strip().lower()
        if remote_sha == local_sha or not self._kernel_available(version):
            return None
        if self._kernel_in_use(version):
            self._log(
                'kernel_repair_deferred_kernel_in_use',
                level='WARNING',
                version=version,
                asset_id=release.get('id', ''),
                installed_sha256=local_sha,
                expected_sha256=remote_sha,
            )
            return None
        return release

    def has_version(self, version):
        return self._kernel_available(version)

    def release_to_install(self, version):
        release = next((row for row in self._cloud_releases() if row['version'] == version), None)
        if not release:
            raise ValueError(f'官网没有可自动下载的 {KERNEL_PLATFORM_LABEL} 内核 {version}')
        return release

    def _ensure_version_available(self, version):
        if self._kernel_available(version):
            return None
        if self.read_only:
            raise ValueError('内核不可用，请回到管理器的内核页面下载或修复')
        with self.lock:
            for job in reversed(list(self.jobs.values())):
                if job['version'] != version:
                    continue
                if job['status'] in ACTIVE_JOB_STATES:
                    self.auto_download_job_id = job['id']
                    self._log(
                        'kernel_download_reused',
                        job_id=job['id'],
                        version=version,
                        status=job['status'],
                        downloaded=job.get('downloaded', 0),
                    )
                    return dict(job)
                if job['status'] == 'failed':
                    self.auto_download_job_id = job['id']
                    raise KernelDownloadError(
                        f'内核 {version} 上次安装失败：{job["error"]}。请在内核页面手动重试；诊断日志：{self.log_path}',
                        transient=bool(job.get('transient')),
                    )
                break
        release = self.release_to_install(version)
        job = self.start_download(release['id'])
        self.auto_download_job_id = job['id']
        self.auto_download_error = ''
        return job

    def prepare_shutdown(self):
        with self.lock:
            if any(job['status'] in ACTIVE_JOB_STATES for job in self.jobs.values()) or any(
                thread.is_alive() for thread in self.download_threads
            ):
                raise ValueError('内核仍在下载、安装或清理，请等待完成后再退出管理器')
            self.shutting_down = True

    def _verify_release_signature(self, release, job_id=''):
        """Refuse a release whose detached signature does not authenticate it.

        The signature covers the version, hash, size and file name of the
        package, so a compromised release API or CDN cannot serve a package
        together with the hash of that package. A failure is never downgraded:
        it aborts the install.
        """
        try:
            outcome = verify_release(release, policy=self.signature_policy)
        except KernelSignatureError as exc:
            self._log(
                'kernel_signature_rejected',
                level='ERROR',
                job_id=job_id,
                asset_id=release.get('id') or '',
                version=release.get('version') or '',
                signing_key_id=release.get('signing_key_id') or '',
                error=str(exc),
            )
            raise
        if outcome == OUTCOME_UNSIGNED:
            self._log_once(
                ('kernel_signature_absent', release.get('version'), release.get('id')),
                'kernel_signature_absent',
                level='WARNING',
                asset_id=release.get('id') or '',
                version=release.get('version') or '',
                reason='unsigned_release',
            )
        else:
            self._log(
                'kernel_signature_verified',
                job_id=job_id,
                asset_id=release.get('id') or '',
                version=release.get('version') or '',
                signing_key_id=release.get('signing_key_id') or '',
                outcome=outcome,
            )
        return outcome

    def start_download(self, asset_id):
        if self.read_only:
            raise ValueError('请在管理器主窗口下载内核')
        asset_id = str(asset_id or '').strip()
        release = next((row for row in self._cloud_releases() if row['id'] == asset_id), None)
        if not release:
            raise ValueError(f'没有找到可下载的 {KERNEL_PLATFORM_LABEL} 内核版本')
        if release.get('source') != 'software':
            raise ValueError('该版本不支持管理器自动安装')
        if not re.fullmatch(r'[0-9a-fA-F-]{36}', asset_id):
            raise ValueError('内核安装包标识无效')
        sha256 = str(release.get('sha256') or '').strip().lower()
        if not re.fullmatch(r'[0-9a-f]{64}', sha256):
            raise ValueError('发布记录缺少有效的 SHA-256')
        release['sha256'] = sha256
        size = int(release.get('size_bytes') or 0)
        if size <= 0 or size > MAX_PACKAGE_BYTES:
            raise ValueError('内核安装包大小无效')
        kind = archive_kind(release.get('filename'))
        if not kind:
            formats = 'ZIP、7z 或 tar.gz' if IS_WINDOWS else 'ZIP、tar.gz 或 deb'
            raise ValueError(f'自动安装目前只支持 {formats} 内核包')
        release['archive_kind'] = kind
        if not is_trusted_api_download_url(release.get('url'), self.cloud.origin, asset_id):
            raise ValueError('内核下载地址不受信任')
        # Nothing is downloaded for a release whose signature does not check
        # out, so a tampered record never reaches the disk.
        self._verify_release_signature(release)
        with self.lock:
            if self.shutting_down:
                raise ValueError('管理器正在退出，不能开始下载')
            for job in self.jobs.values():
                if job['version'] == release['version'] and job['status'] in ACTIVE_JOB_STATES:
                    return dict(job)
            job_id = uuid.uuid4().hex
            job = {
                'id': job_id,
                'asset_id': asset_id,
                'version': release['version'],
                'filename': release['filename'],
                'status': 'queued',
                'downloaded': 0,
                'total': size,
                'progress': 0,
                'error': '',
                'installed': False,
                'stage': 'queued',
                'diagnostic_log': str(self.log_path),
                'created_at': time.time(),
            }
            self.jobs[job_id] = job
            self.auto_download_job_id = job_id
            self.auto_download_error = ''
            thread = threading.Thread(target=self._download, args=(job_id, release), daemon=True)
            self.download_threads = [item for item in self.download_threads if item.is_alive()]
            self.download_threads.append(thread)
            thread.start()
        self._log(
            'kernel_download_queued',
            job_id=job_id,
            asset_id=asset_id,
            version=release['version'],
            filename=release['filename'],
            size_bytes=size,
            expected_sha256=sha256,
            channel=release.get('channel') or '',
            source=release.get('source') or '',
        )
        return dict(job)

    def job(self, job_id):
        with self.lock:
            job = self.jobs.get(str(job_id))
            if not job:
                raise ValueError('下载任务不存在或管理服务已经重启')
            return dict(job)

    def _update_job(self, job_id, **values):
        with self.lock:
            self.jobs[job_id].update(values)
            if values.get('status') in ('failed', 'completed'):
                try:
                    data = self._load()
                    previous = data.setdefault('last_jobs', {})
                    previous[self.jobs[job_id]['version']] = dict(self.jobs[job_id])
                    self._save(data)
                except Exception as exc:
                    self._log(
                        'kernel_job_persist_failed',
                        level='ERROR',
                        job_id=job_id,
                        error=str(exc),
                        traceback=traceback.format_exc(),
                    )

    def _notify_job_finished(self, job_id):
        """Resume or report the exact download that a launch is waiting for."""
        callback = self.on_kernel_job_finished
        if not callable(callback):
            return
        try:
            callback(job_id)
        except Exception as exc:
            self._log(
                'kernel_install_notification_failed',
                level='ERROR',
                job_id=job_id,
                error_type=type(exc).__name__,
                error=str(exc),
                traceback=traceback.format_exc(),
            )

    @staticmethod
    def _validate_download_response(response, release, offset, end=None):
        status = response.getcode()
        expected_size = int(release['size_bytes'])
        if str(response.headers.get('Content-Encoding') or 'identity').lower() != 'identity':
            raise ValueError('内核下载响应不允许压缩编码')
        # Duplicate framing headers must not be interpreted differently by transports.
        for name in ('Content-Length', 'Content-Range', 'Content-Encoding'):
            values = getattr(response.headers, 'get_all', lambda key: [])(name) or []
            if len(values) > 1:
                raise ValueError('内核下载响应头重复')
        if status == 206:
            value = str(response.headers.get('Content-Range') or '')
            match = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', value)
            if (
                not match
                or int(match.group(1)) != offset
                or not offset <= int(match.group(2)) < expected_size
                or int(match.group(3)) != expected_size
                or (end is not None and int(match.group(2)) != end)
            ):
                raise ValueError('内核下载断点响应无效')
            length = response.headers.get('Content-Length')
            if length and int(length) != int(match.group(2)) - offset + 1:
                raise ValueError('内核下载断点响应长度无效')
        elif status != 200 or offset:
            raise ValueError('内核下载服务器不支持安全断点续传')
        else:
            value = response.headers.get('Content-Length')
            if value and int(value) != expected_size:
                raise ValueError('内核下载响应大小与发布记录不一致')

    def _download_to_part(self, job_id, release, part):
        deadline = time.monotonic() + DOWNLOAD_DEADLINE_SECONDS
        digest = hashlib.sha256()
        downloaded = 0
        failures = 0
        total_failures = 0
        tls_failures = 0
        range_restarts = 0
        # Optional support/QA override changes the verified TLS implementation only.
        transport = (
            'winhttp'
            if os.name == 'nt'
            and os.environ.get('R0_KERNEL_DOWNLOAD_TRANSPORT', '').lower() == 'winhttp'
            else 'python'
        )
        last_logged_progress = 0
        headers = {
            'X-R0-Client': 'desktop',
            'User-Agent': 'R0Browser-Manager/1',
            'Accept-Encoding': 'identity',
        }
        self._log(
            'kernel_download_policy',
            job_id=job_id,
            downloader_revision=DOWNLOADER_REVISION,
            segment_bytes=DOWNLOAD_SEGMENT_BYTES,
            retry_limit_per_segment=DOWNLOAD_RETRY_LIMIT,
            deadline_seconds=DOWNLOAD_DEADLINE_SECONDS,
            transport=transport,
        )
        if part.exists():
            if part.stat().st_size > release['size_bytes']:
                part.unlink()
            else:
                with part.open('rb') as existing:
                    for chunk in iter(lambda: existing.read(DOWNLOAD_READ_BYTES), b''):
                        remaining_seconds(deadline)
                        digest.update(chunk)
                        downloaded += len(chunk)
        # Unbuffered writes ensure disk errors are observed before advancing Range.
        with part.open('r+b' if part.exists() else 'w+b', buffering=0) as output:
            output.seek(downloaded)
            self._update_job(
                job_id,
                downloaded=downloaded,
                progress=min(99, int(downloaded * 100 / release['size_bytes'])),
            )
            while downloaded < release['size_bytes']:
                remaining_seconds(deadline)
                attempt_start = downloaded
                segment_end = (
                    min(
                        (downloaded // DOWNLOAD_SEGMENT_BYTES + 1) * DOWNLOAD_SEGMENT_BYTES,
                        release['size_bytes'],
                    )
                    - 1
                )
                attempt_headers = dict(headers)
                attempt_headers['Range'] = f'bytes={downloaded}-{segment_end}'
                req = request.Request(str(release['url']), headers=attempt_headers)
                try:
                    with open_download_response(
                        req,
                        timeout=60,
                        deadline=deadline,
                        transport=transport,
                        trusted=lambda url: is_trusted_download_response_url(
                            url, self.cloud.origin, release['id']
                        ),
                    ) as response:
                        remaining_seconds(deadline)
                        final_url = response.geturl()
                        parsed_final_url = urlparse(final_url)
                        if not is_trusted_download_response_url(
                            final_url, self.cloud.origin, release['id']
                        ):
                            raise ValueError('内核下载发生了不受信任的重定向')
                        if downloaded and response.getcode() == 200:
                            self._validate_download_response(response, release, 0)
                            # A legacy server may ignore Range once. Repeated resets
                            # would lose progress forever, so keep a separate task cap.
                            range_restarts += 1
                            if range_restarts > 1:
                                raise ValueError(
                                    '服务器反复忽略断点请求，已停止下载，请稍后手动重试'
                                )
                            try:
                                output.seek(0)
                                output.truncate(0)
                            except OSError as exc:
                                raise KernelStorageError(f'无法重置下载缓存：{exc}') from exc
                            self._log(
                                'kernel_range_restart', job_id=job_id, previous_offset=downloaded
                            )
                            downloaded = 0
                            digest = hashlib.sha256()
                        self._validate_download_response(response, release, downloaded, segment_end)
                        response_end = (
                            segment_end if response.getcode() == 206 else release['size_bytes'] - 1
                        )
                        self._log(
                            'kernel_download_response',
                            job_id=job_id,
                            version=release.get('version') or '',
                            offset=downloaded,
                            segment_end=segment_end,
                            transport=transport,
                            http_status=response.getcode(),
                            response_host=parsed_final_url.hostname or '',
                            response_path=parsed_final_url.path,
                            content_length=response.headers.get('Content-Length') or '',
                            content_range=response.headers.get('Content-Range') or '',
                        )
                        while downloaded <= response_end:
                            remaining_seconds(deadline)
                            wanted = min(DOWNLOAD_READ_BYTES, response_end + 1 - downloaded)
                            chunk = response.read(wanted)
                            remaining_seconds(deadline)
                            if not chunk:
                                raise OSError('内核下载分段连接提前结束')
                            if len(chunk) > wanted:
                                raise ValueError('内核下载分段数据超过请求范围')
                            try:
                                if output.write(chunk) != len(chunk):
                                    raise OSError('磁盘写入长度不足')
                            except OSError as exc:
                                try:
                                    output.truncate(downloaded)
                                except (OSError, AttributeError):
                                    pass
                                raise KernelStorageError(
                                    f'无法写入内核缓存，请检查磁盘空间和权限：{exc}'
                                ) from exc
                            digest.update(chunk)
                            previous_segment = downloaded // DOWNLOAD_SEGMENT_BYTES
                            downloaded += len(chunk)
                            if downloaded // DOWNLOAD_SEGMENT_BYTES > previous_segment:
                                failures = 0
                            progress = min(99, int(downloaded * 100 / release['size_bytes']))
                            self._update_job(
                                job_id,
                                downloaded=downloaded,
                                progress=progress,
                            )
                            progress_bucket = (progress // 10) * 10
                            if progress_bucket >= 10 and progress_bucket > last_logged_progress:
                                last_logged_progress = progress_bucket
                                self._log(
                                    'kernel_download_progress',
                                    job_id=job_id,
                                    version=release.get('version') or '',
                                    downloaded=downloaded,
                                    total=release['size_bytes'],
                                    progress=progress,
                                )
                    self._log(
                        'kernel_download_segment_complete',
                        job_id=job_id,
                        downloaded=downloaded,
                        total=release['size_bytes'],
                        transport=transport,
                    )
                except ValueError as exc:
                    self._log(
                        'kernel_download_validation_failed',
                        level='ERROR',
                        job_id=job_id,
                        version=release.get('version') or '',
                        offset=downloaded,
                        error_type=type(exc).__name__,
                        error=str(exc),
                        traceback=traceback.format_exc(),
                    )
                    if isinstance(exc, ssl.SSLCertVerificationError):
                        raise ValueError(
                            '下载服务器证书校验失败，已停止下载；请检查系统时间、证书及代理设置'
                        ) from exc
                    raise
                except (OSError, HTTPException) as exc:
                    secure_error = tls_error(exc)
                    if isinstance(secure_error, ssl.SSLCertVerificationError) or (
                        secure_error and 'CERTIFICATE_VERIFY_FAILED' in str(secure_error)
                    ):
                        raise ValueError(
                            '下载服务器证书校验失败，已停止下载；请检查系统时间、证书及代理设置'
                        ) from exc
                    if isinstance(exc, urlerror.HTTPError) and exc.code not in (
                        408,
                        429,
                        500,
                        502,
                        503,
                        504,
                    ):
                        raise ValueError(
                            f'内核下载服务返回 HTTP {exc.code}，请稍后手动重试'
                        ) from exc
                    failures += 1
                    total_failures += 1
                    if transport == 'python' and secure_error:
                        tls_failures += 1
                        if tls_failures >= 2 and os.name == 'nt':
                            transport = 'winhttp'
                            self._log(
                                'kernel_download_transport_switch',
                                level='WARNING',
                                job_id=job_id,
                                previous_transport='python',
                                transport=transport,
                                offset=downloaded,
                                tls_failures=tls_failures,
                                reason='repeated_tls_transport_error',
                            )
                    delay = min(2 ** (failures - 1), 8)
                    self._log(
                        'kernel_download_retry',
                        level='WARNING',
                        job_id=job_id,
                        version=release.get('version') or '',
                        attempt=failures,
                        total_failures=total_failures,
                        segment_end=segment_end,
                        transport=transport,
                        retry_limit=DOWNLOAD_RETRY_LIMIT,
                        retry_delay_seconds=delay,
                        attempt_offset=attempt_start,
                        resume_offset=downloaded,
                        error_type=type(exc).__name__,
                        error=str(exc),
                        traceback=traceback.format_exc(),
                    )
                    if failures > DOWNLOAD_RETRY_LIMIT:
                        raise
                    time.sleep(min(delay, remaining_seconds(deadline)))
            remaining_seconds(deadline)
            output.flush()
            os.fsync(output.fileno())
        return downloaded, digest.hexdigest().lower()

    def _download(self, job_id, release):
        try:
            # The install root may be shared by managers using different metadata dirs.
            with ProcessFileLock(
                self.root / '.install-locks' / f'{release["version"]}.lock', timeout=0
            ):
                self._download_locked(job_id, release)
        except Exception as exc:
            self._update_job(
                job_id,
                status='failed',
                stage='install_lock',
                error=str(_redact_log_value(str(exc)))[:1000],
                # Remembered so a later launch can tell an unreachable server
                # from a release that must never be installed.
                transient=is_transient_download_failure(exc),
            )
            self._log(
                'kernel_install_failed',
                level='ERROR',
                job_id=job_id,
                stage='install_lock',
                error=str(exc),
                traceback=traceback.format_exc(),
            )
            report_diagnostic_failure(
                self.cloud,
                self.data_dir,
                self.client_version,
                'KERNEL',
                'install_lock',
                exc,
                kernel_version=release.get('version') or '',
                context={
                    'job_id': job_id,
                    'asset_id': release.get('id') or '',
                    'expected_size': release.get('size_bytes') or 0,
                },
                log_paths=(self.log_path,),
            )
        finally:
            self._notify_job_finished(job_id)

    @staticmethod
    def _sha256_file(path):
        digest = hashlib.sha256()
        with path.open('rb') as source:
            for chunk in iter(lambda: source.read(DOWNLOAD_READ_BYTES), b''):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _check_free_space(path, required):
        free = shutil.disk_usage(path).free
        if free < required + 64 * 1024 * 1024:
            raise KernelStorageError(
                f'磁盘空间不足：{path}，至少需要 {(required + 64 * 1024 * 1024) // (1024 * 1024)} MB 可用空间'
            )
        return free

    def _cleanup_directory(self, path, job_id):
        try:
            if path.exists():
                shutil.rmtree(path)
        except OSError as exc:
            self._log(
                'kernel_cleanup_failed',
                level='WARNING',
                job_id=job_id,
                path=path,
                error=str(exc),
                traceback=traceback.format_exc(),
            )

    @staticmethod
    def _strip_archive_metadata(payload):
        """Drop the AppleDouble sidecar folder that a macOS ZIP carries.

        The folder only holds resource forks for files that are already in the
        archive, so it is not part of the kernel and would otherwise be
        installed next to it.
        """
        if not IS_MACOS:
            return
        junk = Path(payload) / '__MACOSX'
        if junk.is_dir():
            shutil.rmtree(junk, ignore_errors=True)

    def _clear_quarantine(self, path, job_id=''):
        """Remove the macOS quarantine attribute of an extracted kernel.

        The other platforms have no such attribute, so nothing is done there.
        A missing or failing ``xattr`` is reported but does not stop the
        install: the kernel is already verified and the user can still launch
        it after allowing the application.
        """
        if not IS_MACOS:
            return False
        try:
            result = subprocess.run(
                ['xattr', '-cr', str(path)],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            self._log(
                'kernel_quarantine_removal_failed',
                level='WARNING',
                job_id=job_id,
                path=path,
                error_type=type(exc).__name__,
                error=str(exc),
            )
            return False
        if result.returncode != 0:
            self._log(
                'kernel_quarantine_removal_failed',
                level='WARNING',
                job_id=job_id,
                path=path,
                returncode=result.returncode,
                error=(result.stderr or '').strip()[:500],
            )
            return False
        self._log('kernel_quarantine_removed', job_id=job_id, path=path)
        return True

    def _replace_directory(self, source, target, job_id, operation):
        # Windows may briefly lock freshly extracted executables/directories.
        # Retry only access/sharing failures; keep the atomic rename and a hard
        # bound, preserving the verified ZIP instead of starting another download.
        # A second copy can still be in use after a long Windows file scan.
        # Give that verified sibling up to 30 seconds before declaring failure.
        attempts = 32 if IS_WINDOWS and operation == 'publish' and source.suffix == '.ready' else 8
        for attempt in range(attempts):
            try:
                source.replace(target)
                return
            except OSError as exc:
                transient = (
                    isinstance(exc, PermissionError)
                    or getattr(exc, 'winerror', None) in (5, 32, 33)
                    # POSIX reports a non-empty target directory as ENOTEMPTY.
                    or getattr(exc, 'errno', None) in (errno.ENOTEMPTY, errno.EACCES, errno.EBUSY)
                )
                if not transient or attempt + 1 == attempts:
                    raise
                delay = min(0.15 * (2**attempt), 1.0)
                self._log(
                    'kernel_directory_move_retry',
                    level='WARNING',
                    job_id=job_id,
                    operation=operation,
                    source=source,
                    target=target,
                    attempt=attempt + 1,
                    delay_seconds=delay,
                    winerror=getattr(exc, 'winerror', None),
                    error=str(exc),
                )
                time.sleep(delay)

    @staticmethod
    def _copy_windows_staged_payload(payload, ready):
        # CopyFileEx keeps file attributes, security metadata and NTFS streams.
        # The copy uses the same Windows access checks as a normal file copy.
        copy_file = ctypes.WinDLL('kernel32', use_last_error=True).CopyFileExW
        copy_file.argtypes = [
            wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.POINTER(wintypes.BOOL), wintypes.DWORD,
        ]
        copy_file.restype = wintypes.BOOL

        def copy(source, target):
            # COPY_FILE_FAIL_IF_EXISTS
            if not copy_file(source, target, None, None, None, 1):
                raise ctypes.WinError(ctypes.get_last_error())
            return target

        def reject_reparse_points(directory, names):
            for name in names:
                entry = Path(directory) / name
                if entry.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise ValueError('内核暂存目录中存在重解析点，无法安全重试安装')
            return ()

        shutil.copytree(payload, ready, copy_function=copy, ignore=reject_reparse_points)

    def _publish_payload(self, payload, final, backup, job_id, release, *, allow_copy=False):
        with self.lock:
            data = self._load()
            if backup.exists():
                raise ValueError('上次安装的备份仍被占用，请关闭使用该内核的浏览器后重试')
            published = False
            try:
                if final.exists():
                    self._replace_directory(final, backup, job_id, 'backup')
                try:
                    self._replace_directory(payload, final, job_id, 'publish')
                except PermissionError as exc:
                    if allow_copy and getattr(exc, 'winerror', None) == 5:
                        raise _KernelPublishAccessDenied(str(exc)) from exc
                    raise
                published = True
                self._validate_payload(final, release['version'])
                data.setdefault('installed', {})[release['version']] = {
                    'version': release['version'],
                    'platform': KERNEL_PLATFORM_ID,
                    'channel': release.get('channel') or 'stable',
                    'path': str(self._canonical_relative_path(release['version'])),
                    'external': False,
                    'sha256': release['sha256'],
                    'asset_id': release['id'],
                    'installed_at': int(time.time()),
                    'filename': release['filename'],
                }
                if not data.get('current_version'):
                    data['current_version'] = release['version']
                self._save(data)
            except Exception:
                if published and final.exists():
                    shutil.rmtree(final)
                if backup.exists() and not final.exists():
                    self._replace_directory(backup, final, job_id, 'rollback')
                raise
            self._cleanup_directory(backup, job_id)

    def _recover_install(self, final, backup, version, job_id):
        if not backup.exists():
            return
        if final.exists():
            try:
                self._validate_payload(final, version)
            except (OSError, ValueError):
                shutil.rmtree(final)
            else:
                self._cleanup_directory(backup, job_id)
                return
        self._replace_directory(backup, final, job_id, 'recover')
        self._log('kernel_install_recovered', job_id=job_id, version=version, directory=final)

    def _download_locked(self, job_id, release):
        identity = f'{release["version"]}-{release["id"]}-{release["sha256"]}'
        kind = release.get('archive_kind') or archive_kind(release.get('filename'))
        suffix = archive_suffix(kind)
        part = self.downloads / f'{identity}{suffix}.part'
        cache = self.downloads / f'{identity}{suffix}'
        final = self._version_directory(release['version'])
        # Staging and backup are on the final volume: no copy into a live directory.
        staging_dir = final.parent / f'.{release["version"]}.{job_id}.staging'
        ready_dir = final.parent / f'.{release["version"]}.{job_id}.ready'
        backup = final.parent / f'.{release["version"]}.previous'
        stage_name = 'initializing'
        started_at = time.monotonic()
        downloaded = 0

        def advance(name, status=None, **fields):
            nonlocal stage_name
            stage_name = name
            values = {'stage': name}
            if status:
                values['status'] = status
            self._update_job(job_id, **values)
            self._log(
                'kernel_install_stage',
                job_id=job_id,
                asset_id=release['id'],
                version=release['version'],
                stage=name,
                **fields,
            )

        try:
            # The release record is authenticated before a cached package is
            # reused, before a byte is downloaded and long before anything is
            # extracted. A rejected signature aborts the install.
            self._verify_release_signature(release, job_id=job_id)
            final.parent.mkdir(parents=True, exist_ok=True)
            with self.lock:
                self._recover_install(final, backup, release['version'], job_id)
            if cache.is_file():
                advance('cache_verification', status='verifying', cache_path=cache)
                if (
                    cache.stat().st_size != release['size_bytes']
                    or self._sha256_file(cache) != release['sha256']
                ):
                    cache.unlink()
                    self._log('kernel_invalid_cache_removed', job_id=job_id)
            if not cache.is_file():
                partial_size = part.stat().st_size if part.is_file() else 0
                free = self._check_free_space(
                    self.downloads, max(0, release['size_bytes'] - partial_size)
                )
                advance(
                    'downloading',
                    status='downloading',
                    part_path=part,
                    expected_size=release['size_bytes'],
                    free_bytes=free,
                )
                downloaded, actual_sha256 = self._download_to_part(job_id, release, part)
                advance(
                    'size_verification',
                    status='verifying',
                    downloaded=downloaded,
                    actual_file_size=part.stat().st_size,
                )
                if (
                    downloaded != release['size_bytes']
                    or part.stat().st_size != release['size_bytes']
                ):
                    raise ValueError('内核安装包大小与发布记录不一致')
                advance(
                    'sha256_verification',
                    actual_sha256=actual_sha256,
                    expected_sha256=release['sha256'],
                )
                if actual_sha256 != str(release['sha256']).lower():
                    part.unlink(missing_ok=True)
                    raise ValueError('内核安装包 SHA-256 校验失败，请手动重试')
                part.replace(cache)
            else:
                self._log('kernel_verified_cache_reused', job_id=job_id, cache_path=cache)
            downloaded = release['size_bytes']
            self._update_job(job_id, progress=99, downloaded=downloaded)
            advance('archive_verification', archive_kind=kind)
            unpacked_size = self._inspect_archive(cache, kind)
            self._check_free_space(final.parent, unpacked_size)
            advance('extracting', status='extracting', staging_dir=staging_dir)
            staging_dir.mkdir(parents=True)
            extracted_files, extracted_bytes = self._safe_extract(cache, staging_dir, kind)
            # The AppleDouble sidecar folder is not part of the kernel and
            # holds a second copy of the bundle, so it goes before the browser
            # is looked up in the extracted tree.
            self._strip_archive_metadata(staging_dir)
            # A package that travelled through a browser or a download manager
            # carries the quarantine flag, and Gatekeeper refuses to start the
            # browser from it. It is cleared before the kernel is published.
            self._clear_quarantine(staging_dir, job_id)
            advance(
                'locating_executable',
                extracted_files=extracted_files,
                extracted_bytes=extracted_bytes,
            )
            executable = self._find_executable(staging_dir)
            advance(
                'version_verification',
                executable=executable,
                executable_size=executable.stat().st_size,
            )
            # The payload is the whole kernel folder, not just the folder that
            # holds the executable: a macOS kernel lives inside an application
            # bundle and loses its framework when only that folder is kept.
            payload = kernel_payload_root(executable)
            actual_version = self._validate_payload(payload, release['version'])
            self._log(
                'kernel_version_read',
                job_id=job_id,
                version=release['version'],
                executable=executable,
                actual_version=actual_version,
            )
            manifest = {
                'version': release['version'],
                'sha256': release['sha256'],
                'files': {
                    path.relative_to(payload).as_posix(): path.stat().st_size
                    for path in payload.rglob('*')
                    if path.is_file()
                    and path.name != INSTALL_MANIFEST
                    and not RUNTIME_LOG_RE.fullmatch(path.name)
                },
            }
            (payload / INSTALL_MANIFEST).write_text(json.dumps(manifest), encoding='utf-8')
            advance(
                'installing',
                status='installing',
                final_directory=final,
                payload_directory=payload,
                final_exists=final.exists(),
            )
            if self._kernel_in_use(release['version']):
                # A browser that still runs from this kernel would lose its
                # files underneath, because macOS lets the directory be
                # replaced while it is open. The kernel stays as it is and
                # the repair happens the next time nothing runs from it.
                raise ValueError(
                    '内核正在被浏览器使用，无法安全替换，请关闭使用该内核的浏览器后重试'
                )
            try:
                self._publish_payload(payload, final, backup, job_id, release, allow_copy=IS_WINDOWS)
            except _KernelPublishAccessDenied as exc:
                # Any existing install is back in place before the slow copy.
                # The ready directory is published by the same atomic move.
                self._log(
                    'kernel_publish_retry_copy',
                    level='WARNING',
                    job_id=job_id,
                    version=release['version'],
                    source=payload,
                    target=ready_dir,
                    error=str(exc),
                )
                manifest_size = (payload / INSTALL_MANIFEST).stat().st_size
                self._check_free_space(final.parent, extracted_bytes + manifest_size)
                self._copy_windows_staged_payload(payload, ready_dir)
                self._validate_payload(ready_dir, release['version'])
                self._publish_payload(ready_dir, final, backup, job_id, release)
            stage_name = 'completed'
            elapsed = round(time.monotonic() - started_at, 3)
            self._update_job(
                job_id,
                status='completed',
                stage=stage_name,
                progress=100,
                downloaded=downloaded,
                installed=True,
            )
            self._log(
                'kernel_install_completed',
                job_id=job_id,
                asset_id=release['id'],
                version=release['version'],
                downloaded=downloaded,
                elapsed_seconds=elapsed,
                executable=self._canonical_executable(release['version']),
            )
        except Exception as exc:
            elapsed = round(time.monotonic() - started_at, 3)
            downloaded = self.jobs[job_id].get('downloaded', downloaded)
            self._update_job(
                job_id,
                status='failed',
                stage=stage_name,
                error=str(_redact_log_value(str(exc)))[:1000],
                diagnostic_log=str(self.log_path),
                # Remembered so a later launch can tell an unreachable server
                # from a release that must never be installed.
                transient=is_transient_download_failure(exc),
            )
            self._log(
                'kernel_install_failed',
                level='ERROR',
                job_id=job_id,
                asset_id=release.get('id') or '',
                version=release.get('version') or '',
                stage=stage_name,
                downloaded=downloaded,
                expected_size=release.get('size_bytes') or 0,
                elapsed_seconds=elapsed,
                cache_path=cache,
                partial_path=part,
                error_type=type(exc).__name__,
                error=str(exc),
                traceback=traceback.format_exc(),
            )
            report_diagnostic_failure(
                self.cloud,
                self.data_dir,
                self.client_version,
                'KERNEL',
                stage_name,
                exc,
                kernel_version=release.get('version') or '',
                context={
                    'job_id': job_id,
                    'asset_id': release.get('id') or '',
                    'downloaded': downloaded,
                    'expected_size': release.get('size_bytes') or 0,
                    'elapsed_seconds': elapsed,
                },
                log_paths=(self.log_path,),
            )
        finally:
            # Keep verified archives / partial downloads on failure for explicit retry.
            if stage_name == 'completed':
                for path in (part, cache):
                    try:
                        path.unlink(missing_ok=True)
                    except OSError as exc:
                        self._log(
                            'kernel_cleanup_failed',
                            level='WARNING',
                            job_id=job_id,
                            path=path,
                            error=str(exc),
                        )
            self._cleanup_directory(staging_dir, job_id)
            self._cleanup_directory(ready_dir, job_id)

    @staticmethod
    def _inspect_archive(archive: Path, kind: str):
        """Return the unpacked size of a kernel package.

        The archive is read once without extracting it, so a package that
        would exceed the safety limits is rejected before anything is written
        to disk.
        """
        if kind == 'tar':
            total = 0
            count = 0
            with tarfile.open(archive, 'r:*') as tar:
                for member in tar:
                    if not member.isreg():
                        continue
                    count += 1
                    total += member.size
                    if count > MAX_ARCHIVE_FILES or total > MAX_EXTRACTED_BYTES:
                        raise ValueError('内核安装包解压内容超过安全限制')
            return total
        if kind == '7z':
            with KernelManager._open_7z(archive) as packed:
                _, total = KernelManager._inspect_7z_files(packed)
                return total
        if kind == 'deb':
            return KernelManager._inspect_deb(archive)
        if not zipfile.is_zipfile(archive):
            raise ValueError('内核安装包不是有效的 ZIP 文件')
        with zipfile.ZipFile(archive) as zipped:
            infos = zipped.infolist()
            total = sum(info.file_size for info in infos)
            if len(infos) > MAX_ARCHIVE_FILES or total > MAX_EXTRACTED_BYTES:
                raise ValueError('内核安装包解压内容超过安全限制')
        return total

    @staticmethod
    def _inspect_deb(archive: Path):
        """Return the unpacked size of a Debian kernel package.

        The package holds its payload in a tar member, so the archive is read
        as far as the payload without writing anything to disk.
        """
        total = 0
        count = 0
        with open(archive, 'rb') as stream:
            offset, size = _deb_data_member(stream)
            member = _ArchiveMember(stream, offset, size)
            with tarfile.open(fileobj=member, mode='r|*') as tar:
                for entry in tar:
                    if not entry.isreg():
                        continue
                    count += 1
                    total += entry.size
                    if count > MAX_ARCHIVE_FILES or total > MAX_EXTRACTED_BYTES:
                        raise ValueError('内核安装包解压内容超过安全限制')
        return total

    @staticmethod
    def _safe_extract(archive: Path, destination: Path, kind: str = 'zip'):
        """Extract a kernel package without letting it escape the target."""
        if kind == 'tar':
            return KernelManager._safe_extract_tar(archive, destination)
        if kind == '7z':
            return KernelManager._safe_extract_7z(archive, destination)
        if kind == 'deb':
            return KernelManager._safe_extract_deb(archive, destination)
        return KernelManager._safe_extract_zip(archive, destination)

    @staticmethod
    @contextmanager
    def _open_7z(package: Path):
        try:
            import py7zr
            from py7zr.exceptions import PasswordRequired
        except ImportError as exc:
            raise ValueError('缺少 7z 解包组件，请更新或重新安装管理器') from exc
        if not py7zr.is_7zfile(package):
            raise ValueError('内核安装包不是有效的 7z 文件')
        try:
            with py7zr.SevenZipFile(
                package, mode='r', max_extract_size=MAX_EXTRACTED_BYTES
            ) as packed:
                if packed.needs_password():
                    raise ValueError('不支持加密的 7z 内核安装包')
                yield packed
        except PasswordRequired as exc:
            raise ValueError('不支持加密的 7z 内核安装包') from exc

    @staticmethod
    def _inspect_7z_files(packed):
        total = 0
        names = set()
        files = {}
        for member in packed.files:
            if (
                member.is_symlink
                or member.is_junction
                or not (member.is_directory or member.is_file)
            ):
                raise ValueError('7z 内核安装包只能包含普通文件和目录')
            name = member.filename.rstrip('/') if member.is_directory else member.filename
            parts = tuple(name.split('/'))
            if re.search(r'[<>:"\\|?*\x00-\x1f]', name) or any(
                not part or part.endswith(('.', ' ')) or PureWindowsPath(part).is_reserved()
                for part in parts
            ):
                raise ValueError('内核安装包包含不安全路径')
            normalized = name.casefold()
            if normalized in names:
                raise ValueError('内核安装包包含重复路径')
            names.add(normalized)
            if not member.is_directory:
                size = member.uncompressed
                if not isinstance(size, int) or size < 0:
                    raise ValueError('7z 内核安装包包含无效文件大小')
                total += size
                files[parts] = size
            if len(names) > MAX_ARCHIVE_FILES or total > MAX_EXTRACTED_BYTES:
                raise ValueError('内核安装包解压内容超过安全限制')
        return files, total

    @staticmethod
    def _safe_extract_7z(package: Path, destination: Path):
        with KernelManager._open_7z(package) as packed:
            files, total = KernelManager._inspect_7z_files(packed)
            packed.extractall(path=destination)
        for parts, size in files.items():
            path = destination.joinpath(*parts)
            if not path.is_file() or path.stat().st_size != size:
                raise ValueError('7z 内核安装包的解包文件大小不一致')
        return len(files), total

    @staticmethod
    def _safe_extract_zip(archive: Path, destination: Path):
        total = 0
        count = 0
        with zipfile.ZipFile(archive) as zipped:
            for info in zipped.infolist():
                name = info.filename.replace('\\', '/')
                relative = PurePosixPath(name)
                if (
                    relative.is_absolute()
                    or '..' in relative.parts
                    or any(':' in part for part in relative.parts)
                ):
                    raise ValueError('内核安装包包含不安全路径')
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    # macOS application bundles contain symlinks, so they are
                    # restored as links. The target must stay inside the
                    # extraction root, otherwise the archive could write
                    # outside the kernel directory.
                    if IS_WINDOWS:
                        raise ValueError('内核安装包不能包含符号链接')
                    link_target = zipped.read(info).decode('utf-8', 'replace')
                    target = destination.joinpath(*relative.parts)
                    resolved = (target.parent / link_target).resolve()
                    try:
                        resolved.relative_to(destination.resolve())
                    except ValueError:
                        raise ValueError('内核安装包包含越界的符号链接') from None
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.is_symlink() or target.exists():
                        target.unlink()
                    os.symlink(link_target, target)
                    continue
                if info.is_dir():
                    continue
                count += 1
                total += info.file_size
                if count > MAX_ARCHIVE_FILES or total > MAX_EXTRACTED_BYTES:
                    raise ValueError('内核安装包解压内容超过安全限制')
                target = destination.joinpath(*relative.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with zipped.open(info) as source, target.open('xb') as output:
                    shutil.copyfileobj(source, output, 1024 * 1024)
                # The archive keeps the file mode, and a macOS browser binary
                # without the executable bit cannot start. Windows has no such
                # bit, so its extraction is left untouched.
                mode = (info.external_attr >> 16) & 0o777
                if mode and not IS_WINDOWS:
                    os.chmod(target, mode)
        return count, total

    @staticmethod
    def _safe_extract_tar(archive: Path, destination: Path):
        """Extract a tar kernel package.

        The Linux kernel ships as a tar archive, so the same path, link and
        size limits as the ZIP path are enforced here.
        """
        with tarfile.open(archive, 'r:*') as tar:
            return KernelManager._extract_tar_members(tar, destination)

    @staticmethod
    def _safe_extract_deb(archive: Path, destination: Path):
        """Extract a Debian kernel package.

        A Debian package is an ar archive whose payload member holds a tar
        archive, so both containers are read. The payload of the Linux kernel
        keeps the layout of an ordinary Chromium folder, but the package also
        carries entry points that point at the absolute system paths of a
        machine the package was installed on. Those links are of no use inside
        a kernel folder, so they are left out instead of pointing outside.
        """
        with open(archive, 'rb') as stream:
            offset, size = _deb_data_member(stream)
            member = _ArchiveMember(stream, offset, size)
            with tarfile.open(fileobj=member, mode='r|*') as tar:
                return KernelManager._extract_tar_members(
                    tar, destination, drop_absolute_links=True
                )

    @staticmethod
    def _extract_tar_members(tar, destination: Path, drop_absolute_links=False):
        """Write the members of a tar archive into the destination.

        The path, link and size limits are the same for every tar based
        package, so the members of a tar archive and of the tar archive inside
        a Debian package are written by this one function.
        """
        total = 0
        count = 0
        root = destination.resolve()
        for member in tar:
            name = member.name.replace('\\', '/')
            relative = PurePosixPath(name)
            parts = [part for part in relative.parts if part not in ('.', '')]
            if not parts or name in ('pax_global_header',):
                continue
            if (
                relative.is_absolute()
                or '..' in parts
                or any(':' in part for part in parts)
            ):
                raise ValueError('内核安装包包含不安全路径')
            target = destination.joinpath(*parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if member.issym() or member.islnk():
                link_target = member.linkname
                if member.issym() and os.path.isabs(link_target):
                    # A link of a Debian package names a path of the system it
                    # was installed on, which does not exist inside the kernel
                    # folder. It is left out instead of pointing outside.
                    if drop_absolute_links:
                        continue
                    raise ValueError('内核安装包包含越界的符号链接')
                if IS_WINDOWS:
                    raise ValueError('内核安装包不能包含符号链接')
                base = target.parent if member.issym() else destination
                resolved = (base / link_target).resolve()
                try:
                    resolved.relative_to(root)
                except ValueError:
                    raise ValueError('内核安装包包含越界的符号链接') from None
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.is_symlink() or target.exists():
                    target.unlink()
                os.symlink(link_target, target)
                continue
            if not member.isreg():
                raise ValueError('内核安装包包含不支持的文件类型')
            count += 1
            total += member.size
            if count > MAX_ARCHIVE_FILES or total > MAX_EXTRACTED_BYTES:
                raise ValueError('内核安装包解压内容超过安全限制')
            target.parent.mkdir(parents=True, exist_ok=True)
            source = tar.extractfile(member)
            if source is None:
                raise ValueError('内核安装包包含无法读取的文件')
            with source, target.open('xb') as output:
                shutil.copyfileobj(source, output, 1024 * 1024)
            # The browser binary is only usable when the archive keeps its
            # executable bit, so the stored mode is restored.
            mode = member.mode & 0o777
            if mode:
                os.chmod(target, mode)
        return count, total

    @staticmethod
    def _find_executable(root: Path):
        if IS_WINDOWS:
            candidates = [
                path
                for path in root.rglob('*')
                if path.is_file() and path.name.lower() == 'chrome.exe'
            ]
            if not candidates:
                raise ValueError('内核安装包中没有找到 chrome.exe')
            preferred = [path for path in candidates if path.parent.name.lower() == 'chrome-bin']
            return (preferred or candidates)[0]
        if IS_LINUX:
            # A Linux kernel keeps the browser in a chrome-linux folder. A
            # Debian package puts the same files into a folder of its own, so
            # that one is named as well.
            candidates = [
                path
                for path in root.rglob('chrome')
                if path.is_file() and not path.is_symlink()
            ]
            if not candidates:
                raise ValueError('内核安装包中没有找到 chrome 可执行文件')
            preferred = [
                path
                for path in candidates
                if path.parent.name.lower()
                in ('chrome-linux', 'chrome-bin', 'chromium-unstable')
            ]
            return (preferred or candidates)[0]
        # macOS kernels ship an application bundle; the binary lives inside it.
        bundles = sorted(
            path
            for path in root.rglob('*.app')
            if path.is_dir() and '__MACOSX' not in path.parts
        )
        for bundle in bundles:
            binaries = sorted(path for path in (bundle / 'Contents' / 'MacOS').glob('*'))
            if binaries:
                return binaries[0]
        raise ValueError('内核安装包中没有找到浏览器可执行文件')

    def activate(self, version):
        version = str(version or '').strip()
        kernel = self.resolve(version)
        with self.lock:
            data = self._load()
            data['current_version'] = version
            self._save(data)
        return kernel

    def delete(self, version, pinned_versions=()):
        version = str(version or '').strip()
        with self.lock:
            data = self._load()
            if version == data.get('current_version'):
                raise ValueError('不能删除当前默认内核')
            if version in set(pinned_versions):
                raise ValueError('该内核仍被浏览器环境使用')
            entry = data.get('installed', {}).get(version)
            if not entry:
                raise ValueError('内核版本不存在')
            if entry.get('external'):
                raise ValueError('不能从管理器删除外部内核')
            version_dir = self._version_directory(version)
            target = self._entry_path(entry, version)
            if not target.is_relative_to(version_dir.resolve()):
                raise ValueError('内核目录校验失败')
            if version_dir.exists():
                shutil.rmtree(version_dir)
            data['installed'].pop(version, None)
            self._save(data)
        return {'ok': True}
