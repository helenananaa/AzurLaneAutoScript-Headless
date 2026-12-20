"""Managed console regressions with local files, fake processes and no Android access."""

import asyncio
import json
import os
import shutil
import sys
import time
from contextlib import suppress
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from alas_headless.console import control
from alas_headless.console.files import Bundle, ConsoleError
from alas_headless.console.receipts import Session
from alas_headless.console.service import ROOT, ManagedInstance
from alas_headless.tui.__main__ import main

windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows/WSL managed operator")
SERIAL = "127.0.0.1:53901"
SWITCH = [{"path": "Hard.Scheduler.Enable", "value": False}]


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def instance(tmp_path):
    directory = tmp_path / "bundle 日用"
    root = tmp_path / "test ALAS"
    write(
        directory / "manifest.json",
        {
            "scheduler_managed": True,
            "runtime_config": "runtime-config.json",
            "scheduler_config": "profile",
            "scheduler_seed": "unused",
            "alas_root": str(root),
            "python": sys.executable,
            "scheduler_stop_local": "23:59",
            "observer": {"revision": "example"},
            "scheduler_budgets": [
                "ALAS_SEMANTIC_MISSION_CLAIM_BUDGET=1",
                "ALAS_SEMANTIC_SHOP_PURCHASE_BUDGET=0",
            ],
        },
    )
    write(
        directory / "runtime-config.json",
        {
            "serial": SERIAL,
            "package": "test.package",
            "backend": "redroid",
            "container_engine": "wsl-docker",
        },
    )
    config = {
        "Alas": {
            "Emulator": {"Serial": SERIAL, "PackageName": "test.package"},
            "Error": {"OnePushConfig": "sensitive"},
        }
    }
    args = {"Alas": {"Error": {"OnePushConfig": {"type": "input"}}}}
    for name in ("Commission", "Hard", "Reward", "Research", "Restart", "Main", "Exercise"):
        config[name] = {
            "Scheduler": {
                "Enable": name != "Main",
                "Command": name,
                "NextRun": "2020-01-01 12:45:00" if name == "Hard" else "2100-01-01 00:00:00",
            }
        }
        args[name] = {
            "Scheduler": {
                "Enable": {"type": "checkbox"},
                "NextRun": {"type": "datetime"},
                "Command": {"type": "input", "display": "hide"},
            }
        }
    config["Commission"]["Commission"] = {"DoMajorCommission": False}
    config["Research"]["Research"] = {"UseCube": "do_not_use", "UsePart": "do_not_use"}
    config["Exercise"]["Exercise"] = {"ExerciseStrategy": "sun0"}
    args["Exercise"]["Exercise"] = {"ExerciseStrategy": {"type": "select", "option": ["sun0", "sat0"]}}
    config["Hard"]["Storage"] = {"secret": "private-data"}
    config["Hard"]["Hard"] = {"HardStage": "12-4", "HardFleet": 1}
    args["Hard"]["Storage"] = {"secret": {"type": "input"}}
    write(root / "config/profile.json", config)
    write(root / "module/config/argument/args.json", args)
    write(root / "module/config/argument/menu.json", {"Farm": {"tasks": ["Hard", "Main", "Hard"]}})
    write(root / "module/config/i18n/zh-CN.json", {"Task": {"Hard": {"name": "困难"}}})
    return ManagedInstance("日用", directory)


def publish(instance, *, done=True, config="profile", stem="operator-one"):
    receipt = instance.directory / (stem + ".json")
    stop = Path(str(receipt) + ".stop")
    data = {
        "schema": "alas-headless.original-scheduler-live/v1",
        "run_config": config,
        "stop_file": str(stop),
        "serial": SERIAL,
        "terminal": done,
        "passed": done,
        "project": {"cleanup_completed": done},
        "stop_at": "2026-01-01T10:41:00+08:00",
        "tasks": [
            {
                "command": "hard",
                "selected_task": "Hard",
                "started_at": 1770000000,
                "terminal": done,
                "return": True if done else None,
            }
        ],
    }
    write(receipt, data)
    write(
        instance.directory / "operator-current.json",
        {
            "output": str(receipt),
            "stop_file": str(stop),
            "pid": os.getpid(),
            "serial": SERIAL,
            "run_config": config,
        },
    )
    return receipt, stop


def test_read_only_cli_and_ledger(instance, capsys):
    publish(instance)
    files = {p: p.read_bytes() for p in instance.directory.parent.rglob("*") if p.is_file()}
    assert main(["--bundle", "日用=" + str(instance.directory), "--snapshot"]) == 0
    output = capsys.readouterr().out
    assert all(
        s not in output for s in [SERIAL, "sensitive", "private-data", "test.package", "manifest.json"]
    )
    public = json.loads(output)[0]
    assert public["stop_local"] == "23:59"
    assert public["report"]["state"] == "stopped"
    assert public["report"]["passed"] and public["report"]["cleanup"] and public["report"]["total"] == 1
    assert public["tasks"][0]["title"] == "困难"
    assert public["tasks"][0]["state"] == "pending"
    assert public["tasks"][-1]["state"] == "disabled"
    assert not any(public[k] for k in ("can_edit", "can_start", "can_stop"))
    view = instance.snapshot()
    doc = instance.document(view)
    assert doc.schema.get_all_configurable_tasks()[0] == ("Hard", "困难")
    assert len(doc.schema.get_all_configurable_tasks()) == len(doc.schema.args)
    assert "private-data" not in str(doc.groups("Hard")) and "sensitive" not in str(doc.groups("Alas"))
    assert "Command" not in str(doc.groups("Hard"))
    assert doc.groups("Hard")[0]["items"][0]["evidence"] == "有实机记录"
    for action in [instance.start, instance.stop, lambda v: instance.save(v, SWITCH)]:
        with pytest.raises(ConsoleError):
            action(view)
    assert files == {p: p.read_bytes() for p in instance.directory.parent.rglob("*") if p.is_file()}


def test_one_bad_bundle_does_not_disable_others(instance, capsys):
    assert (
        main(
            [
                "--snapshot",
                "--bundle",
                "bad=" + str(instance.directory / "nope"),
                "--bundle",
                str(instance.directory),
            ]
        )
        == 1
    )
    bad, good = json.loads(capsys.readouterr().out)
    assert bad["report"]["state"] == "error" and good["tasks"]
    for args in [
        ["--demo", "--control"],
        ["--bundle", "same", "--bundle", "same"],
        ["--snapshot", "--control", "--bundle", "bad"],
    ]:
        with pytest.raises(SystemExit):
            main(args)


@pytest.mark.parametrize(
    "key,value",
    [
        ("scheduler_config", "../x"),
        ("scheduler_managed", 1),
        ("runtime_config", "../config/profile.json"),
        ("scheduler_stop_local", "24:00"),
        ("scheduler_budgets", ["ALAS_SEMANTIC_ALLOW_TACTICAL_REWARDS=1"] * 2),
    ],
)
def test_bad_manifest_is_not_actionable(instance, key, value):
    manifest = instance.directory / "manifest.json"
    write(manifest, {**read(manifest), key: value})
    instance.control_enabled = True
    view = instance.snapshot()
    assert view.report.state == "error" and not (view.can_edit or view.can_start or view.can_stop)


def test_metadata_missing_preserves_independent_tasks(instance):
    bundle, _ = Bundle.load(instance.directory)
    (bundle.root / "module/config/i18n/zh-CN.json").unlink()
    view = instance.snapshot()
    assert view.warning and not view.can_edit
    assert view.tasks[0]["title"] == "Hard"
    (bundle.root / "module/config/argument/args.json").write_text('{"Hard":1,"Hard":2}')
    assert instance.snapshot().tasks


def test_invalid_or_stale_receipt_never_turns_into_idle(instance):
    instance.control_enabled = True
    receipt, stop = publish(instance, done=False)
    view = instance.snapshot()
    assert view.report.state == "unknown" and not view.report.current_task
    assert not view.can_start and not view.can_stop
    receipt.write_text("{")
    assert instance.snapshot().report.state == "unknown"
    receipt.unlink()
    assert instance.snapshot().report.state == "unknown"
    assert not stop.exists()
    assert instance.snapshot().tasks


def test_failed_terminal_and_cleanup_are_independent(instance):
    receipt, _ = publish(instance)
    data = read(receipt)
    data["tasks"][0]["return"] = False
    write(receipt, dict(data, passed=False))
    report = instance.snapshot().report
    assert report.failed == 1 and report.state == "failed" and report.cleanup
    data["project"]["cleanup_completed"] = False
    data["tasks"][0]["return"] = True
    write(receipt, data)
    report = instance.snapshot().report
    assert report.state == "failed" and not report.cleanup


def test_cross_config_validation_never_receives_stop(instance, monkeypatch):
    instance.control_enabled = True
    _, stop = publish(instance, config="separate_validation", done=False)
    monkeypatch.setattr(Session, "matches_process", lambda *a: True)
    view = instance.snapshot()
    assert view.report.state == "foreign" and not view.can_stop and not view.can_edit
    assert not view.report.history and not view.can_start
    with pytest.raises(ConsoleError):
        instance.stop(view)
    assert not stop.exists()


def test_log_delta_handles_split_utf8_truncation_and_private_lines(instance):
    view = instance.snapshot()
    directory = view.bundle.root / "log"
    directory.mkdir()
    log = directory / f"{date.today().isoformat()}_profile.txt"
    prefix = "2026-12-20 12:34:56.123 | INFO | "
    lines = [
        "Scheduler: End task",
        "password=hidden",
        "Login abc",
        "userId=12345",
        "http://private",
        "host 127.0.0.1",
        "\x1b[0mhidden",
        "OnePushConfig=secret",
    ]
    log.write_bytes("".join(prefix + s + "\n" for s in lines).encode() + (prefix + "中文").encode()[:-1])
    entries = instance.logs(view)
    assert len(entries) == 1 and "Scheduler" in entries[0]["text"]
    assert instance.logs(view) == []
    with log.open("ab") as stream:
        stream.write("中文".encode()[-1:] + b"\n")
    assert instance.logs(view)[0]["text"].endswith("中文")
    log.write_text(prefix + "reset\n", encoding="utf-8")
    assert instance.logs(view)[0]["text"].endswith("reset")


@windows
def test_edit_only_reviewed_changes_and_preserve_timers(instance):
    instance.control_enabled = True
    view = instance.snapshot()
    assert view.can_edit
    data = read(view.bundle.config_path)
    for path, value in (
        ("Commission.Scheduler.Enable", False),
        ("Hard.Scheduler.NextRun", "2020-01-01"),
        ("Main.Scheduler.Enable", True),
        ("Hard.Scheduler.Enable", 1),
        ("Exercise.Exercise.ExerciseStrategy", "unknown"),
    ):
        with pytest.raises(ConsoleError):
            instance.save(view, [{"path": path, "value": value}])
        assert read(view.bundle.config_path) == data
    instance.save(view, [*SWITCH, {"path": "Exercise.Exercise.ExerciseStrategy", "value": "sat0"}])
    data["Hard"]["Scheduler"]["Enable"] = False
    data["Exercise"]["Exercise"]["ExerciseStrategy"] = "sat0"
    assert read(view.bundle.config_path) == data
    with pytest.raises(ConsoleError):
        instance.save(view, SWITCH)
    assert not list(view.bundle.config_path.parent.glob("*.tmp"))


@windows
def test_original_owner_blocks_changes_and_releases(instance, monkeypatch):
    from tests.test_scheduler_failure_screenshot import load_runner

    runner = load_runner(monkeypatch)
    instance.control_enabled = True
    view = instance.snapshot()
    with runner.scheduler_owner(view.bundle.root, SERIAL), pytest.raises(ConsoleError, match="占用"):
        instance.save(view, SWITCH)
    assert read(view.bundle.config_path)["Hard"]["Scheduler"]["Enable"]
    instance.save(view, SWITCH)
    assert not read(view.bundle.config_path)["Hard"]["Scheduler"]["Enable"]


@windows
def test_changed_config_or_session_cannot_be_overwritten(instance, monkeypatch):
    instance.control_enabled = True
    view = instance.snapshot()
    publish(instance, done=False)
    with pytest.raises(ConsoleError):
        instance.save(view, SWITCH)
    publish(instance)
    view = instance.snapshot()
    path = view.bundle.config_path
    original = path.read_bytes()

    def fail(*args):
        raise PermissionError

    monkeypatch.setattr(control.os, "replace", fail)
    with pytest.raises(PermissionError):
        instance.save(view, SWITCH)
    assert path.read_bytes() == original
    assert not list(path.parent.glob("*.tmp"))
    path.write_bytes(original + b"\n")
    with pytest.raises(ConsoleError):
        instance.save(view, SWITCH)


@windows
def test_changed_run_cannot_receive_stop(instance, monkeypatch):
    instance.control_enabled = True
    monkeypatch.setattr(Session, "matches_process", lambda *a: True)
    _, first = publish(instance, done=False)
    old = instance.snapshot()
    assert old.can_stop and old.report.current_task == "Hard"
    _, second = publish(instance, stem="operator-two", done=False)
    with pytest.raises(ConsoleError):
        instance.stop(old)
    assert not first.exists() and not second.exists()
    instance.stop(instance.snapshot())
    assert second.is_file()
    assert instance.snapshot().report.state == "stopping"
    with pytest.raises(ConsoleError):
        instance.stop(instance.snapshot())
    _, third = publish(instance, stem="verification", done=False)
    assert not instance.snapshot().can_stop and not third.exists()


@pytest.mark.parametrize("same", ["root", "runtime", "serial", "different"])
def test_non_managed_validation_conflict(instance, monkeypatch, same):
    import psutil

    bundle = instance.snapshot().bundle
    args = {
        "root": ["--alas-root", str(bundle.root)],
        "runtime": ["--runtime-config=" + str(bundle.runtime_path)],
        "serial": ["--serial", SERIAL],
        "different": ["--alas-root", str(bundle.root / "other")],
    }[same]
    other = SimpleNamespace(
        info={"name": "python.exe"},
        cmdline=lambda: ["python", "run_alas_opsi_archive_live_validation.py", *args],
    )
    monkeypatch.setattr(psutil, "process_iter", lambda attrs: [other])
    if same == "different":
        control.check_other_runners(bundle)
    else:
        with pytest.raises(ConsoleError, match="验证"):
            control.check_other_runners(bundle)


@pytest.mark.parametrize("mutation", ["purchase", "stage", "task", "command", "grant"])
def test_console_cannot_elevate_risk(instance, mutation):
    bundle, data = Bundle.load(instance.directory)
    if mutation == "purchase":
        path = instance.directory / "manifest.json"
        write(path, {**read(path), "scheduler_budgets": ["ALAS_SEMANTIC_SHOP_PURCHASE_BUDGET=1"]})
        bundle, data = Bundle.load(instance.directory)
    elif mutation == "stage":
        del data["Hard"]["Hard"]["HardStage"]
        write(bundle.config_path, data)
        bundle, data = Bundle.load(instance.directory)
    elif mutation == "task":
        data["Main"]["Scheduler"]["Enable"] = True
    elif mutation == "command":
        data["Hard"]["Scheduler"]["Command"] = "Main"
    else:
        data["Research"]["Research"]["UseCube"] = "always"
    with pytest.raises(ConsoleError):
        control.validate_daily(bundle, data)


@pytest.mark.parametrize("task", ["OpsiAshBeacon", "OpsiAshAssist", "OpsiShop", "OpsiArchive", "OpsiVoucher"])
def test_existing_opsi_selection_requires_native_menu_and_no_spending(instance, task):
    original = instance.snapshot().bundle
    args = original.root / "module/config/argument/args.json"
    menu = args.with_name("menu.json")
    write(menu, {"Opsi": {"tasks": [task]}})
    write(
        args,
        {**read(args), task: {"Scheduler": {"Command": {"value": task}, "Enable": {"type": "checkbox"}}}},
    )
    data = read(original.config_path)
    data["OpsiGeneral"] = {"OpsiGeneral": {"BuyActionPointLimit": 0}}
    data[task] = {"Scheduler": {"Enable": True, "Command": task, "NextRun": "2100-01-01 00:00:00"}}
    write(original.config_path, data)
    path = instance.directory / "manifest.json"
    manifest = read(path)
    manifest["scheduler_budgets"] += [
        "ALAS_SEMANTIC_OPSI_COORDINATE_CHECKOUT_BUDGET=0",
        "ALAS_SEMANTIC_OPSI_ACTION_POINT_USE_BUDGET=0",
    ]
    write(path, manifest)
    bundle, saved = Bundle.load(instance.directory)
    control.validate_daily(bundle, saved)
    assert not instance.document(instance.snapshot()).schema.get_task_config_schema(
        task, saved, writable=True
    )[0]["items"][1]["editable"]
    saved["OpsiGeneral"]["OpsiGeneral"]["BuyActionPointLimit"] = 1
    with pytest.raises(ConsoleError):
        control.validate_daily(bundle, saved)
    manifest["scheduler_budgets"].pop()
    write(path, manifest)
    with pytest.raises(ConsoleError):
        control.validate_daily(*Bundle.load(instance.directory))
    write(menu, {"Opsi": {"tasks": []}})
    with pytest.raises(ConsoleError):
        control.validate_daily(bundle, data)


@windows
def test_unreviewed_selection_blocks_launch_but_preserves_independent_edits(instance):
    instance.control_enabled = True
    path = instance.snapshot().bundle.config_path
    data = read(path)
    data["Main"]["Scheduler"]["Enable"] = True
    write(path, data)
    view = instance.snapshot()
    assert not view.can_start and view.can_edit
    instance.save(view, SWITCH)
    data["Hard"]["Scheduler"]["Enable"] = False
    assert read(path) == data
    with pytest.raises(ConsoleError):
        instance.save(instance.snapshot(), [{"path": "Hard.Scheduler.Enable", "value": True}])
    assert read(path) == data


def test_device_binding_and_session_consistency(instance):
    bundle = instance.snapshot().bundle
    runtime = read(bundle.runtime_path)
    write(bundle.runtime_path, {**runtime, "package": "unrelated"})
    assert instance.snapshot().report.state == "error"
    write(bundle.runtime_path, runtime)
    receipt, _ = publish(instance)
    write(receipt, {**read(receipt), "serial": "other"})
    view = instance.snapshot()
    assert view.report.state == "unknown" and not view.report.history
    assert view.tasks and not view.can_start


@pytest.fixture
def stub_service(instance, tmp_path):
    """Copy only the plan generator. This repo cannot reach a real runner."""
    if not shutil.which("pwsh.exe") or datetime.now().strftime("%H:%M") == "23:59":
        pytest.skip("Requires PowerShell 7 and a future local deadline")
    repo = tmp_path / "stub repo"
    launcher = Path("scripts/windows/run-alas-local-scheduler.ps1")
    (repo / launcher.parent).mkdir(parents=True)
    shutil.copyfile(ROOT / launcher, repo / launcher)
    runner = repo / "scripts/python/run_alas_configured_scheduler_live.py"
    runner.parent.mkdir()
    runner.write_text(
        """
import json, os, sys, time
from pathlib import Path
def arg(name):
    return sys.argv[sys.argv.index(name)+1]
assert '--restart-before-loop' in sys.argv and '--continuous' in sys.argv
assert arg('--budget') == 'ALAS_SEMANTIC_MISSION_CLAIM_BUDGET=1'
assert arg('--stop-at')
root = Path(arg('--runtime-config')).parent
receipt = Path(arg('--output'))
stop = Path(arg('--stop-file'))
record = {'stop_file':str(stop),'serial':'127.0.0.1:53901','run_config':arg('--persistent-config')}
def report(done):
    payload = dict(record, schema='alas-headless.original-scheduler-live/v1', passed=done,
                   terminal=done, project={'cleanup_completed':done}, tasks=[])
    receipt.write_text(json.dumps(payload))
report(False)
(root/'operator-current.json').write_text(json.dumps(dict(record, pid=os.getpid(), output=str(receipt))))
until = time.monotonic()+12
while not stop.is_file() and time.monotonic()<until:
    time.sleep(.05)
report(True)
""",
        encoding="utf-8",
    )
    return ManagedInstance("日用", instance.directory, control_enabled=True, repo=repo)


@windows
def test_start_uses_real_plan_and_only_stub_runner(stub_service):
    """End-to-end from -Plan through a harmless replacement runner to the native stop marker."""
    service = stub_service
    original = service.snapshot()
    assert original.can_start
    service.start(original)
    process = service._pending[1]
    try:
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline and not service.snapshot().can_stop:
            time.sleep(0.05)
        view = service.snapshot()
        assert view.can_stop and view.report.state == "running"
        with pytest.raises(ConsoleError):
            service.start(original)
        # A separate frontend can reconnect. No retained Popen or shared in-memory controller needed.
        other = ManagedInstance("other", service.directory, control_enabled=True, repo=service.repo)
        other.stop(other.snapshot())
        assert process.wait(timeout=4) == 0
        assert other.snapshot().report.state == "stopped"
    finally:
        if process.poll() is None:
            process.wait(timeout=15)


@windows
def test_reconnect_with_two_independent_terminal_apps(stub_service):
    pytest.importorskip("textual")
    from alas_headless.tui.app import HeadlessTUI

    async def wait_for(app, pilot, state):
        for _ in range(100):
            if app.view and app.view.report.state == state and not app.is_busy:
                await pilot.pause()
                return
            await pilot.pause(0.05)
        pytest.fail(f"Did not reach {state}")

    async def run():
        first = HeadlessTUI([stub_service])
        async with first.run_test(size=(80, 24)) as pilot:
            await wait_for(first, pilot, "idle")
            await pilot.press("s", "y")
            await wait_for(first, pilot, "running")
            session = first.view.session
            assert first.view.can_stop and not first.view.can_edit
            await pilot.press("q")
        assert session.matches_process(first.view.bundle)
        assert not session.stop_file.exists()
        reconnect = ManagedInstance(
            "same", stub_service.directory, control_enabled=True, repo=stub_service.repo
        )
        second = HeadlessTUI([reconnect])
        async with second.run_test(size=(110, 30)) as pilot:
            await wait_for(second, pilot, "running")
            assert second.view.session == session
            await pilot.press("x", "y")
            await wait_for(second, pilot, "stopped")
            assert session.stop_file.is_file()
            assert second.view.report.cleanup
            await pilot.press("q")

    try:
        asyncio.run(run())
    finally:
        # Only this test's fake runner has a short self-termination deadline.
        record = stub_service.directory / "operator-current.json"
        if record.exists():
            import psutil

            with suppress(psutil.NoSuchProcess):
                psutil.Process(read(record)["pid"]).wait(timeout=15)
