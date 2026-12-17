"""Regression tests for installing or updating a kernel before launch."""

import json
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

from manager.test_environment_start import load_function


VERSION = '154.0.8033.0'
RELEASE = {'id': 'test-asset', 'version': VERSION, 'filename': 'chrome.7z'}
OFFER = {
    'kernel_update': {
        'asset_id': RELEASE['id'],
        'version': VERSION,
        'filename': RELEASE['filename'],
    }
}


class OptionalKernelLaunchTests(unittest.TestCase):
    def setUp(self):
        self.profile = {
            'status': 'stopped',
            'config': json.dumps({'name': 'Test', 'kernel_version': VERSION}),
        }
        self.pending = {}
        self.cloud = Mock(lock=threading.RLock())
        self.kernels = Mock()
        self.kernels.has_version.return_value = True
        self.kernels.release_to_install.return_value = RELEASE
        self.kernels.pending_repair.return_value = RELEASE
        self.kernels.start_download.return_value = {
            'asset_id': RELEASE['id'],
            'id': 'job-1',
            'status': 'queued',
        }
        self.kernels.resolve.return_value = {'executable': 'chrome.exe'}
        self.database = MagicMock()
        self.database.__enter__.return_value = self.database
        self.database.execute.return_value.rowcount = 1
        self.spawn = Mock(return_value=SimpleNamespace(pid=123))
        namespace = {
            'row': lambda _pid: self.profile,
            'json': json,
            'ACTIVE': ('starting', 'running', 'stopping'),
            'PENDING_KERNEL_LAUNCHES': self.pending,
            'FALLBACK_KERNEL_VERSION': VERSION,
            'kernels': self.kernels,
            'cloud': self.cloud,
            'db': lambda: self.database,
            'LIFECYCLE_LOCK': threading.RLock(),
            'SHUTTING_DOWN': False,
            'rotate_worker_log': Mock(),
            'rotate_kernel_log': Mock(),
            'append_worker_diagnostic': Mock(),
            'log_worker_failure': Mock(),
            'normalize_fingerprint_config': Mock(),
            'normalize_api_key': lambda key: key,
            'refresh_proxy_geo': Mock(return_value=None),
            # The hop in front of the proxy is worked out at the start of an
            # environment. The test does not go out to the network, so the hop
            # is not looked for.
            'auto_preproxy': lambda pid, config, password='': (config, ''),
            'prepare_manager_ui_for_environment': Mock(),
            'background_kwargs': dict,
            'event': Mock(),
            'subprocess': SimpleNamespace(Popen=self.spawn),
            'threading': SimpleNamespace(Thread=Mock()),
            'os': os,
            'sys': sys,
            'time': time,
            'DATA': Path('.'),
            'ROOT': Path('.'),
            'FROZEN': True,
            'SERVER_PORT': 0,
            'MANAGER_VERSION': 'test',
            'API_KEY': 'test-key',
            'open': MagicMock(),
        }
        load_function('prepare_kernel_update', namespace)
        self.action = load_function('action', namespace)
        self.resume = load_function('resume_kernel_launch', namespace)

    def test_update_offer_does_not_start_or_consume_the_launch(self):
        self.assertEqual(self.action('env', 'start', {'check_kernel_update': True}), OFFER)
        self.cloud.check_launch.assert_called_once_with()
        self.cloud.instance.assert_not_called()
        self.kernels.pending_repair.assert_called_once_with(VERSION, refresh=False)
        self.kernels.start_download.assert_not_called()
        self.kernels.resolve.assert_not_called()
        self.spawn.assert_not_called()

    def test_continue_clears_pending_start_and_uses_the_installed_version(self):
        self.pending['env'] = 'job-1'
        self.assertEqual(self.action('env', 'start', {}), {'ok': True})
        self.assertEqual(self.pending, {})
        self.kernels.resolve.assert_called_once_with(VERSION)
        self.kernels.pending_repair.assert_not_called()
        self.kernels.start_download.assert_not_called()
        self.cloud.instance.assert_called_once_with('env', 'launch')
        self.spawn.assert_called_once()

    def test_changed_asset_requires_fresh_confirmation(self):
        self.assertEqual(
            self.action('env', 'start', {'kernel_update_asset_id': 'superseded-asset'}), OFFER
        )
        self.kernels.pending_repair.assert_called_once_with(VERSION, refresh=True)
        self.kernels.start_download.assert_not_called()
        self.cloud.instance.assert_not_called()

    def test_confirming_an_already_installed_asset_starts_without_another_download(self):
        self.kernels.pending_repair.return_value = None
        self.kernels.state.return_value = {
            'installed': [{'version': VERSION, 'available': True, 'asset_id': RELEASE['id']}],
            'current_version': VERSION,
        }
        self.assertEqual(
            self.action('env', 'start', {'kernel_update_asset_id': RELEASE['id']}), {'ok': True}
        )
        self.kernels.start_download.assert_not_called()
        self.kernels.resolve.assert_called_once_with(VERSION)
        self.cloud.check_launch.assert_called_once_with()
        self.spawn.assert_called_once()

    def test_explicit_update_resumes_only_after_its_job_succeeds(self):
        self.assertEqual(
            self.action('env', 'start', {'kernel_update_asset_id': RELEASE['id']}),
            {'kernel_update_started': True, 'kernel_job_id': 'job-1'},
        )
        self.kernels.start_download.assert_called_once_with(RELEASE['id'])
        self.cloud.instance.assert_not_called()
        self.kernels.job.return_value = {'status': 'downloading'}
        self.resume('job-1')
        self.spawn.assert_not_called()
        self.assertEqual(self.pending, {'env': 'job-1'})
        self.kernels.job.return_value = {'status': 'completed'}
        self.resume('job-1')
        self.assertEqual(self.pending, {})
        self.cloud.instance.assert_called_once_with('env', 'launch')
        self.spawn.assert_called_once()

    def test_update_finishing_before_its_job_is_returned_starts_immediately(self):
        self.kernels.start_download.return_value['status'] = 'completed'
        self.assertEqual(
            self.action('env', 'start', {'kernel_update_asset_id': RELEASE['id']}), {'ok': True}
        )
        self.assertEqual(self.pending, {})
        self.kernels.resolve.assert_called_once_with(VERSION)
        self.spawn.assert_called_once()

    def test_confirmed_update_waits_when_that_version_is_in_use(self):
        self.database.execute.return_value = [{'config': self.profile['config']}]
        with self.assertRaisesRegex(ValueError, '内核正在使用'):
            self.action('env', 'start', {'kernel_update_asset_id': RELEASE['id']})
        self.kernels.start_download.assert_not_called()
        self.assertEqual(self.pending, {})

    def test_failed_install_records_error_and_cannot_be_resumed_by_another_job(self):
        self.pending['env'] = 'job-1'
        self.kernels.job.return_value = {
            'status': 'failed', 'version': VERSION, 'error': '安装目录拒绝访问'
        }
        self.resume('job-2')
        self.assertEqual(self.pending, {'env': 'job-1'})
        self.resume('job-1')
        self.assertEqual(self.pending, {})
        self.database.execute.assert_called_with(
            "UPDATE profiles SET status='error',error=?,cdp='' WHERE id=?",
            (f'内核 {VERSION} 安装失败：安装目录拒绝访问', 'env'),
        )
        self.spawn.assert_not_called()

    def test_missing_kernel_offers_install_and_waits_for_explicit_consent(self):
        self.kernels.has_version.return_value = False
        self.assertEqual(
            self.action('env', 'start', {'check_kernel_update': True}),
            {'kernel_update': {**OFFER['kernel_update'], 'kind': 'install'}},
        )
        self.kernels.release_to_install.assert_called_once_with(VERSION)
        self.kernels.pending_repair.assert_not_called()
        self.kernels.start_download.assert_not_called()
        self.kernels.resolve.assert_not_called()
        self.spawn.assert_not_called()

    def test_confirmed_install_reuses_progress_then_launches_each_waiting_environment(self):
        self.kernels.has_version.return_value = False
        expected = {'kernel_update_started': True, 'kernel_job_id': 'job-1'}
        self.assertEqual(
            self.action('env', 'start', {'kernel_update_asset_id': RELEASE['id']}), expected
        )
        self.kernels.job.return_value = {'status': 'downloading'}
        self.assertEqual(self.action('env', 'start', {'check_kernel_update': True}), expected)
        self.kernels.start_download.assert_called_once_with(RELEASE['id'])
        self.assertEqual(
            self.action('other-env', 'start', {'kernel_update_asset_id': RELEASE['id']}), expected
        )
        self.assertEqual(self.pending, {'env': 'job-1', 'other-env': 'job-1'})
        self.spawn.assert_not_called()

        self.kernels.job.return_value = {'status': 'completed'}
        self.resume('job-1')
        self.assertEqual(self.pending, {})
        self.assertEqual(self.spawn.call_count, 2)
        self.assertEqual(self.kernels.resolve.call_count, 2)
