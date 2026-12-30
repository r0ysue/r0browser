import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';

import {
  FingerprintError,
  alignVoiceLanguage,
  buildFingerprintConfig,
  defaultFingerprintPlatform,
  fingerprintInPlace,
  fingerprintMarkers,
  fingerprintModulesFromPolicy,
  fingerprintPolicy,
  loadFingerprintFile,
  resolveFingerprint,
  templatePolicy,
  writeProfileLanguage,
} from '../src/index.js';
import { cloudSampledPlatform } from '../src/fingerprint.js';

const MODULES = {
  canvas_fp: { enabled: true },
  webgl_fp: { enabled: true },
  gpu_fp: { enabled: true },
  audio_fp: { enabled: true },
  useragent_fp: {
    enabled: true,
    user_agent:
      'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/154.0.0.0 Safari/537.36',
  },
  screen_fp: { enabled: true },
  webgpu_fp: { enabled: true },
  timezone_fp: { enabled: true, timezone: 'Asia/Shanghai' },
  voices_fp: {
    voices: [
      { name: 'English', lang: 'en-US', default: true },
      { name: 'Deutsch', lang: 'de-DE', default: false },
    ],
  },
};

const TEMPLATE = {
  platform: 'linux',
  timezone: { mode: 'manual', value: 'Europe/Berlin' },
  languages: { mode: 'manual', value: ['de-DE', 'de'] },
};

test('a full set of modules is not a template snapshot', () => {
  assert.equal(fingerprintPolicy(MODULES), null);
  assert.equal(fingerprintPolicy(TEMPLATE), TEMPLATE);
  assert.equal(fingerprintPolicy({ canvas_fp: {} }), null);
  assert.equal(fingerprintPolicy('nope'), null);
  assert.equal(fingerprintPolicy({}), null);
});

test('a template snapshot becomes the modules the kernel reads', () => {
  assert.deepEqual(fingerprintModulesFromPolicy(TEMPLATE), {
    timezone_fp: { enabled: true, timezone: 'Europe/Berlin' },
    language_fp: {
      enabled: true,
      languages: ['de-DE', 'de'],
      accept_language: 'de-DE,de',
    },
  });
  assert.deepEqual(fingerprintModulesFromPolicy({ platform: 'linux' }), {});
  assert.deepEqual(fingerprintModulesFromPolicy(null), {});
});

test('the default voice speaks the language of the browser', () => {
  const fingerprint = JSON.parse(JSON.stringify(MODULES));
  alignVoiceLanguage(fingerprint, ['de-DE', 'de']);
  assert.equal(fingerprint.voices_fp.voices[0].default, false);
  assert.equal(fingerprint.voices_fp.voices[1].default, true);
});

test('English launches normalize only paired Mac labels on a copy of the snapshot', () => {
  const raw = {
    language_fp: { languages: ['zh-CN', 'en-US'] },
    platform_fp: { platform: 'MacIntel' },
    voices_fp: {
      voices: [
        { name: 'Flo (英语（美国）)', lang: 'en-US', localService: true },
        { name: 'Flo (English (United States))', lang: 'en-US' },
        { name: 'Eddy (日语（日本）)', lang: 'ja-JP' },
        { name: '婷婷', lang: 'zh-CN', default: true },
        { name: 'Google 日本語', lang: 'ja-JP' },
        'Samantha',
      ],
    },
  };
  const config = buildFingerprintConfig(raw, { language: 'EN-us,en,zh-CN' });
  assert.deepEqual(config.voices_fp.voices, [
    { name: 'Flo (English (United States))', lang: 'en-US', localService: true, default: true },
    { name: 'Eddy (Japanese (Japan))', lang: 'ja-JP', default: false },
    { name: '婷婷', lang: 'zh-CN', default: false },
    { name: 'Google 日本語', lang: 'ja-JP', default: false },
    'Samantha',
  ]);
  assert.deepEqual(buildFingerprintConfig(config), config);
  assert.equal(raw.voices_fp.voices.length, 6);
  assert.equal(raw.voices_fp.voices[0].name, 'Flo (英语（美国）)');
  assert.deepEqual(buildFingerprintConfig(raw).voices_fp, raw.voices_fp);
  raw.platform_fp.platform = 'Win32';
  assert.deepEqual(buildFingerprintConfig(raw, { language: 'en' }).voices_fp, raw.voices_fp);
});

test('a saved English locale keeps the default when the second alias was selected', () => {
  const raw = {
    language_fp: { languages: ['en-GB'] },
    voices_fp: {
      voices: [
        { name: 'Fred', lang: 'en-GB', default: false },
        { name: 'Flo (English (United States))', lang: 'en-US' },
        { name: 'Flo (英语（美国）)', lang: 'en-US', default: true },
      ],
    },
  };
  assert.deepEqual(buildFingerprintConfig(raw).voices_fp.voices, [
    { name: 'Fred', lang: 'en-GB', default: false },
    { name: 'Flo (English (United States))', lang: 'en-US', default: true },
  ]);
  assert.deepEqual(buildFingerprintConfig(raw, { language: 'fr-FR,en' }).voices_fp, raw.voices_fp);
});

test('a language without a region matches no voice that carries one', () => {
  // The desktop client compares the whole language of a voice with the wanted
  // language, so `de` finds no voice named `de-DE`. The port keeps that.
  const fingerprint = JSON.parse(JSON.stringify(MODULES));
  alignVoiceLanguage(fingerprint, ['de']);
  assert.equal(fingerprint.voices_fp.voices[0].default, true);
  assert.equal(fingerprint.voices_fp.voices[1].default, false);
});

test('an unknown language leaves the voices alone', () => {
  const fingerprint = JSON.parse(JSON.stringify(MODULES));
  alignVoiceLanguage(fingerprint, ['ja-JP']);
  assert.equal(fingerprint.voices_fp.voices[0].default, true);
  assert.equal(fingerprint.voices_fp.voices[1].default, false);
});

test('the local settings reach the kernel as modules', () => {
  const config = buildFingerprintConfig(MODULES, {
    timezone: 'Europe/Berlin',
    language: 'de-DE,de',
    geo: { latitude: 52.52, longitude: 13.4, ip: '203.0.113.7' },
    cookies: [{ name: 'a', value: 'b' }],
  });
  assert.equal(config.cdp_fp.enabled, true);
  assert.equal(config.timezone_fp.timezone, 'Europe/Berlin');
  assert.deepEqual(config.language_fp.languages, ['de-DE', 'de']);
  assert.equal(config.language_fp.accept_language, 'de-DE,de');
  assert.equal(config.voices_fp.voices[1].default, true);
  assert.deepEqual(config.geolocation_fp, {
    enabled: true,
    mode: 'custom',
    latitude: 52.52,
    longitude: 13.4,
    accuracy: 50,
  });
  assert.deepEqual(config.cookie_fp, { enabled: true, cookies: [{ name: 'a', value: 'b' }] });
  assert.deepEqual(config.webrtc_fp, { enabled: true, mode: 'mask', ip: '203.0.113.7' });
  // The configuration that was handed in is left alone.
  assert.equal(MODULES.timezone_fp.timezone, 'Asia/Shanghai');
});

test('the cdp switch, the cookies and the webrtc answer follow the caller', () => {
  const config = buildFingerprintConfig(MODULES, {
    cdpAntiDetection: false,
    webrtc: 'hide',
    cookies: [],
  });
  assert.equal(config.cdp_fp.enabled, false);
  assert.equal(config.cookie_fp, undefined);
  assert.deepEqual(config.webrtc_fp, { enabled: true, mode: 'block', ip: '' });
});

test('a template snapshot gains its modules and keeps its own values', () => {
  const config = buildFingerprintConfig(TEMPLATE, { language: 'de-DE,de' });
  assert.equal(config.platform, 'linux');
  assert.equal(config.timezone_fp.timezone, 'Europe/Berlin');
  assert.deepEqual(config.language_fp.languages, ['de-DE', 'de']);
});

test('a time zone is only written over a module that exists', () => {
  const config = buildFingerprintConfig({ canvas_fp: {} }, { timezone: 'Europe/Berlin' });
  assert.equal(config.timezone_fp, undefined);
});

test('the markers of a page that has to show the fingerprint', () => {
  const wanted = fingerprintMarkers({
    timezone: 'Europe/Berlin',
    language: 'de-DE,de',
    fingerprint: MODULES,
  });
  assert.equal(wanted.language, 'de-DE');
  assert.equal(wanted.timezone, 'Europe/Berlin');
  assert.equal(wanted.modules, true);
  // A sampled configuration carries `useragent_fp`, which describes the user
  // agent in brands and versions instead of a string, so no user agent is
  // asked for. The kernel is checked by the headless name instead.
  assert.equal(wanted.user_agent, undefined);

  const withString = fingerprintMarkers({
    fingerprint: { ...MODULES, user_agent_fp: { user_agent: 'Mozilla/5.0 Chrome/154.0.0.0' } },
  });
  assert.equal(withString.user_agent, 'Mozilla/5.0 Chrome/154.0.0.0');

  const snapshot = fingerprintMarkers({ fingerprint: TEMPLATE });
  assert.equal(snapshot.modules, false);
  assert.equal(snapshot.user_agent, undefined);
});

test('a page shows the fingerprint only when every marker holds', () => {
  const wanted = fingerprintMarkers({
    timezone: 'Europe/Berlin',
    language: 'de-DE,de',
    fingerprint: MODULES,
  });
  const good = {
    language: 'de-DE',
    timezone: 'Europe/Berlin',
    user_agent: MODULES.useragent_fp.user_agent,
  };
  assert.equal(fingerprintInPlace(wanted, good), true);
  assert.equal(fingerprintInPlace(wanted, null), false);
  assert.equal(fingerprintInPlace(wanted, { ...good, timezone: 'Asia/Shanghai' }), false);
  assert.equal(fingerprintInPlace(wanted, { ...good, language: 'en-US' }), false);
  assert.equal(fingerprintInPlace(wanted, { ...good, user_agent: 'HeadlessChrome/154' }), false);
  // A language that starts with the wanted one is the same language.
  assert.equal(fingerprintInPlace(wanted, { ...good, language: 'de' }), true);
});

test('a headless user agent is refused only for a set of modules', () => {
  const wanted = fingerprintMarkers({ fingerprint: TEMPLATE });
  assert.equal(fingerprintInPlace(wanted, { user_agent: 'HeadlessChrome/154' }), true);
});

test('a configuration comes from the argument, the file or the environment', async () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'r0-fp-'));
  const file = path.join(directory, 'fingerprint.json');
  fs.writeFileSync(file, JSON.stringify(MODULES), 'utf8');

  assert.deepEqual(await resolveFingerprint({ fingerprint: MODULES }), {
    raw: MODULES,
    source: 'argument',
  });
  assert.deepEqual(await resolveFingerprint({ fingerprint: file }), {
    raw: MODULES,
    source: `file:${file}`,
  });

  process.env.R0BROWSER_FINGERPRINT_CONFIG = file;
  try {
    const fromEnv = await resolveFingerprint({});
    assert.equal(fromEnv.source, 'env:R0BROWSER_FINGERPRINT_CONFIG');
    assert.deepEqual(fromEnv.raw, MODULES);
  } finally {
    delete process.env.R0BROWSER_FINGERPRINT_CONFIG;
  }

  await assert.rejects(() => resolveFingerprint({ fingerprint: path.join(directory, 'no.json') }), {
    name: 'FingerprintError',
  });
  fs.rmSync(directory, { recursive: true, force: true });
});

test('a platform without a generator takes the snapshot of its own template', async () => {
  const { raw, source } = await resolveFingerprint({
    platform: 'linux',
    timezone: 'Europe/Berlin',
    language: 'de-DE,de',
    seed: 'abc',
  });
  assert.equal(source, 'template:linux');
  assert.deepEqual(raw, {
    platform: 'linux',
    timezone: { mode: 'manual', value: 'Europe/Berlin' },
    languages: { mode: 'manual', value: ['de-DE', 'de'] },
    seed: 'abc',
  });
});

test('a sampled fingerprint needs a session', async () => {
  await assert.rejects(() => resolveFingerprint({ platform: 'windows' }), {
    name: 'FingerprintError',
    message: /cloudLogin/,
  });
  await assert.rejects(() => resolveFingerprint({ platform: 'windows', cloud: false }), {
    name: 'FingerprintError',
  });
  await assert.rejects(() => resolveFingerprint({ platform: 'plan9' }), {
    name: 'FingerprintError',
  });
});

test('a sampled fingerprint is taken from the account', async () => {
  const calls = [];
  const account = {
    async fingerprintPreview(config) {
      calls.push(config);
      return {
        fingerprint_generator_version: 'chromium-fingerprint-sampled-v2',
        fingerprint_config: MODULES,
      };
    },
  };
  const { raw, source } = await resolveFingerprint({
    platform: 'windows',
    timezone: 'Europe/Berlin',
    language: 'de-DE,de',
    seed: 'seed-1',
    kernelVersion: '154.0.8033.0',
    account,
  });
  assert.equal(source, 'cloud:chromium-fingerprint-sampled-v2');
  assert.deepEqual(raw, MODULES);
  assert.deepEqual(calls, [
    {
      platform: 'windows',
      kernel_version: '154.0.8033.0',
      fingerprint: 'seed-1',
      timezone: 'Europe/Berlin',
      language: 'de-DE,de',
    },
  ]);
});

test('the default platform is the one the cloud can sample', () => {
  assert.equal(['windows', 'macos'].includes(defaultFingerprintPlatform()), true);
  assert.equal(defaultFingerprintPlatform('win32'), 'windows');
  assert.equal(defaultFingerprintPlatform('darwin'), 'macos');
  assert.equal(defaultFingerprintPlatform('linux'), 'macos');
  assert.equal(cloudSampledPlatform('macos', 'linux', 'x64'), 'macos-arm64');
  assert.equal(cloudSampledPlatform('macos', 'darwin', 'arm64'), 'macos-arm64');
  assert.equal(cloudSampledPlatform('macos', 'darwin', 'x64'), 'macos-intel');
  assert.equal(cloudSampledPlatform('windows', 'win32', 'x64'), 'windows');
  assert.equal(cloudSampledPlatform('macos-intel', 'linux', 'x64'), 'macos-intel');
});

test('the language of the environment is written into the profile', () => {
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'r0-profile-'));
  const written = writeProfileLanguage(profile, 'de-DE,de');
  assert.equal(written, path.join(profile, 'Default', 'Preferences'));
  const settings = JSON.parse(fs.readFileSync(written, 'utf8'));
  assert.deepEqual(settings.intl, {
    accept_languages: 'de-DE,de',
    selected_languages: 'de-DE,de',
  });
  assert.equal(writeProfileLanguage(profile, ''), null);
  fs.rmSync(profile, { recursive: true, force: true });
});

test('an existing profile keeps its other settings', () => {
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'r0-profile-'));
  const file = path.join(profile, 'Default', 'Preferences');
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, JSON.stringify({ intl: { other: 1 }, keep: true }), 'utf8');
  writeProfileLanguage(profile, 'fr-FR');
  const settings = JSON.parse(fs.readFileSync(file, 'utf8'));
  assert.equal(settings.keep, true);
  assert.equal(settings.intl.other, 1);
  assert.equal(settings.intl.accept_languages, 'fr-FR');
  fs.rmSync(profile, { recursive: true, force: true });
});

test('a fingerprint file has to be an object', () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'r0-fp-'));
  const file = path.join(directory, 'list.json');
  fs.writeFileSync(file, '[1, 2]', 'utf8');
  assert.throws(() => loadFingerprintFile(file), FingerprintError);
  fs.rmSync(directory, { recursive: true, force: true });
});

test('a template snapshot keeps the seed only when one is given', () => {
  assert.equal(templatePolicy('linux', '', [], 'seed').seed, 'seed');
  assert.equal(templatePolicy('linux', '', [], '').seed, undefined);
  assert.equal(templatePolicy('linux', '', [], '').timezone.value, 'Asia/Shanghai');
});
