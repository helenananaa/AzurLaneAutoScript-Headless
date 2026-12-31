"""72 simulated hours per profile through the pinned ALAS loop and managed ports.

The timer, queue selections and task bodies are fixtures. Frame parsing, the
native run/loop control flow, isolation, archival and replay are production code.
"""
import ast
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
from pathlib import Path
import shutil
from threading import Barrier, Event
from types import SimpleNamespace as NS

import pytest

from alas_headless import AlasSemanticSession
from alas_headless.adapter.en_restart import COMPONENT as EN_COMPONENT, PACKAGE as EN
from alas_headless.adapter.managed_recovery import active_recovery, managed_recovery
from alas_headless.adapter.runtime_handle import semantic_runtime_fingerprint_sha256
from alas_headless.adapter.semantic.contracts import CommissionOilFull
from alas_headless.adapter.task_lifecycle import TaskCapabilityUnavailable, semantic_task_scope
from alas_headless.console.files import Bundle
from alas_headless.console.receipts import Session, _summary
from alas_headless.console.settings import Schema
from alas_headless.oracle.errors import ObserverResponseTimeout, SemanticReadUnavailable
from alas_headless.recovery_evidence import compact_task
from alas_headless.recovery_replay import replay_receipts
from alas_headless.task_isolation import FailureIsolation, set_enabled
from tests.alas_test_source import patched_alas_root
from tests.semantic_support.observer_fixtures import COMPONENT, PACKAGE, FakeBackend
from tests.test_adapter_session_runtime_handle import FakeRuntimeHandle, REVISION
from tests.test_managed_recovery import GamePageUnknownError, TaskEnd, home
from tests.test_operator_console import instance as instance, read, write
from tests.test_scheduler_failure_screenshot import load_runner

HOURS = 72


def noop(*args, **kwargs):
    pass


def forbidden(*args, **kwargs):
    raise AssertionError("unexpected external input, notification or restart")


def native(clock):
    tree = ast.parse((patched_alas_root() / "alas.py").read_text(encoding="utf8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "AzurLaneAutoScript")
    methods = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in ("run", "loop")]
    logger = NS(**{key: noop for key in ("info", "warning", "critical", "error", "set_file_logger", "hr")})
    ns = dict(datetime=clock, logger=logger, inflection=NS(underscore=str.lower),
              semantic_task_scope=semantic_task_scope, TaskCapabilityUnavailable=TaskCapabilityUnavailable,
              GamePageUnknownError=GamePageUnknownError, TaskEnd=TaskEnd, handle_notify=forbidden,
              deep_get=lambda d, keys, default: d.get(keys, default),
              deep_set=lambda d, keys, value: d.update({keys: value}), del_cached_property=noop)
    exec(compile(ast.Module(body=methods, type_ignores=[]), "native", "exec"), ns)
    return NS(**{k: ns[k] for k in ("loop", "run", "logger")})


def separate_profile(origin, path, package, serial):
    folder = path / "profile"
    root = path / "alas"
    shutil.copytree(origin.root, root)
    shutil.copytree(origin.directory, folder)
    manifest = folder / "manifest.json"
    write(manifest, dict(read(manifest), alas_root=str(root)))
    runtime = folder / origin.runtime_path.name
    write(runtime, dict(read(runtime), package=package, serial=serial))
    config = root / "config/profile.json"
    data = read(config)
    data["Alas"]["Emulator"].update(Serial=serial, PackageName=package)
    data["Alas"]["Error"].update(HandleError=True, SaveError=True)
    set_enabled(data, True)
    write(config, data)
    return Bundle.load(folder)


def soak(origin, path, english, runner, barrier, task_fault):
    class Clock(datetime):
        tick = 0

        @classmethod
        def now(cls):
            return cls(2026, 12, 27, 23, 55) + timedelta(minutes=5 * cls.tick)

    methods = native(Clock)
    package, component, abi = (EN, EN_COMPONENT, "arm64-v8a") if english else (PACKAGE, COMPONENT, "x86_64")
    bundle, data = separate_profile(origin, path, package, "offline-en" if english else "offline-cn")
    backend = FakeBackend(home())
    handle = FakeRuntimeHandle(semantic_runtime_fingerprint_sha256(package=package, component=component,
                                                               driver_revision=REVISION, required_primary_abi=abi))
    handle.pid = 2345 if english else 1234
    handle.validate_input_process = noop
    handle.foreground_component = lambda: component
    handle.tap = handle.swipe = forbidden
    for block in (backend.snapshot, backend.buttons, backend.ui):
        block.update(package=package, pid=handle.pid)
    faults = NS(timeouts=0)

    def request(line):
        if line == "GET /v1/state\n":
            if faults.timeouts:
                faults.timeouts -= 1
                raise ObserverResponseTimeout("simulated disconnect")
            for block in (backend.snapshot, backend.buttons, backend.ui):
                block["generation"] += 1
        return backend.request(line)

    handle.observer_request = request
    session = AlasSemanticSession(driver_revision=REVISION, runtime_handle=handle, package=package,
                                  component=component, required_primary_abi=abi)
    session.open()
    runtime = NS(component=component, package=package)
    policy = FailureIsolation(bundle.runtime_path, bundle.config_path, methods.logger)
    config = NS(data=data, config_name=bundle.name, args=Schema.load(bundle.root).args,
                Error_HandleError=True, Error_SaveError=True, task_call=forbidden)
    app = NS(config=config, config_name=bundle.name, stop_event=Event(), is_first_task=False,
             device=NS(semantic_adapter=session, screenshot=session.refresh_frame,
                       click_record_clear=noop, stuck_record_clear=noop),
             checker=NS(wait_until_available=noop, is_recovered=lambda: False),
             _semantic_unavailable_tasks=set(), failure_record={})
    app.stop_event.wait = lambda _: app.stop_event.is_set()
    receipt = bundle.directory / ("operator-tui-" + ("a" if english else "b") * 32 + ".json")
    owner = Session(1, receipt, Path(str(receipt) + ".stop"), bundle.name, bundle.serial)
    rows = []
    checkpoints = []
    executed = []
    delays = []
    uncapped = 0
    journal = path / "journal"

    def select():
        Clock.tick = len(rows)
        slot = Clock.tick % 12
        task = ("Hard" if slot == 0 and "Hard" not in policy.suspended else
                "Commission" if slot == 9 else "Reward" if slot in (10, 11) else "Exercise")
        if slot == 4:
            faults.timeouts = 2
        config.task = NS(command=task)
        config.Scheduler_NextRun = Clock.now()
        return task

    def body():
        assert active_recovery(session).record["selected_task"] == config.task.command
        slot = Clock.tick % 12
        executed.append(config.task.command)
        if config.task.command == "Hard" and not english:
            if task_fault:
                # Real guard, deliberately given a home frame instead of a
                # map. The native catch-all used to exit before isolation.
                session.adapter._require_frame_observation_oracle()._campaign_map_entry_state_once()
                raise AssertionError("unexpected campaign identity")
            raise SemanticReadUnavailable("simulated local port")
        if slot == 6:
            raise ObserverResponseTimeout("one observer outage")
        if slot == 9:
            config.Scheduler_NextRun = Clock.now() + timedelta(minutes=47)
            raise CommissionOilFull(remaining=2, award_seen=True)
        if slot == 10:
            raise SemanticReadUnavailable("simulated local port")
        if slot == 11:
            raise TaskEnd()

    def delay(*, target=None, success=None):
        if Clock.tick % 12 == 9:
            assert target == Clock.now() + timedelta(minutes=47)
        else:
            assert target is None and success is False
        config.Scheduler_NextRun = target or Clock.now() + timedelta(minutes=5)
        delays.append(config.task.command)

    def run(command, **kwargs):
        nonlocal uncapped
        name = config.task.command
        row = dict(command=command, selected_task=name, started_at=Clock.now().timestamp(), elapsed_seconds=1.0,
                   runtime_bound=True, actions=[], native_taps=[])
        with runner.native_task(session, row, journal, config=config), managed_recovery(
                app, session, runtime, row, journal, methods.logger, GamePageUnknownError):
            row["return"] = methods.run(app, command, **kwargs)
        assert active_recovery(session) is None
        result = policy.finish(app, session, row)
        if task_fault and name == "Hard" and not english:
            assert row["recovery"]["cause"] == "SemanticGateClosed"
            assert row["recovery"]["boundary"]["origin"] == "oracle"
            assert row["recovery_step"]["attempts"] == executed.count("Hard")
        row.update(terminal=True, native_error=session.last_task_error, task_outcome=session.last_task_outcome,
                   final_task_config={"Scheduler": dict(Enable=name not in policy.suspended, Command=name,
                                                       NextRun=str(config.Scheduler_NextRun))})
        if row["return"] is None:
            # Artificially large private diagnostics exercise the same spill path.
            row["fixture_detail"] = "x" * 65536
        uncapped += len(json.dumps(row))
        rows.append(compact_task(receipt, len(rows) + 1, row))
        assert not app.stop_event.is_set()
        if len(rows) in (12 * 12, 24 * 12, HOURS * 12):
            runner.write_scheduler_receipt(receipt, dict(
                schema="alas-headless.original-scheduler-live/v1", run_config=bundle.name, serial=bundle.serial,
                stop_file=str(owner.stop_file), tasks=rows, terminal=False, passed=False))
            report = _summary(owner, (len(rows),))
            assert report.total == len(rows) and report.state == "running" and len(report.history) == 100
            checkpoints.append(report)
        if len(rows) == HOURS * 12:
            app.stop_event.set()
        return result

    app.get_next_task, app.run, config.task_delay = select, run, delay
    app.hard = app.commission = app.exercise = app.reward = body
    barrier.wait(timeout=20)
    try:
        methods.loop(app)
    finally:
        session.close()
    assert len(executed) == len(rows) == HOURS * 12
    assert executed.count("Hard") == (HOURS if english else 3)
    assert len(delays) == 3 * HOURS + (0 if english else 3)
    assert read(bundle.config_path)["Hard"]["Scheduler"]["Enable"] is english
    assert len(checkpoints) == 3
    for hours, report in zip((12, 24, HOURS), checkpoints):
        assert report.observation_retries == hours * 2
        assert report.recovery_deferrals == hours * 2 + (0 if english else 2)
        assert report.deferred == hours * 3 + (0 if english else 2)
        assert report.failed - report.deferred == (0 if english else 1)
    assert receipt.stat().st_size < uncapped // 4
    replay = replay_receipts([receipt], events=task_fault, titles={"Hard": "困难"})
    if task_fault:
        incidents = [e for e in replay["events"] if e.get("title") == "困难"]
        assert len(incidents) == (0 if english else 3)
        for n, incident in enumerate(incidents, 1):
            assert "游戏状态校验异常" in incident["detail"] and f"连续失败 {n} 次" in incident["detail"]
            assert incident.get("action") == ("disabled" if n == 3 else None)
    assert not handle.taps and not handle.swipes and not backend.taps and not backend.swipes
    assert not replay["counts"]["errors"]
    assert replay["counts"]["verified_archives"] == len(delays)
    assert replay["counts"]["parsed_frames"] == len(delays)
    return dict(profile="en" if english else "cn", hours=HOURS, tasks=len(rows), deferred=checkpoints[-1].deferred,
                automatic_disables=replay["actions"]["disabled"], reads=checkpoints[-1].observation_retries,
                bytes_inline=uncapped, bytes_hot=receipt.stat().st_size, replay=dict(replay["counts"]))


@pytest.mark.parametrize("task_fault", [False, True], ids=["typed-read", "task-boundary"])
def test_two_profiles_across_72_simulated_hours(instance, tmp_path, monkeypatch, task_fault):
    origin, _ = Bundle.load(instance.directory)
    runner = load_runner(monkeypatch)
    barrier = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(soak, origin, tmp_path / side, side == "en", runner, barrier, task_fault)
                   for side in ("cn", "en")]
        summaries = [future.result() for future in results]
    assert [row["automatic_disables"] for row in summaries] == [1, 0]
    print(json.dumps(summaries))
