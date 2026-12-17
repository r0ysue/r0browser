import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from cloud import CloudAccount


class CloudAnalyticsTest(unittest.TestCase):
    def account(self, folder):
        account = CloudAccount(Path(folder), lambda value, decrypt=False: value, online_only=True)
        account.http = Mock(return_value={'ok': True})
        return account

    def test_first_start_is_reported_once_and_persisted(self):
        with tempfile.TemporaryDirectory() as folder:
            account = self.account(folder)

            account.analytics('MANAGER_START', '1.2.3')
            first = account.http.call_args.args[1]
            self.assertEqual('MANAGER_FIRST_START', first['event_type'])
            self.assertEqual('1.2.3', first['client_version'])
            self.assertTrue(first['installation_id'])

            account.analytics('MANAGER_START', '1.2.3')
            second = account.http.call_args.args[1]
            self.assertEqual('MANAGER_START', second['event_type'])
            saved = json.loads(account.path.read_text(encoding='utf-8'))
            self.assertIn('analytics_first_start_at', saved)

    def test_failed_first_start_is_retried(self):
        with tempfile.TemporaryDirectory() as folder:
            account = self.account(folder)
            account.http.side_effect = ValueError('offline')

            with self.assertRaises(ValueError):
                account.analytics('MANAGER_START', '1.2.3')

            saved = json.loads(account.path.read_text(encoding='utf-8'))
            self.assertNotIn('analytics_first_start_at', saved)


if __name__ == '__main__':
    unittest.main()
