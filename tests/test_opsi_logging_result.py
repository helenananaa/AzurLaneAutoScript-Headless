"""Only the completed tower and its displayed change can request an input-free relogin."""
from types import SimpleNamespace as NS

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.instances import device
from alas_headless.oracle.opsi_logging import BUFF, GRID, logging_tower_result
from tests.semantic_support.observer_fixtures import (
    COMPONENT, PACKAGE, FakeBackend, make_button, make_image, make_oracle, make_text, make_ui,
)
from tests.test_original_scheduler_strategy_copy import module


def result_frame():
    root = 'LevelCamera/Canvas/LevelOrigin/top/'
    button = make_button('SVGlobalBuff(Clone)', BUFF, raycast_top=None)
    button['instance_id'] = -3
    backend = FakeBackend([button, make_button('back', root + 'WorldUI(Clone)/back', raycast_top=None)])
    text = BUFF + '/frame/buff_panel/info/'
    model = GRID + 'cell_1_15/attachments/event_1107/icon/model/xinxita(Clone)'
    backend.ui = make_ui([
        make_text('适应性调整-攻击', text + 'name'),
        make_text('245', text + 'value_before'), make_text('250', text + 'value'),
    ], images=[
        make_image(BUFF + '/frame/close', 'touch_to_continue'),
        make_image(BUFF + '/frame/titles/title', 'buff_up'),
        make_image(BUFF + '/frame/buff_panel/buff_bg/401', 'buff_401'),
        make_image(root + 'adapt/left_stage/other/fleet_bar/text_selected/x', '1'),
        *[make_image(model + tail, sprite) for tail, sprite in (
            ('', 'xinxita1'), ('/0', 'xinxita'), ('/2', 'xinxita2'),
            ('/3', 'xinxita3'), ('/4', 'xinxita4'))],
    ])
    backend.ui['operation_siren_map_state'] = dict(
        schema_version=1, status=1, stack_balanced=True, active=True, valid=True, truncated=False,
        map_id=1013, fleet_index=1, fleet_id=1, row=1, column=15, moving_known=True, moving=False)
    reader = make_oracle(backend)
    reader.operation_siren_local_map_visible = lambda: True
    return backend, reader


@pytest.mark.parametrize('case', ['ok', 'amount', 'icon', 'old', 'movement', 'other-fleet',
                                  'other-cell', 'unverified', 'sprite', 'truncated', 'missing',
                                  'duplicate', 'overlay', 'generation', 'wrong-owner', 'text'])
def test_only_verified_tower_can_report_an_increase(case):
    b, o = result_frame()
    ui = b.ui
    model = ui['operation_siren_map_state']
    if case == 'amount':
        ui['texts'][2]['text'] = '255'
    if case == 'icon':
        ui['images'][2]['sprite'] = 'buff_402'
    if case == 'old':
        for image in ui['images']:
            image['path'] = image['path'].replace('event_1107', 'event_1101')
    if case == 'movement':
        model['moving'] = True
    if case == 'other-fleet':
        model['fleet_index'] = 2
    if case == 'other-cell':
        model['column'] = 14
    if case == 'unverified':
        model['moving_known'] = False
    if case == 'sprite':
        ui['images'][0]['sprite'] = 'banner'
    if case == 'truncated':
        ui['image_truncated'] = True
    if case == 'missing':
        ui['images'].pop()
        ui['image_count'] -= 1
    if case in ('duplicate', 'overlay'):
        b.buttons['buttons'].append(make_button('cover', BUFF if case == 'duplicate' else 'overlay/other'))
        b.buttons['button_count'] += 1
    if case == 'generation':
        ui['generation'] += 1
    if case == 'wrong-owner':
        b.buttons['buttons'][0].pop('instance_id')
    if case == 'text':
        ui['texts'][0]['text'] = '适应性调整-恢复'
    if case == 'other-fleet':
        with pytest.raises(SemanticGateClosed):
            logging_tower_result(o, o.read_state(), o.read_ui_state())
    else:
        key = logging_tower_result(o, o.read_state(), o.read_ui_state())
        assert bool(key) == (case == 'ok')
    assert not b.taps and not b.swipes

@pytest.mark.parametrize('case', ['ok', 'moving', 'split', 'before', 'old-cell', 'wrong-fleet',
                                  'midstep', 'stuck', 'covered', 'vanished', 'legacy'])
def test_walk_timer_is_owned_by_alas_after_arrival_on_two_frames(case):
    from alas_headless import AlasSemanticAdapter
    from alas_headless.oracle.opsi_map import FleetBetweenCells

    b, o = result_frame()
    a = AlasSemanticAdapter(o, lambda: None, frame_observation_oracle=lambda: o)
    a._operation_siren_event_walk = (9, 'zone', (13, 20), 1, 'P2', None)
    model = b.ui['operation_siren_map_state']
    o.operation_siren_state = lambda: NS()
    o.operation_siren_map_overlay_present = lambda: False
    def geometry(zone, rows, columns):
        assert zone == 'zone' and (rows, columns) == (13, 20)
        if case == 'midstep':
            raise FleetBetweenCells('pending')
        return NS(current_fleet=0 if case == 'vanished' else 1,
                  generation=b.ui['generation'] + int(case == 'split'),
                  fleet_cells=((1, 'P1' if case == 'old-cell' else 'P2'),))
    o.operation_siren_map_geometry = geometry
    if case == 'moving':
        model['moving'] = True
    if case == 'legacy':
        b.ui.pop('operation_siren_map_state')
    if case == 'before':
        model['column'] -= 1
    if case == 'wrong-fleet':
        model['fleet_index'] = 2
    if case in ('split', 'wrong-fleet', 'vanished'):
        with pytest.raises(SemanticGateClosed):
            a.operation_siren_map_visible()
    else:
        assert not a.operation_siren_map_visible()
        assert not a.operation_siren_map_visible()
        if case == 'covered':
            o.operation_siren_map_overlay_present = lambda: True
            assert not a.operation_siren_map_visible()
            o.operation_siren_map_overlay_present = lambda: False
        if case != 'stuck':
            for doc in (b.snapshot, b.ui, b.buttons):
                doc['generation'] += 1
        assert a.operation_siren_map_visible() == (case in ('ok', 'legacy'))
    assert not b.taps and not b.swipes


@pytest.mark.parametrize('interrupt', ['unknown', 'between', 'offscreen', 'moving', 'malformed', 'changed-fleet'])
def test_transient_event_walk_loses_its_first_sample_and_requires_two_new_ones(interrupt):
    from alas_headless import AlasSemanticAdapter
    from alas_headless.oracle.opsi_map import FleetBetweenCells, OffscreenCellBoundsPending

    b, o = result_frame()
    a = AlasSemanticAdapter(o, lambda: None, frame_observation_oracle=lambda: o)
    a._operation_siren_event_walk = (9, 'zone', (13, 20), 1, 'P2', None)
    model = b.ui['operation_siren_map_state']
    o.operation_siren_state = lambda: NS()
    o.operation_siren_map_overlay_present = lambda: False

    def geometry(zone, rows, columns):
        if b.ui['generation'] == 11:
            if interrupt == 'between':
                raise FleetBetweenCells('walking')
            if interrupt == 'offscreen':
                raise OffscreenCellBoundsPending(11, ('T13',))
            raise AssertionError('no anchor inference from unknown movement')
        return NS(current_fleet=1, generation=b.ui['generation'], fleet_cells=((1, 'P2'),))

    o.operation_siren_map_geometry = geometry
    assert not a.operation_siren_map_visible()
    for generation in (11, 12, 13):
        for doc in (b.snapshot, b.buttons, b.ui):
            doc['generation'] = generation
        model.update(moving_known=True, moving=False)
        if generation == 11:
            if interrupt == 'unknown':
                model['moving_known'] = False
            if interrupt == 'moving':
                model['moving'] = True
            if interrupt in ('malformed', 'changed-fleet'):
                if interrupt == 'malformed':
                    model['moving_known'] = 0
                else:
                    model['fleet_index'] = 3
                with pytest.raises(SemanticGateClosed):
                    a.operation_siren_map_visible()
                break
        assert a.operation_siren_map_visible() == (generation == 13)
    assert not b.taps and not b.swipes


@pytest.mark.parametrize('case', ['ok', 'stopped', 'no-energy', 'pending', 'other-input', 'interrupted',
                                  'disabled', 'repeat', 'no-restarts', 'owner', 'no-handler'])
def test_verified_tower_defers_to_native_restart_once_without_clicks(tmp_path, case):
    from threading import Event
    from unittest.mock import Mock
    from alas_headless.adapter.managed_recovery import _Recovery
    from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
    from alas_headless.task_isolation import FailureIsolation

    b, o = result_frame()
    config = NS(Error_HandleError=case != 'no-handler', Error_SaveError=False, task=NS(command='Research'),
                data={}, task_call=Mock(return_value=case != 'disabled'))
    app = NS(stop_event=Event(), config=config, failure_record={})
    if case == 'stopped':
        app.stop_event.set()
    handle = NS(pid=1234, fingerprint_sha256='f', validate_input_process=Mock(), foreground_component=lambda: COMPONENT)
    adapter = NS(oracle=o, _require_frame_observation_oracle=lambda: o)
    session = NS(adapter=adapter, runtime_handle=handle, _frame_clock=NS())
    runtime = NS(package=PACKAGE, component=COMPONENT)
    actions = [dict(semantic_id='os/map/energy-submit/confirm', generation=6)]
    if case == 'no-energy':
        actions = []
    actions.append(dict(semantic_id='story/option/0', generation=9))
    if case == 'other-input':
        actions.append(dict(semantic_id='os/map/order', generation=9))
    record = dict(command='research', selected_task='Research', actions=actions, action_units={})
    logger = Mock()
    rec = _Recovery(app, session, runtime, record, tmp_path, logger, Exception)
    policy = FailureIsolation(None, None, logger)
    if case == 'pending':
        (tmp_path / 'opsi.pending.json').write_text('{}')
    if case == 'no-restarts':
        from time import monotonic
        policy.restart_requests = [monotonic(), monotonic()]
    if case == 'interrupted':
        o._uncertain_dispatch_number = 1
    def observe():
        frame = NS(pid=1234, generation=b.snapshot['generation'], scene_handle=1, age_ms=10,
                   fingerprint_sha256='x' if case == 'owner' else 'f',
                   projections=dict(buttons=b.buttons, ui=b.ui))
        session._frame_clock._current = frame
        rec.remember(frame)
    o._input_dispatch_count = len(actions)
    observe()
    assert 'logging_tower_result' not in record
    if case != 'repeat':
        for p in (b.snapshot, b.buttons, b.ui):
            p['generation'] += 1
    if case in ('ok', 'disabled', 'no-restarts'):
        with pytest.raises(AlasSemanticActionDeferred) as error:
            observe()
        rec.capture('research', error.value)
        record['return'] = None
        session.last_task_error = dict(type=type(error.value).__name__, message=str(error.value))
        session.last_task_outcome = dict(task='research', outcome='action-deferred')
        assert policy.finish(app, session, record) is None
        assert record['logging_tower_result']['generations'] == [10, 11]
        from alas_headless.recovery_replay import _decision
        saved = dict(record, native_error=session.last_task_error, task_outcome=session.last_task_outcome,
                     terminal=True)
        assert _decision(saved) == 'action-deferred'
        assert _decision(dict(saved, actions=actions[1:])) == 'mismatch'
        proof = saved['logging_tower_result']
        for edit in (dict(after=245), dict(generations=[10, 10]), dict(generations=[10]),
                     dict(energy_generation=9), dict(dispatches=0)):
            assert _decision(dict(saved, logging_tower_result={**proof, **edit})) == 'mismatch'
        if case == 'ok':
            assert record['recovery_step']['action'] == 'restart-requested'
        else:
            assert 'recovery_step' not in record
        if case != 'no-restarts':
            config.task_call.assert_called_once_with('Restart', force_call=False)
        else:
            config.task_call.assert_not_called()
    else:
        observe()
        assert 'logging_tower_result' not in record
        config.task_call.assert_not_called()
    assert not b.taps and not b.swipes


@pytest.mark.parametrize('case', ['ok', 'covered', 'changed', 'same', 'pid', 'foreground', 'regress'])
def test_startup_only_requests_restart_for_stable_receipt(monkeypatch, case):
    b, o = result_frame()
    def advance():
        for obj in (b.ui, b.snapshot, b.buttons):
            obj['generation'] += 1
    def sample():
        advance()
        return o.read_state()
    startup = NS(read_state=sample)
    def refresh():
        if b.snapshot['generation'] >= 13:
            if case == 'same':
                return
            if case == 'changed':
                b.buttons['buttons'][0]['instance_id'] -= 1
            if case == 'regress':
                for obj in (b.ui, b.snapshot, b.buttons):
                    obj['generation'] = 10
        if case == 'covered':
            b.ui['images'][0]['sprite'] = 'unknown'
        advance()
    runtime = NS(package=PACKAGE, component=COMPONENT)
    handle = NS(pid=1234, foreground_component=lambda: 'other' if case == 'foreground'
                and b.snapshot['generation'] >= 14 else COMPONENT)
    session = NS(runtime_handle=handle, refresh_frame=refresh,
                 open=lambda: NS(oracle=startup, _require_frame_observation_oracle=lambda: o))
    monkeypatch.setattr(device, 'current_pid', lambda _: 42 if case == 'pid' and b.snapshot['generation'] >= 14 else 1234)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    if case == 'ok':
        result = module.verify_running_client(runtime, session, 1234)
        assert result['mode'] == 'restart' and result['reason'] == 'inherited-logging-result'
        assert result['result_generations'] == [13, 14]
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            module.verify_running_client(runtime, session, 1234)
    assert not b.taps and not b.swipes
