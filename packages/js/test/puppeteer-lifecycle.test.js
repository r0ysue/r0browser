import assert from 'node:assert/strict';
import test from 'node:test';
import { R0PuppeteerBrowser } from '../src/puppeteer.js';

for (const owned of [false, true]) {
  test(owned ? 'close a launched browser' : 'disconnect from a borrowed browser', async () => {
    const calls = [];
    const driver = {
      close: async () => calls.push('close'),
      disconnect: async () => calls.push('disconnect'),
    };
    const session = {
      process: owned ? { pid: 1 } : null,
      close: async () => calls.push('cleanup'),
    };
    const wrapper = new R0PuppeteerBrowser(driver, session);
    await wrapper.close();
    await wrapper.close();
    assert.deepEqual(calls, [owned ? 'close' : 'disconnect', 'cleanup']);
  });
}
