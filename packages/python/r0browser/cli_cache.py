"""Offline cache inventory. Only direct Manager download files can be removed."""

import re
import sqlite3
import stat
import time
from collections import defaultdict
from contextlib import nullcontext
from pathlib import Path

from .cli_setup import CliError
from .language import tr

_VERSION = re.compile(r'[0-9]+(?:\.[0-9]+){3}')
_DOWNLOAD = re.compile(
    rf'(?P<version>{_VERSION.pattern})-'
    r'[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}-'
    r'[a-f0-9]{64}\.(?:zip|7z|tar\.gz|deb)(?P<part>\.part)?'
)
_PART_AGE = 24 * 60 * 60


def _linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _directory(path):
    info = path.lstat()
    if _linked(info) or not stat.S_ISDIR(info.st_mode) or path.resolve(strict=True) != path:
        raise OSError('Unsafe cache directory')
    return path


def _file(path):
    info = path.lstat()
    if _linked(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise OSError('Unsafe cache file')
    return info


def _downloads(server):
    try:
        data = _directory(Path(server.DATA))
        expected = _directory(data / 'kernels') / 'downloads'
        if expected == server.kernels.downloads:
            return _directory(expected)
    except (OSError, RuntimeError):
        pass
    raise CliError(
        'UNSAFE_CACHE', tr('内核缓存目录不安全或无法访问', 'Unsafe or inaccessible cache directory')
    )


def _install_lock(server, version, preview=False):
    # Match KernelManager._download, but never create locks for a preview.
    parent = _directory(server.kernels.root) / '.install-locks'
    path = parent / f'{version}.lock'
    try:
        _directory(parent)
        if not _file(path).st_size:
            raise OSError('Invalid install lock')
    except FileNotFoundError:
        if preview:
            return nullcontext()
    return server.ProcessFileLock(path, timeout=0)


def _tree_size(directory):
    total = 0
    for path in directory.iterdir():
        info = path.lstat()
        if _linked(info):
            continue
        if stat.S_ISDIR(info.st_mode):
            total += _tree_size(path)
        elif stat.S_ISREG(info.st_mode):
            total += info.st_size
    return total


def _state(server):
    """Read the local index and profile bindings without refreshing or launching anything."""
    kernels = server.kernels
    flags = defaultdict(set)
    try:
        state = kernels.state(include_releases=False)
        current = state['current_version']
        if not _VERSION.fullmatch(current):
            raise ValueError
        flags[current].add('default')
        with server.db() as db:
            rows = db.execute(
                "SELECT json_extract(config, '$.kernel_version'), status FROM profiles"
            )
            for version, status in rows:
                version = version or server.FALLBACK_KERNEL_VERSION
                if not _VERSION.fullmatch(version):
                    raise ValueError
                flags[version].add('pinned')
                if status not in ('stopped', 'error'):
                    flags[version].add('running')
        with kernels.lock:
            for job in kernels.jobs.values():
                if job['status'] not in ('failed', 'completed'):
                    if not _VERSION.fullmatch(job['version']):
                        raise ValueError
                    flags[job['version']].add('busy')
        installed = {}
        for item in state['installed']:
            version = item['version']
            if not _VERSION.fullmatch(version):
                raise ValueError
            directory = kernels.root / ('chrome_' + version.split('.')[0]) / version
            if item.get('external'):
                flags[version].add('external')
            elif item.get('available') is not True:
                flags[version].add('unavailable')
            else:
                try:
                    _directory(directory)
                except (OSError, RuntimeError):
                    flags[version].add('external')
            installed[version] = directory
        for version in flags.keys() - installed.keys():
            flags[version].add('unavailable')
        # Manager may have launched a fallback when a pinned version was missing.
        if any({'unavailable', 'running'} <= reasons for reasons in flags.values()):
            for version in installed:
                flags[version].add('running')
        return installed, flags
    except (sqlite3.Error, KeyError, TypeError, ValueError, OSError) as exc:
        raise CliError(
            'CACHE_STATE_UNKNOWN',
            tr(
                '无法确认内核使用状态，已停止清理',
                'Cannot determine kernel usage. Cleanup stopped.',
            ),
        ) from exc


def _protected(flags, info, partial):
    reasons = flags & {'running', 'busy', 'external'}
    if 'unavailable' in flags and flags & {'default', 'pinned'}:
        reasons.add('repair')
    if partial and time.time() - info.st_mtime < _PART_AGE:
        reasons.add('recent')
    return sorted(reasons)


def _inventory(server):
    downloads = _downloads(server)
    installed, flags = _state(server)
    items, candidates = [], []
    for version, directory in installed.items():
        reasons = flags[version] | {'kernel'}
        size = 0
        if 'external' not in reasons:
            try:
                size = _tree_size(_directory(directory))
            except (OSError, RuntimeError):
                reasons.add('unavailable')
        items.append(dict(kind='kernel', version=version, bytes=size, protected_by=sorted(reasons)))
    for path in sorted(downloads.iterdir()):
        match = _DOWNLOAD.fullmatch(path.name)
        if not match:
            continue
        try:
            info = _file(path)
        except OSError:
            continue
        version, part = match.groups()
        reasons = _protected(flags[version], info, part)
        if not reasons:
            try:
                with _install_lock(server, version, preview=True):
                    pass
            except (ValueError, OSError, RuntimeError):
                reasons.append('busy')
        item = dict(
            kind='partial' if part else 'archive',
            version=version,
            name=path.name,
            bytes=info.st_size,
            protected_by=reasons,
        )
        items.append(item)
        if not reasons:
            candidates.append((item, info))
    return items, candidates


def _remove(server, item, previous):
    """Recheck the exact previewed file and live usage under the install lock."""
    version = item['version']
    try:
        with _install_lock(server, version):
            _, flags = _state(server)
            path = _downloads(server) / item['name']
            info = _file(path)
            if (
                info != previous
                or info.st_mtime_ns != previous.st_mtime_ns
                or info.st_ctime_ns != previous.st_ctime_ns
            ):
                item['protected_by'] = ['changed']
            else:
                item['protected_by'] = _protected(flags[version], info, item['kind'] == 'partial')
                if not item['protected_by']:
                    path.unlink()
                    item['deleted'] = True
    except CliError:
        raise
    except (ValueError, OSError, RuntimeError):
        item['protected_by'] = ['busy']


def _size(value):
    if value >= 1024**3:
        return f'{value / 1024**3:.2f} GiB'
    if value >= 1024**2:
        return f'{value / 1024**2:.1f} MiB'
    return f'{value:,} B'


def _lines(result):
    labels = {
        'kernel': tr('内核', 'kernel'),
        'archive': tr('归档', 'archive'),
        'partial': tr('未完成下载', 'partial'),
        'running': tr('使用中', 'in use'),
        'default': tr('默认', 'default'),
        'pinned': tr('环境绑定', 'pinned'),
        'unavailable': tr('不可用', 'unavailable'),
        'external': tr('外部路径', 'external'),
        'busy': tr('占用或无法访问', 'busy or inaccessible'),
        'repair': tr('保留用于修复', 'kept for repair'),
        'recent': tr('不足 24 小时', 'under 24 hours'),
        'changed': tr('文件已变更', 'file changed'),
    }
    for item in result.get('items', ()):
        kind = item['kind']
        reasons = [labels[key] for key in item['protected_by'] if key != 'kernel']
        status = ', '.join(reasons) or tr('保留', 'kept')
        if item.get('deleted'):
            status = tr('已删除', 'deleted')
        elif not item['protected_by']:
            status = tr('可清理', 'reclaimable')
        yield f'{labels[kind]}  {item.get("name", item["version"])}  {_size(item["bytes"])}  {status}'
    installed, downloads = _size(result['installed_bytes']), _size(result['download_bytes'])
    free = _size(result['reclaimable_bytes'])
    if result.get('dry_run') is False:
        yield tr('清理前', 'Before cleanup')
    yield tr(
        f'内核 {installed}，下载 {downloads}，可清理 {free}',
        f'Kernels {installed}, downloads {downloads}, reclaimable {free}',
    )
    if result.get('dry_run'):
        yield tr('仅预览，未删除文件', 'Dry run. No files deleted.')
    elif 'deleted_bytes' in result:
        removed = _size(result['deleted_bytes'])
        yield tr(f'已清理 {removed}', f'Removed {removed}')


def add_commands(groups, out, confirm):
    def run(args, server):
        items, candidates = _inventory(server)
        total = sum(item['bytes'] for item in items)
        installed = sum(item['bytes'] for item in items if item['kind'] == 'kernel')
        free = sum(item['bytes'] for item, _ in candidates)
        result = dict(
            installed_bytes=installed,
            download_bytes=total - installed,
            total_bytes=total,
            reclaimable_bytes=free,
        )
        if args.action != 'size':
            result['items'] = items
        if args.action == 'clean':
            if not args.dry_run:
                confirm(
                    args,
                    tr(
                        f'确认删除 {len(candidates)} 个内核下载文件（{_size(free)}）？',
                        f'Delete {len(candidates)} kernel downloads ({_size(free)})?',
                    ),
                )
                for item, info in candidates:
                    _remove(server, item, info)
            deleted = [row['bytes'] for row in items if row.get('deleted')]
            result.update(
                dry_run=args.dry_run, deleted_files=len(deleted), deleted_bytes=sum(deleted)
            )
        return out(args, result, _lines(result))

    cache = groups.add_parser(
        'cache', help=tr('查看内核占用，清理下载缓存', 'Inspect kernels and clean cached downloads')
    )
    actions = cache.add_subparsers(dest='action', metavar=tr('<操作>', '<action>'))
    actions.add_parser(
        'list', help=tr('列出内核和下载缓存', 'List kernels and cached downloads')
    ).set_defaults(run=run)
    actions.add_parser(
        'size', help=tr('汇总占用和可清理空间', 'Show usage and reclaimable space')
    ).set_defaults(run=run)
    description = tr(
        '只清理冗余归档和超过 24 小时的未完成下载，保留内核与环境',
        'Remove redundant archives and partial downloads older than 24 hours. Keep kernels and profiles.',
    )
    clean = actions.add_parser('clean', help=description, description=description)
    clean.add_argument(
        '--dry-run',
        action='store_true',
        help=tr('预览可清理文件', 'Preview without deleting files'),
    )
    clean.add_argument('--yes', '-y', action='store_true', help=tr('确认清理', 'Confirm cleanup'))
    clean.set_defaults(run=run)
