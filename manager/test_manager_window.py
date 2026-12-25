"""Regression tests for the window of the manager.

On Windows the manager is a window of a browser of the system. That window
stays while an environment is open: the browser of the environment opens after
it and comes in front of it on its own, so the user does not lose the manager
while the environment runs. The service never closes the window of the manager,
so no window of the browser is left behind either.

The window of a browser of the user is a different case: it holds their other
tabs and must never be closed, but the manager is on the screen there too, so
no second window may be opened next to it.

The interface can be in Chinese or in English, and the page puts that name in
the title of the window. Both names belong to the manager.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.request import urlopen

MANAGER_DIRECTORY = Path(__file__).resolve().parent
if str(MANAGER_DIRECTORY) not in sys.path:
    sys.path.insert(0, str(MANAGER_DIRECTORY))

# The service keeps its data in the user directory, so the test gets its own.
# The variable is set unconditionally, because another test module can import
# the data module first and cache the real user directory.
_DATA_DIRECTORY = tempfile.mkdtemp(prefix='r0browser-window-test-')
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


class DeadProcess:
    """A window host that is already gone."""

    pid = 0

    def poll(self):
        return 0


class CrashedProcess:
    """A window host that died in a way it should not."""

    def poll(self):
        return -1073741819


class ManagerWindowTest(unittest.TestCase):
    def setUp(self):
        self.state = dict(server.UI_WINDOW)
        self.addCleanup(lambda: server.UI_WINDOW.update(self.state))

    def test_a_window_that_was_closed_on_purpose_is_not_given_to_the_default_browser(self):
        server.UI_WINDOW.update(
            {'process': DeadProcess(), 'pid': 0, 'hwnd': 0, 'closed': True}
        )
        with mock.patch.object(server, 'open_external') as opened:
            server.watch_ui_window(DeadProcess(), 'http://127.0.0.1:19740/')
        opened.assert_not_called()

    def test_a_window_that_died_is_given_to_the_default_browser(self):
        server.UI_WINDOW.update(
            {'process': DeadProcess(), 'pid': 0, 'hwnd': 0, 'closed': False}
        )
        with mock.patch.object(server, 'manager_ui_windows', return_value=[]):
            with mock.patch.object(server, 'wait_for_manager_ui_window', return_value=False):
                with mock.patch.object(server, 'open_external') as opened:
                    server.watch_ui_window(DeadProcess(), 'http://127.0.0.1:19740/')
        opened.assert_called_once_with('http://127.0.0.1:19740/')

    def test_a_window_that_was_handed_over_is_not_given_to_the_default_browser(self):
        # A browser that was already running takes the address of the manager
        # over and the process that was started for it leaves at once. The
        # manager is on the screen, so the default browser does not open a
        # second one next to it.
        server.UI_WINDOW.update(
            {'process': DeadProcess(), 'pid': 0, 'hwnd': 0, 'closed': False}
        )
        with mock.patch.object(server, 'manager_ui_windows', return_value=[]):
            with mock.patch.object(server, 'wait_for_manager_ui_window', return_value=True):
                with mock.patch.object(server, 'open_external') as opened:
                    server.watch_ui_window(DeadProcess(), 'http://127.0.0.1:19740/')
        opened.assert_not_called()

    def test_a_window_that_the_user_closed_is_not_given_to_the_default_browser(self):
        # The user closed the window of the manager. The window host leaves
        # with it, and the default browser must not open the address of the
        # manager behind the back of the user: that window shows a raw address
        # instead of the manager.
        server.UI_WINDOW.update(
            {'process': DeadProcess(), 'pid': 0, 'hwnd': 0, 'closed': False}
        )

        def window_was_on_the_screen():
            server.UI_WINDOW['hwnd'] = 99
            return [(99, 4242, True)]

        with mock.patch.object(server, 'manager_ui_windows', side_effect=window_was_on_the_screen):
            with mock.patch.object(server, 'wait_for_manager_ui_window', return_value=False):
                with mock.patch.object(server, 'open_external') as opened:
                    server.watch_ui_window(DeadProcess(), 'http://127.0.0.1:19740/')
        opened.assert_not_called()

    def test_a_window_whose_handle_is_known_still_counts_as_a_seen_window(self):
        # The handle of the window is remembered from an earlier moment. That
        # does not mean that the window was never on the screen, so the host
        # that leaves after the user closed the window is not taken for a host
        # that never opened one.
        server.UI_WINDOW.update(
            {'process': DeadProcess(), 'pid': 4242, 'hwnd': 99, 'closed': False}
        )
        with mock.patch.object(server, 'manager_ui_windows', return_value=[(99, 4242, True)]):
            with mock.patch.object(server, 'wait_for_manager_ui_window', return_value=False):
                with mock.patch.object(server, 'open_external') as opened:
                    server.watch_ui_window(DeadProcess(), 'http://127.0.0.1:19740/')
        opened.assert_not_called()

    def test_a_crashed_window_host_brings_the_manager_back(self):
        # The window host died in a way it should not. The manager comes back
        # in a window of its own instead of as a raw address in the browser of
        # the user.
        server.UI_WINDOW.update(
            {'process': CrashedProcess(), 'pid': 0, 'hwnd': 0, 'closed': False}
        )

        def window_was_on_the_screen():
            server.UI_WINDOW['hwnd'] = 99
            return [(99, 4242, True)]

        with mock.patch.object(server, 'manager_ui_windows', side_effect=window_was_on_the_screen):
            with mock.patch.object(server, 'wait_for_manager_ui_window', return_value=False):
                with mock.patch.object(server, 'open_manager_window') as opened:
                    with mock.patch.object(server, 'open_external') as external:
                        server.watch_ui_window(CrashedProcess(), 'http://127.0.0.1:19740/')
        external.assert_not_called()
        opened.assert_called_once_with(19740)

    def test_an_older_window_does_not_open_the_default_browser(self):
        # A newer window was opened, so the window that died is not the one
        # the user sees any more.
        server.UI_WINDOW.update(
            {'process': DeadProcess(), 'pid': 0, 'hwnd': 0, 'closed': False, 'generation': 4}
        )

        def newer_window():
            server.UI_WINDOW['generation'] = 5
            return []

        with mock.patch.object(server, 'manager_ui_windows', side_effect=newer_window):
            with mock.patch.object(server, 'manager_ui_window_visible', return_value=False):
                with mock.patch.object(server, 'open_external') as opened:
                    server.watch_ui_window(DeadProcess(), 'http://127.0.0.1:19740/')
        opened.assert_not_called()

    def test_a_window_that_appears_late_is_found(self):
        # The browser that was already running takes the address over and
        # opens the window a moment later. That window must be found, or the
        # default browser opens the address of the manager next to it.
        server.UI_WINDOW.update(
            {'process': DeadProcess(), 'pid': 0, 'hwnd': 0, 'closed': False}
        )
        with mock.patch.object(server, 'manager_ui_windows', return_value=[]):
            with mock.patch.object(server, 'wait_for_manager_ui_window', return_value=True):
                with mock.patch.object(server, 'open_external') as opened:
                    server.watch_ui_window(DeadProcess(), 'http://127.0.0.1:19740/')
        opened.assert_not_called()

    def test_the_window_is_waited_for_before_the_default_browser_is_used(self):
        # The window of the manager can need a moment. The manager waits for
        # it, so a window that is opened a moment later is not missed.
        server.UI_WINDOW.update(
            {'process': DeadProcess(), 'pid': 0, 'hwnd': 0, 'closed': False}
        )
        with mock.patch.object(server, 'manager_ui_windows', return_value=[]):
            with mock.patch.object(
                server, 'wait_for_manager_ui_window', return_value=True
            ) as waited:
                server.watch_ui_window(DeadProcess(), 'http://127.0.0.1:19740/')
        waited.assert_called_once()

    def test_a_second_window_is_not_opened_when_the_window_is_already_open(self):
        server.UI_WINDOW.update(
            {'process': DeadProcess(), 'pid': 4242, 'hwnd': 0, 'closed': False}
        )
        with mock.patch.object(server, 'manager_ui_window_visible', return_value=True):
            with mock.patch.object(server, 'bring_manager_ui_to_front') as front:
                with mock.patch.object(server, 'launch_ui_window') as launched:
                    server.open_manager_window(19740)
        launched.assert_not_called()
        front.assert_called_once()

    def test_a_start_that_comes_while_a_window_is_opening_waits_for_it(self):
        # The browser needs a moment to show its window. A start that comes
        # right after the first one must wait for that window instead of
        # opening a second one.
        server.UI_WINDOW.update(
            {'process': DeadProcess(), 'pid': 4242, 'hwnd': 0, 'closed': False, 'opening': True}
        )
        with mock.patch.object(server, 'manager_ui_window_visible', return_value=False):
            with mock.patch.object(server, 'wait_for_manager_ui_window', return_value=True):
                with mock.patch.object(server, 'bring_manager_ui_to_front') as front:
                    with mock.patch.object(server, 'launch_ui_window') as launched:
                        with mock.patch.object(server.threading, 'Thread'):
                            server.open_manager_window(19740)
        launched.assert_not_called()
        front.assert_called_once()

    @unittest.skipUnless(sys.platform == 'win32', 'the manager window is a Windows window')
    def test_a_start_opens_a_window_when_the_opening_one_never_shows_it(self):
        server.UI_WINDOW.update(
            {'process': DeadProcess(), 'pid': 4242, 'hwnd': 0, 'closed': False, 'opening': True}
        )
        with mock.patch.object(server, 'manager_ui_window_visible', return_value=False):
            with mock.patch.object(server, 'wait_for_manager_ui_window', return_value=False):
                with mock.patch.object(server, 'bring_manager_ui_to_front'):
                    with mock.patch.object(server, 'launch_ui_window') as launched:
                        with mock.patch.object(server.threading, 'Thread'):
                            server.open_manager_window(19740)
        launched.assert_called_once()

    def test_entry_is_not_cached_and_tracks_release_and_asset_changes(self):
        with tempfile.TemporaryDirectory() as tmp, (
            server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        ) as httpd:
            base = f'http://127.0.0.1:{httpd.server_port}'
            dist = Path(tmp) / 'dist'
            dist.mkdir()
            entry = dist / 'index.html'
            entry.write_bytes(b'<head><script src="/assets/app-a.js"></script></head>')
            thread = server.threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()

            def check_entry():
                with urlopen(base + '/api/ui-version', timeout=5) as response:
                    version = json.load(response)['revision']
                    self.assertEqual(response.headers['Cache-Control'], 'no-store')
                with urlopen(base + '/', timeout=5) as response:
                    self.assertEqual(response.headers['Cache-Control'], 'no-store')
                    self.assertIn(f'name="r0-ui-build" content="{version}"'.encode(), response.read())
                return version

            try:
                with (
                    mock.patch.object(server, 'MANAGER_RESOURCES', Path(tmp)),
                    mock.patch.object(server, 'UI_CHECKED', server.threading.Event()),
                    mock.patch.object(server, 'MANAGER_VERSION', '0.2.1'),
                ):
                    old = check_entry()
                    self.assertTrue(server.UI_CHECKED.is_set())
                    self.assertEqual(check_entry(), old)
                    server.MANAGER_VERSION = '0.2.2'
                    new = check_entry()
                    self.assertNotEqual(new, old)
                    entry.write_bytes(b'<head><script src="/assets/app-b.js"></script></head>')
                    self.assertNotEqual(check_entry(), new)
            finally:
                httpd.shutdown()
                thread.join(timeout=5)

    def test_startup_refreshes_inherited_app_only_once(self):
        server.UI_WINDOW.update(hwnd=101)
        with (
            mock.patch.object(server, 'manager_ui_window_visible', return_value=True),
            mock.patch.object(server, 'bring_manager_ui_to_front', return_value=True),
            mock.patch.object(server, 'refresh_legacy_window') as refresh,
            mock.patch.object(server, 'launch_ui_window') as launch,
        ):
            server.open_manager_window(19740, startup=True)
            server.open_manager_window(19740)
            refresh.assert_called_once_with(19740, 101)
            launch.assert_not_called()

    def test_legacy_refresh_does_not_touch_tabs_other_windows_or_modern_ui(self):
        windows = [(101, 4242, False), (102, 4243, True)]
        with (
            mock.patch.object(server, 'UI_CHECKED') as checked,
            mock.patch.object(server, 'manager_ui_windows', return_value=windows),
            mock.patch('desktop_takeover.refresh_manager_app', return_value=False) as refresh,
        ):
            checked.wait.return_value = False
            server.refresh_legacy_window(19740, 101)
            checked.wait.return_value = True
            server.refresh_legacy_window(19740, 102)
            refresh.assert_not_called()
            checked.wait.return_value = False
            server.refresh_legacy_window(19740, 102)
            refresh.assert_called_once_with(102, 4243, server.DATA, 19740)

    def test_new_window_centers_and_fits_the_primary_work_area(self):
        def read_work_area(_action, _param, rect, _flags):
            area = rect._obj
            area.left, area.top, area.right, area.bottom = bounds
            return True

        cases = (
            ((40, 0, 1920, 1040), ['--window-size=1440,960', '--window-position=260,40']),
            ((0, 40, 1280, 800), ['--window-size=1280,760', '--window-position=0,40']),
        )
        with (
            mock.patch.object(server.sys, 'platform', 'win32'),
            mock.patch('ctypes.windll', create=True) as windll,
        ):
            windll.user32.SystemParametersInfoW.side_effect = read_work_area
            for bounds, expected in cases:
                with self.subTest(bounds=bounds):
                    self.assertEqual(server.manager_window_arguments(), expected)

    def test_browser_window_centers_using_its_existing_size(self):
        def read_rect(_handle, rect):
            area = rect._obj
            area.left, area.top, area.right, area.bottom = bounds
            return True

        cases = (
            ((65, 75, 965, 755), (520, 200)),
            ((65, 75, 2065, 1175), (20, 40)),
        )
        with (
            mock.patch.object(server.sys, 'platform', 'win32'),
            mock.patch.object(server, 'windows_window_handle', return_value=42) as find_window,
            mock.patch.object(server, 'primary_windows_work_area', return_value=(20, 40, 1920, 1040)),
            mock.patch('ctypes.windll', create=True) as windll,
        ):
            user32 = windll.user32
            user32.IsIconic.return_value = False
            user32.IsZoomed.return_value = False
            user32.GetWindowRect.side_effect = read_rect
            for bounds, (left, top) in cases:
                with self.subTest(bounds=bounds):
                    user32.SetWindowPos.reset_mock()
                    find_window.reset_mock()
                    self.assertTrue(server.center_browser_window(4242))
                    find_window.assert_called_once_with(4242, class_name='Chrome_WidgetWin_1')
                    user32.SetWindowPos.assert_called_once()
                    self.assertEqual(user32.SetWindowPos.call_args.args[2:], (left, top, 0, 0, 0x0015))

    def test_browser_window_leaves_a_minimized_or_maximized_window_in_place(self):
        with (
            mock.patch.object(server.sys, 'platform', 'win32'),
            mock.patch.object(server, 'windows_window_handle', return_value=42),
            mock.patch('ctypes.windll', create=True) as windll,
        ):
            user32 = windll.user32
            for minimized, maximized in ((True, False), (False, True)):
                with self.subTest(minimized=minimized, maximized=maximized):
                    user32.IsIconic.return_value = minimized
                    user32.IsZoomed.return_value = maximized
                    self.assertTrue(server.center_browser_window(4242))
            user32.SetWindowPos.assert_not_called()

    def test_browser_window_centers_when_it_appears_after_cdp_is_ready(self):
        process = mock.Mock(pid=4242)
        process.poll.return_value = None
        with (
            mock.patch.object(server.sys, 'platform', 'win32'),
            mock.patch.object(server, 'center_browser_window', side_effect=(False, True)) as center,
            mock.patch.object(server.asyncio, 'sleep', new_callable=mock.AsyncMock) as sleep,
        ):
            server.asyncio.run(server.center_browser_window_on_start(process))

        self.assertEqual(center.call_args_list, [mock.call(4242), mock.call(4242)])
        sleep.assert_awaited_once()

    def test_an_opened_window_host_marks_the_window_as_opening(self):
        server.UI_WINDOW.update({'process': None, 'pid': 0, 'hwnd': 0, 'closed': False})
        (server.DATA / 'logs').mkdir(parents=True, exist_ok=True)
        with mock.patch.object(server.subprocess, 'Popen', return_value=DeadProcess()):
            with mock.patch.object(server, 'background_kwargs', return_value={}):
                server.launch_ui_window('browser.exe', 'http://127.0.0.1:19740/', 'profile')
        self.assertTrue(server.UI_WINDOW['opening'])

    def test_a_tab_of_a_browser_counts_as_the_manager_being_open(self):
        # The user opened the manager in a tab of a browser of their own. The
        # manager knows that it is on the screen, so it does not open a second
        # window next to it.
        server.UI_WINDOW.update(
            {'process': DeadProcess(), 'pid': 0, 'hwnd': 0, 'closed': False}
        )
        with mock.patch.object(server, 'manager_ui_windows', return_value=[(99, 4242, False)]):
            with mock.patch.object(server, 'manager_ui_window_visible', return_value=True):
                with mock.patch.object(server, 'bring_manager_ui_to_front') as front:
                    with mock.patch.object(server, 'launch_ui_window') as launched:
                        server.open_manager_window(19740)
        launched.assert_not_called()
        front.assert_called_once()

    @unittest.skipUnless(sys.platform == 'win32', 'the manager window is a Windows window')
    def test_the_window_of_the_manager_stays_while_the_environment_runs(self):
        # The user loses the manager when the window of the manager is closed
        # for an environment, and every round of starting and stopping an
        # environment leaves one more window of the browser behind. So the
        # window stays where it is.
        server.UI_WINDOW.update(
            {'process': DeadProcess(), 'pid': 4242, 'hwnd': 0, 'closed': False}
        )
        with mock.patch.object(server, 'wait_for_profile'):
            with mock.patch.object(server.threading, 'Thread') as thread:
                with mock.patch.object(server, 'open_manager_window') as opened:
                    server.prepare_manager_ui_for_environment('pid-1', 19740)
        thread.assert_not_called()
        opened.assert_not_called()
        self.assertFalse(server.UI_WINDOW['closed'])

    @unittest.skipUnless(sys.platform == 'win32', 'the manager window is a Windows window')
    def test_no_window_of_the_browser_is_closed_for_an_environment(self):
        # Not one window of the user is closed either, not even a window that
        # is left behind by an earlier start.
        server.UI_WINDOW.update(
            {'process': DeadProcess(), 'pid': 4242, 'hwnd': 0, 'closed': False}
        )
        with mock.patch.object(server, 'manager_ui_windows', return_value=[(99, 4242, True)]):
            with mock.patch('ctypes.windll.user32.PostMessageW') as posted:
                server.prepare_manager_ui_for_environment('pid-1', 19740)
        posted.assert_not_called()

    def test_the_own_window_is_told_apart_from_a_tab_of_a_browser(self):
        # The own window shows the name of the manager page and nothing else.
        # A tab of a normal browser shows it with the name of the browser
        # behind it.
        self.assertEqual(server.manager_ui_window_kind(server.MANAGER_UI_TITLE), 'own')
        self.assertEqual(
            server.manager_ui_window_kind(server.MANAGER_UI_TITLE + ' — Mozilla Firefox'), 'tab'
        )
        self.assertEqual(server.manager_ui_window_kind('Firefox'), '')

    def test_the_english_interface_is_the_manager_too(self):
        # The interface can be in English, and then the page puts that name in
        # the title of the window. A window with that name is the window of the
        # manager and not a window of the user.
        self.assertEqual(server.manager_ui_window_kind('R0Browser · Browser Manager'), 'own')
        self.assertEqual(
            server.manager_ui_window_kind('R0Browser · Browser Manager - Microsoft Edge'), 'tab'
        )
        self.assertEqual(server.manager_ui_window_kind('Microsoft Edge'), '')

    def test_the_window_of_the_manager_is_looked_for_by_its_title(self):
        # The window belongs to the browser that shows it, which is not always
        # the browser that was started for it, so the title of the page is
        # what the window is looked for by.
        page = (MANAGER_DIRECTORY / 'index.html').read_text(encoding='utf-8')
        self.assertIn(server.MANAGER_UI_TITLE, page)

    def test_the_running_manager_is_asked_again_when_it_is_busy(self):
        # The service can be busy with an environment that starts. A start
        # that gives up too early tells the user that another manager owns
        # the data directory, while the manager of the user is busy and
        # answers a moment later.
        answers = [
            OSError('busy'),
            OSError('busy'),
            {
                'api_key_auto_on_open': True,
                'data_dir': str(server.DATA),
                'manager_version': server.MANAGER_VERSION,
                'manager_executable': str(server.MANAGER_EXECUTABLE),
            },
        ]

        class Answer:
            def __init__(self, payload):
                self.payload = payload

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self):
                return json.dumps(self.payload).encode('utf-8')

        def fake_open(request, timeout=0):
            item = answers.pop(0)
            if isinstance(item, Exception):
                raise item
            return Answer(item)

        with mock.patch.object(server.urlrequest, 'urlopen', side_effect=fake_open):
            with mock.patch.object(server.time, 'sleep'):
                self.assertTrue(server.manager_is_running(19740))
        self.assertEqual(len(answers), 0)

    def test_a_program_that_is_not_the_manager_is_not_taken_for_the_manager(self):
        # Another program on the port is refused, so the second start does not
        # hand its window over to it.
        answers = [
            {
                'api_key_auto_on_open': True,
                'data_dir': r'C:\Users\other\AppData\Roaming\r0browser',
                'manager_version': server.MANAGER_VERSION,
                'manager_executable': str(server.MANAGER_EXECUTABLE),
            }
        ]

        class Answer:
            def __init__(self, payload):
                self.payload = payload

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self):
                return json.dumps(self.payload).encode('utf-8')

        def fake_open(request, timeout=0):
            return Answer(answers.pop(0))

        with mock.patch.object(server.urlrequest, 'urlopen', side_effect=fake_open):
            with self.assertRaises(ValueError):
                server.manager_is_running(19740)

    def test_a_second_start_asks_the_running_manager_for_its_window(self):
        # A window that a second start opens on its own belongs to the browser
        # that is already running, so the running manager shows its window
        # instead.
        captured = {}

        class Answer:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self):
                return b'{"ok": true, "visible": true}'

        def fake_open(request, timeout=0):
            captured['url'] = request.full_url
            captured['body'] = json.loads(request.data.decode('utf-8'))
            return Answer()

        with mock.patch.object(server.urlrequest, 'urlopen', side_effect=fake_open):
            result = server.request_manager_window(19740)
        self.assertEqual('http://127.0.0.1:19740/api/manager/show', captured['url'])
        self.assertTrue(captured['body']['api_key_auto_on_open'])
        self.assertEqual(str(server.DATA), captured['body']['data_dir'])
        self.assertTrue(result.get('visible'))
        self.assertTrue(result.get('ok'))

    def test_a_second_start_that_gets_no_answer_says_so(self):
        # A start that ends without a window looks like a program that does
        # nothing at all, so the failure has to be reported.
        with mock.patch.object(server.urlrequest, 'urlopen', side_effect=OSError('no answer')):
            with mock.patch.object(server.time, 'sleep'):
                result = server.request_manager_window(19740)
        self.assertFalse(result.get('ok'))
        self.assertTrue(result.get('error'))

    def test_the_running_manager_shows_its_window_on_request(self):
        payload = {
            'api_key_auto_on_open': True,
            'data_dir': str(server.DATA),
            'manager_version': server.MANAGER_VERSION,
            'manager_executable': str(server.MANAGER_EXECUTABLE),
        }
        with mock.patch.object(server, 'open_manager_window') as opened:
            with mock.patch.object(server, 'manager_ui_window_visible', return_value=True):
                result = server.show_manager_window(payload)
        opened.assert_called_once_with(server.SERVER_PORT)
        self.assertTrue(result['visible'])
        self.assertTrue(result['ok'])

    def test_the_running_manager_reports_a_failure_to_show_its_window(self):
        payload = {
            'api_key_auto_on_open': True,
            'data_dir': str(server.DATA),
            'manager_version': server.MANAGER_VERSION,
            'manager_executable': str(server.MANAGER_EXECUTABLE),
        }
        with mock.patch.object(server, 'open_manager_window', side_effect=OSError('no browser')):
            result = server.show_manager_window(payload)
        self.assertFalse(result['ok'])

    def test_a_request_of_another_program_is_refused(self):
        with self.assertRaises(ValueError):
            server.show_manager_window(
                {
                    'api_key_auto_on_open': True,
                    'data_dir': r'C:\Users\other\AppData\Roaming\r0browser',
                    'manager_version': server.MANAGER_VERSION,
                    'manager_executable': str(server.MANAGER_EXECUTABLE),
                }
            )

    @unittest.skipUnless(sys.platform == 'win32', 'the manager window is a Windows window')
    def test_the_environment_does_not_open_a_second_manager_window(self):
        # The window of the manager is never closed for an environment, so
        # there is nothing to open again when the environment is closed. The
        # service does not open a window behind the back of the user.
        server.UI_WINDOW.update(
            {'process': DeadProcess(), 'pid': 0, 'hwnd': 0, 'closed': False}
        )
        with mock.patch.object(
            server, 'wait_for_profile', side_effect=ValueError('环境不存在')
        ):
            with mock.patch.object(server, 'open_manager_window') as opened:
                server.prepare_manager_ui_for_environment('missing', 19740)
        opened.assert_not_called()

    def test_the_service_cannot_close_the_window_of_the_manager(self):
        # There is no way left for the service to close the window of the
        # manager. The window of a browser of the user holds their other tabs
        # and the window of the manager has to stay while an environment runs.
        self.assertFalse(hasattr(server, 'close_manager_ui_window'))
        self.assertFalse(hasattr(server, 'watch_manager_ui_window'))


if __name__ == '__main__':
    unittest.main()
