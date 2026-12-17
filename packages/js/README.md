# R0Browser for Node.js

Use a local browser with Playwright or Puppeteer. Requires Node.js 18.17 or later.
Install the SDK and your preferred driver. In a project with the SDK installed,
`npx r0browser init` prepares the Windows CLI. Top-level `--help` and
`--version` work without downloading the native runtime.

```sh
npm install r0browser playwright-core
```

```js
import { cloudLogin, launch } from 'r0browser';

const account = await cloudLogin();
const browser = await launch({ account });
try {
  const page = await browser.newPage();
  await page.goto('https://example.com');
  console.log(await page.title());
} finally {
  await browser.close();
}
```

Supply `R0_EMAIL` and `R0_PASSWORD` through a secret store. Sign-in and browser
launch require a valid account and network access. Windows x64 can install a
missing engine on first use. The SDK checks the CLI in the default per-user
Setup directory, then the shared Node.js and .NET cache. If neither matches
the pinned runtime, it fetches the portable ZIP and verifies its SHA-256.
For an internal preview, set `R0_CLI_BASE_URL` to the HTTPS directory containing
this exact ZIP. Local testing also accepts `http://127.0.0.1:3000/cli-packages/`.
The same SHA-256 check applies. Set `R0_CLI_ARCHIVE` to a matching
ZIP on disk or `R0_CLI` to the absolute path of a trusted executable. On other
platforms run `r0browser install` first. To disable automatic engine installation,
set `download: false`.

## 中文说明


R0Browser 指纹浏览器的 standalone 启动器。它自己解析内核、取得 API Key、生成指纹、
拼装启动参数、做指纹验证，然后把内核的 DevTools 端点交给
[Playwright](https://playwright.dev/) 或 [Puppeteer](https://pptr.dev/)。

它**不依赖 Python**：与 `r0browser`（Python）和 `R0Browser`（NuGet）两个包是同一套
契约的三份独立实现。

## 安装

```bash
npm install r0browser
npm install playwright-core     # 用 Playwright 入口时
npm install puppeteer-core      # 用 Puppeteer 入口时
```

驱动是可选 peer 依赖：装哪个用哪个。Node 需要 18.17 或更高（本包用内置 `fetch`）。

## 快速开始

Playwright 入口：

```js
import { launch } from 'r0browser';

const browser = await launch({
  headless: true,
  apiKey: process.env.R0_API_KEY,
  fingerprint: 'fingerprint.json',
  timezone: 'Europe/Berlin',
  language: 'de-DE,de',
});

const page = await browser.newPage();
await page.goto('https://example.com/');
await browser.close({ removeProfileDir: true });
```

Puppeteer 入口，参数完全一样：

```js
import { launch } from 'r0browser/puppeteer';

const browser = await launch({ headless: true, timezone: 'Europe/Berlin' });
const page = await browser.newPage();
await page.goto('https://example.com/');
await browser.close();
```

返回值包装了驱动自己的浏览器对象：Playwright / Puppeteer 的全部能力都能通过
`browser.browser` 使用，另有 `cdpUrl`、`pid`、`kernelVersion`、`apiKeySource`、
`fingerprintSource`、`fingerprintVerified`、`fingerprintAttempts`、`logPath` 等属性。

连接一个已经在跑的内核：

```js
import { connect } from 'r0browser';

const browser = await connect({ cdpUrl: 'http://127.0.0.1:9333' });
```

通过 `connect` 连接的浏览器由原启动方管理。调用 SDK 包装对象的 `close()` 会断开本次连接，保留外部浏览器。通过 SDK 自行启动的浏览器由 SDK 关闭。

## 指纹从哪里来

按优先级：

1. 参数 `fingerprint`（对象，或 JSON 文件路径）
2. 环境变量 `R0BROWSER_FINGERPRINT_CONFIG`（JSON 文件路径）
3. 云端采样（需要已登录的账号会话，见下）
4. 模板快照（`platform: 'linux'` / `'android'` 时）

Windows 与 macOS 的指纹由云端采样生成；`R0_API_KEY` 只授权内核租约，**不授权**指纹
生成接口，所以采样必须有会话。默认平台随宿主：Windows → `windows`、macOS → `macos`、
Linux → `windows`（云端只采样桌面平台，自动化服务器要的通常就是 Windows 指纹）。

## 云端账号

本包**读不到**桌面管理器的账号文件（它的令牌由 Windows 数据保护 API 加密），所以
云端采样要么显式登录，要么改用 `apiKey` + `fingerprint`：

```js
import { cloudLogin, launch } from 'r0browser';

const account = await cloudLogin({
  email: process.env.R0_EMAIL,
  password: process.env.R0_PASSWORD,
});

const browser = await launch({ account });
```

登录走的是桌面客户端同一套接口，令牌默认只在内存里；`persistTokens: true` 时才写到
`accountDir`（默认是一个临时目录）。它有自己的目录，**不会**让同机的管理器掉登录，
也不会替管理器登录。

## 指纹验证

默认 `verify: true`：启动后会开新标签页，直到某一页真的显示出配置的指纹
（时区、语言、User-Agent 都对上，且不是 `HeadlessChrome`）。`strict: true`（默认）
时始终不生效会抛 `FingerprintError`；传 `strict: false` 可以只记录不抛。

内核把指纹交给 renderer 的时机早于首屏文档，所以 `about:blank` 永远显示宿主时区，
重载同一页面也没用——必须开新标签页。验证页默认是 `data:` 文档，不需要网络。

## 代理

```js
await launch({
  proxy: 'http://proxy.example:8080',
  proxyUsername: 'user',
  proxyPassword: 'secret',
  preproxy: 'socks5://192.168.1.67:1080',   // 可选：先过这一跳
});
```

带凭据或带前置跳时代理时，启动器会在本机起一条代理链，内核只看到
`127.0.0.1:<随机端口>`。握手结束后通道不再带握手超时，页面加载不会被掐断。

## 环境变量

| 名称 | 作用 |
| --- | --- |
| `R0_API_KEY` | 内核租约用的 API Key（参数 `apiKey` 优先） |
| `R0BROWSER_FINGERPRINT_CONFIG` | 指纹配置 JSON 文件 |
| `R0BROWSER_PLATFORM` | 采样平台 |
| `R0BROWSER_CDP_URL` / `R0BROWSER_CDP_HOST` / `R0BROWSER_CDP_PORT` | DevTools 端点 |
| `R0_EMAIL` / `R0_PASSWORD` | `cloudLogin()` 的默认凭据 |
| `R0_BROWSER_KERNELS_DIR` | 内核安装目录 |
| `CLEARCOTE_MANAGER_DATA` | 管理器数据目录 |
| `R0_CLOUD_REQUIRED` | `false` 时进入离线开发模式 |

## 内核

Windows x64 首次启动时，SDK 会优先复用已有内核。没有匹配版本时，它会校验并解压对应的 Windows CLI，通过同一套安装流程下载内核。
SDK 优先检查当前用户默认安装目录下的 CLI，再检查 Node.js 和 .NET 共用的缓存。两者都不匹配时，自动下载并校验 ZIP。
可通过 `R0_CLI` 指定可信本机 CLI 的绝对路径，或通过 `R0_CLI_ARCHIVE` 指定版本及 SHA-256 均匹配的 ZIP 文件。
内部测试可用 `R0_CLI_BASE_URL` 指定 HTTPS 下载目录或本机回环地址，仍会校验压缩包。未显式指定内核时优先使用 Manager 选择的可用版本。
其他系统请先运行 `r0browser install`，或显式指定内核路径。

## 异常

所有异常都继承 `R0BrowserError`：
`KernelNotFoundError`、`ApiKeyError`、`FingerprintError`、`LaunchError`、
`ProxyChainError`、`CloudError`（带 `status`）。

## 类型

包内带 `types/index.d.ts` 与 `types/puppeteer.d.ts`。驱动对象是**结构化声明**而不是
从 `playwright-core` / `puppeteer-core` 引入的类型：两者都是可选 peer 依赖，只装其中
一个的项目不该在类型检查时因为另一个而失败。常用方法有精确类型，其余通过索引签名
可达；需要完整类型时把 `browser.browser` 断言成你的驱动类型即可。

## 本地验证

```bash
npm install
npm test        # node --test
npm pack        # 打出 r0browser-0.1.4.tgz
```

## 许可

`LicenseRef-Proprietary`。
