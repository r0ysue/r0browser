/**
 * Platform glue: the data roots, the kernel layout and the release catalogue
 * platform id. Every value here has to stay identical to the desktop client
 * (`manager/platform_compat.py`), because the same kernel installation and the
 * same release catalogue are used by both.
 */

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
/** Follow the installed Manager's region unless a script explicitly chooses one. */
export function globalRegion() {
  const region = (process.env.R0_REGION || '').trim().toLowerCase();
  if (region === 'global') return true;
  if (region === 'cn') return false;
  if (region) throw new Error('R0_REGION must be cn or global');
  try {
    return JSON.parse(fs.readFileSync(path.join(DATA, 'cloud-mode.json'), 'utf8')).mode === 'global';
  } catch (error) {
    if (error.code === 'ENOENT') return false;
    throw error;
  }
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
