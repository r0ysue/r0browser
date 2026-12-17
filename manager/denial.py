"""Readable, stable diagnostics for a refused launch.

The service answers a refused launch with an HTTP status and a Chinese
sentence, and the API key lease answers with ``valid: false`` and no reason at
all. Neither can be branched on by a caller. :func:`describe` turns any of
those raw failures into a stable code and an actionable message.

The codes are the contract. The messages may be reworded; a caller must branch
on the code, never on the text.
"""

from __future__ import annotations

CODES = (
    'NOT_SIGNED_IN',
    'SESSION_EXPIRED',
    'DEVICE_NOT_REGISTERED',
    'DEVICE_REVOKED',
    'ENTITLEMENT_UNAVAILABLE',
    'ENTITLEMENT_INACTIVE',
    'ENTITLEMENT_EXPIRED',
    'ENTITLEMENT_REVOKED',
    'LAUNCH_DISABLED',
    'SEAT_LIMIT',
    'API_KEY_INVALID',
    'INSTANCE_BOUND',
    'LEASE_EXPIRED',
    'LEASE_DENIED',
    'CLOUD_UNREACHABLE',
    'NO_CACHE',
    'CACHE_EXPIRED',
    'RATE_LIMITED',
    'SERVER_ERROR',
    'REQUEST_INVALID',
    'CLOUD_NOT_REQUIRED',
    'UNKNOWN',
)

MESSAGES = {
    'NOT_SIGNED_IN': '尚未登录云端账号，请先在“云端账号”页登录后重试。',
    'SESSION_EXPIRED': '登录状态已失效，请重新登录云端账号。',
    'DEVICE_NOT_REGISTERED': '本机尚未登记为授权设备，请重新登录以完成设备登记。',
    'DEVICE_REVOKED': '本机设备授权已被撤销，请在账号中心重新登记或联系管理员。',
    'ENTITLEMENT_UNAVAILABLE': '当前套餐不可用，请先充值或续费后重试。',
    'ENTITLEMENT_INACTIVE': '账号授权已到期或被撤销，请充值、续费或联系管理员。',
    'ENTITLEMENT_EXPIRED': '当前套餐已到期，请充值或续费后重试。',
    'ENTITLEMENT_REVOKED': '当前套餐授权已被撤销，请联系管理员或重新开通。',
    'LAUNCH_DISABLED': '当前套餐不允许启动浏览器，请升级套餐或联系管理员。',
    'SEAT_LIMIT': '并发额度已用完，请关闭其他环境或扩容后重试。',
    'API_KEY_INVALID': '默认 API Key 无效、已停用或已过期，请在账号中心重置后重试。',
    'INSTANCE_BOUND': '该实例已绑定到另一台安装，请先结束那边的环境后重试。',
    'LEASE_EXPIRED': 'API Key 租约已过期，请重新启动环境以获取新的租约。',
    'LEASE_DENIED': 'API Key 租约被拒绝：密钥不可用或并发额度已满，请在账号中心检查默认 API Key。',
    'CLOUD_UNREACHABLE': '无法连接云端服务，请检查网络后重试。',
    'NO_CACHE': '无法连接云端服务，且本机没有可用的授权缓存，请联网完成一次启动校验后重试。',
    'CACHE_EXPIRED': '无法连接云端服务，本机授权缓存已超过 24 小时宽限期，请联网后重试。',
    'RATE_LIMITED': '云端请求过于频繁，请稍后重试。',
    'SERVER_ERROR': '云端服务暂时不可用，请稍后重试。',
    'REQUEST_INVALID': '云端拒绝了本次请求，请更新客户端后重试。',
    'CLOUD_NOT_REQUIRED': '当前为离线开发模式，未启用云端授权。',
    'UNKNOWN': '启动授权校验失败，请查看诊断信息或联系管理员。',
}

# The sentences the service itself returns. They are matched as substrings, so
# a reworded sentence falls through to the status mapping instead of guessing.
_TEXT_CODES = (
    ('当前套餐不可用', 'ENTITLEMENT_UNAVAILABLE'),
    ('授权已到期或被撤销', 'ENTITLEMENT_INACTIVE'),
    ('请先登记设备', 'DEVICE_NOT_REGISTERED'),
    ('登录已失效', 'SESSION_EXPIRED'),
    ('设备额度不足', 'SEAT_LIMIT'),
    ('云端账号', 'NOT_SIGNED_IN'),
    ('默认 API Key', 'API_KEY_INVALID'),
    ('无法连接云端服务', 'CLOUD_UNREACHABLE'),
)

# Reasons the lease service computes but does not currently put in its
# response. They are mapped so a future response that carries them is already
# readable here.
_LEASE_TEXT_CODES = (
    ('active lease limit has been reached', 'SEAT_LIMIT'),
    ('api key is inactive, expired, or unknown', 'API_KEY_INVALID'),
    ('installation is blocked', 'DEVICE_REVOKED'),
    ('already bound to another installation', 'INSTANCE_BOUND'),
    ('lease is no longer active', 'LEASE_EXPIRED'),
    ('lease authentication failed', 'LEASE_DENIED'),
    ('authorization expired during start', 'ENTITLEMENT_INACTIVE'),
)

_STATUS_CODES = {
    400: 'REQUEST_INVALID',
    401: 'SESSION_EXPIRED',
    403: 'ENTITLEMENT_UNAVAILABLE',
    404: 'REQUEST_INVALID',
    409: 'SEAT_LIMIT',
    413: 'REQUEST_INVALID',
    429: 'RATE_LIMITED',
}
_ENTITLEMENT_CODES = (
    'ENTITLEMENT_UNAVAILABLE',
    'ENTITLEMENT_INACTIVE',
    'ENTITLEMENT_EXPIRED',
    'ENTITLEMENT_REVOKED',
    'LAUNCH_DISABLED',
)


def _field(failure, name):
    if isinstance(failure, dict):
        return failure.get(name)
    return getattr(failure, name, None)


def _text(failure):
    for name in ('error', 'reason', 'message'):
        value = _field(failure, name)
        if isinstance(value, str) and value:
            return value
    return '' if failure is None else str(failure)


def _status(failure):
    value = _field(failure, 'status')
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _int(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _from_entitlement(entitlement):
    """The exact reason an entitlement snapshot gives for a refusal."""
    if not isinstance(entitlement, dict):
        return ''
    if entitlement.get('revoked') is True:
        return 'ENTITLEMENT_REVOKED'
    if entitlement.get('active') is False:
        return 'ENTITLEMENT_EXPIRED'
    if entitlement.get('launch_enabled') is False:
        return 'LAUNCH_DISABLED'
    return ''


def _seat_note(entitlement):
    if not isinstance(entitlement, dict):
        return ''
    used = _int(entitlement.get('used_instances'))
    total = _int(entitlement.get('total_instances'))
    if used is None or total is None or total <= 0:
        return ''
    return f'（已用 {used} / 上限 {total}）'


def describe(failure, *, entitlement=None):
    """Map a raw launch failure to a stable ``(code, message)`` pair.

    ``failure`` may be an exception, a string, or the response body of the
    launch check or of an API key lease call. ``entitlement`` is an optional
    entitlement snapshot; it refines a generic refusal into the exact reason
    and adds the seats in use to the message.
    """
    explicit = _field(failure, 'code')
    if isinstance(explicit, str) and explicit in MESSAGES:
        code = explicit
    elif _field(failure, 'unreachable') is True or type(failure).__name__ == 'CloudUnreachable':
        code = 'CLOUD_UNREACHABLE'
    elif _field(failure, 'valid') is False or _field(failure, 'accepted') is False:
        code = 'LEASE_DENIED'
    else:
        text = _text(failure)
        code = ''
        for needle, mapped in _TEXT_CODES + _LEASE_TEXT_CODES:
            if needle in text:
                code = mapped
                break
        if not code:
            status = _status(failure)
            if status is None:
                code = 'UNKNOWN'
            elif status >= 500:
                code = 'SERVER_ERROR'
            else:
                code = _STATUS_CODES.get(status, 'UNKNOWN')
    if code in _ENTITLEMENT_CODES:
        code = _from_entitlement(entitlement) or code
    message = MESSAGES[code]
    if code == 'SEAT_LIMIT':
        message += _seat_note(entitlement)
    detail = _text(failure)
    if code == 'UNKNOWN' and detail:
        message = f'{message}（{detail[:200]}）'
    return code, message
