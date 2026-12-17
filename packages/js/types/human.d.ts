/**
 * Type declarations of the humanized input layer of `r0browser`.
 *
 * Self-contained on purpose: `playwright-core` and `puppeteer-core` are
 * optional peer dependencies, so a declaration file that imported either of
 * them would break the type check of a project that installed only the other
 * one. Driver objects are therefore declared structurally, with an index
 * signature that keeps the rest of the driver reachable.
 *
 * The implementation is a port of the human layer of CloakBrowser.
 * MIT License — Copyright (c) 2026 CloakHQ.
 */

/* ------------------------------------------------------------------ config */

/** Every timing and geometry parameter of the humanized layer. */
export interface HumanConfig {
  // Keyboard
  typing_delay: number;
  typing_delay_spread: number;
  typing_pause_chance: number;
  typing_pause_range: [number, number];
  shift_down_delay: [number, number];
  shift_up_delay: [number, number];
  key_hold: [number, number];
  field_switch_delay: [number, number];
  mistype_chance: number;
  mistype_delay_notice: [number, number];
  mistype_delay_correct: [number, number];

  // Mouse — movement
  mouse_min_steps: number;
  mouse_max_steps: number;
  mouse_wobble_max: number;
  mouse_overshoot_chance: number;
  mouse_overshoot_px: [number, number];
  mouse_time_base: number;
  mouse_time_per_bit: number;
  mouse_time_spread: number;

  // Mouse — clicks
  click_aim_delay_input: [number, number];
  click_aim_delay_button: [number, number];
  click_hold_input: [number, number];
  click_hold_button: [number, number];
  click_input_x_range: [number, number];

  // Mouse — idle
  idle_drift_px: number;
  idle_pause_range: [number, number];

  // Scroll
  scroll_notch_px: number;
  scroll_pause_fast: [number, number];
  scroll_pause_slow: [number, number];
  scroll_accel_steps: [number, number];
  scroll_decel_steps: [number, number];
  scroll_overshoot_chance: number;
  scroll_overshoot_px: [number, number];
  scroll_settle_delay: [number, number];
  scroll_target_zone: [number, number];
  scroll_pre_move_delay: [number, number];

  // Initial cursor position
  initial_cursor_x: [number, number];
  initial_cursor_y: [number, number];

  // Idle micro-movements between actions (opt-in, adds latency)
  idle_between_actions: boolean;
  idle_between_duration: [number, number];
}

export type HumanPreset = 'default' | 'careful';

/** What one humanized call accepts on top of the driver options. */
export interface HumanActionOptions extends Partial<HumanConfig> {
  timeout?: number;
  force?: boolean;
  delay?: number;
  human_config?: Partial<HumanConfig> | null;
  [key: string]: any;
}

export declare const DEFAULT_CONFIG: HumanConfig;
export declare const CAREFUL_CONFIG: HumanConfig;
export declare const HUMAN_PRESETS: HumanPreset[];

/** Resolve a preset name and partial overrides into a full configuration. */
export declare function resolveConfig(
  preset?: HumanPreset,
  overrides?: Partial<HumanConfig> | null
): HumanConfig;

/**
 * Merge partial overrides on top of an existing configuration. Keys the
 * configuration does not have are dropped; `cfg` is never mutated.
 */
export declare function mergeConfig(
  cfg: HumanConfig,
  overrides?: Partial<HumanConfig> | null
): HumanConfig;

/** Random float in [min, max]. */
export declare function rand(min: number, max: number): number;
/** Random integer in [min, max] (inclusive). */
export declare function randInt(min: number, max: number): number;
/** Random value from a [min, max] tuple. */
export declare function randRange(range: [number, number]): number;
/** Random integer from a [min, max] tuple. */
export declare function randIntRange(range: [number, number]): number;
/** Standard normal sample (Box-Muller). */
export declare function gauss(): number;
/** Log-normal sample with `range` as its ~5th / 95th percentiles. */
export declare function randLog(range: [number, number]): number;
/** Log-normal sample with the given median and log-space sigma. */
export declare function randLognormal(median: number, sigma: number): number;
/** Sleep for `ms` milliseconds. */
export declare function sleep(ms: number): Promise<void>;

/* ------------------------------------------------------------------ errors */

export declare class ActionabilityError extends Error {
  constructor(selector: string, check: string, message: string);
  name: string;
  selector: string;
  check: string;
}

export declare class ElementNotAttachedError extends ActionabilityError {
  constructor(selector: string);
}

export declare class ElementNotVisibleError extends ActionabilityError {
  constructor(selector: string);
}

export declare class ElementNotStableError extends ActionabilityError {
  constructor(selector: string);
}

export declare class ElementNotEnabledError extends ActionabilityError {
  constructor(selector: string);
}

export declare class ElementNotEditableError extends ActionabilityError {
  constructor(selector: string);
}

export declare class ElementNotReceivingEventsError extends ActionabilityError {
  constructor(selector: string, coveringTag?: string);
  coveringTag: string;
}

export declare class ElementTargetChangedError extends ActionabilityError {
  constructor(selector: string);
}

export declare class StealthDomError extends Error {
  constructor(message: string);
}

export declare class UnsupportedHumanizeSelectorError extends StealthDomError {
  constructor(selector: string);
}

export declare class StealthWorldUnavailableError extends StealthDomError {
  constructor();
}

export declare class StealthEvaluationError extends StealthDomError {
  constructor(selector: string);
}

/** The `errors` namespace of playwright-core, or a stand-in with a `TimeoutError`. */
export declare function driverErrors(): { TimeoutError: new (message: string) => Error };
/** A Playwright-shaped `TimeoutError` carrying `message`. */
export declare function timeoutError(message: string): Error;
/** Whether `error` is a Playwright-shaped `TimeoutError`. */
export declare function isTimeoutError(error: unknown): boolean;

/* ------------------------------------------------------------------ fields */

export type FieldKind = 'type' | 'set' | 'reject';

export declare const TYPE: 'type';
export declare const SET: 'set';
export declare const NOT_FILLABLE: 'reject';
export declare const TYPE_INTO: ReadonlySet<string>;
export declare const SET_VALUE: ReadonlySet<string>;
export declare const NO_MISTYPE: ReadonlySet<string>;

/** How a field is filled: typed key by key, set through its widget, or not at all. */
export declare function classify(
  tag: string | null,
  inputType: string | null,
  editable: boolean
): FieldKind;

/** Whether a mistype may be simulated in this field. */
export declare function allowsMistype(tag: string | null, inputType: string | null): boolean;

/** The value as the native widget wants it. */
export declare function normalizeSetValue(inputType: string | null, value: string): string;

/** Playwright rejects non-numeric text for input[type=number]; null = invalid. */
export declare function validateNumber(value: string): string | null;

/** What a caller is told when a field cannot be filled at all. */
export declare function notFillableMessage(tag: string | null, inputType: string | null): string;

export interface DateTimeParts {
  year?: string;
  month?: string;
  day?: string;
  week?: string;
  hour?: string;
  hour12?: string;
  hour24?: number;
  minute?: string;
  second?: string;
  millisecond?: string;
  [key: string]: any;
}

/** Split an HTML date/time value into the keystrokes per editor segment. */
export declare function datetimeParts(inputType: string, value: string): DateTimeParts | null;

/** Pick the hour digits matching the editor (with or without AM/PM). */
export declare function use24h(parts: DateTimeParts, hasAmpm: boolean): DateTimeParts;

/** Whether typing this segment's digits moves focus to the next segment. */
export declare function segmentAutoAdvances(
  kind: string,
  parts: DateTimeParts,
  inputType?: string
): boolean;

/* ------------------------------------------------------------------- mouse */

export interface Point {
  x: number;
  y: number;
}

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

/** One planned pointer event: position and ms since the previous one. */
export type MovePoint = [x: number, y: number, dt: number];

/** The unpatched mouse of a page. */
export interface RawMouse {
  move(x: number, y: number, options?: any): Promise<void>;
  down(options?: any): Promise<void>;
  up(options?: any): Promise<void>;
  wheel(deltaX: number, deltaY: number): Promise<void>;
}

/** The unpatched keyboard of a page. */
export interface RawKeyboard {
  down(key: string): Promise<void>;
  up(key: string): Promise<void>;
  type(text: string): Promise<void>;
  insertText(text: string): Promise<void>;
}

/** Pointer events arrive about once per display frame. */
export declare const FRAME_MS: number;

export declare function easeInOut(t: number): number;
export declare function bezier(p0: Point, p1: Point, p2: Point, p3: Point, t: number): Point;
export declare function randomControlPoints(start: Point, end: Point, curvature?: number): [Point, Point];
/** Smooth 0->1 distance curve whose speed peaks at `peak` of the time. */
export declare function progressCurve(peak: number): (t: number) => number;
/** Milliseconds for a `dist` px stroke (Fitts' law, log-normal spread). */
export declare function strokeDuration(dist: number, cfg: HumanConfig): number;
/** Points of one stroke; the last point is exactly (ex, ey). */
export declare function planStroke(
  sx: number,
  sy: number,
  ex: number,
  ey: number,
  cfg: HumanConfig,
  duration?: number
): MovePoint[];
/** A whole move: main stroke, and sometimes a miss plus a corrective stroke. */
export declare function planMove(
  sx: number,
  sy: number,
  ex: number,
  ey: number,
  cfg: HumanConfig
): MovePoint[];

export declare function humanMove(
  raw: RawMouse,
  startX: number,
  startY: number,
  endX: number,
  endY: number,
  cfg: HumanConfig
): Promise<void>;

/** Where inside a box a person aims. */
export declare function clickTarget(box: Rect, isInput: boolean, cfg: HumanConfig): Point;

export declare function humanClick(raw: RawMouse, isInput: boolean, cfg: HumanConfig): Promise<void>;

/** Micro-movements around a resting point. */
export declare function humanIdle(raw: RawMouse, cx: number, cy: number, cfg: HumanConfig): Promise<void>;
export declare function humanIdle(
  raw: RawMouse,
  seconds: number,
  cx: number,
  cy: number,
  cfg: HumanConfig
): Promise<void>;

/* ---------------------------------------------------------------- keyboard */

export declare const SHIFT_SYMBOLS: ReadonlySet<string>;
export declare const NEARBY_KEYS: Readonly<Record<string, string>>;
export declare const SHIFT_SYMBOL_CODES: Readonly<Record<string, string>>;
export declare const SHIFT_SYMBOL_KEYCODES: Readonly<Record<string, number>>;

/** The physical key that types `ch` ("x" and "X" are one key). */
export declare function physicalKey(ch: string): string;
/** The key next to `ch` that a slip of the finger would hit (same case). */
export declare function getNearbyKey(ch: string): string;
export declare function isAscii(ch: string): boolean;
export declare function hand(ch: string): 'L' | 'R' | null;
/** How much slower / faster than average the press of `ch` follows `prev`. */
export declare function gapFactor(prev: string, ch: string): number;
/** Milliseconds from the press of `prev` to the press of `ch`. */
export declare function keyGap(cfg: HumanConfig, prev: string, ch: string): number;
/** How long one key stays down (ms). */
export declare function keyHold(cfg: HumanConfig): number;

/** Press `key` with the delay the caller asked for, or a default one. */
export declare function pressWithDelay(
  press: (key: string, options?: { delay?: number }) => Promise<void>,
  key: string,
  options?: { delay?: number },
  defaultDelay?: number
): Promise<void>;

/** Key primitives a Typist drives; `cdp` sends one Input.dispatchKeyEvent. */
export interface TypistKeys {
  down(key: string): Promise<void>;
  up(key: string): Promise<void>;
  insertText(text: string): Promise<void>;
  cdp(params: any): Promise<void>;
}

export declare class Typist {
  constructor(keys: TypistKeys, cfg: HumanConfig, delay?: number);
  key(ch: string): Promise<void>;
  finish(): Promise<void>;
  rest(): Promise<void>;
  releaseAll(): Promise<void>;
}

/** Type `text` with human-like per-character timing and mistype simulation. */
export declare function humanType(
  raw: RawKeyboard,
  text: string,
  cfg: HumanConfig,
  cdpSession?: any | null
): Promise<void>;

/* ------------------------------------------------------------------- world */

/** Global name inside the isolated world (invisible to page scripts). */
export declare const GLOBAL: string;
/** The marker of the generated module inside the bundled playwright-core. */
export declare const MARKER: string;
/** The file the bundled layout (playwright-core >= 1.55) keeps it in. */
export declare const BUNDLE: string;
/** Global name of the helper object inside the isolated world. */
export declare const HELPERS: string;

export declare function libDirs(): string[];
/** The JS string literal starting at `text[start]` (quotes included). */
export declare function readLiteral(text: string, start: number): string;

export interface InjectedLiteral {
  /** The file the literal was found in. */
  file: string;
  /** The marker that was matched, or null for the per-file layout. */
  marker: string | null;
  /** Where the marker sits in that file. */
  index: number;
  /** The JS string literal expression of the InjectedScript source. */
  literal: string;
}

/** Locate the InjectedScript source literal in the installed playwright-core. */
export declare function locateInjectedLiteral(dirs?: string[]): InjectedLiteral;
/** The InjectedScript source literal (a JS string literal expression). */
export declare function findInjectedLiteral(dirs?: string[]): string;
/** Expression that installs the engine in the current (isolated) world. */
export declare function buildInstallJs(
  source: string,
  sdkLanguage?: string,
  testIdAttribute?: string
): string;

export declare class StealthWorldError extends Error {
  constructor(message: string);
}

export declare class StaleElement extends Error {
  constructor();
}

/** A browser call got no answer within the action's timeout. */
export declare class PageStalled extends Error {
  constructor();
}

/** The humanized action in progress. */
export interface Action {
  timeout: number;
  stalled: boolean;
}

export declare const ACTION: { run<T>(store: Action, fn: () => T): T; getStore(): Action | undefined };

/** Await one browser call, bounded by the action's timeout. */
export declare function bounded<T>(call: Promise<T>): Promise<T>;
/** `obj` with every method that returns a promise going through `bounded`. */
export declare function boundedCalls<T extends object>(obj: T): T;
export declare function intersect(a: Rect, b: Rect): Rect;
/** Pick the CDP child frame for a Playwright frame. */
export declare function matchChild(frame: any, parent: any, kids: any[]): string | null;

/** Isolated worlds for all frames of one Playwright page. */
export declare class Worlds {
  constructor(page: any);
  page: any;
  session(): Promise<any>;
  invalidate(frame?: any): void;
  ready(frame: any): Promise<{ session: any; cdpId: string; ctx: number | null }>;
  evaluate(frame: any, expression: string, byValue?: boolean): Promise<any>;
  call(frame: any, method: string, ...args: unknown[]): Promise<any>;
  elementObjectId(frame: any, id: number): Promise<[any, string]>;
  editorFields(frame: any, id: number): Promise<{ kind: string; dx: number; dy: number }[]>;
  contentFrame(frame: any, id: number): Promise<any | null>;
  viewport(): Promise<{ width: number; height: number }>;
  frameGeometry(frame: any): Promise<[number, number, Rect]>;
  ownersHit(frame: any, vx: number, vy: number): Promise<string | null>;
  [key: string]: any;
}

/* ------------------------------------------------------------------ engine */

/** Where the pointer of one page currently rests. */
export declare class CursorState {
  constructor();
  x: number;
  y: number;
  initialized: boolean;
}

/** The time budget of one action; `timeout` 0 means no limit. */
export declare class Deadline {
  constructor(timeout: number);
  timeout: number;
  remaining(): number;
  /** Remaining budget as a Playwright timeout value (0 = no limit). */
  left(): number;
  expired(): boolean;
}

/** What an action acts on: a selector in a frame, or an element handle. */
export declare class Target {
  constructor(frame: any, selector?: string | null, strict?: boolean, handle?: any | null);
  frame: any;
  selector: string | null;
  strict: boolean;
  handle: any | null;
  description: string;
}

/** An element that was resolved into the isolated world of its frame. */
export declare class Resolved {
  constructor(frame: any, id: number);
  frame: any;
  id: number;
}

/** The isolated world cannot locate this ElementHandle: run Playwright's own call. */
export declare class RawFallback extends Error {}

/** The unpatched input primitives of one page. */
export interface RawInput {
  move(x: number, y: number, options?: { steps?: number }): Promise<void>;
  down(options?: { button?: string; clickCount?: number }): Promise<void>;
  up(options?: { button?: string; clickCount?: number }): Promise<void>;
  wheel(dx: number, dy: number): Promise<void>;
  keyDown(key: string): Promise<void>;
  keyUp(key: string): Promise<void>;
  keyPress(key: string, options?: { delay?: number }): Promise<void>;
  insertText(text: string): Promise<void>;
}

/** The action pipeline: resolve -> states -> scroll -> move -> hit check -> act. */
export declare class Human {
  constructor(page: any, cfg: HumanConfig, cursor: CursorState, raw: RawInput);
  page: any;
  cfg: HumanConfig;
  cursor: CursorState;
  raw: RawInput;
  worlds: Worlds;
  callCfg(overrides?: Partial<HumanConfig> | null): HumanConfig;
  timeout(frame: any, timeout?: number): number;
  deadline(target: Target, opts: any): Deadline;
  platform(): Promise<string>;
  isMac(): Promise<boolean>;
  selectAllKey(): Promise<string>;
  ensureCursor(cfg?: HumanConfig): Promise<void>;
  moveTo(x: number, y: number, cfg: HumanConfig): Promise<void>;
  idle(cfg: HumanConfig): Promise<void>;
  resolve(target: Target, deadline: Deadline): Promise<Resolved>;
  resolveHandle(handle: any, deadline?: Deadline, exact?: boolean): Promise<Resolved>;
  waitFor(target: Target, states: string[], deadline: Deadline, api: string, force?: boolean): Promise<Resolved>;
  attemptStates(target: Target, states: string[], deadline: Deadline, force: boolean): Promise<Resolved>;
  read(target: Target, op: string, opts: any, api: string, ...extra: any[]): Promise<any>;
  dispatch(target: Target, opts: any, api: string, type: string, eventInit?: any): Promise<void>;
  retry<T>(api: string, target: Target, deadline: Deadline, attempt: () => Promise<T>): Promise<T>;
  elementBox(r: Resolved): Promise<any>;
  scrollIntoView(r: Resolved, cfg: HumanConfig, deadline: Deadline): Promise<any>;
  notchPx(cfg: HumanConfig): Promise<number>;
  wheelBurst(dx: number, dy: number, cfg: HumanConfig, deadline?: Deadline): Promise<void>;
  pointerAction(
    api: string,
    target: Target,
    opts: any,
    states: string[],
    isInputHint?: boolean | null,
    action?: ((r: Resolved, x: number, y: number, cfg: HumanConfig) => Promise<void>) | null,
    hold?: string[]
  ): Promise<Resolved>;
  pressMouse(
    cfg: HumanConfig,
    isInput: boolean,
    button?: string,
    clickCount?: number,
    delay?: number,
    modifiers?: string[]
  ): Promise<void>;
  click(target: Target, opts: any, api?: string, clickCount?: number): Promise<void>;
  hover(target: Target, opts: any, api?: string): Promise<void>;
  tap(target: Target, opts: any, api?: string): Promise<void>;
  focusElement(
    target: Target,
    opts: any,
    api: string,
    cfg: HumanConfig,
    deadline: Deadline,
    requireFocus?: boolean
  ): Promise<[Resolved, boolean]>;
  caretToEnd(r: Resolved): Promise<void>;
  press(target: Target, key: string, opts: any, api?: string): Promise<void>;
  type(target: Target, text: string, opts: any, api?: string): Promise<void>;
  fill(target: Target, value: string, opts: any, api?: string): Promise<void>;
  setChecked(target: Target, checked: boolean, opts: any, api: string): Promise<void>;
  setDatetime(
    target: Target,
    r: Resolved,
    inputType: string,
    value: string,
    opts: any,
    api: string,
    cfg: HumanConfig,
    deadline: Deadline
  ): Promise<void>;
  setRange(
    target: Target,
    r: Resolved,
    value: string,
    opts: any,
    api: string,
    cfg: HumanConfig,
    deadline: Deadline
  ): Promise<void>;
  selectOption(
    target: Target,
    options: any[],
    handles: any[],
    opts: any,
    api?: string
  ): Promise<string[]>;
  drag(source: Target, dest: Target, opts: any, api?: string): Promise<void>;
  focus(target: Target, opts: any, api?: string, move?: boolean): Promise<void>;
  scrollIntoViewIfNeeded(target: Target, opts: any, api?: string): Promise<void>;
  typeText(text: string, cfg: HumanConfig, frame: any, info: any, delay?: number): Promise<void>;
  typeChar(ch: string, cfg: HumanConfig): Promise<void>;
  typistKeys(): TypistKeys;
  pressKey(key: string, cfg?: HumanConfig, delay?: number): Promise<void>;
  keyboardType(text: string, delay?: number): Promise<void>;
  mouseMove(x: number, y: number, steps?: number): Promise<void>;
  mouseClick(x: number, y: number, delay?: number, button?: string, clickCount?: number): Promise<void>;
  [key: string]: any;
}

/* ------------------------------------------------------------------- patch */

/** A Playwright page, structurally. */
export interface PlaywrightPageLike {
  mainFrame(): any;
  locator(selector: string): any;
  mouse: any;
  keyboard: any;
  context(): any;
  viewportSize(): { width: number; height: number } | null;
  on(event: string, listener: (...args: any[]) => void): unknown;
  off(event: string, listener: (...args: any[]) => void): unknown;
  [key: string]: any;
}

/** The escape hatch into the isolated world of a humanized page. */
export interface StealthWorld {
  /** Evaluate an expression in the utility world of the main frame. */
  evaluate(expression: string): Promise<any>;
  /** Forget every world of the page. */
  invalidate(): void;
  /** The CDP session the worlds run on. */
  getCdpSession(): Promise<any>;
}

/** What a humanized page carries on top of the Playwright surface. */
export interface HumanizedPage extends PlaywrightPageLike {
  /** Raw, un-humanized Playwright calls for this page. */
  _original: Record<string, (...args: any[]) => any>;
  _humanCfg: HumanConfig;
  _humanCursor: CursorState;
  _stealth_world: StealthWorld;
  _r0Human: Human;
}

/** Oldest playwright-core whose client internals the engine relies on. */
export declare const MIN_PLAYWRIGHT: string;

/** The unpatched Playwright method `name` of `obj`'s class. */
export declare function original(obj: any, name: string): (...args: any[]) => any;

/**
 * Humanize one page.
 *
 * The Playwright entry point (`src/human`) returns the engine; the Puppeteer
 * entry point (`src/human-puppeteer`) returns the patched page. Both export
 * the same name, so the two shapes are declared as overloads.
 */
export declare function patchPage(
  page: PlaywrightPageLike,
  cfg: HumanConfig,
  cursor?: CursorState
): Human;
export declare function patchPage(
  page: PuppeteerPageLike,
  cfg: HumanConfig,
  cursor?: CursorState
): PuppeteerPageLike;
/** Humanize every page of a context, and every page it opens later. */
export declare function patchContext(context: any, cfg: HumanConfig): void;
/**
 * Humanize every context / page of a browser, and every one it opens later.
 * Exported by both entry points.
 */
export declare function patchBrowser(browser: any, cfg: HumanConfig): void;
/* -------------------------------------------------------- human-puppeteer */

/** A Puppeteer page, structurally. */
export interface PuppeteerPageLike {
  mouse: any;
  keyboard: any;
  mainFrame(): any;
  viewport(): { width: number; height: number } | null;
  createCDPSession(): Promise<any>;
  on(event: string, listener: (...args: any[]) => void): unknown;
  $(selector: string): Promise<any>;
  $$(selector: string): Promise<any[]>;
  waitForSelector(selector: string, options?: any): Promise<any>;
  [key: string]: any;
}

/** The isolated world of a humanized Puppeteer page. */
export declare class StealthEval {
  constructor(page: PuppeteerPageLike);
  evaluate(expression: string): Promise<any>;
  invalidate(): void;
  getCdpSession(): Promise<any>;
}

/** CSS pixels one wheel notch scrolls on `platform` (navigator.platform). */
export declare function notchPxFor(platform: string, cfg: HumanConfig): number;
/** Notch size of `page`'s persona (cached per page, read in the isolated world). */
export declare function pageNotchPx(page: PuppeteerPageLike, cfg: HumanConfig): Promise<number>;
/** Turn the wheel by about `delta` px in whole notches of `notch` px. */
export declare function smoothWheel(
  raw: RawMouse,
  delta: number,
  cfg: HumanConfig,
  axis?: 'x' | 'y',
  notch?: number
): Promise<number>;
/** Humanized scrolling that takes an arbitrary `getBox` callable. */
export declare function humanScrollIntoView(
  page: PuppeteerPageLike,
  raw: RawMouse,
  getBox: () => Promise<Rect | null>,
  cursorX: number,
  cursorY: number,
  cfg: HumanConfig
): Promise<{ box: Rect; cursorX: number; cursorY: number }>;
/** Selector-based humanized scroll. */
export declare function scrollToElement(
  page: PuppeteerPageLike,
  raw: RawMouse,
  selector: string,
  cursorX: number,
  cursorY: number,
  cfg: HumanConfig,
  timeout?: number
): Promise<{ box: Rect; cursorX: number; cursorY: number }>;
