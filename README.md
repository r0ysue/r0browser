<h1 align="center"><img src="manager/public/favicon.svg" width="36" height="36" alt=""> R0Browser</h1>

<p align="center">
  <strong>用 CLI 启动指纹浏览器，复用登录状态，验证指纹一致性。</strong><br>
  BrowserScan 与 LeakDig 双站评分 &nbsp;|&nbsp; 有窗口与无窗口模式 &nbsp;|&nbsp; Playwright · Puppeteer
</p>

<p align="center">
  <a href="#cli-快速上手"><strong>CLI 快速上手</strong></a> ·
  <a href="#浏览器指纹实测">指纹实测</a> ·
  <a href="#桌面管理器">管理器</a> ·
  <a href="#接入本地-ai-助手">Agent CLI</a> ·
  <a href="#用-python-查看已打开的标签页">SDK</a> ·
  <a href="README.en.md">English</a>
</p>

## CLI 快速上手

**Windows x64 和 Linux x86_64** 都可以独立使用 CLI。每个环境单独保存 Cookie、网站数据和浏览器配置。用终端启动后，可以在管理器或脚本里继续操作。

[Windows 安装](docs/cli.zh-CN.md#windows) · [Linux 安装](docs/cli.zh-CN.md#linux) · [虚拟机测试](docs/cli-linux-vm.zh-CN.md) · [首次运行](docs/cli.zh-CN.md#首次运行) · [命令速查](docs/cli.zh-CN.md#命令速查)

**[官网下载 CLI 0.3.4](https://www.r0browser.com/download#cli-install)** · [Windows x64 EXE](https://www.r0browser.com/cli-packages/R0Browser-CLI-Setup-0.3.4-x64.exe) · [Windows x64 ZIP](https://www.r0browser.com/cli-packages/r0browser-cli-0.3.4-windows-x64.zip) · [Linux x64 tar.gz](https://www.r0browser.com/cli-packages/r0browser-cli-0.3.4-linux-x64.tar.gz)

Windows 运行安装器后重新打开 PowerShell。Linux 需要 x86_64、glibc 2.28 或更高版本。三个包都自带 CLI 运行时，无需 Python、编译器和桌面管理器。Windows 安装器未签名，安装前请按[安装指南](docs/cli.zh-CN.md)核对 SHA-256。完成安装后运行以下命令。

```sh
r0browser --version
r0browser doctor --json
```

<details>
<summary><strong>Windows · 从源码安装 CLI 和 Python SDK</strong></summary>

准备 Git、CPython 3.11 x64、Visual Studio C++ 桌面开发工具和 Windows SDK。没有 C++ 工具链时可选[直接运行源码](docs/cli.zh-CN.md#windows)。

```powershell
git clone https://github.com/r0ysue/r0browser.git
Set-Location .\r0browser
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
$env:Path = (Resolve-Path .\.venv\Scripts).Path + ";" + $env:Path
r0browser --version
r0browser doctor --json
```

</details>

<details>
<summary><strong>Linux · 从源码安装 CLI 和 Python SDK</strong></summary>

在 Ubuntu x86_64 上准备 Git、Python 3.11 或更高版本、venv、对应 Python 开发头文件和 GCC。已在 WSL 2 的 Ubuntu 24.04、Python 3.12 上验证安装。没有编译器时可选[直接运行源码](docs/cli.zh-CN.md#linux)。

```bash
git clone https://github.com/r0ysue/r0browser.git
cd r0browser
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
r0browser --version
r0browser doctor --json
```

</details>

看到 `"ok": true` 后，在运行 CLI 的终端配置个人中心的 `R0_API_KEY`，无需输入邮箱密码。请先确认安装版本支持 `r0browser agent --help`。启动需要联网和有效授权。首次创建环境会占用一个名额，CLI 会先询问。

```sh
r0browser auth status --json
r0browser init
r0browser list
r0browser open
```

已有多个环境时，用 `r0browser open ID` 指定编号。无桌面服务器用 `r0browser open ID --headless` 启动已停止的环境。完成后用 `r0browser stop ID --wait` 正常关闭。

### 浏览器指纹实测

**一条命令查看 BrowserScan 和 LeakDig 的指纹真实度评分。** 将 `ID` 换成列表中运行中的测试环境编号。

```sh
r0browser env check ID
```

检测会在现有标签页依次打开两个外部站点，请使用专门的测试环境。分享报告或截图前，请移除 IP 等个人信息。

- 默认展示两站各自的评分和页面指纹检查结果。启用 **严格模式**（`--strict`）后，只有两站均返回 `100%` 才视为通过。若站点仍在分析，请核对最终页面。
- 需要**保存检测记录**时，用 `--json` 将报告交给脚本处理，用 `--output-dir ./reports` 指定截图目录。

**有窗口与无窗口对照中，四组指标一致，设备像素比有差异。** 我们在 Windows 上使用 R0Browser 内核 `154.0.8033.0`，两种模式各运行一次，对照网页实际读取的值。

| 对照项 | 两种模式的结果 |
| --- | --- |
| 浏览器标识、品牌与操作系统 | 一致 |
| 屏幕宽高、Canvas、WebGL 与 GPU | 一致 |
| 语言、时区、音频与语音列表 | 一致 |
| 设备内存与插件列表 | 一致 |
| 设备像素比 | 有窗口时随屏幕缩放变化，无窗口时为 1 |

以上是单机对照结果。第三方评分随环境和站点规则变化，不能据此推算其他平台的通过率。

[检测当前浏览器](https://www.r0browser.com/tools/browser-fingerprint-test) · [查看检测逻辑](manager/env_check.py) · [查看测试用例](manager/test_env_check.py)

## 桌面管理器

[下载桌面版](https://www.r0browser.com/download) · [使用指南](https://www.r0browser.com/docs) · [从源码启动](#从源码运行管理器) · [管理器 MIT 许可](manager/LICENSE)

CLI 和管理器使用同一数据目录时，可以操作同一批环境。通过源码脚本启动的管理器默认使用独立目录，详见[两端的数据目录设置](docs/cli.zh-CN.md#首次运行)。

![R0Browser 管理器演示数据。商城验收组的买家和商家环境同时运行，新用户注册环境已停止。](docs/assets/manager-zh.png)

### 同一笔订单，两个登录身份

验收商城时，你可以在一个窗口里下单，在另一个窗口里发货，再回到买家窗口查看订单状态。两个账号各用自己的 Cookie，省去了反复退出和登录的步骤。

1. 登录管理器，点击 **新建环境**，分别创建「买家下单」和「商家发货」。
2. 打开两个环境，访问同一个测试站点，分别登录买家和商家账号。
3. 正常关闭后再打开。只要网站会话仍然有效，就可以从上次的登录状态继续测试。

上图使用演示数据。你可以为每个环境分别设置语言、时区、代理和浏览器内核版本。

## 接入本地 AI 助手

在管理器的 **AI & 自动化** 复制以下指令，交给能在本机执行命令的助手。

> 用 R0Browser 操作浏览器。先运行 r0browser agent --json 检查授权与能力，按需运行 r0browser agent describe 操作名 --json 查询参数。优先复用我指定的环境，不要输出密钥。创建环境、付款、发布或删除前先向我确认。

你可以在「AI & 自动化」中暂停、接管或结束浏览器任务。换对话时，先点击「允许移交」，再复制移交指令。详见 [Agent CLI](docs/cli.zh-CN.md#ai-automation)。

## 用 Python 查看已打开的标签页

在「买家下单」里打开订单详情，试试让 Python 直接读出订单页标题。

按照 [Windows](docs/cli.zh-CN.md#windows) 或 [Linux](docs/cli.zh-CN.md#linux) 的源码安装步骤配置虚拟环境后，即可在该环境中使用 Python SDK。独立 CLI 安装包只提供命令行。直接运行源码时，请保留 `PYTHONPATH` 设置。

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
