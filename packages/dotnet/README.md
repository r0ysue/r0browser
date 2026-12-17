# R0Browser for .NET

Manage local browser sessions with Playwright for .NET. Targets .NET 6 and .NET 8.

```powershell
dotnet add package R0Browser
```

```csharp
using System;
using R0Browser;

var account = await CloudLogin.LoginAsync(
    Environment.GetEnvironmentVariable("R0_EMAIL")!,
    Environment.GetEnvironmentVariable("R0_PASSWORD")!);
await using var browser = await Launcher.LaunchAsync(new LaunchOptions { Account = account });
var page = await browser.NewPageAsync();
await page.GotoAsync("https://example.com");
Console.WriteLine(await page.TitleAsync());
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
set `Download = false`.

## 中文说明


R0Browser 指纹浏览器的 standalone 启动器（C# 实现）。它自己解析内核、取得 API Key、
生成指纹、拼装启动参数、做指纹验证，然后把内核的 DevTools 端点交给
[Playwright for .NET](https://playwright.dev/dotnet/)。

它**不依赖 Python**：与 `r0browser`（Python）和 `r0browser`（npm）两个包是同一套
契约的三份独立实现。

## 安装

```powershell
dotnet add package R0Browser
```

目标框架：`net6.0` 与 `net8.0`。

## 快速开始

```csharp
using R0Browser;

R0BrowserInstance browser = await Launcher.LaunchAsync(new LaunchOptions
{
    Headless = true,
    ApiKey = Environment.GetEnvironmentVariable("R0_API_KEY"),
    FingerprintPath = "fingerprint.json",
    Timezone = "Europe/Berlin",
    Language = "de-DE,de",
});

IPage page = await browser.NewPageAsync();
await page.GotoAsync("https://example.com");
await browser.CloseAsync(removeProfileDir: true);
```

`R0BrowserInstance` 包装了一个 `IBrowser`：Playwright 的全部能力都能通过
`browser.Browser` 使用，另有 `CdpUrl`、`KernelVersion`、`ApiKeySource`、
`FingerprintSource`、`FingerprintVerified`、`FingerprintAttempts` 等属性。

连接一个已经在跑的内核：

```csharp
R0BrowserInstance browser = await Launcher.ConnectAsync("http://127.0.0.1:9333");
```

## 指纹从哪里来

按优先级：

1. `LaunchOptions.Fingerprint`（`JsonObject`）或 `LaunchOptions.FingerprintPath`（JSON 文件）
2. 环境变量 `R0BROWSER_FINGERPRINT_CONFIG`（JSON 文件路径）
3. 云端采样（需要已登录的账号会话，见下）
4. 模板快照（`Platform = "linux"` / `"android"` 时）

Windows 与 macOS 的指纹由云端采样生成；`R0_API_KEY` 只授权内核租约，**不授权**指纹
生成接口，所以采样必须有会话。

## 云端账号

```csharp
// 没有管理器的机器（服务器、容器）：显式登录，令牌默认只在内存里
ICloudAccount account = await CloudLogin.LoginAsync(email, password);

// 装了管理器的机器：直接读管理器写下的账号文件（只读，从不改写）
ICloudAccount? account = ManagerAccount.TryLoad();

R0BrowserInstance browser = await Launcher.LaunchAsync(new LaunchOptions { Account = account });
```

`ManagerAccount.TryLoad()` 在 Windows 上用 DPAPI 解开令牌，在 macOS / Linux 上用
`secret.key` 做 AES-256-GCM 解密；读不出来就返回 `null`，此时请传指纹文件或显式登录。

## 指纹验证

默认 `Verify = true`：启动后会开新标签页，直到某一页真的显示出配置的指纹
（时区、语言、User-Agent 都对上，且不是 `HeadlessChrome`）。`Strict = true`（默认）
时始终不生效会抛 `FingerprintException`；传 `Strict = false` 可以只记录不抛。

内核把指纹交给 renderer 的时机早于首屏文档，所以 `about:blank` 永远显示宿主时区，
重载同一页面也没用——必须开新标签页。验证页默认是 `data:` 文档，不需要网络。

## 拟人输入层

`Humanize = true` 时，这个浏览器上的每个输入动作都走拟人层：贝塞尔鼠标轨迹、带按键
停留与错字修正的打字节奏、滚轮连发，DOM 读取走 CDP 隔离世界。用户代码照旧用标准
Playwright API（`page.ClickAsync(...)`、`page.Locator(...).FillAsync(...)`、
`page.Mouse.MoveAsync(...)`），交互方法被转进拟人引擎，其余成员原样转发；能交互的对象
（鼠标、键盘、locator、frame、子页面）拿到的都是已包装的实例。

```csharp
using R0Browser;
using R0Browser.Human;

R0BrowserInstance browser = await Launcher.LaunchAsync(new LaunchOptions
{
    Headless = true,
    Humanize = true,
    HumanPreset = HumanPreset.Careful,   // Default / Careful
    HumanConfigOverrides = new Dictionary<string, object>
    {
        ["typing_delay"] = 180,          // snake_case 与 PascalCase 键都认
    },
});

IPage page = await browser.NewPageAsync();   // 已是拟人页面
await page.GotoAsync("https://example.com");
await page.ClickAsync("a");                  // 一次拟人点击，比直连慢得多
```

- 预设：`Default`（136M Keystrokes 研究的日常节奏）与 `Careful`（更慢的打字、更长的
  瞄准、动作之间有空闲漂移）。
- `HumanConfig` 直接给一份完整配置，优先于预设与覆盖项；覆盖项里认不出的键（别的版本
  的键或拼错）会被忽略，不会抛。
- 拟人层在**指纹校验之后**挂载，校验本身仍按原方式读页面。
- 需要原始对象时用 `Humanize.Unwrap(page)`（例如 `context.NewCDPSessionAsync(...)`
  这类不接受包装句柄的 API）。`browser.IsHumanized` 说明当前是不是拟人浏览器。
- 单独包装已有对象：`Humanize.PageAsync(page)`、`Humanize.Context(context)`、
  `Humanize.Browser(browser)`。

## 代理

```csharp
new LaunchOptions
{
    Proxy = "http://proxy.example:8080",
    ProxyUsername = "user",
    ProxyPassword = "secret",
    Preproxy = "socks5://192.168.1.67:1080",   // 可选：先过这一跳
}
```

带凭据或带前置跳时代理时，启动器会在本机起一条代理链，内核只看到
`127.0.0.1:<随机端口>`。握手结束后通道不再带握手超时，页面加载不会被掐断。

## 环境变量

| 名称 | 作用 |
| --- | --- |
| `R0_API_KEY` | 内核租约用的 API Key（参数 `ApiKey` 优先） |
| `R0BROWSER_FINGERPRINT_CONFIG` | 指纹配置 JSON 文件 |
| `R0BROWSER_PLATFORM` | 采样平台 |
| `R0BROWSER_CDP_URL` / `R0BROWSER_CDP_HOST` / `R0BROWSER_CDP_PORT` | DevTools 端点 |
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

所有异常都继承 `R0BrowserException`：
`KernelNotFoundException`、`ApiKeyException`、`FingerprintException`、
`LaunchException`、`ProxyChainException`、`CloudException`（带 `Status`）。

## 本地构建

```bash
dotnet build src/R0Browser/R0Browser.csproj                      # net6.0 + net8.0
dotnet build src/R0Browser/R0Browser.csproj -p:R0TargetFrameworks=net6.0   # 只编 net6.0
dotnet test  tests/R0Browser.Tests/R0Browser.Tests.csproj
```

只有 .NET SDK 6 的机器用 `-p:R0TargetFrameworks=net6.0`。
端到端冒烟在 `tools/R0Browser.Smoke`。

## 许可

`LicenseRef-Proprietary`。nuget.org 只接受 OSI / FSF 批准的许可证表达式，所以这个包
按文件声明许可：`packages/dotnet/license.txt` 会打进包根，nuspec 里是
`<license type="file">license.txt</license>`。

`src/R0Browser/Human/` 与 `src/R0Browser/Wrappers/` 下的拟人输入层移植自 CloakBrowser
（MIT，Copyright (c) 2026 CloakHQ），每个文件头都保留了署名，全文见仓库根的
`THIRD_PARTY_NOTICES.md`。
