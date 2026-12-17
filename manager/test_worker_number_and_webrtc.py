"""Tests for the number of the worker and for the choice of the user for WebRTC.

The number of the worker is the place of the environment in the list of the
machine, so the manager gives it and the user never fills it in. A machine
holds a limited number of environments, and the number of a deleted
environment is given to the next one. The user does choose what the browser
answers over WebRTC: the exit address of the proxy or no address at all.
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
_DATA_DIRECTORY = tempfile.mkdtemp(prefix='r0browser-worker-test-')
os.environ['CLEARCOTE_MANAGER_DATA'] = _DATA_DIRECTORY

import platform_compat  # noqa: E402
import server  # noqa: E402

platform_compat.DATA = Path(_DATA_DIRECTORY)
platform_compat.DATA_OVERRIDE = _DATA_DIRECTORY
server.DATA = Path(_DATA_DIRECTORY)
server.DB = Path(_DATA_DIRECTORY) / 'manager.sqlite3'

# The service creates its tables when it starts. The tables are created here
# as well, because the module that is imported last owns the database of the
# whole run.
server.init()


class KernelStub:
    """The kernel manager is not started inside a test."""

    def current_version(self):
        return '154.0.8033.0'

    def state(self, include_releases=False):
        return {
            'current_version': '154.0.8033.0',
            'installed': [
                {
                    'version': '154.0.8033.0',
                    'available': True,
                    'executable': 'chrome.exe',
                }
            ],
        }


# The modules that the kernel reads the fingerprint from.
CORE_MODULES = {
    'canvas_fp': {'enabled': True},
    'webgl_fp': {'enabled': True},
    'gpu_fp': {'enabled': True},
    'audio_fp': {'enabled': True},
    'useragent_fp': {'enabled': True},
    'screen_fp': {'enabled': True},
    'webgpu_fp': {'enabled': True},
}


class WorkerNumberAndWebrtcTest(unittest.TestCase):
    def setUp(self):
        self._kernels = server.kernels
        server.kernels = KernelStub()
        self.addCleanup(lambda: setattr(server, 'kernels', self._kernels))
        server.init()
        with server.db() as c:
            c.execute('DELETE FROM profiles')
            c.execute('DELETE FROM counters')

    def base_config(self, **extra):
        config = {
            'name': 'worker-number',
            'fingerprint': '0123456789abcdef0123456789abcdef',
            'fingerprint_config': dict(CORE_MODULES),
            'platform': 'windows',
            'timezone': 'Asia/Shanghai',
            'language': 'zh-CN,zh,en-US,en',
        }
        config.update(extra)
        return config

    def create(self, name):
        with MockReserve():
            return server.create_profile(self.base_config(name=name))

    def test_every_environment_gets_the_next_number(self):
        first = self.create('first')
        second = self.create('second')
        third = self.create('third')
        self.assertEqual(1, first['worker_id'])
        self.assertEqual(2, second['worker_id'])
        self.assertEqual(3, third['worker_id'])

    def test_the_number_of_a_deleted_environment_is_given_to_the_next_one(self):
        # The number is the place of the environment in the list of the
        # machine, so a number that was given up is used again.
        first = self.create('first')
        second = self.create('second')
        third = self.create('third')
        with server.db() as c:
            c.execute('DELETE FROM profiles WHERE id=?', (second['id'],))
        fourth = self.create('fourth')
        self.assertEqual(2, fourth['worker_id'])
        self.assertEqual(1, first['worker_id'])
        self.assertEqual(3, third['worker_id'])

    def test_the_numbers_of_an_older_version_are_made_into_a_list(self):
        # The environments of an older version carry the order in which they
        # were created. The list of the numbers is made once, so they start
        # with 1, 2, 3 ... and a new environment continues after them.
        with server.db() as c:
            c.execute('DELETE FROM counters')
            for number, created in ((10, 1.0), (11, 2.0), (12, 3.0)):
                config = self.base_config(name=f'old-{number}')
                config['worker_id'] = number
                c.execute(
                    'INSERT INTO profiles(id,config,created) VALUES(?,?,?)',
                    (f'old-{number}', json.dumps(config), created),
                )
        server.init()
        with server.db() as c:
            rows = c.execute('SELECT id,config FROM profiles ORDER BY created ASC').fetchall()
        numbers = {row['id']: json.loads(row['config'])['worker_id'] for row in rows}
        self.assertEqual({'old-10': 1, 'old-11': 2, 'old-12': 3}, numbers)
        # A new environment continues after the list.
        self.assertEqual(4, self.create('new-one')['worker_id'])

    def test_the_numbers_stay_with_their_environment(self):
        first = self.create('first')
        second = self.create('second')
        with server.db() as c:
            c.execute('DELETE FROM profiles WHERE id=?', (second['id'],))
        third = self.create('third')
        server.init()
        with server.db() as c:
            rows = c.execute('SELECT id,config FROM profiles ORDER BY created ASC').fetchall()
        numbers = {row['id']: json.loads(row['config'])['worker_id'] for row in rows}
        self.assertEqual({first['id']: 1, third['id']: 2}, numbers)

    def test_a_copy_gets_a_number_of_its_own(self):
        created = self.create('first')
        with MockReserve():
            server.action(created['id'], 'copy', {})
        with server.db() as c:
            rows = c.execute('SELECT config FROM profiles ORDER BY created').fetchall()
        numbers = [json.loads(row['config'])['worker_id'] for row in rows]
        self.assertEqual([1, 2], numbers)

    def test_the_machine_is_full_after_ninety_nine_environments(self):
        # The environments are written straight into the table, because the
        # test is about the limit and not about the speed of the creation.
        with server.db() as c:
            for number in range(1, server.ENVIRONMENT_LIMIT + 1):
                config = self.base_config(name=f'full-{number}')
                config['worker_id'] = number
                c.execute(
                    'INSERT INTO profiles(id,config,created) VALUES(?,?,?)',
                    (f'full-{number}', json.dumps(config), float(number)),
                )
        with self.assertRaises(ValueError) as caught:
            self.create('one-too-many')
        self.assertIn('环境已满', str(caught.exception))
        self.assertEqual('environments_full', getattr(caught.exception, 'code', ''))

    def test_a_deleted_environment_makes_room_again(self):
        with server.db() as c:
            for number in range(1, server.ENVIRONMENT_LIMIT + 1):
                config = self.base_config(name=f'full-{number}')
                config['worker_id'] = number
                c.execute(
                    'INSERT INTO profiles(id,config,created) VALUES(?,?,?)',
                    (f'full-{number}', json.dumps(config), float(number)),
                )
            c.execute('DELETE FROM profiles WHERE id=?', ('full-7',))
        created = self.create('after-a-deletion')
        self.assertEqual(7, created['worker_id'])

    def test_the_service_tells_the_client_how_many_environments_it_holds(self):
        self.assertEqual(99, server.ENVIRONMENT_LIMIT)
        self.assertEqual(99, server.listing()['max_environments'])

    def test_the_number_is_kept_when_the_environment_is_edited(self):
        created = self.create('first')
        with MockReserve():
            server.action(created['id'], 'edit', {'name': 'first-renamed'})
        with server.db() as c:
            row = c.execute(
                'SELECT config FROM profiles WHERE id=?', (created['id'],)
            ).fetchone()
        self.assertEqual(1, json.loads(row['config'])['worker_id'])

    def test_the_client_cannot_choose_the_number(self):
        with MockReserve():
            created = server.create_profile(self.base_config(name='chosen', worker_id=42))
        self.assertEqual(1, created['worker_id'])

    def test_environments_that_are_already_there_get_a_number(self):
        with server.db() as c:
            c.execute(
                'INSERT INTO profiles(id,config,created) VALUES(?,?,?)',
                ('old-1', json.dumps(self.base_config(name='old')), 1.0),
            )
            c.execute(
                'INSERT INTO profiles(id,config,created) VALUES(?,?,?)',
                ('old-2', json.dumps(self.base_config(name='old-2')), 2.0),
            )
        server.init()
        with server.db() as c:
            rows = c.execute(
                'SELECT id,config FROM profiles ORDER BY created ASC'
            ).fetchall()
        numbers = {row['id']: json.loads(row['config'])['worker_id'] for row in rows}
        self.assertEqual(1, numbers['old-1'])
        self.assertEqual(2, numbers['old-2'])

    def test_the_proxy_answers_with_its_exit_address_by_default(self):
        config = server.validate(self.base_config())
        self.assertEqual('proxy', config['webrtc_mode'])
        fingerprint = server.write_fingerprint_config(
            'webrtc-proxy',
            {
                **config,
                'fingerprint_config': dict(CORE_MODULES),
                'geo': {'ip': '52.198.63.61', 'latitude': 35.6895, 'longitude': 139.6917},
            },
        )
        written = json.loads(Path(fingerprint).read_text(encoding='utf-8'))
        self.assertEqual('mask', written['webrtc_fp']['mode'])
        self.assertEqual('52.198.63.61', written['webrtc_fp']['ip'])

    def test_the_address_can_be_hidden(self):
        config = server.validate(self.base_config(webrtc_mode='hide'))
        fingerprint = server.write_fingerprint_config(
            'webrtc-hidden',
            {
                **config,
                'fingerprint_config': dict(CORE_MODULES),
                'geo': {'ip': '52.198.63.61', 'latitude': 35.6895, 'longitude': 139.6917},
            },
        )
        written = json.loads(Path(fingerprint).read_text(encoding='utf-8'))
        self.assertEqual('block', written['webrtc_fp']['mode'])
        self.assertEqual('', written['webrtc_fp']['ip'])

    def test_an_unknown_choice_is_refused(self):
        with self.assertRaises(ValueError):
            server.validate(self.base_config(webrtc_mode='nonsense'))

    def test_the_manager_offers_the_choice(self):
        source = (MANAGER_DIRECTORY / 'src' / 'main.tsx').read_text(encoding='utf-8')
        self.assertIn('webrtc_mode', source)
        self.assertIn('用代理 IP 覆盖（默认）', source)
        self.assertIn('直接隐藏', source)

    def test_the_client_says_that_the_machine_is_full(self):
        source = (MANAGER_DIRECTORY / 'src' / 'main.tsx').read_text(encoding='utf-8')
        self.assertIn('环境已满', source)
        self.assertIn('environments_full', source)
        self.assertIn('max_environments', source)


class MockReserve:
    """The cloud does not take part in the tests."""

    def __enter__(self):
        self._reserve = server.cloud.profile_reserve
        self._confirm = server.cloud.profile_confirm
        self._cancel = server.cloud.profile_cancel
        server.cloud.profile_reserve = lambda pid, config, version: {
            'fingerprint_config': dict(CORE_MODULES)
        }
        server.cloud.profile_confirm = lambda pid: None
        server.cloud.profile_cancel = lambda pid: None
        return self

    def __exit__(self, *_):
        server.cloud.profile_reserve = self._reserve
        server.cloud.profile_confirm = self._confirm
        server.cloud.profile_cancel = self._cancel
        return False


if __name__ == '__main__':
    unittest.main()
