"""Only the original reward handler can acknowledge a new mission over its award."""
from types import SimpleNamespace

import pytest

from alas_headless import AlasSemanticAdapter, AlasSemanticSession, SemanticGateClosed
from alas_headless.adapter.semantic.contracts import AlasSemanticUnmapped
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_buttons, make_oracle, make_snapshot, make_text, make_ui,
)
from tests.test_alas_config_branch_compatibility import method


def notice_host(change=''):
    root = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/'
    choices = root + 'button_container/'
    award = 'UICamera/Canvas/UIOrigin/AwardInfoUI(Clone)/items/close'
    task = 'UICamera/Canvas/UIMain/TaskScene(Clone)/blur_panel/adapt/top/back_btn'
    buttons = [make_button('custom_button_1(Clone)', choices+'custom_button_1(Clone)', 790, 515),
               make_button('custom_button_2(Clone)', choices+'custom_button_2(Clone)', 490, 515),
               make_button('close', award, raycast_top=False),
               make_button('back_btn', task, raycast_top=False)]
    texts = [make_text('接到新任务：早起的健康调理', root+'msg_panel/content'),
             make_text('立即前往', choices+'custom_button_1(Clone)/pic'),
             make_text('知道了', choices+'custom_button_2(Clone)/pic')]
    if change == 'purchase':
        texts[0]['text'] = '购买需要花费300钻石，是否确定？'
    elif change == 'label':
        texts[2]['text'] = '购买'
    elif change == 'covered':
        buttons[1]['raycast_top'] = False
    elif change == 'duplicate':
        buttons.append(dict(buttons[1]))
    elif change == 'loading':
        buttons.append(make_button('mask', 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)/mask'))
    elif change == 'award-foreground':
        buttons[2]['path'] = award.replace('UIOrigin', 'UIMain')
    elif change == 'reordered':
        buttons.reverse()
        texts.reverse()
        buttons[0]['extra'] = 1
    b = FakeBackend(buttons)
    b.ui = make_ui(texts)
    def close():
        b.snapshot = make_snapshot(generation=11)
        b.buttons = make_buttons([make_button('close', 'OverlayCamera/Overlay/UIMain/AwardInfoUI(Clone)/items/close')],
                                 generation=11)
        b.ui = make_ui([], generation=11)
    if change != 'stuck':
        b.on_tap = close
    o = make_oracle(b)
    a = AlasSemanticAdapter(o, lambda: None, frame_observation_oracle=lambda: o)
    a.begin_mission_reward(True, False)
    session = AlasSemanticSession('replay', o.fingerprint.driver_revision)
    session.adapter = a
    return b, session


@pytest.mark.parametrize('change', ['', 'reordered'])
def test_original_handler_returns_to_award_without_following_the_link(change):
    b, session = notice_host(change)
    ack = SimpleNamespace(name='MISSION_POPUP_ACK')
    go = SimpleNamespace(name='MISSION_POPUP_GO')
    native = method('module/handler/info_handler.py', 'InfoHandler', 'handle_mission_popup_ack',
                    MISSION_POPUP_ACK=ack, MISSION_POPUP_GO=go)
    actor = SimpleNamespace(device=session, _popup_offset=None,
                            appear=lambda button, **kw: session.appear(button))
    with pytest.raises(AlasSemanticUnmapped):
        session.click(go)
    assert native(actor)
    assert b.taps == [(490, 515)]
    assert not native(actor)


@pytest.mark.parametrize('change', ['purchase', 'label', 'covered', 'duplicate', 'loading', 'award-foreground'])
def test_unknown_or_covered_notice_receives_no_input(change):
    b, session = notice_host(change)
    with pytest.raises(SemanticGateClosed):
        session.click(SimpleNamespace(name='MISSION_POPUP_ACK'))
    assert not b.taps


def test_unsettled_notice_is_never_tapped_twice():
    b, session = notice_host('stuck')
    with pytest.raises(SemanticGateClosed, match='did not return'):
        session.click(SimpleNamespace(name='MISSION_POPUP_ACK'))
    assert b.taps == [(490, 515)]
