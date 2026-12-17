"""The browser level DevTools channel must never attach to a page target."""

import base64
import hashlib
import json
import os
import socket
import struct
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from manager import cdp_channel
from manager.cdp_channel import BrowserChannel, DevToolsChannelError

WS_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'


def _accept_websocket(conn):
    """Complete the server side of the WebSocket handshake."""
    buffer = bytearray()
    while b'\r\n\r\n' not in buffer:
        chunk = conn.recv(4096)
        if not chunk:
            raise RuntimeError('client closed the handshake')
        buffer.extend(chunk)
    head, _, rest = buffer.partition(b'\r\n\r\n')
    key = ''
    for line in head.split(b'\r\n'):
        if line.lower().startswith(b'sec-websocket-key:'):
            key = line.split(b':', 1)[1].strip().decode()
    accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
    conn.sendall(
        (
            'HTTP/1.1 101 Switching Protocols\r\n'
            'Upgrade: websocket\r\n'
            'Connection: Upgrade\r\n'
            f'Sec-WebSocket-Accept: {accept}\r\n\r\n'
        ).encode()
    )
    return bytearray(rest)


def _read_frame(conn, buffer):
    def need(count):
        while len(buffer) < count:
            chunk = conn.recv(65536)
            if not chunk:
                raise RuntimeError('client closed the frame')
            buffer.extend(chunk)

    need(2)
    first, second = buffer[0], buffer[1]
    length = second & 0x7F
    offset = 2
    if length == 126:
        need(4)
        length = struct.unpack('>H', buffer[2:4])[0]
        offset = 4
    elif length == 127:
        need(10)
        length = struct.unpack('>Q', buffer[2:10])[0]
        offset = 10
    masked = second & 0x80
    mask = b''
    if masked:
        need(offset + 4)
        mask = bytes(buffer[offset:offset + 4])
        offset += 4
    need(offset + length)
    payload = bytes(buffer[offset:offset + length])
    del buffer[:offset + length]
    if masked:
        payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
    return first & 0x0F, payload, buffer


class VersionServer:
    """A tiny HTTP server that answers the DevTools version document."""

    def __init__(self, payload):
        self.payload = payload
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                body = json.dumps(outer.payload).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class WebSocketServer:
    """A tiny WebSocket server that records the commands it receives."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.messages = []
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        conn, _ = self.sock.accept()
        try:
            buffer = _accept_websocket(conn)
            while True:
                opcode, payload, buffer = _read_frame(conn, buffer)
                if opcode == 8:
                    return
                if opcode == 1:
                    self.messages.append(json.loads(payload.decode('utf-8')))
        except Exception:
            return
        finally:
            conn.close()

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class BrowserEndpointTests(unittest.TestCase):
    def test_the_browser_endpoint_comes_from_the_version_document(self):
        server = VersionServer(
            {'webSocketDebuggerUrl': 'ws://127.0.0.1:1234/devtools/browser/abc'}
        )
        try:
            channel = BrowserChannel(server.port)
            self.assertEqual(
                channel.browser_endpoint(), 'ws://127.0.0.1:1234/devtools/browser/abc'
            )
        finally:
            server.close()

    def test_a_missing_browser_endpoint_is_refused(self):
        server = VersionServer({})
        try:
            with self.assertRaises(DevToolsChannelError):
                BrowserChannel(server.port).browser_endpoint()
        finally:
            server.close()

    def test_an_unreachable_kernel_is_refused(self):
        with self.assertRaises(DevToolsChannelError):
            BrowserChannel(1, timeout=0.5).browser_endpoint()

    def test_a_command_without_a_connection_is_refused(self):
        with self.assertRaises(DevToolsChannelError):
            BrowserChannel(1).send('Browser.close')


class BrowserCommandTests(unittest.TestCase):
    def test_close_browser_sends_the_browser_close_command(self):
        server = WebSocketServer()
        version = VersionServer(
            {'webSocketDebuggerUrl': f'ws://127.0.0.1:{server.port}/devtools/browser/abc'}
        )
        try:
            channel = BrowserChannel(version.port)
            channel.connect()
            self.assertTrue(channel.close_browser())
            channel.close()
            server.thread.join(timeout=5)
            self.assertEqual(len(server.messages), 1)
            self.assertEqual(server.messages[0]['method'], 'Browser.close')
            self.assertEqual(server.messages[0]['id'], 1)
        finally:
            version.close()
            server.close()

    def test_the_channel_reports_a_refused_upgrade(self):
        # A plain HTTP server answers the handshake with a normal response.
        version = VersionServer({})
        version.payload = {
            'webSocketDebuggerUrl': f'ws://127.0.0.1:{version.port}/devtools/browser/abc'
        }
        try:
            with self.assertRaises(DevToolsChannelError):
                BrowserChannel(version.port).connect()
        finally:
            version.close()


class FrameTests(unittest.TestCase):
    def test_a_long_frame_uses_the_wide_length_header(self):
        channel = BrowserChannel(1)
        payload = b'x' * 70000
        frame = channel._frame(payload)
        self.assertEqual(frame[1] & 0x7F, 127)
        self.assertEqual(struct.unpack('>Q', frame[2:10])[0], len(payload))

    def test_a_short_frame_uses_the_byte_length_header(self):
        channel = BrowserChannel(1)
        frame = channel._frame(b'hello')
        self.assertEqual(frame[1] & 0x7F, 5)


if __name__ == '__main__':
    unittest.main()
