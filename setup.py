"""Build the SDK plus a platform-specific runtime. Manager sources stay in the checkout. The wheel carries the compiled modules."""

import os
from pathlib import Path

from Cython.Build import cythonize
from setuptools import Extension, setup
from setuptools.command.build_py import build_py
from setuptools.command.sdist import sdist

# Explicitly reviewed runtime modules. Desktop scripts, tests and release utilities
# must not become part of the distribution when someone adds a new file.
RUNTIME = """
aead agent_runtime agent_tools auth_network_log cdp_channel network_check client_update cloud cn_transport denial desktop_takeover
diagnostics entitlement_cache env_check kernel_launch kernel_manager kernel_signature
kernel_transport lifecycle locale_map platform_compat platform_fonts proxy_chain
proxy_config proxy_geo secure_tls server
""".split()


class PublicModules(build_py):
    def find_package_modules(self, package, package_dir):
        modules = super().find_package_modules(package, package_dir)
        if package == 'r0browser_manager':
            return [module for module in modules if module[1] == '__init__']
        return modules


class NoSourceArchive(sdist):
    def run(self):
        raise SystemExit('This project builds local native wheels. Use python -m build --wheel.')


setup(
    cmdclass={'build_py': PublicModules, 'sdist': NoSourceArchive},
    ext_modules=cythonize(
        [
            Extension(
                f'r0browser_manager.{name}',
                [(Path('manager') / f'{name}.py').as_posix()],
                extra_compile_args=['/O1'] if os.name == 'nt' else ['-O1', '-g0'],
            )
            for name in RUNTIME
        ],
        build_dir='build/cython',
        compiler_directives={'language_level': 3, 'annotation_typing': False, 'binding': True},
    ),
)
