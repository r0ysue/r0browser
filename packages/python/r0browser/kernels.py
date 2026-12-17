"""Synchronous kernel operations for short-lived CLI and SDK processes."""

import time


class DownloadError(ValueError):
    def __init__(self, message, state):
        super().__init__(message)
        self.state = state


def download(manager, asset, *, timeout=1800, progress=None):
    # The manager downloads in daemon threads. A CLI must keep the process
    # alive until the installer has committed the manifest or reported failure.
    job = manager.start_download(asset)
    deadline = time.monotonic() + timeout
    last = None
    while True:
        state = manager.job(job['id'])
        status = state.get('status')
        if status == 'completed':
            return state
        if status not in ('queued', 'downloading', 'verifying', 'extracting', 'installing'):
            raise DownloadError(state.get('error') or f'Kernel download failed ({status})', state)
        if time.monotonic() >= deadline:
            raise DownloadError(f'Kernel installation timed out after {timeout:g}s', state)
        current = (status, int(state.get('progress') or 0))
        if progress and current != last:
            progress(*current)
        last = current
        time.sleep(0.4)


def select_release(releases, version=None, *, latest=False):
    candidates = [
        row
        for row in releases
        if row.get('source') == 'software'
        and (row.get('channel') or 'stable') == 'stable'
        and (not version or row['version'] == version)
    ]
    if not candidates:
        raise ValueError(f'No matching stable kernel ({version or "auto"})')
    return max(
        candidates,
        key=lambda r: (not latest and bool(r.get('recommended')), version_key(r['version'])),
    )


def version_key(version):
    return tuple(int(n) for n in version.split('.'))


def install(manager, version=None, *, latest=False, progress=None, timeout=1800, activate=True):
    catalog = manager.state(include_releases=True, refresh_releases=True)
    if catalog.get('release_error'):
        raise ValueError(catalog['release_error'])
    release = select_release(catalog['releases'], version, latest=latest)
    target = release['version']
    current = catalog.get('current_version')
    # Never downgrade a working newer installation on a routine install/update.
    if (
        not version
        and current
        and version_key(current) > version_key(target)
        and manager.has_version(current)
    ):
        target = current
    changed = not manager.has_version(target)
    repair = target == release['version'] and release.get('update_available')
    if changed or repair:
        download(manager, release['id'], timeout=timeout, progress=progress)
    kernel = manager.activate(target) if activate else manager.resolve(target)
    return {
        'status': 'completed',
        'version': target,
        'executable': kernel['executable'],
        'changed': bool(changed or repair or (activate and current != target)),
    }
