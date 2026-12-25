<h1 align="center"><img src="manager/public/favicon.svg" width="36" height="36" alt=""> R0Browser</h1>

<p align="center">
  <strong>Launch profiles, reuse sessions and check browser fingerprints from the CLI.</strong><br>
  BrowserScan and LeakDig scores &nbsp;|&nbsp; Headed and headless &nbsp;|&nbsp; Playwright · Puppeteer
</p>

<p align="center">
  <a href="#cli-quick-start"><strong>CLI quick start</strong></a> ·
  <a href="#fingerprint-results">Fingerprint results</a> ·
  <a href="#desktop-manager">Manager</a> ·
  <a href="#connect-a-local-ai-assistant">MCP</a> ·
  <a href="#read-open-tabs-with-python">SDKs</a> ·
  <a href="README.md">简体中文</a>
</p>

## CLI quick start

Use the standalone CLI on **Windows x64 or Linux x86_64**. Each profile keeps its cookies, site data and browser settings on your computer. Start a profile in a terminal and continue in Manager or a script.

[Windows setup](CLI.md#windows) · [Linux setup](CLI.md#linux) · [First run](CLI.md#first-run) · [CLI reference](CLI.md#command-reference)

**[Download CLI 0.3.1](https://www.r0browser.com/download#cli-install)** · [Windows x64 EXE](https://www.r0browser.com/cli-packages/R0Browser-CLI-Setup-0.3.1-x64.exe) · [Windows x64 ZIP](https://www.r0browser.com/cli-packages/r0browser-cli-0.3.1-windows-x64.zip) · [Linux x64 tar.gz](https://www.r0browser.com/cli-packages/r0browser-cli-0.3.1-linux-x64.tar.gz)

Open a new PowerShell window after installing on Windows. Linux requires x86_64 with glibc 2.28 or later. The CLI bundles its runtime, so you can skip Python, compilers and the desktop Manager. The Windows installer is unsigned. [Verify SHA-256 before installation](CLI.md), then run the following checks.

```sh
r0browser --version
r0browser doctor --json
```

<details>
<summary><strong>Windows · Build the CLI and Python SDK from source</strong></summary>

Install Git, CPython 3.11 x64, Visual Studio C++ desktop build tools and the Windows SDK. You can also [run from source without a compiler](CLI.md#windows).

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
<summary><strong>Linux · Build the CLI and Python SDK from source</strong></summary>

On Ubuntu x86_64, install Git, Python 3.11 or later with venv and matching Python development headers, and GCC. Installation was tested on Ubuntu 24.04 with Python 3.12 under WSL 2. You can also [run from source without a compiler](CLI.md#linux).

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

When the offline check reports `"ok": true`, sign in and prepare the browser engine. Launching requires a connection and an active plan. The CLI asks before creating your first profile and using a plan slot.

```sh
r0browser init
r0browser list
r0browser open
```

If you have several profiles, use `r0browser open ID`. On a server without a desktop, use `r0browser open ID --headless` on a stopped profile. Close it with `r0browser stop ID --wait`.

### Fingerprint results

**Check browser fingerprint authenticity on BrowserScan and LeakDig with one command.** The CLI reports each site's score alongside page readings, individual checks and screenshots. Replace `ID` with the ID of a running test profile from `r0browser list`.

```sh
r0browser env check ID
```

Use a dedicated test profile. The check navigates an existing tab to both external sites. Redact personal data such as IP addresses before sharing reports or screenshots.

- The default command shows both scores. With `--strict`, a check passes only when both sites report `100%`. If analysis is still pending, verify the final page.
- Add `--json` for a machine-readable report or `--output-dir ./reports` to choose a screenshot folder.

**Four groups of readings matched across headed and headless modes. Device pixel ratio differed.** We compared values read by a web page on Windows using R0Browser engine `154.0.8033.0`, with one run in each mode.

| What the page reported | Headed vs. headless |
| --- | --- |
| User agent, browser brands and operating system | Matched |
| Screen dimensions, Canvas, WebGL and GPU | Matched |
| Language, time zone, audio and voice list | Matched |
| Device memory and plugin list | Matched |
| Device pixel ratio | Followed display scaling when headed, 1 when headless |

This comparison covers one machine. Third-party scores vary with the environment and each site's rules. These observations cannot predict pass rates on other platforms.

[Check this browser](https://www.r0browser.com/tools/browser-fingerprint-test) · [Check implementation](manager/env_check.py) · [Test cases](manager/test_env_check.py)

## Desktop Manager

[Download Manager](https://www.r0browser.com/download) · [User guide (中文)](https://www.r0browser.com/docs) · [Run from source](#run-manager-from-source) · [Manager MIT license](manager/LICENSE)

The CLI and Manager see the same profiles when they use the same data directory. Manager's source scripts use a separate directory by default. See [data directory settings](CLI.md#troubleshooting) to match the paths.

![R0Browser Manager with sample data. The Buyer and Seller profiles are running in Store QA. Registration is stopped.](docs/assets/manager-en.png)

### Test both sides of an order

Place an order in the buyer window, mark it as shipped in the seller window, then check the status back in the first window. Each profile keeps its own cookies, so both accounts can stay signed in to the same test site.

1. Sign in to Manager. Select **New profile** to create **Buyer** and **Seller**.
2. Open both profiles. Sign in to your test site with a different test account in each window.
3. Close and reopen the profiles. You can resume each session as long as the site still accepts it.

The screenshot uses sample data. You can choose the language, time zone, proxy and browser engine version per profile.

## Connect a local AI assistant

Open **AI MCP** in Manager and follow the setup instructions for Codex, Claude Code or another MCP client running on the same computer. Try a read-only request first.

> Call `profile_list`. List running profiles by their Manager group. Show only their names and status.

With the sample data above, you should see Buyer and Seller under Store QA.

The tool also returns tags, notes and start URLs to your AI client. Set `R0_API_KEY` from your account in the trusted AI client’s environment and restart the client. Manager defaults to the signed-in account’s key. Replace legacy MCP token settings with a fresh configuration from **AI MCP** after upgrading. Renewal keeps your key. After a reset update the variable and restart affected processes.

## Read open tabs with Python

Open an order in the Buyer profile. You can read the title of that tab without opening another window.

The standalone CLI does not install the Python SDK. Use the virtual environment from the source instructions for [Windows](CLI.md#windows) or [Linux](CLI.md#linux). If you run directly from source, keep `PYTHONPATH` set in the same terminal.

With the CLI installed, run the following commands. Replace `ID` with the ID of a running profile. The CLI and Manager must use the same data directory.

```sh
r0browser list
r0browser env show ID --cdp
```

Paste the local CDP URL from the output when the script prompts you. It prints the page titles and leaves the tabs open.

```python
from r0browser import connect

url = input("CDP URL: ").strip()
if not url:
    raise SystemExit("Enter the CDP URL of a running profile")

with connect(cdp_url=url) as browser:
    for page in browser.context().pages:
        print(page.title())
```

<details>
<summary>Run the CLI and Python SDK from a Windows checkout</summary>

Follow the [Windows source instructions](CLI.md#windows-source-alternative) once. Open PowerShell at the repository root and save the Python snippet as `tabs.py`.

**Installed Manager** uses the default per-user directories. **Source Manager** uses the two paths shown in comments. Uncomment both lines only for the source build, or match your custom paths. Replace `ID` with the profile ID shown by `list`.

```powershell
$env:PYTHONPATH = (Resolve-Path .\packages\python).Path
# $env:CLEARCOTE_MANAGER_DATA = Join-Path $PWD '.runtime\manager'
# $env:R0_BROWSER_KERNELS_DIR = Join-Path $PWD '.runtime\kernels'
$python = '.\.venv-src\Scripts\python.exe'
& $python -m r0browser doctor --json
& $python -m r0browser list
& $python -m r0browser env show ID --cdp
& $python .\tabs.py
```

</details>

| Language | Examples | Source |
| --- | --- | --- |
| Python | [Sync Playwright](examples/python/basic.py) · [Async Playwright](examples/python/async_basic.py) | [Python and CLI](packages/python/r0browser/) |
| JavaScript | [Playwright](examples/js/playwright.mjs) · [Puppeteer](examples/js/puppeteer.mjs) | [Node.js](packages/js/src/) |
| C# | [Playwright for .NET](examples/dotnet/Program.cs) | [.NET 6 and 8](packages/dotnet/src/R0Browser/) |

Set `R0BROWSER_CDP_URL` to an existing local Chromium debugging endpoint to run these examples against that browser. After a [full build](docs/development.md#构建三个-sdk), you can also run [all five examples with Chrome](scripts/smoke.py) without an R0Browser account.

## Run Manager from source

On Windows x64, install CPython 3.11, Node.js 22.20 or later and npm. Run these commands in PowerShell from the repository root.

```powershell
.\setup-manager.ps1
.\start-manager.ps1
```

You can check the sign-in page and local service without an account. Sign-in, authorization and engine downloads require R0Browser services. This repository includes the [React UI](manager/src/) and [local Python service](manager/server.py). The cloud services and browser engine are distributed separately.

[macOS and Linux setup (中文)](manager/README.md) · [Build and test (中文)](docs/development.md) · [Contributing (中文)](CONTRIBUTING.md) · [Report an issue](https://github.com/r0ysue/r0browser/issues)

## Licensing

Original Manager code is available under the [MIT License](manager/LICENSE). The three SDKs and CLI retain their proprietary licenses for original code. See [license scope](LICENSES.md), [third-party notices](THIRD_PARTY_NOTICES.md) and [Manager dependencies](manager/THIRD_PARTY_NOTICES.md).
