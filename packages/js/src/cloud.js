/**
 * The R0 cloud account, without the desktop client.
 *
 * The same endpoints the desktop client uses are spoken here, so a machine that
 * never ran the manager (a server, a container) can sign in, take the default
 * API key and sample a fingerprint. The tokens never touch the account file of
 * the manager: this account keeps its own directory.
 */

import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { ENV_CLOUD_REQUIRED } from './constants.js';
import { CloudError } from './errors.js';
import { isPlainObject } from './fingerprint.js';
import { serviceOrigin, IS_LINUX, IS_MACOS, IS_WINDOWS, KERNEL_PLATFORM_ID } from './paths.js';

const DEVICE_NAMES = {
  windows: 'Windows PC',
  macos: 'Mac',
  linux: 'Linux PC',
};

export const DEVICE_NAME = DEVICE_NAMES[IS_WINDOWS ? 'windows' : IS_MACOS ? 'macos' : IS_LINUX ? 'linux' : ''] || 'Unknown Device';

function splitLanguages(value) {
  return String(value || '')
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean);
}

function deviceName() {
  const node = String(os.hostname() || '').slice(0, 100);
  return node || DEVICE_NAME;
}

// Publish a complete UUID in one operation. Python and .NET use the same file.
function sdkInstallationId(directory) {
  const file = path.join(directory, 'sdk-installation.id');
  if (!fs.existsSync(file)) {
    fs.mkdirSync(directory, { recursive: true });
    const id = crypto.randomUUID();
    const temp = path.join(directory, `sdk-installation.${id}.tmp`);
    fs.writeFileSync(temp, id, { flag: 'wx', mode: 0o600 });
    try {
      fs.linkSync(temp, file);
    } catch (error) {
      if (error.code !== 'EEXIST') throw error;
    } finally {
      fs.unlinkSync(temp);
    }
  }
  const value = fs.readFileSync(file, 'ascii').trim();
  if (!/^[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}$/i.test(value)) {
    throw new CloudError('无效的 SDK 设备标识');
  }
  return value;
}

export class CloudAccount {
  /**
   * @param {object} options
   * @param {string} options.dataDir directory this account keeps its file in
   * @param {boolean} [options.persistTokens] write the tokens to that file too
   * @param {string} [options.origin] override the service origin (tests)
   * @param {number} [options.timeoutMs] how long one request may take
   * @param {Function} [options.fetchImpl] the fetch implementation to use
   */
  constructor({
    dataDir,
    persistTokens = false,
    origin = null,
    timeoutMs = 10_000,
    fetchImpl = null,
  } = {}) {
    if (!dataDir) throw new CloudError('云端账号需要一个数据目录');
    this.persistTokens = Boolean(persistTokens);
    this.origins = {
      local: 'http://127.0.0.1:8088',
      cn: 'https://api.r0browser.com',
      global: 'https://api.r0browser.dev',
    };
    this.origin = serviceOrigin(origin);
    this.mode = this.origin === this.origins.global ? 'global' : 'cn';
    this.dataDir = this.mode === 'global' ? path.join(dataDir, 'international') : dataDir;
    this.path = path.join(this.dataDir, `cloud-account-${this.mode}.json`);
    this.required = String(process.env[ENV_CLOUD_REQUIRED] || 'true').toLowerCase() !== 'false';
    this.timeoutMs = timeoutMs;
    this.fetchImpl = fetchImpl || globalThis.fetch;
    if (typeof this.fetchImpl !== 'function') {
      throw new CloudError('本机没有可用的 fetch，请使用 Node 18 或更高版本');
    }
    this._tokens = null;
    const stored = this._read();
    if (this.persistTokens && isPlainObject(stored.tokens)) this._tokens = stored.tokens;
  }

  get tokens() {
    return this._tokens;
  }

  modeInfo() {
    return { mode: this.mode, origin: this.origin, switchable: false };
  }

  _read() {
    let data;
    try {
      const file = this.mode === 'cn' && !fs.existsSync(this.path)
        ? path.join(this.dataDir, 'cloud-account-online.json')
        : this.path;
      data = JSON.parse(fs.readFileSync(file, 'utf8'));
    } catch {
      data = {};
    }
    if (!isPlainObject(data)) data = {};
    if (!data.installation_id) data.installation_id = crypto.randomUUID();
    return data;
  }

  /** Return the account file of this machine. */
  load() {
    return this._read();
  }

  save(data) {
    const disk = { ...data };
    delete disk.tokens;
    delete disk.secret;
    if (this.persistTokens && this._tokens) disk.tokens = this._tokens;
    fs.mkdirSync(this.dataDir, { recursive: true });
    const temp = `${this.path}.tmp`;
    fs.writeFileSync(temp, JSON.stringify(disk), 'utf8');
    fs.renameSync(temp, this.path);
    if (!IS_WINDOWS) {
      try {
        fs.chmodSync(this.path, 0o600);
      } catch {
        // A file system without POSIX modes is not a reason to fail a launch.
      }
    }
  }

  async http(apiPath, body = null, token = null, userAgent = null) {
    const headers = { 'Content-Type': 'application/json', 'X-R0-Client': 'desktop' };
    if (userAgent) headers['User-Agent'] = String(userAgent).slice(0, 1000);
    if (token) headers.Authorization = `Bearer ${token}`;
    const sendsBody = body !== null && body !== undefined;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), this.timeoutMs);
    let response;
    try {
      response = await this.fetchImpl(`${this.origin}/api/v1/${apiPath}`, {
        redirect: 'error',
        method: sendsBody ? 'POST' : 'GET',
        headers,
        body: sendsBody ? JSON.stringify(body) : undefined,
        signal: controller.signal,
      });
    } catch {
      throw new CloudError('无法连接云端服务，请检查网络后重试');
    } finally {
      clearTimeout(timer);
    }
    if (!response.ok) {
      let message = '云端请求失败';
      try {
        const payload = await response.json();
        if (payload && payload.error) message = String(payload.error);
      } catch {
        // A failure without a body keeps the generic message.
      }
      throw new CloudError(message, response.status);
    }
    try {
      return await response.json();
    } catch {
      throw new CloudError('云端返回了无法解析的响应');
    }
  }

  /** Call an endpoint with the access token, refreshing it once on a 401. */
  async authenticated(apiPath, body = null) {
    const tokens = this._tokens;
    if (!tokens) throw new CloudError('请先登录云端账号');
    try {
      return await this.http(apiPath, body, tokens.access_token);
    } catch (exc) {
      if (exc.status !== 401) throw exc;
    }
    let fresh;
    try {
      fresh = await this.http('auth/refresh', { refresh_token: tokens.refresh_token });
    } catch (exc) {
      if (exc.status === 401) {
        this._tokens = null;
        const data = this.load();
        delete data.tokens;
        this.save(data);
      }
      throw exc;
    }
    this._tokens = fresh;
    this.save(this.load());
    return this.http(apiPath, body, fresh.access_token);
  }

  /** Sign in with an email and a password, and register this machine. */
  async login({ email = '', password = '' } = {}) {
    const data = this.load();
    // Persist the installation identity even when registration is rejected.
    this.save(data);
    const tokens = await this.http('auth/login', { email, password });
    let device;
    try {
      const account = await this.http('me', null, tokens.access_token);
      if (!account || !account.entitlement || !account.entitlement.active) {
        this._tokens = tokens;
        data.needs_device_registration = true;
        this.save(data);
        return this.info();
      }
      device = await this.http(
        'client/register',
        {
          installation_id: data.installation_id,
          name: deviceName(),
          platform: KERNEL_PLATFORM_ID,
        },
        tokens.access_token
      );
    } catch (exc) {
      try {
        await this.http('auth/logout', { refresh_token: tokens.refresh_token }, tokens.access_token);
      } catch {
        // The session is dropped either way.
      }
      throw exc;
    }
    data.needs_device_registration = false;
    this._tokens = device;
    this.save(data);
    return this.info();
  }

  /** Register this machine when the account still waits for a device. */
  async ensureDevice() {
    const data = this.load();
    if (!data.needs_device_registration) return;
    const device = await this.authenticated('client/register', {
      installation_id: data.installation_id,
      name: deviceName(),
      platform: KERNEL_PLATFORM_ID,
    });
    const fresh = this.load();
    fresh.needs_device_registration = false;
    this._tokens = device;
    this.save(fresh);
  }

  async info() {
    const signedIn = Boolean(this._tokens);
    const result = { signed_in: signedIn, required: this.required, ...this.modeInfo() };
    if (signedIn) {
      try {
        result.user = await this.authenticated('me');
      } catch (exc) {
        result.error = exc.message;
        result.signed_in = Boolean(this._tokens);
      }
    }
    return result;
  }

  /** The default API key of the account: what the kernel needs to load modules. */
  async browserApiKey() {
    if (!this.required) throw new CloudError('离线开发模式启动浏览器需设置 R0_API_KEY');
    await this.ensureDevice();
    const result = await this.authenticated('me/api-keys/default/reveal', {});
    const value = isPlainObject(result) ? String(result.api_key || '').trim() : '';
    if (!value) throw new CloudError('当前账号没有可用的默认 API Key');
    return value;
  }

  /** Whether the service may still start a browser for this account. */
  async checkLaunch() {
    if (!this.required) return;
    await this.ensureDevice();
    await this.authenticated('client/launch-check', {});
  }

  /**
   * Build a sampled fingerprint without reserving anything.
   *
   * The request carries no profile, so nothing is reserved and no room of the
   * account is used. The answer is the fingerprint a reservation would have
   * given for the same seed.
   */
  async fingerprintPreview(config = {}, apiKey = null) {
    if (!this.required) {
      throw new CloudError('离线开发模式不支持云端指纹采样，请传入 fingerprint=<指纹配置>');
    }
    let access;
    if (apiKey) {
      const grant = await this.http('auth/cli/key-exchange', {
        api_key: apiKey,
        installation_id: sdkInstallationId(this.dataDir),
        name: deviceName(),
        platform: KERNEL_PLATFORM_ID,
      });
      if (grant?.scope !== 'browser' || !grant.access_token) {
        throw new CloudError('云端未返回有效的浏览器授权');
      }
      access = grant.access_token;
      const seats = await this.http('me/entitlement', null, access);
      if (seats?.total_instances > 0 && seats.active_connections >= seats.total_instances) {
        throw new CloudError('CONNECTION_LIMIT_REACHED');
      }
    } else {
      await this.ensureDevice();
    }
    const languages = splitLanguages(config.language);
    const body = {
      platform: String(config.platform || 'windows').trim() || 'windows',
      kernel_version: String(config.kernel_version || '').trim(),
      master_seed: String(config.fingerprint || '').trim() || null,
      timezone: String(config.timezone || '').trim() || null,
      languages: languages.length ? languages : null,
    };
    const template = String(config.fingerprint_template_id || '').trim();
    if (template) body.fingerprint_template_id = template;
    const endpoint = 'client/fingerprints/generate-v3';
    const result = access ? await this.http(endpoint, body, access) : await this.authenticated(endpoint, body);
    if (!isPlainObject(result)) throw new CloudError('服务端未返回有效的浏览器指纹配置');
    return {
      config_schema: result.config_schema || 2,
      fingerprint_generator_version: result.generator_version || '',
      fingerprint_catalog_version: result.catalog_version || '',
      fingerprint_master_seed: result.master_seed || config.fingerprint || '',
      fingerprint_template_id:
        result.fingerprint_template_id || config.fingerprint_template_id || '',
      fingerprint_config: result.fingerprint_config,
    };
  }

  async fingerprintTemplates() {
    await this.ensureDevice();
    return this.authenticated('client/fingerprint-templates');
  }

  /** The release catalogue. This endpoint needs no session. */
  async releases() {
    return this.http('public/releases');
  }
}
