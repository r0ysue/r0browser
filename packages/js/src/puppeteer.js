/**
 * The same launcher for Puppeteer: the kernel is started exactly the same way,
 * and the browser is reached over the DevTools WebSocket instead of Playwright's
 * CDP client.
 */

import {
  DEFAULT_VERIFY_URL,
  FINGERPRINT_ATTEMPTS,
  FINGERPRINT_SETTLE,
  FINGERPRINT_TIMEOUT,
} from './constants.js';
import { R0BrowserError } from './errors.js';
import {
  LAUNCH_DEFAULTS,
  LAUNCH_EXTRA_OPTIONS,
  Session,
  assertKnownOptions,
  cdpVersion,
  ensureFingerprint,
  fingerprintNotApplied,
  loadDriver,
  prepare,
  resolveCdpUrl,
  verificationPlan,
} from './session.js';

const ALLOWED = [...Object.keys(LAUNCH_DEFAULTS), ...LAUNCH_EXTRA_OPTIONS];

/** A Puppeteer browser that is connected to an R0Browser kernel. */
export class R0PuppeteerBrowser {
  constructor(browser, session) {
    this._browser = browser;
    this._session = session;
    this._closed = false;
  }

  /** The Puppeteer browser this object wraps. */
  get browser() {
    return this._browser;
  }

  get cdpUrl() {
    return this._session.cdpUrl;
  }

  get process() {
    return this._session.process;
  }

  get pid() {
    return this._session.process ? this._session.process.pid : null;
  }

  get profileDir() {
    return this._session.profileDir;
  }

  get kernelVersion() {
    return this._session.kernelVersion;
  }

  /** The fingerprint configuration the kernel was started with. */
  get fingerprint() {
    return this._session.fingerprint;
  }

  get fingerprintConfigPath() {
    return this._session.fingerprintConfigPath;
  }

  get apiKeySource() {
    return this._session.apiKeySource;
  }

  get fingerprintSource() {
    return this._session.fingerprintSource;
  }

  get logPath() {
    return this._session.logPath;
  }

  get fingerprintVerified() {
    return this._session.fingerprintVerified;
  }

  get fingerprintAttempts() {
    return this._session.fingerprintAttempts;
  }

  /** The pages of the default browser context. */
  async pages() {
    return this._browser.pages();
  }

  async newPage() {
    return this._browser.newPage();
  }

  async version() {
    return this._browser.version();
  }

  isConnected() {
    return this._browser.connected;
  }

  async close({ removeProfileDir = false } = {}) {
    if (this._closed) return;
    this._closed = true;
    try {
      // Only the process started by this SDK belongs to us. Puppeteer's
      // close() would also terminate a browser owned by the manager.
      if (this._session.process) await this._browser.close();
      else await this._browser.disconnect();
    } catch {
      // The connection may already be gone. Release local resources in either case.
    }
    await this._session.close({ removeProfileDir });
  }

  toString() {
    return `<R0PuppeteerBrowser cdp=${this.cdpUrl} kernel=${this.kernelVersion || '?'} ` +
      `fingerprint=${this.fingerprintSource || 'none'}>`;
  }
}

async function loadPuppeteer() {
  const { module } = await loadDriver(['puppeteer-core', 'puppeteer'], 'puppeteer-core');
  const connect = module.connect || (module.default && module.default.connect);
  if (typeof connect !== 'function') {
    throw new R0BrowserError('puppeteer 模块里没有 connect');
  }
  return connect;
}

async function websocketEndpoint(cdpUrl) {
  const base = cdpUrl.replace(/\/+$/, '');
  const response = await fetch(`${base}/json/version`);
  if (!response.ok) {
    throw new R0BrowserError(`无法读取 ${base}/json/version（HTTP ${response.status}）`);
  }
  const payload = await response.json();
  const endpoint = String(payload.webSocketDebuggerUrl || '').trim();
  if (!endpoint) throw new R0BrowserError(`${base}/json/version 没有给出 WebSocket 地址`);
  return endpoint;
}

/**
 * Start an R0Browser kernel and return a Puppeteer browser connected to it.
 *
 * The options are the ones `launch()` takes in the Playwright entry.
 */
export async function launch(options = {}) {
  assertKnownOptions(options, ALLOWED);
  const settings = { ...LAUNCH_DEFAULTS, ...options };
  const url = resolveCdpUrl(options.cdpUrl ?? null);
  const connect = await loadPuppeteer();

  if (url) {
    const session = new Session();
    session.cdpUrl = url;
    session.apiKeySource = 'external';
    const browser = await connect({
      browserWSEndpoint: await websocketEndpoint(url),
      defaultViewport: null,
    });
    return new R0PuppeteerBrowser(browser, session);
  }

  const session = await prepare(settings);
  let browser;
  try {
    const version = await cdpVersion(Number(session.cdpUrl.split(':').pop()), 5000);
    const endpoint = version && version.webSocketDebuggerUrl;
    if (!endpoint) throw new R0BrowserError('内核没有给出 WebSocket 地址');
    browser = await connect({ browserWSEndpoint: endpoint, defaultViewport: null });
  } catch (exc) {
    await session.close({ removeProfileDir: session.ownsProfileDir });
    throw exc;
  }

  const wrapped = new R0PuppeteerBrowser(browser, session);
  if ((options.verify ?? true) && session.fingerprint) {
    const wanted = verificationPlan(session, {
      timezone: settings.timezone,
      language: settings.language,
    });
    const { attempts: used, applied } = await ensureFingerprint({
      openPage: () => browser.newPage(),
      wanted,
      url: options.verifyUrl || DEFAULT_VERIFY_URL,
      attempts: options.fingerprintAttempts ?? FINGERPRINT_ATTEMPTS,
      timeout: options.fingerprintTimeout ?? FINGERPRINT_TIMEOUT,
      settle: FINGERPRINT_SETTLE,
    });
    session.fingerprintAttempts = used;
    session.fingerprintVerified = applied;
    if (!applied && (options.strict ?? true)) {
      await wrapped.close({ removeProfileDir: session.ownsProfileDir });
      throw fingerprintNotApplied(session, used);
    }
  }
  return wrapped;
}

/** Connect to a kernel that is already running, without starting one. */
export async function connect({ cdpUrl = null } = {}) {
  return launch({ cdpUrl });
}
