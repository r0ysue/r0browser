/**
 * Start an R0Browser kernel and hand back a Playwright browser that is
 * connected to it over CDP.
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
  ensureFingerprint,
  fingerprintNotApplied,
  loadDriver,
  prepare,
  resolveCdpUrl,
  verificationPlan,
} from './session.js';

const ALLOWED = [...Object.keys(LAUNCH_DEFAULTS), ...LAUNCH_EXTRA_OPTIONS];

/**
 * A Playwright browser that is connected to an R0Browser kernel.
 *
 * Everything Playwright's `Browser` offers is available through `browser`, and
 * the few things a kernel launch adds are exposed as properties.
 */
export class R0Browser {
  constructor(browser, session) {
    this._browser = browser;
    this._session = session;
    this._closed = false;
  }

  /** The Playwright browser this object wraps. */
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

  /** Whether a page was found that actually shows the fingerprint. */
  get fingerprintVerified() {
    return this._session.fingerprintVerified;
  }

  /** How many tabs were opened before the fingerprint was in place. */
  get fingerprintAttempts() {
    return this._session.fingerprintAttempts;
  }

  contexts() {
    return this._browser.contexts();
  }

  /** Return the default context of the kernel, creating one when needed. */
  async context() {
    const contexts = this._browser.contexts();
    return contexts.length ? contexts[0] : this._browser.newContext();
  }

  /** Open a page in the default context of the kernel. */
  async newPage(options) {
    const context = await this.context();
    return context.newPage(options);
  }

  async newContext(options) {
    return this._browser.newContext(options);
  }

  version() {
    return this._browser.version();
  }

  isConnected() {
    return this._browser.isConnected();
  }

  async close({ removeProfileDir = false } = {}) {
    if (this._closed) return;
    this._closed = true;
    if (this._session.process) {
      try {
        const cdp = await this._browser.newBrowserCDPSession();
        await cdp.send('Browser.close');
      } catch {
        // The kernel may already have closed the connection.
      }
    }
    try {
      await this._browser.close();
    } catch {
      // The connection may be gone already; the kernel is stopped either way.
    }
    await this._session.close({ removeProfileDir });
  }

  toString() {
    return `<R0Browser cdp=${this.cdpUrl} kernel=${this.kernelVersion || '?'} ` +
      `fingerprint=${this.fingerprintSource || 'none'}>`;
  }
}

async function loadPlaywright() {
  const { module } = await loadDriver(['playwright-core', 'playwright'], 'playwright-core');
  const chromium = module.chromium || (module.default && module.default.chromium);
  if (!chromium) throw new R0BrowserError('playwright 模块里没有 chromium');
  return chromium;
}

/**
 * Start an R0Browser kernel and return a browser connected to it.
 *
 * @param {object} [options]
 * @param {boolean} [options.headless] start the kernel without a window
 * @param {string} [options.proxy] the proxy of the browser
 * @param {string} [options.proxyUsername]
 * @param {string} [options.proxyPassword]
 * @param {string} [options.preproxy] the hop used to reach the proxy
 * @param {string} [options.preproxyUsername]
 * @param {string} [options.preproxyPassword]
 * @param {object|string} [options.fingerprint] a configuration or the path of a JSON file
 * @param {string} [options.timezone]
 * @param {string} [options.language] a comma separated list such as `de-DE,de`
 * @param {string} [options.platform] `windows`, `macos`, `linux` or `android`
 * @param {string} [options.seed] makes the fingerprint reproducible
 * @param {object} [options.geo] `{ latitude, longitude, ip, accuracy }`
 * @param {string} [options.webrtc] `proxy` or `hide`
 * @param {boolean} [options.cdpAntiDetection]
 * @param {Array} [options.cookies]
 * @param {string} [options.apiKey] falls back to `R0_API_KEY`
 * @param {object} [options.account] a cloud account from `cloudLogin()`
 * @param {string} [options.kernel] path of the kernel executable
 * @param {string} [options.kernelVersion]
 * @param {string} [options.userDataDir] keep the profile in this directory
 * @param {number} [options.workerId]
 * @param {Array<string>} [options.args] extra kernel arguments
 * @param {boolean} [options.debug]
 * @param {boolean} [options.noSandbox]
 * @param {boolean} [options.cloud]
 * @param {string} [options.apiBase] deprecated, only checks the selected service
 * @param {string} [options.cdpHost] the kernel binds the loopback interface whatever it is given
 * @param {number} [options.cdpPort]
 * @param {string} [options.cdpUrl] connect to a kernel that is already running
 * @param {number} [options.timeout] how long the kernel may take to open DevTools
 * @param {boolean} [options.verify] open tabs until one really shows the fingerprint
 * @param {string} [options.verifyUrl]
 * @param {number} [options.fingerprintAttempts]
 * @param {number} [options.fingerprintTimeout]
 * @param {boolean} [options.strict] raise when the fingerprint never shows
 */
export async function launch(options = {}) {
  assertKnownOptions(options, ALLOWED);
  const settings = { ...LAUNCH_DEFAULTS, ...options };
  const url = resolveCdpUrl(options.cdpUrl ?? null);
  const chromium = await loadPlaywright();

  if (url) {
    const session = new Session();
    session.cdpUrl = url;
    session.apiKeySource = 'external';
    const browser = await chromium.connectOverCDP(url);
    return new R0Browser(browser, session);
  }

  const session = await prepare(settings);
  let browser;
  try {
    browser = await chromium.connectOverCDP(session.cdpUrl);
  } catch (exc) {
    await session.close({ removeProfileDir: session.ownsProfileDir });
    throw exc;
  }

  const wrapped = new R0Browser(browser, session);
  if ((options.verify ?? true) && session.fingerprint) {
    const wanted = verificationPlan(session, {
      timezone: settings.timezone,
      language: settings.language,
    });
    const contexts = browser.contexts();
    const context = contexts.length ? contexts[0] : await browser.newContext();
    const { attempts: used, applied } = await ensureFingerprint({
      openPage: () => context.newPage(),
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
