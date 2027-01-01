"""Reviewed urgent rows share the existing typed commission boundary."""
import pytest
from alas_headless.semantic_oracle import SemanticGateClosed
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_image, make_oracle, make_text, make_ui

PAGE = "root/UICamera/Canvas/UIMain/EventUI(Clone)"
ROW = PAGE + "/scrollRect$/content/0"

def backend_for(name, raycast=True):
    backend = FakeBackend([
        make_button("back_btn", PAGE + "/blur_panel/adapt/top/back_btn"),
        make_button(name, ROW + "/" + name, 640, 190, raycast_top=raycast),
    ])
    backend.ui = make_ui([
        make_text("NYB装备研发", ROW + "/labelName$"),
        make_text("60", ROW + "/level/labelLv$"),
        make_text("05:00:00", ROW + "/labelTime$/Text"),
    ], images=[make_image(ROW + "/iconState$/0", "kongxian_bg"), make_image(ROW + "/iconType$", "jianduixunlian")])
    return backend

@pytest.mark.parametrize("name", ["bgNormal$", "bgEmergence$"])
def test_reviewed_row_is_read_and_revalidated_before_input(name):
    backend = backend_for(name)
    oracle = make_oracle(backend)
    row, = oracle.commission_rows()
    receipt = oracle.click_commission_row(row.signature)
    assert receipt.path == ROW + "/" + name

@pytest.mark.parametrize("name,raycast", [("bgEmergence$", None), ("bgEmergence$", False), ("bgUnknown$", True)])
def test_unreviewed_or_unproven_row_remains_closed(name, raycast):
    oracle = make_oracle(backend_for(name, raycast))
    with pytest.raises(SemanticGateClosed):
        oracle.commission_rows()


@pytest.mark.parametrize("case", [
    "empty", "unknown", "cn", "daily", "duplicate", "actionable", "indexed", "split", "truncated",
])
def test_en_urgent_empty_requires_matching_notice_tabs_and_no_real_rows(case):
    from dataclasses import replace
    from alas_headless.adapter.en_restart import PACKAGE, COMPONENT

    row = "0" if case == "indexed" else "-1"
    b = FakeBackend([
        make_button("back_btn", PAGE + "/blur_panel/adapt/top/back_btn"),
        make_button("bgNormal$", PAGE + "/scrollRect$/content/" + row + "/bgNormal$",
                    raycast_top=True if case == "actionable" else None),
    ])
    nav = PAGE + "/blur_panel/adapt/left_length/frame/scroll_rect/tagRoot/"
    label = "Other notice" if case == "unknown" else "No urgent commissions available."
    texts = [make_text(label, PAGE + "/empty/Text")]
    if case == "duplicate":
        texts.append(make_text("different notice", PAGE + "/empty/Text"))
    b.ui = make_ui(texts, images=[
        make_image(nav + "daily_btn/Image", "toggle_meiri_unsel 1"),
        make_image(nav + "urgency_btn/selected/Image", "toggle_jinji_sel 1"),
    ])
    if case == "daily":
        b.ui["images"][0].update(path=nav + "daily_btn/selected/Image", sprite="toggle_meiri_sel 1")
    if case == "split":
        b.ui["generation"] += 1
    if case == "truncated":
        b.ui["image_truncated"] = True
    if case != "cn":
        b.foreground = COMPONENT
        for frame in (b.snapshot, b.buttons, b.ui):
            frame["package"] = PACKAGE
    r = make_oracle(b)
    if case != "cn":
        r.fingerprint = replace(r.fingerprint, package=PACKAGE, component=COMPONENT)
    if case == "empty":
        assert r.commission_is_empty() and r.commission_rows() == ()
    elif case in ("duplicate", "actionable", "indexed"):
        with pytest.raises(SemanticGateClosed):
            r.commission_is_empty()
    else:
        assert not r.commission_is_empty()
    assert not b.taps and not b.swipes


def test_two_reviewed_buttons_for_same_index_are_ambiguous():
    backend = backend_for("bgNormal$")
    backend.buttons["buttons"].append(make_button("bgEmergence$", ROW + "/bgEmergence$", 640, 190))
    backend.buttons["button_count"] = len(backend.buttons["buttons"])
    with pytest.raises(SemanticGateClosed, match="ambiguous"):
        make_oracle(backend).commission_rows()
