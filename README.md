<h1 align="center"><img src="manager/public/favicon.svg" width="36" height="36" alt=""> R0Browser</h1>

<p align="center">
  <strong>在桌面上登录，用代码接着操作。</strong><br>
  本地指纹浏览器管理器，为每个环境独立保存 Cookie、网站数据和浏览器配置。<br>
  <a href="manager/LICENSE">管理器开源 · MIT</a> &nbsp;|&nbsp; Playwright · Puppeteer &nbsp;|&nbsp; Python · JavaScript · .NET
</p>

<p align="center">
  <a href="https://www.r0browser.com/download"><strong>下载桌面版</strong></a> ·
  <a href="https://www.r0browser.com/docs">使用指南</a> ·
  <a href="#接入本地-ai-助手">MCP</a> ·
  <a href="#用-python-查看已打开的标签页">SDK</a> ·
  <a href="#从源码运行管理器">源码</a> ·
  <a href="README.en.md">English</a>
</p>

![R0Browser 管理器演示数据。商城验收组的买家和商家环境同时运行，新用户注册环境已停止。](docs/assets/manager-zh.png)

## 同一笔订单，两个登录身份

验收商城时，你可以在一个窗口里下单，在另一个窗口里发货，再回到买家窗口查看订单状态。两个账号各用自己的 Cookie，省去了反复退出和登录的步骤。

1. [下载桌面版](https://www.r0browser.com/download)，安装并登录管理器。点击 **新建环境**，分别创建「买家下单」和「商家发货」。
2. 打开两个环境，访问同一个测试站点，分别登录买家和商家账号。
3. 正常关闭后再打开。只要网站会话仍然有效，就可以从上次的登录状态继续测试。

上图使用演示数据。每个环境都有独立的本地数据目录，还可以分别设置语言、时区、代理和浏览器内核版本。启动专用浏览器需要有效授权和对应内核。

## 接入本地 AI 助手

在管理器的 **AI MCP** 页面，按说明配置同一台电脑上的 Codex、Claude Code 或其他支持 MCP 的客户端。先试一个只读请求。

> 调用 `profile_list`，按分组列出正在运行的环境，只显示名称和状态。

按上图的演示数据，你会看到「商城验收」下的「买家下单」和「商家发货」。

工具会把标签、备注和起始网址等信息也传给 AI 客户端。请使用可信客户端，并妥善保管配置中的本机访问令牌。

## 用 Python 查看已打开的标签页

在「买家下单」里打开订单详情，试试让 Python 直接读出订单页标题。

需要 CLI 和 Python SDK。只装了桌面版或独立 CLI 时，请先按[源码接入指南](docs/development.md#从源码使用-cli-和-python)准备 Python 环境，或使用已安装 R0Browser wheel 的解释器。

确保 CLI 和管理器使用同一数据目录。先列出环境，再将 `ID` 换成运行中环境的编号。

```sh
r0browser list
r0browser env show ID --cdp
```

运行下面的脚本，按提示粘贴上一步输出的本机 CDP 地址。脚本只读取标题，保留原来的标签页。

```python
from r0browser import connect

url = input("CDP URL: ").strip()
if not url:
    raise SystemExit("请先提供运行中环境的 CDP 地址")

with connect(cdp_url=url) as browser:
    for page in browser.context().pages:
        print(page.title())
```

| 开发语言 | 可运行示例 | SDK 源码 |
| --- | --- | --- |
| Python | [Playwright 同步](examples/python/basic.py) · [异步](examples/python/async_basic.py) | [Python 和 CLI](packages/python/r0browser/) |
| JavaScript | [Playwright](examples/js/playwright.mjs) · [Puppeteer](examples/js/puppeteer.mjs) | [Node.js](packages/js/src/) |
| C# | [Playwright for .NET](examples/dotnet/Program.cs) | [.NET 6 和 8](packages/dotnet/src/R0Browser/) |

已有本机 Chromium 调试地址时，可以把它写入环境变量 `R0BROWSER_CDP_URL`，让上表中的示例连接现有浏览器。也可以在[全量构建后用 Chrome 运行全部五个示例](docs/development.md#运行示例和验收)，无需 R0Browser 账号。

## 从源码运行管理器

Windows x64 需要 CPython 3.11、Node.js 22.20 或更高版本及 npm。在仓库根目录打开 PowerShell。

```powershell
.\setup-manager.ps1
.\start-manager.ps1
```

未登录时即可检查登录页和本地服务。登录、在线授权和内核下载依赖 R0Browser 服务。仓库包含管理器的 [React 界面](manager/src/) 和 [Python 本地服务](manager/server.py)，不包含云端服务或浏览器内核。

[macOS 和 Linux 启动方式](manager/README.md) · [构建与测试](docs/development.md) · [贡献指南](CONTRIBUTING.md) · [反馈问题](https://github.com/r0ysue/r0browser/issues)

## 许可

管理器自有代码采用 [MIT 许可](manager/LICENSE)。三个 SDK 和 CLI 的自有代码沿用专有许可。详见[许可范围](LICENSES.md)、[第三方声明](THIRD_PARTY_NOTICES.md)和[管理器依赖声明](manager/THIRD_PARTY_NOTICES.md)。
