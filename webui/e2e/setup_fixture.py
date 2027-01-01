"""Isolate browser flows from the desktop, executables, WSL and all real accounts."""
from __future__ import annotations

import json
import os
from types import SimpleNamespace
import sys
from pathlib import Path
from unittest.mock import patch

from alas_headless.instances import device, host, profiles, sources, operations, emulators
from alas_headless.instances.workspace import Workspace


def fixture(home, stack):
    runtime = home / "runtime"
    base = runtime / "alas"
    (base / "config").mkdir(parents=True)
    (base / "module/config/argument").mkdir(parents=True)
    (base / "module/config/i18n").mkdir()
    for name in ("assets", "deploy", "campaign", "module/device"):
        (base / name).mkdir()
    (base / "alas.py").touch()
    (base / "module/device/device.py").write_text("# semantic_adapter")
    config = {
        "Alas": {"Emulator": {"Serial": "auto", "PackageName": "auto", "ServerName": "disabled"},
                 "Error": {"OnePushConfig": "provider: null", "SaveError": True},
                 "Optimization": {"ScreenshotInterval": 0.3}},
        "Hard": {"Scheduler": {"Enable": False, "Command": "Hard", "NextRun": "2025-01-02 03:04:05"}},
    }
    args = {
        "Alas": {"Emulator": {"ServerName": {"option": ["cn_android-0", "cn_android-1", "en-3"]}},
                 "Error": {"SaveError": {"type": "checkbox"}}, "Optimization": {"ScreenshotInterval": {"type": "input"}}},
        "Hard": {"Scheduler": {"Enable": {"type": "checkbox"}, "Command": {"value": "Hard", "display": "hide"},
                               "NextRun": {"type": "datetime"}}},
    }
    for rel, doc in [
        ("config/template.json", config), ("module/config/argument/args.json", args),
        ("module/config/argument/menu.json", {"Alas": {"tasks": ["Alas"]}, "Farm": {"tasks": ["Hard"]}}),
        ("module/config/i18n/zh-CN.json", {"Task": {"Hard": {"name": "困难"}, "Alas": {"name": "ALAS 设置"}},
                 "Emulator": {"ServerName": {"cn_android-0": "[国服] 莱茵演习", "cn_android-1": "[国服] 巴巴罗萨", "en-3": "[美服] Washington"}}}),
    ]:
        (base / rel).write_text(json.dumps(doc))
    (base / "config/deploy.template.yaml").write_text("\n".join("    " + key + ": true" for key in (
        "PythonExecutable", "AdbExecutable", "AutoUpdate", "ReplaceAdb", "InstallUiautomator2", "InstallDependencies")))
    imported = home / "ALAS-test.json"
    config["Hard"]["Scheduler"]["Enable"] = True
    imported.write_text(json.dumps(config))
    tools = runtime / "platform-tools"
    tools.mkdir()
    adb = tools / "adb.exe"
    adb.touch()
    image = runtime / "redroid"
    image.mkdir()
    apk = runtime / "AngleLibraries.apk"
    apk.write_bytes(b"fixture")
    game = runtime / "AzurLane.apk"
    game.touch()
    def discover(folder, choices, seed):
        return sources.Sources(folder, choices, folder / "runtime/alas", Path(sys.executable), adb, image, apk, "f" * 40,
                               sources.digest(apk), game)
    def simulate(bundle, sources, action, progress, stop=None):
        result = {"action": action, "state": "device", "message": "设备连接测试完成", "ready": False,
                  "steps": [{"title": "ADB", "text": bundle.serial}]}
        if action == "check":
            from alas_headless.game_monitor import connection_observation

            path = Path(__file__).resolve().parents[2] / "tests/fixtures/campaign-dock-full-map-20261028.json"
            frame = json.loads(path.read_text(encoding="utf-8"))
            frame = frame.get("frame", frame)
            frame = frame.get("projections", frame)
            sample = {"state": frame, "pid": frame["snapshot"]["pid"],
                      "generation": frame["snapshot"]["generation"], "atomic": True}
            result["observation"] = connection_observation(sample, frame["ui"])
        return result
    def operate(item, operation, selected, progress, persist, **kwargs):
        item["pending"] = False
        if operation in ("prepare", "installGame", "importGame", "enable"):
            item["installed"] = True
        if operation in ("enable", "prepare"):
            item["null"] = True
        if operation == "restore":
            item["null"] = False
        if operation == "login":
            item["login"] = {"id": "trial"}
        if operation == "finishLogin":
            item.pop("login", None)
        return simulate(SimpleNamespace(serial=item["runtime"]["serial"]), selected, operation, progress)
    def project(s, distro, name, port, cleanup, create, data_root=None):
        return dict(host.external_config(f"127.0.0.1:{port}", adb), backend="redroid", container_engine="wsl-docker",
                    project_instance=name, stop_container_on_cleanup=cleanup, distro=distro)

    for mock in (
        patch.object(sources.Sources, "discover", side_effect=discover),
        patch.object(sources, "image_identity", return_value={}),
        patch.object(sources, "local_pick", side_effect=lambda kind: imported if kind == "config" else None),
        patch.object(profiles, "check_worker"), patch.object(profiles, "project_config", side_effect=project),
        patch.object(device, "operate", side_effect=simulate),
        patch.object(operations, "operate", side_effect=operate),
        patch.object(operations, "detect_client", return_value="cn"),
        patch.object(host, "project_config", side_effect=project),
        patch.object(emulators, "capabilities", return_value={
            "available": ["avd", "redroid"], "reasons": {"kvm": "没有可用的 /dev/kvm"}, "port": 5568,
            "distros": ["Ubuntu-22.04"], "distro": "Ubuntu-22.04",
            "projects": [{"name": "demo", "port": 5556, "state": "exited"}]}),
        patch.object(emulators, "mumu_manager", return_value=home / "MuMuManager.exe"),
        patch.object(emulators, "mumu_list", return_value=[
            {"name": name, "version": "12", "online": True, "index": index, "serial": f"127.0.0.1:{58534+32*index}",
             "created": str(index+1)} for index, name in enumerate(("国服", "美服"))]),
        patch.object(emulators, "avd_spec", return_value={"avd": "fixture", "port": 5558, "sdk": "fake"}),
        patch("alas_headless.instances.packages.download", return_value=home / "scrcpy.exe"),
        patch.object(host, "devices", return_value=[{"serial": "127.0.0.1:5555", "state": "device"}]),
        patch.object(host, "distros", return_value=["Ubuntu-22.04"]),
        patch("alas_headless.remote.transport.inspect_key", return_value="SHA256:" + "A" * 43),
        patch("alas_headless.remote.transport.Link",
              side_effect=lambda *args: SimpleNamespace(close=lambda: None)),
        patch("alas_headless.remote.adb_tunnel.AdbTunnel._maintain", return_value=None),
        patch.object(host, "inspect_host", return_value={"port": 5568, "distro": "Ubuntu-22.04", "error": "",
                     "distros": ["Ubuntu-22.04"], "projects": [{"name": "demo", "port": 5556, "state": "exited"}]}),
        patch("alas_headless.instances.workspace._notification"),
        patch("alas_headless.console.control.spawn", side_effect=AssertionError("No scheduler in browser tests")),
    ):
        stack.enter_context(mock)
    if sys.platform != "win32":
        from contextlib import nullcontext
        stack.enter_context(patch("alas_headless.console.control.native_owner", return_value=nullcontext()))
        stack.enter_context(patch("alas_headless.console.control.eligible", return_value=True))
        stack.enter_context(patch.object(profiles, "validate_existing"))
    return Workspace(home)



def attach_peer(app, local, stack):
    """Use independent native files and real gateway routes, with no contact with a user's hosts."""
    import shutil
    from fastapi.testclient import TestClient
    from alas_headless.instances.commands import Template, AddDevice
    from alas_headless.webui.server import create_app

    folder = local.home / "other"
    shutil.copytree(local.home / "runtime", folder / "runtime")
    remote = Workspace(folder)
    for workspace, labels, device_name in ((local, ["ALAS", "AAA"], "桌面设备"),
                                            (remote, ["111"], "远端设备")):
        workspace.job = {"busy": False}
        for label in labels:
            workspace._perform(Template(action="template", name=label, revision=workspace.revision))
        workspace._perform(AddDevice(action="machine", name=device_name, kind="adb", client="cn",
                                     serial="127.0.0.1:58890", revision=workspace.revision))
        workspace.job = None
    log_dir = local.entries[local.active][1]
    from hashlib import sha256
    fixture_file = Path(__file__).resolve().parents[2] / "tests/fixtures/research-award-after-claim-r143.json"
    projections = json.loads(fixture_file.read_text(encoding="utf8"))
    state = {k: projections[k] for k in ("snapshot", "buttons")}
    digest = sha256(json.dumps(state, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    observed = dict(generation=state["snapshot"]["generation"], scene=state["snapshot"]["scene_handle"],
                    pages=["research"], state=state, sha256=digest)
    waiting = log_dir / ("operator-tui-" + "c" * 32 + ".json")
    waiting.write_text(json.dumps({
        "schema": "alas-headless.original-scheduler-live/v1", "terminal": False,
        "idle_checkpoint": {"schema": "alas-headless.idle-checkpoint/v1", "revision": "private-replay-text"},
        "worker_recovery": {"status": "verified"},
        "tasks": [{"command": "goto_main", "terminal": True, "return": True}],
    }), encoding="utf8")
    previous = waiting.stat().st_mtime - 2
    os.utime(waiting, (previous, previous))
    stopped = log_dir / ("operator-tui-" + "e" * 32 + ".json")
    stopped.write_text(json.dumps({
        "schema": "alas-headless.original-scheduler-live/v1", "terminal": True, "native_stop_exit": True,
        "project": {"cleanup_completed": True}, "stop_file_requested": True,
        "cooperative_stop_request": {"reason": "stop-file"},
        "tasks": [{"selected_task": "Exercise", "command": "exercise", "terminal": True,
                   "operator_interrupted": "exercise-overview", "native_error": {"type": "SystemExit", "message": "0"},
                   "action_units": {"exercise.execute": 1},
                   "actions": [{"semantic_id": "exercise/execute"}, {"semantic_id": "daily/battle/result"}],
                   "native_taps": [{"returned": True}, {"returned": True}]}],
    }), encoding="utf8")
    os.utime(stopped, (previous - 2, previous - 2))
    port = log_dir / ("operator-tui-" + "a" * 32 + ".json")
    order = dict(item="private-replay-text", price=1, currency="SpecialExchangeTicket")
    port.write_text(json.dumps({
        "schema": "alas-headless.original-scheduler-live/v1", "terminal": True,
        "tasks": [{"selected_task": "OpsiShop", "command": "opsi_shop", "terminal": True,
                   "port_shop_scrolls": [dict(index=13, generation=61, direction="down", verified=True, after=74),
                                         dict(index=2, generation=85, direction="up", verified=False)],
                   "opsi_purchases": [dict(order, index=13, generation=80, capability="shop.purchase", verified=True),
                                      dict(order, index=2, verified=False, not_submitted=True)],
                   "action_units": {"shop.purchase": 1},
                   "task_outcome": {"outcome": "input-unavailable"}}],
    }), encoding="utf8")
    os.utime(port, (previous - 4, previous - 4))
    (log_dir / ("operator-tui-" + "d" * 32 + ".json")).write_text(json.dumps({
        "schema": "alas-headless.original-scheduler-live/v1", "terminal": True,
        "stop_file_requested": True, "cooperative_stop_request": {"reason": "stop-file"},
        "error": {"type": "SystemExit", "message": "private-replay-text"},
        "project_cleanup_error": "private-replay-text",
        "tasks": [{"command": "research", "selected_task": "Research", "terminal": True, "return": None,
                   "native_error": {"type": "SemanticGateClosed", "message": "private-replay-text"},
                   "action_units": {"research.reward": 1, "storage.box_use": 8, "storage.disassemble": 8},
                   "storage_scrolls": [{"semantic_id": "storage/material/scroll", "generation": 17,
                                        "post_generation": 21, "requested_position": 1,
                                        "before_position": 0, "after_position": 0.99, "note": "private-replay-text"}],
                   "unverified_storage_scrolls": 1, "fault_frame": {"pages": ["research"]},
                   "recovery_frames": [observed]}]
    }), encoding="utf8")
    node = stack.enter_context(TestClient(create_app(remote.hub, 28574, workspace=remote, dist=None),
                                         base_url="http://127.0.0.1:28574", headers={"X-ALAS-Client": "1"}))

    def request(path, session=None, payload=None, **kwargs):
        import os
        import time
        if latency := os.getenv("ALAS_TEST_PEER_LATENCY_MS"):
            time.sleep(int(latency) / 1000)
        if payload is None:
            response = node.get("/api/" + path)
        else:
            response = node.post("/api/" + path, content=payload, headers={
                "X-ALAS-Session": session, "Content-Type": "application/json"})
        return response.status_code, response.json()

    registry = app.state.hosts
    key = "a" * 16
    spec = {"name": "测试 Linux", "kind": "wsl", "address": "Ubuntu", "service": 28574}
    registry.entries[key] = spec
    registry.links[key] = SimpleNamespace(spec=spec, client=None, secret="", ready=True, request=request, close=lambda: None)
