/**
 * Human-like behavioral layer for the Puppeteer entry point.
 *
 * Mirrors the Playwright architecture, adapted to the Puppeteer API. It
 * patches every native Puppeteer interaction surface:
 *
 * PAGE-LEVEL:   click (with clickCount for dblclick), hover, type, select,
 *               focus, tap, goto
 * MOUSE:        move, click (with clickCount for dblclick), wheel,
 *               dragAndDrop
 * KEYBOARD:     type, down, up, press, sendCharacter
 * FRAME-LEVEL:  click, hover, type, select, focus, tap
 *               + $, $$, waitForSelector (return patched ElementHandles)
 * ELEMENTHANDLE: click (with clickCount), hover, type, press, tap, select,
 *               focus, drop, dragAndDrop, scrollIntoView
 *               + $, $$, waitForSelector (nested elements are patched too)
 * BROWSER:      newPage, createBrowserContext / createIncognitoBrowserContext,
 *               targetcreated event
 *
 * Stealth-aware: every DOM read goes through a CDP isolated world, shift
 * symbols are typed with CDP `Input.dispatchKeyEvent` (isTrusted=true), and
 * the ElementHandle input check uses `DOM.describeNode` (no JS execution).
 * Nothing in this module evaluates script in the page's main world.
 *
 * Ported from CloakBrowser (`js/src/human-puppeteer/index.ts`).
 * MIT License — Copyright (c) 2026 CloakHQ.
 */

import { mergeConfig, rand, randRange, sleep } from '../human/config.js';
import { StealthWorldUnavailableError } from '../human/errors.js';
import { clickTarget, humanIdle, humanMove } from '../human/mouse.js';
import { keyHold, pressWithDelay } from '../human/keyboard.js';
import { humanType } from './keyboard.js';
import {
  humanScrollIntoView,
  pageNotchPx,
  scrollToElement,
  smoothWheel,
} from './scroll.js';

export { mergeConfig, resolveConfig } from '../human/config.js';
export { clickTarget, humanClick, humanIdle, humanMove } from '../human/mouse.js';
export { humanType } from './keyboard.js';
export {
  humanScrollIntoView,
  notchPxFor,
  pageNotchPx,
  scrollToElement,
  smoothWheel,
} from './scroll.js';

// ============================================================================
// CDP Isolated World — stealth DOM evaluation
// ============================================================================

export class StealthEval {
  constructor(page) {
    this.page = page;
    this.cdp = null;
    this.contextId = null;
  }

  async ensureCdp() {
    if (!this.cdp) {
      this.cdp = await this.page.createCDPSession();
    }
    return this.cdp;
  }

  async createWorld() {
    const cdp = await this.ensureCdp();
    const tree = await cdp.send('Page.getFrameTree');
    const frameId = tree.frameTree.frame.id;
    const result = await cdp.send('Page.createIsolatedWorld', {
      frameId,
      worldName: '',
      grantUniveralAccess: true,
    });
    this.contextId = result.executionContextId;
    return this.contextId;
  }

  async evaluate(expression) {
    if (this.contextId === null) {
      await this.createWorld();
    }

    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        const cdp = await this.ensureCdp();
        const result = await cdp.send('Runtime.evaluate', {
          expression,
          contextId: this.contextId,
          returnByValue: true,
        });

        if (result.exceptionDetails) {
          if (attempt === 0) {
            await this.createWorld();
            continue;
          }
          return undefined;
        }

        return result.result?.value;
      } catch {
        if (attempt === 0) {
          this.contextId = null;
          try {
            await this.createWorld();
          } catch {
            return undefined;
          }
          continue;
        }
        return undefined;
      }
    }
    return undefined;
  }

  invalidate() {
    this.contextId = null;
  }

  async getCdpSession() {
    return this.ensureCdp();
  }
}

// ============================================================================
// Cursor state
// ============================================================================

export class CursorState {
  constructor() {
    this.x = 0;
    this.y = 0;
    this.initialized = false;
  }
}

// ============================================================================
// Stealth DOM queries
// ============================================================================

/** The isolated world of a page; a page without one cannot be read stealthily. */
function requireStealth(stealth) {
  if (!stealth) throw new StealthWorldUnavailableError();
  return stealth;
}

async function isInputElement(stealth, selector) {
  const escaped = JSON.stringify(selector);
  const result = await requireStealth(stealth).evaluate(`
        (() => {
          const el = document.querySelector(${escaped});
          if (!el) return false;
          const tag = el.tagName.toLowerCase();
          return tag === 'input' || tag === 'textarea'
            || el.getAttribute('contenteditable') === 'true';
        })()
      `);
  return !!result;
}

async function isSelectorFocused(stealth, selector) {
  const escaped = JSON.stringify(selector);
  const result = await requireStealth(stealth).evaluate(`
        (() => {
          const el = document.querySelector(${escaped});
          return el === document.activeElement;
        })()
      `);
  return !!result;
}

/**
 * Whether an ElementHandle is a text field — through CDP `DOM.describeNode`,
 * so no script runs in the page. A handle whose remote object is gone raises
 * rather than falling back to a main-world evaluation.
 */
async function isInputElementHandle(stealth, el) {
  const cdp = await requireStealth(stealth).getCdpSession();
  const remoteObject = el.remoteObject?.();
  if (!remoteObject?.objectId) throw new StealthWorldUnavailableError();

  const { node } = await cdp.send('DOM.describeNode', { objectId: remoteObject.objectId });
  const tag = (node?.nodeName || '').toLowerCase();
  if (tag === 'input' || tag === 'textarea') return true;

  const attrs = node?.attributes || [];
  for (let i = 0; i < attrs.length; i += 2) {
    if (attrs[i] === 'contenteditable' && attrs[i + 1] === 'true') return true;
  }
  return false;
}

// ============================================================================
// Page-level patching
// ============================================================================

/**
 * Press like a person with Puppeteer's click options: the chosen button, a
 * real click-count sequence (detail 1, 2, ...) and `delay` as the hold time.
 */
async function humanPress(raw, isInput, cfg, options) {
  const button = options?.button ?? 'left';
  const count = Math.max(1, options?.count ?? options?.clickCount ?? 1);
  await sleep(randRange(isInput ? cfg.click_aim_delay_input : cfg.click_aim_delay_button));
  for (let n = 1; n <= count; n++) {
    await raw.down({ button, clickCount: n });
    await sleep(options?.delay ?? randRange(isInput ? cfg.click_hold_input : cfg.click_hold_button));
    await raw.up({ button, clickCount: n });
    if (n < count) await sleep(rand(60, 140));
  }
}

export function patchPage(page, cfg, cursor = new CursorState()) {
  const originals = {
    click: page.click.bind(page),
    hover: page.hover.bind(page),
    type: page.type.bind(page),
    select: page.select.bind(page),
    focus: page.focus.bind(page),
    goto: page.goto.bind(page),
    tap: page.tap.bind(page),

    mouseMove: page.mouse.move.bind(page.mouse),
    mouseClick: page.mouse.click.bind(page.mouse),
    mouseDown: page.mouse.down.bind(page.mouse),
    mouseUp: page.mouse.up.bind(page.mouse),
    mouseWheel: page.mouse.wheel?.bind(page.mouse),
    mouseDragAndDrop: page.mouse.dragAndDrop?.bind(page.mouse),

    keyboardType: page.keyboard.type.bind(page.keyboard),
    keyboardDown: page.keyboard.down.bind(page.keyboard),
    keyboardUp: page.keyboard.up.bind(page.keyboard),
    keyboardPress: page.keyboard.press.bind(page.keyboard),
    keyboardSendCharacter: page.keyboard.sendCharacter.bind(page.keyboard),
  };

  page._original = originals;
  page._humanCfg = cfg;

  const stealth = new StealthEval(page);
  page._stealth = stealth;

  let cdpSession = null;
  const ensureCdp = async () => {
    if (!cdpSession) {
      try {
        cdpSession = await stealth.getCdpSession();
      } catch (error) {
        console.error('[r0browser] Failed to create humanize CDP session:', error);
      }
    }
    return cdpSession;
  };

  const raw = {
    move: originals.mouseMove,
    down: originals.mouseDown,
    up: originals.mouseUp,
    wheel: async (deltaX, deltaY) => {
      if (originals.mouseWheel) {
        await originals.mouseWheel({ deltaX, deltaY });
      }
    },
  };

  const rawKb = {
    down: originals.keyboardDown,
    up: originals.keyboardUp,
    type: originals.keyboardType,
    insertText: originals.keyboardSendCharacter,
  };

  async function ensureCursorInit() {
    if (!cursor.initialized) {
      cursor.x = Math.round(rand(cfg.initial_cursor_x[0], cfg.initial_cursor_x[1]));
      cursor.y = Math.round(rand(cfg.initial_cursor_y[0], cfg.initial_cursor_y[1]));
      await originals.mouseMove(cursor.x, cursor.y);
      cursor.initialized = true;
    }
  }

  // ==== goto ====
  const humanGoto = async (url, options) => {
    const response = await originals.goto(url, options);
    stealth.invalidate();
    patchFrames(page, cfg, cursor, raw, rawKb, originals, stealth);
    return response;
  };

  // ==== click (with clickCount support for dblclick) ====
  const humanClickFn = async (selector, options) => {
    await ensureCursorInit();
    const callCfg = mergeConfig(cfg, options?.human_config ?? options);
    if (callCfg.idle_between_actions) {
      await humanIdle(raw, cursor.x, cursor.y, callCfg);
    }
    const { box, cursorX, cursorY } = await scrollToElement(
      page,
      raw,
      selector,
      cursor.x,
      cursor.y,
      callCfg,
      options?.timeout
    );
    cursor.x = cursorX;
    cursor.y = cursorY;
    const isInput = await isInputElement(stealth, selector);
    const target = clickTarget(box, isInput, callCfg);
    await humanMove(raw, cursor.x, cursor.y, target.x, target.y, callCfg);
    cursor.x = target.x;
    cursor.y = target.y;

    await humanPress(raw, isInput, callCfg, options);
  };

  // ==== hover ====
  const humanHoverFn = async (selector, options) => {
    await ensureCursorInit();
    const callCfg = mergeConfig(cfg, options?.human_config ?? options);
    if (callCfg.idle_between_actions) {
      await humanIdle(raw, cursor.x, cursor.y, callCfg);
    }
    const { box, cursorX, cursorY } = await scrollToElement(
      page,
      raw,
      selector,
      cursor.x,
      cursor.y,
      callCfg,
      options?.timeout
    );
    cursor.x = cursorX;
    cursor.y = cursorY;
    const target = clickTarget(box, false, callCfg);
    await humanMove(raw, cursor.x, cursor.y, target.x, target.y, callCfg);
    cursor.x = target.x;
    cursor.y = target.y;
  };

  // ==== type ====
  const humanTypeFn = async (selector, text, options) => {
    const callCfg = mergeConfig(cfg, options?.human_config ?? options);
    await sleep(randRange(callCfg.field_switch_delay));
    await humanClickFn(selector, options);
    await sleep(rand(100, 250));
    const cdp = await ensureCdp();
    await humanType(rawKb, text, callCfg, cdp);
  };

  // ==== select ====
  const humanSelectFn = async (selector, ...values) => {
    await humanHoverFn(selector);
    await sleep(rand(100, 300));
    return originals.select(selector, ...values);
  };

  // ==== focus ====
  const humanFocusFn = async (selector) => {
    if (!(await isSelectorFocused(stealth, selector))) {
      await humanClickFn(selector);
    }
  };

  // ==== tap ====
  const humanTapFn = async (selector, options) => {
    await humanClickFn(selector, options);
  };

  // ============================================================
  // Assign page-level patches
  // ============================================================
  page.goto = humanGoto;
  page.click = humanClickFn;
  page.hover = humanHoverFn;
  page.type = humanTypeFn;
  page.select = humanSelectFn;
  page.focus = humanFocusFn;
  page.tap = humanTapFn;

  // ============================================================
  // Mouse patches
  // ============================================================
  page.mouse.move = async (x, y, _options) => {
    await ensureCursorInit();
    await humanMove(raw, cursor.x, cursor.y, x, y, cfg);
    cursor.x = x;
    cursor.y = y;
  };

  page.mouse.click = async (x, y, options) => {
    await ensureCursorInit();
    await humanMove(raw, cursor.x, cursor.y, x, y, cfg);
    cursor.x = x;
    cursor.y = y;

    await humanPress(raw, false, cfg, options);
  };

  if (originals.mouseWheel) {
    page.mouse.wheel = async (options) => {
      const dx = options?.deltaX ?? 0;
      const dy = options?.deltaY ?? 0;
      // page.mouse.wheel asks for a distance; turn the wheel by the nearest
      // whole number of notches (at least one), like a person would.
      const notch = await pageNotchPx(page, cfg);
      if (Math.abs(dy) > 0) {
        await smoothWheel(raw, Math.sign(dy) * Math.max(notch, Math.abs(dy)), cfg, 'y', notch);
      }
      if (Math.abs(dx) > 0) {
        await smoothWheel(raw, Math.sign(dx) * Math.max(notch, Math.abs(dx)), cfg, 'x', notch);
      }
    };
  }

  if (originals.mouseDragAndDrop) {
    page.mouse.dragAndDrop = async (start, target, _options) => {
      await ensureCursorInit();
      await humanMove(raw, cursor.x, cursor.y, start.x, start.y, cfg);
      cursor.x = start.x;
      cursor.y = start.y;
      await sleep(rand(100, 200));
      await originals.mouseDown();
      await sleep(rand(80, 150));
      await humanMove(raw, cursor.x, cursor.y, target.x, target.y, cfg);
      cursor.x = target.x;
      cursor.y = target.y;
      await sleep(rand(80, 150));
      await originals.mouseUp();
    };
  }

  // ============================================================
  // Keyboard patches
  // ============================================================
  page.keyboard.type = async (text, _options) => {
    const cdp = await ensureCdp();
    await humanType(rawKb, text, cfg, cdp);
  };

  page.keyboard.press = async (key, options) => {
    await sleep(rand(20, 60));
    await pressWithDelay(originals.keyboardPress, key, options, keyHold(cfg));
  };

  page.keyboard.down = async (key) => {
    await sleep(rand(10, 30));
    await originals.keyboardDown(key);
  };

  page.keyboard.up = async (key) => {
    await sleep(rand(10, 30));
    await originals.keyboardUp(key);
  };

  // ============================================================
  // Store helpers for frame/element patching
  // ============================================================
  page._humanCursor = cursor;
  page._humanRaw = raw;
  page._humanRawKb = rawKb;
  page._ensureCursorInit = ensureCursorInit;

  // Initialize cursor
  cursor.x = rand(cfg.initial_cursor_x[0], cfg.initial_cursor_x[1]);
  cursor.y = rand(cfg.initial_cursor_y[0], cfg.initial_cursor_y[1]);
  originals
    .mouseMove(cursor.x, cursor.y)
    .then(() => {
      cursor.initialized = true;
    })
    .catch(() => {});

  // Patch frames
  patchFrames(page, cfg, cursor, raw, rawKb, originals, stealth);

  // Patch ElementHandle selectors
  patchElementHandle(page, cfg, cursor, raw, rawKb, originals, stealth);

  return page;
}

// ============================================================================
// ElementHandle patching — PUPPETEER-SPECIFIC
// ============================================================================

function patchElementHandle(page, cfg, cursor, raw, rawKb, originals, stealth) {
  const orig$ = page.$.bind(page);
  const orig$$ = page.$$.bind(page);
  const origWaitForSelector = page.waitForSelector.bind(page);

  page.$ = async (selector) => {
    const el = await orig$(selector);
    if (el) patchSingleElementHandle(el, page, cfg, cursor, raw, rawKb, originals, stealth);
    return el;
  };

  page.$$ = async (selector) => {
    const els = await orig$$(selector);
    for (const el of els) {
      patchSingleElementHandle(el, page, cfg, cursor, raw, rawKb, originals, stealth);
    }
    return els;
  };

  page.waitForSelector = async (selector, options) => {
    const el = await origWaitForSelector(selector, options);
    if (el) patchSingleElementHandle(el, page, cfg, cursor, raw, rawKb, originals, stealth);
    return el;
  };
}

function patchSingleElementHandle(el, page, cfg, cursor, raw, rawKb, originals, stealth) {
  if (el._humanPatched) return;
  el._humanPatched = true;

  const origElClick = el.click.bind(el);
  const origElHover = el.hover.bind(el);
  const origElType = el.type.bind(el);
  const origElPress = el.press?.bind(el);
  const origElTap = el.tap?.bind(el);
  const origElFocus = el.focus?.bind(el);
  const origElDragAndDrop = el.dragAndDrop?.bind(el);
  const origElSelect = el.select?.bind(el);
  const origElDrop = el.drop?.bind(el);
  // Puppeteer v22+ adds ElementHandle.scrollIntoView(); earlier versions
  // expose it implicitly via evaluate(node => node.scrollIntoView()).
  const origElScrollIntoView = el.scrollIntoView?.bind(el);

  // --- Nested selectors ---
  const origEl$ = el.$.bind(el);
  const origEl$$ = el.$$.bind(el);
  const origElWaitForSelector = el.waitForSelector.bind(el);

  el.$ = async (selector) => {
    const child = await origEl$(selector);
    if (child) patchSingleElementHandle(child, page, cfg, cursor, raw, rawKb, originals, stealth);
    return child;
  };

  el.$$ = async (selector) => {
    const children = await origEl$$(selector);
    for (const child of children) {
      patchSingleElementHandle(child, page, cfg, cursor, raw, rawKb, originals, stealth);
    }
    return children;
  };

  el.waitForSelector = async (selector, options) => {
    const child = await origElWaitForSelector(selector, options);
    if (child) patchSingleElementHandle(child, page, cfg, cursor, raw, rawKb, originals, stealth);
    return child;
  };

  // --- Helper: get box and move cursor. Accepts a per-call `callCfg` so
  // type/fill overrides like `el.type(text, { typing_delay: 30 })` carry
  // through to mouse timing for that single call. Also scrolls into view
  // first so off-screen elements work (#129, #172 follow-up).
  const moveToElement = async (callCfg = cfg) => {
    await page._ensureCursorInit();

    try {
      const { cursorX, cursorY } = await humanScrollIntoView(
        page,
        raw,
        () => el.boundingBox().then((b) => b ?? null),
        cursor.x,
        cursor.y,
        callCfg
      );
      cursor.x = cursorX;
      cursor.y = cursorY;
    } catch {
      // let boundingBox() decide
    }

    const box = await el.boundingBox();
    if (!box) return null;

    const isInp = await isInputElementHandle(stealth, el);
    const target = clickTarget(box, isInp, callCfg);

    if (callCfg.idle_between_actions) {
      await humanIdle(raw, cursor.x, cursor.y, callCfg);
    }

    await humanMove(raw, cursor.x, cursor.y, target.x, target.y, callCfg);
    cursor.x = target.x;
    cursor.y = target.y;
    return { box, isInp };
  };

  // --- el.click() ---
  el.click = async (options) => {
    const callCfg = mergeConfig(cfg, options?.human_config ?? options);
    const info = await moveToElement(callCfg);
    if (!info) return origElClick(options);

    await humanPress(raw, info.isInp, callCfg, options);
  };

  // --- el.hover() ---
  el.hover = async () => {
    const info = await moveToElement();
    if (!info) return origElHover();
  };

  // --- el.type() ---
  el.type = async (text, options) => {
    const callCfg = mergeConfig(cfg, options?.human_config ?? options);
    const info = await moveToElement(callCfg);
    if (!info) return origElType(text, options);
    await humanPress(raw, info.isInp, callCfg, undefined);
    await sleep(rand(100, 250));
    const cdp = await stealth.getCdpSession().catch(() => null);
    await humanType(rawKb, text, callCfg, cdp);
  };

  // --- el.scrollIntoView() ---
  // Puppeteer-only equivalent of Playwright's scrollIntoViewIfNeeded.
  // Replaces the native snap-scroll (a strong bot signal) with the same
  // accelerate -> cruise -> decelerate -> overshoot wheel sequence used by
  // page.click(). Only patched when the underlying ElementHandle exposes
  // `scrollIntoView` (Puppeteer v22+).
  if (origElScrollIntoView) {
    el.scrollIntoView = async (options) => {
      const callCfg = mergeConfig(cfg, options?.human_config ?? options);
      await page._ensureCursorInit();
      try {
        const { cursorX, cursorY } = await humanScrollIntoView(
          page,
          raw,
          () => el.boundingBox().then((b) => b ?? null),
          cursor.x,
          cursor.y,
          callCfg
        );
        cursor.x = cursorX;
        cursor.y = cursorY;
      } catch {
        return origElScrollIntoView(options);
      }
    };
  }

  // --- el.press() ---
  if (origElPress) {
    el.press = async (key, options) => {
      await sleep(rand(20, 60));
      await pressWithDelay(originals.keyboardPress, key, options, keyHold(cfg));
    };
  }

  // --- el.tap() ---
  if (origElTap) {
    el.tap = async () => {
      const info = await moveToElement();
      if (!info) return origElTap();
      await humanPress(raw, info.isInp, cfg, undefined);
    };
  }

  // --- el.focus() ---
  if (origElFocus) {
    el.focus = async () => {
      const info = await moveToElement();
      if (!info) return origElFocus();
      await humanPress(raw, info.isInp, cfg, undefined);
    };
  }

  // --- el.select() ---
  if (origElSelect) {
    el.select = async (...values) => {
      const info = await moveToElement();
      if (!info) return origElSelect(...values);
      await humanPress(raw, false, cfg, undefined);
      await sleep(rand(100, 300));
      return origElSelect(...values);
    };
  }

  // --- el.drop() ---
  if (origElDrop) {
    el.drop = async (draggable, options) => {
      const srcBox = await draggable.boundingBox();
      const tgtBox = await el.boundingBox();

      if (srcBox && tgtBox) {
        const sx = srcBox.x + srcBox.width / 2;
        const sy = srcBox.y + srcBox.height / 2;
        const tx = tgtBox.x + tgtBox.width / 2;
        const ty = tgtBox.y + tgtBox.height / 2;

        await page._ensureCursorInit();
        await humanMove(raw, cursor.x, cursor.y, sx, sy, cfg);
        cursor.x = sx;
        cursor.y = sy;
        await sleep(rand(100, 200));
        await originals.mouseDown();
        await sleep(rand(80, 150));
        await humanMove(raw, cursor.x, cursor.y, tx, ty, cfg);
        cursor.x = tx;
        cursor.y = ty;
        await sleep(rand(80, 150));
        await originals.mouseUp();
      } else {
        return origElDrop(draggable, options);
      }
    };
  }

  // --- el.dragAndDrop() ---
  if (origElDragAndDrop) {
    el.dragAndDrop = async (targetEl, options) => {
      const srcBox = await el.boundingBox();
      const tgtBox = await targetEl.boundingBox();

      if (srcBox && tgtBox) {
        const sx = srcBox.x + srcBox.width / 2;
        const sy = srcBox.y + srcBox.height / 2;
        const tx = tgtBox.x + tgtBox.width / 2;
        const ty = tgtBox.y + tgtBox.height / 2;

        await page._ensureCursorInit();
        await humanMove(raw, cursor.x, cursor.y, sx, sy, cfg);
        cursor.x = sx;
        cursor.y = sy;
        await sleep(rand(100, 200));
        await originals.mouseDown();
        await sleep(rand(80, 150));
        await humanMove(raw, cursor.x, cursor.y, tx, ty, cfg);
        cursor.x = tx;
        cursor.y = ty;
        await sleep(rand(80, 150));
        await originals.mouseUp();
      } else {
        return origElDragAndDrop(targetEl, options);
      }
    };
  }
}

// ============================================================================
// Frame-level patching — native Puppeteer Frame methods only
// Puppeteer Frame has: click, hover, type, select, focus, tap
// ============================================================================

function patchFrames(page, cfg, cursor, raw, rawKb, originals, stealth) {
  const patchFrame = (frame) => {
    if (frame._humanPatched) return;
    patchSingleFrame(frame, page, cfg, cursor, raw, rawKb, originals, stealth);
    frame._humanPatched = true;
  };

  if (!page._humanFrameListenerAttached) {
    page.on('frameattached', (frame) => {
      try {
        patchFrame(frame);
      } catch (error) {
        console.error('[r0browser] Failed to humanize dynamically attached frame:', error);
        throw error;
      }
    });
    // Invalidate the isolated world on any main-frame nav, not just goto, so
    // click/form navigations don't leave it bound to a stale doc (#507).
    page.on('framenavigated', (frame) => {
      if (stealth && frame === page.mainFrame()) stealth.invalidate();
    });
    page._humanFrameListenerAttached = true;
  }

  for (const frame of iterFrames(page)) {
    patchFrame(frame);
  }
}

function patchSingleFrame(frame, page, cfg, cursor, raw, rawKb, originals, stealth) {
  const origFrameSelect = frame.select.bind(frame);

  // Frame actions resolve the selector inside *this* frame (stock Puppeteer
  // semantics, #184), then run the humanized ElementHandle action; the handle's
  // boundingBox() is in page coordinates, so the cursor travels correctly into
  // the iframe. Waiting honours `timeout` like Puppeteer's own frame.click.
  if (frame === page.mainFrame()) {
    // The main frame is the page: use the page-level humanized actions.
    frame.click = (selector, options) => page.click(selector, options);
    frame.hover = (selector, options) => page.hover(selector, options);
    frame.type = (selector, text, options) => page.type(selector, text, options);
    frame.select = (selector, ...values) => page.select(selector, ...values);
    frame.focus = (selector) => page.focus(selector);
    frame.tap = (selector, options) => page.tap(selector, options);
  } else {
    patchChildFrameActions();
  }

  function patchChildFrameActions() {
    const origFrameWaitForSelectorRaw = frame.waitForSelector.bind(frame);

    const inFrame = async (selector, timeout) => {
      const el = await origFrameWaitForSelectorRaw(selector, { timeout });
      if (!el) throw new Error(`No element found for selector: ${selector}`);
      patchSingleElementHandle(el, page, cfg, cursor, raw, rawKb, originals, stealth);
      return el;
    };

    frame.click = async (selector, options) => {
      const el = await inFrame(selector, options?.timeout);
      try {
        await el.click(options);
      } finally {
        await el.dispose().catch(() => {});
      }
    };

    frame.hover = async (selector, options) => {
      const el = await inFrame(selector, options?.timeout);
      try {
        await el.hover();
      } finally {
        await el.dispose().catch(() => {});
      }
    };

    frame.type = async (selector, text, options) => {
      const el = await inFrame(selector, options?.timeout);
      try {
        await el.type(text, options);
      } finally {
        await el.dispose().catch(() => {});
      }
    };

    frame.select = async (selector, ...values) => {
      const el = await inFrame(selector);
      try {
        await el.hover();
        await sleep(rand(100, 300));
        return await origFrameSelect(selector, ...values);
      } finally {
        await el.dispose().catch(() => {});
      }
    };

    frame.focus = async (selector) => {
      const el = await inFrame(selector);
      try {
        await el.focus();
      } finally {
        await el.dispose().catch(() => {});
      }
    };

    frame.tap = async (selector, options) => {
      const el = await inFrame(selector, options?.timeout);
      try {
        await el.click(options);
      } finally {
        await el.dispose().catch(() => {});
      }
    };
  }

  // Patch frame.$() to return patched ElementHandles
  const origFrame$ = frame.$.bind(frame);
  const origFrame$$ = frame.$$.bind(frame);
  const origFrameWaitForSelector = frame.waitForSelector.bind(frame);

  frame.$ = async (selector) => {
    const el = await origFrame$(selector);
    if (el) patchSingleElementHandle(el, page, cfg, cursor, raw, rawKb, originals, stealth);
    return el;
  };

  frame.$$ = async (selector) => {
    const els = await origFrame$$(selector);
    for (const el of els) {
      patchSingleElementHandle(el, page, cfg, cursor, raw, rawKb, originals, stealth);
    }
    return els;
  };

  frame.waitForSelector = async (selector, options) => {
    const el = await origFrameWaitForSelector(selector, options);
    if (el) patchSingleElementHandle(el, page, cfg, cursor, raw, rawKb, originals, stealth);
    return el;
  };
}

function* iterFrames(page) {
  try {
    const mainFrame = page.mainFrame();
    yield mainFrame;
    for (const child of mainFrame.childFrames()) {
      yield child;
    }
  } catch (error) {
    console.error('[r0browser] Failed to enumerate page frames:', error);
  }
}

// ============================================================================
// Browser-level patching
// ============================================================================

export function patchBrowser(browser, cfg) {
  browser
    .pages()
    .then((pages) => {
      for (const page of pages) {
        if (!page._original) {
          patchPage(page, cfg, new CursorState());
        }
      }
    })
    .catch(() => {});

  const origNewPage = browser.newPage.bind(browser);
  browser.newPage = async () => {
    const page = await origNewPage();
    if (!page._original) {
      patchPage(page, cfg, new CursorState());
    }
    return page;
  };

  // v21: createIncognitoBrowserContext
  // v22+: createBrowserContext (renamed in puppeteer/puppeteer#11834)
  for (const methodName of ['createBrowserContext', 'createIncognitoBrowserContext']) {
    if (typeof browser[methodName] === 'function') {
      const origCreateContext = browser[methodName].bind(browser);
      browser[methodName] = async (options) => {
        const context = await origCreateContext(options);

        const origCtxNewPage = context.newPage.bind(context);
        context.newPage = async () => {
          const page = await origCtxNewPage();
          if (!page._original) {
            patchPage(page, cfg, new CursorState());
          }
          return page;
        };

        return context;
      };
    }
  }

  browser.on('targetcreated', async (target) => {
    try {
      if (target.type() === 'page') {
        const page = await target.page();
        if (page && !page._original) {
          patchPage(page, cfg, new CursorState());
        }
      }
    } catch (error) {
      console.error('[r0browser] Failed to humanize newly created page:', error);
    }
  });
}
