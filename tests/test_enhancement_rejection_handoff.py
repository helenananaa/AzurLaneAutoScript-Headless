"""A rejected order must not leak its toast or its authority to another ship."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.instances import device
from tests.semantic_support.observer_fixtures import make_button, make_text, set_enhancement_page
from tests.test_enhancement_in_battle_rejection import TIP, MESSAGE, refusal_backend, make_oracle
from tests.test_original_scheduler_strategy_copy import module


def next_frame(b, gen):
    for part in (b.snapshot, b.buttons, b.ui):
        part['generation'] = gen


@pytest.mark.parametrize('case', ['cleared', 'freeze', 'never-left', 'stale', 'other-tip', 'other-ship',
                                  'materials', 'attribute', 'more-input', 'changed-foreground'])
def test_rejection_wait_observes_the_same_order_until_two_clean_frames(case):
    b = refusal_backend()
    o = make_oracle(b)
    receipt = o.enhance_with_official_recommendation(timeout_seconds=.2)
    assert receipt.rejection_text == MESSAGE
    steps = []

    def advance(_):
        steps.append(1)
        next_frame(b, 22 if case == 'freeze' else 21 if case == 'stale' else 22 + len(steps))
        if case == 'more-input':
            o._mark_input_dispatched()
        if case == 'changed-foreground':
            b.foreground = 'other'
        if len(steps) == 2:
            if case == 'other-tip':
                next(t for t in b.ui['texts'] if t['path'] == TIP)['text'] = 'unknown'
            elif case != 'never-left':
                b.ui['texts'] = [t for t in b.ui['texts'] if t['path'] != TIP]
                b.ui['text_count'] = len(b.ui['texts'])
            if case == 'other-ship':
                next(t for t in b.ui['texts'] if t['path'].endswith('/name_mask/Text'))['text'] = 'Other'
            if case == 'attribute':
                next(t for t in b.ui['texts'] if t['path'].endswith('attr_2/info/info_container/value'))['text'] = '197'
            if case == 'materials':
                set_enhancement_page(b, 24, materials=((0, 'different'),), complete_card_images=True)
    o._monotonic = Mock(side_effect=range(20))
    o._sleep = advance
    if case == 'cleared':
        assert o._settled_rejected_enhancement(receipt).generation == 25
    else:
        with pytest.raises(SemanticGateClosed):
            o._settled_rejected_enhancement(receipt)
    assert len(b.taps) == 2


@pytest.mark.parametrize('change', ['toast', 'new-material', 'new-ship', 'new-attribute'])
def test_new_disagreement_between_recommendation_and_confirmation_sends_no_input(change):
    b = refusal_backend()
    set_enhancement_page(b, 21, materials=((0, 'xiaolietuquan'),), complete_card_images=True)
    o = make_oracle(b)
    prior = o.enhancement_preview()
    next_frame(b, 22)
    if change == 'toast':
        b.ui['texts'].append(make_text(MESSAGE, TIP))
        b.ui['text_count'] = len(b.ui['texts'])
    elif change == 'new-material':
        set_enhancement_page(b, 22, materials=((0, 'different'),), complete_card_images=True)
    elif change == 'new-ship':
        next(t for t in b.ui['texts'] if t['path'].endswith('/name_mask/Text'))['text'] = 'Other'
    else:
        next(t for t in b.ui['texts'] if t['path'].endswith('attr_2/info/info_container/value'))['text'] = '197'
    with pytest.raises(SemanticGateClosed):
        o._click_enhancement_control('enhancement/confirm', 'ok_btn', 'qianghua_butten', expected=prior)
    assert not b.taps


def preview(gen, change=None):
    b = refusal_backend()
    set_enhancement_page(b, gen, materials=((0, 'different' if change == 'materials' else 'xiaolietuquan'),),
                         complete_card_images=True)
    b.buttons['buttons'].extend([
        make_button('character', 'UICamera/Canvas/UIMain/ShipMainScene(Clone)/main/character', raycast_top=None),
        make_button('back_btn', 'OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/back_btn',
                    raycast_top=change != 'covered')])
    if change == 'other-owner':
        b.buttons['buttons'].append(make_button('block', 'Other/Overlay/Confirm'))
    if change == 'toast':
        b.ui['texts'].append(make_text(MESSAGE, TIP))
        b.ui['text_count'] = len(b.ui['texts'])
    if change == 'truncated':
        b.ui['image_truncated'] = True
    for index, button in enumerate(b.buttons['buttons'], 1):
        button['instance_id'] = index + (100 if change == 'remount' else 0)
    b.buttons['button_count'] = len(b.buttons['buttons'])
    return b, make_oracle(b)


@pytest.mark.parametrize('change', ['ready', 'no-progress', 'older', 'covered', 'toast', 'materials',
                                    'truncated', 'remount', 'other-owner'])
def test_selected_materials_can_only_start_a_clean_relogin(monkeypatch, change):
    first, r1 = preview(100)
    second, r2 = preview(101)
    third, r3 = preview({'no-progress': 101, 'older': 100}.get(change, 102), change)
    pid = r1.fingerprint.expected_pid
    runtime = NS(package=r1.fingerprint.package, component=r1.fingerprint.component)
    oracle = NS(read_state=Mock(side_effect=[r1.read_state(), r2.read_state()]),
                enhancement_preview=r2.enhancement_preview)
    adapter = NS(oracle=oracle, _require_frame_observation_oracle=Mock(side_effect=[r2] + [r3] * 5))
    session = NS(open=lambda: adapter, refresh_frame=Mock(),
                 runtime_handle=NS(pid=pid, foreground_component=lambda: runtime.component))
    monkeypatch.setattr(device, 'current_pid', lambda _: pid)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    if change == 'ready':
        result = module.verify_running_client(runtime, session, pid)
        assert result['mode'] == 'restart' and result['reason'] == 'inherited-enhancement-preview'
        assert result['generations'] == [101, 102]
    else:
        with pytest.raises((SemanticGateClosed, RuntimeError)):
            module.verify_running_client(runtime, session, pid)
    assert not first.taps and not second.taps and not third.taps
