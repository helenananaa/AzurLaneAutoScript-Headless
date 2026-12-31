"""The local map remains mounted under Akashi's shop on both clients."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.en_restart import COMPONENT, PACKAGE
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from alas_headless.oracle.opsi_merchant import HUD, ITEM, PANEL
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_ui,
)


def frame(gen=10, *, en=True, shop=True, change=None):
    controls = [
        make_button('back_button', HUD + 'top_stage/back_button', x=100, raycast_top=None),
        make_button('fleet_bar', HUD + 'left_stage/other/fleet_bar', raycast_top=None),
        make_button('off', HUD + 'right_stage/btn_list/auto_fight/off', x=800, raycast_top=None),
        make_button('Whuobi', HUD + 'top_stage/resources/WorldResPanel(Clone)/res/Whuobi'),
    ]
    if shop:
        controls += [
            dict(make_button('back_button', PANEL + 'top/title/back_button', x=200,
                             raycast_top=False if change == 'covered' else None), instance_id=-1),
            dict(make_button('item_tpl', ITEM, x=300, raycast_top=None), instance_id=-2),
            dict(make_button('item_tpl(Clone)', ITEM + '(Clone)', x=400, raycast_top=None),
                 instance_id={'duplicate-id': -2, 'remount': -4}.get(change, -3)),
        ]
        if change == 'duplicate':
            controls.append(dict(controls[4], instance_id=-6))
        if change == 'overlay':
            controls.append(make_button('modal', 'overlay/other'))
    backend = FakeBackend(controls)
    title = 'Méditerranée C - Safe Zone' if en else '陆间海C-安全海域'
    if change == 'loot':
        title = 'Méditerranée C - Abyssal Zone'
    if change == 'wrong-zone':
        title = 'Méditerranée D - Safe Zone'
    root = HUD + 'top_stage/'
    resource = root + 'resources/WorldResPanel(Clone)/res/'
    tile = 'LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/'
    event = tile + 'cell_2_4/attachments/event_1905/char/shadow'
    if change == 'unknown':
        event = event.replace('1905', '1903')
    sprites = [make_image(HUD + 'left_stage/other/fleet_bar/text_selected/x', '1'),
               make_image(event, 'wrong' if change == 'sprite' else 'shadow')]
    if change == 'second':
        sprites.append(make_image(event.replace('2_4', '2_6'), 'shadow'))
    if change == 'extra':
        sprites.append(make_image(event + '/extra', 'overlay'))
    backend.ui = make_ui([
        make_text(title, root + 'title/name'),
        make_text('100', resource + 'Whuobi/value'),
        make_text('10', resource + 'stamina/value'),
        make_text('MAX:200', resource + 'stamina/max_value'),
        make_text('0/200', resource + 'boss_progress/value'),
        make_text('DAILY:0/200', resource + 'boss_progress/max_value'),
        make_text('120', HUD + 'left_stage/bg/fleet/1/icon_bg/lv/Text'),
    ], images=sprites)
    backend.ui['operation_siren_map_state'] = dict(
        schema_version=1, status=1, stack_balanced=True, active=True, valid=True, truncated=False,
        map_id=1073, fleet_index=1, fleet_id=1, row=2, column=9 if change == 'far' else 5,
        moving_known=change != 'unverified', moving=change == 'moving')
    for part in (backend.snapshot, backend.buttons, backend.ui):
        part['generation'] = gen
        if en:
            part['package'] = PACKAGE
    if change == 'incomplete':
        backend.ui['image_truncated'] = True
    if change == 'drift':
        backend.ui['generation'] += 1
    reader = make_oracle(backend)
    if en:
        backend.foreground = COMPONENT
        reader.fingerprint = replace(reader.fingerprint, package=PACKAGE, component=COMPONENT)
    return backend, reader


def adapter_for(reader, *following):
    adapter = AlasSemanticAdapter(reader, lambda: None, frame_observation_oracle=lambda: reader)
    adapter._fresh_input_oracle = Mock(side_effect=following)
    return adapter


@pytest.mark.parametrize('en', [True, False])
def test_merchant_hides_the_map_but_is_not_a_completed_walk_or_failed_search(en):
    b, reader = frame(en=en)
    a = adapter_for(reader)
    assert a.appear('GOTO_MAIN') and a._goto_main_target() == 'os/shop/back'
    assert not a.appear('OS_CHECK') and not a.appear('AUTO_SEARCH_OS_MAP_OPTION_OFF')
    assert not a.appear('AUTO_SEARCH_OS_MAP_OPTION_ON')
    with pytest.raises(AlasSemanticActionDeferred, match='明石商店'):
        a.operation_siren_map_visible()
    with pytest.raises(AlasSemanticActionDeferred, match='明石商店'):
        a.operation_siren_auto_search_state()
    with pytest.raises(SemanticGateClosed):
        reader.click_operation_siren_back()
    with pytest.raises(SemanticGateClosed):
        reader.click('os/map/auto-search/off')
    assert not b.taps and not b.swipes


@pytest.mark.parametrize('change', ['duplicate', 'covered', 'moving', 'unverified', 'far', 'unknown',
                                     'incomplete', 'drift', 'duplicate-id', 'sprite', 'second',
                                     'extra', 'loot', 'overlay'])
def test_unrecognized_panel_never_authorizes_a_map_or_shop_return(change):
    b, reader = frame(change=change)
    a = adapter_for(reader)
    assert reader.operation_siren_field_merchant_key() is None
    if change == 'drift':
        # The live observer will reject a subsequent older state read.
        with pytest.raises(SemanticGateClosed, match='generation moved backwards'):
            a._goto_main_target()
        assert not b.taps
        return
    assert a._goto_main_target() is None and not a.appear('OS_CHECK')
    with pytest.raises(SemanticGateClosed):
        reader.click_operation_siren_back()
    assert not b.taps


@pytest.mark.parametrize('en', [True, False])
def test_native_home_closes_only_the_frontmost_shop_once_and_observes_the_same_zone(en):
    initial, before = frame(en=en)
    shop, ready = frame(11, en=en)
    fading, pending = frame(12, en=en)
    destination, after = frame(13, en=en, shop=False)
    a = adapter_for(before, ready, pending, after, after)
    receipt = a.click('GOTO_MAIN')
    assert receipt.semantic_id == 'os/shop/back' and receipt.generation == 11
    assert a.click('GOTO_MAIN') is receipt
    assert shop.taps == [(200, 360)] and not initial.taps and not fading.taps and not destination.taps


@pytest.mark.parametrize('gen,change', [(10, None), (11, 'remount'), (11, 'overlay'), (11, 'wrong-zone')])
def test_no_input_if_merchant_was_not_verified_again(gen, change):
    initial, before = frame()
    fresh, reader = frame(gen, change=change)
    with pytest.raises(AlasSemanticActionDeferred):
        adapter_for(before, reader).click('GOTO_MAIN')
    assert not initial.taps and not fresh.taps


def test_previous_exit_cannot_own_an_accepted_campaign_reentry():
    backend, reader = frame(shop=False)
    a = adapter_for(reader)
    prior = SimpleNamespace(semantic_id='os/exit/confirm', generation=3)
    a._operation_siren_exit_receipt = prior
    a._operation_siren_exit_handoff = prior, reader.input_dispatch_count
    accepted = SimpleNamespace(semantic_id='campaign-menu/os', generation=10)
    reader.click_campaign_os_entrance = Mock(side_effect=[SemanticGateClosed('not ready'), accepted])
    with pytest.raises(SemanticGateClosed):
        a.click('CAMPAIGN_MENU_GOTO_OS')
    assert a._operation_siren_exit_receipt is prior
    assert a.click('CAMPAIGN_MENU_GOTO_OS') is accepted
    assert a._operation_siren_exit_receipt is a._operation_siren_exit_handoff is None
    assert not backend.taps


@pytest.mark.parametrize('en', [True, False])
@pytest.mark.parametrize('change', [None, 'remount', 'overlay', 'wrong-zone', 'far', 'moving'])
def test_inherited_shop_requires_matching_advancing_frames_for_restart(monkeypatch, en, change):
    from alas_headless.instances import device
    from tests.test_original_scheduler_strategy_copy import module

    frames = [frame(gen, en=en, change=change if gen == (11 if en else 13) else None)
              for gen in (10, 11, 12, 13)]
    samples = iter(reader for _, reader in frames)
    reader = frames[0][1]
    runtime = SimpleNamespace(package=reader.fingerprint.package, component=reader.fingerprint.component)
    handle = SimpleNamespace(pid=1234, foreground_component=lambda: runtime.component)
    startup = SimpleNamespace(read_state=lambda: next(samples).read_state(),
                              operation_siren_globe_visible=lambda: False)
    session = SimpleNamespace(runtime_handle=handle, refresh_frame=lambda: None,
                              open=lambda: SimpleNamespace(oracle=startup, _require_frame_observation_oracle=lambda: next(samples)))

    def en_frame():
        current = next(samples)
        return current, current.read_state(), current.read_ui_state()

    bridge = SimpleNamespace(pid=1234, frame=en_frame, verify_environment=lambda: None)
    profile = SimpleNamespace(native_schedule=True, bridge=bridge, server='en-3', events=[])
    kw = {'en_profile': profile} if en else {'cn_server': 'selected'}
    monkeypatch.setattr(device, 'current_pid', lambda _: 1234)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    if not change:
        result = module.verify_running_client(runtime, session, 1234, **kw)
        assert result['mode'] == 'restart' and result['reason'] == 'verify-selected-server'
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            module.verify_running_client(runtime, session, 1234, **kw)
    assert not any(b.taps or b.swipes for b, _ in frames)


@pytest.mark.parametrize('change', [None, 'wrong-zone', 'remount'])
def test_missing_shop_return_confirmation_does_not_resubmit(monkeypatch, change):
    from alas_headless.adapter.semantic import opsi

    b, before = frame()
    shop, ready = frame(11)
    changed, pending = frame(12, change=change, shop=change != 'wrong-zone')
    a = adapter_for(before, ready, pending, pending)
    ticks = iter([0, 10, 20, 30])
    monkeypatch.setattr(opsi, 'time', SimpleNamespace(monotonic=lambda: next(ticks)))
    for _ in range(2):
        with pytest.raises(AlasSemanticActionDeferred, match='未重复点击'):
            a._return_from_operation_siren_merchant()
    assert shop.taps == [(200, 360)] and not b.taps and not changed.taps


def test_an_untyped_projection_cannot_authorize_closing_a_shop():
    b, reader = frame()
    reader.operation_siren_field_merchant_key = lambda: ('incomplete',)
    a = adapter_for(reader)
    assert a._goto_main_target() is None and not a.appear('GOTO_MAIN')
    with pytest.raises(AlasSemanticActionDeferred):
        a._return_from_operation_siren_merchant()
    assert not b.taps


@pytest.mark.parametrize('message,detail', [
    ('明石商店遮挡海域，未购买或点击底层地图，延后当前任务', '明石商店遮挡地图，未购买，'),
    ('明石商店返回后未确认原海域，未重复点击', '未确认明石商店返回结果，未重复点击，'),
    ('明石商店返回前状态未更新或身份变化，未点击', '未核实明石商店，未点击返回，'),
])
def test_merchant_delay_description_never_forwards_raw_errors(message, detail):
    from alas_headless.console.receipts import _deferred_reason
    error = dict(type='AlasSemanticActionDeferred', message=message)
    assert _deferred_reason('opsi_meowfficer_farming', 'action-deferred', error) == detail
    error['message'] += ' private'
    result = _deferred_reason('opsi_meowfficer_farming', 'action-deferred', error)
    assert result != detail and 'private' not in result
