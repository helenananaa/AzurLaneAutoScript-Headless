"""Main's English row identities and costs are distinct from fixed Hard rows."""
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.instances import device
from tests.semantic_support.campaign_fixtures import make_normal_fleet_preparation_backend
from tests.semantic_support.observer_fixtures import make_button, make_buttons, make_image, make_oracle, make_text, make_ui
from tests.test_original_scheduler_strategy_copy import module


def formation(change=None):
    b = make_normal_fleet_preparation_backend()
    root = 'root/OverlayCamera/Overlay/UIMain/LevelFleetSelectView(Clone)/panel/'
    buttons = b.buttons['buttons']
    texts = b.ui['texts']
    images = []
    texts[0]['text'] = 'Select Fleet'
    for row, label in [('fleet/1', 'Fleet 1'), ('fleet/2', 'Fleet 2'), ('sub/1', 'Submarine 1')]:
        prefix = root + 'ShipList/' + row + '/'
        buttons.extend([make_button('btn_select', prefix + 'btn_select'),
                        make_button('btn_clear', prefix + 'btn_clear')])
        texts.append(make_text(label, prefix + 'bg/name'))
        images.append(make_image(prefix + 'main/ship1/icon_bg/icon', 'ship'))
        texts.append(make_text('120', prefix + 'main/ship1/icon_bg/lv/Text'))
    limits = root + 'Fixed/limit_list/'
    for item, value in [('limit/number', '2/2'), ('limit/number_sub', '1/1'),
                        ('cost_limit/cost_noraml/Text', 'Escort(42)'),
                        ('cost_limit/cost_boss/Text', 'Flagship(55)'),
                        ('cost_limit/cost_sub/Text', 'SS(17)')]:
        texts.append(make_text(value, limits + item))
    for item in texts:
        if change and change[0] == item['text']:
            item['text'] = change[1]
    b.buttons = make_buttons(buttons)
    b.ui = make_ui(texts, images=images)
    package = 'com.YoStarEN.AzurLane'
    b.foreground = package + '/com.manjuu.azurlane.MainActivity'
    for part in (b.snapshot, b.buttons, b.ui):
        part['package'] = package
    reader = make_oracle(b)
    reader.fingerprint = replace(reader.fingerprint, package=package, component=b.foreground)
    return b, reader


@pytest.mark.parametrize('change', [
    ('Fleet 1', '第一舰队'), ('Fleet 1', 'Fleet 7'), ('Fleet 2', 'Submarine 2'),
    ('Submarine 1', 'Fleet 1'), ('Submarine 1', 'Submarine 0'),
    ('Escort(42)', '道中(42)'), ('SS(17)', 'SS(?)'), ('Flagship(55)', 'Escort(55)'),
])
def test_mismatched_identity_or_cost_is_not_guessed(change):
    b, reader = formation(change)
    with pytest.raises(SemanticGateClosed):
        reader.campaign_fleet_selection_state('12-4')
    assert not b.taps


def test_main_row_is_not_a_fixed_hard_slot():
    b, reader = formation(('Fleet 2', 'Fleet 5'))
    s = reader.campaign_fleet_selection_state('12-4')
    assert [row.selected_fleet for row in s.rows] == [1, 5, 1]
    assert (s.mob_oil_cost, s.boss_oil_cost, s.submarine_oil_cost) == (42, 55, 17)
    assert not s.hard_mode and not b.taps


@pytest.mark.parametrize('case', ['ok', 'changed', 'split', 'truncated', 'unbound', 'other-map', 'replaced'])
def test_restart_from_inherited_fleet_page_never_selects_or_sails(monkeypatch, case):
    b, reader = formation()
    runtime = NS(package=reader.fingerprint.package, component=b.foreground)
    handle = NS(pid=b.snapshot['pid'], foreground_component=b.foreground_component)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=reader))
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)

    def frame():
        for obj in (b.snapshot, b.buttons, b.ui):
            obj['generation'] += 1
        if case == 'changed' and b.snapshot['generation'] > 11:
            next(t for t in b.ui['texts'] if t['text'] == 'Fleet 2')['text'] = 'Fleet 5'
        # Each startup_frame owns its own pair, including later typed reads.
        frozen = deepcopy(b)
        probe = make_oracle(frozen)
        probe.fingerprint = reader.fingerprint
        probe._tap = Mock(side_effect=AssertionError('startup must not dispatch'))
        s, ui = probe.read_state(), probe.read_ui_state()
        if case == 'split':
            ui = replace(ui, generation=s.generation + 1)
        if case == 'truncated':
            ui = replace(ui, image_truncated=True)
        if case == 'replaced':
            ui = replace(ui, snapshot={**ui.snapshot, 'pid': handle.pid + 1})
        return probe, s, ui

    bridge = NS(pid=handle.pid, verify_environment=Mock(), frame=frame)
    profile = NS(bridge=bridge, native_schedule=True, server='Washington', verified_pid=None)
    stage = {'unbound': None, 'other-map': '12-3'}.get(case, '12-4')
    if case == 'ok':
        result = module.verify_running_client(runtime, session, handle.pid, en_profile=profile, main_stage=stage)
        assert result['mode'] == 'restart' and result['inherited'] == 'main-formation'
        assert result['generations'] == [11, 12]
    else:
        with pytest.raises(RuntimeError):
            module.verify_running_client(runtime, session, handle.pid, en_profile=profile, main_stage=stage)
    assert profile.verified_pid is None and not b.taps and not b.swipes
