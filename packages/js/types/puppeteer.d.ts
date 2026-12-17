/**
 * Type declarations of `r0browser/puppeteer`.
 *
 * The launcher loads Puppeteer at run time, and Puppeteer is an optional peer
 * dependency, so the driver objects are declared structurally here. Every method
 * the launcher and the README use is typed, and the rest of the driver stays
 * reachable through the index signature; cast `browser.browser` to the type of
 * your driver when you want its full surface.
 */

import type {
  CloseOptions,
  FingerprintConfig,
  KernelProcess,
  LaunchOptions,
} from './index.js';

export interface PuppeteerPageLike {
  goto(url: string, options?: any): Promise<any>;
  evaluate<R = any>(pageFunction: any, ...args: any[]): Promise<R>;
  close(options?: any): Promise<void>;
  url(): string;
  title(): Promise<string>;
  content(): Promise<string>;
  click(selector: string, options?: any): Promise<void>;
  type(selector: string, text: string, options?: any): Promise<void>;
  waitForSelector(selector: string, options?: any): Promise<any>;
  setViewport(viewport: { width: number; height: number } | null): Promise<void>;
  screenshot(options?: any): Promise<any>;
  [key: string]: any;
}

export interface PuppeteerBrowserLike {
  pages(): Promise<PuppeteerPageLike[]>;
  newPage(): Promise<PuppeteerPageLike>;
  version(): Promise<string>;
  connected: boolean;
  close(): Promise<void>;
  [key: string]: any;
}

/** A Puppeteer browser that is connected to an R0Browser kernel. */
export declare class R0PuppeteerBrowser {
  constructor(browser: PuppeteerBrowserLike, session: unknown);
  /** The Puppeteer browser this object wraps. */
  readonly browser: PuppeteerBrowserLike;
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
  readonly fingerprintVerified: boolean;
  readonly fingerprintAttempts: number;
  /** The pages of the default browser context. */
  pages(): Promise<PuppeteerPageLike[]>;
  newPage(): Promise<PuppeteerPageLike>;
  version(): Promise<string>;
  isConnected(): boolean;
  close(options?: CloseOptions): Promise<void>;
  toString(): string;
}

/**
 * Start an R0Browser kernel and return a Puppeteer browser connected to it.
 *
 * The options are the ones `launch()` takes in the Playwright entry.
 */
export declare function launch(options?: LaunchOptions): Promise<R0PuppeteerBrowser>;

/** Connect to a kernel that is already running, without starting one. */
export declare function connect(options?: {
  cdpUrl?: string | null;
}): Promise<R0PuppeteerBrowser>;
