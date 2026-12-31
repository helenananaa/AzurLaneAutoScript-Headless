"""Recovery around an unintended arcade prepare screen and the shared mail switch."""

from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticTargetMissing
from alas_headless.adapter.en_restart import COMPONENT, PACKAGE, inherited_snack_lobby
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from tests.semantic_support.adapter_fixtures import FakeOracle
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_ui,
)


@pytest.mark.parametrize('case', [
    'ok', 'spent', 'bad-counter', 'too-many', 'split', 'hidden', 'duplicate', 'wrong-game', 'cn', 'overlay',
])
def test_relogin_only_from_unstarted_snack_lobby(case):
    root = 'UICamera/Canvas/UIMain/GameRoomSnackUI(Clone)/'
    cost = 'UICamera/Canvas/UIMain/GameRoomCoinUI(Clone)/ad/window/'
    paths = [root + 'ForNotch/BackBtn', root + 'GameContent/StartBtn',
             root + 'GameContent/RuleBtn', cost + 'add', cost + 'sub']
    controls = [dict(make_button(p.split('/')[-1], p, raycast_top=None), instance_id=-i)
                for i, p in enumerate(paths, 1)]
    if case == 'hidden':
        controls[1]['active_in_hierarchy'] = False
    if case == 'duplicate':
        controls.append(dict(controls[0]))
    if case == 'overlay':
        controls.append(make_button('bg', 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/bg'))
    counter = dict(spent='1/35', **{'too-many': '0/41', 'bad-counter': 'FREE'}).get(case, '0/35')
    images = [make_image(paths[0], 'top_backbtn'), make_image(paths[1] + '/img', 'startGame'),
              make_image(paths[2] + '/img', 'other' if case == 'wrong-game' else 'ruleGame')]
    b = FakeBackend(controls)
    b.ui = make_ui([make_text(counter, cost + 'text')], images=images)
    if case == 'split':
        b.ui['generation'] += 1
    o = make_oracle(b)
    if case != 'cn':
        b.foreground = COMPONENT
        o.fingerprint = replace(o.fingerprint, package=PACKAGE, component=COMPONENT)
        for part in b.snapshot, b.buttons, b.ui:
            part['package'] = PACKAGE
    key = inherited_snack_lobby((o, o.read_state(), o.read_ui_state()))
    assert bool(key) == (case == 'ok')
    assert not b.taps and not b.swipes


def test_ticket_notice_cannot_open_an_unrequested_second_game(monkeypatch):
    monkeypatch.setattr('alas_headless.adapter.semantic.minigame.time.sleep', lambda _: None)
    o = FakeOracle()
    o.minigame_ticket_prompt_visible = lambda: True
    a = AlasSemanticAdapter(o, lambda: None)
    a.begin_minigame()
    a.click('POPUP_CONFIRM_TICKETS_FULL')
    with pytest.raises(AlasSemanticActionDeferred, match='未重复确认'):
        a.click('POPUP_CONFIRM_TICKETS_FULL')
    assert o.click_calls == ['minigame/tickets/confirm']


def test_changed_list_is_not_a_scroll_target():
    o = FakeOracle()
    o.game_room_list_visible = lambda: False
    o.minigame_scroll_to = Mock()
    a = AlasSemanticAdapter(o, lambda: None)
    a.begin_minigame()
    with pytest.raises(AlasSemanticActionDeferred, match='未滑动'):
        a.minigame_scroll_set(.25)
    o.minigame_scroll_to.assert_not_called()


@pytest.mark.parametrize('case', ['mounting', 'changed', 'manager'])
def test_mail_manage_keeps_its_original_direction(monkeypatch, case):
    monkeypatch.setattr('alas_headless.adapter.semantic.mail.time.sleep', lambda _: None)
    cached, first, second = FakeOracle(), FakeOracle(), FakeOracle()
    cached.enabled_values['mail/manage/back'] = case == 'manager'
    first.exists_values['mail/manage'] = True
    first.enabled_values['mail/manage'] = False
    first.enabled_values['mail/manage/back'] = case == 'manager'
    second.enabled_values['mail/manage/back'] = case == 'changed'
    second.enabled_values['mail/manage'] = True
    first.read_state = lambda: NS(generation=7, scene_handle=-76, snapshot={'pid': 4})
    second.read_state = lambda: NS(generation=8, scene_handle=-76, snapshot={'pid': 4})
    first._blocking_rules = lambda *_: ()
    frames = iter((first, second))
    current = [cached]
    a = AlasSemanticAdapter(cached, lambda: None, frame_observation_oracle=lambda: current[0],
                            input_frame_refresher=lambda: current.__setitem__(0, next(frames)))
    a.begin_mail()
    if case == 'changed':
        with pytest.raises(SemanticTargetMissing):
            a._click_mail_manager('MAIL_MANAGE')
        assert not first.click_calls and not second.click_calls
    else:
        expected = 'mail/manage/back' if case == 'manager' else 'mail/manage'
        assert a._click_mail_manager('MAIL_MANAGE').semantic_id == expected
        assert first.click_calls + second.click_calls == [expected]
    assert not cached.click_calls
