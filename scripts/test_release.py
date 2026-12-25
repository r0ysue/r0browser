"""Offline checks for the SDK release gates."""

import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import release


class ReleaseTests(unittest.TestCase):
    def test_only_exact_stable_tags(self):
        release.validate_version('0.3.0', 'refs/heads/main')
        release.validate_version('10.23.100', 'refs/tags/v10.23.100')
        for tag in ('0.3.0', 'cli-v0.3.0', 'v0.3.1', 'v0.3.0-rc1', 'v0.3.0.1'):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                release.validate_version('0.3.0', 'refs/tags/' + tag)
        for version in ('01.2.3', '1.2', '1.2.3.4', '1.0.0b1'):
            with self.subTest(version=version), self.assertRaises(ValueError):
                release.validate_version(version, 'refs/tags/v' + version)

    def test_hosted_zip_must_match_sdk(self):
        pin = {'file': 'test.zip', 'sha256': hashlib.sha256(b'zip').hexdigest()}
        url = 'https://www.r0browser.com/cli-packages/test.zip'

        def download(data, final_url):
            stream = io.BytesIO(data)
            stream.geturl = lambda: final_url
            return patch.object(release, 'urlopen', return_value=stream)

        with download(b'zip', url):
            release.check_runtime(pin)
        with download(b'wrong', url), self.assertRaises(ValueError):
            release.check_runtime(pin)
        with download(b'zip', url + '/other'), self.assertRaises(ValueError):
            release.check_runtime(pin)

    def test_native_wheels_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for abi in ('cp311', 'cp312', 'cp313', 'cp314'):
                path = directory / f'r0browser-1.2.3-{abi}-{abi}-win_amd64.whl'
                with ZipFile(path, 'w') as archive:
                    archive.writestr('r0browser_manager/', b'')
                    archive.writestr('r0browser_manager/fonts/', b'')
                    for name in ('cli', 'launcher'):
                        archive.writestr(f'r0browser/{name}.py', '')
                    for name in ('server', 'cloud', 'kernel_manager', 'platform_compat'):
                        archive.writestr(f'r0browser_manager/{name}.{abi}-win_amd64.pyd', '')
                    for name in ('METADATA', 'entry_points.txt', 'licenses/manager/LICENSE'):
                        archive.writestr('r0browser-1.2.3.dist-info/' + name, '')
            release.check_wheels(directory, '1.2.3')
            with ZipFile(path, 'a') as archive:
                archive.writestr('r0browser_manager/server.py', '')
            with self.assertRaisesRegex(ValueError, 'Unexpected runtime file'):
                release.check_wheels(directory, '1.2.3')
            path.rename(directory / 'sdist.tar.gz')
            with self.assertRaisesRegex(ValueError, 'Unexpected distribution'):
                release.check_wheels(directory, '1.2.3')
            (directory / 'sdist.tar.gz').unlink()
            with self.assertRaisesRegex(ValueError, 'Expected one native wheel'):
                release.check_wheels(directory, '1.2.3')
