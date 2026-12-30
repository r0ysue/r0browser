/**
 * The fingerprint configuration the kernel reads.
 *
 * This is the same post-processing the desktop client does before every launch:
 * the time zone, the languages, the position, the cookies, the WebRTC answer and
 * the CDP switch of the environment have to reach the kernel as modules,
 * because that is where it looks for them.
 */

import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { ENV_FINGERPRINT, ENV_PLATFORM } from './constants.js';
import { FingerprintError } from './errors.js';

/**
 * The modules a fingerprint has to carry before the kernel reads it as a set of
 * modules instead of a template snapshot.
 */
export const FINGERPRINT_CORE_MODULES = new Set([
  'canvas_fp',
  'webgl_fp',
  'gpu_fp',
  'audio_fp',
  'useragent_fp',
  'screen_fp',
  'webgpu_fp',
]);

/** The sampled generator of the service builds desktop fingerprints only. */
export const SAMPLED_PLATFORMS = ['windows', 'macos', 'macos-arm64', 'macos-intel'];
export const FINGERPRINT_PLATFORMS = ['windows', 'macos', 'macos-arm64', 'macos-intel', 'linux', 'android'];
export const WEBRTC_MODES = ['proxy', 'hide'];

export function isPlainObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function splitLanguages(value) {
  return String(value || '')
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean);
}

/** Return the template snapshot of a configuration, if it is one. */
export function fingerprintPolicy(value) {
  if (!isPlainObject(value)) return null;
  for (const name of FINGERPRINT_CORE_MODULES) {
    if (!(name in value)) return value.platform ? value : null;
  }
  return null;
}

/** Turn a template snapshot into the modules the kernel reads. */
export function fingerprintModulesFromPolicy(policy) {
  if (!isPlainObject(policy)) return {};
  const modules = {};
  const timezone = policy.timezone;
  if (isPlainObject(timezone) && timezone.value) {
    modules.timezone_fp = { enabled: true, timezone: String(timezone.value) };
  }
  const languages = policy.languages;
  if (isPlainObject(languages) && Array.isArray(languages.value)) {
    const values = languages.value.map((item) => String(item).trim()).filter(Boolean);
    if (values.length) {
      modules.language_fp = {
        enabled: true,
        languages: values,
        accept_language: values.join(','),
      };
    }
  }
  return modules;
}

// The .NET SDK embeds the same catalog of paired display suffixes.
const macosVoiceLabels = new Map(
  Object.entries(
    JSON.parse(fs.readFileSync(new URL('./macos-voice-labels.json', import.meta.url), 'utf8'))
  )
);

function englishVoiceNames(fingerprint, items) {
  const platform = fingerprint.platform_fp?.platform;
  if (platform && platform !== 'MacIntel') return;
  const seen = new Map();
  const result = [];
  for (const voice of items) {
    const lang = String(voice?.lang || '').trim().toLowerCase();
    const labels = macosVoiceLabels.get(lang);
    const name = voice?.name;
    if (!labels || typeof name !== 'string' || !labels.some((label) => name.endsWith(label))) {
      result.push(voice);
      continue;
    }
    const [chinese, english] = labels;
    if (name.endsWith(chinese)) voice.name = name.slice(0, -chinese.length) + english;
    const key = lang + '\0' + voice.name;
    if (seen.has(key)) {
      if (voice.default === true) seen.get(key).default = true;
      continue;
    }
    seen.set(key, voice);
    result.push(voice);
  }
  if (result.length !== items.length) items.splice(0, items.length, ...result);
}

/** Localize the launch copy and apply the existing default selection for explicit languages. */
export function alignVoiceLanguage(fingerprint, languages) {
  const voices = fingerprint.voices_fp;
  if (!isPlainObject(voices)) return;
  const items = voices.voices;
  if (!Array.isArray(items) || !items.length) return;
  const wanted = languages.map((value) => String(value).trim().toLowerCase()).filter(Boolean);
  const saved = fingerprint.language_fp?.languages;
  const primary = wanted[0] || (Array.isArray(saved) ? saved[0] : '');
  if (/^en(?:-|$)/i.test(String(primary).trim())) englishVoiceNames(fingerprint, items);
  if (!wanted.length) return;
  let chosen = null;
  for (const voice of items) {
    if (isPlainObject(voice) && String(voice.lang || '').trim().toLowerCase() === wanted[0]) {
      chosen = voice;
      break;
    }
  }
  if (chosen === null) {
    for (const voice of items) {
      if (!isPlainObject(voice)) continue;
      const lang = String(voice.lang || '').trim().toLowerCase();
      if (lang && wanted.some((value) => lang === value.split('-')[0])) {
        chosen = voice;
        break;
      }
    }
  }
  if (chosen === null) return;
  for (const voice of items) {
    if (isPlainObject(voice)) voice.default = voice === chosen;
  }
}

/**
 * Return the configuration the kernel reads, with the local settings applied.
 */
export function buildFingerprintConfig(
  raw,
  {
    timezone = '',
    language = '',
    geo = null,
    webrtc = 'proxy',
    cdpAntiDetection = true,
    cookies = null,
  } = {}
) {
  if (!isPlainObject(raw)) throw new FingerprintError('指纹配置必须是对象');
  const fingerprint = clone(raw);
  if (fingerprintPolicy(fingerprint)) {
    Object.assign(fingerprint, fingerprintModulesFromPolicy(fingerprint));
  }

  let cdp = fingerprint.cdp_fp;
  if (!isPlainObject(cdp)) {
    cdp = {};
    fingerprint.cdp_fp = cdp;
  }
  cdp.enabled = Boolean(cdpAntiDetection);

  const wantedTimezone = String(timezone || '').trim();
  if (wantedTimezone && isPlainObject(fingerprint.timezone_fp)) {
    fingerprint.timezone_fp = {
      ...fingerprint.timezone_fp,
      enabled: true,
      timezone: wantedTimezone,
    };
  }

  const languages = splitLanguages(language);
  if (languages.length) {
    const module = isPlainObject(fingerprint.language_fp) ? fingerprint.language_fp : {};
    fingerprint.language_fp = {
      ...module,
      enabled: true,
      languages,
      accept_language: languages.join(','),
    };
  }
  alignVoiceLanguage(fingerprint, languages);

  if (isPlainObject(geo) && geo.latitude !== null && geo.latitude !== undefined) {
    fingerprint.geolocation_fp = {
      enabled: true,
      mode: 'custom',
      latitude: geo.latitude,
      longitude: geo.longitude,
      accuracy: geo.accuracy === undefined ? 50 : geo.accuracy,
    };
  }

  if (Array.isArray(cookies) && cookies.length) {
    fingerprint.cookie_fp = { enabled: true, cookies: [...cookies] };
  }

  const webrtcModule = isPlainObject(fingerprint.webrtc_fp) ? fingerprint.webrtc_fp : {};
  const exitIp = String((geo && geo.ip) || '').trim();
  const mode = String(webrtc || 'proxy').trim();
  if (mode === 'hide') {
    Object.assign(webrtcModule, { enabled: true, mode: 'block', ip: '' });
  } else if (exitIp) {
    Object.assign(webrtcModule, { enabled: true, mode: 'mask', ip: exitIp });
  } else {
    Object.assign(webrtcModule, { enabled: true, mode: 'block', ip: '' });
  }
  fingerprint.webrtc_fp = webrtcModule;
  return fingerprint;
}

/** Read a fingerprint configuration from a JSON file. */
export function loadFingerprintFile(file) {
  let value;
  try {
    value = JSON.parse(fs.readFileSync(file, 'utf8'));
  } catch (exc) {
    throw new FingerprintError(`无法读取指纹配置文件 ${file}：${exc.message}`);
  }
  if (!isPlainObject(value)) {
    throw new FingerprintError(`指纹配置文件 ${file} 不是对象`);
  }
  return value;
}

/** The snapshot the kernel derives a fingerprint from on platforms without a generator. */
export function templatePolicy(platform, timezone, languages, seed) {
  const policy = {
    platform,
    timezone: { mode: 'manual', value: timezone || 'Asia/Shanghai' },
    languages: { mode: 'manual', value: languages },
  };
  if (seed) policy.seed = seed;
  return policy;
}

/**
 * The platform a launch asks the cloud for when the caller names none.
 *
 * The service samples fingerprints for Windows and macOS only, and the kernel
 * reads modules and nothing else: it derives no fingerprint from a template
 * snapshot. Windows and macOS hosts use their own platform fingerprint; a Linux
 * host takes the sampled macOS fingerprint. Pass `platform: 'linux'` to get
 * what the manager gives a Linux environment.
 */
export function defaultFingerprintPlatform(hostPlatform = process.platform) {
  if (hostPlatform === 'win32') return 'windows';
  if (hostPlatform === 'darwin') return 'macos';
  return 'macos';
}

/**
 * Map generic `'macos'` to the architecture-specific platform expected by
 * `client/fingerprints/generate-v3` when no template ID is specified.
 */
export function cloudSampledPlatform(platform, hostPlatform = process.platform, arch = os.arch()) {
  if (platform !== 'macos') return platform;
  const normalizedArch = String(arch || '').toLowerCase();
  if (hostPlatform === 'darwin' && normalizedArch !== 'arm64' && normalizedArch !== 'aarch64') {
    return 'macos-intel';
  }
  return 'macos-arm64';
}

/**
 * Return `{ raw, source }` before the local post-processing.
 *
 * `fingerprint` may be an object or the path of a JSON file. When it is not
 * given, `R0BROWSER_FINGERPRINT_CONFIG` is read, and when that is empty too a
 * fingerprint is built: the cloud samples one for Windows and macOS, and the
 * other platforms take the snapshot of their own template.
 *
 * Unlike the Python launcher this one cannot read the account of the desktop
 * client (its tokens are protected by the Windows data protection API), so a
 * sampled fingerprint uses the launch key or an explicit cloud account.
 */
export async function resolveFingerprint({
  fingerprint = null,
  platform = null,
  timezone = '',
  language = '',
  seed = null,
  kernelVersion = '',
  cloud = true,
  account = null,
} = {}) {
  if (isPlainObject(fingerprint)) return { raw: clone(fingerprint), source: 'argument' };
  if (fingerprint) return { raw: loadFingerprintFile(fingerprint), source: `file:${fingerprint}` };
  const fromEnv = String(process.env[ENV_FINGERPRINT] || '').trim();
  if (fromEnv) {
    return { raw: loadFingerprintFile(fromEnv), source: `env:${ENV_FINGERPRINT}` };
  }

  let target = String(platform || process.env[ENV_PLATFORM] || '')
    .trim()
    .toLowerCase();
  if (!target) target = defaultFingerprintPlatform();
  if (!FINGERPRINT_PLATFORMS.includes(target)) {
    throw new FingerprintError(
      `platform 必须是 ${FINGERPRINT_PLATFORMS.join('、')} 之一，收到 ${JSON.stringify(target)}`
    );
  }

  const usedSeed = seed ? String(seed).trim() : crypto.randomBytes(12).toString('hex');
  const languages = splitLanguages(language);

  if (!SAMPLED_PLATFORMS.includes(target)) {
    return {
      raw: templatePolicy(target, timezone, languages, usedSeed),
      source: `template:${target}`,
    };
  }

  if (!cloud) {
    throw new FingerprintError(
      'Windows 与 macOS 的指纹由云端采样生成，已关闭云端（cloud: false）。' +
        `请传入 fingerprint=<指纹配置 JSON 路径或对象>，或设置 ${ENV_FINGERPRINT}。`
    );
  }
  if (!account) {
    throw new FingerprintError(
      '云端采样需要已登录的账号会话：请把 cloudLogin() 的返回值作为 account 传入，' +
        '或传入 fingerprint=<指纹配置 JSON 路径或对象>，或设置 ' +
        `${ENV_FINGERPRINT}。`
    );
  }
  let preview;
  try {
    preview = await account.fingerprintPreview({
      platform: cloudSampledPlatform(target),
      kernel_version: kernelVersion,
      fingerprint: usedSeed,
      timezone,
      language,
    });
  } catch (exc) {
    throw new FingerprintError(
      `云端未能生成指纹：${exc.message}。` +
        '请检查 R0_API_KEY 或登录账号的授权。' +
        `可改用 fingerprint=<指纹配置 JSON 路径或对象>，或设置 ${ENV_FINGERPRINT}。`
    );
  }
  const raw = isPlainObject(preview) ? preview.fingerprint_config : null;
  if (!isPlainObject(raw)) throw new FingerprintError('云端未返回有效的指纹配置');
  return { raw, source: `cloud:${preview.fingerprint_generator_version || 'sampled'}` };
}

/**
 * Write the language of the environment into the settings of the profile.
 *
 * The browser asks for the document of a page itself, before the kernel has a
 * say in it, so the language of the machine would go out with that request.
 */
export function writeProfileLanguage(profileDir, language) {
  const languages = splitLanguages(language);
  if (!languages.length) return null;
  const file = path.join(profileDir, 'Default', 'Preferences');
  let settings;
  try {
    settings = JSON.parse(fs.readFileSync(file, 'utf8'));
  } catch {
    settings = {};
  }
  if (!isPlainObject(settings)) settings = {};
  const section = isPlainObject(settings.intl) ? settings.intl : {};
  const value = languages.join(',');
  section.accept_languages = value;
  section.selected_languages = value;
  settings.intl = section;
  try {
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, JSON.stringify(settings, null, 2), 'utf8');
  } catch {
    return null;
  }
  return file;
}

/** The values a page has to show before the fingerprint counts as applied. */
export function fingerprintMarkers({ timezone = '', language = '', fingerprint = null } = {}) {
  const wanted = {};
  const languages = splitLanguages(language);
  if (languages.length) wanted.language = languages[0];
  const wantedTimezone = String(timezone || '').trim();
  if (wantedTimezone) wanted.timezone = wantedTimezone;
  const agent = isPlainObject(fingerprint) ? fingerprint.user_agent_fp : null;
  if (isPlainObject(agent) && String(agent.user_agent || '').trim()) {
    wanted.user_agent = String(agent.user_agent).trim();
  }
  // Only a full set of modules replaces the user agent of the machine. A
  // template snapshot does not: the kernel reads modules and nothing else, so
  // a snapshot leaves the browser looking like the machine it runs on.
  wanted.modules = isPlainObject(fingerprint) && fingerprintPolicy(fingerprint) === null;
  return wanted;
}

/**
 * Whether a page shows the fingerprint of the environment.
 *
 * A page that could not be read says nothing, so it is not a page of the
 * environment. A kernel that never loaded its modules answers with the headless
 * name of the browser, so that name is never accepted when the configuration
 * carries modules.
 */
export function fingerprintInPlace(wanted, seen) {
  if (!seen) return false;
  const agent = String(seen.user_agent || '');
  if (wanted.modules && agent.includes('HeadlessChrome')) return false;
  const language = String(wanted.language || '');
  if (language) {
    const actual = String(seen.language || '');
    if (!actual.toLowerCase().startsWith(language.split('-')[0].toLowerCase())) return false;
  }
  const timezone = String(wanted.timezone || '');
  if (timezone && String(seen.timezone || '') !== timezone) return false;
  const userAgent = String(wanted.user_agent || '');
  if (userAgent && agent !== userAgent) return false;
  return true;
}
