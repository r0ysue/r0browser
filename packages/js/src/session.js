/**
 * Everything one launch owns: the kernel process, the local proxy chain, the
 * profile directory and the fingerprint that was written into it.
 */

import { spawn } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';

import {
  CDP_STARTUP_TIMEOUT,
  ENV_API_KEY,
  ENV_CDP_HOST,
  ENV_CDP_PORT,
  ENV_CDP_URL,
  FINGERPRINT_ATTEMPTS,
  FINGERPRINT_SETTLE,
  FINGERPRINT_TIMEOUT,
  MARKER_FUNCTION,
} from './constants.js';
import { ApiKeyError, FingerprintError, LaunchError, R0BrowserError } from './errors.js';
import {
  buildFingerprintConfig,
  fingerprintInPlace,
  fingerprintMarkers,
  resolveFingerprint,
  writeProfileLanguage,
} from './fingerprint.js';
import { resolveKernel, VERSION_RE } from './kernel.js';
import { KernelNotFoundError } from './errors.js';
import { installKernel } from './runtime.js';
import { DATA, IS_LINUX, serviceOrigin } from './paths.js';
import { CloudAccount } from './cloud.js';
import { ProxyChain } from './proxychain.js';

/** What a launch asks for when the caller names nothing. */
export const LAUNCH_DEFAULTS = {
  headless: true,
  proxy: null,
  proxyUsername: '',
  proxyPassword: '',
  preproxy: null,
  preproxyUsername: '',
  preproxyPassword: '',
  fingerprint: null,
  timezone: '',
  language: '',
  platform: null,
  seed: null,
  geo: null,
  webrtc: 'proxy',
  cdpAntiDetection: true,
  cookies: null,
  apiKey: null,
  kernel: null,
  kernelVersion: null,
  download: true,
  userDataDir: null,
  workerId: 1,
  args: [],
  debug: false,
  noSandbox: true,
  cloud: true,
  apiBase: null,
  timeout: CDP_STARTUP_TIMEOUT,
  account: null,
  cdpHost: null,
  cdpPort: null,
};

/** The options `launch()` understands on top of the launch defaults. */
export const LAUNCH_EXTRA_OPTIONS = [
  'cdpUrl',
  'verify',
  'verifyUrl',
  'fingerprintAttempts',
  'fingerprintTimeout',
  'strict',
];

export function assertKnownOptions(options, allowed) {
  const unknown = Object.keys(options || {}).filter((name) => !allowed.includes(name));
  if (unknown.length) {
    throw new TypeError(`launch() 不认识的参数：${unknown.sort().join('、')}`);
  }
}

export function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** Return `{ key, source }`; without a key the kernel loads no fingerprint. */
export async function resolveApiKey({ apiKey = null, cloud = true, account = null } = {}) {
  if (apiKey) return { key: String(apiKey).trim(), source: 'argument' };
  const fromEnv = String(process.env[ENV_API_KEY] || '').trim();
  if (fromEnv) return { key: fromEnv, source: `env:${ENV_API_KEY}` };
  if (!account) {
    if (!cloud) {
      throw new ApiKeyError(
        `未提供 API Key（参数 apiKey 或环境变量 ${ENV_API_KEY}），且已关闭云端（cloud: false）。` +
          '没有 Key 内核不会加载任何指纹模块。'
      );
    }
    throw new ApiKeyError(
      `未提供 API Key（参数 apiKey 或环境变量 ${ENV_API_KEY}），也没有可用的云端账号。` +
        `请设置 ${ENV_API_KEY}，或把 cloudLogin() 的返回值作为 account 传入。`
    );
  }
  let key;
  try {
    key = await account.browserApiKey();
  } catch (exc) {
    throw new ApiKeyError(
      `无法从云端账号取得 API Key：${exc.message}。` +
        `请在 R0Browser 管理器里登录云端账号，或设置环境变量 ${ENV_API_KEY}。`
    );
  }
  if (!key) throw new ApiKeyError('云端账号没有可用的默认 API Key');
  return { key, source: 'account' };
}

function freePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

export async function cdpVersion(port, timeoutMs = 1000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`http://127.0.0.1:${port}/json/version`, {
      signal: controller.signal,
    });
    if (!response.ok) return null;
    return await response.json();
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

async function waitForCdp(port, child, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (child && (child.exitCode !== null || child.signalCode !== null)) return false;
    if (await cdpVersion(port)) return true;
    await sleep(250);
  }
  return false;
}

function normalizeProxy(proxy) {
  let text = String(proxy || '').trim();
  if (!text) return '';
  if (!text.includes('://')) text = `http://${text}`;
  return text;
}

/**
 * The environment a kernel is started with.
 *
 * The key travels as `R0_API_KEY` and never on the command line: a command
 * line is readable by every other process on the machine, and it ends up in
 * process listings, crash dumps and support logs. A launch without a key
 * removes the variable, so a key that happens to be in the environment of this
 * process is not handed to the kernel.
 */
export function buildKernelEnv(apiKey) {
  const env = { ...process.env };
  if (apiKey) env[ENV_API_KEY] = String(apiKey);
  else delete env[ENV_API_KEY];
  return env;
}

export function buildCommand(
  executable,
  port,
  profileDir,
  {
    fingerprintConfigPath,
    workerId,
    headless,
    proxy,
    noSandbox,
    debug,
    extraArgs,
    apiBase = '',
    cdpHost = '127.0.0.1',
  }
) {
  const command = [
    String(executable),
    `--remote-debugging-port=${port}`,
    `--remote-debugging-address=${cdpHost || '127.0.0.1'}`,
  ];
  if (noSandbox) command.push('--no-sandbox');
  if (debug) command.push('--enable-logging=stderr', '--log-level=0', '--v=1');
  if (apiBase && apiBase.replace(/\/+$/, '') !== serviceOrigin()) {
    throw new Error('apiBase cannot override the kernel region. Set R0_REGION instead.');
  }
  if (fingerprintConfigPath) command.push(`--fingerprint-config=${fingerprintConfigPath}`);
  if (workerId) command.push(`--worker-id=${Number(workerId)}`);
  if (headless) command.push('--headless=new');
  command.push(`--user-data-dir=${profileDir}`, '--no-first-run', '--no-default-browser-check');
  if (proxy) command.push(`--proxy-server=${proxy}`);
  for (const argument of extraArgs || []) {
    if (/^[-/]+r0-api-base\s*(?:=|$)/i.test(String(argument).trim())) {
      throw new Error('The kernel selects its own API endpoint. Remove --r0-api-base.');
    }
    command.push(String(argument));
  }
  return command;
}

/** Everything one launch owns, so closing it releases all of it. */
export class Session {
  constructor() {
    this.process = null;
    this.chain = null;
    this.profileDir = null;
    this.ownsProfileDir = false;
    this.cdpUrl = '';
    this.kernelVersion = '';
    this.fingerprintConfigPath = null;
    this.fingerprint = null;
    this.apiKeySource = '';
    this.fingerprintSource = '';
    this.logPath = null;
    this.fingerprintVerified = false;
    this.fingerprintAttempts = 0;
  }

  async close({ removeProfileDir = false } = {}) {
    const child = this.process;
    this.process = null;
    if (child && child.exitCode === null && child.signalCode === null) {
      const exited = new Promise((resolve) => child.once('exit', resolve));
      // Give Browser.close a chance to flush the profile before SIGTERM.
      let grace;
      await Promise.race([exited, new Promise((resolve) => {
        grace = setTimeout(resolve, 3000);
      })]);
      clearTimeout(grace);
      try {
        if (child.exitCode === null && child.signalCode === null) child.kill('SIGTERM');
      } catch {
        // The process is gone already.
      }
      const timer = setTimeout(() => {
        try {
          child.kill('SIGKILL');
        } catch {
          // The process is gone already.
        }
      }, 15_000);
      await exited;
      clearTimeout(timer);
    }
    if (this.chain) {
      try {
        await this.chain.stop();
      } catch {
        // The chain is closed either way.
      }
      this.chain = null;
    }
    if (removeProfileDir && this.ownsProfileDir && this.profileDir) {
      try {
        fs.rmSync(this.profileDir, { recursive: true, force: true });
      } catch {
        // A profile that cannot be removed is left behind.
      }
    }
  }
}

/** Resolve the kernel, the key and the fingerprint, and start the kernel. */
export async function prepare(options = {}) {
  const settings = { ...LAUNCH_DEFAULTS, ...options };
  const target = { kernel: settings.kernel, version: settings.kernelVersion };
  let resolved;
  try {
    resolved = resolveKernel(target);
  } catch (error) {
    if (!(error instanceof KernelNotFoundError) || target.kernel || !settings.cloud ||
        settings.download === false || (target.version && !VERSION_RE.test(target.version))) throw error;
    await installKernel(target.version);
    resolved = resolveKernel(target);
  }
  const { executable, version } = resolved;
  const { key, source: keySource } = await resolveApiKey({
    apiKey: settings.apiKey,
    cloud: settings.cloud,
    account: settings.account,
  });
  const { raw, source: fingerprintSource } = await resolveFingerprint({
    fingerprint: settings.fingerprint,
    platform: settings.platform,
    timezone: settings.timezone,
    language: settings.language,
    seed: settings.seed,
    kernelVersion: version,
    cloud: settings.cloud,
    account: settings.account ?? (settings.cloud ? {
      // Construct the account only when a preview is actually requested.
      fingerprintPreview: (config) => new CloudAccount({ dataDir: DATA }).fingerprintPreview(config, key),
    } : null),
  });
  const config = buildFingerprintConfig(raw, {
    timezone: settings.timezone,
    language: settings.language,
    geo: settings.geo,
    webrtc: settings.webrtc,
    cdpAntiDetection: settings.cdpAntiDetection,
    cookies: settings.cookies,
  });

  const session = new Session();
  session.kernelVersion = version;
  session.apiKeySource = keySource;
  session.fingerprintSource = fingerprintSource;
  session.fingerprint = config;

  let profileDir;
  if (settings.userDataDir) {
    profileDir = path.resolve(settings.userDataDir);
    fs.mkdirSync(profileDir, { recursive: true });
  } else {
    profileDir = fs.mkdtempSync(path.join(os.tmpdir(), 'r0browser-'));
    session.ownsProfileDir = true;
  }
  session.profileDir = profileDir;

  const configPath = path.join(profileDir, 'fingerprint_config.json');
  fs.writeFileSync(configPath, JSON.stringify(config, null, 2), 'utf8');
  session.fingerprintConfigPath = configPath;
  writeProfileLanguage(profileDir, settings.language);

  let kernelProxy = normalizeProxy(settings.proxy);
  if (
    kernelProxy &&
    (settings.proxyUsername || settings.proxyPassword || settings.preproxy)
  ) {
    const chain = new ProxyChain(
      kernelProxy,
      settings.proxyUsername || '',
      settings.proxyPassword || '',
      settings.preproxy || '',
      settings.preproxyUsername || '',
      settings.preproxyPassword || ''
    );
    session.chain = chain;
    kernelProxy = await chain.start();
  }

  const wantedPort = Number(
    settings.cdpPort || String(process.env[ENV_CDP_PORT] || '').trim() || 0
  );
  const port = wantedPort || (await freePort());
  const cdpHost =
    String(settings.cdpHost || process.env[ENV_CDP_HOST] || '').trim() || '127.0.0.1';
  const command = buildCommand(executable, port, profileDir, {
    fingerprintConfigPath: configPath,
    workerId: settings.workerId,
    headless: settings.headless,
    proxy: kernelProxy,
    noSandbox: settings.noSandbox,
    debug: settings.debug,
    extraArgs: settings.args,
    apiBase: settings.apiBase,
    cdpHost,
  });

  const env = buildKernelEnv(key);
  const logPath = path.join(profileDir, 'kernel.log');
  session.logPath = logPath;
  const log = fs.openSync(logPath, 'w');
  let child;
  try {
    child = spawn(command[0], command.slice(1), {
      stdio: ['ignore', log, log],
      cwd: profileDir,
      env,
      detached: IS_LINUX,
      windowsHide: true,
    });
  } finally {
    fs.closeSync(log);
  }
  child.on('error', () => {});
  session.process = child;
  session.cdpUrl = `http://127.0.0.1:${port}`;

  if (!(await waitForCdp(port, child, Number(settings.timeout) || CDP_STARTUP_TIMEOUT))) {
    let tail = '';
    try {
      tail = fs.readFileSync(logPath).subarray(-2000).toString('utf8');
    } catch {
      // No log to show.
    }
    await session.close({ removeProfileDir: session.ownsProfileDir });
    throw new LaunchError(
      `内核没有在 ${settings.timeout} 秒内打开 DevTools 端口。内核日志：${logPath}\n${tail}`
    );
  }
  return session;
}

/** The address of a kernel that is already running, if one was named. */
export function resolveCdpUrl(cdpUrl) {
  const url = String(cdpUrl || process.env[ENV_CDP_URL] || '').trim();
  if (!url) return '';
  if (/^\d+$/.test(url)) return `http://127.0.0.1:${url}`;
  return url.replace(/\/+$/, '');
}

async function closePages(pages) {
  for (const page of pages) {
    try {
      await page.close();
    } catch {
      // A page that cannot be closed is left to the browser.
    }
  }
}

/**
 * Return `{ page, attempts, applied }`; a new tab is opened until the
 * fingerprint holds.
 */
export async function ensureFingerprint({
  openPage,
  wanted,
  url,
  attempts = FINGERPRINT_ATTEMPTS,
  timeout = FINGERPRINT_TIMEOUT,
  settle = FINGERPRINT_SETTLE,
}) {
  const deadline = Date.now() + timeout;
  const pages = [];
  for (let attempt = 1; attempt <= Math.max(1, Number(attempts)); attempt += 1) {
    let page;
    try {
      page = await openPage();
    } catch {
      break;
    }
    pages.push(page);
    try {
      await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 20_000 });
      if (fingerprintInPlace(wanted, await page.evaluate(MARKER_FUNCTION))) {
        await sleep(settle);
        if (fingerprintInPlace(wanted, await page.evaluate(MARKER_FUNCTION))) {
          await closePages(pages.slice(0, -1));
          return { page, attempts: attempt, applied: true };
        }
      }
    } catch {
      // A page that could not be read says nothing, so the next tab is tried.
    }
    if (Date.now() >= deadline) break;
    if (attempt < attempts && settle > 0) await sleep(Math.min(settle, deadline - Date.now()));
  }
  await closePages(pages.slice(0, -1));
  return {
    page: pages.length ? pages[pages.length - 1] : null,
    attempts: pages.length,
    applied: false,
  };
}

/** The values a page has to show, and the failure a strict launch raises. */
export function verificationPlan(session, { timezone = '', language = '' } = {}) {
  return fingerprintMarkers({
    timezone,
    language,
    fingerprint: session.fingerprint,
  });
}

export function fingerprintNotApplied(session, used) {
  return new FingerprintError(
    `内核已启动，但试了 ${used} 个标签页都没有显示出配置的指纹。` +
      `最常见的原因是 API Key 无效或已过期（来源：${session.apiKeySource}）。` +
      '可传入 strict: false 跳过这项检查。'
  );
}

/** Load an optional peer dependency, trying every name the caller allows. */
export async function loadDriver(names, what) {
  const failures = [];
  for (const name of names) {
    try {
      return { module: await import(name), name };
    } catch (exc) {
      if (exc && exc.code !== 'ERR_MODULE_NOT_FOUND') throw exc;
      failures.push(name);
    }
  }
  throw new R0BrowserError(
    `需要安装 ${what}：npm install ${names[0]}（已尝试：${failures.join('、')}）`
  );
}
