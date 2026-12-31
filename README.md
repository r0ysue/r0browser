<p align="center">
  <img src="docs/assets/readme-banner.svg" width="100%" alt="R0Browser · Desktop Manager, CLI, SDKs and AI agents">
</p>

<p align="center">
  <strong>Stay signed in to multiple accounts on the same site.</strong><br>
  Each R0Browser profile keeps its own cookies, site data and fingerprint settings. Use it with Playwright or Puppeteer.
</p>

<p align="center">
  <a href="https://www.r0browser.dev/download"><strong>Download</strong></a> ·
  <a href="#quick-start"><strong>Quick start</strong></a> ·
  <a href="#cli-quick-start">CLI</a> ·
  <a href="#read-open-tabs-with-python">SDKs</a> ·
  <a href="#connect-a-local-ai-assistant">AI</a> ·
  <a href="README.zh-CN.md">简体中文</a>
</p>

## Quick start

Open the [R0Browser CLI page](https://www.r0browser.dev/cli) in a profile called `Demo`, save a bookmark and find it again after a restart. Use the desktop app or [start with the CLI](#cli-quick-start). Launching a browser requires internet access and an active plan. Each new profile uses one slot.

### Desktop Manager

1. **Install and sign in.** [Download Manager](https://www.r0browser.dev/download) for Windows, macOS or Linux. International is the default. The region menu is available on systems with both a mainland China time zone and Simplified Chinese display language. Sign in and open **Browser profiles**.
2. **Create a profile.** Click **New profile** and name it `Demo`. Under **Advanced → Startup URL**, enter `https://www.r0browser.dev/cli`. Click **Create and open**. If prompted, choose **Download and install**. The browser opens when the engine is ready.
3. **Find your bookmark.** Bookmark the page as `Demo bookmark`. Close the window, wait for **Stopped**, then click **Open** on the same row. Search the bookmark manager for `Demo bookmark` to confirm the profile kept your data.

> [!TIP]
> Try both sides of a checkout on your test store. Place an order in a Buyer profile, mark it as shipped in a Seller profile, then refresh the buyer's window. Both accounts stay signed in as long as the site accepts their sessions.

<details>
<summary><strong>See Manager in action</strong> · Buyer and Seller running side by side</summary>

![R0Browser Manager with sample data. Buyer and Seller are running in the Store QA group. Registration is stopped.](docs/assets/manager-en.png)

</details>

[User guide](https://www.r0browser.dev/docs) · [GitHub releases](https://github.com/r0ysue/r0browser/releases) · [Alternative download](https://www.r0browser.com/download) · [Run from source](#run-manager-from-source)

## CLI quick start

For a Linux AMD64 browser with Playwright and the CLI, see the [Docker guide](docker/README.md).

### 1. Install and check the CLI

In an active **Python 3.11+ virtual environment**, install the [CLI and Python SDK](https://pypi.org/project/r0browser/) together.

```sh
python -m pip install r0browser
r0browser --version
r0browser doctor --json
```

Look for `"ok": true`. This check runs offline without an account or a browser engine.

<details>
<summary><strong>No Python?</strong> Use the standalone CLI on Windows x64 or Linux x86_64</summary>

The [standalone downloads](https://www.r0browser.dev/download#cli-install) bundle the CLI runtime. Install the Python SDK separately to import it in your own scripts.

- **Windows** — [Verify the SHA-256 checksum](CLI.md#windows), select the option to add the CLI to PATH and reopen PowerShell. For the portable ZIP, run `.\r0browser.exe` from the extracted folder instead of `r0browser`.
- **Linux** — Use x86_64 with glibc 2.28 or later. Follow the [Linux instructions](CLI.md#linux) to verify the archive, extract it and set PATH.

Run the last two commands above after installation. The standalone Windows 0.3.4 installer is unsigned.

</details>

### 2. Authorize the CLI and prepare the engine

Copy your API key from your account page or **AI & Automation** in Manager. Run the command for your shell, then paste the key at the prompt. Keep it out of source files, shell history and chats.

**PowerShell**

```powershell
$env:R0_API_KEY = [Net.NetworkCredential]::new("", (Read-Host "R0_API_KEY" -AsSecureString)).Password
```

**Bash**

```bash
read -rsp "R0_API_KEY " R0_API_KEY && export R0_API_KEY && echo
```

Run `r0browser account mode` to check the service. International is the default. On eligible computers, use `r0browser account mode set cn` for mainland China and `r0browser account mode set global` to return to International. Continue in the **same terminal**. Check for a `ready` authorization state. The `init` command downloads the engine if needed.

```sh
r0browser auth status --json
r0browser init
r0browser list
```

### 3. Open, stop and reuse a profile

Run this command **only if `Demo` is missing**. If you already created it in Manager, [check the data directory](CLI.md#troubleshooting) before creating another one.

```sh
r0browser env create --name Demo --url https://www.r0browser.dev/cli --no-geo
```

Start the stopped profile. On a server without a desktop, use `r0browser open Demo --headless` each time you launch it.

```sh
r0browser open Demo
r0browser list --status running
```

Look for `Demo` in the list. If you have a window, [save the bookmark](#desktop-manager) now. Replace `ID` below with the **profile ID** from that row. The first command waits for the window to close. The second opens the same profile again.

```sh
r0browser stop ID --wait
r0browser open Demo
```

[CLI guide](CLI.md) · [Command reference](CLI.md#command-reference) · [Troubleshooting](CLI.md#troubleshooting)

## Read open tabs with Python

Leave `Demo` running. Replace `ID` with its profile ID and run `r0browser env show ID --cdp` in the terminal where you installed the Python SDK. Copy the local debugging URL (CDP) and keep it private.

Save the following as `tabs.py`, run `python tabs.py` and paste the URL at the prompt. If the CLI page is still open, you should see a title starting with `R0Browser CLI`. The browser stays open when the script finishes.

```python
from r0browser import connect

url = input("CDP URL: ").strip()
if not url:
    raise SystemExit("Enter the CDP URL of a running profile")

with connect(cdp_url=url) as browser:
    for page in browser.context().pages:
        print(page.title())
```

| SDK | Install | Examples |
| --- | --- | --- |
| [Python](packages/python/r0browser/) | `python -m pip install r0browser` | [Sync Playwright](examples/python/basic.py) · [Async](examples/python/async_basic.py) |
| [JavaScript](packages/js/README.md) | `npm install r0browser playwright-core` | [Playwright](examples/js/playwright.mjs) |
| [JavaScript](packages/js/README.md) | `npm install r0browser puppeteer-core` | [Puppeteer](examples/js/puppeteer.mjs) |
| [C#](packages/dotnet/README.md) | `dotnet add package R0Browser` | [Playwright for .NET](examples/dotnet/Program.cs) |

Set `R0BROWSER_CDP_URL` to a local Chromium debugging endpoint to use an existing browser with the examples. After a [full build](docs/development.md#构建三个-sdk), you can also [run all five examples in Chrome](scripts/smoke.py) without an R0Browser account.

## Connect a local AI assistant

Start an assistant that can run local commands from the terminal where you set `R0_API_KEY`. Try a read-only check first.

> Run `r0browser agent --json`. Tell me only whether authorization and the browser engine are ready, and how many actions are available. Keep secrets private. Do not create a profile or launch a browser.

Then point the assistant at your chosen test profile. Pause, take over or end tasks under **AI & Automation** in Manager. To continue in a different conversation, approve the handoff and copy the handoff instructions.

[Agent commands and parameters](CLI.md#ai-automation) · [Step-by-step tutorial in Chinese](docs/agent-quickstart.zh-CN.md)

## Fingerprint results

Use a **dedicated test profile**. Replace `ID` with its running profile ID. This command navigates an existing tab to BrowserScan and LeakDig. Remove personal details such as IP addresses before sharing screenshots or reports.

```sh
r0browser env check ID
```

The default output shows both scores. With `--strict`, both sites must report `100%` to pass. Use `--json` for a machine-readable report and `--output-dir ./reports` to choose a screenshot folder.

<details>
<summary><strong>Headed vs. headless</strong> · Results from one Windows machine</summary>

We compared page readings on R0Browser engine `154.0.8033.0`, with one run in each mode.

| Reading | Result |
| --- | --- |
| User agent, browser brands and operating system | Matched |
| Screen dimensions, Canvas, WebGL and GPU | Matched |
| Language, time zone, audio and voice list | Matched |
| Device memory and plugin list | Matched |
| Device pixel ratio | Followed display scaling when headed, 1 when headless |

These observations cover one machine. Scores vary with each environment and the rules of each site. They cannot predict pass rates elsewhere.

</details>

[Check this browser](https://www.r0browser.dev/tools/browser-fingerprint-test) · [Implementation](manager/env_check.py) · [Tests](manager/test_env_check.py)

## Run Manager from source

This repository includes the [React UI](manager/src/), [local Python service](manager/server.py), CLI and three SDKs. The browser engine downloads separately. Sign-in and authorization use R0Browser cloud services.

On Windows x64, install CPython 3.11, Node.js 22.20 or later and npm. In PowerShell, run the following commands.

```powershell
git clone https://github.com/r0ysue/r0browser.git
Set-Location .\r0browser
.\setup-manager.ps1
.\start-manager.ps1
```

You can check the sign-in screen and local service without an account. The source scripts use a separate data directory by default. To share profiles with an installed copy, match the OS user, service region and [data directory](CLI.md#troubleshooting).

[macOS and Linux setup (in Chinese)](manager/README.md) · [Build and test (in Chinese)](docs/development.md) · [Contributing (in Chinese)](CONTRIBUTING.md) · [Report an issue](https://github.com/r0ysue/r0browser/issues)

## Licensing

Original Manager code is available under the [MIT License](manager/LICENSE). The CLI and three SDKs retain their proprietary licenses for original code. See [license scope](LICENSES.md), [third-party notices](THIRD_PARTY_NOTICES.md) and [Manager dependencies](manager/THIRD_PARTY_NOTICES.md).
