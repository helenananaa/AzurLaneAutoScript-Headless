"""The native scheduler's combat selectors must survive both distribution paths."""
from pathlib import Path
import shutil
from types import SimpleNamespace as NS
import zipfile

import pytest

from alas_headless.adapter.semantic import session_combat
from alas_headless.alas_combat_observer import load_alas_combat_observer_manifest
from alas_headless.remote import deploy


@pytest.mark.parametrize('include_core', [False, True])
def test_deployed_combat_manifest_matches_the_scheduler(tmp_path, monkeypatch, include_core):
    source = deploy.ROOT
    root = tmp_path / 'controller'
    relative = Path('integration/alas/combat-observer-manifest.json')
    manifest = root / relative
    manifest.parent.mkdir(parents=True)
    shutil.copyfile(source / relative, manifest)
    for name in ('python/autoscript_core/runtime_command.py', 'webui/dist/index.html',
                 'integration/alas/series/series.json', 'integration/alas/unrelated-evidence.json'):
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text('{"members":[]}', encoding='utf8')
    monkeypatch.setattr(deploy, 'ROOT', root)
    files = deploy.application_files(include_core=include_core)
    assert files.count(manifest) == 1
    assert not any(f.name == 'unrelated-evidence.json' for f in files)

    # Desktop copy_files and remote application() both root their payload
    # at the controller. Load with the actual session's path calculation.
    staged = tmp_path / 'staged'
    for f in files:
        rel = f.relative_to(root)
        output = staged / rel
        output.parent.mkdir(exist_ok=True, parents=True)
        if not f.is_file():
            f.parent.mkdir(exist_ok=True, parents=True)
            f.touch()
        shutil.copyfile(f, output)
    if include_core:
        deploy.application(tmp_path / 'application.zip')
        with zipfile.ZipFile(tmp_path / 'application.zip') as z:
            assert z.namelist().count(relative.as_posix()) == 1
            assert z.read(relative.as_posix()) == manifest.read_bytes()

    path = Path(session_combat.__file__).resolve().relative_to(source)
    monkeypatch.setattr(session_combat, '__file__', str(staged / path))
    baseline = load_alas_combat_observer_manifest(source / relative)
    host = NS(_combat_manifest=None, driver_revision=baseline.driver_revision, trace=None)
    loaded = session_combat.SessionCombatPorts._live_combat_manifest(host)
    assert loaded == baseline
    assert {'PAUSE', 'GET_ITEMS_1'} <= {r.resource_name for r in loaded.resources}
