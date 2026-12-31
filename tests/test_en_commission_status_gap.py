"""Never decide occupancy from an urgent commission's name or timer."""
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.semantic.session_tasks import SessionTasksPorts
from alas_headless.oracle.errors import SemanticCommissionStatusDeferred, SemanticCommissionStatusMissing
from alas_headless.recovery_policy import verified_commission_gap
from alas_headless.recovery_replay import _decision
from tests.semantic_support.observer_fixtures import make_image
from tests.test_commission_urgent_rows import ROW, backend_for
from tests.test_en_capacity import en_oracle
from tests.test_managed_recovery import run_case
from tests.test_task_isolation import case
from tests.test_operator_console import instance


def urgent(index=1, kind="absent"):
    b = backend_for("bgEmergence$")
    b.buttons["buttons"][0]["instance_id"] = -801
    b.buttons["buttons"][1]["instance_id"] = -802
    if kind != "healthy":
        marker = make_image(ROW+"/iconState$", "", bounds=dict(left=200, right=200, top=105, bottom=105))
        b.ui["images"][0] = marker
        if kind == "ambiguous":
            b.ui["images"].append(deepcopy(marker))
            b.ui["image_count"] += 1
        if kind == "truncated":
            b.ui["image_truncated"] = True
        if kind == "changed":
            b.buttons["buttons"][1]["instance_id"] -= 1
    for part in b.ui, b.buttons, b.snapshot:
        part["generation"] = index+10
    reader = en_oracle(b)
    reader.image_selected = lambda name: name == "commission/nav/urgent"
    return b, reader


def test_only_coherent_empty_marker_is_a_status_gap():
    for kind in ("absent", "ambiguous", "truncated"):
        b, reader = urgent(kind=kind)
        with pytest.raises(SemanticGateClosed) as caught:
            reader.commission_rows()
        assert isinstance(caught.value, SemanticCommissionStatusMissing) == (kind == "absent")
        assert not b.taps


@pytest.mark.parametrize("change", ["persistent", "loads", "changed", "claim", "input", "start"])
def test_wait_rebinds_without_using_the_ambiguous_commission(monkeypatch, change):
    monkeypatch.setattr("alas_headless.adapter.semantic.session_tasks.time.sleep", lambda _:None)
    receipt = NS(semantic_id="commission/nav/urgent", generation=10)
    context = NS(tab_receipt=receipt, reward_claim_receipt=None, reward_proof=None,
                 selected_signature=None, start_receipt=None, reward_prior_claims=[],
                 passive_transition_until=float("inf"))
    if change == "claim":
        context.reward_claim_receipt = receipt
    if change == "start":
        context.start_receipt = receipt
    views = [urgent(i, "healthy" if change=="loads" and i>=3 else
                    "changed" if change=="changed" and i==12 else "absent") for i in range(1,13)]
    calls = [0]
    def current():
        return views[calls[0]][1]
    def refresh():
        calls[0] += 1
        if change == "input":
            views[0][1]._mark_input_dispatched()
    a = NS(_commission_context=context, _require_frame_observation_oracle=current,
           _live_oracle=current(), commission_rows=lambda:current().commission_rows())
    s = NS(open=lambda:a, refresh_frame=refresh)
    if change == "loads":
        assert len(SessionTasksPorts.commission_rows(s)) == 1 and calls[0] == 3
    elif change == "persistent":
        with pytest.raises(SemanticCommissionStatusDeferred) as caught:
            SessionTasksPorts.commission_rows(s)
        assert caught.value.generations == (21,22)
    else:
        with pytest.raises(SemanticCommissionStatusMissing):
            SessionTasksPorts.commission_rows(s)
    assert not any(b.taps or b.swipes for b,_ in views)


def evidence():
    tags = ["reward/commission/finish", "reward/award-info/close", "reward/commission/go",
            "commission/page/back", "reward/commission/go", "commission/nav/daily", "commission/nav/urgent"]
    actions = [dict(semantic_id=t, generation=g) for t,g in zip(tags,(1,2,3,4,6,7,12))]
    actions[0]["capability_id"] = "commission.reward"
    row = dict(command="commission", selected_task="Commission", runtime_bound=True, actions=actions,
               native_taps=[dict(returned=True) for _ in tags], action_units={"commission.reward":1},
               fault_frame=dict(leased=True, same_identity=True, truncated=False, generation=15,
                                pages=["commission"], uncertain=False, units=1, dispatches=10),
               commission_scrolls=[dict(start=8,end=11,count=3)],
               commission_gap=dict(generations=[14,15],tab=12,reward=dict(before_finished_count=2,
                   after_finished_count=0, generation=5, claim_generation=1, close_semantic_ids=[tags[1]])),
               terminal=True, task_outcome=dict(task="commission",outcome="navigation-pending"),
               native_error=dict(type="SemanticCommissionStatusDeferred"))
    row["return"] = None
    return row


def test_replay_requires_the_claim_counter_and_all_gestures():
    row = evidence()
    assert verified_commission_gap(row) and _decision(row) == "navigation-pending"
    for field in ("commission_scrolls", "commission_gap", "action_units", "actions", "native_taps"):
        other = deepcopy(row)
        other.pop(field)
        assert _decision(other) == "mismatch"
    for field, value in (("after_finished_count",1), ("claim_generation",2), ("close_semantic_ids",[])):
        other = deepcopy(row)
        other["commission_gap"]["reward"][field] = value
        assert _decision(other) == "mismatch"


def test_verified_row_gap_is_counted_only_for_commission(case):
    c = case
    c.config.task.command = "Commission"
    c.session.last_task_error = dict(type="SemanticCommissionStatusDeferred")
    c.session.last_task_outcome = dict(task="commission", outcome="navigation-pending")
    for attempt in (1, 2):
        assert c.policy.finish(c.app, c.session, evidence()) is None
        assert c.policy.missing == {"Commission":attempt}
        assert not c.app.stop_event.is_set()
    invalid = evidence()
    invalid["commission_scrolls"] = []
    c.policy.finish(c.app, c.session, invalid)
    assert "Commission" not in c.policy.missing and not c.app.stop_event.is_set()


def test_no_claim_after_clean_urgent_navigation_uses_the_existing_task_boundary(run_case):
    from alas_headless.adapter.task_lifecycle import semantic_task_scope, TaskCapabilityUnavailable
    c = run_case
    c.config.task.command = "Commission"
    c.record = dict(selected_task="Commission", command="commission", runtime_bound=True,
                    actions=[dict(semantic_id="commission/nav/urgent", generation=8)],
                    native_taps=[dict(returned=True)], action_units={})
    c.backend = backend_for("bgEmergence$")
    with pytest.raises(TaskCapabilityUnavailable):
        with c.managed(), semantic_task_scope(c.session, "commission"):
            c.session.adapter.oracle._mark_input_dispatched()
            frame = c.session.refresh_frame()
            raise SemanticCommissionStatusDeferred(NS(semantic_id="commission/nav/urgent", generation=8),
                                                   (frame.generation-1, frame.generation), None)
    assert c.session.last_task_outcome["outcome"] == "navigation-pending"
    assert verified_commission_gap(c.record)


@pytest.mark.parametrize("case_name", ["retry", "pending", "off", "start", "scroll", "count", "unconfirmed"])
def test_settled_commission_is_not_claimed_again_on_repeated_row_error(run_case, case_name):
    from alas_headless.oracle.contracts import CommissionRewardProof
    from alas_headless.task_isolation import set_enabled
    from tests.test_managed_recovery import original_run

    c = run_case
    c.config.task.command = "Commission"
    c.backend = backend_for("bgEmergence$")
    c.generation = 24
    if case_name == "off":
        set_enabled(c.config.data, False)
    if case_name == "pending":
        c.journal.mkdir()
        (c.journal/"unknown.pending.json").write_text("{}")
    def body():
        # Replay the observed *kinds* of actions only. No game or live input.
        for _ in range(10):
            c.session.adapter.oracle._mark_input_dispatched()
        first = c.session.refresh_frame()
        last = c.session.refresh_frame()
        tab = NS(semantic_id="commission/nav/urgent", generation=12)
        proof = CommissionRewardProof(2, int(case_name == "count"), 1, ("reward/award-info/close",), 5)
        raise SemanticCommissionStatusDeferred(tab, (first.generation,last.generation), proof)

    c.app.commission = body
    for n in (1, 2, 3):
        row = evidence()
        c.record = {k:row[k] for k in ("selected_task","command","runtime_bound","actions","native_taps",
                                       "action_units","commission_scrolls")}
        if case_name == "scroll":
            c.record["commission_scrolls"][0]["count"] -= 1
        if case_name == "start":
            c.record["action_units"]["commission.start"] = 1
        if case_name == "unconfirmed":
            c.record["native_taps"][-1]["returned"] = False
        if case_name != "retry":
            from alas_headless.adapter.task_lifecycle import semantic_task_scope
            with pytest.raises(SemanticCommissionStatusDeferred), c.managed(), semantic_task_scope(c.session, "commission"):
                body()
            assert c.session.last_task_outcome["outcome"] == "raised"
            return
        with c.managed():
            c.record["return"] = original_run()(c.app, "commission")
        assert c.policy.finish(c.app, c.session, c.record) is None
        c.record.update(terminal=True, native_error=c.session.last_task_error, task_outcome=c.session.last_task_outcome)
        assert _decision(c.record) == "navigation-pending"
        assert not c.app.stop_event.is_set()
        if n < 3:
            assert c.policy.missing == {"Commission":n}
        else:
            assert c.record["failure_isolation"]["action"] == "suspended"
            assert c.policy.suspended == {"Commission"}
    assert c.config.task_delay.call_count == 3
    c.config.task_call.assert_not_called()
