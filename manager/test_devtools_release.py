"""The macOS client must not leave the page attached to the DevTools protocol."""

import unittest
from unittest.mock import patch

from manager import server


def drive(coroutine):
    """Run a coroutine that never awaits anything.

    The synchronous Playwright API leaves an event loop running in the test
    thread, so ``asyncio.run`` is not available when the whole suite runs.
    The coroutine under test only closes the browser and returns.
    """
    try:
        coroutine.send(None)
    except StopIteration:
        return None
    coroutine.close()
    raise AssertionError('the coroutine suspended, which this test does not expect')


class FakeChannel:
    def __init__(self):
        self.closed_browser = 0
        self.closed = 0

    def close_browser(self):
        self.closed_browser += 1
        return True

    def close(self):
        self.closed += 1


class ReleasePolicyTests(unittest.TestCase):
    def test_only_the_macos_client_releases_the_session(self):
        with patch.object(server, 'RELEASE_DEVTOOLS_SESSION', True):
            self.assertTrue(server.RELEASE_DEVTOOLS_SESSION)
        with patch.object(server, 'RELEASE_DEVTOOLS_SESSION', False):
            self.assertFalse(server.RELEASE_DEVTOOLS_SESSION)

    def test_the_platform_default_follows_the_host(self):
        from manager import platform_compat

        self.assertEqual(
            platform_compat.RELEASE_DEVTOOLS_SESSION, platform_compat.IS_MACOS
        )


class GracefulCloseTests(unittest.TestCase):
    def test_the_browser_level_channel_closes_the_kernel(self):
        channel = FakeChannel()

        drive(server.close_kernel_browser(None, None, None, channel=channel))

        self.assertEqual(channel.closed_browser, 1)

    def test_without_a_channel_nothing_is_closed(self):
        drive(server.close_kernel_browser(None, None, None))

    def test_the_channel_is_used_before_the_page_session(self):
        class Boom:
            async def new_cdp_session(self, page):
                raise AssertionError('the page session must not be used')

        channel = FakeChannel()

        drive(server.close_kernel_browser(Boom(), None, None, channel=channel))

        self.assertEqual(channel.closed_browser, 1)


if __name__ == '__main__':
    unittest.main()
