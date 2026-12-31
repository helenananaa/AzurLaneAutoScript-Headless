"""A protective stop must be recognizable without publishing local diagnostics."""
from copy import deepcopy

import pytest

from alas_headless.console.files import Bundle
from alas_headless.console.receipts import Session, _summary
from alas_headless.recovery_policy import protective_stop_detail, SCHEMA
from alas_headless.recovery_replay import _web_event
from tests.test_operator_console import instance, read, write, publish


def closed_task():
    return {"selected_task": "Hard", "command": "hard", "terminal": True, "return": None,
            "native_error": {"type": "SemanticGateClosed", "message": "PRIVATE_USER_RECEIPT"},
            "exception": {"type": "SystemExit", "traceback": "PRIVATE_USER_TRACE"},
            "recovery": dict(schema=SCHEMA, task="Hard", command="hard", cause="SemanticGateClosed",
                             stopping=False, handle_errors=True, classified=False, uncertain=False, pending=False,
                             units=1, generation=25, dispatches=1, samples=[], probe_failed=False,
                             decision="effect-unverified")}


@pytest.mark.parametrize("inputs,reason", [
    ({}, "操作结果待核实"),
    (dict(uncertain=True), "输入结果待核实"),
    (dict(pending=True), "未完成的交易"),
    (dict(units=0, decision="unclassified"), "无法确认异常仅影响当前任务"),
    (dict(stopping=True, decision="stopping"), "退出前发生异常"),
    (dict(handle_errors=False, decision="disabled"), "错误处理未启用"),
])
def test_summary_history_and_replay_explain_the_same_refusal(instance, inputs, reason):
    output, _ = publish(instance)
    data = read(output)
    task = data["tasks"][0]
    task.update(closed_task())
    task["recovery"].update(inputs)
    data.update(passed=False, error=dict(type="SystemExit", message="PRIVATE_USER"))
    write(output, data)
    report = _summary(Session.read(Bundle.load(instance.directory)[0]), (1,))
    event = dict(decision=task["recovery"]["decision"])
    _web_event(task, event, {"Hard": "困难"}, None)
    assert report.state == "failed" and report.failed == 1 and report.deferred == 0
    assert reason in report.detail and reason in report.history[0] and reason in event["detail"]
    assert "当前模板" in report.detail and "PRIVATE" not in str((report, event))
    assert not report.isolated_tasks


@pytest.mark.parametrize("kind", ["foreign", "mismatch", "continued", "no-exception", "tampered", "schema"])
def test_no_invented_protective_stop_reason(kind):
    task = closed_task()
    if kind == "foreign":
        task["selected_task"] = "Research"
    if kind == "mismatch":
        task["recovery"]["decision"] = "stopping"
    if kind == "continued":
        task["return"] = True
    if kind == "no-exception":
        task.pop("exception")
    if kind == "tampered":
        task["native_error"]["type"] = "PRIVATE"
    if kind == "schema":
        task["recovery"]["schema"] = "other"
    assert protective_stop_detail(task) == ""
    event = {"decision": "mismatch"}
    _web_event(task, event, {}, None)
    assert "detail" not in event


@pytest.mark.parametrize("extra, expected", [
    (dict(cause="uncertain-dispatch"), "输入结果待核实"),
    (dict(cause="invalid-recovery"), "恢复记录不完整"),
    (dict(error="PRIVATE"), "无法确认报错任务已停用"),
    (dict(distinct=3), "3 个任务达到失败阈值"),
    (dict(distinct=1), "未开启单任务隔离"),
    (dict(cause="SemanticSnapshotStale"), "3 次无法稳定读取游戏状态"),
])
def test_template_stop_is_distinct_from_disabling_a_single_task(extra, expected):
    row = dict(terminal=True, selected_task="Hard", failure_isolation=dict(
        action="stop_all", task="Hard", attempts=3, window_seconds=1800, **extra))
    assert expected in protective_stop_detail(row) and "PRIVATE" not in protective_stop_detail(row)
    isolated = deepcopy(row)
    isolated["failure_isolation"]["action"] = "disabled"
    assert protective_stop_detail(isolated) == ""
