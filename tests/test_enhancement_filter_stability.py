"""The official Dock reset needs just one menu and one confirmation."""
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.oracle.enhancement import EnhancementOracle
from tests.semantic_support.native_filter_model import NativeMultiSelect, ROOT
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_buttons, make_image, make_oracle, make_snapshot, make_text, make_ui,
)
from tests.test_enhancement_filter_reset import defaults
from tests.test_scheduler_decorated_receipt_recording import module, receipt


def test_lobby_reset_returns_directly_to_all_without_reopening():
    values = defaults()
    values["extraindex"] = {"3"}
    model = NativeMultiSelect(values)
    model.set_enhancement_dock_favourite = Mock(return_value=None)
    model.set_enhancement_dock_filter = lambda *a, **k: EnhancementOracle.set_enhancement_dock_filter(model, *a, **k)
    steps = EnhancementOracle.reset_enhancement_dock(model)
    assert [step.semantic_id for step in steps] == model.inputs == [
        "enhancement/dock/filter/open", "enhancement/dock/filter/extraindex/tpl", "enhancement/dock/filter/confirm"]
    assert model.selected == defaults() and not model.opened
    model.set_enhancement_dock_favourite.assert_called_once_with(False)


def test_unchanged_filter_never_receives_a_second_selection():
    model = NativeMultiSelect(defaults())
    click = model._click_exact_image

    def ignore(*args):
        result = click(*args)
        if result.semantic_id.endswith("/extraindex/3"):
            model.selected["extraindex"] = {"tpl"}
        return result
    model._click_exact_image = ignore
    with pytest.raises(SemanticGateClosed, match="input not repeated"):
        EnhancementOracle.set_enhancement_dock_filter(model, None)
    assert model.inputs == ["enhancement/dock/filter/open", "enhancement/dock/filter/extraindex/3"]


def frame(generation, x=284, *, confirm=False, case=""):
    path = ROOT + ("btns/ok" if confirm else "container/indexsort_extraindex/bg/tpl")
    bounds = dict(left=x-24, right=x+24, top=410, bottom=450)
    image = dict(make_image(path, "btn_big_blue" if confirm else "btn_index_grey", bounds), raycast_target=True)
    control = dict(make_button(path.split("/")[-1], path, x, 430, bounds=bounds, raycast_top=None), instance_id=-11)
    buttons = [control]
    if case == "remount":
        control["instance_id"] -= 1
    elif case == "covered":
        buttons += [make_button("another", ROOT+"another", x, 430)]
    elif case == "not-target":
        image["raycast_target"] = False
    elif case == "ambiguous":
        buttons += [dict(control)]
    elif case == "missing-button":
        buttons.clear()
    elif case == "intercepted":
        control["raycast_top"] = False
    elif case == "misaligned":
        image["adb_bounds"] = dict(bounds, right=x+20)
    b = FakeBackend([])
    b.snapshot = make_snapshot(generation)
    b.snapshot["snapshot_monotonic_ns"] = (10 if case == "frozen-clock" else generation) * 200_000_000
    b.buttons = make_buttons(buttons, generation)
    b.ui = make_ui([make_text("确 定" if confirm else "无限制", path+"/Image")], images=[image],
                   generation=generation+int(case == "split-publication"))
    return make_oracle(b)._retirement_records()


@pytest.mark.parametrize("confirm", [True, False])
@pytest.mark.parametrize("case", ["settled", "frozen", "backward", "remount", "covered", "not-target",
                                   "ambiguous", "intercepted", "misaligned", "input", "keeps-moving",
                                   "missing-button", "frozen-clock", "split-publication"])
def test_filter_requires_the_button_and_image_to_finish_moving(case, confirm):
    backend = FakeBackend([])
    r = make_oracle(backend)
    sequence = [frame(10, 460, confirm=confirm)]
    for gen in range(11, 41):
        generation = 10 if case == "frozen" else (8 if case == "backward" else gen)
        x = gen*12 if case == "keeps-moving" else 284
        sequence.append(frame(generation, x, confirm=confirm, case=case))
    r._retirement_records = Mock(side_effect=sequence)
    if case == "input":
        r._sleep = lambda _: r._mark_input_dispatched()

    def inspect():
        option = None if confirm else ("extraindex", "tpl", "无限制")
        return r._stable_dock_filter_control("enhancement/dock/filter/confirm", option)

    if case == "settled":
        state, _, _ = inspect()
        assert state.generation == 12
    else:
        with pytest.raises(SemanticGateClosed):
            inspect()
    assert not backend.taps


@pytest.mark.parametrize("fail", [False, True])
def test_input_receipts_survive_a_later_dock_transition_failure_without_duplication(fail):
    log = dict(actions=[], native_taps=[])
    oracle = NS()

    def click(tag):
        log["native_taps"].append({"returned": True})
        return replace(receipt(), semantic_id="enhancement/dock/filter/"+tag)

    def run():
        events = tuple(oracle._click_exact_image(tag) for tag in ("open", "extraindex/tpl", "confirm"))
        if fail:
            raise SemanticGateClosed("no return")
        return events

    oracle._click_exact_image = click
    oracle.reset_enhancement_dock = run
    module.record_direct_oracle_actions(oracle, lambda: log, [])
    if fail:
        with pytest.raises(SemanticGateClosed):
            oracle.reset_enhancement_dock()
    else:
        oracle.reset_enhancement_dock()
    assert [v["semantic_id"] for v in log["actions"]] == [
        "enhancement/dock/filter/" + t for t in ("open", "extraindex/tpl", "confirm")]
    assert len(log["native_taps"]) == 3
