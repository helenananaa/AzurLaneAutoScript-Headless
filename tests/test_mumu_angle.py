"""Desktop system driver qualification, including partial restoration."""
from contextlib import nullcontext
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

import alas_headless.angle_routes as routes
from alas_headless.console.files import ConsoleError
from alas_headless.instances import device, library, mumu_angle as mu, operations
from alas_headless.instances.sources import ANGLE, CN, EN


def example(pkg=EN):
    return dict(id="f" * 16, kind="mumu", androidVersion="15.0", name="local", created="892", index=7,
                runtime=dict(serial="127.0.0.1:58512", package=pkg), manager="MuMuManager.exe",
                observer=dict(revision="a"*40, sha256=mu.HOST_SHA))


def test_restart_only_closes_verified_background_service(monkeypatch):
    b = NS(package=EN)
    close = Mock()
    monkeypatch.setattr(operations, "_close", close)
    monkeypatch.setattr(device, "current_pid", Mock(side_effect=[42, 42, 42, None]))
    listing = "ACTIVITY MANAGER ACTIVITIES\nActivityRecord app.lawnchair/.Launcher"
    values = {"dumpsys window | grep mCurrentFocus | head -1": "app.lawnchair/.Launcher",
              "dumpsys activity activities": listing + " ActivityRecord " + EN + "/Main",
              "cat /proc/42/cmdline": "other.process"}
    monkeypatch.setattr(mu, "_shell", lambda _, cmd: "" if cmd.startswith("pidof ") else values[cmd])
    with pytest.raises(ConsoleError, match="退出游戏"):
        mu._idle(b)
    values["dumpsys activity activities"] = listing
    with pytest.raises(ConsoleError, match="进程已变化"):
        mu._idle(b)
    close.assert_not_called()
    values["cat /proc/42/cmdline"] = EN + "\0\0"
    mu._idle(b)
    close.assert_called_once_with(b, 42)


def test_cold_probe_allows_mumu_resource_update_but_requires_fresh_samples(monkeypatch):
    b = NS(package=EN, component=EN + "/Main")
    now = [0]
    monkeypatch.setattr(operations, "time", NS(monotonic=lambda: now[0], sleep=lambda _: now.__setitem__(0, now[0]+1)))
    monkeypatch.setattr(device, "current_pid", lambda _: 42)
    monkeypatch.setattr(operations, "_foreground", lambda _: b.component)
    monkeypatch.setattr(operations, "_driver_refused", lambda *_: False)
    monkeypatch.setattr(device, "measure", lambda *a, **kw: None if now[0]<64 else dict(samples=3, latency=12))
    assert operations._probe(example(), b, wait=True)[0] == "ready"
    now[0] = 0
    assert operations._probe(example(), b)[0] == "waiting"
    assert now[0] == 4


def test_only_verified_system_location_is_a_driver():
    def path(value, package=ANGLE):
        response = NS(succeeded=True, stdout="package:" + value)
        return device.package_path(NS(_adb=lambda *a, **kw: response), package)
    assert path(mu.APK) == mu.APK
    assert path("/data/app/~~example/base.apk") == "/data/app/~~example/base.apk"
    for value, package in [(mu.APK, CN), ("/system/app/Other/Other.apk", ANGLE),
                           (mu.APK + "\npackage:/data/app/x/base.apk", ANGLE)]:
        with pytest.raises(ConsoleError):
            path(value, package)


def test_adb_diagnostic_names_failed_step_without_command_or_local_path():
    b = Mock()
    b._adb.return_value = NS(succeeded=False, stdout="", returncode=1,
                             stderr="private/example.so: Read-only file system")
    with pytest.raises(ConsoleError, match="push.*只读") as error:
        mu._adb(b, "push", "private/example.so", "/system/test", write=True)
    assert "private" not in str(error.value) and "example.so" not in str(error.value)


def test_system_guest_identity_is_not_a_redroid_image():
    raw = example()
    raw["systemAngle"] = {"readonly": True, "clients": [EN]}
    record = library.device_record(raw)
    desc = library.public(record)
    assert desc["clients"]["en"]["recover"] and desc["clients"]["en"]["supported"]
    assert not desc["clients"]["cn"]["recover"]
    profile = library.scoped(record, "en")["enProfile"]
    assert profile["mumu"] == {"created": "892", "index": 7}
    assert profile["hashes"]["platform_egl"] == mu.PLATFORM_SHA
    assert profile["hashes"]["guest_egl"] == mu.GUEST_SHA
    assert "image" not in profile
    assert not library.scoped(record, "cn")["enProfile"]
    record["androidVersion"] = "12.0"
    assert not library.scoped(record, "en")["enProfile"]
    assert not library.public(record)["clients"]["en"]["supported"]


@pytest.fixture
def system(monkeypatch, tmp_path):
    item = example()
    b = Mock(package=EN)
    expected = {routes.PACKAGES: EN, routes.VALUES: "angle", routes.DRIVER: ANGLE, routes.DIALOG: "0"}
    selected = dict.fromkeys(expected)
    b._expected_angle_settings.return_value = expected
    b._read_angle_settings.side_effect = selected.copy
    b._write_angle_setting.side_effect = selected.__setitem__
    assets = NS(home=tmp_path, choices={}, observer=tmp_path/"driver.apk", observer_sha=mu.HOST_SHA, driver="a"*40)
    changes = []
    monkeypatch.setattr(mu, "_target", lambda *a: None)
    monkeypatch.setattr(mu, "_identity", lambda *a: ("game", "uid"))
    monkeypatch.setattr(mu, "_shell", lambda *a: "Physical size: 720x1280")
    monkeypatch.setattr(mu, "_idle", lambda *a: None)
    monkeypatch.setattr(mu, "_verify_driver", lambda *a: None)
    monkeypatch.setattr(mu, "digest", lambda *a: mu.HOST_SHA)
    monkeypatch.setattr(mu, "_settings", lambda *a: (True if not changes or changes[-1] == "ro" else False, True))
    monkeypatch.setattr(mu, "_restart", lambda item, b, ro, progress: changes.append("ro" if ro else "rw"))
    monkeypatch.setattr(mu, "_guest", lambda *a: changes.append("guest" if len(a) == 3 else "stock"))
    monkeypatch.setattr(mu, "guest_file", lambda *a: tmp_path/"guest.so")
    monkeypatch.setattr(mu, "_sha", lambda _, p: mu.PLATFORM_SHA if p == mu.EGL else mu.BRIDGE_SHA)
    monkeypatch.setattr(device, "package_path", lambda *a: mu.APK if changes else None)
    monkeypatch.setattr(operations, "_close", lambda *a: None)
    return item, b, assets, changes, selected


def test_enable_then_restore_keeps_other_routes(system, monkeypatch):
    item, b, assets, changes, selected = system
    selected.update({routes.PACKAGES: "com.example.app", routes.VALUES: "native"})
    old = selected.copy()
    monkeypatch.setattr(operations, "_probe", lambda *a, **kw: ("ready", "ok", dict(samples=3)))
    assert mu.enable(item, b, {}, assets, Mock(), Mock())[0] == "ready"
    assert item["null"] and routes.entries(selected)[EN] == "angle"
    mu.restore(item, b, Mock(), Mock())
    assert changes == ["rw", "guest", "stock", "ro"]
    assert selected == old and not item["null"] and "systemAngle" not in item


@pytest.mark.parametrize("result", [("waiting", "no frames", None), ("ready", "too few", {"samples": 1})])
def test_no_false_success_with_stale_state(system, monkeypatch, result):
    item, b, assets, changes, selected = system
    monkeypatch.setattr(operations, "_probe", lambda *a, **kw: result)
    with pytest.raises(ConsoleError, match="已恢复"):
        mu.enable(item, b, {}, assets, Mock(), Mock())
    assert changes == ["rw", "guest", "stock", "ro"]
    assert not any(selected.values()) and "systemAngle" not in item


def test_restore_does_not_switch_disk_out_from_under_second_client(system, monkeypatch):
    item, b, assets, changes, selected = system
    item.update(null=True, systemAngle={"readonly": True, "clients": [CN, EN], "guest": True})
    selected.update(b._expected_angle_settings())
    selected.update({routes.PACKAGES: f"{CN},{EN}", routes.VALUES: "angle,angle"})
    monkeypatch.setattr(mu, "_settings", lambda *a: (False, True))
    mu.restore(item, b, Mock(), Mock())
    assert changes == ["stock"]
    assert routes.entries(selected) == {CN:"angle"} and item["systemAngle"]["clients"] == [CN]


def test_previous_guest_is_accepted_only_for_restoration(monkeypatch):
    files = {mu.EGL: mu.RESTORE_ONLY_SHA, mu.PLATFORM: mu.PLATFORM_SHA,
             "/system/lib64/libnb.so": mu.BRIDGE_SHA}
    monkeypatch.setattr(mu, "_root", lambda *a: nullcontext())
    monkeypatch.setattr(mu, "_exists", lambda _, path: path in files)
    monkeypatch.setattr(mu, "_sha", lambda _, path: files[path])
    def shell(b, cmd, write=False):
        if write:
            assert cmd.startswith(f"mv -f {mu.PLATFORM} {mu.EGL} &&")
            files[mu.EGL] = files.pop(mu.PLATFORM)
        return cmd.split()[-1]
    monkeypatch.setattr(mu, "_shell", shell)
    with pytest.raises(ConsoleError, match="重新启用"):
        mu.verify_guest(Mock())
    mu._guest(example(), Mock())
    assert files[mu.EGL] == mu.PLATFORM_SHA


def test_bad_platform_backup_has_no_write(monkeypatch):
    monkeypatch.setattr(mu, "_root", lambda *a: nullcontext())
    monkeypatch.setattr(mu, "_exists", lambda *a: True)
    monkeypatch.setattr(mu, "_sha", lambda _, key: "a"*64)
    calls = []
    def inspect(b, cmd, write=False):
        assert not write
        calls.append(cmd)
        return cmd.split()[-1]
    monkeypatch.setattr(mu, "_shell", inspect)
    with pytest.raises(ConsoleError, match="不匹配"):
        mu._guest(example(), Mock())
    assert calls == ["realpath " + mu.EGL, "realpath " + mu.PLATFORM]


def test_old_user_driver_roundtrip_uses_verified_backup(system, monkeypatch):
    item, b, assets, changes, selected = system
    path = "/data/app/~~previous/base.apk"
    old = b"original driver"
    monkeypatch.setattr(mu, "digest", lambda p: mu.HOST_SHA if p == assets.observer
                        else mu.EARLY_SHA if p.read_bytes() == old else "invalid")
    monkeypatch.setattr(mu, "_sha", lambda _, p: {path: mu.EARLY_SHA, mu.EGL: mu.PLATFORM_SHA}.get(p, mu.BRIDGE_SHA))
    monkeypatch.setattr(device, "package_path", lambda *a: path if not changes else
                        None if changes[-1] == "ro" else mu.APK)
    def transfer(_, action, arg, destination, **kw):
        if action == "pull":
            from pathlib import Path
            assert arg == path
            Path(destination).write_bytes(old)
        else:
            assert (action, arg, destination) == ("install", "-R", str(mu._early_file(assets.home)))
            changes.append("restored")
    monkeypatch.setattr(mu, "_adb", transfer)
    verified = Mock()
    monkeypatch.setattr(device, "verify_angle", verified)
    monkeypatch.setattr(operations, "_probe", lambda *a, **kw: ("ready", "ok", dict(samples=3)))
    mu.enable(item, b, {}, assets, Mock(), Mock())
    assert item["systemAngle"]["early"] and mu._early_file(assets.home).read_bytes() == old
    mu.restore(item, b, Mock(), Mock(), assets.home)
    assert changes == ["rw", "guest", "stock", "ro", "restored"]
    verified.assert_called_once_with(b, mu.EARLY_SHA)


def test_other_user_driver_preserved_without_restart(system, monkeypatch):
    item, b, assets, changes, selected = system
    monkeypatch.setattr(device, "package_path", lambda *a: "/data/app/other/base.apk")
    with pytest.raises(ConsoleError, match="其他 ANGLE"):
        mu.enable(item, b, {}, assets, Mock(), Mock())
    assert not changes and "systemAngle" not in item
    assert not mu._early_file(assets.home).exists()


def test_no_root_no_changes(system, monkeypatch):
    item, b, assets, changes, selected = system
    monkeypatch.setattr(mu, "_settings", lambda *a: (True, False))
    with pytest.raises(ConsoleError, match="Root"):
        mu.enable(item, b, {}, assets, Mock(), Mock())
    assert not changes and not any(selected.values()) and "systemAngle" not in item


def test_display_restore_preserves_user_changes(monkeypatch):
    item = dict(systemAngle=dict(clients=[EN]))
    values = {"size": "reset", "density": "310"}
    def wm(b, command, write=False):
        cmd, key, *new = command.split()
        assert cmd == "wm" and key in values
        if write:
            values[key] = new[0]
            return ""
        original = "1080x1920" if key == "size" else "280"
        output = f"Physical {key}: {original}"
        if values[key] != "reset":
            output += f"\r\nOverride {key}: {values[key]}"
        return output
    monkeypatch.setattr(mu, "_shell", wm)
    save = Mock()
    mu._prepare_display(item, None, save)
    save.assert_called_once()
    assert values == {"size": "720x1280", "density": "240"}
    values["density"] = "285"
    mu._restore_display(item["systemAngle"], None)
    assert values == {"size": "reset", "density": "285"}


def test_copy_upgrade_only_accepts_fresh_target(monkeypatch):
    from alas_headless.instances import emulators
    import json

    source = dict(example(CN), androidVersion="12.0")
    before = {"index": 7, "version": "12.0", "created": "892"}
    after = {"index": 8, "version": "15.0", "created": "977"}
    monkeypatch.setattr(emulators, "mumu_record", lambda item: before)
    monkeypatch.setattr(emulators, "start", lambda item: "127.0.0.1:58544")
    calls = []
    status = dict(error_code=0, mode="copy_upgrade", source_vmindex=7,
                  target_version="15.0", state="succeeded", new_vmindex=8)
    def manager(args, *rest, **kwargs):
        calls.append(args)
        if "--help" in args:
            return b"--no-keep --status --android_version"
        if args[1] == "info":
            return b'{"created_timestamp":892,"is_process_started":false}'
        return json.dumps(status).encode()
    monkeypatch.setattr(mu, "run", manager)
    for i in range(2):
        roster = iter([[before], [before, after]])
        monkeypatch.setattr(emulators, "mumu_list", lambda *_: next(roster))
        if i:
            status["new_vmindex"] = 7
            with pytest.raises(ConsoleError, match="新增设备"):
                mu.copy_upgrade(source, Mock())
        else:
            assert mu.copy_upgrade(source, Mock()) == (8, "127.0.0.1:58544", "977")
    assert all("--no-keep" not in request and "delete" not in request for request in calls)


def test_mumu_profile_checks_machine_and_guest(monkeypatch):
    from alas_headless.adapter.en_restart import EnRestart
    from tests.test_en_restart import settings

    _, runtime, config, revision = settings()
    item = example()
    runtime.serial = config["Alas"]["Emulator"]["Serial"] = item["runtime"]["serial"]
    runtime.local_profile = dict(machine=dict(kind="mumu", index=item["index"], created=item["created"]))
    runtime.config = NS()
    profile = dict(library.guest_profile(item, revision), server="Washington")
    owner = EnRestart.from_config(profile, runtime, config, revision, native_schedule=True)
    assert owner.serial == runtime.serial
    for wrong in (dict(profile, mumu=dict(profile["mumu"], created="999")),
                  dict(profile, hashes=dict(profile["hashes"], platform_egl="a"*64))):
        with pytest.raises(ValueError, match="mismatch"):
            EnRestart.from_config(wrong, runtime, config, revision, native_schedule=True)
