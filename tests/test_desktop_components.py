"""Offline bootstrap, isolation and interrupted desktop release swaps."""
import hashlib
import json
import os
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pytest

from alas_headless.console.files import ConsoleError
from alas_headless.instances import components as c, mumu_angle as mu, mumu_update, sources

KEY = "a" * 16


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf8")


def archive(payload, release):
    payload.mkdir(exist_ok=True)
    with ZipFile(payload / c.ARCHIVE, "w") as z:
        index = {}
        for item in c.UNITS:
            if item == "worker":
                item += "/python.exe"
            elif item in ("alas/campaign", "alas/deploy", "alas/module"):
                item += "/component.py"
            z.writestr(item, release)
            index[item] = hashlib.sha256(release.encode()).hexdigest()
        z.writestr("worker/desktop-index.json", json.dumps(index))


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    home, payload = tmp_path / "独立 用户", tmp_path / "package"
    archive(payload, "1.0.0")
    monkeypatch.setattr(c, "verify", lambda path, version: {"version": version, "driver": "c" * 40})
    monkeypatch.setattr(c, "_validate", lambda root: None)
    c.deploy(home, payload, "1.0.0")
    return home, payload


@pytest.mark.parametrize("entry", ["../unexpected", "worker/../bad", "worker/other:stream", "worker/CON",
                                   "worker/dot./name", "alas/log/sensitive", "alas/config/alas.json",
                                   "C:/worker/python.exe", "worker\\bad", "WORKER/bin/unsafe"])
def test_zip_owns_no_user_data(tmp_path, entry):
    with ZipFile(tmp_path / "unsafe.zip", "w") as z:
        member = ZipInfo(entry)
        member.filename = entry  # Avoid Windows normalizing backslashes before the test.
        z.writestr(member, b"test")
    with pytest.raises(ConsoleError):
        c.unpack(tmp_path / "unsafe.zip", tmp_path / "stage")


def test_archive_alias_rejected(tmp_path):
    with ZipFile(tmp_path / "unsafe.zip", "w") as z:
        for name in ("worker/one", "worker/OnE"):
            z.writestr(name, b"test")
    with pytest.raises(ConsoleError):
        c.unpack(tmp_path / "unsafe.zip", tmp_path / "stage")


def test_upgrades_preserve_accounts_logs_custom_settings_and_external_profiles(bundle):
    home, package = bundle
    runtime = home / "runtime"
    owned = home / "config" / KEY / "manifest.json"
    external = home / "config" / ("b" * 16) / "manifest.json"
    manifest = dict(schema="alas-headless.task-profile/v2", scheduler_config="alas_" + KEY,
                    python="old", alas_root=str(runtime / "alas"), auto_start=False, observer={})
    write(owned, manifest)
    write(external, dict(manifest, alas_root="external"))
    keep = [external, runtime / "alas/config/deploy.yaml", runtime / "alas/log/history.txt",
            runtime / "alas/config" / ("alas_" + KEY + ".json"), owned.parent / "runtime.json",
            owned.parent / "other-version.json", owned.parent / "operator-current.json"]
    for p in keep[1:]:
        write(p, {"value": 125})
    saved = {p: p.read_bytes() for p in keep}
    archive(package, "2.0.0")
    c.deploy(home, package, "2.0.0")
    assert json.loads(owned.read_bytes()) == dict(manifest, python=str(runtime / "worker/python.exe"))
    assert (runtime / "alas/alas.py").read_text() == "2.0.0"
    assert {p: p.read_bytes() for p in saved} == saved


def test_checked_payload_repairs_damaged_and_missing_modules(bundle, monkeypatch):
    home, package = bundle
    runtime = home / "runtime"
    original = c.unpack
    monkeypatch.setattr(c, "unpack", lambda *_: pytest.fail("unchanged runtime reinstalled"))
    c.deploy(home, package, "1.0.0")
    monkeypatch.setattr(c, "unpack", original)
    part = runtime / "alas/module/component.py"
    part.write_text("X.X.X")
    os.utime(part, (part.stat().st_atime, (runtime / c.RECEIPT).stat().st_mtime + 60))
    c.deploy(home, package, "1.0.0")
    assert part.read_text() == "1.0.0"
    part.unlink()
    c.deploy(home, package, "1.0.0")
    assert part.read_text() == "1.0.0"


def test_validation_error_rolls_back_code_and_manifest(bundle, monkeypatch):
    home, package = bundle
    runtime = home / "runtime"
    archive(package, "2.0.0")
    def fail(root):
        if root == runtime:
            raise ConsoleError("bad import")
    monkeypatch.setattr(c, "_validate", fail)
    with pytest.raises(ConsoleError, match="bad import"):
        c.deploy(home, package, "2.0.0")
    assert json.loads((runtime / c.RECEIPT).read_bytes())["version"] == "1.0.0"
    assert (runtime / "worker/python.exe").read_text() == "1.0.0"
    assert (runtime / "alas/module/component.py").read_text() == "1.0.0"
    assert not (runtime / c.JOURNAL).exists()


def test_interrupted_update_is_recovered_before_next_launch(bundle):
    home, package = bundle
    runtime = home / "runtime"
    stage = runtime / ".update-abcdefgh"
    names = ["runtime/worker", "runtime/alas/module", "runtime/alas/campaign"]
    for name in names:
        write(stage / "next" / name / "new", 2)
    write(runtime / c.JOURNAL, {"stage": stage.name, "units": names})
    for name in names[:2]:
        old = stage / "old" / name
        old.parent.mkdir(parents=True, exist_ok=True)
        (home / name).rename(old)
    (stage / "next" / names[0]).rename(home / names[0])
    c.deploy(home, package, "1.0.0")
    assert not (runtime / c.JOURNAL).exists()
    assert (runtime / "worker/python.exe").read_text() == "1.0.0"
    assert (runtime / "alas/module/component.py").read_text() == "1.0.0"


def test_never_replace_user_worker(tmp_path, monkeypatch):
    home = tmp_path / "home"
    path = home / "runtime/worker/custom"
    write(path, {})
    monkeypatch.setattr(c, "verify", lambda *_: {"version": "1.0.0", "driver": "a" * 40})
    with pytest.raises(ConsoleError, match="非托管"):
        c.deploy(home, tmp_path, "1.0.0")
    assert path.exists()


def test_busy_owner_blocks_replacement(bundle):
    home, package = bundle
    with (home / "runtime/alas/.scheduler-12345.owner").open("a+b") as lock:
        c.lock_scheduler(lock)
        with pytest.raises(ConsoleError, match="调度器"):
            c.deploy(home, package, "2.0.0")


def test_device_component_migration_requires_same_created_instance(bundle):
    home, _ = bundle
    folder = home / "config" / KEY
    machine = dict(kind="mumu", index=1, created="12345", manager="MuMuManager.exe")
    runtime = dict(package=sources.EN, serial="127.0.0.1:16384", adb="adb.exe", backend="external-adb")
    observer = dict(sha256=mu.HOST_SHA, revision="d" * 40)
    record = dict(machine, id="123", androidVersion="15.0", runtime=runtime, observer=observer,
                  systemAngle={"clients": [sources.EN], "guest": True})
    write(home / "devices.json", {"devices": {"123": record}})
    write(folder / "runtime.json", runtime)
    write(folder / "manifest.json", dict(schema="alas-headless.task-profile/v2", scheduler_config="alas_" + KEY,
          python="old", alas_root=str(home / "runtime/alas"), device_id="123", machine=machine,
          scheduler_en_restart_profile="en-profile.json", observer=observer))
    en = dict(config="alas_" + KEY, serial=runtime["serial"], driver_revision=observer["revision"], server="kept",
              hashes=dict(angle=mu.HOST_SHA, guest_egl=mu.RESTORE_ONLY_SHA), mumu=dict(index=1, created="12345"))
    write(folder / "en-profile.json", en)
    doc = {"driver": "e" * 40}
    profile = "config/" + KEY + "/en-profile.json"
    migrated = c._migrations(home, doc)[profile]
    assert migrated["server"] == "kept" and migrated["hashes"]["guest_egl"] == mu.GUEST_SHA
    record["created"] = "other"
    write(home / "devices.json", {"devices": {"123": record}})
    assert profile not in c._migrations(home, doc)


def test_unknown_installed_egl_is_never_replaced(tmp_path):
    from unittest.mock import Mock
    with pytest.raises(ConsoleError):
        mumu_update._replace_guest({}, Mock(), tmp_path / "missing", "a" * 64)



@pytest.mark.parametrize("case", ["current", "changed", "retired", "guest", "busy", "host"])
def test_mumu_reconcile_only_replaces_known_owned_idle_component(tmp_path, monkeypatch, case):
    from types import SimpleNamespace as NS
    from unittest.mock import Mock
    update = mumu_update
    (tmp_path / "python/alas_headless").mkdir(parents=True)
    (tmp_path / "python/alas_headless/_desktop_build.py").touch()
    monkeypatch.setattr(update, "ROOT", tmp_path)
    r = dict(package=sources.EN, serial="127.0.0.1:16384")
    b = NS(local_profile={"observer": {"sha256": mu.HOST_SHA}},
           desktop_machine={"runtime": r}, serial=r["serial"], package=r["package"],
           _read_angle_settings=lambda: {}, _expected_angle_settings=lambda: {})
    item = {"systemAngle": {"clients": [b.package], "guest": True}}
    monkeypatch.setattr(update, "target", lambda *_: item)
    monkeypatch.setattr(update.device, "current_pid", lambda *_: 31 if case == "busy" else None)
    monkeypatch.setattr(update.device, "package_path", lambda *_: mu.APK)
    monkeypatch.setattr(update.angle_routes, "matches", lambda *_: True)
    monkeypatch.setattr(update.angle_routes, "entries", lambda *_: {b.package: "angle"})
    monkeypatch.setattr(mu, "_target", lambda *_: None)
    monkeypatch.setattr(mu, "_settings", lambda *_: (False, True))
    monkeypatch.setattr(mu, "_idle", lambda *_: None)
    monkeypatch.setattr(mu, "_identity", lambda *_: ("game", "uid"))
    visitor, installer = Mock(), Mock()
    monkeypatch.setattr(update, "_replace_guest", visitor)
    monkeypatch.setattr(update, "_replace_host", installer)
    old_guest, old_host = "b" * 64, "c" * 64
    monkeypatch.setattr(update, "GUESTS", {old_guest})
    monkeypatch.setattr(update, "HOSTS", {old_host})
    guest = {"retired": mu.RESTORE_ONLY_SHA, "guest": old_guest, "busy": old_guest, "changed": "a" * 64}
    values = {mu.EGL: guest.get(case, mu.GUEST_SHA), mu.APK: old_host if case == "host" else mu.HOST_SHA}
    monkeypatch.setattr(mu, "_sha", lambda _, path: values[path])
    if case in ("changed", "busy"):
        with pytest.raises(ConsoleError):
            update.reconcile(b, tmp_path, print)
    else:
        update.reconcile(b, tmp_path, print)
    assert visitor.call_count == int(case in ("guest", "retired"))
    assert installer.call_count == int(case == "host")


@pytest.mark.parametrize("broken", [False, True])
def test_guest_replacement_retains_platform_and_reverts_failed_verification(tmp_path, monkeypatch, broken):
    from contextlib import nullcontext

    guest = tmp_path / "libEGL.so"
    guest.write_bytes(b"updated")
    monkeypatch.setattr(mu, "GUEST_SHA", sources.digest(guest))
    files = {mu.EGL: mu.RESTORE_ONLY_SHA, mu.PLATFORM: mu.PLATFORM_SHA, "/system/lib64/libnb.so": mu.BRIDGE_SHA}
    def shell(_, command, write=False):
        parts = command.split()
        if parts[0] == "realpath":
            return parts[1]
        assert write
        if command.startswith("cp -p "):
            files[parts[3]] = files[parts[2]]
        elif command.startswith("mv -f "):
            files[parts[3]] = files.pop(parts[2])
        else:
            pytest.fail(command)
    monkeypatch.setattr(mu, "_root", lambda *_: nullcontext())
    monkeypatch.setattr(mu, "_exists", lambda _, path: path in files)
    monkeypatch.setattr(mu, "_sha", lambda _, path: files[path])
    monkeypatch.setattr(mu, "_shell", shell)
    monkeypatch.setattr(mu, "_push", lambda _, file, path, sha: files.update({path: sources.digest(file)}))
    if broken:
        def reject(_):
            raise ConsoleError("failed verification")
        monkeypatch.setattr(mu, "verify_guest", reject)
        with pytest.raises(ConsoleError, match="failed verification"):
            mumu_update._replace_guest({}, None, guest, mu.RESTORE_ONLY_SHA)
    else:
        mumu_update._replace_guest({}, None, guest, mu.RESTORE_ONLY_SHA)
    assert files[mu.EGL] == (mu.RESTORE_ONLY_SHA if broken else mu.GUEST_SHA)
    assert files[mu.PLATFORM] == mu.PLATFORM_SHA
