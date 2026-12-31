"""Tests for the entitlement cache, the offline fallback and the denial mapping."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cloud as cloud_module
from cloud import CloudAccount, CloudUnreachable, normalize_seats
from denial import CODES, MESSAGES, describe
from diagnostics import entitlement_report
from entitlement_cache import (
    FRESH_TTL_SECONDS,
    STALE_GRACE_SECONDS,
    EntitlementCache,
    key_digest,
)

# A fixture, not a credential. It only exists to prove that the cache never
# writes an API key to disk.
FIXTURE_API_KEY = 'R0AK-fixture-key-for-tests-only'

ALLOW = {
    'allowed': True,
    'entitlement': {
        'plan_name': '专业版',
        'active': True,
        'launch_enabled': True,
        'revoked': False,
        'used_instances': 2,
        'total_instances': 5,
        'base_instances': 3,
        'extra_instances': 2,
        'device_limit': 0,
    },
}


class CacheTestCase(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop('R0_API_KEY', None)
        os.environ['R0_CLOUD_REQUIRED'] = 'true'

    def account(self, folder):
        account = CloudAccount(Path(folder), lambda value, decrypt=False: value, online_only=True)
        account.ensure_device = Mock()
        account.authenticated = Mock(return_value=ALLOW)
        return account


class OfflineFallbackTests(CacheTestCase):
    def test_fresh_cache_is_used_when_the_cloud_is_unreachable(self):
        with tempfile.TemporaryDirectory() as folder:
            account = self.account(folder)
            account.check_launch()

            account.authenticated = Mock(side_effect=CloudUnreachable('无法连接云端服务'))
            result = account.check_launch()

            self.assertTrue(result['allowed'])
            self.assertTrue(result['cached'])
            self.assertFalse(result['stale'])
            self.assertLess(result['age_seconds'], FRESH_TTL_SECONDS)
            self.assertEqual(5, result['entitlement']['total_instances'])

    def test_stale_cache_within_the_grace_window_still_launches(self):
        with tempfile.TemporaryDirectory() as folder:
            account = self.account(folder)
            account.check_launch()
            cache = EntitlementCache(account.service_dir)
            cache.record_allow(
                account.entitlement_identity(),
                ALLOW['entitlement'],
                now=time.time() - FRESH_TTL_SECONDS - 60,
            )

            account.authenticated = Mock(side_effect=CloudUnreachable('无法连接云端服务'))
            result = account.check_launch()

            self.assertTrue(result['allowed'])
            self.assertTrue(result['stale'])
            self.assertGreater(result['age_seconds'], FRESH_TTL_SECONDS)
            self.assertLessEqual(result['age_seconds'], STALE_GRACE_SECONDS)

    def test_cache_older_than_the_grace_window_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            account = self.account(folder)
            cache = EntitlementCache(account.service_dir)
            cache.record_allow(
                account.entitlement_identity(),
                ALLOW['entitlement'],
                now=time.time() - STALE_GRACE_SECONDS - 60,
            )
            account.authenticated = Mock(side_effect=CloudUnreachable('无法连接云端服务'))

            with self.assertRaises(ValueError) as caught:
                account.check_launch()

            self.assertEqual('CACHE_EXPIRED', caught.exception.code)
            self.assertIn('24 小时', str(caught.exception))

    def test_no_cache_at_all_fails_closed_with_a_readable_error(self):
        with tempfile.TemporaryDirectory() as folder:
            account = self.account(folder)
            account.authenticated = Mock(side_effect=CloudUnreachable('无法连接云端服务'))

            with self.assertRaises(ValueError) as caught:
                account.check_launch()

            self.assertEqual('NO_CACHE', caught.exception.code)
            self.assertIn('联网', str(caught.exception))

    def test_a_refusal_is_never_bypassed_by_the_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            account = self.account(folder)
            account.check_launch()
            refusal = ValueError('当前套餐不可用，请先充值或续费')
            refusal.status = 403
            account.authenticated = Mock(side_effect=refusal)

            with self.assertRaises(ValueError) as caught:
                account.check_launch()
            self.assertEqual('ENTITLEMENT_UNAVAILABLE', caught.exception.code)

            # The refusal replaced the older allow, so the offline fallback
            # must refuse as well.
            account.authenticated = Mock(side_effect=CloudUnreachable('无法连接云端服务'))
            with self.assertRaises(ValueError) as offline:
                account.check_launch()
            self.assertEqual('ENTITLEMENT_UNAVAILABLE', offline.exception.code)
            self.assertTrue(offline.exception.cached)

    def test_a_cached_denial_stays_a_denial_at_any_age(self):
        with tempfile.TemporaryDirectory() as folder:
            cache = EntitlementCache(Path(folder))
            identity = 'installation:test'
            cache.record_denial(identity, '当前套餐不可用，请先充值或续费', 403)

            fresh = cache.evaluate(identity)
            self.assertEqual('denied', fresh['state'])
            self.assertFalse(fresh['usable'])

            old = cache.evaluate(identity, now=time.time() + STALE_GRACE_SECONDS * 10)
            self.assertEqual('denied', old['state'])
            self.assertFalse(old['usable'])

    def test_a_healthy_cloud_always_rechecks_and_rewrites_the_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            account = self.account(folder)
            account.check_launch()
            account.check_launch()

            self.assertEqual(2, account.authenticated.call_count)
            entry = EntitlementCache(account.service_dir).load(account.entitlement_identity())
            self.assertTrue(entry['allowed'])
            self.assertEqual(5, entry['entitlement']['total_instances'])

    def test_the_cache_file_never_holds_the_api_key(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.dict(os.environ, {'R0_API_KEY': FIXTURE_API_KEY}):
                account = self.account(folder)
                account.check_launch()
                identity = account.entitlement_identity()

            written = (account.service_dir / 'entitlement-cache.json').read_text(encoding='utf-8')
            self.assertNotIn(FIXTURE_API_KEY, written)
            self.assertIn(key_digest(identity), written)
            self.assertNotIn('access_token', written)

    def test_an_unexpected_credential_field_is_dropped(self):
        with tempfile.TemporaryDirectory() as folder:
            cache = EntitlementCache(Path(folder))
            cache.record_allow(
                'installation:test',
                {'plan_name': '专业版', 'api_key': FIXTURE_API_KEY, 'refresh_token': 'x'},
            )
            entry = cache.load('installation:test')

            self.assertEqual('专业版', entry['entitlement']['plan_name'])
            self.assertNotIn('api_key', entry['entitlement'])
            self.assertNotIn('refresh_token', entry['entitlement'])

    def test_a_broken_cache_file_is_treated_as_no_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            account = self.account(folder)
            account.service_dir.mkdir(parents=True, exist_ok=True)
            (account.service_dir / 'entitlement-cache.json').write_text('{not json', encoding='utf-8')
            account.authenticated = Mock(side_effect=CloudUnreachable('无法连接云端服务'))

            with self.assertRaises(ValueError) as caught:
                account.check_launch()
            self.assertEqual('NO_CACHE', caught.exception.code)

    def test_a_not_signed_in_account_never_uses_the_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            account = self.account(folder)
            account.check_launch()
            account.authenticated = Mock(side_effect=ValueError('请先在“云端账号”页登录'))

            with self.assertRaises(ValueError) as caught:
                account.check_launch()
            self.assertEqual('NOT_SIGNED_IN', caught.exception.code)
            self.assertFalse(getattr(caught.exception, 'cached', False))


class UnreachableClassificationTests(CacheTestCase):
    def test_a_network_failure_is_unreachable(self):
        with tempfile.TemporaryDirectory() as folder:
            account = self.account(folder)
            with patch.object(
                cloud_module, 'open_request', side_effect=cloud_module.error.URLError('down')
            ):
                with self.assertRaises(CloudUnreachable):
                    account.http('me')

    def test_a_server_error_is_unreachable_but_a_refusal_is_not(self):
        with tempfile.TemporaryDirectory() as folder:
            account = self.account(folder)
            server = cloud_module.error.HTTPError('url', 503, 'busy', None, None)
            with patch.object(cloud_module, 'open_request', side_effect=server):
                with self.assertRaises(CloudUnreachable) as unreachable:
                    account.http('me')
            self.assertEqual(503, unreachable.exception.status)

            refusal = cloud_module.error.HTTPError('url', 403, 'no', None, None)
            with patch.object(cloud_module, 'open_request', side_effect=refusal):
                with self.assertRaises(ValueError) as denied:
                    account.http('me')
            self.assertNotIsInstance(denied.exception, CloudUnreachable)
            self.assertEqual(403, denied.exception.status)


class DenialMappingTests(unittest.TestCase):
    def test_every_code_has_a_message(self):
        for code in CODES:
            self.assertIn(code, MESSAGES)
            self.assertTrue(MESSAGES[code])

    def test_the_service_sentences_map_to_stable_codes(self):
        cases = {
            '当前套餐不可用，请先充值或续费': 'ENTITLEMENT_UNAVAILABLE',
            '授权已到期或被撤销': 'ENTITLEMENT_INACTIVE',
            '请先登记设备': 'DEVICE_NOT_REGISTERED',
            '登录已失效': 'SESSION_EXPIRED',
            '设备额度不足': 'SEAT_LIMIT',
            '请先在“云端账号”页登录': 'NOT_SIGNED_IN',
            '当前账号没有可用的默认 API Key': 'API_KEY_INVALID',
        }
        for text, expected in cases.items():
            self.assertEqual(expected, describe(ValueError(text))[0], text)

    def test_an_entitlement_snapshot_refines_a_generic_refusal(self):
        refusal = ValueError('当前套餐不可用，请先充值或续费')
        refusal.status = 403
        self.assertEqual('ENTITLEMENT_REVOKED', describe(refusal, entitlement={'revoked': True})[0])
        self.assertEqual('ENTITLEMENT_EXPIRED', describe(refusal, entitlement={'active': False})[0])
        self.assertEqual(
            'LAUNCH_DISABLED', describe(refusal, entitlement={'launch_enabled': False})[0]
        )

    def test_a_seat_refusal_reports_the_seats_in_use(self):
        code, message = describe(
            ValueError('设备额度不足'),
            entitlement={'used_instances': 5, 'total_instances': 5},
        )
        self.assertEqual('SEAT_LIMIT', code)
        self.assertIn('已用 5 / 上限 5', message)

    def test_statuses_and_lease_answers_are_mapped(self):
        unauthorized = ValueError('x')
        unauthorized.status = 401
        self.assertEqual('SESSION_EXPIRED', describe(unauthorized)[0])
        limited = ValueError('x')
        limited.status = 429
        self.assertEqual('RATE_LIMITED', describe(limited)[0])
        broken = ValueError('x')
        broken.status = 500
        self.assertEqual('SERVER_ERROR', describe(broken)[0])
        self.assertEqual('LEASE_DENIED', describe({'valid': False})[0])
        self.assertEqual('LEASE_DENIED', describe({'accepted': False})[0])
        self.assertEqual('CLOUD_UNREACHABLE', describe(CloudUnreachable('down'))[0])

    def test_an_explicit_code_wins_and_an_unknown_failure_is_reported(self):
        self.assertEqual('NO_CACHE', describe({'code': 'NO_CACHE'})[0])
        code, message = describe(ValueError('something new'))
        self.assertEqual('UNKNOWN', code)
        self.assertIn('something new', message)


class SeatTests(CacheTestCase):
    def test_seats_report_used_against_the_cap(self):
        with tempfile.TemporaryDirectory() as folder:
            account = self.account(folder)
            account.authenticated = Mock(return_value=ALLOW['entitlement'])

            report = account.seats()

            self.assertTrue(report['available'])
            self.assertEqual('me/entitlement', report['source'])
            self.assertEqual(2, report['used'])
            self.assertEqual(5, report['limit'])
            self.assertEqual(3, report['remaining'])
            self.assertTrue(report['devices_unlimited'])
            account.authenticated.assert_called_once_with('me/entitlement')

    def test_seats_never_raise_and_explain_why(self):
        with tempfile.TemporaryDirectory() as folder:
            account = self.account(folder)
            account.authenticated = Mock(side_effect=CloudUnreachable('down'))

            report = account.seats()

            self.assertFalse(report['available'])
            self.assertEqual('none', report['source'])
            self.assertEqual('CLOUD_UNREACHABLE', report['code'])
            self.assertTrue(report['error'])

    def test_an_empty_answer_is_not_invented(self):
        report = normalize_seats(None)
        self.assertFalse(report['available'])
        self.assertIsNone(report['used'])
        self.assertIsNone(report['limit'])


class EntitlementReportTests(CacheTestCase):
    def test_the_report_surfaces_the_cache_and_the_seats(self):
        with tempfile.TemporaryDirectory() as folder:
            account = self.account(folder)
            account.check_launch()
            account.authenticated = Mock(return_value=ALLOW['entitlement'])

            report = entitlement_report(account, Path(folder))

            self.assertEqual('fresh', report['cache']['state'])
            self.assertTrue(report['cache']['usable'])
            self.assertEqual('专业版', report['cache']['entitlement']['plan_name'])
            self.assertEqual(2, report['seats']['used'])
            self.assertEqual(5, report['seats']['limit'])
            self.assertEqual('', report['denial']['code'])

    def test_the_report_reads_a_cached_denial_without_network(self):
        with tempfile.TemporaryDirectory() as folder:
            account = self.account(folder)
            refusal = ValueError('当前套餐不可用，请先充值或续费')
            refusal.status = 403
            account.authenticated = Mock(side_effect=refusal)
            with self.assertRaises(ValueError):
                account.check_launch()
            account.authenticated.reset_mock()

            report = entitlement_report(account, Path(folder), include_seats=False)

            self.assertEqual('denied', report['cache']['state'])
            self.assertFalse(report['cache']['usable'])
            self.assertEqual('ENTITLEMENT_UNAVAILABLE', report['denial']['code'])
            self.assertTrue(report['denial']['message'])
            self.assertIsNone(report['seats'])
            account.authenticated.assert_not_called()

    def test_the_report_never_raises_on_a_broken_cloud(self):
        with tempfile.TemporaryDirectory() as folder:
            broken = Mock()
            broken.entitlement_identity.side_effect = RuntimeError('no identity')
            broken.seats.side_effect = RuntimeError('no seats')

            report = entitlement_report(broken, Path(folder))

            self.assertEqual('missing', report['cache']['state'])
            self.assertFalse(report['seats']['available'])
            self.assertEqual('UNKNOWN', report['seats']['code'])

    def test_the_cache_file_is_valid_json_without_secrets(self):
        with tempfile.TemporaryDirectory() as folder:
            account = self.account(folder)
            account.check_launch()
            data = json.loads((account.service_dir / 'entitlement-cache.json').read_text(encoding='utf-8'))
            self.assertEqual(1, data['version'])
            for entry in data['entries'].values():
                self.assertNotIn('api_key', json.dumps(entry, ensure_ascii=False))


if __name__ == '__main__':
    unittest.main()
