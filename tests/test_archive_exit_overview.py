"""The final File Zones overview owns the foreground until native ALAS closes it."""

from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter import task_lifecycle
from alas_headless.adapter.en_restart import COMPONENT, PACKAGE
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_text, make_oracle, make_ui


def overview(region, case='ok', generation=20):
    panel = 'OverlayCamera/Overlay/UIMain/WorldOverviewUI(Clone)/'
    level = 'LevelCamera/Canvas/LevelOrigin/top/adapt/'
    exit_button = make_button('exit_button', level + 'right_stage/btn_list/dock/exit_button', raycast_top=None)
    exit_button['instance_id'] = -234
    bg = make_button('bg', panel + 'bg', raycast_top=False if case == 'covered' else None)
    bg['instance_id'] = -333 if case == 'changed' else -332
    buttons = [make_button('back_button', level + 'top_stage/back_button', raycast_top=None),
               exit_button, bg]
    if case == 'duplicate':
        buttons.append(dict(bg))
    if case == 'dialog':
        buttons.append(make_button('bg', 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/bg'))
    label = 'Tap to Return ' if region == 'en' else '点击任意位置返回'
    texts = [make_text('Tap to Buy' if case == 'price' else label, panel + 'tip/Text')]
    if case == 'mixed':
        texts.append(make_text('Confirm', panel + 'tip/Text'))
    b = FakeBackend(buttons)
    b.ui = make_ui(texts)
    o = make_oracle(b)
    for part in b.snapshot, b.buttons, b.ui:
        part['generation'] = generation
        if region == 'en':
            part['package'] = PACKAGE
    if region == 'en':
        b.foreground = COMPONENT
        o.fingerprint = replace(o.fingerprint, package=PACKAGE, component=COMPONENT)
    if case == 'split':
        b.ui['generation'] += 1
    o.operation_siren_state = lambda: NS(zone_name='File Zones' if region == 'en' else '档案海域')
    return b, o


@pytest.mark.parametrize('region', ['cn', 'en'])
@pytest.mark.parametrize('case', ['ok', 'covered', 'duplicate', 'dialog', 'price', 'mixed', 'split'])
def test_overview_is_not_an_exit_question(region, case):
    b, o = overview(region, case)
    if case == 'ok':
        assert o.archive_overview_key()[-2:] == (-234, -332)
        for target in ('os/page/back', 'os/map/exit', 'os/map/globe'):
            assert any(rule.blocker_id == 'operation-siren-overview'
                       for rule in o._blocking_rules(o.read_state(), target))
        assert not o._blocking_rules(o.read_state(), 'os/world-overview/close')
        assert o.click_operation_siren_back().semantic_id == 'os/world-overview/close'
        assert len(b.taps) == 1
    else:
        assert o.archive_overview_key() is None
        with pytest.raises(SemanticGateClosed):
            o.click_operation_siren_world_overview()
        assert not b.taps


@pytest.mark.parametrize('region', ['cn', 'en'])
@pytest.mark.parametrize('case', ['ok', 'changed', 'stale', 'still-open', 'task'])
def test_return_waits_for_native_overview_then_the_new_map(monkeypatch, region, case):
    from tests.test_retained_file_zone import room
    _, first = overview(region)
    b, second = overview(region, case, 17 if case == 'stale' else 21)
    _, after = room('normal', generation=23)
    after._matches = lambda state, key: ()
    after.operation_siren_state = lambda: NS(zone_name='ordinary')
    monkeypatch.setattr(task_lifecycle, 'current_semantic_task',
                        lambda: 'opsi_daily' if case == 'task' else 'opsi_archive')
    frames = iter((first, second, second if case == 'still-open' else after))
    current = [first]
    a = AlasSemanticAdapter(first, package_gate=lambda: None, frame_observation_oracle=lambda: current[0],
                            input_frame_refresher=lambda: current.__setitem__(0, next(frames, second)))
    receipt = NS(semantic_id='os/archive/exit-confirm', generation=17)
    owner = first.archive_overview_key()[:3]
    key = a._observe_archive_exit(receipt, owner, allow_question=False)
    a._archive_exit_overview = 'opsi_archive', key, receipt, first.input_dispatch_count, float('inf')
    assert not a.appear('MAP_EXIT') and not a.operation_siren_map_visible()
    assert a.try_click_operation_siren_map_exit_confirm() is None
    assert a.appear('AUTO_SEARCH_REWARD')
    if case == 'ok':
        assert a.click('AUTO_SEARCH_REWARD').semantic_id == 'os/world-overview/close'
    else:
        with pytest.raises(SemanticGateClosed):
            a.click('AUTO_SEARCH_REWARD')
    assert a._archive_exit_overview is None
    assert len(b.taps) == int(case in ('ok', 'still-open'))
