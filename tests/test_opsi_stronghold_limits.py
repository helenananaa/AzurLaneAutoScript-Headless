"""Managed stronghold travel is restricted to the selected room and friendly ports."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.semantic.session_opsi import SessionOpsiPorts
from alas_headless.adapter.task_lifecycle import semantic_task_scope
from tests.test_globe_stronghold_decoration import stronghold


def session():
    port = SessionOpsiPorts()
    port.package = "com.bilibili.azurlane"
    record = {"command": "opsi_stronghold"}
    port.opsi_current_record = lambda: record
    port.opsi_limits = SimpleNamespace(stronghold_cycles=1)
    port.opsi_stronghold_granted = True
    port.action_ledger = Mock()
    port.action_ledger.allowed.return_value = False
    port.open = Mock()
    port._opsi_exchange_frame = Mock()
    return port, record


def test_must_match_original_type_hazard_and_name_on_the_input_frame():
    for zone, pin in [("西北航道E", ("安全海域", 7)), ("西北航道E", ("塞壬要塞", 6)),
                      ("西北航道A", ("塞壬要塞", 7))]:
        backend, reader = stronghold()
        with pytest.raises(SemanticGateClosed, match="pinned"):
            reader.click_operation_siren_globe_zone_enter(zone, expected_pin=pin)
        assert not backend.taps


def test_only_selected_room_and_friendly_return_port_are_available():
    s, record = session()
    with semantic_task_scope(Mock(), "opsi_stronghold"):
        enter = s.open().click_operation_siren_globe_zone_enter
        with pytest.raises(SemanticGateClosed):
            s.click_operation_siren_globe_zone_enter("西北航道E")
        s.operation_siren_select_stronghold("西北航道E")
        for name in (None, "西北航道A"):
            with pytest.raises(SemanticGateClosed):
                s.click_operation_siren_globe_zone_enter(name)
        with pytest.raises(SemanticGateClosed):
            s.operation_siren_select_stronghold("西北航道E")
        assert not s.opsi_stronghold_granted and not enter.called
        s.click_operation_siren_globe_zone_enter("西北航道E")
        enter.assert_called_once_with("西北航道E", expected_pin=("塞壬要塞", 7))
        reader = s._opsi_exchange_frame()
        reader.operation_siren_state.return_value.zone_name = "西北航道E-塞壬要塞海域"
        reader.operation_siren_stronghold_percentage.return_value = 0
        assert s.operation_siren_stronghold_percentage() == 0
        with pytest.raises(SemanticGateClosed):
            s.click_operation_siren_globe_zone_enter("西北航道E")
        with pytest.raises(SemanticGateClosed):
            s.operation_siren_finish_stronghold(True)
        s.click_operation_siren_globe_zone_enter("直布罗特")
        enter.assert_called_with("直布罗特", expected_pin=("普通海域", 1))
        reader.operation_siren_state.return_value.zone_name = "直布罗特"
        s.operation_siren_finish_stronghold(True)
        assert record["opsi_stronghold"]["verified"]


def test_resume_requires_same_room_and_never_reports_partial_clear():
    s, record = session()
    s.opsi_stronghold_granted = False
    reader = s._opsi_exchange_frame()
    room = reader.operation_siren_state.return_value
    room.zone_name = "西北航道E-塞壬要塞海域"
    reader.operation_siren_stronghold_percentage.return_value = 80
    with semantic_task_scope(Mock(), "opsi_stronghold"):
        with pytest.raises(SemanticGateClosed):
            s.operation_siren_select_stronghold("西北航道E")
        with pytest.raises(SemanticGateClosed):
            s.operation_siren_select_stronghold("西北航道A", retained=80)
        with pytest.raises(SemanticGateClosed):
            s.operation_siren_select_stronghold("西北航道E", retained=60)
        s.operation_siren_select_stronghold("西北航道E", retained=80)
        room.zone_name = "直布罗特"
        for result in (True, False, None):
            with pytest.raises(SemanticGateClosed):
                s.operation_siren_finish_stronghold(result)
        assert record["opsi_stronghold"]["verified"] is False
        assert not s.open.called
