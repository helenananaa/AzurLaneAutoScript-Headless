"""Exercise native failure decisions against disposable ALAS configurations."""
import ast
from datetime import datetime, timedelta
from threading import Event
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless.adapter.task_lifecycle import semantic_task_scope, TaskCapabilityUnavailable
from alas_headless.console.files import Bundle, ConsoleError
from alas_headless.console.logs import LogTail
from alas_headless.console.receipts import Session, _summary
from alas_headless.console.settings import Document, Schema
from alas_headless.task_isolation import FailureIsolation, SETTING, enabled, set_enabled
from tests.alas_test_source import patched_alas_root
from tests.test_operator_console import instance as instance, read, write, publish


@pytest.fixture
def case(instance):
    bundle, data = Bundle.load(instance.directory)
    data["Alas"]["Error"]["HandleError"] = True
    data["Alas"]["Storage"] = {"Storage": {"preserved": 9}}
    set_enabled(data, True)
    write(bundle.config_path, data)
    args = Schema.load(bundle.root).args
    args = {**args, "Reward": {"Scheduler": {"Enable": {"type": "lock"}}}}
    config = NS(config_name=bundle.name, task=NS(command="Hard"), data=data, args=args,
                Error_HandleError=True, Error_OnePushConfig="")
    app = NS(config=config, stop_event=Event(), failure_record={})
    session = NS(discard_task_state=lambda: None, trace=None)
    logger = Mock()
    return NS(bundle=bundle, app=app, config=config, session=session, logger=logger,
              policy=FailureIsolation(bundle.runtime_path, bundle.config_path, logger))


def outcome(case, task="Hard", value=False, reason="GameStuckError", kind="raised"):
    case.config.task.command = task
    record = {"selected_task": task, "command": task.lower(), "return": value}
    case.session.last_task_outcome = dict(task=record["command"], outcome=kind)
    case.session.last_task_error = dict(type=reason)
    return case.policy.finish(case.app, case.session, record), record


def test_isolation_defaults_on_only_for_valid_profiles():
    assert enabled({"Alas": {}})
    assert enabled({"Alas": {"Storage": {"Storage": {}}}})
    assert not enabled({})
    assert not enabled({"Alas": {"Storage": {"Storage": None}}})
    assert not enabled({"Alas": {"Storage": {"Storage": {"HeadlessIsolateFailedTask": "false"}}}})


def test_profile_setting_is_atomic_and_preserves_other_data(case):
    data = case.config.data
    set_enabled(data, False)
    schema = Schema({"Alas": {"Error": {"HandleError": {"type": "checkbox"}}}}, {}, {}, {})
    doc = Document(case.bundle, schema, data, True)
    assert doc.isolation_field()["defaultValue"] is True
    assert doc.isolation_field()["value"] is False
    change = dict(path=SETTING, value=True)
    for changes in ([change, change], [change, dict(path="A.B.C", value=True)], [dict(change, value=1)]):
        with pytest.raises(ConsoleError):
            doc.apply(changes)
        assert not enabled(data)
    doc.apply([change])
    assert enabled(data)
    doc.apply([dict(change, value=False)])
    assert data["Alas"]["Storage"]["Storage"] == {"preserved": 9, "HeadlessIsolateFailedTask": False}
    assert not enabled(data)


@pytest.mark.parametrize("opt_in", [False, True])
def test_original_loop_retries_and_continues_only_when_enabled(case, opt_in):
    # Run the actual pinned ALAS run/loop branches. No Android process, input,
    # notifications, game code or live task body is used.
    tree = ast.parse((patched_alas_root() / "alas.py").read_text(encoding="utf8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "AzurLaneAutoScript")
    methods = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in ("loop", "run")]
    class GameStuckError(Exception):
        pass
    ns = dict(datetime=datetime, timedelta=timedelta, logger=case.logger, inflection=NS(underscore=str.lower),
              semantic_task_scope=semantic_task_scope, TaskCapabilityUnavailable=TaskCapabilityUnavailable,
              GameStuckError=GameStuckError, GameTooManyClickError=GameStuckError, GameNotRunningError=KeyError, TaskEnd=EOFError,
              del_cached_property=Mock(), deep_get=lambda d, keys, default: d.get(keys, default),
              deep_set=lambda d, keys, value: d.update({keys: value}), handle_notify=Mock())
    exec(compile(ast.Module(body=methods, type_ignores=[]), "native", "exec"), ns)
    app = case.app
    set_enabled(app.config.data, opt_in)
    app.config_name = app.config.config_name
    app.is_first_task = False
    app._semantic_unavailable_tasks = set()
    app.checker = Mock()
    app.checker.is_recovered.return_value = False
    app.device = Mock(semantic_adapter=case.session)
    app.save_error_log = Mock()
    app.config.task_call = Mock()
    app.hard = Mock(side_effect=GameStuckError("fixture"))
    app.restart = Mock()
    app.exercise = app.stop_event.set
    tasks = iter(["Hard", "Restart"] * 3 + ["Exercise"])
    records = []

    def next_task():
        app.config.task.command = next(tasks)
        return app.config.task.command

    def run(command, **kwargs):
        record = dict(selected_task=app.config.task.command, command=command,
                      **{"return": ns["run"](app, command, **kwargs)})
        records.append(record)
        return case.policy.finish(app, case.session, record)

    app.get_next_task, app.run = next_task, run
    if opt_in:
        ns["loop"](app)
        assert records[-1]["command"] == "exercise"
        assert app.restart.call_count == 3
        assert records[4]["return"] is False
        assert records[4]["failure_isolation"]["action"] == "disabled"
        assert "报错自动关闭" in case.logger.warning.call_args.args[0]
    else:
        with pytest.raises(SystemExit) as error:
            ns["loop"](app)
        assert error.value.code == 1
        assert app.restart.call_count == 2 and not case.policy.suspended
    assert app.hard.call_count == 3
    assert read(case.bundle.config_path)["Hard"]["Scheduler"]["Enable"] is not opt_in


def test_repeated_missing_port_and_real_success_reset(case):
    def missing():
        return outcome(case, "Reward", None, "AlasSemanticUnmapped", "capability-unavailable")[1]
    assert all("failure_isolation" not in missing() for _ in range(2))
    outcome(case, "Reward", True)
    assert all("failure_isolation" not in missing() for _ in range(2))
    assert missing()["failure_isolation"]["action"] == "suspended"
    assert read(case.bundle.config_path)["Reward"]["Scheduler"]["Enable"]
    assert case.policy.suspended == {"Reward"}


def test_never_suppress_shared_or_uncertain_errors(case):
    for task in ("Restart", "Hard"):
        case.app.failure_record[task] = 2
        for value, reason, kind in [
            (False, "GameNotRunningError", "raised"), (False, "GamePageUnknownError", "raised"),
            (None, "SemanticSnapshotStale", "observation-not-ready"),
            (None, "AlasSemanticActionDeferred", "action-deferred"),
            (None, "SemanticHardStageUnavailable", "prerequisite-pending"),
            (None, "SemanticNavigationPending", "navigation-pending"),
            (None, "AlasSemanticCommissionRewardUnproven", "result-unproven"),
        ]:
            for _ in range(4):
                returned, record = outcome(case, task, value, reason, kind)
                assert returned is value and "failure_isolation" not in record
    assert outcome(case, "Restart")[0] is False
    case.config.Error_HandleError = False
    assert outcome(case)[0] is False
    assert not case.policy.suspended


def test_shared_failure_in_native_streak_preserves_native_stop(case):
    outcome(case, reason="GameNotRunningError")
    case.app.failure_record["Hard"] = 2
    assert outcome(case)[0] is False
    assert not case.policy.suspended


def test_automatic_shutdown_is_visible_in_profile_log(case):
    case.app.failure_record["Hard"] = 2
    outcome(case)
    directory = case.bundle.root / "log"
    directory.mkdir()
    message = case.logger.warning.call_args.args[0]
    now = datetime.now()
    path = directory / f"{now.date()}_{case.bundle.name}.txt"
    path.write_text(f"{now} | WARNING | {message}\n", encoding="utf-8")
    entry, = LogTail().read(case.bundle)
    assert all(term in entry["text"] for term in ("Hard", "报错自动关闭", "GameStuckError", "3 次"))


def test_suspended_task_stays_enabled_but_out_of_due_queue(instance, monkeypatch):
    monkeypatch.setattr(Session, "matches_process", lambda *args: True)
    output, _ = publish(instance, done=False)
    receipt = read(output)
    receipt["tasks"][0].update(terminal=True, failure_isolation={"action": "suspended"})
    write(output, receipt)
    view = instance.snapshot()
    assert view.report.state == "running"
    task = next(t for t in view.tasks if t["name"] == "Hard")
    assert task["enabled"] and task["state"] == "disabled"


def test_live_edit_cannot_be_overwritten_or_override_opt_out(case):
    case.app.failure_record["Hard"] = 2
    data = read(case.bundle.config_path)
    data["Main"]["Scheduler"]["NextRun"] = "2031-02-03 12:00:02"
    set_enabled(data, False)
    write(case.bundle.config_path, data)
    assert outcome(case)[0] is False
    assert read(case.bundle.config_path) == data
    set_enabled(data, True)
    write(case.bundle.config_path, data)
    assert outcome(case)[0] is None
    data["Hard"]["Scheduler"]["Enable"] = False
    assert read(case.bundle.config_path) == data


@pytest.mark.parametrize("age,stop", [(1799, True), (1801, False)])
def test_many_distinct_failures_stop_before_disabling_third(case, monkeypatch, age, stop):
    clock = NS(monotonic=lambda: 0)
    monkeypatch.setattr("alas_headless.task_isolation.time", clock)
    for task in ("Hard", "Reward", "Exercise"):
        case.app.failure_record[task] = 2
        if task == "Exercise":
            clock.monotonic = lambda: age
        _, record = outcome(case, task)
    assert case.app.stop_event.is_set() is stop
    assert read(case.bundle.config_path)["Exercise"]["Scheduler"]["Enable"] is stop
    assert record["failure_isolation"]["action"] == ("stop_all" if stop else "disabled")


def test_uncertain_binding_fails_closed(case):
    data = read(case.bundle.config_path)
    data["Main"]["Scheduler"]["Command"] = "Hard"
    write(case.bundle.config_path, data)
    case.app.failure_record["Hard"] = 2
    assert outcome(case)[1]["failure_isolation"]["action"] == "stop_all"
    assert case.app.stop_event.is_set() and read(case.bundle.config_path) == data


def test_receipt_distinguishes_isolation_from_operator_stop(instance):
    output, _ = publish(instance)
    receipt = read(output)
    task = receipt["tasks"][0]
    task.update({"return": False, "failure_isolation": {"action": "disabled"}})
    receipt["cooperative_stop_request"] = {"reason": "task-failures"}
    write(output, receipt)
    report = _summary(Session.read(Bundle.load(instance.directory)[0]), (1,))
    assert "报错自动关闭" in report.history[0]
    assert report.isolated_tasks == ("Hard",)
    assert report.failed == 1 and report.stop_reason == "任务故障保护"
