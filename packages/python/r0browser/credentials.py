"""Obtain the credentials of the R0 cloud from inside the library.

A machine that never ran the desktop manager has no account and no API key, so
the first run of the standalone package used to need the manager or a manual
registration. This module resolves the key the way the package already does and
adds the two ways of getting one that the cloud actually offers: signing in with
an email and a password, and registering a new account with an email code.

    from r0browser.credentials import obtain

    credentials = obtain()
    browser = launch(api_key=credentials.api_key, account=credentials.account)

The order is fixed and never prompts unless a terminal is attached:

1. the explicit ``api_key`` argument;
2. the ``R0_API_KEY`` environment variable;
3. the account the desktop manager already saved on this machine, read only;
4. the account or the key this module saved itself in a directory of its own;
5. ``email`` / ``password`` (arguments, or ``R0_EMAIL`` / ``R0_PASSWORD``);
6. an interactive prompt, and only when the standard input is a terminal;
7. an error that names every one of those options.

There is no device-code or claim flow in the cloud API: ``/api/v1/auth/**`` and
``/api/v1/public/**`` are the only anonymous entries, and a key can only be
revealed with a signed-in session. Nothing here polls for one.

Nothing obtained here is ever printed or written in clear: prompts use
``getpass``, and everything that is persisted goes through the same helpers the
manager uses (``platform_compat.crypt``: DPAPI on Windows, AES-256-GCM under a
user-private master key elsewhere). The account of the manager is opened
read-only, so a session of the desktop client is never rewritten.
"""

from __future__ import annotations

import getpass
import importlib
import os
import re
import sys
import tempfile
from pathlib import Path

from . import core

__all__ = [
    'obtain',
    'guidance',
    'Credentials',
    'CredentialError',
    'ENV_API_KEY',
    'ENV_EMAIL',
    'ENV_PASSWORD',
    'SITE_URL',
]

ENV_API_KEY = 'R0_API_KEY'
ENV_EMAIL = 'R0_EMAIL'
ENV_PASSWORD = 'R0_PASSWORD'
# The public site. The account centre of that site shows the default API key of
# a signed-in user, which is the only place a key can be read without a session
# of this library.
SITE_URL = 'https://www.r0browser.dev/'
# The directory this module owns under the data root of the manager. It holds
# the same files the manager writes for itself, encrypted the same way, so a
# session of the desktop client is never touched by this module.
LIBRARY_DIR = 'library'
KEY_FILE = 'api-key'
# The limits the service enforces on registration.
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 72
MAX_NAME_LENGTH = 80
KEY_MAX_LENGTH = 500
CODE_RE = re.compile(r'\d{6}')


class CredentialError(RuntimeError):
    """No usable API key could be obtained. The message names every option."""


class Credentials:
    """An API key, where it came from and the account it belongs to.

    The key is never part of the text of this object, so an object that ends up
    in a log or in a traceback does not leak it.
    """

    __slots__ = ('api_key', 'source', 'account')

    def __init__(self, api_key, source, account=None):
        self.api_key = str(api_key or '')
        self.source = str(source or '')
        self.account = account

    def __repr__(self):
        return 'Credentials(source=%r, api_key=***)' % self.source

    __str__ = __repr__


def guidance():
    """Return the non-secret text that lists every way to obtain a key."""
    site = SITE_URL
    try:
        modules = _modules()
        if _account(modules, modules['platform_compat'].DATA, read_only=True).mode == 'cn':
            site = 'https://www.r0browser.com/'
    except (CredentialError, ValueError, OSError):
        pass
    return '\n'.join(
        [
            '可以按下面任意一种方式取得 API Key：',
            '  1. 传入参数：r0browser.launch(api_key=...) 或 obtain(api_key=...)',
            '  2. 设置环境变量 %s=<API Key>' % ENV_API_KEY,
            '  3. 设置环境变量 %s 与 %s，由本库登录云端账号并取回默认 API Key'
            % (ENV_EMAIL, ENV_PASSWORD),
            '  4. 在 R0Browser 桌面管理器里登录云端账号，本库会直接复用它保存在本机的账号',
            '  5. 在交互式终端里运行本库，按提示粘贴 API Key、用邮箱密码登录或注册新账号',
            '  6. 在 R0Browser 官网（%s）注册账号，登录后在账号中心查看默认 API Key' % site,
        ]
    )


# ── manager modules ─────────────────────────────────────────────────────────


_MODULES = {}


def _modules():
    """Import the manager modules this module shares with the desktop client."""
    if _MODULES:
        return _MODULES
    try:
        core.load_manager()
    except (Exception, SystemExit) as exc:
        raise CredentialError(
            '找不到管理器模块：%s。源码运行请在仓库根目录下执行命令，'
            'pip 安装请重新执行 pip install --upgrade r0browser。' % exc
        ) from None
    for name in ('platform_compat', 'cloud'):
        try:
            _MODULES[name] = importlib.import_module(name)
        except ImportError as exc:  # pragma: no cover - a broken install
            raise CredentialError(
                '管理器模块 %s 无法加载：%s。请重新执行 pip install --upgrade r0browser。'
                % (name, exc)
            ) from None
    return _MODULES


# ── terminal ────────────────────────────────────────────────────────────────


def _is_tty():
    try:
        return bool(sys.stdin.isatty())
    except Exception:
        return False


def _say(text):
    print(text)


def _ask(prompt):
    return input(prompt)


def _ask_secret(prompt):
    """Read a secret without echoing it."""
    return getpass.getpass(prompt)


# ── secrets ─────────────────────────────────────────────────────────────────


def _redact(text, secrets=()):
    """Remove every known secret from a text that is about to be shown."""
    result = str(text)
    for secret in secrets:
        if secret:
            result = result.replace(str(secret), '***')
    return result


def _clean_key(value):
    """Return a usable API key, or raise with the rule that was broken."""
    key = str(value or '').strip()
    if not key:
        return ''
    if len(key) > KEY_MAX_LENGTH or any(char.isspace() or char == '"' for char in key):
        raise CredentialError(
            'API Key 格式无效：长度须不超过 %d，且不能包含空白字符或双引号。\n%s'
            % (KEY_MAX_LENGTH, guidance())
        )
    return key


def _check_password(password):
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise CredentialError(
            '密码长度须在 %d 到 %d 个字符之间（云端账号的要求）。\n%s'
            % (MIN_PASSWORD_LENGTH, MAX_PASSWORD_LENGTH, guidance())
        )
    return password


def _check_email(email):
    email = str(email or '').strip()
    if not email or '@' not in email:
        raise CredentialError('邮箱格式无效：%s。\n%s' % (email or '（空）', guidance()))
    return email


# ── storage ─────────────────────────────────────────────────────────────────


def _library_dir(modules, data_dir=None):
    """Return the directory this module keeps its own encrypted files in."""
    root = Path(data_dir) if data_dir else Path(modules['platform_compat'].DATA)
    return root / LIBRARY_DIR


def _workspace(library_dir, persist):
    """Return the directory a session may write its tokens to."""
    if not persist:
        return Path(tempfile.mkdtemp(prefix='r0browser-account-'))
    directory = Path(library_dir)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _read_stored_key(modules, directory):
    """Return the key this module saved earlier, or an empty string."""
    path = _account(modules, directory, read_only=True).service_dir / KEY_FILE
    crypt = modules['platform_compat'].crypt
    try:
        if not path.is_file():
            return ''
        return _clean_key(crypt(path.read_text(encoding='utf-8').strip(), True))
    except CredentialError:
        raise
    except Exception:
        # A blob that was written with another key - another user profile or a
        # restored data directory - is simply not readable any more.
        return ''


def _store_key(modules, directory, key, persist, notes, secrets):
    """Save a key the way the manager saves its own local secrets."""
    if not persist or not key:
        return False
    directory = _account(modules, directory, read_only=True).service_dir
    try:
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / KEY_FILE
        temp = target.with_suffix('.tmp')
        temp.write_text(modules['platform_compat'].crypt(str(key)), encoding='utf-8')
        temp.replace(target)
        return True
    except Exception as exc:
        notes.append('API Key 未能保存到本机加密存储：%s' % _redact(exc, secrets))
        return False


def _account(modules, directory, read_only=False):
    """Return a cloud account on a directory.

    ``read_only`` keeps the store exactly as it is: the tokens of a refreshed or
    re-registered session stay in memory for this process and nothing is ever
    written back, so the account of a running manager cannot be damaged.
    """
    platform_compat = modules['platform_compat']
    base = modules['cloud'].CloudAccount
    directory = Path(directory)
    settings_root = modules.get('settings_root', platform_compat.DATA)
    if not read_only:
        return base(directory, platform_compat.crypt, online_only=True, settings_root=settings_root)

    class ReadOnlyAccount(base):
        """The account of a store that must not be modified."""

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._memory = None

        def load(self):
            if self._memory is not None:
                return dict(self._memory)
            return super().load()

        def save(self, data):
            self._memory = dict(data)

        def _clear_diagnostic_queue(self):
            return None

    return ReadOnlyAccount(
        directory, platform_compat.crypt, online_only=True, settings_root=settings_root
    )


# ── cloud ───────────────────────────────────────────────────────────────────


def _reveal(account, notes, secrets, label):
    """Return the default API key of a signed-in account."""
    try:
        key = _clean_key(account.browser_api_key())
    except CredentialError:
        raise
    except Exception as exc:
        notes.append('%s：%s' % (label, _redact(exc, secrets)))
        return ''
    if not key:
        notes.append('%s：账号没有可用的默认 API Key' % label)
    return key


def _sign_in(account, email, password, notes, secrets):
    """Sign in over the endpoints the desktop client uses and reveal the key."""
    try:
        account.login({'email': email, 'password': password})
    except Exception as exc:
        notes.append('云端登录失败：%s' % _redact(exc, secrets))
        return ''
    return _reveal(account, notes, secrets, '登录后的默认 API Key')


# ── interactive ─────────────────────────────────────────────────────────────


def _prompt(text, notes, secret=False):
    """Ask for one value, without a traceback when the input ends."""
    try:
        value = _ask_secret(text) if secret else _ask(text)
    except (EOFError, KeyboardInterrupt):
        notes.append('输入已取消')
        return None
    return str(value or '').strip()


def _acquire_interactive(modules, library_dir, persist, notes, secrets):
    """Ask the user how to obtain a key. Returns ``None`` when nothing was chosen."""
    _say(guidance())
    _say('请选择获取方式：1) 粘贴已有的 API Key  2) 用邮箱和密码登录  3) 注册新账号')
    choice = _prompt('选择 [1/2/3]，直接回车取消: ', notes)
    if choice is None:
        return None
    if choice == '1':
        raw = _prompt('API Key（输入内容不会显示）: ', notes, secret=True)
        if raw is None:
            return None
        key = _clean_key(raw)
        secrets.append(key)
        if not key:
            notes.append('没有输入 API Key')
            return None
        _store_key(modules, library_dir, key, persist, notes, secrets)
        return Credentials(key, 'interactive:api-key')
    if choice not in ('2', '3'):
        notes.append('没有选择任何获取方式')
        return None

    register = choice == '3'
    email = _prompt('邮箱: ', notes)
    if email is None:
        return None
    email = _check_email(email)
    password = _prompt('密码（输入内容不会显示）: ', notes, secret=True)
    if password is None:
        return None
    secrets.append(password)
    if register:
        _check_password(password)
    account = _account(modules, _workspace(library_dir, persist))

    if register:
        name = _prompt('昵称（直接回车使用邮箱）: ', notes)
        if name is None:
            return None
        try:
            account.register_code({'email': email})
        except Exception as exc:
            notes.append('发送注册验证码失败：%s' % _redact(exc, secrets))
            return None
        _say('验证码已发送到邮箱，请在 10 分钟内填写（重发需间隔 60 秒）。')
        code = _prompt('邮箱验证码（6 位数字）: ', notes)
        if code is None:
            return None
        if not CODE_RE.fullmatch(code):
            raise CredentialError('验证码必须是 6 位数字。\n%s' % guidance())
        try:
            account.register(
                {
                    'email': email,
                    'password': password,
                    'name': (name or email)[:MAX_NAME_LENGTH],
                    'code': code,
                },
                user_agent='r0browser-library',
            )
        except Exception as exc:
            notes.append('注册失败：%s' % _redact(exc, secrets))
            return None
        _say('注册完成，正在登录并取回默认 API Key。')

    key = _sign_in(account, email, password, notes, secrets)
    if not key:
        return None
    _store_key(modules, library_dir, key, persist, notes, secrets)
    return Credentials(key, 'interactive:register' if register else 'interactive:login', account)


# ── public ──────────────────────────────────────────────────────────────────


def obtain(
    api_key=None, *, email=None, password=None, interactive=None, persist=True, data_dir=None
):
    """Return the :class:`Credentials` of this machine.

    ``api_key`` wins, then ``R0_API_KEY``, then the account the desktop manager
    already saved on this machine (opened read-only), then what this module
    saved itself, then ``email`` / ``password`` (arguments, or ``R0_EMAIL`` /
    ``R0_PASSWORD``), then an interactive prompt. The prompt is only shown when
    the standard input is a terminal, or when ``interactive=True`` asks for it
    explicitly; without a terminal the call ends in a :class:`CredentialError`
    that names every option.

    ``persist`` writes what was obtained into the encrypted store of this
    module; with ``persist=False`` the session lives in a temporary directory
    and the data directory is left alone. ``data_dir`` replaces the data root of
    the manager, which is what a test or a second installation needs.

    Every failure is reported as a :class:`CredentialError` in Chinese, without
    a traceback and without any part of a secret.
    """
    modules = _modules()
    notes = []
    secrets = []
    try:
        return _resolve(
            modules, api_key, email, password, interactive, persist, data_dir, notes, secrets
        )
    except CredentialError:
        raise
    except Exception as exc:
        raise CredentialError(
            '获取 API Key 时出现意外错误：%s\n%s' % (_redact(exc, secrets), guidance())
        ) from None


def _resolve(modules, api_key, email, password, interactive, persist, data_dir, notes, secrets):
    """Run the resolution order of :func:`obtain`."""
    manager_dir = Path(data_dir) if data_dir else Path(modules['platform_compat'].DATA)
    # Nested library stores follow the selected installation, including a
    # caller-supplied data directory. Never change the process-wide modules.
    modules = dict(modules, settings_root=manager_dir)
    manager_account = _account(modules, manager_dir, read_only=True)
    explicit = _clean_key(api_key)
    if explicit:
        return Credentials(explicit, 'argument')
    from_env = _clean_key(os.environ.get(ENV_API_KEY, ''))
    if from_env:
        return Credentials(from_env, 'env:' + ENV_API_KEY)

    library_dir = _library_dir(modules, data_dir)

    key = _reveal(manager_account, notes, secrets, '管理器已保存的云端账号')
    if key:
        return Credentials(key, 'manager-account', manager_account)

    key = _read_stored_key(modules, library_dir)
    if key:
        return Credentials(key, 'library-key')

    library_account = _account(modules, library_dir, read_only=True)
    key = _reveal(library_account, notes, secrets, '本库已保存的云端账号')
    if key:
        return Credentials(key, 'library-account', library_account)

    wanted_email = str(email or os.environ.get(ENV_EMAIL, '')).strip()
    password = str(password or os.environ.get(ENV_PASSWORD, ''))
    if wanted_email and password:
        secrets.append(password)
        account = _account(modules, _workspace(library_dir, persist))
        key = _sign_in(account, _check_email(wanted_email), password, notes, secrets)
        if key:
            _store_key(modules, library_dir, key, persist, notes, secrets)
            return Credentials(key, 'account', account)

    if interactive is None:
        interactive = _is_tty()
    if interactive:
        if not _is_tty():
            notes.append('要求交互式获取，但当前不是交互式终端（标准输入不是 TTY）')
        else:
            result = _acquire_interactive(modules, library_dir, persist, notes, secrets)
            if result is not None:
                return result

    message = '未取得可用的 API Key，内核没有 Key 不会加载任何指纹模块。\n%s' % guidance()
    if notes:
        message += '\n已尝试但未成功：\n' + '\n'.join('  - %s' % note for note in notes)
    raise CredentialError(message)
