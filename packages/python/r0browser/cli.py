"""The command line of the headless R0Browser manager.

Every function of the desktop client is reachable from here: the account, the
environments, the proxy library, the groups, the log, the MCP endpoint, the
billing, the expansions, the kernels and the client update. The same code
answers the local HTTP interface of the ``serve`` command, so an AI client
that is connected to the MCP endpoint of the desktop client keeps working.
"""

from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import getpass
import importlib
import io
import json
import os
import re
import sys
import time
import unicodedata

from . import __version__, cli_agent, cli_cache, cli_setup, core, kernels
from .language import choose, tr, error_text

DEFAULT_PORT = 19740


# ── 输出 ────────────────────────────────────────────────────────────────────


def _width(text):
    """Return the width of the text in a terminal, counting a CJK glyph twice."""
    return sum(2 if unicodedata.east_asian_width(char) in 'WF' else 1 for char in text)


def _pad(text, width):
    return text + ' ' * max(0, width - _width(text))


def _public(value):
    """Do not include authentication material in machine-readable status reports."""
    if isinstance(value, dict):
        return {
            k: _public(v)
            for k, v in value.items()
            if str(k).lower().replace('-', '_')
            not in {
                'password',
                'proxy_password',
                'preproxy_password',
                'proxy_preproxy_password',
                'secret',
                'proxy_secret',
                'proxy_preproxy_secret',
                'access_token',
                'refresh_token',
                'authorization',
                'token',
                'tokens',
                'api_key',
                'cdp',
                'cookies',
            }
        }
    if isinstance(value, (tuple, list)):
        return [_public(item) for item in value]
    return value


def out(args, payload, lines=()):
    """Print the answer of a command in the format that was asked for."""
    if getattr(args, 'json', False):
        if getattr(args, 'group_name', '') != 'mcp':
            # Preserve explicit developer inspection without exposing CDP in Agent listings.
            debug = payload.get('cdp') if getattr(args, 'cdp', False) and isinstance(payload, dict) else None
            payload = _public(payload)
            if debug:
                payload['cdp'] = debug
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
        return payload
    for line in lines:
        print(line)
    return payload


def _render_table(rows, columns):
    """Return the lines of a table with the given columns."""
    if not rows:
        return []
    titles = [title for title, _ in columns]
    widths = [_width(title) for title in titles]
    body = []
    for row in rows:
        line = []
        for _, key in columns:
            value = '' if row.get(key) is None else str(row.get(key))
            line.append(value)
            widths[len(line) - 1] = max(widths[len(line) - 1], _width(value))
        body.append(line)
    result = ['  '.join(_pad(title, widths[i]) for i, title in enumerate(titles)).rstrip()]
    for line in body:
        result.append('  '.join(_pad(value, widths[i]) for i, value in enumerate(line)).rstrip())
    return result


def _secret(value):
    """Return the text of a secret that is only shown on request."""
    return tr('（已保存）', '(saved)') if value else ''


def _password(args, value, prompt):
    """Return the password of the user, asking for it when it was not given."""
    if value:
        return value
    from_env = os.environ.get('R0_ACCOUNT_PASSWORD', '')
    if not from_env and getattr(args, 'run', None) is cmd_account_login:
        from_env = os.environ.get('R0_PASSWORD', '')
    if from_env:
        return from_env
    if getattr(args, 'json', False) or not sys.stdin.isatty():
        return ''
    return getpass.getpass(prompt)


def _confirm(args, message):
    """Ask the user to confirm a step that cannot be undone."""
    if getattr(args, 'yes', False):
        return True
    if getattr(args, 'json', False) or not sys.stdin.isatty():
        raise cli_setup.CliError(
            'CONFIRMATION_REQUIRED',
            tr(
                f'{message}\n（这不是交互式终端，请加上 --yes 之后重试）',
                f'{message}\nUse --yes to confirm in a non-interactive shell.',
            ),
        )
    answer = input(f'{message} [y/N] ').strip().lower()
    if answer not in ('y', 'yes'):
        raise cli_setup.CliError('CANCELLED', tr('已取消', 'Cancelled'))
    return True


# ── 账号 ────────────────────────────────────────────────────────────────────


def cmd_account_login(args, server):
    if getattr(server.cloud, 'cli_key', ''):
        return out(args, server.cloud.info(), ['R0_API_KEY OK'])
    if getattr(args, 'browser', False):
        info = cli_setup.browser_login(args, server)
        email = (info.get('user') or {}).get('email', '')
        return out(
            args,
            info,
            [tr(f'已通过浏览器登录：{email}', f'Signed in through the browser as {email}')],
        )
    args.email = args.email or os.getenv('R0_EMAIL', '').strip()
    if not args.email and not getattr(args, 'json', False) and sys.stdin.isatty():
        args.email = input(tr('账号邮箱: ', 'Email: ')).strip()
    if not args.email:
        raise cli_setup.CliError(
            'EMAIL_REQUIRED',
            tr(
                '请使用 r0browser login --email 指定账号邮箱',
                'Specify your email with r0browser login --email',
            ),
        )
    body = {'email': args.email, 'password': args.password}
    if not body['password']:
        body['password'] = _password(args, '', tr('账号密码: ', 'Password: '))
    if not body['password']:
        raise cli_setup.CliError(
            'PASSWORD_REQUIRED',
            tr(
                '缺少密码，请交互输入或设置环境变量 R0_ACCOUNT_PASSWORD',
                'Set R0_ACCOUNT_PASSWORD or enter the password interactively',
            ),
        )
    with server.cloud.lock:
        result = server.cloud.login(body)
    info = result.get('user') or {}
    return out(
        args,
        result,
        [
            tr(
                f'已登录：{info.get("email") or args.email}',
                f'Signed in as {info.get("email") or args.email}',
            ),
            tr(f'套餐：{info.get("plan") or "无"}', f'Plan: {info.get("plan") or "None"}'),
        ],
    )


def cmd_account_logout(args, server):
    with server.cloud.lock:
        result = server.cloud.logout()
    return out(args, result, [tr('已退出登录', 'Signed out')])


def cmd_account_register(args, server):
    body = {
        'email': args.email,
        'password': args.password,
        'name': args.name or args.email,
        'code': args.code or '',
    }
    if not body['password']:
        body['password'] = _password(args, '', tr('账号密码: ', 'Password: '))
    with server.cloud.lock:
        result = server.cloud.register(body, 'r0browser-cli')
    return out(args, result, [tr(f'注册完成：{args.email}', f'Registered {args.email}')])


def cmd_account_register_code(args, server):
    with server.cloud.lock:
        result = server.cloud.register_code({'email': args.email})
    return out(args, result, [tr('验证码已发送到邮箱', 'Check your email for the code')])


def cmd_account_recovery_code(args, server):
    with server.cloud.lock:
        result = server.cloud.recovery_code({'email': args.email})
    return out(
        args, result, [tr('找回密码的验证码已发送到邮箱', 'Check your email for the recovery code')]
    )


def cmd_account_reset_password(args, server):
    body = {
        'email': args.email,
        'code': args.code,
        'password': args.password,
    }
    if not body['password']:
        body['password'] = _password(args, '', tr('新密码: ', 'New password: '))
    with server.cloud.lock:
        result = server.cloud.recovery_reset(body)
    return out(args, result, [tr('密码已重置', 'Password reset')])


def cmd_account_info(args, server):
    with server.cloud.lock:
        result = server.cloud.info()
    user = result.get('user') or {}
    mode = result.get('mode') or '-'
    lines = [
        tr(
            f'登录状态：{"已登录" if result.get("signed_in") else "未登录"}',
            f'Account: {"signed in" if result.get("signed_in") else "signed out"}',
        ),
        tr(f'邮箱：{user.get("email") or "-"}', f'Email: {user.get("email") or "-"}'),
        tr(f'套餐：{user.get("plan") or "-"}', f'Plan: {user.get("plan") or "-"}'),
        tr(f'服务模式：{mode}', f'Service: {mode}'),
    ]
    entitlement = user.get('entitlement') or {}
    if entitlement:
        lines.append(
            tr(
                f'到期时间：{entitlement.get("expires_at") or "-"}',
                f'Expires: {entitlement.get("expires_at") or "-"}',
            )
        )
    return out(args, result, lines)


def cmd_account_trial(args, server):
    result = server.cloud.http('public/registration-trial')
    return out(args, result, [json.dumps(result, ensure_ascii=False, indent=2)])


def cmd_account_mode(args, server):
    if args.mode_action == 'get':
        with server.cloud.lock:
            result = server.cloud.mode_info()
        mode = result['mode']
        return out(
            args,
            result,
            [
                tr(f'服务模式：{mode}', f'Service: {mode}'),
                tr(f'来源：{result.get("origin")}', f'Origin: {result.get("origin")}'),
            ],
        )
    if not args.mode:
        raise UsageError(
            tr('请指定要切换的线路，例如 account mode set cn', 'Specify a region, e.g. account mode set cn')
        )
    if server.client_updater.busy():
        raise SystemExit(
            tr(
                '请等待客户端更新下载完成，再切换服务模式',
                'Finish the client download before switching services',
            )
        )
    if any(
        profile['status'] in ('starting', 'running', 'stopping')
        for profile in server.listing()['profiles']
    ):
        raise SystemExit(
            tr(
                '请先关闭正在运行的浏览器环境，再切换服务模式',
                'Close running profiles before switching services',
            )
        )
    result = server.switch_region(args.mode)
    mode = result['mode']
    return out(
        args,
        result,
        [tr(f'服务模式已切换为 {mode}', f'Switched to {mode}')],
    )


# ── 浏览器环境 ──────────────────────────────────────────────────────────────


def _resolve_ids(server, values):
    """Return the full ID of every environment that a command was given.

    The list of the environments shows the ID shortened, so that is what the
    user copies. A command therefore takes the full ID as well as the
    beginning of it.
    """
    return [server.resolve_profile_id(value) for value in values]


def _profile_rows(profiles):
    return [
        {
            'id': profile.get('id', ''),
            'short': str(profile.get('id', ''))[:8],
            'name': profile.get('name', ''),
            'group': profile.get('group', ''),
            'status': profile.get('status', ''),
            'proxy': profile.get('proxy_server', '') or '-',
            'timezone': profile.get('timezone', ''),
            'headless': tr('是', 'Yes') if profile.get('headless') else tr('否', 'No'),
            'worker_id': profile.get('worker_id', ''),
        }
        for profile in profiles
    ]


def cmd_env_list(args, server):
    profiles = server.listing()['profiles']
    if args.search:
        needle = args.search.lower()
        fields = ('name', 'group', 'tags', 'note', 'proxy_server', 'id')
        profiles = [
            profile
            for profile in profiles
            if needle in ' '.join(str(profile.get(field) or '') for field in fields).lower()
        ]
    if args.group:
        profiles = [
            profile for profile in profiles if str(profile.get('group') or '') == args.group
        ]
    if args.status:
        profiles = [
            profile for profile in profiles if str(profile.get('status') or '') == args.status
        ]
    rows = _profile_rows(profiles)
    if args.stats:
        counts = {'total': len(profiles)}
        for profile in profiles:
            counts[profile.get('status', '')] = counts.get(profile.get('status', ''), 0) + 1
        counts['groups'] = len({profile.get('group', '') for profile in profiles})
        counts['with_proxy'] = sum(1 for profile in profiles if profile.get('proxy_server'))
        labels = {
            'total': tr('全部', 'Total'),
            'groups': tr('分组', 'Groups'),
            'with_proxy': tr('有代理', 'With proxy'),
        }
        lines = [f'{labels.get(name, name)}: {value}' for name, value in counts.items()]
        return out(args, {'profiles': profiles, 'stats': counts}, lines)
    columns = [
        ('ID', 'short'),
        (tr('名称', 'Name'), 'name'),
        (tr('分组', 'Group'), 'group'),
        (tr('状态', 'Status'), 'status'),
        (tr('代理', 'Proxy'), 'proxy'),
        (tr('时区', 'Time zone'), 'timezone'),
        (tr('无头', 'Headless'), 'headless'),
    ]
    lines = _render_table(rows, columns) or [tr('没有符合条件的浏览器环境', 'No matching profiles')]
    return out(args, {'profiles': profiles}, lines)


def cmd_env_show(args, server):
    pid = server.resolve_profile_id(args.id)
    profile = next(
        (item for item in server.listing()['profiles'] if item.get('id') == pid),
        None,
    )
    if profile is None:
        raise SystemExit(tr(f'找不到环境：{args.id}', f'Profile not found: {args.id}'))
    lines = [
        f'ID      ：{profile.get("id")}',
        tr(f'名称    ：{profile.get("name")}', f'Name: {profile.get("name")}'),
        tr(f'分组    ：{profile.get("group")}', f'Group: {profile.get("group")}'),
        tr(f'状态    ：{profile.get("status")}', f'Status: {profile.get("status")}'),
        tr(f'工作序号：{profile.get("worker_id")}', f'Worker: {profile.get("worker_id")}'),
        tr(f'操作系统：{profile.get("platform")}', f'OS: {profile.get("platform")}'),
        tr(f'时区    ：{profile.get("timezone")}', f'Time zone: {profile.get("timezone")}'),
        tr(f'语言    ：{profile.get("language")}', f'Language: {profile.get("language")}'),
        tr(
            f'语言自动：{"是" if profile.get("language_auto") else "否"}',
            f'Automatic language: {"yes" if profile.get("language_auto") else "no"}',
        ),
        tr(f'起始网址：{profile.get("url")}', f'Startup URL: {profile.get("url")}'),
        tr(
            f'代理    ：{profile.get("proxy_server") or "-"}',
            f'Proxy: {profile.get("proxy_server") or "-"}',
        ),
        tr(
            f'前置代理：{profile.get("proxy_preproxy") or "-"}',
            f'Upstream proxy: {profile.get("proxy_preproxy") or "-"}',
        ),
        tr(
            f'代理密码：{_secret(profile.get("has_password"))}',
            f'Proxy password: {_secret(profile.get("has_password"))}',
        ),
        tr(
            f'无头模式：{"是" if profile.get("headless") else "否"}',
            f'Headless: {"yes" if profile.get("headless") else "no"}',
        ),
        tr(
            f'CDP 反检测：{"开" if profile.get("cdp_anti_detection") else "关"}',
            f'CDP compatibility: {"on" if profile.get("cdp_anti_detection") else "off"}',
        ),
    ]
    if args.cdp:
        lines.append(
            tr(f'CDP 地址：{profile.get("cdp") or "-"}', f'CDP URL: {profile.get("cdp") or "-"}')
        )
    geo = profile.get('geo') or {}
    if geo:
        lines.append(
            tr(
                f'出口位置：{geo.get("ip") or "-"} {geo.get("country") or ""} {geo.get("city") or ""}',
                f'Location: {geo.get("ip") or "-"} {geo.get("country") or ""} {geo.get("city") or ""}',
            ).rstrip()
        )
    return out(args, profile, lines)


def _profile_body(args, server):
    """Build the body of an environment from the options of the command."""
    body = {}
    for field, option in (
        ('name', 'name'),
        ('group', 'group'),
        ('tags', 'tags'),
        ('note', 'note'),
        ('platform', 'platform'),
        ('timezone', 'timezone'),
        ('language', 'language'),
        ('url', 'url'),
        ('fingerprint', 'fingerprint'),
        ('fingerprint_template_id', 'fingerprint_template_id'),
        ('fingerprint_generation_mode', 'fingerprint_mode'),
        ('webrtc_mode', 'webrtc_mode'),
        ('kernel_version', 'kernel_version'),
        ('proxy_server', 'proxy_server'),
        ('proxy_username', 'proxy_username'),
        ('proxy_password', 'proxy_password'),
        ('proxy_id', 'proxy_id'),
        ('proxy_preproxy', 'preproxy'),
        ('proxy_preproxy_username', 'preproxy_username'),
        ('proxy_preproxy_password', 'preproxy_password'),
        ('proxy_refresh_url', 'proxy_refresh_url'),
    ):
        value = getattr(args, option, None)
        if value not in (None, ''):
            body[field] = value
    if getattr(args, 'headless', False):
        body['headless'] = True
    if getattr(args, 'no_headless', False):
        body['headless'] = False
    if getattr(args, 'cdp_anti_detection', False):
        body['cdp_anti_detection'] = True
    if getattr(args, 'no_cdp_anti_detection', False):
        body['cdp_anti_detection'] = False
    if getattr(args, 'cookie_file', ''):
        with open(args.cookie_file, encoding='utf-8') as handle:
            body['cookie_text'] = handle.read()
    if getattr(args, 'no_geo', False):
        body['auto_geo'] = False
    if getattr(args, 'auto_language', False):
        body['language_auto'] = True
    elif getattr(args, 'no_auto_language', False):
        body['language_auto'] = False
    elif body.get('language'):
        # A language that is written down is the choice of the user, so the
        # language stops following the country of the exit address.
        body['language_auto'] = False
    return body


def cmd_env_create(args, server):
    body = _profile_body(args, server)
    if not body.get('name'):
        raise SystemExit(tr('缺少环境名称，请用 --name 传入', 'Provide a profile name with --name'))
    with server.cloud.lock:
        result = server.create_profile(body)
    lines = [
        tr(f'已创建环境：{result["name"]}', f'Created profile: {result["name"]}'),
        f'ID：{result["id"]}',
        tr(f'工作序号：{result.get("worker_id")}', f'Worker: {result.get("worker_id")}'),
    ]
    if result.get('geo_error'):
        lines.append(
            tr(
                f'位置查询失败：{result["geo_error"]}',
                f'Location lookup failed: {result["geo_error"]}',
            )
        )
    return out(args, result, lines)


def cmd_env_edit(args, server):
    pid = server.resolve_profile_id(args.id)
    body = _profile_body(args, server)
    for item in args.set or []:
        if '=' not in item:
            raise SystemExit(
                tr(f'--set 需要 key=value 的写法：{item}', f'Expected --set key=value: {item}')
            )
        key, _, value = item.partition('=')
        key = key.strip()
        value = value.strip()
        if key in ('headless', 'cdp_anti_detection'):
            body[key] = value.lower() in ('1', 'true', 'yes', 'on')
        elif key in ('auto_geo', 'language_auto'):
            body[key] = value.lower() in ('1', 'true', 'yes', 'on')
        else:
            body[key] = value
    if not body:
        raise SystemExit(
            tr('没有要修改的内容，请用 --set 或对应的选项', 'Use --set or provide a field to edit')
        )
    with server.cloud.lock:
        result = server.action(pid, 'edit', body)
    return out(args, result, [tr(f'已保存环境：{pid}', f'Saved profile: {pid}')])


def cmd_env_copy(args, server):
    pid = server.resolve_profile_id(args.id)
    with server.cloud.lock:
        result = server.action(pid, 'copy', {})
    return out(
        args,
        result,
        [
            tr(
                f'已复制环境：{result.get("name", "")}', f'Copied profile: {result.get("name", "")}'
            ),
            f'ID：{result.get("id", "")}',
        ],
    )


def cmd_env_delete(args, server):
    ids = _resolve_ids(server, args.ids)
    _confirm(args, tr(f'确定删除 {len(ids)} 个环境吗？', f'Delete {len(ids)} profiles?'))
    results = []
    for pid in ids:
        with server.cloud.lock:
            results.append(server.action(pid, 'delete', {}))
    return out(
        args, results, [tr(f'已删除 {len(results)} 个环境', f'Deleted profiles: {len(results)}')]
    )


def _prepare_kernels(server, ids, progress=None):
    """Prepare each required version once before starting any profile."""
    versions = set()
    for profile in server.listing()['profiles']:
        if profile['id'] not in ids:
            continue
        version = profile.get('kernel_version') or server.kernels.current_version()
        if version in versions:
            continue
        versions.add(version)
        if server.kernels.has_version(version):
            release = server.kernels.pending_repair(version)
        else:
            release = server.kernels.release_to_install(version)
        if release:
            kernels.download(server.kernels, release['id'], progress=progress)


def _progress(args):
    if args.json or not sys.stderr.isatty():
        return None

    def render(status, percent):
        print(f'  {status} {percent}%', file=sys.stderr, flush=True)

    return render


def _open_target(args):
    """Resolve syntax before creating a profile or starting a download."""
    from urllib.parse import urlsplit

    selector, url = args.profile, args.url
    if args.id is not None:
        if selector is not None or ':' in args.id:
            if url is not None:
                raise UsageError(tr('请只提供一个启动网址', 'Specify only one startup URL.'))
            url = args.id
        else:
            selector = args.id
    if selector is not None:
        selector = selector.strip()
        if not selector:
            raise UsageError(tr('请指定环境名称或 ID', 'Specify a profile name or ID.'))
    if url is not None and url != 'about:blank':
        try:
            parsed = urlsplit(url)
            valid = (
                parsed.scheme in ('http', 'https')
                and parsed.hostname
                and parsed.username is None
                and parsed.port != 0
                and len(url) <= 4000
                and '\\' not in url
                and all(char.isprintable() and not char.isspace() for char in url)
            )
        except ValueError:
            valid = False
        if not valid:
            raise UsageError(
                tr(
                    '启动网址须为不含账号密码的 HTTP、HTTPS 地址或 about:blank',
                    'Use an HTTP or HTTPS URL without credentials, or about:blank.',
                )
            )
    return selector, url


def _open_profile(profiles, selector):
    if selector is None:
        if not profiles:
            return None
        matches = profiles
    else:
        # A full ID remains unambiguous even if a profile has the same name.
        for profile in profiles:
            if profile['id'] == selector:
                return profile
        prefix = all(char in '0123456789abcdefABCDEF' for char in selector)
        matches = [
            profile
            for profile in profiles
            if profile.get('name') == selector
            or (prefix and profile['id'].lower().startswith(selector.lower()))
        ]
        if not matches:
            raise ValueError(
                tr('找不到环境，请运行 r0browser list', 'Profile not found. Run r0browser list.')
            )
    if len(matches) > 1:
        candidates = ', '.join(
            f'{json.dumps(p.get("name", ""), ensure_ascii=False)} ({p["id"]})' for p in matches[:5]
        )
        raise ValueError(
            tr(
                '匹配到多个环境，请用 r0browser open ID 指定环境：',
                'Multiple profiles. Use r0browser open ID. Matches: ',
            )
            + candidates
        )
    return matches[0]


def cmd_open(args, server):
    selector, url = _open_target(args)
    profile = _open_profile(server.listing()['profiles'], selector)
    if profile is None:
        if not server.cloud.info().get('signed_in'):
            raise ValueError(tr('请先运行 r0browser login', 'Sign in with r0browser login first.'))
        _confirm(
            args,
            tr(
                '创建第一个环境并占用一个实例名额？',
                'Create the first profile using one plan slot?',
            ),
        )
        with server.cloud.lock:
            profile = server.create_profile({'name': 'Default', 'headless': False})
    args.ids = [profile['id']]
    if url or args.headless:
        if profile.get('status') in ('starting', 'running', 'stopping'):
            raise _active_open_error()
        return cmd_env_start(args, server, open_url=url, open_headless=args.headless)
    return cmd_env_start(args, server)


def _active_open_error():
    return ValueError(
        tr(
            '临时启动选项只能用于已停止的环境，请先关闭环境再试',
            'Stop the profile before applying one-time launch options.',
        )
    )


def cmd_env_start(args, server, **launch_options):
    ids = _resolve_ids(server, args.ids)
    _prepare_kernels(server, ids, _progress(args))
    results = []
    for pid in ids:
        with server.cloud.lock:
            result = server.action(pid, 'start', {}, **launch_options)
            if launch_options and result.get('already_active'):
                raise _active_open_error()
            results.append(result)
    lines = [tr(f'已启动 {len(results)} 个环境', f'Started profiles: {len(results)}')]
    if args.wait:
        for index, pid in enumerate(ids):
            state = server.wait_for_profile(pid, ('running',), args.timeout)
            results[index] = {**results[index], 'id': pid, 'status': state['status']}
            lines.append(f'  {pid}：{state["status"]}')
    return out(args, results, lines)


def cmd_env_stop(args, server):
    ids = _resolve_ids(server, args.ids)
    results = []
    for pid in ids:
        with server.cloud.lock:
            results.append(server.action(pid, 'stop', {}))
    lines = [tr(f'已关闭 {len(results)} 个环境', f'Stopped profiles: {len(results)}')]
    if args.wait:
        for index, pid in enumerate(ids):
            state = server.wait_for_profile(pid, ('stopped', 'error'), args.timeout)
            results[index] = {**results[index], 'id': pid, 'status': state['status']}
            lines.append(f'  {pid}：{state["status"]}')
    return out(args, results, lines)


def cmd_env_prioritize(args, server):
    pid = server.resolve_profile_id(args.id)
    with server.cloud.lock:
        result = server.action(pid, 'prioritize', {})
    return out(args, result, [tr(f'已把 {pid} 设为优先使用', f'Prioritized {pid}')])


def cmd_env_export(args, server):
    ids = _resolve_ids(server, args.ids) if args.ids else None
    result = server.export_profiles(ids)
    return out(
        args,
        result,
        [
            tr(
                f'已导出 {result["count"]} 个环境到 {result["path"]}',
                f'Exported {result["count"]} profiles to {result["path"]}',
            )
        ],
    )


def cmd_env_import(args, server):
    with open(args.file, encoding='utf-8') as handle:
        items = json.load(handle)
    if not isinstance(items, list):
        raise SystemExit(tr('导入的文件里应当是一个环境列表', 'Expected a list of profiles'))
    created = []
    failed = []
    for item in items:
        body = dict(item)
        # A bulk import asks for no lookup, because it would ask the services
        # of the internet once for every environment of the file.
        body['auto_geo'] = False
        try:
            with server.cloud.lock:
                created.append(server.create_profile(body))
        except Exception as exc:  # noqa: BLE001 - one broken entry must not stop the rest
            failed.append({'name': body.get('name', ''), 'error': str(exc)})
    lines = [tr(f'已导入 {len(created)} 个环境', f'Imported profiles: {len(created)}')]
    for item in failed:
        lines.append(
            tr(
                f'  失败：{item["name"]} — {item["error"]}',
                f'  Failed: {item["name"]} — {item["error"]}',
            )
        )
    return out(args, {'created': created, 'failed': failed}, lines)


def cmd_env_check(args, server):
    """体检一个正在运行的环境：读指纹，跑两个检测站，给分数。

    取分要等。每个站点在服务端跑完之前，页面上写的是中间值，所以这里一直
    等到页面不再写「检测中」才读分数。
    """
    pid = server.resolve_profile_id(args.id)
    result = server.environment_check(pid, args.budget, args.output_dir or '')
    fingerprint = result.get('fingerprint') or {}
    user_agent_data = fingerprint.get('user_agent_data') or {}
    screen = fingerprint.get('screen') or []
    languages = [str(item) for item in (fingerprint.get('languages') or [])]
    lines = [
        tr(f'环境：{pid}', f'Profile: {pid}'),
        tr(f'页面：{result.get("url") or "-"}', f'Page: {result.get("url") or "-"}'),
        '',
        tr('指纹：', 'Fingerprint:'),
        tr(
            f'  平台 ：{fingerprint.get("platform") or "-"}',
            f'  Platform: {fingerprint.get("platform") or "-"}',
        ),
        f'  UA-CH：{user_agent_data.get("platform") or "-"}',
        f'  UA   ：{fingerprint.get("ua") or "-"}',
        tr(
            f'  时区 ：{fingerprint.get("timezone") or "-"}',
            f'  Time zone: {fingerprint.get("timezone") or "-"}',
        ),
        tr(f'  语言 ：{", ".join(languages) or "-"}', f'  Language: {", ".join(languages) or "-"}'),
        tr(
            f'  显卡 ：{fingerprint.get("webgl_renderer") or "-"}',
            f'  GPU: {fingerprint.get("webgl_renderer") or "-"}',
        ),
        f'  屏幕 ：{"x".join(str(item) for item in screen) if screen else "-"}',
        '',
        tr('体检项：', 'Checks:'),
    ]
    marks = {
        'pass': tr('通过', 'Pass'),
        'warn': tr('注意', 'Review'),
        'info': tr('说明', 'Details'),
    }
    for check in result.get('checks') or []:
        mark = marks.get(check.get('level'), tr('注意', 'Review'))
        lines.append(f'  {mark}  {check.get("name")}：{check.get("detail")}')
    lines.append('')
    lines.append(tr('检测站：', 'Sites:'))
    sites = result.get('sites') or []
    for site in sites:
        lines.append(
            tr(
                f'  {site.get("name")}：{site.get("score") or "未取到分数"}',
                f'  {site.get("name")}: {site.get("score") or "unknown"}',
            )
        )
        for line in site.get('lines') or []:
            lines.append(f'    {line}')
        if site.get('screenshot'):
            lines.append(
                tr(f'    截图：{site["screenshot"]}', f'    Screenshot: {site["screenshot"]}')
            )
    out(args, result, lines)
    if args.strict:
        missed = [
            tr(
                f'{site.get("name")} {site.get("score") or "未取到分数"}',
                f'{site.get("name")} {site.get("score") or "unknown"}',
            )
            for site in sites
            if site.get('score') != '100%'
        ]
        if missed:
            raise SystemExit(tr('检测站没有拿到满分：', 'Incomplete results: ') + '，'.join(missed))
    return result


# ── 代理库 ──────────────────────────────────────────────────────────────────


def cmd_proxy_list(args, server):
    proxies = server.saved_proxies()
    rows = [
        {
            'id': item.get('id', ''),
            'short': str(item.get('id', ''))[:8],
            'name': item.get('name', ''),
            'server': item.get('server', ''),
            'username': item.get('username', '') or '-',
            'preproxy': item.get('preproxy', '') or '-',
            'refresh_url': item.get('refresh_url', '') or '-',
            'usage': item.get('usage', 0),
        }
        for item in proxies
    ]
    columns = [
        ('ID', 'short'),
        (tr('名称', 'Name'), 'name'),
        (tr('地址', 'Address'), 'server'),
        (tr('用户名', 'Username'), 'username'),
        (tr('前置代理', 'Upstream'), 'preproxy'),
        (tr('刷新地址', 'Refresh URL'), 'refresh_url'),
        (tr('使用中', 'In use'), 'usage'),
    ]
    lines = _render_table(rows, columns) or [tr('代理库是空的', 'No proxies saved')]
    return out(args, proxies, lines)


def cmd_proxy_add(args, server):
    body = {
        'name': args.name,
        'server': args.server,
        'username': args.username or '',
        'password': args.password or '',
        'preproxy': args.preproxy or '',
        'preproxy_username': args.preproxy_username or '',
        'preproxy_password': args.preproxy_password or '',
        'refresh_url': args.refresh_url or '',
    }
    result = server.create_saved_proxy(body)
    return out(
        args,
        result,
        [
            tr(f'已保存代理：{result["name"]}', f'Saved proxy: {result["name"]}'),
            f'ID：{result["id"]}',
        ],
    )


def cmd_proxy_update(args, server):
    body = {}
    for field, option in (
        ('name', 'name'),
        ('server', 'server'),
        ('username', 'username'),
        ('password', 'password'),
        ('preproxy', 'preproxy'),
        ('preproxy_username', 'preproxy_username'),
        ('preproxy_password', 'preproxy_password'),
        ('refresh_url', 'refresh_url'),
    ):
        value = getattr(args, option, None)
        if value not in (None, ''):
            body[field] = value
    if args.clear_password:
        body['password'] = ''
    if args.clear_preproxy_password:
        body['preproxy_password'] = ''
    if args.clear_refresh_url:
        body['refresh_url'] = ''
    if not body:
        raise SystemExit(tr('没有要修改的内容', 'No changes specified'))
    result = server.update_saved_proxy(args.id, body)
    return out(args, result, [tr(f'已保存代理：{args.id}', f'Saved proxy: {args.id}')])


def cmd_proxy_delete(args, server):
    _confirm(args, tr(f'确定删除代理 {args.id} 吗？', f'Delete proxy {args.id}?'))
    result = server.delete_saved_proxy(args.id)
    return out(args, result, [tr(f'已删除代理：{args.id}', f'Deleted proxy: {args.id}')])


def cmd_proxy_delete_all(args, server):
    """Empty the library of proxies at once.

    The environments that used a proxy keep their own connection, so nothing
    that is already running is touched.
    """
    _confirm(
        args,
        tr(
            '确定删除代理库里的全部代理吗？已经创建的环境保留自己的连接。',
            'Delete all saved proxies? Existing profiles retain their connection settings.',
        ),
    )
    result = server.delete_all_saved_proxies()
    return out(
        args,
        result,
        [
            tr(
                f'已删除 {result.get("deleted", 0)} 条代理',
                f'Deleted proxies: {result.get("deleted", 0)}',
            )
        ],
    )


def cmd_proxy_sites(args, server):
    """The sites a proxy can be checked with."""
    result = server.proxy_sites()
    rows = [
        {
            'id': item.get('id', ''),
            'name': item.get('name', ''),
            'url': item.get('url', ''),
        }
        for item in result.get('sites') or []
    ]
    columns = [('ID', 'id'), (tr('名称', 'Name'), 'name'), (tr('地址', 'Address'), 'url')]
    lines = _render_table(rows, columns) or [tr('没有可用的检测站', 'No test sites available')]
    return out(args, result, lines)


def cmd_proxy_parse(args, server):
    """Read a proxy out of the text the user pasted."""
    text = args.text or ''
    if not text.strip() and not sys.stdin.isatty():
        text = sys.stdin.read()
    if not text.strip():
        raise SystemExit(
            tr('请把代理信息作为参数传入，或从标准输入读入', 'Pass a proxy or read it from stdin')
        )
    result = server.proxy_parse({'text': text})
    lines = [
        tr(f'协议：{result.get("scheme") or "-"}', f'Protocol: {result.get("scheme") or "-"}'),
        tr(f'主机：{result.get("host") or "-"}', f'Host: {result.get("host") or "-"}'),
        tr(f'端口：{result.get("port") or "-"}', f'Port: {result.get("port") or "-"}'),
        tr(
            f'用户名：{result.get("username") or "-"}', f'Username: {result.get("username") or "-"}'
        ),
        tr(
            f'密码：{"（已识别，不回显）" if result.get("password") else "-"}',
            f'Password: {"(hidden)" if result.get("password") else "-"}',
        ),
        tr(
            f'IP 版本：{result.get("ip_version") or "-"}',
            f'IP version: {result.get("ip_version") or "-"}',
        ),
        tr(
            f'刷新地址：{result.get("refresh_url") or "-"}',
            f'Refresh URL: {result.get("refresh_url") or "-"}',
        ),
        tr(f'地址：{result.get("server") or "-"}', f'Address: {result.get("server") or "-"}'),
    ]
    return out(args, result, lines)


def _proxy_request_body(args):
    """The proxy a command works on, in the shape the manager reads."""
    return {
        'proxy_server': args.proxy_server or '',
        'proxy_username': args.proxy_username or '',
        'proxy_password': args.proxy_password or '',
        'proxy_preproxy': args.preproxy or '',
        'proxy_preproxy_username': args.preproxy_username or '',
        'proxy_preproxy_password': args.preproxy_password or '',
        'profile_id': args.profile_id or '',
        'proxy_id': args.proxy_id or '',
    }


def cmd_proxy_check(args, server):
    """Test the proxy and tell the exit address and the way that was found."""
    if not (args.proxy_server or args.profile_id or args.proxy_id):
        raise SystemExit(
            tr(
                '请用 --proxy-server、--profile-id 或 --proxy-id 指定要检测的代理',
                'Choose a proxy with --proxy-server, --profile-id or --proxy-id',
            )
        )
    body = _proxy_request_body(args)
    body['site'] = args.site or ''
    result = server.proxy_check(body)
    # The answer carries the credential of the hop that was found, so it is
    # taken out before the result is printed.
    payload = {
        key: value for key, value in result.items() if key not in ('password', 'preproxy_password')
    }
    lines = [
        tr(f'出口地址：{result.get("ip") or "-"}', f'Address: {result.get("ip") or "-"}'),
        tr(f'国家/地区：{result.get("country") or "-"}', f'Region: {result.get("country") or "-"}'),
        tr(f'城市：{result.get("city") or "-"}', f'City: {result.get("city") or "-"}'),
        tr(f'运营商：{result.get("isp") or "-"}', f'ISP: {result.get("isp") or "-"}'),
        tr(f'时区：{result.get("timezone") or "-"}', f'Time zone: {result.get("timezone") or "-"}'),
        tr(
            f'检测站：{result.get("site_name") or result.get("site") or "-"}',
            f'Site: {result.get("site_name") or result.get("site") or "-"}',
        ),
        tr(f'连接方式：{result.get("route") or "-"}', f'Route: {result.get("route") or "-"}'),
        tr(
            f'前置代理：{result.get("preproxy") or "-"}',
            f'Upstream proxy: {result.get("preproxy") or "-"}',
        ),
        tr(
            f'问题：{"；".join(result.get("problems") or []) or "无"}',
            f'Issues: {", ".join(result.get("problems") or []) or "None"}',
        ),
    ]
    return out(args, payload, lines)


def cmd_proxy_refresh(args, server):
    """Ask the provider of a dynamic proxy for a new address of it."""
    body = _proxy_request_body(args)
    refresh_url = args.refresh_url or ''
    if not refresh_url and args.proxy_id:
        saved = server.saved_proxy(args.proxy_id) or {}
        refresh_url = str(saved.get('refresh_url') or '')
    if not refresh_url:
        raise SystemExit(
            tr(
                '请用 --refresh-url 给出刷新地址，或用 --proxy-id 指向代理库里已保存刷新地址的代理',
                'Supply --refresh-url or a saved --proxy-id with a refresh URL',
            )
        )
    body['refresh_url'] = refresh_url
    result = server.proxy_refresh(body)
    lines = [
        tr(
            f'新的代理地址：{result.get("server") or "-"}',
            f'New address: {result.get("server") or "-"}',
        ),
        tr(f'主机：{result.get("host") or "-"}', f'Host: {result.get("host") or "-"}'),
        tr(f'端口：{result.get("port") or "-"}', f'Port: {result.get("port") or "-"}'),
        tr(
            f'IP 版本：{result.get("ip_version") or "-"}',
            f'IP version: {result.get("ip_version") or "-"}',
        ),
    ]
    return out(args, result, lines)


def cmd_proxy_locate(args, server):
    if not (args.proxy_server or args.profile_id or args.proxy_id):
        raise SystemExit(
            tr(
                '请用 --proxy-server、--profile-id 或 --proxy-id 指定要查询的代理',
                'Choose --proxy-server, --profile-id or --proxy-id for the lookup',
            )
        )
    body = _proxy_request_body(args)
    result = server.proxy_locate(body)
    lines = [
        tr(f'出口地址：{result.get("ip") or "-"}', f'Address: {result.get("ip") or "-"}'),
        tr(f'国家/地区：{result.get("country") or "-"}', f'Region: {result.get("country") or "-"}'),
        tr(f'城市：{result.get("city") or "-"}', f'City: {result.get("city") or "-"}'),
        tr(f'运营商：{result.get("isp") or "-"}', f'ISP: {result.get("isp") or "-"}'),
        tr(f'时区：{result.get("timezone") or "-"}', f'Time zone: {result.get("timezone") or "-"}'),
    ]
    return out(args, result, lines)


# ── 分组 ────────────────────────────────────────────────────────────────────


def cmd_group_list(args, server):
    groups = server.saved_groups()
    rows = [
        {
            'id': item.get('id', ''),
            'short': str(item.get('id', ''))[:8],
            'name': item.get('name', ''),
            'usage': item.get('usage', 0),
        }
        for item in groups
    ]
    columns = [('ID', 'short'), (tr('名称', 'Name'), 'name'), (tr('环境数', 'Profiles'), 'usage')]
    lines = _render_table(rows, columns) or [tr('还没有分组', 'No groups')]
    return out(args, groups, lines)


def cmd_group_add(args, server):
    result = server.create_saved_group({'name': args.name})
    return out(
        args,
        result,
        [
            tr(f'已创建分组：{args.name}', f'Created group: {args.name}'),
            f'ID：{result.get("id", "")}',
        ],
    )


def cmd_group_rename(args, server):
    result = server.update_saved_group(args.id, {'name': args.name})
    return out(args, result, [tr(f'已重命名分组：{args.name}', f'Renamed group: {args.name}')])


def cmd_group_delete(args, server):
    _confirm(args, tr(f'确定删除分组 {args.id} 吗？', f'Delete group {args.id}?'))
    result = server.delete_saved_group(args.id)
    return out(args, result, [tr(f'已删除分组：{args.id}', f'Deleted group: {args.id}')])


# ── 运行日志 ────────────────────────────────────────────────────────────────


def cmd_log_list(args, server):
    events = server.recent_events(args.limit)
    rows = [
        {
            'time': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(item.get('time', 0))),
            'name': item.get('name', ''),
            'action': item.get('action', ''),
            'detail': item.get('detail', ''),
        }
        for item in events
    ]
    columns = [
        (tr('时间', 'Time'), 'time'),
        (tr('对象', 'Item'), 'name'),
        (tr('动作', 'Action'), 'action'),
        (tr('详情', 'Details'), 'detail'),
    ]
    lines = _render_table(rows, columns) or [tr('日志是空的', 'No log entries')]
    return out(args, events, lines)


# ── AI MCP ──────────────────────────────────────────────────────────────────


def _mcp_port(value, *, dynamic=False):
    port = int(value)
    if not (0 if dynamic else 1) <= port <= 65535:
        raise argparse.ArgumentTypeError(tr('端口超出范围', 'Port out of range'))
    return port


def cmd_mcp_config(args, server):
    config = server.mcp_config(args.port)
    if args.json or args.format in ('json', 'claude'):
        # Claude Code expands environment references in a project .mcp.json.
        data = config['config'] if args.format == 'claude' else config
        return out(args, data, [json.dumps(data, ensure_ascii=False, indent=2)])
    if args.format == 'codex':
        block = (
            '[mcp_servers.r0browser-manager]\n'
            f'url = "{config["url"]}"\n'
            f'env_http_headers = {{ "{config["header_name"]}" = "R0_API_KEY" }}\n'
            'default_tools_approval_mode = "writes"'
        )
        return out(args, config, [block])
    if args.format == 'skill':
        return out(args, config, [config['skill_markdown']])
    lines = [
        tr(f'地址：{config["url"]}', f'Address: {config["url"]}'),
        tr(f'请求头：{config["header_name"]}', f'Header: {config["header_name"]}'),
    ]
    lines.append(tr('密钥环境变量：R0_API_KEY', 'Key environment variable: R0_API_KEY'))
    lines.append(tr(f'工具数：{len(config["tools"])}', f'Tools: {len(config["tools"])}'))
    return out(args, config, lines)


def cmd_mcp_tools(args, server):
    tools = server.MCP_TOOLS
    rows = [
        {
            'name': tool.get('name', ''),
            'description': (tool.get('description') or '').split('\n')[0],
            'read_only': tr('是', 'Yes')
            if (tool.get('annotations') or {}).get('readOnlyHint')
            else tr('否', 'No'),
            'destructive': tr('是', 'Yes')
            if (tool.get('annotations') or {}).get('destructiveHint')
            else tr('否', 'No'),
        }
        for tool in tools
    ]
    columns = [
        (tr('工具', 'Tool'), 'name'),
        (tr('说明', 'Details'), 'description'),
        (tr('只读', 'Read only'), 'read_only'),
        (tr('破坏性', 'Destructive'), 'destructive'),
    ]
    lines = _render_table(rows, columns)
    return out(args, tools, lines)


def cmd_mcp_call(args, server):
    from . import mcp_client

    arguments = {}
    if args.args:
        try:
            arguments = json.loads(args.args)
        except ValueError as exc:
            raise SystemExit(
                tr(f'--args 不是合法的 JSON：{exc}', f'Invalid JSON in --args: {exc}')
            ) from None
    if not isinstance(arguments, dict):
        raise SystemExit(tr('--args 必须是一个 JSON 对象', '--args expects a JSON object'))
    for item in args.arg or []:
        if '=' not in item:
            raise SystemExit(tr('--arg 需要 key=value 的写法', 'Expected --arg key=value'))
        key, _, value = item.partition('=')
        arguments[key.strip()] = value.strip()
    # A short-lived CLI process cannot retain the session from browser_connect.
    # Profile-only actions remain usable without a running service.
    if args.tool.startswith('browser_') or args.port is not None:
        result = mcp_client.call(args.port or DEFAULT_PORT, server.mcp_api_key(), args.tool, arguments)
    else:
        result = server.mcp_tool_call(args.tool, arguments)
    payload = mcp_client.unpack(result)
    text = (
        payload
        if isinstance(payload, str)
        else json.dumps(payload, ensure_ascii=False, indent=2, default=str)
    )
    return out(args, payload, [text])


# ── 费用中心 ────────────────────────────────────────────────────────────────


def cmd_billing_status(args, server):
    with server.cloud.lock:
        result = server.cloud.info()
    user = result.get('user') or {}
    entitlement = user.get('entitlement') or {}
    lines = [
        tr(
            f'登录状态：{"已登录" if result.get("signed_in") else "未登录"}',
            f'Account: {"signed in" if result.get("signed_in") else "signed out"}',
        ),
        tr(f'套餐：{user.get("plan") or "-"}', f'Plan: {user.get("plan") or "-"}'),
        tr(
            f'到期时间：{entitlement.get("expires_at") or "-"}',
            f'Expires: {entitlement.get("expires_at") or "-"}',
        ),
        tr(
            f'实例额度：{entitlement.get("instances") or "-"}',
            f'Profile limit: {entitlement.get("instances") or "-"}',
        ),
    ]
    return out(args, result, lines)


def cmd_billing_plans(args, server):
    result = server.cloud.public_plans()
    plans = result.get('plans') if isinstance(result, dict) else result
    rows = []
    for plan in plans or []:
        price = plan.get('price', '')
        if 'price_cents' in plan:
            price = f"USD {plan['price_cents'] / 100:.2f}"
        elif 'price_fen' in plan:
            price = f"CNY {plan['price_fen'] / 100:.2f}"
        rows.append(
            {
                'id': plan.get('id', plan.get('plan_id', '')),
                'name': plan.get('name', plan.get('tier', '')),
                'price': price,
                'instances': plan.get('instances', plan.get('instance_limit', '')),
                'days': plan.get('days', ''),
            }
        )
    columns = [
        ('ID', 'id'),
        (tr('名称', 'Name'), 'name'),
        (tr('价格', 'Price'), 'price'),
        (tr('实例数', 'Profiles'), 'instances'),
        (tr('天数', 'Days'), 'days'),
    ]
    lines = _render_table(rows, columns) or [tr('没有可购买的套餐', 'No plans available')]
    return out(args, result, lines)


def cmd_billing_orders(args, server):
    result = server.cloud.payments('orders')
    return out(args, result, [json.dumps(result, ensure_ascii=False, indent=2, default=str)])


def cmd_billing_options(args, server):
    result = server.cloud.payments('options')
    return out(args, result, [json.dumps(result, ensure_ascii=False, indent=2, default=str)])


def cmd_billing_order(args, server):
    body = {'plan_id': args.plan_id, 'provider': args.provider}
    result = server.cloud.payments('orders', body)
    return out(args, result, [json.dumps(result, ensure_ascii=False, indent=2, default=str)])


def cmd_billing_checkout(args, server):
    result = server.cloud.payments('checkout', {'order_id': args.order_id})
    return out(args, result, [json.dumps(result, ensure_ascii=False, indent=2, default=str)])


def cmd_billing_check(args, server):
    result = server.cloud.payments('check', {'order_id': args.order_id})
    return out(args, result, [json.dumps(result, ensure_ascii=False, indent=2, default=str)])


def cmd_billing_open(args, server):
    result = server.cloud.payments('open', {'order_id': args.order_id})
    return out(args, result, [json.dumps(result, ensure_ascii=False, indent=2, default=str)])


# ── 实例扩容 ────────────────────────────────────────────────────────────────


def cmd_expansion_list(args, server):
    result = server.cloud.expansions()
    return out(args, result, [json.dumps(result, ensure_ascii=False, indent=2, default=str)])


def cmd_expansion_quote(args, server):
    body = {'quantity': args.quantity, 'days': args.days}
    result = server.cloud.expansions('quote', body)
    return out(args, result, [json.dumps(result, ensure_ascii=False, indent=2, default=str)])


def cmd_expansion_order(args, server):
    body = {
        'expansion_id': args.id,
        'quantity': args.quantity,
        'days': args.days,
        'expected_amount_fen': args.expected_amount_fen,
    }
    result = server.cloud.expansions('orders', body)
    return out(args, result, [json.dumps(result, ensure_ascii=False, indent=2, default=str)])


def cmd_expansion_checkout(args, server):
    body = {
        'expansion_id': args.id,
        'quantity': args.quantity,
        'days': args.days,
        'provider': args.provider,
    }
    result = server.cloud.expansions('checkout', body)
    return out(args, result, [json.dumps(result, ensure_ascii=False, indent=2, default=str)])


# ── 内核 ────────────────────────────────────────────────────────────────────


def _release_asset(release):
    """Return the identifier of the asset of a release.

    The manager names the asset of a kernel release ``id`` and gives its size
    in ``size_bytes``. The names of the client update are different ones, so
    the table reads the fields of the release itself.
    """
    return str(release.get('id') or release.get('asset_id') or '')


def _release_size(release):
    """Return the size of the package of a release, ready to be shown."""
    size = release.get('size_bytes') or release.get('size') or 0
    try:
        size = int(size)
    except (TypeError, ValueError):
        return ''
    if size <= 0:
        return ''
    return f'{size / (1024 * 1024):.1f} MB'


def cmd_kernel_list(args, server):
    state = server.kernels.state(include_releases=True)
    installed = state.get('installed', [])
    if args.channel:
        releases = [
            release
            for release in state.get('releases', [])
            if release.get('channel') == args.channel
        ]
        rows = [
            {
                'version': release.get('version', ''),
                'channel': release.get('channel', ''),
                'asset': _release_asset(release),
            }
            for release in releases
        ]
        columns = [
            (tr('版本', 'Version'), 'version'),
            (tr('渠道', 'Channel'), 'channel'),
            (tr('资产', 'Asset'), 'asset'),
        ]
        lines = _render_table(rows, columns) or [
            tr('没有该渠道的内核', 'No kernels in this channel')
        ]
        return out(args, state, lines)
    rows = [
        {
            'version': item.get('version', ''),
            'current': tr('是', 'Yes') if item.get('current') else tr('否', 'No'),
            'available': tr('是', 'Yes') if item.get('available') else tr('否', 'No'),
            'executable': item.get('executable', ''),
        }
        for item in installed
    ]
    columns = [
        (tr('版本', 'Version'), 'version'),
        (tr('当前', 'Current'), 'current'),
        (tr('可用', 'Available'), 'available'),
        (tr('路径', 'Path'), 'executable'),
    ]
    lines = _render_table(rows, columns) or [
        tr('还没有安装内核', 'No kernels installed. Run r0browser install.')
    ]
    lines.insert(
        0,
        tr(
            f'当前版本：{state.get("current_version") or "-"}',
            f'Current version: {state.get("current_version") or "-"}',
        ),
    )
    return out(args, state, lines)


def cmd_kernel_check(args, server):
    state = server.kernels.state(include_releases=True)
    if state.get('release_error'):
        raise ValueError(state['release_error'])
    releases = state.get('releases', [])
    rows = [
        {
            'version': release.get('version', ''),
            'channel': release.get('channel', ''),
            'size': _release_size(release),
            'asset': _release_asset(release),
        }
        for release in releases
    ]
    columns = [
        (tr('版本', 'Version'), 'version'),
        (tr('渠道', 'Channel'), 'channel'),
        (tr('大小', 'Size'), 'size'),
        (tr('资产', 'Asset'), 'asset'),
    ]
    lines = _render_table(rows, columns) or [tr('没有可用的内核', 'No releases available')]
    return out(args, state, lines)


def cmd_kernel_download(args, server):
    state = kernels.download(
        server.kernels, args.asset_id, timeout=args.timeout, progress=_progress(args)
    )
    return out(args, state, [tr('内核已安装', 'Kernel installed')])


def cmd_install(args, server):
    result = kernels.install(
        server.kernels,
        args.version,
        latest=args.group_name == 'update',
        progress=_progress(args),
        timeout=args.timeout,
        activate=not args.no_activate,
    )
    return out(
        args,
        result,
        [result['executable']]
        if args.print_path
        else [tr('内核已就绪', 'Kernel ready') + ' ' + result['version'], result['executable']],
    )


def cmd_kernel_activate(args, server):
    result = server.kernels.activate(args.version)
    return out(
        args, result, [tr(f'已切换到内核 {args.version}', f'Activated kernel {args.version}')]
    )


def cmd_kernel_delete(args, server):
    _confirm(args, tr(f'确定删除内核 {args.version} 吗？', f'Delete kernel {args.version}?'))
    pinned = []
    for profile in server.listing()['profiles']:
        pinned.append(profile.get('kernel_version', ''))
    result = server.kernels.delete(args.version, pinned)
    return out(args, result, [tr(f'已删除内核 {args.version}', f'Deleted kernel {args.version}')])


# ── 客户端更新 ──────────────────────────────────────────────────────────────


def cmd_client_status(args, server):
    state = server.client_updater.state()
    lines = [
        tr(
            f'当前版本：{state.get("current_version") or "-"}',
            f'Current version: {state.get("current_version") or "-"}',
        ),
        tr(
            f'最新版本：{state.get("latest_version") or "-"}',
            f'Latest: {state.get("latest_version") or "-"}',
        ),
        tr(
            f'可安装：{"是" if state.get("can_install") else "否"}',
            f'Installable: {"yes" if state.get("can_install") else "no"}',
        ),
    ]
    note = state.get('install_note')
    if note:
        lines.append(tr(f'说明：{note}', f'Details: {note}'))
    return out(args, state, lines)


def cmd_client_check(args, server):
    state = server.client_updater.check()
    lines = [
        tr(
            f'当前版本：{state.get("current_version") or "-"}',
            f'Current version: {state.get("current_version") or "-"}',
        ),
        tr(
            f'最新版本：{state.get("latest_version") or "-"}',
            f'Latest: {state.get("latest_version") or "-"}',
        ),
        tr(
            f'有更新：{"是" if state.get("available") else "否"}',
            f'Update available: {"yes" if state.get("available") else "no"}',
        ),
    ]
    return out(args, state, lines)


def cmd_client_download(args, server):
    job = server.client_updater.start_download(args.asset_id)
    lines = [
        tr(
            f'已开始下载更新包，任务：{job.get("id", "")}',
            f'Downloading update. Job: {job.get("id", "")}',
        )
    ]
    if args.wait:
        while True:
            state = server.client_updater.state()
            job_state = state.get('job') or {}
            if job_state.get('status') in ('done', 'error', 'failed', 'cancelled'):
                break
            time.sleep(1)
        lines.append(
            tr(f'下载结果：{job_state.get("status")}', f'Download: {job_state.get("status")}')
        )
    return out(args, job, lines)


def cmd_client_install(args, server):
    if getattr(sys, 'frozen', False):
        raise ValueError(tr('请从官网下载新版 CLI', 'Download the latest CLI from the website.'))
    _confirm(
        args,
        tr(
            '安装客户端更新会结束当前进程并交给安装程序，是否继续？',
            'The installer will close this process. Continue?',
        ),
    )
    result = server.client_updater.launch_install(args.job_id, args.port)
    return out(
        args, result, [tr('更新已交给安装程序，本进程即将结束', 'Installer started. Exiting.')]
    )


# ── 状态与服务 ──────────────────────────────────────────────────────────────


def cmd_status(args, server):
    state = server.listing()
    profiles = state['profiles']
    counts = {}
    for profile in profiles:
        counts[profile.get('status', '')] = counts.get(profile.get('status', ''), 0) + 1
    kernel = server.kernels.state(include_releases=False)
    with server.cloud.lock:
        if args.quick:
            info = {'signed_in': bool(server.cloud.load().get('tokens')), 'mode': server.cloud.mode}
            if getattr(server.cloud, 'cli_key', ''):
                info.update(auth_source='api_key', signed_in=None)
        else:
            info = server.cloud.info()
    payload = {
        'version': __version__,
        **cli_setup.details(info, state, kernel),
        'manager_version': state.get('manager_version'),
        'data_dir': state.get('data_dir'),
        'environments': len(profiles),
        'environment_status': counts,
        'max_environments': state.get('max_environments'),
        'kernel_version': kernel.get('current_version'),
        'kernel_available': state.get('kernel_available'),
        'signed_in': info.get('signed_in'),
        'auth_source': info.get('auth_source'),
        'mode': info.get('mode'),
        'mcp_available': state.get('mcp_available'),
    }
    mode = payload['mode']
    lines = [
        tr(
            f'管理器版本：{payload["manager_version"]}',
            f'Runtime version: {payload["manager_version"]}',
        ),
        tr(f'数据目录　：{payload["data_dir"]}', f'Data directory: {payload["data_dir"]}'),
        tr(
            f'环境数量　：{payload["environments"]} / {payload["max_environments"]}',
            f'Profiles: {payload["environments"]} / {payload["max_environments"]}',
        ),
        tr(
            f'内核版本　：{payload["kernel_version"]}（{"可用" if payload["kernel_available"] else "不可用"}）',
            f'Kernel: {payload["kernel_version"]} ({"ready" if payload["kernel_available"] else "unavailable"})',
        ),
        tr(
            f'账号状态　：{"已登录" if payload["signed_in"] else "未登录"}',
            f'Account: {"signed in" if payload["signed_in"] else "signed out"}',
        ),
        tr(f'服务模式　：{mode}', f'Service: {mode}'),
    ]
    for name, value in sorted(counts.items()):
        lines.append(f'　{name}：{value}')
    lines.extend(
        [
            tr('默认内核路径', 'Default kernel path')
            + '  '
            + (payload['kernel_executable'] or '-'),
            'SDK  ' + (payload['sdk_kernel_executable'] or '-'),
            tr('套餐', 'Plan') + '  ' + str(payload['plan'] or '-'),
            tr('下一步', 'Next') + '  ' + payload['next'],
        ]
    )
    return out(args, payload, lines)


def cmd_serve(args, server):
    """Run the local interface of the manager without a window."""
    from http.server import ThreadingHTTPServer

    lock = server.ProcessFileLock(server.DATA / 'manager.lock', timeout=0)
    try:
        lock.__enter__()
    except ValueError:
        raise SystemExit(
            tr(
                '管理器已经在运行了，请先把它关掉',
                'Manager is already running. Use its MCP endpoint or close it first.',
            )
        ) from None
    try:
        httpd = ThreadingHTTPServer(('127.0.0.1', args.port), server.Handler)
    except OSError as exc:
        lock.__exit__(None, None, None)
        raise SystemExit(
            tr(
                f'管理器无法监听 127.0.0.1:{args.port}\n\n{exc}',
                f'Cannot bind to 127.0.0.1:{args.port}\n\n{exc}',
            )
        ) from None
    try:
        server.SERVER_PORT = httpd.server_port
        url = f'http://127.0.0.1:{httpd.server_port}'
        if args.json:
            ready = {
                'ok': True,
                'status': 'ready',
                'host': '127.0.0.1',
                'port': httpd.server_port,
                'url': url,
                'mcp_url': url + '/mcp',
            }
            print(json.dumps(ready), flush=True)
        else:
            print(tr(f'本地接口：{url}', f'Local HTTP: {url}'), flush=True)
            print(tr(f'MCP 地址：{url}/mcp', f'MCP URL: {url}/mcp'), flush=True)
            print(f'r0browser mcp config --port {httpd.server_port} --format codex', flush=True)
            print(tr('按 Ctrl+C 结束。', 'Press Ctrl+C to stop.'), flush=True)
        httpd.serve_forever()
    except KeyboardInterrupt:
        if not args.json:
            print('')
    finally:
        httpd.server_close()
        lock.__exit__(None, None, None)
    return {}


# ── 参数 ────────────────────────────────────────────────────────────────────


def _add_profile_options(parser, with_name=True):
    if with_name:
        parser.add_argument('--name', help=tr('环境名称', 'Profile name'))
    parser.add_argument('--group', help=tr('分组名称', 'Group name'))
    parser.add_argument('--tags', help=tr('标签，用逗号分隔', 'Comma-separated tags'))
    parser.add_argument('--note', help=tr('备注', 'Notes'))
    parser.add_argument(
        '--platform',
        choices=['windows', 'macos', 'linux', 'android'],
        help=tr('伪造的操作系统', 'Profile platform'),
    )
    parser.add_argument(
        '--timezone', help=tr('时区，例如 Asia/Shanghai', 'Time zone, e.g. Asia/Shanghai')
    )
    parser.add_argument(
        '--language',
        help=tr('浏览器语言，例如 "zh-CN,zh,en-US,en"', 'Browser languages, e.g. en-US,en'),
    )
    parser.add_argument('--url', help=tr('启动后打开的网址', 'Startup URL'))
    parser.add_argument(
        '--cookie-file', help=tr('从文件读入 Cookie 文本', 'Read cookies from a file')
    )
    parser.add_argument('--fingerprint', help=tr('指纹种子', 'Fingerprint seed'))
    parser.add_argument(
        '--fingerprint-template-id', help=tr('指纹模板的 ID', 'Fingerprint template ID')
    )
    parser.add_argument(
        '--fingerprint-mode',
        choices=['stable', 'sampled-v1'],
        help=tr('指纹生成方式', 'Fingerprint generation mode'),
    )
    parser.add_argument(
        '--webrtc-mode', choices=['proxy', 'hide'], help=tr('WebRTC 的回答方式', 'WebRTC mode')
    )
    parser.add_argument('--kernel-version', help=tr('绑定的内核版本', 'Pin kernel version'))
    parser.add_argument(
        '--proxy-id',
        help=tr('代理库里的代理 ID，整条链一起继承', 'Inherit the saved proxy chain by ID'),
    )
    parser.add_argument('--proxy-server', help=tr('代理地址', 'Proxy address'))
    parser.add_argument('--proxy-username', help=tr('代理用户名', 'Proxy username'))
    parser.add_argument('--proxy-password', help=tr('代理密码', 'Proxy password'))
    parser.add_argument('--proxy-refresh-url', help=tr('动态代理的刷新地址', 'Proxy refresh URL'))
    parser.add_argument('--preproxy', help=tr('前置代理地址', 'Upstream address'))
    parser.add_argument('--preproxy-username', help=tr('前置代理用户名', 'Upstream username'))
    parser.add_argument('--preproxy-password', help=tr('前置代理密码', 'Upstream password'))
    parser.add_argument(
        '--headless', action='store_true', help=tr('无头运行，不开窗口', 'Run without a window')
    )
    parser.add_argument(
        '--no-headless', action='store_true', help=tr('有头运行，开窗口', 'Show the browser window')
    )
    parser.add_argument(
        '--cdp-anti-detection',
        action='store_true',
        help=tr('打开 CDP 反检测', 'Enable CDP compatibility mode'),
    )
    parser.add_argument(
        '--no-cdp-anti-detection',
        action='store_true',
        help=tr('关闭 CDP 反检测', 'Disable CDP compatibility mode'),
    )
    parser.add_argument(
        '--no-geo', action='store_true', help=tr('不按代理查询位置', 'Skip location lookup')
    )
    parser.add_argument(
        '--auto-language',
        action='store_true',
        help=tr('语言跟随代理出口国家自动设置', 'Select the language automatically'),
    )
    parser.add_argument(
        '--no-auto-language',
        action='store_true',
        help=tr('语言由自己指定，不跟随代理出口国家', 'Use the specified language'),
    )


def _add_proxy_target_options(parser):
    """The proxy that a command of the library works on."""
    parser.add_argument('--proxy-server', help=tr('代理地址', 'Proxy address'))
    parser.add_argument('--proxy-username', help=tr('代理用户名', 'Proxy username'))
    parser.add_argument('--proxy-password', help=tr('代理密码', 'Proxy password'))
    parser.add_argument('--preproxy', help=tr('前置代理地址', 'Upstream address'))
    parser.add_argument('--preproxy-username', help=tr('前置代理用户名', 'Upstream username'))
    parser.add_argument('--preproxy-password', help=tr('前置代理密码', 'Upstream password'))
    parser.add_argument(
        '--profile-id', help=tr('按环境里保存的代理', 'Use the proxy stored in a profile')
    )
    parser.add_argument('--proxy-id', help=tr('按代理库里的代理', 'Use a saved proxy'))


def doctor(args):
    """Default checks are offline. Only --full or --fix touches the runtime."""
    import platform
    from importlib.util import find_spec

    modules = {
        'runtime': any(find_spec(name) for name in core.MANAGER_PACKAGES),
        'playwright': find_spec('playwright') is not None,
    }
    if modules['runtime']:
        try:
            modules['runtime'] = find_spec(core.load_manager().__name__ + '.server') is not None
        except (ImportError, OSError, SystemExit):
            modules['runtime'] = False
    report = {
        'version': __version__,
        'python': platform.python_version(),
        'platform': f'{platform.system()} {platform.machine()}',
        'modules': modules,
        'ok': all(modules.values()),
        'next': 'r0browser init' if all(modules.values()) else None,
        'scope': 'offline',
    }
    lines = [
        f'R0Browser CLI {__version__}',
        f'Python {report["python"]} · {report["platform"]}',
        *(
            tr(
                f'{key}  {"已安装" if found else "缺失"}',
                f'{key}  {"installed" if found else "missing"}',
            )
            for key, found in modules.items()
        ),
    ]
    if report['ok'] and (args.full or args.fix):
        server = core.prepare(api_key=args.api_key, offline=bool(args.api_key))
        cli_agent.authorize(server, args)
        report['scope'] = 'full'
        if args.fix and not server.listing().get('kernel_available'):
            _confirm(
                args,
                tr(
                    '安装推荐内核以修复缺失或损坏的内核？',
                    'Install the recommended kernel to repair this installation?',
                ),
            )
            report['repair'] = kernels.install(server.kernels, progress=_progress(args))
        report.update(cli_setup.diagnostics(server))
        for field, label in (
            ('kernel_available', tr('默认内核', 'Default kernel')),
            ('catalog_available', tr('内核下载目录', 'Release catalog')),
            ('storage_writable', tr('存储可写', 'Storage writable')),
            ('account_verified', tr('账号验证', 'Account verified')),
            ('plan_active', tr('套餐有效', 'Active plan')),
            ('mcp_configured', tr('MCP 已配置', 'MCP configured')),
        ):
            value = report[field]
            lines.append(
                f'{label}  '
                + ('-' if value is None else tr('是', 'yes') if value else tr('否', 'no'))
            )
        lines.extend(
            [
                'SDK  ' + (report['sdk_kernel_executable'] or '-'),
                tr('磁盘可用', 'Free disk') + f'  {report["storage_free_bytes"] / 1024**3:.1f} GiB',
                tr('环境', 'Profiles') + f'  {report["profiles"]} / {report["max_profiles"]}',
            ]
        )
        report['ok'] = (
            all(
                report[name]
                for name in (
                    'kernel_available',
                    'storage_writable',
                    'account_verified',
                    'catalog_available',
                )
            )
            and report['plan_active'] is not False
        )
    lines.append(
        tr('下一步', 'Next') + '  ' + report['next']
        if report['next']
        else tr('请重新安装包含依赖的 CLI 包', 'Reinstall the CLI with its dependencies')
    )
    out(args, report, lines)
    return 0 if report['ok'] else 1


def cmd_init(args, server):
    result = cli_setup.initialize(args, server, _progress(args))
    lines = [
        tr('登录状态已确认', 'Sign-in verified'),
        tr('内核已就绪', 'Kernel ready') + '  ' + result['kernel']['version'],
        tr('下一步', 'Next') + '  ' + result['next'],
    ]
    return out(args, result, lines)


def _positive_seconds(value):
    seconds = int(value)
    if seconds < 1:
        raise argparse.ArgumentTypeError(tr('超时必须大于零', 'Timeout must be positive'))
    return seconds


class _Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault('allow_abbrev', False)
        super().__init__(*args, **kwargs)

    def parse_args(self, args=None, namespace=None):
        # A URL-safe session ID can start with '-' or '--'. Bind only tokens
        # matching the session schema, so missing values still produce errors.
        argv = list(sys.argv[1:] if args is None else args)
        for i in range(len(argv) - 2, -1, -1):
            if argv[i] == '--session' and re.fullmatch(r'-[A-Za-z0-9_-]{23,127}', argv[i + 1]):
                argv[i:i + 2] = ['--session=' + argv[i + 1]]
        return super().parse_args(argv, namespace)

    def error(self, message):
        raise UsageError(message)


class UsageError(ValueError):
    pass


def _region_available():
    core.load_manager()
    return importlib.import_module('platform_compat').can_switch_region()


def build_parser():
    switchable = _region_available()
    parser = _Parser(
        prog='r0browser',
        description=tr(
            'R0Browser CLI · 通过终端管理本地浏览器环境。',
            'R0Browser CLI - Manage local browser profiles',
        ),
        epilog=tr(
            '快速开始：r0browser init → r0browser open',
            'Quick start: r0browser init -> r0browser open',
        ),
    )
    parser.add_argument(
        '--region', choices=['global', 'cn'],
        help=tr('本次命令使用的线路', 'Region for this command') if switchable else argparse.SUPPRESS,
    )
    parser.add_argument('-V', '--version', action='version', version=f'R0Browser CLI {__version__}')
    parser.add_argument(
        '--json',
        action='store_true',
        help=tr('以 JSON 输出结果，便于脚本处理', 'Print JSON for scripts'),
    )
    parser.add_argument(
        '--api-key',
        dest='api_key',
        default=os.environ.get('R0_API_KEY', ''),
        help=tr(
            '浏览器 API Key，默认取环境变量 R0_API_KEY', 'Browser API key (default: R0_API_KEY)'
        ),
    )
    parser.add_argument(
        '--lang',
        choices=['en', 'zh', 'zh-CN'],
        help=tr('界面语言', 'Language (default: R0_LANG or system locale)'),
    )
    groups = parser.add_subparsers(dest='group_name', metavar=tr('<分组>', '<command>'))
    cli_cache.add_commands(groups, out, _confirm)
    cli_agent.add_commands(groups, out)

    setup = groups.add_parser(
        'init', help=tr('首次登录并准备内核', 'Sign in and prepare the browser')
    )
    signin = setup.add_mutually_exclusive_group()
    signin.add_argument('--email', help=tr('账号邮箱', 'Account email'))
    signin.add_argument(
        '--browser', action='store_true', help=tr('在官网授权', 'Approve on the website')
    )
    setup.add_argument('--timeout', type=_positive_seconds, default=1800)
    setup.set_defaults(run=cmd_init)
    health = groups.add_parser(
        'doctor',
        help=tr(
            '离线检查 Python 和 CLI 依赖，不读取账号或下载内核', 'Check local dependencies offline'
        ),
    )
    health.add_argument(
        '--full',
        action='store_true',
        help=tr(
            '检查内核、账号、存储和在线服务', 'Check kernel, account, storage and online services'
        ),
    )
    health.add_argument(
        '--fix',
        action='store_true',
        help=tr(
            '完整诊断并确认修复缺失或损坏的内核',
            'Full check and offer to repair a missing or damaged kernel',
        ),
    )
    health.add_argument(
        '--yes', action='store_true', help=tr('允许修复内核', 'Allow kernel repair')
    )
    quick_login = groups.add_parser(
        'login', help=tr('交互登录，可直接输入邮箱与密码', 'Sign in with your email and password')
    )
    signin = quick_login.add_mutually_exclusive_group()
    signin.add_argument('--email', help=tr('账号邮箱', 'Account email'))
    signin.add_argument(
        '--browser', action='store_true', help=tr('在官网授权', 'Approve on the website')
    )
    quick_login.set_defaults(run=cmd_account_login, password=None)
    groups.add_parser('logout', help=tr('退出登录', 'Sign out')).set_defaults(
        run=cmd_account_logout
    )

    for command, description in (
        ('install', tr('安装推荐内核', 'Install the recommended stable kernel')),
        ('update', tr('安装最新稳定内核', 'Install the latest stable kernel')),
    ):
        action = groups.add_parser(command, help=description)
        action.add_argument(
            '--print-path',
            action='store_true',
            help=tr('只输出可执行文件路径', 'Print only the executable path'),
        )
        action.add_argument('--timeout', type=_positive_seconds, default=1800)
        action.set_defaults(run=cmd_install, version=None, no_activate=False)
        if command == 'install':
            action.add_argument(
                '--no-activate',
                action='store_true',
                help=tr('保留现有默认内核', 'Keep the current default kernel'),
            )
            action.add_argument('--version', help=tr('选择内核版本', 'Select a kernel version'))
    open_profile = groups.add_parser('open', help=tr('打开浏览器环境', 'Open a browser profile'))
    open_profile.add_argument(
        'id',
        nargs='?',
        metavar='ID|NAME|URL',
        help=tr('环境 ID、唯一名称或启动网址', 'Profile ID, unique name or startup URL'),
    )
    open_profile.add_argument(
        '--profile', help=tr('环境名称或 ID（可配合网址使用）', 'Profile name or ID to open')
    )
    open_profile.add_argument(
        '--url', help=tr('仅本次使用的启动网址', 'Use this URL for this launch only')
    )
    open_profile.add_argument(
        '--headless',
        action='store_true',
        help=tr('仅本次无窗口启动', 'Run without a window for this launch only'),
    )
    open_profile.add_argument(
        '--yes',
        action='store_true',
        help=tr('同意创建首个环境', 'Allow creation of the first profile'),
    )
    open_profile.add_argument('--timeout', type=_positive_seconds, default=180)
    open_profile.set_defaults(run=cmd_open, wait=True)

    # 账号
    account = groups.add_parser(
        'account',
        help=tr('账号：登录、登出、注册与账号信息', 'Sign in, sign out or manage your account'),
    )
    account_actions = account.add_subparsers(dest='action', metavar=tr('<操作>', '<action>'))

    login = account_actions.add_parser('login', help=tr('登录账号', 'Sign in'))
    login.add_argument('--email', required=True, help=tr('邮箱', 'Email address'))
    login.add_argument(
        '--password',
        help=tr(
            '密码，默认取环境变量 R0_ACCOUNT_PASSWORD 或交互输入',
            'Password (use R0_ACCOUNT_PASSWORD or the interactive prompt)',
        ),
    )
    login.set_defaults(run=cmd_account_login)

    logout = account_actions.add_parser('logout', help=tr('退出登录', 'Sign out'))
    logout.set_defaults(run=cmd_account_logout)

    register = account_actions.add_parser('register', help=tr('注册账号', 'Create an account'))
    register.add_argument('--email', required=True)
    register.add_argument('--password')
    register.add_argument('--name')
    register.add_argument('--code', help=tr('邮箱验证码', 'Email verification code'))
    register.set_defaults(run=cmd_account_register)

    register_code = account_actions.add_parser(
        'register-code', help=tr('发送注册验证码', 'Send registration code')
    )
    register_code.add_argument('--email', required=True)
    register_code.set_defaults(run=cmd_account_register_code)

    recovery = account_actions.add_parser(
        'recovery-code', help=tr('发送找回密码的验证码', 'Send recovery code')
    )
    recovery.add_argument('--email', required=True)
    recovery.set_defaults(run=cmd_account_recovery_code)

    reset = account_actions.add_parser('reset-password', help=tr('重置密码', 'Reset password'))
    reset.add_argument('--email', required=True)
    reset.add_argument('--code', required=True)
    reset.add_argument('--password')
    reset.set_defaults(run=cmd_account_reset_password)

    info = account_actions.add_parser('info', help=tr('账号信息', 'Show account details'))
    info.set_defaults(run=cmd_account_info)

    trial = account_actions.add_parser('trial', help=tr('注册新人体验券信息', 'Show trial details'))
    trial.set_defaults(run=cmd_account_trial)

    mode = account_actions.add_parser(
        'mode', help=tr('查看或切换服务模式', 'View or change service mode')
        if switchable else tr('查看服务模式', 'View service mode')
    )
    mode.add_argument('mode_action', nargs='?', default='get',
                      choices=['get', 'set'] if switchable else ['get'])
    if switchable:
        mode.add_argument('mode', nargs='?', choices=['cn', 'global', 'local'])
    mode.set_defaults(run=cmd_account_mode)

    # 浏览器环境
    env = groups.add_parser(
        'env',
        help=tr('浏览器环境：创建、修改、打开与关闭', 'Create, edit, start and stop profiles'),
    )
    env_actions = env.add_subparsers(dest='action', metavar=tr('<操作>', '<action>'))

    env_list = env_actions.add_parser('list', help=tr('列出环境', 'List profiles'))
    env_list.add_argument(
        '--search',
        help=tr(
            '按名称、分组、标签、备注或代理搜索', 'Search names, groups, tags, notes and proxies'
        ),
    )
    env_list.add_argument('--group', help=tr('只看这个分组', 'Filter by group'))
    env_list.add_argument(
        '--status',
        choices=['running', 'stopped', 'starting', 'stopping', 'error'],
        help=tr('只看这个状态', 'Filter by status'),
    )
    env_list.add_argument(
        '--stats', action='store_true', help=tr('只显示统计', 'Show statistics only')
    )
    env_list.set_defaults(run=cmd_env_list)

    env_show = env_actions.add_parser('show', help=tr('看一个环境的详情', 'Show profile details'))
    env_show.add_argument('id')
    env_show.add_argument(
        '--cdp', action='store_true', help=tr('连 CDP 地址一起显示', 'Include the CDP URL')
    )
    env_show.set_defaults(run=cmd_env_show)

    env_create = env_actions.add_parser('create', help=tr('创建环境', 'Create a profile'))
    _add_profile_options(env_create)
    env_create.set_defaults(run=cmd_env_create)

    env_edit = env_actions.add_parser('edit', help=tr('修改环境', 'Edit a profile'))
    env_edit.add_argument('id')
    _add_profile_options(env_edit, with_name=False)
    env_edit.add_argument(
        '--set',
        action='append',
        help=tr('按 key=value 修改任意字段，可以写多次', 'Set key=value (repeatable)'),
    )
    env_edit.set_defaults(run=cmd_env_edit)

    env_copy = env_actions.add_parser('copy', help=tr('复制环境', 'Copy a profile'))
    env_copy.add_argument('id')
    env_copy.set_defaults(run=cmd_env_copy)

    env_delete = env_actions.add_parser('delete', help=tr('删除环境', 'Delete profiles'))
    env_delete.add_argument('ids', nargs='+')
    env_delete.add_argument(
        '--yes', action='store_true', help=tr('不再询问', 'Confirm without prompting')
    )
    env_delete.set_defaults(run=cmd_env_delete)

    env_start = env_actions.add_parser('start', help=tr('打开环境', 'Start profiles'))
    env_start.add_argument('ids', nargs='+')
    env_start.add_argument(
        '--wait', action='store_true', help=tr('等到环境真的跑起来', 'Wait until running')
    )
    env_start.add_argument(
        '--timeout', type=int, default=180, help=tr('等待的秒数', 'Timeout in seconds')
    )
    env_start.set_defaults(run=cmd_env_start)

    env_stop = env_actions.add_parser('stop', help=tr('关闭环境', 'Stop profiles'))
    env_stop.add_argument('ids', nargs='+')
    env_stop.add_argument(
        '--wait', action='store_true', help=tr('等到环境真的停下来', 'Wait until stopped')
    )
    env_stop.add_argument(
        '--timeout', type=int, default=60, help=tr('等待的秒数', 'Timeout in seconds')
    )
    env_stop.set_defaults(run=cmd_env_stop)

    env_prioritize = env_actions.add_parser(
        'prioritize', help=tr('设为优先使用', 'Prioritize a profile')
    )
    env_prioritize.add_argument('id')
    env_prioritize.set_defaults(run=cmd_env_prioritize)

    env_export = env_actions.add_parser('export', help=tr('导出环境配置', 'Export profiles'))
    env_export.add_argument(
        '--ids', nargs='*', help=tr('只导出这些环境', 'Export only these profiles')
    )
    env_export.set_defaults(run=cmd_env_export)

    env_import = env_actions.add_parser('import', help=tr('导入环境配置', 'Import profiles'))
    env_import.add_argument('file')
    env_import.set_defaults(run=cmd_env_import)

    env_check = env_actions.add_parser(
        'check',
        help=tr(
            '体检环境：读指纹并给出两个检测站的分数', 'Check a profile and display its results'
        ),
    )
    env_check.add_argument('id')
    env_check.add_argument(
        '--budget',
        type=int,
        default=300,
        help=tr('每个检测站等待的秒数', 'Timeout in seconds per site'),
    )
    env_check.add_argument('--output-dir', help=tr('截图保存的目录', 'Screenshot directory'))
    env_check.add_argument(
        '--strict',
        action='store_true',
        help=tr('没有满分就以错误退出', 'Return an error for incomplete results'),
    )
    env_check.set_defaults(run=cmd_env_check)

    # 代理库
    proxy = groups.add_parser(
        'proxy',
        help=tr('代理库：新增、修改、检测与位置查询', 'Manage saved proxies and connection checks'),
    )
    proxy_actions = proxy.add_subparsers(dest='action', metavar=tr('<操作>', '<action>'))

    proxy_list = proxy_actions.add_parser('list', help=tr('列出代理', 'List saved proxies'))
    proxy_list.set_defaults(run=cmd_proxy_list)

    proxy_add = proxy_actions.add_parser('add', help=tr('新增代理', 'Add a proxy'))
    proxy_add.add_argument('--name', required=True)
    proxy_add.add_argument(
        '--server',
        required=True,
        help=tr('代理地址，例如 http://host:port', 'Proxy URL, e.g. http://host:port'),
    )
    proxy_add.add_argument('--username')
    proxy_add.add_argument('--password')
    proxy_add.add_argument('--preproxy', help=tr('前置代理地址', 'Upstream address'))
    proxy_add.add_argument('--preproxy-username')
    proxy_add.add_argument('--preproxy-password')
    proxy_add.add_argument('--refresh-url', help=tr('动态代理的刷新地址', 'Proxy refresh URL'))
    proxy_add.set_defaults(run=cmd_proxy_add)

    proxy_update = proxy_actions.add_parser('update', help=tr('修改代理', 'Edit a proxy'))
    proxy_update.add_argument('id')
    proxy_update.add_argument('--name')
    proxy_update.add_argument('--server')
    proxy_update.add_argument('--username')
    proxy_update.add_argument('--password')
    proxy_update.add_argument(
        '--clear-password',
        action='store_true',
        help=tr('清除已保存的密码', 'Clear the saved password'),
    )
    proxy_update.add_argument('--preproxy')
    proxy_update.add_argument('--preproxy-username')
    proxy_update.add_argument('--preproxy-password')
    proxy_update.add_argument(
        '--clear-preproxy-password',
        action='store_true',
        help=tr('清除已保存的前置代理密码', 'Clear the upstream password'),
    )
    proxy_update.add_argument('--refresh-url', help=tr('动态代理的刷新地址', 'Proxy refresh URL'))
    proxy_update.add_argument(
        '--clear-refresh-url',
        action='store_true',
        help=tr('清除已保存的刷新地址', 'Clear the refresh URL'),
    )
    proxy_update.set_defaults(run=cmd_proxy_update)

    proxy_delete = proxy_actions.add_parser('delete', help=tr('删除代理', 'Delete a proxy'))
    proxy_delete.add_argument('id')
    proxy_delete.add_argument(
        '--yes', action='store_true', help=tr('不再询问', 'Confirm without prompting')
    )
    proxy_delete.set_defaults(run=cmd_proxy_delete)

    proxy_delete_all = proxy_actions.add_parser(
        'delete-all', help=tr('删除代理库里的全部代理', 'Delete all saved proxies')
    )
    proxy_delete_all.add_argument(
        '--yes', action='store_true', help=tr('不再询问', 'Confirm without prompting')
    )
    proxy_delete_all.set_defaults(run=cmd_proxy_delete_all)

    proxy_sites = proxy_actions.add_parser(
        'sites', help=tr('列出可以检测代理的站点', 'List test sites')
    )
    proxy_sites.set_defaults(run=cmd_proxy_sites)

    proxy_parse = proxy_actions.add_parser(
        'parse', help=tr('从粘贴的一串代理信息里识别出各个字段', 'Parse proxy settings')
    )
    proxy_parse.add_argument(
        'text',
        nargs='?',
        help=tr('粘贴的代理信息，留空则从标准输入读', 'Proxy settings (default: stdin)'),
    )
    proxy_parse.set_defaults(run=cmd_proxy_parse)

    proxy_check = proxy_actions.add_parser(
        'check',
        help=tr(
            '检测代理：出口地址、位置与走通的那条路线', 'Test the connection and report its route'
        ),
    )
    _add_proxy_target_options(proxy_check)
    proxy_check.add_argument(
        '--site',
        help=tr(
            '检测站 ID，默认 cip（用 proxy sites 看有哪些）',
            'Test site ID (default: cip, see proxy sites)',
        ),
    )
    proxy_check.set_defaults(run=cmd_proxy_check)

    proxy_refresh = proxy_actions.add_parser(
        'refresh', help=tr('向代理商要一个新的代理地址', 'Request a new address')
    )
    _add_proxy_target_options(proxy_refresh)
    proxy_refresh.add_argument(
        '--refresh-url',
        help=tr('刷新地址，留空则用代理库里保存的那个', 'Refresh URL (defaults to the saved URL)'),
    )
    proxy_refresh.set_defaults(run=cmd_proxy_refresh)

    proxy_locate = proxy_actions.add_parser(
        'locate', help=tr('按代理查询位置与时区', 'Look up location and time zone')
    )
    _add_proxy_target_options(proxy_locate)
    proxy_locate.set_defaults(run=cmd_proxy_locate)

    # 分组
    group = groups.add_parser('group', help=tr('分组管理', 'Manage groups'))
    group_actions = group.add_subparsers(dest='action', metavar=tr('<操作>', '<action>'))

    group_list = group_actions.add_parser('list', help=tr('列出分组', 'List groups'))
    group_list.set_defaults(run=cmd_group_list)

    group_add = group_actions.add_parser('add', help=tr('创建分组', 'Create a group'))
    group_add.add_argument('name')
    group_add.set_defaults(run=cmd_group_add)

    group_rename = group_actions.add_parser('rename', help=tr('重命名分组', 'Rename a group'))
    group_rename.add_argument('id')
    group_rename.add_argument('name')
    group_rename.set_defaults(run=cmd_group_rename)

    group_delete = group_actions.add_parser('delete', help=tr('删除分组', 'Delete a group'))
    group_delete.add_argument('id')
    group_delete.add_argument(
        '--yes', action='store_true', help=tr('不再询问', 'Confirm without prompting')
    )
    group_delete.set_defaults(run=cmd_group_delete)

    # 运行日志
    log = groups.add_parser('log', help=tr('运行日志', 'View logs'))
    log_actions = log.add_subparsers(dest='action', metavar=tr('<操作>', '<action>'))
    log_list = log_actions.add_parser('list', help=tr('列出最近的记录', 'List recent entries'))
    log_list.add_argument(
        '--limit', type=int, default=50, help=tr('最多显示多少条', 'Maximum entries')
    )
    log_list.set_defaults(run=cmd_log_list)

    # AI MCP
    mcp = groups.add_parser(
        'mcp', help=tr('AI MCP：连接信息、工具与调用', 'Configure AI clients and use MCP tools')
    )
    mcp_actions = mcp.add_subparsers(dest='action', metavar=tr('<操作>', '<action>'))

    mcp_config = mcp_actions.add_parser(
        'config', help=tr('MCP 的连接信息', 'Show MCP connection settings')
    )
    mcp_config.add_argument(
        '--port',
        type=_mcp_port,
        default=DEFAULT_PORT,
        help=tr('serve 用的端口', 'Local server port'),
    )
    mcp_config.add_argument(
        '--format',
        default='text',
        choices=['text', 'json', 'claude', 'codex', 'skill'],
        help=tr(
            '导出格式。配置引用环境变量 R0_API_KEY',
            'Export format. Settings reference the R0_API_KEY environment variable',
        ),
    )
    mcp_config.set_defaults(run=cmd_mcp_config)

    mcp_tools = mcp_actions.add_parser('tools', help=tr('列出 MCP 的工具', 'List MCP tools'))
    mcp_tools.set_defaults(run=cmd_mcp_tools)

    mcp_call = mcp_actions.add_parser('call', help=tr('调用一个 MCP 工具', 'Call an MCP tool'))
    mcp_call.add_argument('tool')
    mcp_call.add_argument(
        '--port',
        type=_mcp_port,
        help=tr(
            '通过本机服务调用。browser_* 工具需要管理器或 serve，默认端口 19740',
            'Use the local service. browser_* tools require Manager or serve, default port 19740',
        ),
    )
    mcp_call.add_argument('--args', help=tr('工具参数的 JSON', 'Tool arguments as JSON'))
    mcp_call.add_argument(
        '--arg', action='append', help=tr('按 key=value 传一个参数', 'Pass key=value')
    )
    mcp_call.set_defaults(run=cmd_mcp_call)

    # 费用中心
    billing = groups.add_parser(
        'billing', help=tr('费用中心：套餐、订单与支付', 'Plans, orders and payments')
    )
    billing_actions = billing.add_subparsers(dest='action', metavar=tr('<操作>', '<action>'))

    billing_status = billing_actions.add_parser('status', help=tr('账单概览', 'Billing summary'))
    billing_status.set_defaults(run=cmd_billing_status)

    billing_plans = billing_actions.add_parser('plans', help=tr('可购买的套餐', 'Available plans'))
    billing_plans.set_defaults(run=cmd_billing_plans)

    billing_orders = billing_actions.add_parser('orders', help=tr('套餐的订单', 'Orders'))
    billing_orders.set_defaults(run=cmd_billing_orders)

    billing_options = billing_actions.add_parser('options', help=tr('支付方式', 'Payment methods'))
    billing_options.set_defaults(run=cmd_billing_options)

    billing_order = billing_actions.add_parser(
        'order', help=tr('创建套餐订单', 'Create a plan order')
    )
    billing_order.add_argument('--plan-id', required=True)
    billing_order.add_argument('--provider', required=True, choices=['alipay', 'wechat'])
    billing_order.set_defaults(run=cmd_billing_order)

    billing_checkout = billing_actions.add_parser('checkout', help=tr('拉起支付', 'Start checkout'))
    billing_checkout.add_argument('order_id')
    billing_checkout.set_defaults(run=cmd_billing_checkout)

    billing_check = billing_actions.add_parser(
        'check', help=tr('查询支付结果', 'Check payment status')
    )
    billing_check.add_argument('order_id')
    billing_check.set_defaults(run=cmd_billing_check)

    billing_open = billing_actions.add_parser(
        'open', help=tr('打开支付宝收银台', 'Open Alipay checkout')
    )
    billing_open.add_argument('order_id')
    billing_open.set_defaults(run=cmd_billing_open)

    # 实例扩容
    expansion = groups.add_parser('expansion', help=tr('实例扩容', 'Manage additional capacity'))
    expansion_actions = expansion.add_subparsers(dest='action', metavar=tr('<操作>', '<action>'))

    expansion_list = expansion_actions.add_parser(
        'list', help=tr('扩容的额度与记录', 'Available capacity and history')
    )
    expansion_list.set_defaults(run=cmd_expansion_list)

    expansion_quote = expansion_actions.add_parser('quote', help=tr('扩容报价', 'Get a quote'))
    expansion_quote.add_argument('--quantity', type=int, required=True)
    expansion_quote.add_argument('--days', type=int, required=True)
    expansion_quote.set_defaults(run=cmd_expansion_quote)

    expansion_order = expansion_actions.add_parser(
        'order', help=tr('提交扩容订单', 'Place an order')
    )
    expansion_order.add_argument('--id', required=True, help=tr('扩容项的 ID', 'Capacity item ID'))
    expansion_order.add_argument('--quantity', type=int, required=True)
    expansion_order.add_argument('--days', type=int, required=True)
    expansion_order.add_argument('--expected-amount-fen', type=int, required=True)
    expansion_order.set_defaults(run=cmd_expansion_order)

    expansion_checkout = expansion_actions.add_parser(
        'checkout', help=tr('支付扩容订单', 'Pay for additional capacity')
    )
    expansion_checkout.add_argument('--id', required=True)
    expansion_checkout.add_argument('--quantity', type=int, required=True)
    expansion_checkout.add_argument('--days', type=int, required=True)
    expansion_checkout.add_argument('--provider', required=True, choices=['alipay', 'wechat'])
    expansion_checkout.set_defaults(run=cmd_expansion_checkout)

    # 内核
    kernel = groups.add_parser(
        'kernel',
        help=tr('浏览器内核：版本、下载与切换', 'List, download and select browser kernels'),
    )
    kernel_actions = kernel.add_subparsers(dest='action', metavar=tr('<操作>', '<action>'))

    kernel_list = kernel_actions.add_parser(
        'list', help=tr('已安装的内核', 'List installed kernels')
    )
    kernel_list.add_argument('--channel', help=tr('只看这个渠道的发布', 'Filter by channel'))
    kernel_list.set_defaults(run=cmd_kernel_list)

    kernel_check = kernel_actions.add_parser(
        'check', help=tr('检查内核的更新', 'Check kernel releases')
    )
    kernel_check.set_defaults(run=cmd_kernel_check)

    kernel_download = kernel_actions.add_parser(
        'download', help=tr('下载并安装一个内核', 'Download and install a kernel')
    )
    kernel_download.add_argument('asset_id')
    kernel_download.add_argument(
        '--wait',
        action='store_true',
        help=tr('等到下载结束', 'Wait for completion (now the default)'),
    )
    kernel_download.add_argument('--timeout', type=_positive_seconds, default=1800)
    kernel_download.set_defaults(run=cmd_kernel_download)

    kernel_activate = kernel_actions.add_parser(
        'activate', help=tr('切换到某个内核', 'Activate a kernel')
    )
    kernel_activate.add_argument('version')
    kernel_activate.set_defaults(run=cmd_kernel_activate)

    kernel_delete = kernel_actions.add_parser('delete', help=tr('删除一个内核', 'Remove a kernel'))
    kernel_delete.add_argument('version')
    kernel_delete.add_argument(
        '--yes', action='store_true', help=tr('不再询问', 'Confirm without prompting')
    )
    kernel_delete.set_defaults(run=cmd_kernel_delete)

    # 客户端更新
    client = groups.add_parser('client', help=tr('客户端自身的更新', 'Manage desktop updates'))
    client_actions = client.add_subparsers(dest='action', metavar=tr('<操作>', '<action>'))

    client_status = client_actions.add_parser('status', help=tr('更新的状态', 'Show update status'))
    client_status.set_defaults(run=cmd_client_status)

    client_check = client_actions.add_parser('check', help=tr('检查更新', 'Check for updates'))
    client_check.set_defaults(run=cmd_client_check)

    client_download = client_actions.add_parser(
        'download', help=tr('下载更新包', 'Download an update')
    )
    client_download.add_argument('asset_id')
    client_download.add_argument(
        '--wait',
        action='store_true',
        help=tr('等到下载结束', 'Wait for completion (now the default)'),
    )
    client_download.set_defaults(run=cmd_client_download)

    client_install = client_actions.add_parser('install', help=tr('安装更新', 'Install an update'))
    client_install.add_argument('--job-id', required=True)
    client_install.add_argument('--port', type=int, default=DEFAULT_PORT)
    client_install.set_defaults(run=cmd_client_install)

    # 状态与服务
    status = groups.add_parser(
        'status', aliases=['info'], help=tr('整体状态', 'Show profiles, kernel and account status')
    )
    status.add_argument(
        '--quick',
        action='store_true',
        help=tr('只读取本地登录状态', 'Use the saved local sign-in state'),
    )
    status.set_defaults(run=cmd_status)

    serve = groups.add_parser(
        'serve', help=tr('在本机跑起 HTTP 与 MCP 服务', 'Start the local HTTP and MCP server')
    )
    serve.add_argument(
        '--port',
        type=lambda value: _mcp_port(value, dynamic=True),
        default=DEFAULT_PORT,
        help=tr('默认端口 19740，传 0 自动分配', 'Default 19740. Use 0 for an available port'),
    )
    serve.set_defaults(run=cmd_serve)

    for name, sub, text in (
        ('list', env_list, tr('列出环境', 'List profiles')),
        ('start', env_start, tr('启动环境', 'Start profiles')),
        ('stop', env_stop, tr('关闭环境', 'Stop profiles')),
    ):
        groups.add_parser(name, parents=[sub], add_help=False, help=text)
    return parser


def _parse(parser, argv, as_json):
    if not as_json:
        return parser.parse_args(argv)
    # argparse normally writes help and version straight to stdout then exits.
    # Capture just the parser phase, never command output or progress.
    stream = io.StringIO()
    try:
        with redirect_stdout(stream):
            args = parser.parse_args(argv)
            if args.group_name and not hasattr(args, 'run') and args.group_name != 'doctor':
                parser.parse_args([args.group_name, '--help'])
            if args.group_name:
                return args
            parser.print_help()
    except SystemExit as exc:
        if exc.code != 0:
            raise
    result = {'version': __version__}
    if stream.getvalue().strip() != f'R0Browser CLI {__version__}':
        result['help'] = stream.getvalue().rstrip()
    print(json.dumps(result, ensure_ascii=False))
    return None


def _error_code(exc):
    if getattr(exc, 'status', None) == 429:
        return 'RATE_LIMITED'
    if str(exc) in cli_agent.ERRORS:
        return str(exc)
    if isinstance(exc, cli_setup.CliError):
        return exc.code
    if isinstance(exc, UsageError):
        return 'INVALID_ARGUMENT'
    if isinstance(exc, kernels.DownloadError):
        return 'DOWNLOAD_FAILED'
    if isinstance(exc, TimeoutError):
        return 'TIMEOUT'
    if isinstance(exc, OSError):
        return 'IO_ERROR'
    return 'COMMAND_FAILED'


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if list(argv) == ['--agent-runtime']:
        server = core.prepare(api_key=os.getenv('R0_API_KEY', ''), offline=True)
        return server.agent_runtime.run(server)
    if len(argv) == 2 and argv[0] == '--worker':
        server = core.prepare(worker=True, api_key=os.getenv('R0_API_KEY', ''))
        return server.run_worker(argv[1])
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    argv = list(argv)
    # Accept --json after the command as well as before it.
    as_json = '--json' in argv
    if as_json:
        argv = ['--json'] + [v for v in argv if v != '--json']
    language = _Parser(add_help=False, allow_abbrev=False)
    language.add_argument('--lang')
    language.add_argument('--region', choices=['global', 'cn'])
    previous_region = os.environ.get('R0_REGION')
    try:
        pref, argv = language.parse_known_args(argv)
        choose(pref.lang)
        if pref.region:
            os.environ['R0_REGION'] = pref.region
        if os.getenv('R0_REGION') or os.getenv('R0_CLOUD_API'):
            core.load_manager()
            cloud = importlib.import_module('cloud')
            cloud.selected_mode(importlib.import_module('platform_compat').DATA)
        if pref.lang is not None:
            argv[:0] = ['--lang', pref.lang]
        parser = build_parser()
        args = _parse(parser, argv, as_json)
        if args is None:
            return 0
        if not args.group_name:
            parser.print_help()
            return 0
        if args.group_name == 'doctor':
            return doctor(args)
        if not hasattr(args, 'run'):
            parser.parse_args([args.group_name, '--help'])
        # Read-only commands must never kick off daemon downloads.
        server = core.prepare(
            api_key=args.api_key,
            offline=args.group_name in ('cache', 'agent', 'auth') or bool(args.api_key) or getattr(args, 'quick', False),
        )
        cli_agent.authorize(server, args)
        args.run(args, server)
        return 0
    except KeyboardInterrupt:
        if as_json:
            print(
                json.dumps(
                    {'ok': False, 'error': 'Interrupted', 'code': 'INTERRUPTED', 'exit_code': 130}
                ),
                file=sys.stderr,
            )
        return 130
    except (SystemExit, ValueError, OSError, EOFError, ImportError) as exc:
        if isinstance(exc, SystemExit) and isinstance(exc.code, int):
            raise
        code = 2 if isinstance(exc, UsageError) else 1
        message = error_text(str(exc))
        if 'args' in locals() and getattr(args, 'api_key', ''):
            message = message.replace(args.api_key, '[redacted]')
        if as_json:
            payload = {'ok': False, 'code': _error_code(exc), 'error': message, 'exit_code': code}
            if "args" in locals() and getattr(args, 'group_name', '') in ('agent', 'auth', 'browser', 'task'):
                payload['retryable'] = False
                payload['next'] = ['browser.connect'] if payload['code'] == 'SESSION_EXPIRED' else []
            if isinstance(exc, kernels.DownloadError):
                payload.update(job_id=exc.state.get('id'), status='failed')
            print(json.dumps(payload, ensure_ascii=False), file=sys.stderr)
        else:
            print(tr('失败', 'Error') + ': ' + message, file=sys.stderr)
        return code
    finally:
        if previous_region is None:
            os.environ.pop('R0_REGION', None)
        else:
            os.environ['R0_REGION'] = previous_region


if __name__ == '__main__':
    raise SystemExit(main())
