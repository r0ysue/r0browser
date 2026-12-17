"""No SDK launch, account access or changes to a real Manager directory."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from r0browser import launcher


class KernelSelection(unittest.TestCase):
    old = '153.0.7000.0'
    new = '154.0.8033.0'

    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.platform = SimpleNamespace(
            ROAMING_DATA=self.root / 'roaming',
            DATA=self.root / 'data',
            KERNEL_INSTALL_ROOT=self.root / 'binaries',
            KERNEL_PLATFORM_ID='windows-x64',
            kernel_executable_path=lambda directory: directory / 'chrome.exe',
        )
        modules = patch.object(
            launcher, '_modules', return_value={'platform_compat': self.platform}
        )
        modules.start()
        self.addCleanup(modules.stop)
        self.older = self.install(self.old)

    def install(self, version, *, channel=None):
        binary = (
            self.platform.KERNEL_INSTALL_ROOT
            / ('chrome_' + (channel or version.split('.')[0]))
            / version
            / 'chrome.exe'
        )
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b'kernel')
        return binary

    def select(self, **options):
        return launcher.resolve_kernel(download=False, cloud=False, **options)

    def prefer_old(self, **fields):
        index = self.platform.DATA / 'kernels/index.json'
        index.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            'version': self.old,
            'platform': 'windows-x64',
            'external': False,
            'path': 'chrome_153\\153.0.7000.0\\chrome.exe',
            **fields,
        }
        index.write_text(
            json.dumps(
                {
                    'schema': 2,
                    'current_version': self.old,
                    'installed': {self.old: entry},
                }
            ),
            'utf-8',
        )
        return index

    def test_explicit_then_manager_then_newest(self):
        self.newer = self.install(self.new)
        self.assertEqual(self.select(), (self.newer, self.new))
        index = self.prefer_old()
        before = index.read_bytes()
        self.assertEqual(self.select(), (self.older, self.old))
        self.assertEqual(self.select(version=self.new), (self.newer, self.new))
        self.assertEqual(self.select(kernel=self.newer), (self.newer, self.new))
        with self.assertRaises(launcher.KernelNotFoundError):
            self.select(version='150.0.0.0')
        self.assertEqual(before, index.read_bytes())
        self.older.unlink()
        self.assertEqual(self.select(), (self.newer, self.new))

    def test_inconsistent_or_untrusted_index(self):
        self.newer = self.install(self.new)
        for fields in (
            {'path': '../outside.exe'},
            {'path': str(self.newer)},
            {'external': True},
            {'platform': 'linux-arm64'},
            {'version': self.new},
        ):
            self.prefer_old(**fields)
            self.assertEqual(self.select(), (self.newer, self.new))
        index = self.prefer_old()
        for content in ('{', 'null', '[]', '{"current_version":"153.0.7000.0","installed":{}}'):
            index.write_text(content, 'utf-8')
            self.assertEqual(self.select(), (self.newer, self.new))

    def test_custom_binary_root_requires_matching_archive_for_shared_manager_data(self):
        self.newer = self.install(self.new)
        self.platform.DATA = self.platform.ROAMING_DATA / 'r0browser'
        self.prefer_old(sha256='a' * 64)
        self.assertEqual(self.select(), (self.newer, self.new))
        marker = self.older.parent / '.r0-kernel.json'
        marker.write_text(
            json.dumps(
                {
                    'version': self.old,
                    'sha256': 'a' * 64,
                    'files': {'chrome.exe': 6},
                }
            ),
            'utf-8',
        )
        self.assertEqual(self.select(), (self.older, self.old))
        self.prefer_old(sha256='b' * 64)
        self.assertEqual(self.select(), (self.newer, self.new))

    def test_damaged_kernel_skipped_even_without_preferences(self):
        self.newer = self.install(self.new)
        marker = self.newer.parent / '.r0-kernel.json'
        marker.write_text('{', 'utf-8')
        self.assertEqual(self.select(), (self.older, self.old))
        marker.write_text(json.dumps({'version': self.new, 'files': {'chrome.exe': 999}}), 'utf-8')
        self.assertEqual(self.select(), (self.older, self.old))
        with self.assertRaises(launcher.KernelNotFoundError):
            self.select(version=self.new)

    def test_wrong_channel_skipped_even_without_preferences(self):
        self.install('199.0.0.0', channel='154')
        self.assertEqual(self.select(), (self.older, self.old))

    def test_automatic_resolution_does_not_follow_redirected_directories(self):
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / 'chrome.exe').write_bytes(b'kernel')
        redirected = self.platform.KERNEL_INSTALL_ROOT / 'chrome_154' / self.new
        redirected.parent.mkdir()
        if os.name == 'nt':
            # Junctions are supported on Windows even without symlink privileges.
            import _winapi

            _winapi.CreateJunction(str(outside), str(redirected))
        else:
            redirected.symlink_to(outside, target_is_directory=True)
        self.assertEqual(self.select(), (self.older, self.old))
