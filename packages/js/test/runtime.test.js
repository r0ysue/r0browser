import assert from 'node:assert/strict';
import { test } from 'node:test';
import { spawnSync } from 'node:child_process';
import { promises as fs } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { cliPath } from '../src/runtime.js';

test('help, version and bootstrap errors are available without the native runtime', () => {
  const file = fileURLToPath(new URL('../src/cli.js', import.meta.url));
  const run = (...args) => spawnSync(process.execPath, [file, ...args, '--json'], {
    encoding: 'utf8', env: { ...process.env, R0_CLI: 'unavailable.exe' },
  });
  assert.match(JSON.parse(run('--version').stdout).version, /^\d+\.\d+\.\d+$/);
  assert.match(JSON.parse(run('--lang', 'zh', '--help').stdout).help, /快速开始/);
  assert.equal(JSON.parse(run('list').stderr).code, 'CLI_UNAVAILABLE');
});

test('CLI override must be an absolute executable path', async () => {
  process.env.R0_CLI = 'bad.exe';
  await assert.rejects(cliPath(), /absolute path/);
  process.env.R0_CLI = process.execPath;
  assert.equal(await cliPath(), process.execPath);
  delete process.env.R0_CLI;
});

test('Windows runtime rejects a corrupt archive before unpacking', {
  skip: process.platform !== 'win32' || process.arch !== 'x64',
}, async () => {
  delete process.env.R0_CLI;
  process.env.R0_CLI_ARCHIVE = fileURLToPath(import.meta.url);
  process.env.LOCALAPPDATA = fileURLToPath(import.meta.url);
  await assert.rejects(cliPath(), /SHA-256/);
});

test('Windows reuses Setup and repairs damaged caches with the pinned ZIP', {
  skip: !process.env.R0_TEST_CLI_ZIP || process.platform !== 'win32',
}, async (t) => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'r0-js-'));
  t.after(() => fs.rm(root, { recursive: true, force: true, maxRetries: 5 }));
  process.env.LOCALAPPDATA = root;
  delete process.env.R0_CLI;
  delete process.env.R0_CLI_ARCHIVE;
  process.env.R0_CLI_BASE_URL = 'http://127.0.0.1:3000/cli-packages';
  const pin = JSON.parse(await fs.readFile(new URL('../src/windows-runtime.json', import.meta.url)));
  const archive = await fs.readFile(process.env.R0_TEST_CLI_ZIP);
  let downloads = 0;
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, 'http://127.0.0.1:3000/cli-packages/' + pin.file);
    assert.equal(options.redirect, 'error');
    downloads++;
    return new Response(archive);
  });
  const dir = path.join(root, 'R0Browser', 'cli', pin.sha256.slice(0, 32));
  const cached = path.join(dir, 'r0browser.exe');
  assert.equal(await cliPath(), cached);
  assert.equal(await cliPath(), cached);
  assert.equal(downloads, 1);
  await fs.writeFile(cached, 'damaged');
  assert.equal(await cliPath(), cached);
  assert.equal(downloads, 2);
  const installed = path.join(root, 'Programs', 'R0Browser CLI');
  await fs.mkdir(path.dirname(installed));
  await fs.rename(dir, installed);
  assert.equal(await cliPath(), path.join(installed, 'r0browser.exe'));
  assert.equal(downloads, 2);
  await fs.writeFile(path.join(installed, '_internal', 'VERSION'), 'old');
  assert.equal(await cliPath(), cached);
  assert.equal(downloads, 3);
});
