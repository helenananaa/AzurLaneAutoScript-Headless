"""Supervise fixture workers without any Android client or host connections."""
from contextlib import contextmanager, nullcontext
from copy import deepcopy
import os
from pathlib import Path
import sys
from threading import Event
import time
from types import SimpleNamespace as NS
from unittest.mock import Mock

import psutil
import pytest

from alas_headless import idle_recovery as idle
from alas_headless.config_sync import PROTOCOL
from alas_headless.console import control, supervisor
from alas_headless.console.files import Bundle, ConsoleError
from alas_headless.console.receipts import Session
from tests.test_operator_console import SERIAL, instance as instance, publish, read, write


def local_mumu(instance):
    instance.control_enabled = True
    folder = instance.directory
    bundle, config = Bundle.load(folder)
    manifest = folder / "manifest.json"
    write(manifest, dict(read(manifest), schema="alas-headless.task-profile/v2",
                         scheduler_stop_local="", machine={"kind": "mumu"}))
    runtime = read(bundle.runtime_path)
    runtime.update(backend="external-adb", manage_angle_routing=False, launch_game=True, allow_game_restart=True,
                   package="com.bilibili.azurlane", unity_command_line="-force-gfx-st")
    write(bundle.runtime_path, runtime)
    config["Alas"]["Emulator"]["PackageName"] = runtime["package"]
    config["Alas"]["Error"]["HandleError"] = True
    write(bundle.config_path, config)
    return Bundle.load(folder)[0]


@pytest.fixture
def profile(instance, monkeypatch):
    bundle = local_mumu(instance)
    folder = instance.directory
    output, stop = publish(instance, done=False, stem="operator-tui-" + "a" * 32)
    write(bundle.session_path, dict(read(bundle.session_path), config_sync=PROTOCOL,
                                    launch_id="b" * 32, parent_pid=os.getppid()))
    bundle, _ = Bundle.load(folder)
    data = read(output)
    data.update(continuous=True, persistent_config=True, native_task_settings=True, stop_at=None,
                project=dict(serial=SERIAL, owned=False, boot_completed=True, package_manager_ready=True))
    data["tasks"][-1].update(command="goto_main", terminal=True)
    data["tasks"][-1]["return"] = True
    data["idle_checkpoint"] = dict(schema=idle.SCHEMA, worker=os.getpid(), game_pid=100, generation=10,
                                   fingerprint="2" * 64, scene=-72, timestamp=int(time.time()),
                                   revision=bundle.revision)
    write(output, data)
    monkeypatch.setattr(Session, "matches_process", lambda *_: False)
    monkeypatch.setattr(psutil, "pid_exists", lambda _: False)
    process = NS(pid=os.getpid(), wait=Mock(return_value=11), poll=Mock(return_value=11), alas_launch_id="b" * 32)
    watch = supervisor.Watch(output, process, bundle.revision[:-64])
    instance._watch = watch
    watch.cancelled.wait = Mock(return_value=False)
    stages = []

    @contextmanager
    def lease(bundle):
        stages.append("lock")
        yield
        stages.append("unlock")

    def spawn(plan, repo, *, resume):
        stages.append("launch")
        token = idle.consume_request(resume, folder, plan, bundle.name, bundle.revision[-64:])
        assert token == data["idle_checkpoint"] and plan.parent == folder and plan != output
        return NS(poll=lambda: None)

    monkeypatch.setattr(control, "native_owner", lease)
    monkeypatch.setattr(control, "launch_plan", lambda bundle, repo, path: path)
    monkeypatch.setattr(control, "spawn", Mock(side_effect=spawn))
    return NS(instance=instance, folder=folder, output=output, bundle=bundle, data=data, stop=stop,
              session=Session.read(bundle), stages=stages, watch=watch, process=process)


def prior_boot(p, monkeypatch):
    boot = int(time.time()) - 60
    monkeypatch.setattr(psutil, 'boot_time', lambda: boot)
    p.data.pop('idle_checkpoint')
    p.data['tasks'][-1].update(command='commission', selected_task='Commission', terminal=False,
                               started_at=boot - 15)
    p.data['tasks'][-1]['return'] = None
    write(p.output, p.data)
    for path in (p.bundle.session_path, p.output):
        os.utime(path, (boot - 8, boot - 8))
    return boot


def test_prior_boot_only_permits_a_separate_manual_start(profile, monkeypatch):
    p = profile
    prior_boot(p, monkeypatch)
    p.output.with_suffix('.monitor.json').write_bytes(bytes(250))
    original = p.output.read_bytes(), p.bundle.session_path.read_bytes()
    p.watch.monitor(p.instance)
    assert not control.spawn.called
    view = p.instance.snapshot()
    assert view.report.interrupted_reboot and not view.report.interrupted_idle
    assert view.report.state == 'failed' and view.report.cleanup is not True
    assert view.can_start and not view.can_stop and view.can_edit
    assert not view.report.recovery_pending
    p.instance._watch = None
    monkeypatch.setattr(supervisor, 'supervise', Mock())
    control.spawn.side_effect = None
    p.instance.start(view)
    assert control.spawn.call_count == 1 and not control.spawn.call_args.kwargs
    assert control.spawn.call_args.args[0] != p.output
    assert p.stages == ['lock', 'unlock']
    assert (p.output.read_bytes(), p.bundle.session_path.read_bytes()) == original


@pytest.mark.parametrize('case', ['same-boot', 'session', 'new-task', 'journal', 'cn-journal',
                                  'uncertain', 'pid', 'config', 'emulator', 'stopped', 'clock'])
def test_active_or_unverified_work_is_not_released_by_missing_pid(profile, monkeypatch, case):
    p = profile
    boot = prior_boot(p, monkeypatch)
    if case == 'same-boot':
        p.output.touch()
    elif case == 'session':
        p.bundle.session_path.touch()
    elif case in ('journal', 'cn-journal'):
        root = p.folder / ('cn-exchanges' if case == 'cn-journal' else 'en-exchanges') / p.bundle.name
        root.mkdir(parents=True, exist_ok=True)
        (root / 'opsi_archive.pending.json').write_text('{}')
    elif case == 'pid':
        monkeypatch.setattr(psutil, 'pid_exists', lambda pid: True)
    elif case == 'clock':
        monkeypatch.setattr(psutil, 'boot_time', lambda: time.time() + 200)
    elif case == 'stopped':
        p.stop.touch()
    else:
        if case == 'config':
            p.data['run_config'] = 'another'
        if case == 'new-task':
            p.data['tasks'][-1]['started_at'] = boot + 10
        if case == 'emulator':
            p.data['project']['started_emulator'] = True
        if case == 'uncertain':
            p.data['project']['owned'] = True
        write(p.output, p.data)
        os.utime(p.output, (boot - 8, boot - 8))
    view = p.instance.snapshot()
    assert not view.report.interrupted_reboot and not view.can_start and not view.can_stop
    assert not control.spawn.called


@pytest.mark.parametrize('case', ['previous', 'previous-pending', 'new-pending', 'changed', 'inaccessible'])
def test_idle_marker_cannot_bypass_reboot_or_transaction_checks(profile, monkeypatch, case):
    p = profile
    boot = int(time.time()) - 60
    monkeypatch.setattr(psutil, 'boot_time', lambda: boot)
    if case != 'new-pending':
        p.data['tasks'][-1]['started_at'] = boot - 15
        p.data['idle_checkpoint']['timestamp'] = boot - 11
        write(p.output, p.data)
        for path in (p.bundle.session_path, p.output):
            os.utime(path, (boot - 10, boot - 10))
    if case.endswith('pending'):
        write(p.folder / 'cn-exchanges/profile/shop_once.pending.json', {})
    if case == 'changed':
        p.bundle.session_path.touch()
    if case == 'inaccessible':
        monkeypatch.setattr(psutil, 'boot_time', Mock(side_effect=OSError('clock')))
    p.watch.monitor(p.instance)
    view = p.instance.snapshot()
    assert not control.spawn.called and not view.report.interrupted_idle
    assert view.report.interrupted_reboot is (case == 'previous')
    assert view.can_start is (case == 'previous')


def test_only_exact_child_restores_with_a_new_lease_and_receipt(profile):
    p = profile
    original = p.output.read_bytes(), p.bundle.session_path.read_bytes()
    p.watch.monitor(p.instance)
    assert p.stages == ["lock", "unlock", "launch"]
    assert control.spawn.call_count == 1
    p.watch.cancelled.wait.assert_called_once_with(5)
    assert (p.output.read_bytes(), p.bundle.session_path.read_bytes()) == original
    assert p.instance.snapshot().report.state == "starting"
    p.watch.monitor(p.instance)
    assert control.spawn.call_count == 1


def test_early_replacement_exit_preserves_manual_launch(profile):
    p = profile
    output = p.output.with_name("operator-tui-" + "c" * 32 + ".json")
    child = NS(pid=1234, poll=lambda: 1)
    p.instance._watch = supervisor.Watch(output, child, p.bundle.revision[:-64], (time.monotonic(),))
    p.instance._pending = output, child
    observed = p.instance.snapshot()
    assert observed.can_start and not observed.can_stop and observed.report.interrupted_idle
    assert p.instance._pending is None and not control.spawn.called


@pytest.mark.parametrize("change", [
    "active", "no-marker", "different-worker", "terminal", "stop", "deadline", "turn-off", "edited",
    "unknown-output", "other-boot", "journal", "new-process", "normal-exit", "burst", "cancelled",
    "busy", "changed-while-pending", "lock-race", "user-stopped", "non-mumu", "changed-serial", "different-launch",
])
def test_refuse_unsafe_or_cancelled_restore(profile, monkeypatch, change):
    p = profile
    marker = p.data["idle_checkpoint"]
    if change == "active":
        p.data["tasks"][-1]["command"] = "hard"
    elif change == "no-marker":
        p.data.pop("idle_checkpoint")
    elif change == "different-worker":
        p.process.pid += 1
    elif change == "different-launch":
        p.process.alas_launch_id = "c" * 32
    elif change == "terminal":
        p.data["terminal"] = True
    elif change == "stop":
        p.stop.touch()
    elif change == "deadline":
        p.data["stop_at"] = "2021-01-01T12:45:02+08:00"
    elif change in ("turn-off", "edited"):
        data = read(p.bundle.config_path)
        data["Alas"]["Error"].update(HandleError=change != "turn-off", changed=True)
        write(p.bundle.config_path, data)
    elif change == "unknown-output":
        p.watch.output = p.output.with_name("other.json")
    elif change == "other-boot":
        marker["worker"] += 1
    elif change == "journal":
        write(p.folder / "cn-exchanges/profile/shop_once.pending.json", {})
    elif change == "new-process":
        monkeypatch.setattr(psutil, "pid_exists", lambda _: True)
    elif change == "normal-exit":
        p.process.wait.return_value = 0
    elif change == "burst":
        p.watch.restarts = (time.monotonic() - 90, time.monotonic() - 10)
    elif change == "cancelled":
        p.watch.cancelled.set()
    elif change == "busy":
        p.instance.start_check = Mock(side_effect=ConsoleError("busy"))
    elif change == "changed-while-pending":
        p.watch.cancelled.wait = lambda _: write(p.output, dict(p.data, changed=True)) and False
    elif change == "lock-race":
        @contextmanager
        def changed(bundle):
            p.stop.touch()
            yield
        monkeypatch.setattr(control, "native_owner", changed)
    elif change == "user-stopped":
        def cancel(seconds):
            v = p.instance.snapshot()
            assert v.can_stop and not v.can_start and not v.can_edit
            assert v.report.recovery_pending
            p.instance.stop(v)
            return p.watch.cancelled.is_set()
        p.watch.cancelled.wait = cancel
    elif change == "non-mumu":
        m = p.folder / "manifest.json"
        write(m, dict(read(m), machine=dict(kind="avd")))
    elif change == "changed-serial":
        p.data["serial"] = "other"
    write(p.output, p.data)
    p.watch.monitor(p.instance)
    assert not p.watch.pending and not control.spawn.called
    if change == "user-stopped":
        assert p.watch.cancelled.is_set() and p.instance.snapshot().can_start
        assert "取消" in p.instance.snapshot().report.detail


@pytest.mark.parametrize("change", [
    "missing", "boolean", "too-many", "decrement", "different-task", "changed-time",
    "altered-record", "missing-detail", "body-mismatch", "new-restart", "timestamp",
])
def test_controller_cannot_restore_changed_local_failures(profile, change):
    from alas_headless.task_isolation import set_enabled
    from tests.fixtures.idle_exit_worker import archived_failure

    p = profile
    data = read(p.bundle.config_path)
    set_enabled(data, True)
    data["Hard"]["Scheduler"].update(Enable=True, NextRun="2100-01-01 00:00:00")
    write(p.bundle.config_path, data)
    bundle, _ = Bundle.load(p.folder)
    checkpoint = p.data["idle_checkpoint"]
    checkpoint["revision"] = bundle.revision
    row = archived_failure(p.output, data)
    p.data["tasks"].insert(0, row)
    state = idle._retry_state(p.output, p.data, data)
    checkpoint["retry_state"] = state
    write(p.output, p.data)
    token, good = idle.resume_request(bundle, p.session)
    assert good == checkpoint and token
    saved = state["pending"]["Hard"]
    if change == "missing":
        checkpoint.pop("retry_state")
    elif change == "boolean":
        saved["attempts"] = True
    elif change == "too-many":
        saved["attempts"] = 2
    elif change == "decrement":
        saved["attempts"] = 0
    elif change == "different-task":
        state["pending"]["Exercise"] = state["pending"].pop("Hard")
    elif change == "changed-time":
        saved["next_run"] = "2100-01-01 00:00:01"
    elif change == "altered-record":
        row["recovery_step"]["attempts"] = 2
    elif change == "missing-detail":
        p.output.with_suffix(".evidence").joinpath("00000001.json.gz").unlink()
    elif change == "body-mismatch":
        row["evidence"]["sha256"] = "f" * 64
    elif change == "new-restart":
        state["restarts"] = [time.monotonic()]
    elif change == "timestamp":
        checkpoint["timestamp"] += 3600
    write(p.output, p.data)
    with pytest.raises((ConsoleError, ValueError, OSError)):
        idle.resume_request(bundle, p.session)
    assert not control.spawn.called


def test_only_wait_is_armed_and_stop_unwinds_it(profile, monkeypatch):
    p = profile
    p.data.pop("idle_checkpoint")
    app = NS(config=NS(Error_HandleError=True, Optimization_WhenTaskQueueEmpty="goto_main"),
             stop_event=Event(), failure_record={"Hard": 0})
    isolation = NS(suspended=set(), missing={}, transient=[], shared_failures=set())
    snapshots = []
    session = NS(runtime_handle=NS(pid=100, fingerprint_sha256="2" * 64), _frame_clock=Mock())

    def wait(_):
        assert p.data["idle_checkpoint"]["generation"] == 11
        raise SystemExit(0)

    app.wait_until = wait
    monkeypatch.setattr(idle, "_home", lambda *_: dict(generation=11, scene=-72))
    idle.install_idle_checkpoint(app, p.data, lambda: session, NS(), p.output, isolation,
                                 lambda: snapshots.append(deepcopy(p.data)), Mock())
    with pytest.raises(SystemExit):
        app.wait_until(None)
    assert len(snapshots) == 2
    assert "idle_checkpoint" in snapshots[0] and "idle_checkpoint" not in snapshots[1]
    session._frame_clock.release_frame.assert_called_once()


def _home_sample(generation, **patch):
    return dict(dict(generation=generation, identity=True, complete=True, page="home", scene=-72,
                     dispatches=3, actionable=True, blocked=False), **patch)


@pytest.mark.parametrize("first", ["loading", "mounting"])
def test_idle_arming_waits_for_consecutive_actionable_home_after_arrival(monkeypatch, tmp_path, first):
    from alas_headless.adapter import managed_recovery

    initial = _home_sample(10, actionable=False, page="loading" if first == "loading" else "home")
    inputs = [initial, initial, _home_sample(11), _home_sample(12, actionable=False),
              _home_sample(13), _home_sample(13), _home_sample(14)]
    observe = Mock(side_effect=inputs)
    monkeypatch.setattr(managed_recovery, "_probe", observe)
    stopped = Mock()
    stopped.wait.return_value = False
    settled = idle._settled_home(None, None, 100, "fp", stopped, tmp_path / "stop")
    assert settled == inputs[-1] and observe.call_count == 7
    assert stopped.wait.call_count == 6


@pytest.mark.parametrize("case", ["identity", "incomplete", "blocked", "scene", "dispatch", "dialog",
                                  "stuck", "regressed", "changed-same", "stop", "stop-file", "reentry"])
def test_unproven_home_never_arms_and_reentry_remains_strict(monkeypatch, tmp_path, case):
    from alas_headless.adapter import managed_recovery

    initial = _home_sample(10, actionable=False)
    changes = {"identity": dict(identity=False), "incomplete": dict(complete=False),
               "blocked": dict(blocked=True), "scene": dict(scene=-73),
               "dispatch": dict(dispatches=4), "dialog": dict(page="dialog")}
    second = _home_sample({"regressed": 8, "changed-same": 10}.get(case, 11), **changes.get(case, {}))
    observe = Mock(side_effect=[initial] * 9 if case == "stuck" else [initial, second])
    monkeypatch.setattr(managed_recovery, "_probe", observe)
    stopped = Mock()
    stopped.wait.return_value = case == "stop"
    file = tmp_path / "stop"
    if case == "stop-file":
        file.touch()
    if case == "reentry":
        with pytest.raises(ValueError):
            idle._home(None, None, 100, "fp")
        assert observe.call_count == 1
    elif case in ("stop", "stop-file"):
        assert idle._settled_home(None, None, 100, "fp", stopped, file) is None
        assert observe.call_count == 1
    else:
        with pytest.raises(ValueError):
            idle._settled_home(None, None, 100, "fp", stopped, file)
        assert observe.call_count == (9 if case == "stuck" else 2)


@pytest.mark.parametrize("mode,expected", [("resume", 2), ("retry", 2), ("cancel", 1), ("limit", 3)])
def test_real_worker_exit_from_wait_and_venv_process_tree(instance, monkeypatch, mode, expected):
    """Exercise Popen/wait, the real session identity and the child's independent recheck."""
    bundle = local_mumu(instance)
    if mode == "retry":
        from alas_headless.task_isolation import set_enabled
        data = read(bundle.config_path)
        set_enabled(data, True)
        data["Hard"]["Scheduler"].update(Enable=True, NextRun="2100-01-01 00:00:00")
        write(bundle.config_path, data)
        bundle, _ = Bundle.load(instance.directory)
    resumed = mode in ("resume", "retry")
    # Never reserve an actual emulator endpoint. The test child only writes
    # fixture records and exits abruptly from the simulated native idle wait.
    monkeypatch.setattr(control, "native_owner", lambda _: nullcontext())
    monkeypatch.setattr(supervisor, "BACKOFF", (15, 15) if mode == "cancel" else (.05, .1))
    children = []
    spawn = control.spawn

    def capture(*args, **kwargs):
        proc = spawn(*args, **kwargs)
        children.append(proc)
        return proc

    def plan(_, repo, output):
        child = Path(__file__).with_name("fixtures") / "idle_exit_worker.py"
        return {"executable": sys.executable, "arguments": [
            "-IB", str(child), str(repo / "python"), str(output), mode]}

    monkeypatch.setattr(control, "spawn", capture)
    monkeypatch.setattr(control, "launch_plan", plan)
    instance.start(instance.snapshot())
    deadline = time.monotonic() + 25
    cancelled = False
    while time.monotonic() < deadline:
        for failure in bundle.directory.glob("*.failure"):
            pytest.fail(failure.read_text(encoding="utf8"))
        view = instance.snapshot()
        if mode == "cancel" and view.report.recovery_pending:
            instance.stop(view)
            cancelled = True
        if resumed and view.report.state == "stopped" and view.report.worker_resumed:
            break
        if mode == "cancel" and cancelled and not instance._watch.pending:
            break
        if mode == "limit" and "两次" in view.report.detail:
            break
        if instance._watch.notice and not instance._watch.pending:
            pytest.fail(f"unexpected refusal: {instance._watch.notice}")
        time.sleep(.03)
    else:
        pytest.fail(f"supervisor did not settle: {view.report.detail}, {instance._watch.notice}")
    assert len(children) == expected
    for failure in bundle.directory.glob("*.failure"):
        pytest.fail(failure.read_text(encoding="utf8"))
    assert [p.wait(timeout=5) for p in children] == ([17, 0] if resumed else [17] * expected)
    outputs = list(bundle.directory.glob("operator-tui-*.json"))
    assert len(outputs) == expected
    assert sum("idle_checkpoint" in read(p) for p in outputs) == (1 if resumed else expected)
    assert len({proc.alas_launch_id for proc in children}) == expected
    if mode == "retry":
        history = [read(path) for path in outputs]
        first = next(item for item in history if "idle_checkpoint" in item)
        second = next(item for item in history if "worker_recovery" in item)
        state = first["idle_checkpoint"]["retry_state"]
        assert state == second["worker_recovery"]["retry_state"]
        assert state == dict(pending={"Hard": dict(attempts=1, next_run="2100-01-01 00:00:00")}, restarts=[])
    if not resumed:
        assert instance.snapshot().can_start


@pytest.mark.parametrize("change", ["scene", "same-frame", "stopped", "process", "popup", "stale", "verified"])
def test_verify_awake_home_before_any_restart(profile, change, monkeypatch):
    marker = profile.data["idle_checkpoint"]
    startup = dict(generations=[11, 12], pages=["home"], pid=100, foreground="game", mode="attach")
    sample = dict(generation=13, scene=-72)
    stop = Mock()
    stop.wait.return_value = change == "stopped"
    if change == "scene":
        sample["scene"] = 75
    elif change == "same-frame":
        sample["generation"] = 12
    elif change == "process":
        startup["pid"] = 101
    elif change == "popup":
        startup.update(mode="restart", reason="verify-selected-server", inherited="home-bulletin")
    elif change == "stale":
        startup.update(generations=[10, 11])
    monkeypatch.setattr(idle, "_home", lambda *_: sample)
    args = Mock(), NS(component="game"), marker, startup, stop
    if change == "verified":
        idle.verify_reentry(*args)
    else:
        with pytest.raises(ValueError):
            idle.verify_reentry(*args)
