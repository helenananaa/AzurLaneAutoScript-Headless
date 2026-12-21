"""The native scheduler revisits a partial overview only after work was done."""

import ast
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.alas_test_source import patched_alas_root


def daily():
    path = patched_alas_root() / "module/os/tasks/daily.py"
    node = next(n for n in ast.walk(ast.parse(path.read_text(encoding="utf8")))
                if isinstance(n, ast.FunctionDef) and n.name == "os_daily")
    scope = dict(logger=Mock(), validate_alas_opsi_daily_config=lambda **kwargs: SimpleNamespace(**kwargs))
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), scope)
    return scope["os_daily"]


@pytest.mark.parametrize("remaining,finished,exploring,enabled,revisit", [
    (5, 6, False, True, True),
    (3, 1, False, True, True),
    (0, 6, False, True, False),
    (3, 0, False, True, False),
    (3, 4, True, True, False),
    (3, 1, False, False, False),
    (None, 2, False, True, False),
])
def test_daily_batch_handoff(remaining, finished, exploring, enabled, revisit):
    config = SimpleNamespace(
        OpsiDaily_DoMission=True, OpsiDaily_UseTuningSample=False,
        task_call=Mock(return_value=enabled), task_delay=Mock(),
    )
    session = (SimpleNamespace(operation_siren_mission_overview_remaining=Mock(return_value=remaining))
               if remaining is not None else None)
    host = SimpleNamespace(
        config=config, device=SimpleNamespace(semantic_adapter=session), zone_init=Mock(),
        os_mission_overview_accept=Mock(side_effect=[True]), os_finish_daily_mission=Mock(return_value=finished),
        is_in_opsi_explore=Mock(return_value=exploring), os_port_mission=Mock(),
    )
    daily()(host)
    host.os_mission_overview_accept.assert_called_once_with()
    host.os_finish_daily_mission.assert_called_once_with()
    assert host.os_port_mission.call_count == int(exploring)
    if revisit or not enabled:
        config.task_call.assert_called_once_with('OpsiDaily', force_call=False)
    else:
        config.task_call.assert_not_called()
    if revisit:
        config.task_delay.assert_not_called()
    else:
        config.task_delay.assert_called_once_with(server_update=True)
