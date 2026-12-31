"""The CN survey and its logger are separate, explicitly scoped actions."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from alas_headless.adapter.semantic.session_opsi_exchanges import SessionOpsiExchanges
from alas_headless.opsi_daily_limits import OpsiDailyLimits
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_ui,
)


TOP = "OverlayCamera/Overlay/UIMain/"
UNDER = "LevelCamera/Canvas/LevelOrigin/"
PANEL = "WorldInformationUI(Clone)/adapt/right_panel/"
ROW = PANEL + "main/viewport/content/task_tpl/base_panel/"
WINDOW = TOP + "Msgbox(Clone)/window/"
ITEM = WINDOW + "item_panel/scrollview/list/item/IconTpl/"
INV = "WorldInventoryUI(Clone)/adapt/item_scrollview/Viewport/item_grid/"
USAGE = TOP + "item_usage_panel/window/"


def rect(x, y):
    return dict(left=x-14, top=y-14, right=x+14, bottom=y+14)


def arrange(buttons, texts, images, generation):
    backend = FakeBackend(buttons)
    backend.snapshot["generation"] = backend.buttons["generation"] = generation
    backend.ui = make_ui(texts, images=images, generation=generation)
    return backend, make_oracle(backend)


def graphic(path, sprite, x, y):
    image = make_image(path, sprite, rect(x, y))
    image["raycast_target"] = True
    return image


def inventory(logger=False):
    buttons = [make_button("back_btn", TOP + "WorldInventoryUI(Clone)/adapt/blur_panel/adapt/top/back_btn",
                           68, 50, raycast_top=None)]
    texts, images = [], []
    for item_id, name, sprite, amount, x in (
        ("101", "特别兑换凭证", "Wdashijiezhaungbeibi", "714", 250),
        ("2100003", "塞壬坐标记录仪", "Wsairenluopanputong", "1", 600),
    ):
        if item_id == "2100003" and not logger:
            continue
        path = TOP + INV + item_id
        buttons.append(make_button(item_id, path, x, 300, raycast_top=None))
        texts.extend([make_text(name, path + "/bg/name"), make_text(amount, path + "/bg/icon_bg/count")])
        images.append(make_image(path + "/bg/icon_bg/icon", sprite))
    return arrange(buttons, texts, images, 10)


def survey_row():
    row = TOP + ROW
    path = row + "btn_get"
    buttons = [make_button("close_btn", TOP + PANEL + "title/close_btn", 100, 60, raycast_top=None),
               make_button("btn_get", path, 1060, 220, rect(1060, 220), raycast_top=None)]
    texts = [make_text("任务总汇", TOP + PANEL + "title/task_all"),
             make_text("海域探索·III", row + "base_show/title/Text", rect(610, 215)),
             make_text("提交特别兑换凭证兑换海域坐标记录仪。", row + "base_show/desc", rect(610, 230)),
             make_text("领取", path + "/Text", rect(1060, 220))]
    images = [graphic(path, "btn_big_blue", 1060, 220), make_image(row + "type", "type_special", rect(480, 220))]
    reward = row + "base_show/award/IconTpl(Clone)/icon_bg/"
    for x, sprite, count in ((920, "100000", "20"), (985, "Wsairenluopanputong", "1")):
        images.append(make_image(reward + "icon", sprite, rect(x, 220)))
        texts.append(make_text(count, reward + "count", rect(x, 226)))
    return arrange(buttons, texts, images, 20)


def survey_prompt():
    buttons = [make_button("btn_get", UNDER + ROW + "btn_get"),
               make_button("item", ITEM.removesuffix("/IconTpl/"))]
    texts = [make_text("海域探索·III", UNDER + ROW + "base_show/title/Text"),
             make_text("提交特别兑换凭证兑换海域坐标记录仪。", UNDER + ROW + "base_show/desc"),
             make_text("是否提交以下物品?", WINDOW + "item_panel/Text"),
             make_text("特别兑换凭证", ITEM + "name"), make_text("50", ITEM + "icon_bg/count")]
    images = [make_image(ITEM + "icon_bg/icon", "Wdashijiezhaungbeibi")]
    for idx, x, caption, sprite in ((1, 790, "确 定", "btn_big_blue"), (2, 490, "取 消", "btn_big_grey")):
        name = f"custom_button_{idx}(Clone)"
        path = WINDOW + "button_container/" + name
        buttons.append(make_button(name, path, x, 515, rect(x, 515)))
        texts.append(make_text(caption, path + "/pic"))
        images.append(graphic(path, sprite, x, 515))
    return arrange(buttons, texts, images, 30)


def offer():
    before = inventory()[1].operation_siren_survey_inventory()
    b, o = survey_row()
    assert not o.operation_siren_mission_finish_available()
    with pytest.raises(SemanticGateClosed):
        o.click_operation_siren_mission_finish()
    assert not b.taps
    return before, o.click_operation_siren_survey_offer(before)


@pytest.mark.parametrize("case", ["valid", "price", "currency", "title", "pid", "stale", "covered",
                                  "owner", "label", "duplicate", "truncated", "insufficient"])
def test_only_confirm_exact_survey_submission(case):
    before, selected = offer()
    b, o = survey_prompt()
    labels, images = b.ui["texts"], b.ui["images"]
    if case == "price":
        labels[4]["text"] = "500"
    elif case == "currency":
        images[0]["sprite"] = "jingtidianchi"
    elif case == "title":
        labels[0]["text"] = "海域探索·I"
    elif case == "pid":
        before = replace(before, pid=1235)
    elif case == "stale":
        selected = replace(selected, generation=30)
    elif case == "covered":
        b.buttons["buttons"][2]["raycast_top"] = False
    elif case == "owner":
        b.buttons["buttons"][0]["active_in_hierarchy"] = False
    elif case == "label":
        labels[5]["text"] = "取消"
    elif case == "duplicate":
        b.ui = make_ui(labels + [dict(labels[4])], images=images, generation=30)
    elif case == "truncated":
        labels[3]["flags"] |= 0x10
    elif case == "insufficient":
        before = replace(before, tickets=49)
    if case == "valid":
        labels.reverse()
        b.buttons["buttons"].reverse()
        assert o.click_operation_siren_survey_confirm(before, selected).generation == 30
        assert b.taps == [(790, 515)]
    else:
        with pytest.raises(SemanticGateClosed):
            o.click_operation_siren_survey_confirm(before, selected)
        assert not b.taps


@pytest.mark.parametrize("case", ["amount", "caption", "preview", "overlap", "wrong-tier"])
def test_exchange_is_never_a_free_reward_or_a_blind_row_click(case):
    b, o = survey_row()
    if case == "amount":
        b.ui["texts"][-1]["text"] = "2"
    if case == "caption":
        b.ui["texts"][2]["text"] = "未知"
    if case == "preview":
        b.ui["images"][-1]["sprite"] = "Wsairenluopanjihuo4"
    if case == "overlap":
        b.buttons["buttons"].append(make_button("other", TOP + "other", 1060, 220))
        b.buttons["button_count"] += 1
    if case == "wrong-tier":
        b.ui["texts"][1]["text"] = "海域探索·II"
    with pytest.raises(SemanticGateClosed):
        o.click_operation_siren_survey_offer(inventory()[1].operation_siren_survey_inventory())
    assert not o.operation_siren_mission_finish_available()
    assert not b.taps


def logger_detail():
    card = UNDER + INV + "2100003"
    path = USAGE + "actions/use_button"
    buttons = [make_button("back_btn", UNDER + "WorldInventoryUI(Clone)/adapt/blur_panel/adapt/top/back_btn",
                           68, 50, raycast_top=None),
               make_button("2100003", card, 600, 300, raycast_top=None),
               make_button("use_button", path, 640, 510, rect(640, 510), raycast_top=None),
               make_button("bg", TOP + "item_usage_panel/bg", raycast_top=None)]
    texts = [make_text("1", card + "/bg/icon_bg/count"),
             make_text("1", USAGE + "item/left/IconTpl/icon_bg/count"),
             make_text("塞壬坐标记录仪", USAGE + "item/display_panel/name_container/name/Text"),
             make_text("1", path + "/text"), make_text("使用   个", path + "/pic")]
    images = [make_image(card + "/bg/icon_bg/icon", "Wsairenluopanputong"),
              make_image(USAGE + "item/left/IconTpl/icon_bg/icon", "Wsairenluopanputong"),
              graphic(path, "btn_big_blue", 640, 510)]
    return arrange(buttons, texts, images, 20)


@pytest.mark.parametrize("case", ["valid", "sprite", "source", "covered", "quantity", "second", "hidden"])
def test_logger_requires_one_unopened_item_and_fresh_detail(case):
    initial, source = inventory(logger=True)
    card = source.click_operation_siren_abyssal_logger_card()
    assert len(initial.taps) == 1
    b, o = logger_detail()
    if case == "sprite":
        b.ui["images"][1]["sprite"] = "Wsairenluopanjihuo4"
    if case == "source":
        b.ui["texts"][0]["text"] = "3"
    if case == "covered":
        b.buttons["buttons"][2]["raycast_top"] = False
    if case == "quantity":
        b.ui["texts"][3]["text"] = "10"
    if case == "hidden":
        b.buttons["buttons"][1]["active_in_hierarchy"] = False
    if case == "second":
        card = replace(card, generation=20)
    if case == "valid":
        assert o.click_operation_siren_abyssal_logger_use(card, pid=1234).generation == 20
        assert b.taps == [(640, 510)]
    else:
        with pytest.raises(SemanticGateClosed):
            o.click_operation_siren_abyssal_logger_use(card, pid=1234)
        assert not b.taps


def session_for(monkeypatch, command, *, purchases=0, coordinates=0):
    session = SessionOpsiExchanges()
    session.package = "com.bilibili.azurlane"
    session.record = {"command": command}
    session.opsi_current_record = lambda: session.record
    session.opsi_limits = OpsiDailyLimits(1, 2, 90, 2, ("opsi_daily",), 1, 1)
    session.refresh_frame = Mock()
    monkeypatch.setattr("alas_headless.adapter.semantic.session_opsi_exchanges.current_semantic_task",
                        lambda: command)
    adapter = AlasSemanticAdapter(inventory()[1], package_gate=lambda: None,
                                  shop_purchase_budget=purchases,
                                  operation_siren_coordinate_checkout_budget=coordinates)
    adapter._fresh_input_oracle = adapter._require_frame_observation_oracle = lambda: session.frame
    session.open = lambda: adapter
    session.action_ledger = adapter._action_ledger
    return session


def test_en_survey_probe_only_accepts_empty_finish_rows(monkeypatch):
    session = session_for(monkeypatch, "opsi_daily", purchases=1)
    session.package = "com.YoStarEN.AzurLane"
    session.frame = Mock()
    session.frame.fingerprint.package = session.package
    session.frame._operation_siren_mission_list_state.return_value = (None, None, None, (), ())
    assert session.operation_siren_survey_available() is False
    session.frame._operation_siren_mission_list_state.return_value = (None, None, None, (), (object(),))
    with pytest.raises(AlasSemanticActionDeferred):
        session.operation_siren_survey_available()
    session.frame.click_operation_siren_survey_offer.assert_not_called()


@pytest.mark.parametrize("case", [
    "supply", "description", "title", "currency", "wrong_reward", "double", "mixed", "truncated",
])
def test_en_supply_exchange_is_neither_a_logger_survey_nor_a_free_claim(monkeypatch, case):
    session = session_for(monkeypatch, "opsi_daily", purchases=1)
    session.package = "com.YoStarEN.AzurLane"
    b, o = survey_row()
    o.fingerprint = replace(o.fingerprint, package=session.package)
    for part in (b.snapshot, b.buttons, b.ui):
        part["package"] = session.package
    texts, images = b.ui["texts"], b.ui["images"]
    for t, value in zip(texts, (
        "Missions", "Supply Exchange II", "Exchange Operation Supply Coins for valuable supplies.",
        "Collect", "10", "3",
    )):
        t["text"] = value
    images[1]["sprite"] = "type_build"
    images[-1]["sprite"] = "Wshengminghuifu3"
    texts.append(make_text("Operation Info", TOP + "WorldInformationUI(Clone)/adapt/left_panel/title/Text"))
    images.append(make_image(TOP + PANEL + "title/task_all/selected_line"))
    if case == "description":
        texts[2]["text"] = "Exchange Special Exchange Tickets."
    if case == "title":
        texts[1]["text"] = "Supply Exchange III"
    if case == "currency":
        texts[4]["text"] = "20"
    if case == "wrong_reward":
        images[3]["sprite"] = "Wsairenluopanputong"
    if case == "double":
        texts.append(texts[1].copy())
    if case == "truncated":
        texts[1]["flags"] |= 0x10
    b.ui.update(text_count=len(texts), image_count=len(images))
    session.frame = o
    assert not o.operation_siren_mission_finish_available()
    with pytest.raises(SemanticGateClosed, match="row is absent"):
        o.click_operation_siren_mission_finish()
    if case == "mixed":
        b.ui["generation"] += 1
    if case == "supply":
        assert session.operation_siren_survey_available() is False
        assert session.record["opsi_non_survey"]["submitted"] is False
    else:
        with pytest.raises(AlasSemanticActionDeferred):
            session.operation_siren_survey_available()
    assert not b.taps


def test_survey_authority_ends_after_one_confirmation(monkeypatch):
    session = session_for(monkeypatch, "opsi_daily", purchases=1)
    _, session.frame = inventory()
    before = session.operation_siren_survey_inventory()
    b, session.frame = survey_row()
    selected = session.click_operation_siren_survey_offer(before)
    with pytest.raises(AlasSemanticActionDeferred):
        session.click_operation_siren_survey_offer(before)
    assert len(b.taps) == 1
    b, session.frame = survey_prompt()
    assert session.operation_siren_survey_prompt_visible(before, selected)
    confirmed = session.click_operation_siren_survey_confirm(before, selected)
    assert confirmed.capability_id == "shop.purchase"
    assert not session.action_ledger.allowed("shop.purchase")
    with pytest.raises(AlasSemanticActionDeferred):
        session.click_operation_siren_survey_confirm(before, selected)
    assert len(b.taps) == 1
    pending, = session.record["opsi_purchases"]
    assert not pending["verified"]
    session.operation_siren_survey_inventory = lambda: replace(before, generation=40, tickets=664)
    with pytest.raises(SemanticGateClosed, match="reconcile"):
        session.verify_operation_siren_survey(before, confirmed)
    assert not pending["verified"]
    session.operation_siren_survey_inventory = lambda: replace(before, generation=40, tickets=664, loggers=1)
    session.verify_operation_siren_survey(before, confirmed)
    assert pending["verified"]


@pytest.mark.parametrize("drift", ["unfunded", "wrong-command", "unselected", "other-client", "no-survey"])
def test_survey_cannot_use_an_unrelated_task_grant(monkeypatch, drift):
    task = "opsi_shop" if drift == "wrong-command" else "opsi_daily"
    session = session_for(monkeypatch, task, purchases=int(drift != "unfunded"))
    if drift == "unselected":
        session.record["command"] = "research"
    elif drift == "other-client":
        session.package = "com.YoStarEN.AzurLane"
    elif drift == "no-survey":
        session.opsi_limits = replace(session.opsi_limits, daily_purchases=("opsi_shop",))
    b, session.frame = survey_row()
    with pytest.raises(AlasSemanticActionDeferred):
        session.click_operation_siren_survey_offer(inventory()[1].operation_siren_survey_inventory())
    assert not b.taps


def test_logger_activation_does_not_spend_the_coordinate_it_created(monkeypatch):
    session = session_for(monkeypatch, "opsi_abyssal", coordinates=2)
    selected, session.frame = inventory(True)
    card = session.click_operation_siren_abyssal_logger_card()
    assert len(selected.taps) == 1
    detail, session.frame = logger_detail()
    receipt = session.click_operation_siren_abyssal_logger_use(card)
    assert receipt.capability_id == "operation_siren.coordinate_checkout"
    with pytest.raises(AlasSemanticActionDeferred):
        session.click_operation_siren_abyssal_logger_use(card)
    with pytest.raises(SemanticGateClosed):
        session.click_operation_siren_abyssal_coordinate(142, "东北航道B", 4)
    assert len(detail.taps) == 1
    assert session.action_ledger.remaining(receipt.capability_id) == 1


@pytest.mark.parametrize("change", ["ok", "prior", "quantity", "wrong-type", "removed", "duplicate"])
def test_abyssal_logger_separates_retained_tuning_samples_from_coordinates(monkeypatch, change):
    from types import SimpleNamespace
    session = session_for(monkeypatch, "opsi_abyssal", coordinates=2)
    selected, session.frame = inventory(True)
    sample = SimpleNamespace(item_type="SAMPLE_QUALITY_OFFENSE", item_id=304, count=3)
    coord = SimpleNamespace(item_type="ABYSSAL", item_id=110142, count=1)
    before = session.frame.operation_siren_survey_inventory()
    items = [sample, coord] if change == "prior" else [sample]
    session.frame.operation_siren_storage_state = lambda: SimpleNamespace(items=items)
    card = session.click_operation_siren_abyssal_logger_card()
    if change == "prior":
        assert card is None and not selected.taps and "opsi_logger" not in session.record
        return
    assert len(selected.taps) == 1
    _, session.frame = logger_detail()
    receipt = session.click_operation_siren_abyssal_logger_use(card)
    pending = session.record["opsi_logger"]
    pending["reward_generation"] = receipt.generation + 1
    session.frame.operation_siren_survey_inventory = lambda: replace(before, generation=receipt.generation + 2, loggers=0)
    items = [coord, sample]
    if change == "quantity":
        sample.count = 2
    elif change == "wrong-type":
        sample.item_type = "OBSCURE"
    elif change == "removed":
        items.remove(sample)
    elif change == "duplicate":
        items.append(coord)
    session.frame.operation_siren_storage_state = lambda: SimpleNamespace(items=items)
    if change == "ok":
        session.verify_operation_siren_logger()
        assert pending["verified"] and pending["coordinate"] == 110142
    else:
        with pytest.raises(SemanticGateClosed):
            session.verify_operation_siren_logger()
        assert not pending["verified"]
    assert session.action_ledger.remaining(receipt.capability_id) == 1


@pytest.mark.parametrize("kind", ["obscure", "abyssal"])
@pytest.mark.parametrize("case", ["ok", "reverse", "title", "number", "type", "wrong-icon", "duplicate",
                                  "count", "hazard", "hidden", "action", "grant", "disabled", "cross-task",
                                  "prior-pid", "prior-card", "stale", "no-card"])
def test_coordinate_checkout_is_tied_to_both_card_and_dialog(monkeypatch, kind, case):
    is_obscure = kind == "obscure"
    number = "100142" if is_obscure else "110142"
    sprite = ("Wluopanjihuo" if is_obscure else "Wsairenluopanjihuo") + "4"
    label = "海域坐标:" if is_obscure else "塞壬坐标:"
    command = "opsi_" + kind
    session = session_for(monkeypatch, command, coordinates=int(case != "grant"))
    session.opsi_limits = replace(session.opsi_limits, obscure_cycles=1)
    if case != "no-card":
        session.record["opsi_card"] = dict(item_id=int(number) + int(case == "prior-card"),
                                            pid=9 if case == "prior-pid" else 1234,
                                            generation=30 if case == "stale" else 29)
    if case == "disabled":
        session.opsi_limits = replace(session.opsi_limits, obscure_cycles=0, abyssal_cycles=0, abyssal_loggers=0)
    if case == "cross-task":
        session.record["command"] = "opsi_abyssal" if is_obscure else "opsi_obscure"
    source = UNDER + INV + number
    if case == "number":
        source = UNDER + INV + "100143"
    buttons = [make_button(number, source, raycast_top=None),
               make_button("btnBack", USAGE + "top/btnBack", raycast_top=None),
               make_button("see_button", USAGE + "actions/see_button", raycast_top=None)]
    if case == "hidden":
        buttons[0]["active_in_hierarchy"] = False
    if case == "type":
        label = "塞壬坐标:" if is_obscure else "海域坐标:"
    texts = [make_text("2" if case == "count" else "1", source + "/bg/icon_bg/count"),
             make_text("使用" if case == "action" else "查 看", USAGE + "actions/see_button/pic"),
             make_text(label + ("东北航道A" if case == "title" else "东北航道B"),
                       USAGE + "item/display_panel/name_container/name/Text"),
             make_text("侵蚀等级4", USAGE + "item/display_panel/desc/Text"),
             make_text("1", USAGE + "item/left/IconTpl/icon_bg/count")]
    images = [make_image(source + "/bg/icon_bg/icon", sprite),
              make_image(USAGE + "item/left/IconTpl/icon_bg/icon", "Wyangben2" if case == "wrong-icon" else sprite)]
    if case == "duplicate":
        images.append(dict(images[0]))
    if case == "reverse":
        for values in [buttons, texts, images]:
            values.reverse()
    backend, session.frame = arrange(buttons, texts, images, 30)
    checkout = (session.click_operation_siren_obscure_coordinate if is_obscure
                else session.click_operation_siren_abyssal_coordinate)
    if case in ("ok", "reverse"):
        receipt = checkout(142, "东北航道B", 4)
        assert receipt.capability_id == "operation_siren.coordinate_checkout"
        assert session.record["opsi_coordinate"]["item_id"] == int(number)
        with pytest.raises(AlasSemanticActionDeferred):
            checkout(142, "东北航道B", 4)
        assert len(backend.taps) == 1
    else:
        with pytest.raises((SemanticGateClosed, AlasSemanticActionDeferred)):
            checkout(142, "东北航道B", 5 if case == "hazard" else 4)
        assert not backend.taps
        assert "opsi_coordinate" not in session.record
