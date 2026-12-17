#!/usr/bin/env python3
"""Download the interface web fonts and generate the manager font stylesheet.

The management interface used to rely on whatever the operating system
provided: Segoe UI on Windows and the system font on macOS. That made the
same interface render differently on every machine, so the fonts are now
bundled and both platforms use the very same files.

Both families are variable fonts, which covers the 400-800 weights the
interface uses without shipping one file per weight. The Chinese font is
published as unicode-range subsets, so a browser only downloads the parts it
actually renders.

Usage:
    python scripts/fetch-manager-fonts.py [--output manager/src]
"""

from __future__ import annotations

import argparse
import re
import sys
import urllib.request
from pathlib import Path

PACKAGES = (
    {
        'name': 'inter',
        'package': '@fontsource-variable/inter',
        'version': '5.3.0',
        'family': 'Inter',
    },
    {
        'name': 'noto-sans-sc',
        'package': '@fontsource-variable/noto-sans-sc',
        'version': '5.3.1',
        'family': 'Noto Sans SC',
    },
)

CDN = 'https://cdn.jsdelivr.net/npm'


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={'User-Agent': 'r0browser-font-fetch'})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', default='manager/src')
    parser.add_argument('--skip-download', action='store_true')
    args = parser.parse_args()

    output = Path(args.output)
    font_dir = output / 'fonts'
    font_dir.mkdir(parents=True, exist_ok=True)

    blocks = []
    for entry in PACKAGES:
        css_url = f"{CDN}/{entry['package']}@{entry['version']}/index.css"
        print(f"fetching {css_url}")
        css = fetch(css_url).decode('utf-8')

        for match in re.finditer(r'url\(\./files/([^)]+)\)', css):
            name = match.group(1)
            target = font_dir / name
            if args.skip_download and target.exists():
                continue
            if not target.exists():
                url = f"{CDN}/{entry['package']}@{entry['version']}/files/{name}"
                target.write_bytes(fetch(url))
            print(f"  {name}: {target.stat().st_size} bytes")

        css = css.replace(f"font-family: '{entry['family']} Variable';", f"font-family: '{entry['family']}';")
        css = css.replace('font-display: swap;', 'font-display: block;')
        css = css.replace('url(./files/', 'url(./fonts/')
        blocks.append(f"/* {entry['family']} - bundled so every platform renders the same files */\n{css}")

    stylesheet = output / 'fonts.css'
    stylesheet.write_text('\n'.join(blocks), encoding='utf-8')
    print(f"wrote {stylesheet}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
