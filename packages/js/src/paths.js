/**
 * Platform glue: the data roots, the kernel layout and the release catalogue
 * platform id. Every value here has to stay identical to the desktop client
 * (`manager/platform_compat.py`), because the same kernel installation and the
 * same release catalogue are used by both.
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

export const IS_WINDOWS = process.platform === 'win32';
export const IS_MACOS = process.platform === 'darwin';
export const IS_LINUX = process.platform === 'linux';

/**
 * Return the release catalogue platform that matches this machine.
 *
 * An x86_64 kernel cannot run on an arm64 machine, so every platform asks for
 * the kernel of its own architecture. The catalogue is filtered on this value,
 * so a wrong guess would hide every download.
 */
export function hostPlatformId(machine = os.arch()) {
  const text = String(machine || '').trim().toLowerCase();
  const arm64 = text === 'aarch64' || text === 'arm64';
  if (IS_WINDOWS) return 'windows-x64';
  if (IS_MACOS) return arm64 ? 'macos-arm64' : 'macos-x64';
  return arm64 ? 'linux-arm64' : 'linux-x64';
}

export const KERNEL_PLATFORM_ID = hostPlatformId();

/** The per-user roaming data root of the current platform. */
export function defaultRoamingData() {
  if (IS_WINDOWS) {
    return process.env.APPDATA || path.join(os.homedir(), 'AppData', 'Roaming');
  }
  if (IS_MACOS) return path.join(os.homedir(), 'Library', 'Application Support');
  return process.env.XDG_DATA_HOME || path.join(os.homedir(), '.local', 'share');
}

export const ROAMING_DATA = path.resolve(defaultRoamingData());
const DATA_OVERRIDE = String(process.env.CLEARCOTE_MANAGER_DATA || '').trim();
export const DATA = path.resolve(DATA_OVERRIDE || path.join(ROAMING_DATA, 'r0browser'));
const mainlandZones = new Set([
  'China Standard Time', 'Asia/Shanghai', 'PRC', 'Asia/Chongqing',
  'Asia/Chungking', 'Asia/Harbin', 'Asia/Urumqi', 'Asia/Kashgar',
]);

export function regionEligible(zone, language) {
  const tag = language.split('.')[0].replaceAll('_', '-').toLowerCase();
  return mainlandZones.has(zone) &&
    (['zh-cn', 'zh-sg', 'zh-hans'].includes(tag) || tag.startsWith('zh-hans-'));
}

function systemEligible() {
  // Intl's locale can be a regional format instead of the UI language.
  // Only start an OS probe when a domestic selection actually needs it.
  const options = { encoding: 'utf8', timeout: 5000, windowsHide: true };
  try {
    if (IS_WINDOWS) {
      const ps = path.join(process.env.SystemRoot, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe');
      const [zone, language] = execFileSync(ps, [
        '-NoProfile', '-NonInteractive', '-Command',
        '[TimeZoneInfo]::Local.Id; (Get-UICulture).Name',
      ], options).trim().split(/\r?\n/);
      return regionEligible(zone, language);
    }
    const target = fs.realpathSync('/etc/localtime');
    const zone = target.includes('/zoneinfo/') ? target.split('/zoneinfo/').pop()
      : fs.readFileSync('/etc/timezone', 'utf8').trim();
    const lang = IS_MACOS
      ? execFileSync('/usr/bin/defaults', ['read', '-g', 'AppleLanguages'], options).match(/[\w-]+/)[0]
      : (process.env.LANGUAGE || process.env.LC_ALL || process.env.LC_MESSAGES || process.env.LANG || '').split(':')[0];
    return regionEligible(zone, lang);
  } catch {
    return false;
  }
}

export function globalRegion(root = DATA, region = process.env.R0_REGION) {
  const requested = (region || '').trim().toLowerCase();
  if (requested === 'global') return true;
  if (requested === 'cn') {
    if (!systemEligible()) throw new Error('R0_REGION=cn requires a mainland China time zone and Simplified Chinese system language.');
    return false;
  }
  if (requested) throw new Error('R0_REGION must be cn or global');
  try {
    const settings = JSON.parse(fs.readFileSync(path.join(root, 'cloud-mode.json'), 'utf8'));
    // Older preferences are read-only aliases. All new settings use cn.
    return !['cn', 'online'].includes(settings?.mode) || !systemEligible();
  } catch {
    return true;
  }
}

export function serviceOrigin(override) {
  const global = globalRegion();
  if (override) {
    const host = new URL(override).hostname.replace(/\.$/, '');
    if (host === 'api.r0browser.com' || host === 'api-global.r0browser.com') globalRegion(DATA, 'cn');
    return override;
  }
  return global ? 'https://api.r0browser.dev' : 'https://api.r0browser.com';
}

export const KERNEL_INSTALL_ROOT = path.resolve(
  process.env.R0_BROWSER_KERNELS_DIR || path.join(ROAMING_DATA, 'r0browser', 'cwd_global')
);

/** The relative path of the browser binary in a kernel folder. */
export function kernelExecutableRelative() {
  if (IS_WINDOWS) return 'chrome.exe';
  if (IS_LINUX) return 'chrome';
  return path.join(
    'Google Chrome for Testing.app',
    'Contents',
    'MacOS',
    'Google Chrome for Testing'
  );
}

function isFile(candidate) {
  try {
    return fs.statSync(candidate).isFile();
  } catch {
    return false;
  }
}

function isDirectory(candidate) {
  try {
    return fs.statSync(candidate).isDirectory();
  } catch {
    return false;
  }
}

/**
 * Return the browser binary inside an installed kernel directory.
 *
 * Windows kernels ship a single `chrome.exe` and Linux kernels a single
 * `chrome`. macOS kernels ship an application bundle, so the executable lives
 * inside it. The canonical layout is used first and whatever bundle the
 * archive actually contained is accepted as a fallback.
 */
export function kernelExecutablePath(directory) {
  const canonical = path.join(directory, kernelExecutableRelative());
  if (isFile(canonical) || IS_WINDOWS || IS_LINUX) return canonical;
  let bundles = [];
  try {
    bundles = fs
      .readdirSync(directory, { withFileTypes: true })
      .filter((entry) => entry.isDirectory() && entry.name.endsWith('.app'))
      .map((entry) => entry.name)
      .sort();
  } catch {
    return canonical;
  }
  for (const name of bundles) {
    const executable = kernelBundleExecutable(path.join(directory, name));
    if (executable) return executable;
  }
  return canonical;
}

/** Return the executable of an application bundle, or null when it has none. */
export function kernelBundleExecutable(bundle) {
  const macOs = path.join(bundle, 'Contents', 'MacOS');
  let names = [];
  try {
    names = fs.readdirSync(macOs).sort();
  } catch {
    return null;
  }
  for (const name of names) {
    const candidate = path.join(macOs, name);
    if (isFile(candidate)) return candidate;
  }
  return null;
}

/** Expand a leading `~` the way a shell would. */
export function expandUser(value) {
  const text = String(value || '');
  if (text === '~') return os.homedir();
  if (text.startsWith('~/') || text.startsWith('~\\')) {
    return path.join(os.homedir(), text.slice(2));
  }
  return text;
}

export { isFile, isDirectory };
