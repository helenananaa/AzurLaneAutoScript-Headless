"""Host acceptance with local fixtures and a simulated single slot. No device or live runner."""

import json
import os
import shutil
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from tests.alas_test_source import pinned_alas_root
from types import SimpleNamespace

import pytest
from autoscript_core import AgentError, Journal, LocalAgent
from autoscript_core.agent.demo import Clock, ExampleGame
from autoscript_core.agent.model import Policy, Profile

pytest.importorskip("autoscript_host.sdk_v2", reason="optional AutoScript Host SDK v2")
from alas_headless.console import control, service
from alas_headless.console.files import Bundle
from alas_headless.console.service import ManagedInstance
from alas_headless.core_instance import CoreInstance
from alas_headless.core_plugin_v2 import plugin
from autoscript_host.plugins import Registry
from autoscript_host.sdk_v2 import validate_changes, validate_group, workspace_payload
from autoscript_host.service import Host, Observer

from tests.test_agent_alas import complete
from tests.test_agent_alas import fake_driver as fake_driver  # noqa: PLC0414
from tests.test_operator_console import stub_service as stub_service  # noqa: PLC0414
from tests.test_operator_console import SERIAL, SWITCH, publish, read, windows, write
from tests.test_operator_console import instance as instance  # noqa: PLC0414


def by_id(items):
    return {item["id"]: item for item in items}


def fields(doc):
    return {f["path"]: f for p in doc["panels"] for g in p["groups"] for f in g["items"]}


def actions(console):
    return by_id(workspace_payload(console)["actions"])


def observer(tmp_path, *views):
    host = Observer(Registry(tmp_path / "registry", v2=("alas",)), {"alas": plugin})
    host.attach("alas", [f"alas-{i}" for i in range(len(views))], views)
    return host


def test_pinned_native_catalog(tmp_path, instance):
    upstream = Path(os.getenv("ALAS_V2_UPSTREAM", pinned_alas_root()))
    if not upstream.is_dir():
        pytest.skip("set ALAS_V2_UPSTREAM to the offline upstream Git checkout")
    commit = read(Path("integration/alas/upstream-lock.json"))["commit"]

    def load(relative):
        return json.loads(
            subprocess.check_output(
                ["git", "-C", str(upstream), "show", f"{commit}:{relative}"],
                env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
                timeout=20,
            )
        )

    bundle, _ = Bundle.load(instance.directory)
    data = load("config/template.json")
    # Event menus in the new template use distinct CN and TW defaults. Exercise
    # the same explicit client selection as a Linux deployment.
    runtime = read(bundle.runtime_path)
    runtime.update(package="com.bilibili.azurlane")
    write(bundle.runtime_path, runtime)
    data["Alas"]["Emulator"].update(Serial=SERIAL, PackageName=runtime["package"])
    write(bundle.config_path, data)
    for relative in ("argument/args.json", "argument/menu.json", "i18n/zh-CN.json"):
        path = "module/config/" + relative
        write(bundle.root / path, load(path))
    console = observer(tmp_path, instance).consoles["alas-0"]
    doc = console.settings()
    tasks = console.read()["tasks"]
    panels = {p["name"]: p for p in doc["panels"]}
    expected = {name for name, task in data.items() if "Scheduler" in task}
    assert {t["name"] for t in tasks} == expected <= panels.keys()
    # The current baseline adds Island and EventShop panels to the retained desktop catalog.
    n_panels, n_tasks, n_fields = (69, 58, 895) if "IslandGeneral" in data else (59, 50, 838)
    assert len(panels) == len(doc["panels"]) == n_panels
    items = fields(doc)
    assert len(items) == sum(len(g["items"]) for p in panels.values() for g in p["groups"])
    assert all(p["category"] and p["groups"] and p["title"] for p in panels.values())
    assert any(i["help"] for i in items.values())
    editable = {path for path, item in items.items() if item["editable"]}
    assert len(tasks) == n_tasks and len(items) == n_fields
    assert "Benchmark" not in panels
    assert not any(key.startswith(("Alas.Emulator.", "Alas.EmulatorInfo.", "Alas.DropRecord.")) for key in items)
    assert "Alas.Error.ScreenshotLength" not in items
    assert "Alas.Error.OnePushConfig" not in items
    assert items["Alas.Optimization.ScreenshotInterval"]["title"] == "游戏状态刷新间隔"
    assert "Alas.Error.SaveError" in editable
    assert {key.split(".")[0] for key in editable if key.endswith(".Scheduler.Enable")} == (
        expected - {"Commission", "Research", "Reward", "Restart"}
    )
    assert {"Main.StopCondition.StageIncrease", "Main.StopCondition.RunCount", "Main.Campaign.Use2xBook",
            "ShopFrequent.GeneralShop.UseGems", "Hard.Scheduler.NextRun", "Awaken.Scheduler.Enable"} <= editable
    keys = sorted(editable)
    for i in range(0, len(keys), 32):
        validate_changes(
            {**doc, "writable": True}, doc["revision"],
            [{"path": key, "value": items[key]["value"]} for key in keys[i:i+32]],
        )
    assert SERIAL not in json.dumps(doc)


def test_v1_default_and_v2_explicit_demo(tmp_path):
    clock = Clock()
    for api in (1, 2):
        registry = Registry(tmp_path / "extensions", v2=("alas",) if api == 2 else ())
        adapter = registry.load("alas")
        assert adapter.id == "alas" and adapter.version_api == api
        node = LocalAgent(Journal(tmp_path / str(api), "offline"), Policy(), adapter.demo(clock), clock=clock)
        host = Host(node, demo=True, plugins={"alas": adapter}, registry=registry)
        with node.open():
            node.tick()
            node.tick()
            group, console = host.groups["alas"], host.consoles["C"]
            assert isinstance(group.native_hub.at(0).instance, CoreInstance)
            assert node.used == 1 and console.current() == "Hard"
            before = node.status()
            doc = console.settings()
            assert doc["writable"] and len(doc["panels"]) == 8
            if api == 1:
                assert group.native_server is not None and adapter.terminal
                assert not hasattr(console, "control")
                assert fields(doc)["Hard.Scheduler.Enable"]["editable"]
                with pytest.raises(AgentError):
                    host.instance("C", "workspace")
            else:
                assert group.native_server is adapter.terminal is console.control is None
                packet = host.instance("C", "workspace")
                assert all(not a["enabled"] and a["reason"] for a in packet["actions"])
                assert by_id(packet["resources"])["sorties"]["value"] == 3
                assert by_id(packet["pages"])["records"]["components"][1]["kind"] == "table"
                assert fields(doc)["Hard.Scheduler.Enable"]["editable"]
                state = console.read()
                assert state["tasks"][0]["name"] == "Hard" and state["logs"] and state["history"]
                assert state["tasks"][0]["nextRun"] == datetime.fromtimestamp(clock() + 35 * 60).isoformat(
                    " "
                )
                state["tasks"][0].clear()
                state["logs"][0].clear()
                assert console.read()["tasks"][0] and console.read()["logs"][0]
            assert console.save(doc["revision"], SWITCH)
            assert not fields(console.settings())["Hard.Scheduler.Enable"]["value"]
            assert node.status() == before


def test_observe_verified_receipt_redaction_and_task_fallback(tmp_path, instance):
    instance.control_enabled = True  # Even a privileged injected view cannot confer control.
    manifest = instance.directory / "manifest.json"
    write(
        manifest,
        {
            **read(manifest),
            "scheduler_opsi_limits": {
                "min_farming_ap": 0,
                "daily_purchases": [{"secret": "order-private"}],
                "abyssal_cycles": 1,
                "abyssal_loggers": 0,
                "stronghold_cycles": 1,
                "month_boss_cycles": 1,
                "obscure_cycles": 0,
                "beacon_battles": True,
                "unknown": 123,
            },
        },
    )
    bundle, data = Bundle.load(instance.directory)
    data["ExtraTask"] = {"Scheduler": {"Enable": False, "NextRun": "2100-01-01 12:34:56"}}
    write(bundle.config_path, data)
    (bundle.root / "log").mkdir()
    (bundle.root / "log/2020-01-01_profile.txt").write_text(
        "".join(
            f"2020-01-01 00:00:00 | INFO | {line}\n"
            for line in (
                "可公开日志",
                "token=secret",
                SERIAL,
                "/home/private-file",
                "python --flag secret",
                "C:\\private",
            )
        ),
        encoding="utf8",
    )
    output, _ = publish(instance)
    receipt = read(output)
    receipt["tasks"][0].update(
        started_at=1770000000.5,
        elapsed_seconds=1.23,
        remaining_action_grants={"campaign.sortie": 0, "secret": 4},
    )
    receipt["trace"] = "receipt-private"
    write(output, receipt)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    host = observer(tmp_path, instance, ManagedInstance("同设备", instance.directory))
    key = "alas-0"
    console = host.consoles[key]
    assert console.device_label == host.consoles["alas-1"].device_label
    assert console.control is console.save is None
    assert console.observed()[0] == "stopped" and console.current() == ""
    doc, state, packet = [host.instance(key, part) for part in ("settings", "state", "workspace")]
    assert not doc["writable"] and not any(a["enabled"] for a in packet["actions"])
    assert all(t["name"] in {p["name"] for p in doc["panels"]} for t in state["tasks"])
    assert not fields(doc)["ExtraTask.Scheduler.Enable"]["editable"]
    assert len(state["logs"]) == 1 and "可公开日志" in state["logs"][0]["text"]
    assert len(state["history"]) == 1 and "hard · 已返回" in state["history"][0]
    assert by_id(packet["resources"])["remaining"]["value"] == 0
    pages = by_id(packet["pages"])
    timeline = by_id(pages["records"]["components"])["calls"]
    assert timeline["kind"] == "timeline" and timeline["events"][0]["at"] == 1770000000
    budgets = by_id(pages["budgets"]["components"])
    assert set(budgets) == {"plan"}
    assert "sorties" not in by_id(packet["resources"])
    assert "cutoff" not in by_id(packet["resources"])
    assert "截止" not in json.dumps(pages["budgets"], ensure_ascii=False)
    text = json.dumps([state, doc, packet, host.public()], ensure_ascii=False)
    for private in (
        SERIAL,
        "private",
        "secret",
        "sensitive",
        "test.package",
        "runtime-config",
        "profile.json",
    ):
        assert private not in text
    with pytest.raises(AgentError):
        host.save(key, doc["revision"], SWITCH)
    assert all(path.read_bytes() == content for path, content in before.items())


@pytest.mark.parametrize(
    "case,expected",
    [
        ("absent", "unavailable"),
        ("empty", "ok"),
        ("foreign", "unavailable"),
        ("stale", "stale"),
        ("no_stamp", "ok"),
        ("malformed", "unavailable"),
    ],
)
def test_record_availability(tmp_path, instance, case, expected):
    if case != "absent":
        path, _ = publish(instance, done=case != "stale", config="other" if case == "foreign" else "profile")
        payload = read(path)
        if case == "empty":
            write(path, {**payload, "tasks": []})
        elif case == "no_stamp":
            del payload["tasks"][0]["started_at"]
            write(path, payload)
        elif case == "malformed":
            write(path, {"serial": SERIAL})
    host = observer(tmp_path, instance, ManagedInstance("缺失", tmp_path / "absent"))
    packet = host.instance("alas-0", "workspace")
    records = by_id(packet["pages"])["records"]
    total = by_id(packet["resources"])["total"]
    assert records["status"] == total["status"] == expected
    if expected != "ok":
        assert records["hint"] and total["hint"]
    if expected == "unavailable":
        assert total["value"] is None and not host.consoles["alas-0"].read()["history"]
    if case == "empty":
        assert total["value"] == 0
    if case == "no_stamp":
        assert records["components"][1]["kind"] == "table"
    assert host.instance("alas-1", "settings")["panels"] == []
    assert all(p["status"] == "unavailable" for p in host.instance("alas-1", "workspace")["pages"])


@pytest.fixture
def managed_ports():
    # The endpoint lock spans independent ALAS roots on the same host. Keep
    # two disposable loopback ports reserved without running a listener.
    with socket.socket() as cn, socket.socket() as en:
        for endpoint in (cn, en):
            endpoint.bind(("127.0.0.1", 0))
        yield cn.getsockname()[1], en.getsockname()[1]


@pytest.fixture
def managed(instance, tmp_path, monkeypatch, managed_ports):
    class Morning(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 1, 8)

    monkeypatch.setattr(service, "datetime", Morning)
    monkeypatch.setattr(control, "spawn", lambda *a: pytest.fail("live runner forbidden"))
    clock = Clock()
    factory = plugin.factory(SimpleNamespace(repo=None))
    bindings = []
    for idx, key in enumerate(("CN", "EN")):
        directory = instance.directory
        if idx:
            directory = shutil.copytree(directory, tmp_path / "second")
            path = directory / "manifest.json"
            root = shutil.copytree(Path(read(path)["alas_root"]), tmp_path / "independent")
            write(path, {**read(path), "alas_root": str(root)})
        complete(ManagedInstance(key, directory), project="queue" + str(idx), port=managed_ports[idx])
        profile = Profile(key, "alas", f"private-account-{idx}")
        driver = factory(profile, {"bundle": str(directory)})
        fake = ExampleGame(key, clock)
        for method in ("start", "observe", "request_yield", "cutoff"):
            monkeypatch.setattr(driver, method, getattr(fake, method))
        bindings.append((profile, driver))
    node = LocalAgent(Journal(tmp_path / "state", "test"), Policy(slots=1), bindings, clock=clock)
    host = Host(node, registry=Registry(tmp_path / "registry", v2=("alas",)), plugins={"alas": plugin})
    with node.open():
        yield node, host


@windows
def test_managed_paused_atomic_save_and_permissions(managed):
    node, host = managed
    a, b = host.consoles.values()
    assert a.device_label != b.device_label
    doc = a.settings()
    rev = doc["revision"]
    assert doc["writable"] and doc["panels"][0]["category"] == "出击"
    assert fields(doc)["Hard.Scheduler.Enable"]["editable"]
    assert fields(doc)["Hard.Scheduler.NextRun"]["editable"]
    assert not fields(doc)["Commission.Scheduler.Enable"]["editable"]
    path = node.drivers["CN"].bundle.config_path
    before = path.read_bytes()
    for batch in (
        [],
        SWITCH * 33,
        SWITCH * 2,
        SWITCH + [{"path": "Other", "value": False}],
        [{"path": "Hard.Scheduler.Enable", "value": 1}],
        [{"path": "Exercise.Exercise.ExerciseStrategy", "value": "bad"}],
        [{"path": "Commission.Scheduler.Enable", "value": False}],
        [{"path": "Hard.Scheduler.Enable", "value": True, "command": "start"}],
    ):
        with pytest.raises(AgentError):
            a.save(rev, batch)
        assert path.read_bytes() == before
    with pytest.raises(AgentError):
        b.save(rev, SWITCH)
    changes = SWITCH + [{"path": "Exercise.Exercise.ExerciseStrategy", "value": "sat0"}]
    assert host.save("CN", rev, changes)["message"]
    assert a.settings()["revision"] != rev
    after = read(path)
    assert after["Hard"]["Scheduler"]["Enable"] is False
    assert after["Hard"]["Scheduler"]["NextRun"] == json.loads(before)["Hard"]["Scheduler"]["NextRun"]
    assert after["Exercise"]["Exercise"]["ExerciseStrategy"] == "sat0"
    assert fields(b.settings())["Hard.Scheduler.Enable"]["value"] is True
    with pytest.raises(AgentError):
        a.save(rev, SWITCH)
    assert node.used == 0


@windows
def test_external_edit_and_native_validation_cannot_commit_partial_batch(managed):
    node, host = managed
    console = host.consoles["CN"]
    path = node.drivers["CN"].bundle.config_path
    old = console.settings()["revision"]
    data = read(path)
    data["Commission"]["Scheduler"]["Enable"] = False
    data["Hard"]["Scheduler"]["Enable"] = False
    write(path, data)
    original = path.read_bytes()
    with pytest.raises(AgentError):
        console.save(old, SWITCH)
    current = console.settings()
    assert current["writable"] and current["revision"] != old
    assert actions(console)["resume"]["enabled"]
    with pytest.raises(AgentError):
        console.save(current["revision"], [
            {"path": "Exercise.Exercise.ExerciseStrategy", "value": "sat0"},
            {"path": "Hard.Scheduler.NextRun", "value": "not-a-date"},
        ])
    assert path.read_bytes() == original and node.used == 0


@windows
def test_protected_queue_single_slot_and_no_direct_launch(managed):
    node, host = managed
    a, b = host.consoles.values()
    validate_group(host.groups["alas"], ["CN", "EN"])
    first = actions(a)
    assert first["resume"]["enabled"] and not first["pause"]["enabled"]
    rev = first["resume"]["revision"]
    for console, operation, token in (
        (b, "resume", rev),
        (a, "start", rev),
        (a, "pause", rev),
        (a, "resume", a.settings()["revision"]),
        (a, "pause", first["pause"]["revision"]),
    ):
        with pytest.raises(AgentError):
            console.control(operation, token)
    assert a.control("resume", rev) and node.used == 0 and node.records["CN"].phase == "queued"
    with pytest.raises(AgentError):
        a.control("resume", rev)
    with pytest.raises(AgentError):
        a.save(a.settings()["revision"], SWITCH)
    assert b.control("resume", actions(b)["resume"]["revision"])
    old = actions(a)["pause"]["revision"]
    node.tick()
    node.tick()
    assert node.used == 1 and node.records["CN"].phase == "busy"
    with pytest.raises(AgentError):
        a.control("pause", old)
    assert a.control("pause", actions(a)["pause"]["revision"])
    assert node.records["CN"].phase == "draining" and node.used == 1
    node.clock.now += 30
    node.tick()
    assert node.records["CN"].phase == "paused" and node.records["EN"].phase == "starting"
    assert node.used == 1


@windows
def test_single_use_concurrent_controls_and_binding_recheck(managed):
    node, host = managed
    a, b = host.consoles.values()
    rev = actions(a)["resume"]["revision"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(a.control, "resume", rev) for _ in range(2)]
    assert sum(isinstance(job.exception(), AgentError) for job in jobs) == 1
    assert node.records["CN"].phase == "queued" and node.used == 0
    token = actions(b)["resume"]["revision"]
    doc = b.settings()
    path = node.drivers["EN"].bundle.directory / "manifest.json"
    write(path, {**read(path), "scheduler_stop_local": "23:58"})
    with pytest.raises(AgentError):
        b.control("resume", token)
    with pytest.raises(AgentError):
        b.save(doc["revision"], SWITCH)
    assert not b.settings()["writable"] and not any(v["enabled"] for v in actions(b).values())
    assert node.records["EN"].phase == "paused" and node.used == 0


@windows
def test_no_authority_without_native_control(managed):
    node, _ = managed
    node.drivers["CN"].instance.control_enabled = False
    group = plugin.bind(node, ["CN"], None, False, None)
    console = group.instances["CN"]
    assert console.control is console.save is None
    assert not console.settings()["writable"]
    assert all(not a["enabled"] and a["reason"] for a in actions(console).values())


@windows
def test_queue_transition_refreshes_read_but_rejects_previous_action(managed):
    node, host = managed
    console = host.consoles["EN"]
    before = console.settings()
    assert before["writable"]
    token = actions(console)["resume"]["revision"]
    node.wake("EN")
    after = console.settings()
    assert not after["writable"] and before["revision"] != after["revision"]
    with pytest.raises(AgentError):
        console.control("resume", token)
    latest = actions(console)["pause"]["revision"]
    node.drivers["EN"].instance.control_enabled = False
    with pytest.raises(AgentError):
        console.control("pause", latest)
    assert node.records["EN"].phase == "queued" and node.used == 0


@windows
def test_shared_http_settings_and_no_native_mount(managed):
    from autoscript_host.server import create_app
    from fastapi.testclient import TestClient

    node, host = managed
    with TestClient(
        create_app(host, 25570, api_only=True),
        base_url="http://127.0.0.1:25570",
        headers={"x-alas-client": "1"},
    ) as client:
        overview = client.get("/api/overview").json()
        assert overview["plugin_api"] == {"alas": 2} and not overview["native"]
        assert client.get("/alas/api/bootstrap").status_code == 404
        assert client.get("/api/instance/CN/workspace").json()["api"] == 2
        path = "/api/instance/CN/settings"
        doc = client.get(path).json()
        patch = {"id": "CN", "revision": doc["revision"], "changes": SWITCH, "confirmed": True}
        assert client.post("/api/settings", json=patch).status_code == 403
        client.headers["x-alas-session"] = overview["session"]
        assert client.post("/api/control", json=patch).status_code == 404
        assert client.post("/api/settings", json={**patch, "confirmed": False}).status_code == 422
        assert client.post("/api/settings", json=patch).status_code == 200
        assert client.post("/api/settings", json=patch).status_code == 409
        assert fields(client.get(path).json())["Hard.Scheduler.Enable"]["value"] is False
        assert node.used == 0


@windows
def test_host_managed_queue_confirmation(managed):
    """Optional host extension added after the SDK 2.0.0 freeze."""
    controls = pytest.importorskip("autoscript_host.control", reason="host lacks managed confirmations")
    from autoscript_host.server import create_app
    from fastapi.testclient import TestClient

    node, host = managed
    host.controls = controls.ManagedControls(host, [])
    with TestClient(
        create_app(host, 25570, api_only=True),
        base_url="http://127.0.0.1:25570",
        headers={"x-alas-client": "1"},
    ) as client:
        overview = client.get("/api/overview").json()
        assert all(row["queue_control"] for row in overview["profiles"])
        client.headers["x-alas-session"] = overview["session"]
        for action, phase in (("resume", "queued"), ("pause", "paused")):
            ticket = client.get("/api/instance/CN/control").json()
            assert ticket["confirmation"] and ticket["action"] == action
            request = {"id": "CN", "action": action, "revision": ticket["revision"], "confirmed": True}
            assert client.post("/api/control", json={**request, "id": "EN"}).status_code == 409
            assert client.post("/api/control", json={**request, "confirmed": False}).status_code == 422
            assert client.post("/api/control", json=request).status_code == 200
            assert client.post("/api/control", json=request).status_code == 409
            assert node.records["CN"].phase == phase
            assert node.records["EN"].phase == "paused" and node.used == 0


def test_core_observes_multiple_bundles_without_write_permission(instance, tmp_path):
    args = SimpleNamespace(repo=None, bundle=[f"good={instance.directory}", f"bad={tmp_path / 'missing'}"])
    good, bad = plugin.observe(args, None)
    assert good.snapshot().tasks and not good.control_enabled
    assert bad.snapshot().report.state == "error" and not bad.control_enabled
    args.bundle.append(f"other={instance.directory}")
    with pytest.raises(AgentError):
        plugin.observe(args, None)


@windows
def test_existing_node_config_preflights_only_in_core(fake_driver, tmp_path, monkeypatch):
    config = pytest.importorskip("autoscript_host.node_config")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "state"))
    monkeypatch.setattr(control, "spawn", lambda *args: pytest.fail("preflight executed a game"))
    path = write(
        tmp_path / "node.json",
        {
            "schema": "alas-headless.node/v1",
            "node": "desktop",
            "policy": {"slots": 1},
            "profiles": [
                {
                    "id": "one",
                    "game": "alas",
                    "account": "private-key",
                    "mode": "queued",
                    "enabled": True,
                    "options": {"bundle": str(fake_driver.bundle.directory)},
                }
            ],
        },
    )
    args = SimpleNamespace(node=path, repo=fake_driver.instance.repo, manage_mumu=[], resume=[])
    before = {f: f.stat().st_mtime_ns for f in tmp_path.rglob("*") if f.is_file()}
    node, _ = config.configured(args, {"alas": plugin})
    result = config.preflight(node)
    assert result["profiles"][0]["ready"] and not result["executes_game"]
    assert all(s not in json.dumps(result) for s in ("private-key", "sensitive", SERIAL, "userdata"))
    assert before == {f: f.stat().st_mtime_ns for f in tmp_path.rglob("*") if f.is_file()}
