"""Run locally built SDK tests and optional headless Chrome checks without publishing."""
import argparse
import os
import shutil
import sys

from build_local import ROOT, WIN, check_versions, dotnet, run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ui', action='store_true', help='Run the manager UI and five examples with Chrome')
    parser.add_argument('--net6', action='store_true', help='Also test the .NET 6 target (requires runtime 6)')
    parser.add_argument('--quick', action='store_true', help='Skip the full Python regression suite')
    parser.add_argument('--jobs', type=int, default=1, help='Number of concurrent Python test processes')
    args = parser.parse_args()
    version = check_versions()
    npm = shutil.which('npm.cmd' if WIN else 'npm')
    sdk = dotnet()
    installed = ROOT / '.venv-sdk' / ('Scripts/python.exe' if WIN else 'bin/python')
    if not installed.is_file():
        raise SystemExit('Run scripts/build_local.py before checking the SDKs.')
    for key in list(os.environ):
        if key.startswith(('R0_', 'R0BROWSER_', 'R0B_')) and key != 'R0_TEST_BROWSER':
            os.environ.pop(key)
    os.environ['PYTHONUTF8'] = '1'
    os.environ['PYTHONPATH'] = os.pathsep.join(map(str, (ROOT, ROOT / 'packages/python')))
    run(sys.executable, '-c',
        "from pathlib import Path; from r0browser import __version__, core; "
        "assert Path(core.load_manager().__file__).resolve() == Path('manager/__init__.py').resolve(); "
        f"assert __version__ == {version!r}")
    run(installed, '-I', '-c',
        "from r0browser import __version__, core; "
        "assert core.load_manager().__name__ == 'r0browser_manager'; "
        f"assert __version__ == {version!r}")
    run(installed, '-I', '-m', 'r0browser', 'doctor', '--json')
    run(npm, 'run', 'typecheck', cwd=ROOT / 'manager')
    run('node', '--experimental-strip-types', '--test', 'manager/tests/proxyScheme.test.ts')
    run(npm, 'test', cwd=ROOT / 'packages/js')
    targets = [] if args.net6 else ['-f', 'net8.0']
    run(sdk, 'test', 'packages/dotnet/tests/R0Browser.Tests/R0Browser.Tests.csproj',
        '-c', 'Release', *targets)
    if args.ui:
        run(sys.executable, 'scripts/smoke.py')
    if not args.quick:
        run(sys.executable, 'scripts/test_python.py', '--jobs', str(args.jobs), *(['--ui'] if args.ui else []))


if __name__ == '__main__':
    main()
