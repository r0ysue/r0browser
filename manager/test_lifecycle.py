import ast
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import time
import traceback
import unittest
from unittest.mock import Mock, patch
from http.server import BaseHTTPRequestHandler

from manager.lifecycle import validate_peer, installation_check, recover_interrupted_upgrade
from manager.kernel_manager import KernelManager
from manager.platform_compat import crash_dump_roots
from manager.test_kernel_manager import FakeCloud, VERSION, ASSET_ID


class LifecycleTests(unittest.TestCase):
    def test_browser_args_enable_native_chromium_diagnostics(self):
        source = ast.parse(Path(__file__).with_name('server.py').read_text(encoding='utf-8-sig'))
        selected = [
            node
            for node in source.body
            if isinstance(node, ast.FunctionDef)
            and node.name in {'browser_args', 'kernel_api_key_env'}
        ]

        def namespace(api_key):
            scope = {'API_KEY': api_key}
            exec(
                compile(ast.Module(body=selected, type_ignores=[]), '<browser-args-test>', 'exec'),
                scope,
            )
            return scope

        args = namespace('fixture-api-key')['browser_args'](57906)
        self.assertIn('--remote-debugging-port=57906', args)
        self.assertIn('--enable-logging=stderr', args)
        self.assertIn('--log-level=0', args)
        self.assertIn('--v=1', args)
        # The key travels in the environment of the kernel, never in its argv.
        self.assertFalse([argument for argument in args if 'r0-api-key' in argument])
        self.assertEqual(
            namespace('fixture-api-key')['kernel_api_key_env']({})['R0_API_KEY'],
            'fixture-api-key',
        )
        self.assertNotIn(
            'R0_API_KEY', namespace('')['kernel_api_key_env']({'R0_API_KEY': 'inherited'})
        )

    def test_worker_failure_log_is_actionable_and_redacted(self):
        source = ast.parse(Path(__file__).with_name('server.py').read_text(encoding='utf-8-sig'))
        selected = [
            node
            for node in source.body
            if (
                isinstance(node, (ast.Assign, ast.AnnAssign))
                and any(
                    isinstance(target, ast.Name) and target.id.startswith('WORKER_')
                    for target in (
                        [node.target] if isinstance(node, ast.AnnAssign) else node.targets
                    )
                )
            )
            or (
                isinstance(node, ast.FunctionDef)
                and node.name
                in {
                    'worker_timestamp',
                    'redact_worker_diagnostic',
                    'sanitize_worker_diagnostic',
                    'append_worker_diagnostic',
                    'log_worker_failure',
                }
            )
        ]
        with tempfile.TemporaryDirectory() as directory:
            namespace = dict(
                re=re,
                os=os,
                sys=sys,
                time=time,
                traceback=traceback,
                json=json,
                Path=Path,
                DATA=Path(directory),
                API_KEY='fixture-api-key-secret',
            )
            exec(
                compile(ast.Module(body=selected, type_ignores=[]), '<worker-log-test>', 'exec'),
                namespace,
            )
            try:
                raise RuntimeError(
                    'Browser closed --r0-api-key=fixture-api-key-secret '
                    'R0_API_KEY=fixture-api-key-secret '
                    'https://proxy-user:proxy-password@proxy.example '
                    'proxy-user proxy-password'
                )
            except RuntimeError as exc:
                namespace['log_worker_failure'](
                    'profile-id',
                    'launching_browser',
                    exc,
                    ('proxy-user', 'proxy-password'),
                )
            text = (Path(directory) / 'workers.log').read_text(encoding='utf-8')
            record = json.loads(text)
            self.assertEqual(record['event'], 'browser_worker_failed')
            self.assertEqual(record['stage'], 'launching_browser')
            self.assertEqual(record['error_type'], 'RuntimeError')
            self.assertIn('Browser closed', record['error'])
            self.assertIn('Traceback', record['traceback'])
            for secret in ('fixture-api-key-secret', 'proxy-user', 'proxy-password'):
                self.assertNotIn(secret, text)
            self.assertIn('<redacted>', text)

    def test_worker_artifacts_include_native_tail_and_recent_dump_metadata(self):
        source = ast.parse(Path(__file__).with_name('server.py').read_text(encoding='utf-8-sig'))
        selected = [
            node
            for node in source.body
            if (
                isinstance(node, (ast.Assign, ast.AnnAssign))
                and any(
                    isinstance(target, ast.Name) and target.id.startswith('WORKER_')
                    for target in (
                        [node.target] if isinstance(node, ast.AnnAssign) else node.targets
                    )
                )
            )
            or (
                isinstance(node, ast.FunctionDef)
                and node.name
                in {
                    'worker_timestamp',
                    'worker_file_summary',
                    'worker_file_tail',
                    'collect_worker_artifacts',
                }
            )
        ]
        namespace = dict(Path=Path, time=time, os=os, re=re, hashlib=__import__('hashlib'))
        namespace['crash_dump_roots'] = crash_dump_roots
        exec(
            compile(ast.Module(body=selected, type_ignores=[]), '<worker-artifact-test>', 'exec'),
            namespace,
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            kernel = root / 'kernel/chrome.exe'
            kernel.parent.mkdir()
            kernel.write_bytes(b'chrome')
            (kernel.parent / 'debug.log').write_text('native fatal detail', encoding='utf-8')
            profile = root / 'profile'
            dump = profile / 'Crashpad/pending/crash.dmp'
            dump.parent.mkdir(parents=True)
            dump.write_bytes(b'dump')
            result = namespace['collect_worker_artifacts'](profile, kernel, time.time() - 1)
            self.assertEqual(result['native_log_tails'][0]['tail'], 'native fatal detail')
            self.assertEqual(result['recent_crash_dumps'][0]['path'], str(dump))
            self.assertNotIn('dump', result['recent_crash_dumps'][0])

    def test_peer_requires_same_version_directory_and_data(self):
        data = Path('test-data').resolve()
        exe = Path('app/R0Browser.exe').resolve()
        payload = dict(
            api_key_auto_on_open=True,
            data_dir=str(data),
            manager_version='0.1.2',
            manager_executable=str(exe),
        )
        validate_peer(payload, data, '0.1.2', exe)
        for invalid in [
            None,
            [],
            {},
            {**payload, 'manager_version': '0.1.1'},
            {**payload, 'manager_executable': ''},
            {**payload, 'manager_executable': str(exe.parent.parent / 'other/R0Browser.exe')},
            {**payload, 'data_dir': str(data / 'other')},
        ]:
            with self.assertRaises(ValueError):
                validate_peer(invalid, data, '0.1.2', exe)

    def test_installation_check_validates_version_and_frontend(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dist = root / '_internal/manager/dist'
            (dist / 'assets').mkdir(parents=True)
            (dist / 'index.html').write_text('<script src="/assets/app.js"></script>')
            (dist / 'assets/app.js').write_text('test')
            installation_check(root, root / '_internal', '0.1.2', lambda _: '0.1.2.0')
            installation_check(root, root / '_internal', '0.1.4.1', lambda _: '0.1.4.1')
            with self.assertRaises(ValueError):
                installation_check(root, root / '_internal', '0.1.4.1', lambda _: '0.1.4.0')
            with self.assertRaises(ValueError):
                installation_check(root, root / '_internal', '0.1.2', lambda _: '0.1.1.0')
            (dist / 'assets/app.js').unlink()
            with self.assertRaises(ValueError):
                installation_check(root, root / '_internal', '0.1.2', lambda _: '0.1.2.0')

    def test_shutdown_blocks_active_jobs_and_late_downloads(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manager = KernelManager(
                root / 'data', FakeCloud(), root / 'kernels', VERSION, auto_download=False
            )
            for status in ('queued', 'downloading', 'verifying', 'extracting', 'installing'):
                manager.jobs = {'x': {'status': status}}
                with self.assertRaises(ValueError):
                    manager.prepare_shutdown()
                self.assertFalse(manager.shutting_down)
            manager.jobs = {'x': {'status': 'completed'}}
            manager.download_threads = [Mock(is_alive=lambda: True)]
            with self.assertRaises(ValueError):
                manager.prepare_shutdown()
            manager.download_threads = []
            manager.prepare_shutdown()
            with self.assertRaisesRegex(ValueError, '正在退出'):
                manager.start_download(ASSET_ID)

    def test_shutdown_endpoint_auth_busy_and_success(self):
        # Import handler definitions without executing server's user-data initialization.
        source = ast.parse(Path(__file__).with_name('server.py').read_text(encoding='utf-8-sig'))
        handler_ast = next(
            node
            for node in source.body
            if isinstance(node, ast.ClassDef) and node.name == 'Handler'
        )
        connection = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        connection.execute.return_value.fetchone.return_value = [0]
        thread_factory = Mock()
        namespace = dict(
            BaseHTTPRequestHandler=BaseHTTPRequestHandler,
            json=json,
            hmac=hmac,
            CONTROL_TOKEN='local-test-token',
            SHUTTING_DOWN=False,
            db=lambda: connection,
            kernels=Mock(),
            client_updater=Mock(),
            threading=Mock(Thread=thread_factory),
            LIFECYCLE_LOCK=threading.RLock(),
        )
        exec(
            compile(ast.Module(body=[handler_ast], type_ignores=[]), '<handler-test>', 'exec'),
            namespace,
        )
        handler = object.__new__(namespace['Handler'])
        handler.path = '/api/manager/shutdown'
        handler.headers = {'Content-Type': 'application/json', 'Content-Length': '2'}
        handler.trusted = lambda: True
        handler.reply = Mock()
        handler.server = Mock()

        def request():
            handler.rfile = io.BytesIO(b'{}')
            handler._post()
            return handler.reply.call_args.args[1]

        self.assertEqual(request(), 403)
        self.assertFalse(namespace['SHUTTING_DOWN'])
        handler.headers['r0-api-key'] = 'local-test-token'
        connection.execute.return_value.fetchone.return_value = [1]
        self.assertEqual(request(), 409)
        namespace['kernels'].prepare_shutdown.assert_not_called()
        connection.execute.return_value.fetchone.return_value = [0]
        namespace['kernels'].prepare_shutdown.side_effect = ValueError('busy')
        self.assertEqual(request(), 400)
        self.assertFalse(namespace['SHUTTING_DOWN'])
        namespace['kernels'].prepare_shutdown.side_effect = None
        self.assertEqual(request(), 202)
        self.assertTrue(namespace['SHUTTING_DOWN'])
        thread_factory.return_value.start.assert_called_once()
        handler.do_POST()
        self.assertEqual(handler.reply.call_args.args[1], 503)


    def _program_fixture(self, root):
        """Build a minimal installable program with a matching release manifest."""
        root.mkdir(parents=True, exist_ok=True)
        (root / '_internal').mkdir(exist_ok=True)
        (root / 'R0Browser.exe').write_bytes(b'program')
        (root / 'r0-maintenance.ps1').write_text('helper', encoding='utf-8')
        (root / '_internal' / 'data.txt').write_text('payload', encoding='utf-8')
        files = []
        for relative in ('R0Browser.exe', 'r0-maintenance.ps1', '_internal/data.txt'):
            path = root / relative
            files.append({
                'path': relative,
                'size': path.stat().st_size,
                'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            })
        (root / 'install-manifest.json').write_text(
            json.dumps({'app': 'R0Browser', 'version': VERSION, 'files': files}),
            encoding='utf-8',
        )
        return root

    def _journal(self, root, phase='verified', payload=None):
        journal = root / '.r0-upgrade-state.json'
        if payload is None:
            payload = {'schema': 1, 'root': str(root), 'phase': phase, 'version': VERSION}
        journal.write_text(json.dumps(payload), encoding='utf-8')
        return journal

    def test_interrupted_upgrade_is_completed_when_the_program_matches(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self._program_fixture(Path(temporary))
            journal = self._journal(root, phase='verified')
            self.assertEqual(recover_interrupted_upgrade(root, VERSION), 'verified')
            self.assertFalse(journal.exists())

    def test_interrupted_upgrade_is_completed_for_an_unreadable_journal(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self._program_fixture(Path(temporary))
            journal = root / '.r0-upgrade-state.json'
            journal.write_text('{not json', encoding='utf-8')
            self.assertEqual(recover_interrupted_upgrade(root, VERSION), 'unknown')
            self.assertFalse(journal.exists())

    def test_interrupted_upgrade_keeps_the_journal_when_the_program_is_damaged(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self._program_fixture(Path(temporary))
            journal = self._journal(root, phase='prepared')
            (root / '_internal' / 'data.txt').write_text('tampered', encoding='utf-8')
            self.assertIsNone(recover_interrupted_upgrade(root, VERSION))
            self.assertTrue(journal.exists())

    def test_interrupted_upgrade_ignores_a_journal_of_another_installation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self._program_fixture(Path(temporary))
            journal = self._journal(root, payload={'schema': 1, 'root': 'C:\\other', 'phase': 'verified'})
            self.assertIsNone(recover_interrupted_upgrade(root, VERSION))
            self.assertTrue(journal.exists())

    def test_kernel_launch_command_has_no_automation_switches(self):
        from manager.kernel_launch import kernel_launch_command

        command = kernel_launch_command(
            'chrome.exe',
            'C:/profiles/env-1',
            ['--remote-debugging-port=43111', '--remote-debugging-address=127.0.0.1'],
            'http://127.0.0.1:8080',
        )
        self.assertEqual(command[0], 'chrome.exe')
        self.assertIn('--remote-debugging-port=43111', command)
        self.assertIn('--user-data-dir=C:/profiles/env-1', command)
        self.assertIn('--proxy-server=http://127.0.0.1:8080', command)
        for marker in (
            '--remote-debugging-pipe',
            '--enable-automation',
            '--password-store=basic',
            '--use-mock-keychain',
            '--disable-features=',
        ):
            self.assertNotIn(marker, command)

    def test_worker_starts_the_kernel_without_playwright(self):
        source = Path(__file__).with_name('server.py').read_text(encoding='utf-8-sig')
        self.assertNotIn('launch_persistent_context', source)
        self.assertNotIn('ignore_default_args', source)
        self.assertIn('kernel_launch_command', source)
        self.assertIn('connect_over_cdp', source)

    def test_profile_text_fields_survive_a_row_with_another_type(self):
        source = ast.parse(Path(__file__).with_name('server.py').read_text(encoding='utf-8-sig'))
        normalize_ast = next(
            node
            for node in source.body
            if isinstance(node, ast.FunctionDef) and node.name == 'normalize_profile_text'
        )
        namespace = {}
        exec(
            compile(
                ast.Module(body=[normalize_ast], type_ignores=[]),
                '<normalize-profile-text-test>',
                'exec',
            ),
            namespace,
        )
        normalize = namespace['normalize_profile_text']
        self.assertEqual(normalize(['工作', '测试']), '工作,测试')
        self.assertEqual(normalize(None), '')
        self.assertEqual(normalize('工作, 测试'), '工作, 测试')
        self.assertEqual(normalize(7), '7')

    def test_interface_never_splits_an_unvalidated_profile_field(self):
        source = (Path(__file__).with_name('src') / 'main.tsx').read_text(encoding='utf-8')
        # A single malformed row must not blank the whole manager window.
        self.assertIn('String(p.tags)', source)

    def test_launchers_start_the_kernel_without_the_browser_sandbox(self):
        source = Path(__file__).with_name('server.py').read_text(encoding='utf-8-sig')
        # The kernel runs as the logged in user inside the profile directory of
        # the environment, where the sandbox cannot always get a job object.
        self.assertIn("'--no-sandbox'", source)
        self.assertNotIn('--test-type', source)

    def test_window_programs_never_open_a_console_window(self):
        source = Path(__file__).with_name('server.py').read_text(encoding='utf-8-sig')
        # Windowed programs have no console of their own. Without an explicit
        # stream redirect Windows opens a console window in front of the user.
        self.assertIn('stderr=kernel_log', source)
        self.assertIn('stderr=host_log', source)

    def test_launcher_only_blocks_startup_when_the_recovery_fails(self):
        source = Path(__file__).with_name('server.py').read_text(encoding='utf-8-sig')
        self.assertIn('if not recover_interrupted_upgrade():', source)
        self.assertIn("installer_running()", source)


if __name__ == '__main__':
    unittest.main()
