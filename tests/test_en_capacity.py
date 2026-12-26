"""Washington policy and EN observations on the shared ALAS inventory ports."""
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless.adapter.en_capacity import recover_full_storage
from alas_headless.adapter.en_daily import daily_scope
from alas_headless.adapter.semantic.session_tasks import SessionTasksPorts
from alas_headless.oracle.en_inventory import EN, validate_retirement_batch
from alas_headless.oracle.errors import SemanticGateClosed
from alas_headless.oracle.retirement import RetirementOracle, RetirementSettingsState
from alas_headless.oracle.tactical import Bounds, TacticalOracle
from tests.semantic_support.oracle_cases import CampaignDockFullTestsSupport, make_oracle
from tests.test_tactical_completion_ack import backend as completion


def en_oracle(b):
    o = make_oracle(b)
    for frame in b.snapshot, b.buttons, b.ui:
        frame["package"] = EN
    o.fingerprint = replace(o.fingerprint, package=EN)
    return o


def test_full_dialog_only_on_matching_client():
    b = CampaignDockFullTestsSupport._backend()
    labels = {"船坞已满，请先进行整理": "Please sort or expand your dock!",
              "整 理": "Sort", "拓 展": "Expand", "强 化": "Enhance "}
    for t in b.ui["texts"]:
        t["text"] = labels.get(t["text"], t["text"])
    assert not make_oracle(b).campaign_dock_full_visible("D3")
    o = en_oracle(b)
    assert o.campaign_dock_full_visible("D3")
    with pytest.raises(SemanticGateClosed):
        o.click_campaign_dock_full_choice("D3", "expand")
    assert not b.taps
    o.click_campaign_dock_full_choice("D3", "organize")
    assert len(b.taps) == 1


def test_en_skill_level_ten_ack():
    b = completion()
    close = b.on_tap

    def close_en():
        close()
        b.buttons["package"] = EN

    b.on_tap = close_en
    b.ui["texts"][0]["text"] = ("Student has finished class! Her Test skill received "
                                "150 EXP.(Skill leveled up from lv. 9 to lv. 10!)")
    b.ui["texts"][1]["text"] = "Confirm"
    en_oracle(b).click_tactical_completion_ack()
    assert len(b.taps) == 1


@pytest.mark.parametrize("change", ["none", "stock", "quantity", "type", "skill", "ambiguous"])
def test_course_matches_owned_book_and_skill(change):
    root = "UICamera/Canvas/UIOrigin/NewNavalTacticsLessonPage(Clone)/"
    row = "items/scorll/content/item/"

    def part(path, **kw):
        return NS(path=root + path, bounds=Bounds(1, 1, 25, 25), truncated=False,
                  active_in_hierarchy=True, active_and_enabled=True, **kw)

    ui = NS(skipped_count=0, image_truncated=False,
            texts=[part("skill/info/name/Text/subText", text="Focus"),
                   part(row + "icon_bg/count", text="4")],
            images=[part(row + "selected"), part(row + "icon_bg/icon", sprite="16003")])
    prompt = 'Are you sure you want to spend 1 "T3 Offensive Skill Book" to train O\'Brien\'s Focus skill?'
    if change == "stock":
        ui.texts[1].text = "0"
    if change == "quantity":
        prompt = prompt.replace("spend 1", "spend 2")
    if change == "type":
        ui.images[1].sprite = "16013"
    if change == "skill":
        ui.texts[0].text = "Other"
    if change == "ambiguous":
        ui.images.append(ui.images[0])
    o = NS(fingerprint=NS(package=EN), _stable_msgbox_ui_state=lambda s: ui,
           _msgbox_prompt_parts=lambda s: (prompt, "Cancel", "Confirm"))
    assert TacticalOracle._tactical_course_prompt_matches(o, None) == (change == "none")


def test_daily_grants_require_matching_opt_in():
    profile = {"daily_tasks": ["Tactical"], "capacity_recovery": "full_only"}
    source = dict(General=dict(Retirement=dict(RetireMode="enhance"),
                               OneClickRetire=dict(KeepLimitBreak="keep_limit_break"),
                               Enhance=dict(ShipToEnhance="all", Filter=None, CheckPerCategory=5),
                               OldRetire=dict(N=True, R=True, SR=False, SSR=False)),
                  Tactical=dict(Scheduler=dict(Command="Tactical"),
                                Tactical=dict(RapidTrainingSlot="do_not_use"),
                                AddNewStudent=dict(Enable=True, Favorite=True, MinLevel=50),
                                ControlExpOverflow=dict(Enable=True)))
    grants = {"ALAS_SEMANTIC_RETIREMENT_BUDGET": "1"}
    assert daily_scope(profile, source, grants) == {"Tactical"}
    with pytest.raises(ValueError):
        daily_scope({"daily_tasks": ["Tactical"]}, source, grants)
    with pytest.raises(ValueError):
        daily_scope(profile, source, {"ALAS_SEMANTIC_STORAGE_DISASSEMBLE_BUDGET": "101"})
    source["Tactical"]["AddNewStudent"]["Favorite"] = False
    with pytest.raises(SemanticGateClosed):
        daily_scope(profile, source, grants)
    source["Tactical"]["AddNewStudent"]["Favorite"] = True
    source["General"]["OldRetire"]["SR"] = True
    with pytest.raises(SemanticGateClosed):
        daily_scope(profile, source, grants)


def test_en_quick_settings_preserve_unique_and_limit_break_copies():
    expected = RetirementSettingsState(generation=12, unique_ship_protection=True,
                                      priority=("N", "R", "EMPTY"), full_star_policy="keep_one",
                                      no_full_star_policy="keep_needed")
    o = NS(fingerprint=NS(package=EN), retirement_settings_state=lambda: expected)
    assert RetirementOracle.configure_retirement_settings(o, True) == (expected, ())
    with pytest.raises(SemanticGateClosed):
        RetirementOracle.configure_retirement_settings(o, False)


@pytest.mark.parametrize("change", ["none", "partial", "not_full", "level", "elite", "lock", "clipped"])
def test_en_retirement_confirmation(change):
    current = NS(capacity_used=989 if change == "not_full" else 990, capacity_total=990, selected_count=2)
    ui = NS(skipped_count=0, image_truncated=change == "clipped", snapshot={}, images=[])
    cards = [NS(level=1, rarity_frame=r, button=NS(path="card/" + r)) for r in ("1", "2")]
    if change == "partial":
        cards.pop()
    if change == "level":
        cards[1].level = 2
    if change == "elite":
        cards[1].rarity_frame = "3"
    if change == "lock":
        ui.images.append(NS(path="card/2/lock", name="Lock", sprite="lock",
                            active_in_hierarchy=True, active_and_enabled=True))
    o = NS(retirement_selection_state=lambda records: current,
           _retirement_cv_cards_from_records=lambda s, u: cards)
    if change == "none":
        validate_retirement_batch(o, None, ui, current, 2)
    else:
        with pytest.raises(SemanticGateClosed):
            validate_retirement_batch(o, None, ui, current, 2)


def test_native_en_uses_alas_selection_and_checks_identity():
    from alas_headless.adapter.en_restart import current_profile

    view = NS(capacity_used=850, capacity_total=990, selected_count=1)
    ui = NS(skipped_count=0, image_truncated=False, snapshot={}, images=[])
    ship = NS(level=2, rarity_frame="2", button=NS(path="card/2"))
    settings = RetirementSettingsState(generation=12, unique_ship_protection=True,
                                       priority=("R", "SR", "N"), full_star_policy="keep_none",
                                       no_full_star_policy="keep_none")
    oracle = NS(fingerprint=NS(package=EN), retirement_settings_state=lambda: settings,
                retirement_selection_state=lambda records: view,
                _retirement_cv_cards_from_records=lambda s, u: [ship])
    token = current_profile.set(NS(native_schedule=True))
    try:
        assert RetirementOracle.configure_retirement_settings(oracle, False) == (settings, ())
        validate_retirement_batch(oracle, None, ui, view, 1)
        with pytest.raises(SemanticGateClosed):
            validate_retirement_batch(oracle, None, ui, view, 2)
        ui.image_truncated = True
        with pytest.raises(SemanticGateClosed):
            validate_retirement_batch(oracle, None, ui, view, 1)
    finally:
        current_profile.reset(token)


def test_owned_storage_candidates(monkeypatch):
    def item(**kw):
        return NS(**dict(dict(selected=False, fully_visible=True, background_sprite="bg1",
                              upgrade_level=0, quantity=7), **kw))

    inv = NS(selected_count=0, items=(item(), item(quantity=101), item(background_sprite="bg2"),
                                     item(upgrade_level=1), item(fully_visible=False), item(selected=True)))
    s = NS(package=EN, storage_equipment_inventory=lambda: inv,
           open=lambda: NS(_action_ledger=NS(remaining=lambda key: 100)))
    with pytest.raises(SemanticGateClosed):
        SessionTasksPorts.storage_equipment_items(s)
    monkeypatch.setattr("alas_headless.adapter.task_lifecycle.current_semantic_task", lambda: "storage_capacity")
    assert [c.amount for c in SessionTasksPorts.storage_equipment_items(s)] == [7]
    monkeypatch.setattr("alas_headless.oracle.en_inventory.native_schedule", lambda: True)
    assert [c.amount for c in SessionTasksPorts.storage_equipment_items(s)] == [7, 101, 7, 7, 7, 7]


@pytest.mark.parametrize("change", ["none", "space", "selected", "no_receipt", "wrong_delta"])
def test_one_native_stack_only_if_full(change):
    s, storage = Mock(), Mock()
    if change == "space":
        assert recover_full_storage(storage, s, 360, 375) == 0
        assert not storage.mock_calls and not s.mock_calls
        return
    reader = s.open.return_value.oracle
    reader.storage_equipment_capacity.side_effect = [(375, 375), (375 if change == "wrong_delta" else 368, 375)]
    reader.storage_equipment_selected_count.return_value = int(change == "selected")
    s.storage_equipment_disassembly_receipts.side_effect = [(), () if change == "no_receipt" else (object(),)]
    s.storage_equipment_disassembly_pending.return_value = False
    storage._storage_disassemble_equipment_execute_once.return_value = 7
    if change == "none":
        assert recover_full_storage(storage, s, 375, 375) == 7
        storage._storage_disassemble_equipment_execute_once.assert_called_once_with(amount=1)
    else:
        with pytest.raises(SemanticGateClosed):
            recover_full_storage(storage, s, 375, 375)
        if change == "selected":
            storage._storage_disassemble_equipment_execute_once.assert_not_called()
