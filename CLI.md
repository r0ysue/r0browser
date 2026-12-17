# R0Browser CLI and Python SDK

[简体中文](https://github.com/r0ysue/r0browser/blob/main/docs/cli.zh-CN.md) · [Windows](#windows) · [Linux](#linux) · [First run](#first-run) · [Command reference](#command-reference)

Use the CLI to manage local browser profiles and the Python SDK to work with their tabs. Both run without the desktop Manager. Each profile keeps its own cookies, site data and settings on this computer.

**Choose one setup path.** The standard installation builds native extension modules and installs the `r0browser` command in a virtual environment. The source alternative runs directly from the checkout. Both need access to Python dependencies on first install. Neither requires Node.js or a browser engine for the offline check.

## Windows

Tested on Windows x64 with CPython 3.11. Install Git, Python 3.11 x64 with the Python launcher, Visual Studio Build Tools with **Desktop development with C++**, and the Windows SDK. In PowerShell, run:

```powershell
git clone https://github.com/r0ysue/r0browser.git
Set-Location .\r0browser
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
$env:Path = (Resolve-Path .\.venv\Scripts).Path + ";" + $env:Path
r0browser --version
r0browser doctor --json
```

In a new terminal, return to the checkout and repeat the `$env:Path` line, or call `.\.venv\Scripts\r0browser.exe` directly.

### Windows source alternative

With Git and CPython 3.11, you can skip the C++ toolchain. Start in a fresh directory or skip the first two lines if you are already in the checkout.

```powershell
git clone https://github.com/r0ysue/r0browser.git
Set-Location .\r0browser
py -3.11 -m venv .venv-src
.\.venv-src\Scripts\python.exe -m pip install -r .\manager\requirements.txt
$env:PYTHONPATH = "$PWD;$PWD\packages\python"
.\.venv-src\Scripts\python.exe -m r0browser doctor --json
```

For the rest of this guide, replace `r0browser` with `.\.venv-src\Scripts\python.exe -m r0browser`. Repeat the `PYTHONPATH` line when you reopen PowerShell.

### Existing Windows packages

If you already have a standalone Windows CLI installer, check its SHA-256 against the publisher's checksum, install it and open a new PowerShell window. For a portable CLI ZIP, extract the whole archive, keep `_internal` beside the executable and use `.\r0browser.exe` in the extracted directory. Both packages download the browser engine separately. Continue with [First run](#first-run).

## Linux

Tested on Ubuntu 24.04 x86_64 with CPython 3.12. Use Python 3.11 or later with venv, matching development headers and GCC. On Ubuntu 24.04, install missing prerequisites with `sudo apt install git python3-venv python3-dev build-essential`. Run the following as your regular user in Bash.

```bash
git clone https://github.com/r0ysue/r0browser.git
cd r0browser
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
r0browser --version
r0browser doctor --json
```

Repeat `source .venv/bin/activate` from the checkout in each new shell.

### Linux source alternative

With Git, Python 3.11 or later and venv, you can skip GCC and the Python development headers. Skip the first two lines if you are already in the checkout.

```bash
git clone https://github.com/r0ysue/r0browser.git
cd r0browser
python3 -m venv .venv-src
source .venv-src/bin/activate
python -m pip install -r manager/requirements.txt
export PYTHONPATH="$PWD:$PWD/packages/python"
python -m r0browser doctor --json
```

Use `python -m r0browser` in place of `r0browser` below. Repeat the activation and `export` lines in each new shell.

## First run

**No account needed for the offline check.** An `"ok": true` result from `doctor --json` means Python can locate the runtime and Playwright modules. It does not verify a login, install a browser or launch one.

When you are ready to launch a profile, connect to the internet and sign in with an active plan.

```sh
r0browser init
r0browser list
r0browser open
```

1. `init` checks for an existing Manager sign-in, offers sign-in or registration if needed, and downloads the browser engine if missing. This download is separate from the Python package.
2. `list` shows your local profiles. On the first `open`, the CLI asks before creating a profile that takes a plan slot.
3. With multiple profiles, replace `ID` below with a running or stopped profile's ID from `list`. Closing a profile preserves its data.

```sh
r0browser open ID
r0browser stop ID --wait
```

On a server without a graphical desktop, use `r0browser open --headless` for the first launch or `r0browser open ID --headless` for a stopped profile. A URL or `--headless` passed to `open` applies to that launch only.

### Sign-in options

Use `r0browser login` for email sign-in. If your deployment supports browser approval, `r0browser login --browser` accepts a one-time code in the local terminal. For unattended sign-in, pass `--email` and inject `R0_ACCOUNT_PASSWORD` from a secret store. Keep passwords and tokens out of command history and logs. `logout` also signs Manager out when it shares the same data directory.

## Command reference

Use `r0browser --help` to list commands and `r0browser env create --help` to inspect a particular action. Replace placeholders such as `ID` and `ASSET_ID` before running a command.

| Task | Commands and effects |
| --- | --- |
| Check the installation | `doctor` runs offline. `doctor --full` checks the account, storage, engine and online catalog. `doctor --fix` can install a replacement engine after confirmation. |
| Inspect local state | `info --quick` reads saved sign-in state. `info` (also `status`) checks the account. `log list` shows recent local activity. |
| Manage profiles | `list --json`, `env show ID`, `env create --name "Project" --headless`, `open ID`, `stop ID --wait`. Creating, copying or importing profiles can use plan slots. |
| Launch a URL | `open https://example.com --profile "Project" --headless` accepts a unique name or ID. Stop a running profile before changing launch options. |
| Organize profiles | `group list` and `proxy list` show saved entries. `proxy check` can send traffic through a configured proxy. |
| Manage engines | `install` selects the recommended stable engine. `update` selects the newest stable engine. `install --version X.Y.Z.W` requests a specific version. `install --print-path` prints the executable path. |
| Inspect downloads | `kernel list` and `kernel check` query the release catalog. `kernel download ASSET_ID` waits for the download and installation to finish. `client status` refers to the desktop application. |
| Inspect disk usage | `cache size` and `cache list` inspect storage. Preview with `cache clean --dry-run`. `cache clean` deletes eligible downloads and keeps installed engines and profiles. |
| Check a subscription | `account info`, `billing status` and `expansion list` query your account. Order and checkout actions can create real orders or initiate payment. |

### Check a running profile

```sh
r0browser env check ID --json --output-dir ./reports
```

Use a dedicated test profile. This command navigates an existing tab to BrowserScan and LeakDig, reports page readings and site results, and attempts to save screenshots. The default wait budget is 300 seconds per site. Site results may be incomplete or unavailable. A successful command alone does not mean the sites reported a particular score. Redact IP addresses and other personal information before sharing reports or screenshots.

### Local MCP clients

```sh
r0browser mcp tools
r0browser mcp config --json
```

If Manager is running, use its MCP endpoint. Otherwise, start `r0browser serve --port 0` and leave it running. In a second terminal using the same data directory, run `r0browser mcp config --port PORT --json` with the port printed by the server. Use that same port for session commands. Press Ctrl+C in the server terminal to stop it.

The default JSON configuration omits the token. Explicit client exports such as `--format codex` and `--show-token` reveal it. Keep them private. Even read-only tools such as `profile_list` can return profile notes, tags and URLs.

### Scripting

`--json` writes results to stdout and errors to stderr. Check the exit status as well as the output. A failed `doctor` check still prints its report to stdout. Exit codes are 0 for success, 1 for runtime failures, 2 for usage errors and 130 for interruption. Select `--lang en` or `--lang zh`, or set `R0_LANG`. Terminal output is UTF-8.

## Python SDK

Use the same Python environment as the CLI. A standalone CLI executable alone does not install the Python package. To read titles from an existing profile, run `r0browser env show ID --cdp`. Paste its local debugging URL when prompted. Keep the URL private because it grants control of the browser.

```python
from r0browser import connect

url = input("CDP URL: ").strip()
if not url:
    raise SystemExit("Enter the CDP URL of a running profile")

with connect(cdp_url=url) as browser:
    for page in browser.context().pages:
        print(page.title())
```

To launch a separate browser after sign-in and engine setup, use `launch`. If `R0BROWSER_CDP_URL` is set, the SDK will connect to that browser instead.

```python
from r0browser import launch

with launch() as browser:
    page = browser.new_page()
    page.goto("https://example.com")
    print(page.title())
```

## Troubleshooting

- **Command not found.** Reopen the virtual environment or use its Python interpreter with `-m r0browser`. For a source checkout, set `PYTHONPATH` from the repository root as shown above.
- **Compilation failed.** Check that the development headers and compiler match your Python installation, or use the source alternative in a fresh virtual environment.
- **Manager shows profiles but the CLI list is empty.** The installed desktop app and CLI normally share a user directory. The source Manager scripts use `.runtime/manager` and `.runtime/kernels` in the checkout. Set `CLEARCOTE_MANAGER_DATA` and `R0_BROWSER_KERNELS_DIR` to those absolute paths in the CLI terminal only when using that source Manager. On Linux the default data directory is `$XDG_DATA_HOME/r0browser` or `~/.local/share/r0browser`, with engines under `cwd_global`.
- **No CDP URL.** Start the profile and wait until it is running. The Manager HTTP port (19740 by default) is separate from the browser debugging endpoint.
