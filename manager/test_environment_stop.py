"""Tests for the environment that the user closes.

The environment that the user closes used to be reported as an interrupted
worker, because the heartbeat of the worker stopped while the browser was
closed. The user then saw "浏览器工作进程已中断，请重新启动" right after a
normal close, which reads like a crash of the browser.

The same closing also froze the heartbeat, because the close of the browser
blocked the event loop of the worker, and the frozen heartbeat is what the
manager reads as a worker that is gone.
"""
import ast
import asyncio
import sqlite3
import threading
import time
import unittest
from pathlib import Path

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


class ProfileTable:
    """A small stand in for the table of the environments."""

    def __init__(self):
        self.connection = sqlite3.connect(':memory:')
        self.connection.row_factory = sqlite3.Row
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
        self.connection.execute(
            'INSERT INTO profiles(id,status,heartbeat,cdp,error) VALUES (?,?,?,?,?)',
            (profile_id, status, heartbeat, cdp, error),
        )
        self.connection.commit()

    def get(self, profile_id):
        row = self.connection.execute(
            'SELECT * FROM profiles WHERE id=?', (profile_id,)
        ).fetchone()
        return dict(row)


class InterruptedProfileTests(unittest.TestCase):
    def setUp(self):
        self.table = ProfileTable()
        self.mark = load_function(
            'mark_interrupted_profiles',
            {
                'db': lambda: self.table,
                'time': time,
                'HEARTBEAT_STALE_SECONDS': 20,
                'HEARTBEAT_STOP_STALE_SECONDS': 45,
            },
        )

    def test_closing_environment_is_not_reported_as_interrupted(self):
        now = time.time()
        self.table.add('closing', 'stopping', now - 60, cdp='1234')
        self.mark(now)
        row = self.table.get('closing')
        self.assertEqual(row['status'], 'stopped')
        self.assertEqual(row['error'], '')
        self.assertEqual(row['cdp'], '')

    def test_closing_environment_keeps_its_own_error_when_it_is_alive(self):
        now = time.time()
        self.table.add('closing', 'stopping', now - 5)
        self.mark(now)
        self.assertEqual(self.table.get('closing')['status'], 'stopping')

    def test_running_environment_without_a_worker_is_reported_as_interrupted(self):
        now = time.time()
        self.table.add('gone', 'running', now - 60, cdp='1234')
        self.mark(now)
        row = self.table.get('gone')
        self.assertEqual(row['status'], 'error')
        self.assertEqual(row['error'], '浏览器工作进程已中断，请重新启动')

    def test_starting_environment_without_a_worker_is_reported_as_interrupted(self):
        now = time.time()
        self.table.add('gone', 'starting', now - 60)
        self.mark(now)
        self.assertEqual(self.table.get('gone')['status'], 'error')

    def test_running_environment_with_a_worker_is_left_alone(self):
        now = time.time()
        self.table.add('alive', 'running', now - 1, cdp='1234')
        self.mark(now)
        row = self.table.get('alive')
        self.assertEqual(row['status'], 'running')
        self.assertEqual(row['error'], '')
        self.assertEqual(row['cdp'], '1234')

    def test_stopped_environment_is_left_alone(self):
        now = time.time()
        self.table.add('done', 'stopped', now - 600, error='旧提示')
        self.mark(now)
        self.assertEqual(self.table.get('done')['status'], 'stopped')


class CloseKernelBrowserTests(unittest.TestCase):
    """The close of the browser must not freeze the heartbeat of the worker."""

    def test_the_close_lets_the_heartbeat_run(self):
        close = load_function(
            'close_kernel_browser',
            {'asyncio': asyncio, 'time': time, 'kill_kernel_tree': lambda process: None},
        )

        class Process:
            def __init__(self):
                self.checks = 0

            def poll(self):
                self.checks += 1
                return 0 if self.checks > 3 else None

            def terminate(self):
                raise AssertionError('the browser should have closed by itself')

        class Channel:
            def __init__(self):
                self.closed = False

            def close_browser(self):
                self.closed = True

        async def scenario():
            ticks = []
            done = asyncio.Event()

            async def heartbeat():
                while not done.is_set():
                    ticks.append(time.monotonic())
                    await asyncio.sleep(0.05)

            pulse = asyncio.create_task(heartbeat())
            try:
                await close(None, None, Process(), timeout=5, channel=Channel())
            finally:
                done.set()
                await pulse
            return ticks

        # The loop runs in a thread of its own, because another test may leave
        # a running loop behind in this one.
        ticks = run_coroutine(scenario)
        self.assertTrue(ticks, 'the heartbeat did not run during the close of the browser')


class WorkerStopStateTests(unittest.TestCase):
    def test_the_worker_clears_the_error_when_it_stops(self):
        updates = [
            node.value
            for node in ast.walk(SOURCE)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and "status='stopped'" in node.value
        ]
        self.assertTrue(updates, 'the worker does not write the stopped state')
        for value in updates:
            self.assertIn("error=''", value)
            self.assertIn("cdp=''", value)

    def test_the_state_of_an_environment_is_written_as_a_string(self):
        """SQLite reads a double quoted name as the column of that name.

        The table of the environments has a column called error and a column
        called cdp, so ``status="error"`` wrote the old error text into the
        status and left the old cdp address in place.
        """
        offenders = []
        for node in ast.walk(SOURCE):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            text = node.value
            if 'profiles' not in text or 'UPDATE' not in text.upper():
                continue
            for column in ('status', 'error', 'cdp'):
                if f'{column}="' in text:
                    offenders.append(text)
        self.assertEqual(offenders, [], 'the state of an environment is not written as a string')


class StuckWorkerTests(unittest.TestCase):
    """A worker that stays behind holds the environment for ever.

    Every run left a worker process behind, so the next start of the same
    environment found another one still running.
    """

    def test_a_browser_that_refuses_to_end_is_ended(self):
        trees = []

        def kill_kernel_tree(process):
            trees.append(process)

        close = load_function(
            'close_kernel_browser',
            {'asyncio': asyncio, 'time': time, 'kill_kernel_tree': kill_kernel_tree},
        )

        class Process:
            def __init__(self):
                self.terminated = 0
                self.killed = 0

            def poll(self):
                return 0 if self.killed else None

            def terminate(self):
                self.terminated += 1

            def kill(self):
                self.killed += 1

        class Channel:
            def close_browser(self):
                return True

        process = Process()
        ticks = []

        async def scenario():
            async def heartbeat():
                while True:
                    ticks.append(1)
                    await asyncio.sleep(0.05)

            pulse = asyncio.create_task(heartbeat())
            try:
                await close(None, None, process, timeout=1, channel=Channel())
            finally:
                pulse.cancel()
                try:
                    await pulse
                except asyncio.CancelledError:
                    pass

        run_coroutine(scenario)
        self.assertEqual(process.terminated, 1)
        self.assertEqual(process.killed, 1)
        self.assertEqual(len(trees), 1, 'the processes of the kernel were left behind')
        self.assertTrue(ticks, 'the heartbeat did not run during the close of the browser')

    def test_the_driver_of_the_browser_is_stopped_within_a_bound(self):
        text = Path(__file__).with_name('server.py').read_text(encoding='utf-8-sig')
        self.assertIn('asyncio.wait_for(playwright.stop()', text)

    def test_the_worker_ends_its_process_when_it_is_done(self):
        text = Path(__file__).with_name('server.py').read_text(encoding='utf-8-sig')
        self.assertIn('os._exit(0)', text)

    def test_the_clean_up_has_a_watch_dog(self):
        """The clean up of a worker may hang, and then it holds the environment."""
        worker = next(
            item
            for item in SOURCE.body
            if isinstance(item, ast.AsyncFunctionDef) and item.name == 'worker'
        )
        finally_blocks = [
            node
            for node in ast.walk(worker)
            if isinstance(node, ast.Try) and node.finalbody
        ]
        self.assertTrue(finally_blocks, 'the worker has no clean up')
        text = Path(__file__).with_name('server.py').read_text(encoding='utf-8-sig')
        self.assertIn('WORKER_CLEANUP_TIMEOUT', text)
        self.assertIn('threading.Timer(WORKER_CLEANUP_TIMEOUT', text)

    def test_the_browser_is_closed_in_every_case(self):
        """The browser is also closed when the user closed the window by hand.

        The browser process can be waiting after its window is gone. The
        worker waits for it and ends it, so the worker does not stay behind.
        """
        worker = next(
            item
            for item in SOURCE.body
            if isinstance(item, ast.AsyncFunctionDef) and item.name == 'worker'
        )
        guarded = []
        for parent in ast.walk(worker):
            for child in ast.iter_child_nodes(parent):
                if (
                    isinstance(child, ast.Call)
                    and isinstance(child.func, ast.Name)
                    and child.func.id == 'close_kernel_browser'
                    and isinstance(parent, ast.If)
                ):
                    guarded.append(parent)
        self.assertEqual(guarded, [], 'the browser is only closed in some cases')


class KernelLogTests(unittest.TestCase):

    def test_the_kernel_writes_its_own_log(self):
        text = Path(__file__).with_name('server.py').read_text(encoding='utf-8-sig')
        self.assertIn("open(DATA / 'kernel.log', 'ab')", text)
        self.assertNotIn("open(DATA / 'workers.log', 'ab')", text)

    def test_the_records_of_the_manager_stay_in_the_structured_log(self):
        text = Path(__file__).with_name('server.py').read_text(encoding='utf-8-sig')
        self.assertIn("(DATA / 'workers.log').open('a'", text)


if __name__ == '__main__':
    unittest.main()
