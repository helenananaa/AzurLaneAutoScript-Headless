"""Pending EN Cat Box quotes are not transferable between workers."""
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.instances import device
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_oracle, make_text, make_ui
from tests.test_meowfficer_purchase_grants import transaction
from tests.test_original_scheduler_strategy_copy import module


def quote(case='valid'):
    package = 'com.YoStarEN.AzurLane'
    root = 'OverlayCamera/Overlay/UIMain/'
    modal = root + 'CommanderMsgBoxUI(Clone)/frame/'
    reserve = root + 'CommanderReserveUI(Clone)/frame/bg1/'
    dock = 'UICamera/Canvas/UIMain/CommanderCatUI(Clone)/blur_panel/pages/CommanderCatDockUI(Clone)/box/'
    buttons = [make_button('reserve_btn', dock + 'reserve_btn', raycast_top=False),
               make_button('Button', reserve + 'Button', raycast_top=False),
               make_button('cancel_btn', modal + 'cancel_btn', raycast_top=None),
               make_button('confirm_btn', modal + 'confirm_btn',
                           raycast_top={'covered': False, 'direct': True}.get(case))]
    if case == 'duplicate':
        buttons.append(dict(buttons[-1]))
    if case == 'no-dock':
        buttons.pop(0)
    if case == 'blocked':
        buttons.append(make_button('bg', root + 'Msgbox(Clone)/bg'))
    count = '16' if case == 'too-many' else '14'
    price = {'over': '21001', 'zero': '0'}.get(case, '21000')
    if case == 'discount':
        count, price = '3', '3690'
    msg = f'Would you like to spend {price} Coins and purchase {count} Cat Box(es)?'
    if case == 'gems':
        msg = msg.replace('Coins', 'Gems')
    if case == 'foreign':
        msg = '是否消耗21000物资购买14个喵箱？'
    texts = [make_text(f'<color=#847D7B>{msg}</color>', modal + 'bg/content/Text'),
             make_text('13' if case == 'count' else count, reserve + 'count/Text'),
             make_text('20999' if case == 'price' else price, reserve + 'price_all/Text')]
    if case == 'truncated':
        texts[0]['flags'] |= 0x10
    if case == 'duplicate-price':
        texts.append(dict(texts[-1]))
    backend = FakeBackend(buttons)
    backend.ui = make_ui(texts)
    backend.foreground = package + '/com.manjuu.azurlane.MainActivity'
    for part in (backend.snapshot, backend.buttons, backend.ui):
        part['package'] = package
    reader = make_oracle(backend)
    reader.fingerprint = replace(reader.fingerprint, package=package, component=backend.foreground)
    return backend, reader


@pytest.mark.parametrize('case', [
    'valid', 'gems', 'foreign', 'price', 'count', 'over', 'zero', 'too-many',
    'duplicate', 'covered', 'direct', 'blocked', 'duplicate-price', 'truncated',
])
def test_coin_prompt_is_exact_and_not_a_generic_confirmation(case):
    b, reader = quote(case)
    target = 'meowfficer/buy/confirm'
    if case == 'valid':
        assert reader.enabled(target)
        state = reader.read_state()
        assert reader._meowfficer_purchase_prompt_proven(state, expected=(14, 21000))
        assert not reader._meowfficer_purchase_prompt_proven(state, expected=(14, 20999))
        assert not reader._meowfficer_purchase_prompt_proven(state, expected=(13, 21000))
        assert reader.click(target).semantic_id == target
        assert len(b.taps) == 1
    else:
        with pytest.raises(SemanticGateClosed):
            reader.click(target)
        assert not b.taps


def test_accepted_confirmation_is_recorded_once_on_its_fresh_frame(monkeypatch):
    adapter, oracle, count, after = transaction(budget=1)
    before = next(oracle.meowfficer_dock_state.side_effect)
    oracle.meowfficer_dock_state = Mock(side_effect=[before, SemanticGateClosed('pending'), after])
    oracle.enabled = lambda name: name == 'meowfficer/buy/confirm'
    backend, popup = quote('discount')
    adapter._fresh_input_oracle = Mock(return_value=popup)
    task = {'command': 'meowfficer', 'actions': []}
    module.record_direct_actions(adapter, lambda: task, [])
    monkeypatch.setattr('alas_headless.adapter.semantic.meowfficer.time.sleep', lambda _: None)
    assert adapter.buy_meowfficer_boxes(count) is after
    assert len(backend.taps) == 1
    assert oracle.click_calls.count('meowfficer/buy/submit') == 1
    assert [a['semantic_id'] for a in task['actions']] == ['meowfficer/buy/confirm']


def test_changed_quote_cannot_receive_confirmation_or_repeat_submission():
    adapter, oracle, count, _ = transaction(budget=1)
    before = next(oracle.meowfficer_dock_state.side_effect)
    oracle.meowfficer_dock_state = Mock(side_effect=[before, SemanticGateClosed('pending')])
    oracle.enabled = lambda name: name == 'meowfficer/buy/confirm'
    b, changed = quote()
    adapter._fresh_input_oracle = Mock(return_value=changed)
    with pytest.raises(SemanticGateClosed, match='quote changed'):
        adapter.buy_meowfficer_boxes(count)
    assert not b.taps
    assert oracle.click_calls.count('meowfficer/buy/submit') == 1
    assert 'meowfficer/buy/confirm' not in oracle.click_calls


@pytest.mark.parametrize('case', [
    'valid', 'gems', 'count', 'price', 'covered', 'no-dock', 'split', 'cut', 'different-pid',
    'foreign-ui', 'replaced-ui',
])
def test_inherited_panel_requires_restart_without_confirming(monkeypatch, case):
    b, reader = quote(case)
    runtime = NS(package=reader.fingerprint.package, component=b.foreground)
    handle = NS(pid=b.snapshot['pid'], foreground_component=b.foreground_component)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=reader))
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)

    def frame():
        for obj in (b.snapshot, b.buttons, b.ui):
            obj['generation'] += 1
        s, ui = reader.read_state(), reader.read_ui_state()
        if case == 'split':
            ui = replace(ui, generation=s.generation + 1)
        if case == 'cut':
            ui = replace(ui, image_truncated=True)
        if case == 'different-pid':
            s = replace(s, snapshot={**s.snapshot, 'pid': handle.pid + 1})
        if case == 'foreign-ui':
            ui = replace(ui, snapshot={**ui.snapshot, 'package': 'other'})
        if case == 'replaced-ui':
            ui = replace(ui, snapshot={**ui.snapshot, 'pid': handle.pid + 1})
        return reader, s, ui

    bridge = NS(pid=handle.pid, verify_environment=Mock(), frame=frame)
    profile = NS(bridge=bridge, native_schedule=True, server='Washington', verified_pid=None)
    if case == 'valid':
        result = module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
        assert result['mode'] == 'restart'
        assert result['inherited'] == 'meowfficer-purchase'
        assert result['generations'] == [11, 12]
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
    assert not b.taps and not b.swipes and profile.verified_pid is None
