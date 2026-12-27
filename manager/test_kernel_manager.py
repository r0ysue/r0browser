import base64
import hashlib
import io
import json
import os
from pathlib import Path
import plistlib
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
import zipfile
from unittest.mock import patch

from manager.kernel_manager import (
    KernelManager,
    KernelStorageError,
    ProcessFileLock,
    CORE_FILES,
    INSTALL_MANIFEST,
    IS_WINDOWS,
    archive_kind,
    windows_file_version,
    is_trusted_api_download_url,
    is_trusted_download_response_url,
)
from manager.kernel_signature import (
    KEYS_ENV,
    KernelSignatureError,
    key_id_for_public_key,
    public_key_from_seed,
    public_key_to_der,
    sign_release,
)
from manager.platform_compat import IS_MACOS, KERNEL_PLATFORM_ID, _linux_kernel_version


VERSION = '154.0.8033.0'
ASSET_ID = 'f503906a-ecde-43a7-8c26-291cf31c1e9c'
MACOS_BUNDLE = 'Chromium.app'
MACOS_RESOURCES = f'Contents/Frameworks/Chromium Framework.framework/Versions/{VERSION}/Resources'


def make_payload(directory):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'chrome.exe').write_bytes(b'test-browser')
    for name in CORE_FILES:
        (directory / name).write_bytes(b'test-resource')
    (directory / 'locales').mkdir(exist_ok=True)
    (directory / 'locales' / 'en-US.pak').write_bytes(b'language')


def make_macos_archive():
    """Return a macOS kernel package: an application bundle with its framework.

    A macOS kernel is an application bundle whose resources live inside the
    Chromium framework. A package in the Windows shape cannot be installed
    here, so the manager never learns the hash of the installed copy and it
    offers no update for it.
    """
    buffer = io.BytesIO()
    info = {
        'CFBundleName': 'Chromium',
        'CFBundleExecutable': 'Chromium',
        'CFBundleShortVersionString': VERSION,
        'CFBundleVersion': '8033.0',
    }
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f'{MACOS_BUNDLE}/Contents/MacOS/Chromium', b'test-browser')
        archive.writestr(f'{MACOS_BUNDLE}/Contents/Info.plist', plistlib.dumps(info))
        for name in (
            'icudtl.dat',
            'resources.pak',
            'chrome_100_percent.pak',
            'chrome_200_percent.pak',
        ):
            archive.writestr(f'{MACOS_BUNDLE}/{MACOS_RESOURCES}/{name}', b'test-resource')
        archive.writestr(
            f'{MACOS_BUNDLE}/{MACOS_RESOURCES}/v8_context_snapshot.arm64.bin', b'test-snapshot'
        )
        archive.writestr(
            f'{MACOS_BUNDLE}/{MACOS_RESOURCES}/zh_CN.lproj/locale.pak', b'language'
        )
    return buffer.getvalue()


class FakeCloud:
    origin = 'https://api.r0browser.com'

    def releases(self):
        return [
            {
                'id': ASSET_ID,
                'kind': 'kernel',
                'version': VERSION,
                'platform': KERNEL_PLATFORM_ID,
                'channel': 'stable',
                'notes': '',
                'url': f'{self.origin}/api/v1/public/software/assets/{ASSET_ID}/download',
                'sha256': '0' * 64,
                'filename': f'R0Browser-{VERSION}-{KERNEL_PLATFORM_ID}.zip',
                'size_bytes': 123,
                'recommended': True,
                'created_at': '',
                'source': 'software',
            }
        ]


class ProbeKernelManager(KernelManager):
    def __init__(self, *args, **kwargs):
        self.download_started = threading.Event()
        super().__init__(*args, auto_download=False, **kwargs)
        self._ensure_current_available()

    def start_download(self, asset_id):
        job = {
            'id': 'automatic-test-job',
            'asset_id': asset_id,
            'version': VERSION,
            'filename': f'R0Browser-{VERSION}-{KERNEL_PLATFORM_ID}.zip',
            'status': 'queued',
            'downloaded': 0,
            'total': 123,
            'progress': 0,
            'error': '',
            'installed': False,
        }
        with self.lock:
            self.jobs[job['id']] = job
        self.download_started.set()
        return dict(job)


class KernelManagerTests(unittest.TestCase):
    def test_startup_preload_and_state_share_one_release_fetch(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            cloud = FakeCloud()
            manager = KernelManager(
                base / 'data', cloud, base / 'browser', VERSION, auto_download=False
            )
            releases = cloud.releases()
            fetch_started = threading.Event()
            finish_fetch = threading.Event()

            def fetch():
                fetch_started.set()
                if not finish_fetch.wait(5):
                    raise ValueError('timed out waiting for the release fixture')
                return releases

            with patch.object(cloud, 'releases', side_effect=fetch) as request:
                manager.preload_releases()
                try:
                    self.assertTrue(fetch_started.wait(5))
                finally:
                    finish_fetch.set()
                for _ in range(2):
                    self.assertEqual(manager.state(refresh_releases=False)['releases'][0]['version'], VERSION)
                request.assert_called_once()

    def test_release_refresh_keeps_cached_versions_on_failure_and_accepts_empty_list(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            cloud = FakeCloud()
            manager = KernelManager(
                base / 'data', cloud, base / 'browser', VERSION, auto_download=False
            )
            releases = cloud.releases()

            results = [releases, ValueError('offline'), []]
            with patch.object(cloud, 'releases', side_effect=results) as request:
                initial = manager.state(refresh_releases=False)
                failed = manager.state(refresh_releases=True)
                self.assertEqual(failed['releases'], initial['releases'])
                self.assertEqual(failed['release_error'], 'offline')
                self.assertEqual(manager.state(refresh_releases=False)['releases'], initial['releases'])
                refreshed = manager.state(refresh_releases=True)
                self.assertEqual(refreshed['releases'], [])
                self.assertEqual(refreshed['release_error'], '')
                self.assertEqual(manager.state(refresh_releases=False)['releases'], [])
                self.assertEqual(request.call_count, 3)

    def test_diagnostic_log_redacts_signed_query_and_is_exposed_in_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            manager = ProbeKernelManager(
                base / 'data',
                FakeCloud(),
                base / 'browser-local',
                VERSION,
                version_reader=lambda _: VERSION,
            )
            manager._log(
                'redaction_test',
                detail=(
                    f'https://download.r0browser.com/software/assets/{ASSET_ID}'
                    '?e=123456&token=public-key:super-secret-signature'
                ),
            )

            contents = manager.log_path.read_text(encoding='utf-8')
            self.assertIn('redaction_test', contents)
            self.assertNotIn('123456', contents)
            self.assertNotIn('super-secret-signature', contents)
            self.assertIn('<redacted>', contents)
            self.assertEqual(
                manager.state(include_releases=False)['diagnostic_log'], str(manager.log_path)
            )

    def test_version_reader_failure_is_written_with_traceback(self):
        def broken_version_reader(_):
            raise OSError("Failed to load dynlib/dll 'version'")

        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            executable = base / 'browser-local' / 'chrome_154' / VERSION / 'chrome.exe'
            executable.parent.mkdir(parents=True)
            executable.write_bytes(b'test-browser')
            manager = ProbeKernelManager(
                base / 'data',
                FakeCloud(),
                base / 'browser-local',
                VERSION,
                version_reader=broken_version_reader,
            )

            self.assertFalse(manager._kernel_available(VERSION))
            contents = manager.log_path.read_text(encoding='utf-8')
            self.assertIn('kernel_version_read_failed', contents)
            self.assertIn('OSError', contents)
            self.assertIn('broken_version_reader', contents)

    def test_download_url_validation_accepts_exact_api_and_cdn_asset(self):
        api_url = f'https://api.r0browser.com/api/v1/public/software/assets/{ASSET_ID}/download'
        cdn_url = f'https://download.r0browser.com/software/assets/{ASSET_ID}?e=123&token=redacted'

        self.assertTrue(is_trusted_api_download_url(api_url, FakeCloud.origin, ASSET_ID))
        self.assertTrue(is_trusted_download_response_url(api_url, FakeCloud.origin, ASSET_ID))
        self.assertTrue(is_trusted_download_response_url(cdn_url, FakeCloud.origin, ASSET_ID))

    def test_download_hosts_must_match_the_selected_service(self):
        domestic = 'https://api.r0browser.com'
        international = 'https://api-global.r0browser.com'
        path = f'/software/assets/{ASSET_ID}?e=123&token=redacted'
        cn_url = 'https://download.r0browser.com' + path
        global_url = 'https://download-global.r0browser.com' + path
        self.assertTrue(is_trusted_download_response_url(global_url, international, ASSET_ID))
        self.assertFalse(is_trusted_download_response_url(cn_url, international, ASSET_ID))
        self.assertFalse(is_trusted_download_response_url(global_url, domestic, ASSET_ID))
        self.assertFalse(is_trusted_download_response_url(
            global_url.replace('.com/', '.com.example/'), international, ASSET_ID
        ))

    def test_download_url_validation_rejects_untrusted_redirects(self):
        wrong_asset = '11111111-1111-1111-1111-111111111111'
        candidates = (
            f'http://download.r0browser.com/software/assets/{ASSET_ID}',
            f'https://download.r0browser.com.evil.example/software/assets/{ASSET_ID}',
            f'https://download.r0browser.com:444/software/assets/{ASSET_ID}',
            f'https://user@download.r0browser.com/software/assets/{ASSET_ID}',
            f'https://download.r0browser.com/software/assets/{wrong_asset}',
            f'https://download.r0browser.com/software/assets/{ASSET_ID}/extra',
        )
        for candidate in candidates:
            with self.subTest(candidate=candidate):
                self.assertFalse(
                    is_trusted_download_response_url(candidate, FakeCloud.origin, ASSET_ID)
                )

    def test_initial_download_url_cannot_bypass_api_with_cdn_url(self):
        cdn_url = f'https://download.r0browser.com/software/assets/{ASSET_ID}?e=123&token=redacted'
        self.assertFalse(is_trusted_api_download_url(cdn_url, FakeCloud.origin, ASSET_ID))

    def test_download_resumes_after_tls_read_failure(self):
        class FakeResponse:
            def __init__(self, status, headers, reads):
                self.status = status
                self.headers = headers
                self.reads = list(reads)

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def getcode(self):
                return self.status

            def geturl(self):
                return f'https://download.r0browser.com/software/assets/{ASSET_ID}?token=redacted'

            def read(self, _):
                value = self.reads.pop(0)
                if isinstance(value, Exception):
                    raise value
                return value

        release = {
            'id': ASSET_ID,
            'url': f'{FakeCloud.origin}/api/v1/public/software/assets/{ASSET_ID}/download',
            'size_bytes': 6,
        }
        responses = [
            FakeResponse(
                200, {'Content-Length': '6'}, [b'abc', ssl.SSLError('connection interrupted')]
            ),
            FakeResponse(206, {'Content-Range': 'bytes 3-5/6'}, [b'def']),
        ]
        ranges = []

        def open_response(req, timeout, **_):
            self.assertEqual(timeout, 60)
            ranges.append(req.get_header('Range'))
            return responses.pop(0)

        manager = KernelManager.__new__(KernelManager)
        manager.cloud = FakeCloud()
        manager.lock = threading.RLock()
        manager.jobs = {'job': {}}
        with tempfile.TemporaryDirectory() as temporary:
            part = Path(temporary) / 'kernel.zip.part'
            with (
                patch('manager.kernel_manager.open_download_response', side_effect=open_response),
                patch('manager.kernel_manager.time.sleep'),
            ):
                downloaded, actual_sha256 = manager._download_to_part('job', release, part)

            self.assertEqual(ranges, ['bytes=0-5', 'bytes=3-5'])
            self.assertEqual(downloaded, 6)
            self.assertEqual(part.read_bytes(), b'abcdef')
            self.assertEqual(actual_sha256, hashlib.sha256(b'abcdef').hexdigest())

    def test_missing_canonical_kernel_starts_automatic_download(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            manager = ProbeKernelManager(
                base / 'data',
                FakeCloud(),
                base / 'browser-local',
                VERSION,
                version_reader=lambda _: VERSION,
            )
            self.assertTrue(manager.download_started.wait(2))
            state = manager.state(include_releases=False)
            self.assertEqual(state['root'], str((base / 'browser-local').resolve()))
            self.assertFalse(state['installed'][0]['available'])
            self.assertEqual(state['auto_download_job']['version'], VERSION)
            self.assertEqual(
                state['installed'][0]['executable'],
                str((base / 'browser-local' / 'chrome_154' / VERSION / 'chrome.exe').resolve()),
            )

    def test_legacy_runtime_install_is_moved_to_canonical_layout(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            data = base / 'data'
            legacy_executable = (
                data / 'kernels' / 'versions' / VERSION / f'Chrome{VERSION}' / 'chrome.exe'
            )
            legacy_executable.parent.mkdir(parents=True)
            make_payload(legacy_executable.parent)
            index = data / 'kernels' / 'index.json'
            index.write_text(
                json.dumps(
                    {
                        'schema': 1,
                        'current_version': VERSION,
                        'installed': {
                            VERSION: {
                                'version': VERSION,
                                'platform': 'windows-x64',
                                'channel': 'beta',
                                'path': str(
                                    Path('versions') / VERSION / f'Chrome{VERSION}' / 'chrome.exe'
                                ),
                                'external': False,
                            }
                        },
                    }
                ),
                encoding='utf-8',
            )

            install_root = base / 'browser-local'
            manager = KernelManager(
                data,
                FakeCloud(),
                install_root,
                VERSION,
                version_reader=lambda _: VERSION,
                auto_download=False,
            )
            canonical = install_root / 'chrome_154' / VERSION / 'chrome.exe'
            self.assertTrue(canonical.is_file())
            self.assertFalse(legacy_executable.exists())
            self.assertEqual(manager.current()['executable'], str(canonical.resolve()))

    def test_previous_project_install_is_moved_to_roaming_layout(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            previous_root = base / 'project-browser-local'
            previous_executable = previous_root / VERSION / 'chrome.exe'
            previous_executable.parent.mkdir(parents=True)
            make_payload(previous_executable.parent)
            roaming_root = base / 'AppData' / 'Roaming' / 'r0browser' / 'cwd_global'

            manager = KernelManager(
                base / 'data',
                FakeCloud(),
                roaming_root,
                VERSION,
                legacy_install_roots=(previous_root,),
                version_reader=lambda _: VERSION,
                auto_download=False,
            )
            canonical = roaming_root / 'chrome_154' / VERSION / 'chrome.exe'
            self.assertTrue(canonical.is_file())
            self.assertFalse(previous_executable.exists())
            self.assertEqual(manager.current()['executable'], str(canonical.resolve()))


class KernelRepairTests(unittest.TestCase):
    """The server publishes a fixed kernel under the same version number.

    The version alone cannot tell whether the installed copy is the current
    one, so the hash of the package decides.
    """

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='r0-kernel-repair-')
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        if IS_MACOS:
            self.archive = make_macos_archive()
        else:
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
                archive.writestr('Chrome-Bin/chrome.exe', b'test-browser')
                for name in CORE_FILES:
                    archive.writestr('Chrome-Bin/' + name, b'test-resource')
                archive.writestr('Chrome-Bin/locales/en-US.pak', b'language')
            self.archive = buffer.getvalue()
        self.release = FakeCloud().releases()[0]
        self.release.update(
            size_bytes=len(self.archive), sha256=hashlib.sha256(self.archive).hexdigest()
        )
        self.cloud = FakeCloud()
        self.cloud.releases = lambda: [self.release]
        self.manager = self.new_manager()
        self.install()

    def new_manager(self, **kwargs):
        return KernelManager(
            self.base / 'data',
            self.cloud,
            self.base / 'browser',
            VERSION,
            version_reader=lambda _: VERSION,
            auto_download=False,
            **kwargs,
        )

    def install(self):
        """Install the kernel so that the index knows the hash of the package."""
        job = 'install-job'
        self.manager.jobs[job] = dict(
            id=job,
            asset_id=ASSET_ID,
            version=VERSION,
            status='queued',
            downloaded=0,
            progress=0,
            error='',
            created_at=1,
        )

        def fake_transfer(_job, _release, part):
            part.write_bytes(self.archive)
            return len(self.archive), hashlib.sha256(self.archive).hexdigest()

        with patch.object(self.manager, '_download_to_part', side_effect=fake_transfer):
            self.manager._download(job, self.release)
        return self.manager.jobs[job]

    def publish_fixed_release(self):
        """The server publishes the same version with different content."""
        fixed = dict(self.release)
        fixed['sha256'] = 'a' * 64
        self.cloud.releases = lambda: [fixed]
        return fixed

    def test_a_fixed_release_can_be_offered_without_downloading_it(self):
        fixed = self.publish_fixed_release()
        with (
            patch('manager.kernel_manager.IS_WINDOWS', True),
            patch.object(self.manager, 'start_download') as start,
        ):
            self.assertEqual(fixed['sha256'], self.manager.pending_repair(VERSION)['sha256'])
            kernel = self.manager.resolve(VERSION)
            self.manager._ensure_current_available()
        start.assert_not_called()
        self.assertEqual(self.release['sha256'], kernel['sha256'])

    def test_the_installed_kernel_is_left_alone(self):
        with patch('manager.kernel_manager.IS_WINDOWS', True):
            with patch.object(self.manager, 'start_download') as start:
                self.assertIsNone(self.manager.pending_repair(VERSION))
                kernel = self.manager.resolve(VERSION)
        start.assert_not_called()
        self.assertEqual(VERSION, kernel['version'])

    def test_a_failing_check_does_not_keep_an_environment_from_starting(self):
        def broken():
            raise ValueError('发布服务返回了无效的内核列表')

        self.cloud.releases = broken
        with patch('manager.kernel_manager.IS_WINDOWS', True):
            with patch.object(self.manager, 'start_download') as start:
                self.assertIsNone(self.manager.pending_repair(VERSION))
                kernel = self.manager.resolve(VERSION)
        start.assert_not_called()
        self.assertEqual(VERSION, kernel['version'])

    def test_a_copy_without_a_hash_is_not_compared(self):
        with self.manager.lock:
            data = self.manager._load()
            data['installed'][VERSION]['sha256'] = ''
            self.manager._save(data)
        manifest = self.manager._version_directory(VERSION) / INSTALL_MANIFEST
        record = json.loads(manifest.read_text(encoding='utf-8'))
        record['sha256'] = ''
        manifest.write_text(json.dumps(record), encoding='utf-8')
        self.publish_fixed_release()
        with patch('manager.kernel_manager.IS_WINDOWS', True):
            with patch.object(self.manager, 'start_download') as start:
                self.assertIsNone(self.manager.pending_repair(VERSION))
        start.assert_not_called()

    def test_the_hash_of_the_installation_manifest_is_used(self):
        with self.manager.lock:
            data = self.manager._load()
            data['installed'][VERSION]['sha256'] = ''
            self.manager._save(data)
        self.assertEqual(self.release['sha256'], self.manager._installed_sha256(VERSION, {}))

    def test_the_other_platforms_keep_the_old_behaviour(self):
        """Linux still compares the version number only."""
        self.publish_fixed_release()
        with patch('manager.kernel_manager.IS_WINDOWS', False):
            with patch('manager.kernel_manager.IS_MACOS', False):
                with patch.object(self.manager, 'start_download') as start:
                    kernel = self.manager.resolve(VERSION)
        start.assert_not_called()
        self.assertEqual(VERSION, kernel['version'])

    def test_the_pending_repair_is_reported_to_the_manager(self):
        fixed = self.publish_fixed_release()
        with patch('manager.kernel_manager.IS_WINDOWS', True):
            repair = self.manager.pending_repair(VERSION)
        self.assertIsNotNone(repair)
        self.assertEqual(fixed['sha256'], repair['sha256'])
        with patch('manager.kernel_manager.IS_WINDOWS', True):
            self.assertIsNone(self.manager.pending_repair('1.0.0.0'))

    def test_a_missing_kernel_still_triggers_download(self):
        self.publish_fixed_release()
        self.manager._canonical_executable(VERSION).unlink()
        with (
            patch('manager.kernel_manager.IS_WINDOWS', True),
            patch.object(self.manager, 'start_download', return_value={'id': 'download'}) as start,
        ):
            self.assertIsNone(self.manager.pending_repair(VERSION))
            with self.assertRaisesRegex(ValueError, '缺失或版本不符'):
                self.manager.resolve(VERSION)
        start.assert_called_once_with(ASSET_ID)

    def test_refresh_uses_the_latest_offer_instead_of_the_cached_one(self):
        fixed = self.publish_fixed_release()
        with patch('manager.kernel_manager.IS_WINDOWS', True):
            self.assertEqual(fixed['sha256'], self.manager.pending_repair(VERSION)['sha256'])
            latest = {**fixed, 'sha256': 'b' * 64}
            self.cloud.releases = lambda: [latest]
            self.assertEqual(fixed['sha256'], self.manager.pending_repair(VERSION)['sha256'])
            updated = self.manager.pending_repair(VERSION, refresh=True)
            self.assertEqual(latest['sha256'], updated['sha256'])

    def test_repair_and_manual_update_ignore_another_channel_and_unsupported_archives(self):
        fixed = self.publish_fixed_release()
        beta = {**fixed, 'channel': 'beta'}
        unsupported = {**fixed, 'filename': 'kernel.rar'}
        self.cloud.releases = lambda: [beta, unsupported]
        with patch.object(self.manager, 'start_download') as download:
            self.assertEqual(self.manager.resolve(VERSION)['version'], VERSION)
            download.assert_not_called()
        self.assertIsNone(self.manager.pending_repair(VERSION))
        self.assertFalse(any(row['update_available'] for row in self.manager.state()['releases']))

        self.cloud.releases = lambda: [beta, unsupported, fixed]
        self.manager._repair_cache = {}
        self.assertEqual(self.manager.pending_repair(VERSION), self.manager._cloud_releases()[-1])
        self.assertEqual(
            [row['update_available'] for row in self.manager.state()['releases']],
            [False, False, True],
        )

    def test_a_worker_never_downloads_anything(self):
        self.publish_fixed_release()
        worker = self.new_manager(read_only=True)
        self.assertIsNone(worker.pending_repair(VERSION))


class InstallationRegressionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='r0-kernel-test-')
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.manager = self.new_manager()
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('Chrome-Bin/chrome.exe', b'test-browser')
            for name in CORE_FILES:
                archive.writestr('Chrome-Bin/' + name, b'test-resource')
            archive.writestr('Chrome-Bin/locales/en-US.pak', b'language')
        self.archive = buffer.getvalue()
        self.release = FakeCloud().releases()[0]
        self.release.update(
            size_bytes=len(self.archive), sha256=hashlib.sha256(self.archive).hexdigest()
        )

    def new_manager(self, **kwargs):
        cloud = FakeCloud()
        # The server publishes the package that was installed here, so the
        # hash of the installed copy and the one of the release agree.
        cloud.releases = lambda: [self.release]
        return KernelManager(
            self.base / 'data',
            cloud,
            self.base / 'browser',
            VERSION,
            version_reader=lambda _: VERSION,
            auto_download=False,
            **kwargs,
        )

    def download(self, name='test-job', transfer=None):
        manager = self.manager
        manager.jobs[name] = dict(
            id=name,
            asset_id=ASSET_ID,
            version=VERSION,
            status='queued',
            downloaded=0,
            progress=0,
            error='',
            created_at=1,
        )
        manager.auto_download_job_id = name

        def fake_transfer(_job, _release, part):
            part.write_bytes(self.archive)
            return len(self.archive), hashlib.sha256(self.archive).hexdigest()

        with patch.object(manager, '_download_to_part', side_effect=transfer or fake_transfer):
            manager._download(name, self.release)
        return manager.jobs[name]

    def test_complete_install_records_manifest_and_rejects_removed_resource(self):
        self.assertNotIn(VERSION, self.manager.state(refresh_releases=False)['available_versions'])
        self.assertEqual(self.download()['status'], 'completed')
        self.assertTrue(self.manager._kernel_available(VERSION))
        self.assertIn(VERSION, self.manager.state(refresh_releases=False)['available_versions'])
        final = self.manager._version_directory(VERSION)
        self.assertTrue((final / INSTALL_MANIFEST).is_file())
        (final / 'resources.pak').unlink()
        self.assertFalse(self.manager._kernel_available(VERSION))
        self.assertNotIn(VERSION, self.manager.state(refresh_releases=False)['available_versions'])

    def test_available_versions_includes_a_usable_kernel_outside_the_index(self):
        self.assertEqual(self.download()['status'], 'completed')
        with self.manager.lock:
            data = self.manager._load()
            data['installed'].pop(VERSION)
            self.manager._save(data)

        state = self.manager.state(refresh_releases=False)
        self.assertEqual(state['installed'], [])
        self.assertEqual(state['available_versions'], [VERSION])

        (self.manager._version_directory(VERSION) / 'resources.pak').unlink()
        self.assertEqual(self.manager.state(refresh_releases=False)['available_versions'], [])

    @unittest.skipUnless(IS_WINDOWS, '7z kernel packages are supported on Windows')
    def test_same_version_7z_can_replace_zip_and_be_replaced_by_original_zip(self):
        import py7zr

        self.assertEqual(self.download()['status'], 'completed')
        original_archive, original_release = self.archive, dict(self.release)
        source = self.base / 'new-kernel'
        make_payload(source)
        (source / 'chrome.exe').write_bytes(b'new-7z-browser')
        package = self.base / 'replacement.7z'
        with py7zr.SevenZipFile(package, 'w') as packed:
            packed.writeall(source, arcname='Chrome-Bin')
        self.archive = package.read_bytes()
        asset_id = '91ccd0ae-86de-49dd-92b4-20d4d2556e25'
        self.release.update(
            id=asset_id,
            url=self.release['url'].replace(ASSET_ID, asset_id),
            filename='kernel.7Z',
            size_bytes=len(self.archive),
            sha256=hashlib.sha256(self.archive).hexdigest(),
        )
        self.assertTrue(self.manager.state()['releases'][0]['update_available'])

        def fake_transfer(_job, _release, part):
            self.assertTrue(part.name.endswith('.7z.part'))
            part.write_bytes(self.archive)
            return len(self.archive), self.release['sha256']

        with patch.object(self.manager, '_download_to_part', side_effect=fake_transfer):
            job = self.manager.start_download(asset_id)
            worker = self.manager.download_threads[-1]
            worker.join(timeout=10)
            self.assertFalse(worker.is_alive())
        self.assertEqual(self.manager.job(job['id'])['status'], 'completed')
        self.assertFalse(self.manager.state()['releases'][0]['update_available'])
        final = self.manager._version_directory(VERSION)
        self.assertEqual((final / 'chrome.exe').read_bytes(), b'new-7z-browser')

        self.archive, self.release = original_archive, original_release
        self.assertTrue(self.manager.state()['releases'][0]['update_available'])
        self.assertEqual(self.download('rollback')['status'], 'completed')
        self.assertEqual((final / 'chrome.exe').read_bytes(), b'test-browser')
        self.assertFalse(self.manager.state()['releases'][0]['update_available'])
        self.assertEqual(self.manager.current_version(), VERSION)

    @unittest.skipUnless(IS_WINDOWS, '7z kernel packages are supported on Windows')
    def test_invalid_7z_keeps_the_installed_kernel(self):
        self.assertEqual(self.download()['status'], 'completed')
        self.release['filename'] = 'invalid.7z'
        job = self.download('invalid-7z')
        self.assertEqual(job['status'], 'failed')
        self.assertIn('不是有效的 7z', job['error'])
        self.assertTrue(self.manager._kernel_available(VERSION))
        final = self.manager._version_directory(VERSION)
        self.assertEqual((final / 'chrome.exe').read_bytes(), b'test-browser')

    def test_same_version_missing_dll_is_replaced_instead_of_reused(self):
        final = self.manager._version_directory(VERSION)
        make_payload(final)
        (final / 'chrome.dll').unlink()
        self.assertFalse(self.manager._kernel_available(VERSION))
        self.assertEqual(self.download()['status'], 'completed')
        self.assertTrue((final / 'chrome.dll').is_file())
        self.assertTrue(self.manager._kernel_available(VERSION))

    def test_new_install_excludes_only_known_mutable_logs(self):
        logs = ['debug.log', 'chrome_debug.log', 'DEBUG.LOG.OLD', '154.0.8033.0/debug.log.1']
        buffer = io.BytesIO(self.archive)
        with zipfile.ZipFile(buffer, 'a') as archive:
            for name in logs + ['important.log']:
                archive.writestr('Chrome-Bin/' + name, b'packaged log')
        self.archive = buffer.getvalue()
        self.release.update(
            size_bytes=len(self.archive), sha256=hashlib.sha256(self.archive).hexdigest()
        )
        self.assertEqual(self.download()['status'], 'completed')
        final = self.manager._version_directory(VERSION)
        manifest = json.loads((final / INSTALL_MANIFEST).read_text())
        self.assertTrue(all(name not in manifest['files'] for name in logs))
        self.assertIn('important.log', manifest['files'])
        for name in logs:
            (final / name).write_bytes(b'new browser output')
        self.assertTrue(self.manager._kernel_available(VERSION))
        for name in logs:
            (final / name).unlink()
        self.assertTrue(self.new_manager()._kernel_available(VERSION))
        (final / 'important.log').unlink()
        self.assertFalse(self.manager._kernel_available(VERSION))

    def test_old_log_manifest_recovers_in_main_and_worker_without_download(self):
        self.assertEqual(self.download()['status'], 'completed')
        final = self.manager._version_directory(VERSION)
        marker = final / INSTALL_MANIFEST
        manifest = json.loads(marker.read_text())
        manifest['files'].update({'debug.log': 12, 'chrome_debug.log': 20})
        marker.write_text(json.dumps(manifest))
        (final / 'debug.log').write_bytes(b'changed since install')
        # chrome_debug.log is intentionally missing; old failed job remains for diagnosis.
        with self.manager.lock:
            data = self.manager._load()
            data['last_jobs'] = {
                VERSION: dict(
                    id='old-failure',
                    version=VERSION,
                    status='failed',
                    error='old TLS failure',
                    created_at=1,
                )
            }
            self.manager._save(data)
        for read_only in (False, True):
            with self.subTest(read_only=read_only):
                restarted = self.new_manager(read_only=read_only)
                with patch.object(restarted, 'start_download') as start:
                    self.assertEqual(restarted.resolve(VERSION)['version'], VERSION)
                    restarted._ensure_version_available(VERSION)
                    start.assert_not_called()
                self.assertTrue(restarted.state(False)['installed'][0]['available'])

    def test_log_exemption_never_hides_unsafe_manifest_paths(self):
        self.assertEqual(self.download()['status'], 'completed')
        final = self.manager._version_directory(VERSION)
        marker = final / INSTALL_MANIFEST
        original = json.loads(marker.read_text())
        for name in ('../debug.log', '/debug.log', 'C:/debug.log', 'nested\\debug.log'):
            with self.subTest(name=name):
                manifest = dict(original, files={**original['files'], name: 1})
                marker.write_text(json.dumps(manifest))
                self.assertFalse(self.manager._kernel_available(VERSION))

    def test_fixed_binary_and_resource_size_checks_remain_strict(self):
        self.assertEqual(self.download()['status'], 'completed')
        final = self.manager._version_directory(VERSION)
        for name in ('chrome.exe', *CORE_FILES, 'locales/en-US.pak'):
            with self.subTest(name=name):
                path = final / name
                original = path.read_bytes()
                path.write_bytes(original + b'changed')
                self.assertFalse(self.manager._kernel_available(VERSION))
                path.write_bytes(original)
                self.assertTrue(self.manager._kernel_available(VERSION))

    def test_unreadable_old_executable_does_not_block_repair(self):
        final = self.manager._version_directory(VERSION)
        make_payload(final)
        (final / 'chrome.exe').write_bytes(b'broken')

        def reader(path):
            if path.read_bytes() == b'broken':
                raise ValueError('bad PE')
            return VERSION

        self.manager.version_reader = reader
        self.assertFalse(self.manager._kernel_available(VERSION))
        result = self.download()
        self.assertEqual(result['status'], 'completed', result)
        self.assertTrue(self.manager._kernel_available(VERSION))

    def test_failed_publish_leaves_no_partial_install_and_reuses_verified_cache(self):
        original_replace = Path.replace

        def interrupted_replace(path, target):
            if path.name == 'Chrome-Bin':
                raise PermissionError('simulated locked installation directory')
            return original_replace(path, target)

        with (
            patch.object(Path, 'replace', new=interrupted_replace),
            patch('manager.kernel_manager.time.sleep') as sleep,
        ):
            result = self.download()
        self.assertEqual(sleep.call_count, 7, 'persistent locks must stop after bounded retries')
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['stage'], 'installing')
        self.assertFalse(self.manager._version_directory(VERSION).exists())
        self.assertEqual(len(list(self.manager.downloads.glob('*.zip'))), 1)

        def no_network(*_):
            self.fail('retry should use verified archive')

        self.assertEqual(self.download('retry', transfer=no_network)['status'], 'completed')
        self.assertTrue(self.manager._kernel_available(VERSION))

    def test_transient_publish_lock_retries_rename_without_downloading_again(self):
        original_replace = Path.replace
        attempts = []

        def briefly_locked(path, target):
            if path.name == 'Chrome-Bin':
                attempts.append(path)
                if len(attempts) <= 2:
                    raise PermissionError(13, 'temporary executable scan/lock')
            return original_replace(path, target)

        with (
            patch.object(Path, 'replace', new=briefly_locked),
            patch('manager.kernel_manager.time.sleep') as sleep,
        ):
            result = self.download()
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual(len(attempts), 3)
        self.assertEqual(sleep.call_count, 2)
        self.assertTrue(self.manager._kernel_available(VERSION))
        self.assertIn(
            'kernel_directory_move_retry', self.manager.log_path.read_text(encoding='utf-8')
        )

    @unittest.skipUnless(IS_WINDOWS, 'uses Windows file copy')
    def test_publish_waits_for_a_longer_lock_on_the_verified_sibling(self):
        original_replace = Path.replace
        tries = []

        def locked(path, target):
            if path.suffix == '.ready':
                tries.append(path)
            if path.name == 'Chrome-Bin' or (path.suffix == '.ready' and len(tries) <= 12):
                error = PermissionError('locked during file verification')
                error.winerror = 5
                raise error
            return original_replace(path, target)

        with (
            patch.object(Path, 'replace', new=locked),
            patch('manager.kernel_manager.time.sleep'),
        ):
            result = self.download()
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual(len(tries), 13)
        self.assertTrue(self.manager._kernel_available(VERSION))

    @unittest.skipUnless(IS_WINDOWS, 'uses Windows file copy')
    def test_publish_retries_from_a_validated_sibling_after_access_denied(self):
        self.assertEqual(self.download()['status'], 'completed')
        final = self.manager._version_directory(VERSION)
        (final / 'old-marker').write_text('previous install', encoding='utf-8')
        original_replace = Path.replace
        original_copy = self.manager._copy_windows_staged_payload

        def denied_on_staging(path, target):
            if path.name == 'Chrome-Bin':
                error = PermissionError('simulated persistent publish access denial')
                error.winerror = 5
                raise error
            return original_replace(path, target)

        def copy_after_rollback(payload, ready):
            self.assertTrue((final / 'old-marker').is_file())
            original_copy(payload, ready)

        with (
            patch.object(Path, 'replace', new=denied_on_staging),
            patch.object(self.manager, '_copy_windows_staged_payload', side_effect=copy_after_rollback),
            patch('manager.kernel_manager.time.sleep'),
        ):
            result = self.download('replace-with-copy')
        self.assertEqual(result['status'], 'completed', result)
        self.assertTrue(self.manager._kernel_available(VERSION))
        self.assertFalse((final / 'old-marker').exists())
        self.assertEqual(list(final.parent.glob('.*.ready')), [])

    @unittest.skipUnless(IS_WINDOWS, 'uses Windows file copy')
    def test_access_denied_on_sibling_keeps_previous_version_and_verified_archive(self):
        self.assertEqual(self.download()['status'], 'completed')
        final = self.manager._version_directory(VERSION)
        (final / 'old-marker').write_text('previous install', encoding='utf-8')
        original_replace = Path.replace

        def denied_on_publish(path, target):
            if path.name == 'Chrome-Bin' or path.name.endswith('.ready'):
                error = PermissionError('simulated persistent publish access denial')
                error.winerror = 5
                raise error
            return original_replace(path, target)

        with (
            patch.object(Path, 'replace', new=denied_on_publish),
            patch('manager.kernel_manager.time.sleep'),
        ):
            result = self.download('publish-denied')
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['stage'], 'installing')
        self.assertIn('publish access denial', result['error'])
        self.assertTrue((final / 'old-marker').is_file())
        self.assertTrue(self.manager._kernel_available(VERSION))
        self.assertEqual(len(list(self.manager.downloads.glob('*.zip'))), 1)
        self.assertEqual(list(final.parent.glob('.*.ready')), [])

    def test_directory_move_does_not_retry_unrelated_errors(self):
        with (
            patch.object(Path, 'replace', side_effect=OSError(28, 'disk full')) as move,
            patch('manager.kernel_manager.time.sleep') as sleep,
        ):
            with self.assertRaises(OSError):
                self.manager._replace_directory(
                    self.base / 'source', self.base / 'target', 'test', 'publish'
                )
        self.assertEqual(move.call_count, 1)
        sleep.assert_not_called()

    def test_failed_metadata_commit_rolls_back_existing_directory(self):
        final = self.manager._version_directory(VERSION)
        make_payload(final)
        (final / 'old-marker').write_text('preserve me')
        original_save = self.manager._save
        failed = False

        def failing_save(data):
            nonlocal failed
            if (
                not failed
                and data.get('installed', {}).get(VERSION, {}).get('asset_id') == ASSET_ID
            ):
                failed = True
                raise PermissionError('index temporarily locked')
            return original_save(data)

        with patch.object(self.manager, '_save', side_effect=failing_save):
            result = self.download()
        self.assertEqual(result['status'], 'failed')
        self.assertTrue((final / 'old-marker').is_file())
        self.assertTrue(self.manager._kernel_available(VERSION))

    def test_crash_backup_is_restored(self):
        final = self.manager._version_directory(VERSION)
        backup = final.parent / f'.{VERSION}.previous'
        make_payload(backup)
        self.manager._recover_install(final, backup, VERSION, 'recovery')
        self.assertTrue(self.manager._kernel_available(VERSION))
        self.assertFalse(backup.exists())

    def test_failure_survives_restart_and_requires_manual_retry(self):
        self.manager.version_reader = lambda _: '1.2.3.4'
        self.assertEqual(self.download()['status'], 'failed')
        restarted = self.new_manager()
        self.assertEqual(restarted.state(False)['auto_download_job']['status'], 'failed')
        with patch.object(restarted, 'start_download') as start:
            with self.assertRaises(ValueError):
                restarted._ensure_version_available(VERSION)
            start.assert_not_called()
        restarted.cloud.releases = lambda: [self.release]
        with patch('manager.kernel_manager.threading.Thread.start'):
            self.assertEqual(restarted.start_download(ASSET_ID)['status'], 'queued')

    def test_read_only_worker_does_not_write_index_or_start_download(self):
        before = self.manager.index_path.read_bytes()
        with patch('manager.kernel_manager.threading.Thread.start') as start:
            worker = self.new_manager(read_only=True)
            start.assert_not_called()
        with self.assertRaises(ValueError):
            worker.resolve(VERSION)
        self.assertEqual(before, self.manager.index_path.read_bytes())

    def test_two_managers_serialize_read_modify_write(self):
        other = self.new_manager()
        failures = []

        def update(manager, label):
            try:
                for number in range(10):
                    with manager.lock:
                        data = manager._load()
                        data[label] = number
                        manager._save(data)
            except Exception as exc:
                failures.append(exc)

        threads = [
            threading.Thread(target=update, args=(self.manager, 'first')),
            threading.Thread(target=update, args=(other, 'second')),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(failures, [])
        self.assertEqual(self.manager._load()['first'], 9)
        self.assertEqual(self.manager._load()['second'], 9)

    def test_cross_process_install_lock_prevents_second_downloader(self):
        lock_path = self.base / 'process.lock'
        script = (
            'from manager.kernel_manager import ProcessFileLock\n'
            'import sys\n'
            'try:\n'
            '    with ProcessFileLock(sys.argv[1], timeout=0): pass\n'
            'except ValueError: sys.exit(23)\n'
        )
        with ProcessFileLock(lock_path):
            result = subprocess.run(
                [sys.executable, '-c', script, str(lock_path)], capture_output=True, timeout=10
            )
        self.assertEqual(result.returncode, 23, result.stderr)
        with ProcessFileLock(lock_path, timeout=0):
            pass

    def test_insufficient_space_fails_before_downloading(self):
        with patch('manager.kernel_manager.shutil.disk_usage') as usage:
            usage.return_value.free = 0

            def no_network(*_):
                self.fail('must check space first')

            result = self.download(transfer=no_network)
        self.assertEqual(result['status'], 'failed')
        self.assertFalse(self.manager._version_directory(VERSION).exists())

    def test_sha_mismatch_discards_bad_partial_archive(self):
        def corrupt(_job, _release, part):
            part.write_bytes(b'X' * len(self.archive))
            return len(self.archive), hashlib.sha256(b'X' * len(self.archive)).hexdigest()

        self.assertEqual(self.download(transfer=corrupt)['status'], 'failed')
        self.assertFalse(list(self.manager.downloads.glob('*.part')))
        self.assertFalse(self.manager._version_directory(VERSION).exists())

    @unittest.skipUnless(os.name == 'nt', 'Windows version resources')
    def test_version_reader_works_with_pyinstaller_VERSION_collision(self):
        (self.base / 'VERSION').write_text('0.1.0')
        script = (
            'import sys, os\n'
            'from pathlib import Path\n'
            'from manager.kernel_manager import windows_file_version\n'
            'from PyInstaller.loader import pyimod03_ctypes\n'
            'expected = windows_file_version(Path(sys.executable))\n'
            'sys._MEIPASS = sys.argv[1]\n'
            'os.chdir(sys.argv[2])\n'
            'pyimod03_ctypes.install()\n'
            'assert windows_file_version(Path(sys.executable)) == expected\n'
        )
        empty = self.base / 'empty'
        empty.mkdir()
        result = subprocess.run(
            [sys.executable, '-c', script, str(self.base), str(empty)],
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


class DownloadRegressionTests(unittest.TestCase):
    class Response:
        def __init__(self, status, headers, reads):
            self.status, self.headers, self.reads = status, headers, list(reads)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def getcode(self):
            return self.status

        def geturl(self):
            return f'https://download.r0browser.com/software/assets/{ASSET_ID}'

        def read(self, _):
            item = self.reads.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='r0-download-test-')
        self.addCleanup(self.temporary.cleanup)
        self.part = Path(self.temporary.name) / 'kernel.zip.part'
        self.manager = KernelManager.__new__(KernelManager)
        self.manager.cloud = FakeCloud()
        self.manager.lock = threading.RLock()
        self.manager.jobs = {'job': {}}
        self.release = dict(
            id=ASSET_ID,
            size_bytes=6,
            url=f'{FakeCloud.origin}/api/v1/public/software/assets/{ASSET_ID}/download',
        )

    def test_restart_resumes_existing_partial_and_hashes_prefix(self):
        self.part.write_bytes(b'abc')
        response = self.Response(206, {'Content-Range': 'bytes 3-5/6'}, [b'def'])
        with patch(
            'manager.kernel_manager.open_download_response', return_value=response
        ) as open_url:
            count, digest = self.manager._download_to_part('job', self.release, self.part)
        self.assertEqual(open_url.call_args.args[0].get_header('Range'), 'bytes=3-5')
        self.assertEqual(count, 6)
        self.assertEqual(self.part.read_bytes(), b'abcdef')
        self.assertEqual(digest, hashlib.sha256(b'abcdef').hexdigest())

    def test_server_ignoring_range_restarts_safely(self):
        self.part.write_bytes(b'old')
        response = self.Response(200, {'Content-Length': '6'}, [b'abcdef'])
        with patch('manager.kernel_manager.open_download_response', return_value=response):
            count, digest = self.manager._download_to_part('job', self.release, self.part)
        self.assertEqual(count, 6)
        self.assertEqual(self.part.read_bytes(), b'abcdef')
        self.assertEqual(digest, hashlib.sha256(b'abcdef').hexdigest())

    def test_disk_write_failure_is_not_retried_or_counted_as_downloaded(self):
        original_open = Path.open

        class BrokenFile:
            def __init__(self, file):
                self.file = file

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.file.close()

            def seek(self, offset):
                return self.file.seek(offset)

            def write(self, _):
                raise OSError(28, 'disk full')

        def open_file(path, *args, **kwargs):
            file = original_open(path, *args, **kwargs)
            return BrokenFile(file) if path == self.part and args[0] == 'w+b' else file

        response = self.Response(200, {'Content-Length': '6'}, [b'abcdef'])
        with (
            patch.object(Path, 'open', new=open_file),
            patch(
                'manager.kernel_manager.open_download_response', return_value=response
            ) as open_url,
        ):
            with self.assertRaises(KernelStorageError):
                self.manager._download_to_part('job', self.release, self.part)
        self.assertEqual(open_url.call_count, 1)
        self.assertEqual(self.manager.jobs['job']['downloaded'], 0)
        self.assertEqual(self.part.stat().st_size, 0)

    def test_retries_are_bounded_even_when_every_attempt_makes_progress(self):
        self.release['size_bytes'] = 20
        calls = []

        def open_url(req, timeout, **_):
            offset = len(calls)
            calls.append(req)
            headers = (
                {'Content-Length': '20'}
                if not offset
                else {'Content-Range': f'bytes {offset}-19/20'}
            )
            return self.Response(
                200 if not offset else 206, headers, [b'x', ssl.SSLError('interrupted')]
            )

        with (
            patch('manager.kernel_manager.open_download_response', side_effect=open_url),
            patch('manager.kernel_manager.time.sleep'),
        ):
            with self.assertRaises(ssl.SSLError):
                self.manager._download_to_part('job', self.release, self.part)
        self.assertEqual(len(calls), 6)
        self.assertEqual(self.part.stat().st_size, 6)

    def test_each_completed_segment_gets_its_own_retry_budget(self):
        self.release['size_bytes'] = 12
        responses, expected_ranges = [], []
        for start in range(0, 12, 2):
            responses.extend(
                [
                    self.Response(
                        206,
                        {'Content-Range': f'bytes {start}-{start + 1}/12'},
                        [b'x', OSError('interrupted')],
                    ),
                    self.Response(
                        206, {'Content-Range': f'bytes {start + 1}-{start + 1}/12'}, [b'x']
                    ),
                ]
            )
            expected_ranges.extend([f'bytes={start}-{start + 1}', f'bytes={start + 1}-{start + 1}'])
        with (
            patch('manager.kernel_manager.DOWNLOAD_SEGMENT_BYTES', 2),
            patch('manager.kernel_manager.DOWNLOAD_RETRY_LIMIT', 1),
            patch(
                'manager.kernel_manager.open_download_response', side_effect=responses
            ) as open_url,
            patch('manager.kernel_manager.time.sleep'),
        ):
            count, digest = self.manager._download_to_part('job', self.release, self.part)
        self.assertEqual(count, 12)
        self.assertEqual(digest, hashlib.sha256(b'x' * 12).hexdigest())
        self.assertEqual(
            [call.args[0].get_header('Range') for call in open_url.call_args_list], expected_ranges
        )

    def test_tls_failure_switches_to_windows_and_remains_sticky(self):
        self.release['size_bytes'] = 6
        responses = [
            ssl.SSLError('bad record mac'),
            ssl.SSLError('bad record mac'),
            self.Response(206, {'Content-Range': 'bytes 0-2/6'}, [b'abc']),
            self.Response(206, {'Content-Range': 'bytes 3-5/6'}, [b'def']),
        ]
        with (
            patch('manager.kernel_manager.DOWNLOAD_SEGMENT_BYTES', 3),
            patch(
                'manager.kernel_manager.open_download_response', side_effect=responses
            ) as open_url,
            patch('manager.kernel_manager.time.sleep'),
            patch.dict(os.environ, R0_KERNEL_DOWNLOAD_TRANSPORT=''),
        ):
            count, digest = self.manager._download_to_part('job', self.release, self.part)
        expected = ['python', 'python', 'winhttp', 'winhttp'] if os.name == 'nt' else ['python'] * 4
        self.assertEqual([call.kwargs['transport'] for call in open_url.call_args_list], expected)
        self.assertEqual(digest, hashlib.sha256(b'abcdef').hexdigest())

    def test_certificate_failure_never_retries_or_switches_transport(self):
        from urllib.error import URLError

        for error in (
            ssl.SSLCertVerificationError('untrusted CA'),
            URLError(ssl.SSLCertVerificationError('hostname mismatch')),
        ):
            with (
                self.subTest(error=error),
                patch(
                    'manager.kernel_manager.open_download_response', side_effect=error
                ) as open_url,
                patch('manager.kernel_manager.time.sleep') as sleep,
            ):
                with self.assertRaisesRegex(ValueError, '证书校验失败'):
                    self.manager._download_to_part('job', self.release, self.part)
                self.assertEqual(open_url.call_count, 1)
                sleep.assert_not_called()

    def test_overall_deadline_stops_even_successful_segments(self):
        from manager.kernel_transport import DownloadDeadlineExceeded

        clock = [0]

        def open_url(req, **_):
            start = int(req.get_header('Range').split('=')[1].split('-')[0])
            response = self.Response(
                206, {'Content-Range': f'bytes {start}-{start + 1}/6'}, [b'xx']
            )
            original_read = response.read

            def read(size):
                clock[0] += 1
                return original_read(size)

            response.read = read
            return response

        with (
            patch('manager.kernel_manager.DOWNLOAD_SEGMENT_BYTES', 2),
            patch('manager.kernel_manager.DOWNLOAD_DEADLINE_SECONDS', 2),
            patch('manager.kernel_manager.time.monotonic', side_effect=lambda: clock[0]),
            patch(
                'manager.kernel_manager.open_download_response', side_effect=open_url
            ) as open_url,
        ):
            with self.assertRaises(DownloadDeadlineExceeded):
                self.manager._download_to_part('job', self.release, self.part)
        self.assertEqual(open_url.call_count, 2)
        self.assertEqual(self.part.read_bytes(), b'xx')

    def test_deadline_stops_backoff_without_extra_attempt(self):
        from manager.kernel_transport import DownloadDeadlineExceeded

        clock = [0]
        with (
            patch('manager.kernel_manager.DOWNLOAD_DEADLINE_SECONDS', 0.5),
            patch('manager.kernel_manager.time.monotonic', side_effect=lambda: clock[0]),
            patch(
                'manager.kernel_manager.time.sleep',
                side_effect=lambda delay: clock.__setitem__(0, clock[0] + delay),
            ),
            patch(
                'manager.kernel_manager.open_download_response', side_effect=OSError('timeout')
            ) as open_url,
        ):
            with self.assertRaises(DownloadDeadlineExceeded):
                self.manager._download_to_part('job', self.release, self.part)
        self.assertEqual(open_url.call_count, 1)

    def test_invalid_segment_headers_never_write_or_retry(self):
        from email.message import Message

        duplicate = Message()
        duplicate.add_header('Content-Length', '3')
        duplicate.add_header('Content-Length', '6')
        for headers in (
            {'Content-Range': 'bytes 0-5/6'},
            {'Content-Range': 'bytes 1-2/6'},
            {'Content-Range': 'bytes 0-2/7'},
            {'Content-Range': 'bytes 0-2/6', 'Content-Length': '6'},
            {'Content-Range': 'bytes 0-2/6', 'Content-Encoding': 'gzip'},
            duplicate,
        ):
            with (
                self.subTest(headers=headers),
                patch('manager.kernel_manager.DOWNLOAD_SEGMENT_BYTES', 3),
                patch(
                    'manager.kernel_manager.open_download_response',
                    return_value=self.Response(206, headers, [b'bad']),
                ) as open_url,
            ):
                with self.assertRaises(ValueError):
                    self.manager._download_to_part('job', self.release, self.part)
                self.assertEqual(self.part.stat().st_size, 0)
                self.assertEqual(open_url.call_count, 1)

    def test_repeated_ignored_range_is_bounded(self):
        responses = [
            self.Response(200, {'Content-Length': '6'}, [b'abc', OSError('cut')]) for _ in range(3)
        ]
        with (
            patch(
                'manager.kernel_manager.open_download_response', side_effect=responses
            ) as open_url,
            patch('manager.kernel_manager.time.sleep'),
        ):
            with self.assertRaisesRegex(ValueError, '反复忽略断点'):
                self.manager._download_to_part('job', self.release, self.part)
        self.assertEqual(open_url.call_count, 3)
        self.assertEqual(self.part.read_bytes(), b'abc')

    def test_complete_part_needs_no_network(self):
        self.part.write_bytes(b'abcdef')
        with patch('manager.kernel_manager.open_download_response') as open_url:
            count, digest = self.manager._download_to_part('job', self.release, self.part)
        open_url.assert_not_called()
        self.assertEqual(digest, hashlib.sha256(b'abcdef').hexdigest())


def make_tar_package(members, mode=0o644):
    """Build a gzip compressed tar package from ``(name, payload)`` pairs."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w:gz') as archive:
        for name, payload in members:
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            info.mode = mode
            archive.addfile(info, io.BytesIO(payload))
    return buffer.getvalue()


def make_ar_member(name, payload):
    """Return the bytes of one member of a Unix ar archive."""
    header = (
        name.ljust(16)
        + '0'.ljust(12)
        + '0'.ljust(6)
        + '0'.ljust(6)
        + '100644'.ljust(8)
        + str(len(payload)).ljust(10)
        + '`\n'
    ).encode('utf-8')
    block = header + payload
    if len(payload) % 2:
        # Every member of an ar archive is padded to an even length.
        block += b'\n'
    return block


def make_deb_package(members, links=()):
    """Build a Debian package from ``(name, payload)`` pairs.

    A Debian package is an ar archive whose payload member holds a tar
    archive of its own, so the package is built the same way a real one is.
    """
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode='w:gz') as archive:
        for name, data in members:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755
            archive.addfile(info, io.BytesIO(data))
        for name, target in links:
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            archive.addfile(info)
    control = make_tar_package([('control', b'Package: chromium-browser\n')])
    buffer = io.BytesIO()
    buffer.write(b'!<arch>\n')
    buffer.write(make_ar_member('debian-binary', b'2.0\n'))
    buffer.write(make_ar_member('control.tar.gz', control))
    buffer.write(make_ar_member('data.tar.gz', payload.getvalue()))
    return buffer.getvalue()


class DebKernelPackageTests(unittest.TestCase):
    """The Linux kernels are also published as Debian packages."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='r0-kernel-deb-')
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)

    def _write(self, name, data):
        path = self.base / name
        path.write_bytes(data)
        return path

    def test_archive_kind_recognizes_a_deb_package(self):
        self.assertEqual(
            archive_kind('chromium-browser-unstable_154.0.8033.0-1_amd64.deb'), 'deb'
        )
        self.assertEqual(archive_kind('kernel.DEB'), 'deb')

    def test_deb_package_is_extracted(self):
        archive = self._write(
            'kernel.deb',
            make_deb_package(
                [
                    ('opt/chromium.org/chromium-unstable/chrome', b'browser'),
                    ('opt/chromium.org/chromium-unstable/icudtl.dat', b'data'),
                ]
            ),
        )
        destination = self.base / 'out'
        destination.mkdir()
        count, total = KernelManager._safe_extract(archive, destination, 'deb')
        self.assertEqual(count, 2)
        self.assertEqual(total, len(b'browser') + len(b'data'))
        binary = destination / 'opt' / 'chromium.org' / 'chromium-unstable' / 'chrome'
        self.assertEqual(binary.read_bytes(), b'browser')

    def test_deb_package_reports_its_unpacked_size(self):
        archive = self._write(
            'kernel.deb',
            make_deb_package([('opt/chromium.org/chromium-unstable/chrome', b'browser')]),
        )
        self.assertEqual(KernelManager._inspect_archive(archive, 'deb'), len(b'browser'))

    def test_deb_package_rejects_a_path_escape(self):
        archive = self._write(
            'kernel.deb', make_deb_package([('../escape.txt', b'nope')])
        )
        with self.assertRaisesRegex(ValueError, '不安全路径'):
            KernelManager._safe_extract(archive, self.base / 'out', 'deb')

    def test_a_file_that_is_not_a_deb_is_rejected(self):
        archive = self._write('kernel.deb', b'not an ar archive at all')
        with self.assertRaisesRegex(ValueError, '不是有效的 deb 文件'):
            KernelManager._safe_extract(archive, self.base / 'out', 'deb')

    def test_a_deb_without_a_payload_is_rejected(self):
        buffer = io.BytesIO()
        buffer.write(b'!<arch>\n')
        buffer.write(make_ar_member('debian-binary', b'2.0\n'))
        archive = self._write('kernel.deb', buffer.getvalue())
        with self.assertRaisesRegex(ValueError, '没有数据成员'):
            KernelManager._safe_extract(archive, self.base / 'out', 'deb')

    @unittest.skipIf(os.name == 'nt', 'symbolic links are rejected on Windows')
    def test_deb_package_drops_links_to_system_paths(self):
        archive = self._write(
            'kernel.deb',
            make_deb_package(
                [('opt/chromium.org/chromium-unstable/chrome', b'browser')],
                links=[
                    (
                        'usr/bin/chromium-browser-unstable',
                        '/opt/chromium.org/chromium-unstable/chrome',
                    ),
                ],
            ),
        )
        destination = self.base / 'out'
        destination.mkdir()
        KernelManager._safe_extract(archive, destination, 'deb')
        link = destination / 'usr' / 'bin' / 'chromium-browser-unstable'
        self.assertFalse(link.exists())
        self.assertFalse(link.is_symlink())

    @unittest.skipIf(os.name == 'nt', 'the executable bit only exists on POSIX')
    def test_deb_package_keeps_the_executable_bit(self):
        archive = self._write(
            'kernel.deb',
            make_deb_package([('opt/chromium.org/chromium-unstable/chrome', b'browser')]),
        )
        destination = self.base / 'out'
        destination.mkdir()
        KernelManager._safe_extract(archive, destination, 'deb')
        binary = destination / 'opt' / 'chromium.org' / 'chromium-unstable' / 'chrome'
        self.assertTrue(os.access(binary, os.X_OK))

    @unittest.skipIf(os.name == 'nt', 'the Linux layout is only used on Linux')
    def test_the_linux_layout_finds_the_browser_of_a_deb_package(self):
        from manager.platform_compat import IS_LINUX

        if not IS_LINUX:
            self.skipTest('the Linux layout is only used on Linux')
        archive = self._write(
            'kernel.deb',
            make_deb_package([('opt/chromium.org/chromium-unstable/chrome', b'browser')]),
        )
        destination = self.base / 'out'
        destination.mkdir()
        KernelManager._safe_extract(archive, destination, 'deb')
        executable = KernelManager._find_executable(destination)
        self.assertEqual(
            executable.parent.name, 'chromium-unstable'
        )
        self.assertEqual(executable.name, 'chrome')


class TarKernelPackageTests(unittest.TestCase):
    """The Linux kernels are published as tar archives, not as ZIP files."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='r0-kernel-tar-')
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)

    def test_archive_kind_recognizes_both_containers(self):
        self.assertEqual(archive_kind('R0Browser-154.0.8033.0-linux-x64.tar.gz'), 'tar')
        self.assertEqual(archive_kind('kernel.tgz'), 'tar')
        self.assertEqual(archive_kind('kernel.tar.bz2'), 'tar')
        self.assertEqual(archive_kind('Chrome154.0.8033.0.zip'), 'zip')
        self.assertEqual(archive_kind('kernel.rar'), '')
        self.assertEqual(archive_kind(''), '')

    def test_tar_package_is_extracted_with_the_stored_layout(self):
        package = make_tar_package(
            [('chrome-linux/chrome', b'browser'), ('chrome-linux/icudtl.dat', b'data')]
        )
        archive = self.base / 'kernel.tar.gz'
        archive.write_bytes(package)
        destination = self.base / 'out'
        destination.mkdir()
        count, total = KernelManager._safe_extract(archive, destination, 'tar')
        self.assertEqual(count, 2)
        self.assertEqual(total, len(b'browser') + len(b'data'))
        self.assertEqual((destination / 'chrome-linux' / 'chrome').read_bytes(), b'browser')

    def test_tar_package_size_is_inspected_without_extracting(self):
        package = make_tar_package([('chrome-linux/chrome', b'browser')])
        archive = self.base / 'kernel.tar.gz'
        archive.write_bytes(package)
        self.assertEqual(KernelManager._inspect_archive(archive, 'tar'), len(b'browser'))

    def test_tar_package_rejects_a_path_escape(self):
        package = make_tar_package([('../escape.txt', b'nope')])
        archive = self.base / 'kernel.tar.gz'
        archive.write_bytes(package)
        with self.assertRaisesRegex(ValueError, '不安全路径'):
            KernelManager._safe_extract(archive, self.base / 'out', 'tar')

    def test_tar_package_rejects_an_absolute_path(self):
        package = make_tar_package([('/etc/passwd', b'nope')])
        archive = self.base / 'kernel.tar.gz'
        archive.write_bytes(package)
        with self.assertRaisesRegex(ValueError, '不安全路径'):
            KernelManager._safe_extract(archive, self.base / 'out', 'tar')

    @unittest.skipIf(os.name == 'nt', 'symbolic links are rejected on Windows')
    def test_tar_package_rejects_a_symlink_escape(self):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode='w:gz') as archive:
            info = tarfile.TarInfo('chrome-linux/link')
            info.type = tarfile.SYMTYPE
            info.linkname = '../../../../etc/passwd'
            archive.addfile(info)
        archive_path = self.base / 'kernel.tar.gz'
        archive_path.write_bytes(buffer.getvalue())
        with self.assertRaisesRegex(ValueError, '越界的符号链接'):
            KernelManager._safe_extract(archive_path, self.base / 'out', 'tar')

    @unittest.skipIf(os.name == 'nt', 'the executable bit only exists on POSIX')
    def test_tar_package_keeps_the_executable_bit(self):
        package = make_tar_package([('chrome-linux/chrome', b'browser')], mode=0o755)
        archive = self.base / 'kernel.tar.gz'
        archive.write_bytes(package)
        destination = self.base / 'out'
        destination.mkdir()
        KernelManager._safe_extract(archive, destination, 'tar')
        binary = destination / 'chrome-linux' / 'chrome'
        self.assertTrue(os.access(binary, os.X_OK))

    def test_linux_executable_is_found_in_the_chrome_linux_folder(self):
        destination = self.base / 'out'
        (destination / 'chrome-linux').mkdir(parents=True)
        (destination / 'chrome-linux' / 'chrome').write_bytes(b'browser')
        with (
            patch('manager.kernel_manager.IS_WINDOWS', False),
            patch('manager.kernel_manager.IS_LINUX', True),
        ):
            executable = KernelManager._find_executable(destination)
        self.assertEqual(executable.name, 'chrome')
        self.assertEqual(executable.parent.name, 'chrome-linux')

    def test_linux_version_is_read_from_the_embedded_product_token(self):
        binary = self.base / 'chrome'
        binary.write_bytes(b'\x00' * 64 + b'Chrome/154.0.8033.0' + b'\x00' * 64)
        self.assertEqual(_linux_kernel_version(binary), '154.0.8033.0')

    def test_linux_version_prefers_a_version_file_next_to_the_binary(self):
        binary = self.base / 'chrome'
        binary.write_bytes(b'Chrome/153.0.8010.0')
        (self.base / 'VERSION').write_text('154.0.8033.0', encoding='utf-8')
        self.assertEqual(_linux_kernel_version(binary), '154.0.8033.0')

    def test_tar_release_is_accepted_by_the_download_gate(self):
        cloud = FakeCloud()
        release = dict(cloud.releases()[0])
        release['filename'] = f'R0Browser-{VERSION}-linux-x64.tar.gz'
        cloud.releases = lambda: [release]
        manager = KernelManager(
            self.base / 'data',
            cloud,
            self.base / 'browser',
            VERSION,
            version_reader=lambda _: VERSION,
            auto_download=False,
        )
        with patch.object(KernelManager, '_download'):
            job = manager.start_download(release['id'])
        self.assertEqual(job['filename'], release['filename'])
        self.assertEqual(job['status'], 'queued')

    def test_unsupported_release_is_rejected_by_the_download_gate(self):
        cloud = FakeCloud()
        release = dict(cloud.releases()[0])
        release['filename'] = f'R0Browser-{VERSION}-linux-x64.rar'
        cloud.releases = lambda: [release]
        manager = KernelManager(
            self.base / 'data',
            cloud,
            self.base / 'browser',
            VERSION,
            version_reader=lambda _: VERSION,
            auto_download=False,
        )
        with self.assertRaisesRegex(ValueError, '只支持 ZIP.*tar.gz'):
            manager.start_download(release['id'])


class KernelSignatureTests(unittest.TestCase):
    """A kernel package is installed only when its release record is signed.

    The hash of the package comes from the release API, so a compromised API or
    CDN can serve a package together with the hash of that package. The
    detached signature is what makes the record trustworthy.
    """

    SEED = bytes(range(32))

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='r0-kernel-signature-')
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        if IS_MACOS:
            # A macOS kernel is an application bundle whose resources live in
            # the Chromium framework, so the package is built the way the other
            # macOS fixtures of this file are built.
            self.archive = make_macos_archive()
        else:
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
                archive.writestr('Chrome-Bin/chrome.exe', b'test-browser')
                for name in CORE_FILES:
                    archive.writestr('Chrome-Bin/' + name, b'test-resource')
                archive.writestr('Chrome-Bin/locales/en-US.pak', b'language')
            self.archive = buffer.getvalue()
        self.release = FakeCloud().releases()[0]
        self.release.update(
            size_bytes=len(self.archive), sha256=hashlib.sha256(self.archive).hexdigest()
        )
        self.public_key = public_key_from_seed(self.SEED)
        self.key_id = key_id_for_public_key(self.public_key)
        self.encoded_key = base64.b64encode(public_key_to_der(self.public_key)).decode('ascii')
        self.key_environment = {KEYS_ENV: json.dumps({self.key_id: self.encoded_key})}

    def sign(self, release):
        return sign_release(release, base64.b64encode(self.SEED).decode('ascii'))

    def new_manager(self, release=None, **kwargs):
        cloud = FakeCloud()
        cloud.releases = lambda: [release if release is not None else self.release]
        manager = KernelManager(
            self.base / 'data',
            cloud,
            self.base / 'browser',
            VERSION,
            version_reader=lambda _: VERSION,
            auto_download=False,
            **kwargs,
        )
        manager.cloud = cloud
        return manager

    def download(self, manager, release, name='signature-job'):
        manager.jobs[name] = dict(
            id=name,
            asset_id=ASSET_ID,
            version=release['version'],
            status='queued',
            downloaded=0,
            progress=0,
            error='',
            created_at=1,
        )
        manager.auto_download_job_id = name

        def fake_transfer(_job, _release, part):
            part.write_bytes(self.archive)
            return len(self.archive), hashlib.sha256(self.archive).hexdigest()

        with patch.object(manager, '_download_to_part', side_effect=fake_transfer):
            manager._download(name, release)
        return manager.jobs[name]

    def test_a_signed_release_is_installed(self):
        release = {**self.release, **self.sign(self.release)}
        manager = self.new_manager(release)
        with patch.dict(os.environ, self.key_environment):
            job = self.download(manager, release)
        self.assertEqual(job['status'], 'completed')
        self.assertTrue(manager._kernel_available(VERSION))
        self.assertIn('kernel_signature_verified', manager.log_path.read_text(encoding='utf-8'))

    def test_an_unknown_signing_key_aborts_before_anything_is_extracted(self):
        release = {**self.release, **self.sign(self.release)}
        release['signing_key_id'] = 'a-key-the-manager-does-not-know'
        manager = self.new_manager(release)
        with patch.dict(os.environ, self.key_environment):
            with patch.object(KernelManager, '_safe_extract') as extract:
                job = self.download(manager, release)
        extract.assert_not_called()
        self.assertEqual(job['status'], 'failed')
        self.assertIn('未知的签名密钥', job['error'])
        self.assertFalse(manager._version_directory(VERSION).exists())

    def test_a_tampered_release_record_aborts_before_anything_is_extracted(self):
        signed = {**self.release, **self.sign(self.release)}
        release = {**signed, 'sha256': 'cd' * 32}
        manager = self.new_manager(release)
        with patch.dict(os.environ, self.key_environment):
            with patch.object(KernelManager, '_safe_extract') as extract:
                job = self.download(manager, release)
        extract.assert_not_called()
        self.assertEqual(job['status'], 'failed')
        self.assertIn('签名校验失败', job['error'])
        self.assertFalse(manager._version_directory(VERSION).exists())

    def test_the_require_policy_refuses_an_unsigned_release(self):
        manager = self.new_manager(signature_policy='require')
        job = self.download(manager, self.release)
        self.assertEqual(job['status'], 'failed')
        self.assertIn('缺少签名', job['error'])
        self.assertFalse(manager._version_directory(VERSION).exists())

    def test_the_default_policy_installs_an_unsigned_release_with_a_warning(self):
        manager = self.new_manager()
        job = self.download(manager, self.release)
        self.assertEqual(job['status'], 'completed')
        self.assertIn('kernel_signature_absent', manager.log_path.read_text(encoding='utf-8'))

    def test_an_unknown_policy_refuses_the_install(self):
        manager = self.new_manager(signature_policy='maybe')
        job = self.download(manager, self.release)
        self.assertEqual(job['status'], 'failed')
        self.assertIn('未知的内核签名策略', job['error'])

    def test_an_unreachable_release_service_launches_the_newest_installed_kernel(self):
        manager = self.new_manager()
        self.assertEqual(self.download(manager, self.release)['status'], 'completed')
        self.assertTrue(manager._kernel_available(VERSION))

        def unreachable():
            raise ValueError('无法连接云端服务，请检查网络后重试')

        manager.cloud.releases = unreachable
        kernel = manager.resolve('155.0.0.0')
        self.assertEqual(kernel['version'], VERSION)
        self.assertIn('kernel_resolve_fallback', manager.log_path.read_text(encoding='utf-8'))

    def test_a_server_error_launches_the_newest_installed_kernel(self):
        manager = self.new_manager()
        self.assertEqual(self.download(manager, self.release)['status'], 'completed')

        def server_error():
            failure = ValueError('云端请求失败')
            failure.status = 503
            raise failure

        manager.cloud.releases = server_error
        self.assertEqual(manager.resolve('155.0.0.0')['version'], VERSION)

    def test_a_verification_failure_never_falls_back_to_an_installed_kernel(self):
        manager = self.new_manager()
        self.assertEqual(self.download(manager, self.release)['status'], 'completed')
        self.assertTrue(manager._kernel_available(VERSION))

        newer = {**self.release, 'version': '155.0.0.0'}
        newer.update(self.sign(newer))
        newer['signing_key_id'] = 'a-key-the-manager-does-not-know'
        manager.cloud.releases = lambda: [newer]
        with self.assertRaises(KernelSignatureError):
            manager.resolve('155.0.0.0')
        self.assertTrue(manager._kernel_available(VERSION))

    def test_a_transient_failure_without_an_installed_kernel_still_fails(self):
        manager = self.new_manager()

        def unreachable():
            raise ValueError('无法连接云端服务，请检查网络后重试')

        manager.cloud.releases = unreachable
        with self.assertRaises(ValueError):
            manager.resolve('155.0.0.0')

    def test_an_earlier_job_decides_whether_an_installed_kernel_is_used(self):
        manager = self.new_manager()
        self.assertEqual(self.download(manager, self.release)['status'], 'completed')
        self.assertTrue(manager._kernel_available(VERSION))
        manager.jobs['failed-job'] = dict(
            id='failed-job',
            asset_id=ASSET_ID,
            version='155.0.0.0',
            status='failed',
            downloaded=0,
            progress=0,
            error='网络中断',
            created_at=2,
        )

        manager.jobs['failed-job']['transient'] = True
        self.assertEqual(manager.resolve('155.0.0.0')['version'], VERSION)

        manager.jobs['failed-job']['transient'] = False
        with self.assertRaises(ValueError):
            manager.resolve('155.0.0.0')


class KernelQuarantineTests(unittest.TestCase):
    """The quarantine attribute of a macOS package keeps the browser from starting."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='r0-kernel-quarantine-')
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.manager = KernelManager(
            self.base / 'data',
            FakeCloud(),
            self.base / 'browser',
            VERSION,
            version_reader=lambda _: VERSION,
            auto_download=False,
        )

    def test_nothing_is_done_on_the_other_platforms(self):
        with patch('manager.kernel_manager.IS_MACOS', False):
            with patch('manager.kernel_manager.subprocess.run') as run:
                self.assertFalse(self.manager._clear_quarantine(self.base, 'job'))
            run.assert_not_called()

    def test_the_quarantine_attribute_is_cleared_on_macos(self):
        finished = subprocess.CompletedProcess(args=[], returncode=0, stdout='', stderr='')
        with patch('manager.kernel_manager.IS_MACOS', True):
            with patch('manager.kernel_manager.subprocess.run', return_value=finished) as run:
                self.assertTrue(self.manager._clear_quarantine(self.base, 'job'))
        self.assertEqual(run.call_args.args[0], ['xattr', '-cr', str(self.base)])

    def test_a_failing_xattr_is_reported_without_stopping_the_install(self):
        failed = subprocess.CompletedProcess(args=[], returncode=1, stdout='', stderr='no xattr')
        with patch('manager.kernel_manager.IS_MACOS', True):
            with patch('manager.kernel_manager.subprocess.run', return_value=failed):
                self.assertFalse(self.manager._clear_quarantine(self.base, 'job'))
        self.assertIn(
            'kernel_quarantine_removal_failed', self.manager.log_path.read_text(encoding='utf-8')
        )


if __name__ == '__main__':
    unittest.main()
