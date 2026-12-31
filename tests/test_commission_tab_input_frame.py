"""Commission tab input uses one fresh typed frame rather than split live reads."""
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.errors import ExpiredFrameError
from tests.test_combat_screenshot_observation import host
from tests.semantic_support.observer_fixtures import (
    make_button,make_buttons,make_image,make_snapshot,make_ui,
)


def tab(backend,*,mode='urgent',generation=11,blocked=False,drift=False):
    root='root/UICamera/Canvas/UIMain/EventUI(Clone)/'
    backend.snapshot=make_snapshot(generation=generation)
    backend.buttons=make_buttons([make_button('back_btn',root+'blur_panel/adapt/top/back_btn')],generation=generation)
    name,sprite=('urgency_btn','toggle_jinji_unsel 1') if mode=='urgent' else ('daily_btn','toggle_meiri_unsel 1')
    image=make_image(root+'blur_panel/adapt/left_length/frame/scroll_rect/tagRoot/'+name+'/Image',sprite)
    image.update(raycast_target=True,raycast_top=not blocked)
    backend.ui=make_ui([],images=[image],generation=generation)
    if drift:
        backend.ui['optional_metadata']='additive'


@pytest.mark.parametrize('mode',['daily','urgent'])
@pytest.mark.parametrize('drift',[False,True])
def test_tab_click_uses_fresh_frame_despite_split_live_reader(mode,drift):
    backend,session,_=host('combat',False)
    tab(backend,mode=mode,drift=drift)
    session.refresh_frame()
    session.begin_commission()
    session.open().oracle.click_image=Mock(side_effect=SemanticGateClosed('button and image snapshots are not coherent'))
    receipt=session.click('COMMISSION_'+mode.upper())
    assert receipt.semantic_id=='commission/nav/'+mode
    assert receipt.generation==11 and len(backend.taps)==1


def test_tab_click_rejects_newly_covered_target_after_old_positive_screenshot():
    backend,session,_=host('combat',False)
    tab(backend)
    session.refresh_frame()
    session.begin_commission()
    tab(backend,generation=12,blocked=True)
    with pytest.raises(SemanticGateClosed):
        session.click('COMMISSION_URGENT')
    assert not backend.taps


@pytest.mark.parametrize('mode', ['urgent', 'daily'])
def test_tab_expiring_at_final_preflight_leaves_retry_to_native_switch(mode):
    backend, session, _ = host('combat', False)
    tab(backend, mode=mode)
    session.refresh_frame()
    session.begin_commission()
    live = session.open().oracle
    preflight = live._input_preflight
    clock = session._frame_clock
    now = clock._monotonic_ns

    def delayed_preflight():
        clock._monotonic_ns = lambda: now() + 22_000_000_000
        try:
            preflight()
        finally:
            clock._monotonic_ns = now

    live._input_preflight = delayed_preflight
    name = 'COMMISSION_' + mode.upper()
    assert session.click(name) is None
    assert not backend.taps and live.input_dispatch_count == 0
    assert clock.current_frame_id is None
    live._input_preflight = preflight
    tab(backend, mode=mode, generation=12, drift=True)
    session.refresh_frame()
    assert session.click(name).generation == 12
    assert len(backend.taps) == 1


def test_tab_expiry_after_dispatch_is_not_a_no_input_transition():
    backend, session, _ = host('combat', False)
    tab(backend)
    session.refresh_frame()
    session.begin_commission()
    live = session.open().oracle
    live._tap_backend = Mock(side_effect=ExpiredFrameError(11))
    with pytest.raises(ExpiredFrameError):
        session.click('COMMISSION_URGENT')
    assert live.input_dispatch_count == 1


@pytest.mark.parametrize('mode', ['daily', 'urgent'])
@pytest.mark.parametrize('case', ['ready', 'old', 'blocked', 'missing', 'duplicate', 'wrong-tab',
                                  'obscured', 'previous-input', 'intervening'])
def test_tab_mount_handoff_rechecks_identity_and_defers_to_native_switch(monkeypatch, mode, case):
    from types import SimpleNamespace
    from alas_headless.adapter.semantic import commission
    backend, session, _ = host('combat', False)
    tab(backend, mode=mode, blocked=True)
    session.refresh_frame()
    session.begin_commission()
    adapter = session.open()
    key = 'COMMISSION_' + mode.upper()
    old = SimpleNamespace(generation=8) if case == 'previous-input' else None
    adapter._commission_context.tab_receipt = old

    def mount(_):
        assert not backend.taps
        tab(backend, mode=mode, generation=11 if case == 'old' else 12, blocked=case == 'blocked')
        if case == 'intervening':
            adapter._live_oracle._mark_input_dispatched()
        if case != 'missing':
            other = 'urgency_btn' if mode == 'daily' else 'daily_btn'
            part = 'jinji' if mode == 'daily' else 'meiri'
            suffix = '/Image' if case == 'wrong-tab' else '/selected/Image'
            sprite = 'toggle_' + part + ('_unsel 1' if case == 'wrong-tab' else '_sel 1')
            prefix = 'root/UICamera/Canvas/UIMain/EventUI(Clone)/blur_panel/adapt/left_length/frame/scroll_rect/tagRoot/'
            image = make_image(prefix + other + suffix, sprite)
            image.update(raycast_target=True, raycast_top=True)
            backend.ui['images'].append(image)
            if case == 'duplicate':
                backend.ui['images'].append(dict(image))
            backend.ui['image_count'] = len(backend.ui['images'])
        if case == 'obscured':
            backend.buttons['buttons'].append(make_button('Loading(Clone)', 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)'))
            backend.buttons['button_count'] += 1

    monkeypatch.setattr(commission, 'time', SimpleNamespace(sleep=mount, monotonic=lambda: 0.0))
    if case == 'ready':
        assert session.click(key) is None
        assert adapter._commission_context.tab_receipt is None and not backend.taps
        session.refresh_frame()
        assert session.click(key).generation == 12
        assert len(backend.taps) == 1
    else:
        with pytest.raises(SemanticGateClosed):
            session.click(key)
        assert not backend.taps
        assert adapter._commission_context.tab_receipt is old
