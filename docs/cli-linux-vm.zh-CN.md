# 在 Ubuntu 虚拟机验收 R0Browser CLI

[CLI 指南](cli.zh-CN.md) · [中文首页](../README.zh-CN.md)

用一台干净的 **Ubuntu 24.04 x86_64** 虚拟机和普通用户，在 Bash 中逐段执行。示例使用无窗口模式，也适用于没有桌面的虚拟机。第 1 至 3 步不需要账号。第 4 步需要测试账号，第 5 步会占用一个环境名额，第 7 步释放它。

**通过标准**是能用同一个环境打开示例页，读到标题，停止后再启动，最后清空测试列表并退出账号。命令失败时先检查结果，尤其不要重复执行创建命令。

只验收官网安装包时，按 [Linux 便携包](cli.zh-CN.md#linux) 在空目录下载并校验，运行 `r0browser --version` 和 `r0browser doctor --json`。下方完整流程还会通过 Python SDK 检查实际网页，需要另外安装源码及 Python 依赖。在同一终端激活虚拟环境后，命令默认使用该环境中的版本。

## 1. 准备虚拟机

只在安装系统依赖时使用 `sudo`。使用虚拟机内的 Linux 终端和文件系统。以下假设 `~/r0browser-vm` 尚不存在。

```bash
uname -m
cat /etc/os-release
sudo apt update
sudo apt install -y git python3-venv python3-dev build-essential
python3 --version
cd "$HOME"
git clone --depth 1 https://github.com/r0ysue/r0browser.git r0browser-vm
cd "$HOME/r0browser-vm"
git rev-parse --short HEAD
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
python -m pip check
command -v r0browser
```

确认架构为 `x86_64`，`pip check` 没有报告依赖冲突，命令路径以 `/r0browser-vm/.venv/bin/r0browser` 结尾。若编译失败，先看[源码运行方式](cli.zh-CN.md#linux)。

## 2. 隔离数据并检查 CLI

在仓库内使用独立的测试数据和内核目录。中途关闭终端后，重新执行下列整段，再用 `list` 找回测试环境。不要重新克隆、注册或创建环境。

```bash
cd "$HOME/r0browser-vm"
source .venv/bin/activate
export CLEARCOTE_MANAGER_DATA="$PWD/.runtime/vm-test/data"
export R0_BROWSER_KERNELS_DIR="$PWD/.runtime/vm-test/kernels"
export R0_LANG=zh
r0browser --version
r0browser doctor --json
r0browser info --quick --json
r0browser list --json
r0browser mcp tools --json
```

新目录应显示 `"ok": true`、`"signed_in": false` 和空的 `profiles` 列表。核对 `data_dir` 和上面的路径一致。`mcp tools` 应返回工具列表。这一步通过说明 CLI 及依赖已就绪。

## 3. 单独验证内核下载

```bash
r0browser kernel check --json
r0browser install --timeout 600 --print-path
r0browser info --quick --json
```

在线目录应包含适合 Linux 的版本，下载完成会显示可执行文件的路径，最后应看到 `"kernel_available": true`。若出现连接超时或 `release_error`，检查虚拟机的联网、DNS、系统时间和代理设置。此时还不用输入密码。

## 4. 通过 API Key 核对套餐

```bash
r0browser auth status --json
r0browser init --json --timeout 600
r0browser doctor --full --json
```

先把测试账号的 Key 注入虚拟机的 `R0_API_KEY` 环境变量。检查 `signed_in`、`account_verified`、`plan_active`、`kernel_available` 以及 `catalog_available`。完整检查通过且套餐还有名额时再继续。不要把密码、令牌、调试地址或完整账号输出发到公开渠道。

## 5. 创建一个环境并打开网页

**只执行一次**下面的创建命令。即使连接中断，也先用 `r0browser list --json` 确认是否已经创建。

```bash
r0browser env create --name VM-Smoke --url https://example.com --headless --no-geo
r0browser list --json
```

确认列表中只有本次创建的 `VM-Smoke`。以下命令取出它的完整编号。终端重开后也可单独重复这一行。如果报错或编号为空，先检查列表，暂停后续操作。

```bash
ID=$(r0browser list --json | python -c 'import json,sys; p=json.load(sys.stdin)["profiles"]; assert len(p)==1 and p[0]["name"]=="VM-Smoke"; print(p[0]["id"])')
```

```bash
r0browser env show "$ID"
r0browser open VM-Smoke
r0browser list --status running
r0browser env show "$ID" --cdp
```

应看到 `running` 和本机 CDP 地址。`--headless` 模式不会弹窗。下面用同一个虚拟环境的 Python SDK 核对实际页面，避免仅凭进程状态判断成功。

```bash
r0browser env show "$ID" --cdp --json | python -c '
import json, sys
from r0browser import connect

with connect(cdp_url=json.load(sys.stdin)["cdp"]) as browser:
    pages = browser.context().pages
    titles = [page.title() for page in pages]
    print(titles)
    if "Example Domain" not in titles:
        raise SystemExit("Check the page and network, then retry this step")
'
```

如果刚启动时页面还在加载，等几秒再执行读取标题的命令。也可以在虚拟机浏览器中确认能否访问 [example.com](https://example.com/)。

## 6. 验证停止、修改和再次启动

```bash
r0browser stop "$ID" --wait
r0browser env show "$ID"
r0browser env edit "$ID" --note VM-verified
r0browser list --search VM-verified
r0browser start "$ID" --wait
r0browser list --status running
r0browser log list --limit 5
```

确认同一个编号先变成 `stopped`，改备注后能搜到，再次启动后为 `running`。可在这时按 [AI & 自动化接入步骤](cli.zh-CN.md#ai-automation) 操作。

## 7. 释放名额并退出

```bash
r0browser stop "$ID" --wait
r0browser env show "$ID"
```

核对名称确实为 `VM-Smoke`、编号无误且状态为 `stopped`，再单独运行删除命令并按提示确认。若第 5 步创建后启动失败，也要在退出账号前检查并清理已停止的测试环境。

```bash
r0browser env delete "$ID"
```

```bash
r0browser list --json
r0browser logout
r0browser info --quick --json
```

最终应看到空列表、`"environments": 0` 和 `"signed_in": false`。若删除失败，先检查网络和登录状态并重新核对列表。先释放名额，再还原虚拟机快照。删除环境不会清除所有本地缓存。

## 失败时记录什么

保留系统版本、`git rev-parse --short HEAD`、`r0browser --version`、失败的命令和脱敏错误。要查看退出码，紧接失败命令运行 `echo "$?"`。

- 找不到 Python 虚拟环境时，确认安装了 `python3-venv`。编译提示缺少 `Python.h` 时检查 `python3-dev` 与解释器版本。
- `doctor` 通过但 `doctor --full` 失败时，先分辨哪一项为 `false`。`catalog_available` 代表在线目录，`kernel_available` 代表本地内核。两者结果可以不同。
- 已下载内核但无法启动时，用 `r0browser install --print-path` 取路径。对该官方内核运行 `ldd /实际路径/chrome`，检查含 `not found` 的行，按发行版补齐运行库后重试。请用普通用户执行 CLI。
- 需要更多操作示例时，查阅[命令速查](cli.zh-CN.md#命令速查)和[排错](cli.zh-CN.md#排错)。
