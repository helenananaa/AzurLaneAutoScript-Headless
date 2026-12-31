"""Real ALAS globe entrance loop, with passive battle frames instead of repeated travel."""

from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter import task_lifecycle
from alas_headless.adapter.semantic.opsi import OpsiAdapterPorts
from tests.test_alas_config_branch_compatibility import method
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_oracle, make_toggle, make_ui,
)


def enter_method():
    env = dict(logger=Mock(), Timer=Mock(), OSExploreError=RuntimeError, AUTO_SEARCH_REWARD='reward')
    return method('module/os/globe_operation.py', 'GlobeOperation', 'globe_enter', **env), env


@pytest.mark.parametrize('case', ['combat', 'delay', 'timeout', 'no-pin', 'missed'])
def test_first_visit_can_fight_before_its_local_map(case):
    enter, env = enter_method()
    env['Timer'].return_value.start.return_value.reached.return_value = case == 'timeout'
    entry = NS(generation=12)
    calls = []
    def activity(value, zone, *, previously_active):
        assert value is entry and zone == '西北航道B'
        calls.append(previously_active)
        if case in ('no-pin', 'missed'):
            return None
        if case == 'delay' and len(calls) < 19:
            return None
        index = len(calls) - (18 if case == 'delay' else 0)
        if index <= 118:
            return ['loading', 'PAUSE', 'battle', 'result'][index // 30]
        return None
    def ready():
        if case == 'missed':
            return semantic.click_operation_siren_globe_zone_enter.call_count == 2
        if case == 'no-pin':
            return len(calls) >= 42
        return host.appear_then_click.call_count > 0
    semantic = NS(
        open=lambda: NS(oracle=NS(operation_siren_globe_zone_locked=lambda: False)),
        click_operation_siren_globe_zone_enter=Mock(return_value=entry),
        operation_siren_zone_transfer=activity,
        operation_siren_map_visible=ready,
        operation_siren_globe_visible=Mock(return_value=case == 'missed'))
    device = NS(semantic_adapter=semantic, screenshot=Mock(), sleep=Mock(),
                stuck_record_add=Mock(), stuck_record_clear=Mock())
    host = NS(device=device, get_zone_pinned_name=lambda: 'SAFE',
              handle_action_point=Mock(return_value=False), handle_map_event=Mock(return_value=False),
              handle_popup_confirm=Mock(return_value=False),
              appear_then_click=Mock(return_value=True if case == 'combat' else False))
    if case == 'delay':
        host.appear_then_click.side_effect = lambda *a, **kw: len(calls) > 135
        semantic.operation_siren_map_visible = lambda: len(calls) > 137
    if case == 'timeout':
        with pytest.raises(RuntimeError, match='did not settle'):
            enter(host, NS(cn='西北航道B'))
        host.appear_then_click.assert_not_called()
    else:
        enter(host, NS(cn='西北航道B'))
    assert semantic.click_operation_siren_globe_zone_enter.call_count == (2 if case == 'missed' else 1)
    if case == 'combat':
        host.handle_action_point.assert_not_called()
        assert len(calls) == 120 and not calls[0] and all(calls[1:])
        host.appear_then_click.assert_called_once_with('reward', offset=(50, 50), interval=3)
        assert device.stuck_record_add.call_count > 0
    if case == 'delay':
        assert not calls[18] and calls[19]
        assert host.handle_action_point.call_count == 18


def combat():
    root = 'UICamera/Canvas/UIMain/CombatUIStandard(Clone)/'
    b = FakeBackend([make_button('ActCtl', root + f'Weapon_button_container/Skill_{i}/ActCtl')
                     for i in (1, 2, 3)])
    b.ui = make_ui([], toggles=[make_toggle(root + 'AutoBtn', checked=True)])
    return b, make_oracle(b)


@pytest.mark.parametrize('case', ['ready', 'unchecked', 'other-button', 'unrelated', 'mixed', 'incomplete',
                                  'different-owner', 'intervening', 'pid', 'task', 'regress', 'changed-zone'])
def test_progress_observation_never_dispatches_or_borrows_a_different_entrance(monkeypatch, case):
    b, reader = combat()
    cmd = 'opsi_meowfficer_farming'
    monkeypatch.setattr(task_lifecycle, 'current_semantic_task', lambda: 'main' if case == 'task' else cmd)
    if case == 'unchecked':
        b.ui['toggles'][0]['checked'] = False
    if case == 'other-button':
        b.buttons['buttons'][-1]['path'] = 'ui/ActCtl'
    if case == 'unrelated':
        b.ui['toggles'][0]['path'] = 'another/AutoBtn'
    if case == 'mixed':
        b.ui['generation'] += 1
    if case == 'incomplete':
        b.ui['image_truncated'] = True
    receipt = NS(generation=11 if case == 'regress' else 8)
    adapter = NS(_zone_transfer=('西北航道B', cmd, 4010 if case == 'pid' else 1234, 16),
                 _operation_siren_entry_receipt=object() if case == 'different-owner' else receipt,
                 _live_oracle=NS(input_dispatch_count=17 if case == 'intervening' else 16),
                 _package_gate=Mock(), _require_frame_observation_oracle=lambda: reader)
    def check():
        return OpsiAdapterPorts.operation_siren_zone_transfer(
            adapter, receipt, 'other' if case == 'changed-zone' else '西北航道B', previously_active=False)
    if case in ('mixed', 'incomplete', 'pid', 'task', 'regress', 'changed-zone'):
        with pytest.raises(SemanticGateClosed):
            check()
    else:
        assert check() == ('battle' if case == 'ready' else None)
    assert not b.taps
