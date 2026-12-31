"""Exercise recovery through the real ALAS run boundary without starting a client."""
import ast
from datetime import datetime, timedelta
import json
from threading import Event
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticSession, SemanticGateClosed
from alas_headless.adapter.errors import ExpiredFrameError
from alas_headless.adapter.managed_recovery import active_recovery, managed_recovery, pending_effects
from alas_headless.adapter.task_lifecycle import TaskCapabilityUnavailable, semantic_task_scope
from alas_headless.oracle.errors import (
    ObserverConnectionInterrupted, ObserverResponseTimeout, ObserverTransportError,
    SemanticReadUnavailable, SemanticSnapshotStale, SemanticTargetMissing, SemanticInputBlocked,
)
from alas_headless.recovery_policy import evaluate
from alas_headless.task_isolation import set_enabled
from tests.alas_test_source import patched_alas_root
from tests.semantic_support.observer_fixtures import (
    COMPONENT, PACKAGE, FakeBackend, make_button, make_buttons,
)
from tests.test_adapter_session_runtime_handle import FakeRuntimeHandle, REVISION
from tests.test_operator_console import instance as instance, read
from tests.test_task_isolation import case as case


class GamePageUnknownError(Exception):
    pass


class TaskEnd(Exception):
    pass


def home():
    root = "UICamera/Canvas/UIOrigin/NewMainUI(Clone)/frame/"
    return [make_button(name, root + "right/1/" + name) for name in ("battle", "formation")] + [
        make_button("dock", root + "bottom/frame/dock")]


@pytest.fixture
def run_case(case, tmp_path):
    c = case
    c.handle = FakeRuntimeHandle()
    c.handle.pid = 1234
    c.handle.validate_input_process = Mock()
    c.backend = FakeBackend(home())
    c.generation = 10
    c.runtime = NS(component=COMPONENT, package=PACKAGE)

    def request(line):
        if line == "GET /v1/state\n":
            c.generation += 1
            c.backend.snapshot["generation"] = c.generation
            c.backend.buttons["generation"] = c.generation
            c.backend.ui["generation"] = c.generation
        return c.backend.request(line)

    c.handle.observer_request = request
    c.session = AlasSemanticSession(driver_revision=REVISION, runtime_handle=c.handle)
    c.session.open()
    c.config.task_call = Mock(return_value=True)
    c.config.task_delay = Mock()
    c.config.Scheduler_NextRun = datetime.now() - timedelta(days=1)
    c.app.device = NS(semantic_adapter=c.session, screenshot=c.session.refresh_frame)
    c.app._semantic_unavailable_tasks = set()
    c.app.stop_event.wait = Mock(return_value=False)
    c.journal = tmp_path / "journal"
    c.record = dict(selected_task="Hard", command="hard", action_units={})

    def managed():
        return managed_recovery(c.app, c.session, c.runtime, c.record, c.journal,
                                c.logger, GamePageUnknownError)

    c.managed = managed
    yield c
    assert not c.handle.taps and not c.handle.swipes and not c.backend.taps and not c.backend.swipes
    assert active_recovery(c.session) is None
    c.session.close()


def original_run():
    tree = ast.parse((patched_alas_root() / "alas.py").read_text(encoding="utf8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "AzurLaneAutoScript")
    method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "run")
    ns = dict(datetime=datetime, logger=Mock(), TaskEnd=TaskEnd,
              TaskCapabilityUnavailable=TaskCapabilityUnavailable, semantic_task_scope=semantic_task_scope,
              GameNotRunningError=LookupError, GameStuckError=TimeoutError,
              GameTooManyClickError=EOFError, GameBugError=ArithmeticError,
              GamePageUnknownError=GamePageUnknownError, RequestHumanTakeover=ImportError,
              ScriptError=ValueError, handle_notify=Mock())
    exec(compile(ast.Module(body=[method], type_ignores=[]), "native", "exec"), ns)
    return ns["run"]


def fail(c, error):
    with c.managed(), semantic_task_scope(c.session, "hard"):
        c.session.refresh_frame()
        raise error


@pytest.mark.parametrize("error", [
    SemanticReadUnavailable("unmapped"), SemanticTargetMissing("target"),
    GamePageUnknownError(), ExpiredFrameError(10), ObserverResponseTimeout("timeout"),
])
def test_advancing_clean_home_defers_without_replaying_input(run_case, error):
    c = run_case
    with pytest.raises(TaskCapabilityUnavailable) as caught:
        fail(c, error)
    assert caught.value.cause is error
    r = c.record["recovery"]
    assert r["decision"] == evaluate(r) in {"defer-local", "defer-transient"}
    assert [sample["generation"] for sample in r["samples"]] == [12, 13]
    assert c.record["fault_frame"]["generation"] == 11
    assert c.session.last_task_outcome == dict(task="hard", outcome="recovery-deferred")
    assert c.session._frame_clock.current_frame_id is None


@pytest.mark.parametrize("change", ["pid", "foreground", "dispatch", "malformed", "truncated",
                                    "repeated", "regression", "duplicate", "overlay", "login", "combat",
                                    "pending", "uncertain", "resource", "stop", "disabled", "mismatch"])
def test_unverified_recovery_keeps_original_exception(run_case, change):
    c = run_case
    error = SemanticReadUnavailable("gate")
    with pytest.raises(SemanticReadUnavailable) as caught, c.managed(), semantic_task_scope(c.session, "hard"):
        c.session.refresh_frame()
        if change == "pid":
            c.handle.validate_input_process.side_effect = SemanticGateClosed("client replaced")
        elif change == "foreground":
            c.handle.foreground_component = lambda: "other"
        elif change == "dispatch":
            c.handle.validate_input_process.side_effect = c.session.adapter.oracle._mark_input_dispatched
        elif change == "malformed":
            c.backend.ui["status"] = "broken"
        elif change == "truncated":
            c.backend.ui["text_truncated"] = True
        elif change == "repeated":
            c.session.adapter.oracle._request = c.backend.request
        elif change == "regression":
            c.generation = 2
        elif change == "duplicate":
            c.backend.buttons = make_buttons(home() + home()[:1])
        elif change in ("overlay", "login", "combat"):
            page = {"overlay": "Msgbox", "login": "LoginUI", "combat": "CombatUI"}[change]
            c.backend.buttons = make_buttons(home() + [make_button("x", f"UI/{page}(Clone)/x")])
        elif change == "pending":
            c.journal.mkdir()
            (c.journal / "shop.pending.json").write_text("{}", encoding="utf8")
        elif change == "uncertain":
            error.input_outcome_uncertain = True
        elif change == "resource":
            c.record["action_units"]["enhancement.execute"] = 1
        elif change == "stop":
            c.app.stop_event.set()
        elif change == "disabled":
            c.config.Error_HandleError = False
        elif change == "mismatch":
            c.config.task.command = "Exercise"
        raise error
    assert caught.value is error
    assert c.session.last_task_outcome["outcome"] == "raised"
    evidence = c.record["recovery"]
    assert not evaluate(evidence).startswith("defer-")
    if change in {"resource", "pending", "disabled", "uncertain", "mismatch", "stop"}:
        assert not evidence["samples"]


@pytest.mark.parametrize("error", [SemanticGateClosed("semantic OCR area has no typed text"),
                                    ObserverTransportError("timeout"), ValueError("bad"), SystemExit(1)])
def test_does_not_guess_cause_from_message(run_case, error):
    c = run_case
    with pytest.raises(type(error)) as caught:
        fail(c, error)
    assert caught.value is error
    assert c.generation == 11


def test_read_backoff_is_bounded_and_stops_after_acquisition(run_case):
    c = run_case
    clock = c.session._frame_clock
    original = clock.acquire
    errors = [ObserverResponseTimeout("read"), ObserverConnectionInterrupted("socket")]

    def flaky(**kwargs):
        if errors:
            raise errors.pop()
        return original(**kwargs)

    clock.acquire = flaky
    with c.managed(), semantic_task_scope(c.session, "hard"):
        assert c.session.refresh_frame().generation == 11
    assert c.app.stop_event.wait.call_count == 2
    assert c.record["observation_retries"] == dict(ObserverResponseTimeout=1, ObserverConnectionInterrupted=1)
    clock.acquire = Mock(side_effect=ObserverResponseTimeout("read"))
    with pytest.raises(ObserverResponseTimeout), c.managed():
        c.session.refresh_frame()
    assert clock.acquire.call_count == 5


@pytest.mark.parametrize("isolate", [True, False])
def test_native_delay_and_repeated_read_isolation(run_case, isolate):
    c = run_case
    set_enabled(c.config.data, isolate)
    run = original_run()
    c.app.hard = Mock(side_effect=SemanticReadUnavailable("field"))
    for attempt in (1, 2, 3):
        c.record = dict(selected_task="Hard", command="hard", action_units={})
        with c.managed():
            c.record["return"] = run(c.app, "hard")
        assert c.record["return"] is None
        assert c.policy.finish(c.app, c.session, c.record) is None
        assert c.record["recovery_step"]["attempts"] == attempt
    assert c.app.hard.call_count == c.config.task_delay.call_count == 3
    assert c.app.stop_event.is_set() is not isolate
    assert read(c.bundle.config_path)["Hard"]["Scheduler"]["Enable"] is not isolate
    c.config.task_call.assert_not_called()
    if isolate:
        c.config.task.command = "Exercise"
        c.app.exercise = Mock()
        assert run(c.app, "exercise") is True


def test_outage_is_never_mistaken_for_unrelated_broken_tasks(run_case):
    c = run_case
    for i, task in enumerate(("Hard", "Exercise", "Main")):
        c.record = {"command": task.lower(), "selected_task": task, "action_units": {}, "return": None}
        c.config.task.command = task
        with pytest.raises(TaskCapabilityUnavailable), c.managed(), semantic_task_scope(c.session, task.lower()):
            raise ObserverResponseTimeout("timeout")
        c.policy.finish(c.app, c.session, c.record)
        assert c.app.stop_event.is_set() is (i == 2)
    assert c.record["failure_isolation"]["action"] == "stop_all"
    assert not c.policy.suspended


def test_pending_effects_require_conclusive_ledger(tmp_path):
    assert not pending_effects(tmp_path)
    journal = tmp_path / "commission-food.json"
    for state in ("dispatched", "broken", None, "confirmed"):
        journal.write_text(json.dumps({"state": state}), encoding="utf8")
        assert pending_effects(tmp_path) is (state != "confirmed")
    journal.write_text("bad", encoding="utf8")
    assert pending_effects(tmp_path)


def test_new_stream_must_advance_twice_after_a_gap(run_case):
    c = run_case
    acquire = c.session._frame_clock.acquire
    requests = []

    def stream(**kwargs):
        requests.append(1)
        if len(requests) == 3:
            raise ObserverConnectionInterrupted("disconnected between observations")
        return acquire(**kwargs)

    c.session._frame_clock.acquire = stream
    with pytest.raises(TaskCapabilityUnavailable):
        fail(c, SemanticReadUnavailable("field"))
    assert [s["gaps"] for s in c.record["recovery"]["samples"]] == [0, 1, 1]
    assert len(requests) == 5


def test_stale_observations_stop_this_template_without_disabling_tasks(run_case):
    c = run_case
    for i in range(3):
        c.record = {"command": "hard", "selected_task": "Hard", "action_units": {}, "return": None}
        with pytest.raises(TaskCapabilityUnavailable):
            fail(c, SemanticSnapshotStale(3500, 2500))
        c.policy.finish(c.app, c.session, c.record)
        assert c.app.stop_event.is_set() is (i == 2)
    assert not c.policy.suspended and read(c.bundle.config_path)["Hard"]["Scheduler"]["Enable"]


@pytest.mark.parametrize("gesture", ["tap", "swipe"])
def test_accepted_backend_exception_overrides_pre_dispatch_classification(run_case, gesture):
    c = run_case
    backend = Mock(side_effect=SemanticInputBlocked("main/battle", 11, ["test"]))
    oracle = c.session.adapter.oracle
    setattr(oracle, "_" + gesture + "_backend", backend)
    with pytest.raises(TaskCapabilityUnavailable), c.managed(), semantic_task_scope(c.session, "hard"):
        c.session.refresh_frame()
        if gesture == "tap":
            oracle._dispatch_tap(1, 1)
        else:
            oracle._dispatch_swipe(1, 2, 3, 4, 100)
    assert c.record["fault_frame"]["uncertain"] is True
    c.record["return"] = None
    c.policy.finish(c.app, c.session, c.record)
    assert c.app.stop_event.is_set()
    assert c.record["failure_isolation"]["cause"] == "uncertain-dispatch"
    assert backend.call_count == 1
    assert oracle.input_dispatch_count == oracle._uncertain_dispatch_number == 1


@pytest.mark.parametrize("can_restart", [True, False])
def test_navigation_restart_is_requested_only_through_alas(run_case, monkeypatch, can_restart):
    c = run_case
    c.config.task_call.return_value = can_restart
    samples = iter(range(101, 110))

    def healthy(*_):
        return dict(generation=next(samples), scene=-75, page="academy", pages=["academy"],
                    identity=True, complete=True, dispatches=0, target="academy/page/back",
                    blocked=False, actionable=True)

    monkeypatch.setattr("alas_headless.adapter.managed_recovery._probe", healthy)
    for _ in range(2):
        c.record = {"command": "hard", "selected_task": "Hard", "action_units": {}, "return": None}
        with pytest.raises(TaskCapabilityUnavailable):
            fail(c, GamePageUnknownError())
        c.policy.finish(c.app, c.session, c.record)
    c.config.task_call.assert_called_once_with("Restart", force_call=False)
    assert c.record["recovery_step"]["action"] == ("restart-requested" if can_restart else "defer")
