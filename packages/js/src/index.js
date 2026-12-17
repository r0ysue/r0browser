/**
 * R0Browser without the manager.
 *
 *     import { launch } from 'r0browser';
 *
 *     const browser = await launch({ headless: true, timezone: 'Europe/Berlin' });
 *     const page = await browser.newPage();
 *     await page.goto('https://example.com/');
 *     await browser.close();
 *
 * Nothing here needs the manager to be running. The kernel is resolved the way
 * the desktop client resolves it, the API key and the fingerprint come from the
 * same cloud, and the browser is handed back over CDP. Puppeteer users import
 * the same launcher from `r0browser/puppeteer`.
 */

import { readFileSync } from 'node:fs';

export { launch, connect, R0Browser } from './launch.js';
export { cloudLogin } from './login.js';
export { CloudAccount } from './cloud.js';

export {
  R0BrowserError,
  KernelNotFoundError,
  ApiKeyError,
  FingerprintError,
  LaunchError,
  ProxyChainError,
  CloudError,
} from './errors.js';

export { resolveKernel, installedKernels, VERSION_RE } from './kernel.js';

export {
  FINGERPRINT_CORE_MODULES,
  FINGERPRINT_PLATFORMS,
  SAMPLED_PLATFORMS,
  WEBRTC_MODES,
  alignVoiceLanguage,
  buildFingerprintConfig,
  defaultFingerprintPlatform,
  fingerprintInPlace,
  fingerprintMarkers,
  fingerprintModulesFromPolicy,
  fingerprintPolicy,
  loadFingerprintFile,
  resolveFingerprint,
  templatePolicy,
  writeProfileLanguage,
} from './fingerprint.js';

export {
  LAUNCH_DEFAULTS,
  LAUNCH_EXTRA_OPTIONS,
  Session,
  assertKnownOptions,
  buildCommand,
  buildKernelEnv,
  cdpVersion,
  ensureFingerprint,
  prepare,
  resolveApiKey,
  resolveCdpUrl,
} from './session.js';

export {
  ProxyChain,
  parseProxy,
  splitAbsoluteUrl,
  splitHostPort,
} from './proxychain.js';

export {
  DATA,
  KERNEL_INSTALL_ROOT,
  KERNEL_PLATFORM_ID,
  kernelExecutablePath,
} from './paths.js';

export {
  CDP_STARTUP_TIMEOUT,
  DEFAULT_VERIFY_URL,
  ENV_API_KEY,
  ENV_CDP_HOST,
  ENV_CDP_PORT,
  ENV_CDP_URL,
  ENV_EMAIL,
  ENV_FINGERPRINT,
  ENV_PASSWORD,
  ENV_PLATFORM,
  FINGERPRINT_ATTEMPTS,
  FINGERPRINT_SETTLE,
  FINGERPRINT_TIMEOUT,
  MARKER_FUNCTION,
  MARKER_SCRIPT,
} from './constants.js';

function readVersion() {
  try {
    const manifest = JSON.parse(
      readFileSync(new URL('../package.json', import.meta.url), 'utf8')
    );
    return String(manifest.version || '');
  } catch {
    return '';
  }
}

/** The version of this package. */
export const VERSION = readVersion();
