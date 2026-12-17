#!/usr/bin/env python3
"""Build the font assets that the kernel needs for a platform it does not run on.

A fingerprint that claims macOS is read by the sites through the fonts of the
browser, not only through the user agent. The kernel can hide a font, but it
cannot add one, so a machine that claims macOS has to own the font of macOS
itself. The font is the free Helvetica clone of TeX Gyre Heros, renamed to
the family the sites look for.

The rename is what the license of the font asks for: a modified font has to
carry a name of its own. The license text is copied next to the font.

Usage:
    python scripts/build-platform-fonts.py [--output manager/fonts]
"""

from __future__ import annotations

import argparse
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

SOURCE_FONT = 'https://mirrors.ctan.org/fonts/tex-gyre/opentype/texgyreheros-regular.otf'
SOURCE_LICENSE = 'https://www.gust.org.pl/fonts/licenses/GUST-FONT-LICENSE.txt'
SOURCE_README = 'https://mirrors.ctan.org/fonts/tex-gyre/README.txt'

FAMILY = 'Helvetica Neue'
STYLE = 'Regular'
POSTSCRIPT = 'HelveticaNeue-Regular'

# The name records that carry the name of the family. The Macintosh records
# are written in the same encoding as the Windows ones, so every record of an
# id is written at once.
NAME_RECORDS = {
    1: FAMILY,
    2: STYLE,
    3: '%s;r0browser;2026' % POSTSCRIPT,
    4: '%s %s' % (FAMILY, STYLE),
    6: POSTSCRIPT,
    16: FAMILY,
    17: STYLE,
}


def download(url: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=120) as response:
        target.write_bytes(response.read())
    print('downloaded %s -> %s' % (url, target))


def rename(source: Path, target: Path) -> None:
    """Write the font under the family name the sites look for."""
    from fontTools.ttLib import TTFont

    font = TTFont(str(source))
    names = font['name']
    for record in names.names:
        if record.nameID in NAME_RECORDS:
            value = NAME_RECORDS[record.nameID]
            record.string = value.encode(record.getEncoding())
    target.parent.mkdir(parents=True, exist_ok=True)
    font.save(str(target))
    font.close()
    print('renamed %s -> %s' % (source, target))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default='manager/fonts')
    args = parser.parse_args()
    output = Path(args.output)

    work = output / '.build'
    work.mkdir(parents=True, exist_ok=True)
    source = work / 'texgyreheros-regular.otf'
    if not source.is_file():
        download(SOURCE_FONT, source)

    target = output / 'HelveticaNeue.otf'
    rename(source, target)

    license_text = work / 'GUST-FONT-LICENSE.txt'
    if not license_text.is_file():
        download(SOURCE_LICENSE, license_text)
    shutil.copyfile(license_text, output / 'GUST-FONT-LICENSE.txt')

    readme = work / 'tex-gyre-README.txt'
    if not readme.is_file():
        download(SOURCE_README, readme)
    shutil.copyfile(readme, output / 'TeX-Gyre-README.txt')

    # The working directory is not part of the package.
    shutil.rmtree(work, ignore_errors=True)

    print('font assets ready in %s' % output)
    return 0


if __name__ == '__main__':
    sys.exit(main())
