# 本地构建与验收

本仓库可独立运行 **管理器 0.2.5**，也可以构建 **Python、JavaScript 和 .NET SDK 0.3.4**。管理器的 React 界面和 Python 本地服务都在 [manager/](../manager/)。Python SDK 和 CLI 复用这份服务代码。构建不需要检出其他 R0Browser 工程。

## 运行管理器

以下 PowerShell 命令均在仓库根目录执行。Windows x64 使用 CPython 3.11、Node.js 22.20 或更高版本和 npm。首次安装需要访问依赖源。

```powershell
.\setup-manager.ps1
.\start-manager.ps1
```

如果已经完成全量构建，可直接启动。只想在浏览器里打开时，运行 `.\start-manager.ps1 -NoOpen -Port 19740`，然后访问 [本地管理器](http://127.0.0.1:19740/)。终端按 Ctrl+C 停止。启动脚本默认将开发数据保存在 `.runtime/manager/`，内核保存在 `.runtime/kernels/`。

本地页面和状态接口可以在未登录时运行。账号登录、在线授权和专用浏览器内核下载需要配套服务。仓库不包含云端服务或浏览器内核。[管理器开发说明](../manager/README.md)中还提供了 macOS、Linux 的源码启动命令。

## 从源码使用 CLI 和 Python

在 Windows x64 上使用 CPython 3.11。只运行 CLI 和 Python SDK 时，在仓库根目录执行 `.\setup-manager.ps1 -SkipFrontend` 即可，无需 Node.js 或构建 wheel。已经运行过完整的 `.\setup-manager.ps1` 可以跳过此步。

请在仓库根目录打开 PowerShell。按管理器的启动方式选择目录。

- **单独使用 CLI 或使用官网下载的桌面版**时，默认使用当前用户目录。跳过下面两行目录设置，直接执行后面的 Python 命令。
- **通过 `.\start-manager.ps1` 启动的源码版**默认使用仓库下的开发目录，先执行下面两行。如启动时指定了其他路径，请改成相同的路径。

```powershell
$env:CLEARCOTE_MANAGER_DATA = Join-Path $PWD '.runtime\manager'
$env:R0_BROWSER_KERNELS_DIR = Join-Path $PWD '.runtime\kernels'
```

两种方式都需要运行以下命令。

```powershell
$env:PYTHONPATH = (Resolve-Path .\packages\python).Path
$python = '.\.venv311\Scripts\python.exe'
& $python -m r0browser doctor --json
& $python -m r0browser list
```

第一条检查命令离线运行，输出里的 `"ok": true` 表示运行时和 Playwright 可用。列表为空时，请先在同一数据目录的管理器中创建并打开环境。要运行[首页示例](../README.zh-CN.md#用-python-查看已打开的标签页)，把下面的 `ID` 换成列表中的环境编号，将 Python 示例保存为本地文件 `tabs.py`。脚本询问地址时粘贴命令给出的 CDP 地址。

```powershell
& $python -m r0browser env show ID --cdp
& $python .\tabs.py
```

这些环境变量仅在当前终端及其子进程中生效。后续验证安装包时请另开终端，避免从源码路径导入同名模块。

## 构建三个 SDK

全量构建额外需要 Visual Studio C++ 桌面开发工具、Windows SDK 和 .NET 8 SDK。脚本优先使用 `.tools/dotnet/` 下的 .NET，其次使用 PATH 中的 `dotnet`。本次验证平台为 Windows x64。

```powershell
.\build.ps1
.\.venv-sdk\Scripts\r0browser.exe doctor --json
```

`build.ps1` 包含管理器构建。它新建或复用 `.venv311` 开发环境，构建原生 wheel，再安装到独立的 `.venv-sdk`。JS 和 .NET 示例分别安装本地 tgz 和 NuGet 包。依赖已就绪且配置未改动时可用 `.\build.ps1 -SkipInstall` 重建。所有打包命令仅写入本机。

| 组件 | 代码和文档 | 本地输出 |
| --- | --- | --- |
| 管理器 | [前端](../manager/src/) · [本地服务](../manager/server.py) | `manager/dist/` |
| Python 和 CLI | [源码](../packages/python/r0browser/) · [CLI 说明](../CLI.md) | `artifacts/r0browser-0.3.4-cp311-cp311-win_amd64.whl` |
| JavaScript | [源码和类型声明](../packages/js/) · [使用说明](../packages/js/README.md) | `artifacts/r0browser-0.3.4.tgz` |
| .NET 6 和 8 | [源码](../packages/dotnet/src/R0Browser/) · [使用说明](../packages/dotnet/README.md) | `artifacts/R0Browser.0.3.4.nupkg` 和符号包 |

## 运行示例和验收

无需账号即可验证安装包。全量构建后，使用已安装的 Google Chrome 运行下面的命令。也可通过 `R0_TEST_BROWSER` 指定兼容的 Chromium 可执行文件绝对路径。

```powershell
.\.venv311\Scripts\python.exe scripts\smoke.py
```

脚本启动临时管理器，检查状态接口和登录页，随后为每个示例创建独立的无头浏览器并通过本机 CDP 端口连接。示例使用内存中的页面，读到 `R0Browser example` 即为成功。脚本退出时关闭临时进程并清理临时数据。

| 语言 | 示例 |
| --- | --- |
| Python | [同步](../examples/python/basic.py) · [异步](../examples/python/async_basic.py) |
| JavaScript | [Playwright](../examples/js/playwright.mjs) · [Puppeteer](../examples/js/puppeteer.mjs) |
| .NET | [Playwright](../examples/dotnet/Program.cs) |

单独运行示例时，可以给 `R0BROWSER_CDP_URL` 设置自己已启动的本地浏览器调试地址。未指定该地址时，示例使用 SDK 的正常启动流程，需要具备相应账号和内核。若希望 JS、.NET 和 Python 使用本地构建的 CLI 及管理器开发目录，先在同一 PowerShell 窗口设置以下变量。

```powershell
$env:R0_CLI = (Resolve-Path .\.venv-sdk\Scripts\r0browser.exe).Path
$env:CLEARCOTE_MANAGER_DATA = Join-Path $PWD '.runtime\manager'
$env:R0_BROWSER_KERNELS_DIR = Join-Path $PWD '.runtime\kernels'
```

执行回归测试请使用开发环境的解释器。第一条命令包含管理器类型和单元测试、JS、.NET 8 以及 Python 回归。第二条还会运行 UI、已安装的 CLI、五个示例和 .NET 6 测试，需要 Chrome 和 .NET 6 运行时。加上 `--quick` 可跳过耗时较长的 Python 回归。`--jobs` 控制并行执行的 Python 测试进程数，默认值为 1。

```powershell
.\.venv311\Scripts\python.exe scripts\check_local.py
.\.venv311\Scripts\python.exe scripts\check_local.py --ui --net6 --jobs 6
```

## 许可与贡献

管理器自有代码采用 [MIT](../manager/LICENSE)。SDK 与 CLI 的自有部分沿用原许可。详见[许可范围](../LICENSES.md)、[第三方声明](../THIRD_PARTY_NOTICES.md)、[管理器依赖声明](../manager/THIRD_PARTY_NOTICES.md)和[本地开发约定](../CONTRIBUTING.md)。
