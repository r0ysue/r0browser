import assert from 'node:assert/strict';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

import {
  CAREFUL_CONFIG,
  DEFAULT_CONFIG,
  HUMAN_PRESETS,
  gauss,
  mergeConfig,
  rand,
  randInt,
  randIntRange,
  randLog,
  randLognormal,
  randRange,
  resolveConfig,
} from '../src/human/config.js';
import {
  FRAME_MS,
  bezier,
  clickTarget,
  planMove,
  planStroke,
  progressCurve,
  randomControlPoints,
  strokeDuration,
} from '../src/human/mouse.js';
import {
  NEARBY_KEYS,
  SHIFT_SYMBOL_CODES,
  SHIFT_SYMBOLS,
  Typist,
  gapFactor,
  getNearbyKey,
  hand,
  keyGap,
  keyHold,
  physicalKey,
} from '../src/human/keyboard.js';
import {
  NOT_FILLABLE,
  SET,
  TYPE,
  allowsMistype,
  classify,
  datetimeParts,
  normalizeSetValue,
  notFillableMessage,
  segmentAutoAdvances,
  use24h,
  validateNumber,
} from '../src/human/fields.js';
import {
  ActionabilityError,
  ElementNotAttachedError,
  ElementNotEditableError,
  ElementNotEnabledError,
  ElementNotReceivingEventsError,
  ElementNotStableError,
  ElementTargetChangedError,
  ElementNotVisibleError,
  StealthDomError,
  StealthEvaluationError,
  StealthWorldUnavailableError,
  UnsupportedHumanizeSelectorError,
  driverErrors,
  isTimeoutError,
  timeoutError,
} from '../src/human/errors.js';
import { CursorState, Deadline, Human, RawFallback, Target } from '../src/human/engine.js';
import { StaleElement, intersect, matchChild } from '../src/human/world.js';
import {
  BUNDLE,
  GLOBAL,
  MARKER,
  buildInstallJs,
  libDirs,
  locateInjectedLiteral,
} from '../src/human/injected.js';
import { HELPERS, HELPERS_JS } from '../src/human/worldHelpers.js';
import { patchBrowser, patchContext, patchPage } from '../src/human/patch.js';
import * as human from '../src/human/index.js';
import { notchPxFor, smoothWheel } from '../src/human-puppeteer/scroll.js';
import * as puppeteerHuman from '../src/human-puppeteer/index.js';

/* ------------------------------------------------------------------ config */

test('the presets are complete and the careful one is slower', () => {
  assert.deepEqual(HUMAN_PRESETS, ['default', 'careful']);
  assert.deepEqual(Object.keys(resolveConfig('default')).sort(), Object.keys(DEFAULT_CONFIG).sort());
  assert.deepEqual(resolveConfig('careful'), CAREFUL_CONFIG);

  assert.ok(CAREFUL_CONFIG.typing_delay > DEFAULT_CONFIG.typing_delay);
  assert.ok(CAREFUL_CONFIG.mouse_time_base > DEFAULT_CONFIG.mouse_time_base);
  assert.ok(CAREFUL_CONFIG.mouse_time_per_bit > DEFAULT_CONFIG.mouse_time_per_bit);
  assert.equal(DEFAULT_CONFIG.idle_between_actions, false);
  assert.equal(CAREFUL_CONFIG.idle_between_actions, true);
});

test('a preset is copied, never shared', () => {
  const first = resolveConfig('default');
  first.typing_delay = 1;
  assert.equal(DEFAULT_CONFIG.typing_delay, 150);
  assert.equal(resolveConfig('default').typing_delay, 150);
});

test('an unknown preset is refused', () => {
  assert.throws(() => resolveConfig('fast'), /Unknown humanize preset "fast"/);
});

test('overrides replace preset values, removed keys are dropped', () => {
  const cfg = resolveConfig('default', { typing_delay: 30, mouse_max_steps: 5 });
  assert.equal(cfg.typing_delay, 30);
  assert.equal(cfg.mouse_max_steps, 5);
  assert.equal(cfg.key_hold[0], DEFAULT_CONFIG.key_hold[0]);

  // A key that is not part of the configuration (a removed one, or a driver
  // option that came along) must not end up in the result.
  const withJunk = resolveConfig('default', { typing_delay: 30, delay: 5, mouse_speed: 2 });
  assert.equal('delay' in withJunk, false);
  assert.equal('mouse_speed' in withJunk, false);
  assert.equal(withJunk.typing_delay, 30);
});

test('merging never mutates the configuration it merges onto', () => {
  const cfg = resolveConfig('default');
  const merged = mergeConfig(cfg, { typing_delay: 10 });
  assert.equal(merged.typing_delay, 10);
  assert.equal(cfg.typing_delay, 150);
  assert.equal(mergeConfig(cfg, null), cfg);

  const dropped = mergeConfig(cfg, { button: 'right', typing_delay: 11 });
  assert.equal('button' in dropped, false);
  assert.equal(dropped.typing_delay, 11);
});

/* ----------------------------------------------------------- random helpers */

test('the uniform helpers stay inside their bounds', () => {
  for (let i = 0; i < 500; i++) {
    const f = rand(-3, 7);
    assert.ok(f >= -3 && f <= 7);
    const n = randInt(2, 5);
    assert.ok(Number.isInteger(n) && n >= 2 && n <= 5);
    const r = randRange([10, 20]);
    assert.ok(r >= 10 && r <= 20);
    const ri = randIntRange([0, 3]);
    assert.ok(Number.isInteger(ri) && ri >= 0 && ri <= 3);
  }
  assert.equal(randInt(4, 4), 4);
  assert.equal(rand(2, 2), 2);
});

test('the log-normal helpers stay inside their clipped bounds', () => {
  for (let i = 0; i < 500; i++) {
    const hold = randLog([60, 175]);
    assert.ok(hold >= 30 && hold <= 350, `key hold ${hold} out of [30, 350]`);
    const g = gauss();
    assert.ok(Number.isFinite(g));
  }
  assert.equal(randLog([100, 100]), 100);
  // A bound that is not positive falls back to uniform.
  for (let i = 0; i < 100; i++) {
    const v = randLog([-50, 30]);
    assert.ok(v >= -50 && v <= 30);
  }
  assert.equal(randLognormal(0, 0.3), 0);
  assert.equal(randLognormal(-5, 0.3), 0);
  assert.equal(randLognormal(120, 0), 120);
  assert.ok(randLognormal(120, 0.3) > 0);
});

/* ------------------------------------------------------------------ fields */

test('a field is classified the way the driver fills it', () => {
  assert.equal(classify('input', 'text', false), TYPE);
  assert.equal(classify('input', '', false), TYPE);
  assert.equal(classify('input', 'email', false), TYPE);
  assert.equal(classify('input', 'number', false), TYPE);
  assert.equal(classify('input', 'date', false), SET);
  assert.equal(classify('input', 'range', false), SET);
  assert.equal(classify('input', 'color', false), SET);
  assert.equal(classify('input', 'checkbox', false), NOT_FILLABLE);
  assert.equal(classify('input', 'file', false), NOT_FILLABLE);
  assert.equal(classify('textarea', null, false), TYPE);
  assert.equal(classify('div', null, true), TYPE);
  assert.equal(classify('div', null, false), NOT_FILLABLE);
  assert.equal(classify(null, null, false), NOT_FILLABLE);
  assert.equal(classify('INPUT', 'TEXT', false), TYPE);
});

test('a mistype is only allowed where a correction is safe', () => {
  assert.equal(allowsMistype('input', 'text'), true);
  assert.equal(allowsMistype('input', 'search'), true);
  assert.equal(allowsMistype('textarea', null), true);
  assert.equal(allowsMistype('div', null), true);
  for (const type of ['number', 'email', 'password', 'tel', 'url']) {
    assert.equal(allowsMistype('input', type), false, type);
  }
});

test('a value is normalized and a number is validated', () => {
  assert.equal(normalizeSetValue('date', '  2026-12-11 '), '2026-12-11');
  assert.equal(normalizeSetValue('color', '#AABBCC'), '#aabbcc');
  assert.equal(validateNumber(' 42 '), '42');
  assert.equal(validateNumber('3.5'), '3.5');
  assert.equal(validateNumber('-1e3'), '-1e3');
  assert.equal(validateNumber('abc'), null);
  assert.equal(validateNumber(''), ''); // Playwright's own check accepts it
  assert.match(notFillableMessage('input', 'CHECKBOX'), /Input of type "checkbox" cannot be filled/);
  assert.match(notFillableMessage('div', null), /not an <input>, <textarea>/);
});

test('a date/time value is split into the keystrokes of its segments', () => {
  assert.deepEqual(datetimeParts('date', '2026-12-11'), {
    year: '2026',
    month: '12',
    day: '11',
  });
  assert.deepEqual(datetimeParts('month', '2026-12'), { year: '2026', month: '12' });
  assert.deepEqual(datetimeParts('week', '2026-W50'), { year: '2026', week: '50' });

  const time = datetimeParts('time', '13:45:07.5');
  assert.equal(time.hour24, 13);
  assert.equal(time.hour, '01'); // the 12-hour form next to an AM/PM segment
  assert.equal(time.hour12, '01');
  assert.equal(time.minute, '45');
  assert.equal(time.second, '07');
  assert.equal(time.millisecond, '500');

  const local = datetimeParts('datetime-local', '2026-12-11T00:30');
  assert.equal(local.year, '2026');
  assert.equal(local.hour24, 0);
  assert.equal(local.hour, '12');

  assert.equal(datetimeParts('date', '11-12-2026'), null);
  assert.equal(datetimeParts('color', '#ffffff'), null);
  assert.equal(datetimeParts('date', ''), null);
});

test('the hour digits follow the editor and segments advance on their own', () => {
  const parts = datetimeParts('time', '13:45');
  assert.equal(use24h(parts, false).hour, '13');
  assert.equal(use24h(parts, true).hour, '01');

  const full = datetimeParts('time', '13:45');
  assert.equal(segmentAutoAdvances('minute', full), true);
  assert.equal(segmentAutoAdvances('hour', full), true);
  assert.equal(segmentAutoAdvances('millisecond', full), false);
  assert.equal(segmentAutoAdvances('ampm', full), false);
  assert.equal(segmentAutoAdvances('year', full), false);
  // A month editor shows a month name, so typing digits does not advance.
  assert.equal(segmentAutoAdvances('month', datetimeParts('month', '2026-12'), 'month'), false);
  assert.equal(segmentAutoAdvances('month', datetimeParts('date', '2026-12-11'), 'date'), true);
});

/* ------------------------------------------------------------------- mouse */

test('a bezier stroke starts and ends exactly on its endpoints', () => {
  const p0 = { x: 10, y: 20 };
  const p3 = { x: 310, y: 220 };
  const [p1, p2] = randomControlPoints(p0, p3, 0.12);
  const start = bezier(p0, p1, p2, p3, 0);
  const end = bezier(p0, p1, p2, p3, 1);
  assert.deepEqual(start, p0);
  assert.deepEqual(end, p3);

  const cfg = resolveConfig('default', { mouse_overshoot_chance: 0 });
  for (let i = 0; i < 50; i++) {
    const points = planStroke(10, 20, 310, 220, cfg);
    assert.ok(points.length > 0);
    const [x, y] = points[points.length - 1];
    assert.equal(x, 310);
    assert.equal(y, 220);
  }
});

test('the progress curve is monotonic and runs from 0 to 1', () => {
  for (const peak of [0.22, 0.3, 0.38]) {
    const curve = progressCurve(peak);
    assert.equal(curve(0), 0);
    assert.ok(Math.abs(curve(1) - 1) < 1e-9);
    let previous = -1;
    for (let i = 0; i <= 200; i++) {
      const value = curve(i / 200);
      assert.ok(value >= previous - 1e-12, `curve went backwards at ${i / 200}`);
      previous = value;
    }
    // The speed peaks early: half the distance is covered at `peak` of the
    // time, which is well before the middle of the stroke.
    assert.ok(Math.abs(curve(peak) - 0.5) < 1e-9);
    assert.ok(curve(0.5) > 0.5);
  }
});

test('a stroke lasts longer the further it has to go', () => {
  const cfg = resolveConfig('default');
  const mean = (dist) => {
    let total = 0;
    for (let i = 0; i < 300; i++) total += strokeDuration(dist, cfg);
    return total / 300;
  };
  const near = mean(40);
  const far = mean(800);
  assert.ok(far > near * 1.4, `far ${far} should be clearly slower than near ${near}`);
  for (let i = 0; i < 100; i++) {
    assert.ok(strokeDuration(0, cfg) >= FRAME_MS * 2);
  }
});

test('a stroke reports a move per frame and never a move without movement', () => {
  const cfg = resolveConfig('default', { mouse_overshoot_chance: 0 });
  const points = planStroke(0, 0, 400, 0, cfg, 500);
  assert.ok(points.length >= 1);
  assert.ok(points.length <= cfg.mouse_max_steps);
  let [lx, ly] = [0, 0];
  for (let i = 0; i < points.length; i++) {
    const [x, y, dt] = points[i];
    assert.ok(dt >= 0);
    // The landing point may replace the previous frame instead of adding one,
    // every other pair of consecutive events has to differ by a pixel or more.
    if (i < points.length - 1) {
      assert.ok(Math.abs(x - lx) >= 1 || Math.abs(y - ly) >= 1, 'a pointer event without movement');
    }
    [lx, ly] = [x, y];
  }
  assert.deepEqual([lx, ly], [400, 0]);
});

test('a move that may miss still lands exactly on the target', () => {
  const cfg = resolveConfig('default', { mouse_overshoot_chance: 1 });
  for (let i = 0; i < 50; i++) {
    const points = planMove(0, 0, 600, 400, cfg);
    assert.ok(points.length > 1);
    const [x, y] = points[points.length - 1];
    assert.equal(x, 600);
    assert.equal(y, 400);
  }
  assert.deepEqual(planMove(5, 5, 5, 5, cfg), []);
  assert.deepEqual(planMove(0, 0, 0.2, 0, cfg), []);
});

test('a click aims inside the element', () => {
  const cfg = resolveConfig('default');
  const box = { x: 100, y: 50, width: 200, height: 40 };
  for (let i = 0; i < 200; i++) {
    for (const isInput of [true, false]) {
      const { x, y } = clickTarget(box, isInput, cfg);
      assert.ok(x >= box.x && x < box.x + box.width);
      assert.ok(y >= box.y && y < box.y + box.height);
    }
  }
  // An input is clicked on its text, a button near its middle.
  const inputX = clickTarget(box, true, cfg).x - box.x;
  assert.ok(inputX >= 0 && inputX <= box.width * 0.3 + 1);
});

/* ---------------------------------------------------------------- keyboard */

test('a character is mapped to the physical key that types it', () => {
  assert.equal(physicalKey('x'), 'x');
  assert.equal(physicalKey('X'), 'x');
  assert.equal(physicalKey('1'), 'Digit1');
  assert.equal(physicalKey('!'), 'Digit1');
  assert.equal(physicalKey('_'), 'Minus');
  assert.equal(physicalKey('-'), 'Minus');
  assert.equal(physicalKey('{'), 'BracketLeft');
  assert.equal(physicalKey('['), 'BracketLeft');
  assert.equal(physicalKey('"'), 'Quote');
  assert.equal(physicalKey('?'), 'Slash');
  // Every shift symbol has a physical key, and it is the key of its base
  // character: a key never goes down while it is still held.
  for (const symbol of SHIFT_SYMBOLS) {
    assert.ok(SHIFT_SYMBOL_CODES[symbol], `${symbol} has no key code`);
    assert.match(SHIFT_SYMBOL_CODES[symbol], /^(Digit\d|Minus|Equal|BracketLeft|BracketRight|Backslash|Semicolon|Quote|Comma|Period|Slash|Backquote)$/);
  }
  assert.equal(physicalKey('1'), physicalKey('!'));
  assert.equal(physicalKey('x'), physicalKey('X'));
});

test('a mistype is a neighbouring key of the same kind', () => {
  for (const [key, neighbours] of Object.entries(NEARBY_KEYS)) {
    for (let i = 0; i < 50; i++) {
      const wrong = getNearbyKey(key);
      assert.ok(neighbours.includes(wrong), `${key} -> ${wrong} is not a neighbour`);
    }
    const upper = getNearbyKey(key.toUpperCase());
    assert.ok(neighbours.toUpperCase().includes(upper));
  }
  // Digits stay digits, so a correcting Backspace never eats a real digit.
  for (const digit of '0123456789') {
    for (let i = 0; i < 50; i++) assert.match(getNearbyKey(digit), /^[0-9]$/);
  }
  // A key with no neighbour table is typed as it is.
  assert.equal(getNearbyKey(' '), ' ');
  assert.equal(getNearbyKey('é'), 'é');
  assert.equal(getNearbyKey('!'), '!');
});

test('the gap between two keys depends on the hands that type them', () => {
  assert.equal(gapFactor('', 'a'), 1);
  assert.equal(gapFactor(' ', 'a'), 1.3); // first letter of a word is slowest
  assert.equal(gapFactor('a', ' '), 0.9);
  assert.equal(gapFactor('a', 'A'), 1.05); // same key, same finger
  assert.equal(gapFactor('a', 'l'), 0.85); // other hand
  assert.equal(gapFactor('a', 's'), 1.1); // same hand
  assert.equal(gapFactor('a', 'é'), 1); // no hand to compare

  assert.equal(hand('a'), 'L');
  assert.equal(hand('l'), 'R');
  assert.equal(hand(' '), null);
  assert.equal(hand('é'), null);
  assert.equal(hand(''), null);
});

test('key timing stays inside the configured spread', () => {
  const cfg = resolveConfig('default', { typing_pause_chance: 0 });
  for (let i = 0; i < 200; i++) {
    const gap = keyGap(cfg, 'a', 'b');
    assert.ok(gap >= 15);
    assert.ok(gap < cfg.typing_delay * 10);
    const hold = keyHold(cfg);
    assert.ok(hold >= 1);
  }
  // Without a spread the gap is the configured delay.
  const exact = resolveConfig('default', { typing_delay_spread: 0, typing_pause_chance: 0 });
  assert.equal(keyGap(exact, 'a', 'b'), exact.typing_delay * gapFactor('a', 'b'));
});

test('the typist releases every key it presses', async () => {
  const down = [];
  const up = [];
  const inserted = [];
  const cdp = [];
  const keys = {
    down: async (k) => void down.push(k),
    up: async (k) => void up.push(k),
    insertText: async (t) => void inserted.push(t),
    cdp: async (params) => void cdp.push(params),
  };
  const cfg = resolveConfig('default', { typing_delay: 1, typing_delay_spread: 0, mistype_chance: 0 });
  const typist = new Typist(keys, cfg, 1);
  try {
    for (const ch of 'aB1!é') await typist.key(ch);
    await typist.finish();
  } finally {
    await typist.releaseAll();
  }
  assert.ok(down.includes('a'));
  assert.ok(down.includes('Shift'));
  assert.deepEqual(inserted, ['é']);
  // The shift symbol goes through CDP, so the page sees a trusted key event.
  assert.equal(cdp.length, 2);
  assert.equal(cdp[0].type, 'keyDown');
  assert.equal(cdp[0].key, '!');
  assert.equal(cdp[0].code, 'Digit1');
  assert.equal(cdp[0].windowsVirtualKeyCode, 49);
  assert.equal(cdp[0].modifiers, 8);
  assert.equal(cdp[1].type, 'keyUp');
  // Every key that went down came up again, Shift included.
  for (const key of new Set(down)) {
    if (key === 'Shift') assert.ok(up.includes('Shift'));
    else if (key.length === 1 && !SHIFT_SYMBOLS.has(key)) assert.ok(up.includes(key) || up.includes(key.toLowerCase()));
  }
});

/* ------------------------------------------------------------------ errors */

test('the actionability errors form one taxonomy', () => {
  const cases = [
    [ElementNotAttachedError, 'attached', 'element not found in DOM'],
    [ElementNotVisibleError, 'visible', 'element is not visible'],
    [ElementNotStableError, 'stable', 'element position is still changing'],
    [ElementNotEnabledError, 'enabled', 'element is disabled'],
    [ElementNotEditableError, 'editable', 'element is not editable'],
  ];
  for (const [ErrorClass, check, message] of cases) {
    const error = new ErrorClass('#a');
    assert.ok(error instanceof ActionabilityError);
    assert.ok(error instanceof Error);
    assert.equal(error.name, ErrorClass.name);
    assert.equal(error.selector, '#a');
    assert.equal(error.check, check);
    assert.equal(error.message, `Element "#a" failed ${check} check: ${message}`);
  }

  const covered = new ElementNotReceivingEventsError('#a', 'div');
  assert.equal(covered.coveringTag, 'div');
  assert.equal(covered.check, 'pointer_events');
  assert.match(covered.message, /covered by <div>/);
  assert.equal(new ElementNotReceivingEventsError('#a').coveringTag, 'unknown');

  const changed = new ElementTargetChangedError('#a');
  assert.equal(changed.check, 'target_identity');
  assert.ok(changed instanceof ActionabilityError);
});

test('the stealth errors carry the name of their class', () => {
  const unsupported = new UnsupportedHumanizeSelectorError('text=>>');
  assert.ok(unsupported instanceof StealthDomError);
  assert.equal(unsupported.name, 'UnsupportedHumanizeSelectorError');
  assert.match(unsupported.message, /"text=>>" is not supported/);

  const unavailable = new StealthWorldUnavailableError();
  assert.equal(unavailable.name, 'StealthWorldUnavailableError');
  assert.match(unavailable.message, /requires an active isolated world/);

  const failed = new StealthEvaluationError('#a');
  assert.equal(failed.name, 'StealthEvaluationError');
  assert.ok(failed instanceof StealthDomError);
});

test('a timeout is raised in the shape the driver uses', () => {
  const error = timeoutError('page.click: Timeout 1000ms exceeded.');
  assert.equal(error.name, 'TimeoutError');
  assert.ok(error instanceof Error);
  assert.ok(isTimeoutError(error));
  assert.equal(isTimeoutError(new Error('nope')), false);
  assert.ok(typeof driverErrors().TimeoutError === 'function');
});

/* ----------------------------------------------------------- deadline/retry */

function fakeHuman(cfg = resolveConfig('default')) {
  const page = { on() {}, off() {}, context() {}, mainFrame() {} };
  const raw = {
    move: async () => {},
    down: async () => {},
    up: async () => {},
    wheel: async () => {},
    keyDown: async () => {},
    keyUp: async () => {},
    keyPress: async () => {},
    insertText: async () => {},
  };
  return new Human(page, cfg, new CursorState(), raw);
}

test('a deadline counts down and a timeout of zero never expires', () => {
  const unlimited = new Deadline(0);
  assert.equal(unlimited.remaining(), Infinity);
  assert.equal(unlimited.left(), 0);
  assert.equal(unlimited.expired(), false);

  const budget = new Deadline(1000);
  assert.equal(budget.timeout, 1000);
  assert.ok(budget.remaining() > 0 && budget.remaining() <= 1000);
  assert.ok(budget.left() >= 1);
  assert.equal(budget.expired(), false);

  const gone = new Deadline(1);
  const start = Date.now();
  while (Date.now() - start < 5) {
    // wait for the budget to run out
  }
  assert.equal(gone.expired(), true);
  assert.equal(gone.remaining(), 0);
  assert.equal(gone.left(), 1);
});

test('a failing action retries until its deadline and then times out', async () => {
  const h = fakeHuman();
  const target = new Target({}, '#missing');
  const deadline = new Deadline(150);
  let attempts = 0;
  await assert.rejects(
    () =>
      h.retry('page.click', target, deadline, async () => {
        attempts++;
        throw new StaleElement();
      }),
    (error) => {
      assert.ok(isTimeoutError(error));
      assert.match(error.message, /^page\.click: Timeout 150ms exceeded\./);
      assert.match(error.message, /Call log:\n {2}- waiting for locator\("#missing"\)/);
      assert.match(error.message, /element was detached from the DOM, retrying/);
      return true;
    }
  );
  assert.ok(attempts >= 2, `expected more than one attempt, got ${attempts}`);
});

test('a final error is rethrown at once, prefixed with the call', async () => {
  const h = fakeHuman();
  const target = new Target({}, '#a');
  let attempts = 0;
  await assert.rejects(
    () =>
      h.retry('page.fill', target, new Deadline(5000), async () => {
        attempts++;
        throw new Error('Cannot type text into input[type=number]');
      }),
    (error) => {
      assert.equal(error.message, 'page.fill: Cannot type text into input[type=number]');
      assert.equal(isTimeoutError(error), false);
      return true;
    }
  );
  assert.equal(attempts, 1);
});

test('an error that already names the call is not prefixed twice', async () => {
  const h = fakeHuman();
  const target = new Target({}, '#a');
  await assert.rejects(
    () =>
      h.retry('page.fill', target, new Deadline(5000), async () => {
        throw new Error('page.fill: Error: Malformed value');
      }),
    (error) => {
      assert.equal(error.message, 'page.fill: Error: Malformed value');
      return true;
    }
  );
});

test('an element handle that went stale is not retried, and a raw fallback passes through', async () => {
  const h = fakeHuman();
  const handleTarget = new Target({}, null, false, {});
  let attempts = 0;
  await assert.rejects(
    () =>
      h.retry('elementHandle.click', handleTarget, new Deadline(5000), async () => {
        attempts++;
        throw new StaleElement();
      }),
    /elementHandle\.click: Element is not attached to the DOM/
  );
  assert.equal(attempts, 1);

  const fallback = new RawFallback();
  await assert.rejects(
    () =>
      h.retry('elementHandle.inputValue', handleTarget, new Deadline(5000), async () => {
        throw fallback;
      }),
    (error) => error === fallback
  );
});

test('the per-call configuration never touches the page configuration', () => {
  const h = fakeHuman();
  const call = h.callCfg({ typing_delay: 20 });
  assert.equal(call.typing_delay, 20);
  assert.equal(h.cfg.typing_delay, 150);
  assert.equal(h.callCfg(null), h.cfg);
});

/* ------------------------------------------------------------------- world */

test('two rects are intersected, and a frame is matched to its CDP child', () => {
  assert.deepEqual(
    intersect({ x: 0, y: 0, width: 100, height: 100 }, { x: 50, y: 50, width: 100, height: 100 }),
    { x: 50, y: 50, width: 50, height: 50 }
  );
  assert.deepEqual(
    intersect({ x: 0, y: 0, width: 10, height: 10 }, { x: 20, y: 20, width: 10, height: 10 }),
    { x: 20, y: 20, width: 0, height: 0 }
  );

  const frame = (url) => ({ url: () => url });
  const parent = { childFrames: () => [frame('a'), frame('b')] };
  const kids = [{ id: '1', url: 'a' }, { id: '2', url: 'b' }];
  assert.equal(matchChild(frame('b'), parent, kids), '2');
  assert.equal(matchChild(frame('a'), parent, kids), '1');
  // A url no sibling has falls back to attach order.
  assert.equal(matchChild(frame('c'), { childFrames: () => [frame('c'), frame('d')] }, kids), null);
});

test('the helper script is the one the isolated world installs', () => {
  assert.equal(HELPERS, '__cloakH');
  assert.match(HELPERS_JS, /^\(\(\) => \{/);
  assert.ok(HELPERS_JS.includes("Object.defineProperty(globalThis, '__cloakH', { value: H });"));
  assert.ok(HELPERS_JS.includes("throw new Error('cloak:stale-element')"));
  for (const method of [
    'resolve', 'states', 'geometry', 'scroller', 'hit', 'info', 'checked', 'matchRect',
    'selectPlan', 'selectState', 'optionId', 'typeAheadPlan', 'rangeInfo', 'dispatchEvent',
    'focus', 'connected', 'caretAtEnd', 'activeValue', 'value', 'doc', 'platform',
  ]) {
    assert.ok(HELPERS_JS.includes(`${method}(`), `helper ${method} is missing`);
  }
  assert.ok(HELPERS_JS.includes('ownerContent()'));
});

/* ---------------------------------------------------------------- injected */

test('the InjectedScript source is found in the installed playwright-core', (t) => {
  const dirs = libDirs();
  if (!dirs.length) {
    t.skip('playwright-core is not installed');
    return;
  }
  const found = locateInjectedLiteral(dirs);
  assert.ok(found.file.endsWith(BUNDLE), `expected the bundled layout, got ${found.file}`);
  assert.equal(found.marker, MARKER);
  assert.ok(found.index > 0);
  assert.ok(found.literal.startsWith("'"));
  assert.ok(found.literal.length > 100_000, 'the InjectedScript source looks truncated');
});

test('a layout without the marker is refused instead of degrading', () => {
  const empty = fileURLToPath(new URL('.', import.meta.url));
  assert.throws(
    () => locateInjectedLiteral([empty]),
    /InjectedScript source was not found/
  );
});

test('the install expression is idempotent and keeps its global', () => {
  const js = buildInstallJs('/* source */');
  assert.ok(js.includes(`if (globalThis.${GLOBAL}) return true;`));
  assert.ok(js.includes(`Object.defineProperty(globalThis, ${JSON.stringify(GLOBAL)}`));
  assert.ok(js.includes('"isUtilityWorld":true'));
  assert.ok(js.includes('"testIdAttributeName":"data-testid"'));
  assert.ok(js.includes('/* source */'));
});

/* ------------------------------------------------------------ entry points */

test('the entry points of both layers are exported', () => {
  for (const name of ['patchPage', 'patchContext', 'patchBrowser', 'Human', 'CursorState', 'resolveConfig', 'mergeConfig']) {
    assert.equal(typeof human[name], 'function', `human/${name}`);
  }
  assert.equal(typeof human.humanType, 'function');
  assert.equal(typeof human.humanMove, 'function');

  for (const name of ['patchPage', 'patchBrowser', 'humanType', 'scrollToElement', 'humanScrollIntoView']) {
    assert.equal(typeof puppeteerHuman[name], 'function', `human-puppeteer/${name}`);
  }
  assert.equal(typeof patchPage, 'function');
  assert.equal(typeof patchContext, 'function');
  assert.equal(typeof patchBrowser, 'function');
});

test('the wheel turns in whole notches of the persona platform', async () => {
  const cfg = resolveConfig('default');
  assert.equal(notchPxFor('Win32', cfg), 100);
  assert.equal(notchPxFor('MacIntel', cfg), 40);
  assert.equal(notchPxFor('Linux x86_64', cfg), 120);
  assert.equal(notchPxFor('', cfg), 120);
  assert.equal(notchPxFor('Win32', { ...cfg, scroll_notch_px: 33 }), 33);

  const events = [];
  const raw = {
    move: async () => {},
    down: async () => {},
    up: async () => {},
    wheel: async (dx, dy) => void events.push([dx, dy]),
  };
  const fast = { ...cfg, scroll_pause_fast: [0, 0], scroll_pause_slow: [0, 0] };
  const wheeled = await smoothWheel(raw, 250, fast, 'y', 100);
  assert.equal(wheeled, 300);
  assert.deepEqual(events, [[0, 100], [0, 100], [0, 100]]);
});
