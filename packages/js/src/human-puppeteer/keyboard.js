/**
 * Human-like keyboard input for the Puppeteer entry point.
 *
 * The key timeline (log-normal holds, rollover, Shift usually released before
 * the letter) is the one the Playwright engine uses; only the primitives
 * differ: Puppeteer's `keyboard.down` / `keyboard.up` / `keyboard.sendCharacter`
 * are handed in as `{ down, up, insertText }`, and shift symbols go through
 * CDP `Input.dispatchKeyEvent` on the session of the page's isolated world.
 *
 * Ported from CloakBrowser (`js/src/human-puppeteer/keyboard.ts`).
 * MIT License — Copyright (c) 2026 CloakHQ.
 */

export { humanType, Typist, keyGap, keyHold, getNearbyKey, NEARBY_KEYS } from '../human/keyboard.js';
