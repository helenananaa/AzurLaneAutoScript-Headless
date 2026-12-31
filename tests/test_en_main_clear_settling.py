"""The second fleet must stay empty before ALAS can choose the other one."""
from copy import deepcopy
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticSession, SemanticGateClosed
from alas_headless.adapter.runtime_handle import semantic_runtime_fingerprint_sha256
from tests.semantic_support.adapter_cases import AlasSemanticAdapterTestsSupport
from tests.semantic_support.adapter_fixtures import NamedButton
from tests.test_adapter_session_runtime_handle import FakeRuntimeHandle, REVISION
from tests.test_en_main_fleet_recovery import formation


def active_fleet(variant):
    board, original = formation()
    fp = original.fingerprint
    handle = FakeRuntimeHandle(semantic_runtime_fingerprint_sha256(
        package=fp.package, component=fp.component, driver_revision=REVISION, required_primary_abi="arm64-v8a"))
    handle.pid = fp.expected_pid
    handle.foreground_component = lambda: fp.component
    handle.validate_input_process = Mock()
    for index, button in enumerate(board.buttons["buttons"]):
        button["instance_id"] = -5000-index
    before_ui = deepcopy(board.ui)
    tick = 0
    after = []

    def request(line):
        nonlocal tick
        if line == "GET /v1/state\n":
            tick += 1
            ops = len(handle.taps)
            board.ui = deepcopy(before_ui)
            if ops:
                after.append(ops)
                age = after.count(ops)
                empty = age > 1 and variant != "unchanged"
                if variant == "rebound" and age > 2:
                    empty = False
                cleared = []
                if empty or ops > 1:
                    cleared.append("/fleet/2/")
                if ops > 1 and empty:
                    cleared.append("/sub/1/")
                for key in ("texts", "images"):
                    board.ui[key] = [part for part in board.ui[key] if not any(
                        row in part["path"] for row in cleared)]
                    board.ui[key[:-1]+"_count"] = len(board.ui[key])
                for value in board.ui["texts"]:
                    if "/fleet/1/bg/name" in value["path"] and variant == "other":
                        value["text"] = "Fleet 4"
                    if value["text"] == "2/2" and "/fleet/2/" in cleared:
                        value["text"] = "1/2"
                    if value["text"] == "1/1" and "/sub/1/" in cleared:
                        value["text"] = "0/1"
                if variant == "remount":
                    board.buttons["buttons"][2]["instance_id"] -= 1
                if variant == "truncated":
                    board.ui.update(image_truncated=True)
                if variant == "dispatch":
                    adapter.oracle._mark_input_dispatched()
            for block in (board.snapshot, board.buttons, board.ui):
                block["generation"] = 50+tick
        return board.request(line)

    handle.observer_request = request
    session = AlasSemanticSession(driver_revision=REVISION, runtime_handle=handle, package=fp.package,
                                  component=fp.component, required_primary_abi="arm64-v8a",
                                  campaign_fleet_mutation_budget=3)
    adapter = session.open()
    adapter.begin_campaign_pre_sortie("12-4")
    AlasSemanticAdapterTestsSupport.seed_owned_campaign_fleet_overlay(adapter)
    assert adapter.authorize_campaign_fleet_preparation(1, 2, 0)
    return session, handle, after


def test_main_native_double_clear_waits_for_empty_rows():
    session, handle, observed = active_fleet("settles")
    try:
        for i, name in enumerate(("FLEET_2_CLEAR", "SUBMARINE_CLEAR"), 1):
            receipt = session.click(NamedButton(name))
            assert receipt.capability_id == "campaign.fleet_mutation"
            assert len(handle.taps) == i and observed.count(i) >= 3
        assert not session.campaign_fleet_operator_in_use("fleet2")
        assert not session.campaign_fleet_operator_in_use("submarine")
        assert session.campaign_fleet_operator_selected_fleet("fleet1") == 1
    finally:
        session.close()


@pytest.mark.parametrize("variant", ["rebound", "unchanged", "other", "remount", "truncated", "dispatch"])
def test_no_second_click_when_ownership_or_effect_is_unverified(variant):
    session, handle, _ = active_fleet(variant)
    try:
        with pytest.raises(SemanticGateClosed):
            session.click(NamedButton("FLEET_2_CLEAR"))
        assert len(handle.taps) == 1
        context = session.open()._campaign_context
        assert [r.semantic_id for r in context.fleet_mutation_receipts] == [
            "campaign/fleet-preparation/fleet/2/clear"]
        assert context.sortie_receipt is None
    finally:
        session.close()


@pytest.mark.parametrize("variant", ["cleared", "unexpected", "wrong-order", "changed-stage"])
def test_preflight_denies_out_of_order_or_duplicate_clear_before_input(variant):
    session, handle, _ = active_fleet("settles")
    try:
        adapter = session.open()
        ctx = adapter._campaign_context
        if variant == "cleared":
            ctx.fleet_mutation_receipts.append(Mock(semantic_id=ctx.expected_fleet_mutations[0]))
        elif variant == "unexpected":
            ctx.fleet_mutation_receipts.extend(Mock(semantic_id=s) for s in ctx.expected_fleet_mutations[:2])
        elif variant == "changed-stage":
            from dataclasses import replace
            ctx.initial_fleet_state = replace(ctx.initial_fleet_state, stage_code="12-3")
        with pytest.raises(SemanticGateClosed):
            session.click(NamedButton("SUBMARINE_CLEAR" if variant == "wrong-order" else "FLEET_2_CLEAR"))
        assert not handle.taps
    finally:
        session.close()


def test_wrong_option_is_rejected_and_native_rollback_is_recorded_once(monkeypatch):
    from types import SimpleNamespace
    from alas_headless import AlasSemanticAdapter
    from alas_headless.adapter import task_lifecycle
    from tests.semantic_support.adapter_fixtures import FakeOracle

    oracle = FakeOracle()
    adapter = AlasSemanticAdapter(oracle, lambda: None, campaign_fleet_mutation_budget=3)
    oracle.campaign_preparation_value = SimpleNamespace(kind="fleet")
    adapter.begin_campaign_pre_sortie("12-4")
    AlasSemanticAdapterTestsSupport.seed_owned_campaign_fleet_overlay(adapter)
    adapter.authorize_campaign_fleet_preparation(1, 2, 0)
    for resource in ("FLEET_2_CLEAR", "SUBMARINE_CLEAR", "FLEET_2_CHOOSE"):
        adapter.click(NamedButton(resource))
    before = tuple(oracle.click_calls)
    with pytest.raises(SemanticGateClosed, match="preflight sequence"):
        adapter.click(NamedButton("FLEET_2_BAR_INDEX_3"))
    assert tuple(oracle.click_calls) == before
    monkeypatch.setattr(task_lifecycle, "current_semantic_task", lambda: "main")
    adapter._direct_action_sink = Mock()
    adapter.close_campaign_fleet_dropdown_for_rollback()
    adapter.close_campaign_fleet_dropdown_for_rollback()
    adapter._direct_action_sink.assert_called_once()
    name, receipt = adapter._direct_action_sink.call_args.args
    assert name == "main" and receipt.semantic_id == "campaign/fleet-preparation/option/1"
    assert oracle.campaign_fleets == {"fleet1": 1, "fleet2": 0, "submarine": 0}
    assert len(adapter._campaign_context.fleet_mutation_receipts) == 2
