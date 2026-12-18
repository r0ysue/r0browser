"""Side-effect-free checks shared by the packaged launcher and regression tests."""

import hashlib
import json
from pathlib import Path
import re
from platform_compat import IS_WINDOWS


UPGRADE_STATE_FILE = '.r0-upgrade-state.json'
MANAGED_PROGRAM_FILES = (
    ('R0Browser.exe', 'r0-maintenance.ps1')
    if IS_WINDOWS
    else ('R0Browser.app', 'r0-maintenance.sh')
)
CLIENT_EXECUTABLE_NAME = 'R0Browser.exe' if IS_WINDOWS else 'R0Browser.app'


class ManagerVersionMismatch(ValueError):
    def __init__(self, peer):
        self.peer = peer
        super().__init__('仍有其他版本的管理器后台运行，请先退出旧管理器再启动新版。')


def validate_peer(payload, data, version, executable):
    if (
        not isinstance(payload, dict)
        or payload.get('api_key_auto_on_open') is not True
        or not payload.get('data_dir')
        or Path(payload['data_dir']).resolve() != data.resolve()
    ):
        raise ValueError('管理器端口已被其他程序或其他数据目录占用，请先退出旧后台。')
    if payload.get('manager_version') != version:
        raise ManagerVersionMismatch(payload)
    if (
        not payload.get('manager_executable')
        or Path(payload['manager_executable']).resolve() != executable.resolve()
    ):
        raise ValueError('仍有其他安装目录的管理器后台运行，请先退出旧后台。')


def verify_release_manifest(root, version):
    """Check the installed program against the release manifest of this build."""
    manifest = json.loads((root / 'install-manifest.json').read_text(encoding='utf-8-sig'))
    if (
        not isinstance(manifest, dict)
        or manifest.get('version') != version
        or manifest.get('app') != 'R0Browser'
        or not isinstance(manifest.get('files'), list)
        or len(manifest['files']) < 3
    ):
        raise ValueError('Invalid release manifest.')
    for entry in manifest['files']:
        relative = str(entry.get('path') or '')
        if relative not in MANAGED_PROGRAM_FILES and not relative.startswith('_internal/'):
            raise ValueError('Invalid release file path.')
        if '..' in relative.split('/'):
            raise ValueError('Invalid release file path.')
        path = (root / relative).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError('Release path escapes installation.')
        if not path.is_file() or path.stat().st_size != entry.get('size'):
            raise ValueError('Installed file failed integrity check: ' + relative)
        digest = hashlib.sha256()
        with path.open('rb') as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b''):
                digest.update(chunk)
        if digest.hexdigest() != entry.get('sha256'):
            raise ValueError('Installed file failed integrity check: ' + relative)


def recover_interrupted_upgrade(root, version):
    """Complete an interrupted upgrade instead of leaving the client unusable.

    The installer writes the upgrade journal before it replaces the program and
    removes it after the new files are verified. A machine that lost power
    mid-upgrade keeps that journal, and the client used to refuse to start
    until the installer was run again. When the staged program still matches
    its release manifest the interrupted commit is completed here instead.

    Returns the journal phase when the upgrade was completed, otherwise None.
    """
    state_path = root / UPGRADE_STATE_FILE
    phase = 'unknown'
    try:
        state = json.loads(state_path.read_text(encoding='utf-8-sig'))
        if isinstance(state, dict):
            if state.get('root') != str(root):
                return None
            phase = str(state.get('phase') or 'unknown')
    except (OSError, ValueError):
        # An unreadable journal still blocks the client; the program files
        # decide whether it may start.
        phase = 'unknown'
    try:
        verify_release_manifest(root, version)
    except Exception:
        return None
    try:
        state_path.unlink()
    except OSError:
        return None
    return phase


def installation_check(root, resources, version, version_reader):
    """No user data, account initialization, network access or browser launches."""
    executable = root / CLIENT_EXECUTABLE_NAME
    if IS_WINDOWS:
        target = executable
    else:
        target = executable / 'Contents' / 'MacOS' / 'R0Browser'
    expected = version + '.0' if version.count('.') == 2 else version
    if version_reader(target) != expected:
        raise ValueError('程序与资源版本不一致')
    frontend = resources / 'manager' / 'dist'
    html = (frontend / 'index.html').read_text(encoding='utf-8')
    assets = re.findall(r'(?:src|href)=[\"\'](/assets/[^\"\']+)[\"\']', html)
    if not assets:
        raise ValueError('前端资源索引无效')
    for asset in assets:
        path = (frontend / asset.lstrip('/')).resolve()
        if not path.is_relative_to(frontend.resolve()) or not path.is_file():
            raise ValueError('缺少前端资源: ' + asset)
