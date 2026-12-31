"""Keep the accepted zone entrance while original ALAS handles a full Dock."""
from types import SimpleNamespace as NS, ModuleType
from unittest.mock import Mock
import sys

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter import task_lifecycle
from alas_headless.adapter.semantic.opsi import OpsiAdapterPorts
from alas_headless.adapter.task_lifecycle import TaskCapabilityUnavailable, semantic_task_scope
from alas_headless.recovery_replay import _decision
from tests.test_managed_recovery import run_case
from tests.test_operator_console import instance
from tests.test_opsi_named_entrance_combat import enter_method
from tests.test_task_fault_boundary import task_body, record
from tests.test_task_isolation import case


@pytest.mark.parametrize("outcome", ["ok", "second-prompt", "failed", "never-ready"])
def test_native_globe_dock_recovery_never_reissues_zone_entry(outcome):
    enter, env = enter_method()
    env["Timer"].return_value.start.return_value.reached.return_value = False
    entry = NS(generation=12)
    queue = iter(["loading", "dock-full", "battle", "result",
                  "dock-full" if outcome == "second-prompt" else None])
    calls = []

    def step(receipt, zone, *, completed=False):
        assert receipt is entry and zone == "东北航道D"
        calls.append(completed)
        return outcome != "never-ready" and len(calls) >= 2

    def transfer(receipt, zone, *, previously_active):
        assert receipt is entry and zone == "东北航道D"
        return next(queue)

    sem = NS(open=lambda: NS(oracle=NS(operation_siren_globe_zone_locked=lambda: False)),
             click_operation_siren_globe_zone_enter=Mock(return_value=entry),
             operation_siren_zone_transfer_with_dock=transfer,
             operation_siren_zone_transfer=Mock(side_effect=AssertionError("used older contract")),
             operation_siren_zone_dock_step=step, operation_siren_map_visible=lambda: True)
    host = NS(get_zone_pinned_name=lambda: "SAFE", handle_retirement=Mock(side_effect=[False, outcome!="failed"]),
              device=NS(semantic_adapter=sem, sleep=Mock(), screenshot=Mock(),
                        stuck_record_clear=Mock(), stuck_record_add=Mock()))
    if outcome == "ok":
        enter(host, NS(cn="东北航道D"))
        assert calls == [False, False, True]
    else:
        with pytest.raises(RuntimeError, match="[Dd]ock"):
            enter(host, NS(cn="东北航道D"))
    assert host.handle_retirement.call_count == (1 if outcome == "never-ready" else 2)
    sem.click_operation_siren_globe_zone_enter.assert_called_once_with(expected_zone_name="东北航道D")


@pytest.mark.parametrize("change", ["ok", "owner", "other-task", "expired", "pid", "stale", "extra", "missing",
                                    "unchanged", "unseen", "retire", "partial"])
def test_dock_visit_requires_same_entrance_and_accounted_dispatches(monkeypatch, change):
    command = "opsi_meowfficer_farming"
    monkeypatch.setattr(task_lifecycle, "current_semantic_task", lambda: "main" if change == "other-task" else command)
    entry = NS(generation=100)
    c = OpsiAdapterPorts()
    c._zone_transfer = ("东北航道D", command, 1209, 7)
    c._zone_dock_prompt = (102, (), 0 if change == "expired" else float("inf"), "东北航道D")
    c._operation_siren_entry_receipt = object() if change == "owner" else entry
    c._zone_dock_choice = NS(generation=109, semantic_id="campaign/dock-full/"+(
        "organize" if change == "retire" else "enhance"))
    c._live_oracle = NS(input_dispatch_count=9 if change == "extra" else 8)
    c._package_gate = Mock()
    state = NS(snapshot={"pid": 1208 if change == "pid" else 1209}, generation=109 if change == "stale" else 110,
               buttons=[])
    if change == "missing":
        c._zone_dock_choice = None
    if change == "unchanged":
        state.buttons = [NS(active_in_hierarchy=True, path="OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window")]
    c._require_frame_observation_oracle = lambda: NS(
        read_state=lambda: state, enhancement_dock_visible=lambda: change not in ("unseen","retire"),
        retirement_selection_visible=lambda: change == "retire")
    if change in ("ok","retire"):
        assert c.operation_siren_zone_dock_step(entry, "东北航道D")
        c._live_oracle.input_dispatch_count = 15
        assert c.operation_siren_zone_dock_step(entry, "东北航道D", completed=True)
        assert c._zone_transfer[-1] == 15 and c._zone_dock_choice is None
    elif change in ("unchanged","unseen"):
        assert not c.operation_siren_zone_dock_step(entry, "东北航道D")
    else:
        with pytest.raises(SemanticGateClosed):
            c.operation_siren_zone_dock_step(entry, "东北航道D", completed=change == "partial")


@pytest.mark.parametrize("case_name", ["known", "copied-name", "other-task", "shared", "pending", "ap-spent"])
def test_only_the_native_explore_error_can_return_to_the_scheduler_on_proven_home(
        run_case, monkeypatch, case_name):
    c = run_case
    owner = ModuleType("module.os.globe_operation")
    exec("class OSExploreError(Exception): pass", vars(owner))
    monkeypatch.setitem(sys.modules, owner.__name__, owner)
    record(c, "Hard" if case_name == "other-task" else "OpsiMeowfficerFarming")
    row = c.record
    if case_name != "other-task":
        row["command"] = "opsi_meowfficer_farming"
    if case_name == "pending":
        c.journal.mkdir()
        (c.journal/"unknown.pending.json").write_text("{}")
    if case_name == "ap-spent":
        row["action_units"] = {"operation_siren.action_point_use": 1}
    error = type("OSExploreError", (Exception,), {}) if case_name == "copied-name" else owner.OSExploreError
    source = "module.config.config" if case_name == "shared" else "module.os.globe_operation"
    with pytest.raises(TaskCapabilityUnavailable if case_name=="known" else error), c.managed(), \
            semantic_task_scope(c.session,row["command"]):
        c.session.refresh_frame()
        task_body(error("unconfirmed zone"), source)()
    if case_name == "known":
        row.update(terminal=True, native_error=c.session.last_task_error, task_outcome=c.session.last_task_outcome)
        row["return"] = None
        c.policy.finish(c.app,c.session,row)
        assert _decision(row) == "defer-local" and not c.app.stop_event.is_set()
        assert row["recovery"]["boundary"]["origin"] == "native"
    else:
        assert row.get("recovery",{}).get("decision") != "defer-local"


@pytest.mark.parametrize("variant", [
    "enhance", "organize", "expand", "stale", "older-client", "stale-owner", "extra-input",
    "ambiguous", "title", "unknown", "changed-label", "moving", "covered", "not-idle", "missing",
])
def test_verified_dock_choice_is_bound_to_the_named_map_and_never_repeated(monkeypatch, variant):
    from alas_headless import AlasSemanticAdapter
    from tests.test_en_capacity import en_oracle
    from tests.semantic_support.oracle_cases import CampaignDockFullTestsSupport
    from tests.semantic_support.observer_fixtures import make_button

    command, zone = "opsi_meowfficer_farming", "东北航道D"
    monkeypatch.setattr(task_lifecycle, "current_semantic_task", lambda: command)
    b = CampaignDockFullTestsSupport._backend()
    labels = {"船坞已满，请先进行整理": "Please sort or expand your dock!",
              "整 理": "Sort", "拓 展": "Expand", "强 化": "Enhance"}
    for text in b.ui["texts"]:
        text["text"] = labels.get(text["text"], text["text"])
    controls = b.buttons["buttons"]
    controls[:] = [item for item in controls if "/Msgbox(Clone)/" in item["path"]]
    for item in controls:
        if item["name"] in ("content", "bg"):
            item["raycast_top"] = None
    top = "LevelCamera/Canvas/LevelOrigin/top/adapt/"
    for path in ("top_stage/back_button", "top_stage/resources/WorldResPanel(Clone)/res/stamina",
                 "right_stage/btn_list/auto_fight/off", "right_stage/btn_list/auto_switch/off"):
        controls.append(make_button(path.split("/")[-1], top+path, raycast_top=None))
    b.buttons["button_count"] = len(controls)
    for i, button in enumerate(controls):
        button["instance_id"] = -3000-i

    oracle = en_oracle(b)
    oracle.operation_siren_state = Mock(return_value=NS(zone_name="Northeast Passage D - Safe Zone"))
    monkeypatch.setattr("alas_headless.oracle.opsi_dock.en_zone_row", lambda title: {"cn": zone})
    adapter = AlasSemanticAdapter(oracle, lambda: None)
    adapter._frame_observation_oracle = lambda: oracle
    entry = NS(generation=8)
    adapter._zone_transfer = (zone, command, 1234, 0)
    adapter._operation_siren_entry_receipt = entry
    if variant == "older-client":
        with pytest.raises(SemanticGateClosed, match="托管 ALAS"):
            adapter.operation_siren_zone_transfer(entry, zone, previously_active=True)
        assert not b.taps
        return
    assert adapter.operation_siren_zone_transfer(
        entry, zone, previously_active=True, dock_recovery=True) == "dock-full"
    for block in (b.snapshot, b.buttons, b.ui):
        block["generation"] += int(variant != "stale")
    if variant == "stale-owner":
        controls[0]["instance_id"] -= 200
    if variant == "ambiguous":
        controls[0]["instance_id"] = controls[1]["instance_id"]
    if variant == "extra-input":
        oracle._mark_input_dispatched()
    if variant == "moving":
        controls[0]["adb_bounds"]["left"] += 1
    if variant == "title":
        monkeypatch.setattr("alas_headless.oracle.opsi_dock.en_zone_row", lambda title: {"cn": "西北航道B"})
    if variant == "unknown":
        controls.append(make_button("other", "OtherDialog/other"))
        b.buttons["button_count"] += 1
    if variant == "changed-label":
        next(t for t in b.ui["texts"] if t["text"] == "Enhance")["text"] = "Change"
    if variant == "covered":
        b.ui["image_truncated"] = True
    if variant == "not-idle":
        controls[-1].update(name="on", path=top+"right_stage/btn_list/auto_switch/on")
    if variant == "missing":
        controls.pop()
        b.buttons["button_count"] -= 1

    if variant in ("enhance", "organize"):
        assert adapter.click_campaign_dock_full_choice(variant).semantic_id.endswith("/"+variant)
        with pytest.raises(SemanticGateClosed):
            adapter.click_campaign_dock_full_choice(variant)
        assert len(b.taps) == 1
    else:
        with pytest.raises(SemanticGateClosed):
            adapter.click_campaign_dock_full_choice("expand" if variant == "expand" else "enhance")
        assert not b.taps
