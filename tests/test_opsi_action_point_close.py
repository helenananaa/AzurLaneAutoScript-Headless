from types import SimpleNamespace
from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from alas_headless.adapter.semantic.session_opsi import SessionOpsiPorts
from alas_headless.oracle.errors import SemanticGateClosed


@pytest.mark.parametrize('panel,local,globe,allowed', [
    (False, False, True, True),  # A ready globe need not have a selected pin.
    (False, True, False, True),
    (True, False, True, False),
    (False, False, False, False),  # Unknown/covered return surface stays closed.
])
def test_action_point_close_requires_panel_absence_and_known_return(
    monkeypatch, panel, local, globe, allowed
):
    monkeypatch.setattr('alas_headless.adapter.semantic.session_opsi.time.sleep', lambda _: None)
    receipt = SimpleNamespace(generation=10)
    oracle = SimpleNamespace(
        read_state=lambda: SimpleNamespace(generation=11),
        operation_siren_action_point_visible=Mock(return_value=panel),
        operation_siren_local_map_visible=Mock(return_value=local),
        operation_siren_globe_visible=Mock(return_value=globe),
    )
    adapter = SimpleNamespace(
        _operation_siren_map_ready=Mock(return_value=local),
        click_operation_siren_action_point_control=Mock(return_value=receipt),
        prepared_input_frame=lambda provider:nullcontext(),
        _require_frame_observation_oracle=lambda:oracle,
    )
    session = SimpleNamespace(refresh_frame=Mock(), open=lambda: adapter)
    if allowed:
        assert SessionOpsiPorts.click_operation_siren_action_point_control(session, False) is receipt
    else:
        with pytest.raises(SemanticGateClosed, match='panel did not close'):
            SessionOpsiPorts.click_operation_siren_action_point_control(session, False)
    adapter.click_operation_siren_action_point_control.assert_called_once_with(False)


@pytest.mark.parametrize('case', ['stale', 'loading', 'late', 'ambiguous'])
def test_ap_open_submits_once_and_waits_only_on_newer_frames(monkeypatch, case):
    monkeypatch.setattr('alas_headless.adapter.semantic.session_opsi.time.sleep', lambda _: None)
    first = SimpleNamespace(generation=10)
    panel = Mock()
    calls = 0

    def observe():
        nonlocal calls
        calls += 1
        if case != 'late' or calls < 20:
            raise SemanticGateClosed('loading' if case != 'ambiguous' else 'ambiguous')
        return panel

    frame = SimpleNamespace(
        read_state=lambda: SimpleNamespace(generation=10 if case == 'stale' else 11),
        operation_siren_action_point_state=observe,
    )
    adapter = SimpleNamespace(
        click_operation_siren_action_point_open=Mock(return_value=first),
        prepared_input_frame=lambda provider: nullcontext(),
        _require_frame_observation_oracle=lambda: frame,
    )
    session = SimpleNamespace(refresh_frame=Mock(), open=lambda: adapter)
    if case == 'late':
        assert SessionOpsiPorts.click_operation_siren_action_point_open(session) is first
        assert calls == 20
    else:
        with pytest.raises(SemanticGateClosed, match='did not open after one input'):
            SessionOpsiPorts.click_operation_siren_action_point_open(session)
        assert calls == (0 if case == 'stale' else 48)
    adapter.click_operation_siren_action_point_open.assert_called_once_with()


def test_ap_close_waits_past_stale_and_partly_mounted_map(monkeypatch):
    monkeypatch.setattr('alas_headless.adapter.semantic.session_opsi.time.sleep', lambda _: None)
    receipt = SimpleNamespace(generation=91)
    frame = SimpleNamespace(
        read_state=Mock(side_effect=[SimpleNamespace(generation=x) for x in (91, 92, 93, 94)]),
        operation_siren_action_point_visible=Mock(side_effect=[True, False, False]),
        operation_siren_local_map_visible=lambda: True,
    )
    adapter = SimpleNamespace(
        _operation_siren_map_ready=Mock(side_effect=[False, True]),
        click_operation_siren_action_point_control=Mock(return_value=receipt),
        prepared_input_frame=lambda provider: nullcontext(),
        _require_frame_observation_oracle=lambda: frame,
    )
    session = SimpleNamespace(refresh_frame=Mock(), open=lambda: adapter)
    assert SessionOpsiPorts.click_operation_siren_action_point_control(session, False) is receipt
    assert frame.read_state.call_count == 4
    adapter.click_operation_siren_action_point_control.assert_called_once_with(False)
