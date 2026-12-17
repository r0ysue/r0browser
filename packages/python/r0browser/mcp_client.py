"""Local-only client for the Manager or CLI process that owns MCP browser sessions."""

import hmac
from http.client import HTTPConnection, HTTPException
import json
from secrets import token_hex

from .cli_setup import CliError
from .language import tr


def _request(port, path, *, token=None, payload=None):
    # HTTPConnection never uses proxy settings or follows redirects. The caller
    # supplies a port only, never a URL or a host obtained from the response.
    headers = {'Host': f'127.0.0.1:{port}'}
    body = None
    if token is not None:
        headers.update({'Content-Type': 'application/json', 'r0-api-key': token})
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    connection = HTTPConnection('127.0.0.1', port, timeout=60 if body else 5)
    try:
        connection.request('POST' if body else 'GET', path, body, headers)
        with connection.getresponse() as response:
            if response.status != 200:
                raise CliError(
                    'MCP_AUTH_FAILED' if response.status in (401, 403) else 'MCP_CALL_FAILED',
                    tr(
                        f'本机 MCP 服务返回 HTTP {response.status}，请核对端口和令牌',
                        f'Local MCP returned HTTP {response.status}. Check the port and token.',
                    ),
                )
            # Screenshots can be large. Bound the response even for a wrong port.
            limit = 64 * 1024 * 1024 if body else 1024 * 1024
            data = response.read(limit + 1)
            if len(data) > limit:
                raise CliError('MCP_INVALID_RESPONSE', tr('MCP 响应过大', 'MCP response too large'))
            value = json.loads(data)
            if isinstance(value, dict):
                return value
    except (OSError, HTTPException):
        raise CliError(
            'MCP_UNAVAILABLE',
            tr(
                f'无法连接本机 MCP 服务。请打开管理器，或在另一终端运行 r0browser serve --port {port}',
                f'Local MCP unavailable. Open Manager or run r0browser serve --port {port} in another terminal.',
            ),
        ) from None
    except (json.JSONDecodeError, UnicodeError):
        pass
    finally:
        connection.close()
    raise CliError(
        'MCP_INVALID_RESPONSE', tr('本机 MCP 服务响应无效', 'Invalid local MCP response')
    )


def _post(port, token, path, payload):
    # Check ownership before sending our credential to a listening port. Never
    # take the token, address or header for the request from the peer.
    peer = _request(port, '/api/mcp/config')
    other = peer.get('token')
    if (
        not token
        or not token.isascii()
        or not isinstance(other, str)
        or not hmac.compare_digest(other.encode(), token.encode())
        or peer.get('url') != f'http://127.0.0.1:{port}/mcp'
    ):
        raise CliError(
            'MCP_AUTH_FAILED',
            tr(
                '本机 MCP 服务与当前用户的配置不匹配，请核对 --port 和 R0_MCP_API_KEY',
                'Local MCP does not match this user. Check --port and R0_MCP_API_KEY.',
            ),
        )
    return _request(port, path, token=token, payload=payload)


def call(port, token, tool, arguments):
    request_id = token_hex(8)
    request = {
        'jsonrpc': '2.0',
        'id': request_id,
        'method': 'tools/call',
        'params': {'name': tool, 'arguments': arguments},
    }
    response = _post(port, token, '/mcp', request)
    if (
        response.get('jsonrpc') != '2.0'
        or response.get('id') != request_id
        or 'error' in response
        or not isinstance(response.get('result'), dict)
    ):
        raise CliError('MCP_INVALID_RESPONSE', tr('本机 MCP 调用失败', 'Local MCP call failed'))
    return response['result']


def rotate(server, port):
    # An offline rotation while Manager is running would leave the old token
    # valid in its memory and break all subsequent CLI calls.
    lock = server.ProcessFileLock(server.DATA / 'manager.lock', timeout=0)
    try:
        lock.__enter__()
    except ValueError:
        result = _post(port, server.MCP_TOKEN, '/api/mcp/token/rotate', {})
        if not result.get('token') or result['token'] == server.MCP_TOKEN:
            raise CliError('MCP_CALL_FAILED', tr('MCP 令牌更新失败', 'MCP token rotation failed'))
    else:
        try:
            server.rotate_mcp_token()
        finally:
            lock.__exit__(None, None, None)


def unpack(result):
    """Unwrap a single JSON text block. Keep image/multipart results intact."""
    if not isinstance(result, dict):
        return result
    content = result.get('content')
    text = result.get('text')
    if isinstance(content, list) and len(content) == 1 and isinstance(content[0], dict):
        if content[0].get('type') == 'text':
            text = content[0].get('text')
    payload = result
    if isinstance(text, str):
        try:
            payload = json.loads(text)
        except ValueError:
            payload = text
    if result.get('isError'):
        message = payload.get('error') if isinstance(payload, dict) else text
        if message in (
            'AI 浏览器会话不存在或已过期；请重新调用 browser_connect',
            '浏览器环境已关闭或重启；请重新调用 browser_connect',
        ):
            raise CliError(
                'MCP_SESSION_EXPIRED',
                tr(message, 'The browser session expired. Call browser_connect again.'),
            )
        raise CliError('MCP_CALL_FAILED', message or tr('MCP 工具调用失败', 'MCP tool call failed'))
    return payload
