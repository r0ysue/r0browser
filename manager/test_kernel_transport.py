import ctypes
from ctypes import wintypes
from email.message import Message
import io
import ssl
import time
import unittest
from unittest.mock import patch, Mock
from urllib import error, request

from manager import kernel_transport as transport


class RedirectTests(unittest.TestCase):
    def response(self, status, location=None):
        response = Mock()
        response.getcode.return_value = status
        response.headers = {'Location': location} if location else {}
        return response

    def open(self, method='python'):
        return transport.open_download_response(
            request.Request('https://api.example/download', headers={'Range': 'bytes=1-2'}),
            60,
            deadline=time.monotonic() + 60,
            transport=method,
            trusted=lambda url: (
                url in ('https://api.example/download', 'https://cdn.example/asset?token=secret')
            ),
        )

    def test_only_verified_redirects_are_connected_and_range_is_preserved(self):
        for method, name in (('python', '_open_python'), ('winhttp', 'WinHTTPResponse')):
            first, final = (
                self.response(302, 'https://cdn.example/asset?token=secret'),
                self.response(206),
            )
            with (
                self.subTest(method=method),
                patch.object(transport, name, side_effect=[first, final]) as opener,
            ):
                self.assertIs(self.open(method), final)
                self.assertEqual(opener.call_count, 2)
                self.assertEqual(opener.call_args.args[0].get_header('Range'), 'bytes=1-2')
                first.close.assert_called_once()
                final.close.assert_not_called()

    def test_reject_redirect_before_contacting_untrusted_host(self):
        for target in (
            'http://api.example/download',
            'https://evil.example/asset',
            'https://cdn.example/asset?token=secret\r\nx: bad',
        ):
            response = self.response(302, target)
            with (
                self.subTest(target=target),
                patch.object(transport, '_open_python', return_value=response) as opener,
            ):
                with self.assertRaises(ValueError):
                    self.open()
                self.assertEqual(opener.call_count, 1)
                response.close.assert_called_once()

    def test_redirect_loop_closes_every_response(self):
        responses = [self.response(302, 'https://api.example/download') for _ in range(6)]
        with patch.object(transport, '_open_python', side_effect=responses) as opener:
            with self.assertRaises(ValueError):
                self.open()
        self.assertEqual(opener.call_count, 6)
        for response in responses:
            response.close.assert_called_once()

    def test_http_error_closes_response(self):
        response = self.response(503)
        with patch.object(transport, '_open_python', return_value=response):
            with self.assertRaises(error.HTTPError) as caught:
                self.open()
        self.assertEqual(caught.exception.code, 503)
        response.close.assert_called_once()

    def test_python_uses_single_read_and_rechecks_deadline(self):
        raw = Mock()
        raw.read1.return_value = b'abc'
        response = transport.PythonResponse(raw, time.monotonic() + 30, 60)
        self.assertEqual(response.read(1024), b'abc')
        raw.read.assert_not_called()
        raw.read1.assert_called_once_with(1024)
        raw.fp.raw._sock.settimeout.assert_called_once()

    def test_python_default_handler_verifies_certificates(self):
        opener = request.build_opener(transport._NoRedirect())
        https = next(
            handler for handler in opener.handlers if isinstance(handler, request.HTTPSHandler)
        )
        # None means the stdlib's verified HTTPSConnection default context.
        self.assertIsNone(https._context)
        context = ssl._create_default_https_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertIsNone(
            transport._NoRedirect().redirect_request(
                None, None, 302, '', {}, 'https://evil.example'
            )
        )


class FakeWinHTTP:
    def __init__(self):
        self.options, self.closed, self.timeouts = [], [], []
        self.body = io.BytesIO(b'abcdef')
        self.send_error = None
        self.secure_flags = 0x8
        self.header = 'HTTP/1.1 206 Partial Content\r\nContent-Range: bytes 0-5/6\r\nContent-Length: 6\r\n\r\n'

    def WinHttpOpen(self, *args):
        return 101

    def WinHttpConnect(self, *args):
        return 102

    def WinHttpOpenRequest(self, *args):
        return 103

    def WinHttpSetTimeouts(self, handle, *values):
        self.timeouts.append(values)
        return True

    def WinHttpSetOption(self, handle, key, pointer, size):
        self.options.append(
            (handle, key, ctypes.cast(pointer, ctypes.POINTER(wintypes.DWORD)).contents.value)
        )
        return True

    def WinHttpSetStatusCallback(self, handle, callback, flags, context):
        self.callback = callback
        return None

    def WinHttpSendRequest(self, *args):
        if self.send_error:
            if self.send_error == 12175:
                flags = wintypes.DWORD(self.secure_flags)
                self.callback(103, 0, 0x10000, ctypes.byref(flags), ctypes.sizeof(flags))
            ctypes.set_last_error(self.send_error)
            return False
        return True

    def WinHttpReceiveResponse(self, *args):
        return True

    def WinHttpQueryHeaders(self, handle, flag, name, buffer, size, index):
        if buffer is None:
            ctypes.cast(size, ctypes.POINTER(wintypes.DWORD)).contents.value = (
                len(self.header) + 1
            ) * 2
            ctypes.set_last_error(122)
            return False
        buffer.value = self.header
        return True

    def WinHttpReadData(self, handle, buffer, size, count):
        data = self.body.read(size)
        ctypes.memmove(buffer, data, len(data))
        ctypes.cast(count, ctypes.POINTER(wintypes.DWORD)).contents.value = len(data)
        return True

    def WinHttpCloseHandle(self, handle):
        self.closed.append(handle)
        return True


@unittest.skipUnless(hasattr(ctypes, 'WinDLL'), 'Windows native ABI')
class WinHTTPTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeWinHTTP()
        self.patch = patch.object(transport, '_system_winhttp', return_value=self.api)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def open(self):
        return transport.WinHTTPResponse(
            request.Request('https://cdn.example/asset?token=secret'), 60, time.monotonic() + 10
        )

    def test_native_tls_options_timeout_headers_read_and_cleanup(self):
        with self.open() as response:
            self.assertEqual(response.getcode(), 206)
            self.assertEqual(response.headers['Content-Range'], 'bytes 0-5/6')
            self.assertEqual(response.read(3), b'abc')
            self.assertEqual(response.read(3), b'def')
        self.assertEqual(self.api.closed, [103, 102, 101])
        self.assertIn((101, 84, 0x800), self.api.options)  # TLS 1.2
        self.assertIn((103, 63, 7), self.api.options)  # no redirect/auth/cookie
        self.assertNotIn(
            31, [option[1] for option in self.api.options]
        )  # never SECURITY_FLAGS bypass
        self.assertTrue(all(0 < value <= 10000 for values in self.api.timeouts for value in values))

    def test_certificate_failure_closes_all_handles(self):
        self.api.send_error = 12175
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.open()
        self.assertEqual(self.api.closed, [103, 102, 101])

    def test_network_failure_closes_all_handles(self):
        self.api.send_error = 12002
        with self.assertRaises(OSError):
            self.open()
        self.assertEqual(self.api.closed, [103, 102, 101])

    def test_channel_error_is_retryable_but_certificate_bits_take_priority(self):
        self.api.send_error = 12175
        self.api.secure_flags = 0x80000000
        with self.assertRaises(ssl.SSLError) as caught:
            self.open()
        self.assertNotIsInstance(caught.exception, ssl.SSLCertVerificationError)
        self.api.secure_flags |= 0x8
        with self.assertRaises(ssl.SSLCertVerificationError):
            self.open()

    def test_unknown_security_failure_is_terminal(self):
        self.api.send_error, self.api.secure_flags = 12175, 0
        with self.assertRaises(ValueError):
            self.open()

    def test_body_tls_record_failure_retries_without_ignoring_certificates(self):
        with self.open() as response:

            def read_error(*args):
                ctypes.set_last_error(12175)
                return False

            self.api.WinHttpReadData = read_error
            with self.assertRaises(ssl.SSLError) as caught:
                response.read(1)
            self.assertNotIsInstance(caught.exception, ssl.SSLCertVerificationError)
            response.secure_failure_flags = 8
            with self.assertRaises(ssl.SSLCertVerificationError):
                response.read(1)

    def test_read_timeout_closes_all_handles(self):
        with self.assertRaises(transport.DownloadDeadlineExceeded):
            with self.open() as response:
                response.deadline = time.monotonic() - 1
                response.read(1)
        self.assertEqual(self.api.closed, [103, 102, 101])


if __name__ == '__main__':
    unittest.main()
