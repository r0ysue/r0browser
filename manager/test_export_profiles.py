"""Tests for the export of the environment configurations.

The manager service writes the export file, because the web view of the
macOS client cannot save a download that the page starts. The file has to
hold the same fields the manager shows, and it must not carry the password
of the proxy nor the cookies of the environment.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

MANAGER_DIRECTORY = Path(__file__).resolve().parent
if str(MANAGER_DIRECTORY) not in sys.path:
    sys.path.insert(0, str(MANAGER_DIRECTORY))

# The service keeps its data in the user directory, so the test gets its own.
_DATA_DIRECTORY = tempfile.mkdtemp(prefix='r0browser-export-test-')
os.environ['CLEARCOTE_MANAGER_DATA'] = _DATA_DIRECTORY

import platform_compat  # noqa: E402
import server  # noqa: E402

platform_compat.DATA = Path(_DATA_DIRECTORY)
platform_compat.DATA_OVERRIDE = _DATA_DIRECTORY
server.DATA = Path(_DATA_DIRECTORY)
server.DB = Path(_DATA_DIRECTORY) / 'manager.sqlite3'


class KernelStub:
    """The kernel manager is not started inside a test."""

    def current_version(self):
        return '154.0.8033.0'


server.kernels = KernelStub()
server.init()


class ExportTestCase(unittest.TestCase):
    """A test that writes its export into a folder of its own."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix='r0browser-export-folder-'))
        self._folder = server.export_folder
        server.export_folder = lambda: self.folder
        with server.db() as c:
            c.execute('DELETE FROM profiles')

    def tearDown(self):
        server.export_folder = self._folder

    def add_profile(self, pid, **overrides):
        config = {
            'name': f'环境-{pid}',
            'group': '未分组',
            'tags': '',
            'note': '',
            'fingerprint': pid,
            'fingerprint_template_id': '00000000-0000-0000-0000-000000000030',
            'fingerprint_generation_mode': 'stable',
            'platform': 'macos',
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN,zh,en-US,en',
            'url': 'https://www.browserscan.net/',
            'cdp_anti_detection': True,
            'proxy_server': 'socks5://127.0.0.1:1080',
            'proxy_username': 'user',
            'proxy_secret': 'secret',
            'cookie_text': '[{"name":"session","value":"abc"}]',
            'geo': {'latitude': 31.2, 'longitude': 121.5, 'timezone': 'Asia/Shanghai'},
        }
        config.update(overrides)
        with server.db() as c:
            c.execute(
                'INSERT INTO profiles(id,config,created) VALUES(?,?,?)',
                (pid, json.dumps(config), 1.0),
            )
        return config


class ExportFolderTest(unittest.TestCase):
    def test_the_downloads_folder_is_used_when_it_can_be_written(self):
        folder = server.export_folder()
        self.assertTrue(folder.is_dir())

    def test_a_file_of_an_earlier_export_is_not_overwritten(self):
        folder = Path(tempfile.mkdtemp(prefix='r0browser-export-name-'))
        first = server.export_file(folder)
        first.write_text('[]', encoding='utf-8')
        second = server.export_file(folder)
        self.assertNotEqual(first, second)
        self.assertEqual('r0browser-environments-2.json', second.name)


class ExportProfilesTest(ExportTestCase):
    def test_the_export_holds_the_fields_the_manager_shows(self):
        self.add_profile('a')
        answer = server.export_profiles()
        self.assertTrue(answer['ok'])
        self.assertEqual(1, answer['count'])
        items = json.loads(Path(answer['path']).read_text(encoding='utf-8'))
        self.assertEqual(1, len(items))
        item = items[0]
        self.assertEqual('环境-a', item['name'])
        self.assertEqual('macos', item['platform'])
        self.assertEqual('Asia/Shanghai', item['timezone'])
        self.assertEqual('socks5://127.0.0.1:1080', item['proxy_server'])
        self.assertEqual('user', item['proxy_username'])
        self.assertEqual('00000000-0000-0000-0000-000000000030',
                         item['fingerprint_template_id'])
        self.assertEqual(31.2, item['geo']['latitude'])

    def test_the_export_carries_neither_the_password_nor_the_cookies(self):
        self.add_profile('a')
        answer = server.export_profiles()
        raw = Path(answer['path']).read_text(encoding='utf-8')
        self.assertNotIn('secret', raw)
        self.assertNotIn('cookie_text', raw)
        self.assertNotIn('session', raw)

    def test_only_the_given_environments_are_exported(self):
        self.add_profile('a')
        self.add_profile('b')
        answer = server.export_profiles(['b'])
        items = json.loads(Path(answer['path']).read_text(encoding='utf-8'))
        self.assertEqual(1, len(items))
        self.assertEqual('环境-b', items[0]['name'])

    def test_every_environment_is_exported_without_a_filter(self):
        self.add_profile('a')
        self.add_profile('b')
        answer = server.export_profiles()
        items = json.loads(Path(answer['path']).read_text(encoding='utf-8'))
        self.assertEqual(2, len(items))

    def test_the_file_is_a_json_array_the_import_accepts(self):
        self.add_profile('a')
        answer = server.export_profiles()
        items = json.loads(Path(answer['path']).read_text(encoding='utf-8'))
        self.assertIsInstance(items, list)
        # The import posts every item to the same endpoint the manager uses,
        # so the export has to pass the same validation.
        for item in items:
            validated = server.validate(item)
            self.assertEqual('环境-a', validated['name'])


if __name__ == '__main__':
    unittest.main()
