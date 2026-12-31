/**
 * Type declarations of `r0browser`.
 *
 * The declarations are self-contained on purpose: the launcher loads Playwright
 * or Puppeteer at run time, and both are optional peer dependencies, so a type
 * file that imported either of them would break the type check of a project
 * that installed only the other one. The driver objects are therefore declared
 * structurally. Every method the launcher and the README use is typed, and the
 * rest of the driver stays reachable through the index signature; cast
 * `browser.browser` to the type of your driver when you want its full surface.
 */

/** A fingerprint configuration as the kernel reads it. */
export type FingerprintConfig = Record<string, unknown>;

export type FingerprintPlatform = 'windows' | 'macos' | 'macos-arm64' | 'macos-intel' | 'linux' | 'android';

/** The platforms the cloud samples fingerprints for. */
export type SampledPlatform = 'windows' | 'macos' | 'macos-arm64' | 'macos-intel';

export type WebrtcMode = 'proxy' | 'hide';

/** Where the browser should believe it is. */
export interface GeoOptions {
  latitude?: number | null;
  longitude?: number | null;
  accuracy?: number;
  ip?: string;
}

/** What a page answered when it was asked for its markers. */
export interface PageMarkers {
  language?: string;
  timezone?: string;
  user_agent?: string;
}

/** What a page has to show before the fingerprint counts as applied. */
export interface FingerprintWanted {
  language?: string;
  timezone?: string;
  user_agent?: string;
  modules?: boolean;
}

/** The child process of the kernel, as far as this package uses it. */
export interface KernelProcess {
  readonly pid?: number;
  exitCode: number | null;
  signalCode: string | null;
  kill(signal?: string | number): boolean;
  once(event: 'exit', listener: (...args: unknown[]) => void): unknown;
}

/* ------------------------------------------------------------------ errors */

export declare class R0BrowserError extends Error {
  constructor(message: string);
  name: string;
}

/** No usable kernel binary was found. */
export declare class KernelNotFoundError extends R0BrowserError {
  constructor(message: string);
}

/** No API key could be resolved. Without one the kernel loads no fingerprint. */
export declare class ApiKeyError extends R0BrowserError {
  constructor(message: string);
}

/** No fingerprint configuration could be resolved or built. */
export declare class FingerprintError extends R0BrowserError {
  constructor(message: string);
}

/** The kernel did not start or did not open its DevTools endpoint. */
export declare class LaunchError extends R0BrowserError {
  constructor(message: string);
}

/** The chain of proxies could not be built or used. */
export declare class ProxyChainError extends R0BrowserError {
  constructor(message: string);
}

/** The cloud service refused a request or could not be reached. */
export declare class CloudError extends R0BrowserError {
  constructor(message: string, status?: number | null);
  status: number | null;
}

/* ------------------------------------------------------------------- cloud */

export interface CloudAccountOptions {
  /** Directory this account keeps its file in. */
  dataDir: string;
  /** Write the tokens to that file too. */
  persistTokens?: boolean;
  /** Override the service origin. */
  origin?: string | null;
  /** How long one request may take, in milliseconds. */
  timeoutMs?: number;
  /** The fetch implementation to use. */
  fetchImpl?: ((input: string, init?: any) => Promise<any>) | null;
}

export interface CloudAccountInfo {
  signed_in: boolean;
  required: boolean;
  mode: string;
  origin: string;
  switchable: boolean;
  user?: unknown;
  error?: string;
}

export interface CloudFingerprintRequest {
  platform?: string;
  kernel_version?: string;
  fingerprint?: string;
  timezone?: string;
  language?: string;
  fingerprint_template_id?: string;
}

export interface CloudFingerprintPreview {
  config_schema: number;
  fingerprint_generator_version: string;
  fingerprint_catalog_version: string;
  fingerprint_master_seed: string;
  fingerprint_template_id: string;
  fingerprint_config: FingerprintConfig;
}

/** The R0 cloud account, without the desktop client. */
export declare class CloudAccount {
  constructor(options?: CloudAccountOptions);
  readonly dataDir: string;
  readonly persistTokens: boolean;
  readonly origin: string;
  readonly path: string;
  readonly required: boolean;
  readonly timeoutMs: number;
  readonly tokens: unknown;
  modeInfo(): { mode: string; origin: string; switchable: boolean };
  load(): Record<string, unknown>;
  save(data: Record<string, unknown>): void;
  http(apiPath: string, body?: unknown, token?: string | null, userAgent?: string | null): Promise<any>;
  authenticated(apiPath: string, body?: unknown): Promise<any>;
  login(credentials?: { email?: string; password?: string }): Promise<CloudAccountInfo>;
  ensureDevice(): Promise<void>;
  info(): Promise<CloudAccountInfo>;
  /** The default API key of the account: what the kernel needs to load modules. */
  browserApiKey(): Promise<string>;
  /** Whether the service may still start a browser for this account. */
  checkLaunch(): Promise<void>;
  /** Build a sampled fingerprint without reserving anything. */
  fingerprintPreview(config?: CloudFingerprintRequest): Promise<CloudFingerprintPreview>;
  fingerprintTemplates(): Promise<any>;
  /** The release catalogue. This endpoint needs no session. */
  releases(): Promise<any>;
}

export interface CloudLoginOptions {
  email?: string | null;
  password?: string | null;
  accountDir?: string | null;
  persistTokens?: boolean;
  timeoutMs?: number;
  fetchImpl?: ((input: string, init?: any) => Promise<any>) | null;
}

/** Sign in to the cloud and return the account. */
export declare function cloudLogin(options?: CloudLoginOptions): Promise<CloudAccount>;

/* ------------------------------------------------------------------ launch */

/** Everything `launch()` accepts. */
export interface LaunchOptions {
  /** Start the kernel without a window. */
  headless?: boolean;
  /** The proxy of the browser. */
  proxy?: string | null;
  proxyUsername?: string;
  proxyPassword?: string;
  /** The hop used to reach the proxy. */
  preproxy?: string | null;
  preproxyUsername?: string;
  preproxyPassword?: string;
  /** A configuration or the path of a JSON file. */
  fingerprint?: FingerprintConfig | string | null;
  timezone?: string;
  /** A comma separated list such as `de-DE,de`. */
  language?: string;
  platform?: FingerprintPlatform | null;
  /** Makes the fingerprint reproducible. */
  seed?: string | null;
  geo?: GeoOptions | null;
  webrtc?: WebrtcMode;
  cdpAntiDetection?: boolean;
  cookies?: unknown[] | null;
  /** Falls back to `R0_API_KEY`. */
  apiKey?: string | null;
  /** A cloud account from `cloudLogin()`. */
  account?: CloudAccount | null;
  /** Path of the kernel executable. */
  kernel?: string | null;
  kernelVersion?: string | null;
  /** Allow launch to install a missing kernel through the CLI. Default true. */
  download?: boolean;
  /** Keep the profile in this directory. */
  userDataDir?: string | null;
  workerId?: number;
  /** Extra kernel arguments. */
  args?: string[];
  debug?: boolean;
  noSandbox?: boolean;
  cloud?: boolean;
  /** @deprecated Only checks the selected service. Use R0_REGION for a temporary preference. */
  apiBase?: string | null;
  /** The kernel binds the loopback interface whatever it is given. */
  cdpHost?: string | null;
  cdpPort?: number | null;
  /** Connect to a kernel that is already running. */
  cdpUrl?: string | null;
  /** How long the kernel may take to open DevTools, in milliseconds. */
  timeout?: number;
  /** Open tabs until one really shows the fingerprint. */
  verify?: boolean;
  verifyUrl?: string;
  fingerprintAttempts?: number;
  fingerprintTimeout?: number;
  /** Raise when the fingerprint never shows. */
  strict?: boolean;
}

export interface CloseOptions {
  removeProfileDir?: boolean;
}

/* ------------------------------------------------------- Playwright surface */

export interface PlaywrightPageLike {
  goto(url: string, options?: any): Promise<any>;
  evaluate<R = any>(pageFunction: any, arg?: any): Promise<R>;
  close(options?: any): Promise<void>;
  url(): string;
  title(): Promise<string>;
  content(): Promise<string>;
  click(selector: string, options?: any): Promise<void>;
  fill(selector: string, value: string, options?: any): Promise<void>;
  type(selector: string, text: string, options?: any): Promise<void>;
  waitForSelector(selector: string, options?: any): Promise<any>;
  setViewportSize(size: { width: number; height: number }): Promise<void>;
  screenshot(options?: any): Promise<any>;
  [key: string]: any;
}

export interface PlaywrightBrowserContextLike {
  newPage(options?: any): Promise<PlaywrightPageLike>;
  pages(): PlaywrightPageLike[];
  close(options?: any): Promise<void>;
  [key: string]: any;
}

export interface PlaywrightBrowserLike {
  contexts(): PlaywrightBrowserContextLike[];
  newContext(options?: any): Promise<PlaywrightBrowserContextLike>;
  version(): string;
  isConnected(): boolean;
  close(options?: any): Promise<void>;
  [key: string]: any;
}

/**
 * A Playwright browser that is connected to an R0Browser kernel.
 *
 * Everything Playwright's `Browser` offers is available through `browser`, and
 * the few things a kernel launch adds are exposed as properties.
 */
export declare class R0Browser {
  constructor(browser: PlaywrightBrowserLike, session: Session);
  /** The Playwright browser this object wraps. */
  readonly browser: PlaywrightBrowserLike;
  readonly cdpUrl: string;
  readonly process: KernelProcess | null;
  readonly pid: number | null;
  readonly profileDir: string | null;
  readonly kernelVersion: string;
  /** The fingerprint configuration the kernel was started with. */
  readonly fingerprint: FingerprintConfig | null;
  readonly fingerprintConfigPath: string | null;
  readonly apiKeySource: string;
  readonly fingerprintSource: string;
  readonly logPath: string | null;
  /** Whether a page was found that actually shows the fingerprint. */
  readonly fingerprintVerified: boolean;
  /** How many tabs were opened before the fingerprint was in place. */
  readonly fingerprintAttempts: number;
  contexts(): PlaywrightBrowserContextLike[];
  /** Return the default context of the kernel, creating one when needed. */
  context(): Promise<PlaywrightBrowserContextLike>;
  /** Open a page in the default context of the kernel. */
  newPage(options?: any): Promise<PlaywrightPageLike>;
  newContext(options?: any): Promise<PlaywrightBrowserContextLike>;
  version(): string;
  isConnected(): boolean;
  close(options?: CloseOptions): Promise<void>;
  toString(): string;
}

/** Start an R0Browser kernel and return a browser connected to it. */
export declare function launch(options?: LaunchOptions): Promise<R0Browser>;

/** Connect to a kernel that is already running, without starting one. */
export declare function connect(options?: { cdpUrl?: string | null }): Promise<R0Browser>;

/* ------------------------------------------------------------------ kernel */

export interface KernelEntry {
  version: string;
  executable: string;
}

export declare const VERSION_RE: RegExp;

/** Return `{ version, executable }` of every kernel installed under `root`. */
export declare function installedKernels(root?: string): KernelEntry[];

/** Return `{ executable, version }` of the kernel this launcher will start. */
export declare function resolveKernel(options?: {
  kernel?: string | null;
  version?: string | null;
}): { executable: string; version: string };

/* ------------------------------------------------------------- fingerprint */

export declare const FINGERPRINT_CORE_MODULES: ReadonlySet<string>;
export declare const FINGERPRINT_PLATFORMS: FingerprintPlatform[];
export declare const SAMPLED_PLATFORMS: SampledPlatform[];
export declare const WEBRTC_MODES: WebrtcMode[];

/** Localize known Mac voice labels in English and align the default to the requested language. */
export declare function alignVoiceLanguage(fingerprint: FingerprintConfig, languages: string[]): void;

/** Return the template snapshot of a configuration, if it is one. */
export declare function fingerprintPolicy(value: unknown): Record<string, unknown> | null;

/** Turn a template snapshot into the modules the kernel reads. */
export declare function fingerprintModulesFromPolicy(policy: unknown): Record<string, unknown>;

/** Return the configuration the kernel reads, with the local settings applied. */
export declare function buildFingerprintConfig(
  raw: unknown,
  options?: {
    timezone?: string;
    language?: string;
    geo?: GeoOptions | null;
    webrtc?: WebrtcMode;
    cdpAntiDetection?: boolean;
    cookies?: unknown[] | null;
  }
): FingerprintConfig;

/** Read a fingerprint configuration from a JSON file. */
export declare function loadFingerprintFile(file: string): FingerprintConfig;

/** The snapshot the kernel derives a fingerprint from on platforms without a generator. */
export declare function templatePolicy(
  platform: FingerprintPlatform,
  timezone: string,
  languages: string[],
  seed?: string | null
): Record<string, unknown>;

/** The platform a launch asks the cloud for when the caller names none. */
export declare function defaultFingerprintPlatform(): SampledPlatform;

/** Return `{ raw, source }` before the local post-processing. */
export declare function resolveFingerprint(options?: {
  fingerprint?: FingerprintConfig | string | null;
  platform?: FingerprintPlatform | null;
  timezone?: string;
  language?: string;
  seed?: string | null;
  kernelVersion?: string;
  cloud?: boolean;
  account?: CloudAccount | null;
}): Promise<{ raw: FingerprintConfig; source: string }>;

/** Write the language of the environment into the settings of the profile. */
export declare function writeProfileLanguage(profileDir: string, language: string): string | null;

/** The values a page has to show before the fingerprint counts as applied. */
export declare function fingerprintMarkers(options?: {
  timezone?: string;
  language?: string;
  fingerprint?: FingerprintConfig | null;
}): FingerprintWanted;

/** Whether a page shows the fingerprint of the environment. */
export declare function fingerprintInPlace(
  wanted: FingerprintWanted,
  seen: PageMarkers | null | undefined
): boolean;

/* ----------------------------------------------------------------- session */

/** What a launch asks for when the caller names nothing. */
export declare const LAUNCH_DEFAULTS: Readonly<LaunchOptions>;

/** The options `launch()` understands on top of the launch defaults. */
export declare const LAUNCH_EXTRA_OPTIONS: string[];

export declare function assertKnownOptions(options: unknown, allowed: string[]): void;

/** Return `{ key, source }`; without a key the kernel loads no fingerprint. */
export declare function resolveApiKey(options?: {
  apiKey?: string | null;
  cloud?: boolean;
  account?: CloudAccount | null;
}): Promise<{ key: string; source: string }>;

/** The answer of `http://127.0.0.1:<port>/json/version`, or null. */
export declare function cdpVersion(port: number, timeoutMs?: number): Promise<any | null>;

export interface BuildCommandOptions {
  /** Ignored: the key travels in the environment, see `buildKernelEnv`. */
  apiKey?: string | null;
  fingerprintConfigPath?: string | null;
  workerId?: number | null;
  headless?: boolean;
  proxy?: string | null;
  noSandbox?: boolean;
  debug?: boolean;
  extraArgs?: string[];
  /** @deprecated Only checks the selected service. No URL is passed to the kernel. */
  apiBase?: string;
  cdpHost?: string;
}

/**
 * The environment of the kernel process. The API key travels here and never on
 * the command line, so it does not show up in the process list; without a key
 * the variable is removed.
 */
export declare function buildKernelEnv(apiKey?: string | null): Record<string, string | undefined>;

export declare function buildCommand(
  executable: string,
  port: number,
  profileDir: string,
  options: BuildCommandOptions
): string[];

/** Everything one launch owns, so closing it releases all of it. */
export declare class Session {
  process: KernelProcess | null;
  chain: ProxyChain | null;
  profileDir: string | null;
  ownsProfileDir: boolean;
  cdpUrl: string;
  kernelVersion: string;
  fingerprintConfigPath: string | null;
  fingerprint: FingerprintConfig | null;
  apiKeySource: string;
  fingerprintSource: string;
  logPath: string | null;
  fingerprintVerified: boolean;
  fingerprintAttempts: number;
  close(options?: CloseOptions): Promise<void>;
}

/** Resolve the kernel, the key and the fingerprint, and start the kernel. */
export declare function prepare(options?: LaunchOptions): Promise<Session>;

/** The address of a kernel that is already running, if one was named. */
export declare function resolveCdpUrl(cdpUrl?: string | null): string;

export interface EnsureFingerprintOptions<TPage = any> {
  openPage: () => Promise<TPage>;
  wanted: FingerprintWanted;
  url: string;
  attempts?: number;
  timeout?: number;
  settle?: number;
}

/** Return `{ page, attempts, applied }`; a new tab is opened until the fingerprint holds. */
export declare function ensureFingerprint<TPage = any>(
  options: EnsureFingerprintOptions<TPage>
): Promise<{ page: TPage | null; attempts: number; applied: boolean }>;

/* ------------------------------------------------------------- proxy chain */

export interface ProxyAddress {
  scheme: 'http' | 'https' | 'socks5' | 'socks5h';
  host: string;
  port: number;
  username: string;
  password: string;
}

/** Parse a proxy address the way the desktop client parses it. */
export declare function parseProxy(
  server: string,
  username?: string,
  password?: string
): ProxyAddress | null;

/** Return the host and the port of a CONNECT target. */
export declare function splitHostPort(target: string): { host: string; port: number };

/** Return the host, the port and the path of an absolute url. */
export declare function splitAbsoluteUrl(target: string): { host: string; port: number; path: string };

/** A local proxy that reaches the proxy of an environment over a second hop. */
export declare class ProxyChain {
  constructor(
    upstream: string,
    upstreamUsername?: string,
    upstreamPassword?: string,
    preproxy?: string,
    preproxyUsername?: string,
    preproxyPassword?: string
  );
  readonly upstream: ProxyAddress | null;
  readonly preproxy: ProxyAddress | null;
  /** The address the kernel is pointed at. */
  readonly address: string;
  /** Listen on a free port of this machine and return the address. */
  start(): Promise<string>;
  /** Close the proxy and every connection it still holds. */
  stop(): Promise<void>;
}

/* ------------------------------------------------------------------- paths */

export declare const DATA: string;
export declare const KERNEL_INSTALL_ROOT: string;
export declare const KERNEL_PLATFORM_ID: string;

/** The executable inside a kernel folder. */
export declare function kernelExecutablePath(directory: string): string;

/* --------------------------------------------------------------- constants */

export declare const ENV_API_KEY: string;
export declare const ENV_CDP_URL: string;
export declare const ENV_FINGERPRINT: string;
export declare const ENV_PLATFORM: string;
export declare const ENV_EMAIL: string;
export declare const ENV_PASSWORD: string;
export declare const ENV_CDP_HOST: string;
export declare const ENV_CDP_PORT: string;

/** How long the kernel may take to open its DevTools endpoint. */
export declare const CDP_STARTUP_TIMEOUT: number;
export declare const FINGERPRINT_ATTEMPTS: number;
export declare const FINGERPRINT_TIMEOUT: number;
export declare const FINGERPRINT_SETTLE: number;
export declare const DEFAULT_VERIFY_URL: string;

/** What a page is asked for, to decide whether the fingerprint is in place. */
export declare const MARKER_FUNCTION: () => PageMarkers;

/** The same markers as source, for a caller that evaluates them itself. */
export declare const MARKER_SCRIPT: string;

/** The version of this package. */
export declare const VERSION: string;
