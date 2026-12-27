"""Offline tests for the unauthenticated desktop network check."""

import io
import json
import socket
import ssl
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import URLError

import network_check
from cloud import CloudAccount, CloudUnreachable


class NetworkCheckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.now = datetime.now(timezone.utc)
        self.expired = ssl.SSLCertVerificationError(1, 'private details')
        self.expired.verify_code = 10
        self.expired.verify_message = 'certificate has expired'

    def cert(self, name, days):
        return network_check.Certificate(
            name,
            'Fixture CA',
            '01',
            name,
            self.now - timedelta(days=30),
            self.now + timedelta(days=days),
        )

    def test_failed_handshake_keeps_actual_chain_and_does_not_send_http(self):
        leaf, ca, root = self.cert('leaf', 5), self.cert('issuer', -1), self.cert('root', 10)
        tls = Mock()
        tls.do_handshake.side_effect = self.expired
        tls._sslobj.get_verified_chain.return_value = [leaf, ca, root]
        tls._sslobj.get_unverified_chain.return_value = [leaf, ca, self.cert('unused', -2)]
        result = network_check.Check()
        result.begin('tls')
        with patch.object(network_check.Certificate, 'read', side_effect=lambda c: c):
            network_check.handshake(tls, result)
        tls.sendall.assert_not_called()
        self.assertFalse(result.verified)
        self.assertEqual(result.code, 10)
        self.assertIn('issuer', result.summary())
        self.assertNotIn('unused', result.summary())
        self.assertNotIn('private details', result.report())
        self.assertIn('校验链 #1  【已过期】  issuer', result.report())
        self.assertIn('对端 #2  【已过期】  unused', result.report())

    def test_only_latest_report_is_saved_and_read_only_folder_still_allows_copy(self):
        result = network_check.Check(verified=True, chain=[self.cert('site', 1)])
        with patch.object(network_check, 'check', return_value=result):
            first = network_check.manager_report(self.folder)
            result.verified = False
            result.code = 10
            result.chain = [self.cert('another site', -5)]
            latest = network_check.manager_report(self.folder)
            fallback = network_check.manager_report(Path(first['path']))
        self.assertEqual(first['path'], latest['path'])
        self.assertEqual(Path(latest['path']).read_text(encoding='utf-8-sig'), latest['report'])
        self.assertEqual(latest['chain'][0]['validity'], '已过期')
        self.assertNotIn(str(self.folder), latest['report'])
        self.assertEqual(fallback['path'], '')
        self.assertEqual(fallback['report'], latest['report'])

    def test_proxy_secrets_are_not_sent_or_logged(self):
        proxy = 'http://user:secret@internal.invalid:8123'
        with (
            patch.object(network_check.request, 'getproxies', return_value={'https': proxy}),
            patch.object(network_check.request, 'proxy_bypass', return_value=False),
            patch.object(network_check.http.client, 'HTTPConnection') as connection,
            patch.object(
                socket,
                'getaddrinfo',
                return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 8123))],
            ),
            patch.object(socket, 'socket'),
        ):
            connection.return_value._tunnel.side_effect = OSError(
                'Tunnel connection failed: 407 ' + proxy
            )
            result = network_check.check()
        connection.assert_called_once_with('internal.invalid', 8123, timeout=10)
        connection.return_value.set_tunnel.assert_called_once_with('api.r0browser.com', 443)
        self.assertIn('407', result.report())
        self.assertNotIn('secret', result.report())
        self.assertNotIn('internal.invalid', result.report())
        self.assertEqual(result.steps['tunnel']['state'], 'failed')
        self.assertNotIn('tls', result.steps)

    def test_dns_failure_skips_tcp_and_later_checks(self):
        with (
            patch.object(network_check.request, 'getproxies', return_value={}),
            patch.object(socket, 'getaddrinfo', side_effect=socket.gaierror()),
            patch.object(socket, 'socket') as sock,
        ):
            result = network_check.check()
        self.assertEqual(result.stage, 'dns')
        self.assertEqual(result.state(), 'failed')
        self.assertTrue(all(row['state'] == 'skipped' for row in list(result.rows())[2:]))
        sock.assert_not_called()

    def test_connection_failure_is_attributed_to_tcp(self):
        for exc, message in [
            (TimeoutError(), '网络连接超时'),
            (ConnectionRefusedError(), '连接被拒绝'),
            (ConnectionResetError(), '连接被中断'),
        ]:
            with (
                self.subTest(exc=exc),
                patch.object(network_check.request, 'getproxies', return_value={}),
                patch.object(
                    socket,
                    'getaddrinfo',
                    return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('192.0.2.1', 443))],
                ),
                patch.object(socket, 'socket') as sock,
            ):
                sock.return_value.connect.side_effect = exc
                result = network_check.check()
                self.assertEqual(result.stage, 'tcp')
                self.assertEqual(result.error, message)
                sock.return_value.close.assert_called_once()

    def api_result(self, code, body, skew=0):
        tls = Mock()
        date = format_datetime(self.now + timedelta(seconds=skew), usegmt=True)
        data = f'HTTP/1.1 {code} STATUS\r\nDate: {date}\r\nConnection: close\r\n\r\n{body}'
        tls.makefile.return_value = io.BytesIO(data.encode())
        result = network_check.Check(verified=True)
        network_check.check_api(tls, result)
        request = tls.sendall.call_args.args[0]
        self.assertTrue(request.startswith(b'GET /api/v1/public/ready HTTP/1.1'))
        self.assertNotIn(b'Authorization', request)
        return result

    def test_http_responses_and_clock_are_independent_of_tls(self):
        success = '{"status":"ready","checks":{"database":"ok","signing":"ok"}}'
        self.assertEqual(self.api_result(200, success).state(), 'ok')
        self.assertEqual(self.api_result(200, success, 900).state(), 'warning')
        for code, body, message in [
            (200, '<html>private</html>', '接口响应格式异常'),
            (302, 'private', 'HTTP 302'),
            (403, 'private', 'HTTP 403'),
            (429, 'private', 'HTTP 429'),
            (502, 'private', 'HTTP 502'),
            (503, '{"checks":{"database":"error"}}', '云端数据库未就绪'),
            (503, '{"checks":{"signing":"error"}}', '云端签名服务未就绪'),
        ]:
            with self.subTest(code=code, message=message):
                result = self.api_result(code, body)
                self.assertEqual(result.state(), 'failed')
                self.assertEqual(result.error, message)
                self.assertNotIn('private', result.report())

    def test_history_includes_only_recent_failure_and_skips_cleanup(self):
        log = self.folder / 'auth-network.json'
        row = {
            'operation': 'login',
            'mode': 'online',
            'path': '/api/v1/client/register',
            'time': self.now.isoformat(),
            'outcome': 'http_error',
            'http_status': 403,
            'email': 'private@example.invalid',
            'errno': 'private',
        }
        logout = dict(row, path='/api/v1/auth/logout', outcome='success')
        log.write_text(json.dumps({'records': [row, logout]}), encoding='utf-8')
        previous = network_check.recent_login_failure(self.folder, self.now)
        self.assertIn('client/register', previous)
        self.assertIn('403', previous)
        self.assertNotIn('private', previous)
        self.assertEqual(
            network_check.recent_login_failure(self.folder, self.now + timedelta(days=2)), ''
        )
        log.write_text(json.dumps([row, dict(row, outcome='success')]), encoding='utf-8')
        self.assertEqual(network_check.recent_login_failure(self.folder, self.now), '')

    def test_auth_error_includes_clock_hint_and_preserves_log_classification(self):
        account = CloudAccount(self.folder, lambda value: value, online_only=True)
        with (
            patch('cloud.open_request', side_effect=URLError(self.expired)) as send,
            account.auth_network_log.capture('login'),
            self.assertRaisesRegex(CloudUnreachable, '证书已过期'),
        ):
            account.login({'email': 'test@example.invalid', 'password': 'secret'})
        send.assert_called_once()
        log = json.loads(account.auth_network_log.path.read_text(encoding='utf-8'))
        self.assertEqual(log['records'][0]['outcome'], 'tls_certificate')
        self.assertEqual(log['records'][0]['verify_code'], 10)
        self.assertNotIn('secret', str(log))

    def test_endpoint_accepts_only_local_ui_with_no_parameters(self):
        with patch.dict('os.environ', {'CLEARCOTE_MANAGER_DATA': str(self.folder)}):
            import server

        handler = object.__new__(server.Handler)
        handler.server = Mock(server_port=19740)
        handler.path = '/api/cloud/network-check'

        def post(body, origin='http://127.0.0.1:19740'):
            data = json.dumps(body).encode()
            handler.headers = {
                'Host': '127.0.0.1:19740',
                'Origin': origin,
                'Content-Type': 'application/json',
                'Content-Length': str(len(data)),
            }
            handler.rfile = io.BytesIO(data)
            handler.reply = Mock()
            handler.do_POST()
            return handler.reply.call_args.args

        with (
            patch.object(server, 'network_report', return_value={'verified': True}) as report,
            patch.object(server.cloud, 'mode', 'local'),
            patch.object(server, 'SHUTTING_DOWN', False),
        ):
            self.assertEqual(post({})[1], 400)
            server.cloud.mode = 'online'
            self.assertEqual(post({}, 'https://other.invalid')[1], 403)
            self.assertEqual(post({'target': 'other.invalid'})[1], 400)
            report.assert_not_called()
            self.assertEqual(post({})[0], {'verified': True})
            report.assert_called_once_with(server.DATA / 'logs')
