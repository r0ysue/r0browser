// One Windows installer owns verification, locking and kernel manifests across SDKs.
import { execFile } from 'node:child_process';
import { createHash } from 'node:crypto';
import { promises as fs, readFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { promisify } from 'node:util';
import { setTimeout as delay } from 'node:timers/promises';
import { KernelNotFoundError } from './errors.js';
import { globalRegion, isFile } from './paths.js';

const execute = promisify(execFile);
const pin = JSON.parse(readFileSync(new URL('./windows-runtime.json', import.meta.url)));
const limit = 128 * 1024 * 1024;

function archiveUrl() {
  const base = process.env.R0_CLI_BASE_URL || (globalRegion()
    ? 'https://download.r0browser.dev/cli-packages/'
    : 'https://www.r0browser.com/cli-packages/');
  const url = new URL(base);
  const local = url.protocol === 'http:' && ['127.0.0.1', '[::1]', 'localhost'].includes(url.hostname);
  if ((!local && url.protocol !== 'https:') || url.username || url.password || url.search || url.hash) {
    throw new Error('R0_CLI_BASE_URL must be an HTTPS directory or local HTTP directory.');
  }
  return new URL(pin.file, url.href.replace(/\/?$/, '/')).href;
}

// Check the launcher, Python runtime and native entry points before reuse.
// Never resolve a similarly named Manager executable through PATH.
async function matchesRuntime(directory) {
  for (const [file, expected] of Object.entries(pin.checks)) {
    try {
      const bytes = await fs.readFile(path.join(directory, file));
      if (createHash('sha256').update(bytes).digest('hex') !== expected) return false;
    } catch (error) {
      if (['ENOENT', 'ENOTDIR', 'EISDIR'].includes(error.code)) return false;
      throw error;
    }
  }
  return true;
}

async function getArchive() {
  if (process.env.R0_CLI_ARCHIVE) return fs.readFile(process.env.R0_CLI_ARCHIVE);
  const response = await fetch(archiveUrl(), {
    redirect: 'error', signal: AbortSignal.timeout(180000),
  });
  if (!response.ok) throw new Error('CLI download failed: HTTP ' + response.status);
  const chunks = [];
  let size = 0;
  for await (const chunk of response.body) {
    size += chunk.length;
    if (size > limit) throw new Error('CLI archive exceeds the size limit');
    chunks.push(chunk);
  }
  return Buffer.concat(chunks);
}

export async function cliPath() {
  const explicit = process.env.R0_CLI;
  if (explicit) {
    if (!path.isAbsolute(explicit) || !isFile(explicit)) {
      throw new Error('Set R0_CLI to the absolute path of the CLI executable.');
    }
    return explicit;
  }
  if (process.platform !== 'win32' || process.arch !== 'x64') {
    throw new Error('Run r0browser install first or set R0_CLI to the CLI executable.');
  }
  const local = process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local');
  const installed = path.join(local, 'Programs', 'R0Browser CLI');
  if (await matchesRuntime(installed)) return path.join(installed, 'r0browser.exe');
  const root = path.join(local, 'R0Browser', 'cli');
  // Match .NET and leave room for native DLL names on MAX_PATH systems.
  const destination = path.join(root, pin.sha256.slice(0, 32));
  const executable = path.join(destination, 'r0browser.exe');
  if (await matchesRuntime(destination)) return executable;

  const bytes = await getArchive();
  if (createHash('sha256').update(bytes).digest('hex') !== pin.sha256) {
    throw new Error('Windows CLI SHA-256 mismatch. Check the download or upgrade the SDK.');
  }
  await fs.mkdir(root, { recursive: true });
  const staging = await fs.mkdtemp(path.join(root, 'install-'));
  try {
    const archive = path.join(staging, 'cli.zip');
    const payload = path.join(staging, 'payload');
    await fs.mkdir(payload);
    await fs.writeFile(archive, bytes);
    const tar = path.join(process.env.SystemRoot, 'System32', 'tar.exe');
    await execute(tar, ['-xf', archive, '-C', payload], { windowsHide: true });
    if (!await matchesRuntime(payload)) throw new Error('Incomplete Windows CLI');
    // Windows can briefly hold a newly extracted file open.
    for (let attempt = 0; ; attempt++) {
      try {
        // Replace a damaged SDK cache only after verifying the new payload.
        try {
          await fs.stat(destination);
          if (await matchesRuntime(destination)) break;
          await fs.rename(destination, path.join(staging, 'old'));
        } catch (error) {
          if (error.code !== 'ENOENT') throw error;
        }
        await fs.rename(payload, destination);
        break;
      } catch (error) {
        if (await matchesRuntime(destination)) break; // a concurrent install won
        if (attempt >= 10 || !['EPERM', 'EBUSY', 'EACCES', 'EEXIST', 'ENOTEMPTY'].includes(error.code)) throw error;
        await delay(100 * (attempt + 1));
      }
    }
  } finally {
    await fs.rm(staging, { recursive: true, force: true, maxRetries: 5 });
  }
  return executable;
}

export async function installKernel(version) {
  const args = ['--json', 'install', '--no-activate'];
  if (version) args.push('--version', version);
  try {
    const region = globalRegion() ? 'global' : 'cn';
    const cli = await cliPath();
    const { stdout } = await execute(cli, args, {
      windowsHide: true, timeout: 1900000, env: { ...process.env, R0_REGION: region },
    });
    if (JSON.parse(stdout).status !== 'completed') throw new Error('Installation did not finish');
  } catch (error) {
    throw new KernelNotFoundError('Kernel installation failed. ' + (error.stderr || error.message));
  }
}
