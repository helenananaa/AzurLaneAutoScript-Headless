"""A commission result can outlive the task that collected the rewards."""
import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from tests.semantic_support.adapter_fixtures import NamedButton
from tests.semantic_support.observer_fixtures import (
    make_button, make_buttons, make_image, make_snapshot, make_text, make_ui,
)
from tests.test_opsi_map_global_reconnect_overlay import reconnect_over_map


GET_ITEMS = NamedButton('GET_ITEMS_1')


def show_result(b, gen=12, *, loading=False):
    root = 'OverlayCamera/Overlay/UIMain/ShipExpUI(Clone)/'
    origin = 'UICamera/Canvas/UIOrigin/'
    drawer = origin + 'CommissionInfoUI4Mellow(Clone)'
    main = origin + 'NewMainMellowTheme(Clone)/frame/right/1/'
    box = dict(left=0., top=0., right=1280., bottom=720.)
    buttons = [
        make_button('skipLayer', root + 'skipLayer', bounds=box, raycast_top=not loading),
        make_button('CommissionInfoUI4Mellow(Clone)', drawer, raycast_top=None),
        make_button('finish_btn', drawer + '/frame/main/content/event/frame/finish_btn', raycast_top=False),
        make_button('battle', main + 'battle', raycast_top=False),
        make_button('formation', main + 'formation', raycast_top=False),
    ]
    if loading:
        buttons.append(make_button('Loading(Clone)', 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)'))
    b.snapshot = make_snapshot(generation=gen)
    b.buttons = make_buttons(buttons, generation=gen)
    layer = make_image(root + 'skipLayer', '', bounds=box.copy())
    layer['raycast_target'] = True
    b.ui = make_ui([
        make_text('舰队中阶演习', root + 'grade/Text'),
        make_text('+1880', root + 'main/leftPanel/expResult/expContainer/ShipCardTpl(Clone)/content/exp/exp_text'),
        make_text('舰船甲', root + 'main/leftPanel/expResult/expContainer/ShipCardTpl(Clone)/content/info/name_mask/name'),
    ], images=[layer, make_image(root + 'grade/label', 'grade_label_task_complete')], generation=gen)


@pytest.mark.parametrize('flow', ['unowned', 'mission'])
@pytest.mark.parametrize('last', [True, False])
def test_native_global_get_items_only_acknowledges_the_proven_exp(flow, last):
    b, _, a, session = reconnect_over_map('baseline')
    show_result(b)
    if last:
        entry = b.buttons['buttons'][2]
        entry.update(name='go_btn', path=entry['path'].replace('finish_btn', 'go_btn'))
    if flow == 'mission':
        a.begin_mission_reward(daily=True, weekly=True)
    assert not session.appear(NamedButton('GET_ITEMS_2'))
    assert session.appear(GET_ITEMS)
    def leave():
        b.snapshot = make_snapshot(generation=13)
        b.buttons = make_buttons(b.buttons['buttons'][1:], generation=13)
        b.ui = make_ui([], generation=13)
    b.on_tap = leave
    assert session.click(GET_ITEMS).semantic_id == 'reward/ship-exp/close'
    assert b.taps == [(640, 360)]
    assert a._retained_commission_exp_probe is None


@pytest.mark.parametrize('change', ['title', 'gain', 'ship', 'underlay', 'label', 'hit', 'bounds', 'modal',
                                    'loading', 'other-input', 'duplicate', 'two-entries', 'skew', 'truncated', 'pid'])
def test_recheck_rejects_unrelated_or_changed_results(change):
    b, o, _, session = reconnect_over_map('baseline')
    show_result(b)
    assert session.appear(GET_ITEMS)
    show_result(b, gen=13, loading=change == 'loading')
    if change == 'title':
        b.ui['texts'][0]['text'] = '其他委托'
    elif change == 'gain':
        b.ui['texts'][1]['text'] = '1880?'
    elif change == 'ship':
        b.ui['texts'][2]['text'] = '舰船乙'
    elif change == 'underlay':
        b.buttons['buttons'][1]['path'] = 'unrelated'
    elif change == 'label':
        b.ui['images'][1]['sprite'] = 'grade_label_combat'
    elif change == 'hit':
        b.buttons['buttons'][0]['raycast_top'] = False
    elif change == 'bounds':
        b.ui['images'][0]['adb_bounds']['right'] -= 1
    elif change == 'modal':
        b.buttons = make_buttons(b.buttons['buttons'] + [make_button('custom_button_1(Clone)',
            'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/button_container/custom_button_1(Clone)')], generation=13)
    elif change == 'other-input':
        o._input_dispatch_count += 1
    elif change == 'duplicate':
        b.buttons = make_buttons(b.buttons['buttons'] + [b.buttons['buttons'][0].copy()], generation=13)
    elif change == 'two-entries':
        path = b.buttons['buttons'][2]['path'].replace('finish_btn', 'go_btn')
        b.buttons = make_buttons(b.buttons['buttons'] + [make_button('go_btn', path, raycast_top=False)],
                                 generation=13)
    elif change == 'skew':
        b.ui['generation'] += 1
    elif change == 'truncated':
        b.ui['image_truncated'] = True
    elif change == 'pid':
        b.ui['pid'] += 1
    with pytest.raises(SemanticGateClosed):
        session.click(GET_ITEMS)
    assert not b.taps


def test_retained_exp_requires_fresh_departure_without_repeating_input(monkeypatch):
    b, _, _, session = reconnect_over_map('baseline')
    show_result(b)
    monkeypatch.setattr('alas_headless.adapter.semantic.commission.time.sleep', lambda _: None)
    assert session.appear(GET_ITEMS)
    with pytest.raises(AlasSemanticActionDeferred):
        session.click(GET_ITEMS)
    assert len(b.taps) == 1


@pytest.mark.parametrize('change', ['loading', 'ready', 'other-input', 'expired', 'changed'])
def test_reconnect_race_only_reuses_accepted_confirm_for_exact_return(change):
    b, o, a, _ = reconnect_over_map('baseline')
    first = a.click_network_reconnect(True)
    show_result(b, loading=change == 'loading')
    if change == 'other-input':
        o._input_dispatch_count += 1
    elif change == 'expired':
        a._network_reconnect_transition_until = 0.
    elif change == 'changed':
        b.ui['images'][1]['sprite'] = 'not_a_commission'
    else:
        assert a.click_network_reconnect(True) is first
    with pytest.raises(SemanticGateClosed):
        a.click_network_reconnect(True)
    assert len(b.taps) == 1
