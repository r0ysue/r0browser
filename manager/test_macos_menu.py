"""The macOS window host must offer a menu bar with a working Quit shortcut.

The host is a plain Cocoa application without a storyboard. macOS shows an
empty application menu for such an application: there is no Quit item, Cmd+Q
does nothing and the page never receives the standard editing shortcuts.
These tests keep the menu in place and keep the quit path on the graceful
shutdown of the management service.
"""

import re
import unittest
from pathlib import Path

HOST = Path(__file__).with_name('macos') / 'r0browser-ui-host.swift'


def source() -> str:
    return HOST.read_text(encoding='utf-8')


class MenuBarTests(unittest.TestCase):
    def test_the_host_builds_a_menu_bar(self):
        self.assertIn('NSApp.mainMenu = mainMenu', source())

    def test_the_application_menu_comes_first(self):
        # macOS only treats the first item of the main menu as the menu of
        # the application itself.
        text = source()
        self.assertIn('mainMenu.addItem(applicationItem)', text)
        self.assertLess(
            text.index('mainMenu.addItem(applicationItem)'),
            text.index('mainMenu.addItem(editItem)'),
        )
        self.assertLess(
            text.index('mainMenu.addItem(editItem)'),
            text.index('mainMenu.addItem(windowItem)'),
        )

    def test_there_is_a_quit_item_with_the_command_q_shortcut(self):
        text = source()
        quit_item = re.search(
            r'title:\s*"退出 R0Browser",\s*\n\s*action:\s*#selector\(quitApplication\(_:\)\),\s*\n'
            r'\s*keyEquivalent:\s*"q"',
            text,
        )
        self.assertIsNotNone(quit_item, 'the quit item with the q shortcut is missing')

    def test_the_edit_menu_gives_the_page_the_standard_shortcuts(self):
        text = source()
        for title, shortcut in (('拷贝', 'c'), ('粘贴', 'v'), ('全选', 'a')):
            self.assertIn(
                'withTitle: "%s"' % title, text, 'the edit menu misses %s' % title
            )
            self.assertIn('keyEquivalent: "%s"' % shortcut, text)

    def test_the_window_menu_is_registered(self):
        # macOS needs to know which menu belongs to the windows, otherwise the
        # shortcuts of the window do not work.
        self.assertIn('NSApp.windowsMenu = windowMenu', source())


class QuitTests(unittest.TestCase):
    def test_quit_asks_the_service_to_stop(self):
        # Killing the service would leave a running browser without the
        # manager that owns it, so the service is asked to stop itself.
        self.assertIn('api/manager/shutdown', source())

    def test_quit_reads_the_local_token_first(self):
        text = source()
        self.assertIn('api/manager/control', text)
        self.assertIn('r0-api-key', text)

    def test_a_refusal_keeps_the_manager_open(self):
        text = source()
        self.assertIn('case .refused(let message):', text)
        self.assertIn('presentShutdownRefusal(message)', text)

    def test_the_service_is_not_killed_when_it_refuses(self):
        # The process is only terminated when the service agreed to stop or
        # when there is no service at all.
        text = source()
        self.assertIn('case .gone:', text)
        self.assertIn('case .stopped:', text)


class WindowStepAsideTests(unittest.TestCase):
    """The window steps aside while an environment runs.

    On Windows the service closes the window of the manager itself. On macOS
    the window of the manager is the window of the application, so the
    service only says that the window has to step aside and the window host
    does it.
    """

    def test_the_host_asks_the_service_whether_the_window_has_to_step_aside(self):
        text = source()
        self.assertIn('/api/ui-window', text)
        self.assertIn('managerWindowState', text)

    def test_the_application_steps_aside_instead_of_the_window_being_closed(self):
        # Ordering the last window of an application out ends the
        # application: macOS reads that as the user closing it. The
        # application hides itself instead, so it survives.
        text = source()
        self.assertIn('NSApp.hide(nil)', text)
        self.assertNotIn('window.orderOut(nil)', text)

    def test_the_window_comes_back_after_the_environment_is_closed(self):
        text = source()
        self.assertIn('NSApp.unhide(nil)', text)
        self.assertIn('window.makeKeyAndOrderFront(nil)', text)

    def test_the_icon_in_the_dock_opens_the_manager_again(self):
        text = source()
        self.assertIn(
            'func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool)',
            text,
        )


class MonitorTests(unittest.TestCase):
    """The window host must not take the manager down when the service is busy.

    Opening an environment writes to the database and waits for the network,
    so the local service can be slow to answer for a moment. A request that
    times out is not a service that is gone, and the manager window must stay
    up in that case.
    """

    def test_the_service_is_asked_once_per_tick(self):
        text = source()
        # The window route answers both questions at once: is the service
        # there, and does the window have to step aside.
        self.assertIn('managerWindowState()', text)
        self.assertNotIn('managerWindowHasToStepAside()', text)

    def test_the_probe_waits_longer_than_a_busy_service_needs(self):
        text = source()
        self.assertIn('request.timeoutInterval = 5', text)

    def test_a_busy_service_does_not_close_the_manager(self):
        text = source()
        self.assertIn('if self.unreachableChecks >= 20 {', text)
        self.assertNotIn('if self.unreachableChecks >= 2 {', text)

    def test_a_tick_in_flight_is_not_repeated(self):
        text = source()
        self.assertIn('guard !self.monitorBusy else { return }', text)

    def test_a_missing_answer_keeps_the_window_the_way_it_was(self):
        # The answer of the service is nil when it did not answer in time.
        # The window then keeps whatever the service said last.
        text = source()
        self.assertIn('if let hidden = answer {', text)
        self.assertIn('private func managerWindowState() -> Bool?', text)


if __name__ == '__main__':
    unittest.main()
