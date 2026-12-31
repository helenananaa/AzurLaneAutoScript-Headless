"""Native ALAS bridge tests with a fake retained project and a synthetic task loop."""

import ast
import importlib.util
import os
import shutil
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alas_headless.core_driver import BRIDGE, AlasDriver, adjacent, output_path
from autoscript_core.agent.model import AgentError, Policy, Profile, StartRefused
from autoscript_core.agent.node import LocalAgent
from autoscript_core.agent.state import Journal
from alas_headless.console import control
from alas_headless.console.files import ConsoleError
from alas_headless.console.service import ROOT, ManagedInstance

from tests.test_operator_console import instance as instance  # noqa: PLC0414
from tests.test_operator_console import publish, read, windows, write
from tests.test_operator_console import stub_service as stub_service  # noqa: PLC0414
from tests.test_scheduler_failure_screenshot import load_runner


def complete(instance, *, project="queue", port=53901):
    path = instance.directory / "runtime-config.json"
    base = read(path)
    linux = base["container_engine"] == "linux-docker"
    runtime = dict(
        base,
        schema="alas-headless.runtime-config/v1",
        component="test.package/.Activity",
        project_instance=project,
        host_class="linux-docker" if linux else "windows-wsl2-x86_64-redroid",
        distro="Linux" if linux else "Ubuntu-22.04",
        image_manifest_digest="sha256:" + "b" * 64,
        serial=f"127.0.0.1:{port}",
        container_id=("alas-redroid-linux-" if linux else "alas-redroid-wsl-") + project,
        userdata_path=f"/home/test/{project}-data",
        manager_script=str(instance.directory / ("not-a-real-manager.sh" if linux else "not-a-real-manager.ps1")),
        project_artifact_directory=str(instance.directory),
    )
    write(path, runtime)
    config = Path(read(instance.directory / "manifest.json")["alas_root"]) / "config/profile.json"
    data = read(config)
    data["Alas"]["Emulator"]["Serial"] = runtime["serial"]
    write(config, data)
    return runtime


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("stub_bridge", BRIDGE)
    wrapper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wrapper)
    runner = load_runner(monkeypatch)
    config = write(tmp_path / "config.json", {"revision": 1})
    return wrapper.Bridge(runner, tmp_path / "operator-agent.json", config)


def test_wait_uses_native_decision_and_restores_event(bridge):
    event = threading.Event()
    when = datetime.now() + timedelta(hours=1)

    def wait_until(future):
        signal = read(bridge.sidecar)
        assert signal["phase"] == "idle" and signal["next_run"] == future.timestamp()
        assert not app.stop_event.is_set()
        bridge.marker.touch()
        assert app.stop_event.is_set()
        raise SystemExit(0)

    app = SimpleNamespace(
        stop_event=event,
        wait_until=wait_until,
        run=lambda: None,
        loop=lambda: app.wait_until(when),
    )
    assert bridge.native_loop(bridge.runner.run_native_loop, app)
    assert app.stop_event is event and app.wait_until is wait_until and event.is_set()
    assert bridge.yielded and bridge.wake == when.timestamp() and bridge.revision


def test_config_reload_or_immediate_retry_invalidates_wait(bridge):
    def wait_until(future):
        if future > datetime.now(future.tzinfo):
            assert read(bridge.sidecar)["phase"] == "idle"
            write(bridge.config, {"revision": 2})
        else:
            assert read(bridge.sidecar)["phase"] == "busy"
        return False

    def loop():
        assert app.wait_until(datetime.now()) is False
        assert app.wait_until(datetime.now() + timedelta(hours=1)) is False

    app = SimpleNamespace(stop_event=threading.Event(), run=lambda: None, loop=loop, wait_until=wait_until)
    assert not bridge.native_loop(bridge.runner.run_native_loop, app)
    assert bridge.wake is None and read(bridge.sidecar)["phase"] == "busy"


def test_immediate_retry_does_not_depend_on_float_timestamp_rounding(bridge):
    class RetryTimestamp(datetime):
        def timestamp(self):
            # Even a rounded-up timestamp must not turn a due retry into idle.
            return super().timestamp() + 1

    def loop():
        bridge.marker.touch()
        app.wait_until(RetryTimestamp.now())

    app = SimpleNamespace(stop_event=threading.Event(), run=lambda: None, loop=loop,
                          wait_until=lambda _: pytest.fail("rounded timestamp caused an idle wait"))
    assert bridge.native_loop(bridge.runner.run_native_loop, app)
    assert bridge.yielded and bridge.wake is None


def test_rotation_never_sets_native_event_inside_a_task(bridge):
    seen = []

    def task(name):
        seen.append(name)
        bridge.marker.touch()
        assert app.stop_event is original and not app.stop_event.is_set()
        app.wait_until(datetime.now() + timedelta(hours=1))
        assert read(bridge.sidecar)["phase"] == "busy"
        seen.append("completed")

    def loop():
        app.run("active")
        assert not original.is_set()
        app.run("never run")

    original = threading.Event()
    app = SimpleNamespace(stop_event=original, run=task, loop=loop, wait_until=lambda future: True)
    assert bridge.native_loop(bridge.runner.run_native_loop, app)
    assert original.is_set() and seen == ["active", "completed"] and bridge.wake is None


@pytest.mark.parametrize("running,cleanup", [(True, True), (False, False)])
def test_worker_will_not_adopt_live_project_or_skip_cleanup(bridge, running, cleanup):
    backend = SimpleNamespace(
        config=SimpleNamespace(stop_container_on_cleanup=cleanup),
        existing_project=lambda: {"initially_running": running},
    )
    with pytest.raises(RuntimeError):
        bridge.attach(backend).existing_project()


def test_reject_wrong_target_and_dirty_managed_config(instance):
    complete(instance)
    bundle = instance.directory
    driver = AlasDriver("A", bundle)
    path = bundle / "runtime-config.json"
    raw = read(path)
    for changes in (
        {"container_id": "other"},
        {"userdata_path": "/home/test/second-data"},
        {"stop_container_on_cleanup": False},
        {"unity_command_line": ""},
    ):
        write(path, {**raw, **changes})
        with pytest.raises(ValueError):
            AlasDriver("B", bundle)
    write(path, raw)
    manifest = bundle / "manifest.json"
    write(
        manifest,
        {
            **read(manifest),
            "scheduler_budgets": ["ALAS_SEMANTIC_SHOP_PURCHASE_BUDGET=1"],
        },
    )
    with pytest.raises(StartRefused):
        driver.start(uuid4().hex)
    with pytest.raises(StartRefused):
        AlasDriver("B", bundle).start(uuid4().hex)


@pytest.mark.parametrize("engine", ["wsl-docker", "linux-docker"])
def test_different_config_files_still_reject_shared_adb_or_project(instance, tmp_path, engine):
    path = instance.directory / "runtime-config.json"
    write(path, {**read(path), "container_engine": engine})
    complete(instance)
    a = AlasDriver("A", instance.directory)
    directory = tmp_path / "other"
    other = ManagedInstance("B", directory)
    shutil.copytree(instance.directory, directory)
    second = tmp_path / "second"
    shutil.copytree(a.bundle.root, second)
    write(
        directory / "manifest.json",
        {**read(directory / "manifest.json"), "alas_root": str(second)},
    )

    def bind():
        b = AlasDriver("B", directory)
        return LocalAgent(
            Journal(tmp_path / "state", "pc"),
            Policy(),
            [(Profile("A", "alas", "one"), a), (Profile("B", "alas", "two"), b)],
        )

    complete(other, project="other")
    with pytest.raises(AgentError, match="共用"):
        bind()
    complete(other, port=53902)
    with pytest.raises(AgentError, match="共用"):
        bind()
    complete(other, project="other", port=53902)
    assert len(bind().drivers) == 2


@windows
def test_direct_console_cannot_race_an_agent(instance, tmp_path):
    complete(instance)
    driver = AlasDriver("A", instance.directory)
    node = LocalAgent(Journal(tmp_path, "pc"), Policy(), [(Profile("A", "alas", "one"), driver)])
    with (
        node.open(),
        pytest.raises(AgentError, match="占用"),
        control.native_owner(driver.bundle),
    ):
        pytest.fail("independent launch bypassed agent")


# Use the actual parser, owner, preparation, native loop, publication and cleanup context.
# The isolated scripts directory does not contain any device modules or game runtime.
FAKE_PROJECT = """
from types import SimpleNamespace
from datetime import timedelta

def project_backend(path):
    config = SimpleNamespace(**json.loads(path.read_text(encoding='utf-8')), stop_container_on_cleanup=True)
    backend = SimpleNamespace(serial=config.serial, package=config.package, config=config, running=False)
    backend.existing_project = lambda: {'initially_running':backend.running}
    def start(project):
        assert not project['initially_running']
        backend.running = True
        return dict(project, owned=True, serial=config.serial, image_manifest_digest=config.image_manifest_digest,
                    container_id=config.container_id)
    backend.start = start
    backend.wait_adb = lambda *args: None
    backend.wait_android_ready = lambda *args: {}
    backend.stop = lambda instance: setattr(backend, 'running', False)
    return backend

def run_scheduler(owner):
    sys.path.insert(0, str(ROOT / "python"))
    parser, args = parse_args()
    assert args.continuous and not args.restart_before_loop and args.stop_at
    assert args.native_task_settings and not args.budget and args.opsi_limits is None
    backend = project_backend(args.runtime_config)
    owner.enter_context(scheduler_owner(args.alas_root, backend.serial))
    name, _, _, _, _ = prepare_run_config(args.alas_root, {}, None, args.persistent_config, runtime=backend)
    record = dict(serial=backend.serial, stop_file=str(args.stop_file), run_config=name)
    result = dict(record, schema='alas-headless.original-scheduler-live/v1', passed=False, terminal=False,
                  tasks=[], project={})
    write_scheduler_receipt(args.output, result)
    write_scheduler_receipt(args.runtime_config.parent / 'operator-current.json',
                            dict(record,pid=os.getpid(),output=str(args.output),config_sync="alas-config-lock/v1"))
    with managed_project(backend, result['project']):
        def wait(future):
            until = time.monotonic()+12
            while time.monotonic()<until:
                if app.stop_event.is_set():
                    raise SystemExit(0)
                time.sleep(.025)
            raise RuntimeError('test timeout')
        def task(name):
            log = args.alas_root / 'log' / (datetime.now().strftime('%Y-%m-%d') + '_profile.txt')
            log.parent.mkdir(exist_ok=True)
            log.write_text(datetime.now().strftime('%Y-%m-%d %H:%M:%S') + ' | INFO | ' + backend.config.project_instance + '\\n')
            result['tasks'].append({'command':name,'selected_task':'Restart','terminal':True,
                                    'return':True,'started_at':time.time()})
            write_scheduler_receipt(args.output, result)
        def loop():
            app.run('restart')
            app.wait_until(datetime.now() + timedelta(hours=1))
        app = SimpleNamespace(stop_event=threading.Event(), loop=loop, wait_until=wait, run=task)
        result['passed'] = run_native_loop(app)
    result['terminal'] = True
    write_scheduler_receipt(args.output, result)
    return 0
"""


@pytest.fixture
def fake_driver(stub_service):
    complete(stub_service)
    root = Path(read(stub_service.directory / "manifest.json")["alas_root"])
    (root / "alas.py").write_text(
        "raise AssertionError('preflight must not import the game')\n"
        "class AzurLaneAutoScript:\n"
        "    def run(self, command): pass\n"
        "    def wait_until(self, future): pass\n"
        "    def loop(self): pass\n",
        encoding="utf-8",
    )
    runner = stub_service.runner
    # Optionally review another trusted checkout without editing it or importing its runtime.
    source = Path(os.environ.get("ALAS_TEST_RUNNER_ROOT", ROOT))
    # The real worker inserts its own Python source directory before taking
    # the scheduler lock. The test worker only needs that lock implementation.
    sync = Path("python/alas_headless/config_sync.py")
    (stub_service.repo / sync).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source / sync, stub_service.repo / sync)
    launcher = Path("scripts/windows/run-alas-local-scheduler.ps1")
    shutil.copyfile(source / launcher, stub_service.repo / launcher)
    runner.write_text(
        (source / "scripts/python" / runner.name).read_text(encoding="utf-8") + FAKE_PROJECT,
        encoding="utf-8",
    )
    shutil.copyfile(
        source / "scripts/python/run_alas_configured_task_live.py",
        runner.parent / "run_alas_configured_task_live.py",
    )
    return AlasDriver("A", stub_service.directory, repo=stub_service.repo)


@pytest.mark.skipif(
    not os.environ.get("ALAS_TEST_ROOT"),
    reason="requires an isolated patched ALAS source",
)
def test_pinned_native_wait_yields_at_its_own_event_check(bridge):
    source = Path(os.environ["ALAS_TEST_ROOT"]) / "alas.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    owner = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "AzurLaneAutoScript")
    method = next(n for n in owner.body if isinstance(n, ast.FunctionDef) and n.name == "wait_until")
    seen = []

    def sleep(_):
        assert not seen
        seen.append(read(bridge.sidecar)["phase"])
        bridge.marker.touch()

    scope = {
        "time": SimpleNamespace(sleep=sleep),
        "datetime": datetime,
        "timedelta": timedelta,
        "logger": SimpleNamespace(info=lambda *_: None),
    }
    exec(  # noqa: S102 - isolated ALAS test method
        compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"), scope
    )
    when = datetime.now() + timedelta(hours=1)
    app = SimpleNamespace(
        config_name="test",
        stop_event=threading.Event(),
        run=lambda: None,
        config=SimpleNamespace(start_watching=lambda: None, should_reload=lambda: False),
    )
    app.wait_until = lambda future: scope["wait_until"](app, future)
    app.loop = lambda: app.wait_until(when)
    assert bridge.native_loop(bridge.runner.run_native_loop, app)
    assert seen == ["idle"] and bridge.wake == when.timestamp() and bridge.yielded


@windows
def test_real_plan_and_native_loop_recover_idle_and_release(fake_driver, tmp_path):
    a = fake_driver
    node = LocalAgent(
        Journal(tmp_path / "state", "pc"),
        Policy(min_session=0),
        [(Profile("A", "alas", "one", enabled=True), a)],
    )
    with node.open():
        node.tick()
        r = node.records["A"]
        assert r.phase == "starting", r.detail
        child = a._process
        try:
            output = output_path(a.bundle, r.token)
            until = time.monotonic() + 7
            while time.monotonic() < until and child.poll() is None:
                if (
                    adjacent(output, ".agent.json").is_file()
                    and read(adjacent(output, ".agent.json"))["phase"] == "idle"
                ):
                    break
                time.sleep(0.05)
            assert child.poll() is None
            assert a.instance.snapshot().report.state == "running"
            assert a.observe(r.token).phase == "idle"
        except BaseException:
            if child.poll() is None:
                child.wait(timeout=15)
            raise
    # Simulate an Agent restart while the ALAS worker is still executing.
    other = AlasDriver("A", a.bundle.directory, repo=a.instance.repo)
    node = LocalAgent(node.journal, node.policy, [(Profile("A", "alas", "one", enabled=True), other)])
    with node.open():
        try:
            node.tick()
            assert node.records["A"].phase == "draining"
            assert adjacent(output, ".yield").is_file() and not adjacent(output, ".stop").exists()
            assert child.wait(timeout=6) == 0
            node.tick()
            assert node.records["A"].phase == "sleeping" and not node.used
            assert node.records["A"].next_run > time.time() + 3500
            assert a.instance.snapshot().report.cleanup
        finally:
            if child.poll() is None:
                child.wait(timeout=15)


def second_driver(a, tmp_path):
    directory = tmp_path / "second-bundle"
    root = tmp_path / "second-root"
    shutil.copytree(a.bundle.directory, directory)
    shutil.copytree(a.bundle.root, root)
    manifest = directory / "manifest.json"
    write(manifest, {**read(manifest), "alas_root": str(root)})
    service = ManagedInstance("B", directory, repo=a.instance.repo)
    complete(service, project="next", port=53902)
    return AlasDriver("B", directory, repo=a.instance.repo)


@pytest.mark.parametrize("slots", [1, 2])
@windows
def test_two_isolated_real_python_workers(fake_driver, tmp_path, slots):
    a, b = fake_driver, second_driver(fake_driver, tmp_path)
    drivers = {"A": a, "B": b}
    node = LocalAgent(
        Journal(tmp_path / "state", "pc"),
        Policy(slots=slots, min_session=0),
        [(Profile(k, "alas", "key-" + k, "queued", enabled=True), d) for k, d in drivers.items()],
    )
    tokens = {}
    children = {}
    with node.open():
        try:
            until = time.monotonic() + 17
            while time.monotonic() < until:
                node.tick()
                for k, r in node.records.items():
                    assert r.phase not in {"blocked", "failed"}, (k, r.detail)
                    if r.token and k not in tokens:
                        tokens[k] = r.token
                        children[k] = drivers[k]._process
                        if k == "B" and slots == 1:
                            assert children["A"].poll() == 0
                            assert node.records["A"].phase == "sleeping"
                assert sum(p.poll() is None for p in children.values()) <= slots
                if all(r.phase == "sleeping" for r in node.records.values()):
                    break
                time.sleep(0.075)
            assert len(set(tokens.values())) == 2
            assert not node.used and all(r.phase == "sleeping" for r in node.records.values())
            assert all(p.poll() == 0 for p in children.values())
            for k, d in drivers.items():
                snapshot = d.instance.snapshot()
                path = output_path(d.bundle, tokens[k])
                assert snapshot.session.output == path and snapshot.report.state == "stopped"
                assert read(path)["project"]["container_id"] == d.runtime.container_id
                assert adjacent(path, ".yield").is_file() and not adjacent(path, ".stop").exists()
                assert not output_path(d.bundle, tokens["B" if k == "A" else "A"]).exists()
                entries = d.instance.logs(snapshot)
                assert len(entries) == 1 and entries[0]["text"].endswith(d.runtime.project_instance)
            # A config change invalidates A's wait alone. Leave B's native schedule untouched.
            data = read(a.bundle.config_path)
            data["Hard"]["Storage"]["flag"] = True
            write(a.bundle.config_path, data)
            node.tick()
            assert node.records["A"].phase == "starting" and node.records["A"].token != tokens["A"]
            assert node.records["B"].phase == "sleeping" and b._process is None
            until = time.monotonic() + 8
            while node.used and time.monotonic() < until:
                node.tick()
                time.sleep(0.05)
            assert node.records["A"].phase == "sleeping"
            assert len(list(a.bundle.directory.glob("operator-agent-*.json.yield"))) == 2
            assert len(list(b.bundle.directory.glob("operator-agent-*.json.yield"))) == 1
        finally:
            for d in drivers.values():
                if d._process and d._process.poll() is None:
                    d._process.wait(timeout=15)


def test_unavailable_task_retry_boundary_still_honors_pause(bridge):
    event = threading.Event()

    def loop():
        bridge.marker.touch()
        app.wait_until(datetime.now())

    app = SimpleNamespace(
        stop_event=event, run=lambda: None, loop=loop, wait_until=lambda _: pytest.fail("ignored yield")
    )
    assert bridge.native_loop(bridge.runner.run_native_loop, app)
    assert event.is_set() and bridge.yielded and bridge.wake is None


@windows
def test_bad_native_version_cannot_start_or_reserve_indefinitely(fake_driver):
    (fake_driver.bundle.root / "alas.py").write_text("class AzurLaneAutoScript: pass")
    with pytest.raises(StartRefused, match="边界"):
        fake_driver.start(uuid4().hex)
    assert not fake_driver.bundle.session_path.exists()


@pytest.mark.parametrize(
    "bad", ["live", "sidecar", "owned", "target", "cleanup", "not_released", "stop", "ok",
            "agreement", "login", "interrupted-error", "bad-code"]
)
def test_release_requires_consistent_native_and_agent_evidence(instance, monkeypatch, bad):
    complete(instance)
    d = AlasDriver("A", instance.directory)
    token = uuid4().hex
    path = output_path(d.bundle, token)
    publish(instance, stem=path.stem)
    current = read(d.bundle.session_path)
    doc = read(path)
    doc["project"].update(
        owned=bad != "owned",
        initially_running=False,
        serial=d.bundle.serial,
        image_manifest_digest=d.runtime.image_manifest_digest,
        container_id="other" if bad == "target" else d.runtime.container_id,
        cleanup_completed=bad != "cleanup",
    )
    manual = bad in ("agreement", "login", "interrupted-error", "bad-code")
    if manual:
        doc.update(passed=False, tasks=[dict(command="restart", terminal=True, started_at=1750012345,
                                            startup_interrupted="login" if bad == "login" else "agreement")])
        if bad == "interrupted-error":
            doc["error"] = "real task failure"
    write(path, doc)
    if bad == "stop":
        adjacent(path, ".stop").touch()
    sidecar = {
        "schema": "alas-headless.agent-worker/v1",
        "phase": "finished",
        "pid": current["pid"],
        "output": "another.json" if bad == "sidecar" else path.name,
        "released": bad != "not_released",
        "yielded": not manual,
        "code": 2 if bad == "bad-code" else 1 if manual else 0,
        "next_run": time.time() + 1000,
        "revision": "v1",
    }
    write(adjacent(path, ".agent.json"), sidecar)
    monkeypatch.setattr("psutil.pid_exists", lambda pid: bad == "live")
    allowed = {"live": "draining", "stop": "stopped", "ok": "released"}
    if manual:
        observed = d.observe(token)
        if bad in ("agreement", "login"):
            assert observed.phase == "stopped" and "临时登录" in observed.detail
        else:
            assert observed.phase == "failed"
    elif bad in allowed:
        assert d.observe(token).phase == allowed[bad]
    else:
        with pytest.raises(ConsoleError):
            d.observe(token)


@windows
def test_core_can_edit_while_worker_waits(fake_driver, tmp_path):
    from alas_headless.core_instance import CoreInstance

    driver = fake_driver
    node = LocalAgent(
        Journal(tmp_path / "state", "pc"), Policy(min_session=120),
        [(Profile("A", "alas", "one", enabled=True), driver)],
    )
    with node.open():
        node.tick()
        child = driver._process
        try:
            deadline = time.monotonic() + 7
            while node.records["A"].phase != "idle" and time.monotonic() < deadline:
                time.sleep(0.1)
                node.tick()
            assert node.records["A"].phase == "idle"
            profile = CoreInstance(node, "A")
            view = profile.snapshot()
            assert view.can_edit and not view.can_start
            profile.save(view, [{"path": "Hard.Scheduler.Enable", "value": False}])
            assert not read(driver.bundle.config_path)["Hard"]["Scheduler"]["Enable"]
            assert profile.snapshot().session == view.session and child.poll() is None
        finally:
            node.pause("A")
            child.wait(timeout=15)
