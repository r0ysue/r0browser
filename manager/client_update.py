"""Opt-in desktop updates from the authoritative software release API."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
from types import SimpleNamespace
import uuid
from platform_compat import (
    IS_LINUX,
    IS_MACOS,
    IS_WINDOWS,
    KERNEL_PLATFORM_ID,
    file_version,
    windows_file_version,
)

if __package__:
    from .diagnostics import report_failure as report_diagnostic_failure
else:
    from diagnostics import report_failure as report_diagnostic_failure

if IS_WINDOWS:
    CLIENT_PACKAGE_SUFFIX = '.exe'
    CLIENT_PACKAGE_ERROR = '客户端内置更新仅支持官方 EXE 安装包'
elif IS_MACOS:
    CLIENT_PACKAGE_SUFFIX = '.dmg'
    CLIENT_PACKAGE_ERROR = '客户端内置更新仅支持官方 DMG 安装包'
else:
    CLIENT_PACKAGE_SUFFIX = '.appimage'
    CLIENT_PACKAGE_ERROR = '客户端内置更新仅支持官方 AppImage 安装包'

if __package__:
    from .kernel_manager import (
        KernelManager,
        _redact_log_value,
        is_trusted_api_download_url,
        windows_file_version,
    )
else:
    from kernel_manager import (
        KernelManager,
        _redact_log_value,
        is_trusted_api_download_url,
        windows_file_version,
    )


ACTIVE = ('queued', 'downloading', 'verifying', 'installing')


def version_key(value):
    if not isinstance(value, str) or not re.fullmatch(
        r'(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2,3}', value
    ):
        raise ValueError('客户端版本号必须为三段或四段数字，例如 0.1.4 或 0.1.4.1')
    parts = tuple(map(int, value.split('.')))
    if max(parts) > 65535:
        raise ValueError('客户端版本号超出范围')
    return parts + (0,) if len(parts) == 3 else parts


def select_release(rows, current_version, origin):
    """Recommendations are the rollout gate; ignore beta, kernels and legacy URLs."""
    current = version_key(current_version)
    if not isinstance(rows, list):
        raise ValueError('客户端发布列表格式无效')
    candidates = []
    for row in rows:
        if not isinstance(row, dict) or not (
            row.get('kind') == 'client'
            and row.get('platform') == KERNEL_PLATFORM_ID
            and row.get('channel') == 'stable'
            and row.get('source') == 'software'
            and row.get('published') is True
            and row.get('recommended') is True
        ):
            continue
        if version_key(row.get('version')) <= current:
            continue
        asset_id = str(row.get('id', ''))
        if not re.fullmatch(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', asset_id):
            raise ValueError('客户端安装包标识无效')
        name = str(row.get('filename', ''))
        if (
            not name.lower().endswith(CLIENT_PACKAGE_SUFFIX)
            or len(name) > 255
            or any(c in name for c in '/\\:')
            or any(ord(c) < 32 for c in name)
        ):
            raise ValueError(CLIENT_PACKAGE_ERROR)
        size = row.get('size_bytes')
        sha = str(row.get('sha256', '')).lower()
        if (
            type(size) is not int
            or not 0 < size <= 2 * 1024**3
            or not re.fullmatch(r'[a-f0-9]{64}', sha)
        ):
            raise ValueError('客户端安装包缺少有效大小或 SHA-256')
        if not origin.startswith('https://') or not is_trusted_api_download_url(
            row.get('url'), origin, asset_id
        ):
            raise ValueError('客户端更新必须通过官方 HTTPS 下载接口')
        candidates.append({**row, 'id': asset_id, 'sha256': sha})
    return max(candidates, key=lambda row: version_key(row['version']), default=None)


class _DownloadAdapter:
    """Reuse the tested Range/retry/WinHTTP transport without kernel installation."""

    _validate_download_response = staticmethod(KernelManager._validate_download_response)

    def __init__(self, owner, origin):
        self.cloud = SimpleNamespace(
            origin=origin
        )  # A mode switch cannot change an active transfer.
        self._log = owner._log
        self._update_job = owner._update_job

    def download(self, job_id, release, part):
        return KernelManager._download_to_part(self, job_id, release, part)


class ClientUpdater:
    _rotate_log = KernelManager._rotate_log
    _log = KernelManager._log

    def __init__(
        self,
        data,
        cloud,
        version,
        executable,
        helper,
        *,
        packaged=False,
        version_reader=file_version,
    ):
        self.root = Path(data) / 'client-updates'
        self.data_dir = Path(data)
        self.cloud = cloud
        self.version = version
        self.executable = Path(executable).resolve()
        self.helper = Path(helper)
        self.packaged = packaged
        self.version_reader = version_reader
        self.lock = threading.RLock()
        self.check_lock = threading.Lock()
        self.log_lock = threading.RLock()
        self.log_path = Path(data) / 'logs' / 'client-update.log'
        self.checked = False
        self.release = None
        self.error = ''
        self.current_job = None
        self.thread = None
        self.stopping = False

    def install_note(self):
        """Why the install button is not available, in the words of the user.

        The reason differs: a source checkout has no installer to run, and
        only the Windows client knows how to replace itself in place.
        """
        if not self.packaged:
            return '源码运行模式不支持覆盖安装，请使用已安装的桌面客户端'
        if IS_LINUX:
            return 'Linux 客户端不支持覆盖安装，请下载新的 AppImage 后手动替换'
        if os.name != 'nt':
            return '当前系统不支持覆盖安装，请下载安装包后手动替换客户端'
        return ''

    def state(self):
        with self.lock:
            return dict(
                current_version=self.version,
                checked=self.checked,
                release=dict(self.release) if self.release else None,
                error=self.error,
                job=dict(self.current_job) if self.current_job else None,
                can_install=self.packaged and os.name == 'nt',
                install_note=self.install_note(),
                diagnostic_log=str(self.log_path),
            )

    def check(self):
        # Match Handler's cloud -> updater lock ordering to avoid check/install deadlocks.
        with self.cloud.lock, self.check_lock:
            try:
                # Capture releases and their origin under the account's own mode lock.
                with self.cloud.lock:
                    origin = self.cloud.origin
                    release = select_release(self.cloud.releases(), self.version, origin)
                with self.lock:
                    self.release = release
                    self.checked = True
                    self.error = ''
            except Exception as exc:
                with self.lock:
                    self.release = None
                    self.error = str(_redact_log_value(str(exc)))[:1000]
                self._log('client_update_check_failed', error=str(exc))
            return self.state()

    def busy(self):
        with self.lock:
            return bool(
                (self.thread and self.thread.is_alive())
                or (self.current_job and self.current_job['status'] in ACTIVE)
            )

    def prepare_shutdown(self):
        with self.lock:
            if self.busy():
                raise ValueError('客户端更新仍在下载或校验，请等待完成后再退出')
            self.stopping = True

    def start_download(self, asset_id):
        with self.lock:
            if self.stopping:
                raise ValueError('管理器正在退出，不能开始更新')
            if self.busy():
                if self.current_job['asset_id'] == asset_id:
                    return self.state()
                raise ValueError('已有客户端更新任务，请等待完成')
        # Never trust a release URL, hash or version supplied by the renderer.
        self.check()
        with self.lock:
            if self.stopping or self.busy():
                raise ValueError('已有客户端更新任务或管理器正在退出，请稍后重试')
            release = self.release
            if not release or release['id'] != asset_id:
                raise ValueError(self.error or '此更新已下架或不再推荐，请重新检查更新')
            self.root.mkdir(parents=True, exist_ok=True)
            job_id = uuid.uuid4().hex
            self.current_job = dict(
                id=job_id,
                asset_id=asset_id,
                version=release['version'],
                status='queued',
                progress=0,
                downloaded=0,
                total=release['size_bytes'],
                error='',
            )
            # A content-addressed filename avoids using a remote filename as a local path.
            target = self.root / (release['sha256'] + CLIENT_PACKAGE_SUFFIX)
            self.thread = threading.Thread(
                target=self._download, args=(job_id, dict(release), target), daemon=True
            )
            self.thread.start()
            return self.state()

    def _update_job(self, job_id, **values):
        with self.lock:
            if self.current_job and self.current_job['id'] == job_id:
                self.current_job.update(values)

    def _verify(self, target, release):
        if not target.is_file() or target.stat().st_size != release['size_bytes']:
            raise ValueError('客户端安装包大小校验失败，请重新下载')
        if KernelManager._sha256_file(target) != release['sha256']:
            raise ValueError('客户端安装包 SHA-256 校验失败，请重新下载')
        if self.version_reader(target) != '.'.join(map(str, version_key(release['version']))):
            raise ValueError('客户端安装包文件版本与发布版本不一致')

    def _download(self, job_id, release, target):
        part = target.with_suffix('.part')
        try:
            if target.exists():
                try:
                    self._verify(target, release)
                except ValueError:
                    target.unlink()
            if not target.exists():
                KernelManager._check_free_space(self.root, release['size_bytes'])
                self._update_job(job_id, status='downloading')
                origin = release['url'].split('/api/v1/', 1)[0]
                size, digest = _DownloadAdapter(self, origin).download(job_id, release, part)
                self._update_job(job_id, status='verifying')
                if size != release['size_bytes'] or digest != release['sha256']:
                    part.unlink(missing_ok=True)
                    raise ValueError('客户端安装包 SHA-256 或大小校验失败，请重新下载')
                try:
                    self._verify(part, release)
                except ValueError:
                    part.unlink(missing_ok=True)
                    raise
                part.replace(target)
            with self.lock:
                self.downloaded_release = dict(release)
                self.downloaded_path = target
            self._update_job(job_id, status='ready', progress=100, downloaded=release['size_bytes'])
            self._log('client_update_ready', version=release['version'], sha256=release['sha256'])
        except Exception as exc:
            self._update_job(
                job_id,
                status='failed',
                error=str(_redact_log_value(str(exc))).replace('内核', '客户端安装包')[:1000],
            )
            self._log('client_update_failed', error=str(exc))
            report_diagnostic_failure(
                self.cloud,
                self.data_dir,
                self.version,
                'CLIENT_UPDATE',
                'download',
                exc,
                context={
                    'job_id': job_id,
                    'asset_id': release.get('id') or '',
                    'target_version': release.get('version') or '',
                },
                log_paths=(self.log_path,),
            )

    def launch_install(self, job_id, port):
        """Caller holds the lifecycle lock and has verified profiles/kernels are idle."""
        if not self.packaged or os.name != 'nt':
            raise ValueError('源码运行模式不支持覆盖安装，请使用已安装的桌面客户端')
        self.check()
        with self.lock:
            if (
                not self.current_job
                or self.current_job['id'] != job_id
                or self.current_job['status'] != 'ready'
                or (self.thread and self.thread.is_alive())
            ):
                raise ValueError('请等待客户端下载并校验完成')
            release = self.downloaded_release
            # Re-check publication immediately before execution (withdrawn releases are blocked).
            if not self.release or any(
                self.release.get(k) != release.get(k)
                for k in ('id', 'sha256', 'version', 'size_bytes')
            ):
                raise ValueError(self.error or '此更新已下架或已被替换，请重新检查更新')
            self._verify(self.downloaded_path, release)
            run_dir = self.root / uuid.uuid4().hex
            run_dir.mkdir()
            script = run_dir / 'apply-update.ps1'
            shutil.copyfile(self.helper, script)
            config = dict(
                parent_pid=os.getpid(),
                installer=str(self.downloaded_path.resolve()),
                sha256=release['sha256'],
                size=release['size_bytes'],
                version=release['version'],
                executable=str(self.executable),
                port=port,
            )
            (run_dir / 'request.json').write_text(json.dumps(config), encoding='utf-8')
            shell = (
                Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
            )
            process = subprocess.Popen(
                [
                    str(shell),
                    '-NoProfile',
                    '-NonInteractive',
                    '-ExecutionPolicy',
                    'Bypass',
                    '-File',
                    str(script),
                ],
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            deadline = time.monotonic() + 15
            while not (run_dir / 'ready').exists():
                if process.poll() is not None or time.monotonic() >= deadline:
                    (run_dir / 'cancel').touch()
                    detail = ''
                    try:
                        outcome = json.loads(
                            (run_dir / 'result.json').read_text(encoding='utf-8-sig')
                        )
                        detail = str(_redact_log_value(str(outcome.get('message', ''))))[:500]
                    except (OSError, ValueError):
                        pass
                    self._log(
                        'client_update_handoff_failed', error=detail, helper_directory=str(run_dir)
                    )
                    raise ValueError(
                        '无法启动更新助手；管理器未退出，不会请求管理员权限。'
                        + (detail or '请检查更新日志')
                    )
                time.sleep(0.05)
            self.current_job['status'] = 'installing'
            self.stopping = True
            self._log(
                'client_update_install_requested',
                version=release['version'],
                helper_directory=str(run_dir),
            )
            return self.state()
