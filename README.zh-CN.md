<p align="center">
  <img src="docs/assets/readme-banner.svg" width="100%" alt="R0Browser · 桌面管理器、CLI、SDK 与 AI 自动化">
</p>

<p align="center">
  <strong>同一个网站，多个账号，各自保持登录。</strong><br>
  R0Browser 为每个环境单独保存 Cookie、网站数据和指纹配置，支持 Playwright 和 Puppeteer。
</p>

<p align="center">
  <a href="https://www.r0browser.com/download"><strong>下载桌面版</strong></a> ·
  <a href="#快速入门"><strong>快速入门</strong></a> ·
  <a href="#cli-快速上手">CLI</a> ·
  <a href="#用-python-查看已打开的标签页">SDK</a> ·
  <a href="#接入本地-ai-助手">AI 助手</a> ·
  <a href="README.md">English</a>
</p>

## 快速入门

用一个叫 `Demo` 的环境打开 [R0Browser CLI 介绍页](https://www.r0browser.com/cli)，再用书签验证数据能否保留。可以用桌面版，也可以[直接用 CLI](#cli-快速上手)。启动浏览器需要联网和有效授权，每个新环境占用一个名额。

<a id="桌面管理器"></a>

### 用桌面版打开第一个网页

1. **安装并登录。** 从[官网下载](https://www.r0browser.com/download) Windows、macOS 或 Linux 版。打开管理器，登录后进入 **浏览器环境**。
2. **新建环境。** 点击 **新建环境**，名称填 `Demo`。在 **高级设置 → 启动网址** 填入 `https://www.r0browser.com/cli`，点击 **创建并打开**。首次启动如提示需要内核，点击 **下载并安装**，完成后窗口会自动打开。
3. **找回书签。** 将打开的页面加入书签，命名为 `Demo 书签`。关闭窗口，等环境显示 **已停止**，再点击同一行的 **打开**。在书签管理器里能搜到 `Demo 书签`，就说明复用了原来的环境。

> [!TIP]
> 再试试两个身份同时登录。在自己的测试商城里，用「买家下单」提交订单，用「商家发货」处理订单。切回买家窗口刷新，就能看到订单状态更新。两个环境各自保持登录，直到网站会话失效。

<details>
<summary><strong>查看桌面演示图</strong> · 买家与商家同时在线</summary>

![管理器演示数据。商城验收分组中的买家和商家环境正在运行，新用户注册环境已停止。](docs/assets/manager-zh.png)

</details>

[桌面使用指南](https://www.r0browser.com/docs) · [GitHub 发布记录](https://github.com/r0ysue/r0browser/releases) · [从源码运行](#从源码运行管理器)

## CLI 快速上手

在 Linux AMD64 容器中运行浏览器、Playwright 和 CLI，请参阅 [Docker 使用说明](docker/README.md)。

### 1. 安装并自检

在已激活的 **Python 3.11+ 虚拟环境**中运行以下命令，同时安装 [CLI 和 Python SDK](https://pypi.org/project/r0browser/)。

```sh
python -m pip install r0browser
r0browser --version
r0browser doctor --json
```

看到 `"ok": true` 表示离线自检通过。这一步无需账号，也不会下载内核。

<details>
<summary><strong>没有 Python？</strong> 安装独立 CLI，支持 Windows x64 和 Linux x86_64</summary>

[官网独立安装包](https://www.r0browser.com/download#cli-install)自带运行时。独立 CLI 不包含可供你的脚本导入的 Python SDK。

- **Windows** 按[安装指南](docs/cli.zh-CN.md#windows)核对 SHA-256。安装时勾选添加到 PATH，重新打开 PowerShell。使用便携版时，在解压目录中用 `.\r0browser.exe` 代替 `r0browser`。
- **Linux** 需要 glibc 2.28 或更高版本。按[安装指南](docs/cli.zh-CN.md#linux)校验、解压并配置 PATH，也可以跟着 [Ubuntu 虚拟机教程](docs/cli-linux-vm.zh-CN.md)操作。

安装后运行上面的最后两条命令。Windows 版 0.3.4 独立安装器未签名。

</details>

### 2. 配置授权并准备内核

在个人中心或管理器的 **AI & 自动化** 中复制 API Key。选择当前终端对应的命令，等提示出现后再粘贴密钥。不要把密钥写进代码、命令历史或聊天记录。

**PowerShell**

```powershell
$env:R0_API_KEY = [Net.NetworkCredential]::new("", (Read-Host "R0_API_KEY" -AsSecureString)).Password
```

**Bash**

```bash
read -rsp "R0_API_KEY " R0_API_KEY && export R0_API_KEY && echo
```

在**同一终端**继续。先用 `r0browser account mode` 查看当前线路。新装默认走国际站。只有电脑使用中国大陆时区且系统显示语言为简体中文，才能用 `r0browser account mode set cn` 选择国内站，或用 `r0browser account mode set global` 切回国际站。请使用对应站点的 API Key。授权状态应为 `ready`。`init` 会检查授权并按需下载浏览器内核。

```sh
r0browser auth status --json
r0browser init
r0browser list
```

### 3. 打开、关闭，再次使用

**仅当列表里没有 `Demo` 时**，运行一次创建命令。已经做过桌面教程却看不到环境时，先[核对数据目录](docs/cli.zh-CN.md#首次运行)。

```sh
r0browser env create --name Demo --url https://www.r0browser.com/cli --no-geo
```

打开已停止的 `Demo`。在没有图形桌面的服务器上，下文每次启动都用 `r0browser open Demo --headless`。

```sh
r0browser open Demo
r0browser list --status running
```

列表中应出现 `Demo`。有窗口时，按[桌面教程](#快速入门)保存书签。把下方的 `ID` 换成列表中该行的**环境编号**，再运行两条命令。`stop` 会等待窗口关闭，`open` 会复用原环境。

```sh
r0browser stop ID --wait
r0browser open Demo
```

[完整 CLI 指南](docs/cli.zh-CN.md) · [命令速查](docs/cli.zh-CN.md#命令速查) · [排查安装和授权问题](docs/cli.zh-CN.md#排错)

## 用 Python 查看已打开的标签页

保持 `Demo` 运行，在安装了 Python SDK 的终端里执行 `r0browser env show ID --cdp`。将 `ID` 换成环境编号，复制输出的本机调试地址（CDP），只在本机使用。

将下面的代码保存为 `tabs.py`，运行 `python tabs.py`，按提示粘贴地址。介绍页仍打开时，输出中会有以 `R0Browser CLI` 开头的标题。脚本结束后窗口会保留。

```python
from r0browser import connect

url = input("CDP URL: ").strip()
if not url:
    raise SystemExit("请先提供运行中环境的 CDP 地址")

with connect(cdp_url=url) as browser:
    for page in browser.context().pages:
        print(page.title())
```

| SDK | 安装 | 可运行示例 |
| --- | --- | --- |
| [Python](packages/python/r0browser/) | `python -m pip install r0browser` | [Playwright 同步](examples/python/basic.py) · [异步](examples/python/async_basic.py) |
| [JavaScript](packages/js/README.md) | `npm install r0browser playwright-core` | [Playwright](examples/js/playwright.mjs) |
| [JavaScript](packages/js/README.md) | `npm install r0browser puppeteer-core` | [Puppeteer](examples/js/puppeteer.mjs) |
| [C#](packages/dotnet/README.md) | `dotnet add package R0Browser` | [Playwright for .NET](examples/dotnet/Program.cs) |

已有本机 Chromium 调试地址时，可设置 `R0BROWSER_CDP_URL` 让示例连接现有浏览器。也可以[用 Chrome 运行五个示例](docs/development.md#运行示例和验收)，无需 R0Browser 账号。

## 接入本地 AI 助手

从配置了 `R0_API_KEY` 的终端启动能执行本机命令的助手。先发一条只读指令，确认它可以使用 CLI。

> 请运行 `r0browser agent --json`，只告诉我授权和浏览器内核是否就绪、支持多少项操作。不要输出密钥，不要创建环境或启动浏览器。

接下来可以让助手使用指定的测试环境。在管理器的 **AI & 自动化** 中可以暂停、接管或结束任务。换对话时先点击 **允许移交**，再复制移交指令。

[AI 自动化教程](docs/agent-quickstart.zh-CN.md) · [Agent 命令与参数](docs/cli.zh-CN.md#ai-automation)

## 浏览器指纹实测

在**专用测试环境**中运行以下命令，将 `ID` 换成运行中的环境编号。检测会将现有标签页依次导航到 BrowserScan 和 LeakDig。分享截图或报告前请移除 IP 等个人信息。

```sh
r0browser env check ID
```

默认显示两站评分。加 `--strict` 后，两站都返回 `100%` 才算通过。使用 `--json` 输出报告，`--output-dir ./reports` 指定截图目录。

<details>
<summary><strong>有窗口与无窗口模式的对照结果</strong> · Windows 单机测试</summary>

使用 R0Browser 内核 `154.0.8033.0`，两种模式各运行一次，比较网页读取的值。

| 检测项 | 结果 |
| --- | --- |
| 浏览器标识、品牌与操作系统 | 一致 |
| 屏幕宽高、Canvas、WebGL 与 GPU | 一致 |
| 语言、时区、音频与语音列表 | 一致 |
| 设备内存与插件列表 | 一致 |
| 设备像素比 | 有窗口时随屏幕缩放变化，无窗口时为 1 |

结果仅代表这台机器。第三方评分会随环境和站点规则变化，不能用来推算其他平台的通过率。

</details>

[检测当前浏览器](https://www.r0browser.com/tools/browser-fingerprint-test) · [检测逻辑](manager/env_check.py) · [测试用例](manager/test_env_check.py)

## 从源码运行管理器

仓库包括 [React 界面](manager/src/)、[Python 本地服务](manager/server.py)、CLI 和三个 SDK。浏览器内核单独下载，登录和授权使用云端服务。

Windows x64 需要 CPython 3.11、Node.js 22.20 或更高版本及 npm。在 PowerShell 中运行以下命令。

```powershell
git clone https://github.com/r0ysue/r0browser.git
Set-Location .\r0browser
.\setup-manager.ps1
.\start-manager.ps1
```

启动后，无需登录就能检查登录页和本地服务。源码脚本默认使用独立数据目录。与安装版共享环境前，先核对本机用户、服务模式和[数据目录](docs/cli.zh-CN.md#首次运行)。

[macOS 与 Linux 启动方式](manager/README.md) · [构建与测试](docs/development.md) · [贡献指南](CONTRIBUTING.md) · [反馈问题](https://github.com/r0ysue/r0browser/issues)

## 许可

管理器自有代码采用 [MIT 许可](manager/LICENSE)。CLI 和三个 SDK 的自有代码采用专有许可。详见[许可范围](LICENSES.md)、[第三方声明](THIRD_PARTY_NOTICES.md)和[管理器依赖声明](manager/THIRD_PARTY_NOTICES.md)。
