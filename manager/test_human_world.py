"""The per-frame CDP isolated world of the humanized input layer."""

import asyncio
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright._impl._errors import Error  # noqa: E402

from r0browser.human import injected, world  # noqa: E402
from r0browser.human.injected import (  # noqa: E402
    BUNDLE_MARKER,
    GLOBAL,
    InjectedScriptNotFoundError,
    build_install_js,
    find_injected_literal,
)
from r0browser.human.world import (  # noqa: E402
    ACTION,
    Action,
    PageStalled,
    Worlds,
    bounded,
    intersect,
)

CONTEXT_ID = 11


class NoBrowser(Exception):
    """The machine has no browser the smoke test could drive."""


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


class FakeSession:
    """A CDP session that answers the three methods a world needs."""

    def __init__(self, frame_id='FRAME-1'):
        self.frame_id = frame_id
        self.sent = []
        self.fail_next_helper = False

    async def send(self, method, params=None):
        params = params or {}
        self.sent.append((method, params))
        if method == 'Page.getFrameTree':
            return {'frameTree': {'frame': {'id': self.frame_id, 'url': 'about:blank'}}}
        if method == 'Page.createIsolatedWorld':
            return {'executionContextId': CONTEXT_ID}
        if method == 'Runtime.evaluate':
            expression = params['expression']
            if expression.startswith(world.HELPERS + '.'):
                if self.fail_next_helper:
                    self.fail_next_helper = False
                    raise Error('Cannot find context with specified id')
                return {'result': {'value': {'expression': expression}}}
            return {'result': {'value': 'DECODED-SOURCE'}}
        raise AssertionError('unexpected CDP method: ' + method)

    def methods(self):
        return [method for method, _ in self.sent]

    def expressions(self):
        return [
            params['expression'] for method, params in self.sent if method == 'Runtime.evaluate'
        ]


class FakeFrame:
    def __init__(self, url='about:blank', parent=None, children=()):
        self.url = url
        self.parent_frame = parent
        self.child_frames = list(children)

    def is_detached(self):
        return False


class FakeContext:
    def __init__(self, session):
        self.session = session

    async def new_cdp_session(self, target):
        return self.session


class FakePage:
    def __init__(self, session):
        self.context = FakeContext(session)
        self.main_frame = FakeFrame()
        self._viewport_size = {'width': 1280, 'height': 720}
        self.listeners = {}

    def on(self, event, handler):
        self.listeners.setdefault(event, []).append(handler)


class InstalledDriverTests(unittest.TestCase):
    """The InjectedScript literal of the Playwright that is installed."""

    def test_the_installed_driver_carries_the_injected_script(self):
        literal = find_injected_literal()
        quote = literal[0]
        self.assertIn(quote, ('"', "'", '`'))
        self.assertEqual(quote, literal[-1])
        self.assertGreater(len(literal), 10000)
        self.assertIn('InjectedScript', literal)

    def test_the_marker_of_the_bundle_is_the_generated_module(self):
        self.assertEqual('generated/injectedScriptSource.ts', BUNDLE_MARKER)
        dirs = injected._driver_lib_dirs()
        if not dirs:
            self.skipTest('the installed Playwright has no bundled driver')
        bundle = dirs[0] / 'coreBundle.js'
        if not bundle.is_file():
            self.skipTest('the installed Playwright has no coreBundle.js')
        self.assertIn(BUNDLE_MARKER, bundle.read_text('utf-8'))

    def test_a_driver_without_the_marker_fails_loudly(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(InjectedScriptNotFoundError) as caught:
                find_injected_literal([Path(folder)])
        message = str(caught.exception)
        self.assertIn(BUNDLE_MARKER, message)
        # the message lists the directory it looked in (a repr, so escaped)
        self.assertIn(Path(folder).name, message)

    def test_the_install_expression_is_idempotent_and_stubs_the_hooks(self):
        js = build_install_js('/* source */')
        self.assertIn(f'if (globalThis.{GLOBAL}) return true;', js)
        self.assertIn('/* source */', js)
        self.assertIn('C.prototype._setupGlobalListenersRemovalDetection = function () {};', js)
        self.assertIn('C.prototype._setupHitTargetInterceptors = function () {};', js)
        self.assertIn('new C(globalThis, o)', js)
        self.assertIn('"isUtilityWorld": true', js)
        self.assertIn(f'Object.defineProperty(globalThis, "{GLOBAL}"', js)

    def test_the_install_expression_carries_the_options_of_the_sdk(self):
        js = build_install_js('/* source */', sdk_language='python', test_id_attribute='data-qa')
        self.assertIn('"sdkLanguage": "python"', js)
        self.assertIn('"testIdAttributeName": "data-qa"', js)


class WorldTests(unittest.TestCase):
    """Creating, installing, calling and invalidating a world — without a browser."""

    def setUp(self):
        self.session = FakeSession()
        self.page = FakePage(self.session)
        self.worlds = Worlds(self.page)
        self.frame = self.page.main_frame
        self._decoded = world._decoded_source
        world._decoded_source = None
        patcher = mock.patch.object(world, 'find_injected_literal', return_value='"SOURCE"')
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._restore_decoded)

    def _restore_decoded(self):
        world._decoded_source = self._decoded

    def test_a_world_is_created_through_cdp_and_never_on_the_main_world(self):
        result = run(self.worlds.call(self.frame, 'resolve', 'css=button', False, None))
        self.assertEqual(
            world.HELPERS + '.resolve("css=button", false, null)', result['expression']
        )
        self.assertIn('Page.getFrameTree', self.session.methods())
        self.assertIn('Page.createIsolatedWorld', self.session.methods())
        created = [p for m, p in self.session.sent if m == 'Page.createIsolatedWorld']
        self.assertEqual(1, len(created))
        self.assertEqual('FRAME-1', created[0]['frameId'])
        self.assertEqual('', created[0]['worldName'])
        self.assertTrue(created[0]['grantUniveralAccess'])
        for method, params in self.session.sent:
            if method == 'Runtime.evaluate':
                self.assertEqual(CONTEXT_ID, params['contextId'])

    def test_the_engine_and_the_helpers_are_installed_before_the_first_call(self):
        run(self.worlds.call(self.frame, 'doc'))
        expressions = self.session.expressions()
        self.assertEqual(4, len(expressions))
        self.assertEqual('"SOURCE"', expressions[0])
        self.assertIn('module.exports.InjectedScript', expressions[1])
        self.assertIn(world.HELPERS, expressions[2])
        self.assertEqual(world.HELPERS + '.doc()', expressions[3])

    def test_a_second_call_reuses_the_world(self):
        run(self.worlds.call(self.frame, 'doc'))
        run(self.worlds.call(self.frame, 'doc'))
        self.assertEqual(1, self.session.methods().count('Page.createIsolatedWorld'))
        self.assertEqual(5, len(self.session.expressions()))

    def test_a_stale_world_is_recreated_once(self):
        self.session.fail_next_helper = True
        result = run(self.worlds.call(self.frame, 'doc'))
        self.assertEqual(world.HELPERS + '.doc()', result['expression'])
        self.assertEqual(2, self.session.methods().count('Page.createIsolatedWorld'))

    def test_invalidating_forgets_the_world_of_a_frame(self):
        run(self.worlds.call(self.frame, 'doc'))
        self.worlds.invalidate(self.frame)
        run(self.worlds.call(self.frame, 'doc'))
        self.assertEqual(2, self.session.methods().count('Page.createIsolatedWorld'))

    def test_invalidating_without_a_frame_forgets_everything(self):
        run(self.worlds.call(self.frame, 'doc'))
        self.worlds.invalidate()
        self.assertEqual({}, self.worlds._frames)

    def test_a_navigation_invalidates_the_world(self):
        self.assertIn('framenavigated', self.page.listeners)
        self.assertIn('framedetached', self.page.listeners)
        run(self.worlds.call(self.frame, 'doc'))
        for handler in self.page.listeners['framenavigated']:
            handler(self.frame)
        run(self.worlds.call(self.frame, 'doc'))
        self.assertEqual(2, self.session.methods().count('Page.createIsolatedWorld'))

    def test_the_bridge_builds_one_expression_per_helper(self):
        expected = [
            (world.HELPERS + '.info(3)', lambda: self.worlds.info(self.frame, 3)),
            (
                world.HELPERS + '.states(3, ["visible"])',
                lambda: self.worlds.states(self.frame, 3, ['visible']),
            ),
            (world.HELPERS + '.geometry(3)', lambda: self.worlds.geometry(self.frame, 3)),
            (world.HELPERS + '.scroller(3)', lambda: self.worlds.scroller(self.frame, 3)),
            (
                world.HELPERS + '.hit(3, 10.5, 20.0)',
                lambda: self.worlds.hit(self.frame, 3, 10.5, 20.0),
            ),
            (world.HELPERS + '.checked(3)', lambda: self.worlds.checked(self.frame, 3)),
            (
                world.HELPERS + '.matchRect(1.0, 2.0, 3.0, 4.0, false)',
                lambda: self.worlds.match_rect(self.frame, 1.0, 2.0, 3.0, 4.0, False),
            ),
            (
                world.HELPERS + '.selectPlan(3, [{"value": "a"}], [4])',
                lambda: self.worlds.select_plan(self.frame, 3, [{'value': 'a'}], [4]),
            ),
            (world.HELPERS + '.selectState(3)', lambda: self.worlds.select_state(self.frame, 3)),
            (world.HELPERS + '.optionId(3, 2)', lambda: self.worlds.option_id(self.frame, 3, 2)),
            (
                world.HELPERS + '.typeAheadPlan(3, 1, 5)',
                lambda: self.worlds.type_ahead_plan(self.frame, 3, 1, 5),
            ),
            (world.HELPERS + '.rangeInfo(3)', lambda: self.worlds.range_info(self.frame, 3)),
            (
                world.HELPERS + '.dispatchEvent(3, "input", {})',
                lambda: self.worlds.dispatch_event(self.frame, 3, 'input'),
            ),
            (world.HELPERS + '.focus(3)', lambda: self.worlds.focus(self.frame, 3)),
            (world.HELPERS + '.connected(3)', lambda: self.worlds.connected(self.frame, 3)),
            (world.HELPERS + '.caretAtEnd(3)', lambda: self.worlds.caret_at_end(self.frame, 3)),
            (world.HELPERS + '.activeValue()', lambda: self.worlds.active_value(self.frame)),
            (world.HELPERS + '.value(3)', lambda: self.worlds.value(self.frame, 3)),
            (world.HELPERS + '.platform()', lambda: self.worlds.platform(self.frame)),
        ]
        for expression, call in expected:
            with self.subTest(expression=expression):
                result = run(call())
                self.assertEqual(expression, result['expression'])

    def test_the_viewport_comes_from_the_page_without_a_cdp_call(self):
        self.assertEqual({'width': 1280, 'height': 720}, run(self.worlds.viewport()))
        self.assertEqual([], self.session.sent)


class FrameMappingTests(unittest.TestCase):
    """The pure helpers that map Playwright frames onto CDP frames."""

    def test_the_intersection_of_two_boxes(self):
        a = {'x': 0.0, 'y': 0.0, 'width': 100.0, 'height': 100.0}
        b = {'x': 50.0, 'y': 50.0, 'width': 100.0, 'height': 100.0}
        self.assertEqual(
            {'x': 50.0, 'y': 50.0, 'width': 50.0, 'height': 50.0},
            intersect(a, b),
        )

    def test_two_boxes_that_do_not_meet_intersect_into_nothing(self):
        a = {'x': 0.0, 'y': 0.0, 'width': 10.0, 'height': 10.0}
        b = {'x': 40.0, 'y': 40.0, 'width': 10.0, 'height': 10.0}
        self.assertEqual({'x': 40.0, 'y': 40.0, 'width': 0.0, 'height': 0.0}, intersect(a, b))

    def test_a_node_is_found_at_any_depth(self):
        tree = {
            'frame': {'id': 'root'},
            'childFrames': [
                {'frame': {'id': 'a'}, 'childFrames': [{'frame': {'id': 'b'}}]},
            ],
        }
        self.assertEqual('root', world._find_node(tree, 'root')['frame']['id'])
        self.assertEqual('b', world._find_node(tree, 'b')['frame']['id'])
        self.assertIsNone(world._find_node(tree, 'missing'))

    def test_a_child_with_a_unique_url_is_matched_by_its_url(self):
        parent = FakeFrame(children=[FakeFrame(url='https://a/'), FakeFrame(url='https://b/')])
        frame = parent.child_frames[1]
        kids = [{'id': 'cdp-a', 'url': 'https://a/'}, {'id': 'cdp-b', 'url': 'https://b/'}]
        self.assertEqual('cdp-b', world._match_child(frame, parent, kids))

    def test_children_with_the_same_url_are_matched_by_their_position(self):
        parent = FakeFrame(children=[FakeFrame(url='https://a/'), FakeFrame(url='https://a/')])
        kids = [{'id': 'cdp-1', 'url': 'https://a/'}, {'id': 'cdp-2', 'url': 'https://a/'}]
        self.assertEqual('cdp-2', world._match_child(parent.child_frames[1], parent, kids))

    def test_an_unmappable_child_is_not_guessed(self):
        parent = FakeFrame(children=[FakeFrame(url='https://a/')])
        kids = [{'id': 'cdp-1', 'url': 'https://other/'}, {'id': 'cdp-2', 'url': 'https://x/'}]
        self.assertIsNone(world._match_child(parent.child_frames[0], parent, kids))

    def test_the_stale_tokens_of_a_destroyed_world(self):
        for message in (
            'Cannot find context with specified id',
            'Execution context was destroyed.',
            'Inspected target navigated',
            'r0:stale-world',
            'Cannot find default execution context',
        ):
            with self.subTest(message=message):
                self.assertTrue(world._stale(Error(message)))
        self.assertFalse(world._stale(Error('something else went wrong')))


class BoundedTests(unittest.TestCase):
    """The action timeout that only counts a page that stopped answering."""

    def test_a_call_without_an_action_is_never_bounded(self):
        async def scenario():
            async def answer():
                return 'answered'

            return await bounded(answer())

        self.assertEqual('answered', run(scenario()))

    def test_a_page_that_stops_answering_stalls_the_action_once(self):
        async def scenario():
            token = ACTION.set(Action(20))
            try:

                async def never():
                    await asyncio.sleep(5)

                first = None
                try:
                    await bounded(never())
                except PageStalled:
                    first = 'stalled'
                # the unwinding calls are still sent, but nothing waits for them
                second = await bounded(never())
                return first, second
            finally:
                ACTION.reset(token)

        self.assertEqual(('stalled', None), run(scenario()))


class BrowserSmokeTests(unittest.TestCase):
    """A real browser, when the machine has one."""

    def test_an_isolated_world_reads_the_dom_without_touching_the_main_world(self):
        async def scenario():
            try:
                from playwright.async_api import async_playwright
            except ImportError as exc:  # pragma: no cover - playwright is a dependency
                raise NoBrowser(str(exc)) from exc
            try:
                playwright = await async_playwright().start()
            except Exception as exc:  # noqa: BLE001 - no driver on this machine
                raise NoBrowser(str(exc)) from exc
            browser = None
            try:
                try:
                    browser = await playwright.chromium.launch(headless=True)
                except Exception as exc:  # noqa: BLE001 - no browser downloaded
                    raise NoBrowser(str(exc)) from exc
                page = await browser.new_page()
                await page.set_content('<button id="go">Go</button><input id="name">')
                frame = page.main_frame
                worlds = Worlds(page)
                resolved = await worlds.resolve(frame, '#go', True, None)
                if resolved.get('status') != 'ok':
                    return {'status': resolved.get('status')}
                info = await worlds.info(frame, resolved['id'])
                geometry = await worlds.geometry(frame, resolved['id'])
                leaked = await page.evaluate(
                    'typeof globalThis.%s + "/" + typeof globalThis.%s' % (GLOBAL, world.HELPERS)
                )
                return {
                    'status': 'ok',
                    'tag': info['tag'],
                    'width': geometry['width'],
                    'leaked': leaked,
                }
            finally:
                if browser is not None:
                    await browser.close()
                await playwright.stop()

        try:
            result = run(scenario())
        except NoBrowser as exc:
            self.skipTest('no browser on this machine: %s' % exc)
        self.assertEqual('ok', result['status'])
        self.assertEqual('button', result['tag'])
        self.assertGreater(result['width'], 0)
        self.assertEqual('undefined/undefined', result['leaked'])


if __name__ == '__main__':
    unittest.main()
