"""China CDN selection through the same account code used by Manager and CLI."""

from email.message import Message
from io import BytesIO
import json
import os
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import cloud
import cn_transport as cn


def response(value, status=200):
    res = BytesIO(json.dumps(value).encode())
    res.status = status
    res.headers = Message()
    res.headers['Content-Type'] = 'application/json'
    return res


class ChinaTransportTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, {'R0_REGION': '', 'R0_CLOUD_API': ''}))
        self.enterContext(patch('cloud.can_switch_region', return_value=True))
        self.account = cloud.CloudAccount(self.root, lambda value, decrypt=False: value)
        self.account.set_mode('cn')
        self.network = self.enterContext(patch('cn_transport._network', return_value=1))
        self.race = self.enterContext(patch('cn_transport._race', return_value=cn.OVERSEAS))
        self.send = self.enterContext(patch('cloud.open_request', side_effect=lambda *a, **k: response({})))

    def urls(self):
        return [call.args[0].full_url for call in self.send.call_args_list]

    def test_manager_and_cli_share_one_selection_but_keep_canonical_region(self):
        self.account.http('auth/login', {'password': 'private'})
        self.account.cli_key = 'test'
        self.account.cli_authorize(inspect=True)
        self.account.http('client/launch-check', {}, 'access')
        self.account.http('me/api-keys/default/reveal', {}, 'access')
        self.race.assert_called_once_with()
        self.assertEqual(self.urls(), [cn.OVERSEAS + '/api/v1/' + path for path in (
            'auth/login', 'auth/cli/key-status', 'client/launch-check', 'me/api-keys/default/reveal'
        )])
        self.assertEqual(self.account.mode_info()['origin'], cn.MAINLAND)
        self.assertEqual(json.loads((self.root / 'cloud-mode.json').read_text()), {'mode': 'cn'})
        self.assertEqual(self.account.service_dir, self.root)

    def test_region_switch_and_unrelated_paths(self):
        for path in ['me/payments/options', 'me/expansions', 'public/releases', 'public/plans',
                     'client/diagnostics/uploads', 'auth/register-code']:
            self.account.http(path)
            self.assertEqual(self.urls()[-1], cn.MAINLAND + '/api/v1/' + path)
        for mode in ('global', 'local'):
            self.account.set_mode(mode)
            self.account.http('auth/cli/key-exchange', {})
            self.assertEqual(self.urls()[-1], self.account.origins[mode] + '/api/v1/auth/cli/key-exchange')
        self.race.assert_not_called()

    def test_public_plans_follow_site_and_keep_the_client_identity(self):
        self.account.public_plans()
        self.account.set_mode('global')
        self.account.public_plans()
        self.assertEqual(self.urls(), [
            cn.MAINLAND + '/api/v1/public/plans',
            'https://api.r0browser.dev/api/v1/public/global-passes',
        ])
        for call in self.send.call_args_list:
            self.assertEqual(call.args[0].get_header('User-agent'), 'R0Browser-Manager/1')
        self.account.http('public/registration-trial', user_agent='r0browser-library')
        self.assertEqual(self.send.call_args.args[0].get_header('User-agent'), 'r0browser-library')
        self.race.assert_not_called()

    def test_changed_network_and_expired_cache_reprobe(self):
        self.account.http('me')
        self.network.return_value = 2
        self.race.return_value = cn.MAINLAND
        self.account.http('me')
        self.account._cn_transport.refresh_at = 0
        self.race.return_value = None
        self.account.http('me')
        self.assertEqual(self.race.call_count, 3)
        self.assertEqual(self.urls(), [base + '/api/v1/me' for base in (
            cn.OVERSEAS, cn.MAINLAND, cn.MAINLAND,
        )])

    def test_timeout_switches_once_reusing_exact_query_and_keeps_winner(self):
        self.send.side_effect = [URLError(TimeoutError()), response({'valid': True}), response({})]
        value = self.account.http('client/api-key-leases/validate', {'api_key': 'example'})
        self.assertEqual(value, {'valid': True})
        first, second = [call.args[0] for call in self.send.call_args_list]
        self.assertEqual(first.data, second.data)
        self.assertEqual(second.full_url, first.full_url.replace(cn.OVERSEAS, cn.MAINLAND))
        self.account.http('me')
        self.assertEqual(self.urls()[-1], cn.MAINLAND + '/api/v1/me')
        self.race.assert_called_once()

    def test_no_replay_of_writes_or_denials(self):
        self.send.side_effect = TimeoutError()
        with self.assertRaises(cloud.CloudUnreachable):
            self.account.http('auth/cli/key-exchange', {'api_key': 'example'})
        self.send.assert_called_once()
        for status in (302, 401, 403, 429):
            self.send.side_effect = HTTPError('url', status, '', {}, BytesIO(b'{}'))
            with self.assertRaises(ValueError) as exc:
                self.account.http('me')
            self.assertEqual(exc.exception.status, status)
        self.send.side_effect = URLError(ssl.SSLCertVerificationError())
        with self.assertRaises(cloud.CloudUnreachable):
            self.account.http('me')
        self.assertEqual(self.urls()[1:], [cn.MAINLAND + '/api/v1/me'] * 5)

    def test_gateway_errors_are_bounded(self):
        self.send.side_effect = [HTTPError('url', status, '', {}, BytesIO(b'{}')) for status in (503, 408)]
        with self.assertRaises(cloud.CloudUnreachable):
            self.account.http('me')
        self.assertEqual(self.urls(), [cn.OVERSEAS + '/api/v1/me', cn.MAINLAND + '/api/v1/me'])

    def test_retry_after_and_profile_allowlist(self):
        self.send.side_effect = HTTPError('url', 503, '', {'Retry-After': '15'}, BytesIO(b'{}'))
        with self.assertRaises(cloud.CloudUnreachable):
            self.account.http('me')
        self.send.assert_called_once()
        self.send.side_effect = lambda *a, **k: response({})
        prefix = 'client/profiles/00000000-1111-2222-3333-444444444444/'
        for action in ('confirm', 'cancel', 'unrelated'):
            self.account.http(prefix + action, {})
            origin = cn.MAINLAND if action == 'unrelated' else cn.OVERSEAS
            self.assertEqual(self.urls()[-1], origin + '/api/v1/' + prefix + action)


class ProbeTests(unittest.TestCase):
    @patch('cn_transport.open_request')
    def test_only_valid_uncredentialed_ready_response(self, send):
        good = {'status': 'ready', 'checks': {'signing': 'ok', 'database': 'ok'}}
        send.side_effect = [response(good), response(good, 503), response({'status': 'ready'}),
                            response({'status': 'ready', 'checks': {'database': 'error', 'signing': 'ok'}}),
                            response(dict(good, padding='x' * 4096)), URLError('offline')]
        self.assertTrue(cn._ready(cn.OVERSEAS))
        req = send.call_args.args[0]
        self.assertEqual(req.full_url, cn.OVERSEAS + '/api/v1/public/ready')
        self.assertEqual(req.get_method(), 'GET')
        self.assertIsNone(req.data)
        self.assertEqual(req.headers, {'Accept': 'application/json'})
        for _ in range(5):
            self.assertFalse(cn._ready(cn.MAINLAND))

    def test_slow_probe_does_not_block_or_override_winner(self):
        started, release, done = threading.Event(), threading.Event(), threading.Event()

        def ready(origin):
            if origin == cn.OVERSEAS:
                return started.wait(1)
            started.set()
            release.wait(3)
            done.set()
            return True

        with patch.object(cn, '_ready', ready):
            try:
                self.assertEqual(cn._race(), cn.OVERSEAS)
                self.assertFalse(done.is_set())
            finally:
                release.set()
                self.assertTrue(done.wait(1))
        with patch.object(cn, '_ready', return_value=False):
            self.assertIsNone(cn._race())
