# R0Browser CLI and Python SDK

Manage local browser profiles from PowerShell, Python or a local MCP client.
A profile keeps its own sign-in sessions on this computer. R0Browser Manager and
the CLI use the same account and plan.

## Windows x64 quick start

You can [run the CLI from source with Python 3.11](https://github.com/r0ysue/r0browser/blob/main/README.en.md#cli-quick-start).
If you have the Windows x64 CLI installer (EXE), verify its SHA-256,
run Setup, then open a **new** PowerShell window. Setup
adds the CLI to your user PATH. No Python or desktop Manager is required.

```powershell
r0browser init
r0browser open
```

`init` checks your Manager login and current kernel. On a new computer,
choose email sign-in, browser approval or registration. Browser approval
requires a matching website and API. Use the code within two minutes, once,
and only in the local terminal. You can also run `r0browser login --browser`.
If the site lacks this option, use `r0browser login` with email.

The first `open` asks before creating a profile that uses a plan slot.
If you have several profiles, run `r0browser list` and then `r0browser open ID`.
Use `r0browser logout` to sign out of the shared account.

For a portable installation, extract the **entire** ZIP. Keep `_internal` next
to the executable. Run the commands from the extracted folder, replacing
`r0browser` with `.\r0browser.exe`. Both builds download the browser engine separately.

## Python

Choose a binary wheel for your CPython version and operating system. For the
Windows x64 CPython 3.11 download run the following in the download folder.

```powershell
py -3.11 -m pip install .\r0browser-0.3.0-cp311-cp311-win_amd64.whl
py -3.11 -m r0browser init
```

Once the package is on your package index, `python -m pip install r0browser`
selects the matching wheel. `python -m r0browser` works when the Python Scripts
directory is outside PATH. Sign in before running a script. A first browser
launch requires an internet connection and valid authorization.

```python
from r0browser import launch

with launch() as browser:
    page = browser.new_page()
    page.goto("https://example.com")
    print(page.title())
```

## Profiles and automation

```powershell
r0browser env create --name "Project" --headless
r0browser list --json
r0browser open https://example.com --profile "Project" --headless
r0browser stop ID --wait
r0browser info
r0browser mcp tools
```

Replace ID with the ID of your profile. Closing the browser keeps the
profile. Use `r0browser serve` to start a local HTTP and MCP server. If
Manager is already open, use its MCP endpoint. Run session commands in a
second terminal against the same service and port. Keep the MCP token private.
JSON configuration hides credentials by default. Only use `--show-token` or
the explicit client exports such as `--format codex` in a trusted terminal.

- `open` accepts a profile ID or unique name. A URL and `--headless` apply to one launch. Stop a running profile before changing those options.
- `doctor` checks dependencies offline. `doctor --full` also checks storage, the release catalog and account. `doctor --fix` offers to repair the default kernel. A failed check returns a report on stdout and exits with 1.
- `info` shows the default kernel, the SDK path and account status. `info --quick` uses saved login state without contacting the account service.
- `cache size` and `cache list` inspect disk usage. Preview with `cache clean --dry-run` before running `cache clean`. Installed kernels and profiles are preserved.
- `install` selects the recommended stable kernel. `update` selects the newest stable kernel. To pin a version, use `install --version X.Y.Z.W`.
- `kernel download ASSET_ID` waits for completion. The existing `--wait` option still works.
- `install --print-path` prints just the executable path. SDKs prefer an explicit path or version, then the Manager selection and then the newest usable installation.
- `--json` writes results to stdout and errors to stderr. Failures include `code`, `error` and `exit_code`. Exit codes are 0 for success, 1 for runtime errors, 2 for usage errors and 130 for interruption.
- Choose `--lang en` or `--lang zh`, or set `R0_LANG`. Terminal output is UTF-8.
- For unattended login pass `--email` and inject `R0_ACCOUNT_PASSWORD` from your secret store. Do not commit passwords or tokens.

## 中文快速入门

Windows x64 用户可以[用 Python 3.11 从源码运行 CLI](https://github.com/r0ysue/r0browser#cli-快速上手)。
如果已有 CLI 安装器（EXE），核对 SHA-256 并安装后，重新打开 PowerShell，运行 `r0browser init`，再运行 `r0browser open`。
初始化会复用管理器的登录状态和内核，也可选择邮箱登录、浏览器授权或注册。网页授权码仅可使用一次，须在两分钟内粘贴到本机终端。
用 `info --quick` 快速查看本机状态，用 `doctor --full` 联网诊断，用 `cache clean --dry-run` 预览可释放的空间。
也可完整解压 ZIP，在解压目录把命令中的 `r0browser` 换成 `.\r0browser.exe`。
首次创建环境会占用一个实例名额，命令会先询问。
已有多个环境时，用 `list` 查询编号，再用 `open ID` 启动。
使用 `--lang zh` 或设置 `$env:R0_LANG="zh"` 可切换到中文。

[Fingerprint checks](https://github.com/r0ysue/r0browser/blob/main/README.en.md#fingerprint-results) · [Manager guide](https://www.r0browser.com/docs)
