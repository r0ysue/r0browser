"""Validate SDK releases with the standard library, without publishing anything."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tarfile
from urllib.request import urlopen
from xml.etree import ElementTree
from zipfile import ZipFile

from build_local import JS, ROOT, check_versions, load


def validate_version(version, ref):
    if not re.fullmatch(r'(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}', version):
        raise ValueError(f'Expected a stable X.Y.Z release, got {version}')
    if ref.startswith('refs/tags/') and ref != f'refs/tags/v{version}':
        raise ValueError(f'{ref} does not match SDK version v{version}')


def check_runtime(pin):
    url = 'https://www.r0browser.com/cli-packages/' + pin['file']
    with urlopen(url, timeout=90) as response:
        if (
            response.geturl() != url
            or hashlib.file_digest(response, 'sha256').hexdigest() != pin['sha256']
        ):
            raise ValueError('Hosted Windows CLI archive differs from the SDK pin')


def check_sdks(directory, version, pin):
    with tarfile.open(directory / f'r0browser-{version}.tgz') as package:
        metadata = json.load(package.extractfile('package/package.json'))
        if (metadata['name'], metadata['version']) != ('r0browser', version) or metadata.get(
            'private'
        ):
            raise ValueError('Invalid npm identity or private package')
        if metadata['repository']['url'] != 'git+https://github.com/r0ysue/r0browser.git':
            raise ValueError('npm repository does not match the publishing repository')
        if json.load(package.extractfile('package/src/windows-runtime.json')) != pin:
            raise ValueError('Stale npm runtime pin')
        if (
            package.extractfile('package/THIRD_PARTY_NOTICES.md').read()
            != (ROOT / 'THIRD_PARTY_NOTICES.md').read_bytes()
        ):
            raise ValueError('Stale npm third-party notices')
        for name in ('src/cli.js', 'src/index.js', 'types/index.d.ts', 'README.md'):
            package.getmember('package/' + name)

    with ZipFile(directory / f'R0Browser.{version}.nupkg') as package:
        metadata = ElementTree.fromstring(package.read('R0Browser.nuspec')).find('{*}metadata')
        if (metadata.findtext('{*}id'), metadata.findtext('{*}version')) != ('R0Browser', version):
            raise ValueError('Invalid NuGet identity')
        for name in ('README.md', 'license.txt', 'THIRD_PARTY_NOTICES.md'):
            package.getinfo(name)
        for target in ('net6.0', 'net8.0'):
            assembly = package.read(f'lib/{target}/R0Browser.dll')
            for value in (pin['file'], pin['sha256'], *pin['checks'].values()):
                if value.encode('ascii') not in assembly:
                    raise ValueError(f'Stale NuGet runtime pin for {target}')


def check_wheels(directory, version):
    expected = {'cp311', 'cp312', 'cp313', 'cp314'}
    found = set()
    for path in directory.iterdir():
        match = re.fullmatch(
            rf'r0browser-{re.escape(version)}-(cp[0-9]+)-\1-(win_amd64|manylinux[^-]+|macosx_[^-]+)\.whl',
            path.name,
        )
        if not match:
            raise ValueError(f'Unexpected distribution {path.name}')
        found.add(match[1])
        with ZipFile(path) as archive:
            info = f'r0browser-{version}.dist-info/'
            for name in (
                'r0browser/cli.py',
                'r0browser/launcher.py',
                info + 'METADATA',
                info + 'licenses/manager/LICENSE',
                info + 'entry_points.txt',
            ):
                archive.getinfo(name)
            modules = set()
            # Linux wheel repair can add explicit ZIP directory entries.
            for entry in archive.infolist():
                name = entry.filename
                if entry.is_dir() or not name.startswith('r0browser_manager/'):
                    continue
                if name.endswith(('.pyd', '.so')):
                    modules.add(Path(name).name.split('.')[0])
                elif name not in (
                    'r0browser_manager/__init__.py',
                    'r0browser_manager/kernel_signing_keys.json',
                ):
                    if not (
                        name.startswith('r0browser_manager/fonts/')
                        and name.endswith(('.otf', '.ttf', '.txt', '.md'))
                    ):
                        raise ValueError(f'Unexpected runtime file {name}')
            if not {'server', 'cloud', 'kernel_manager', 'platform_compat'} <= modules:
                raise ValueError(f'Missing native runtime in {path.name}')
    if found != expected or len(list(directory.iterdir())) != len(expected):
        raise ValueError(
            f'Expected one native wheel each for {sorted(expected)}, got {sorted(found)}'
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('check', choices=['version', 'runtime', 'sdks', 'wheels'])
    parser.add_argument('directory', nargs='?', type=Path, default=ROOT / 'dist')
    args = parser.parse_args()
    version = check_versions()
    validate_version(version, os.environ.get('GITHUB_REF', ''))
    pin = load(JS / 'src/windows-runtime.json')
    if args.check == 'runtime':
        check_runtime(pin)
    elif args.check == 'sdks':
        check_sdks(args.directory, version, pin)
    elif args.check == 'wheels':
        check_wheels(args.directory, version)
    print(f'Checked {args.check} for R0Browser {version}')


if __name__ == '__main__':
    main()
