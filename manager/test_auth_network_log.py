from datetime import datetime, timezone
from http.client import IncompleteRead
from io import BytesIO
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from uuid import uuid4

from auth_network_log import AuthNetworkLog


CN_ORIGIN = 'https://api.r0browser.com'
LOCAL = 'http://127.0.0.1:8088'
CLIENT_VERSION = '0.1.3'
UPLOAD_PATH = '/api/v1/public/diagnostics/auth-network'


class DiagnosticReply(BytesIO):
    def __init__(self, request, *, report_id=None, url=None):
        payload = json.loads(request.data)
        super().__init__(json.dumps({
            'ok': True,
            'report_id': report_id or payload['report_id'],
        }).encode())
        self.url = url or request.full_url
        self.status = 200

    def geturl(self):
        return self.url


class AuthNetworkUploadTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.data_dir = Path(directory.name)
        self.log = AuthNetworkLog(self.data_dir)

    def record(self, *, origin=CN_ORIGIN, mode='cn', operation='login', failure=None):
        with self.log.capture(operation):
            self.log.record(
                'auth/' + operation, origin, mode, 'POST', monotonic(),
                'request' if failure else 'response_body',
                None if failure else 200, 'network_error' if failure else 'success', failure,
            )

    @patch('auth_network_log.open_request')
    def test_offline_retry_survives_restart_and_does_not_duplicate_after_ack(self, urlopen):
        self.record(failure=URLError(socket.gaierror(-2, 'private proxy address')))
        urlopen.side_effect = URLError('offline')
        self.assertFalse(self.log.upload_once('cn', CN_ORIGIN, CLIENT_VERSION))
        first = json.loads(urlopen.call_args.args[0].data)
        self.assertTrue(self.log.path.is_file())

        self.log = AuthNetworkLog(self.data_dir)
        self.record(operation='register')
        urlopen.side_effect = lambda request, timeout: DiagnosticReply(request)
        self.assertTrue(self.log.upload_once('cn', CN_ORIGIN, CLIENT_VERSION))
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, CN_ORIGIN + UPLOAD_PATH)
        self.assertEqual(request.get_method(), 'POST')
        self.assertFalse(request.has_header('Authorization'))
        self.assertEqual(json.loads(request.data), first)
        self.assertEqual(first['records'][0]['outcome'], 'dns')
        self.assertEqual(first['records'][0]['errno'], -2)
        self.assertNotIn(b'private proxy address', request.data)
        self.assertNotIn('private proxy address', self.log.path.read_text(encoding='utf-8'))

        self.assertTrue(self.log.upload_once('cn', CN_ORIGIN, CLIENT_VERSION))
        second = json.loads(urlopen.call_args.args[0].data)
        self.assertNotEqual(first['report_id'], second['report_id'])
        self.assertEqual([record['operation'] for record in second['records']], ['register'])
        restored = AuthNetworkLog(self.data_dir)
        self.assertIsNone(restored.upload_once('cn', CN_ORIGIN, CLIENT_VERSION))
        self.assertEqual(urlopen.call_count, 3)

    @patch('auth_network_log.open_request')
    def test_keeps_pending_batch_until_correct_origin_acknowledges_report(self, urlopen):
        self.record()
        urlopen.side_effect = HTTPError(CN_ORIGIN + UPLOAD_PATH, 404, 'missing', {}, BytesIO())
        self.assertFalse(self.log.upload_once('cn', CN_ORIGIN, CLIENT_VERSION))
        first = json.loads(urlopen.call_args.args[0].data)

        urlopen.side_effect = lambda request, timeout: DiagnosticReply(request, report_id=str(uuid4()))
        self.assertFalse(self.log.upload_once('cn', CN_ORIGIN, CLIENT_VERSION))
        urlopen.side_effect = lambda request, timeout: DiagnosticReply(request, url='https://other.invalid')
        self.assertFalse(self.log.upload_once('cn', CN_ORIGIN, CLIENT_VERSION))
        urlopen.side_effect = lambda request, timeout: DiagnosticReply(request)
        with patch.object(DiagnosticReply, 'read', side_effect=IncompleteRead(b'{"ok":', 30)):
            self.assertFalse(self.log.upload_once('cn', CN_ORIGIN, CLIENT_VERSION))
        self.assertTrue(self.log.upload_once('cn', CN_ORIGIN, CLIENT_VERSION))
        self.assertEqual(
            [json.loads(call.args[0].data) for call in urlopen.call_args_list], [first] * 5,
        )

    @patch('auth_network_log.open_request')
    def test_never_sends_local_records_to_cn_server(self, urlopen):
        self.record(origin=LOCAL, mode='local')
        self.assertIsNone(self.log.upload_once('cn', CN_ORIGIN, CLIENT_VERSION))
        urlopen.assert_not_called()

        self.record(operation='register')
        urlopen.side_effect = lambda request, timeout: DiagnosticReply(request)
        for mode, origin in (('cn', CN_ORIGIN), ('local', LOCAL)):
            with self.subTest(mode=mode):
                self.assertTrue(self.log.upload_once(mode, origin, CLIENT_VERSION))
                request = urlopen.call_args.args[0]
                self.assertEqual(request.full_url, origin + UPLOAD_PATH)
                self.assertEqual([row['mode'] for row in json.loads(request.data)['records']], [mode])

    @patch('auth_network_log.open_request')
    def test_old_pending_batch_keeps_id_and_uses_cn(self, urlopen):
        self.record(mode='online')
        old = self.log._read()
        old['records'][0]['mode'] = 'online'
        report = str(uuid4())
        old['batches']['online'] = {
            'record_ids': [old['records'][0]['record_id']],
            'body': {'report_id': report, 'records': [{'mode': 'online'}]},
        }
        self.log._write(old)
        urlopen.side_effect = lambda request, timeout: DiagnosticReply(request)
        self.assertTrue(self.log.upload_once('cn', CN_ORIGIN, CLIENT_VERSION))
        sent = json.loads(urlopen.call_args.args[0].data)
        self.assertEqual(sent['report_id'], report)
        self.assertEqual(sent['records'], [{'mode': 'cn'}])
        self.assertIsNone(self.log.upload_once('cn', CN_ORIGIN, CLIENT_VERSION))

    @patch('auth_network_log.open_request')
    def test_loads_legacy_records_and_sends_only_allowed_fields(self, urlopen):
        self.log.path.parent.mkdir()
        self.log.path.write_text(json.dumps([{
            'time': datetime.now(timezone.utc).isoformat(),
            'attempt_id': uuid4().hex,
            'operation': 'login',
            'mode': 'cn',
            'origin': 'https://private:proxy@example.invalid',
            'method': 'POST',
            'path': '/api/v1/auth/login',
            'phase': 'request',
            'elapsed_ms': 10,
            'http_status': None,
            'outcome': 'timeout',
            'email': 'secret@example.invalid',
            'password': 'private password',
            'response': {'token': 'private token'},
        }]), encoding='utf-8')

        urlopen.side_effect = lambda request, timeout: DiagnosticReply(request)
        self.assertTrue(self.log.upload_once('cn', CN_ORIGIN, CLIENT_VERSION))
        payload = urlopen.call_args.args[0].data
        self.assertEqual(json.loads(payload)['records'][0]['outcome'], 'timeout')
        for secret in (b'private', b'example.invalid', b'password', b'token'):
            self.assertNotIn(secret, payload)
        self.assertIsNone(self.log.upload_once('cn', CN_ORIGIN, CLIENT_VERSION))

    @patch('auth_network_log.open_request')
    def test_drains_records_in_bounded_batches(self, urlopen):
        for _ in range(12):
            self.record()
        urlopen.side_effect = lambda request, timeout: DiagnosticReply(request)
        self.assertTrue(self.log.upload_once('cn', CN_ORIGIN, CLIENT_VERSION))
        self.assertTrue(self.log.upload_once('cn', CN_ORIGIN, CLIENT_VERSION))
        self.assertIsNone(self.log.upload_once('cn', CN_ORIGIN, CLIENT_VERSION))
        self.assertEqual([
            len(json.loads(call.args[0].data)['records']) for call in urlopen.call_args_list
        ], [10, 2])


if __name__ == '__main__':
    unittest.main()
