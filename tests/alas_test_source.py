"""One canonical patched ALAS source for native-method tests in any checkout."""
from functools import lru_cache
from pathlib import Path
import atexit
import json
import os
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def pinned_alas_root():
    """Use the explicit checkout, a local locked cache, or the usual sibling checkout."""
    if supplied := os.environ.get('ALAS_PINNED_ROOT'):
        return Path(supplied).resolve()
    commit = json.loads((ROOT / 'integration/alas/upstream-lock.json').read_text())['commit']
    cached = ROOT / 'artifacts/alas-upstream' / commit
    return cached if (cached / '.git').exists() else ROOT.parent / 'AzurLaneAutoScript-upstream-readonly'


@lru_cache(maxsize=1)
def patched_alas_root():
    supplied = os.environ.get('ALAS_TEST_ROOT')
    if supplied:
        return Path(supplied).resolve()

    upstream = pinned_alas_root()
    commit = json.loads((ROOT / 'integration/alas/upstream-lock.json').read_text())['commit']
    if not (upstream / '.git').exists():
        raise FileNotFoundError(f'Set ALAS_PINNED_ROOT to a Git checkout containing {commit}')
    parent = Path(tempfile.mkdtemp(prefix='alas-native-test-')).resolve()
    target = parent / 'source'

    def cleanup():
        # Only remove this function's disposable worktree, never a supplied tree.
        assert target.resolve().is_relative_to(parent)
        result = subprocess.run(['git', '-C', str(upstream), 'worktree', 'remove',
                                 '--force', str(target)], capture_output=True)
        if result.returncode == 0:
            parent.rmdir()

    try:
        subprocess.run(['git', '-C', str(upstream), '-c', 'core.autocrlf=false',
                        'worktree', 'add', '--detach', str(target), commit],
                       check=True, capture_output=True, timeout=120)
    except Exception:
        if not any(parent.iterdir()):
            parent.rmdir()
        raise
    atexit.register(cleanup)
    subprocess.run(['git', '-C', str(target), '-c', 'core.autocrlf=false',
                    'apply', '--whitespace=error', str(ROOT / 'integration/alas/0001-semantic-oracle-hooks.patch')],
                   check=True, capture_output=True, timeout=60)
    return target
