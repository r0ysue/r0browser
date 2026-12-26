"""Presentation language for the CLI. Never translate user data or JSON keys."""

import locale
import os
from contextvars import ContextVar

_language = ContextVar('cli_language', default='zh')


def choose(value=None):
    language = value or os.environ.get('R0_LANG') or locale.getlocale()[0] or 'en'
    _language.set('zh' if language.lower().startswith(('zh', 'chinese')) else 'en')


def tr(chinese, english):
    return chinese if _language.get() == 'zh' else english


_ERRORS = {
    '请先在“云端账号”页登录': 'Sign in with r0browser login first.',
    '请先登录': 'Sign in with r0browser login first.',
    '环境不存在': 'Profile not found.',
    '缺少环境编号': 'Missing profile ID.',
    '等待环境状态变化超时': 'Timed out waiting for the profile.',
    '不能删除当前默认内核': 'Cannot remove the active kernel.',
    '内核版本不存在': 'Kernel version not found.',
    '环境启动失败': 'Profile launch failed.',
    'EOF when reading a line': 'Input closed. Run interactively or provide the required options.',
}


def error_text(text):
    if text == 'CONNECTION_LIMIT_REACHED':
        return tr(
            '活跃连接已达上限。请关闭其他浏览器或等待已关闭浏览器的连接释放后重试。',
            'Connection limit reached. Close other browsers or wait for previous leases to expire, then retry.',
        )
    if text.startswith('找不到环境：'):
        return tr(text, 'Profile not found: ' + text.split('：', 1)[1])
    return tr(text, _ERRORS.get(text, text))
