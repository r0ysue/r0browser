"""The local UI only receives metadata until the user reveals a known default key."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call

from cloud import CloudAccount


class AccountKeyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cloud = CloudAccount(Path(folder.name), lambda value: value, online_only=True)
        self.cloud.authenticated = Mock()
        self.item = {'id': 'first', 'status': 'ACTIVE', 'can_reveal': True}

    def test_metadata_is_allowlisted(self):
        self.cloud.authenticated.side_effect = [
            {'id': 'owner', 'entitlement': {'active': True}},
            {'item': {**self.item, 'api_key': 'private', 'secret_encrypted': 'private'}},
        ]
        result = self.cloud.default_key_info()
        self.assertEqual(result['user_id'], 'owner')
        self.assertNotIn('private', str(result))
        self.assertEqual(
            self.cloud.authenticated.call_args_list, [call('me'), call('me/api-keys/default')]
        )

    def test_only_current_revealable_key_is_requested(self):
        for item in (None, dict(self.item, id='different'), dict(self.item, can_reveal=False)):
            with self.subTest(item=item):
                self.cloud.authenticated.reset_mock()
                self.cloud.authenticated.return_value = {'item': item}
                with self.assertRaises(ValueError):
                    self.cloud.reveal_account_key('first')
                self.cloud.authenticated.assert_called_once_with('me/api-keys/default')

    def test_rotation_during_reveal_does_not_display_a_different_key(self):
        self.cloud.authenticated.side_effect = [
            {'item': self.item},
            {'id': 'replacement', 'api_key': 'private'},
        ]
        with self.assertRaises(ValueError):
            self.cloud.reveal_account_key('first')

    def test_reveal_uses_signed_in_user_and_returns_only_the_selected_key(self):
        self.cloud.authenticated.side_effect = [
            {'item': self.item},
            {'id': 'first', 'api_key': 'sample', 'other': 'private'},
        ]
        result = self.cloud.reveal_account_key('first')
        self.assertEqual(result, {'id': 'first', 'api_key': 'sample'})
        self.cloud.authenticated.assert_called_with('me/api-keys/default/reveal', {})
