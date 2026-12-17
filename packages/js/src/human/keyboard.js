/**
 * Human-like keyboard input.
 *
 * Shift symbols are typed through CDP `Input.dispatchKeyEvent`, so the page
 * sees trusted key events and no evaluation stack frame. Nothing in this
 * module ever evaluates script in the page's main world.
 *
 * Ported from CloakBrowser (`js/src/human/keyboard.ts`).
 * MIT License — Copyright (c) 2026 CloakHQ.
 */

import { randLog, randLognormal, randRange, sleep } from './config.js';

/** Press `key` with the delay the caller asked for, or a default one. */
export async function pressWithDelay(press, key, options, defaultDelay) {
  const delay = options?.delay ?? defaultDelay;
  if (delay === undefined) {
    await press(key);
    return;
  }
  await press(key, { delay });
}

export const SHIFT_SYMBOLS = new Set([
  '@', '#', '!', '$', '%', '^', '&', '*', '(', ')',
  '_', '+', '{', '}', '|', ':', '"', '<', '>', '?', '~',
]);

export const NEARBY_KEYS = {
  a: 'sqwz', b: 'vghn', c: 'xdfv', d: 'sfecx', e: 'wrsdf',
  f: 'dgrtcv', g: 'fhtyb', h: 'gjybn', i: 'ujko', j: 'hkunm',
  k: 'jloi', l: 'kop', m: 'njk', n: 'bhjm', o: 'iklp',
  p: 'ol', q: 'wa', r: 'edft', s: 'awedxz', t: 'rfgy',
  u: 'yhji', v: 'cfgb', w: 'qase', x: 'zsdc', y: 'tghu',
  z: 'asx',
  // Digits stay digits: a letter typo is rejected by <input type=number>,
  // so the correcting Backspace would delete the previous real digit (#573).
  1: '2', 2: '13', 3: '24', 4: '35', 5: '46',
  6: '57', 7: '68', 8: '79', 9: '80', 0: '9',
};

/**
 * CDP key code for each shift symbol's physical key.
 * Used by Input.dispatchKeyEvent to produce isTrusted=true events.
 */
export const SHIFT_SYMBOL_CODES = {
  '!': 'Digit1', '@': 'Digit2', '#': 'Digit3', '$': 'Digit4',
  '%': 'Digit5', '^': 'Digit6', '&': 'Digit7', '*': 'Digit8',
  '(': 'Digit9', ')': 'Digit0', _: 'Minus', '+': 'Equal',
  '{': 'BracketLeft', '}': 'BracketRight', '|': 'Backslash',
  ':': 'Semicolon', '"': 'Quote', '<': 'Comma', '>': 'Period',
  '?': 'Slash', '~': 'Backquote',
};

/** Physical key of each unshifted digit / punctuation character, so a shift
 * symbol and its base character ("1" and "!") count as the same key. */
const BASE_KEY_CODES = {
  1: 'Digit1', 2: 'Digit2', 3: 'Digit3', 4: 'Digit4', 5: 'Digit5',
  6: 'Digit6', 7: 'Digit7', 8: 'Digit8', 9: 'Digit9', 0: 'Digit0',
  '-': 'Minus', '=': 'Equal', '[': 'BracketLeft', ']': 'BracketRight',
  '\\': 'Backslash', ';': 'Semicolon', "'": 'Quote', ',': 'Comma',
  '.': 'Period', '/': 'Slash', '`': 'Backquote',
};

/**
 * The physical key that types `ch`: "x" and "X" are one key, so are "1" and
 * "!". Used so a key never goes down while it is still held.
 */
export function physicalKey(ch) {
  return SHIFT_SYMBOL_CODES[ch] || BASE_KEY_CODES[ch] || ch.toLowerCase();
}

/**
 * Windows virtual key codes for shift symbols.
 * Input.dispatchKeyEvent uses these to match real keyboard behavior.
 */
export const SHIFT_SYMBOL_KEYCODES = {
  '!': 49, '@': 50, '#': 51, '$': 52, '%': 53,
  '^': 54, '&': 55, '*': 56, '(': 57, ')': 48,
  _: 189, '+': 187, '{': 219, '}': 221, '|': 220,
  ':': 186, '"': 222, '<': 188, '>': 190, '?': 191,
  '~': 192,
};

export function isAscii(ch) {
  const code = ch.codePointAt(0);
  return code !== undefined && code < 128;
}

/** The key next to `ch` that a slip of the finger would hit (same case). */
export function getNearbyKey(ch) {
  const lower = ch.toLowerCase();
  if (lower in NEARBY_KEYS) {
    const neighbors = NEARBY_KEYS[lower];
    const wrong = neighbors[Math.floor(Math.random() * neighbors.length)];
    return ch === ch.toUpperCase() && ch !== ch.toLowerCase() ? wrong.toUpperCase() : wrong;
  }
  return ch;
}

// ---------------------------------------------------------------------------
// Key timing (shared by the action pipeline)
// ---------------------------------------------------------------------------
//
// Numbers come from the 136M Keystrokes data (Dhakal et al., CHI 2018):
// letters typed with the other hand follow ~20% faster than letters of the
// same hand, a repeated letter (same finger) is slower, and the first letter
// of a word (after a space) is the slowest. People commonly press the next
// key before letting go of the previous one (rollover).

const LEFT_HAND = new Set('qwertasdfgzxcvb`12345~!@#$%');

export function hand(ch) {
  const c = ch.toLowerCase();
  if (!c || c.length !== 1 || c.charCodeAt(0) > 127 || /\s/.test(c)) return null;
  return LEFT_HAND.has(c) ? 'L' : 'R';
}

/** How much slower / faster than average the press of `ch` follows `prev`. */
export function gapFactor(prev, ch) {
  if (!prev) return 1;
  if (prev === ' ') return 1.3;
  if (ch === ' ') return 0.9;
  if (prev.toLowerCase() === ch.toLowerCase()) return 1.05;
  const hp = hand(prev);
  const hc = hand(ch);
  if (hp && hc) return hp !== hc ? 0.85 : 1.1;
  return 1;
}

/**
 * Milliseconds from the press of `prev` to the press of `ch` (log-normal
 * around `typing_delay`, plus occasional thinking pauses before words).
 */
export function keyGap(cfg, prev, ch) {
  const median = Math.max(1, cfg.typing_delay * gapFactor(prev, ch));
  const spread = Math.max(0, cfg.typing_delay_spread);
  const sigma = cfg.typing_delay > 0 ? Math.log1p(spread / cfg.typing_delay) : 0;
  let gap = randLognormal(median, sigma);
  const wordStart = prev === ' ' || prev === '';
  const chance = cfg.typing_pause_chance * (wordStart ? 1 : 0.1);
  if (chance > 0 && Math.random() < chance) gap += randRange(cfg.typing_pause_range);
  return Math.max(15, gap);
}

/** How long one key stays down (ms). */
export function keyHold(cfg) {
  return Math.max(1, randLog(cfg.key_hold));
}

// ---------------------------------------------------------------------------
// Typing timeline
// ---------------------------------------------------------------------------

const sleepMs = (ms) => (ms > 0 ? sleep(ms) : Promise.resolve());
const isUpper = (ch) => /^[A-Z]$/.test(ch);

/**
 * Presses keys on a timeline the way a person does: each press follows the
 * previous *press* after a letter-dependent gap, and each key is held for its
 * own time, so the next key often goes down before the previous one comes up
 * (rollover). Shift goes down before the letter and is usually let go just
 * before the letter key. Releases are queued and sent when due.
 *
 * `keys` is `{ down, up, insertText, cdp }`: `cdp` sends one
 * `Input.dispatchKeyEvent`.
 */
export class Typist {
  constructor(keys, cfg, delay) {
    this.keys = keys;
    this.cfg = cfg;
    this.delay = delay;
    this.prev = '';
    this.lastPress = null;
    this.ups = [];
    this.shiftUpDue = null;
    this.shiftDown = false;
  }

  async wait(until) {
    await sleepMs(until - performance.now());
  }

  async shift(down) {
    this.shiftDown = down;
    await (down ? this.keys.down('Shift') : this.keys.up('Shift'));
  }

  async up(u) {
    if (u.cdp) await this.keys.cdp(u.cdp);
    else if (u.key.length === 1 && isUpper(u.key) && !this.shiftDown) await this.keys.up(u.key.toLowerCase());
    else await this.keys.up(u.key);
  }

  /** Send every release due before `until` (in time order). */
  async flush(until) {
    for (;;) {
      let next = null;
      for (const u of this.ups) if (u.due <= until && (!next || u.due < next.due)) next = u;
      const shiftFirst =
        this.shiftUpDue !== null &&
        this.shiftUpDue <= until &&
        (!next || this.shiftUpDue <= next.due);
      if (shiftFirst) {
        await this.wait(this.shiftUpDue);
        this.shiftUpDue = null;
        await this.shift(false);
        continue;
      }
      if (!next) return;
      await this.wait(next.due);
      this.ups.splice(this.ups.indexOf(next), 1);
      await this.up(next);
    }
  }

  async key(ch) {
    const cfg = this.cfg;
    let at;
    if (this.lastPress === null) at = performance.now();
    else if (this.delay !== undefined && this.delay !== null) at = this.lastPress + this.delay;
    else at = this.lastPress + keyGap(cfg, this.prev, ch);
    const shifted = isUpper(ch) || SHIFT_SYMBOLS.has(ch);
    const textOnly = !isAscii(ch);
    // A key cannot go down twice: let the earlier press of the same physical
    // key ("x" before "X", "1" before "!") come up first.
    const key = physicalKey(ch);
    const same = this.ups.filter((u) => physicalKey(u.key) === key);
    if (same.length) at = Math.max(at, Math.min(...same.map((u) => u.due)) + 5);
    if (shifted) {
      if (this.shiftUpDue !== null) {
        this.shiftUpDue = null; // still down from the previous capital
        await this.flush(at);
      } else {
        const lead = randLog(cfg.shift_down_delay);
        // Shift goes down after the previous key comes up.
        await this.flush(at - lead);
        await this.wait(at - lead);
        await this.shift(true);
        // Keys due to come up while Shift is going down (e.g. the "x" of
        // "xX") are released before the capital is pressed.
        await this.flush(at);
      }
    } else {
      await this.flush(at);
      if (this.shiftUpDue !== null && ch !== 'Backspace') {
        // A lower-case key while Shift is still down: let it go first.
        this.shiftUpDue = null;
        await this.shift(false);
      }
    }
    await this.wait(at);
    this.lastPress = Math.max(at, performance.now());
    const hold0 = keyHold(cfg);
    const hold =
      this.delay !== undefined && this.delay !== null && this.delay < hold0 ? this.delay : hold0;
    const upAt = this.lastPress + hold;
    if (textOnly) {
      // Non-ASCII text has no key: it arrives as one input, like an IME.
      await this.keys.insertText(ch);
    } else if (SHIFT_SYMBOLS.has(ch)) {
      const code = SHIFT_SYMBOL_CODES[ch] || '';
      const vk = SHIFT_SYMBOL_KEYCODES[ch] || 0;
      await this.keys.cdp({
        type: 'keyDown',
        modifiers: 8,
        key: ch,
        code,
        windowsVirtualKeyCode: vk,
        text: ch,
        unmodifiedText: ch,
      });
      this.ups.push({
        due: upAt,
        key: ch,
        cdp: { type: 'keyUp', modifiers: 8, key: ch, code, windowsVirtualKeyCode: vk },
      });
    } else {
      await this.keys.down(ch);
      this.ups.push({ due: upAt, key: ch, cdp: null });
    }
    if (shifted) {
      // Usually let go of Shift around the letter's release, most often just
      // before it.
      this.shiftUpDue = Math.max(this.lastPress + 10, upAt + randRange(cfg.shift_up_delay));
      // The CDP keyUp of a shift symbol carries the Shift modifier.
      if (SHIFT_SYMBOLS.has(ch)) this.shiftUpDue = Math.max(this.shiftUpDue, upAt + 5);
    }
    this.prev = ch;
  }

  /** Release everything still held, on schedule. */
  async finish() {
    await this.flush(Infinity);
  }

  /**
   * Hands off the keys (before a pause): release, and start the next key
   * without a gap carried over from the last one.
   */
  async rest() {
    await this.finish();
    this.lastPress = null;
  }

  /** Error path: never leave a key stuck down. */
  async releaseAll() {
    const ups = this.ups;
    this.ups = [];
    for (const u of ups) {
      try {
        await this.up(u);
      } catch {
        // best effort
      }
    }
    this.shiftUpDue = null;
    if (this.shiftDown) {
      try {
        await this.shift(false);
      } catch {
        // best effort
      }
    }
  }
}

/**
 * Type `text` with human-like per-character timing, mistype simulation and
 * realistic shift handling.
 *
 * `raw` is `{ down, up, insertText }` — the page's unpatched keyboard. When a
 * CDP session is given, shift symbols are sent as `Input.dispatchKeyEvent`
 * (trusted events, no evaluation stack frame); without one the symbol is
 * inserted as text only, because dispatching a synthetic KeyboardEvent from
 * the page's main world would be both detectable and a stealth read this
 * layer refuses to make.
 */
export async function humanType(raw, text, cfg, cdpSession = null) {
  const keys = {
    down: (key) => raw.down(key),
    up: (key) => raw.up(key),
    insertText: (value) => raw.insertText(value),
    cdp: async (params) => {
      if (cdpSession) await cdpSession.send('Input.dispatchKeyEvent', params);
      else if (params.type === 'keyDown') await raw.insertText(params.key);
    },
  };
  const typist = new Typist(keys, cfg);
  try {
    for (const ch of [...text]) {
      // Mistype chance — only for ASCII alphanumeric
      if (Math.random() < cfg.mistype_chance && /^[a-zA-Z0-9]$/.test(ch)) {
        const wrong = getNearbyKey(ch);
        await typist.key(wrong);
        await typist.rest();
        await sleep(randRange(cfg.mistype_delay_notice));
        await typist.key('Backspace');
        await typist.rest();
        await sleep(randRange(cfg.mistype_delay_correct));
      }
      await typist.key(ch);
    }
    await typist.finish();
  } finally {
    await typist.releaseAll();
  }
}
