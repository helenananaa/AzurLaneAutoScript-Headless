"""Only the live observer may check a dispatched mission overflow command."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.instances import device
from alas_headless.oracle.mission import MissionOverflowUnconfirmed
from tests.semantic_support.observer_fixtures import (
    make_button, make_buttons, make_image, make_text, make_ui, offline_frame_session,
)
from tests.test_mission_overflow_prompt import PAGE, fixture
from tests.test_original_scheduler_strategy_copy import module as runner

AWARD = 'OverlayCamera/Overlay/UIMain/AwardInfoUI(Clone)'
PAGE_ROOT = 'UICamera/Canvas/UIMain/TaskScene(Clone)/'


def award(b, generation=14):
    pkg = b.snapshot['package']
    cell = AWARD + '/items/items_scroll/content/item_tpl(Clone)/bg/'
    page = PAGE_ROOT + 'blur_panel/adapt/top/back_btn'
    b.buttons = make_buttons([
        dict(make_button('back_btn', page, raycast_top=False), instance_id=-11),
        dict(make_button('close', AWARD + '/items/close'), instance_id=-12),
        make_button('AwardInfoUI(Clone)', AWARD, raycast_top=None),
        make_button('bg', cell[:-1], raycast_top=None),
    ], generation=generation)
    b.ui = make_ui([make_text('Oil', cell + 'name_mask/name'), make_text('500', cell + 'icon_bg/count')],
                   images=[make_image(cell + 'icon_bg/icon', 'oil')], generation=generation)
    for p in b.snapshot, b.buttons, b.ui:
        p.update(package=pkg, generation=generation, snapshot_monotonic_ns=generation * 100_000_000)


@pytest.mark.parametrize('en', [False, True])
@pytest.mark.parametrize('case', [
    'slow', 'still', 'same', 'regressed', 'new-box', 'pid', 'input', 'process', 'lost-page', 'unreadable', 'logger',
])
def test_only_live_postcondition_is_polled_once_input_is_sent(en, case):
    b, _ = fixture(en)
    b.buttons['buttons'][1]['instance_id'] = -12
    session, adapter, _, _ = offline_frame_session(b)
    adapter.begin_mission_reward(False, True)
    record = dict(command='reward', actions=[], native_taps=b.taps)
    warning = Mock(side_effect=OSError() if case == 'logger' else None)
    call = runner.recorded_click(adapter.click, lambda: record, [], session=session, warn=warning)
    waits = []

    def transition(seconds):
        waits.append(seconds)
        assert len(b.taps) == 1 and session._frame_clock.current_frame_id is None
        if case == 'same':
            return
        for p in b.snapshot, b.buttons, b.ui:
            p['generation'] += 1
        if case == 'slow' and len(waits) == 3:
            award(b)
        if case == 'regressed':
            b.snapshot['generation'] = b.buttons['generation'] = 9
        if case == 'new-box':
            b.buttons['buttons'][1]['instance_id'] = -120
        if case == 'pid':
            b.snapshot['pid'] += 1
        if case == 'input' and len(waits) == 1:
            adapter.oracle._mark_input_dispatched()
        if case == 'process':
            b.snapshot['scene_handle'] -= 1
        if case == 'lost-page':
            b.buttons = make_buttons([make_button('other', 'other')], generation=12)
            b.buttons['package'] = b.snapshot['package']
        if case == 'unreadable':
            b.buttons['truncated'] = True

    adapter.oracle._sleep = transition
    if case == 'slow':
        receipt = call('POPUP_CONFIRM_MISSION_REWARD')
        assert (receipt.generation, receipt.dismissed_generation) == (10, 14)
        assert len(waits) == 3 and len(record['actions']) == 1
        assert '已确认继续领取' in warning.call_args.args[0]
        assert not record.get('unconfirmed_mission_overflow')
    else:
        with pytest.raises(MissionOverflowUnconfirmed):
            call('POPUP_CONFIRM_MISSION_REWARD')
        assert not record['actions'] and 0 < len(waits) <= 19
        attempt = record['unconfirmed_mission_overflow']
        assert attempt['generation'] == 10 and not attempt['verified']
        assert attempt['overflow_items'] == ((('Specializ..', 250) if en else ('特装原型', 125)),)
        assert '结果未核实' in warning.call_args.args[0] and '已确认继续领取' not in warning.call_args.args[0]
        if case == 'logger':
            assert record['action_recording_errors'] == ['OSError']
    warning.assert_called_once()
    assert len(b.taps) == 1
    session.close()


@pytest.mark.parametrize('case', [
    'ok', 'duplicate', 'blocked', 'owner', 'foreign', 'changed', 'truncated', 'no-count',
    'unknown', 'stale', 'another', 'other-action',
])
def test_award_inherited_from_missions_can_only_request_restart(monkeypatch, case):
    b, reader = fixture(True)
    award(b)
    runtime = NS(package=reader.fingerprint.package, component=reader.fingerprint.component)
    handle = NS(pid=b.snapshot['pid'], foreground_component=lambda: runtime.component)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=reader))
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    monkeypatch.setattr(runner, 'time', NS(sleep=lambda _: None, monotonic=lambda: 1.))

    def sample():
        for p in b.snapshot, b.buttons, b.ui:
            p['generation'] += 1
            if case != 'stale':
                p['snapshot_monotonic_ns'] += 10
        if b.snapshot['generation'] == 16:
            buttons = b.buttons['buttons']
            if case == 'duplicate':
                buttons.append(buttons[1].copy())
            elif case == 'blocked':
                buttons[1]['raycast_top'] = False
            elif case == 'owner':
                buttons[0]['path'] = PAGE
            elif case == 'foreign':
                b.foreground = 'foreign'
            elif case == 'changed':
                buttons[1]['instance_id'] -= 1
            elif case == 'truncated':
                b.ui['image_truncated'] = True
            elif case == 'no-count':
                b.ui['texts'][1]['active_in_hierarchy'] = False
            elif case == 'unknown':
                buttons.append(make_button('other', 'foreign/unknown', raycast_top=None))
            elif case == 'another':
                b.ui['texts'][1]['text'] = '600'
            elif case == 'other-action':
                buttons[0]['raycast_top'] = True
            b.buttons['button_count'] = len(buttons)
        return reader, reader.read_state(), reader.read_ui_state()

    bridge = NS(verify_environment=Mock(), pid=handle.pid, frame=Mock(side_effect=sample))
    profile = NS(bridge=bridge, native_schedule=True, server='Washington', verified_pid=None)
    if case == 'ok':
        result = runner.verify_running_client(runtime, session, handle.pid, en_profile=profile)
        assert result['mode'] == 'restart' and result['reason'] == 'inherited-mission-award'
        assert result['generations'] == [15, 16]
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            runner.verify_running_client(runtime, session, handle.pid, en_profile=profile)
    assert not b.taps and profile.verified_pid is None
