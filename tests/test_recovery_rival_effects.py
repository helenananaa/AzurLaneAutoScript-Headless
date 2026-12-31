"""A settled Exercise duel may precede a separate failure while reviewing a rival."""
from copy import deepcopy
from dataclasses import replace

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.task_lifecycle import TaskCapabilityUnavailable, semantic_task_scope
from alas_headless.oracle.exercise_rival import panel
from alas_headless.oracle.errors import SemanticReadUnavailable
from alas_headless.recovery_policy import evaluate, task_fault_detail
from alas_headless.recovery_replay import _decision
from alas_headless.task_isolation import set_enabled
from tests.test_exercise_opponent_frame_reads import workflow
from tests.test_managed_recovery import run_case
from tests.test_operator_console import instance
from tests.test_task_fault_boundary import record, task_body
from tests.test_task_isolation import case


def exercise(c, change):
    b, session, _ = workflow()
    # Mount the synthetic first rival. Neither session receives a live device.
    b.taps.append((0, 0))
    b.on_tap()
    session.close()
    for name in ("buttons", "ui"):
        block = deepcopy(getattr(b, name))
        for field in ("pid", "uid", "peer_uid", "driver_revision", "package", "abi", "scene_handle"):
            if field in block and field in c.backend.snapshot:
                block[field] = c.backend.snapshot[field]
        setattr(c.backend, name, block)
    c.generation = 100
    counter = next(v for v in c.backend.ui["texts"] if v["path"].endswith("season_info/count"))
    counter["text"] = "3/10"
    c.session.refresh_frame()
    reader = c.session.adapter._require_frame_observation_oracle()
    target = panel(reader, reader.read_state(), reader.read_ui_state())
    record(c, "Exercise")
    row = c.record

    def add(tag, **details):
        row["actions"].append(dict(semantic_id=tag, generation=len(row["actions"])+1, **details))

    add("main/battle")
    add("campaign-menu/exercise")
    count = 0 if change == "first" else (2 if change == "two" else 1)
    for i in range(count):
        add("exercise/opponent/1")
        add("exercise/opponent/back", remaining=3+count-i, rival_key=replace(target, remaining=3+count-i).key)
        add("exercise/opponent/1")
        if change.startswith("quit"):
            add("exercise/opponent/start")
            add("exercise/execute", capability_id="exercise.execute")
            add("exercise/combat/pause")
            add("exercise/combat/leave")
            if change != "quit-partial":
                add("exercise/combat/quit-confirm")
            add("daily/precombat/back")
            add("exercise/opponent/2")
        add("exercise/opponent/start")
        add("exercise/execute", capability_id="exercise.execute")
        add("operation-siren/battle/result")
        if change.startswith("quit"):
            add("daily/battle/result")
        add("exercise/reward/close")
        add("daily/battle/result")
    add("exercise/opponent/1")
    add("exercise/opponent/back", remaining=3, rival_key=target.key)
    row["action_units"] = {"exercise.execute": count} if count else {}
    if change.startswith("quit"):
        row["action_units"]["exercise.execute"] += 1
        if change == "quit-spent":
            row["actions"][3]["remaining"] += 1
    if change == "old":
        row["actions"][-1].pop("rival_key")
    elif change == "counter":
        counter["text"] = "4/10"
    elif change == "unknown":
        row["actions"][-1]["rival_key"] = "f" * 64
    elif change == "no-decrease":
        row["actions"][3]["remaining"] = 3
    elif change == "foreign":
        row["action_units"]["shop.purchase"] = 1
    elif change == "extra":
        add("exercise/opponent/start")
    elif change == "no-result":
        row["actions"].pop(-3)
    elif change == "invalid-counter":
        row["actions"][3]["remaining"] = True
    elif change == "cross-task":
        row.update(selected_task="Hard", command="hard")
        c.config.task.command = "Hard"
    elif change == "close-after-exit":
        row["actions"][-3]["semantic_id"] = "exercise/combat/leave"
    elif change == "owner":
        next(b for b in c.backend.buttons["buttons"] if b["name"] == "bg")["instance_id"] -= 1
    elif change == "covered":
        next(v for v in c.backend.ui["images"] if v["path"].endswith("/RivalInfoUI(Clone)/bg"))["raycast_target"] = False
    elif change == "off":
        set_enabled(c.config.data, False)
    row["native_taps"] = [dict(returned=True) for a in row["actions"]]
    return row


@pytest.mark.parametrize("change", [
    "ok", "two", "typed-read", "first", "counter", "old", "owner", "unknown", "no-decrease", "foreign",
    "no-result", "extra", "invalid-counter", "cross-task", "close-after-exit", "covered", "pending",
    "uncertain", "extra-input", "off", "quit-then-win", "quit-partial", "quit-spent",
])
def test_only_proven_rival_panel_and_matching_results_allow_delay(run_case, change):
    c = run_case
    row = exercise(c, change)
    local = change in ("ok", "two", "first", "typed-read", "quit-then-win")
    exc = (SemanticReadUnavailable if change == "typed-read" else SemanticGateClosed)("failed to leave")
    with pytest.raises(TaskCapabilityUnavailable if local else SemanticGateClosed), c.managed(), \
            semantic_task_scope(c.session, row["command"]):
        c.session.refresh_frame()
        for _ in range(len(row["native_taps"]) + int(change == "extra-input")):
            c.session.adapter.oracle._mark_input_dispatched()
        if change == "uncertain":
            exc.input_outcome_uncertain = True
        if change == "pending":
            c.journal.mkdir()
            (c.journal / "unfinished.pending.json").write_text("{}")
        task_body(exc, "alas_headless.adapter.semantic.session_tasks")()
    row.update(terminal=True, native_error=c.session.last_task_error, task_outcome=c.session.last_task_outcome)
    evidence = row["recovery"]
    if not local:
        assert not evaluate(evidence).startswith("defer-")
        return
    assert evaluate(evidence) == "defer-local"
    assert [v["rival"]["remaining"] for v in evidence["samples"]] == [3, 3]
    row["return"] = None
    c.policy.finish(c.app, c.session, row)
    assert _decision(row) == "defer-local"
    assert "剩余 3 次" in task_fault_detail(row) and not c.app.stop_event.is_set()
    if change == "quit-then-win":
        assert "结算 1 场" in task_fault_detail(row) and row["action_units"]["exercise.execute"] == 2
    for area in ("counter", "receipt", "mark", "surface"):
        damaged = deepcopy(row)
        if area == "counter":
            damaged["recovery"]["samples"][-1]["rival"]["remaining"] = 4
        elif area == "receipt":
            damaged["actions"][-1].pop("rival_key")
        elif area == "mark":
            damaged["recovery"]["samples"][0]["rival"]["key"] = "d" * 64
        else:
            damaged["recovery"]["samples"][-1]["target"] = "exercise/page/back"
        assert _decision(damaged) == "mismatch"
