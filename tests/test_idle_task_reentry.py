"""Carry only replayable local failures across a verified idle worker replacement."""
from copy import deepcopy
from time import monotonic

import pytest

from alas_headless import SemanticGateClosed
from alas_headless import idle_recovery as idle
from alas_headless.console.files import ConsoleError
from alas_headless.recovery_evidence import compact_task
from alas_headless.task_isolation import FailureIsolation, set_enabled
from tests.test_managed_recovery import run_case
from tests.test_operator_console import instance, read
from tests.test_task_fault_boundary import invoke, record, task_body
from tests.test_task_isolation import case


def failure(c, number):
    # Use the installed ALAS run method, with a fake task and a read-only home.
    c.config.data["Hard"]["Scheduler"].update(Enable=True, NextRun=f"2099-01-01 0{number}:00:00")
    record(c)
    c.app.hard = task_body(SemanticGateClosed("no input"))
    invoke(c)
    c.record["final_task_config"] = deepcopy(c.config.data["Hard"])
    assert c.record["recovery_step"]["attempts"] == number
    return c.record


def arrival():
    # Waiting for Hard does not mean Hard itself ran successfully.
    row = dict(selected_task="Hard", command="goto_main", terminal=True)
    row["return"] = True
    return row


def test_two_replacements_still_disable_exactly_on_the_third_fault(run_case, tmp_path):
    c = run_case
    previous = {}
    for attempt in (1, 2):
        output = tmp_path / f"run-{attempt}.json"
        task = failure(c, attempt)
        task["offline"] = "row" * 5000
        summary = compact_task(output, 1, task)
        assert "evidence" in summary
        receipt = dict(tasks=[summary, arrival()], worker_recovery=previous)
        retries = idle._retry_state(output, receipt, c.config.data)
        assert idle._counts(retries) == c.policy.missing == {"Hard": attempt}
        c.policy = FailureIsolation(c.bundle.runtime_path, c.bundle.config_path, c.logger)
        previous = dict(status="verified")
        idle.restore_retry_state(dict(retry_state=retries), c.policy, previous, c.logger)
        assert c.policy.missing == {"Hard": attempt}
        with pytest.raises(ConsoleError):
            idle.restore_retry_state(dict(retry_state=retries), c.policy, previous, c.logger)
        assert read(c.bundle.config_path)["Hard"]["Scheduler"]["Enable"]
        assert not c.app.stop_event.is_set()
    third = failure(c, 3)
    assert third["failure_isolation"]["action"] == "disabled" and not c.app.stop_event.is_set()
    assert not read(c.bundle.config_path)["Hard"]["Scheduler"]["Enable"]


@pytest.mark.parametrize("variant", [
    "disabled", "off", "time", "stale", "tampered", "step", "action", "duplicate",
    "in-flight", "transaction", "unverified", "recording", "authority", "lease", "corrupt",
])
def test_inconclusive_deferral_cannot_arm_or_restore(run_case, tmp_path, variant):
    c = run_case
    task = failure(c, 1)
    output = tmp_path / "row.json"
    data = c.config.data
    if variant == "disabled":
        data["Hard"]["Scheduler"]["Enable"] = False
    elif variant == "off":
        set_enabled(data, False)
    elif variant == "time":
        data["Hard"]["Scheduler"]["NextRun"] = "2099-01-01 01:01:01"
    elif variant == "stale":
        task["recovery"]["samples"][1]["generation"] = task["recovery"]["samples"][0]["generation"]
    elif variant == "tampered":
        task["recovery"]["task"] = "Exercise"
    elif variant == "step":
        task["recovery_step"]["attempts"] = 2
    elif variant == "action":
        task["recovery_step"]["action"] = "replay"
    elif variant == "in-flight":
        task["terminal"] = False
    elif variant == "transaction":
        task["recovery"]["pending"] = True
    elif variant == "unverified":
        task["fault_frame"]["dispatches"] += 1
    elif variant == "recording":
        task["action_recording_errors"] = ["missing"]
    elif variant == "authority":
        task["action_units"] = {"shop.purchase": 1}
    elif variant == "lease":
        task["fault_frame"]["leased"] = False
    elif variant == "corrupt":
        task["offline"] = "frame" * 5000
        task = compact_task(output, 1, task)
        assert "evidence" in task
        task["evidence"]["compressed_sha256"] = "0" * 64
    rows = [task, task] if variant == "duplicate" else [task]
    with pytest.raises((ConsoleError, ValueError)):
        idle._retry_state(output, dict(tasks=[*rows, arrival()]), data)


def test_home_wait_preserves_other_streaks_and_restart_window_without_replaying(run_case, tmp_path):
    c = run_case
    output = tmp_path / "local.json"
    first = failure(c, 1)
    second = failure(c, 2)
    now = monotonic()
    second["recovery_step"].update(action="restart-requested", requested_at=now)
    for sample in second["recovery"]["samples"]:
        sample.update(page="shop", pages=["shop"], target="shop/home")
    receipt = dict(tasks=[first, arrival(), second, arrival()])
    state = idle._retry_state(output, receipt, c.config.data)
    other = FailureIsolation(c.bundle.runtime_path, c.bundle.config_path, c.logger)
    worker = dict(status="verified")
    idle.restore_retry_state(dict(retry_state=state), other, worker, c.logger)
    assert other.missing == {"Hard": 2} and other.restart_requests == [now]
    c.config.task_call.assert_not_called()
    rows = [dict(arrival(), selected_task="Exercise", command="exercise"), arrival()]
    assert idle._retry_state(output, dict(tasks=rows, worker_recovery=worker), c.config.data) == state
    rows.insert(-1, dict(arrival(), command="hard"))
    saved = idle._retry_state(output, dict(tasks=rows, worker_recovery=worker), c.config.data)
    assert saved == {"pending": {}, "restarts": [now]}
