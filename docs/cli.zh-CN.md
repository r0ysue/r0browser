# R0Browser CLI 使用指南

[中文首页](../README.zh-CN.md) · [English](../CLI.md) · [Windows](#windows) · [Linux](#linux) · [首次运行](#首次运行) · [AI & 自动化](#ai-automation) · [命令速查](#命令速查) · [排错](#排错)

CLI 0.3.4 可以单独使用，也可以和桌面管理器共用环境。可先安装官网版并离线自检，再配置授权并下载浏览器内核。只运行命令行无需安装 Node.js、.NET 或桌面版。

| 目标 | 准备工作 |
| --- | --- |
| 查看帮助、检查依赖、管理本地分组 | 安装 CLI 即可。官网下载的包自带运行时 |
| 新建并启动浏览器环境 | 配置 `R0_API_KEY`，确认套餐有效且有可用名额，准备对应平台的浏览器内核 |
| 从已有管理器继续操作 | 使用相同的本机用户、服务模式和数据目录。先用 `info --quick` 和 `list` 检查 |
| 在服务器上执行任务 | 使用 `--headless`。有效授权、内核及其系统运行库仍然需要 |

**[官网 CLI 0.3.4](https://www.r0browser.com/download#cli-install)** · [Windows x64 EXE](https://www.r0browser.com/cli-packages/R0Browser-CLI-Setup-0.3.4-x64.exe) · [Windows x64 ZIP](https://www.r0browser.com/cli-packages/r0browser-cli-0.3.4-windows-x64.zip) · [Linux x64 tar.gz](https://www.r0browser.com/cli-packages/r0browser-cli-0.3.4-linux-x64.tar.gz)

选择一种方式即可。安装包包含 CLI 运行时，浏览器内核需单独下载。需要 Python SDK 时再按对应平台的源码步骤配置虚拟环境。

## Windows

### 官网安装器

Windows 10 1809 或更新的 x64 系统。在新的空目录打开 PowerShell。以下命令会下载安装器，校验成功后才启动。此版本未签名，请遵循 Windows 安全提示。

```powershell
& {
    $ErrorActionPreference = "Stop"
    $file = 'R0Browser-CLI-Setup-0.3.4-x64.exe'
    Invoke-WebRequest -Uri 'https://www.r0browser.com/cli-packages/R0Browser-CLI-Setup-0.3.4-x64.exe' -OutFile $file -ErrorAction Stop
    Invoke-WebRequest -Uri "https://www.r0browser.com/cli-packages/$file.sha256" -OutFile "$file.sha256" -ErrorAction Stop
    $expected = ((Get-Content -LiteralPath "$file.sha256" -Raw).Trim() -split '\s+')[0]
    if ($expected -notmatch '^[0-9a-f]{64}$' -or (Get-FileHash -LiteralPath $file -Algorithm SHA256 -ErrorAction Stop).Hash -ne $expected) {
        throw 'SHA-256 mismatch'
    }
    Start-Process -FilePath (Resolve-Path -LiteralPath $file).Path -Wait
}
```

勾选添加用户 PATH。默认安装到 `%LOCALAPPDATA%\Programs\R0Browser CLI`。安装后重新打开 PowerShell。

```powershell
Get-Command r0browser
r0browser --version
r0browser doctor --json
```

输出版本应为 0.3.4，离线自检应显示 `"ok": true`。现在可直接进入[首次运行](#首次运行)。升级时先退出 CLI，再运行新版安装器。可在 Windows 的“已安装的应用”中卸载。

### Windows 便携版

也可以只解压 ZIP。保留整个目录，包括 `_internal`。在新空目录执行以下命令。

```powershell
& {
    $ErrorActionPreference = "Stop"
    $file = 'r0browser-cli-0.3.4-windows-x64.zip'
    Invoke-WebRequest -Uri 'https://www.r0browser.com/cli-packages/r0browser-cli-0.3.4-windows-x64.zip' -OutFile $file -ErrorAction Stop
    Invoke-WebRequest -Uri "https://www.r0browser.com/cli-packages/$file.sha256" -OutFile "$file.sha256" -ErrorAction Stop
    $expected = ((Get-Content -LiteralPath "$file.sha256" -Raw).Trim() -split '\s+')[0]
    if ($expected -notmatch '^[0-9a-f]{64}$' -or (Get-FileHash -LiteralPath $file -Algorithm SHA256 -ErrorAction Stop).Hash -ne $expected) {
        throw 'SHA-256 mismatch'
    }
    $dest = Join-Path $env:LOCALAPPDATA 'Programs\r0browser-cli-0.3.4'
    if (Test-Path -LiteralPath $dest) { throw "Directory exists: $dest" }
    Expand-Archive -LiteralPath $file -DestinationPath $dest
    Set-Location -LiteralPath $dest
    .\r0browser.exe --version
    .\r0browser.exe doctor --json
}
```

之后用 `.\r0browser.exe` 代替本文中的 `r0browser`。更新时解压到新目录。卸载时删除对应的便携版目录，保留个人数据。

### 从源码安装或开发

以下步骤使用 PowerShell、Git 和 CPython 3.11 x64。已经克隆过仓库时直接进入仓库根目录，跳过克隆命令。

```powershell
git --version
py -3.11 --version
git clone https://github.com/r0ysue/r0browser.git
Set-Location .\r0browser
```

### 方式 A · 安装命令行

需要 Visual Studio Build Tools 中的「使用 C++ 的桌面开发」和 Windows SDK。最后一条路径设置仅影响当前终端。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\python.exe -m pip check
$env:Path = (Resolve-Path .\.venv\Scripts).Path + ";" + $env:Path
r0browser --version
r0browser doctor --json
```

新开 PowerShell 后，回到仓库根目录，再执行设置 `$env:Path` 的一行即可。也可以直接用 `.\.venv\Scripts\r0browser.exe list`。

### 方式 B · 直接运行源码

没有安装 C++ 编译工具时用这条路径。`-SkipFrontend` 跳过桌面前端构建。脚本创建的是 `.venv311`，与方式 A 的 `.venv` 不同。

```powershell
.\setup-manager.ps1 -SkipFrontend
$env:PYTHONPATH = (Resolve-Path .\packages\python).Path
$python = '.\.venv311\Scripts\python.exe'
& $python -m r0browser --version
& $python -m r0browser doctor --json
```

请留在仓库根目录。后文的 `r0browser` 在这种方式下写成 `& $python -m r0browser`。如果本机策略禁止执行 PowerShell 脚本，可以直接运行 `py -3.11 scripts\build_local.py --manager-only --skip-frontend` 来完成同一准备步骤。

## Linux

### 官网 Linux x64 包

使用 x86_64 和 glibc 2.28 或更高版本。在 Linux 文件系统的空目录中用普通用户运行 Bash。准备 curl、tar、gzip、coreutils 和系统运行库。Ubuntu 上请确认已安装 libstdc++6、libgcc-s1 和 zlib1g。先执行 `uname -m` 和 `getconf GNU_LIBC_VERSION` 确认系统版本。ARM64 和 musl 系统请勿使用此包。

```bash
(
  set -eu
  test "$(uname -m)" = x86_64
  file='r0browser-cli-0.3.4-linux-x64.tar.gz'
  dest="$HOME/.local/opt/r0browser-cli/0.3.4"
  mkdir -p "$HOME/.local/bin" "$HOME/.local/opt/r0browser-cli"
  curl --fail --location --show-error --output "$file" "https://www.r0browser.com/cli-packages/$file"
  curl --fail --location --show-error --output "$file.sha256" "https://www.r0browser.com/cli-packages/$file.sha256"
  sha256sum --check "$file.sha256"
  mkdir "$dest"
  tar -xzf "$file" --strip-components=1 -C "$dest"
  ln -sT "$dest/r0browser" "$HOME/.local/bin/r0browser"
) && export PATH="$HOME/.local/bin:$PATH"
```

看到校验成功后检查安装。

```bash
command -v r0browser
r0browser --version
r0browser doctor --json
```

把 `export PATH="$HOME/.local/bin:$PATH"` 加入 `~/.bashrc` 可在新终端直接使用。现在进入[首次运行](#首次运行)。无桌面系统请使用 `r0browser open --headless`。启动浏览器仍需系统图形库。

上面的安装步骤会保留已有的安装目录或命令。升级或卸载时先关闭 CLI，执行 `readlink "$HOME/.local/bin/r0browser"`。仅当链接指向本次安装的可执行文件时，才用 `unlink "$HOME/.local/bin/r0browser"` 移除链接。删除对应版本目录即可卸载，升级时再按新版说明安装。保留 `~/.local/share/r0browser` 中的账号和环境数据。

### 从源码安装或开发

想在干净的虚拟机里逐步验证安装、打开网页和清理环境，可以直接使用 [Ubuntu 虚拟机测试步骤](cli-linux-vm.zh-CN.md)。

以下用 Ubuntu 24.04 x86_64、Python 3.12 和 Bash 举例。建议把仓库和虚拟环境都放在 Linux 文件系统中。WSL 用户先在 PowerShell 执行 `wsl.exe -d Ubuntu`，再运行下列 Bash 命令。Windows 虚拟环境不能直接在 Linux 中使用。

```bash
uname -m
python3 --version
git --version
git clone https://github.com/r0ysue/r0browser.git
cd r0browser
python3 -m venv .venv
source .venv/bin/activate
python -m pip --version
```

使用 Python 3.11 或更高版本。Ubuntu 若提示缺少 `ensurepip`，先安装与当前 Python 匹配的 venv 包，例如系统 Python 对应的 `python3-venv`，再重新创建虚拟环境。使用 Ubuntu 24.04 的系统 Python 时，可以按需运行 `sudo apt install git python3-venv python3-dev build-essential` 补齐方式 A 的依赖。

### 方式 A · 安装命令行

需要 GCC 和对应版本的 Python 开发头文件。Ubuntu 使用系统 Python 时，常用的开发包是 `build-essential` 和 `python3-dev`。在激活的虚拟环境内运行下列命令。

```bash
python -m pip install .
python -m pip check
r0browser --version
r0browser doctor --json
```

下次进入仓库后执行 `source .venv/bin/activate`，或直接用 `.venv/bin/r0browser list`。安装时使用的 `.` 代表当前 GitHub 源码目录。

### 方式 B · 直接运行源码

保留上面创建并激活的虚拟环境，在仓库根目录运行下列命令。

```bash
python -m pip install -r manager/requirements.txt
export PYTHONPATH="$PWD/packages/python"
python -m r0browser --version
python -m r0browser doctor --json
```

请留在仓库根目录，后文的 `r0browser` 换成 `python -m r0browser`。只运行 CLI 无需执行构建桌面管理器的 `setup-manager.sh`。

## 首次运行

### 1. 检查安装和数据目录

```sh
r0browser --help
r0browser doctor --json
r0browser info --quick --json
r0browser list --json
```

- `doctor` 默认离线检查。`"ok": true` 说明找到了运行时和 Playwright。账号和内核由后面的完整检查验证。
- `info --quick` 读取本地状态。核对 `data_dir`、`signed_in`、`kernel_available` 和 `next`。
- 新用户看到 `{"profiles": []}` 是正常的。已有环境却看不到时，先核对目录，避免重复创建。

| 启动方式 | 默认数据目录 | 默认内核目录 |
| --- | --- | --- |
| Windows CLI / 安装版管理器 | `%APPDATA%\r0browser` | `%APPDATA%\r0browser\cwd_global` |
| Linux CLI | `~/.local/share/r0browser` | `~/.local/share/r0browser/cwd_global` |
| 仓库中的管理器启动脚本 | `.runtime/manager` | `.runtime/kernels` |

Linux 设有 `XDG_DATA_HOME` 时用它代替 `~/.local/share`。在 CLI 和管理器共用目录时，登录状态和环境列表也共享。请勿把密钥或账号文件复制到其他机器。

<details>
<summary>可选 · 把 CLI 指向源码管理器，或创建独立试用目录</summary>

在仓库根目录选择所在系统的一组命令，在首次登录前运行。若只想隔离测试，可把下列两个路径分别换成 `.runtime/cli-test/data` 和 `.runtime/cli-test/kernels`。之后的每个终端都需要使用相同的设置。

```powershell
$env:CLEARCOTE_MANAGER_DATA = Join-Path $PWD '.runtime\manager'
$env:R0_BROWSER_KERNELS_DIR = Join-Path $PWD '.runtime\kernels'
```

```bash
export CLEARCOTE_MANAGER_DATA="$PWD/.runtime/manager"
export R0_BROWSER_KERNELS_DIR="$PWD/.runtime/kernels"
```

</details>

### 2. 使用 API Key 并准备内核

先确认 `r0browser agent --help` 可用。若当前安装包不支持此命令，请使用含此功能的源码构建和对应的 API 服务。在个人中心复制 API Key，使用系统环境变量或凭据管理器向执行命令的终端注入 `R0_API_KEY`。重新打开终端和 Agent。不要在聊天、命令历史或项目文件中写入密钥。

```sh
r0browser auth status --json
r0browser init --json
r0browser doctor --full --json
```

已提供 Key 时，不需要邮箱和密码。Key 失效、套餐到期、设备被撤销或目录属于其他账号时，CLI 会停止操作。切换账号请使用独立的 `CLEARCOTE_MANAGER_DATA` 目录。没有提供 Key 时仍可复用已有管理器会话或主动选择兼容登录。

`init` 会核对账号、检查套餐并准备当前平台的浏览器内核。需要为首次下载预留时间时，使用 `r0browser init --timeout 600`。它不会自动创建浏览器环境。

`doctor --full` 会检查登录、套餐、内核、在线目录与存储。未登录或尚未安装内核时它可以返回退出码 1，即便前面的离线检查已经成功。可以用 `r0browser kernel check` 查看可用版本，用 `r0browser install --print-path` 安装推荐稳定版并显示可执行文件路径。

### 3. 创建并打开一个环境

选择下面任一路径即可。每个新环境会占用一个实例名额，正常关闭保留环境及本地数据。

**快速打开**适合希望交互确认的用户。

```sh
r0browser list
r0browser open
```

没有环境时，`open` 会询问是否创建首个环境。已有多个环境时，请用编号或唯一名称明确指定。无桌面的 Linux 服务器可以用 `r0browser open --headless`。

**指定名称和起始页**适合复现以下测试。已有同名环境时，跳过创建步骤。

```sh
r0browser env create --name CLI-Quickstart --group CLI-QA --url https://example.com --headless --no-geo
r0browser list --json
r0browser open CLI-Quickstart
r0browser list --status running
```

`--headless` 在创建时会保存为环境配置，`--no-geo` 跳过创建时的自动位置查询。启动后应看到 `running`。无窗口模式不会弹出桌面窗口。希望打开可见窗口时，在创建时省略 `--headless`。

### 4. 查看、关闭和重新使用

下文的 `ID` 代表 `list` 中的环境编号。普通环境命令可使用不重复的编号前缀，Agent 建议使用 `list --json` 中的完整 `id`。请勿原样输入 `ID`。

```sh
r0browser env show ID
r0browser list --group CLI-QA --stats
r0browser log list --limit 5
r0browser stop ID --wait
r0browser env edit ID --note QA-verified
r0browser start ID --wait
r0browser list --search QA-verified
```

先停止再编辑。`--wait` 等待操作完成，最后用 `list` 核对状态。对已停止的环境使用 `r0browser open ID --headless` 或 `r0browser open https://example.com --profile CLI-Quickstart`，启动参数只影响这一次。

<a id="ai-automation"></a>

## AI & 自动化

第一次使用请先看 [AI & 自动化快速开始](agent-quickstart.zh-CN.md)，按三步完成安装、授权和首次任务。

在实际运行 Agent 的机器上配置 `R0_API_KEY`。准备好内核后，复制下方指令。可选导出 `SKILL.md`，内容不含 Key。

> 用 R0Browser 操作浏览器。先运行 r0browser agent --json 检查授权与能力，按需运行 r0browser agent describe 操作名 --json 查询参数。优先复用我指定的环境，不要输出密钥。创建环境、付款、发布或删除前先向我确认。

```sh
r0browser agent --json
r0browser agent describe browser.click --json
r0browser list --json
r0browser open PROFILE_ID --json
r0browser browser connect PROFILE_ID --json
r0browser browser navigate --session SESSION_ID --url https://example.com --json
r0browser browser snapshot --session SESSION_ID --json
r0browser stop PROFILE_ID --wait --json
```

`agent --json` 只读检查当前版本、授权和内核。检查 `schema_version` 为 `1`，授权状态为 `ready` 后再继续。将 `PROFILE_ID` 和 `SESSION_ID` 替换为实际返回值。输入敏感字段时使用 `browser fill --value-stdin`，避免把值写入进程参数。快照和截图可能包含网页隐私，请只分享需要的内容。

本机会话按数据目录隔离，空闲 15 分钟后过期。每个环境同时允许一个 CLI 操作会话。「AI & 自动化」中的暂停和接管在当前操作结束后生效。允许移交后，新对话使用同一 Key 和目录运行 `r0browser task resume TASK_ID --json`。取得新会话后先读取快照，旧会话失效。结束任务保留窗口，`stop` 关闭环境。

## 日常操作

### 分组和代理

```sh
r0browser group add Demo
r0browser group list
r0browser group rename GROUP_ID Demo-QA
r0browser proxy parse http://127.0.0.1:18080
r0browser proxy add --name LocalDemo --server http://127.0.0.1:18080
r0browser proxy list
r0browser proxy update PROXY_ID --name Demo2
```

`GROUP_ID` 和 `PROXY_ID` 取自对应的列表。保存条目仅验证配置，示例端口不会自动启动代理服务。连接检查需要自己可用且获准使用的代理。不要把含密码的地址或命令历史公开。删除示例条目前请确认编号和引用情况，使用 `group delete GROUP_ID` 或 `proxy delete PROXY_ID`。

### 检测与导出

```sh
r0browser env check ID --budget 60 --output-dir ./reports --json
r0browser env export --ids ID --json
```

`env check` 会把运行中环境的现有标签页导航到 BrowserScan 和 LeakDig。使用专门测试环境并先保存页面工作。`--budget` 是每个站点的等候秒数。核对 `sites` 里的分数、是否还有待完成的检查和截图路径。超时、空分数或页面仍在分析时，不要仅凭成功退出就断定通过。

`env export` 返回配置文件的实际路径。通常写入用户下载目录，无法创建目录时回退到数据目录。配置不包含 Cookie 和代理密码，仍可能包含代理地址、用户名、网址、位置等信息。`env import FILE` 会创建新环境，运行前确认名额，完成后同时检查 `created` 与 `failed`。`env copy ID` 同样会创建新环境。

### 关闭、删除与退出账号

- **保留环境，下次继续**时执行 `r0browser stop ID --wait`，检查状态为 `stopped`，再按需启动。
- **只清理本次测试环境**时，确认它已停止，用 `r0browser env show ID` 复核名称，再执行 `r0browser env delete ID` 并阅读确认提示。删除会释放实例名额，本机浏览器数据目录可能仍保留。不要对不确定的编号使用 `--yes`。
- `r0browser logout` 会退出相同数据目录下共享的登录状态，日常桌面版也可能受影响。临时测试账号可在清理后用 `r0browser info --quick --json` 确认 `signed_in` 为 `false`。

## 命令速查

| 任务 | 常用命令 | 如何判断 |
| --- | --- | --- |
| 登录与诊断 | `login`、`init`、`doctor`、`doctor --full`、`status --quick` | `status` 与 `info` 是同一入口，完整检查需要联网 |
| 账号 | `account info`、`account mode get`、`account trial` | 使用自己的账号。注册、发送验证码、重置密码会产生真实操作 |
| 环境 | `env list`、`env create`、`env show`、`env edit`、`env start`、`env stop` | `list`、`start`、`stop` 也可以作为顶层命令 |
| 浏览器连接 | `env show ID --cdp` | 读取运行中的本机 CDP 地址，详见 [Python 示例](../README.zh-CN.md#用-python-查看已打开的标签页) |
| 环境维护 | `env check`、`env export`、`env import`、`env copy`、`env delete` | 复制或导入会新增环境，删除会改变实例占用 |
| 分组与代理 | `group list`、`proxy list`、`proxy sites`、`proxy check --help` | 检查代理与保存代理是两个操作 |
| 浏览器内核 | `kernel list`、`kernel check`、`install`、`update` | `install` 选推荐稳定版，`update` 选最新稳定版 |
| 桌面客户端 | `client status`、`client check` | 查看桌面更新，与 CLI 自身版本分开 |
| 日志和缓存 | `log list --limit 10`、`cache list`、`cache size`、`cache clean --dry-run` | 先预览清理候选项，再决定是否删除 |
| Agent | `agent`、`agent describe`、`browser`、`task resume` | 使用相同的 Key、服务模式和数据目录 |
| 套餐与扩容 | `billing status`、`billing plans`、`expansion list` | 下单、支付和扩容有真实业务影响，无需在入门时执行 |

运行 `r0browser --help` 查看总览，`r0browser env --help` 查看命令组，`r0browser env create --help` 查看参数。`r0browser --lang zh --help` 使用中文，`--lang en` 切换到英文。CLI 按 UTF-8 输出。自动化时建议使用 `--json` 并检查进程退出码。

## 排错

| 现象 | 怎么处理 |
| --- | --- |
| 找不到 `r0browser` | 在当前终端重新激活虚拟环境，或使用虚拟环境内的完整路径。源码模式用对应的 `python -m r0browser` |
| `No module named r0browser` 或找不到管理器 | 确认当前路径是仓库根目录，检查解释器和 `PYTHONPATH`。安装包用户请用该虚拟环境的 `python -m pip check` |
| 构建原生模块时提示找不到编译器或 `Python.h` | 安装对应版本的开发工具，或改用直接运行源码的方式 |
| `AUTH_REQUIRED` | 在实际执行 CLI 的终端配置 `R0_API_KEY` |
| `CONFIRMATION_REQUIRED` | 先用交互模式核对操作。脚本中仅在明确接受相应后果时添加 `--yes` |
| `doctor` 成功但 `doctor --full` 失败 | 分别核对 `account_verified`、`plan_active`、`storage_writable`、`catalog_available`、`kernel_available` 和 `next` |
| Linux 未出现窗口 | 检查是否使用了 `--headless`，可见窗口需要桌面显示服务。用 `r0browser install --print-path` 确认内核路径；命令可能先下载内核 |
| 下载较慢或目录访问失败 | 用 `kernel check` 核对平台与版本，再检查网络及代理。WSL 与 Windows 的回环地址和代理配置可能不同 |
| `SESSION_EXPIRED` | 确认环境仍在运行，重新连接并读取快照 |
| `PROFILE_BUSY` | 当前环境已有任务，请到「AI & 自动化」暂停、接管或移交 |
| `RESULT_UNKNOWN` | 先核对页面和操作结果，避免重复提交 |

退出码 `0` 表示命令成功，`1` 表示运行失败或未满足使用条件，`2` 表示参数错误。PowerShell 看 `$LASTEXITCODE`，Bash 看 `$?`。`doctor --full --json` 失败时报告仍可能出现在标准输出。
