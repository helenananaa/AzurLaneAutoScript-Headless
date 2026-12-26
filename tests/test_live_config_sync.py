"""Running task saves must merge with the same profile edited by the WebUI."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


@pytest.mark.skipif(not os.getenv("ALAS_TEST_ROOT"), reason="requires pinned ALAS config sources")
def test_upstream_roundtrip_in_isolated_profile(tmp_path):
    source = Path(os.environ["ALAS_TEST_ROOT"])
    profile = tmp_path / "config"
    profile.mkdir()
    # Upstream logger changes cwd relative to its own source file.
    (tmp_path / "module").mkdir()
    shutil.copyfile(source / "module/logger.py", tmp_path / "module/logger.py")
    shutil.copytree(source / "module/config/argument", tmp_path / "module/config/argument")
    shutil.copyfile(source / "config/template.json", profile / "test.json")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join((
        str(Path(__file__).resolve().parents[1] / "python"), str(source), os.environ.get("PYTHONPATH", ""),
    )), PYTHONDONTWRITEBYTECODE="1")
    # Use the installed ALAS methods with their own serialization and watcher.
    # The child process owns its working directory and never imports a device.
    code = """
from pathlib import Path
from datetime import datetime
import json, os
from module.config.config import AzurLaneConfig
from alas_headless.config_sync import profile_lock, sync_native_config
from alas_headless.task_isolation import enabled, set_enabled
path = Path('config/test.json').resolve()
original = AzurLaneConfig.save
original_queue = AzurLaneConfig.get_next_task
suspended = set()
with sync_native_config(AzurLaneConfig, 'test', path, suspended=suspended):
    app = AzurLaneConfig('test')
    app.start_watching()
    old = path.stat()
    with profile_lock(path):
        data = json.loads(path.read_text(encoding='utf-8'))
        set_enabled(data, True)
        data['Hard']['Scheduler']['Enable'] = False
        data['Hard']['Hard']['HardStage'] = '12-3'
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        os.utime(temp, ns=(old.st_atime_ns,old.st_mtime_ns))
        os.replace(temp, path)
    assert app.should_reload()
    app.modified['Main.Scheduler.NextRun'] = datetime(2025, 1, 1)
    app.save()
    updated = json.loads(path.read_text(encoding='utf-8'))
    assert updated['Main']['Scheduler']['NextRun'].startswith('2025-01-01')
    assert updated['Hard']['Hard']['HardStage'] == '12-3'
    assert updated['Hard']['Scheduler']['Enable'] is False
    reloaded = AzurLaneConfig('test', task='Hard')
    assert reloaded.Hard_HardStage == '12-3'
    assert not reloaded.Scheduler_Enable
    assert enabled(updated) and enabled(reloaded.data)
    reloaded._semantic_unavailable_tasks = {'Research'}
    def queued():
        reloaded.get_next_task()
        return {t.command for t in reloaded.pending_task + reloaded.waiting_task}
    before = queued()
    assert 'Reward' in before and 'Research' not in before
    suspended.add('Reward')
    assert queued() == before - {'Reward'}
    assert reloaded._semantic_unavailable_tasks == {'Research'}
    reloaded._semantic_unavailable_tasks.clear()
    assert 'Reward' not in queued() and 'Research' in queued()
    assert reloaded.data['Reward']['Scheduler']['Enable'] is True
assert AzurLaneConfig.save is original
assert AzurLaneConfig.get_next_task is original_queue
"""
    result = subprocess.run([sys.executable, "-B", "-c", code], cwd=tmp_path, env=env,
                            capture_output=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stdout[-900:] + result.stderr[-1600:]


def test_profile_lock_serializes_processes_without_blocking_other_profiles(tmp_path):
    from alas_headless.config_sync import profile_lock

    path = tmp_path / "config.json"
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "python"))
    code = """
from pathlib import Path
from alas_headless.config_sync import profile_lock
with profile_lock(Path("other.json").resolve()):
    print("ready", flush=True)
with profile_lock(Path("config.json").resolve()):
    print("saved", flush=True)
"""
    with profile_lock(path):
        worker = subprocess.Popen([sys.executable, "-B", "-c", code], cwd=tmp_path, env=env,
                                  stdout=subprocess.PIPE, text=True)
        assert worker.stdout.readline().strip() == "ready"
        with pytest.raises(subprocess.TimeoutExpired):
            worker.wait(timeout=0.2)
    with worker:
        assert worker.wait(timeout=6) == 0
        assert worker.stdout.readline().strip() == "saved"
