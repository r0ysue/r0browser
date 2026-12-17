"""Regression tests for the window of the manager on macOS.

The window of the manager stays while an environment runs. The browser of the
environment opens after the window of the manager, so it comes in front of it
on its own and the user does not lose the manager while the environment is
open. The window host of the application reads that answer from the service
and keeps its window where it is.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

MANAGER_DIRECTORY = Path(__file__).resolve().parent
if str(MANAGER_DIRECTORY) not in sys.path:
    sys.path.insert(0, str(MANAGER_DIRECTORY))

# The service keeps its data in the user directory, so the test gets its own.
# The variable is set unconditionally, because another test module can import
# the data module first and cache the real user directory.
_DATA_DIRECTORY = tempfile.mkdtemp(prefix='r0browser-macos-window-test-')
os.environ['CLEARCOTE_MANAGER_DATA'] = _DATA_DIRECTORY

import platform_compat  # noqa: E402
import server  # noqa: E402

# The data root is bound when its module is imported. A module that was
# imported earlier still holds the user directory, so the test directory is
# pointed at here as well.
platform_compat.DATA = Path(_DATA_DIRECTORY)
platform_compat.DATA_OVERRIDE = _DATA_DIRECTORY
server.DATA = Path(_DATA_DIRECTORY)
server.DB = Path(_DATA_DIRECTORY) / 'manager.sqlite3'


class MacosManagerWindowTest(unittest.TestCase):
    def setUp(self):
        self.state = dict(server.UI_WINDOW)
        self.addCleanup(lambda: server.UI_WINDOW.update(self.state))

    def test_the_window_stays_while_the_environment_opens(self):
        server.UI_WINDOW.update(
            {'process': None, 'pid': 0, 'hwnd': 0, 'closed': False, 'hidden': False}
        )
        with mock.patch.object(server, 'wait_for_profile'):
            with mock.patch.object(server.threading, 'Thread') as thread:
                with mock.patch.object(server, 'open_manager_window') as opened:
                    server.prepare_manager_ui_for_environment('pid-1', 19740)
        # The window of the application is not closed and not hidden, so the
        # user keeps the manager while the environment runs.
        self.assertFalse(server.UI_WINDOW['hidden'])
        thread.assert_not_called()
        opened.assert_not_called()

    def test_the_window_stays_when_the_environment_does_not_run(self):
        server.UI_WINDOW.update(
            {'process': None, 'pid': 0, 'hwnd': 0, 'closed': False, 'hidden': False}
        )
        with mock.patch.object(
            server, 'wait_for_profile', side_effect=ValueError('环境启动失败')
        ):
            with mock.patch.object(server, 'open_manager_window') as opened:
                server.prepare_manager_ui_for_environment('pid-1', 19740)
        self.assertFalse(server.UI_WINDOW['hidden'])
        opened.assert_not_called()

    def test_the_service_says_that_the_window_does_not_have_to_step_aside(self):
        server.UI_WINDOW['hidden'] = False
        self.assertEqual(server.manager_ui_window_state(), {'hidden': False})


if __name__ == '__main__':
    unittest.main()
