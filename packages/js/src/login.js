/**
 * Sign in to the cloud for this process.
 */

import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { CloudAccount } from './cloud.js';
import { ENV_EMAIL, ENV_PASSWORD } from './constants.js';
import { ApiKeyError } from './errors.js';

/**
 * Sign in to the cloud and return the account.
 *
 * A machine that never ran the desktop client has no account: its tokens live
 * in a file only that machine can read, so a server or a container can neither
 * read nor write them. This signs in over the same endpoints the client uses and
 * keeps the tokens in a directory of its own, so a manager that runs on the
 * same machine is never signed out and never signed in by this.
 *
 * `email` and `password` fall back to `R0_EMAIL` and `R0_PASSWORD`. Pass the
 * result as `account` to `launch()`. The tokens stay in memory unless
 * `persistTokens` is true, in which case they are written to `accountDir` with
 * owner-only permissions where the platform has them.
 */
export async function cloudLogin({
  email = null,
  password = null,
  accountDir = null,
  persistTokens = false,
  timeoutMs = 10_000,
  fetchImpl = null,
} = {}) {
  const usedEmail = String(email || process.env[ENV_EMAIL] || '').trim();
  const usedPassword = String(password === null ? process.env[ENV_PASSWORD] || '' : password);
  if (!usedEmail || !usedPassword) {
    throw new ApiKeyError(
      `登录云端需要邮箱和密码（参数 email/password 或环境变量 ${ENV_EMAIL}、${ENV_PASSWORD}）。` +
        '没有云端账号时，请改用 apiKey + fingerprint=<指纹配置文件>。'
    );
  }
  const directory = accountDir
    ? path.resolve(accountDir)
    : fs.mkdtempSync(path.join(os.tmpdir(), 'r0browser-account-'));
  fs.mkdirSync(directory, { recursive: true });
  const account = new CloudAccount({
    dataDir: directory,
    persistTokens,
    timeoutMs,
    fetchImpl: fetchImpl || undefined,
  });
  try {
    await account.login({ email: usedEmail, password: usedPassword });
  } catch (exc) {
    throw new ApiKeyError(`云端登录失败：${exc.message}`);
  }
  return account;
}
