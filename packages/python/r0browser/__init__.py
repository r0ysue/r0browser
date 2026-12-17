"""The headless command line of the R0Browser manager.

The desktop client is the same manager with a window in front of it. This
package is the manager without the window: every function of that window is
reachable from a terminal, and the same code answers the local HTTP interface
and the MCP endpoint of the ``serve`` command.
"""

from __future__ import annotations

import importlib
import os
from pathlib import Path

__all__ = [
    '__version__',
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
    'cloud_login',
    'obtain',
    'Credentials',
    'CredentialError',
]

# The launcher pulls in the manager modules and Playwright, so it is only
# imported when one of its names is actually used. ``import r0browser`` stays
# as cheap as it was for the command line.
_LAZY = {
    'launch': 'launcher',
    'launch_async': 'launcher',
    'connect': 'launcher',
    'connect_async': 'launcher',
    'R0Browser': 'launcher',
    'AsyncR0Browser': 'launcher',
    'R0BrowserError': 'launcher',
    'KernelNotFoundError': 'launcher',
    'ApiKeyError': 'launcher',
    'FingerprintError': 'launcher',
    'LaunchError': 'launcher',
    'cloud_login': 'launcher',
    'obtain': 'credentials',
    'Credentials': 'credentials',
    'CredentialError': 'credentials',
}


def __getattr__(name):
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError('module %r has no attribute %r' % (__name__, name))
    return getattr(importlib.import_module('.' + module, __name__), name)


def __dir__():
    return sorted(set(globals()) | set(_LAZY))


def _read_version():
    # Desktop releases use VERSION. The CLI uses its own package metadata.
    from importlib.metadata import PackageNotFoundError, version
    import tomllib

    import sys
    if getattr(sys, 'frozen', False):
        return (Path(sys._MEIPASS) / 'VERSION').read_text(encoding='utf-8').strip()
    source_dir = Path(__file__).resolve().parents[1]
    if source_dir.name == 'python' and source_dir.parent.name == 'packages':
        project = source_dir.parent.parent / 'pyproject.toml'
        with project.open('rb') as manifest:
            package = tomllib.load(manifest).get('project', {})
        if package.get('name') == 'r0browser':
            return package['version']
    try:
        return version('r0browser')
    except PackageNotFoundError:
        return '0.0.0'


__version__ = _read_version()
