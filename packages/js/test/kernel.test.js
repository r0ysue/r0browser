import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

const root = fs.mkdtempSync(path.join(os.tmpdir(), 'r0-kernels-'));
process.env.R0_BROWSER_KERNELS_DIR = root;
process.env.CLEARCOTE_MANAGER_DATA = path.join(root, 'data');

const { resolveKernel, installedKernels, VERSION_RE } = await import('../src/kernel.js');
const { DATA, KERNEL_PLATFORM_ID, kernelExecutableRelative } = await import('../src/paths.js');
const { KernelNotFoundError } = await import('../src/errors.js');

function install(channel, version) {
  const directory = path.join(root, channel, version);
  fs.mkdirSync(directory, { recursive: true });
  const executable = path.join(directory, kernelExecutableRelative());
  fs.mkdirSync(path.dirname(executable), { recursive: true });
  fs.writeFileSync(executable, 'kernel', 'utf8');
  return executable;
}

const older = install('chrome_153', '153.0.7000.0');
const newer = install('chrome_154', '154.0.8033.0');
const index = path.join(DATA, 'kernels', 'index.json');
function preferOlder(fields = {}) {
  const version = '153.0.7000.0';
  const entry = {
    version, platform: KERNEL_PLATFORM_ID, path: path.relative(root, older), external: false, ...fields,
  };
  fs.mkdirSync(path.dirname(index), { recursive: true });
  fs.writeFileSync(index, JSON.stringify({ current_version: version, installed: { [version]: entry } }));
}

install('chrome_154', 'not-a-version');
fs.mkdirSync(path.join(root, 'unrelated'), { recursive: true });

test('the installed kernels are found with their versions', () => {
  const found = installedKernels();
  assert.deepEqual(
    found.map((item) => item.version).sort(),
    ['153.0.7000.0', '154.0.8033.0']
  );
  assert.equal(found.find((item) => item.version === '154.0.8033.0').executable, newer);
});

test('the newest installed kernel is the one that is started', () => {
  assert.deepEqual(resolveKernel(), { version: '154.0.8033.0', executable: newer });
});

test('Manager preference is read-only, below an explicit path or version', (t) => {
  t.after(() => fs.rmSync(index, { force: true }));
  preferOlder();
  const before = fs.readFileSync(index, 'utf8');
  assert.equal(resolveKernel().executable, older);
  assert.equal(resolveKernel({ kernel: newer }).executable, newer);
  assert.equal(resolveKernel({ version: '154.0.8033.0' }).executable, newer);
  assert.throws(() => resolveKernel({ version: '151.0.0.0' }), KernelNotFoundError);
  assert.equal(fs.readFileSync(index, 'utf8'), before);
});

test('bad metadata never substitutes an executable or redirects the selection', (t) => {
  t.after(() => fs.rmSync(index, { force: true }));
  for (const fields of [
    { path: '../outside.exe' }, { path: newer }, { external: true },
    { platform: 'wrong-arch' }, { version: '154.0.8033.0' },
  ]) {
    preferOlder(fields);
    assert.equal(resolveKernel().executable, newer);
  }
  for (const content of ['{', 'null', '[]', '{"current_version":"153.0.7000.0"}']) {
    fs.writeFileSync(index, content);
    assert.equal(resolveKernel().executable, newer);
  }
});

test('mismatched archive, size or broken manifest cannot override the selection', (t) => {
  const marker = path.join(root, 'chrome_153', '153.0.7000.0', '.r0-kernel.json');
  t.after(() => {
    fs.rmSync(index, { force: true });
    fs.rmSync(marker, { force: true });
  });
  const sha256 = 'a'.repeat(64);
  const file = kernelExecutableRelative().split(path.sep).join('/');
  const info = { version: '153.0.7000.0', sha256, files: { [file]: 6 } };
  fs.writeFileSync(marker, JSON.stringify(info));
  preferOlder({ sha256: 'b'.repeat(64) });
  assert.equal(resolveKernel().executable, newer);
  preferOlder({ sha256 });
  assert.equal(resolveKernel().executable, older);
  info.files[file] = 9;
  for (const broken of [JSON.stringify(info), '{']) {
    fs.writeFileSync(marker, broken);
    assert.equal(resolveKernel().executable, newer);
    assert.throws(() => resolveKernel({ version: '153.0.7000.0' }), KernelNotFoundError);
  }
});

test('wrong channel and redirected directories are not automatically launched', () => {
  install('chrome_154', '199.0.0.0');
  const channel = path.join(root, 'chrome_198');
  const target = path.join(root, 'outside');
  install('outside', '198.0.0.0');
  fs.symlinkSync(target, channel, process.platform === 'win32' ? 'junction' : 'dir');
  assert.equal(resolveKernel().executable, newer);
});

test('a named version is the one that is started', () => {
  assert.deepEqual(resolveKernel({ version: '153.0.7000.0' }), {
    version: '153.0.7000.0',
    executable: older,
  });
  assert.throws(() => resolveKernel({ version: '152.0.0.0' }), KernelNotFoundError);
});

test('an explicit kernel wins and takes its version from its folder', () => {
  assert.deepEqual(resolveKernel({ kernel: older }), {
    version: '153.0.7000.0',
    executable: older,
  });
  assert.deepEqual(resolveKernel({ kernel: newer, version: '9.9.9.9' }), {
    version: '9.9.9.9',
    executable: newer,
  });
  assert.throws(() => resolveKernel({ kernel: path.join(root, 'missing', 'chrome') }), {
    name: 'KernelNotFoundError',
  });
});

test('a machine without that kernel is told where one comes from', () => {
  const empty = fs.mkdtempSync(path.join(os.tmpdir(), 'r0-empty-'));
  assert.deepEqual(installedKernels(empty), []);
  assert.throws(() => resolveKernel({ version: '1.2.3.4' }), /管理器/);
  fs.rmSync(empty, { recursive: true, force: true });
});

test('a version is four numbers', () => {
  assert.equal(VERSION_RE.test('154.0.8033.0'), true);
  assert.equal(VERSION_RE.test('154.0.8033'), false);
  assert.equal(VERSION_RE.test('154.0.8033.0.1'), false);
});

test('the scan survives a directory it cannot read', () => {
  assert.deepEqual(installedKernels(path.join(root, 'does-not-exist')), []);
});

test.after(() => {
  fs.rmSync(root, { recursive: true, force: true });
});
