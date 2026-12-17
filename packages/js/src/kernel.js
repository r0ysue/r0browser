/**
 * Which kernel this launcher starts.
 *
 * The installed kernels are scanned the way the desktop client scans them, so a
 * kernel the manager installed is found without any further configuration. This
 * lookup is read-only. A launch can request installation through the CLI.
 */

import fs from 'node:fs';
import path from 'node:path';

import { KernelNotFoundError } from './errors.js';
import {
  DATA,
  KERNEL_INSTALL_ROOT,
  KERNEL_PLATFORM_ID,
  ROAMING_DATA,
  expandUser,
  isFile,
  kernelExecutablePath,
} from './paths.js';

export const VERSION_RE = /^\d+\.\d+\.\d+\.\d+$/;

function versionKey(value) {
  const parts = String(value).split('.');
  const numbers = [];
  for (const part of parts) {
    const parsed = Number.parseInt(part, 10);
    numbers.push(Number.isNaN(parsed) ? 0 : parsed);
  }
  return numbers;
}

function compareVersions(left, right) {
  const a = versionKey(left);
  const b = versionKey(right);
  const length = Math.max(a.length, b.length);
  for (let index = 0; index < length; index += 1) {
    const difference = (b[index] || 0) - (a[index] || 0);
    if (difference !== 0) return difference;
  }
  return 0;
}

function directories(parent) {
  try {
    return fs
      .readdirSync(parent, { withFileTypes: true })
      .filter((entry) => entry.isDirectory())
      .map((entry) => entry.name)
      .sort();
  } catch {
    return [];
  }
}

// Use the archive hash for binding when available, '' for legacy installs.
// Never follow links out of a version directory during automatic selection.
function kernelArchive(directory, executable, canonical) {
  if (path.relative(canonical, fs.realpathSync.native(executable)) !== '') return null;
  const stat = fs.statSync(executable);
  if (!stat.isFile() || !stat.size) return null;
  const marker = path.join(directory, '.r0-kernel.json');
  const record = fs.lstatSync(marker, { throwIfNoEntry: false });
  if (!record) return '';
  if (!record.isFile()) return null;
  const manifest = JSON.parse(fs.readFileSync(marker, 'utf8'));
  const relative = path.relative(directory, executable).split(path.sep).join('/');
  if (manifest?.version !== path.basename(directory) || manifest.files?.[relative] !== stat.size) {
    return null;
  }
  return manifest.sha256 === undefined ? '' : manifest.sha256.toLowerCase();
}

function scan(root, archives) {
  const found = [];
  let canonicalRoot;
  try {
    canonicalRoot = fs.realpathSync.native(root);
  } catch {
    return found;
  }
  for (const channel of directories(root)) {
    if (!channel.startsWith('chrome_')) continue;
    for (const entry of directories(path.join(root, channel))) {
      if (!VERSION_RE.test(entry) || channel !== 'chrome_' + entry.split('.')[0]) continue;
      try {
        const directory = path.join(root, channel, entry);
        const executable = kernelExecutablePath(directory);
        const canonical = path.join(canonicalRoot, path.relative(root, executable));
        const digest = kernelArchive(directory, executable, canonical);
        if (digest === null) continue;
        found.push({ version: entry, executable });
        archives?.set(entry, digest);
      } catch {
        continue;
      }
    }
  }
  return found;
}

/** Return `{ version, executable }` of every kernel installed under `root`. */
export function installedKernels(root = KERNEL_INSTALL_ROOT) {
  return scan(root);
}

function managerDefault(installed, archives) {
  try {
    const index = JSON.parse(fs.readFileSync(path.join(DATA, 'kernels', 'index.json'), 'utf8'));
    const version = index.current_version;
    const candidate = installed.find((entry) => entry.version === version);
    const item = index.installed?.[version];
    if (!candidate || !item || typeof item !== 'object' || Array.isArray(item) || item.external) {
      return null;
    }
    if (item.version !== undefined && item.version !== version) return null;
    if (item.platform !== undefined && item.platform !== KERNEL_PLATFORM_ID) return null;
    // Only select a locally discovered executable. Index paths are never launched.
    const relative = path.relative(KERNEL_INSTALL_ROOT, candidate.executable).split(path.sep).join('/');
    if (item.path !== undefined && item.path.replaceAll('\\', '/') !== relative) {
      return null;
    }
    const digest = item.sha256 === undefined ? '' : item.sha256.toLowerCase();
    const local = archives.get(version);
    if (digest && local && digest !== local) return null;
    if (KERNEL_INSTALL_ROOT !== path.join(DATA, 'cwd_global') &&
        DATA === path.join(ROAMING_DATA, 'r0browser')) {
      if (!/^[a-f0-9]{64}$/.test(local) || digest !== local) return null;
    }
    return candidate;
  } catch {
    return null;
  }
}

/** Return the directory names above a path, nearest first. */
function parents(candidate) {
  const names = [];
  let current = path.dirname(candidate);
  for (;;) {
    names.push(current);
    const above = path.dirname(current);
    if (above === current) break;
    current = above;
  }
  return names;
}

/**
 * Return `{ executable, version }` of the kernel this launcher will start.
 *
 * Explicit path or version, then Manager's active kernel, then newest installed.
 */
export function resolveKernel({ kernel = null, version = null } = {}) {
  if (kernel) {
    const executable = path.resolve(expandUser(kernel));
    if (!isFile(executable)) {
      throw new KernelNotFoundError(`指定的内核不存在：${executable}`);
    }
    let found = version || '';
    if (!found) {
      for (const parent of parents(executable)) {
        const name = path.basename(parent);
        if (VERSION_RE.test(name)) {
          found = name;
          break;
        }
      }
    }
    return { executable, version: found };
  }

  const archives = new Map();
  let installed = scan(KERNEL_INSTALL_ROOT, archives);
  if (version) installed = installed.filter((item) => item.version === version);
  if (!installed.length) {
    throw new KernelNotFoundError(
      `没有找到已安装的内核（${KERNEL_INSTALL_ROOT}）。` +
        '请先在 R0Browser 管理器里安装内核，或传入 kernel=<内核可执行文件路径>。' +
        '也可运行 r0browser install。'
    );
  }
  if (!version) {
    const preferred = managerDefault(installed, archives);
    if (preferred) return preferred;
  }
  installed.sort((left, right) => compareVersions(left.version, right.version));
  return installed[0];
}
