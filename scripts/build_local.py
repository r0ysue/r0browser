"""Build local artifacts and examples. No signing, deployment or registry upload."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import shlex
import subprocess
import sys
import tomllib
import venv
import xml.etree.ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'artifacts'
JS = ROOT / 'packages/js'
NET = ROOT / 'packages/dotnet/src/R0Browser/R0Browser.csproj'
WIN = sys.platform == 'win32'


def run(*args, cwd=ROOT):
    print('+', ' '.join(map(str, args)), flush=True)
    subprocess.run(list(map(str, args)), cwd=cwd, check=True)


def python_for(name):
    directory = ROOT / name
    python = directory / ('Scripts/python.exe' if WIN else 'bin/python')
    if not python.is_file():
        venv.create(directory, with_pip=True)
    tag = subprocess.check_output(
        [python, '-I', '-c', 'import sys; print(sys.implementation.cache_tag)'], text=True
    ).strip()
    if tag != sys.implementation.cache_tag:
        raise SystemExit(f'{name} uses {tag}. Use the same interpreter or recreate {name} '
                         f'with {sys.implementation.cache_tag}.')
    return python


def dotnet():
    local = ROOT / '.tools/dotnet'
    if (local / ('dotnet.exe' if WIN else 'dotnet')).is_file():
        os.environ['DOTNET_ROOT'] = str(local)
        os.environ['PATH'] = str(local) + os.pathsep + os.environ['PATH']
    os.environ['DOTNET_CLI_TELEMETRY_OPTOUT'] = '1'
    if not shutil.which('dotnet'):
        raise SystemExit('Install .NET SDK 8 or place it under .tools/dotnet.')
    return shutil.which('dotnet')


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def check_versions():
    version = tomllib.loads((ROOT / 'pyproject.toml').read_text('utf-8'))['project']['version']
    dockerfile = (ROOT / 'docker/Dockerfile').read_text('utf-8')
    if f'org.opencontainers.image.version="{version}"' not in dockerfile:
        raise SystemExit(f'Docker image version must match SDK {version}.')
    desktop = (ROOT / 'VERSION').read_text().strip()
    for folder, expected in [(ROOT / 'manager', desktop), (JS, version)]:
        lock = load(folder / 'package-lock.json')
        versions = {load(folder / 'package.json')['version'], lock['version'],
                    lock['packages']['']['version']}
        if versions != {expected}:
            raise SystemExit(f'Inconsistent versions in {folder}: {versions}, expected {expected}')
    if ET.parse(NET).findtext('PropertyGroup/Version') != version:
        raise SystemExit('NuGet and Python versions differ.')
    reference = ET.parse(ROOT / 'examples/dotnet/Example.csproj').find(
        ".//PackageReference[@Include='R0Browser']"
    )
    if reference is None or reference.get('Version') != f'[{version}]':
        raise SystemExit('The .NET example must pin the exact local SDK version.')
    runtime_file = load(JS / 'src/windows-runtime.json')['file']
    if not re.fullmatch(r'r0browser-cli-(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}-windows-x64\.zip', runtime_file):
        raise SystemExit(f'Invalid Windows runtime pin filename: {runtime_file}')
    return version


def build():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manager-only', action='store_true')
    parser.add_argument('--skip-frontend', action='store_true', help='Prepare only manager Python dependencies')
    parser.add_argument('--skip-install', action='store_true', help='Reuse installed build dependencies')
    options = parser.parse_args()
    os.environ.update(PYTHONUTF8='1', PIP_DISABLE_PIP_VERSION_CHECK='1')
    npm = shutil.which('npm.cmd' if WIN else 'npm')
    if options.skip_frontend and not options.manager_only:
        parser.error('--skip-frontend requires --manager-only')
    if not npm and not options.skip_frontend:
        raise SystemExit('Install Node.js and npm first.')
    python = python_for('.venv311')
    req = 'requirements-macos.txt' if sys.platform == 'darwin' else 'requirements.txt'
    if not options.skip_install:
        run(python, '-m', 'pip', 'install', '-r', ROOT / 'manager' / req)
    if options.skip_frontend:
        return
    run(python, 'scripts/sync-brand.py', '--check')
    if not options.skip_install:
        run(npm, 'ci', '--no-audit', '--no-fund', '--prefer-offline', cwd=ROOT / 'manager')
    run(npm, 'run', 'build', cwd=ROOT / 'manager')
    if sys.platform == 'darwin':
        run('swiftc', '-O', 'manager/macos/r0browser-ui-host.swift', '-framework', 'Cocoa',
            '-framework', 'WebKit', '-o', 'manager/macos/r0browser-ui-host')
    elif sys.platform == 'linux' and shutil.which('pkg-config'):
        deps = ['gtk+-3.0', 'webkit2gtk-4.1']
        if shutil.which('cc') and not subprocess.call(['pkg-config', '--exists', *deps]):
            flags = subprocess.check_output(['pkg-config', '--cflags', '--libs', *deps], text=True)
            run('cc', '-O2', 'manager/linux/r0browser-ui-host.c',
                '-o', 'manager/linux/r0browser-ui-host', *shlex.split(flags))
    if options.manager_only:
        return

    version = check_versions()
    sdk = dotnet()
    OUT.mkdir(exist_ok=True)
    if not options.skip_install:
        requirements = tomllib.loads((ROOT / 'pyproject.toml').read_text('utf-8'))['build-system']['requires']
        run(python, '-m', 'pip', 'install', 'build', *requirements, '-r', 'manager/requirements-test.txt')
        run(npm, 'ci', '--no-audit', '--no-fund', '--prefer-offline', cwd=JS)
    run(python, '-m', 'build', '--wheel', '--no-isolation', '--outdir', OUT)
    tag = f'cp{sys.version_info.major}{sys.version_info.minor}'
    wheels = list(OUT.glob(f'r0browser-{version}-{tag}-{tag}-*.whl'))
    if len(wheels) != 1:
        raise SystemExit(f'Expected one {tag} wheel in {OUT}, found {wheels}')
    with ZipFile(wheels[0]) as archive:
        names = archive.namelist()
        native = [name for name in names if name.startswith('r0browser_manager/')
                  and name.endswith(('.pyd', '.so'))]
        if len(native) != 26 or not any(n.endswith('/licenses/manager/LICENSE') for n in names):
            raise SystemExit('Missing native runtime modules or manager license.')
    first_install = not (ROOT / '.venv-sdk' / 'pyvenv.cfg').is_file()
    installed = python_for('.venv-sdk')
    if first_install or not options.skip_install:
        run(installed, '-m', 'pip', 'install', wheels[0])
    run(installed, '-m', 'pip', 'install', '--no-deps', '--force-reinstall', wheels[0])
    run(installed, '-m', 'pip', 'check')
    run(installed, '-I', '-m', 'r0browser', 'doctor', '--json')
    run(npm, 'pack', '--ignore-scripts', '--pack-destination', OUT, '--silent', cwd=JS)
    run(sdk, 'pack', NET, '-c', 'Release', '-o', OUT)
    # Local edits can produce a new package with the same version. NuGet normally
    # reuses an older copy in that case. Only evict our own example cache entry.
    archive = OUT / f'R0Browser.{version}.nupkg'
    entry = ROOT / '.runtime/example-packages/r0browser' / version
    cached = entry / archive.name.lower()
    if entry.exists() and (not cached.is_file() or cached.read_bytes() != archive.read_bytes()):
        if entry.resolve().parent != ROOT / '.runtime/example-packages/r0browser':
            raise SystemExit('Unexpected NuGet cache path.')
        shutil.rmtree(entry)
    run(sdk, 'build', 'examples/dotnet/Example.csproj', '-c', 'Release', '--force')
    binary = 'lib/net8.0/R0Browser.dll'
    sample = ROOT / 'examples/dotnet/bin/Release/net8.0/R0Browser.dll'
    with ZipFile(archive) as package:
        if package.read(binary) != sample.read_bytes():
            raise SystemExit('Example loaded a different NuGet build.')
    lock = load(JS / 'package-lock.json')['packages']
    drivers = [name + '@' + lock['node_modules/' + name]['version']
               for name in ('playwright-core', 'puppeteer-core')]
    run(npm, 'install', '--no-save', '--package-lock=false', '--ignore-scripts', '--prefer-offline',
        '--no-audit', '--no-fund', OUT / f'r0browser-{version}.tgz', *drivers,
        cwd=ROOT / 'examples/js')
    for folder in ('src', 'types'):
        for path in (JS / folder).rglob('*'):
            installed_file = ROOT / 'examples/js/node_modules/r0browser' / path.relative_to(JS)
            if path.is_file() and installed_file.read_bytes() != path.read_bytes():
                raise SystemExit(f'Stale npm example package: {path.name}')
    print(f'{platform.system()} local build ready: {OUT}')


if __name__ == '__main__':
    build()
