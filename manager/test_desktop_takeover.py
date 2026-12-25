"""Test Windows manager recovery without stopping any real desktop process."""

from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from manager import desktop_takeover as takeover


@unittest.skipUnless(takeover.IS_WINDOWS, 'desktop takeover is Windows-only')
class DesktopTakeoverTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.data = Path(temporary.name)
        self.db = self.data / 'manager.sqlite3'
        self.kernel_root = self.data / 'kernel'
        with closing(sqlite3.connect(self.db)) as connection:
            connection.execute('CREATE TABLE profiles (status TEXT NOT NULL)')
            connection.commit()
        self.process = Mock(pid=4242)
        self.process.username.return_value = r'PC\CurrentUser'
        self.process.create_time.return_value = time.time() - 20
        self.exe = self.data / 'R0Browser.exe'
        self.process.exe.return_value = str(self.exe)
        self.port = 19740
        self.peer = {
            'manager_pid': self.process.pid,
            'manager_version': '0.1.3',
            'manager_executable': str(self.exe),
        }
        listener = patch.object(takeover, '_listener_pid', return_value=self.process.pid)
        process_api = patch.object(takeover.psutil, 'Process', return_value=self.process)
        self.addCleanup(listener.stop)
        self.addCleanup(process_api.stop)
        listener.start()
        process_api.start()

    def test_refresh_requires_matching_app_profile_port_and_window_owner(self):
        for folder in ('manager-ui-browser', 'manager-ui-kernel'):
            self.process.cmdline.return_value = [
                'chrome.exe', '--app=http://127.0.0.1:19740/',
                f'--user-data-dir={self.data / folder}',
            ]
            with self.subTest(folder=folder), patch('ctypes.windll.user32') as user32:
                def owner(hwnd, out):
                    out._obj.value = self.process.pid

                user32.GetWindowThreadProcessId.side_effect = owner
                refresh = takeover.refresh_manager_app
                self.assertFalse(refresh(101, 4242, self.data, self.port + 1))
                self.assertFalse(refresh(101, 4242, self.data / 'other', self.port))
                self.assertFalse(refresh(101, 9999, self.data, self.port))
                user32.PostMessageW.assert_not_called()
                self.assertTrue(refresh(101, 4242, self.data, self.port))
                user32.PostMessageW.assert_called_once_with(101, 0x0319, 101, 3 << 16)

    def write_startup_record(self, **changes):
        record = {
            **self.peer,
            'time': datetime.now(timezone.utc).isoformat(),
            'event': 'manager_started',
            'data_dir': str(self.data),
            'kernel_root': str(self.kernel_root),
            'listen': f'127.0.0.1:{self.port}',
            **changes,
        }
        (self.data / 'workers.log').write_text(json.dumps(record) + '\n', encoding='utf-8')

    def take_over(self, peer=None):
        return takeover.take_over_old_manager(
            self.port, self.data, self.db, self.kernel_root, '0.1.4', peer
        )

    def test_responsive_old_manager_exits_gracefully(self):
        with patch.object(takeover, '_request_shutdown') as shutdown:
            self.assertTrue(self.take_over(self.peer))
        shutdown.assert_called_once_with(self.port, self.process)
        self.process.kill.assert_not_called()

    def test_force_stops_old_process_that_hangs_after_accepting_shutdown(self):
        self.process.wait.side_effect = [takeover.psutil.TimeoutExpired(8), 0]
        with patch.object(takeover, '_request_shutdown'):
            self.assertTrue(self.take_over(self.peer))
        self.process.kill.assert_called_once_with()

    def test_explicit_busy_reply_prevents_force(self):
        self.write_startup_record()
        with patch.object(takeover, '_request_shutdown', side_effect=ValueError('正在安装内核')):
            with self.assertRaisesRegex(ValueError, '正在安装内核'):
                self.take_over(self.peer)
        self.process.kill.assert_not_called()

    def test_hung_manager_with_matching_startup_record_and_idle_database_is_stopped(self):
        self.write_startup_record()
        with patch.object(takeover, '_request_shutdown', side_effect=TimeoutError):
            self.assertTrue(self.take_over())
        self.process.kill.assert_called_once_with()

    def test_hung_manager_with_active_profiles_is_never_force_stopped(self):
        self.write_startup_record()
        with closing(sqlite3.connect(self.db)) as connection:
            connection.execute("INSERT INTO profiles VALUES ('running')")
            connection.commit()
        with patch.object(takeover, '_request_shutdown', side_effect=TimeoutError):
            with self.assertRaisesRegex(ValueError, '仍有浏览器环境'):
                self.take_over()
        self.process.kill.assert_not_called()

    def test_reused_pid_or_unrelated_executable_is_not_stopped(self):
        self.write_startup_record()
        self.process.create_time.return_value = time.time() + 1
        with patch.object(takeover, '_request_shutdown') as shutdown:
            self.assertFalse(self.take_over())
            self.process.exe.return_value = str(self.data / 'other.exe')
            self.assertFalse(self.take_over(self.peer))
        shutdown.assert_not_called()
        self.process.kill.assert_not_called()
