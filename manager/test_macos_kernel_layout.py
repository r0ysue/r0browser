"""Regression tests for the macOS kernel layout.

The macOS kernels are published as an application bundle (``Chromium.app``)
whose resources live inside the Chromium framework. The client used to assume
a Windows style flat folder and a hard coded ``Google Chrome for Testing.app``
name, which made every macOS package fail to install. The platform switches
are exercised on any host by patching the platform flags.
"""

import json
import os
import plistlib
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from manager.kernel_manager import INSTALL_MANIFEST, KernelManager
from manager.platform_compat import (
    kernel_bundle_executable,
    kernel_core_files,
    kernel_core_files_present,
    kernel_executable_path,
    kernel_locales_present,
    kernel_payload_root,
    kernel_resources_directory,
)

VERSION = '154.0.8033.0'
FRAMEWORK = 'Chromium Framework.framework'
RESOURCES = f'Contents/Frameworks/{FRAMEWORK}/Versions/{VERSION}/Resources'
BUNDLE = 'Chromium.app'


def write_bundle(root: Path, bundle: str = BUNDLE, executable: str = 'Chromium'):
    """Write a macOS application bundle that mirrors a published kernel."""
    app = root / bundle
    macos = app / 'Contents' / 'MacOS'
    resources = app / RESOURCES
    macos.mkdir(parents=True, exist_ok=True)
    resources.mkdir(parents=True, exist_ok=True)

    (macos / executable).write_bytes(b'test-browser')
    info = {
        'CFBundleName': bundle[:-4],
        'CFBundleExecutable': executable,
        'CFBundleShortVersionString': VERSION,
        'CFBundleVersion': '8033.0',
    }
    with (app / 'Contents' / 'Info.plist').open('wb') as stream:
        plistlib.dump(info, stream)

    for name in ('icudtl.dat', 'resources.pak', 'chrome_100_percent.pak', 'chrome_200_percent.pak'):
        (resources / name).write_bytes(b'test-resource')
    (resources / 'v8_context_snapshot.x86_64.bin').write_bytes(b'test-snapshot')
    (resources / 'zh_CN.lproj').mkdir(parents=True, exist_ok=True)
    (resources / 'zh_CN.lproj' / 'locale.pak').write_bytes(b'language')
    return app


def write_macho(root: Path, architecture: str, executable: str = 'Chromium'):
    """Write a file whose Mach-O header claims the given architecture."""
    cpu_type = {'arm64': 0x0100000C, 'x86_64': 0x01000007}[architecture]
    path = root / executable
    path.write_bytes((0xFEEDFACF).to_bytes(4, 'little') + cpu_type.to_bytes(4, 'little'))
    return path


class MacPlatform:
    """Pretend the host is macOS for the duration of a test.

    The manager imports its helpers with an absolute import, so the package
    copy and the top level copy of the module are two separate objects. Every
    loaded copy has to agree on the platform under test.
    """

    def __enter__(self):
        self._patches = []
        for name, module in list(sys.modules.items()):
            if module is None:
                continue
            interesting = name.rsplit('.', 1)[-1] in ('platform_compat', 'kernel_manager')
            if interesting:
                self._patches.extend([
                    patch.object(module, 'IS_MACOS', True),
                    patch.object(module, 'IS_WINDOWS', False),
                    patch.object(module, 'IS_LINUX', False),
                ])
        for item in self._patches:
            item.start()
        return self

    def __exit__(self, *exc):
        for item in reversed(self._patches):
            item.stop()
        return False


class MacKernelLayoutTests(unittest.TestCase):
    def test_bundle_executable_comes_from_the_bundle_information(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = write_bundle(root)
            with MacPlatform():
                found = kernel_bundle_executable(app)
                self.assertEqual(found.name, 'Chromium')

    def test_bundle_executable_falls_back_to_the_macos_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = write_bundle(Path(tmp))
            with MacPlatform():
                (app / 'Contents' / 'Info.plist').unlink()
                found = kernel_bundle_executable(app)
                self.assertEqual(found.name, 'Chromium')

    def test_payload_root_is_the_folder_that_holds_the_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = write_bundle(root)
            executable = app / 'Contents' / 'MacOS' / 'Chromium'
            with MacPlatform():
                self.assertEqual(kernel_payload_root(executable), root)

    def test_resources_directory_is_the_framework_resource_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_bundle(root)
            with MacPlatform():
                resources = kernel_resources_directory(root)
                self.assertTrue((resources / 'icudtl.dat').is_file())
                self.assertTrue((resources / 'v8_context_snapshot.x86_64.bin').is_file())

    def test_core_files_follow_the_macos_layout(self):
        with MacPlatform():
            names = kernel_core_files()
        self.assertIn('icudtl.dat', names)
        self.assertIn('v8_context_snapshot.*.bin', names)
        self.assertNotIn('v8_context_snapshot.bin', names)

    def test_core_files_present_accepts_the_architecture_suffixed_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            core = Path(tmp)
            (core / 'icudtl.dat').write_bytes(b'x')
            (core / 'resources.pak').write_bytes(b'x')
            (core / 'chrome_100_percent.pak').write_bytes(b'x')
            (core / 'chrome_200_percent.pak').write_bytes(b'x')
            (core / 'v8_context_snapshot.arm64.bin').write_bytes(b'x')
            with MacPlatform():
                self.assertTrue(kernel_core_files_present(core, kernel_core_files()))

    def test_core_files_present_rejects_a_missing_resource(self):
        with tempfile.TemporaryDirectory() as tmp:
            core = Path(tmp)
            (core / 'icudtl.dat').write_bytes(b'x')
            with MacPlatform():
                self.assertFalse(kernel_core_files_present(core, kernel_core_files()))

    def test_locales_are_read_from_the_language_resource_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            core = Path(tmp)
            with MacPlatform():
                self.assertFalse(kernel_locales_present(core))
            (core / 'zh_CN.lproj').mkdir()
            (core / 'zh_CN.lproj' / 'locale.pak').write_bytes(b'language')
            with MacPlatform():
                self.assertTrue(kernel_locales_present(core))

    def test_executable_path_is_discovered_inside_the_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_bundle(root)
            with MacPlatform():
                found = kernel_executable_path(root)
                self.assertEqual(found.name, 'Chromium')
                self.assertTrue(found.is_file())

    def test_a_published_bundle_installs_and_keeps_its_framework(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / 'kernel.zip'
            bundle = write_bundle(root / 'src')
            with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as zipped:
                for path in sorted(bundle.rglob('*')):
                    if path.is_file():
                        zipped.write(path, path.relative_to(root / 'src').as_posix())
            with MacPlatform():
                extracted = root / 'staging'
                extracted.mkdir()
                KernelManager._safe_extract_zip(archive, extracted)
                executable = KernelManager._find_executable(extracted)
                payload = kernel_payload_root(executable)
                self.assertEqual(payload, extracted)
                self.assertTrue((payload / BUNDLE / 'Contents' / 'Info.plist').is_file())
                self.assertTrue((payload / BUNDLE / RESOURCES / 'icudtl.dat').is_file())

    def test_the_install_manifest_covers_the_whole_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = write_bundle(root)
            with MacPlatform():
                payload = kernel_payload_root(bundle / 'Contents' / 'MacOS' / 'Chromium')
                manifest = {
                    'version': VERSION,
                    'sha256': '0' * 64,
                    'files': {
                        path.relative_to(payload).as_posix(): path.stat().st_size
                        for path in payload.rglob('*')
                        if path.is_file()
                    },
                }
                (payload / INSTALL_MANIFEST).write_text(json.dumps(manifest), encoding='utf-8')
                self.assertTrue((payload / BUNDLE / RESOURCES / 'icudtl.dat').is_file())
                self.assertIn(
                    f'{BUNDLE}/{RESOURCES}/icudtl.dat',
                    manifest['files'],
                )

    @unittest.skipIf(os.name == 'nt', 'Windows has no executable bit')
    def test_extraction_restores_the_executable_bit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / 'kernel.zip'
            with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as zipped:
                info = zipfile.ZipInfo(f'{BUNDLE}/Contents/MacOS/Chromium')
                info.external_attr = (0o755 | stat.S_IFREG) << 16
                zipped.writestr(info, b'test-browser')
                info = zipfile.ZipInfo(f'{BUNDLE}/Contents/Info.plist')
                info.external_attr = (0o644 | stat.S_IFREG) << 16
                zipped.writestr(info, b'test-plist')
            extracted = root / 'staging'
            extracted.mkdir()
            KernelManager._safe_extract_zip(archive, extracted)
            binary = extracted / BUNDLE / 'Contents' / 'MacOS' / 'Chromium'
            plist = extracted / BUNDLE / 'Contents' / 'Info.plist'
            self.assertTrue(os.access(binary, os.X_OK))
            self.assertTrue(os.stat(binary).st_mode & stat.S_IXUSR)
            self.assertFalse(os.stat(plist).st_mode & stat.S_IXUSR)

    def test_validating_an_extracted_bundle_reads_the_version_from_the_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / 'kernel.zip'
            bundle = write_bundle(root / 'src')
            with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as zipped:
                for path in sorted(bundle.rglob('*')):
                    if path.is_file():
                        zipped.write(path, path.relative_to(root / 'src').as_posix())
            with MacPlatform():
                extracted = root / 'staging'
                extracted.mkdir()
                KernelManager._safe_extract_zip(archive, extracted)
                executable = KernelManager._find_executable(extracted)
                manager = KernelManager(
                    root / 'data',
                    StubCloud(),
                    root / 'browser-local',
                    VERSION,
                    version_reader=lambda _: VERSION,
                    auto_download=False,
                )
                payload = kernel_payload_root(executable)
                # The payload root is the folder that holds the bundle; the
                # version has to be read from the bundle information.
                self.assertEqual(
                    manager._validate_payload(payload, VERSION),
                    VERSION,
                )
                # The old call passed the folder that holds the executable and
                # made the reader look for a bundle inside it.
                with self.assertRaises(ValueError):
                    manager._validate_payload(executable.parent, VERSION)


class linux_or_macos:
    """Pretend the host is macOS or Linux for the duration of a block.

    Only ``platform_compat`` is patched, because that is where the release
    catalogue platform is derived from.
    """

    def __init__(self, platform_name):
        self._platform_name = platform_name
        self._patches = []

    def __enter__(self):
        macos = self._platform_name == 'macos'
        self._patches = [
            patch('manager.platform_compat.IS_MACOS', macos),
            patch('manager.platform_compat.IS_WINDOWS', False),
            patch('manager.platform_compat.IS_LINUX', not macos),
        ]
        for item in self._patches:
            item.start()
        return self

    def __exit__(self, *exc):
        for item in reversed(self._patches):
            item.stop()
        return False


class MacKernelPlatformTests(unittest.TestCase):
    """The kernel catalogue is filtered on the architecture of the host.

    An Apple Silicon machine cannot execute an x86_64 kernel, so it has to ask
    for the arm64 one. The x86_64 kernel is published as well and stays the
    answer on an Intel Mac.
    """

    def test_apple_silicon_asks_for_the_arm64_kernel(self):
        with linux_or_macos('macos'):
            from manager.platform_compat import _host_platform_id

            self.assertEqual(_host_platform_id('arm64'), 'macos-arm64')
            self.assertEqual(_host_platform_id('aarch64'), 'macos-arm64')

    def test_intel_macs_ask_for_the_x64_kernel(self):
        with linux_or_macos('macos'):
            from manager.platform_compat import _host_platform_id

            self.assertEqual(_host_platform_id('x86_64'), 'macos-x64')

    def test_linux_keeps_its_own_architecture_split(self):
        with linux_or_macos('linux'):
            from manager.platform_compat import _host_platform_id

            self.assertEqual(_host_platform_id('x86_64'), 'linux-x64')
            self.assertEqual(_host_platform_id('arm64'), 'linux-arm64')

    def test_a_kernel_of_another_architecture_is_not_kept(self):
        """A kernel built for another CPU cannot run here.

        The index used to be relabelled with the platform of the running
        manager, so the wrong kernel looked installed and was never downloaded
        again. It has to be dropped instead.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / 'data'
            (data / 'kernels').mkdir(parents=True)
            index = data / 'kernels' / 'index.json'
            index.write_text(
                json.dumps(
                    {
                        'schema': 2,
                        'current_version': VERSION,
                        'installed': {
                            VERSION: {
                                'version': VERSION,
                                'platform': 'macos-x64',
                                'channel': 'stable',
                                'path': (
                                    f'chrome_154/{VERSION}/{BUNDLE}/Contents/MacOS/Chromium'
                                ),
                                'external': False,
                            }
                        },
                    }
                ),
                encoding='utf-8',
            )
            import manager.kernel_manager as kernel_manager

            with MacPlatform():
                with patch.object(kernel_manager, 'KERNEL_PLATFORM_ID', 'macos-arm64'):
                    manager = KernelManager(
                        data,
                        StubCloud(),
                        root / 'browser-local',
                        VERSION,
                        version_reader=lambda _: VERSION,
                        auto_download=False,
                    )
                    self.assertNotIn(VERSION, manager._load()['installed'])

    def test_the_architecture_of_a_kernel_is_read_from_its_header(self):
        with MacPlatform():
            from manager.platform_compat import kernel_executable_architecture

            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                arm = write_macho(root, 'arm64', 'ArmBinary')
                x64 = write_macho(root, 'x86_64', 'X64Binary')
                self.assertEqual(kernel_executable_architecture(arm), 'arm64')
                self.assertEqual(kernel_executable_architecture(x64), 'x86_64')
                self.assertEqual(kernel_executable_architecture(root / 'missing'), '')

    def test_a_kernel_of_another_architecture_is_not_available(self):
        """The kernel on disk has to match the architecture of the machine."""
        import manager.kernel_manager as kernel_manager

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            install_root = root / 'browser-local'
            bundle = write_bundle(install_root / 'chrome_154' / VERSION)
            write_macho(bundle / 'Contents' / 'MacOS', 'x86_64', 'Chromium')
            with MacPlatform():
                with patch.object(kernel_manager, 'host_architecture', lambda: 'arm64'):
                    manager = KernelManager(
                        root / 'data',
                        StubCloud(),
                        install_root,
                        VERSION,
                        version_reader=lambda _: VERSION,
                        auto_download=False,
                    )
                    self.assertFalse(manager._kernel_available(VERSION))


class StubCloud:
    origin = 'https://api.r0browser.com'

    def releases(self):
        return []


class MacKernelRepairTests(unittest.TestCase):
    """macOS offers updates for an idle installed kernel using the package hash."""

    ASSET_ID = 'asset-mac-1'

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='r0-mac-repair-')
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.release = {
            'id': self.ASSET_ID,
            'kind': 'kernel',
            'version': VERSION,
            'platform': 'macos-arm64',
            'channel': 'stable',
            'notes': '',
            'url': (
                'https://api.r0browser.com/api/v1/public/software/assets'
                f'/{self.ASSET_ID}/download'
            ),
            'sha256': 'a' * 64,
            'filename': f'R0Browser-{VERSION}-macos-arm64.zip',
            'size_bytes': 123,
            'recommended': True,
            'created_at': '',
            'source': 'software',
        }
        self.cloud = StubCloud()
        self.cloud.releases = lambda: [self.release]

    def new_manager(self):
        return KernelManager(
            self.base / 'data',
            self.cloud,
            self.base / 'browser',
            VERSION,
            version_reader=lambda _: VERSION,
            auto_download=False,
        )

    def install(self, manager, sha256):
        """Record an installed kernel that carries the given package hash."""
        write_bundle(manager._version_directory(VERSION))
        with manager.lock:
            data = manager._load()
            data.setdefault('installed', {})[VERSION] = {
                'version': VERSION,
                'platform': 'macos-arm64',
                'channel': 'stable',
                'path': f'chrome_154/{VERSION}',
                'external': False,
                'sha256': sha256,
                'asset_id': self.ASSET_ID,
                'installed_at': 1,
                'filename': self.release['filename'],
            }
            data['current_version'] = VERSION
            manager._save(data)

    def macos_manager(self):
        import manager.kernel_manager as kernel_manager

        manager = self.new_manager()
        return manager, patch.object(kernel_manager, 'KERNEL_PLATFORM_ID', 'macos-arm64')

    def test_macos_reports_the_fixed_kernel_of_the_same_version(self):
        manager, platform = self.macos_manager()
        with MacPlatform(), platform:
            self.install(manager, 'b' * 64)
            repair = manager.pending_repair(VERSION)
        self.assertIsNotNone(repair)
        self.assertEqual(self.release['sha256'], repair['sha256'])

    def test_macos_keeps_using_its_installed_kernel_without_approval(self):
        manager, platform = self.macos_manager()
        with MacPlatform(), platform:
            self.install(manager, 'b' * 64)
            with patch.object(manager, '_ensure_version_available') as ensure:
                kernel = manager.resolve(VERSION)
        ensure.assert_not_called()
        self.assertEqual('b' * 64, kernel['sha256'])

    def test_a_kernel_that_matches_the_release_is_left_alone(self):
        manager, platform = self.macos_manager()
        with MacPlatform(), platform:
            self.install(manager, self.release['sha256'])
            self.assertIsNone(manager.pending_repair(VERSION))

    def test_linux_keeps_the_version_only_behaviour(self):
        import manager.kernel_manager as kernel_manager

        manager = self.new_manager()
        self.install(manager, 'b' * 64)
        with patch.object(kernel_manager, 'IS_WINDOWS', False):
            with patch.object(kernel_manager, 'IS_MACOS', False):
                self.assertIsNone(manager.pending_repair(VERSION))

    def test_a_kernel_that_a_browser_runs_from_is_left_alone(self):
        """macOS would delete the files underneath a running browser."""
        manager, platform = self.macos_manager()
        with MacPlatform(), platform:
            self.install(manager, 'b' * 64)
            with patch.object(manager, '_kernel_in_use', return_value=True):
                self.assertIsNone(manager.pending_repair(VERSION))
            events = []
            for line in manager.log_path.read_text(encoding='utf-8').splitlines():
                if not line.strip():
                    continue
                record = json.loads(line)
                if record.get('event') == 'kernel_repair_deferred_kernel_in_use':
                    events.append(record)
        self.assertTrue(events)
        self.assertEqual(VERSION, events[0].get('version'))

    @unittest.skipIf(os.name == 'nt', 'Windows cannot create a symbolic link without a privilege')
    def test_the_busy_check_finds_a_browser_that_runs_from_the_kernel(self):
        manager, platform = self.macos_manager()
        with MacPlatform(), platform:
            executable = (
                manager._version_directory(VERSION) / BUNDLE / 'Contents' / 'MacOS' / 'Chromium'
            )
            executable.parent.mkdir(parents=True, exist_ok=True)
            executable.symlink_to('/bin/sleep')
            process = subprocess.Popen([str(executable), '30'])
            self.addCleanup(process.wait)
            self.addCleanup(process.terminate)
            deadline = time.monotonic() + 5
            busy = False
            while time.monotonic() < deadline and not busy:
                busy = manager._kernel_in_use(VERSION)
                if not busy:
                    time.sleep(0.05)
            self.assertTrue(busy)
            process.terminate()
            process.wait(timeout=5)
            self.assertFalse(manager._kernel_in_use(VERSION))

    def test_the_busy_check_ignores_a_kernel_that_nothing_runs_from(self):
        manager, platform = self.macos_manager()
        with MacPlatform(), platform:
            self.assertFalse(manager._kernel_in_use(VERSION))

    def test_the_install_refuses_to_replace_a_kernel_a_browser_runs_from(self):
        """macOS lets the directory be replaced while the browser runs from it.

        The files of a running browser would be deleted underneath it, so the
        install is refused and the kernel that is in use stays untouched.
        """
        import hashlib

        manager, platform = self.macos_manager()
        with MacPlatform(), platform:
            root = self.base
            archive = root / 'kernel.zip'
            bundle = write_bundle(root / 'src')
            with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as zipped:
                for path in sorted(bundle.rglob('*')):
                    if path.is_file():
                        zipped.write(path, path.relative_to(root / 'src').as_posix())
            payload = archive.read_bytes()
            self.release.update(
                size_bytes=len(payload),
                sha256=hashlib.sha256(payload).hexdigest(),
            )
            self.cloud.releases = lambda: [self.release]

            def fake_transfer(_job, _release, part):
                part.write_bytes(payload)
                return len(payload), hashlib.sha256(payload).hexdigest()

            job = 'install-job'
            manager.jobs[job] = dict(
                id=job,
                asset_id=self.ASSET_ID,
                version=VERSION,
                status='queued',
                downloaded=0,
                progress=0,
                error='',
                created_at=1,
            )
            with patch.object(manager, '_download_to_part', side_effect=fake_transfer):
                manager._download(job, self.release)
            self.assertEqual('completed', manager.jobs[job]['status'])
            final = manager._version_directory(VERSION)
            self.assertTrue((final / BUNDLE / 'Contents' / 'Info.plist').is_file())

            with patch.object(manager, '_kernel_in_use', return_value=True):
                with patch.object(manager, '_download_to_part', side_effect=fake_transfer):
                    manager._download(job, self.release)
            self.assertEqual('failed', manager.jobs[job]['status'])
            self.assertIn('内核正在被浏览器使用', manager.jobs[job]['error'])
            # The kernel that a browser runs from is still there.
            self.assertTrue((final / BUNDLE / 'Contents' / 'Info.plist').is_file())
            self.assertTrue((final / INSTALL_MANIFEST).is_file())


if __name__ == '__main__':
    unittest.main()
