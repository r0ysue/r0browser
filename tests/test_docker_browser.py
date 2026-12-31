"""Configuration shared by the two browser image entry points."""

import os
from pathlib import Path
import runpy
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


runtime = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'docker' / 'browser_runtime.py'))


class DockerBrowserTests(unittest.TestCase):
    def options(self, *, key='test', account=None, fingerprint='', **env):
        with patch.dict(os.environ, env, clear=True):
            return runtime['browser_options'](api_key=key, account=account, fingerprint=fingerprint)

    def test_key_only_uses_a_verifiable_local_template(self):
        options = self.options()
        self.assertEqual(options['platform'], 'linux')
        self.assertEqual(options['timezone'], 'Asia/Shanghai')
        self.assertFalse(options['cdp_anti_detection'])
        self.assertTrue(options['headless'])

    def test_account_and_file_keep_their_own_defaults(self):
        account = object()
        signed_in = self.options(account=account)
        self.assertIs(signed_in['account'], account)
        self.assertIsNone(signed_in['platform'])
        self.assertIsNone(self.options(key='')['platform'])
        file = self.options(fingerprint='/config/profile.json')
        self.assertEqual(file['fingerprint'], '/config/profile.json')
        self.assertIsNone(file['platform'])
        self.assertEqual(file['timezone'], '')

    def test_explicit_settings_win(self):
        options = self.options(
            R0BROWSER_PLATFORM='windows',
            R0BROWSER_TIMEZONE='Europe/Paris',
            R0BROWSER_CDP_ANTI_DETECTION='1',
            R0BROWSER_ARGS='--disable-dev-shm-usage --disable-gpu',
        )
        self.assertEqual(options['platform'], 'windows')
        self.assertEqual(options['timezone'], 'Europe/Paris')
        self.assertTrue(options['cdp_anti_detection'])
        self.assertEqual(options['args'], ('--disable-dev-shm-usage', '--disable-gpu'))

    def test_shutdown_requests_browser_exit_before_sdk_cleanup(self):
        browser = Mock()
        browser.process.poll.return_value = None
        session = browser.browser.new_browser_cdp_session.return_value
        with patch.dict(sys.modules, {'playwright.sync_api': SimpleNamespace(Error=RuntimeError)}):
            runtime['close_browser'](browser)
        session.send.assert_called_once_with('Browser.close')
        browser.process.wait.assert_called_once_with(timeout=5)
        browser.close.assert_called_once_with()

    def test_shutdown_falls_back_to_sdk_after_disconnect_and_timeout(self):
        browser = Mock()
        browser.process.poll.return_value = None
        browser.browser.new_browser_cdp_session.side_effect = RuntimeError('disconnected')
        browser.process.wait.side_effect = subprocess.TimeoutExpired('chrome', 5)
        with patch.dict(sys.modules, {'playwright.sync_api': SimpleNamespace(Error=RuntimeError)}):
            with patch('builtins.print'):
                runtime['close_browser'](browser)
        browser.close.assert_called_once_with()
