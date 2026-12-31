"""Keep the returning-commander page on ALAS' existing login branch."""
from dataclasses import dataclass

import pytest

from alas_headless import AlasSemanticAdapter, AlasSemanticUnmapped, SemanticGateClosed
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_buttons, make_oracle


ROOT = 'OverlayCamera/Overlay/UIMain/ManualsUI(Clone)/'
BACK = ROOT + 'top/left/back'
SUMMARY = ROOT + 'pages/RefluxSummaryUI(Clone)/Right/View/Contant/0'


@dataclass
class NamedButton:
    name: str


def context(*, raycast=True, summary=SUMMARY, duplicates=False):
    buttons = [make_button('back', BACK, raycast_top=raycast),
               make_button('0', summary, raycast_top=None)]
    if duplicates:
        buttons.append(make_button('back', BACK))
    backend = FakeBackend(buttons)
    oracle = make_oracle(backend)
    adapter = AlasSemanticAdapter(oracle, lambda: None, frame_observation_oracle=lambda: oracle)
    return backend, oracle, adapter


def test_loading_over_bulletin_is_not_the_home_screen():
    buttons = [
        make_button(k, 'root/NewMainMellowTheme(Clone)/frame/right/1/' + k, raycast_top=False)
        for k in ('battle', 'formation')]
    buttons += [make_button('close_btn', 'OverlayCamera/Overlay/UIMain/NewBulletinBoardUI(Clone)/bg/close_btn',
                            raycast_top=False),
                make_button('Loading(Clone)', 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)')]
    b = FakeBackend(buttons)
    o = make_oracle(b)
    a = AlasSemanticAdapter(o, lambda: None, frame_observation_oracle=lambda: o)
    assert o.main_page_visible()
    for name in ('MAIN_GOTO_FLEET', 'MAIN_GOTO_CAMPAIGN_WHITE', 'GET_ITEMS_1', 'GET_SHIP', 'LOGIN_ANNOUNCE'):
        assert not a.appear(name)
    assert not b.taps


@pytest.mark.parametrize('case', ['return', 'other-manual', 'intervening', 'expired', 'blocked'])
def test_departing_bulletin_does_not_pass_a_home_click_to_the_return_manual(case):
    b, o, a = context()
    b.buttons = make_buttons([make_button('close_btn',
        'OverlayCamera/Overlay/UIMain/NewBulletinBoardUI(Clone)/bg/close_btn', 1204, 83)])
    first = a.click('LOGIN_ANNOUNCE')
    buttons = [make_button('back', BACK), make_button('0', 'other' if case == 'other-manual' else SUMMARY),
               make_button('battle', 'root/NewMainMellowTheme(Clone)/frame/right/1/battle', raycast_top=False)]
    if case == 'blocked':
        buttons.append(make_button('Loading(Clone)', 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)'))
    elif case == 'intervening':
        o._input_dispatch_count += 1
    elif case == 'expired':
        a._bulletin_close_handoff = first, o.input_dispatch_count, 0
    b.buttons = make_buttons(buttons, generation=11)
    b.snapshot['generation'] = b.ui['generation'] = 11
    if case == 'return':
        assert a.click('MAIN_GOTO_CAMPAIGN') is first
        assert a._main_battle_transition_receipt is None
        assert a.appear('GOTO_MAIN')
    else:
        with pytest.raises(SemanticGateClosed):
            a.click('MAIN_GOTO_CAMPAIGN')
    assert b.taps == [(1204, 83)]


def test_original_login_return_alias_closes_only_the_mounted_summary():
    backend, _, adapter = context()
    adapter.begin_login()
    assert adapter._appear_once(NamedButton('LOGIN_RETURN_INFO'))
    receipt = adapter.click(NamedButton('LOGIN_RETURN_INFO'))
    assert receipt.semantic_id == 'login/return-info/back'
    assert receipt.path == BACK
    assert backend.taps == [(640, 360)]


@pytest.mark.parametrize('first,second', [('LOGIN_ANNOUNCE', 'LOGIN_ANNOUNCE_2'),
                                          ('LOGIN_ANNOUNCE_2', 'LOGIN_ANNOUNCE')])
def test_departing_login_announcement_cannot_reactivate_through_the_other_alias(first, second):
    b, _, adapter = context()
    path = 'OverlayCamera/Overlay/UIMain/NewBulletinBoardUI(Clone)/bg/close_btn'
    b.buttons = make_buttons([make_button('close_btn', path, 1204, 83)])
    adapter.begin_login()
    assert adapter.appear(first)
    assert adapter.click(first).semantic_id == 'overlay/bulletin/close'
    b.buttons = make_buttons([make_button('close_btn', path, 1155, 143)], generation=11)
    b.snapshot['generation'] = b.ui['generation'] = 11
    assert not adapter.appear(second)
    with pytest.raises(SemanticGateClosed):
        adapter.click(second)
    assert b.taps == [(1204, 83)]
    b.buttons = make_buttons([make_button('back', BACK, 52, 46), make_button('0', SUMMARY)],
                             generation=12)
    b.snapshot['generation'] = b.ui['generation'] = 12
    assert adapter.appear('LOGIN_RETURN_INFO')
    assert adapter.click('LOGIN_RETURN_INFO').path == BACK
    assert not adapter.appear('LOGIN_RETURN_INFO')
    assert b.taps == [(1204, 83), (52, 46)]
    adapter.end_login()
    adapter.begin_login()
    assert adapter.appear('LOGIN_RETURN_INFO')


@pytest.mark.parametrize('raycast', [False, None])
def test_return_summary_without_top_hit_does_not_authorize_input(raycast):
    backend, _, adapter = context(raycast=raycast)
    adapter.begin_login()
    assert not adapter._appear_once(NamedButton('LOGIN_RETURN_INFO'))
    with pytest.raises(SemanticGateClosed):
        adapter.click(NamedButton('LOGIN_RETURN_INFO'))
    assert not backend.taps


def test_another_manuals_page_with_the_same_back_button_is_not_login_info():
    backend, _, adapter = context(summary=ROOT + 'pages/OtherPage(Clone)/0')
    adapter.begin_login()
    assert not adapter._appear_once(NamedButton('LOGIN_RETURN_INFO'))
    with pytest.raises(SemanticGateClosed):
        adapter.click(NamedButton('LOGIN_RETURN_INFO'))
    assert not backend.taps


def test_duplicate_return_back_is_ambiguous():
    backend, _, adapter = context(duplicates=True)
    adapter.begin_login()
    with pytest.raises(SemanticGateClosed):
        adapter.click(NamedButton('LOGIN_RETURN_INFO'))
    assert not backend.taps


def test_login_info_alias_has_no_input_authority_outside_login():
    backend, _, adapter = context()
    with pytest.raises((SemanticGateClosed, AlasSemanticUnmapped)):
        adapter.click(NamedButton('LOGIN_RETURN_INFO'))
    assert not backend.taps


def test_late_return_summary_uses_native_home_once_even_over_retained_main():
    backend, oracle, adapter = context()
    for name in ('battle', 'formation'):
        backend.buttons['buttons'].append(make_button(
            name, 'root/frame/right/1/' + name, raycast_top=False))
    backend.buttons['button_count'] = len(backend.buttons['buttons'])
    assert not oracle.main_page_visible()
    assert not adapter.appear('FLEET_CHECK')
    assert not adapter.appear('MAIN_GOTO_FLEET')
    assert not adapter.appear('GOTO_MAIN_WHITE')
    assert not adapter.appear('RPG_HOME')
    for probe in ('CAMPAIGN_WITHDRAW_CONFIRM', 'WITHDRAW', 'GET_MISSION', 'GET_ITEMS_1',
                  'MEOWFFICER_BUY', 'GAME_TIPS', 'FLEET_PREPARATION', 'STORY_SKIP', 'PLAYER_CHECK'):
        assert not adapter.appear(probe)
    assert not backend.taps
    assert adapter.appear('GOTO_MAIN')
    receipt = adapter.click('GOTO_MAIN')
    assert receipt.semantic_id == 'login/return-info/back'
    assert not adapter.appear('PLAYER_CHECK')
    assert adapter.click('GOTO_MAIN') is receipt
    assert len(backend.taps) == 1


@pytest.mark.parametrize('options', [
    {'summary': ROOT + 'pages/OtherPage(Clone)/0'}, {'raycast': False}, {'duplicates': True},
])
def test_native_home_cannot_close_another_manual_or_unproved_back(options):
    backend, _, adapter = context(**options)
    with pytest.raises((SemanticGateClosed, AlasSemanticUnmapped)):
        adapter.click('GOTO_MAIN')
    assert not backend.taps


def test_missing_return_feature_preserves_independent_main_navigation():
    backend = FakeBackend([make_button('battle', 'root/frame/right/1/battle')])
    oracle = make_oracle(backend)
    adapter = AlasSemanticAdapter(oracle, lambda: None, frame_observation_oracle=lambda: oracle)
    adapter.begin_login()
    assert not adapter._appear_once(NamedButton('LOGIN_RETURN_INFO'))
    assert oracle.enabled('main/battle')
    assert not backend.taps
