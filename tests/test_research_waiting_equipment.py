"""Recover the unmet part of a running equipment project without a new start."""
from types import MethodType, SimpleNamespace as State
from unittest.mock import Mock

import pytest

from alas_headless import ResearchProjectStatus
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from alas_headless.oracle.research import ResearchOracle
from tests.test_alas_config_branch_compatibility import method
from tests.test_research_series_identity import selected_adapter
from tests.test_research_storage_handoff import research_host
from tests.test_research_unknown_metadata import native_project_factory


def locked_detail():
    base = "UICamera/Canvas/UIMain/TechnologyUI(Clone)/main/base_page/selecte_panel/"
    root = base + "consume_panel/bg/task_panel/"
    detail = State(code="E-031-MI", series=9, is_running=True, can_start=False,
                   is_finished=False, can_queue=False)
    attrs = dict(active_in_hierarchy=True, active_and_enabled=True, bounds=object(), truncated=False)
    state = State(generation=12, buttons=[State(name="lock_join_btn", **attrs,
                  path=base + "technology_card/frame/btns/lock_join_btn")])
    ui = State(generation=12, image_truncated=False, texts=[
        State(path=root + "label/Text", text="研发完成条件", **attrs),
        State(path=root + "slider/Text", text="分解8件装备(0/8)", **attrs)])
    oracle = ResearchOracle()
    oracle.fingerprint = State(package="com.bilibili.azurlane")
    oracle.research_detail_state = lambda: detail
    oracle.read_state = lambda: state
    oracle.read_ui_state = lambda **kwargs: ui
    return oracle, state, ui, detail


@pytest.mark.parametrize("code,total,done", [
    ("E-031-MI", 8, 0), ("E-031-MI", 8, 7), ("E-315-MI", 15, 9),
])
def test_progress_is_an_exact_remaining_count(code, total, done):
    oracle, _, ui, detail = locked_detail()
    detail.code = code
    ui.texts[1].text = f"分解{total}件装备({done}/{total})"
    assert oracle.research_equipment_remaining(code, 9, total) == total - done


@pytest.mark.parametrize("queueable", [False, True])
def test_non_scrap_e_project_is_only_admitted_when_ready_to_queue(queueable):
    oracle, _, _, detail = locked_detail()
    detail.code, detail.series, detail.can_queue = "E-180-MI", 8, queueable
    assert oracle.research_equipment_remaining("E-180-MI", 8, 0) == (0 if queueable else None)


@pytest.mark.parametrize("change", [
    "wrong-series", "unexpected-goal", "other-owner", "ambiguous", "truncated", "partial",
    "stale", "conflict", "finished", "foreign", "startable", "not-running", "missing",
])
def test_unproven_details_never_request_storage(change):
    oracle, state, ui, detail = locked_detail()
    if change == "wrong-series":
        detail.series = 8
    elif change == "unexpected-goal":
        ui.texts[1].text = "分解8件装备(0/15)"
    elif change == "other-owner":
        ui.texts[1].path = "other/slider/Text"
    elif change == "ambiguous":
        ui.texts.append(ui.texts[1])
    elif change == "truncated":
        ui.texts[1].truncated = True
    elif change == "partial":
        ui.image_truncated = True
    elif change == "stale":
        ui.generation -= 1
    elif change == "conflict":
        state.buttons *= 2
    elif change == "finished":
        ui.texts[1].text = "分解8件装备(8/8)"
    elif change == "foreign":
        oracle.fingerprint.package = "com.YoStarEN.AzurLane"
    elif change == "startable":
        detail.can_start = True
    elif change == "not-running":
        detail.is_running = False
    elif change == "missing":
        state.buttons.clear()
    assert oracle.research_equipment_remaining("E-031-MI", 9, 8) is None


@pytest.mark.parametrize("status", [ResearchProjectStatus.WAITING, ResearchProjectStatus.RUNNING])
def test_inherited_stop_is_not_authorized_by_selecting_the_card(status):
    adapter, oracle = selected_adapter()
    card = oracle.research_project_values[1]
    card.status, card.code = status, "E-031-MI"
    adapter.click_research_project_code(card.code, position=1, series=9)
    adapter._frame_observation_oracle = lambda: oracle
    oracle.research_equipment_remaining = Mock(return_value=8)
    assert adapter.research_equipment_remaining(card.code, 8, 8) is None
    assert adapter.research_equipment_remaining(card.code, 9, 8) == 8
    oracle.research_equipment_remaining.assert_called_once_with(card.code, 9, 8)
    with pytest.raises(AlasSemanticActionDeferred):
        adapter.click("RESEARCH_STOP")
    assert oracle.click_calls == ["research/project/2"]


@pytest.mark.parametrize("pending", [None, 0, 3, 8])
def test_native_resume_queues_only_after_returning_to_the_same_card(monkeypatch, pending):
    host, project, session = research_host(monkeypatch)
    session.research_projects.return_value = [
        State(code=project.name, series=9, status=ResearchProjectStatus.WAITING)]
    session.research_equipment_remaining.return_value = pending
    native = method("module/research/research.py", "RewardResearch", "research_project_start",
                    ResearchProject=native_project_factory(), page_research="research")
    host.research_project_start = MethodType(native, host)
    host.storage_disassemble_equipment = Mock()
    if pending is None:
        with pytest.raises(AlasSemanticActionDeferred):
            host.research_project_start(0)
        host.research_queue_add.assert_not_called()
    else:
        assert host.research_project_start(0) is True
        host.research_queue_add.assert_called_once_with()
    session.research_equipment_remaining.assert_called_once_with("E-031-MI", 9, 8)
    calls = session.start_research_project_code.call_args_list
    assert [c.kwargs["position"] for c in calls] == ([0, 1] if pending else [0])
    assert all(c.kwargs["resume_only"] for c in calls)
    if pending:
        host.storage_disassemble_equipment.assert_called_once_with(amount=pending)
    else:
        host.storage_disassemble_equipment.assert_not_called()


def test_native_waiting_e180_queues_without_dismantling(monkeypatch):
    host, _, session = research_host(monkeypatch)
    session.research_projects.return_value = [
        State(code="E-180-MI", series=8, status=ResearchProjectStatus.WAITING)]
    session.research_equipment_remaining.return_value = 0
    native = method("module/research/research.py", "RewardResearch", "research_project_start",
                    ResearchProject=native_project_factory(), page_research="research")
    host.storage_disassemble_equipment = Mock()
    assert native(host, 0)
    session.research_equipment_remaining.assert_called_once_with("E-180-MI", 8, 0)
    host.research_queue_add.assert_called_once_with()
    host.storage_disassemble_equipment.assert_not_called()
