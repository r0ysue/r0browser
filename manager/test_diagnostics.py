import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from diagnostics import (
    AUTOMATIC_SUMMARY_BYTES,
    FULL_BUNDLE_BYTES,
    automatic_payload,
    create_full_bundle,
    drain_queue_once,
    redact,
    report_failure,
)


class DiagnosticTests(unittest.TestCase):
    def test_redaction_removes_credentials_signed_queries_and_user_home(self):
        text = redact(
            'Bearer secret https://name:password@example.test/a?token=signed '
            r'C:\Users\alice\AppData\Roaming\r0browser'
        )
        self.assertNotIn('secret', text)
        self.assertNotIn('password', text)
        self.assertNotIn('signed', text)
        self.assertNotIn('alice', text)
        self.assertIn('<redacted>', text)
        self.assertIn('<user-home>', text)

    def test_automatic_payload_is_bounded_and_recursively_redacted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log = root / 'workers.log'
            log.write_text('Bearer hidden\n' + 'x' * 100000, encoding='utf-8')
            payload = automatic_payload(
                root,
                '0.1.2',
                'BROWSER',
                'waiting_for_cdp',
                ValueError('https://user:pass@example.test'),
                context={'nested': {'authorization': 'Bearer private'}},
                log_paths=(log,),
            )
            encoded = json.dumps(payload['summary'], ensure_ascii=False).encode('utf-8')
            self.assertLessEqual(len(encoded), AUTOMATIC_SUMMARY_BYTES)
            self.assertNotIn('hidden', encoded.decode())
            self.assertNotIn('private', encoded.decode())
            self.assertNotIn('pass@', encoded.decode())

    def test_full_bundle_contains_only_bounded_log_allowlist(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'logs').mkdir()
            (root / 'workers.log').write_text('worker failure', encoding='utf-8')
            (root / 'logs' / 'kernel-install.log').write_text('kernel failure', encoding='utf-8')
            (root / 'cookies.sqlite').write_bytes(b'secret browser data')
            path, included = create_full_bundle(root, '0.1.2', kernel_version='154.0.0.0')
            self.assertLessEqual(path.stat().st_size, FULL_BUNDLE_BYTES)
            with zipfile.ZipFile(path) as archive:
                names = set(archive.namelist())
                self.assertIn('manifest.json', names)
                self.assertIn('workers.log', names)
                self.assertIn('logs/kernel-install.log', names)
                self.assertNotIn('cookies.sqlite', names)
            self.assertEqual(2, len(included))

    def test_signed_out_client_does_not_submit(self):
        with tempfile.TemporaryDirectory() as directory:
            cloud = Mock()
            cloud.load.return_value = {}
            self.assertFalse(
                report_failure(
                    cloud,
                    directory,
                    '0.1.2',
                    'BROWSER',
                    'launch',
                    ValueError('signed out'),
                )
            )
            self.assertFalse((Path(directory) / 'logs' / 'diagnostic-upload-queue.jsonl').exists())
        cloud.diagnostic_automatic.assert_not_called()

    def test_failure_queue_is_uploaded_by_the_manager(self):
        with tempfile.TemporaryDirectory() as directory:
            cloud = Mock()
            cloud.load.return_value = {'tokens': {'access_token': 'encrypted elsewhere'}}
            with patch('diagnostics.time.monotonic', return_value=1.0):
                self.assertTrue(
                    report_failure(
                        cloud,
                        directory,
                        '0.1.2',
                        'KERNEL',
                        'extracting',
                        ValueError('archive failed uniquely'),
                    )
                )
            self.assertEqual(1, drain_queue_once(cloud, directory))
            payload = cloud.diagnostic_automatic.call_args.args[0]
            self.assertEqual('KERNEL', payload['source'])
            self.assertEqual('extracting', payload['stage'])
            self.assertFalse((Path(directory) / 'logs' / 'diagnostic-upload-queue.jsonl').exists())


if __name__ == '__main__':
    unittest.main()
