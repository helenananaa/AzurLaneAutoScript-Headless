"""Managed desktop scheduling against independent temporary profile receipts."""
import os
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from alas_headless.console import control
from alas_headless.console.files import ConsoleError
from alas_headless.console.receipts import Session
from alas_headless.instances.workspace import Workspace
from tests.test_desktop_instances import active, devices as devices, template
from tests.test_standalone_instances import instance as instance, standalone as standalone, signed, state, submit, write


def bind(c, workspace, name, port):
    key = template(c, name)["active"]
    submit(c, dict(action="bind", serial=f"127.0.0.1:{port}", client="cn"))
    return key, active(workspace)[0]


def select(c, w, key):
    reply = c.post("/api/profile-view", json=dict(action="switch", id=key,
                   name=w.entries[key][0], revision=state(c)["revision"], settings=True))
    assert reply.status_code == 200, reply.text
    return reply.json()["packet"]["view"]


def action(c, view, cmd="start"):
    return c.post("/api/action/0", json=dict(confirmed=True, action=cmd, changes=[],
                  revision=(view["stop_revision"] if cmd == "stop" else view["revision"])))


def publish(bundle, output, *, failed=False):
    receipt = dict(serial=bundle.serial, run_config=bundle.name, stop_file=str(output)+".stop")
    write(output, dict(receipt, schema="alas-headless.original-scheduler-live/v1", tasks=[],
                       passed=False, terminal=failed, project=dict(cleanup_completed=failed)))
    write(bundle.session_path, dict(receipt, output=str(output), config_sync="alas-config-lock/v1", pid=os.getpid()))


def test_parallel_profiles_preserve_starting_locks_logs_and_independent_stop(standalone, devices, monkeypatch):
    w = standalone
    c = signed(w)
    first, a = bind(c, w, "国服", 5771)
    second, b = bind(c, w, "美服", 5772)
    twin, _ = bind(c, w, "同设备", 5771)
    outputs = {}
    monkeypatch.setattr(control, "launch_plan", lambda bundle, repo, path: (bundle, path))

    def spawn(plan, repo):
        bundle, path = plan
        outputs[bundle.name] = path
        return NS(poll=lambda: None)

    monkeypatch.setattr(control, "spawn", spawn)
    monkeypatch.setattr(Session, "matches_process", lambda *_: True)
    assert action(c, select(c, w, first)).status_code == 200
    blocked = select(c, w, twin)
    assert not blocked["can_start"] and "国服" in blocked["warning"]
    assert state(c)["profileStates"][first]["status"] == "starting"
    assert not state(c)["running"] and state(c)["anyRunning"]
    with pytest.raises(ConsoleError, match="国服"):
        w.device_idle(a.serial)
    assert not w.begin_update()
    assert not select(c, w, first)["can_start"]
    spare = template(c, "空闲")["active"]
    assert state(c)["profileStates"][first]["status"] == "starting"
    submit(c, dict(action="deleteProfile", id=spare))
    assert action(c, select(c, w, second)).status_code == 200
    assert a.root == b.root and a.config_path != b.config_path
    # A random hex profile ID can contain "adb", which the console redacts.
    # Use distinguishable public log lines in the two real profile paths.
    for bundle, marker in ((a, "Commission finished"), (b, "Research finished")):
        publish(bundle, outputs[bundle.name])
        folder = bundle.root / "log"
        folder.mkdir(exist_ok=True)
        (folder / f"2026-01-01_{bundle.name}.txt").write_text(
            f"2026-01-01 12:34:56 | INFO | {marker}\n"
            "2026-01-01 12:34:57 | INFO | alas_abcdefadbabcdefa\n", encoding="utf-8")
    first_view = select(c, w, first)
    assert first_view["can_stop"]
    assert [e["text"] for e in first_view["logs"]["entries"]] == ["01-01 12:34:56  Commission finished"]
    second_view = select(c, w, second)
    assert [e["text"] for e in second_view["logs"]["entries"]] == ["01-01 12:34:56  Research finished"]
    assert action(c, first_view, "stop").status_code == 409
    packet = c.get("/api/state/0").json()
    assert all(packet["profileStates"][k]["status"] == "running" for k in (first, second))
    assert {m.get("occupiedBy") for m in state(c)["machines"]} == {"国服", "美服"}
    assert not w.begin_update()
    submit(c, dict(action="deleteProfile", id=first), False)
    assert a.config_path.exists()
    assert action(c, select(c, w, first), "stop").status_code == 200
    assert not Path(str(outputs[b.name])+".stop").exists()
    assert state(c)["profileStates"][first]["status"] == "stopping"
    publish(a, outputs[a.name], failed=True)
    after = select(c, w, second)
    assert after["can_stop"] and after["report"]["state"] == "running"
    assert state(c)["profileStates"][first]["status"] == "failed"
    restored = Workspace(w.home)
    assert restored.state()["profileStates"][second]["status"] == "running"
    assert action(c, after, "stop").status_code == 200


def test_only_distinct_managed_launches_share_an_installation(standalone, devices, monkeypatch):
    import psutil
    c = signed(standalone)
    _, a = bind(c, standalone, "A", 5771)
    _, b = bind(c, standalone, "B", 5772)
    script = standalone.repo / "scripts/python/run_alas_configured_scheduler_live.py"
    args = ["python", str(script), "--alas-root", str(a.root), "--continuous", "--native-task-settings",
            "--runtime-config", str(a.runtime_path), "--persistent-config", a.name]
    other = NS(info={"name": "python.exe"}, cmdline=lambda: args)
    monkeypatch.setattr(psutil, "process_iter", lambda attrs: [other])
    control.check_other_runners(b)
    with pytest.raises(ConsoleError):
        control.check_other_runners(a)
    args[-1] = b.name
    with pytest.raises(ConsoleError):
        control.check_other_runners(b)


def test_mumu_en_launch_requires_template_device_and_component_match(standalone, devices):
    from tests.test_desktop_instances import add
    from tests.test_operator_console import read

    devices.records[0]["version"] = "15.0"
    c = signed(standalone)
    key = add(c, client="en", name="美服")["machines"][0]["id"]
    template(c, "美服模板")
    submit(c, dict(action="bind", client="en", device=key))
    bundle, config = active(standalone)
    control.validate_daily(bundle, config)
    path = bundle.directory / "en-profile.json"
    for field, value in (("config", "other"), ("serial", "127.0.0.1:1111"), ("mumu", {}), ("hashes", {})):
        profile = read(path)
        write(path, {**profile, field: value})
        with pytest.raises(ConsoleError, match="美服绑定"):
            control.validate_daily(bundle, config)
        write(path, profile)


def test_manual_stop_after_deferred_task_preserves_history(instance):
    from tests.test_operator_console import publish as example, read

    output, _ = example(instance)
    receipt = read(output)
    receipt.update(passed=False, native_stop_exit=True, stop_file_requested=True,
                   cooperative_stop_request=dict(reason="stop-file"))
    receipt["tasks"][0]["return"] = None
    write(output, receipt)
    report = instance.snapshot().report
    assert report.state == "stopped" and report.stop_reason == "手动"
    assert report.failed == 1 and report.passed is False and "未成功" in report.detail
    receipt["cooperative_stop_request"]["reason"] = "task-failures"
    write(output, receipt)
    assert instance.snapshot().report.state == "failed"


@pytest.mark.parametrize("command,marker,detail", [
    ("commission", "commission-reward", "已请求停止，未完成"),
    ("exercise", "exercise-overview", "已在演习列表停止，未开启下一场"),
])
def test_operator_yield_is_neither_an_error_nor_a_returned_task(instance, command, marker, detail):
    from tests.test_operator_console import publish as example, read

    output, _ = example(instance)
    receipt = read(output)
    receipt.update(passed=False, native_stop_exit=True, stop_file_requested=True,
                   cooperative_stop_request=dict(reason="stop-file"))
    receipt["tasks"][-1].update(command=command, operator_interrupted=marker)
    receipt["tasks"][-1]["return"] = None
    write(output, receipt)
    report = instance.snapshot().report
    assert report.state == "stopped" and report.stop_reason == "手动"
    assert report.failed == 0 and report.passed is False
    assert detail in report.history[-1]
    receipt["tasks"][-1]["exception"] = {"type": "SystemExit"}
    write(output, receipt)
    assert instance.snapshot().report.state == "failed"
