"""Tests for the place of an environment and the time zone and the language.

The sites see the exit address of the environment, so the time zone and the
language of the browser have to describe that place. The position is read
before the reservation, because the reservation carries the time zone and the
languages to the service, and the fingerprint is generated for that place.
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

REPOSITORY_ROOT = MANAGER_DIRECTORY.parent
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

# The service keeps its data in the user directory, so the test gets its own.
_DATA_DIRECTORY = tempfile.mkdtemp(prefix='r0browser-place-test-')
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


class MockCloud:
    """The cloud does not take part in the tests, but it records what it is asked."""

    def __init__(self, order=None):
        self.reserved = []
        self.order = order if order is not None else []

    def __enter__(self):
        self._reserve = server.cloud.profile_reserve
        self._confirm = server.cloud.profile_confirm
        self._cancel = server.cloud.profile_cancel
        self._templates = server.cloud.fingerprint_templates
        cloud = self

        def reserve(pid, config, kernel_version):
            cloud.order.append('reserve')
            cloud.reserved.append(
                {
                    'timezone': config.get('timezone'),
                    'language': config.get('language'),
                    'geo': dict(config.get('geo') or {}),
                }
            )
            return {
                'fingerprint_config': {
                    name: {'enabled': True}
                    for name in server.FINGERPRINT_CORE_MODULES
                },
                'config_schema': 2,
            }

        server.cloud.profile_reserve = reserve
        server.cloud.profile_confirm = lambda pid: None
        server.cloud.profile_cancel = lambda pid: None
        server.cloud.fingerprint_templates = lambda: {'items': []}
        return self

    def __exit__(self, *_):
        server.cloud.profile_reserve = self._reserve
        server.cloud.profile_confirm = self._confirm
        server.cloud.profile_cancel = self._cancel
        server.cloud.fingerprint_templates = self._templates
        return False


class MockPosition:
    """The position of the exit address is read without the network."""

    def __init__(self, place, order=None):
        self.place = place
        self.calls = []
        self.order = order if order is not None else []

    def __enter__(self):
        self._direct = server.apply_direct_geo
        self._proxy = server.apply_proxy_geo
        position = self

        def direct(config, old=None, force=False, explicit=None):
            position.calls.append('direct')
            position.order.append('direct')
            config['geo'] = dict(position.place)
            server.sync_geo_fields(config, position.place)
            return ''

        def proxy(config, old=None, force=False, explicit=None):
            position.calls.append('proxy')
            position.order.append('proxy')
            config['geo'] = dict(position.place)
            server.sync_geo_fields(config, position.place)
            return ''

        server.apply_direct_geo = direct
        server.apply_proxy_geo = proxy
        return self

    def __exit__(self, *_):
        server.apply_direct_geo = self._direct
        server.apply_proxy_geo = self._proxy
        return False


TOKYO = {
    'latitude': 35.6895,
    'longitude': 139.6917,
    'timezone': 'Asia/Tokyo',
    'country_code': 'JP',
    'ip': '52.198.63.61',
    'city': 'Tokyo',
}

SHANGHAI = {
    'latitude': 31.2304,
    'longitude': 121.4737,
    'timezone': 'Asia/Shanghai',
    'country_code': 'CN',
    'ip': '223.166.144.124',
    'city': 'Shanghai',
}


class LanguageOfThePlaceTest(unittest.TestCase):
    """The language of the browser is the language of the place of the exit."""

    def test_the_language_follows_the_country(self):
        config = {'timezone': 'Asia/Shanghai', 'language': 'zh-CN,zh,en-US,en'}
        server.sync_geo_fields(config, TOKYO)
        self.assertEqual('Asia/Tokyo', config['timezone'])
        self.assertEqual('ja-JP,ja,en-US,en', config['language'])

    def test_a_language_that_was_typed_by_hand_is_kept(self):
        # A language that the user wrote down is the choice of the user, so
        # the place of the exit does not take it away. The choice is written
        # down with the language, so it is read before the place is written.
        config = server.validate({'name': 'hand-written', 'language': 'de-DE,de,en-US,en'})
        server.sync_geo_fields(config, TOKYO)
        self.assertEqual('Asia/Tokyo', config['timezone'])
        self.assertEqual('de-DE,de,en-US,en', config['language'])

    def test_a_client_that_does_not_know_the_choice_still_follows_the_country(self):
        # A client that does not know the choice sends the language of its
        # form along, and the form of the manager is filled with the default.
        # That default was never chosen by the user, so the country decides.
        config = server.validate(
            {'name': 'old-client', 'language': 'zh-CN,zh,en-US,en'}
        )
        self.assertTrue(config['language_auto'])
        server.sync_geo_fields(config, TOKYO)
        self.assertEqual('ja-JP,ja,en-US,en', config['language'])

    def test_a_language_that_is_written_down_by_a_client_that_does_not_know_the_choice(self):
        # A language that is not the default of the manager was written down
        # by the user, even if the client does not know the choice.
        config = server.validate({'name': 'old-client', 'language': 'ko-KR,ko,en-US,en'})
        self.assertFalse(config['language_auto'])
        server.sync_geo_fields(config, TOKYO)
        self.assertEqual('ko-KR,ko,en-US,en', config['language'])

    def test_a_country_that_is_not_in_the_list_answers_in_english(self):
        config = {'timezone': 'Asia/Shanghai', 'language': 'zh-CN,zh,en-US,en'}
        server.sync_geo_fields(config, {'timezone': 'Europe/Oslo', 'country_code': 'ZZ'})
        self.assertEqual('en-US,en', config['language'])

    def test_a_country_that_is_in_the_list_answers_in_its_own_language(self):
        config = {'timezone': 'Asia/Shanghai', 'language': 'zh-CN,zh,en-US,en'}
        server.sync_geo_fields(config, {'timezone': 'Europe/Oslo', 'country_code': 'NO'})
        self.assertEqual('nb-NO,nb,no-NO,no,en-US,en', config['language'])

    def test_a_position_without_a_country_keeps_the_language(self):
        config = {'timezone': 'Asia/Shanghai', 'language': 'zh-CN,zh,en-US,en'}
        server.sync_geo_fields(config, {'timezone': 'Asia/Tokyo'})
        self.assertEqual('Asia/Tokyo', config['timezone'])
        self.assertEqual('zh-CN,zh,en-US,en', config['language'])


class PositionBeforeTheReservationTest(unittest.TestCase):
    """The reservation carries the place to the service, so it is read first."""

    def test_the_place_of_the_machine_reaches_the_reservation(self):
        with MockCloud() as cloud, MockPosition(SHANGHAI):
            server.create_profile({'name': 'machine-place'})
        self.assertEqual(1, len(cloud.reserved))
        self.assertEqual('Asia/Shanghai', cloud.reserved[0]['timezone'])
        self.assertEqual('zh-CN,zh,en-US,en', cloud.reserved[0]['language'])

    def test_the_place_of_the_proxy_reaches_the_reservation(self):
        with MockCloud() as cloud, MockPosition(TOKYO):
            server.create_profile(
                {'name': 'proxy-place', 'proxy_server': 'socks5://192.168.1.67:1080'}
            )
        self.assertEqual(1, len(cloud.reserved))
        # The exit address of the proxy is the address the sites see, so the
        # fingerprint is generated for its place and not for the machine.
        self.assertEqual('Asia/Tokyo', cloud.reserved[0]['timezone'])
        self.assertEqual('ja-JP,ja,en-US,en', cloud.reserved[0]['language'])

    def test_the_place_of_the_proxy_is_read_before_the_reservation(self):
        order = []
        with MockCloud(order), MockPosition(TOKYO, order):
            server.create_profile(
                {'name': 'order', 'proxy_server': 'socks5://192.168.1.67:1080'}
            )
        # The lookup happens before the reservation, so the fingerprint is
        # generated for the place of the exit address.
        self.assertEqual(['proxy', 'reserve'], order[:2])

    def test_the_place_of_the_proxy_is_read_only_once(self):
        # The place of one proxy is the place of the next reading too, so the
        # services of the internet are not asked a second time. A check that
        # takes a second is a check that keeps the user waiting.
        position = MockPosition(TOKYO)
        with MockCloud(), position:
            server.create_profile(
                {'name': 'read-once', 'proxy_server': 'socks5://192.168.1.67:1080'}
            )
        self.assertEqual(['proxy'], position.calls)

    def test_the_place_of_the_proxy_is_read_again_when_it_did_not_work(self):
        calls = []
        saved = server.apply_proxy_geo

        def flaky(config, old=None, force=False, explicit=None):
            calls.append('proxy')
            if len(calls) == 1:
                return '无法通过代理获取位置'
            config['geo'] = dict(TOKYO)
            server.sync_geo_fields(config, TOKYO)
            return ''

        server.apply_proxy_geo = flaky
        try:
            with MockCloud():
                server.create_profile(
                    {'name': 'retry', 'proxy_server': 'socks5://192.168.1.67:1080'}
                )
        finally:
            server.apply_proxy_geo = saved
        self.assertEqual(2, len(calls))


class PositionWhenTheEnvironmentOpensTest(unittest.TestCase):
    """The place is read again every time an environment opens.

    A proxy of a pool may hand out another address every time it is asked,
    so the mask of the WebRTC address and the time zone have to follow the
    address the environment leaves by this time. A place that is already
    known is therefore not a reason to skip the lookup.
    """

    def _config(self):
        return {
            'name': 'pool',
            'proxy_server': 'socks5://192.168.1.67:1080',
            'geo': dict(TOKYO),
            'timezone': 'Asia/Tokyo',
            'language': 'ja-JP,ja,en-US,en',
            'language_auto': True,
        }

    def test_a_place_that_is_already_known_is_read_again(self):
        config = self._config()
        calls = []
        saved = server.proxy_exit_place

        def place(config, password='', preproxy_password=''):
            calls.append('place')
            return dict(SHANGHAI)

        server.proxy_exit_place = place
        try:
            error = server.refresh_proxy_geo('an-environment', config)
        finally:
            server.proxy_exit_place = saved

        self.assertEqual('', error)
        # The proxy was asked again, although a place was already known.
        self.assertEqual(1, len(calls))
        # The address the browser answers over WebRTC is read from here.
        self.assertEqual(SHANGHAI['ip'], config['geo']['ip'])
        self.assertEqual('Asia/Shanghai', config['timezone'])
        self.assertEqual('zh-CN,zh,en-US,en', config['language'])

    def test_a_lookup_that_fails_keeps_the_place_that_is_known(self):
        # A start is never lost over the answer of a service of a third
        # party, so the place that is stored stays when the lookup fails.
        config = self._config()
        saved = server.proxy_exit_place

        def place(config, password='', preproxy_password=''):
            raise RuntimeError('the service did not answer')

        server.proxy_exit_place = place
        try:
            error = server.refresh_proxy_geo('an-environment', config)
        finally:
            server.proxy_exit_place = saved

        self.assertIn('the service did not answer', error)
        self.assertEqual(TOKYO['ip'], config['geo']['ip'])
        self.assertEqual('Asia/Tokyo', config['timezone'])

    def test_an_environment_without_a_proxy_is_not_asked(self):
        config = self._config()
        config.pop('proxy_server')
        saved = server.proxy_exit_place

        def place(config, password='', preproxy_password=''):
            raise AssertionError('the proxy was asked although there is none')

        server.proxy_exit_place = place
        try:
            error = server.refresh_proxy_geo('an-environment', config)
        finally:
            server.proxy_exit_place = saved

        self.assertEqual('', error)


class EnvironmentContentTest(unittest.TestCase):
    """The environment that is written down carries the place of the exit."""

    def test_the_environment_keeps_the_place_of_the_proxy(self):
        with MockCloud(), MockPosition(TOKYO):
            created = server.create_profile(
                {'name': 'written', 'proxy_server': 'socks5://192.168.1.67:1080'}
            )
        with server.db() as connection:
            row = connection.execute(
                'SELECT config FROM profiles WHERE id=?', (created['id'],)
            ).fetchone()
        config = json.loads(row['config'])
        self.assertEqual('Asia/Tokyo', config['timezone'])
        self.assertEqual('ja-JP,ja,en-US,en', config['language'])
        self.assertEqual('52.198.63.61', config['geo']['ip'])

    def test_a_client_that_does_not_know_the_choice_still_gets_the_language(self):
        # The client that was in use before the choice existed sends the
        # language of its form along, and the form is filled with the default
        # of the manager. The default was never chosen by the user, so the
        # language of the country of the exit is the one of the environment.
        with MockCloud(), MockPosition(TOKYO):
            created = server.create_profile(
                {
                    'name': 'old-client',
                    'language': 'zh-CN,zh,en-US,en',
                    'proxy_server': 'socks5://192.168.1.67:1080',
                }
            )
        with server.db() as connection:
            row = connection.execute(
                'SELECT config FROM profiles WHERE id=?', (created['id'],)
            ).fetchone()
        config = json.loads(row['config'])
        self.assertEqual('ja-JP,ja,en-US,en', config['language'])
        self.assertTrue(config['language_auto'])

    def test_a_language_that_was_written_down_is_the_language_of_the_environment(self):
        with MockCloud(), MockPosition(TOKYO):
            created = server.create_profile(
                {
                    'name': 'old-client-written',
                    'language': 'de-DE,de,en-US,en',
                    'proxy_server': 'socks5://192.168.1.67:1080',
                }
            )
        with server.db() as connection:
            row = connection.execute(
                'SELECT config FROM profiles WHERE id=?', (created['id'],)
            ).fetchone()
        config = json.loads(row['config'])
        self.assertEqual('de-DE,de,en-US,en', config['language'])
        self.assertFalse(config['language_auto'])


if __name__ == '__main__':
    unittest.main()
