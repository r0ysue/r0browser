import assert from 'node:assert/strict';
import test from 'node:test';

import {
  ApiKeyError,
  LAUNCH_DEFAULTS,
  Session,
  assertKnownOptions,
  buildCommand,
  ensureFingerprint,
  resolveApiKey,
  resolveCdpUrl,
} from '../src/index.js';
import { buildKernelEnv } from '../src/session.js';

test('the command line is the one the desktop client writes', () => {
  const command = buildCommand('/kernel/chrome', 9333, '/profile', {
    apiKey: 'R0AK-secret',
    fingerprintConfigPath: '/profile/fingerprint_config.json',
    workerId: 2,
    headless: true,
    proxy: 'http://127.0.0.1:1080',
    noSandbox: true,
    debug: false,
    extraArgs: ['--window-size=1920,1080'],
    cdpHost: '127.0.0.1',
  });
  assert.deepEqual(command, [
    '/kernel/chrome',
    '--remote-debugging-port=9333',
    '--remote-debugging-address=127.0.0.1',
    '--no-sandbox',
    '--fingerprint-config=/profile/fingerprint_config.json',
    '--worker-id=2',
    '--headless=new',
    '--user-data-dir=/profile',
    '--no-first-run',
    '--no-default-browser-check',
    '--proxy-server=http://127.0.0.1:1080',
    '--window-size=1920,1080',
  ]);
});

test('the kernel selects the authorization endpoint without a URL switch', () => {
  const before = process.env.R0_REGION;
  try {
    process.env.R0_REGION = 'global';
    const build = options => buildCommand('/kernel/chrome', 9333, '/profile', options);
    assert.deepEqual(build({ apiBase: 'https://api.r0browser.dev' }), build({}));
    assert.throws(() => build({ apiBase: 'https://example.test' }), /R0_REGION/);
    assert.throws(() => build({ extraArgs: ['--r0-api-base=https://example.test'] }), /r0-api-base/);
  } finally {
    if (before === undefined) delete process.env.R0_REGION;
    else process.env.R0_REGION = before;
  }
});

test('the key travels in the environment and never on the command line', () => {
  const command = buildCommand('/kernel/chrome', 9333, '/profile', { apiKey: 'R0AK-secret' });
  assert.equal(
    command.some((argument) => argument.includes('r0-api-key')),
    false
  );
  assert.equal(
    command.some((argument) => argument.includes('R0AK-secret')),
    false
  );

  process.env.R0_API_KEY = 'inherited';
  try {
    assert.equal(buildKernelEnv('R0AK-secret').R0_API_KEY, 'R0AK-secret');
    assert.equal('R0_API_KEY' in buildKernelEnv(''), false);
  } finally {
    delete process.env.R0_API_KEY;
  }
});

test('a command line without the optional switches stays short', () => {
  const command = buildCommand('/kernel/chrome', 9333, '/profile', {
    apiKey: '',
    fingerprintConfigPath: '',
    workerId: 0,
    headless: false,
    proxy: '',
    noSandbox: false,
    debug: false,
    extraArgs: [],
  });
  assert.deepEqual(command, [
    '/kernel/chrome',
    '--remote-debugging-port=9333',
    '--remote-debugging-address=127.0.0.1',
    '--user-data-dir=/profile',
    '--no-first-run',
    '--no-default-browser-check',
  ]);
});

test('the api key comes from the argument, then the environment, then the account', async () => {
  assert.deepEqual(await resolveApiKey({ apiKey: ' from-argument ' }), {
    key: 'from-argument',
    source: 'argument',
  });

  process.env.R0_API_KEY = 'from-env';
  try {
    assert.deepEqual(await resolveApiKey({}), { key: 'from-env', source: 'env:R0_API_KEY' });
  } finally {
    delete process.env.R0_API_KEY;
  }

  const account = { async browserApiKey() { return 'from-account'; } };
  assert.deepEqual(await resolveApiKey({ account }), { key: 'from-account', source: 'account' });
});

test('without a key and without an account the launch is refused', async () => {
  await assert.rejects(() => resolveApiKey({}), { name: 'ApiKeyError', message: /R0_API_KEY/ });
  await assert.rejects(() => resolveApiKey({ cloud: false }), {
    name: 'ApiKeyError',
    message: /cloud/,
  });
  const account = {
    async browserApiKey() {
      throw new Error('请重新登录');
    },
  };
  await assert.rejects(() => resolveApiKey({ account }), ApiKeyError);
  const empty = { async browserApiKey() { return ''; } };
  await assert.rejects(() => resolveApiKey({ account: empty }), ApiKeyError);
});

test('the address of a running kernel is read from the argument or the environment', () => {
  assert.equal(resolveCdpUrl('9333'), 'http://127.0.0.1:9333');
  assert.equal(resolveCdpUrl('http://127.0.0.1:9333/'), 'http://127.0.0.1:9333');
  assert.equal(resolveCdpUrl(''), '');
  process.env.R0BROWSER_CDP_URL = '9444';
  try {
    assert.equal(resolveCdpUrl(null), 'http://127.0.0.1:9444');
  } finally {
    delete process.env.R0BROWSER_CDP_URL;
  }
});

test('a name the launcher does not know is refused before anything starts', () => {
  const allowed = [...Object.keys(LAUNCH_DEFAULTS), 'cdpUrl', 'verify'];
  assert.throws(() => assertKnownOptions({ headles: true }, allowed), TypeError);
  assert.doesNotThrow(() => assertKnownOptions({ headless: true, verify: false }, allowed));
});

function fakePage(marker) {
  return {
    closed: false,
    async goto() {},
    async evaluate() {
      return marker;
    },
    async close() {
      this.closed = true;
    },
  };
}

const WANTED = { timezone: 'Europe/Berlin', language: 'de-DE', modules: true };
const GOOD = {
  language: 'de-DE',
  timezone: 'Europe/Berlin',
  user_agent: 'Mozilla/5.0 Chrome/154.0.0.0',
};
const MACHINE = {
  language: 'en-US',
  timezone: 'Asia/Shanghai',
  user_agent: 'Mozilla/5.0 Chrome/154.0.0.0',
};

test('a new tab is opened until the fingerprint is in place', async () => {
  const pages = [fakePage(MACHINE), fakePage(GOOD)];
  const result = await ensureFingerprint({
    openPage: async () => pages.shift(),
    wanted: WANTED,
    url: 'data:text/html,x',
    attempts: 6,
    timeout: 5000,
    settle: 0,
  });
  assert.equal(result.applied, true);
  assert.equal(result.attempts, 2);
  assert.equal(result.page.closed, false);
});

test('a launch that never shows its fingerprint says how many tabs were tried', async () => {
  const opened = [];
  const result = await ensureFingerprint({
    openPage: async () => {
      const page = fakePage(MACHINE);
      opened.push(page);
      return page;
    },
    wanted: WANTED,
    url: 'data:text/html,x',
    attempts: 3,
    timeout: 5000,
    settle: 0,
  });
  assert.equal(result.applied, false);
  assert.equal(result.attempts, 3);
  assert.equal(opened.filter((page) => page.closed).length, 2);
});

test('a browser that cannot open a tab ends the search', async () => {
  const result = await ensureFingerprint({
    openPage: async () => {
      throw new Error('no tab');
    },
    wanted: WANTED,
    url: 'data:text/html,x',
    attempts: 3,
    timeout: 5000,
    settle: 0,
  });
  assert.equal(result.applied, false);
  assert.equal(result.attempts, 0);
  assert.equal(result.page, null);
});

test('a page that cannot be read is not a page of the environment', async () => {
  const result = await ensureFingerprint({
    openPage: async () => ({
      async goto() {
        throw new Error('navigation failed');
      },
      async evaluate() {
        return GOOD;
      },
      async close() {},
    }),
    wanted: WANTED,
    url: 'data:text/html,x',
    attempts: 2,
    timeout: 5000,
    settle: 0,
  });
  assert.equal(result.applied, false);
  assert.equal(result.attempts, 2);
});

test('closing a session that never started is harmless', async () => {
  const session = new Session();
  await session.close({ removeProfileDir: true });
  assert.equal(session.process, null);
});
