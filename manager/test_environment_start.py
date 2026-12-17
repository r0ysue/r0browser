"""Tests for the start of an environment.

A kernel that cannot load the page it should open opens a new renderer for
every try. Hundreds of those processes take the machine with them, and the
window of the manager dies with the machine. The user sees a manager that
disappears while the kernel is opening, and an environment that takes two
minutes to close.

The start is bound now:

* the navigation of the start page is given up after a short time;
* a stop of the user ends the navigation right away;
* a kernel that drowns the machine is closed with a clear reason.
"""
import ast
import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import urlparse

SOURCE = ast.parse(Path(__file__).with_name('server.py').read_text(encoding='utf-8-sig'))


def load_function(name, namespace):
    """Run one function of the manager on its own, like the other tests do."""
    node = next(
        item
        for item in SOURCE.body
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == name
    )
    exec(
        compile(ast.Module(body=[node], type_ignores=[]), f'<{name}-test>', 'exec'),
        namespace,
    )
    return namespace[name]


def run_coroutine(coroutine_factory):
    """Run a coroutine in a thread of its own.

    Another test may leave a running event loop in this thread, and the
    synchronous Playwright API does exactly that.
    """
    failure = []
    result = []

    def runner():
        try:
            loop = asyncio.new_event_loop()
            try:
                result.append(loop.run_until_complete(coroutine_factory()))
            finally:
                loop.close()
        except BaseException as exc:  # noqa: BLE001 - the failure is reported below
            failure.append(exc)

    thread = threading.Thread(target=runner)
    thread.start()
    thread.join(60)
    if failure:
        raise failure[0]
    return result[0] if result else None


async def keep_the_page(context, page, *args, **kwargs):
    """The page that was opened stays the page of the environment.

    The fingerprint of the environment has its own tests, so the start of
    the environment is only about the navigation here.
    """
    return page


class ProfileTable:
    """A small stand in for the table of the environments.

    The worker looks at the record from its own thread while the test closes
    the environment from another one, so the connection is shared.
    """

    def __init__(self):
        self.connection = sqlite3.connect(':memory:', check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self.connection.execute(
            'CREATE TABLE profiles(id TEXT PRIMARY KEY, status TEXT, heartbeat REAL,'
            ' cdp TEXT, error TEXT)'
        )

    def __enter__(self):
        return self.connection

    def __exit__(self, *_):
        self.connection.commit()
        return False

    def add(self, profile_id, status, heartbeat, cdp='', error=''):
        with self.lock:
            self.connection.execute(
                'INSERT INTO profiles(id,status,heartbeat,cdp,error) VALUES (?,?,?,?,?)',
                (profile_id, status, heartbeat, cdp, error),
            )
            self.connection.commit()

    def set_status(self, profile_id, status):
        with self.lock:
            self.connection.execute(
                'UPDATE profiles SET status=? WHERE id=?', (status, profile_id)
            )
            self.connection.commit()

    def get(self, profile_id):
        with self.lock:
            row = self.connection.execute(
                'SELECT * FROM profiles WHERE id=?', (profile_id,)
            ).fetchone()
        return dict(row)


class StopRequestTests(unittest.TestCase):
    """The user closes the environment while it is still starting."""

    def setUp(self):
        self.table = ProfileTable()
        self.table.add('env', 'running', time.time())
        self.namespace = {
            'row': lambda pid: self.table.get(pid),
            'time': time,
            'asyncio': asyncio,
            'STOP_CHECK_SECONDS': 0.05,
        }
        self.stop_requested = load_function('stop_requested', self.namespace)
        self.wait_for_stop_request = load_function('wait_for_stop_request', self.namespace)

    def test_a_running_environment_is_not_stopping(self):
        self.assertFalse(self.stop_requested('env'))

    def test_a_closing_environment_is_stopping(self):
        self.table.set_status('env', 'stopping')
        self.assertTrue(self.stop_requested('env'))

    def test_an_unknown_environment_is_not_stopping(self):
        self.assertFalse(self.stop_requested('nothing'))

    def test_the_wait_ends_when_the_user_closes_the_environment(self):
        def close_it():
            time.sleep(0.2)
            self.table.set_status('env', 'stopping')

        thread = threading.Thread(target=close_it)
        thread.start()
        started = time.monotonic()
        try:
            result = run_coroutine(lambda: self.wait_for_stop_request('env', 30))
        finally:
            thread.join()
        self.assertTrue(result)
        self.assertLess(time.monotonic() - started, 5)

    def test_the_wait_gives_up_when_nothing_happens(self):
        result = run_coroutine(lambda: self.wait_for_stop_request('env', 0.3))
        self.assertFalse(result)


class ChildProcessCountTests(unittest.TestCase):
    """The worker has to see how many processes the kernel uses."""

    def namespace(self):
        return {
            'os': os,
            'ctypes': __import__('ctypes'),
            'wintypes': __import__('ctypes.wintypes', fromlist=['wintypes']),
            'subprocess': subprocess,
            'time': time,
        }

    def test_the_children_of_a_process_are_counted(self):
        if os.name != 'nt':
            self.skipTest('the count of the children is only used on Windows')
        namespace = self.namespace()
        namespace['kernel_descendants'] = load_function('kernel_descendants', namespace)
        count = load_function('child_process_count', namespace)
        child = subprocess.Popen(
            [sys.executable, '-c', 'import time; time.sleep(30)']
        )
        try:
            time.sleep(1.5)
            found = count(os.getpid())
        finally:
            child.terminate()
            child.wait(10)
        self.assertGreaterEqual(found, 1)

    def test_a_process_without_children_is_counted_as_zero(self):
        if os.name != 'nt':
            self.skipTest('the count of the children is only used on Windows')
        namespace = self.namespace()
        namespace['kernel_descendants'] = load_function('kernel_descendants', namespace)
        count = load_function('child_process_count', namespace)
        self.assertEqual(count(0), 0)

    def test_the_processes_of_the_kernel_are_ended_with_the_kernel(self):
        """The renderers must not stay behind as orphans."""
        if os.name != 'nt':
            self.skipTest('the tree is only ended on Windows')
        namespace = self.namespace()
        namespace['kernel_descendants'] = load_function('kernel_descendants', namespace)
        count = load_function('child_process_count', namespace)
        kill = load_function('kill_kernel_tree', namespace)
        # A child that starts a grandchild of its own, like a browser process
        # that starts its renderers.
        child = subprocess.Popen(
            [
                sys.executable,
                '-c',
                'import subprocess,sys,time;'
                ' subprocess.Popen([sys.executable,"-c","import time;time.sleep(60)"]);'
                ' time.sleep(60)',
            ]
        )
        try:
            time.sleep(2.5)
            self.assertGreaterEqual(count(child.pid), 1)
            kill(type('Process', (), {'pid': child.pid, 'poll': lambda self=None: None})())
            time.sleep(1.5)
            self.assertEqual(count(child.pid), 0)
        finally:
            child.terminate()
            child.wait(10)


class OpenStartPageTests(unittest.TestCase):
    """The navigation of the start page is bound and can be given up."""

    def setUp(self):
        self.table = ProfileTable()
        self.table.add('env', 'running', time.time())
        self.records = []

    def build(self, timeout=20, window_wait=0.4):
        namespace = {
            'asyncio': asyncio,
            'row': lambda pid: self.table.get(pid),
            'time': time,
            'STOP_CHECK_SECONDS': 0.05,
            'START_PAGE_TIMEOUT_SECONDS': timeout,
            'START_PAGE_WINDOW_WAIT_SECONDS': window_wait,
            'urlparse': urlparse,
            'traceback': __import__('traceback'),
            'append_worker_diagnostic': lambda event, **fields: self.records.append(
                (event, fields)
            ),
            '_discard_task_result': lambda task: None,
            # The fingerprint of the environment has its own tests, so the
            # page that was opened stays the page of the environment.
            'ensure_fingerprint_applied': keep_the_page,
        }
        namespace['stop_requested'] = load_function('stop_requested', namespace)
        namespace['wait_for_stop_request'] = load_function('wait_for_stop_request', namespace)
        namespace['stop_page_loading'] = load_function('stop_page_loading', namespace)
        namespace['wait_for_kernel_page'] = load_function('wait_for_kernel_page', namespace)
        return load_function('open_start_page', namespace)

    def test_a_page_that_answers_is_reported_as_loaded(self):
        open_start_page = self.build()

        class Page:
            async def goto(self, *_args, **_kwargs):
                return type('Response', (), {'status': 200})()

        class Context:
            pages = [Page()]

        crowded = asyncio.Event()

        flooded = asyncio.Event()
        result = run_coroutine(
            lambda: open_start_page(
                'env', Context(), {'url': 'https://example.com/'}, crowded, flooded,
                'opening_start_page', lambda: 1,
            )
        )
        self.assertEqual(result, 'loaded')
        self.assertIn('browser_start_page_loaded', [item[0] for item in self.records])

    def test_a_page_that_fails_is_reported_as_failed(self):
        open_start_page = self.build()

        class Page:
            async def goto(self, *_args, **_kwargs):
                raise RuntimeError('the page is not there')

        class Context:
            pages = [Page()]

        crowded = asyncio.Event()

        flooded = asyncio.Event()
        result = run_coroutine(
            lambda: open_start_page(
                'env', Context(), {'url': 'https://example.com/'}, crowded, flooded,
                'opening_start_page', lambda: 1,
            )
        )
        self.assertEqual(result, 'failed')
        self.assertIn('browser_start_page_failed', [item[0] for item in self.records])

    def test_a_page_that_never_answers_is_given_up(self):
        open_start_page = self.build(timeout=1)

        class Page:
            async def goto(self, *_args, **_kwargs):
                await asyncio.sleep(120)

        class Context:
            pages = [Page()]

        crowded = asyncio.Event()

        flooded = asyncio.Event()
        started = time.monotonic()
        result = run_coroutine(
            lambda: open_start_page(
                'env', Context(), {'url': 'https://example.com/'}, crowded, flooded,
                'opening_start_page', lambda: 1,
            )
        )
        self.assertEqual(result, 'failed')
        self.assertLess(time.monotonic() - started, 20)
        aborted = [item for item in self.records if item[0] == 'browser_start_page_aborted']
        self.assertTrue(aborted)
        self.assertEqual(aborted[0][1]['reason'], 'timeout')

    def test_the_stop_of_the_user_ends_the_navigation(self):
        open_start_page = self.build(timeout=30)

        class Page:
            async def goto(self, *_args, **_kwargs):
                await asyncio.sleep(120)

        class Context:
            pages = [Page()]

        def close_it():
            time.sleep(0.3)
            self.table.set_status('env', 'stopping')

        thread = threading.Thread(target=close_it)
        thread.start()
        started = time.monotonic()
        try:
            crowded = asyncio.Event()
            flooded = asyncio.Event()
            result = run_coroutine(
                lambda: open_start_page(
                    'env', Context(), {'url': 'https://example.com/'}, crowded, flooded,
                    'opening_start_page', lambda: 1,
                )
            )
        finally:
            thread.join()
        self.assertEqual(result, 'stopped')
        self.assertLess(time.monotonic() - started, 20)
        aborted = [item for item in self.records if item[0] == 'browser_start_page_aborted']
        self.assertEqual(aborted[0][1]['reason'], 'stop_requested')

    def test_a_kernel_that_drowns_the_machine_ends_the_navigation(self):
        open_start_page = self.build(timeout=30)

        class Page:
            async def goto(self, *_args, **_kwargs):
                await asyncio.sleep(120)

        class Context:
            pages = [Page()]

        crowded = asyncio.Event()

        flooded = asyncio.Event()

        def set_flood():
            time.sleep(0.3)
            flooded.set()

        thread = threading.Thread(target=set_flood)
        thread.start()
        started = time.monotonic()
        try:
            result = run_coroutine(
                lambda: open_start_page(
                    'env', Context(), {'url': 'https://example.com/'}, crowded, flooded,
                    'opening_start_page', lambda: 1,
                )
            )
        finally:
            thread.join()
        self.assertEqual(result, 'flooded')
        self.assertLess(time.monotonic() - started, 20)
        aborted = [item for item in self.records if item[0] == 'browser_start_page_aborted']
        self.assertEqual(aborted[0][1]['reason'], 'kernel_process_flood')

    def test_a_kernel_that_opens_too_many_processes_ends_the_navigation(self):
        """The flood of the renderers is ended, but the environment stays open.

        The environment is only closed when the processes do not go away after
        the navigation was given up. Giving up the navigation is enough in
        most cases, because the renderers go away with the load.
        """
        open_start_page = self.build(timeout=30)

        class Page:
            async def goto(self, *_args, **_kwargs):
                await asyncio.sleep(120)

        class Context:
            pages = [Page()]

        crowded = asyncio.Event()
        flooded = asyncio.Event()

        def make_crowded():
            time.sleep(0.3)
            crowded.set()

        thread = threading.Thread(target=make_crowded)
        thread.start()
        started = time.monotonic()
        try:
            result = run_coroutine(
                lambda: open_start_page(
                    'env', Context(), {'url': 'https://example.com/'}, crowded, flooded,
                    'opening_start_page', lambda: 1,
                )
            )
        finally:
            thread.join()
        self.assertEqual(result, 'failed')
        self.assertLess(time.monotonic() - started, 20)
        aborted = [item for item in self.records if item[0] == 'browser_start_page_aborted']
        self.assertEqual(aborted[0][1]['reason'], 'kernel_process_flood')
        # The load itself is stopped, because the load is what opens the
        # renderers.
        self.assertIn(
            'browser_start_page_load_stopped', [item[0] for item in self.records]
        )

    def test_an_environment_that_is_closing_does_not_open_a_page(self):
        open_start_page = self.build()
        self.table.set_status('env', 'stopping')

        class Page:
            async def goto(self, *_args, **_kwargs):
                raise AssertionError('the page must not be opened')

        class Context:
            pages = [Page()]

        crowded = asyncio.Event()

        flooded = asyncio.Event()
        result = run_coroutine(
            lambda: open_start_page(
                'env', Context(), {'url': 'https://example.com/'}, crowded, flooded,
                'opening_start_page', lambda: 1,
            )
        )
        self.assertEqual(result, 'skipped')

    def test_a_blank_page_is_not_opened(self):
        open_start_page = self.build()

        class Page:
            async def goto(self, *_args, **_kwargs):
                raise AssertionError('the page must not be opened')

        class Context:
            pages = [Page()]

        crowded = asyncio.Event()

        flooded = asyncio.Event()
        result = run_coroutine(
            lambda: open_start_page(
                'env', Context(), {'url': 'about:blank'}, crowded, flooded,
                'opening_start_page', lambda: 1,
            )
        )
        self.assertEqual(result, 'skipped')


class StartWindowTests(unittest.TestCase):
    """The environment opens one window and not one window too many.

    The kernel opens the window of the environment itself, a moment after its
    debug port is open. The manager asked for the pages right away, and the
    kernel had none yet, so the manager opened a page of its own. That page is
    a window of its own, so every start left a second window behind, and the
    browser restored both of them the next time it was started.
    """

    def setUp(self):
        self.table = ProfileTable()
        self.table.add('env', 'running', time.time())
        self.records = []

    def build(self, timeout=20, window_wait=0.4):
        namespace = {
            'asyncio': asyncio,
            'row': lambda pid: self.table.get(pid),
            'time': time,
            'STOP_CHECK_SECONDS': 0.05,
            'START_PAGE_TIMEOUT_SECONDS': timeout,
            'START_PAGE_WINDOW_WAIT_SECONDS': window_wait,
            'urlparse': urlparse,
            'traceback': __import__('traceback'),
            'append_worker_diagnostic': lambda event, **fields: self.records.append(
                (event, fields)
            ),
            '_discard_task_result': lambda task: None,
            # The fingerprint of the environment has its own tests, so the
            # page that was opened stays the page of the environment.
            'ensure_fingerprint_applied': keep_the_page,
        }
        namespace['stop_requested'] = load_function('stop_requested', namespace)
        namespace['wait_for_stop_request'] = load_function('wait_for_stop_request', namespace)
        namespace['stop_page_loading'] = load_function('stop_page_loading', namespace)
        namespace['wait_for_kernel_page'] = load_function('wait_for_kernel_page', namespace)
        return load_function('open_start_page', namespace)

    def test_the_window_of_the_kernel_is_used_instead_of_a_second_one(self):
        """The manager waits for the window of the kernel.

        The kernel opens its window a moment after its port is open. The
        manager opens a page of its own when it does not wait, and that page
        is a second window in front of the user.
        """
        open_start_page = self.build()

        class Page:
            url = 'chrome://newtab/'

            async def goto(self, *_args, **_kwargs):
                return type('Response', (), {'status': 200})()

        class Context:
            def __init__(self):
                self.pages = []
                self.opened = 0

            async def new_page(self):
                self.opened += 1
                page = Page()
                self.pages.append(page)
                return page

        context = Context()

        def open_it():
            time.sleep(0.2)
            context.pages.append(Page())

        thread = threading.Thread(target=open_it)
        thread.start()
        try:
            result = run_coroutine(
                lambda: open_start_page(
                    'env', context, {'url': 'https://example.com/'}, asyncio.Event(),
                    asyncio.Event(), 'opening_start_page', lambda: 1,
                )
            )
        finally:
            thread.join()
        self.assertEqual(result, 'loaded')
        self.assertEqual(context.opened, 0, 'the manager opened a window of its own')

    def test_the_manager_opens_a_page_when_the_kernel_opens_no_window(self):
        """A kernel without a window still leaves the user with a browser."""
        open_start_page = self.build(window_wait=0.2)

        class Page:
            url = 'about:blank'

            async def goto(self, *_args, **_kwargs):
                return type('Response', (), {'status': 200})()

        class Context:
            def __init__(self):
                self.pages = []
                self.opened = 0

            async def new_page(self):
                self.opened += 1
                page = Page()
                self.pages.append(page)
                return page

        context = Context()
        result = run_coroutine(
            lambda: open_start_page(
                'env', context, {'url': 'https://example.com/'}, asyncio.Event(),
                asyncio.Event(), 'opening_start_page', lambda: 1,
            )
        )
        self.assertEqual(result, 'loaded')
        self.assertEqual(context.opened, 1)


class KernelProcessFloodTests(unittest.TestCase):
    """The flood is told by the speed of the kernel while it opens the start page.

    The first reading only tells how many processes the kernel uses. A kernel
    that works starts with a handful of them, so counting that as a flood gave
    up the start page of every environment and killed the kernel. A kernel that
    was killed leaves a half written session behind, and the browser restored
    the windows of the last time when it was started again.

    The speed is only looked at while the start page is opened. A user who
    opens a handful of tabs starts a handful of renderers within a second, and
    that is not a flood: seven tabs that all loaded whoer.net took the kernel
    from 32 processes to 36 and then to 42, and the environment was closed
    while every page was showing what it should.
    """

    def setUp(self):
        self.namespace = {
            'KERNEL_PROCESS_LIMIT': 100,
            'KERNEL_PROCESS_GROWTH': 4,
            'KERNEL_PROCESS_GROWTH_FLOOR': 20,
            'KERNEL_PROCESS_GROWTH_STAGE': 'opening_start_page',
        }
        self.flooding = load_function('kernel_process_flooding', self.namespace)

    def test_the_first_reading_is_not_a_flood(self):
        self.assertFalse(self.flooding(22, None, 'opening_start_page'))
        self.assertFalse(self.flooding(45, None, 'browser_running'))

    def test_a_kernel_that_grows_fast_while_the_start_page_opens_is_a_flood(self):
        self.assertTrue(self.flooding(24, 20, 'opening_start_page'))
        self.assertTrue(self.flooding(41, 20, 'opening_start_page'))

    def test_a_kernel_that_grows_fast_while_the_browser_runs_is_no_flood(self):
        self.assertFalse(self.flooding(36, 32, 'browser_running'))
        self.assertFalse(self.flooding(42, 36, 'browser_running'))

    def test_a_kernel_that_keeps_the_same_number_is_no_flood(self):
        self.assertFalse(self.flooding(20, 20, 'opening_start_page'))
        self.assertFalse(self.flooding(21, 20, 'opening_start_page'))

    def test_a_kernel_with_too_many_processes_is_a_flood(self):
        self.assertTrue(self.flooding(101, 101, 'browser_running'))
        self.assertTrue(self.flooding(101, 101, 'opening_start_page'))


class EmptyPageTests(unittest.TestCase):
    """The empty windows that the start leaves behind are closed."""

    def setUp(self):
        self.namespace = {
            'EMPTY_PAGE_URLS': ('about:blank', 'chrome://newtab', 'chrome://new-tab-page'),
            'append_worker_diagnostic': lambda event, **fields: None,
        }
        self.is_empty = load_function('is_empty_page_url', self.namespace)
        self.close_empty = load_function('close_empty_pages', self.namespace)

    def test_the_empty_pages_are_told_apart(self):
        self.assertTrue(self.is_empty('about:blank'))
        self.assertTrue(self.is_empty('chrome://newtab/'))
        self.assertTrue(self.is_empty('chrome://new-tab-page/'))
        self.assertFalse(self.is_empty('https://example.com/'))

    def test_the_empty_pages_are_closed(self):
        class Page:
            def __init__(self, url):
                self.url = url
                self.closed = False

            async def close(self):
                self.closed = True

        start = Page('https://example.com/')
        empty = Page('chrome://newtab/')
        blank = Page('about:blank')

        class Context:
            pages = [start, empty, blank]

        closed = run_coroutine(
            lambda: self.close_empty(Context(), 'env', 'opening_start_page', lambda: 1)
        )
        self.assertEqual(len(closed), 2)
        self.assertTrue(empty.closed)
        self.assertTrue(blank.closed)
        self.assertFalse(start.closed)

    def test_the_last_page_is_never_closed(self):
        """A browser without a page shows nothing, so the pages stay."""
        class Page:
            def __init__(self, url):
                self.url = url
                self.closed = False

            async def close(self):
                self.closed = True

        only = Page('chrome://newtab/')

        class Context:
            pages = [only]

        closed = run_coroutine(
            lambda: self.close_empty(Context(), 'env', 'opening_start_page', lambda: 1)
        )
        self.assertEqual(closed, [])
        self.assertFalse(only.closed)


class SessionLayoutTests(unittest.TestCase):
    """The window layout of the last run is thrown away.

    The browser restores the windows of the last time when it is started
    again, and it restores them twice over. Every start brought back twice
    as many windows as the last one had, and the windows of the environment
    piled up until the machine could not carry them any more.
    """

    def setUp(self):
        self.namespace = {
            'Path': Path,
            'json': json,
            'append_worker_diagnostic': lambda event, **fields: None,
        }
        self.clear = load_function('clear_session_layout', self.namespace)

    def build_profile(self):
        root = Path(tempfile.mkdtemp(prefix='r0-session-'))
        for name in ('Sessions', 'Sessions_Encrypted'):
            (root / 'Default' / name).mkdir(parents=True)
            (root / 'Default' / name / 'Session_1').write_text('x', encoding='utf-8')
            (root / 'Default' / name / 'Tabs_1').write_text('x', encoding='utf-8')
        (root / 'Default' / 'Preferences').write_text(
            json.dumps({'profile': {'exit_type': 'Normal'}}), encoding='utf-8'
        )
        return root

    def test_the_windows_of_the_last_run_are_thrown_away(self):
        root = self.build_profile()
        self.assertEqual(self.clear(root), 4)
        for name in ('Sessions', 'Sessions_Encrypted'):
            self.assertEqual(list((root / 'Default' / name).iterdir()), [])

    def test_the_data_of_the_environment_stays(self):
        """The cookies and the storage of the sites are in other files."""
        root = self.build_profile()
        (root / 'Default' / 'Cookies').write_text('cookies', encoding='utf-8')
        self.clear(root)
        self.assertTrue((root / 'Default' / 'Cookies').exists())

    def test_a_profile_without_a_session_is_left_alone(self):
        root = Path(tempfile.mkdtemp(prefix='r0-session-'))
        (root / 'Default').mkdir(parents=True)
        self.assertEqual(self.clear(root), 0)


if __name__ == '__main__':
    unittest.main()
