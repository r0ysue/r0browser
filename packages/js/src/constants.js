/**
 * The names this launcher reads from the environment, and the timings that
 * decide how long it waits for the kernel and for its fingerprint.
 */

export const ENV_API_KEY = 'R0_API_KEY';
export const ENV_CDP_URL = 'R0BROWSER_CDP_URL';
export const ENV_FINGERPRINT = 'R0BROWSER_FINGERPRINT_CONFIG';
export const ENV_PLATFORM = 'R0BROWSER_PLATFORM';
export const ENV_EMAIL = 'R0_EMAIL';
export const ENV_PASSWORD = 'R0_PASSWORD';
export const ENV_CDP_HOST = 'R0BROWSER_CDP_HOST';
export const ENV_CDP_PORT = 'R0BROWSER_CDP_PORT';
export const ENV_CLOUD_REQUIRED = 'R0_CLOUD_REQUIRED';

/** How long the kernel may take to open its DevTools endpoint. */
export const CDP_STARTUP_TIMEOUT = 90_000;

/**
 * The kernel hands its configuration to a renderer when that renderer is
 * created, and the first document of a window can be rendered before the kernel
 * had a say in it. Such a page keeps showing the values of the machine, and
 * loading it again does not help: it is the same renderer. A new tab is a new
 * renderer, so the page is opened in a new tab until the fingerprint is in
 * place. The licence can take a while to arrive, so the tries are generous.
 */
export const FINGERPRINT_ATTEMPTS = 6;
export const FINGERPRINT_TIMEOUT = 30_000;

/**
 * A page can show the fingerprint for a moment and fall back to the values of
 * the machine afterwards, so the values are read a second time before a page is
 * taken for a page of the environment.
 */
export const FINGERPRINT_SETTLE = 400;

/**
 * The page the fingerprint is read from. The kernel puts its configuration into
 * a document when that document is committed, so `about:blank` never shows it:
 * such a page keeps the values of the machine even in a browser that is fully
 * configured. A `data:` document is a real document and needs no network, which
 * keeps the check independent of the proxy and of the internet.
 */
export const DEFAULT_VERIFY_URL =
  'data:text/html;charset=utf-8,<title>r0browser</title><h1>r0browser</h1>';

/**
 * What a page is asked for, to decide whether the fingerprint is in place.
 *
 * This has to be a function and not a string: Playwright's JavaScript client
 * evaluates a string as an expression and hands back whatever that expression
 * produces, so a string that is an arrow function yields the function itself
 * and the page answers `undefined`. The Python client calls such a string, the
 * JavaScript one does not.
 */
export const MARKER_FUNCTION = () => ({
  language: navigator.language,
  timezone: (() => {
    try {
      return Intl.DateTimeFormat().resolvedOptions().timeZone || '';
    } catch (e) {
      return '';
    }
  })(),
  user_agent: navigator.userAgent,
});

/** The same markers as source, for a caller that evaluates them itself. */
export const MARKER_SCRIPT = `(${MARKER_FUNCTION.toString()})()`;
