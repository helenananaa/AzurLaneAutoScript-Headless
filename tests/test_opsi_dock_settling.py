"""The native return probe must wait for a newly opened, unselected full grid."""
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.frame import _canonical_sha256
from alas_headless.adapter.semantic.campaign import CampaignAdapterPorts
from alas_headless.oracle.en_dock import dock_shell, full_dock, opening_dock
from alas_headless.recovery_policy import SCHEMA, evaluate, task_boundary
from alas_headless.recovery_replay import _decision
from tests.semantic_support.observer_fixtures import FakeBackend, make_image, make_oracle
from tests.test_en_dock_identity import extra, grid

TOP = "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/"


def dock(generation=19, *, filtered=False, opening=False):
    state, ui = grid()
    state, ui = extra((state, ui), images=[make_image(TOP+"back/mask/Image", "back_btn")])
    first = next(b for b in state.buttons if b.name == "index_button")
    opener = replace(first, raw=dict(first.raw, instance_id=-500))
    back = replace(first, path=TOP+"back", name="back", raycast_top=not opening, raw=dict(first.raw, instance_id=-501))
    state = replace(state, generation=generation, buttons=(back, opener)+tuple(
        b for b in state.buttons if b.path != first.path))
    images = tuple(replace(i, sprite="shaixuan_off") if i.path == opener.path and not filtered else i
                   for i in ui.images)
    texts = tuple(replace(t,text="Dock capacity:") if t.path.endswith("capacity/label") else t for t in ui.texts)
    return state, replace(ui,generation=generation,images=images,texts=texts)


@pytest.mark.parametrize("kind", ["accepted", "filtered", "expired", "remount", "selected", "partial", "not-full"])
def test_active_dock_handoff_waits_for_an_actionable_unselected_list(kind):
    b = FakeBackend([])
    reader = make_oracle(b)
    a = NS(_live_oracle=NS(input_dispatch_count=5), _require_frame_observation_oracle=lambda:reader)
    receipt = NS(semantic_id="campaign/dock-full/enhance", generation=17)
    a._opsi_dock_transition = receipt, 5, float("inf"), None
    mounted, partial = dock(18, opening=True)
    reader.read_state, reader.read_ui_state = Mock(return_value=mounted), Mock(return_value=partial)
    assert opening_dock(reader, mounted, partial) == dock_shell(mounted)
    assert CampaignAdapterPorts._entering_opsi_dock(a, mounted)
    state, ui = dock(filtered=kind=="filtered")
    if kind == "remount":
        state = replace(state,buttons=(replace(state.buttons[0],raw={"instance_id":-388}),)+state.buttons[1:])
    if kind == "selected":
        ui = replace(ui,images=ui.images+(replace(ui.images[0],path=state.buttons[-1].path+"/content/selected"),))
    if kind == "partial":
        ui = replace(ui,image_truncated=True)
    if kind == "not-full":
        ui = replace(ui,texts=tuple(replace(t,text="988/990") if t.path.endswith("/capacity/Text") else t
                                  for t in ui.texts))
    if kind == "expired":
        a._opsi_dock_transition = receipt,5,0,dock_shell(mounted)
        state, ui = dock(opening=True)
    reader.read_state.return_value=state
    reader.read_ui_state.return_value=ui
    if kind in ("expired","remount"):
        with pytest.raises(SemanticGateClosed):
            CampaignAdapterPorts._entering_opsi_dock(a,state)
    elif kind in ("accepted","filtered"):
        assert full_dock(reader,state,ui) and not CampaignAdapterPorts._entering_opsi_dock(a,state)
        assert a._opsi_dock_transition is None
    else:
        assert not full_dock(reader,state,ui) and CampaignAdapterPorts._entering_opsi_dock(a,state)
    assert not b.taps


@pytest.mark.parametrize("variant", [
    "closes", "remount", "rename", "expired", "unrelated-input", "truncated", "duplicate", "new-scene",
])
def test_enhance_wait_survives_the_lingering_original_prompt(variant):
    from tests.semantic_support.oracle_cases import CampaignDockFullTestsSupport
    from tests.test_en_capacity import en_oracle

    b = CampaignDockFullTestsSupport._backend()
    labels = {"船坞已满，请先进行整理": "Please sort or expand your dock!",
              "整 理": "Sort", "拓 展": "Expand", "强 化": "Enhance"}
    for item in b.ui["texts"]:
        item["text"] = labels.get(item["text"], item["text"])
    choices = [v for v in b.buttons["buttons"] if v["name"] == "custom_button_1(Clone)"]
    for button, ident in zip(choices, (-53126, -53108, -53090)):
        button["instance_id"] = ident
    for block in b.snapshot, b.buttons, b.ui:
        block["generation"] = 913
    reader = en_oracle(b)
    receipt = reader.click_campaign_dock_full_choice("", "enhance")
    assert reader.input_dispatch_count == len(b.taps) == 1
    a = NS(_live_oracle=reader, _require_frame_observation_oracle=lambda: reader)
    a._opsi_dock_transition = receipt, 1, 0 if variant == "expired" else float("inf"), None
    for block in b.snapshot, b.buttons, b.ui:
        block["generation"] = 917
    if variant == "remount":
        choices[0]["instance_id"] -= 1
    if variant == "duplicate":
        choices[0]["instance_id"] = choices[1]["instance_id"]
    if variant == "rename":
        next(t for t in b.ui["texts"] if t["text"] == "Enhance")["text"] = "Another"
    if variant == "truncated":
        b.ui["image_truncated"] = True
    old = reader.read_state()
    waiting = CampaignAdapterPorts._entering_opsi_dock
    if variant == "unrelated-input":
        reader._mark_input_dispatched()
        assert not waiting(a, old) and a._opsi_dock_transition is None
    elif variant in ("closes", "new-scene"):
        assert waiting(a, old)
        opening, ui = dock(918, opening=True)
        if variant == "new-scene":
            opening = replace(opening, scene_handle=opening.scene_handle + 1)
        reader.read_state, reader.read_ui_state = Mock(return_value=opening), Mock(return_value=ui)
        if variant == "new-scene":
            with pytest.raises(SemanticGateClosed, match="scene"):
                waiting(a, opening)
        else:
            assert waiting(a, opening)
            ready, ui = dock(1194)
            reader.read_state.return_value, reader.read_ui_state.return_value = ready, ui
            assert not waiting(a, ready) and a._opsi_dock_transition is None
    else:
        with pytest.raises(SemanticGateClosed):
            waiting(a, old)
    assert len(b.taps) == 1


def test_two_healthy_new_frames_can_defer_without_repeating_or_claiming_a_ship():
    state, ui = dock()
    grid_key = full_dock(make_oracle(FakeBackend([])),state,ui)
    owner = _canonical_sha256({"mount":grid_key[:4]})
    fault = dict(leased=True, same_identity=True, truncated=False, units=0, dispatches=1,
                 generation=18, uncertain=False, pages=["dock"], dock_owner=owner)
    name, command = "OpsiMeowfficerFarming", "opsi_meowfficer_farming"
    row = dict(selected_task=name,command=command,actions=[dict(generation=17,semantic_id="campaign/dock-full/enhance")],
               native_taps=[dict(returned=True)],runtime_bound=True,fault_frame=fault, action_units={})
    samples = [dict(generation=g, pages=["dock"],page="dock", scene=state.scene_handle, identity=True,complete=True,
                    target="dock/back", actionable=True, blocked=False, dispatches=1, gaps=0,
                    dock=dict(owner=owner,grid=_canonical_sha256({"grid":grid_key}))) for g in (19,20)]
    case = dict(schema=SCHEMA, command=command, task=name, classified=True, units=0, generation=18, dispatches=1,
                handle_errors=True, stopping=False, pending=False, uncertain=False, probe_failed=False,
                cause="SemanticGateClosed", samples=samples,boundary=task_boundary(row,"oracle"), decision="defer-local")
    row.update(terminal=True,recovery=case,native_error=dict(type=case["cause"]),
               task_outcome=dict(task=command,outcome="recovery-deferred"),
               recovery_step=dict(action="defer",attempts=1,isolate=True,escalation="defer",distinct=1))
    row["return"] = None
    assert evaluate(case) == "defer-local" and _decision(row) == "defer-local"
    opening = dict(samples[0], dock=dict(owner=owner, opening=True), actionable=False, blocked=True)
    healthy = [dict(item, generation=item["generation"] + 1) for item in samples]
    assert evaluate(dict(case, samples=[opening, healthy[0]])) == "waiting"
    assert evaluate(dict(case, samples=[opening, *healthy])) == "defer-local"
    assert evaluate(dict(case, samples=[samples[0], dict(opening, generation=20), healthy[1]])) == "waiting"
    for changes in (dict(blocked=False), dict(actionable=True), dict(dock=dict(owner="a"*64, opening=True)),
                    dict(dock=dict(opening["dock"], grid="f"*64)), dict(page="home", pages=["home"])):
        assert evaluate(dict(case, samples=[dict(opening, **changes), *healthy])) == "unsafe-surface"
    for key, value in (("owner","1"*64), ("grid","f"*64)):
        bad = deepcopy(row)
        bad["recovery"]["samples"][1]["dock"][key]=value
        assert _decision(bad) == "mismatch"
    for key,value in (("actions",[dict(generation=17,semantic_id="campaign/dock-full/organize")]),
                      ("native_taps",[]),("action_units",{"enhancement.execute":1})):
        bad = deepcopy(row)
        bad[key]=value
        assert _decision(bad) == "mismatch"
