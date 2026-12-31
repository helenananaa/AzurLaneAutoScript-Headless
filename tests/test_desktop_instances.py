"""The desktop library never needs an ALAS profile to manage a device."""
from __future__ import annotations

import copy
import io
import hashlib
import json
import tarfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from alas_headless.console.files import Bundle, ConsoleError
from alas_headless.instances import (
    device, emulators, en_download, host, library, operations, packages, resources, sources, templates, workspace,
)
from tests.test_standalone_instances import instance as instance, standalone as standalone, signed, state, submit, read, write

ADDRESS = "127.0.0.1:58530"
MU = dict(index=0, name="MuMu CN", online=True, version="12", serial=ADDRESS, created="1006")


def template(c, name="日常", **spec):
    return submit(c, dict(action="template", name=name, **spec))


def active(w):
    return Bundle.load(w.entries[w.active][1])


def test_delete_profile_preserves_neighbors_and_handles_empty_library(standalone):
    c = signed(standalone)
    first = template(c)["active"]
    original = active(standalone)[0]
    second = template(c, "活动", mode="copy", source=first)["active"]
    neighbor = active(standalone)[0]
    logs = original.root / "log"
    logs.mkdir(exist_ok=True)
    daily = [logs / f"{day}_{original.name}.txt" for day in ("2026-12-20", "2026-12-21")]
    journal = original.directory / "cn-exchanges" / original.name
    journal.mkdir(parents=True)
    for path in [*daily, journal / "task.pending.json", original.directory / "operator-current.json",
                 original.directory / "operator-tui-123.json", original.directory / "operator-tui-123.monitor.json",
                 original.directory / "other-version.json", original.directory / "en-profile.json",
                 original.directory / ("prior-session-" + "b" * 32 + ".json")]:
        path.write_text("{}")
    kept = [logs / "2026-12-21_debug.txt", logs / f"2026-12-21_{neighbor.name}.txt",
            logs / f"2026-12-21_{original.name}_copy.txt", logs / f"notes_{original.name}.txt"]
    for path in kept:
        path.write_text("keep")
    last = template(c, "周常")["active"]
    channel = standalone.hub.at(0)
    result = submit(c, dict(action="deleteProfile", id=first))
    assert result["active"] == last and standalone.hub.at(0) is channel
    assert not original.config_path.exists()
    assert not original.directory.exists() and not any(path.exists() for path in daily)
    assert all(path.read_text() == "keep" for path in kept)
    assert neighbor.config_path.is_file() and not list(original.directory.parent.glob(".deleting-*"))
    assert submit(c, dict(action="deleteProfile", id=last))["active"] == second
    assert active(standalone)[0].config_path.is_file()
    assert submit(c, dict(action="deleteProfile", id=second))["profiles"] == []
    assert not c.get("/api/bootstrap").json()["labels"]
    assert not workspace.Workspace(standalone.home).entries
    assert template(c)["active"] != first


def test_delete_profile_rejects_stale_ids_and_rolls_back_write_failure(standalone, monkeypatch):
    c = signed(standalone)
    key = template(c)["active"]
    bundle = active(standalone)[0]
    saved = bundle.config_path.read_bytes()
    log = bundle.root / "log" / f"2026-12-21_{bundle.name}.txt"
    log.parent.mkdir(exist_ok=True)
    log.write_text("preserved")
    submit(c, dict(action="deleteProfile", id="f" * 16), False)
    def fail(*args, **kwargs):
        raise ConsoleError("无法保存配置列表")
    monkeypatch.setattr(standalone, "_persist", fail)
    result = submit(c, dict(action="deleteProfile", id=key), False)
    assert result["active"] == key and bundle.config_path.read_bytes() == saved
    assert active(standalone)[0] == bundle and log.read_text() == "preserved"
    assert not list(bundle.directory.parent.glob(".deleting-*"))
    assert not (bundle.directory / "deleted-config.json").exists()


def test_delete_profile_leaves_unrelated_files_and_uses_directory_identity(standalone):
    c = signed(standalone)
    template(c)
    bundle = active(standalone)[0]
    key = "b" * 16
    standalone._persist(active=key, entries={key: ("迁移模板", bundle.directory)})
    keep = bundle.directory / "notes.txt"
    keep.write_text("keep")
    output = bundle.directory / "operator-agent-a.json"
    output.touch()
    submit(c, dict(action="deleteProfile", id=key))
    assert keep.read_text() == "keep" and not output.exists()
    assert not bundle.config_path.exists() and not (bundle.directory / "manifest.json").exists()


def test_delete_profile_excludes_setup_poll_while_files_are_staged(standalone, monkeypatch):
    c = signed(standalone)
    key = template(c)["active"]
    bundle = active(standalone)[0]
    persist = standalone._persist
    observations = []

    def poll():
        acquired = standalone.lock.acquire(blocking=False)
        try:
            observations.append(acquired)
        finally:
            if acquired:
                standalone.lock.release()

    def while_staged(**changes):
        assert standalone.active == key and not bundle.config_path.exists()
        reader = threading.Thread(target=poll)
        reader.start()
        reader.join(timeout=3)
        return persist(**changes)

    monkeypatch.setattr(standalone, "_persist", while_staged)
    result = submit(c, dict(action="deleteProfile", id=key))
    assert observations == [False]
    assert not result["profiles"] and not result["problem"]


def test_delete_profile_rolls_back_locked_log(standalone, monkeypatch):
    c = signed(standalone)
    key = template(c)["active"]
    bundle = active(standalone)[0]
    log = bundle.root / "log" / f"2026-12-21_{bundle.name}.txt"
    log.parent.mkdir(exist_ok=True)
    log.write_text("locked")
    rename = Path.rename
    def locked(path, target):
        if path == log:
            raise PermissionError("busy")
        return rename(path, target)
    monkeypatch.setattr(Path, "rename", locked)
    submit(c, dict(action="deleteProfile", id=key), False)
    assert active(standalone)[0] == bundle and log.read_text() == "locked"
    assert not list(bundle.directory.parent.glob(".deleting-*"))


def test_delete_external_default_only_detaches_it(standalone, tmp_path):
    template(signed(standalone))
    bundle = active(standalone)[0]
    seed = workspace.ManagedInstance("旧默认", bundle.directory)
    home = tmp_path / "other"
    other = workspace.Workspace(home, seed, fallback=True)
    submit(signed(other), dict(action="deleteProfile", id=other.active))
    assert not workspace.Workspace(home, seed, fallback=True).entries
    assert bundle.config_path.is_file() and active(standalone)[0] == bundle


def test_delete_profile_preserves_shared_native_config(standalone, tmp_path):
    c = signed(standalone)
    key = template(c)["active"]
    bundle = active(standalone)[0]
    alias = tmp_path / "imported"
    alias.mkdir()
    for filename in ("manifest.json", "runtime.json"):
        (alias / filename).write_bytes((bundle.directory / filename).read_bytes())
    standalone._persist(entries={**standalone.entries, "c" * 16: ("外部", alias)})
    result = submit(c, dict(action="deleteProfile", id=key))
    assert result["active"] == "c" * 16
    assert active(standalone)[0].config_path == bundle.config_path
    assert bundle.config_path.is_file()


@pytest.fixture
def devices(standalone, monkeypatch):
    mock = Mock(events=[], records=[MU.copy()])
    monkeypatch.setattr(host, "devices", lambda _: [{"serial": ADDRESS, "state": "device"}])
    monkeypatch.setattr(emulators, "mumu_manager", lambda _: standalone.home / "MuMuManager.exe")
    monkeypatch.setattr(emulators, "mumu_list", lambda _: mock.records)
    monkeypatch.setattr(emulators, "capabilities", lambda *args: dict(
        available=["avd", "redroid"], distro="Ubuntu", distros=["Ubuntu"], port=5584, projects=[],
        reasons={"kvm": "no /dev/kvm"}))
    monkeypatch.setattr(emulators, "avd_spec", lambda src, spec, key, reserved, storage: dict(
        avd="alas_" + key, port=5558, sdk="fixture", avdHome=str(storage or src.home)))
    monkeypatch.setattr(operations, "detect_client", lambda *_: "cn")

    def handler(item, operation, selected, progress, persist, *, origin=None, watch=None):
        mock.events.append((item["id"], operation, origin["id"] if origin else None))
        item["pending"] = False
        if operation == "enable":
            item.update(null=True, observer=library.observer(selected))
        return dict(action=operation, state="device", steps=[], message="ok", ready=False)

    monkeypatch.setattr(operations, "operate", handler)
    return mock


def add(c, client="cn", name="国服", **extra):
    submit(c, {"action": "inventory"})
    return submit(c, dict(action="machine", kind="mumu", client=client, index=0, name=name, serial=ADDRESS, **extra))


def test_library_before_template_import_and_copy(standalone, devices, tmp_path, monkeypatch):
    w = standalone
    c = signed(w)
    current = add(c)
    assert not current["profiles"] and not current["connection"] and not current["candidates"]
    key = current["machines"][0]["id"]
    assert devices.events == [(key, "check", None)]
    assert workspace.Workspace(w.home).library.get(key)["runtime"]["serial"] == ADDRESS
    page = template(c)
    assert page["connection"]["backend"] == "unbound"
    first = page["active"]
    bundle, data = active(w)
    assert bundle.serial == "auto" and data["Alas"]["Emulator"]["Serial"] == "auto"
    view = w.hub.at(0).instance.snapshot()
    assert view.can_edit and not view.can_start
    selected = submit(c, dict(action="bind", device=key, server="cn_android-1", autoStart=False, cleanup=True))
    conn = selected["connection"]
    assert conn["serial"] == ADDRESS and conn["server"] == "cn_android-1" and not conn["autoStart"] and conn["cleanup"]
    bundle, data = active(w)
    m = read(bundle.directory / "manifest.json")
    assert m["schema"] == templates.SCHEMA and m["device_id"] == key and m["machine"]["created"] == "1006"
    assert m["scheduler_cn_login_server"] == "巴巴罗萨"
    assert data["Alas"]["Emulator"]["ServerName"] == "cn_android-1"
    data["Alas"]["Error"]["OnePushConfig"] = "private user secret"
    data["Hard"]["Scheduler"]["Enable"] = True
    write(bundle.config_path, data)
    second = template(c, "活动", mode="copy", source=first)
    copy_bundle, copied = active(w)
    assert copied["Hard"]["Scheduler"]["Enable"]
    assert copy_bundle.config_path != bundle.config_path and copy_bundle.root == bundle.root
    assert copied["Alas"]["Error"]["OnePushConfig"] != "private user secret"
    assert second["connection"]["device"] == "" and not second["connection"]["serial"]
    imported = tmp_path / "旧配置.json"
    incoming = dict(data, FutureTask={"Scheduler": {"Enable": False, "Command": "FutureTask"},
                                     "Options": {"CustomFilter": "test", "OnePushConfig": "private user secret"}})
    write(imported, incoming)
    monkeypatch.setattr(sources, "local_pick", lambda kind: imported)
    file = submit(c, dict(action="pick", kind="config"))["imported"]
    third = template(c, "导入", mode="import", importId=file["id"])
    assert third["imported"] == {"id": "", "name": ""}
    assert not third["connection"]["device"] and not third["connection"]["notification"]
    assert "private user secret" not in json.dumps(third)
    assert active(w)[1]["Hard"]["Scheduler"]["Enable"]
    imported_bundle, native = active(w)
    assert "FutureTask" not in native
    retained = read(imported_bundle.directory / "other-version.json")
    assert retained["FutureTask"]["Options"] == {"CustomFilter": "test"}
    assert "Alas" not in retained and "private user secret" not in json.dumps(retained)
    assert read(imported) == incoming and data == read(bundle.config_path)
    fail = submit(c, {"action": "manage", "target": key, "operation": "forget"}, False)
    assert "解除连接" in fail["job"]["message"]
    submit(c, dict(action="switch", id=first))
    assert active(w)[0].serial == ADDRESS
    submit(c, dict(action="bind", server="disabled"))
    assert active(w)[0].backend == "unbound" and active(w)[1]["Hard"]["Scheduler"]["Enable"]
    assert not submit(c, dict(action="manage", target=key, operation="forget"))["machines"]


def test_new_from_device_keeps_source_and_does_not_copy_templates(standalone, devices, monkeypatch):
    # MuMu and the desktop folder picker belong to the Windows source workflow.
    monkeypatch.setattr(host, "NATIVE", False)
    c = signed(standalone)
    key = add(c)["machines"][0]["id"]
    source = standalone.library.get(key)
    monkeypatch.setattr(sources, "local_pick", lambda kind: standalone.home)
    folder = submit(c, dict(action="pick", kind="folder"))["storage"]
    result = submit(c, dict(action="machine", kind="avd", name="新机", source=key, game=True, reuse=True,
                            folder=folder["id"], null=True))
    new = result["machines"][1]["id"]
    assert not result["profiles"] and result["storage"]["id"] == ""
    assert result["machines"][1]["null"] and result["machines"][1]["serial"] == "emulator-5558"
    assert devices.events[1:] == [(new, "start", None), (new, "importGame", key), (new, "resources", key),
                                 (new, "enable", None)]
    assert standalone.library.get(key) == source
    missing = standalone.library.get(key, "en")
    missing["installed"] = False
    standalone.library.save(missing)
    invalid = submit(c, dict(action="machine", kind="redroid", name="wrong", client="en", game=True, source=key), False)
    assert "没有安装所选客户端" in invalid["job"]["message"] and len(invalid["machines"]) == 2


def test_mumu_offline_version_does_not_rebind(standalone, devices):
    c = signed(standalone)
    original = add(c)["machines"][0]
    devices.records[0].update(online=False, serial="", version="12.0")
    machine = submit(c, dict(action="inventory"))["machines"][0]
    assert machine["androidVersion"] == "12.0"
    assert machine["online"] is False
    assert machine["serial"] == original["serial"]
    devices.records[0].update(created="2000", version="15.0")
    assert submit(c, dict(action="inventory"))["machines"][0]["androidVersion"] == "12.0"


def test_mumu_follow_verified_identity_and_ignore_recycled_index(standalone, devices):
    c = signed(standalone)
    key = add(c)["machines"][0]["id"]
    template(c)
    submit(c, dict(action="bind", device=key, server="cn_android-0"))
    devices.records[0]["serial"] = "127.0.0.1:18521"
    result = submit(c, dict(action="scan"))
    assert result["connection"]["serial"] == result["machines"][0]["serial"] == "127.0.0.1:18521"
    assert active(standalone)[1]["Alas"]["Emulator"]["Serial"] == "127.0.0.1:18521"
    devices.records[0].update(serial=ADDRESS, created="2000")
    assert submit(c, dict(action="inventory"))["machines"][0]["serial"] == "127.0.0.1:18521"
    with pytest.raises(ConsoleError, match="重建"):
        emulators.mumu_record(standalone.library.get(key))


def test_manual_address_device_reference_and_legacy_migration(standalone, devices):
    w = standalone
    c = signed(w)
    submit(c, dict(action="create", mode="adb", name="旧运行包", serial="127.0.0.1:58441", connect=False))
    old, _ = active(w)
    before = [p.read_bytes() for p in (old.runtime_path, old.config_path, old.directory / "manifest.json")]
    submit(c, dict(action="scan"))
    result = submit(c, dict(action="bind", serial=ADDRESS, client="auto", server="cn_android-1"))
    assert w.library.get(result["connection"]["device"])["kind"] == "mumu"
    assert active(w)[0].directory != old.directory
    assert [p.read_bytes() for p in (old.runtime_path, old.config_path, old.directory / "manifest.json")] == before
    assert active(w)[0].serial == ADDRESS and read(active(w)[0].directory / "manifest.json")["auto_start"]


def test_device_update_refreshes_incomplete_observer(standalone, devices):
    w = standalone
    c = signed(w)
    key = add(c)["machines"][0]["id"]
    item = w.library.get(key)
    item["observer"] = {}
    w.library.save(item)
    template(c)
    submit(c, dict(action="bind", device=key))
    with pytest.raises(ConsoleError, match="组件"):
        w._start_check(active(w)[0])
    submit(c, dict(action="manage", target=key, operation="enable"))
    w._start_check(active(w)[0])
    item = w.library.get(key)
    item["login"] = {"id": "one"}
    w.library.save(item)
    with pytest.raises(ConsoleError, match="临时登录"):
        w._start_check(active(w)[0])


def test_no_account_credential_or_arbitrary_path_api(standalone):
    c = signed(standalone)
    for spec in (dict(action="machine", name="m", kind="adb", username="x", password="y"),
                 dict(action="bind", credential="secret"), dict(action="download", kind="custom", url="https://invalid"),
                 dict(action="manage", operation="login", target="f"*16, code="111111"),
                 dict(action="machine", kind="avd", name="v", folder=r"D:\Unchosen")):
        reply = c.post("/api/setup", json={"revision": state(c)["revision"], **spec})
        if reply.status_code == 200:
            for _ in range(100):
                if not state(c)["job"]["busy"]:
                    break
                time.sleep(.01)
            assert not state(c)["job"]["success"]
        else:
            assert reply.status_code in (400, 422)
    assert not standalone.library.items


def test_resources_reject_links_private_and_duplicate_paths(tmp_path):
    def archive(*entries):
        path = tmp_path / "cache.tar"
        with tarfile.open(path, "w") as out:
            for name in ["AssetBundles/x", "hashes.csv", "version.txt", *entries]:
                info = tarfile.TarInfo(name)
                if name.endswith("link"):
                    info.type, info.linkname = tarfile.SYMTYPE, "../other"
                else:
                    info.size = 1
                out.addfile(info, io.BytesIO(b"a"))
        return path
    assert resources.inspect_archive(archive("il2cpp/unity.ver", "hashes-live2d.csv"))[1] == 5
    for entry in ("AssetBundles/link", "AssetBundles/../account", "/data/data/game", "prefs", "hashes.csv"):
        with pytest.raises(ConsoleError):
            resources.inspect_archive(archive(entry))


def test_xapk_apks_unpack_only_installers_and_matching_obb(tmp_path):
    for ext in ("xapk","apks"):
        archive = tmp_path / ("game." + ext)
        with ZipFile(archive, "w") as out:
            out.writestr("dir/base.apk", b"base")
            out.writestr("split_config.arm64_v8a.apk", b"split")
            out.writestr("main.100." + sources.EN + ".obb", b"obb")
            out.writestr("info.json", b"ignore")
        with packages.unpack(archive, sources.EN) as (files, obbs):
            assert [p.read_bytes() for p in files] == [b"base", b"split"]
            assert obbs[0].read_bytes() == b"obb"
        assert not files[0].exists()
        with pytest.raises(ConsoleError, match="OBB"):
            with packages.unpack(archive, sources.CN):
                pytest.fail("wrong client")


def test_failed_loader_rolls_back_android_routing(monkeypatch):
    backend = Mock(package=sources.CN)
    before = {"angle_debug_package": None, "angle_gl_driver_selection_pkgs": None,
              "angle_gl_driver_selection_values": None, "show_angle_in_use_dialog_box": None}
    selected = dict(before, angle_debug_package=sources.ANGLE, angle_gl_driver_selection_pkgs=sources.CN,
                    angle_gl_driver_selection_values="angle", show_angle_in_use_dialog_box="0")
    current = before.copy()
    backend._read_angle_settings.side_effect = lambda: dict(current)
    backend._write_angle_setting.side_effect = current.__setitem__
    backend._expected_angle_settings.return_value = selected
    monkeypatch.setattr(device, "package_path", lambda *_: "base.apk")
    monkeypatch.setattr(operations, "_ensure_observer", lambda *args: None)
    monkeypatch.setattr(operations, "_close", lambda *args: None)
    monkeypatch.setattr(operations, "root_info", lambda *_: (False, True))
    monkeypatch.setattr(operations, "_probe", lambda *a, **kw: ("incompatible", "refused", None))
    item = {}
    with pytest.raises(operations.UnsupportedDriver, match="refused"):
        operations._enable(item, backend, {}, None, lambda *_: None, lambda *_: None)
    assert not item["null"] and current == before


def test_temp_login_returns_only_its_own_window(standalone, devices, monkeypatch):
    w = standalone
    c = signed(w)
    key = add(c)["machines"][0]["id"]
    item = w.library.get(key)
    item["login"] = {"id": "ticket"}
    w.library.save(item)
    gate = threading.Event()
    called = threading.Event()
    def submit_once(request):
        assert request.operation == "finishLogin" and request.target == key
        called.set()
    monkeypatch.setattr(w, "submit", submit_once)
    w._watch_login(copy.deepcopy(item), NS(wait=gate.wait))
    item["login"]["id"] = "reopened"
    w.library.save(item)
    gate.set()
    assert not called.wait(.08)
    w._watch_login(item, NS(wait=gate.wait))
    assert called.wait(2)


def test_first_template_prepares_native_deployment_once(standalone):
    c = signed(standalone)
    template(c)
    bundle, _ = active(standalone)
    deploy = bundle.root / "config/deploy.yaml"
    text = deploy.read_text(encoding="utf-8")
    assert "ReplaceAdb: false" in text and "AutoUpdate: false" in text
    assert f"AdbExecutable: {standalone._discover().adb.as_posix()}" in text
    deploy.write_text(text + "\n# user edit", encoding="utf-8")
    template(c, "测试二")
    assert deploy.read_text(encoding="utf-8").endswith("# user edit")


def test_independent_automatic_selection_and_closed_mumu(standalone, devices):
    c = signed(standalone)
    submit(c, dict(action="inventory"))
    first = submit(c, dict(action="machine", kind="adb", serial="127.0.0.1:5560",
                           name="ADB", client="auto"))
    assert first["machines"][0]["client"] == "cn" and not first["profiles"]
    devices.records[0]["online"] = False
    device_list = add(c)
    key = device_list["machines"][1]["id"]
    assert [(m, op) for m, op, _ in devices.events if m == key] == [(key, "start"), (key, "check")]


@pytest.mark.parametrize("available,uid,expected", [(False, "0", False), (True, "2000", False), (True, "0", True)])
def test_root_means_access_not_only_a_su_binary(available, uid, expected):
    b = Mock()
    b._adb.side_effect = lambda label, *a, **kw: NS(
        succeeded=True, stdout={
            "device-debug-mode": "0", "device-shell-user": "2000",
            "device-root-option": "/system/bin/su" if available else "", "device-root-user": uid,
        }[label])
    assert operations.root_info(b) == (False, expected)


def test_downloaded_en_requires_both_exact_payloads(tmp_path, monkeypatch):
    path = tmp_path / "release.xapk"
    apk, obb = b"official", b"expansion"
    d = en_download
    monkeypatch.setattr(d, "APK_SIZE", len(apk))
    monkeypatch.setattr(d, "OBB_SIZE", len(obb))
    monkeypatch.setattr(d, "APK_SHA", hashlib.sha256(apk).hexdigest())
    monkeypatch.setattr(d, "OBB_SHA", hashlib.sha256(obb).hexdigest())

    def write_zip(game, expansion, extra=False):
        with ZipFile(path, "w") as archive:
            archive.writestr(d.APK, game)
            archive.writestr(d.OBB, expansion)
            archive.writestr("manifest.json", b"{}")
            if extra:
                archive.writestr("installer.apk", b"bad")
        monkeypatch.setattr(d, "SIZE", path.stat().st_size)

    write_zip(apk, obb)
    d.verify(path)
    for a, b, extra in ((apk, obb[::-1], False), (apk[::-1], obb, False), (apk, obb, True)):
        write_zip(a, b, extra)
        with pytest.raises(ConsoleError):
            d.verify(path)


def test_resumable_download_skips_only_complete_pieces(tmp_path, monkeypatch):
    block = tmp_path / "000.part"
    block.write_bytes(b"1234")
    proc = Mock(side_effect=AssertionError("unexpected download"))
    monkeypatch.setattr(en_download.subprocess, "Popen", proc)
    en_download._range(Path("curl.exe"), block, 0, 4, threading.Event())
    proc.assert_not_called()
    with pytest.raises(AssertionError, match="unexpected download"):
        en_download._range(Path("curl.exe"), block, 0, 5, threading.Event())


def test_android_sync_uses_complete_tar_blocks_and_verifies_staged_files(monkeypatch, tmp_path):
    path = tmp_path / "transfer.tar"
    files = {"AssetBundles/main": b"\x1a", "il2cpp/unity.ver": b"abc", "hashes.csv": b"z", "version.txt": b"42"}
    with tarfile.open(path, "w") as archive:
        for name, data in files.items():
            item = tarfile.TarInfo(name)
            item.size = len(data)
            archive.addfile(item, io.BytesIO(data))
    _, total, token = resources.inspect_archive(path, include_manifest=True)
    assert total == 7
    expected = "\n".join(sorted(f"{len(v)} {k}" for k, v in files.items())) + "\n"
    assert token == hashlib.sha256(expected.encode()).hexdigest()
    backend = NS(package=sources.CN, _adb=Mock())
    folder = f"/sdcard/Android/data/{sources.CN}/files/.alas-new-" + "a" * 32
    owner = ("su 0 ", "10055")
    stream = Mock()
    monkeypatch.setattr(resources, "_send_block", stream)
    monkeypatch.setattr(resources, "_owner", lambda _: owner)
    monkeypatch.setattr(resources.time, "sleep", lambda _: None)
    commands = []

    def shell(_, cmd, timeout=10):
        commands.append(cmd)
        if "sort | sha256sum" in cmd:
            return token + "  -"
        if "realpath" in cmd:
            return cmd.split()[-1]
        if "stat -c '%u" in cmd:
            return "10055:1078:660"
        return ""

    monkeypatch.setattr(resources, "_shell", shell)
    resources._receive(backend, path, folder, owner, lambda _: None, token)
    assert stream.call_args.args[1] == folder and stream.call_args.args[3] == sources.digest(stream.call_args.args[2])
    with tarfile.open(stream.call_args.args[2], "r:") as out:
        assert {item.name: out.extractfile(item).read() for item in out} == files
    assert any("xargs -0 -n 96 chmod 0660" in command for command in commands)
    with pytest.raises(ConsoleError, match="文件名或大小"):
        resources._verify_files(backend, folder, "f"*64)


def test_new_machine_retains_failure_for_retry(standalone, devices, monkeypatch):
    c = signed(standalone)

    def fail(item, operation, selected, progress, persist, **kw):
        if operation == "enable":
            raise operations.UnsupportedDriver("不支持此驱动")
        item["pending"] = False
        return {"action": operation, "state": "device", "message": "ok", "ready": False, "steps": []}

    monkeypatch.setattr(operations, "operate", fail)
    out = submit(c, dict(action="machine", kind="avd", name="保留", null=True), False)
    assert len(out["machines"]) == 1 and out["machines"][0]["driverRefused"]
    assert out["machines"][0]["report"]["state"] == "incompatible"


def test_native_en_selected_server_matches_the_installed_alas_options(tmp_path, monkeypatch):
    from tests.test_en_restart import settings, views
    from alas_headless.adapter.en_restart import EnRestart, login_surface

    meta, runtime, config, revision = settings()
    runtime.local_profile = {"alas_root": str(tmp_path)}
    monkeypatch.setattr(sources, "server_choices", lambda *args: [
        {"id": "disabled", "label": "当前"}, {"id": "en-0", "label": "[EN] Avrora"}])
    for server, label in (("en-0", "Avrora"), ("disabled", "")):
        meta.update(server=label, server_id=server)
        config["Alas"]["Emulator"]["ServerName"] = server
        owner = EnRestart.from_config(meta, runtime, config, revision, native_schedule=True)
        assert owner.server == label
        assert login_surface(*views("Avrora"), owner.server) == "server"
        meta["server"] = "Washington"
        with pytest.raises(ValueError):
            EnRestart.from_config(meta, runtime, config, revision, native_schedule=True)


@pytest.mark.parametrize("running,auto_start,cleanup", [(True, False, True), (False, True, True), (False, True, False)])
def test_scheduler_manages_only_machines_it_booted(running, auto_start, cleanup, monkeypatch):
    from tests.test_original_scheduler_strategy_copy import module

    item = {"kind": "avd", "avd": "test"}
    backend = Mock(serial="emulator-5558", local_profile={"auto_start": auto_start, "auto_stop": cleanup},
                   desktop_machine=item)
    backend.existing_project.return_value = {}
    backend.start.return_value = {"serial": backend.serial}
    backend.wait_android_ready.return_value = {"boot_completed": True}
    start, stop, verify = Mock(return_value=backend.serial), Mock(), Mock()
    monkeypatch.setattr(emulators, "running", lambda _: running)
    monkeypatch.setattr(emulators, "start", start)
    monkeypatch.setattr(emulators, "stop", stop)
    monkeypatch.setattr(operations, "check_target", verify)
    monkeypatch.setattr(device, "check_ready_for_launch", lambda *_: None)
    record = {}
    with module.managed_project(backend, record):
        verify.assert_called_once_with(item)
    assert start.called == (not running)
    assert stop.called == (cleanup and not running)
    assert record["cleanup_completed"]


def test_block_transfer_retries_only_after_identifying_same_stage(tmp_path, monkeypatch):
    backend = Mock()
    checksum = "a" * 64
    calls = []

    def adb(label, args, **kwargs):
        calls.append(label)
        succeeds = label != "resource-verify" or calls.count("resource-verify") == 2
        return NS(succeeded=succeeds, stdout=checksum + " " + args[-1])

    backend._adb.side_effect = adb
    monkeypatch.setattr(resources.time, "sleep", lambda _: None)
    monkeypatch.setattr(device, "current_pid", lambda _: None)
    messages = []
    resources._send_block(backend, "/guest/stage", tmp_path / "b", checksum, "/guest/transfer", messages.append)
    assert calls == ["resource-chunk", "resource-verify", "resource-files", "resource-chunk",
                     "resource-verify", "resource-expand"]
    assert "当前分段" in messages[0]
    calls.clear()
    monkeypatch.setattr(device, "current_pid", lambda _: 66)
    with pytest.raises(ConsoleError, match="已启动"):
        resources._send_block(backend, "/guest/stage", tmp_path / "b", checksum, "/guest/transfer", messages.append)
    assert calls == ["resource-chunk", "resource-verify"]


def test_archive_blocks_preserve_boundaries_and_payloads(tmp_path):
    path = tmp_path / "many.tar"
    expected = {}
    with tarfile.open(path, "w", format=tarfile.GNU_FORMAT) as archive:
        for i, length in enumerate([0, 1, 512, 513, 3073, 63, 1]):
            name = "AssetBundles/" + str(i) + ("a" * 140 if i == 2 else "")
            item = tarfile.TarInfo(name)
            item.size = length
            expected[name] = bytes([i]) * length
            archive.addfile(item, io.BytesIO(expected[name]))
    blocks = list(resources._blocks(path, 2048))
    assert len(blocks) >= 3
    actual = {}
    for start, end in blocks:
        with tarfile.open(fileobj=io.BytesIO(path.read_bytes()[start:end] + bytes(1024))) as block:
            for item in block:
                assert item.name not in actual
                actual[item.name] = block.extractfile(item).read()
    assert actual == expected


def test_transfer_cleanup_can_never_remove_an_original_or_backup():
    backend = Mock(package=sources.CN)
    root = f"/sdcard/Android/data/{sources.CN}/files"
    for path in (root, root + "/AssetBundles", root + "/.alas-before-" + "0"*32, root + "/.alas-new-x",
                 "/data/local/tmp", "/sdcard/Android/data/other/files/.alas-new-" + "1"*32):
        with pytest.raises(ConsoleError, match="清理"):
            resources._discard_stage(backend, path)
    backend._adb.assert_not_called()
    backend._adb.side_effect = [NS(succeeded=False), NS(succeeded=True, stdout="present"), NS(succeeded=True)]
    resources._discard_stage(backend, root + "/.alas-new-" + "2"*32)
    assert [call.args[0] for call in backend._adb.call_args_list] == [
        "resource-cleanup", "resource-scratch-status", "resource-cleanup"]


def test_verified_upload_can_finish_after_a_lost_acknowledgement(tmp_path):
    backend = Mock()
    checksum = "f" * 64
    backend._adb.side_effect = [
        NS(succeeded=False), NS(succeeded=True, stdout=checksum + "  /temp/block.tar"), NS(succeeded=True)]
    resources._send_block(backend, "/stage", tmp_path / "b", checksum, "/temp", lambda *_: None)
    assert [call.args[0] for call in backend._adb.call_args_list] == [
        "resource-chunk", "resource-verify", "resource-expand"]


def test_kvm_file_transport_requires_the_same_guest_and_fresh_transfer_directory(tmp_path, monkeypatch):
    name = "alas_" + "a"*16
    item = dict(kind="kvm", distro="Ubuntu", linuxSdk="/home/test/sdk", port=5560, avd=name,
                runtime={"serial": "127.0.0.1:5561"})
    linux = Mock(return_value=name)
    push = Mock()
    monkeypatch.setattr(host, "linux", linux)
    monkeypatch.setattr(emulators, "run", push)
    monkeypatch.setattr(emulators, "wsl_path", lambda *_: "/home/test/file.tar")
    target = "/data/local/tmp/alas-assets-" + "e"*32 + "/block.tar"
    monkeypatch.setattr(host, "NATIVE", True)
    assert emulators.local_kvm_upload(item) is None  # native Linux uses ADB directly
    monkeypatch.setattr(host, "NATIVE", False)
    upload = emulators.local_kvm_upload(item)
    assert upload(tmp_path / "test.tar", target)
    assert "emulator-5560" in push.call_args.args[0] and target == push.call_args.args[0][-1]
    with pytest.raises(ConsoleError):
        upload(tmp_path / "test.tar", "/sdcard/not-a-stage")
    linux.return_value = "another_guest"
    with pytest.raises(ConsoleError):
        upload(tmp_path / "test.tar", target)
    with pytest.raises(ConsoleError):
        emulators.local_kvm_upload(item)
    assert push.call_count == 1


def test_dual_clients_one_device_and_independent_alarms(standalone, devices, monkeypatch):
    w = standalone
    root = w.home / "runtime/alas/module/config"
    args = read(root / "argument/args.json")
    args["Alas"]["Emulator"]["ServerName"]["option"].append("en-3")
    write(root / "argument/args.json", args)
    labels = read(root / "i18n/zh-CN.json")
    labels["Emulator"]["ServerName"]["en-3"] = "[美服] Washington"
    write(root / "i18n/zh-CN.json", labels)
    c = signed(w)
    key = add(c, name="美服")["machines"][0]["id"]
    first = template(c, "国服计划")["active"]
    submit(c, dict(action="bind", client="cn", device=key, server="cn_android-1"))
    cn, _ = active(w)
    original = cn.config_path.read_bytes()
    second = template(c, "美服计划")["active"]
    submit(c, dict(action="bind", client="en", device=key, server="en-3"))
    en, _ = active(w)
    assert cn.serial == en.serial == ADDRESS and cn.package == sources.CN and en.package == sources.EN
    assert read(en.runtime_path)["component"].startswith(sources.EN + "/")
    assert cn.config_path.read_bytes() == original
    assert "scheduler_cn_login_server" not in read(en.directory / "manifest.json")
    rejected = submit(c, dict(action="bind", client="en", device=key, server="cn_android-1"), False)
    assert rejected["connection"]["server"] == "en-3"
    # Simulate client operations against one endpoint; the SDK/installer is isolated.
    def operation(item, op, *args, **kwargs):
        package = item["runtime"]["package"]
        item.update(installed=True, null=package == sources.CN)
        return dict(action=op, message=package, state="device", steps=[], ready=False)
    monkeypatch.setattr(operations, "operate", operation)
    for client in ("en", "cn"):
        result = submit(c, dict(action="manage", target=key, operation="check", client=client))
    assert result["connection"]["package"] == sources.EN
    assert len(result["machines"]) == 1
    apps = result["machines"][0]["clients"]
    assert apps["cn"]["null"] and not apps["en"]["null"]
    assert apps["cn"]["report"]["message"] == sources.CN
    assert apps["en"]["report"]["message"] == sources.EN
    assert submit(c, dict(action="switch", id=first))["connection"]["server"] == "cn_android-1"
    assert submit(c, dict(action="switch", id=second))["connection"]["server"] == "en-3"
    stored = read(w.library.path)["devices"][key]
    assert not {"package", "component"}.intersection(stored["runtime"])
    assert not {"null", "original", "report", "enProfile"}.intersection(stored)
    reopened = workspace.Workspace(w.home)
    assert reopened.library.public()["machines"][0]["clients"] == apps


def test_migrate_one_client_preserves_login_and_route(tmp_path):
    key = "d" * 16
    old = {"id": key, "name": "国服", "kind": "adb",
           "runtime": host.external_config(ADDRESS, "adb.exe", sources.EN),
           "null": True, "original": {"angle_debug_package": None}, "login": {"id": "ticket"},
           "report": {"installed": True, "state": "ready"}}
    path = write(tmp_path / "devices.json", {"schema": library.PREVIOUS, "devices": {key: old}})
    snapshot = path.read_bytes()
    store = library.Library(tmp_path)
    assert path.read_bytes() == snapshot
    assert store.get(key, "en")["login"]["client"] == "en"
    assert store.get(key, "en")["null"]
    assert "null" not in store.get(key, "cn")
    store.save(store.get(key, "cn"))
    assert read(path)["schema"] == library.VERSION
    assert library.Library(tmp_path).get(key, "en")["original"] == old["original"]


@pytest.mark.parametrize("order", [("cn", "en"), ("en", "cn")])
def test_android_routes_independent_enable_restore_and_login(order, monkeypatch):
    from alas_headless import angle_routes as ar
    original = {ar.DRIVER: None, ar.PACKAGES: "org.example.game", ar.VALUES: "native", ar.DIALOG: "1"}
    current = dict(original)
    devices = {}
    items = {}
    monkeypatch.setattr(operations, "_ensure_observer", lambda *a: None)
    monkeypatch.setattr(operations, "_close", lambda *a: None)
    monkeypatch.setattr(operations, "root_info", lambda *a: (True, True))
    monkeypatch.setattr(operations, "_probe", lambda *a, **kw: ("ready", "ok", None))
    monkeypatch.setattr(operations, "observer", lambda _: {"sha256": "a" * 64})
    monkeypatch.setattr(device, "verify_angle", lambda *a: None)
    monkeypatch.setattr(device, "package_path", lambda *a: "/base.apk")
    monkeypatch.setattr(device, "current_pid", lambda *a: 42)
    monkeypatch.setattr(device, "show_login", lambda *a: True)
    for name, package in library.PACKAGES.items():
        b = devices[name] = Mock(package=package)
        b._read_angle_settings.side_effect = lambda: dict(current)
        b._write_angle_setting.side_effect = current.__setitem__
        b._expected_angle_settings.return_value = {
            ar.DRIVER: sources.ANGLE, ar.PACKAGES: package, ar.VALUES: "angle", ar.DIALOG: "0"}
        item = items[name] = {"enProfile": True, "angleBaseline": original}
        operations._enable(item, b, {}, None, lambda *_: None, lambda *_: None)
    assert all(ar.matches(current, b._expected_angle_settings()) for b in devices.values())
    a, b = order
    both = dict(current)
    operations._login(items[a], devices[a], {}, NS(mirror=True), lambda *_: None)
    assert not ar.matches(current, devices[a]._expected_angle_settings())
    assert ar.matches(current, devices[b]._expected_angle_settings())
    operations._finish(items[a], devices[a], {})
    assert current == both
    operations.restore(items[a], devices[a])
    assert ar.matches(current, devices[b]._expected_angle_settings())
    operations.restore(items[b], devices[b])
    assert current == original


def test_routes_reject_ambiguous_pairs():
    from alas_headless import angle_routes as ar
    expected = {ar.DRIVER: sources.ANGLE, ar.PACKAGES: sources.CN, ar.VALUES: "angle", ar.DIALOG: "0"}
    for values in ("angle", "angle,native"):
        bad = {**expected, ar.PACKAGES: f"{sources.CN},{sources.CN}", ar.VALUES: values}
        assert not ar.matches(bad, expected)
        with pytest.raises(ValueError):
            ar.enable(bad, expected)


def test_install_both_games_and_update_only_one(standalone, devices, monkeypatch, tmp_path):
    w = standalone
    c = signed(w)
    key = add(c, name="美服")["machines"][0]["id"]
    cn, en = tmp_path / "official-cn.apk", tmp_path / "official-en.apk"
    for path, abi in ((cn, "x86_64"), (en, "arm64-v8a")):
        with ZipFile(path, "w") as archive:
            archive.writestr(f"lib/{abi}/libil2cpp.so", b"fixture")
    selected = w._discover()
    selected.game = cn
    selected.choices = {"enGame": str(en)}
    monkeypatch.setattr(w, "_discover", lambda: selected)
    installed, calls = set(), []
    monkeypatch.setattr(device, "current_pid", lambda _: None)
    monkeypatch.setattr(device, "package_path", lambda _, pkg: "/base.apk" if pkg in installed else None)
    monkeypatch.setattr(device, "validate_apk", lambda *a: None)
    monkeypatch.setattr(packages, "verify_signature", lambda *a: None)

    def operation(item, op, assets, progress, *args, **kw):
        assert op == "installGame" and item["runtime"]["serial"] == ADDRESS
        package = item["runtime"]["package"]

        def adb(label, argv, **options):
            if label == "device-abi":
                return NS(stdout="x86_64,arm64-v8a", succeeded=True)
            if label == "game-version":
                return NS(stdout="versionCode=90", succeeded=package in installed)
            assert label == "game-install" and argv[0] == "install"
            calls.append((package, argv[1], Path(argv[2])))
            installed.add(package)
            return NS(stdout="Success", succeeded=True)
        assert packages.install(assets, NS(package=package, _adb=adb), progress) == "90"
        return dict(installed=True, action=op, state="device", message="ok", steps=[], ready=False)

    monkeypatch.setattr(operations, "operate", operation)
    for client in ("en", "cn", "cn"):
        result = submit(c, dict(action="manage", target=key, operation="installGame", client=client))
    assert calls == [(sources.EN, "-R", en), (sources.CN, "-R", cn), (sources.CN, "-r", cn)]
    assert all(row["installed"] for row in result["machines"][0]["clients"].values())
    assert len(installed) == 2 and len(w.library.items) == 1
    rejected = submit(c, dict(action="manage", target=key, operation="installGame"), False)
    assert "选择" in rejected["job"]["message"] and len(calls) == 3


def test_transfer_selects_same_game_at_both_ends(standalone, devices, monkeypatch):
    c = signed(standalone)
    key = add(c, client="cn")["machines"][0]["id"]
    second = submit(c, dict(action="machine", kind="adb", name="游戏机", serial="127.0.0.1:58548"))
    other = second["machines"][1]["id"]
    seen = []

    def handler(item, op, *args, origin, **kwargs):
        seen.append((op, item["runtime"]["package"], origin["runtime"]["package"]))
        return dict(action=op, state="device", message="ok", steps=[], ready=False)
    monkeypatch.setattr(operations, "operate", handler)
    for op in ("importGame", "resources"):
        submit(c, dict(action="manage", operation=op, target=other, source=key, client="en"))
    assert seen == [(op, sources.EN, sources.EN) for op in ("importGame", "resources")]


def test_dual_install_inventory_does_not_start_either_game(monkeypatch):
    b = Mock()
    b._read_angle_settings.return_value = {
        "angle_debug_package": sources.ANGLE,
        "angle_gl_driver_selection_pkgs": f"{sources.CN},{sources.EN}",
        "angle_gl_driver_selection_values": "native,angle", "show_angle_in_use_dialog_box": "0"}
    monkeypatch.setattr(device, "package_path", lambda *_: "/base.apk")
    assert operations.inventory(b) == {"cn": {"installed": True, "null": False},
                                       "en": {"installed": True, "null": True}}
    b._launch_game_process.assert_not_called()
    b._write_angle_setting.assert_not_called()


@pytest.mark.parametrize(("action", "existing", "expected"), [
    ("installGame", None, "94003"), ("installGame", "93000", "94003"),
    ("importGame", None, "94003"), ("prepare", None, "94003"),
    ("prepare", "94002", "94002"),
])
def test_install_report_uses_verified_final_package_without_reinstall_on_resume(monkeypatch, action, existing, expected):
    backend = NS(package=sources.EN, serial=ADDRESS)
    install = Mock(return_value="94003")
    transfer = Mock(return_value="94003")
    monkeypatch.setattr(operations, "boot", lambda *a, **kw: (backend, None))
    monkeypatch.setattr(operations, "root_info", lambda _: (True, True))
    monkeypatch.setattr(device, "package_path", lambda *_: "/data/app/base.apk" if existing else None)
    monkeypatch.setattr(packages, "version", lambda _: existing)
    monkeypatch.setattr(packages, "install", install)
    monkeypatch.setattr(packages, "transfer_game", transfer)
    monkeypatch.setattr(operations, "_enable", lambda *a: ("ready", "ok", None))
    item = {}
    result = operations.operate(item, action, NS(), lambda _: None, lambda _: None, origin={})
    assert result["installed"] and item["installed"]
    assert [s["text"] for s in result["steps"] if s["title"] == "游戏"] == ["美服 · " + expected]
    assert install.call_count == int(action == "installGame" or action == "prepare" and not existing)
    assert transfer.call_count == int(action == "importGame")


def test_native_kvm_uses_the_selected_host_disk_and_local_adb(standalone, devices, monkeypatch):
    import shutil
    from alas_headless.instances import linux

    monkeypatch.setattr(host, "NATIVE", True)
    root = standalone.home / "disk"
    token = "b" * 16
    monkeypatch.setattr(linux, "locations", lambda _: {token: root})
    monkeypatch.setattr(shutil, "disk_usage", lambda _: NS(free=100 << 30))
    prepare = Mock()
    monkeypatch.setattr(emulators, "prepare_kvm", prepare)
    c = signed(standalone)
    spec = dict(action="machine", kind="kvm", name="本地 KVM", distro="Linux")
    stale = submit(c, dict(spec, folder="old"), False)
    assert "数据盘已变化" in stale["job"]["message"] and not stale["machines"]
    prepare.assert_not_called()
    result = submit(c, dict(spec, folder=token))
    entry = result["machines"][0]
    assert entry["serial"] == "emulator-5558" and not result["profiles"]
    assert standalone.library.get(entry["id"])["avdHome"] == str(root)
    assert root.is_dir() and prepare.call_args.args[1] == "Linux"
    assert devices.events == [(entry["id"], "start", None)]
