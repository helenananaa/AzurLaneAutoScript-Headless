"""A live Dock cell was recycled before the filtered grid had settled."""
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_buttons, make_image, make_oracle, make_snapshot,
    make_text, make_ui, set_enhancement_page,
)


def pair(frame, ship='102111', name='里士满', instance=-8, elapsed=None):
    header = 'OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/'
    path = 'UICamera/Canvas/UIMain/DockyardUI(Clone)/main/ship_container/ships/' + ship
    card = dict(make_button(ship, path, 140, 115), instance_id=instance)
    backend = FakeBackend([])
    backend.snapshot = make_snapshot(frame)
    backend.snapshot['snapshot_monotonic_ns'] = (elapsed or frame * 200) * 1_000_000
    backend.buttons = make_buttons([make_button('index_button', header + 'index_button'), card], frame)
    backend.ui = make_ui([
        make_text('1010/1010', header + 'capacity/Text'), make_text('船坞容量:', header + 'capacity/label'),
        make_text(name, path + '/content/info/name_mask/name'),
        make_text('84', path + '/content/dockyard/lv/Text'),
    ], images=[make_image(header + 'index_button', 'shaixuan_on',
                         {'left': 620, 'top': 340, 'right': 660, 'bottom': 380})], generation=frame)
    return make_oracle(backend)._enhancement_dock_records()


def test_initial_recycled_card_cannot_survive_the_filter_change():
    b = FakeBackend([])
    o = make_oracle(b)
    o._enhancement_dock_records = Mock(side_effect=[
        pair(10, '801101', '旧卡'), pair(11, '801101', '旧卡'), pair(12), pair(13), pair(14)])
    selected, = o.enhancement_dock_candidates(settled=True)
    assert selected.ship_id == 102111 and selected.ship_name == '里士满'
    assert o._enhancement_dock_records.call_count == 5 and not b.taps


@pytest.mark.parametrize('change', ['frozen', 'time', 'flicker', 'reused', 'remounted', 'wrong-detail', 'same'])
def test_dock_handoff_never_clicks_recycled_ship_or_repeats_a_missed_transition(change):
    b = FakeBackend([])
    o = make_oracle(b)
    if change in ('frozen', 'flicker', 'time'):
        def frames():
            for i in range(20):
                if change == 'frozen':
                    yield pair(10)
                elif change == 'time':
                    yield pair(10 + i, elapsed=10 + i)
                else:
                    yield pair(10 + i, instance=-1 if i % 2 else -2)
        o._enhancement_dock_records = Mock(side_effect=frames())
        with pytest.raises(SemanticGateClosed, match='has not settled'):
            o.enhancement_dock_candidates(settled=True)
        assert not b.taps
        return
    check = pair(13, '801101', '旧卡') if change == 'reused' else pair(13, instance=-9 if change == 'remounted' else -8)
    o._enhancement_dock_records = Mock(side_effect=[pair(10), pair(11), pair(12), check])
    card, = o.enhancement_dock_candidates(settled=True)
    def show_detail():
        set_enhancement_page(b, 15)
        if change == 'same':
            next(t for t in b.ui['texts'] if t['path'].endswith('/name_mask/Text'))['text'] = '里士满'
    b.on_tap = show_detail
    def enter():
        return o.open_enhancement_dock_candidate(card.position, card.ship_id, card.ship_name, card.level,
                                                expected=card)
    if change == 'same':
        assert enter().semantic_id == 'enhancement/dock/ship/102111'
    else:
        with pytest.raises(SemanticGateClosed):
            enter()
    assert len(b.taps) == int(change in ('wrong-detail', 'same'))


@pytest.mark.parametrize('kind', ['align', 'stalled', 'changed'])
def test_only_a_matching_button_instance_can_finish_the_recommendation_transition(kind):
    b = FakeBackend([])
    set_enhancement_page(b, 10)
    reader = make_oracle(b)
    order = reader.enhancement_preview()
    target = next(v for v in b.buttons['buttons'] if v['name'] == 'select_btn')
    target['instance_id'] = -7
    layer = next(v for v in b.ui['images'] if v['name'] == 'select_btn')
    aligned = layer['adb_bounds']
    layer['adb_bounds'] = dict(aligned, left=0, right=100)

    def animation(_):
        if kind != 'stalled':
            for doc in (b.snapshot, b.buttons, b.ui):
                doc['generation'] = 11
            layer['adb_bounds'] = aligned
            if kind == 'changed':
                target['instance_id'] -= 1
    reader._sleep = animation
    def submit():
        return reader._click_enhancement_control('enhancement/recommend', 'select_btn', 'recommand', expected=order)
    if kind == 'align':
        assert submit().generation == 11
        assert len(b.taps) == 1
    else:
        with pytest.raises(SemanticGateClosed):
            submit()
        assert not b.taps


@pytest.mark.parametrize("condition", ["arrived", "wrong", "stale", "switch", "input", "truncated", "loading", "modal"])
def test_detail_waits_for_selected_full_label_without_another_dock_input(condition):
    backend = FakeBackend([])
    oracle = make_oracle(backend)
    staged = pair(13, "202244", "Black Prince")
    card, = oracle._enhancement_cards(*staged)
    oracle._enhancement_dock_records = Mock(return_value=staged)
    frames = []

    def detail(generation, name):
        set_enhancement_page(backend, generation)
        next(v for v in backend.ui["texts"] if v["path"].endswith("/name_mask/Text"))["text"] = name
        for item in backend.buttons["buttons"]:
            item["instance_id"] = -150
        if condition in ("loading", "modal") and generation == 15:
            cover = ("OverlayCamera/Overlay/UIOverlay/Loading(Clone)" if condition == "loading"
                     else "OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/buttons/confirm")
            extra = make_button(cover.rsplit("/", 1)[-1], cover)
            backend.buttons = make_buttons(backend.buttons["buttons"] + [extra], generation)
        frames.append(generation)

    backend.on_tap = lambda: detail(15, "Cleveland μ")

    def update(_):
        if condition == "input":
            oracle._mark_input_dispatched()
        label = "Black Pri.." if condition == "wrong" else "Black Prince"
        if condition == "switch" and len(frames) > 1:
            label = "Cleveland μ"
        detail(15 if condition == "stale" else frames[-1] + 1, label)
        if condition == "truncated":
            backend.ui["text_truncated"] = True

    oracle._sleep = update

    def open_card():
        return oracle.open_enhancement_dock_candidate(card.position, card.ship_id, card.ship_name, card.level,
                                                      expected=card)
    if condition in ("arrived", "loading"):
        result = open_card()
        assert result.semantic_id == "enhancement/dock/ship/202244"
        assert result.dock_name == "Black Prince" and result.dock_level == 84
        if condition == "arrived":
            assert frames[:3] == [15, 16, 17]
        else:
            assert frames[:2] == [15, 16]
    else:
        with pytest.raises(SemanticGateClosed):
            open_card()
    assert len(backend.taps) == 1
