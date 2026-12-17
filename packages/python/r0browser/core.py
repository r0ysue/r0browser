"""Find the manager and prepare it for the command line."""

from __future__ import annotations

import importlib

# A checkout of the sources keeps the manager in the folder named
# ``manager``. A wheel that was installed with pip carries the same files in
# the package named ``r0browser_manager``, so the installed package is looked
# for first and the folder of the sources is the fallback.
MANAGER_PACKAGES = ('r0browser_manager', 'manager')


def load_manager():
    """Return the package that holds the manager."""
    for name in MANAGER_PACKAGES:
        try:
            return importlib.import_module(name)
        except ImportError:
            continue
    raise SystemExit(
        '找不到管理器模块。源码运行请在仓库根目录下执行命令，'
        'pip 安装请重新执行 pip install --upgrade r0browser。'
    )


def prepare(api_key='', mcp_api_key='', auto_download=False, *, worker=False, offline=False):
    """Load the manager, prepare it and return its server module.

    The preparation is the same one the desktop client does: the kernel
    manager, the client updater, the local secrets and the database. The
    kernel is only downloaded on its own when a command asks for it, because
    a command that only reads the list of the environments has no use for a
    download of several hundred megabytes.
    """
    package = load_manager()
    server = importlib.import_module(package.__name__ + '.server')
    server.bootstrap_runtime(
        worker=worker,
        api_key=api_key,
        mcp_api_key=mcp_api_key,
        auto_download=auto_download,
        upload_diagnostics=not offline,
    )
    return server
