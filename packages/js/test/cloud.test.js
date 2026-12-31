import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

import { globalRegion, regionEligible } from '../src/paths.js';
import { ApiKeyError, CloudAccount, CloudError, cloudLogin } from '../src/index.js';

test('global is the default and only a mainland time zone AND Simplified Chinese qualify', () => {
  const root = tempDir();
  assert.equal(globalRegion(root, ''), true);
  fs.writeFileSync(path.join(root, 'cloud-mode.json'), '{bad');
  assert.equal(globalRegion(root, ''), true);
  assert.equal(regionEligible('China Standard Time', 'zh-CN'), true);
  assert.equal(regionEligible('Asia/Shanghai', 'zh_Hans_CN'), true);
  assert.equal(regionEligible('Asia/Shanghai', 'en-US'), false);
  assert.equal(regionEligible('Asia/Shanghai', 'zh-Hant'), false);
  assert.equal(regionEligible('Asia/Singapore', 'zh-CN'), false);
  assert.equal(regionEligible('Asia/Taipei', 'zh-CN'), false);
  assert.equal(regionEligible('Etc/GMT-8', 'zh-CN'), false);
});

test('R0_REGION selects an isolated global service and rejects unknown regions', () => {
  const prev = process.env.R0_REGION;
  try {
    process.env.R0_REGION = 'global';
    const account = new CloudAccount({ dataDir: os.tmpdir() });
    assert.equal(account.origin, 'https://api.r0browser.dev');
    assert.equal(account.modeInfo().mode, 'global');
    assert.equal(path.basename(account.path), 'cloud-account-global.json');
    process.env.R0_REGION = 'other';
    assert.throws(() => new CloudAccount({ dataDir: os.tmpdir() }), /R0_REGION/);
  } finally {
    if (prev === undefined) delete process.env.R0_REGION;
    else process.env.R0_REGION = prev;
  }
});

test('cn reads a legacy account but only writes the cn file', () => {
  const dataDir = tempDir();
  fs.writeFileSync(path.join(dataDir, 'cloud-account-online.json'), '{"installation_id":"old"}');
  const account = new CloudAccount({ dataDir, origin: 'https://cloud.test' });
  assert.equal(account.modeInfo().mode, 'cn');
  assert.equal(account.load().installation_id, 'old');
  account.save({ installation_id: 'new' });
  assert.equal(path.basename(account.path), 'cloud-account-cn.json');
  assert.equal(account.load().installation_id, 'new');
});

function tempDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), 'r0-cloud-'));
}

function selectInternational(t) {
  const previous = process.env.R0_REGION;
  t.after(() => {
    if (previous === undefined) delete process.env.R0_REGION;
    else process.env.R0_REGION = previous;
  });
  process.env.R0_REGION = 'global';
}

/** A fetch that answers from a table of handlers, and records every call. */
function fakeFetch(routes) {
  const calls = [];
  const impl = async (url, init = {}) => {
    const apiPath = new URL(url).pathname.replace('/api/v1/', '');
    calls.push({
      path: apiPath,
      method: init.method,
      body: init.body ? JSON.parse(init.body) : null,
      auth: init.headers.Authorization || '',
    });
    const handler = routes[apiPath];
    if (!handler) {
      return new Response(JSON.stringify({ error: `没有 ${apiPath}` }), { status: 404 });
    }
    const answer = await handler({
      body: init.body ? JSON.parse(init.body) : null,
      auth: init.headers.Authorization || '',
      method: init.method,
      calls,
    });
    if (answer instanceof Response) return answer;
    return new Response(JSON.stringify(answer.body === undefined ? {} : answer.body), {
      status: answer.status === undefined ? 200 : answer.status,
    });
  };
  impl.calls = calls;
  return impl;
}

const TOKENS = { access_token: 'access-1', refresh_token: 'refresh-1' };
const DEVICE = { access_token: 'access-2', refresh_token: 'refresh-2' };

test('launch key uses a browser grant, a stable SDK device and no stored secrets', async (t) => {
  let active = 0;
  const account = accountWith({
    'auth/cli/key-exchange': () => ({ body: { access_token: 'preview', scope: 'browser' } }),
    'me/entitlement': () => ({ body: { total_instances: 1, active_connections: active } }),
    'client/fingerprints/generate-v3': () => ({ body: { fingerprint_config: { sample: true } } }),
  });
  t.after(() => fs.rmSync(account.dataDir, { recursive: true, force: true }));
  const preview = await account.fingerprintPreview({}, 'test-key');
  assert.deepEqual(preview.fingerprint_config, { sample: true });
  active = 1;
  await assert.rejects(account.fingerprintPreview({}, 'test-key'), /CONNECTION_LIMIT_REACHED/);
  const calls = account.fetchImpl.calls;
  assert.equal(calls.length, 5);
  assert.equal(calls[0].body.api_key, 'test-key');
  assert.equal(calls[0].body.installation_id, calls[3].body.installation_id);
  assert.equal(calls[1].auth, 'Bearer preview');
  assert.equal(calls[2].auth, 'Bearer preview');
  assert.equal(calls[2].body.api_key, undefined);
  assert.deepEqual(fs.readdirSync(account.dataDir), ['sdk-installation.id']);
  assert.equal(fs.readFileSync(path.join(account.dataDir, 'sdk-installation.id'), 'utf8'), calls[0].body.installation_id);
  assert.equal(account.tokens, null);
});

test('invalid key grants never reach the preview endpoint', async (t) => {
  const account = accountWith({
    'auth/cli/key-exchange': () => ({ body: { access_token: 'wrong-scope' } }),
  });
  t.after(() => fs.rmSync(account.dataDir, { recursive: true, force: true }));
  await assert.rejects(account.fingerprintPreview({}, 'test-key'), CloudError);
  assert.equal(account.fetchImpl.calls.length, 1);
});

function accountWith(routes, options = {}) {
  return new CloudAccount({
    dataDir: options.dataDir || tempDir(),
    fetchImpl: fakeFetch(routes),
    persistTokens: options.persistTokens || false,
  });
}

test('signing in registers this machine and keeps the tokens', async () => {
  const account = accountWith({
    'auth/login': ({ body }) => {
      assert.deepEqual(body, { email: 'a@b.c', password: 'secret' });
      return { body: TOKENS };
    },
    me: ({ auth }) => {
      assert.equal(auth, 'Bearer access-1');
      return { body: { entitlement: { active: true } } };
    },
    'client/register': ({ body, auth }) => {
      assert.equal(auth, 'Bearer access-1');
      assert.equal(typeof body.installation_id, 'string');
      assert.equal(body.platform.length > 0, true);
      return { body: DEVICE };
    },
  });
  const info = await account.login({ email: 'a@b.c', password: 'secret' });
  assert.equal(info.signed_in, true);
  assert.deepEqual(account.tokens, DEVICE);
});

test('an account that is not active keeps its tokens and waits for a device', async () => {
  const account = accountWith({
    'auth/login': () => ({ body: TOKENS }),
    me: () => ({ body: { entitlement: { active: false } } }),
  });
  await account.login({ email: 'a@b.c', password: 'secret' });
  assert.deepEqual(account.tokens, TOKENS);
  assert.equal(account.load().needs_device_registration, true);
});

test('a registration that fails signs the session out again', async () => {
  let loggedOut = false;
  const account = accountWith({
    'auth/login': () => ({ body: TOKENS }),
    me: () => ({ body: { entitlement: { active: true } } }),
    'client/register': () => ({ status: 403, body: { error: '名额已满' } }),
    'auth/logout': () => {
      loggedOut = true;
      return { body: { ok: true } };
    },
  });
  await assert.rejects(() => account.login({ email: 'a@b.c', password: 'secret' }), {
    message: '名额已满',
  });
  assert.equal(loggedOut, true);
  assert.equal(account.tokens, null);
});

test('a wrong password is refused by the service', async () => {
  const account = accountWith({
    'auth/login': () => ({ status: 401, body: { error: '邮箱或密码不正确' } }),
  });
  await assert.rejects(() => account.login({ email: 'a@b.c', password: 'nope' }), {
    name: 'CloudError',
    message: '邮箱或密码不正确',
    status: 401,
  });
});

test('an expired access token is refreshed once', async () => {
  let revealed = 0;
  const account = accountWith({
    'auth/login': () => ({ body: TOKENS }),
    me: () => ({ body: { entitlement: { active: true } } }),
    'client/register': () => ({ body: DEVICE }),
    'auth/refresh': ({ body }) => {
      assert.deepEqual(body, { refresh_token: 'refresh-2' });
      return { body: { access_token: 'access-3', refresh_token: 'refresh-3' } };
    },
    'me/api-keys/default/reveal': ({ auth }) => {
      revealed += 1;
      if (auth === 'Bearer access-2') return { status: 401, body: { error: '请重新登录' } };
      assert.equal(auth, 'Bearer access-3');
      return { body: { api_key: 'R0AK-key' } };
    },
  });
  await account.login({ email: 'a@b.c', password: 'secret' });
  assert.equal(await account.browserApiKey(), 'R0AK-key');
  assert.equal(revealed, 2);
  assert.equal(account.tokens.access_token, 'access-3');
});

test('a refresh that is refused drops the session', async () => {
  const account = accountWith({
    'auth/login': () => ({ body: TOKENS }),
    me: () => ({ body: { entitlement: { active: true } } }),
    'client/register': () => ({ body: DEVICE }),
    'me/api-keys/default/reveal': () => ({ status: 401, body: { error: '请重新登录' } }),
    'auth/refresh': () => ({ status: 401, body: { error: '请重新登录' } }),
  });
  await account.login({ email: 'a@b.c', password: 'secret' });
  await assert.rejects(() => account.browserApiKey(), { status: 401 });
  assert.equal(account.tokens, null);
});

test('a signed out account says so instead of calling the service', async () => {
  const account = accountWith({});
  await assert.rejects(() => account.browserApiKey(), { message: '请先登录云端账号' });
});

test('an account without a default key is refused', async () => {
  const account = accountWith({
    'auth/login': () => ({ body: TOKENS }),
    me: () => ({ body: { entitlement: { active: true } } }),
    'client/register': () => ({ body: DEVICE }),
    'me/api-keys/default/reveal': () => ({ body: { api_key: '  ' } }),
  });
  await account.login({ email: 'a@b.c', password: 'secret' });
  await assert.rejects(() => account.browserApiKey(), { message: /默认 API Key/ });
});

test('a sampled fingerprint is asked for and normalized', async () => {
  let asked = null;
  const account = accountWith({
    'auth/login': () => ({ body: TOKENS }),
    me: () => ({ body: { entitlement: { active: true } } }),
    'client/register': () => ({ body: DEVICE }),
    'client/fingerprints/generate-v3': ({ body }) => {
      asked = body;
      return {
        body: {
          config_schema: 2,
          generator_version: 'chromium-fingerprint-sampled-v2',
          catalog_version: 'real-samples-2026-11-11',
          master_seed: 'seed-1',
          fingerprint_config: { canvas_fp: {} },
        },
      };
    },
  });
  await account.login({ email: 'a@b.c', password: 'secret' });
  const preview = await account.fingerprintPreview({
    platform: 'windows',
    kernel_version: '154.0.8033.0',
    fingerprint: 'seed-1',
    timezone: 'Europe/Berlin',
    language: 'de-DE,de',
  });
  assert.deepEqual(asked, {
    platform: 'windows',
    kernel_version: '154.0.8033.0',
    master_seed: 'seed-1',
    timezone: 'Europe/Berlin',
    languages: ['de-DE', 'de'],
  });
  assert.equal(preview.fingerprint_generator_version, 'chromium-fingerprint-sampled-v2');
  assert.equal(preview.fingerprint_catalog_version, 'real-samples-2026-11-11');
  assert.deepEqual(preview.fingerprint_config, { canvas_fp: {} });
});

test('a fingerprint request without settings sends nulls, not empty strings', async () => {
  let asked = null;
  const account = accountWith({
    'auth/login': () => ({ body: TOKENS }),
    me: () => ({ body: { entitlement: { active: true } } }),
    'client/register': () => ({ body: DEVICE }),
    'client/fingerprints/generate-v3': ({ body }) => {
      asked = body;
      return { body: { fingerprint_config: {} } };
    },
  });
  await account.login({ email: 'a@b.c', password: 'secret' });
  await account.fingerprintPreview({ platform: 'macos' });
  assert.deepEqual(asked, {
    platform: 'macos',
    kernel_version: '',
    master_seed: null,
    timezone: null,
    languages: null,
  });
});

test('the release catalogue needs no session', async () => {
  const account = accountWith({
    'public/releases': () => ({ body: [{ kind: 'kernel', version: '154.0.8033.0' }] }),
  });
  const rows = await account.releases();
  assert.equal(rows.length, 1);
});

test('a service that cannot be reached says so', async () => {
  const account = new CloudAccount({
    dataDir: tempDir(),
    fetchImpl: async () => {
      throw new Error('ECONNREFUSED');
    },
  });
  await assert.rejects(() => account.releases(), {
    name: 'CloudError',
    message: '无法连接云端服务，请检查网络后重试',
  });
});

test('a failure without a body keeps the generic message', async () => {
  const account = new CloudAccount({
    dataDir: tempDir(),
    fetchImpl: async () => new Response('<html>502</html>', { status: 502 }),
  });
  await assert.rejects(() => account.releases(), {
    message: '云端请求失败',
    status: 502,
  });
});

test('the tokens stay out of the file unless they were asked for', async (t) => {
  selectInternational(t);
  const dataDir = tempDir();
  const routes = {
    'auth/login': () => ({ body: TOKENS }),
    me: () => ({ body: { entitlement: { active: true } } }),
    'client/register': () => ({ body: DEVICE }),
  };
  const memory = new CloudAccount({ dataDir, fetchImpl: fakeFetch(routes) });
  await memory.login({ email: 'a@b.c', password: 'secret' });
  const onDisk = JSON.parse(fs.readFileSync(path.join(dataDir, 'international', 'cloud-account-global.json'), 'utf8'));
  assert.equal(onDisk.tokens, undefined);
  assert.equal(typeof onDisk.installation_id, 'string');

  const persisted = new CloudAccount({
    dataDir,
    fetchImpl: fakeFetch(routes),
    persistTokens: true,
  });
  await persisted.login({ email: 'a@b.c', password: 'secret' });
  const again = JSON.parse(fs.readFileSync(path.join(dataDir, 'international', 'cloud-account-global.json'), 'utf8'));
  assert.deepEqual(again.tokens, DEVICE);
  const reopened = new CloudAccount({ dataDir, persistTokens: true, fetchImpl: fakeFetch({}) });
  assert.deepEqual(reopened.tokens, DEVICE);
});

test('cloudLogin needs an email and a password', async () => {
  await assert.rejects(() => cloudLogin({}), ApiKeyError);
  await assert.rejects(() => cloudLogin({ email: 'a@b.c' }), ApiKeyError);
});

test('cloudLogin reports a refused sign in as an api key error', async () => {
  const directory = tempDir();
  await assert.rejects(
    () =>
      cloudLogin({
        email: 'a@b.c',
        password: 'nope',
        accountDir: directory,
        fetchImpl: fakeFetch({
          'auth/login': () => ({ status: 401, body: { error: '邮箱或密码不正确' } }),
        }),
      }),
    { name: 'ApiKeyError', message: /云端登录失败/ }
  );
});

test('cloudLogin returns an account that already holds its tokens', async (t) => {
  selectInternational(t);
  const directory = tempDir();
  const account = await cloudLogin({
    email: 'a@b.c',
    password: 'secret',
    accountDir: directory,
    fetchImpl: fakeFetch({
      'auth/login': () => ({ body: TOKENS }),
      me: () => ({ body: { entitlement: { active: true } } }),
      'client/register': () => ({ body: DEVICE }),
    }),
  });
  assert.deepEqual(account.tokens, DEVICE);
  assert.equal(fs.existsSync(path.join(directory, 'international', 'cloud-account-global.json')), true);
});

test('the offline mode refuses to reveal a key', async () => {
  const before = process.env.R0_CLOUD_REQUIRED;
  process.env.R0_CLOUD_REQUIRED = 'false';
  try {
    const account = new CloudAccount({ dataDir: tempDir(), fetchImpl: fakeFetch({}) });
    await assert.rejects(() => account.browserApiKey(), { message: /R0_API_KEY/ });
  } finally {
    if (before === undefined) delete process.env.R0_CLOUD_REQUIRED;
    else process.env.R0_CLOUD_REQUIRED = before;
  }
});

test('a cloud error carries the status of the answer', async () => {
  const error = new CloudError('boom', 418);
  assert.equal(error.status, 418);
  assert.equal(error.name, 'CloudError');
});
