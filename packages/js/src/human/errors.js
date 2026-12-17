/**
 * The errors of the humanized input layer.
 *
 * The action pipeline throws Playwright-shaped `Error` / `TimeoutError` (with
 * a call log) instead of falling back to the driver's stock actions. The
 * classes below are the actionability taxonomy: they stay exported so a caller
 * can branch on `instanceof`, and so a failure that happens before the
 * pipeline starts has a name.
 *
 * Ported from CloakBrowser (`js/src/human/errors.ts`).
 * MIT License — Copyright (c) 2026 CloakHQ.
 */

import { createRequire } from 'node:module';

export class ActionabilityError extends Error {
  constructor(selector, check, message) {
    super(`Element ${JSON.stringify(selector)} failed ${check} check: ${message}`);
    this.name = 'ActionabilityError';
    this.selector = selector;
    this.check = check;
  }
}

export class ElementNotAttachedError extends ActionabilityError {
  constructor(selector) {
    super(selector, 'attached', 'element not found in DOM');
    this.name = 'ElementNotAttachedError';
  }
}

export class ElementNotVisibleError extends ActionabilityError {
  constructor(selector) {
    super(selector, 'visible', 'element is not visible');
    this.name = 'ElementNotVisibleError';
  }
}

export class ElementNotStableError extends ActionabilityError {
  constructor(selector) {
    super(selector, 'stable', 'element position is still changing');
    this.name = 'ElementNotStableError';
  }
}

export class ElementNotEnabledError extends ActionabilityError {
  constructor(selector) {
    super(selector, 'enabled', 'element is disabled');
    this.name = 'ElementNotEnabledError';
  }
}

export class ElementNotEditableError extends ActionabilityError {
  constructor(selector) {
    super(selector, 'editable', 'element is not editable');
    this.name = 'ElementNotEditableError';
  }
}

export class ElementNotReceivingEventsError extends ActionabilityError {
  constructor(selector, coveringTag = 'unknown') {
    super(selector, 'pointer_events', `element is covered by <${coveringTag}>`);
    this.name = 'ElementNotReceivingEventsError';
    this.coveringTag = coveringTag;
  }
}

export class ElementTargetChangedError extends ActionabilityError {
  constructor(selector) {
    super(selector, 'target_identity', 'selector resolved to a different element before input dispatch');
    this.name = 'ElementTargetChangedError';
  }
}

/** The base of the errors the isolated world raises. */
export class StealthDomError extends Error {
  constructor(message) {
    super(message);
    this.name = new.target.name;
  }
}

export class UnsupportedHumanizeSelectorError extends StealthDomError {
  constructor(selector) {
    super(`Humanized selector ${JSON.stringify(selector)} is not supported`);
  }
}

export class StealthWorldUnavailableError extends StealthDomError {
  constructor() {
    super('Humanized DOM read requires an active isolated world');
  }
}

export class StealthEvaluationError extends StealthDomError {
  constructor(selector) {
    super(`Isolated-world DOM evaluation failed for ${JSON.stringify(selector)}`);
  }
}

// ---------------------------------------------------------------------------
// Playwright-shaped errors
// ---------------------------------------------------------------------------

/** What a driver error looks like when playwright-core is not installed. */
class FallbackTimeoutError extends Error {
  constructor(message) {
    super(message);
    this.name = 'TimeoutError';
  }
}

const FALLBACK_ERRORS = { TimeoutError: FallbackTimeoutError };

let cachedErrors = null;

/**
 * The `errors` namespace of the installed playwright-core, or a stand-in with
 * the same `TimeoutError` when playwright-core is not installed.
 *
 * playwright-core is an optional peer dependency, so it is resolved lazily:
 * importing this module never needs the driver, only raising a timeout-shaped
 * error does.
 */
export function driverErrors() {
  if (cachedErrors) return cachedErrors;
  try {
    const require = createRequire(import.meta.url);
    const mod = require('playwright-core');
    cachedErrors = (mod && mod.errors) || FALLBACK_ERRORS;
  } catch {
    cachedErrors = FALLBACK_ERRORS;
  }
  return cachedErrors;
}

/** A Playwright `TimeoutError` (or its stand-in) carrying `message`. */
export function timeoutError(message) {
  const { TimeoutError } = driverErrors();
  return new TimeoutError(message);
}

/** Whether `error` is a Playwright `TimeoutError`. */
export function isTimeoutError(error) {
  return error instanceof driverErrors().TimeoutError;
}
