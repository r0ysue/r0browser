"""The fonts of a platform that the machine does not run on.

A site that checks the fonts of the browser reads a machine that runs Linux
and claims macOS as a forgery, because the font of macOS is missing. The
kernel can hide a font but not add one, so the manager brings the font along
and points the kernel at a directory of its own.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

MANAGER_DIRECTORY = Path(__file__).resolve().parent
if str(MANAGER_DIRECTORY) not in sys.path:
    sys.path.insert(0, str(MANAGER_DIRECTORY))

# The service keeps its data in the user directory, so the test gets its own.
_DATA_DIRECTORY = tempfile.mkdtemp(prefix='r0browser-font-test-')
os.environ['CLEARCOTE_MANAGER_DATA'] = _DATA_DIRECTORY

import platform_compat  # noqa: E402
import platform_fonts  # noqa: E402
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
# The tables of the service are created in the directory of the test, so the
# tests that store an environment find them.
server.init()


class PlatformFontTest(unittest.TestCase):
    """The font of the claimed platform reaches the kernel."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.data = Path(self.directory.name)
        # The fonts are only needed on a machine that does not run the
        # claimed platform, so the host is a Linux one here.
        original = platform_fonts.IS_LINUX
        platform_fonts.IS_LINUX = True
        self.addCleanup(lambda: setattr(platform_fonts, 'IS_LINUX', original))

    def test_the_package_carries_the_font_of_macos(self):
        # The wheel has to carry the font, otherwise a new machine has no
        # way of answering with it.
        self.assertTrue((platform_fonts.ASSET_DIR / 'HelveticaNeue.otf').is_file())
        license_text = platform_fonts.ASSET_DIR / 'GUST-FONT-LICENSE.txt'
        self.assertTrue(license_text.is_file())
        self.assertIn('License', license_text.read_text(encoding='utf-8'))

    def test_macos_gets_a_font_directory_of_its_own(self):
        environment = platform_fonts.prepare('macos', self.data)
        self.assertIn('FONTCONFIG_FILE', environment)
        config = Path(environment['FONTCONFIG_FILE'])
        self.assertTrue(config.is_file())
        text = config.read_text(encoding='utf-8')
        # The font of the claimed platform is read from the directory of the
        # manager, and the fonts of the machine stay as they are.
        self.assertIn(str(self.data / 'fonts'), text)
        # The fonts of the machine stay: either the configuration of the
        # system is included, or its folders are used when it has none.
        self.assertTrue('include' in text or '/usr/share/fonts' in text)
        # The families of the other platform must not show up.
        self.assertIn('Segoe UI', text)
        font = self.data / 'fonts' / 'HelveticaNeue.otf'
        self.assertTrue(font.is_file())
        self.assertEqual(
            font.stat().st_size,
            (platform_fonts.ASSET_DIR / 'HelveticaNeue.otf').stat().st_size,
        )

    def test_a_platform_that_needs_no_font_gets_nothing(self):
        self.assertEqual({}, platform_fonts.prepare('windows', self.data))
        self.assertEqual({}, platform_fonts.prepare('linux', self.data))
        self.assertEqual({}, platform_fonts.prepare('', self.data))

    def test_a_machine_that_runs_the_platform_needs_no_font(self):
        original = platform_fonts.IS_LINUX
        platform_fonts.IS_LINUX = False
        self.addCleanup(lambda: setattr(platform_fonts, 'IS_LINUX', original))
        self.assertEqual({}, platform_fonts.prepare('macos', self.data))

    def test_the_font_is_installed_only_once(self):
        first = platform_fonts.prepare('macos', self.data)
        font = self.data / 'fonts' / 'HelveticaNeue.otf'
        stamp = font.stat().st_mtime
        second = platform_fonts.prepare('macos', self.data)
        self.assertEqual(first['FONTCONFIG_FILE'], second['FONTCONFIG_FILE'])
        self.assertEqual(stamp, font.stat().st_mtime)

    def test_the_status_shows_what_was_prepared(self):
        platform_fonts.prepare('macos', self.data)
        state = platform_fonts.status(self.data)
        self.assertTrue(state['config'])
        self.assertIn('HelveticaNeue.otf', state['fonts'])


class HostPlatformTest(unittest.TestCase):
    """A new environment claims the platform of the machine."""

    def test_the_platform_of_the_machine_is_the_default(self):
        config = server.validate({'name': '测试'})
        self.assertEqual(platform_compat.host_fingerprint_platform(), config['platform'])

    def test_a_platform_that_the_user_names_is_kept(self):
        config = server.validate({'name': '测试', 'platform': 'macos'})
        self.assertEqual('macos', config['platform'])

    def test_the_host_platform_is_one_of_the_known_ones(self):
        self.assertIn(
            platform_compat.host_fingerprint_platform(),
            ('windows', 'macos', 'linux', 'android'),
        )

    def test_the_language_of_a_country_is_known(self):
        self.assertEqual('ja-JP,ja,en-US,en', server.language_for_country('JP'))
        self.assertEqual('zh-CN,zh,en-US,en', server.language_for_country('CN'))
        self.assertEqual('en-US,en', server.language_for_country('US'))
        # A country that is not in the list answers in English.
        self.assertEqual('en-US,en', server.language_for_country('ZZ'))
        self.assertEqual('', server.language_for_country(''))


if __name__ == '__main__':
    unittest.main()
