"""Check a clean manager instance and the three installed SDKs using disposable Chrome profiles."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from playwright.sync_api import sync_playwright

from build_local import ROOT, WIN, check_versions, dotnet

PYTHON = ROOT / '.venv-sdk' / ('Scripts/python.exe' if WIN else 'bin/python')
BROWSER = os.environ.get('R0_TEST_BROWSER')
CHROME = {'executable_path': BROWSER} if BROWSER else {'channel': 'chrome'}


def check_cli(tmp, env):
    # Exercise the compiled runtime from outside the repository. CDP-only
    # examples can connect without ever loading those extension modules.
    result = subprocess.run(
        [PYTHON, '-I', '-m', 'r0browser', 'info', '--quick', '--json'],
        cwd=tmp, env=env, timeout=30, stdout=subprocess.PIPE, check=True,
    )
    info = json.loads(result.stdout)
    assert info['version'] == check_versions()
    assert not info['sdk_kernel_executable']
    print('Installed CLI', info['version'], 'compiled runtime OK', flush=True)


def check_manager(tmp, env, chromium):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    origin = f'http://127.0.0.1:{port}'
    # Use only the development API origin. A signed-in account is unnecessary.
    process = subprocess.Popen(
        [sys.executable, '-X', 'utf8', ROOT / 'manager/server.py', '--port', str(port)],
        cwd=tmp, env=env,
    )
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                with urllib.request.urlopen(origin + '/api/state', timeout=2) as response:
                    state = json.load(response)
                break
            except OSError:
                if time.monotonic() >= deadline or process.poll() is not None:
                    raise
                time.sleep(.2)
        assert Path(state['data_dir']).resolve() == (tmp / 'data').resolve()
        assert not state['profiles'] and not state['mcp_available']
        assert state['manager_version'] == (ROOT / 'VERSION').read_text().strip()
        browser = chromium.launch(headless=True, **CHROME)
        try:
            page = browser.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(origin, wait_until='domcontentloaded')
            page.locator('#login-email').wait_for(state='visible', timeout=15000)
            assert not errors, errors
            print('Manager', state['manager_version'], 'state, clean data directory, login UI OK')
        finally:
            browser.close()
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=15)


def check_examples(tmp, env, chromium, sdk):
    scripts = [
        [PYTHON, '-I', ROOT / 'examples/python/basic.py'],
        [PYTHON, '-I', ROOT / 'examples/python/async_basic.py'],
        ['node', ROOT / 'examples/js/playwright.mjs'],
        ['node', ROOT / 'examples/js/puppeteer.mjs'],
        [sdk, ROOT / 'examples/dotnet/bin/Release/net8.0/Example.dll'],
    ]
    for index, command in enumerate(scripts):
        profile = tmp / f'chrome-{index}'
        browser = chromium.launch_persistent_context(
            str(profile), headless=True, args=['--remote-debugging-port=0'], **CHROME
        )
        try:
            port = int((profile / 'DevToolsActivePort').read_text().splitlines()[0])
            test_env = dict(env, R0BROWSER_CDP_URL=f'http://127.0.0.1:{port}')
            result = subprocess.run(command, cwd=tmp, env=test_env, timeout=45,
                                    stdout=subprocess.PIPE, text=True, check=True)
            if 'R0Browser example' not in result.stdout.splitlines():
                raise RuntimeError(result.stdout)
            print(command[-1].name, 'OK', flush=True)
        finally:
            browser.close()


if __name__ == '__main__':
    sdk = dotnet()
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('R0_', 'R0BROWSER_', 'R0B_', 'PYTHONPATH'))}
    with tempfile.TemporaryDirectory(prefix='r0-smoke-') as directory:
        tmp = Path(directory)
        env.update(CLEARCOTE_MANAGER_DATA=str(tmp / 'data'),
                   R0_BROWSER_KERNELS_DIR=str(tmp / 'kernels'),
                   R0_CLOUD_API='http://127.0.0.1:8088', PYTHONUTF8='1')
        check_cli(tmp, dict(env, CLEARCOTE_MANAGER_DATA=str(tmp / 'cli-data')))
        with sync_playwright() as playwright:
            check_manager(tmp, env, playwright.chromium)
            check_examples(tmp, env, playwright.chromium, sdk)
