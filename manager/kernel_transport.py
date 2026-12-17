"""Verified HTTPS transports for kernel downloads; no credentials or TLS bypasses.

WinHTTP uses Windows Schannel rather than the packaged Python/OpenSSL runtime.
Both transports follow only caller-approved redirects, with a bounded hop count.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from email.parser import Parser
import os
from pathlib import Path
import ssl
import time
from urllib import error, request
from urllib.parse import urljoin, urlsplit


class DownloadDeadlineExceeded(ValueError):
    """A terminal budget failure, not a retryable socket timeout."""


def remaining_seconds(deadline, maximum=60):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise DownloadDeadlineExceeded('内核下载超过总时间限制，已保留断点，请稍后手动重试')
    return min(maximum, remaining)


def tls_error(exc):
    """urllib wraps handshake failures in URLError.reason."""
    reason = exc.reason if isinstance(exc, error.URLError) else exc
    return reason if isinstance(reason, ssl.SSLError) else None


def _system_winhttp():
    # Absolute path avoids PyInstaller / working-directory DLL name collisions.
    if os.name != 'nt':
        raise OSError('Windows HTTPS transport is unavailable on this platform')
    dll = Path(os.environ['SystemRoot']) / 'System32' / 'winhttp.dll'
    api = ctypes.WinDLL(str(dll), use_last_error=True)
    ptr, dword, text = ctypes.c_void_p, wintypes.DWORD, wintypes.LPCWSTR
    signatures = {
        'WinHttpOpen': (ptr, [text, dword, text, text, dword]),
        'WinHttpConnect': (ptr, [ptr, text, wintypes.WORD, dword]),
        'WinHttpOpenRequest': (ptr, [ptr, text, text, text, text, ptr, dword]),
        'WinHttpSetOption': (wintypes.BOOL, [ptr, dword, ptr, dword]),
        'WinHttpSetTimeouts': (wintypes.BOOL, [ptr] + [ctypes.c_int] * 4),
        'WinHttpSetStatusCallback': (ptr, [ptr, ptr, dword, ctypes.c_size_t]),
        'WinHttpSendRequest': (
            wintypes.BOOL,
            [ptr, text, dword, ptr, dword, dword, ctypes.c_size_t],
        ),
        'WinHttpReceiveResponse': (wintypes.BOOL, [ptr, ptr]),
        'WinHttpQueryHeaders': (wintypes.BOOL, [ptr, dword, text, ptr, ctypes.POINTER(dword), ptr]),
        'WinHttpReadData': (wintypes.BOOL, [ptr, ptr, dword, ctypes.POINTER(dword)]),
        'WinHttpCloseHandle': (wintypes.BOOL, [ptr]),
    }
    for name, (result, args) in signatures.items():
        function = getattr(api, name)
        function.restype, function.argtypes = result, args
    return api


class WinHTTPResponse:
    """One synchronous request, on the download thread, with deterministic cleanup."""

    def __init__(self, req, timeout, deadline):
        self.api = _system_winhttp()
        self.handles = []
        self.secure_failure_flags = 0
        self.url, self.deadline, self.timeout = req.full_url, deadline, timeout
        parsed = urlsplit(self.url)
        if parsed.scheme != 'https' or parsed.username or parsed.password or parsed.fragment:
            raise ValueError('Windows 下载通道只允许经过验证的 HTTPS 地址')
        try:
            # Automatic system/user proxy configuration; never auto-send credentials.
            session = self._handle(self.api.WinHttpOpen('R0Browser-Manager/1', 4, None, None, 0))
            self._timeouts(session)
            self._option(session, 84, 0x800)  # SECURE_PROTOCOLS: TLS 1.2, no legacy SSL/TLS.
            connection = self._handle(
                self.api.WinHttpConnect(session, parsed.hostname, parsed.port or 443, 0)
            )
            target = parsed.path or '/'
            if parsed.query:
                target += '?' + parsed.query
            self.handle = self._handle(
                self.api.WinHttpOpenRequest(connection, 'GET', target, None, None, None, 0x00800000)
            )  # SECURE
            self._option(self.handle, 63, 1 | 2 | 4)  # Disable cookies, redirects, automatic auth.
            self._option(self.handle, 77, 2)  # AUTOLOGON_POLICY_HIGH
            # Error 12175 covers both certificate errors and TLS channel failures.
            # Capture the actual flags instead of falsely calling every one a bad cert.
            callback_type = ctypes.WINFUNCTYPE(
                None,
                ctypes.c_void_p,
                ctypes.c_size_t,
                wintypes.DWORD,
                ctypes.c_void_p,
                wintypes.DWORD,
            )

            def secure_status(_handle, _context, status, info, size):
                if status == 0x10000 and info and size >= ctypes.sizeof(wintypes.DWORD):
                    self.secure_failure_flags |= ctypes.cast(
                        info, ctypes.POINTER(wintypes.DWORD)
                    ).contents.value

            self.status_callback = callback_type(secure_status)
            previous = self.api.WinHttpSetStatusCallback(
                self.handle, self.status_callback, 0x10000, 0
            )
            if previous == ctypes.c_void_p(-1).value:
                self._check(False)
            # Deliberately never set SECURITY_FLAGS to ignore certificate errors.
            headers = ''.join(f'{key}: {value}\r\n' for key, value in req.header_items())
            self._timeouts(self.handle)
            self._check(
                self.api.WinHttpSendRequest(self.handle, headers, len(headers), None, 0, 0, 1)
            )
            self._timeouts(self.handle)
            self._check(self.api.WinHttpReceiveResponse(self.handle, None))
            self._read_headers()
        except BaseException:
            self.close()
            raise

    def _check(self, value, *, reading=False):
        if not value:
            code = ctypes.get_last_error()
            # Certificate bits always win, even if the channel bit is also set.
            if code in (12037, 12038, 12044, 12045, 12057, 12169, 12170, 12179) or (
                code == 12175 and self.secure_failure_flags & 0x7F
            ):
                raise ssl.SSLCertVerificationError(f'Windows HTTPS 安全校验失败 (WinHTTP {code})')
            # Schannel can return 12175 without a SECURE_FAILURE callback when a
            # TLS record fails during body reads *after* the verified handshake.
            # Reconnect with verification intact; do not classify this as a bad CA.
            if code == 12157 or (
                code == 12175
                and (
                    self.secure_failure_flags == 0x80000000
                    or (reading and self.secure_failure_flags == 0)
                )
            ):
                raise ssl.SSLError(
                    f'Windows TLS 传输中断 (WinHTTP {code}, flags={self.secure_failure_flags:#x})'
                )
            if code == 12175:
                raise ValueError(
                    f'Windows HTTPS 安全连接失败 (WinHTTP {code}, flags={self.secure_failure_flags:#x})'
                )
            raise ctypes.WinError(code)
        return value

    def _handle(self, value):
        self.handles.append(self._check(value))
        return value

    def _option(self, handle, option, value):
        number = wintypes.DWORD(value)
        self._check(
            self.api.WinHttpSetOption(handle, option, ctypes.byref(number), ctypes.sizeof(number))
        )

    def _timeouts(self, handle):
        milliseconds = max(1, int(remaining_seconds(self.deadline, self.timeout) * 1000))
        self._check(
            self.api.WinHttpSetTimeouts(
                handle, milliseconds, milliseconds, milliseconds, milliseconds
            )
        )

    def _read_headers(self):
        length = wintypes.DWORD(0)
        self.api.WinHttpQueryHeaders(self.handle, 22, None, None, ctypes.byref(length), None)
        if ctypes.get_last_error() != 122 or not 2 <= length.value <= 65536:
            raise ValueError('Windows 下载响应头无效或过大')
        buffer = ctypes.create_unicode_buffer(length.value // 2)
        self._check(
            self.api.WinHttpQueryHeaders(self.handle, 22, None, buffer, ctypes.byref(length), None)
        )
        status, separator, fields = buffer.value.partition('\r\n')
        if not separator or not status.startswith('HTTP/'):
            raise ValueError('Windows 下载 HTTP 状态无效')
        self.status = int(status.split()[1])
        self.headers = Parser().parsestr(fields)

    def getcode(self):
        return self.status

    def geturl(self):
        return self.url

    def read(self, size):
        self._timeouts(self.handle)
        # Small native reads keep progress/deadline checks responsive.
        buffer = ctypes.create_string_buffer(min(size, 64 * 1024))
        count = wintypes.DWORD(0)
        self._check(
            self.api.WinHttpReadData(self.handle, buffer, len(buffer), ctypes.byref(count)),
            reading=True,
        )
        remaining_seconds(self.deadline)
        return buffer.raw[: count.value]

    def close(self):
        while self.handles:
            self.api.WinHttpCloseHandle(self.handles.pop())

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


class PythonResponse:
    def __init__(self, raw, deadline, timeout):
        self.raw, self.deadline, self.timeout = raw, deadline, timeout
        self.headers = raw.headers

    def getcode(self):
        return self.raw.getcode()

    def geturl(self):
        return self.raw.geturl()

    def read(self, size):
        timeout = remaining_seconds(self.deadline, self.timeout)
        # HTTPResponse.read1 returns after one buffered/socket read, rather than
        # indefinitely waiting to fill a 1 MiB read on a slow trickling stream.
        stream = getattr(self.raw, 'fp', None)
        sock = getattr(getattr(stream, 'raw', None), '_sock', None)
        if sock is not None:
            sock.settimeout(timeout)
        data = self.raw.read1(size)
        remaining_seconds(self.deadline)
        return data

    def close(self):
        self.raw.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def _open_python(req, timeout, deadline):
    # Default HTTPSHandler retains hostname and CA verification.
    opener = request.build_opener(_NoRedirect())
    try:
        raw = opener.open(req, timeout=remaining_seconds(deadline, timeout))
    except error.HTTPError as exc:
        raw = exc
    return PythonResponse(raw, deadline, timeout)


def open_download_response(req, timeout, *, deadline, trusted, transport):
    """Check every hop *before* connecting; obtain a fresh API redirect per attempt."""
    url = req.full_url
    for hop in range(6):
        remaining_seconds(deadline)
        if any(ord(char) <= 32 or ord(char) == 127 for char in url) or not trusted(url):
            raise ValueError('内核下载发生了不受信任的重定向')
        current = request.Request(url, headers=dict(req.header_items()))
        response = (
            WinHTTPResponse(current, timeout, deadline)
            if transport == 'winhttp'
            else _open_python(current, timeout, deadline)
        )
        try:
            status = response.getcode()
            if status in (301, 302, 303, 307, 308):
                location = response.headers.get('Location')
                if not location or hop == 5:
                    raise ValueError('内核下载重定向无效或次数过多')
                url = urljoin(url, location)
            elif status >= 400:
                raise error.HTTPError(
                    url, status, 'kernel download HTTP error', response.headers, None
                )
            else:
                return response
        except BaseException:
            response.close()
            raise
        response.close()
    raise ValueError('内核下载重定向次数过多')
