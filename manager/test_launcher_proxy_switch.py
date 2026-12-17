"""Tests of the proxy switch the launcher hands to the kernel.

The manager owns the table of schemes the kernel understands and the launcher
asks it, so the two can never drift apart.
"""

import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from manager.kernel_launch import kernel_proxy_switch  # noqa: E402
from r0browser import launcher  # noqa: E402


class LauncherProxySwitchTests(unittest.TestCase):
    """The command line of the launcher carries the spelling the kernel reads."""

    def _switch(self, proxy, with_modules=True):
        modules = (
            {'kernel_launch': types.SimpleNamespace(kernel_proxy_switch=kernel_proxy_switch)}
            if with_modules
            else None
        )
        command = launcher._build_command(
            '/kernel/chrome',
            1234,
            '/tmp/profile',
            fingerprint_config_path='',
            worker_id=0,
            headless=False,
            proxy=proxy,
            no_sandbox=True,
            debug=False,
            extra_args=(),
            modules=modules,
        )
        return [argument for argument in command if argument.startswith('--proxy-server=')]

    def test_a_socks5h_proxy_reaches_the_kernel_as_socks5(self):
        self.assertEqual(
            self._switch('socks5h://127.0.0.1:1080'),
            ['--proxy-server=socks5://127.0.0.1:1080'],
        )

    def test_a_local_address_of_a_chain_is_handed_over_as_it_is(self):
        self.assertEqual(
            self._switch('127.0.0.1:59812'),
            ['--proxy-server=127.0.0.1:59812'],
        )

    def test_the_schemes_the_kernel_reads_are_handed_over_as_they_are(self):
        for proxy in ('http://127.0.0.1:8080', 'socks5://127.0.0.1:1080'):
            self.assertEqual(self._switch(proxy), ['--proxy-server=%s' % proxy])

    def test_an_environment_without_a_proxy_gets_no_switch(self):
        self.assertEqual(self._switch(''), [])

    def test_a_launch_hands_the_manager_modules_to_the_command_builder(self):
        source = Path(launcher.__file__).read_text(encoding='utf-8')
        start = source.index('def _prepare(')
        body = source[start : source.index('\ndef ', start + 10)]
        self.assertIn('modules=modules', body)
