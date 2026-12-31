# -*- coding: utf-8 -*-
"""Quick test: start one fingerprinted browser, show what a page sees, exit.

    docker run --rm -it r0browser-local r0btest
    docker run --rm -e R0_API_KEY r0browser-local r0btest https://example.com
    docker run --rm -e R0_EMAIL -e R0_PASSWORD r0browser-local r0btest

The image contains the kernel. A key alone selects the Linux template.
A fingerprint file or an explicit platform takes precedence. Cloud sampling
requires a signed-in account.
"""

import getpass
import os
import sys

from browser_runtime import browser_options, close_browser

ENV_FINGERPRINT = 'R0BROWSER_FINGERPRINT_CONFIG'
ENV_VERIFY_URL = 'R0BROWSER_VERIFY_URL'

PROBE = (
    '({language: navigator.language,'
    ' timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,'
    ' user_agent: navigator.userAgent,'
    ' webdriver: navigator.webdriver,'
    ' screen: screen.width + "x" + screen.height,'
    ' hardware: navigator.hardwareConcurrency,'
    ' platform: navigator.platform})'
)


def ask_for_credentials(api_key, email, password):
    """Ask for what is missing, but only when there is a terminal to ask on."""
    if api_key or (email and password) or not sys.stdin.isatty():
        return api_key, email, password

    print('没有找到凭证。', flush=True)
    api_key = getpass.getpass('R0_API_KEY（留空则登录账号）: ').strip()
    if not api_key:
        email = input('R0_EMAIL: ').strip()
        if email:
            password = getpass.getpass('R0_PASSWORD: ')
    print('', flush=True)
    return api_key, email, password


def main(argv):
    from r0browser import cloud_login, launch
    from r0browser.launcher import DEFAULT_VERIFY_URL

    api_key = os.environ.get('R0_API_KEY', '').strip()
    email = os.environ.get('R0_EMAIL', '').strip()
    password = os.environ.get('R0_PASSWORD', '')
    fingerprint = os.environ.get(ENV_FINGERPRINT, '').strip()
    api_key, email, password = ask_for_credentials(api_key, email, password)

    account = None
    if email and password:
        account = cloud_login(email, password)
        print('signed in', flush=True)

    options = browser_options(api_key=api_key, account=account, fingerprint=fingerprint)
    browser = launch(api_key=api_key or None, **options)

    try:
        print('', flush=True)
        print('r0browser', flush=True)
        print('  kernel      : %s' % browser.kernel_version, flush=True)
        print('  fingerprint : %s' % browser.fingerprint_source, flush=True)
        print('  api key     : %s' % browser.api_key_source, flush=True)
        print(
            '  verified    : %s after %s tab(s)'
            % (browser.fingerprint_verified, browser.fingerprint_attempts),
            flush=True,
        )

        url = (
            argv[0] if argv else (os.environ.get(ENV_VERIFY_URL, '').strip() or DEFAULT_VERIFY_URL)
        )
        page = browser.new_page()
        page.goto(url, wait_until='domcontentloaded', timeout=30000)
        page.wait_for_timeout(1500)
        seen = page.evaluate(PROBE)

        print('', flush=True)
        print('what the page sees', flush=True)
        print('  url         : %s' % page.url, flush=True)
        print('  title       : %s' % page.title(), flush=True)
        for name in ('user_agent', 'platform', 'language', 'timezone', 'screen', 'hardware'):
            print('  %-11s : %s' % (name, seen.get(name)), flush=True)
        print('  webdriver   : %s' % seen.get('webdriver'), flush=True)
        page.close()

        print('', flush=True)
        if browser.fingerprint_verified:
            print('result: PASS', flush=True)
            return 0
        print('result: FAIL — 没有一个标签页显示出配置的指纹', flush=True)
        return 1
    finally:
        close_browser(browser)


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as exc:  # noqa: BLE001 - a quick test reports, it does not traceback
        from r0browser import ApiKeyError, FingerprintError

        print('', flush=True)
        print('result: FAIL — %s: %s' % (type(exc).__name__, exc), flush=True)
        if isinstance(exc, (ApiKeyError, FingerprintError)):
            print('', flush=True)
            print('仅提供 R0_API_KEY 时默认使用 Linux 模板。', flush=True)
            print('Windows 和 macOS 云端采样需要登录（R0_EMAIL + R0_PASSWORD）。', flush=True)
            print('也可以指定 %s=<指纹配置 JSON 路径>。' % ENV_FINGERPRINT, flush=True)
        sys.exit(1)
