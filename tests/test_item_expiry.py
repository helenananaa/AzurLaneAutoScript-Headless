"""A time-limited coupon notice is an acknowledgement, never a shop action."""
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.item_expiry import installed_item_expiry
from alas_headless.adapter.semantic.session_dispatch import SessionDispatchPorts
from alas_headless.oracle.item_expiry import (
    BACK, BUTTON, ITEM, PANEL, ROOT, TARGET, TITLE, acknowledge_expiry, item_expiry_notice,
)
from tests.test_alas_config_branch_compatibility import method
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_buttons, make_image, make_oracle, make_text, make_ui,
)

HOME = "UICamera/Canvas/UIOrigin/NewMainMellowTheme(Clone)/frame/right/1/"
MESSAGE = "道具换装折扣券（世界巡游 冬日赠礼）将于12.30 24时后到期，请及时前往换装商店使用"
GET_MISSION = NS(name="GET_MISSION")
POPUP_CONFIRM = NS(name="POPUP_CONFIRM")


def home(covered):
    return [make_button(name, HOME + name, raycast_top=not covered)
            for name in ("battle", "formation")]


def sample():
    ack = dict(make_button("custom_button_1(Clone)", BUTTON, 654, 513), instance_id=-12)
    item = dict(make_button("item", ITEM, raycast_top=None), instance_id=-11)
    backend = FakeBackend([
        *home(True), ack, item, make_button("btnBack", BACK),
        make_button("bg", ROOT + "bg", raycast_top=None),
    ])
    backend.ui = make_ui([
        make_text(MESSAGE, PANEL + "Text"),
        make_text("换装折扣券（..", ITEM + "/IconTpl/name"),
        make_text("1", ITEM + "/IconTpl/icon_bg/count"),
        make_text("信息", TITLE + "title"),
        make_text("INFORMATION", TITLE + "title_en"),
        make_text("确 定", BUTTON + "/pic", bounds=ack["adb_bounds"]),
    ], images=[make_image(BUTTON, "btn_big_blue"), make_image(BACK, "close_btn"),
               make_image(ITEM + "/IconTpl/icon_bg/icon", "skin_180_blackfriday")])

    def after():
        backend.snapshot["generation"] = 11
        backend.buttons = make_buttons(home(False), generation=11)
        backend.ui = make_ui([], generation=11)

    backend.on_tap = after
    return backend, make_oracle(backend)


class Handler:
    _popup_offset = (12, 18)
    handle_popup_single = method("module/handler/info_handler.py", "InfoHandler", "handle_popup_single",
                                 GET_MISSION=GET_MISSION, POPUP_CONFIRM=POPUP_CONFIRM)


def handler(oracle):
    session = SessionDispatchPorts()
    adapter = NS(_live_oracle=oracle, _require_frame_observation_oracle=lambda: oracle,
                 _package_gate=lambda: None, _fresh_input_oracle=lambda: oracle)
    session.open = lambda: adapter
    actions = []
    owner = Handler()
    owner.device = NS(semantic_adapter=session, click=lambda asset: actions.append(session.click(asset)))
    owner.appear = lambda asset, **_: session.appear(asset)
    return owner, session, actions


def test_native_named_alias_is_scoped_and_acknowledges_exactly_one_notice():
    backend, oracle = sample()
    owner, session, actions = handler(oracle)
    previous = Handler.handle_popup_single
    with installed_item_expiry(Handler, lambda: session):
        assert owner.handle_popup_single("ITEM_EXPIRED")
        assert not owner.handle_popup_single("ITEM_EXPIRED")
        assert session._expiry_button is session._expiry_probe is None
        assert GET_MISSION.name == "GET_MISSION"
        with pytest.raises(SemanticGateClosed):
            session.click(NS(name="POPUP_CONFIRM_ITEM_EXPIRED"))
    assert Handler.handle_popup_single is previous
    assert [(a.semantic_id, a.path, a.generation) for a in actions] == [(TARGET, BUTTON, 10)]
    assert backend.taps == [(654, 513)]


@pytest.mark.parametrize("wrong", ["task", "device"])
def test_other_native_handlers_keep_their_original_probe(wrong):
    backend, oracle = sample()
    owner, session, actions = handler(oracle)
    called = []
    owner.appear = lambda asset, **kwargs: called.append((asset.name, kwargs))
    with installed_item_expiry(Handler, lambda: session if wrong == "task" else object()):
        assert not owner.handle_popup_single("CAMPAIGN_MAP" if wrong == "task" else "ITEM_EXPIRED")
    assert called == [("GET_MISSION", {"offset": Handler._popup_offset, "interval": 2})]
    assert not backend.taps and not actions and not hasattr(session, "_expiry_button")


@pytest.mark.parametrize("case", [
    "item", "price", "action", "invalid_date", "quantity", "sprite", "back",
    "owner", "extra_label", "button", "loading", "icon", "covered", "truncated",
    "stale", "different_control", "empty_id", "new_item", "changed_date", "geometry",
    "extra_choice", "home_clickable", "not_home", "different_pid", "replaced_title",
])
def test_expiry_rechecks_every_field_before_input(case):
    backend, oracle = sample()
    proof = item_expiry_notice(oracle)
    assert proof is not None
    ui, buttons = backend.ui, backend.buttons["buttons"]
    texts = ui["texts"]
    if case == "item":
        texts[1]["text"] = "其他道具"
    elif case == "price":
        texts[0]["text"] += "（消耗80钻石）"
    elif case == "action":
        texts[5]["text"] = "去使用"
    elif case == "invalid_date":
        texts[0]["text"] = MESSAGE.replace("12.30", "02.31")
    elif case == "quantity":
        texts[2]["text"] = "2"
    elif case == "sprite":
        ui["images"][2]["sprite"] = "gems"
    elif case == "back":
        buttons[4]["raycast_top"] = False
    elif case == "owner":
        texts[0]["path"] = "another/" + PANEL + "Text"
    elif case == "extra_label":
        texts.append(deepcopy(texts[0]))
        ui["text_count"] += 1
    elif case in ("button", "loading", "extra_choice"):
        button = deepcopy(buttons[2])
        if case == "loading":
            button = make_button("Loading(Clone)", "OverlayCamera/Overlay/UIOverlay/Loading(Clone)")
        if case == "extra_choice":
            button["path"] = BUTTON.replace("_1(", "_2(")
            button["name"] = "custom_button_2(Clone)"
        buttons.append(button)
        backend.buttons["button_count"] += 1
    elif case == "icon":
        ui["images"][0]["sprite"] = "btn_big_red"
    elif case == "covered":
        buttons[2]["raycast_top"] = False
    elif case == "truncated":
        ui["text_truncated"] = True
    elif case == "stale":
        ui["generation"] = 9
    elif case == "different_control":
        buttons[2]["instance_id"] -= 1
    elif case == "empty_id":
        buttons[2].pop("instance_id")
    elif case == "new_item":
        buttons[3]["instance_id"] = -13
    elif case == "changed_date":
        texts[0]["text"] = MESSAGE.replace("12.30", "12.29")
    elif case == "geometry":
        texts[5]["adb_bounds"] = make_text("wrong")["adb_bounds"]
    elif case == "home_clickable":
        buttons[0]["raycast_top"] = True
    elif case == "not_home":
        buttons[1]["path"] = "unknown"
    elif case == "different_pid":
        backend.snapshot["pid"] += 1
    elif case == "replaced_title":
        texts[3]["text"] = "购买"
    with pytest.raises(SemanticGateClosed):
        acknowledge_expiry(oracle, oracle, proof, next_frame=lambda: oracle)
    assert not backend.taps


@pytest.mark.parametrize("change", ["next", "same_name", "same_button", "date_only", "unreviewed", "covered"])
def test_stacked_coupons_return_to_native_before_second_action(change):
    backend, oracle = sample()
    owner, session, actions = handler(oracle)
    finish = backend.on_tap

    def next_coupon():
        for projection in (backend.snapshot, backend.ui, backend.buttons):
            projection["generation"] = 11
        if change != "same_button":
            backend.buttons["buttons"][2]["instance_id"] -= 6
        message = MESSAGE.replace("世界巡游 冬日赠礼", "归航献礼")
        if change == "date_only":
            message = MESSAGE.replace("12.30", "12.31")
        if change == "unreviewed":
            message = message.replace("归航献礼", "其他道具")
        if change == "covered":
            backend.buttons["buttons"][2]["raycast_top"] = False
        if change != "same_name":
            backend.ui["texts"][0]["text"] = message
        backend.on_tap = finish_next

    def finish_next():
        finish()
        for projection in (backend.snapshot, backend.ui, backend.buttons):
            projection["generation"] = 12

    backend.on_tap = next_coupon
    with installed_item_expiry(Handler, lambda: session):
        if change == "next":
            assert owner.handle_popup_single("ITEM_EXPIRED")
            assert len(actions) == len(backend.taps) == 1
            assert owner.handle_popup_single("ITEM_EXPIRED")
            assert [a.generation for a in actions] == [10, 11]
            assert len(backend.taps) == 2
        else:
            with pytest.raises(SemanticGateClosed):
                owner.handle_popup_single("ITEM_EXPIRED")
            assert len(backend.taps) == 1 and not actions


@pytest.mark.parametrize("case", ["valid", "wrong_tab", "covered", "split", "extra", "truncated"])
def test_expiry_can_reveal_verified_return_summary_without_pressing_back(case):
    from tests.test_login_return_info import BACK as MANUAL_BACK, SUMMARY

    backend, oracle = sample()
    owner, session, actions = handler(oracle)

    def reveal():
        controls = [make_button("back", MANUAL_BACK, raycast_top=case != "covered"),
                    make_button("0", SUMMARY if case != "wrong_tab" else SUMMARY.replace(
                        "RefluxSummaryUI", "OtherUI"), raycast_top=None)]
        if case == "extra":
            controls.append(make_button("foreign", "Elsewhere/foreign"))
        backend.snapshot["generation"] = 11
        backend.buttons = make_buttons(controls, generation=11)
        backend.ui = make_ui([], generation=12 if case == "split" else 11)
        backend.ui["image_truncated"] = case == "truncated"

    backend.on_tap = reveal
    with installed_item_expiry(Handler, lambda: session):
        if case == "valid":
            assert owner.handle_popup_single("ITEM_EXPIRED")
            assert [a.semantic_id for a in actions] == [TARGET]
        else:
            with pytest.raises(SemanticGateClosed):
                owner.handle_popup_single("ITEM_EXPIRED")
    assert backend.taps == [(654, 513)]


@pytest.mark.parametrize("failure", ["unchanged", "old_home", "intervening_input", "foreground"])
def test_no_replay_and_shared_name_restored_on_failure(failure):
    backend, oracle = sample()
    owner, session, actions = handler(oracle)

    def click(asset):
        if failure == "intervening_input":
            oracle._mark_input_dispatched()
        if failure == "foreground":
            backend.foreground = "other"
        if failure == "unchanged":
            backend.on_tap = None
        if failure == "old_home":
            backend.on_tap = lambda: setattr(backend, "buttons", make_buttons(home(False)))
        session.click(asset)

    owner.device.click = click
    with installed_item_expiry(Handler, lambda: session):
        with pytest.raises(SemanticGateClosed):
            owner.handle_popup_single("ITEM_EXPIRED")
        assert GET_MISSION.name == "GET_MISSION" and session._expiry_probe is None
        if failure == "unchanged":
            with pytest.raises(SemanticGateClosed, match="未重复提交"):
                owner.handle_popup_single("ITEM_EXPIRED")
    assert len(backend.taps) == int(failure in ("unchanged", "old_home"))
    assert not actions
