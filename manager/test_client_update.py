"""Client updater regression tests. No cloud account, real install or UAC prompt."""

import ast
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import shutil
import subprocess
import sys
import time
import unittest
from http.server import BaseHTTPRequestHandler
from unittest.mock import Mock, patch

from manager.client_update import ClientUpdater, select_release, version_key

ASSET = '11111111-2222-3333-4444-555555555555'
ORIGIN = 'https://api.r0browser.com'
PAYLOAD = b'fixture exe contents'


def release(**overrides):
    return (
        dict(
            id=ASSET,
            kind='client',
            platform='windows-x64',
            channel='stable',
            source='software',
            published=True,
            recommended=True,
            version='0.1.3',
            filename='R0Browser-Setup-0.1.3-x64.exe',
            notes='test release',
            size_bytes=len(PAYLOAD),
            sha256=hashlib.sha256(PAYLOAD).hexdigest(),
            url=f'{ORIGIN}/api/v1/public/software/assets/{ASSET}/download',
        )
        | overrides
    )


class ClientUpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='r0-client-update-test-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cloud = Mock(origin=ORIGIN, lock=threading.RLock())
        self.cloud.releases.return_value = [release()]
        self.updater = ClientUpdater(
            self.root,
            self.cloud,
            '0.1.2',
            self.root / 'app/R0Browser.exe',
            Path(__file__).with_name('apply-client-update.ps1'),
            packaged=True,
            version_reader=lambda _: '0.1.3.0',
        )

    def complete_download(self):
        def download(adapter, job_id, row, part):
            part.write_bytes(PAYLOAD)
            return len(PAYLOAD), hashlib.sha256(PAYLOAD).hexdigest()

        with patch('manager.client_update._DownloadAdapter.download', download):
            self.updater.start_download(ASSET)
            self.updater.thread.join(5)
        self.assertEqual(self.updater.state()['job']['status'], 'ready')

    def test_numeric_version_order_and_optional_windows_revision(self):
        self.assertGreater(version_key('0.1.10'), version_key('0.1.9'))
        self.assertEqual(version_key('0.1.4'), version_key('0.1.4.0'))
        self.assertLess(version_key('0.1.4'), version_key('0.1.4.1'))
        self.assertLess(version_key('0.1.4.1'), version_key('0.1.5'))
        for value in ('0.1', '0.1.2-beta', '0.01.2', '-1.0.0', '1.2.3.4.5', '65536.0.0', '0.1.4.65536', None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                version_key(value)

    def test_only_newer_recommended_stable_exe_is_selected(self):
        self.assertEqual(select_release([release()], '0.1.2', ORIGIN)['version'], '0.1.3')
        for changes in (
            {'version': '0.1.2'},
            {'version': '0.1.1'},
            {'recommended': False},
            {'channel': 'beta'},
            {'kind': 'kernel'},
            {'source': 'legacy'},
            {'published': False},
            {'platform': 'macos-arm64'},
        ):
            with self.subTest(changes=changes):
                self.assertIsNone(select_release([release(**changes)], '0.1.2', ORIGIN))

    def test_rejects_missing_metadata_and_untrusted_downloads(self):
        for changes in (
            {'sha256': ''},
            {'size_bytes': 0},
            {'size_bytes': True},
            {'size_bytes': 3 * 1024**3},
            {'filename': '../update.exe'},
            {'filename': 'update.msi'},
            {'id': '../../escape'},
            {'url': 'https://example.invalid/update.exe'},
            {'url': release()['url'] + '?token=x'},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                select_release([release(**changes)], '0.1.2', ORIGIN)
        with self.assertRaises(ValueError):
            select_release([release()], '0.1.2', 'http://api.r0browser.com')

    def test_caches_verified_package_and_does_not_redownload(self):
        self.complete_download()
        with patch('manager.client_update._DownloadAdapter.download') as download:
            self.updater.start_download(ASSET)
            self.updater.thread.join(5)
        download.assert_not_called()
        self.assertEqual(self.updater.state()['job']['status'], 'ready')

    def test_hash_failure_never_becomes_installable_and_discards_bad_partial(self):
        with patch(
            'manager.client_update._DownloadAdapter.download', return_value=(len(PAYLOAD), 'b' * 64)
        ):
            self.updater.start_download(ASSET)
            self.updater.thread.join(5)
        self.assertEqual(self.updater.state()['job']['status'], 'failed')
        self.assertFalse(list(self.updater.root.glob('*.exe')))
        self.assertFalse(list(self.updater.root.glob('*.part')))

    def test_file_version_mismatch_is_rejected(self):
        self.updater.version_reader = lambda _: '0.1.2.0'

        def download(adapter, job_id, row, part):
            part.write_bytes(PAYLOAD)
            return len(PAYLOAD), row['sha256']

        with patch('manager.client_update._DownloadAdapter.download', download):
            self.updater.start_download(ASSET)
            self.updater.thread.join(5)
        self.assertEqual(self.updater.state()['job']['status'], 'failed')
        self.assertFalse(list(self.updater.root.glob('*.exe')))

    def test_download_in_progress_is_reused_and_blocks_shutdown(self):
        gate = threading.Event()

        def download(adapter, job_id, row, part):
            gate.wait(5)
            part.write_bytes(PAYLOAD)
            return len(PAYLOAD), row['sha256']

        with patch('manager.client_update._DownloadAdapter.download', download):
            first = self.updater.start_download(ASSET)
            try:
                self.assertEqual(
                    first['job']['id'], self.updater.start_download(ASSET)['job']['id']
                )
                with self.assertRaises(ValueError):
                    self.updater.prepare_shutdown()
            finally:
                gate.set()
                self.updater.thread.join(5)
        self.updater.prepare_shutdown()
        with self.assertRaises(ValueError):
            self.updater.start_download(ASSET)

    def test_install_revalidates_withdrawn_release_and_tampered_file(self):
        self.complete_download()
        job = self.updater.state()['job']['id']
        with patch('manager.client_update.subprocess.Popen') as spawn:
            self.cloud.releases.return_value = []
            with self.assertRaises(ValueError):
                self.updater.launch_install(job, 19740)
            self.cloud.releases.return_value = [release()]
            self.updater.downloaded_path.write_bytes(b'tampered')
            with self.assertRaises(ValueError):
                self.updater.launch_install(job, 19740)
            spawn.assert_not_called()

    def test_helper_handoff_uses_verified_paths_and_waits_for_ready(self):
        self.complete_download()

        def spawn(command, **kwargs):
            script = Path(command[-1])
            config = json.loads((script.parent / 'request.json').read_text())
            self.assertEqual(config['sha256'], release()['sha256'])
            self.assertEqual(config['installer'], str(self.updater.downloaded_path.resolve()))
            self.assertEqual(config['parent_pid'], os.getpid())
            self.assertEqual(config['port'], 19740)
            self.assertTrue(script.is_file())
            (script.parent / 'ready').touch()
            return Mock(poll=lambda: None)

        with patch('manager.client_update.subprocess.Popen', side_effect=spawn):
            state = self.updater.launch_install(self.updater.state()['job']['id'], 19740)
        self.assertEqual(state['job']['status'], 'installing')
        self.assertTrue(self.updater.stopping)

    def test_helper_failure_does_not_mark_manager_as_stopping(self):
        self.complete_download()
        with patch('manager.client_update.subprocess.Popen', return_value=Mock(poll=lambda: 1)):
            with self.assertRaises(ValueError):
                self.updater.launch_install(self.updater.state()['job']['id'], 19740)
        self.assertFalse(self.updater.stopping)
        self.assertEqual(self.updater.state()['job']['status'], 'ready')

    def test_source_mode_never_launches_installer(self):
        self.updater.packaged = False
        with patch('manager.client_update.subprocess.Popen') as spawn:
            with self.assertRaises(ValueError):
                self.updater.launch_install('anything', 19740)
            spawn.assert_not_called()

    def test_the_reason_of_a_blocked_install_is_told_apart(self):
        # A source checkout has no installer, and only the Windows client
        # knows how to replace itself in place.
        self.updater.packaged = False
        self.assertIn('源码运行模式', self.updater.state()['install_note'])
        self.updater.packaged = True
        with patch('manager.client_update.os.name', 'posix'):
            note = self.updater.state()['install_note']
        self.assertNotIn('源码运行模式', note)
        self.assertIn('当前系统不支持覆盖安装', note)
        with patch('manager.client_update.os.name', 'nt'):
            self.assertEqual('', self.updater.state()['install_note'])

    def test_the_note_is_empty_where_the_install_works(self):
        with patch('manager.client_update.os.name', 'nt'):
            self.assertTrue(self.updater.state()['can_install'])
            self.assertEqual('', self.updater.state()['install_note'])

    def test_check_failure_clears_stale_offer(self):
        self.assertIsNotNone(self.updater.check()['release'])
        self.cloud.releases.side_effect = ValueError('offline')
        result = self.updater.check()
        self.assertIsNone(result['release'])
        self.assertEqual(result['error'], 'offline')

    def test_install_api_requires_token_and_idle_profiles_and_kernels(self):
        source = ast.parse(Path(__file__).with_name('server.py').read_text(encoding='utf-8-sig'))
        handler_ast = next(
            node
            for node in source.body
            if isinstance(node, ast.ClassDef) and node.name == 'Handler'
        )
        connection = Mock(__enter__=Mock(), __exit__=Mock(return_value=False))
        connection.__enter__.return_value = connection
        connection.execute.return_value.fetchone.return_value = [0]
        updater, kernels, factory = Mock(), Mock(), Mock()
        namespace = dict(
            BaseHTTPRequestHandler=BaseHTTPRequestHandler,
            json=json,
            hmac=hmac,
            CONTROL_TOKEN='fixture-token',
            SHUTTING_DOWN=False,
            db=lambda: connection,
            kernels=kernels,
            client_updater=updater,
            threading=Mock(Thread=factory),
        )
        exec(
            compile(ast.Module(body=[handler_ast], type_ignores=[]), '<update-handler>', 'exec'),
            namespace,
        )
        handler = object.__new__(namespace['Handler'])
        handler.path = '/api/client-update/install'
        handler.headers = {'Content-Type': 'application/json'}
        handler.trusted = lambda: True
        handler.reply = Mock()
        handler.server = Mock(server_port=19740)

        def request():
            handler.rfile = io.BytesIO(b'{}')
            handler._post()
            return handler.reply.call_args.args[1]

        self.assertEqual(request(), 403)
        handler.headers['r0-api-key'] = 'fixture-token'
        connection.execute.return_value.fetchone.return_value = [1]
        self.assertEqual(request(), 409)
        connection.execute.return_value.fetchone.return_value = [0]
        kernels.prepare_shutdown.side_effect = ValueError('kernel busy')
        self.assertEqual(request(), 400)
        updater.launch_install.assert_not_called()
        kernels.prepare_shutdown.side_effect = None
        updater.launch_install.side_effect = ValueError('helper failed')
        self.assertEqual(request(), 400)
        self.assertFalse(kernels.shutting_down)
        self.assertFalse(namespace['SHUTTING_DOWN'])
        updater.launch_install.side_effect = None
        self.assertEqual(request(), 202)
        self.assertTrue(namespace['SHUTTING_DOWN'])
        factory.return_value.start.assert_called_once()

    @unittest.skipUnless(os.name == 'nt', 'Windows update helper')
    def test_real_helper_verifies_exe_then_cancels_without_installing(self):
        configured = os.getenv('R0_TEST_WINDOWS_INSTALLER')
        default = (
            Path(__file__).resolve().parent.parent
            / 'artifacts/installer/R0Browser-Setup-0.1.2-x64.exe'
        )
        artifact = Path(configured) if configured else default
        if not configured and not artifact.exists():
            self.skipTest('Build an installer first')
        from manager.kernel_manager import KernelManager, windows_file_version

        sha = KernelManager._sha256_file(artifact)
        cache = self.root / 'cache'
        run = cache / 'helper-fixture'
        run.mkdir(parents=True)
        installer = cache / (sha + '.exe')
        shutil.copyfile(artifact, installer)
        script = run / 'apply-update.ps1'
        shutil.copyfile(self.updater.helper, script)
        parent = subprocess.Popen(
            [sys.executable, '-c', 'import time; time.sleep(30)'],
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        helper = None
        try:
            (self.root / 'absent').mkdir()
            config = dict(
                parent_pid=parent.pid,
                installer=str(installer),
                sha256=sha,
                size=installer.stat().st_size,
                version=windows_file_version(installer),
                executable=str(self.root / 'absent/R0Browser.exe'),
                port=19740,
            )
            (run / 'request.json').write_text(json.dumps(config), encoding='utf-8')
            shell = (
                Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
            )
            helper = subprocess.Popen(
                [
                    str(shell),
                    '-NoProfile',
                    '-NonInteractive',
                    '-ExecutionPolicy',
                    'Bypass',
                    '-File',
                    str(script),
                ],
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            deadline = time.monotonic() + 15
            while (
                not (run / 'ready').exists()
                and helper.poll() is None
                and time.monotonic() < deadline
            ):
                time.sleep(0.05)
            self.assertTrue(
                (run / 'ready').exists(),
                (run / 'result.json').read_text(encoding='utf-8-sig')
                if (run / 'result.json').exists()
                else 'no readiness marker',
            )
            (run / 'cancel').touch()
            parent.terminate()
            parent.wait(timeout=5)
            helper.wait(timeout=10)
            result = json.loads((run / 'result.json').read_text(encoding='utf-8-sig'))
            self.assertFalse(result['ok'])
            self.assertIn('cancelled', result['message'])
        finally:
            if parent.poll() is None:
                parent.terminate()
            parent.wait(timeout=5)
            if helper is not None:
                if helper.poll() is None:
                    helper.terminate()
                helper.wait(timeout=5)


if __name__ == '__main__':
    unittest.main()
