"""Interactive setup and diagnostics. No profile is created or started here."""

import getpass
import os
from pathlib import Path
import re
import shutil
import sys
import webbrowser

from . import kernels
from .language import tr


class CliError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def interactive(args):
    return not args.json and sys.stdin.isatty()


def browser_login(args, server):
    if not interactive(args):
        raise CliError(
            'INTERACTIVE_REQUIRED',
            tr(
                '浏览器授权需要交互式终端。脚本请使用 --email 和 R0_ACCOUNT_PASSWORD。',
                'Browser sign-in requires a terminal. Use --email and R0_ACCOUNT_PASSWORD in scripts.',
            ),
        )
    site = {
        'local': 'http://localhost:3000',
        'online': 'https://www.r0browser.com',
        'global': 'https://global.r0browser.com',
    }[server.cloud.mode]
    url = site + '/account/cli'
    print(
        tr(
            '登录官网，生成一次性授权码，仅粘贴到本机终端。',
            'Sign in and create a one-time code. Paste it only into this terminal.',
        ),
        file=sys.stderr,
    )
    print(url, file=sys.stderr)
    try:
        webbrowser.open(url)
    except (OSError, webbrowser.Error):
        pass  # The printed URL still works on a terminal without a default browser.
    code = getpass.getpass(tr('一次性授权码: ', 'One-time code: ')).strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{43}', code):
        raise CliError('INVALID_APPROVAL', tr('授权码格式不正确', 'Invalid one-time code'))
    try:
        account = server.cloud.login_cli_code(code)
    except ValueError as exc:
        reason = str(exc).replace(code, '***')
        raise CliError(
            'APPROVAL_FAILED',
            reason
            + tr(
                '。请重新授权，或运行 r0browser login 使用邮箱登录。',
                '. Request a new code or use r0browser login to sign in with email.',
            ),
        ) from None
    if account.get('error') or not account.get('signed_in'):
        raise CliError(
            'SIGN_IN_FAILED',
            (account.get('error') or tr('登录未完成', 'Sign-in did not finish')).replace(
                code, '***'
            ),
        )
    return account


def authorize(args, server):
    email = '' if args.browser else (args.email or os.getenv('R0_EMAIL', '')).strip()
    current = server.cloud.info()
    if current.get('auth_source') == 'api_key':
        return current, 'api_key'
    if current.get('signed_in'):
        if current.get('error'):
            raise CliError('ACCOUNT_UNAVAILABLE', current['error'])
        if email and (current.get('user') or {}).get('email', '').casefold() != email.casefold():
            raise CliError(
                'ACCOUNT_MISMATCH',
                tr(
                    '已有其他账号登录，请先运行 r0browser logout。',
                    'Another account is active. Run r0browser logout first.',
                ),
            )
        return current, 'existing'
    tty = interactive(args)
    method = 'browser' if args.browser else 'password'
    if tty and not email and not args.browser:
        answer = (
            input(
                tr(
                    '登录方式  [1] 邮箱密码  [2] 浏览器授权  [3] 注册账号  [Enter = 1] ',
                    'Sign in  [1] Email and password  [2] Browser  [3] Register  [Enter = 1] ',
                )
            ).strip()
            or '1'
        )
        if answer not in ('1', '2', '3'):
            raise CliError('INVALID_CHOICE', tr('请输入 1、2 或 3', 'Choose 1, 2 or 3'))
        method = {'1': 'password', '2': 'browser', '3': 'register'}[answer]
    if method == 'browser':
        return browser_login(args, server), method
    if not email and tty:
        email = input(tr('邮箱: ', 'Email: ')).strip()
    if not email:
        raise CliError(
            'AUTH_REQUIRED',
            tr('请在运行 CLI 的终端配置 R0_API_KEY。', 'Set R0_API_KEY in this terminal.'),
        )
    if method == 'register':
        if input(
            tr('向该邮箱发送验证码并注册？[y/N] ', 'Send a registration code to this email? [y/N] ')
        ).strip().lower() not in ('y', 'yes'):
            raise CliError('CANCELLED', tr('已取消', 'Cancelled'))
        server.cloud.register_code({'email': email})
        code = input(tr('邮箱验证码: ', 'Email verification code: ')).strip()
        password = getpass.getpass(
            tr('设置密码（至少 12 位）: ', 'New password (12 or more characters): ')
        )
        if password != getpass.getpass(tr('确认密码: ', 'Confirm password: ')):
            raise CliError(
                'PASSWORD_MISMATCH', tr('两次输入的密码不一致', 'Passwords do not match')
            )
        server.cloud.register(
            {'email': email, 'password': password, 'name': email.split('@')[0], 'code': code},
            'r0browser-cli',
        )
    else:
        password = os.getenv('R0_ACCOUNT_PASSWORD') or os.getenv('R0_PASSWORD')
        if not password and tty:
            password = getpass.getpass(tr('密码: ', 'Password: '))
        if not password:
            raise CliError(
                'PASSWORD_REQUIRED', tr('请设置 R0_ACCOUNT_PASSWORD', 'Set R0_ACCOUNT_PASSWORD')
            )
    return server.cloud.login({'email': email, 'password': password}), method


def initialize(args, server, progress):
    account, source = authorize(args, server)
    if account.get('error') or not account.get('signed_in'):
        raise CliError(
            'SIGN_IN_FAILED', account.get('error') or tr('登录未完成', 'Sign-in did not finish')
        )
    entitlement = (account.get('user') or {}).get('entitlement') or {}
    if entitlement.get('active') is False:
        raise CliError(
            'PLAN_INACTIVE',
            tr('已登录，请先检查套餐有效期。', 'Signed in. Check your plan before continuing.'),
        )
    state = server.kernels.state(include_releases=False)
    version = state.get('current_version')
    chosen = next(
        (it for it in state['installed'] if it['version'] == version and it.get('available')), None
    )
    if chosen:
        kernel = {'version': version, 'executable': chosen['executable'], 'changed': False}
    else:
        kernel = kernels.install(server.kernels, progress=progress, timeout=args.timeout)
    profiles = server.listing()['profiles']
    step = 'r0browser list' if len(profiles) > 1 else 'r0browser open'
    return {'ok': True, 'signed_in': True, 'auth_source': source, 'kernel': kernel, 'next': step}


def details(info, state, kernel):
    from .launcher import resolve_kernel, R0BrowserError

    try:
        path, version = resolve_kernel(download=False, cloud=False)
    except R0BrowserError:
        path, version = None, None
    user = info.get('user') or {}
    entitlement = user.get('entitlement') or {}
    active = entitlement.get('active')
    if info.get('error'):
        step = 'r0browser account info'
    elif not info.get('signed_in'):
        step = 'r0browser init'
    elif active is False:
        step = 'r0browser billing status'
    elif not state.get('kernel_available'):
        step = 'r0browser install'
    else:
        step = 'r0browser list' if len(state['profiles']) > 1 else 'r0browser open'
    current = kernel.get('current_version')
    installed = next(
        (item for item in kernel.get('installed', []) if item.get('version') == current), {}
    )
    return {
        'kernel_executable': (installed.get('executable') or state.get('kernel_executable'))
        if state.get('kernel_available')
        else None,
        'sdk_kernel_version': version,
        'sdk_kernel_executable': str(path) if path else None,
        'plan': entitlement.get('plan_name') or user.get('plan'),
        'plan_active': active,
        'account_verified': bool(user and not info.get('error')),
        'next': step,
    }


def diagnostics(server):
    state = server.listing()
    info = server.cloud.info()
    kernel = server.kernels.state(include_releases=True, refresh_releases=True)
    paths = [Path(server.DATA), Path(kernel['root'])]
    disk = shutil.disk_usage(paths[-1])
    report = details(info, state, kernel)
    report.update(
        signed_in=bool(info.get('signed_in')),
        catalog_available=not kernel.get('release_error') and bool(kernel.get('releases')),
        kernel_version=kernel.get('current_version'),
        kernel_available=bool(state.get('kernel_available')),
        storage_writable=all(os.access(path, os.W_OK) for path in paths),
        storage_free_bytes=disk.free,
        profiles=len(state['profiles']),
        max_profiles=state.get('max_environments'),
        mcp_configured=bool(state.get('mcp_available')),
    )
    if not report['storage_writable']:
        report['next'] = tr(
            '检查数据目录和内核目录的写入权限',
            'Check write access to the data and kernel directories',
        )
    elif (
        not report['catalog_available']
        and report['account_verified']
        and report['plan_active'] is not False
    ):
        report['next'] = 'r0browser kernel check'
    return report
