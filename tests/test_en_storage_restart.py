"""Native EN research may inspect the linked storage bar, never replay an old item."""
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest

from alas_headless.adapter.en_capacity import inherited_material_page
from alas_headless.adapter.en_restart import EnRestart, COMPONENT, PACKAGE
from alas_headless.instances import device
from alas_headless.oracle.transport import AdbObserverBridge
from alas_headless.semantic_oracle import SemanticGateClosed
from tests.semantic_support.observer_fixtures import make_button, make_buttons, make_image, make_toggle, make_ui
from tests.test_original_scheduler_strategy_copy import module
from tests.test_storage_scrollbar_input_observation import routing
from tests.test_storage_scrollbar_observation import storage


ROOT = 'UICamera/Canvas/UIMain/StoreHouseUI(Clone)/adapt/item_scrollview/'
TOP = 'OverlayCamera/Overlay/UIMain/'
BACK = TOP + 'blur_panel/adapt/top/back_btn'


def test_english_tech_pack_never_opens_a_dialog_that_requires_chinese_fields():
    from alas_headless import AlasSemanticSession, AlasSemanticUnmapped
    from alas_headless.console.receipts import _deferred_reason
    from tests.test_game_tips_loading_presence import host

    backend, reader, adapter = host(fixture='storage-bottom-items-r37.json')
    reader.fingerprint = replace(reader.fingerprint, package=PACKAGE, component=COMPONENT)
    backend.foreground = COMPONENT
    for doc in (backend.snapshot, backend.buttons, backend.ui):
        doc['package'] = PACKAGE
    session = AlasSemanticSession.__new__(AlasSemanticSession)
    session.open = lambda: adapter
    with pytest.raises(AlasSemanticUnmapped, match='美服科技箱') as failure:
        session.storage_box_candidate(1)
    assert not backend.taps and not backend.swipes
    error = dict(type='AlasSemanticUnmapped', message=str(failure.value))
    reason = _deferred_reason('research', 'capability-unavailable', error)
    assert '美服科技箱' in reason and '未打开' in reason
    error['message'] += ' private'
    assert 'private' not in _deferred_reason('research', 'capability-unavailable', error)


@pytest.mark.parametrize('case', ['offscreen', 'on-screen', 'hit', 'duplicate-id', 'foreign', 'remount'])
def test_bottom_grid_recognizes_only_stable_offscreen_recycled_cells(case):
    def observed(generation, changed):
        b, reader = material(generation)
        path = ROOT + 'item_grid/-1'
        if changed and case == 'foreign':
            path = 'another/owner/item_grid/-1'
        cell = make_button('-1', path, y=120 if changed and case == 'on-screen' else 810,
                           raycast_top=True if changed and case == 'hit' else None)
        buttons = b.buttons['buttons']
        buttons.extend([dict(cell, instance_id=-4),
                        dict(cell, instance_id=({'duplicate-id': -4, 'remount': -8}.get(case, -5)
                                               if changed else -5))])
        b.buttons['button_count'] = len(buttons)
        key = inherited_material_page(reader, reader.read_state(), reader.read_ui_state())
        assert not b.taps and not b.swipes
        return key
    first = observed(10, False)
    assert first
    assert (first == observed(11, True)) is (case == 'offscreen')


def material(gen=10, change=None):
    b, reader = storage()
    buttons = [dict(make_button('back_btn', BACK, raycast_top=change != 'covered'), instance_id=-1),
               dict(make_button('0', ROOT + 'item_grid/0'), instance_id=-2)]
    if change == 'other':
        buttons.append(make_button('extra', 'another/owner'))
    if change == 'duplicate':
        buttons.append(dict(buttons[0]))
    if change == 'selection':
        buttons.append(make_button('confirm_button', TOP + 'topItems/adapt/select_panel/confirm_button'))
    b.buttons = make_buttons(buttons, generation=gen)
    b.snapshot['generation'] = gen
    images = [make_image(ROOT + 'item_grid/0/icon', 'item')]
    if change == 'popup':
        images.append(make_image(TOP + 'Msgbox(Clone)/window', 'popup'))
    toggles = [make_toggle(TOP + 'topItems/adapt/bottom_back/types/' + k,
                           checked=k == ('weapon' if change == 'equipment' else 'material'))
               for k in ('material', 'weapon', 'design')]
    scroll = b.ui['storage_scroll']
    b.ui = make_ui([], toggles, images, generation=gen)
    b.ui['storage_scroll'] = scroll
    if change == 'remount':
        scroll['scrollbar']['controls'][1]['instance_id'] = 77
    if change == 'incomplete':
        b.ui['image_truncated'] = True
    if change == 'drift':
        b.ui['generation'] += 1
    if change == 'ambiguous-id':
        buttons[1]['instance_id'] = -1
    b.foreground = COMPONENT
    reader.fingerprint = replace(reader.fingerprint, package=PACKAGE, component=COMPONENT)
    for doc in (b.snapshot, b.buttons, b.ui):
        doc['package'] = PACKAGE
    return b, reader


def observer():
    profile = EnRestart('serial', 'Washington', 'a'*40, {}, native_schedule=True)
    bridge = profile.make_bridge('serial', PACKAGE)
    profile.verified_pid = bridge.pid = 1234
    bridge.package_pid = lambda: 1234
    bridge.foreground_component = lambda: COMPONENT
    return profile, bridge


def test_native_request_only_observes_storage_receiver():
    profile, bridge = observer()
    b, reader = material()
    original = reader._request

    def response(line):
        assert line == 'GET /v1/storage-scrollbar-input 1260.000 125.000\n'
        for doc in (b.snapshot, b.buttons, b.ui):
            doc['generation'] += 1
        b.ui['storage_scroll']['scrollbar']['input'] = routing(b)
        return dict(status='ok', scope='read-only-storage-scrollbar-input')

    reader._request = lambda line: bridge.request(line) if 'scrollbar-input' in line else original(line)
    with patch.object(AdbObserverBridge, 'request', side_effect=response) as call, \
            profile.daily_command('Research', 'research', {'Scheduler': {'Command': 'Research'}}), \
            patch('alas_headless.adapter.task_lifecycle.current_semantic_task', return_value='research'):
        proof = reader.storage_scrollbar_input_proof((1260, 125))
        assert proof.owned and proof.generation == 11
        assert call.call_count == 1
    assert not b.taps and not b.swipes


@pytest.mark.parametrize('case', ['unverified', 'wrong-pid', 'wrong-app', 'other-task', 'inactive',
                                  'probe', 'wrong-endpoint', 'negative', 'offscreen', 'nan', 'extra'])
def test_no_storage_query_outside_exact_task_and_verified_process(case):
    profile, bridge = observer()
    profile.active_command = 'research'
    line = 'GET /v1/storage-scrollbar-input 1260.000 125.000\n'
    if case == 'inactive':
        profile.active_command = None
    if case == 'unverified':
        profile.verified_pid = 456
    if case == 'wrong-pid':
        bridge.package_pid = lambda: 456
    if case == 'wrong-app':
        bridge.foreground_component = lambda: 'elsewhere'
    if case == 'probe':
        profile.native_schedule = False
    if case == 'wrong-endpoint':
        line = line.replace('storage-', 'retirement-')
    if case in ('negative', 'offscreen', 'nan'):
        line = line.replace('125.000', {'negative': '-1.000', 'offscreen': '720.000', 'nan': 'nan'}[case])
    if case == 'extra':
        line += 'GET /v1/ui\n'
    with patch.object(AdbObserverBridge, 'request') as call, \
            patch('alas_headless.adapter.task_lifecycle.current_semantic_task',
                  return_value='daily' if case == 'other-task' else 'research'):
        with pytest.raises(SemanticGateClosed):
            bridge.request(line)
        call.assert_not_called()


@pytest.mark.parametrize('change', [None, 'covered', 'duplicate', 'other', 'selection', 'popup', 'remount',
                                    'equipment', 'incomplete', 'drift', 'ambiguous-id'])
def test_inherited_material_page_requires_two_settled_matching_frames(monkeypatch, change):
    first, a = material()
    second, b = material(11, change)
    stream = iter([a, b])

    def frame():
        r = next(stream)
        return r, r.read_state(), r.read_ui_state()

    assert inherited_material_page(a, a.read_state(), a.read_ui_state())
    runtime = NS(package=PACKAGE, component=COMPONENT)
    session = NS(runtime_handle=NS(pid=1234, foreground_component=lambda: COMPONENT),
                 open=lambda: NS(oracle=b))
    profile = NS(native_schedule=True, server='en-3', events=[],
                 bridge=NS(pid=1234, frame=frame, verify_environment=lambda: None))
    monkeypatch.setattr(device, 'current_pid', lambda _: 1234)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    if change is None:
        result = module.verify_running_client(runtime, session, 1234, en_profile=profile)
        assert result['mode'] == 'restart' and result['inherited'] == 'storage-material'
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            module.verify_running_client(runtime, session, 1234, en_profile=profile)
    assert not first.taps and not second.taps and not first.swipes and not second.swipes
