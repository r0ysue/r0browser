/**
 * Human-like behavioral layer for the Playwright entry point.
 *
 * Every humanized action (page, frame, locator, element handle, mouse,
 * keyboard) runs through one engine (`engine.js`):
 *
 * - elements are resolved by Playwright's own selector engine running in a
 *   CDP isolated world per frame (`world.js` / `injected.js`) — full selector
 *   syntax (role, label, text, `>>` chains, filters, frame locators) and
 *   strict mode;
 * - scrolling uses mouse-wheel bursts, pointer movement uses Bezier curves,
 *   every press is preceded by a hit-target check (also through iframes);
 * - Playwright's options and timeouts are honoured; failures throw
 *   Playwright-shaped `Error` / `TimeoutError` instead of falling back to
 *   Playwright's stock actions.
 *
 * This module is a port of the human layer of CloakBrowser
 * (`js/src/human/*`); every file carries the MIT attribution of the original.
 * MIT License — Copyright (c) 2026 CloakHQ.
 */

export {
  CAREFUL_CONFIG,
  DEFAULT_CONFIG,
  HUMAN_PRESETS,
  gauss,
  mergeConfig,
  rand,
  randInt,
  randIntRange,
  randLog,
  randLognormal,
  randRange,
  resolveConfig,
  sleep,
} from './config.js';

export {
  FRAME_MS,
  bezier,
  clickTarget,
  easeInOut,
  humanClick,
  humanIdle,
  humanMove,
  planMove,
  planStroke,
  progressCurve,
  randomControlPoints,
  strokeDuration,
} from './mouse.js';

export {
  NEARBY_KEYS,
  SHIFT_SYMBOLS,
  Typist,
  gapFactor,
  getNearbyKey,
  hand,
  humanType,
  keyGap,
  keyHold,
  physicalKey,
  pressWithDelay,
} from './keyboard.js';

export {
  NOT_FILLABLE,
  SET,
  TYPE,
  allowsMistype,
  classify,
  datetimeParts,
  normalizeSetValue,
  notFillableMessage,
  segmentAutoAdvances,
  use24h,
  validateNumber,
} from './fields.js';

export { CursorState, Deadline, Human, RawFallback, Resolved, Target } from './engine.js';

export { original, patchBrowser, patchContext, patchPage } from './patch.js';

export { HELPERS, PageStalled, StaleElement, StealthWorldError, Worlds, intersect } from './world.js';

export { BUNDLE, GLOBAL, MARKER, buildInstallJs, findInjectedLiteral, locateInjectedLiteral } from './injected.js';

export {
  ActionabilityError,
  ElementNotAttachedError,
  ElementNotEditableError,
  ElementNotEnabledError,
  ElementNotReceivingEventsError,
  ElementNotStableError,
  ElementTargetChangedError,
  ElementNotVisibleError,
  StealthDomError,
  StealthEvaluationError,
  StealthWorldUnavailableError,
  UnsupportedHumanizeSelectorError,
} from './errors.js';
