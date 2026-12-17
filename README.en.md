<h1 align="center"><img src="manager/public/favicon.svg" width="36" height="36" alt=""> R0Browser</h1>

<p align="center">
  <strong>Sign in on your desktop. Pick up the same session in code.</strong><br>
  A local browser profile manager that keeps cookies, site data and browser settings separate for each profile.<br>
  <a href="manager/LICENSE">Manager · MIT</a> &nbsp;|&nbsp; Playwright · Puppeteer &nbsp;|&nbsp; Python · JavaScript · .NET
</p>

<p align="center">
  <a href="https://www.r0browser.com/download"><strong>Download</strong></a> ·
  <a href="https://www.r0browser.com/docs">Guide (中文)</a> ·
  <a href="#connect-a-local-ai-assistant">MCP</a> ·
  <a href="#read-open-tabs-with-python">SDKs</a> ·
  <a href="#run-manager-from-source">Build</a> ·
  <a href="README.md">简体中文</a>
</p>

![R0Browser Manager with sample data. The Buyer and Seller profiles are running in Store QA. Registration is stopped.](docs/assets/manager-en.png)

## Test both sides of an order

Place an order in the buyer window, mark it as shipped in the seller window, then check the status back in the first window. Each profile keeps its own cookies, so both accounts can stay signed in to the same test site.

1. [Download Manager](https://www.r0browser.com/download) and sign in. Select **New profile** to create **Buyer** and **Seller**.
2. Open both profiles. Sign in to your test site with a different test account in each window.
3. Close and reopen the profiles. You can resume each session as long as the site still accepts it.

The screenshot uses sample data. Each profile has its own local data directory. You can choose the language, time zone, proxy and browser engine version per profile. Launching an R0Browser profile requires a valid entitlement and the matching engine.

## Connect a local AI assistant

Open **AI MCP** in Manager and follow the setup instructions for Codex, Claude Code or another MCP client running on the same computer. Try a read-only request first.

> Call `profile_list`. List running profiles by their Manager group. Show only their names and status.

With the sample data above, you should see Buyer and Seller under Store QA.

The tool also returns tags, notes and start URLs to your AI client. Use a trusted client and keep the local access token in your configuration private.

## Read open tabs with Python

Open an order in the Buyer profile. You can read the title of that tab without opening another window.

You'll need the CLI and Python SDK. If you only have Manager or the standalone CLI, use the source instructions below or a Python environment with the R0Browser wheel installed.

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

Run [the setup script](#run-manager-from-source) once, then open a fresh PowerShell window at the repository root. Save the Python snippet as `tabs.py`.

**Installed Manager** uses the default per-user directories. **Source Manager** uses the two paths shown in comments. Uncomment both lines only for the source build, or match your custom paths. Replace `ID` with the profile ID shown by `list`.

```powershell
$env:PYTHONPATH = (Resolve-Path .\packages\python).Path
# $env:CLEARCOTE_MANAGER_DATA = Join-Path $PWD '.runtime\manager'
# $env:R0_BROWSER_KERNELS_DIR = Join-Path $PWD '.runtime\kernels'
$python = '.\.venv311\Scripts\python.exe'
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
