import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_buttons, make_oracle, make_snapshot, make_text, make_toggle, make_ui,
)


def build_award(root='AwardInfoUI(Clone)'):
    path = 'root/OverlayCamera/Overlay/UIMain/' + root + '/items/close'
    backend = FakeBackend([make_button('close', path, 640, 507)])
    oracle = make_oracle(backend)
    adapter = AlasSemanticAdapter(oracle, lambda: None)
    adapter.begin_build()
    return backend, oracle, adapter


@pytest.mark.parametrize('root', ['AwardInfoUI(Clone)', 'AwardInfoUI1(Clone)'])
@pytest.mark.parametrize('resource', ['GET_ITEMS_1', 'GET_ITEMS_2', 'GET_ITEMS_SHIP_1', 'BUILD_FINISH_RESULTS', 'BUILD_FINISH_ORDERS'])
def test_delayed_award_exit_waits_for_fresh_absence_after_one_input(root, resource, monkeypatch):
    backend, oracle, adapter = build_award(root)
    original = oracle.read_state
    reads = []
    def read():
        if backend.taps:
            reads.append(True)
            if len(reads) >= 3:
                backend.snapshot = make_snapshot(generation=11)
                backend.buttons = make_buttons([], generation=11)
        return original()
    oracle.read_state = read
    monkeypatch.setattr('alas_headless.adapter.semantic.build.time.sleep', lambda _: None)
    receipt = adapter.click(resource)
    assert receipt.semantic_id in ('reward/award-info/close', 'reward/award-info1/close')
    assert len(reads) == 3
    assert backend.taps == [(640, 507)]


@pytest.mark.parametrize('change', ['still_mounted', 'stale_absence'])
def test_unconfirmed_exit_does_not_repeat_award_input(change, monkeypatch):
    backend, oracle, adapter = build_award()
    def after_input():
        if change == 'stale_absence':
            backend.buttons = make_buttons([])
        else:
            backend.snapshot = make_snapshot(generation=11)
            backend.buttons['generation'] = 11
    backend.on_tap = after_input
    monkeypatch.setattr('alas_headless.adapter.semantic.build.time.sleep', lambda _: None)
    with pytest.raises(SemanticGateClosed, match='did not close after one input'):
        adapter.click('GET_ITEMS_SHIP_1')
    assert backend.taps == [(640, 507)]


def test_missing_award_remains_an_input_error():
    backend, oracle, adapter = build_award()
    backend.buttons = make_buttons([])
    with pytest.raises(SemanticGateClosed, match='popup is absent'):
        adapter.click('GET_ITEMS_SHIP_1')
    assert backend.taps == []


def after_ship(resource, change=''):
    root = 'root/UICamera/Canvas/UIOrigin/NewShipUI(Clone)/shake_panel/'
    backend = FakeBackend([make_button('click', root + 'click',
        bounds={'left': 0., 'top': 0., 'right': 1280., 'bottom': 720.})])
    backend.ui = make_ui([make_text(text, root + suffix) for suffix, text in (
        ('ship_type/name_bg/mask/Text', '康克德'), ('dialogue/Text', '台词'),
        ('dialogue/bg/type', '轻巡'), ('dialogue/bg/name', '康克德'))])
    oracle = make_oracle(backend)
    adapter = AlasSemanticAdapter(oracle, lambda: None)
    adapter.begin_build()
    receipt = adapter.click('STORY_SKIP')
    backend.snapshot = make_snapshot(generation=11)
    backend.buttons = make_buttons([make_button('close',
        'root/OverlayCamera/Overlay/UIMain/AwardInfoUI(Clone)/items/close')], generation=11)
    backend.ui = make_ui([], generation=11)
    if change != 'no-probe':
        assert adapter.appear('BUILD_FINISH_RESULTS' if change == 'other-probe' else resource)
    generation = 10 if change == 'old' else 12
    backend.snapshot = make_snapshot(generation=generation)
    base = 'OverlayCamera/Overlay/UIMain/'
    start = base + 'BuildShipUI(Clone)/BuildShipPoolsPageUI(Clone)/gallery/start_btn'
    nav = base + 'blur_panel/adapt/left_length/frame/tagRoot/'
    buttons = [make_button('start_btn', start, 1127, 636),
               make_button('back_btn', base + 'blur_panel/adapt/top/back_btn', 45, 39)]
    if change == 'blocker':
        buttons.append(make_button('Loading(Clone)', 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)'))
    if change == 'duplicate':
        buttons.append(buttons[0].copy())
    backend.buttons = make_buttons(buttons, generation=generation)
    tip = '<color=#92FC63FF>获得<color=#92fc63>轻巡</color> —<color=#92fc63>康克德</color></color>'
    if change in ('name', 'type'):
        tip = tip.replace('康克德' if change == 'name' else '轻巡', '另一艘船')
    texts = [make_text(tip, 'OverlayCamera/Overlay/UIOverlay/TipPanel(Clone)/Grid/toolTip(Clone)/Text')]
    if change == 'award':
        texts.append(make_text('领取', base + 'AwardInfoUI1(Clone)/items/title'))
    if change == 'missing':
        texts.clear()
    if change == 'two-tips':
        texts.append(texts[0].copy())
    backend.ui = make_ui(texts, toggles=[
        make_toggle(nav + 'build_btn', checked=True),
        make_toggle(nav + 'queue_btn', checked=change == 'queue'),
    ], generation=generation + (change == 'skew'))
    if change == 'intervening-input':
        oracle._input_dispatch_count += 1
    if change == 'expired':
        adapter._build_context.ship_handoff.until = 0.
    if change == 'truncated':
        backend.ui['image_truncated'] = True
    if change == 'pid':
        backend.ui['pid'] += 1
    return backend, adapter, receipt


@pytest.mark.parametrize('resource', ['GET_ITEMS_SHIP_1', 'BUILD_FINISH_RESULTS'])
def test_disappearing_ship_award_after_exact_cn_tip_reuses_own_receipt_once(resource):
    backend, adapter, receipt = after_ship(resource)
    assert adapter.click(resource) is receipt
    with pytest.raises(SemanticGateClosed, match='popup is absent'):
        adapter.click(resource)
    assert backend.taps == [(640, 360)]


@pytest.mark.parametrize('change', [
    'no-probe', 'other-probe', 'old', 'skew', 'blocker', 'duplicate', 'name', 'type', 'award',
    'missing', 'two-tips', 'queue', 'intervening-input', 'expired', 'truncated', 'pid',
])
def test_vanished_ship_award_requires_own_newer_matching_pool_return(change):
    backend, adapter, _ = after_ship('GET_ITEMS_SHIP_1', change)
    with pytest.raises(SemanticGateClosed):
        adapter.click('GET_ITEMS_SHIP_1')
    assert backend.taps == [(640, 360)]
