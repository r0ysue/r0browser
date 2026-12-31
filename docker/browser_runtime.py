"""Browser lifecycle shared by the container service and its smoke test."""

import os
import subprocess


def _enabled(name, default):
    value = os.environ.get(name, '').strip().lower()
    return value not in ('0', 'false', 'no', 'off') if value else default


def browser_options(*, api_key, account, fingerprint):
    platform = os.environ.get('R0BROWSER_PLATFORM', '').strip().lower()
    timezone = os.environ.get('R0BROWSER_TIMEZONE', '').strip()
    # The SDK normally samples a Windows profile. A key alone authorizes
    # kernel use, while sampling requires a signed-in account.
    if api_key and account is None and not fingerprint and not platform:
        platform = 'linux'
    if platform == 'linux' and not fingerprint and not timezone:
        # Pass the template's timezone explicitly so the SDK checks that the
        # kernel applied it before reporting a successful launch.
        timezone = 'Asia/Shanghai'

    args = os.environ.get('R0BROWSER_ARGS', '').split()
    if '--disable-dev-shm-usage' not in args:
        args.append('--disable-dev-shm-usage')

    return {
        'headless': _enabled('R0BROWSER_HEADLESS', True),
        # Playwright set_content relies on CDP events filtered by this option.
        'cdp_anti_detection': _enabled('R0BROWSER_CDP_ANTI_DETECTION', False),
        'proxy': os.environ.get('R0BROWSER_PROXY', '').strip() or None,
        'proxy_username': os.environ.get('R0BROWSER_PROXY_USERNAME', ''),
        'proxy_password': os.environ.get('R0BROWSER_PROXY_PASSWORD', ''),
        'fingerprint': fingerprint or None,
        'timezone': timezone,
        'language': os.environ.get('R0BROWSER_LANGUAGE', '').strip(),
        'platform': platform or None,
        'seed': os.environ.get('R0BROWSER_SEED', '').strip() or None,
        'account': account,
        'fingerprint_attempts': int(
            os.environ.get('R0BROWSER_FINGERPRINT_ATTEMPTS', '').strip() or 12
        ),
        'fingerprint_timeout': float(
            os.environ.get('R0BROWSER_FINGERPRINT_TIMEOUT', '').strip() or 60
        ),
        'args': tuple(args),
    }


def close_browser(browser):
    """Give the kernel time to shut down before the SDK terminates the process."""
    from playwright.sync_api import Error

    try:
        process = browser.process
        if process is not None and process.poll() is None:
            try:
                browser.browser.new_browser_cdp_session().send('Browser.close')
            except Error:
                # The DevTools connection may close before the reply arrives.
                pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                print('Kernel did not exit within 5s, stopping via SDK.', flush=True)
    finally:
        browser.close()
