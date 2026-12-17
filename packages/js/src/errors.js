/**
 * The errors this launcher raises. Every one of them is an `R0BrowserError`,
 * so a caller can catch the whole family with one `catch`.
 */

export class R0BrowserError extends Error {
  constructor(message) {
    super(message);
    this.name = 'R0BrowserError';
  }
}

/** No usable kernel binary was found. */
export class KernelNotFoundError extends R0BrowserError {
  constructor(message) {
    super(message);
    this.name = 'KernelNotFoundError';
  }
}

/** No API key could be resolved. Without one the kernel loads no fingerprint. */
export class ApiKeyError extends R0BrowserError {
  constructor(message) {
    super(message);
    this.name = 'ApiKeyError';
  }
}

/** No fingerprint configuration could be resolved or built. */
export class FingerprintError extends R0BrowserError {
  constructor(message) {
    super(message);
    this.name = 'FingerprintError';
  }
}

/** The kernel did not start or did not open its DevTools endpoint. */
export class LaunchError extends R0BrowserError {
  constructor(message) {
    super(message);
    this.name = 'LaunchError';
  }
}

/** The chain of proxies could not be built or used. */
export class ProxyChainError extends R0BrowserError {
  constructor(message) {
    super(message);
    this.name = 'ProxyChainError';
  }
}

/** The cloud service refused a request or could not be reached. */
export class CloudError extends R0BrowserError {
  constructor(message, status = null) {
    super(message);
    this.name = 'CloudError';
    this.status = status;
  }
}
