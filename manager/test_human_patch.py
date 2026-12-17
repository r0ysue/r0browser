"""Playwright class patching of the humanized input layer (no browser needed)."""

import asyncio
import inspect
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright._impl._errors import TimeoutError  # noqa: E402
from playwright.sync_api import _generated as sync_generated  # noqa: E402
from playwright.async_api import _generated as async_generated  # noqa: E402

from r0browser.human import patch  # noqa: E402
from r0browser.human.config import resolve_config  # noqa: E402
from r0browser.human.engine import RawFallback  # noqa: E402
from r0browser.human.world import ACTION, Action, PageStalled  # noqa: E402

KINDS = ('Page', 'Frame', 'Locator', 'ElementHandle')
COMMON = (
    'click',
    'dblclick',
    'hover',
    'tap',
    'fill',
    'type',
    'press',
    'check',
    'uncheck',
    'set_checked',
    'select_option',
    'focus',
    'input_value',
    'text_content',
    'inner_text',
    'inner_html',
    'get_attribute',
    'dispatch_event',
)

# The state of the patch tables before this module touched them.
_ORIG_BEFORE = dict(patch._ORIG)
_PATCHED_BEFORE = dict(patch._PATCHED)


def setUpModule():
    patch._install('sync')
    patch._install('async')


def tearDownModule():
    """Give Playwright its own methods back for the rest of the suite."""
    for (cls, name), orig in list(patch._ORIG.items()):
        if _ORIG_BEFORE.get((cls, name)) is not orig:
            setattr(cls, name, orig)
    patch._ORIG.clear()
    patch._ORIG.update(_ORIG_BEFORE)
    patch._PATCHED.clear()
    patch._PATCHED.update(_PATCHED_BEFORE)


def run(coro):
    """Run ``coro`` on a loop of its own thread (the suite may leave one running)."""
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


def _sync(coro):
    return run(coro)


# ---------------------------------------------------------------------------
# fakes
# ---------------------------------------------------------------------------


class FakeWorlds:
    def __init__(self):
        self.evaluated = []
        self.invalidated = 0

    async def evaluate(self, frame, expression, by_value=True):
        self.evaluated.append((frame, expression))
        return 'evaluated:' + expression

    def invalidate(self, frame=None):
        self.invalidated += 1


class FakeHumanPage:
    def __init__(self):
        self.main_frame = 'main_frame'


class FakeHuman:
    """Stands in for ``engine.Human``: records what the handlers asked for."""

    def __init__(self, raises=None):
        self.calls = []
        self.raises = raises
        self.worlds = FakeWorlds()
        self.page = FakeHumanPage()
        self.timeouts = []

    def timeout(self, frame, timeout):
        value = 5000.0 if timeout is None else float(timeout)
        self.timeouts.append(value)
        return value

    def _rec(self, name, *args, **kwargs):
        self.calls.append({'name': name, 'args': args, 'kwargs': kwargs, 'action': ACTION.get()})
        if self.raises is not None:
            raise self.raises

    def last(self, name=None):
        for call in reversed(self.calls):
            if name is None or call['name'] == name:
                return call
        raise AssertionError('no call recorded for ' + str(name))

    async def click(self, target, opts, api='click', click_count=None):
        self._rec('click', target, opts, api=api, click_count=click_count)

    async def hover(self, target, opts, api='hover'):
        self._rec('hover', target, opts, api=api)

    async def fill(self, target, value, opts, api='fill'):
        self._rec('fill', target, value, opts, api=api)

    async def type(self, target, text, opts, api='type'):
        self._rec('type', target, text, opts, api=api)

    async def press(self, target, key, opts, api='press'):
        self._rec('press', target, key, opts, api=api)

    async def set_checked(self, target, checked, opts, api='set_checked'):
        self._rec('set_checked', target, checked, opts, api=api)

    async def select_option(self, target, options, elements, opts, api='select_option'):
        self._rec('select_option', target, options, elements, opts, api=api)
        return ['picked']

    async def read(self, target, op, opts, api, *extra):
        self._rec('read', target, op, opts, api, *extra)
        return 'read:' + op

    async def dispatch(self, target, opts, api, event_type, event_init=None):
        self._rec('dispatch', target, opts, api, event_type, event_init)

    async def focus(self, target, opts, api='focus', move=False):
        self._rec('focus', target, opts, api=api, move=move)

    async def scroll_into_view_if_needed(self, target, opts):
        self._rec('scroll_into_view_if_needed', target, opts)

    async def drag(self, source, dest, opts, api='drag_and_drop'):
        self._rec('drag', source, dest, opts, api=api)

    async def mouse_move(self, x, y, steps=None):
        self._rec('mouse_move', x, y, steps)

    async def mouse_click(self, x, y, delay=None, button=None, click_count=None):
        self._rec('mouse_click', x, y, delay, button, click_count)

    async def keyboard_type(self, text, delay=None):
        self._rec('keyboard_type', text, delay)


class FakeFrame:
    def __init__(self, page=None):
        self._page = page
        self.parent_frame = None
        self.url = 'about:blank'

    def _timeout(self, timeout):
        return 30000.0 if timeout is None else float(timeout)


class FakeImplPage:
    """The *impl* page: what ``wrapper._impl_obj`` points at."""

    def __init__(self, human=None):
        self.main_frame = FakeFrame(self)
        self._r0_human = human
        self.raw_calls = []
        self.mouse = FakeImplMouse(self)
        self.keyboard = FakeImplKeyboard(self)
        self.listeners = {}

    def on(self, event, callback):
        self.listeners.setdefault(event, []).append(callback)

    def remove_listener(self, event, callback):
        if event in self.listeners and callback in self.listeners[event]:
            self.listeners[event].remove(callback)

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)

        async def record(**kwargs):
            self.raw_calls.append((name, kwargs))
            return 'raw:' + name

        return record


class FakeImplMouse:
    def __init__(self, page):
        self._channel = _Channel(page)
        self.raw_calls = []

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)

        async def record(**kwargs):
            self.raw_calls.append((name, kwargs))
            return 'raw-mouse:' + name

        return record


class FakeImplKeyboard:
    def __init__(self, page):
        self._channel = _Channel(page)
        self.raw_calls = []

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(name)

        async def record(**kwargs):
            self.raw_calls.append((name, kwargs))
            return 'raw-keyboard:' + name

        return record


class _Channel:
    def __init__(self, page):
        self._object = page


class FakeWrapper:
    """A stand-in for a generated wrapper object (``_impl_obj`` + ``_sync``)."""

    def __init__(self, impl):
        self._impl_obj = impl
        self._sync = _sync


class FakeLocatorImpl:
    def __init__(self, page, selector='#loc'):
        self._frame = FakeFrame(page)
        self._selector = selector


class FakeHandleImpl:
    def __init__(self, page):
        self._frame = FakeFrame(page)
        self._guid = 'GUID-1'


def page_wrapper(human=None):
    impl = FakeImplPage(human)
    return FakeWrapper(impl), impl


# ---------------------------------------------------------------------------
# install / internals
# ---------------------------------------------------------------------------


class InstallTest(unittest.TestCase):
    def test_the_installed_playwright_passes_the_internal_check(self):
        patch._check_playwright()  # raises on an unsupported client

    def test_the_minimum_version_is_declared(self):
        self.assertEqual((1, 53), patch.MIN_PLAYWRIGHT)

    def test_every_expected_method_is_patched_on_both_apis(self):
        for generated in (sync_generated, async_generated):
            for kind in KINDS:
                cls = getattr(generated, kind)
                for name in COMMON:
                    self.assertIn((cls, name), patch._ORIG, f'{kind}.{name}')
                    self.assertIsNot(patch._ORIG[(cls, name)], cls.__dict__[name])
            self.assertIn((generated.Mouse, 'move'), patch._ORIG)
            self.assertIn((generated.Mouse, 'click'), patch._ORIG)
            self.assertIn((generated.Mouse, 'dblclick'), patch._ORIG)
            self.assertIn((generated.Keyboard, 'type'), patch._ORIG)

    def test_locator_only_methods_are_patched_on_the_locator(self):
        for name in ('clear', 'press_sequentially', 'drag_to', 'scroll_into_view_if_needed'):
            self.assertIn((sync_generated.Locator, name), patch._ORIG)
            self.assertNotIn((sync_generated.Page, name), patch._ORIG)
        self.assertIn((sync_generated.Page, 'drag_and_drop'), patch._ORIG)
        self.assertIn((sync_generated.ElementHandle, 'scroll_into_view_if_needed'), patch._ORIG)

    def test_install_is_idempotent(self):
        before = sync_generated.Page.click
        patch._install('sync')
        self.assertIs(before, sync_generated.Page.click)

    def test_original_returns_the_unpatched_callable(self):
        orig = patch.original(sync_generated.Page, 'click')
        self.assertIs(orig, patch._ORIG[(sync_generated.Page, 'click')])
        self.assertIsNot(orig, sync_generated.Page.click)
        self.assertEqual('click', orig.__name__)
        self.assertIn('selector', inspect.signature(orig).parameters)

    def test_the_wrapper_keeps_the_original_signature(self):
        sig = inspect.signature(sync_generated.Page.click)
        self.assertIn('selector', sig.parameters)
        self.assertIn('click_count', sig.parameters)

    def test_impl_page_resolution_for_every_kind(self):
        impl_page = FakeImplPage(FakeHuman())
        self.assertIs(impl_page, patch._impl_page('Page', impl_page))
        self.assertIs(impl_page, patch._impl_page('Frame', FakeFrame(impl_page)))
        self.assertIs(impl_page, patch._impl_page('Locator', FakeLocatorImpl(impl_page)))
        self.assertIs(impl_page, patch._impl_page('ElementHandle', FakeHandleImpl(impl_page)))
        self.assertIs(impl_page, patch._impl_page('Mouse', FakeImplMouse(impl_page)))
        self.assertIs(impl_page, patch._impl_page('Keyboard', FakeImplKeyboard(impl_page)))

    def test_a_mouse_with_its_own_page_attribute_wins(self):
        impl_page = FakeImplPage(FakeHuman())
        mouse = FakeImplMouse(impl_page)
        mouse._page = impl_page
        self.assertIs(impl_page, patch._impl_page('Mouse', mouse))


# ---------------------------------------------------------------------------
# routing
# ---------------------------------------------------------------------------


class SyncRoutingTest(unittest.TestCase):
    def test_a_patched_method_routes_through_the_engine(self):
        human = FakeHuman()
        wrapper, impl = page_wrapper(human)
        result = sync_generated.Page.click(wrapper, '#sel', click_count=2)
        call = human.last('click')
        self.assertEqual('click', call['name'])
        self.assertEqual('#sel', call['args'][0].selector)
        self.assertEqual(impl.main_frame, call['args'][0].frame)
        self.assertEqual('Page.click', call['kwargs']['api'])
        self.assertEqual(2, call['args'][1]['click_count'])
        self.assertEqual([], impl.raw_calls)
        self.assertIsNone(result)

    def test_the_per_call_human_config_reaches_the_engine(self):
        human = FakeHuman()
        wrapper, _ = page_wrapper(human)
        sync_generated.Page.type(wrapper, '#sel', 'hello', human_config={'typing_delay': 5})
        opts = human.last('type')['args'][2]
        self.assertEqual({'typing_delay': 5}, opts['human_config'])
        self.assertEqual('hello', human.last('type')['args'][1])

    def test_a_timedelta_timeout_is_normalized_to_milliseconds(self):
        import datetime

        human = FakeHuman()
        wrapper, _ = page_wrapper(human)
        sync_generated.Page.click(wrapper, '#sel', timeout=datetime.timedelta(seconds=2))
        self.assertEqual(2000.0, human.timeouts[-1])
        self.assertEqual(2000.0, human.last('click')['args'][1]['timeout'])

    def test_every_browser_call_is_bounded_by_the_action_timeout(self):
        human = FakeHuman()
        wrapper, _ = page_wrapper(human)
        sync_generated.Page.click(wrapper, '#sel', timeout=1234)
        action = human.last('click')['action']
        self.assertIsInstance(action, Action)
        self.assertEqual(1234.0, action.timeout)
        self.assertFalse(action.stalled)
        self.assertIsNone(ACTION.get())  # reset on the way out

    def test_a_stalled_page_becomes_a_playwright_timeout(self):
        human = FakeHuman(raises=PageStalled())
        wrapper, _ = page_wrapper(human)
        with self.assertRaises(TimeoutError) as ctx:
            sync_generated.Page.click(wrapper, '#sel', timeout=1000)
        message = str(ctx.exception)
        self.assertIn('Page.click: Timeout 1000ms exceeded.', message)
        self.assertIn('waiting for the page to respond', message)
        self.assertIsNone(ACTION.get())

    def test_a_raw_fallback_reaches_the_original_method(self):
        human = FakeHuman(raises=RawFallback())
        wrapper, impl = page_wrapper(human)
        result = sync_generated.Page.click(wrapper, '#sel', force=True)
        self.assertEqual('raw:click', result)
        self.assertEqual(1, len(impl.raw_calls))
        name, kwargs = impl.raw_calls[0]
        self.assertEqual('click', name)
        self.assertEqual('#sel', kwargs['selector'])
        self.assertTrue(kwargs['force'])

    def test_an_unhumanized_page_calls_the_original(self):
        wrapper, impl = page_wrapper(None)
        result = sync_generated.Page.click(wrapper, '#sel')
        self.assertEqual('raw:click', result)
        self.assertEqual(1, len(impl.raw_calls))

    def test_an_unknown_keyword_still_raises_type_error(self):
        human = FakeHuman()
        wrapper, _ = page_wrapper(human)
        with self.assertRaises(TypeError):
            sync_generated.Page.click(wrapper, '#sel', no_such_option=1)
        self.assertEqual([], human.calls)

    def test_a_missing_positional_argument_still_raises_type_error(self):
        human = FakeHuman()
        wrapper, _ = page_wrapper(human)
        with self.assertRaises(TypeError):
            sync_generated.Page.fill(wrapper, '#sel')
        self.assertEqual([], human.calls)

    def test_a_locator_target_is_strict(self):
        human = FakeHuman()
        impl = FakeImplPage(human)
        wrapper = FakeWrapper(FakeLocatorImpl(impl, '#loc'))
        sync_generated.Locator.click(wrapper)
        target = human.last('click')['args'][0]
        self.assertEqual('#loc', target.selector)
        self.assertTrue(target.strict)

    def test_an_element_handle_target_carries_the_handle(self):
        human = FakeHuman()
        impl = FakeImplPage(human)
        handle = FakeHandleImpl(impl)
        wrapper = FakeWrapper(handle)
        sync_generated.ElementHandle.focus(wrapper)
        call = human.last('focus')
        self.assertIs(handle, call['args'][0].handle)
        self.assertTrue(call['kwargs']['move'])

    def test_select_option_splits_values_indices_labels_and_elements(self):
        human = FakeHuman()
        wrapper, _ = page_wrapper(human)
        result = sync_generated.Page.select_option(wrapper, '#sel', 'v', index=1, label=['a', 'b'])
        self.assertEqual(['picked'], result)
        options = human.last('select_option')['args'][1]
        self.assertEqual(
            [{'valueOrLabel': 'v'}, {'index': 1}, {'label': 'a'}, {'label': 'b'}], options
        )

    def test_reads_carry_the_helper_and_its_arguments(self):
        human = FakeHuman()
        wrapper, _ = page_wrapper(human)
        self.assertEqual(
            'read:getAttribute', sync_generated.Page.get_attribute(wrapper, '#a', 'href')
        )
        call = human.last('read')
        self.assertEqual('getAttribute', call['args'][1])
        self.assertEqual('href', call['args'][4])

    def test_dispatch_event_passes_type_and_init(self):
        human = FakeHuman()
        wrapper, _ = page_wrapper(human)
        sync_generated.Page.dispatch_event(wrapper, '#a', 'click', {'bubbles': True})
        call = human.last('dispatch')
        self.assertEqual('click', call['args'][3])
        self.assertEqual({'bubbles': True}, call['args'][4])

    def test_drag_and_drop_builds_two_targets(self):
        human = FakeHuman()
        wrapper, _ = page_wrapper(human)
        sync_generated.Page.drag_and_drop(wrapper, '#src', '#dst')
        call = human.last('drag')
        self.assertEqual('#src', call['args'][0].selector)
        self.assertEqual('#dst', call['args'][1].selector)

    def test_mouse_and_keyboard_route_to_the_engine(self):
        human = FakeHuman()
        impl = FakeImplPage(human)
        mouse = FakeWrapper(impl.mouse)
        keyboard = FakeWrapper(impl.keyboard)
        sync_generated.Mouse.move(mouse, 10, 20, steps=3)
        self.assertEqual((10, 20, 3), human.last('mouse_move')['args'])
        sync_generated.Keyboard.type(keyboard, 'hi', delay=5)
        self.assertEqual(('hi', 5), human.last('keyboard_type')['args'])
        self.assertEqual([], impl.mouse.raw_calls)
        self.assertEqual([], impl.keyboard.raw_calls)

    def test_an_unhumanized_mouse_calls_the_original(self):
        impl = FakeImplPage(None)
        mouse = FakeWrapper(impl.mouse)
        self.assertEqual('raw-mouse:move', sync_generated.Mouse.move(mouse, 1, 2))
        self.assertEqual([('move', {'x': 1, 'y': 2, 'steps': None})], impl.mouse.raw_calls)


class AsyncRoutingTest(unittest.TestCase):
    def test_a_patched_coroutine_routes_through_the_engine(self):
        human = FakeHuman()
        wrapper, impl = page_wrapper(human)

        async def scenario():
            return await async_generated.Page.click(wrapper, '#sel', button='right')

        self.assertIsNone(run(scenario()))
        call = human.last('click')
        self.assertEqual('#sel', call['args'][0].selector)
        self.assertEqual('right', call['args'][1]['button'])
        self.assertEqual([], impl.raw_calls)

    def test_an_unknown_keyword_still_raises_type_error(self):
        human = FakeHuman()
        wrapper, _ = page_wrapper(human)

        async def scenario():
            await async_generated.Page.click(wrapper, '#sel', nope=1)

        with self.assertRaises(TypeError):
            run(scenario())

    def test_a_raw_fallback_reaches_the_original_coroutine(self):
        human = FakeHuman(raises=RawFallback())
        wrapper, impl = page_wrapper(human)

        async def scenario():
            return await async_generated.Page.click(wrapper, '#sel')

        self.assertEqual('raw:click', run(scenario()))
        self.assertEqual(1, len(impl.raw_calls))

    def test_an_unhumanized_page_calls_the_original_coroutine(self):
        wrapper, impl = page_wrapper(None)

        async def scenario():
            return await async_generated.Page.fill(wrapper, '#sel', 'v')

        self.assertEqual('raw:fill', run(scenario()))
        self.assertEqual(1, len(impl.raw_calls))


# ---------------------------------------------------------------------------
# escape hatches and entry points
# ---------------------------------------------------------------------------


class FakeMouseWrapper:
    def __init__(self):
        self.calls = []

    def move(self, x, y, steps=None):
        self.calls.append(('move', x, y))
        return 'raw-mouse-move'

    def click(self, *a, **k):
        self.calls.append(('click', a, k))
        return 'raw-mouse-click'

    def dblclick(self, *a, **k):
        self.calls.append(('dblclick', a, k))

    def wheel(self, *a, **k):
        self.calls.append(('wheel', a, k))

    def down(self, *a, **k):
        self.calls.append(('down', a, k))

    def up(self, *a, **k):
        self.calls.append(('up', a, k))


class FakeKeyboardWrapper:
    def __init__(self):
        self.calls = []

    def type(self, text, delay=None):
        self.calls.append(('type', text))
        return 'raw-keyboard-type'

    def down(self, key):
        self.calls.append(('down', key))

    def up(self, key):
        self.calls.append(('up', key))

    def press(self, key, delay=None):
        self.calls.append(('press', key))

    def insert_text(self, text):
        self.calls.append(('insert_text', text))


class FakePageWrapper:
    """A page wrapper that carries the un-humanized methods ``_Originals`` binds."""

    def __init__(self):
        self.mouse = FakeMouseWrapper()
        self.keyboard = FakeKeyboardWrapper()
        self.calls = []

    def _rec(self, name, *args, **kwargs):
        self.calls.append((name, args, kwargs))
        return 'original:' + name

    def click(self, *a, **k):
        return self._rec('click', *a, **k)

    def type(self, *a, **k):
        return self._rec('type', *a, **k)

    def fill(self, *a, **k):
        return self._rec('fill', *a, **k)

    def hover(self, *a, **k):
        return self._rec('hover', *a, **k)

    def dblclick(self, *a, **k):
        return self._rec('dblclick', *a, **k)

    def select_option(self, *a, **k):
        return self._rec('select_option', *a, **k)

    def check(self, *a, **k):
        return self._rec('check', *a, **k)

    def uncheck(self, *a, **k):
        return self._rec('uncheck', *a, **k)

    def press(self, *a, **k):
        return self._rec('press', *a, **k)

    def tap(self, *a, **k):
        return self._rec('tap', *a, **k)

    def focus(self, *a, **k):
        return self._rec('focus', *a, **k)

    def set_checked(self, *a, **k):
        return self._rec('set_checked', *a, **k)

    def drag_and_drop(self, *a, **k):
        return self._rec('drag_and_drop', *a, **k)

    def goto(self, *a, **k):
        return self._rec('goto', *a, **k)

    def input_value(self, *a, **k):
        return self._rec('input_value', *a, **k)

    def text_content(self, *a, **k):
        return self._rec('text_content', *a, **k)

    def inner_text(self, *a, **k):
        return self._rec('inner_text', *a, **k)

    def inner_html(self, *a, **k):
        return self._rec('inner_html', *a, **k)

    def get_attribute(self, *a, **k):
        return self._rec('get_attribute', *a, **k)

    def dispatch_event(self, *a, **k):
        return self._rec('dispatch_event', *a, **k)


class OriginalsTest(unittest.TestCase):
    def test_originals_bind_the_unpatched_page_methods(self):
        page = FakePageWrapper()
        originals = patch._Originals(page)
        self.assertEqual('original:click', originals.click('#sel'))
        self.assertEqual('original:fill', originals.fill('#sel', 'v'))
        self.assertEqual([('click', ('#sel',), {}), ('fill', ('#sel', 'v'), {})], page.calls)

    def test_originals_bind_the_unpatched_mouse_and_keyboard(self):
        page = FakePageWrapper()
        originals = patch._Originals(page)
        self.assertEqual('raw-mouse-move', originals.mouse_move(1, 2))
        self.assertEqual('raw-keyboard-type', originals.keyboard_type('hi'))
        self.assertEqual([('move', 1, 2)], page.mouse.calls)
        self.assertEqual([('type', 'hi')], page.keyboard.calls)

    def test_the_real_page_original_is_the_unpatched_playwright_callable(self):
        orig = patch.original(sync_generated.Page, 'click')
        self.assertIs(orig, patch._ORIG[(sync_generated.Page, 'click')])
        self.assertNotIn('_r0_human', inspect.getsource(orig))


class StealthWorldTest(unittest.TestCase):
    def test_evaluate_runs_in_the_isolated_world(self):
        human = FakeHuman()
        page = FakePageWrapper()
        page._sync = _sync
        world = patch._StealthWorld(page, human, False)
        self.assertEqual('evaluated:1+1', world.evaluate('1+1'))
        self.assertEqual([(human.page.main_frame, '1+1')], human.worlds.evaluated)
        world.invalidate()
        self.assertEqual(1, human.worlds.invalidated)

    def test_the_async_world_returns_a_coroutine(self):
        human = FakeHuman()
        world = patch._StealthWorld(FakePageWrapper(), human, True)
        coro = world.evaluate('1+1')
        self.assertTrue(asyncio.iscoroutine(coro))
        self.assertEqual('evaluated:1+1', run(coro))


class EntryPointTest(unittest.TestCase):
    def _browser(self):
        return FakeBrowser()

    def test_humanize_browser_patches_existing_and_future_pages(self):
        browser = self._browser()
        self.assertIs(browser, patch.humanize_browser(browser, preset='careful'))
        self.assertTrue(hasattr(browser.contexts[0].pages[0], '_original'))
        page = browser.new_page()
        self.assertTrue(hasattr(page, '_original'))
        self.assertEqual(210, page._human_cfg.typing_delay)  # the careful preset
        self.assertIsNotNone(page._stealth_world)
        self.assertIsNotNone(page._impl_obj._r0_human)

    def test_humanize_browser_accepts_config_overrides(self):
        browser = self._browser()
        patch.humanize_browser(browser, config={'typing_delay': 7})
        self.assertEqual(7, browser.new_page()._human_cfg.typing_delay)

    def test_humanize_browser_accepts_a_ready_config(self):
        browser = self._browser()
        cfg = resolve_config('default', {'typing_delay': 3})
        patch.humanize_browser(browser, config=cfg)
        self.assertIs(cfg, browser.new_page()._human_cfg)

    def test_humanize_browser_rejects_an_unknown_preset(self):
        with self.assertRaises(ValueError):
            patch.humanize_browser(self._browser(), preset='turbo')

    def test_humanize_browser_async_patches_future_pages(self):
        browser = FakeBrowser(is_async=True)
        self.assertIs(browser, patch.humanize_browser_async(browser, preset='careful'))

        async def scenario():
            return await browser.new_page()

        page = run(scenario())
        self.assertTrue(hasattr(page, '_original'))
        self.assertEqual(210, page._human_cfg.typing_delay)

    def test_a_page_is_only_patched_once(self):
        browser = self._browser()
        patch.humanize_browser(browser)
        page = browser.new_page()
        human = page._impl_obj._r0_human
        patch.patch_page(page, page._human_cfg)
        self.assertIs(human, page._impl_obj._r0_human)

    def test_the_cursor_starts_near_the_address_bar(self):
        browser = self._browser()
        patch.humanize_browser(browser)
        page = browser.new_page()
        self.assertTrue(page._human_cursor.initialized)
        self.assertGreaterEqual(page._human_cursor.x, 400)
        self.assertLessEqual(page._human_cursor.y, 60)


class FakeContext:
    def __init__(self):
        self.pages = [FakeHumanizedPage()]
        self.listeners = {}
        self.new_page = self._new_page

    def on(self, event, callback):
        self.listeners.setdefault(event, []).append(callback)

    def _new_page(self, *args, **kwargs):
        page = FakeHumanizedPage()
        self.pages.append(page)
        return page


class FakeBrowser:
    def __init__(self, is_async=False):
        self.contexts = [FakeContext()]
        if is_async:

            async def new_context(*args, **kwargs):
                context = FakeContext()
                self.contexts.append(context)
                return context

            async def new_page(*args, **kwargs):
                page = FakeHumanizedPage()
                self.contexts[0].pages.append(page)
                return page

        else:

            def new_context(*args, **kwargs):
                context = FakeContext()
                self.contexts.append(context)
                return context

            def new_page(*args, **kwargs):
                page = FakeHumanizedPage()
                self.contexts[0].pages.append(page)
                return page

        self.new_context = new_context
        self.new_page = new_page


class FakeHumanizedPage(FakePageWrapper):
    """A page wrapper with an impl page, as ``_attach`` expects."""

    def __init__(self):
        super().__init__()
        self._impl_obj = FakeImplPage()


if __name__ == '__main__':
    unittest.main()
