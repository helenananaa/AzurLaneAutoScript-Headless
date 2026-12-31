from dataclasses import replace

import pytest

from alas_headless.semantic_oracle import SemanticGateClosed
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, set_enhancement_page,
)


def show_modal(backend, drift):
    set_enhancement_page(backend, 22, materials=((0, "Z21" if drift == "material" else "xiaolietuquan"),),
                         complete_card_images=True)
    ui = backend.ui
    buttons = backend.buttons["buttons"]
    for item in buttons + ui["images"] + ui["texts"] + ui["toggles"]:
        item["path"] = item["path"].replace("OverlayCamera/Overlay/UIMain/", "UICamera/Canvas/UIOrigin/")
    root = "OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/"
    warning = "临时角色离开港区时，突破/强化所消耗的物资、材料无法返还，是否确认强化?"
    ui["texts"].append(make_text(warning if drift != "other" else "其他确认", root + "msg_panel/content"))
    for i, label, sprite in ((1, "确 定", "btn_big_blue"), (2, "取 消", "btn_big_grey")):
        name = f"custom_button_{i}(Clone)"
        path = root + "button_container/" + name
        button = make_button(name, path, 790 if i == 1 else 490, 515, raycast_top=drift != "covered")
        buttons.append(button)
        ui["texts"].append(make_text(label, path + "/pic"))
        ui["images"].append(make_image(path, sprite, bounds=button["adb_bounds"]))
    if drift == "ambiguous":
        buttons.append(dict(buttons[-2]))
    if drift == "target":
        ui["texts"][0]["text"] = "other"
    backend.buttons["button_count"] = len(buttons)
    ui.update(image_count=len(ui["images"]), image_source_count=len(ui["images"]), text_count=len(ui["texts"]))


def translate_en(backend, drift):
    ui = backend.ui
    for part in (backend.snapshot, backend.buttons, ui):
        part["package"] = "com.YoStarEN.AzurLane"
    root = "OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/"
    for item in ui["texts"]:
        if item["path"].endswith("/add_ship_panel/title/Image"):
            item["text"] = "Materials"
        if item["text"].startswith("临时角色离开港区时") and drift != "language":
            item["text"] = ("If this Temporary Recruit leaves the port, any items or materials used to Enhance "
                            "her will NOT be refunded. Continue anyway?")
        if item["text"] == "确 定":
            item["text"] = "Buy" if drift == "label" else "Confirm"
        if item["text"] == "取 消":
            item["text"] = "Cancel"
    if backend.snapshot["generation"] == 22:
        ui["texts"].append(make_text("Info", root + "top/bg/infomation/title"))
        ui["text_count"] += 1
        if drift == "extra":
            backend.buttons["buttons"].append(make_button("other", root + "button_container/other"))
            backend.buttons["button_count"] += 1


@pytest.mark.parametrize("english,drift", [
    (english, drift) for english in (False, True)
    for drift in ("ok", "other", "covered", "material", "target", "ambiguous", "unchanged")
] + [(True, drift) for drift in ("language", "label", "extra")])
def test_only_current_recommendation_can_handle_one_temporary_warning(english, drift):
    backend = FakeBackend([])
    set_enhancement_page(backend, 20)
    oracle = make_oracle(backend)
    if english:
        translate_en(backend, drift)
        oracle.fingerprint = replace(oracle.fingerprint, package=backend.snapshot["package"])

    def advance():
        if len(backend.taps) == 1:
            set_enhancement_page(backend, 21, materials=((0, "xiaolietuquan"),), complete_card_images=True)
        elif len(backend.taps) == 2:
            show_modal(backend, drift)
        elif drift != "unchanged":
            set_enhancement_page(backend, 23, enhanced=True)
        if english and not (drift == "unchanged" and len(backend.taps) > 2):
            translate_en(backend, drift)

    backend.on_tap = advance
    if drift == "ok":
        result = oracle.enhance_with_official_recommendation(timeout_seconds=.25)
        assert result.temporary_confirmation.generation == 22 < result.generation_after
        assert result.consumed_count == 1
    else:
        with pytest.raises(SemanticGateClosed):
            oracle.enhance_with_official_recommendation(timeout_seconds=.12)
    assert backend.taps[2:] == ([(790, 515)] if drift in ("ok", "unchanged") else [])
