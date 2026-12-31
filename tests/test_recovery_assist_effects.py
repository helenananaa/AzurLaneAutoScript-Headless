"""Conclusive META counters can settle prior assists but cannot release another mutation."""
from copy import deepcopy
from dataclasses import asdict

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.task_lifecycle import TaskCapabilityUnavailable, semantic_task_scope
from alas_headless.oracle.errors import SemanticReadUnavailable
from alas_headless.recovery_policy import evaluate
from alas_headless.recovery_replay import _decision
from tests.test_managed_recovery import run_case
from tests.test_meta_assist_precombat_back import setup
from tests.test_operator_console import instance
from tests.test_task_fault_boundary import record, task_body
from tests.test_task_isolation import case


def test_final_assist_frame_supplies_counter_in_the_native_receipt():
    b, session = setup()
    b.on_tap = lambda: None
    try:
        with session.action_ledger.native_task() as units:
            result = session.click_daily_precombat_start()
            assert result.semantic_id == "daily/precombat/start"
            assert result.capability_id == "meta.assist" and units == {"meta.assist": 1}
            assert (result.attempts_before, result.attempt_capacity) == (2, 3)
            assert asdict(result)["attempts_before"] == 2
            assert len(b.taps) == 1
    finally:
        session.close()


def assist(c, change=None):
    b, session = setup()
    if change != "covered":
        b.on_tap()
    session.close()
    for k in ("buttons", "ui"):
        block = deepcopy(getattr(b, k))
        for field in ("pid", "uid", "peer_uid", "driver_revision", "package", "abi", "scene_handle"):
            if field in block and field in c.backend.snapshot:
                block[field] = c.backend.snapshot[field]
        setattr(c.backend, k, block)
    c.generation = 100
    record(c, "OpsiAshAssist")
    row = c.record
    row.update(command="opsi_ash_assist")
    for i, name in enumerate(("main/more", "meta/assist/start", "daily/precombat/start",
                              "combat/resource/GET_ITEMS_1", "daily/battle/result", "daily/battle/result"), 1):
        row["actions"].append(dict(semantic_id=name, generation=i))
    row["actions"][2].update(capability_id="meta.assist", attempts_before=3, attempt_capacity=3)
    row["action_units"] = {"meta.assist": 1}
    if change == "two":
        extra = deepcopy(row["actions"][1:])
        for act in extra:
            act["generation"] += 6
        row["actions"][2].update(attempts_before=4, attempt_capacity=4)
        extra[1].update(attempts_before=3, attempt_capacity=4)
        row["actions"] += extra
        row["action_units"]["meta.assist"] = 2
        next(v for v in c.backend.ui["texts"] if v["path"].endswith("point/Text"))["text"] = "2/4"
    if change == "no-baseline":
        row["actions"][2].pop("attempts_before")
    elif change == "not-decreased":
        row["actions"][2]["attempts_before"] = 2
    elif change == "foreign":
        row["action_units"]["shop.purchase"] = 1
    elif change == "another-action":
        row["actions"].append(dict(semantic_id="shop/purchase", generation=7))
    elif change == "no-result":
        del row["actions"][-2:]
    elif change == "extra-start":
        row["actions"].append(dict(row["actions"][2], generation=7))
    elif change == "wrong-scope":
        row.update(selected_task="Hard", command="hard")
        c.config.task.command="Hard"
    elif change == "changed-owner":
        original = c.session.adapter.oracle._request

        def mutate(line):
            if line == "GET /v1/state\n":
                next(b for b in c.backend.buttons["buttons"] if b["name"] == "option")["instance_id"] -= 1
            return original(line)
        c.session.adapter.oracle._request = mutate
    row["native_taps"] = [dict(returned=True) for a in row["actions"]
                          if a["semantic_id"] != "combat/resource/GET_ITEMS_1"]
    return row


@pytest.mark.parametrize("change", [None, "two", "typed-read", "covered", "no-baseline", "not-decreased",
                                     "foreign", "another-action", "no-result", "extra-start",
                                     "wrong-scope", "changed-owner", "pending", "uncertain", "extra-input"])
def test_prior_assist_must_be_proved_again_on_two_fresh_clear_list_frames(run_case, change):
    c = run_case
    row = assist(c, change)
    local = change in (None, "two", "typed-read")
    exc = (SemanticReadUnavailable if change == "typed-read" else SemanticGateClosed)("later task fault")
    with pytest.raises(TaskCapabilityUnavailable if local else SemanticGateClosed), c.managed(), \
            semantic_task_scope(c.session, row["command"]):
        c.session.refresh_frame()
        for _ in range(len(row["native_taps"]) + int(change == "extra-input")):
            c.session.adapter.oracle._mark_input_dispatched()
        if change == "uncertain":
            exc.input_outcome_uncertain = True
        if change == "pending":
            c.journal.mkdir()
            (c.journal / "outstanding.pending.json").write_text("{}")
        task_body(exc, "alas_headless.oracle.meta")()
    row.update(terminal=True, native_error=c.session.last_task_error, task_outcome=c.session.last_task_outcome)
    evidence = row["recovery"]
    if not local:
        assert not evaluate(evidence).startswith("defer-")
        return
    assert evaluate(evidence) == "defer-local"
    assert [v["assist"]["remaining"] for v in evidence["samples"]] == [2, 2]
    row["return"] = None
    c.policy.finish(c.app, c.session, row)
    assert _decision(row) == "defer-local"
    for area in ("receipt", "observation", "capacity", "outcome"):
        damaged = deepcopy(row)
        if area == "receipt":
            damaged["actions"][2]["attempts_before"] = 2
        elif area == "observation":
            damaged["recovery"]["samples"][1]["assist"]["remaining"] = 1
        elif area == "capacity":
            damaged["recovery"]["samples"][1]["assist"]["capacity"] = True
        else:
            damaged["actions"][-1]["semantic_id"] = "other"
        assert _decision(damaged) == "mismatch"
