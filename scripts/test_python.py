"""Run independent test modules in fresh processes so each owns its runtime."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TEMP_ROOT = ROOT / '.runtime'


def run_module(module):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('R0_', 'R0BROWSER_', 'R0B_')) or k == 'R0_TEST_BROWSER'}
    # Simulated macOS bundles add a long path suffix on Windows.
    with tempfile.TemporaryDirectory(dir=TEMP_ROOT, prefix='t-') as tmp:
        env.update(PYTHONPATH=os.pathsep.join(map(str, (ROOT, ROOT / 'packages/python'))),
                   PYTHONUTF8='1', CLEARCOTE_MANAGER_DATA=str(Path(tmp) / 'data'),
                   R0_BROWSER_KERNELS_DIR=str(Path(tmp) / 'kernels'), TMP=tmp, TEMP=tmp,
                   TMPDIR=tmp, R0_CLOUD_API='http://127.0.0.1:8088')
        return subprocess.run(
            [sys.executable, '-m', 'unittest', 'discover', '-s', str(module.parent), '-p', module.name],
            env=env, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            encoding='utf-8', errors='replace',
        )


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--ui', action='store_true', help='Include mocked browser UI tests')
    parser.add_argument('--jobs', type=int, default=1, help='Number of concurrent test processes')
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error('--jobs must be positive')
    failures = []
    TEMP_ROOT.mkdir(exist_ok=True)
    modules = sorted((ROOT / 'manager').glob('test_*.py'))
    modules.extend(sorted((ROOT / 'packages/python/tests').glob('test_*.py')))
    modules = [m for m in modules if m.name != 'test_manager.py']  # Exclude live accounts.
    if not args.ui:
        modules = [m for m in modules if not m.name.endswith('_ui.py') and m.stem != 'test_kernel_navigation']
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        pending = {pool.submit(run_module, module): module for module in modules}
        for job in as_completed(pending):
            module = pending[job]
            result = job.result()
            print(module.name, result.stdout, sep='\n', flush=True)
            if result.returncode:
                failures.append(module.name)
    print(f'{len(modules)} modules, {len(failures)} failed', *failures)
    sys.exit(bool(failures))
