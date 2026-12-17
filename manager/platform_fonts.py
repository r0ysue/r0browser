"""Give the kernel the fonts of the platform that the fingerprint claims.

The kernel can hide a font, but it cannot add one. A site that checks the
fonts of the browser therefore reads a machine that runs Linux and claims
macOS as a forgery, because the font of macOS is missing and the browser
answers with the generic fallback. The time zone and the language are
spoofed by the kernel, the fonts are not: they belong to the machine.

The fonts of the claimed platform travel with the manager, and the kernel
reads them from a directory of its own. The configuration of the system is
kept, so every other font of the machine stays as it is, and only the
families of the other platform are hidden.

The font files live next to this module, in the folder ``fonts``. They are
built by ``scripts/build-platform-fonts.py``.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

IS_LINUX = sys.platform.startswith('linux')

# The family that a site looks for when it checks a macOS fingerprint.
MACOS_FAMILIES = ('Helvetica Neue',)

# The families that belong to Windows. A machine that claims macOS must not
# answer with them, and the other way around for a Windows fingerprint.
WINDOWS_FAMILIES = (
    'Segoe UI',
    'Segoe UI Variable Text',
    'Microsoft YaHei',
    'Calibri',
    'Consolas',
    'Cambria',
    'MS Gothic',
)

# The file of every family that the manager brings with it.
ASSETS = {
    'macos': {'Helvetica Neue': 'HelveticaNeue.otf'},
}

# The configurations of the system that hold the fonts of the machine. The
# first one that exists is used, so the fonts of the machine stay.
SYSTEM_CONFIGS = (
    '/etc/fonts/fonts.conf',
    '/usr/share/fontconfig/fonts.conf',
    '/usr/local/etc/fonts/fonts.conf',
)

# The folders of the system that hold the fonts, used when the machine has
# no configuration at all.
SYSTEM_DIRS = (
    '/usr/share/fonts',
    '/usr/local/share/fonts',
    '/usr/share/fontconfig/fonts',
    os.path.expanduser('~/.fonts'),
    os.path.expanduser('~/.local/share/fonts'),
)

ASSET_DIR = Path(__file__).resolve().parent / 'fonts'


def required_families(platform):
    """Return the families that the given platform has to answer with."""
    return {
        'macos': MACOS_FAMILIES,
        'windows': (),
    }.get(str(platform or '').strip().lower(), ())


def hidden_families(platform):
    """Return the families that belong to the other platform."""
    name = str(platform or '').strip().lower()
    if name == 'macos':
        return WINDOWS_FAMILIES
    if name == 'windows':
        return MACOS_FAMILIES
    return ()


def _system_config():
    for path in SYSTEM_CONFIGS:
        if Path(path).is_file():
            return path
    return ''


def _fontconfig_xml(font_dir, hidden):
    """Build the configuration that fontconfig reads for the kernel."""
    lines = [
        '<?xml version="1.0"?>',
        '<!DOCTYPE fontconfig SYSTEM "fonts.dtd">',
        '<fontconfig>',
    ]
    system = _system_config()
    if system:
        lines.append('  <!-- The configuration of the system, so every other font stays. -->')
        lines.append(f'  <include ignore_missing="yes">{system}</include>')
    else:
        lines.append('  <!-- The machine has no configuration, so the usual folders are used. -->')
        for path in SYSTEM_DIRS:
            lines.append(f'  <dir>{path}</dir>')
    lines.append('')
    lines.append('  <!-- The fonts of the platform the fingerprint claims. -->')
    lines.append(f'  <dir>{font_dir}</dir>')
    if hidden:
        lines.append('')
        lines.append('  <!-- The families of the other platform must not show up. -->')
        lines.append('  <selectfont>')
        lines.append('    <rejectfont>')
        for family in hidden:
            lines.append('      <pattern>')
            lines.append('        <patelt name="family">')
            lines.append(f'          <string>{family}</string>')
            lines.append('        </patelt>')
            lines.append('      </pattern>')
        lines.append('    </rejectfont>')
        lines.append('  </selectfont>')
    lines.append('</fontconfig>')
    return '\n'.join(lines) + '\n'


def install_fonts(platform, data_dir):
    """Put the fonts of the platform into the data directory of the manager.

    The fonts are copied there once. The copy is the one the kernel reads, so
    the fonts of the machine itself are never touched.
    """
    assets = ASSETS.get(str(platform or '').strip().lower(), {})
    if not assets:
        return []
    font_dir = Path(data_dir) / 'fonts'
    font_dir.mkdir(parents=True, exist_ok=True)
    installed = []
    for family, filename in assets.items():
        source = ASSET_DIR / filename
        if not source.is_file():
            continue
        target = font_dir / filename
        if not target.is_file() or target.stat().st_size != source.stat().st_size:
            shutil.copyfile(source, target)
        installed.append(family)
    return installed


def prepare(platform, data_dir):
    """Return the environment the kernel needs for the claimed platform.

    Nothing is returned when the machine owns the fonts of the platform
    already, which is the case on macOS and on Windows.
    """
    if not IS_LINUX:
        return {}
    families = required_families(platform)
    if not families:
        return {}
    try:
        installed = install_fonts(platform, data_dir)
    except OSError:
        return {}
    if not installed:
        return {}
    font_dir = Path(data_dir) / 'fonts'
    config = font_dir / 'fonts.conf'
    try:
        config.write_text(
            _fontconfig_xml(font_dir, hidden_families(platform)),
            encoding='utf-8',
        )
    except OSError:
        return {}
    return {'FONTCONFIG_FILE': str(config)}


def status(data_dir):
    """Return what the manager prepared for the kernel."""
    font_dir = Path(data_dir) / 'fonts'
    config = font_dir / 'fonts.conf'
    fonts = sorted(path.name for path in font_dir.glob('*') if path.suffix in ('.otf', '.ttf'))
    return {
        'config': str(config) if config.is_file() else '',
        'fonts': fonts,
        'host': 'linux' if IS_LINUX else sys.platform,
    }
