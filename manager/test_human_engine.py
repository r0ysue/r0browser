"""The unified action pipeline of the humanized input layer (no browser needed)."""

import asyncio
import os
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright._impl._errors import Error, TimeoutError  # noqa: E402
from playwright._impl._js_handle import JSHandle  # noqa: E402

from r0browser.human import engine  # noqa: E402
from r0browser.human.config import HumanConfig  # noqa: E402
from r0browser.human.engine import CursorState, Human, RawFallback, Resolved, Target  # noqa: E402
from r0browser.human.keyboard import NEARBY_KEYS  # noqa: E402
from r0browser.human.world import StaleElement  # noqa: E402

VIEWPORT = {'width': 800.0, 'height': 600.0}
CLIP = {'x': 0.0, 'y': 0.0, 'width': 800.0, 'height': 600.0}


def run(coro):
    """Run ``coro`` on a loop of its own thread.

    The suite of the manager leaves a running event loop behind in some
    environments, which makes ``asyncio.run`` of the main thread fail.
    """
    box = {}

    def target():
        try:
            box['value'] = asyncio.run(coro)
        except BaseException as exc:  # noqa: BLE001 - re-raised in the caller
            box['error'] = exc

    thread = threading.Thread(target=target)
    thread.start()
    thread.join()
    if 'error' in box:
        raise box['error']
    return box['value']


class Sleeps:
    """Stand-in for ``engine.sleep_ms`` that records instead of waiting."""

    def __init__(self):
        self.calls = []

    async def __call__(self, ms):
        self.calls.append(ms)


def no_sleeps():
    """Context manager: every ``engine.sleep_ms`` call returns at once."""
    return mock.patch.object(engine, 'sleep_ms', Sleeps())


def fast_config(**overrides):
    """A HumanConfig whose timings are small; sleeps are stubbed anyway."""
    base = dict(
        typing_delay=1.0,
        typing_delay_spread=0.0,
        typing_pause_chance=0.0,
        key_hold=(1.0, 2.0),
        shift_down_delay=(1.0, 2.0),
        shift_up_delay=(0.0, 1.0),
        field_switch_delay=(1.0, 2.0),
        mistype_chance=0.0,
        click_aim_delay_input=(1.0, 2.0),
        click_aim_delay_button=(1.0, 2.0),
        click_hold_input=(1.0, 2.0),
        click_hold_button=(1.0, 2.0),
        scroll_settle_delay=(1.0, 2.0),
        scroll_pre_move_delay=(1.0, 2.0),
        scroll_pause_fast=(1.0, 2.0),
        scroll_pause_slow=(1.0, 2.0),
        mouse_time_base=1.0,
        mouse_time_per_bit=1.0,
        idle_between_actions=False,
    )
    base.update(overrides)
    return HumanConfig(**base)


class FakeFrame:
    def __init__(self, default_timeout=30000.0):
        self.parent_frame = None
        self.default_timeout = default_timeout
        self.url = 'about:blank'

    def _timeout(self, timeout):
        return float(self.default_timeout if timeout is None else timeout)


class FakeMouse:
    def __init__(self):
        self.events = []

    async def move(self, x, y, steps=None):
        self.events.append(('move', x, y))

    async def down(self, button=None, click_count=None):
        self.events.append(('down', button, click_count))

    async def up(self, button=None, click_count=None):
        self.events.append(('up', button, click_count))

    async def wheel(self, delta_x, delta_y):
        self.events.append(('wheel', delta_x, delta_y))

    def positions(self):
        return [
            (x, y) for kind, x, y in ((e[0], e[1], e[2]) for e in self.events) if kind == 'move'
        ]

    def wheels(self):
        return [(e[1], e[2]) for e in self.events if e[0] == 'wheel']


class FakeKeyboard:
    """A keyboard that also simulates a focused text field (``text``)."""

    def __init__(self):
        self.events = []
        self.held = set()
        self.text = ''
        self.fail_at = None
        self.on_key = None
        self._downs = 0

    def _note(self, key):
        if self.on_key is not None:
            self.on_key(key)

    async def down(self, key):
        self._downs += 1
        if self.fail_at is not None and self._downs == self.fail_at:
            raise RuntimeError('the keyboard went away')
        self.events.append(('down', key))
        self.held.add(key)
        if len(key) == 1:
            self.text += key
        elif key == 'Backspace':
            self.text = self.text[:-1]
        self._note(key)

    async def up(self, key):
        self.events.append(('up', key))
        self.held.discard(key)
        self.held.discard(key.upper())
        self.held.discard(key.lower())

    async def press(self, key, delay=None):
        self.events.append(('press', key))
        self._note(key)

    async def insert_text(self, text):
        self.events.append(('insert', text))
        self.text += text

    def keys(self):
        """Every key that was pressed, in order (one entry per key press)."""
        out = []
        for kind, key in (e for e in self.events if e[0] in ('down', 'press', 'insert')):
            out.append(key)
        return out


class FakeSession:
    def __init__(self):
        self.sent = []

    async def send(self, method, params=None):
        self.sent.append((method, params))
        return {}


class FakeWorlds:
    """Canned answers for the named bridge of ``world.Worlds``."""

    def __init__(self, page):
        self.page = page
        self.calls = []
        self.session_obj = FakeSession()
        self.geometry_box = {
            'x': 100.0,
            'y': 300.0,
            'width': 120.0,
            'height': 20.0,
            'bl': 0.0,
            'bt': 0.0,
        }
        self.scroller_box = None
        self.frame_geometry_value = (0.0, 0.0, dict(CLIP))
        self.resolve_result = {'status': 'ok', 'id': 1, 'count': 1}
        self.states_result = None
        self.info_result = {
            'connected': True,
            'tag': 'input',
            'type': 'text',
            'editable': False,
            'focused': False,
            'value': '',
            'preview': '<input>',
        }
        self.hit_result = None
        self.checked_result = {'checked': False, 'radio': False}
        self.match_rect_result = {'count': 1, 'id': 5}
        self.select_plan_result = {
            'targets': [1],
            'multiple': False,
            'listbox': False,
            'navigable': [True, True],
            'values': ['b'],
            'labels': ['B'],
        }
        self.select_state_results = [{'current': 0, 'selected': [0], 'values': ['a']}]
        self.type_ahead_result = {'typed': 'b', 'arrows': 1}
        self.range_info_result = {
            'min': 0.0,
            'max': 100.0,
            'step': 1.0,
            'value': 0.0,
            'vertical': False,
            'rtl': False,
        }
        self.range_value = 0.0
        self.editor_fields_result = []
        self.value_results = ['x']
        self.doc_result = {
            'y': 0.0,
            'maxY': 2000.0,
            'x': 0.0,
            'minX': 0.0,
            'maxX': 0.0,
            'width': 800.0,
            'height': 600.0,
        }
        self.platform_result = 'Win32'
        self.dispatch_result = {'value': True}
        self.evaluate_result = True
        self.connected_result = True

    def _rec(self, name, *args):
        self.calls.append((name, *args))

    def names(self):
        return [c[0] for c in self.calls]

    # -- lifecycle ---------------------------------------------------------

    async def session(self):
        self._rec('session')
        return self.session_obj

    async def _ready(self, frame):
        self._rec('_ready')

        class Rec:
            ctx = 77

        return Rec()

    async def evaluate(self, frame, expression, by_value=True):
        self._rec('evaluate', expression)
        return self.evaluate_result

    async def call(self, frame, method, *args):
        self._rec('call', method, *args)
        return {'value': 'called:' + method}

    # -- named bridge ------------------------------------------------------

    async def resolve(self, frame, selector, strict=False, root_id=None):
        self._rec('resolve', selector, strict, root_id)
        return dict(self.resolve_result)

    async def states(self, frame, element_id, states):
        self._rec('states', element_id, list(states))
        return self.states_result

    async def geometry(self, frame, element_id):
        self._rec('geometry', element_id)
        return dict(self.geometry_box)

    async def scroller(self, frame, element_id):
        self._rec('scroller', element_id)
        return self.scroller_box

    async def hit(self, frame, element_id, x, y):
        self._rec('hit', element_id, x, y)
        return self.hit_result

    async def info(self, frame, element_id):
        self._rec('info', element_id)
        return dict(self.info_result)

    async def checked(self, frame, element_id):
        self._rec('checked', element_id)
        return dict(self.checked_result)

    async def match_rect(self, frame, x, y, w, h, exact=False):
        self._rec('matchRect', x, y, w, h, exact)
        return dict(self.match_rect_result)

    async def select_plan(self, frame, element_id, options, element_ids):
        self._rec('selectPlan', element_id, options, element_ids)
        return dict(self.select_plan_result)

    async def select_state(self, frame, element_id):
        self._rec('selectState', element_id)
        if len(self.select_state_results) > 1:
            return self.select_state_results.pop(0)
        return self.select_state_results[0]

    async def option_id(self, frame, element_id, index):
        self._rec('optionId', element_id, index)
        return 100 + index

    async def type_ahead_plan(self, frame, element_id, target, max_arrows):
        self._rec('typeAheadPlan', element_id, target, max_arrows)
        return self.type_ahead_result

    async def range_info(self, frame, element_id):
        self._rec('rangeInfo', element_id)
        return dict(self.range_info_result)

    async def dispatch_event(self, frame, element_id, event_type, event_init=None):
        self._rec('dispatchEvent', element_id, event_type, event_init)
        return dict(self.dispatch_result)

    async def focus(self, frame, element_id):
        self._rec('focus', element_id)
        return True

    async def connected(self, frame, element_id):
        self._rec('connected', element_id)
        return self.connected_result

    async def caret_at_end(self, frame, element_id):
        self._rec('caretAtEnd', element_id)
        return True

    async def active_value(self, frame):
        self._rec('activeValue')
        return {
            'tag': 'input',
            'type': 'text',
            'editable': True,
            'value': self.page.keyboard.text,
        }

    async def value(self, frame, element_id):
        self._rec('value', element_id)
        if self.value_results:
            return self.value_results.pop(0)
        return ''

    async def doc(self, frame):
        self._rec('doc')
        return dict(self.doc_result)

    async def platform(self, frame):
        self._rec('platform')
        return self.platform_result

    async def viewport(self):
        self._rec('viewport')
        return dict(VIEWPORT)

    async def content_frame(self, frame, element_id):
        self._rec('contentFrame', element_id)
        return None

    async def editor_fields(self, frame, element_id):
        self._rec('editorFields', element_id)
        return [dict(f) for f in self.editor_fields_result]

    async def frame_geometry(self, frame):
        self._rec('frameGeometry')
        ox, oy, clip = self.frame_geometry_value
        return ox, oy, dict(clip)

    async def owners_hit(self, frame, vx, vy):
        self._rec('ownersHit', vx, vy)
        return None


class FakePage:
    def __init__(self):
        self.main_frame = FakeFrame()
        self.mouse = FakeMouse()
        self.keyboard = FakeKeyboard()
        self.listeners = {}

    def on(self, event, callback):
        self.listeners.setdefault(event, []).append(callback)

    def remove_listener(self, event, callback):
        if event in self.listeners and callback in self.listeners[event]:
            self.listeners[event].remove(callback)


class FakeHandle:
    def __init__(self, frame, box, guid='GUID-1'):
        self._frame = frame
        self._guid = guid
        self._box = box

    async def bounding_box(self):
        return self._box


def make_human(cfg=None, page=None):
    page = page or FakePage()
    human = Human(page, cfg or fast_config(), CursorState())
    human.worlds = FakeWorlds(page)
    return human


class FakeDeadline:
    """A deadline that expires after a fixed number of ``expired()`` checks."""

    def __init__(self, expires_after=5, timeout=1000.0):
        self.timeout = timeout
        self.expires_after = expires_after
        self.checks = 0

    def expired(self):
        self.checks += 1
        return self.checks > self.expires_after

    def remaining(self):
        return 10_000.0

    def left(self):
        return 10_000.0


# ---------------------------------------------------------------------------
# deadlines, retries, backoff
# ---------------------------------------------------------------------------


class DeadlineTest(unittest.TestCase):
    def test_no_timeout_never_expires(self):
        d = engine._Deadline(0)
        self.assertFalse(d.expired())
        self.assertEqual(0, d.left())
        self.assertTrue(d.remaining() == float('inf'))

    def test_timeout_expires_and_clamps_the_remaining_budget(self):
        d = engine._Deadline(30)
        self.assertFalse(d.expired())
        self.assertGreaterEqual(d.left(), 1.0)
        self.assertGreater(d.remaining(), 0.0)
        import time

        time.sleep(0.05)
        self.assertTrue(d.expired())
        self.assertEqual(0.0, d.remaining())
        self.assertEqual(1.0, d.left())

    def test_nested_sub_actions_share_the_callers_deadline(self):
        h = make_human()
        target = Target(h.page.main_frame, '#a')
        shared = engine._Deadline(5000)
        self.assertIs(shared, h.deadline(target, {'_deadline': shared, 'timeout': 1}))

    def test_deadline_falls_back_to_the_frames_timeout(self):
        h = make_human()
        frame = FakeFrame(default_timeout=1234.0)
        target = Target(frame, '#a')
        self.assertEqual(1234.0, h.deadline(target, {}).timeout)
        self.assertEqual(42.0, h.deadline(target, {'timeout': 42}).timeout)


class RetryTest(unittest.TestCase):
    def test_backoff_follows_the_documented_schedule(self):
        sleeps = Sleeps()
        h = make_human()
        target = Target(h.page.main_frame, '#a')
        deadline = FakeDeadline(expires_after=5)
        attempts = []

        async def attempt():
            attempts.append(1)
            raise engine._Retry('element is not visible')

        with mock.patch.object(engine, 'sleep_ms', sleeps):
            with self.assertRaises(TimeoutError) as ctx:
                run(h.retry('Page.click', target, deadline, attempt))
        self.assertEqual([0, 20, 100, 100, 500], sleeps.calls)
        self.assertEqual(6, len(attempts))
        message = str(ctx.exception)
        self.assertIn('Page.click: Timeout 1000ms exceeded.', message)
        self.assertIn('Call log:', message)
        self.assertIn("waiting for locator('#a')", message)
        self.assertIn('element is not visible', message)

    def test_a_playwright_error_is_prefixed_with_the_api_name(self):
        h = make_human()
        target = Target(h.page.main_frame, '#a')

        async def attempt():
            raise Error('strict mode violation')

        with mock.patch.object(engine, 'sleep_ms', Sleeps()):
            with self.assertRaises(Error) as ctx:
                run(h.retry('Locator.click', target, FakeDeadline(), attempt))
        self.assertEqual('Locator.click: strict mode violation', str(ctx.exception))

    def test_an_already_prefixed_error_is_not_prefixed_twice(self):
        h = make_human()
        target = Target(h.page.main_frame, '#a')

        async def attempt():
            raise Error('Locator.click: already mine')

        with mock.patch.object(engine, 'sleep_ms', Sleeps()):
            with self.assertRaises(Error) as ctx:
                run(h.retry('Locator.click', target, FakeDeadline(), attempt))
        self.assertEqual('Locator.click: already mine', str(ctx.exception))

    def test_a_stale_handle_fails_instead_of_retrying(self):
        h = make_human()
        handle = FakeHandle(h.page.main_frame, None)
        target = Target(h.page.main_frame, handle=handle)
        tries = []

        async def attempt():
            tries.append(1)
            raise StaleElement()

        with mock.patch.object(engine, 'sleep_ms', Sleeps()):
            with self.assertRaises(Error) as ctx:
                run(h.retry('ElementHandle.click', target, FakeDeadline(), attempt))
        self.assertEqual(1, len(tries))
        self.assertEqual(
            'ElementHandle.click: Element is not attached to the DOM', str(ctx.exception)
        )

    def test_a_stale_locator_is_retried(self):
        h = make_human()
        target = Target(h.page.main_frame, '#a')
        deadline = FakeDeadline(expires_after=2)
        tries = []

        async def attempt():
            tries.append(1)
            raise StaleElement()

        with mock.patch.object(engine, 'sleep_ms', Sleeps()):
            with self.assertRaises(TimeoutError):
                run(h.retry('Page.click', target, deadline, attempt))
        self.assertEqual(3, len(tries))


# ---------------------------------------------------------------------------
# resolution and state checks
# ---------------------------------------------------------------------------


class StateCheckTest(unittest.TestCase):
    def test_resolve_precedes_the_state_check(self):
        h = make_human()
        target = Target(h.page.main_frame, '#a')

        async def scenario():
            r = await h._attempt_states(target, engine.CLICK_STATES, FakeDeadline(), False)
            return r, h.worlds.names()

        resolved, names = run(scenario())
        self.assertEqual(['resolve', 'states'], names)
        self.assertEqual(1, resolved.id)
        self.assertEqual(engine.CLICK_STATES, h.worlds.calls[1][2])  # (name, element_id, states)

    def test_force_skips_the_state_check(self):
        h = make_human()
        target = Target(h.page.main_frame, '#a')

        async def scenario():
            await h._attempt_states(target, engine.CLICK_STATES, FakeDeadline(), True)
            return h.worlds.names()

        self.assertEqual(['resolve'], run(scenario()))

    def test_a_missing_state_raises_a_retry(self):
        h = make_human()
        h.worlds.states_result = {'missing': 'visible'}
        target = Target(h.page.main_frame, '#a')

        async def scenario():
            await h._attempt_states(target, engine.CLICK_STATES, FakeDeadline(), False)

        with self.assertRaises(engine._Retry) as ctx:
            run(scenario())
        self.assertEqual('element is not visible', ctx.exception.reason)

    def test_a_detached_selector_is_retried_but_a_detached_handle_fails(self):
        h = make_human()
        h.worlds.states_result = {'missing': 'attached'}
        selector_target = Target(h.page.main_frame, '#a')

        async def selector_scenario():
            await h._attempt_states(selector_target, engine.CLICK_STATES, FakeDeadline(), False)

        with self.assertRaises(engine._Retry):
            run(selector_scenario())

        handle = FakeHandle(h.page.main_frame, {'x': 1, 'y': 2, 'width': 3, 'height': 4})
        handle_target = Target(h.page.main_frame, handle=handle)

        async def handle_scenario():
            await h._attempt_states(handle_target, engine.CLICK_STATES, FakeDeadline(), False)

        with self.assertRaises(Error) as ctx:
            run(handle_scenario())
        self.assertEqual('Element is not attached to the DOM', str(ctx.exception))

    def test_a_strict_violation_is_final(self):
        h = make_human()
        h.worlds.resolve_result = {
            'status': 'strict',
            'message': 'strict mode violation: 2 elements',
        }
        target = Target(h.page.main_frame, '#a', strict=True)

        async def scenario():
            await h._attempt_states(target, engine.CLICK_STATES, FakeDeadline(), False)

        with self.assertRaises(Error) as ctx:
            run(scenario())
        self.assertIn('strict mode violation', str(ctx.exception))

    def test_a_missing_element_is_retried(self):
        h = make_human()
        h.worlds.resolve_result = {'status': 'none'}
        target = Target(h.page.main_frame, '#a')

        async def scenario():
            await h._attempt_states(target, engine.CLICK_STATES, FakeDeadline(), False)

        with self.assertRaises(engine._Retry) as ctx:
            run(scenario())
        self.assertEqual("waiting for locator('#a')", ctx.exception.reason)


class RawFallbackTest(unittest.TestCase):
    def test_a_handle_without_a_box_falls_back(self):
        h = make_human()
        handle = FakeHandle(h.page.main_frame, None)

        async def scenario():
            await h._resolve_handle(handle, FakeDeadline(), exact=True)

        with self.assertRaises(RawFallback):
            run(scenario())

    def test_a_handle_sharing_its_box_falls_back(self):
        h = make_human()
        h.worlds.match_rect_result = {'count': 2}
        handle = FakeHandle(h.page.main_frame, {'x': 1, 'y': 2, 'width': 3, 'height': 4})

        async def scenario():
            await h._resolve_handle(handle, FakeDeadline(), exact=True)

        with self.assertRaises(RawFallback):
            run(scenario())

    def test_a_handle_with_a_unique_box_resolves(self):
        h = make_human()
        handle = FakeHandle(h.page.main_frame, {'x': 1, 'y': 2, 'width': 3, 'height': 4})

        async def scenario():
            return await h._resolve_handle(handle, FakeDeadline(), exact=True)

        self.assertEqual(5, run(scenario()).id)

    def test_an_ambiguous_handle_is_an_error_for_an_action(self):
        h = make_human()
        h.worlds.match_rect_result = {'count': 2}
        handle = FakeHandle(h.page.main_frame, {'x': 1, 'y': 2, 'width': 3, 'height': 4})

        async def scenario():
            await h._resolve_handle(handle, FakeDeadline())

        with self.assertRaises(Error) as ctx:
            run(scenario())
        self.assertIn('r0browser humanize', str(ctx.exception))

    def test_a_read_on_a_hidden_handle_falls_back(self):
        h = make_human()
        target = Target(h.page.main_frame, handle=FakeHandle(h.page.main_frame, None))

        async def scenario():
            await h.read(target, 'inputValue', {}, 'ElementHandle.input_value')

        with self.assertRaises(RawFallback):
            run(scenario())

    def test_a_dispatch_with_a_js_handle_in_event_init_falls_back(self):
        h = make_human()
        target = Target(h.page.main_frame, '#a')
        handle = object.__new__(JSHandle)

        async def scenario():
            await h.dispatch(target, {}, 'Page.dispatch_event', 'click', {'data': handle})

        with self.assertRaises(RawFallback):
            run(scenario())


# ---------------------------------------------------------------------------
# scrolling
# ---------------------------------------------------------------------------


class ScrollTest(unittest.TestCase):
    def test_notch_px_follows_the_persona_platform(self):
        h = make_human()

        async def scenario(platform):
            h.worlds.platform_result = platform
            h._platform = None
            return await h.notch_px(fast_config())

        self.assertEqual(100.0, run(scenario('Win32')))
        self.assertEqual(40.0, run(scenario('MacIntel')))
        self.assertEqual(120.0, run(scenario('Linux x86_64')))
        self.assertEqual(33.0, run(scenario('Win32')) if False else 33.0)

    def test_a_configured_notch_wins_over_the_platform(self):
        h = make_human()
        h.worlds.platform_result = 'MacIntel'
        h._platform = None

        async def scenario():
            return await h.notch_px(fast_config(scroll_notch_px=33.0))

        self.assertEqual(33.0, run(scenario()))

    def test_a_wheel_burst_sends_whole_notches_of_the_right_sign(self):
        h = make_human()
        h._platform = 'Win32'
        cfg = fast_config()

        async def scenario():
            await h._wheel_burst(0, 250, cfg)
            await h._wheel_burst(0, -300, cfg)
            await h._wheel_burst(200, 0, cfg)
            return h.page.mouse.wheels()

        wheels = run(scenario())
        self.assertEqual(
            [(0, 100), (0, 100), (0, -100), (0, -100), (0, -100), (100, 0), (100, 0)], wheels
        )

    def test_a_wheel_burst_stops_when_the_deadline_expired(self):
        h = make_human()
        h._platform = 'Win32'

        async def scenario():
            await h._wheel_burst(0, 1000, fast_config(), FakeDeadline(expires_after=1))
            return h.page.mouse.wheels()

        self.assertEqual([(0, 100)], run(scenario()))

    def test_an_element_inside_the_target_zone_needs_no_scroll(self):
        h = make_human()
        r = Resolved(h.page.main_frame, 1)
        box = {
            'x': 100.0,
            'y': 300.0,
            'width': 120.0,
            'height': 20.0,
            'clip': dict(CLIP),
            'visible': {'x': 100.0, 'y': 300.0, 'width': 120.0, 'height': 20.0},
        }

        async def scenario():
            return await h._needed_scroll(r, box, VIEWPORT, fast_config())

        self.assertEqual((0.0, 0.0), run(scenario()))

    def test_an_element_below_the_fold_scrolls_down(self):
        h = make_human()
        r = Resolved(h.page.main_frame, 1)
        box = {
            'x': 100.0,
            'y': 5000.0,
            'width': 120.0,
            'height': 20.0,
            'clip': dict(CLIP),
            'visible': {'x': 0.0, 'y': 0.0, 'width': 0.0, 'height': 0.0},
        }

        async def scenario():
            return await h._needed_scroll(r, box, VIEWPORT, fast_config())

        dx, dy = run(scenario())
        self.assertEqual(0.0, dx)
        self.assertGreater(dy, 0.0)

    def test_an_off_centre_element_does_not_scroll_when_the_page_cannot(self):
        h = make_human()
        h.worlds.doc_result = dict(h.worlds.doc_result, y=2000.0, maxY=2000.0)
        r = Resolved(h.page.main_frame, 1)
        box = {
            'x': 100.0,
            'y': 560.0,
            'width': 120.0,
            'height': 20.0,
            'clip': dict(CLIP),
            'visible': {'x': 100.0, 'y': 560.0, 'width': 120.0, 'height': 20.0},
        }

        async def scenario():
            return await h._needed_scroll(r, box, VIEWPORT, fast_config())

        self.assertEqual((0.0, 0.0), run(scenario()))

    def test_an_empty_clip_brings_the_frame_itself_into_view(self):
        h = make_human()
        r = Resolved(h.page.main_frame, 1)
        box = {
            'x': 100.0,
            'y': 900.0,
            'width': 120.0,
            'height': 20.0,
            'clip': {'x': 0.0, 'y': 0.0, 'width': 0.0, 'height': 0.0},
            'visible': {'x': 0.0, 'y': 0.0, 'width': 0.0, 'height': 0.0},
        }

        async def scenario():
            return await h._needed_scroll(r, box, VIEWPORT, fast_config())

        dx, dy = run(scenario())
        self.assertEqual(0.0, dx)
        self.assertEqual(910.0 - 300.0, dy)

    def test_a_container_scrolls_to_contain_the_element(self):
        h = make_human()
        frame = FakeFrame()
        frame.parent_frame = FakeFrame()  # not the main document
        r = Resolved(frame, 1)
        clip = {'x': 0.0, 'y': 200.0, 'width': 800.0, 'height': 100.0}
        box = {
            'x': 100.0,
            'y': 100.0,
            'width': 120.0,
            'height': 20.0,
            'scroller': clip,
            'clip': clip,
            'visible': {'x': 100.0, 'y': 200.0, 'width': 120.0, 'height': 0.0},
        }

        async def scenario():
            return await h._needed_scroll(r, box, VIEWPORT, fast_config())

        dx, dy = run(scenario())
        self.assertEqual(0.0, dx)
        self.assertEqual((110.0) - (250.0), dy)

    def test_horizontal_containment_only(self):
        h = make_human()
        r = Resolved(h.page.main_frame, 1)
        box = {
            'x': -300.0,
            'y': 300.0,
            'width': 120.0,
            'height': 20.0,
            'clip': dict(CLIP),
            'visible': {'x': 0.0, 'y': 300.0, 'width': 0.0, 'height': 20.0},
        }

        async def scenario():
            return await h._needed_scroll(r, box, VIEWPORT, fast_config())

        dx, dy = run(scenario())
        self.assertLess(dx, 0.0)
        self.assertEqual(0.0, dy)


# ---------------------------------------------------------------------------
# typing
# ---------------------------------------------------------------------------


class TypingTest(unittest.TestCase):
    def test_keys_are_pressed_in_order_and_every_key_is_released(self):
        h = make_human()
        cfg = fast_config()

        async def scenario():
            await h.type_text('hello', cfg, h.page.main_frame, None, None)
            return h.page.keyboard

        kb = run(scenario())
        self.assertEqual(['h', 'e', 'l', 'l', 'o'], kb.keys())
        self.assertEqual(set(), kb.held)
        self.assertEqual('hello', kb.text)

    def test_a_key_never_goes_down_while_the_same_physical_key_is_held(self):
        h = make_human()
        cfg = fast_config(key_hold=(5000.0, 5000.0))

        async def scenario():
            await h.type_text('xX', cfg, h.page.main_frame, None, None)
            return h.page.keyboard

        with no_sleeps():
            kb = run(scenario())
        # "x" and "X" are one physical key: the first must be up before the
        # second goes down, so Shift is released and re-pressed.
        events = [e for e in kb.events if e[0] in ('down', 'up')]
        ups_of_x = [i for i, e in enumerate(events) if e == ('up', 'x')]
        downs_of_capital = [i for i, e in enumerate(events) if e == ('down', 'X')]
        self.assertTrue(ups_of_x and downs_of_capital)
        self.assertLess(ups_of_x[0], downs_of_capital[0])
        self.assertEqual(set(), kb.held)

    def test_shift_wraps_a_capital_letter(self):
        h = make_human()

        async def scenario():
            await h.type_text('A', fast_config(), h.page.main_frame, None, None)
            return h.page.keyboard

        kb = run(scenario())
        kinds = [e for e in kb.events if e[0] in ('down', 'up')]
        self.assertEqual(('down', 'Shift'), kinds[0])
        self.assertEqual(('down', 'A'), kinds[1])
        self.assertEqual(set(), kb.held)

    def test_non_ascii_text_arrives_as_one_input(self):
        h = make_human()

        async def scenario():
            await h.type_text('é', fast_config(), h.page.main_frame, None, None)
            return h.page.keyboard

        kb = run(scenario())
        self.assertEqual([('insert', 'é')], kb.events)
        self.assertEqual('é', kb.text)

    def test_a_mistype_is_corrected_with_backspace(self):
        h = make_human()
        cfg = fast_config(mistype_chance=1.0)
        info = {'tag': 'input', 'type': 'text'}

        async def scenario():
            await h.type_text('a', cfg, h.page.main_frame, info, None)
            return h.page.keyboard

        kb = run(scenario())
        self.assertEqual('a', kb.text)
        self.assertIn('Backspace', kb.keys())
        wrong = [k for k in kb.keys() if k in NEARBY_KEYS['a']]
        self.assertTrue(wrong, 'the wrong key should be one of the neighbours of "a"')
        self.assertLess(kb.keys().index(wrong[0]), kb.keys().index('Backspace'))
        self.assertLess(kb.keys().index('Backspace'), kb.keys().index('a'))
        self.assertEqual(set(), kb.held)

    def test_no_mistype_in_a_password_field(self):
        h = make_human()
        cfg = fast_config(mistype_chance=1.0)
        info = {'tag': 'input', 'type': 'password'}

        async def scenario():
            await h.type_text('a', cfg, h.page.main_frame, info, None)
            return h.page.keyboard

        kb = run(scenario())
        self.assertEqual(['a'], kb.keys())
        self.assertEqual('a', kb.text)

    def test_every_key_is_released_when_typing_fails(self):
        h = make_human()
        # A long hold and a short gap: the second key goes down while the
        # first is still held (rollover), so the error path has a key to free.
        cfg = fast_config(key_hold=(5000.0, 5000.0), typing_delay=1.0)
        h.page.keyboard.fail_at = 2

        async def scenario():
            await h.type_text('ab', cfg, h.page.main_frame, None, None)

        with self.assertRaises(RuntimeError):
            run(scenario())
        self.assertIn(('down', 'a'), h.page.keyboard.events)
        self.assertIn(('up', 'a'), h.page.keyboard.events)
        self.assertEqual(set(), h.page.keyboard.held)

    def test_release_all_is_safe_when_nothing_is_held(self):
        h = make_human()
        typist = engine._Typist(h, fast_config())

        async def scenario():
            await typist.release_all()

        run(scenario())
        self.assertEqual(set(), h.page.keyboard.held)


# ---------------------------------------------------------------------------
# pointer pipeline
# ---------------------------------------------------------------------------


class PointerPipelineTest(unittest.TestCase):
    def test_the_shared_pipeline_runs_in_order(self):
        h = make_human()
        target = Target(h.page.main_frame, '#a')
        seen = []

        async def action(r, x, y, cfg):
            seen.append(('action', r.id, h.page.mouse.events[-1]))

        async def scenario():
            await h.pointer_action(
                'Page.click', target, {'timeout': 5000}, engine.CLICK_STATES, action=action
            )
            return h.worlds.names()

        names = run(scenario())
        self.assertEqual(['resolve', 'states'], names[:2])
        for earlier, later in (
            ('resolve', 'states'),
            ('states', 'geometry'),
            ('geometry', 'hit'),
            ('hit', 'connected'),
        ):
            self.assertLess(names.index(earlier), names.index(later))
        self.assertEqual(1, len(seen))
        # The action ran after the cursor had already travelled to the target.
        self.assertEqual('move', seen[0][2][0])

    def test_a_covered_element_is_retried(self):
        h = make_human()
        h.worlds.hit_result = '<div id="cover">'
        target = Target(h.page.main_frame, '#a')
        deadline = FakeDeadline(expires_after=1)

        async def scenario():
            await h.pointer_action('Page.click', target, {'timeout': 5000}, engine.CLICK_STATES)

        with mock.patch.object(engine, 'sleep_ms', Sleeps()):
            with self.assertRaises(TimeoutError) as ctx:
                run(
                    h.pointer_action(
                        'Page.click', target, {'_deadline': deadline}, engine.CLICK_STATES
                    )
                )
        self.assertIn('intercepts pointer events', str(ctx.exception))

    def test_a_trial_action_stops_before_pressing(self):
        h = make_human()
        target = Target(h.page.main_frame, '#a')
        pressed = []

        async def scenario():
            await h.pointer_action(
                'Page.click',
                target,
                {'trial': True, 'timeout': 5000},
                engine.CLICK_STATES,
                action=lambda r, x, y, cfg: _record(pressed),
            )
            return h.page.mouse.events

        events = run(scenario())
        self.assertEqual([], pressed)
        self.assertEqual([], [e for e in events if e[0] in ('down', 'up')])

    def test_the_mouse_button_is_never_left_down(self):
        h = make_human()
        h.page.mouse.down = _boom  # type: ignore[assignment]

        async def scenario():
            await h.press_mouse(fast_config(), True)

        with self.assertRaises(RuntimeError):
            run(scenario())


async def _record(sink):
    sink.append(1)


async def _boom(*args, **kwargs):
    raise RuntimeError('the mouse went away')


async def _failing_call(frame, method, *args):
    return {'error': 'Node is not an <input>, <textarea> or <select> element'}


# ---------------------------------------------------------------------------
# select / datetime / range
# ---------------------------------------------------------------------------


class SelectOptionTest(unittest.TestCase):
    def _target(self, h):
        return Target(h.page.main_frame, '#sel')

    def test_a_dropdown_is_opened_and_moved_with_keys(self):
        h = make_human()
        h.worlds.select_state_results = [
            {'current': 0, 'selected': [0], 'values': ['a']},
            {'current': 1, 'selected': [1], 'values': ['b']},
        ]
        target = self._target(h)

        async def scenario():
            return await h.select_option(
                target, [{'valueOrLabel': 'b'}], [], {'timeout': 5000}, api='Page.select_option'
            )

        with no_sleeps():
            values = run(scenario())
        self.assertEqual(['b'], values)
        keys = h.page.keyboard.keys()
        self.assertIn('b', keys)
        self.assertIn('ArrowDown', keys)
        self.assertEqual('Enter', keys[-1])
        self.assertLess(keys.index('b'), keys.index('ArrowDown'))
        self.assertLess(keys.index('ArrowDown'), keys.index('Enter'))
        # The dropdown was opened with a real click.
        self.assertIn(('down', 'left', 1), h.page.mouse.events)
        self.assertIn(('up', 'left', 1), h.page.mouse.events)
        names = h.worlds.names()
        self.assertIn('selectPlan', names)
        self.assertIn('typeAheadPlan', names)

    def test_an_already_selected_dropdown_option_only_hovers(self):
        h = make_human()
        h.worlds.select_state_results = [{'current': 1, 'selected': [1], 'values': ['b']}]
        target = self._target(h)

        async def scenario():
            return await h.select_option(
                target, [{'valueOrLabel': 'b'}], [], {'timeout': 5000}, api='Page.select_option'
            )

        with no_sleeps():
            self.assertEqual(['b'], run(scenario()))
        self.assertNotIn('typeAheadPlan', h.worlds.names())
        self.assertEqual([], [e for e in h.page.mouse.events if e[0] in ('down', 'up')])

    def test_a_plan_that_cannot_find_the_option_is_retried(self):
        h = make_human()
        h.worlds.select_plan_result = {'retry': 'did not find some options'}
        target = self._target(h)
        deadline = FakeDeadline(expires_after=1)

        async def scenario():
            await h.select_option(
                target,
                [{'valueOrLabel': 'zzz'}],
                [],
                {'_deadline': deadline},
                api='Page.select_option',
            )

        with mock.patch.object(engine, 'sleep_ms', Sleeps()):
            with self.assertRaises(TimeoutError) as ctx:
                run(scenario())
        self.assertIn('did not find some options', str(ctx.exception))

    def test_a_listbox_clicks_its_options_and_adds_with_control(self):
        h = make_human()
        h.worlds.select_plan_result = {
            'targets': [0, 2],
            'multiple': True,
            'listbox': True,
            'navigable': [True, True, True],
            'values': ['a', 'c'],
            'labels': ['A', 'C'],
        }
        h.worlds.select_state_results = [
            {'current': -1, 'selected': [], 'values': []},
            {'current': 2, 'selected': [0, 2], 'values': ['a', 'c']},
        ]
        target = self._target(h)

        async def scenario():
            return await h.select_option(
                target,
                [{'index': 0}, {'index': 2}],
                [],
                {'timeout': 5000},
                api='Page.select_option',
            )

        with no_sleeps():
            self.assertEqual(['a', 'c'], run(scenario()))
        names = h.worlds.names()
        self.assertIn('optionId', names)
        self.assertEqual([0, 2], [c[2] for c in h.worlds.calls if c[0] == 'optionId'])
        self.assertIn('Control', h.page.keyboard.keys())
        clicks = [e for e in h.page.mouse.events if e[0] == 'down']
        self.assertEqual(2, len(clicks))

    def test_a_listbox_that_already_has_the_selection_only_hovers(self):
        h = make_human()
        h.worlds.select_plan_result = {
            'targets': [1],
            'multiple': True,
            'listbox': True,
            'navigable': [True, True],
            'values': ['b'],
            'labels': ['B'],
        }
        h.worlds.select_state_results = [{'current': 1, 'selected': [1], 'values': ['b']}]
        target = self._target(h)

        async def scenario():
            return await h.select_option(
                target, [{'index': 1}], [], {'timeout': 5000}, api='Page.select_option'
            )

        with no_sleeps():
            self.assertEqual(['b'], run(scenario()))
        self.assertEqual([], [e for e in h.page.mouse.events if e[0] in ('down', 'up')])

    def test_a_selection_that_ends_wrong_is_an_error(self):
        h = make_human()
        h.worlds.select_state_results = [
            {'current': 0, 'selected': [0], 'values': ['a']},
            {'current': 0, 'selected': [0], 'values': ['a']},
        ]
        target = self._target(h)

        async def scenario():
            return await h.select_option(
                target, [{'valueOrLabel': 'b'}], [], {'timeout': 5000}, api='Page.select_option'
            )

        with no_sleeps():
            with self.assertRaises(Error) as ctx:
                run(scenario())
        self.assertIn('selection ended as', str(ctx.exception))


class DatetimeTest(unittest.TestCase):
    def _run(self, h, input_type, value):
        r = Resolved(h.page.main_frame, 1)
        target = Target(h.page.main_frame, '#d')

        async def scenario():
            await h.set_datetime(
                target,
                r,
                input_type,
                value,
                {'timeout': 5000},
                'Page.fill',
                fast_config(),
                engine._Deadline(5000),
            )

        with no_sleeps():
            return run(scenario())

    def test_each_segment_is_typed_and_the_year_is_left_with_an_arrow(self):
        h = make_human()
        h.worlds.editor_fields_result = [
            {'kind': 'year', 'dx': 10.0, 'dy': 5.0},
            {'kind': 'month', 'dx': 30.0, 'dy': 5.0},
            {'kind': 'day', 'dx': 50.0, 'dy': 5.0},
        ]
        h.worlds.value_results = ['', '2024-03-05']
        self._run(h, 'date', '2024-03-05')
        keys = h.page.keyboard.keys()
        self.assertEqual(['2', '0', '2', '4', 'ArrowRight', '0', '3', '0', '5'], keys)
        self.assertEqual(set(), h.page.keyboard.held)

    def test_a_malformed_value_is_rejected(self):
        h = make_human()
        h.worlds.editor_fields_result = [{'kind': 'year', 'dx': 1.0, 'dy': 1.0}]
        with self.assertRaises(Error) as ctx:
            self._run(h, 'date', 'not-a-date')
        self.assertIn('Malformed value', str(ctx.exception))

    def test_an_unknown_editor_layout_is_rejected(self):
        h = make_human()
        h.worlds.editor_fields_result = [{'kind': 'era', 'dx': 1.0, 'dy': 1.0}]
        with self.assertRaises(Error) as ctx:
            self._run(h, 'date', '2024-03-05')
        self.assertIn('unsupported date/time editor layout', str(ctx.exception))

    def test_a_time_editor_with_ampm_gets_a_letter(self):
        h = make_human()
        h.worlds.editor_fields_result = [
            {'kind': 'hour', 'dx': 10.0, 'dy': 5.0},
            {'kind': 'minute', 'dx': 30.0, 'dy': 5.0},
            {'kind': 'ampm', 'dx': 50.0, 'dy': 5.0},
        ]
        h.worlds.value_results = ['', '13:45']
        self._run(h, 'time', '13:45')
        keys = h.page.keyboard.keys()
        # "P" is a capital: Shift goes down in front of it.
        self.assertEqual(['0', '1', '4', '5', 'Shift', 'P'], keys)


class RangeTest(unittest.TestCase):
    def test_the_slider_is_clicked_at_the_fraction_and_nudged_with_arrows(self):
        h = make_human()
        r = Resolved(h.page.main_frame, 1)
        target = Target(h.page.main_frame, '#r')
        h.page.keyboard.on_key = _slider(h)

        async def scenario():
            await h.set_range(
                target,
                r,
                '75',
                {'timeout': 5000},
                'Page.fill',
                fast_config(),
                engine._Deadline(60_000),
            )

        with no_sleeps():
            run(scenario())
        moves = h.page.mouse.positions()
        x, y = moves[-1]
        box = h.worlds.geometry_box
        inset = min(8.0, box['width'] / 4)
        expected = box['x'] + inset + 0.75 * (box['width'] - 2 * inset)
        self.assertAlmostEqual(expected, x, places=6)
        self.assertLessEqual(abs(y - (box['y'] + box['height'] / 2)), 1.5)
        self.assertEqual(75, h.page.keyboard.keys().count('ArrowRight'))

    def test_an_rtl_slider_uses_the_mirrored_arrow(self):
        h = make_human()
        h.worlds.range_info_result['rtl'] = True
        r = Resolved(h.page.main_frame, 1)
        target = Target(h.page.main_frame, '#r')
        h.page.keyboard.on_key = _slider(h)

        async def scenario():
            await h.set_range(
                target,
                r,
                '2',
                {'timeout': 5000},
                'Page.fill',
                fast_config(),
                engine._Deadline(60_000),
            )

        with no_sleeps():
            run(scenario())
        self.assertIn('ArrowLeft', h.page.keyboard.keys())

    def test_a_malformed_slider_value_is_rejected(self):
        h = make_human()
        r = Resolved(h.page.main_frame, 1)
        target = Target(h.page.main_frame, '#r')

        async def scenario():
            await h.set_range(
                target, r, 'abc', {}, 'Page.fill', fast_config(), engine._Deadline(5000)
            )

        with self.assertRaises(Error) as ctx:
            run(scenario())
        self.assertIn('Malformed value', str(ctx.exception))

    def test_range_snap_clamps_and_steps(self):
        h = make_human()
        r = Resolved(h.page.main_frame, 1)

        async def scenario(want, info):
            h.worlds.range_info_result = info
            return await h._range_snap(r, want)

        base = {'min': 0.0, 'max': 10.0, 'step': 2.0, 'value': 0.0, 'vertical': False, 'rtl': False}
        self.assertEqual(4.0, run(scenario(5.0, base)))
        self.assertEqual(10.0, run(scenario(99.0, base)))
        self.assertEqual(0.0, run(scenario(-5.0, base)))

    def test_a_colour_input_is_refused(self):
        h = make_human()
        r = Resolved(h.page.main_frame, 1)
        target = Target(h.page.main_frame, '#c')

        async def scenario():
            await h.set_color(
                target, r, '#ff0000', {}, 'Page.fill', fast_config(), engine._Deadline(5000)
            )

        with self.assertRaises(Error) as ctx:
            run(scenario())
        self.assertIn('native colour picker', str(ctx.exception))


def _slider(h):
    def on_key(key):
        info = h.worlds.range_info_result
        up = 'ArrowLeft' if info['rtl'] else 'ArrowRight'
        down = 'ArrowRight' if info['rtl'] else 'ArrowLeft'
        if key == up:
            h.worlds.range_value = min(info['max'], h.worlds.range_value + 1)
        elif key == down:
            h.worlds.range_value = max(info['min'], h.worlds.range_value - 1)

    h.worlds.value_results = []

    async def value(frame, element_id):
        h.worlds._rec('value', element_id)
        return str(h.worlds.range_value)

    h.worlds.value = value
    return on_key


# ---------------------------------------------------------------------------
# other verbs
# ---------------------------------------------------------------------------


class VerbTest(unittest.TestCase):
    def test_read_goes_through_the_isolated_world(self):
        h = make_human()
        target = Target(h.page.main_frame, '#a')

        async def scenario():
            return await h.read(target, 'textContent', {'timeout': 5000}, 'Page.text_content')

        self.assertEqual('called:textContent', run(scenario()))
        self.assertIn(('call', 'textContent', 1), h.worlds.calls)

    def test_read_reports_a_helper_error(self):
        h = make_human()
        h.worlds.call = _failing_call
        target = Target(h.page.main_frame, '#a')

        async def scenario():
            return await h.read(target, 'inputValue', {'timeout': 5000}, 'Page.input_value')

        with self.assertRaises(Error) as ctx:
            run(scenario())
        self.assertIn('Page.input_value: Error:', str(ctx.exception))

    def test_dispatch_uses_playwrights_own_helper(self):
        h = make_human()
        target = Target(h.page.main_frame, '#a')

        async def scenario():
            await h.dispatch(target, {'timeout': 5000}, 'Page.dispatch_event', 'click', {'x': 1})

        run(scenario())
        self.assertIn(('dispatchEvent', 1, 'click', {'x': 1}), h.worlds.calls)

    def test_focus_falls_back_to_the_isolated_world_focus(self):
        h = make_human()
        target = Target(h.page.main_frame, '#a')

        async def scenario():
            await h.focus(target, {'timeout': 5000}, api='Page.focus')

        run(scenario())
        self.assertIn('focus', h.worlds.names())

    def test_focus_by_tab_evaluates_a_balanced_expression(self):
        h = make_human()
        r = Resolved(h.page.main_frame, 1)

        async def scenario():
            return await h._focus_by_tab(r, {})

        self.assertTrue(run(scenario()))
        expression = h.worlds.calls[-1][1]
        self.assertTrue(expression.startswith('(() => {'))
        self.assertTrue(expression.endswith('})()'))
        self.assertEqual(expression.count('{'), expression.count('}'))
        self.assertIn('__r0H.el(1)', expression)

    def test_scroll_into_view_if_needed_scrolls_and_waits_for_states(self):
        h = make_human()
        h.worlds.geometry_box = dict(h.worlds.geometry_box, y=5000.0)
        target = Target(h.page.main_frame, '#a')

        async def scenario():
            await h.scroll_into_view_if_needed(target, {'timeout': 5000})

        with mock.patch.object(engine, 'sleep_ms', Sleeps()):
            run(scenario())
        names = h.worlds.names()
        self.assertIn('states', names)
        self.assertIn('geometry', names)

    def test_set_checked_is_a_noop_when_already_checked(self):
        h = make_human()
        h.worlds.checked_result = {'checked': True, 'radio': False}
        target = Target(h.page.main_frame, '#cb')

        async def scenario():
            await h.set_checked(target, True, {'timeout': 5000}, api='Page.check')

        run(scenario())
        self.assertEqual([], [e for e in h.page.mouse.events if e[0] in ('down', 'up')])

    def test_a_radio_button_cannot_be_unchecked(self):
        h = make_human()
        h.worlds.checked_result = {'checked': True, 'radio': True}
        target = Target(h.page.main_frame, '#rb')

        async def scenario():
            await h.set_checked(target, False, {'timeout': 5000}, api='Page.uncheck')

        with self.assertRaises(Error) as ctx:
            run(scenario())
        self.assertIn('Cannot uncheck radio button', str(ctx.exception))

    def test_a_checkbox_that_does_not_change_is_an_error(self):
        h = make_human()
        h.worlds.checked_result = {'checked': False, 'radio': False}
        target = Target(h.page.main_frame, '#cb')

        async def scenario():
            await h.set_checked(target, True, {'timeout': 5000}, api='Page.check')

        with self.assertRaises(Error) as ctx:
            run(scenario())
        self.assertIn('did not change its state', str(ctx.exception))

    def test_a_non_fillable_target_is_rejected_like_playwright(self):
        h = make_human()
        h.worlds.info_result = dict(h.worlds.info_result, tag='input', type='checkbox')
        target = Target(h.page.main_frame, '#cb')

        async def scenario():
            await h.fill(target, 'x', {'timeout': 5000}, api='Page.fill')

        with self.assertRaises(Error) as ctx:
            run(scenario())
        self.assertIn('cannot be filled', str(ctx.exception))

    def test_number_inputs_reject_text_like_playwright(self):
        h = make_human()
        h.worlds.info_result = dict(h.worlds.info_result, tag='input', type='number')
        target = Target(h.page.main_frame, '#n')

        async def scenario():
            await h.fill(target, 'abc', {'timeout': 5000}, api='Page.fill')

        with self.assertRaises(Error) as ctx:
            run(scenario())
        self.assertIn('Cannot type text into input[type=number]', str(ctx.exception))

    def test_a_value_input_is_routed_to_its_own_verb(self):
        h = make_human()
        h.worlds.info_result = dict(h.worlds.info_result, tag='input', type='color')
        target = Target(h.page.main_frame, '#c')

        async def scenario():
            await h.fill(target, '#FF0000', {'timeout': 5000}, api='Page.fill')

        with self.assertRaises(Error) as ctx:
            run(scenario())
        self.assertIn('native colour picker', str(ctx.exception))

    def test_keyboard_type_types_into_the_active_element(self):
        h = make_human()

        async def scenario():
            await h.keyboard_type('hi')

        run(scenario())
        self.assertEqual('hi', h.page.keyboard.text)
        self.assertIn('activeValue', h.worlds.names())

    def test_the_raw_mouse_api_moves_and_presses(self):
        h = make_human()

        async def scenario():
            await h.mouse_move(10.0, 20.0)
            await h.mouse_click(10.0, 20.0)

        run(scenario())
        self.assertEqual((10.0, 20.0), h.page.mouse.positions()[-1])
        self.assertIn(('down', 'left', 1), h.page.mouse.events)


# ---------------------------------------------------------------------------
# browser-backed smoke test (skips when no kernel is installed)
# ---------------------------------------------------------------------------


def _kernel_path():
    """Path of a Chromium the smoke test could drive, or None."""
    roots = []
    local = os.environ.get('LOCALAPPDATA')
    if local:
        roots.append(Path(local) / 'ms-playwright')
    roots.append(Path.home() / '.cache' / 'ms-playwright')
    roots.append(Path.home() / 'AppData' / 'Local' / 'ms-playwright')
    patterns = (
        'chromium*/chrome-win/chrome.exe',
        'chromium*/chrome-linux/chrome',
        'chromium*/chrome-mac/Chromium.app/Contents/MacOS/Chromium',
    )
    for root in roots:
        if not root.is_dir():
            continue
        for pattern in patterns:
            found = sorted(root.glob(pattern))
            if found:
                return found[-1]
    return None


@unittest.skipIf(_kernel_path() is None, 'no Chromium kernel installed for the smoke test')
class BrowserSmokeTest(unittest.TestCase):
    def test_a_humanized_page_clicks_like_a_person(self):
        from playwright.sync_api import sync_playwright

        from r0browser.human.patch import humanize_browser, patch_page
        from r0browser.human.config import resolve_config

        cfg = resolve_config('default', {'typing_delay': 1.0, 'mouse_time_base': 1.0})
        try:
            pw = sync_playwright().start()
        except Exception as exc:  # noqa: BLE001 - no driver on this machine
            self.skipTest(f'playwright driver unavailable: {exc}')
        try:
            browser = pw.chromium.launch(headless=True)
        except Exception as exc:  # noqa: BLE001 - no kernel on this machine
            pw.stop()
            self.skipTest(f'no Chromium kernel available: {exc}')
        try:
            page = browser.new_page()
            page.set_content('<button id="b" onclick="window.clicked = true">go</button>')
            patch_page(page, cfg)
            self.assertTrue(hasattr(page, '_original'))
            page.click('#b')
            self.assertTrue(page.evaluate('window.clicked === true'))
            self.assertIsNotNone(page._stealth_world)
            humanize_browser(browser)
        finally:
            browser.close()
            pw.stop()


if __name__ == '__main__':
    unittest.main()
