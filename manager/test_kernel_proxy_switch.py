"""Tests of the proxy switch that is handed to the kernel.

Chromium's proxy parser reads ``http``, ``https``, ``socks4``, ``socks`` and
``socks5``. Every other scheme is dropped together with the whole proxy list,
so a request then fails with ``net::ERR_NO_SUPPORTED_PROXIES`` before it
leaves the machine. ``socks5h`` is such a scheme: it is the spelling of curl
and Python for a SOCKS5 proxy that resolves the names itself, and the manager
accepts it, so it has to be translated on the way to the kernel.
"""

import unittest

from manager.kernel_launch import kernel_launch_command


class KernelProxySwitchTests(unittest.TestCase):
    """What the kernel is told to use as its proxy."""

    def _switch(self, proxy):
        command = kernel_launch_command('chrome.exe', 'C:/profiles/env-1', [], proxy)
        return [argument for argument in command if argument.startswith('--proxy-server=')]

    def test_a_socks5h_proxy_reaches_the_kernel_as_socks5(self):
        self.assertEqual(
            self._switch('socks5h://127.0.0.1:1080'),
            ['--proxy-server=socks5://127.0.0.1:1080'],
        )

    def test_a_socks5h_proxy_in_another_case_is_translated_too(self):
        self.assertEqual(
            self._switch('SOCKS5H://127.0.0.1:1080'),
            ['--proxy-server=socks5://127.0.0.1:1080'],
        )

    def test_the_schemes_chromium_reads_are_handed_over_as_they_are(self):
        for proxy in (
            'http://127.0.0.1:8080',
            'https://127.0.0.1:8443',
            'socks5://127.0.0.1:1080',
            'socks4://127.0.0.1:1080',
        ):
            self.assertEqual(self._switch(proxy), [f'--proxy-server={proxy}'])

    def test_a_local_address_without_a_scheme_is_handed_over_as_it_is(self):
        self.assertEqual(self._switch('127.0.0.1:59812'), ['--proxy-server=127.0.0.1:59812'])

    def test_an_environment_without_a_proxy_gets_no_switch(self):
        self.assertEqual(self._switch(''), [])
