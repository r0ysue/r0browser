# R0Browser CLI and Python SDK

[简体中文](https://github.com/r0ysue/r0browser/blob/main/docs/cli.zh-CN.md) · [Windows](#windows) · [Linux](#linux) · [First run](#first-run) · [Command reference](#command-reference)

Use the CLI to manage local browser profiles and the Python SDK to work with their tabs. Both run without the desktop Manager. Each profile keeps its own cookies, site data and settings on this computer.

### Service region in the new client

New installations start on International. Run `r0browser account mode` to check the selected service. The Manager and CLI offer a China option only when the operating system uses both a mainland China time zone and Simplified Chinese display language. In any other configuration a saved China selection is ignored and an explicit China request fails before connecting. The application language and IP address do not affect this decision.

On eligible machines, `r0browser account mode set cn` saves China and `r0browser account mode set global` saves International. To select a service for a single command, use `--region cn` or `--region global`. Scripts can set `R0_REGION=cn` or `R0_REGION=global`. Use a separate API key for each service. Switching regions keeps the other region's accounts, profiles and proxies on disk.

For China, Manager and CLI probe `api.r0browser.com` and `api-global.r0browser.com` without credentials and use the first healthy endpoint for sign-in and launch authorization. Both serve the same China account. The origin in `account mode` remains the canonical service address. International accounts use only `api.r0browser.dev`. Payments and downloads keep their existing endpoints.

Use `cn` in commands and scripts. Both `cloud-mode.json` and `r0browser account mode --json` use `"mode": "cn"` for China. Existing preferences from older clients are read automatically.

**[Download CLI 0.3.4](https://www.r0browser.com/download#cli-install)** · [Windows x64 EXE](https://www.r0browser.com/cli-packages/R0Browser-CLI-Setup-0.3.4-x64.exe) · [Windows x64 ZIP](https://www.r0browser.com/cli-packages/r0browser-cli-0.3.4-windows-x64.zip) · [Linux x64 tar.gz](https://www.r0browser.com/cli-packages/r0browser-cli-0.3.4-linux-x64.tar.gz)

Choose one installation method. The standalone packages include a private runtime. Install from source if you also need the Python SDK. The browser engine downloads separately.

## Windows

### Windows installer

Use Windows 10 version 1809 or later on x64. Open PowerShell in a new empty directory. This installer is unsigned. Follow Windows security prompts. The following commands start Setup only if the checksum matches.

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

Keep the user PATH option selected. The default location is `%LOCALAPPDATA%\Programs\R0Browser CLI`. Open a new PowerShell window.

```powershell
Get-Command r0browser
r0browser --version
r0browser doctor --json
```

Expect version 0.3.4 and `"ok": true`. Continue to [First run](#first-run). Close the CLI before upgrading. Use Installed apps in Windows to uninstall.

### Portable ZIP

From a new empty directory, download, verify and extract the entire ZIP.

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

Keep `_internal` beside the executable. Use `.\r0browser.exe` in place of `r0browser` below. Extract updates into a new directory. Remove the extracted directory to uninstall.

### Windows source installation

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

## Linux

### Standalone Linux x64

Use an x86_64 distribution with glibc 2.28 or later. Check with `uname -m` and `getconf GNU_LIBC_VERSION`. This package is incompatible with ARM64 and musl. From an empty directory on a Linux filesystem, run Bash as a regular user with curl, tar, gzip and coreutils. On Ubuntu, ensure libstdc++6, libgcc-s1 and zlib1g are installed.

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

After successful verification, check the executable.

```bash
command -v r0browser
r0browser --version
r0browser doctor --json
```

For new Bash sessions, add `export PATH="$HOME/.local/bin:$PATH"` to `~/.bashrc`. Continue to [First run](#first-run). Use `r0browser open --headless` on servers without a desktop. The browser still needs system libraries.

The commands preserve existing version directories and commands. To upgrade or uninstall, close the CLI and check `readlink "$HOME/.local/bin/r0browser"`. Only if it points to this installation, use `unlink "$HOME/.local/bin/r0browser"` and remove the corresponding version directory. For upgrades, follow the new version's installation steps. Keep your profile data under `~/.local/share/r0browser`.

### Linux source installation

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

When you are ready to launch a profile, check that `r0browser agent --help` is available and inject `R0_API_KEY` into the terminal from a secret store. Use a matching API server and a valid plan.

```sh
r0browser auth status --json
r0browser init --json
r0browser list
r0browser open
```

1. `init` checks the key first, registers this device, and downloads the browser engine if missing. This download is separate from the Python package.
2. `list` shows your local profiles. On the first `open`, the CLI asks before creating a profile that takes a plan slot.
3. With multiple profiles, replace `ID` below with a running or stopped profile's ID from `list`. Closing a profile preserves its data.

```sh
r0browser open ID
r0browser stop ID --wait
```

On a server without a graphical desktop, use `r0browser open --headless` for the first launch or `r0browser open ID --headless` for a stopped profile. A URL or `--headless` passed to `open` applies to that launch only.

### Sign-in options

The CLI requires no email or password with `R0_API_KEY`. An invalid key never falls back to another account. Use a separate `CLEARCOTE_MANAGER_DATA` directory when switching accounts. Without a key, an existing Manager session or explicit interactive sign-in remains available.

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

<a id="ai-automation"></a>

### AI & Automation

Give the following instructions to an agent that can run commands on the same machine.

> Use R0Browser. Run r0browser agent --json to check access and capabilities, then r0browser agent describe OPERATION --json for parameters. Reuse the profile I specify. Never print secrets. Ask before creating profiles, paying, publishing or deleting.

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

Check schema version 1 and a ready authorization state. Substitute IDs from preceding commands. Use `browser fill --value-stdin` for sensitive input. A profile has one CLI session at a time, expiring after 15 idle minutes. Pause or take over in **AI & Automation**. After handoff approval, run `r0browser task resume TASK_ID --json` in the new chat with the same key and data directory. Inspect the page before continuing. Ending the task preserves the window.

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
