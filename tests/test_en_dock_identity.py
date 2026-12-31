"""The EN Dock renders long names as eleven bytes and two dots."""
from dataclasses import replace
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.oracle import en_dock
from alas_headless.oracle.en_inventory import EN
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_image, make_oracle, make_text, make_ui, set_enhancement_page,
)
from tests.test_enhancement_dock_settling import pair

NAME = "OverlayCamera/Overlay/UIMain/blur_panel/adapt/name/"
FITTER = "UICamera/Canvas/UIMain/ShipMainScene(Clone)/main/character/painting/fitter/"
LABEL = "Black Princ.."
FULL = "Black Prince"
ICON = "heitaizi"


def localize(state, ui):
    return (replace(state, snapshot=dict(state.snapshot, package=EN),
                    buttons_snapshot=dict(state.buttons_snapshot, package=EN)),
            replace(ui, snapshot=dict(ui.snapshot, package=EN)))


def extra(components, texts=(), images=()):
    state, ui = components
    backend = FakeBackend([])
    backend.ui = make_ui(texts=list(texts), images=list(images))
    data = make_oracle(backend).read_ui_state()
    return localize(state, replace(ui, images=ui.images+data.images, texts=ui.texts+data.texts))


def detail(generation=15, *, full=FULL, official="HMS Black Prince", sprite=ICON, painting=ICON):
    backend = FakeBackend([])
    set_enhancement_page(backend, generation)
    next(t for t in backend.ui["texts"] if t["path"].endswith("/name_mask/Text"))["text"] = full
    state, ui = make_oracle(backend)._retirement_records()
    return extra((state, ui), [make_text(official, NAME+"english_name")],
                 [make_image(FITTER+painting+"(Clone)", sprite)])


def grid(icon=ICON):
    state, ui = pair(13, "202244", LABEL)
    path = next(b.path for b in state.buttons if b.name == "202244")
    icon = make_image(path+"/content/ship_icon", icon,
                      dict(left=125, right=155, top=108, bottom=122))
    return extra((state, ui), images=[icon])


@pytest.mark.parametrize("bad", [
    "", "short", "suffix", "wrong-icon", "wrong-root", "nickname", "cn", "duplicate",
    "truncated", "hidden", "mismatch", "two-dots", "extra", "missing",
])
def test_full_identity_uses_the_official_name_and_root_painting(bad):
    state, ui = detail()
    name = LABEL
    if bad == "short":
        name = "Black Pri.."
    if bad == "suffix":
        name = "Black Princ..."
    if bad == "wrong-icon":
        state, ui = detail(sprite="different")
    if bad == "wrong-root":
        state, ui = detail(painting="different")
    if bad == "nickname":
        state, ui = detail(official="HMS Other Ship")
    if bad == "cn":
        ui = replace(ui, snapshot=dict(ui.snapshot, package="com.bilibili.azurlane"))
    if bad == "duplicate":
        ui = replace(ui, texts=ui.texts+(ui.texts[-1],))
    if bad == "truncated":
        ui = replace(ui, images=ui.images[:-1]+(replace(ui.images[-1],truncated=True),))
    if bad == "hidden":
        ui = replace(ui, images=ui.images[:-1]+(replace(ui.images[-1],active_in_hierarchy=False),))
    if bad == "mismatch":
        name = "Black Princ".replace("Princ", "Queen")+".."
    if bad == "two-dots":
        state, ui = detail(full=LABEL, official="HMS "+LABEL)
    if bad == "extra":
        ui = replace(ui, images=ui.images+(ui.images[-1],))
    if bad == "missing":
        ui = replace(ui, images=ui.images[:-1])
    assert en_dock.resolves(ui, LABEL if bad == "two-dots" else FULL, name, ICON) is (not bad)


@pytest.mark.parametrize("case", ["ok", "stalled", "changed", "after", "no-icon",
                                  "no-expected", "reused", "wrong-label", "changed-level"])
def test_short_card_must_survive_rebinding_and_two_later_detail_frames(case):
    backend = FakeBackend([])
    r = make_oracle(backend)
    r.fingerprint = replace(r.fingerprint, package=EN)
    entry = grid("" if case == "no-icon" else ICON)
    c, = r._enhancement_cards(*entry)
    r._enhancement_dock_records = Mock(return_value=entry)
    expected = c
    if case == "no-expected":
        expected = None
    if case == "reused":
        expected = replace(c,portrait="other")
    if case == "wrong-label":
        expected = replace(c,ship_name="replacement")
    if case == "changed-level":
        expected = replace(c,level=c.level+1)
    samples = [detail(), detail(15 if case=="stalled" else 16,
                                sprite="other" if case=="changed" else ICON)]
    r._retirement_records = Mock(side_effect=lambda: samples.pop(0) if len(samples)>1 else samples[0])
    r.enhancement_preview = Mock(return_value=Mock(materials=(),target_name="Other" if case=="after" else FULL))
    def enter():
        return r.open_enhancement_dock_candidate(c.position,c.ship_id,c.ship_name,c.level,expected=expected)

    if case == "ok":
        receipt = enter()
        assert receipt.detail_identity == (FULL, ICON) and r._retirement_records.call_count == 2
    else:
        with pytest.raises(SemanticGateClosed):
            enter()
    assert len(backend.taps) == int(case in ("ok","stalled","changed","after"))


@pytest.mark.parametrize("control", ["enhancement/recommend", "enhancement/confirm"])
def test_later_dock_order_still_requires_the_verified_portrait(control):
    backend = FakeBackend([])
    r = make_oracle(backend)
    r._enhancement_records = Mock(return_value=detail(sprite="different"))
    with pytest.raises(SemanticGateClosed, match="verified Dock portrait"):
        r._click_enhancement_control(control, "select_btn", "recommand", expected=Mock(target_name=FULL),
                                     detail_identity=(FULL, ICON))
    assert not backend.taps


@pytest.mark.parametrize("full,icon,official,valid", [
    ("Little Formidable", "kewei_younv", "HMS Formidable", True),
    ("Little Formidable", "kewei", "HMS Formidable", False),
    ("Little Formidable", "kewei_younv", "HMS Little Formidable", False),
    ("Little Formidable", "kewei_younv", "USS Formidable", False),
    ("Little Formidable", "kewei_younv", "HMS Formidabl", False),
    ("Little Formidable II", "kewei_younv", "HMS Formidable", False),
    ("Little Formidable", "different", "HMS Little Formidable", False),
])
def test_variant_requires_its_exact_full_title_subtitle_and_variant_portrait(full, icon, official, valid):
    _, ui = detail(full=full, official=official, sprite=icon, painting=icon)
    assert en_dock.resolves(ui, full, "Little Form..", icon) is valid
