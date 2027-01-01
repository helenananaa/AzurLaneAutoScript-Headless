"""Wait for a new Camera.update frame only for an otherwise identified offscreen grid."""

import ast
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.opsi_camera import installed_opsi_camera
from alas_headless.adapter.task_lifecycle import _current_task
from alas_headless.oracle.opsi_map import OffscreenCellBoundsPending
from alas_headless.runtime import bind_semantic_session, reset_semantic_session
from tests.test_campaign_native_camera_refresh import native_methods
from tests.test_semantic_oracle_opsi_map_geometry import setup_map


def moving_cell():
    backend, oracle = setup_map()
    cell = backend.ui['images'][2]
    cell['adb_point'] = dict(x=2467.276, y=52.362)
    cell['adb_bounds'] = None
    return backend, oracle, cell


@pytest.mark.parametrize('case', [
    'absent', 'collapsed', 'several', 'visible', 'inverted', 'wrong-zone', 'duplicate', 'lost',
    'nan', 'truncated', 'empty', 'covered', 'mixed', 'no-point', 'image-truncated',
])
def test_only_complete_topology_with_unpublished_offscreen_rectangle_can_be_refreshed(case):
    backend, oracle, cell = moving_cell()
    if case == 'collapsed':
        cell['adb_bounds'] = dict(left=2400, right=2400, top=0, bottom=60)
    elif case == 'several':
        backend.ui['images'][3].update(adb_point=dict(x=-10, y=500), adb_bounds=None)
    elif case == 'visible':
        cell['adb_point']['x'] = 400
    elif case == 'inverted':
        cell['adb_bounds'] = dict(left=3000, right=2400, top=0, bottom=60)
    elif case == 'wrong-zone':
        backend.ui['texts'][0]['text'] = '东北航道C'
    elif case == 'duplicate':
        backend.ui['images'].append(cell.copy())
        backend.ui['image_count'] += 1
    elif case == 'lost':
        backend.ui['images'].pop(0)
        backend.ui['image_count'] -= 1
    elif case == 'nan':
        cell['adb_point']['x'] = float('nan')
    elif case == 'truncated':
        cell['flags'] |= 0x10
    elif case == 'empty':
        for image in backend.ui['images'][:9]:
            image.update(adb_point=dict(x=-20, y=20), adb_bounds=None)
    elif case == 'covered':
        oracle._blocking_rules = lambda *_: ('loading',)
    elif case == 'mixed':
        backend.ui['generation'] += 1
    elif case == 'no-point':
        del cell['adb_point']
    elif case == 'image-truncated':
        backend.ui['image_truncated'] = True
    with pytest.raises(SemanticGateClosed) as caught:
        oracle.operation_siren_map_geometry('东北航道A', rows=3, columns=3)
    assert isinstance(caught.value, OffscreenCellBoundsPending) == (case in ('absent', 'collapsed', 'several'))
    assert not backend.taps and not backend.swipes


@pytest.mark.parametrize('case', [
    'recovered', 'persistent', 'wrong-session', 'other-task', 'rebound', 'unrelated-error',
    'input', 'armed', 'unbound', 'replaced', 'session-changed',
])
def test_native_update_owns_all_new_frames_and_its_timeout(case):
    class DetectionError(Exception):
        pass

    backend, oracle, cell = moving_cell()
    adapter = AlasSemanticAdapter(oracle, package_gate=lambda: None)
    session = NS(open=lambda: adapter, adapter=adapter)
    adapter._operation_siren_camera_geometry = object()
    delay = NS(start=lambda: delay, reached=lambda: True)
    timeout = NS(start=lambda: timeout, reached=Mock(side_effect=[False, True]))
    timer = Mock(side_effect=[timeout, delay])
    scope = dict(MapDetectionError=DetectionError, Timer=timer, logger=Mock())
    methods = native_methods()
    for name in ('_update_view', 'update'):
        exec(compile(ast.Module(body=[methods[name]], type_ignores=[]), '<installed-camera>', 'exec'), scope)

    class Camera:
        def _update_view(self):
            return scope['_update_view'](self)

        def _load_semantic_os_view(self):
            if case == 'unrelated-error':
                raise SemanticGateClosed('unexpected attachment')
            if case == 'input':
                oracle._mark_input_dispatched()
            if case == 'armed':
                adapter._operation_siren_map_swipe_intent = object()
            if case == 'rebound':
                self.device.semantic_adapter = object()
            if case == 'session-changed':
                session.adapter = object()
            self.observed = adapter.operation_siren_map_geometry('东北航道A', rows=3, columns=3)
            self.view = NS(center_offset=(.5, .5))

    def next_frame():
        for snapshot in (backend.snapshot, backend.ui, backend.buttons):
            snapshot['generation'] += 1
        if host.device.screenshot.call_count == 2 and case == 'recovered':
            cell['adb_bounds'] = dict(left=2399.944, top=27.597, right=2536.588, bottom=77.855)

    host = Camera()
    host.device = NS(semantic_adapter=object() if case == 'wrong-session' else session, screenshot=Mock(side_effect=next_frame))
    host._update_view_data = Mock()
    host.info_bar_count = Mock(side_effect=AssertionError('partial grid entered popup handling'))
    host._view_init = Mock(side_effect=AssertionError('pixel view'))
    before = Camera._update_view
    token = bind_semantic_session(object() if case == 'unbound' else session)
    command = _current_task.set('reward' if case == 'other-task' else 'opsi_meowfficer_farming')
    replacement = Mock()
    record = dict(command='opsi_meowfficer_farming')
    try:
        with installed_opsi_camera(Camera, session, DetectionError, record):
            if case == 'recovered':
                scope['update'](host)
                assert len(host.observed.cells) == 9
                assert host.observed.generation == backend.ui['generation']
                assert adapter._operation_siren_camera_geometry is host.observed
                host._update_view_data.assert_called_once()
            elif case == 'persistent':
                with pytest.raises(DetectionError, match='C1'):
                    scope['update'](host)
                assert timeout.reached.call_count == 2
            elif case == 'replaced':
                Camera._update_view = replacement
            else:
                with pytest.raises(SemanticGateClosed):
                    scope['update'](host)
            if case not in ('recovered', 'replaced', 'unrelated-error'):
                assert adapter._operation_siren_camera_geometry is None
    finally:
        _current_task.reset(command)
        reset_semantic_session(token)
    expected = 0 if case == 'replaced' else 2 if case in ('persistent', 'recovered') else 1
    refreshes = record.get('opsi_camera_refreshes', [])
    assert len(refreshes) == (1 if case == 'recovered' else 2 if case == 'persistent' else 0)
    if refreshes:
        assert refreshes[0]['cells'] == ['C1']
        assert refreshes[0]['generation'] == backend.ui['generation'] - 1
    assert host.device.screenshot.call_count == expected
    assert Camera._update_view is (replacement if case == 'replaced' else before)
    host.info_bar_count.assert_not_called()
    host._view_init.assert_not_called()
    if case != 'recovered':
        host._update_view_data.assert_not_called()
    assert not backend.taps and not backend.swipes


def test_native_walk_watchdog_uses_only_advancing_confirmed_cells(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "module.map.map_base", NS(location_ensure=lambda shape: shape))
    oracle = Mock()
    def frame(gen, cell):
        return NS(current_fleet=1, generation=gen, fleet_cells=((1, cell), (2, "D1")))
    oracle.operation_siren_map_geometry.side_effect = [
        frame(29165, "E3"), frame(29165, "E4"), SemanticGateClosed("between"),
        frame(29166, "E3"), frame(29167, "E4")]
    adapter = NS(_frame_or_live_observation_oracle=lambda: oracle)
    session = NS(open=lambda: adapter)

    class Camera:
        device = NS(semantic_adapter=session)
        zone = NS(cn="西大陆架D", shape=(7, 12))
        _load_semantic_os_view = _update_view = Mock()
        def get_walk_counter(self):
            raise AssertionError("unexpected pixel access")

    original = Camera.get_walk_counter
    camera = Camera()
    slot = bind_semantic_session(session)
    token = _current_task.set("opsi_explore")
    try:
        with installed_opsi_camera(Camera, session, RuntimeError, {"command": "opsi_explore"}):
            first = camera.get_walk_counter()
            for _ in range(3):
                assert camera.get_walk_counter() == first
            assert camera.get_walk_counter() != first
        assert Camera.get_walk_counter is original
        oracle.operation_siren_map_geometry.assert_called_with("西大陆架D", rows=13, columns=8)
    finally:
        _current_task.reset(token)
        reset_semantic_session(slot)
