"""A browser level DevTools channel for the graceful kernel shutdown.

Attaching a DevTools client to a page target keeps the ``Runtime`` domain
enabled on that page. Chromium then formats ``console.table`` output inside
the renderer, and fingerprint probes compare that cost with the cost of
``console.log`` to decide that the developer tools are open. A browser level
connection offers the same ``Browser.close`` command without turning the page
into a DevTools target, so the page keeps the timing of an ordinary browser.

The channel is a small WebSocket client written for this one command. The
manager ships without a WebSocket dependency, and the browser endpoint is
always a local, loopback address that the manager itself opened.
"""

from __future__ import annotations

import base64
import json
import os
import socket
import struct
import threading
from urllib import request as urlrequest

DEFAULT_TIMEOUT = 10.0


class DevToolsChannelError(RuntimeError):
    """The browser level DevTools channel could not be used."""


class BrowserChannel:
    """One browser level DevTools session of a running kernel."""

    def __init__(self, port, host='127.0.0.1', timeout=DEFAULT_TIMEOUT):
        self.port = int(port)
        self.host = host
        self.timeout = float(timeout)
        self._socket = None
        self._buffer = b''
        self._next_id = 1
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._reader = None
        self._crashed = []

    # ------------------------------------------------------------------ #
    # endpoint
    # ------------------------------------------------------------------ #
    def browser_endpoint(self):
        """Return the browser level DevTools endpoint of the running kernel."""
        url = f'http://{self.host}:{self.port}/json/version'
        try:
            with urlrequest.urlopen(url, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode('utf-8'))
        except Exception as exc:
            raise DevToolsChannelError(f'无法读取内核调试端点: {exc}') from exc
        endpoint = str(payload.get('webSocketDebuggerUrl') or '').strip()
        if not endpoint:
            raise DevToolsChannelError('内核没有提供浏览器级调试端点')
        return endpoint

    # ------------------------------------------------------------------ #
    # websocket
    # ------------------------------------------------------------------ #
    def connect(self):
        """Open the browser level WebSocket session."""
        endpoint = self.browser_endpoint()
        if not endpoint.startswith('ws://'):
            raise DevToolsChannelError('浏览器级调试端点格式无效')
        rest = endpoint[len('ws://'):]
        hostport, _, path = rest.partition('/')
        host, _, port = hostport.partition(':')
        try:
            sock = socket.create_connection(
                (host or self.host, int(port or 80)), timeout=self.timeout
            )
        except OSError as exc:
            raise DevToolsChannelError(f'无法连接浏览器级调试端点: {exc}') from exc
        key = base64.b64encode(os.urandom(16)).decode('ascii')
        handshake = (
            f'GET /{path} HTTP/1.1\r\n'
            f'Host: {hostport}\r\n'
            'Upgrade: websocket\r\n'
            'Connection: Upgrade\r\n'
            f'Sec-WebSocket-Key: {key}\r\n'
            'Sec-WebSocket-Version: 13\r\n\r\n'
        )
        try:
            sock.sendall(handshake.encode('ascii'))
            self._buffer = b''
            while b'\r\n\r\n' not in self._buffer:
                chunk = sock.recv(4096)
                if not chunk:
                    raise DevToolsChannelError('浏览器级调试端点提前关闭')
                self._buffer += chunk
            head, _, self._buffer = self._buffer.partition(b'\r\n\r\n')
            if b'101' not in head.split(b'\r\n')[0]:
                raise DevToolsChannelError('浏览器级调试端点拒绝 WebSocket 升级')
        except DevToolsChannelError:
            sock.close()
            raise
        except OSError as exc:
            sock.close()
            raise DevToolsChannelError(f'浏览器级调试握手失败: {exc}') from exc
        sock.settimeout(1.0)
        self._socket = sock
        self._reader = threading.Thread(target=self._read_events, daemon=True)
        self._reader.start()
        return self

    def send(self, method, params=None):
        """Send one DevTools command over the browser level session."""
        with self._lock:
            if self._socket is None:
                raise DevToolsChannelError('浏览器级调试通道尚未连接')
            message_id = self._next_id
            self._next_id += 1
            payload = {'id': message_id, 'method': method}
            if params is not None:
                payload['params'] = params
            try:
                self._socket.sendall(self._frame(json.dumps(payload).encode('utf-8')))
            except OSError as exc:
                raise DevToolsChannelError(f'浏览器级调试命令发送失败: {exc}') from exc
            return message_id

    def close_browser(self):
        """Ask the kernel to shut down gracefully so the profile is flushed."""
        try:
            self.send('Browser.close')
        except DevToolsChannelError:
            return False
        return True

    @property
    def crashed_targets(self):
        """The renderer targets that reported a crash on this session."""
        with self._lock:
            return list(self._crashed)

    def close(self):
        """Close the WebSocket session."""
        self._stop.set()
        sock, self._socket = self._socket, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def __enter__(self):
        return self.connect()

    def __exit__(self, *_):
        self.close()

    # ------------------------------------------------------------------ #
    # events
    # ------------------------------------------------------------------ #
    def _read_events(self):
        """Drain the session and remember the renderer crashes it reports."""
        while not self._stop.is_set():
            sock = self._socket
            if sock is None:
                return
            try:
                opcode, payload = self._read_frame(sock)
            except (OSError, DevToolsChannelError):
                return
            except ValueError:
                continue
            if opcode != 1:
                continue
            try:
                message = json.loads(payload.decode('utf-8'))
            except (ValueError, UnicodeDecodeError):
                continue
            if message.get('method') == 'Inspector.targetCrashed':
                with self._lock:
                    self._crashed.append(message.get('params', {}).get('targetId', ''))

    def _read_frame(self, sock):
        def need(count):
            while len(self._buffer) < count:
                chunk = sock.recv(65536)
                if not chunk:
                    raise DevToolsChannelError('浏览器级调试会话已关闭')
                self._buffer += chunk

        need(2)
        first, second = self._buffer[0], self._buffer[1]
        opcode = first & 0x0F
        masked = second & 0x80
        length = second & 0x7F
        offset = 2
        if length == 126:
            need(4)
            length = struct.unpack('>H', self._buffer[2:4])[0]
            offset = 4
        elif length == 127:
            need(10)
            length = struct.unpack('>Q', self._buffer[2:10])[0]
            offset = 10
        if masked:
            need(offset + 4)
            mask = self._buffer[offset:offset + 4]
            offset += 4
        need(offset + length)
        payload = self._buffer[offset:offset + length]
        self._buffer = self._buffer[offset + length:]
        if masked:
            payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        return opcode, payload

    # ------------------------------------------------------------------ #
    # framing
    # ------------------------------------------------------------------ #
    def _frame(self, data):
        header = bytearray([0x81])
        mask = os.urandom(4)
        length = len(data)
        if length < 126:
            header.append(0x80 | length)
        elif length < (1 << 16):
            header.append(0x80 | 126)
            header += struct.pack('>H', length)
        else:
            header.append(0x80 | 127)
            header += struct.pack('>Q', length)
        header += mask
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(data))
        return bytes(header) + masked
