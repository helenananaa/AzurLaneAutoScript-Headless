"""Standalone setup integration. All assets, endpoints, UI actions and notifications are contained here."""

from __future__ import annotations

import copy
import json
import os
import sys
import threading
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient

from alas_headless import headless_settings
from alas_headless.console import control
from alas_headless.console.files import Bundle, ConsoleError
from alas_headless.console.hub import ConsoleHub
from alas_headless.console.service import ManagedInstance
from alas_headless.instances import device, host, profiles, sources, workspace
from alas_headless.instances.commands import Edit
from alas_headless.instances.workspace import Workspace
from alas_headless.webui.server import create_app
from tests.test_operator_console import instance as instance, read, write

BASE = "http://127.0.0.1:25549"
HEADERS = {"X-ALAS-Client": "1"}
CREATE = {"action": "create", "name": "国服 A", "mode": "adb", "serial": "127.0.0.1:58670", "connect": False}


@pytest.fixture
def standalone(tmp_path, monkeypatch, instance):
    home = tmp_path / "空白目录"
    root = home / "runtime/alas"
    bundle, template = Bundle.load(instance.directory)
    (root / "config").mkdir(parents=True)
    (root / "alas.py").touch()
    for name in ("module/device", "campaign", "assets", "deploy"):
        (root / name).mkdir(parents=True)
    (root / "module/device/device.py").write_text("semantic_adapter")
    (root / "config/deploy.template.yaml").write_text("\n".join(f"    {key}: true" for key in (
        "PythonExecutable", "AdbExecutable", "AutoUpdate", "ReplaceAdb", "InstallDependencies", "InstallUiautomator2")))
    template["Alas"]["Error"] = {"SaveError": True, "OnePushConfig": "provider: null", "ScreenshotLength": 1}
    template["Alas"]["EmulatorInfo"] = {"path": None}
    template["Alas"]["DropRecord"] = {"CombatRecord": "do_not"}
    template["Hard"]["Storage"] = {"Storage": {}}
    template["Hard"]["Scheduler"]["Enable"] = False
    write(root / "config/template.json", template)
    args = read(bundle.root / "module/config/argument/args.json")
    args["Alas"]["Emulator"] = {"ServerName": {"option": ["cn_android-0", "jp-0", "cn_android-1"]}}
    write(root / "module/config/argument/args.json", args)
    write(root / "module/config/argument/menu.json", {"Farm": {"tasks": ["Hard"]}})
    write(root / "module/config/i18n/zh-CN.json", {"Task": {"Hard": {"name": "困难"}}, "Emulator": {
        "ServerName": {"cn_android-0": "[国服] 莱茵演习", "cn_android-1": "[国服] 巴巴罗萨"}}})
    write(root / "config/another.json", {"OnePush": "private-token"})
    apk = home / "runtime/AngleLibraries.apk"
    apk.write_bytes(b"test-only")
    adb = home / "runtime/adb.exe"
    adb.touch()

    def discover(home, choices, seed):
        return sources.Sources(home, choices, root, Path(sys.executable), adb, None, apk, "f" * 40, sources.digest(apk))

    monkeypatch.setattr(sources.Sources, "discover", staticmethod(discover))
    monkeypatch.setattr(profiles, "check_worker", lambda python: None)
    monkeypatch.setattr(control, "spawn", lambda *a: pytest.fail("unexpected scheduler launch"))
    monkeypatch.setattr(device, "operate", lambda *a: pytest.fail("unexpected device operation"))
    if os.name != "nt":
        monkeypatch.setattr(control, "eligible", lambda *_: True)
        monkeypatch.setattr(control, "native_owner", lambda *_: nullcontext())
        monkeypatch.setattr(profiles, "validate_existing", lambda directory: Bundle.load(directory)[0])
    return Workspace(home)


def client(ws):
    return TestClient(create_app(ws.hub, 25549, workspace=ws, dist=None), base_url=BASE, headers=HEADERS)


def signed(ws):
    c = client(ws)
    c.headers.update({"X-ALAS-Session": c.get("/api/bootstrap").json()["session"]})
    return c


def state(c):
    response = c.get("/api/setup")
    assert response.status_code == 200, response.text
    return response.json()


def submit(c, payload, success=True):
    response = c.post("/api/setup", json={"revision": state(c)["revision"], **payload})
    assert response.status_code == 200, response.text
    start = time.monotonic()
    while time.monotonic() - start < 10:
        data = state(c)
        job = data["job"]
        if not job["busy"]:
            assert job["id"] == response.json()["id"] and job["success"] is success, job
            return data
        time.sleep(.01)
    pytest.fail("setup job did not finish")


def test_no_instance_is_a_real_standalone_workspace(standalone):
    c = client(standalone)
    bootstrap = c.get("/api/bootstrap").json()
    assert bootstrap["standalone"] and not bootstrap["active"] and bootstrap["labels"] == []
    s = state(c)
    assert not s["profiles"] and not s["connection"] and not s["running"]
    assert str(standalone.home) not in json.dumps(s, ensure_ascii=False)
    assert s["assets"]["servers"] == [
        {"id": "disabled", "label": "沿用游戏当前区服"},
        {"id": "cn_android-0", "label": "[国服] 莱茵演习"},
        {"id": "cn_android-1", "label": "[国服] 巴巴罗萨"},
    ]
    request = {**CREATE, "revision": s["revision"]}
    assert c.post("/api/setup", json=request).status_code == 403
    c.headers.update({"X-ALAS-Session": bootstrap["session"]})
    for extra in ({"path": "file"}, {"python": "other.exe"}, {"action": "shell"}, {"port": True},
                  {"action": "pick", "kind": "python"}, {"command": "Start"}, {"package": "test.app"}):
        assert c.post("/api/setup", json={**request, **extra}).status_code == 422
    assert c.post("/api/setup", json={**request, "revision": "expired"}).status_code == 409
    assert c.post("/api/setup", json={**request, "name": "n" * 66000}).status_code == 413
    assert c.post("/api/setup", json=request, headers={"Origin": "https://example.com"}).status_code == 403
    assert c.get("/api/state/0").status_code == 409
    demo = TestClient(create_app(ConsoleHub([], demo=True), 25549, dist=None), base_url=BASE, headers=HEADERS)
    assert demo.get("/api/setup").status_code == demo.post("/api/setup").status_code == 404


def test_import_history_and_switch_never_copies_credentials(standalone, monkeypatch, tmp_path):
    c = signed(standalone)
    doc = read(standalone.home / "runtime/alas/config/template.json")
    doc["Hard"]["Scheduler"].update(Enable=True, NextRun="2026-12-22 23:45:27")
    doc["Hard"]["Storage"] = {"Storage": {"progress": 9}}
    doc["Alas"]["EmulatorInfo"]["path"] = "not-trusted.exe"
    doc["Alas"]["Error"]["OnePushConfig"] = "provider: test\nsecret: abc123"
    doc["Alas"]["DropRecord"]["CombatRecord"] = "save"
    config = write(tmp_path / "old.json", doc)
    monkeypatch.setattr(sources, "local_pick", lambda kind: config)
    ticket = submit(c, {"action": "pick", "kind": "config"})["imported"]["id"]
    a = submit(c, {**CREATE, "server": "cn_android-0", "importId": ticket})
    assert a["active"] and not a["connection"]["notification"]
    assert "abc123" not in json.dumps(a)
    b, data = Bundle.load(standalone.entries[a["active"]][1])
    manifest = read(b.directory / "manifest.json")
    assert manifest["scheduler_cn_login_server"] == "莱茵演习"
    assert "scheduler_stop_local" not in manifest and not b.stop_local and not b.budgets
    assert data["Hard"] == doc["Hard"]
    assert data["Alas"]["DropRecord"]["CombatRecord"] == "do_not"
    assert data["Alas"]["Emulator"]["Serial"] == CREATE["serial"]
    assert data["Alas"]["EmulatorInfo"]["path"] is None and "abc123" not in str(data)
    assert not (b.root / "config/another.json").exists()
    assert read(b.runtime_path)["unity_command_line"] == "-force-gfx-st"
    before = c.get("/api/state/0").json()["view"]
    other = submit(c, {**CREATE, "name": "国服 B", "serial": "emulator-5554"})
    assert other["active"] != a["active"] and len(other["profiles"]) == 2
    second, template = Bundle.load(standalone.entries[other["active"]][1])
    assert second.root != b.root and not template["Hard"]["Scheduler"]["Enable"]
    assert c.post("/api/action/0", json={"revision": before["revision"], "action": "start", "confirmed": True}).status_code == 409
    assert c.post("/api/setup", json={"action": "check", "revision": a["revision"]}).status_code == 409
    assert Workspace(standalone.home).active == other["active"]
    a2 = submit(c, {"action": "switch", "id": a["active"]})
    assert a2["connection"]["serial"] == CREATE["serial"]
    assert Bundle.load(b.directory)[1] == data
    a3 = submit(c, {"action": "edit", "serial": "localhost:12345", "server": "disabled", "name": "新名字"})
    assert a3["connection"]["serial"] == "127.0.0.1:12345"
    assert "scheduler_cn_login_server" not in read(b.directory / "manifest.json")
    assert "abc123" not in standalone.file.read_text(encoding="utf-8")
    assert read(config) == doc and Workspace(standalone.home).entries[a["active"]][0] == "新名字"


def test_pick_existing_trusted_profile_and_startup_priority(standalone, monkeypatch, tmp_path):
    c = signed(standalone)
    original = submit(c, CREATE)
    path = standalone.entries[original["active"]][1]
    alternate = Workspace(tmp_path / "alternate")
    monkeypatch.setattr(sources, "local_pick", lambda kind: path)
    s = signed(alternate)
    item = submit(s, {"action": "import", "name": "沿用"})
    assert item["connection"]["serial"] == CREATE["serial"]
    assert alternate.hub.at(0).instance.directory == path
    assert "已在实例列表" in submit(s, {"action": "import", "name": "不重复"}, False)["job"]["message"]
    b = submit(c, {**CREATE, "name": "另一个"})
    seed = ManagedInstance("旧默认", standalone.entries[b["active"]][1])
    assert Workspace(alternate.home, seed, fallback=True).hub.at(0).instance.directory == path
    assert Workspace(alternate.home, seed).hub.at(0).instance.directory == seed.directory


def test_secret_is_write_only_and_no_notification_sent(standalone, monkeypatch):
    c = signed(standalone)
    submit(c, CREATE)
    validate = Mock()
    monkeypatch.setattr(workspace, "_notification", validate)
    value = "provider: test\ntoken: 123-abc"
    d = submit(c, {"action": "notify", "value": value})
    assert d["connection"]["notification"] and "123-abc" not in str(d)
    validate.assert_called_once()
    v = c.get("/api/state/0").json()["view"]
    assert "123-abc" not in c.get("/api/settings/0", params={"revision": v["revision"]}).text
    assert not submit(c, {"action": "notify", "value": ""})["connection"]["notification"]


def test_busy_switch_and_inconsistent_device_edit_are_rejected(standalone, monkeypatch):
    c = signed(standalone)
    first = submit(c, CREATE)
    start, finish = threading.Event(), threading.Event()
    def fake(*_args):
        start.set()
        assert finish.wait(5)
        return {"state": "stopped", "message": "已停", "steps": [], "ready": False}
    monkeypatch.setattr(device, "operate", fake)
    try:
        assert c.post("/api/setup", json={"revision": first["revision"], "action": "check"}).status_code == 200
        assert start.wait(3)
        revision = state(c)["revision"]
        assert c.post("/api/setup", json={"revision": revision, **CREATE, "name": "另一个"}).status_code == 409
        view = c.get("/api/state/0").json()["view"]
        assert c.post("/api/action/0", json={"revision": view["revision"], "action": "start", "confirmed": True}).status_code == 409
    finally:
        finish.set()
    for _ in range(100):
        if not state(c)["job"]["busy"]:
            break
        time.sleep(.02)
    b, data = Bundle.load(standalone.entries[first["active"]][1])
    save = profiles.write_json
    def fail(path, doc):
        if path == b.runtime_path:
            raise OSError()
        save(path, doc)
    monkeypatch.setattr(profiles, "write_json", fail)
    with pytest.raises(OSError):
        profiles.reconnect_settings(b, data, Edit(revision="x", action="edit", serial="127.0.0.1:5444"))
    assert Bundle.load(b.directory)[0] == b


def test_only_registered_devices_and_serial_formats():
    for serial in ("192.168.1.1:5555", "127.0.0.1:5037", "127.0.0.1:65536", "foo", "emulator-5554;cmd", "::1:5555"):
        with pytest.raises(ConsoleError):
            host.endpoint(serial)
    for address in ("emulator-5554", "127.0.0.1:5555"):
        backend = device.backend_for(host.external_config(address, Path("adb.exe")))
        assert backend.connect_transport is (":" in address)
        assert backend.unity_command_line == "-force-gfx-st" and not backend.start({})["owned"]


def test_observer_identity_and_unrelated_apk(tmp_path):
    apk = tmp_path / "ANGLE.apk"
    with ZipFile(apk, "w") as z:
        z.writestr("lib/x86_64/libGLESv2_angle.so", b"alas-headless.observer/v1\x00alas.g3.\x00" + b"a"*40)
    assert sources.observer_identity(apk) == {"revision": "a"*40, "sha256": sources.digest(apk)}
    with ZipFile(apk, "w") as z:
        z.writestr("lib/x86_64/libGLESv2_angle.so", b"not a typed observer")
    with pytest.raises(ConsoleError):
        sources.observer_identity(apk)


def test_no_image_on_error_and_native_options_survive(tmp_path):
    data = {"Alas": {"Error": {"OnePushConfig": "provider: demo", "ScreenshotLength": 12, "SaveError": True},
                     "Emulator": {"ScreenshotDedithering": True, "ScreenshotMethod": "auto", "ControlMethod": "MaaTouch"}, "DropRecord": {"ResearchRecord": "save"}},
            "Shop": {"UseGems": True}, "Hard": {"Scheduler": {"Enable": True}}}
    original = copy.deepcopy(data)
    headless_settings.adapt_for_headless(data)
    assert data["Alas"]["DropRecord"]["ResearchRecord"] == "do_not"
    assert not data["Alas"]["Emulator"]["ScreenshotDedithering"]
    assert data["Alas"]["Emulator"]["ScreenshotMethod"] == data["Alas"]["Emulator"]["ControlMethod"] == "ADB"
    assert data["Alas"]["Error"] == {**original["Alas"]["Error"], "ScreenshotLength": 1}
    assert data["Shop"] == original["Shop"] and data["Hard"] == original["Hard"]
    (tmp_path / "log").mkdir()
    (tmp_path / "log/2026-01-01_alas.txt").write_text(
        "2026-01-01 00:00:00 | INFO | completed\n2026-01-01 00:00:01 | ERROR | token: SECRET\n")
    session = SimpleNamespace(_frame_clock=SimpleNamespace(_current=SimpleNamespace(generation=42)))
    headless_settings.save_error_summary(tmp_path, "alas", session, "Hard")
    path, = (tmp_path / "log/error").iterdir()
    assert path.suffix == ".json" and read(path)["generation"] == 42
    assert "completed" in path.read_text() and "SECRET" not in path.read_text()


def test_host_scan_excludes_ineligible_targets_and_stopped_ports(tmp_path, monkeypatch):
    monkeypatch.setattr(host, "run", lambda *_args, **_kw: (
        b"List of devices attached\n127.0.0.1:5555\tdevice\nemulator-5554\toffline\n"
        b"other\tdevice\n10.0.0.5:3333\tdevice\n127.0.0.1:5888\tunauthorized\n"
    ))
    assert host.devices(tmp_path / "adb.exe") == [
        {"serial": "127.0.0.1:5555", "state": "device"},
        {"serial": "emulator-5554", "state": "offline"},
        {"serial": "127.0.0.1:5888", "state": "unauthorized"},
    ]
    monkeypatch.setattr(host, "distros", lambda: ["Ubuntu"])
    monkeypatch.setattr(host.shutil, "which", lambda exe: exe)
    def linux(_, *args, **kw):
        if args[0] == "uname":
            return "x86_64"
        if "ps" in args:
            return host.PROJECT_PREFIX + "abc"
        if "inspect" in args:
            return '/' + host.PROJECT_PREFIX + 'abc exited {"5555/tcp":[{"HostIp":"127.0.0.1","HostPort":"5556"}]}'
        return ""
    monkeypatch.setattr(host, "linux", linux)
    monkeypatch.setattr(host, "port_free", lambda port: port != 5560)
    result = host.inspect_host("", [5558])
    assert result["projects"] == [{"name": "abc", "port": 5556, "state": "exited"}]
    assert result["port"] == 5562
    with pytest.raises(ConsoleError):
        host.inspect_host("foreign")


def test_templates_reject_command_changes_and_unknown_server(standalone, monkeypatch):
    c = signed(standalone)
    path = standalone.home / "runtime/alas/config/template.json"
    data = read(path)
    data["Hard"]["Scheduler"]["Command"] = "other"
    bad = write(standalone.home / "bad.json", data)
    monkeypatch.setattr(sources, "local_pick", lambda _: bad)
    selection = submit(c, {"action": "pick", "kind": "config"})
    result = submit(c, {**CREATE, "importId": selection["imported"]["id"]}, False)
    assert not result["active"] and "命令" in result["job"]["message"]
    assert not submit(c, {**CREATE, "server": "arbitrary"}, False)["active"]
    assert not submit(c, {**CREATE, "serial": "192.168.0.3:5555"}, False)["active"]
    assert not standalone.hub.channels


def test_device_gate_handles_cold_agreement_and_unchanged_frames(tmp_path, monkeypatch):
    runtime = host.external_config("emulator-5554", "adb.exe")
    bundle = SimpleNamespace(directory=tmp_path, runtime_path=write(tmp_path / "runtime.json", runtime))
    write(tmp_path / "manifest.json", {"observer": {"revision": "e"*40, "sha256": "a"*64}})
    backend = Mock(serial="emulator-5554", component=device.COMPONENT)
    backend._expected_angle_settings.return_value = {
        "angle_debug_package": sources.ANGLE, "angle_gl_driver_selection_pkgs": sources.CN,
        "angle_gl_driver_selection_values": "angle", "show_angle_in_use_dialog_box": "0"}
    backend._read_angle_settings.return_value = backend._expected_angle_settings.return_value
    monkeypatch.setattr(device, "backend_for", lambda _: backend)
    monkeypatch.setattr(device, "verify_angle", lambda *args: None)
    monkeypatch.setattr(device, "package_path", lambda *args: "/base.apk")
    monkeypatch.setattr(device, "current_pid", lambda _: None)
    # A few frames from Unity precede the native privacy activity on new devices.
    backend._adb.side_effect = [SimpleNamespace(succeeded=True, stdout="mResumedActivity: u0 " + component)
                                for component in (device.COMPONENT, device.AGREEMENT)]
    clock = Mock()
    clock.monotonic.side_effect = [0, 1, 1.1, 1.2, 1.3, 1.4]
    monkeypatch.setattr(device, "time", clock)
    report = device.operate(bundle, None, "launch", lambda _: None)
    assert not report["ready"] and report["state"] == "agreement"
    backend._launch_game_process.assert_called_once()
    backend.bridge_factory.assert_not_called()
    backend._adb.side_effect = [SimpleNamespace(succeeded=True, stdout="mResumedActivity: u0 " + device.SDK)]
    monkeypatch.setattr(device, "current_pid", lambda _: 427)
    report = device.operate(bundle, None, "enterGame", lambda _: None)
    assert report["state"] == "login" and not report["ready"]
    backend.bridge_factory.assert_not_called()
    clock.monotonic.side_effect = iter(range(30))
    backend.bridge_factory.return_value.foreground_component.return_value = device.COMPONENT
    backend.read_observer_sample.return_value = {"generation": 1}
    assert device.measure(backend, "rev", seconds=15) is None
    backend.bridge_factory.return_value.close.assert_called_once()


def test_fresh_state_needs_contract_generation_and_driver(monkeypatch):
    from alas_headless import runtime_backend_adb as runtime

    backend = device.backend_for(host.external_config("emulator-5554", "adb.exe"))
    bridge = Mock(pid=217)
    common = {"protocol_schema": runtime.OBSERVER_SCHEMA, "package": sources.CN,
              "pid": bridge.pid, "generation": 23, "status": "ok", "driver_revision": "a"}
    snapshot = dict(common, snapshot_schema=1, main_thread=True, age_ms=2, ui_stage=100, flags=15, ui_method_mask=15)
    buttons = dict(common, semantic_schema=runtime.BUTTON_SCHEMA, schema=1)
    monkeypatch.setattr(runtime, "request_observer_state", lambda _: (snapshot, buttons, True))
    assert backend.read_observer_sample(bridge, "a", fresh=True)["generation"] == 23
    for bad in ({"age_ms": 3000}, {"age_ms": True}, {"truncated": True}, {"generation": 22}, {"flags": 0}):
        with monkeypatch.context() as patch:
            patch.setattr(runtime, "request_observer_state", lambda _: ({**snapshot, **bad}, buttons, True))
            assert backend.read_observer_sample(bridge, "a", fresh=True) is None
    with pytest.raises(device.RuntimeBackendError, match="driver-revision"):
        backend.read_observer_sample(bridge, "b", fresh=True)


def test_login_cancellation_applies_to_only_one_job(standalone, monkeypatch):
    c = signed(standalone)
    initial = submit(c, CREATE)
    wait = threading.Event()
    def login(bundle, sources, action, progress, stop):
        wait.set()
        assert stop.wait(4)
        return {"state": "device", "message": "停止登录", "ready": False}
    monkeypatch.setattr(device, "operate", login)
    job = c.post("/api/setup", json={"action": "enterGame", "revision": initial["revision"]}).json()
    assert wait.wait(2)
    stop = {"action": "cancelLogin", "id": job["id"], "revision": state(c)["revision"]}
    assert c.post("/api/setup", json={**stop, "id": "f"*16}).status_code == 409
    assert c.post("/api/setup", json=stop).status_code == 200
    for _ in range(100):
        if not state(c)["job"]["busy"]:
            break
        time.sleep(.02)
    assert state(c)["job"]["success"] and state(c)["report"]["state"] == "device"
    assert c.post("/api/setup", json=stop).status_code == 409


def test_install_does_not_replace_and_route_rollback(monkeypatch, tmp_path):
    from alas_headless.runtime_backend_adb import RuntimeIdentityMismatch
    apk = tmp_path / "AngleLibraries.apk"
    apk.write_bytes(b"binary")
    manifest = {"python": "trusted", "observer": {"file": apk.name, "sha256": sources.digest(apk)}}
    backend = Mock()
    backend._adb.return_value = SimpleNamespace(succeeded=True, stdout="x86_64,x86")
    backend._read_angle_settings.return_value = {}
    backend._configure_angle_routing.side_effect = RuntimeIdentityMismatch("angle-routing-mismatch")
    monkeypatch.setattr(device, "package_path", lambda *_args: "/data/base.apk")
    verify = Mock()
    install = Mock()
    monkeypatch.setattr(device, "verify_angle", verify)
    monkeypatch.setattr(device, "install_missing", install)
    monkeypatch.setattr(device, "current_pid", lambda _: None)
    with pytest.raises(RuntimeIdentityMismatch):
        device.initialize(backend, "instance", SimpleNamespace(directory=tmp_path), manifest, None, lambda _: None)
    backend._restore_angle_routing.assert_called_once_with("instance")
    install.assert_not_called()
    verify.assert_called_once()


def test_adb_can_import_installed_observer_without_local_copy(standalone, monkeypatch):
    c = signed(standalone)
    src = standalone._discover()
    src.observer, src.observer_sha, src.driver = None, "", ""
    monkeypatch.setattr(standalone, "_discover", lambda: src)
    def read_observer(runtime, destination):
        assert runtime["backend"] == "external-adb" and runtime["serial"] == CREATE["serial"]
        destination.write_bytes(b"installed")
        return {"sha256": sources.digest(destination), "revision": "b" * 40}
    monkeypatch.setattr(device, "read_installed_observer", read_observer)
    data = submit(c, {**CREATE, "useInstalled": True})
    bundle = standalone.entries[data["active"]][1]
    observer = read(bundle / "manifest.json")["observer"]
    assert observer["revision"] == "b"*40 and observer["sha256"] == sources.digest(bundle / observer["file"])
    assert (bundle / observer["file"]).read_bytes() == b"installed"


def test_connection_report_is_scoped_to_active_instance(standalone, monkeypatch):
    from tests.test_game_monitor import capture
    from alas_headless.game_monitor import connection_observation

    frame = capture()
    sample = {"pid": frame.pid, "atomic": True, "generation": frame.generation, "state": frame.projections}
    observation = connection_observation(sample, frame.projections["ui"])
    def operate(*args):
        return {"state": "ready", "action": "check", "ready": True, "message": "OK",
                "steps": [], "observation": observation}

    monkeypatch.setattr(device, "operate", operate)
    c = signed(standalone)
    a = submit(c, CREATE)
    assert c.get("/api/state/0").json()["view"]["game"] is None
    info = submit(c, {"action": "check"})
    assert "observation" not in info["report"]
    view = c.get("/api/state/0").json()["view"]
    assert not view["game"]["live"] and view["game"]["values"]["coins"]["value"] == 43336
    assert all(key not in view["game"] for key in ("texts", "buttons", "package", "uid", "pid"))
    other = submit(c, {**CREATE, "name": "another", "serial": "emulator-5554"})
    assert other["active"] != a["active"]
    assert c.get("/api/state/0").json()["view"]["game"] is None
