"""A daily checkout can lead into File Zones even when Archive is disabled."""
import ast
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from tests.alas_test_source import patched_alas_root


def native_finish():
    source = patched_alas_root() / "module/os/tasks/daily.py"
    fn, = (node for node in ast.walk(ast.parse(source.read_text(encoding="utf-8-sig")))
           if isinstance(node, ast.FunctionDef) and node.name == "os_finish_daily_mission")
    scope = {"logger": Mock()}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), str(source), "exec"), scope)
    return scope[fn.name]


@pytest.mark.parametrize("case", ["empty", "exit-failed", "room-changed", "ordinary", "active",
                                  "unproven", "combat", "archive", "no-semantic", "false-count"])
def test_no_second_daily_checkout_after_an_empty_file_search(case):
    session = Mock()
    session.operation_siren_auto_search_completed_empty.return_value = case != "unproven"
    session.operation_siren_retained_archive.return_value = case != "active"
    if case == "room-changed":
        session.operation_siren_retained_archive.side_effect = SemanticGateClosed("room changed")
    pin = "pinned_at_mission_zone" if case == "ordinary" else "pinned_at_archive_zone"
    native = Mock(
        os_get_next_mission=Mock(side_effect=[pin, False]),
        run_auto_search=Mock(return_value={"combat": 1, "false-count": False}.get(case, 0)),
        device=NS(semantic_adapter=None if case == "no-semantic" else session),
        config=Mock(task=NS(command="OpsiArchive" if case == "archive" else "OpsiDaily")),
    )
    if case == "exit-failed":
        native.map_exit.side_effect = SemanticGateClosed("not returned")
    finish = native_finish()
    if case == "empty":
        with pytest.raises(AlasSemanticActionDeferred, match="已退出并延后大世界日常"):
            finish(native)
    elif case in ("exit-failed", "room-changed"):
        with pytest.raises(SemanticGateClosed, match="not returned|room changed"):
            finish(native)
    else:
        assert finish(native) == 1
    native.run_auto_search.assert_called_once_with(True, None)
    assert native.map_exit.call_count == int(case in ("empty", "exit-failed"))
    if case in ("empty", "exit-failed", "room-changed"):
        native.os_get_next_mission.assert_called_once()
        native.handle_after_auto_search.assert_not_called()
    else:
        assert native.os_get_next_mission.call_count == 2
        native.handle_after_auto_search.assert_called_once_with()
