/**
 * Browser-backed smoke test of the humanized input layer.
 *
 * It needs a kernel that is already running, so it connects over CDP instead
 * of starting one: set `R0BROWSER_CDP_URL` (for example
 * `http://127.0.0.1:9222`) to run it. Without that variable — and without
 * playwright-core installed — the test skips.
 */

import assert from 'node:assert/strict';
import test from 'node:test';

import { ENV_CDP_URL } from '../src/constants.js';
import { resolveConfig } from '../src/human/config.js';
import { patchPage } from '../src/human/patch.js';

const PAGE = 'data:text/html;charset=utf-8,' + encodeURIComponent(
  '<title>human</title>' +
    '<input id="name" type="text" style="position:absolute;left:40px;top:40px;width:200px;height:24px">' +
    '<button id="btn" style="position:absolute;left:40px;top:120px;width:120px;height:30px">go</button>' +
    '<div id="out" style="position:absolute;left:40px;top:200px">idle</div>' +
    '<script>document.getElementById("btn").addEventListener("click", () => {' +
    'document.getElementById("out").textContent = "clicked";});</script>'
);

test('a humanized page clicks, types and reads through the isolated world', async (t) => {
  const cdpUrl = String(process.env[ENV_CDP_URL] || '').trim();
  if (!cdpUrl) {
    t.skip(`no kernel to connect to: set ${ENV_CDP_URL} to run this test`);
    return;
  }

  let chromium;
  try {
    ({ chromium } = await import('playwright-core'));
  } catch {
    t.skip('playwright-core is not installed');
    return;
  }

  const browser = await chromium.connectOverCDP(cdpUrl);
  try {
    const context = browser.contexts()[0] ?? (await browser.newContext());
    const page = await context.newPage();
    await page.goto(PAGE);

    const cfg = resolveConfig('careful', {
      typing_delay: 5,
      typing_delay_spread: 0,
      mistype_chance: 0,
      idle_between_actions: false,
    });
    const human = patchPage(page, cfg);
    assert.ok(human);
    assert.equal(typeof page._original.click, 'function');
    assert.equal(typeof page._stealth_world.evaluate, 'function');

    // The isolated world is where every read happens: a plain expression
    // proves the InjectedScript and the helpers were installed there.
    assert.equal(await page._stealth_world.evaluate('1 + 1'), 2);
    assert.equal(
      await page._stealth_world.evaluate('typeof globalThis.__cloakH === "object"'),
      true
    );

    await page.click('#btn');
    assert.equal(await page.textContent('#out'), 'clicked');

    await page.fill('#name', 'hello');
    assert.equal(await page.inputValue('#name'), 'hello');

    // The raw escape hatch still reaches Playwright's own implementation.
    await page._original.fill('#name', 'raw');
    assert.equal(await page.inputValue('#name'), 'raw');
  } finally {
    await browser.close().catch(() => {});
  }
});
