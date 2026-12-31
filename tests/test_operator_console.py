"""Managed console regressions with local files, fake processes and no Android access."""

import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from contextlib import suppress
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from alas_headless.console import control
from alas_headless.console.files import Bundle, ConsoleError
from alas_headless.console.receipts import Session
from alas_headless.console.service import ROOT, ManagedInstance
from alas_headless.tui.__main__ import main

windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows/WSL managed operator")
SERIAL = "127.0.0.1:53901"
SWITCH = [{"path": "Hard.Scheduler.Enable", "value": False}]


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def instance(tmp_path):
    directory = tmp_path / "bundle 日用"
    root = tmp_path / "test ALAS"
    write(
        directory / "manifest.json",
        {
            "scheduler_managed": True,
            "runtime_config": "runtime-config.json",
            "scheduler_config": "profile",
            "scheduler_seed": "unused",
            "alas_root": str(root),
            "python": sys.executable,
            "scheduler_stop_local": "23:59",
            "observer": {"revision": "example"},
            "scheduler_budgets": [
                "ALAS_SEMANTIC_MISSION_CLAIM_BUDGET=1",
                "ALAS_SEMANTIC_SHOP_PURCHASE_BUDGET=0",
            ],
        },
    )
    write(
        directory / "runtime-config.json",
        {
            "serial": SERIAL,
            "package": "test.package",
            "backend": "redroid",
            "container_engine": "linux-docker" if sys.platform == "linux" else "wsl-docker",
        },
    )
    config = {
        "Alas": {
            "Emulator": {"Serial": SERIAL, "PackageName": "test.package"},
            "Error": {"OnePushConfig": "sensitive"},
        }
    }
    args = {"Alas": {"Error": {"OnePushConfig": {"type": "input"}}}}
    for name in ("Commission", "Hard", "Reward", "Research", "Restart", "Main", "Exercise"):
        config[name] = {
            "Scheduler": {
                "Enable": name != "Main",
                "Command": name,
                "NextRun": "2020-01-01 12:45:00" if name == "Hard" else "2100-01-01 00:00:00",
            }
        }
        args[name] = {
            "Scheduler": {
                "Enable": {"type": "lock" if name in {"Commission", "Reward", "Research"} else "state" if name == "Restart" else "checkbox"},
                "NextRun": {"type": "datetime"},
                "Command": {"type": "input", "display": "hide"},
            }
        }
    config["Commission"]["Commission"] = {"DoMajorCommission": False}
    config["Research"]["Research"] = {"UseCube": "do_not_use", "UsePart": "do_not_use"}
    config["Exercise"]["Exercise"] = {"ExerciseStrategy": "sun0"}
    args["Exercise"]["Exercise"] = {"ExerciseStrategy": {"type": "select", "option": ["sun0", "sat0"]}}
    config["Hard"]["Storage"] = {"secret": "private-data"}
    config["Hard"]["Hard"] = {"HardStage": "12-4", "HardFleet": 1}
    args["Hard"]["Storage"] = {"secret": {"type": "input"}}
    write(root / "config/profile.json", config)
    write(root / "module/config/argument/args.json", args)
    write(root / "module/config/argument/menu.json", {"Farm": {"tasks": ["Hard", "Main", "Hard"]}})
    write(root / "module/config/i18n/zh-CN.json", {"Task": {"Hard": {"name": "困难"}}})
    return ManagedInstance("日用", directory)


def publish(instance, *, done=True, config="profile", stem="operator-one"):
    receipt = instance.directory / (stem + ".json")
    stop = Path(str(receipt) + ".stop")
    data = {
        "schema": "alas-headless.original-scheduler-live/v1",
        "run_config": config,
        "stop_file": str(stop),
        "serial": SERIAL,
        "terminal": done,
        "passed": done,
        "project": {"cleanup_completed": done},
        "stop_at": "2026-01-01T10:41:00+08:00",
        "tasks": [
            {
                "command": "hard",
                "selected_task": "Hard",
                "started_at": 1770000000,
                "terminal": done,
                "return": True if done else None,
            }
        ],
    }
    write(receipt, data)
    write(
        instance.directory / "operator-current.json",
        {
            "output": str(receipt),
            "stop_file": str(stop),
            "pid": os.getpid(),
            "serial": SERIAL,
            "run_config": config,
        },
    )
    return receipt, stop


@pytest.mark.parametrize("case", [
    "oil", "oil-partial", "oil-invalid", "delayed", "wrong_command", "other", "past", "invalid", "inactive",
    "malformed", "no_duration", "error", "returned", "disabled",
])
def test_history_only_shows_verified_native_deferrals(instance, case):
    output, _ = publish(instance)
    data = read(output)
    task = data["tasks"][0]
    schedule = {"Enable": True, "Command": "Commission", "NextRun": "2026-12-27 11:25:47"}
    task.update({"command": "commission", "selected_task": "Commission", "elapsed_seconds": 2.36,
                 "return": True if case == "returned" else None,
                 "task_outcome": {"task": "commission", "outcome": "action-deferred"},
                 "native_error": {"message": ("石油已达上限，游戏拒绝领取委托奖励，" if case.startswith("oil") else "")
                                            + "private-data"},
                 "final_task_config": {"Scheduler": schedule, "Secret": "private-data"}})
    if case == "oil-partial":
        task["native_error"].update(type="CommissionOilFull", commission_award_seen=True, commission_remaining=2)
    elif case == "oil-invalid":
        task["native_error"].update(type="CommissionOilFull", commission_award_seen=1, commission_remaining="private-data")
    elif case == "wrong_command":
        schedule["Command"] = "Hard"
    elif case == "other":
        task["task_outcome"]["task"] = "other"
    elif case == "past":
        schedule["NextRun"] = "2026-01-01 00:00:00"
    elif case == "invalid":
        schedule["NextRun"] = "2026-02-31 15:00:00"
    elif case == "inactive":
        schedule["Enable"] = False
    elif case == "malformed":
        task["final_task_config"] = ["private-data"]
    elif case == "no_duration":
        del task["elapsed_seconds"]
    elif case == "error":
        task["task_outcome"]["outcome"] = "raised"
    elif case == "disabled":
        task["failure_isolation"] = {"action": "disabled"}
    write(output, data)
    report = instance.snapshot().report
    assert report.failed == (case != "returned")
    expected_delay = int(case.startswith("oil") or case == "delayed")
    assert report.deferred == expected_delay
    assert report.statistics[0].get("deferred", 0) == expected_delay
    line, = report.history
    assert "private-data" not in line
    assert ("石油已满" in line) == case.startswith("oil")
    assert ("已出现结算页" in line) == (case == "oil-partial")
    assert ("仍有 2 项待领" in line) == (case == "oil-partial")
    assert ("延后至 12-27 11:25" in line) == (case.startswith("oil") or case == "delayed")
    if case == "disabled":
        assert "报错自动关闭" in line
    elif case != "returned":
        assert "未成功" in line


@pytest.mark.parametrize("command, selected, outcome, error, reason", [
    ("shipyard", "Shipyard", "input-unavailable",
     dict(type="SemanticTargetNotActionable", semantic_id="shipyard/series/open"), "期数按钮暂不可用"),
    ("shipyard", "Shipyard", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="开发船坞的期数按钮尚不可用，未打开选择页"), "期数按钮暂不可用"),
    ("shipyard", "Shipyard", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="开发船坞返回母港后物资尚未加载，未提交操作"), "母港物资尚未加载"),
    ("shipyard", "Shipyard", "input-unavailable",
     dict(type="SemanticTargetNotActionable", semantic_id="private-data"), "当前控件不可操作"),
    ("shop_frequent", "ShopFrequent", "input-unavailable",
     dict(type="SemanticInputBlocked", semantic_id="shop/item/6",
          blockers=["同款商品有多种价格或币种，兑换弹窗无法核实扣费，未购买"]), "同款商品价格或币种不同，无法核实扣费，未购买"),
    ("shop_once", "ShopOnce", "input-unavailable",
     dict(type="SemanticInputBlocked", semantic_id="shop/item/6", blockers=["private-data"]), "当前控件不可操作"),
    ("opsi_stronghold", "OpsiStronghold", "input-unavailable",
     dict(type="SemanticInputBlocked", semantic_id="os/globe/zone/unpin", blockers=["loading"]),
     "海域标记被加载界面遮挡，未拖动"),
    ("opsi_stronghold", "OpsiStronghold", "input-unavailable",
     dict(type="SemanticInputBlocked", semantic_id="os/globe/zone/unpin", blockers=["guild-message"]),
     "海域标记被舰队通知遮挡，未拖动"),
    ("opsi_stronghold", "OpsiStronghold", "input-unavailable",
     dict(type="SemanticInputBlocked", semantic_id="os/globe/zone/unpin", blockers=["private-data"]),
     "海域标记受到遮挡，未拖动"),
    ("opsi_stronghold", "OpsiStronghold", "navigation-pending",
     dict(type="SemanticNavigationPending", semantic_id="os/globe/zone-type/safe"),
     "仍停在档案海域选择页，未重复切换或进入海域"),
    ("research", "Research", "navigation-pending", None, "页面切换尚未完成"),
    ("guild", "Guild", "result-unproven", {"message": "private-data"}, "操作结果尚未确认"),
    ("dorm", "Dorm", "result-unproven",
     dict(type="AlasSemanticDormFeedResultUnproven", feed_requested=4, feed_verified=2, inventory_debit=3),
     "本批计划投喂 4 份，已核实 2 份，后续结果待确认"),
    ("dorm", "Dorm", "result-unproven",
     dict(type="AlasSemanticDormFeedResultUnproven", feed_requested=4, feed_verified="private-data", inventory_debit=3),
     "投喂结果尚未确认，未重复提交"),
    ("dorm", "Dorm", "result-unproven",
     dict(type="AlasSemanticDormFeedResultUnproven", feed_requested=1, feed_verified=2),
     "投喂结果尚未确认，未重复提交"),
    ("dorm", "Dorm", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="投喂面板未恢复可操作状态，未点击关闭或重复投喂"),
     "投喂面板尚未就绪，未重复投喂"),
    ("freebies", "Freebies", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="每周免费礼包已点击，领取结果尚未确认，未重复提交"),
     "每周免费礼包领取结果待确认，未重复提交"),
    ("tactical", "Tactical", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="prior tactical course slot observation is unavailable"),
     "开课前学员记录不完整，未重复确认"),
    ("tactical", "Tactical", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="未核实新增的上课学员，未重复确认"),
     "开课结果待确认，未重复提交"),
    ("daily", "Daily", "observation-not-ready", [], "页面状态尚未就绪"),
    ("exercise", "Exercise", "prerequisite-pending", {}, "前置条件尚未满足"),
    ("opsi_daily", "OpsiDaily", "capability-unavailable", {}, "所需功能暂不可用"),
    ("opsi_archive", "OpsiArchive", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="档案海域没有可自动搜索的目标，已退出并延后档案任务，未重复定位"),
     "档案海域无可搜索目标，已退出海域"),
    ("research", "Research", "navigation-pending",
     dict(type="SemanticNavigationPending", semantic_id="main/storage"),
     "仓库入口已点击，母港仍未切换，未重复点击"),
    ("opsi_daily", "OpsiDaily", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="日常任务进入的档案海域无可搜索目标，已退出并延后大世界日常，未重复定位"),
     "档案海域无可搜索目标，已退出并延后大世界日常"),
    ("opsi_daily", "OpsiDaily", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="unconfirmed mission overview acceptance"),
     "大世界任务接取结果尚未确认"),
    ("opsi_daily", "OpsiDaily", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="美服大世界存在待领取条目，暂无法核实调查兑换，未提交"),
     "有待领任务，调查兑换未提交"),
    ("shop_once", "ShopOnce", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="上次商店扣费未核实，请先检查商品和余额，未重复提交"),
     "商店扣费待核实，未重复提交"),
    ("shop_frequent", "ShopFrequent", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="上次商店扣费未核实，请先检查商品和余额，未重复提交"),
     "商店扣费待核实，未重复提交"),
    ("shop_once", "ShopOnce", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="美服补给商店的商品名称未能匹配 ALAS 筛选器，未兑换或付费刷新"),
     "未匹配商品名，未兑换或付费刷新"),
    ("freebies", "Freebies", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="原版邮件筛选未完成，未领取或清理"),
     "邮件筛选未完成，未领取或清理"),
    ("freebies", "Freebies", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="邮件实际筛选与原版请求不符，未领取或清理"),
     "邮件筛选已变化，未领取或清理"),
    ("freebies", "Freebies", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="邮件缺少原版本次筛选结果，未领取或清理"),
     "缺少本次邮件筛选结果，未领取或清理"),
    ("freebies", "Freebies", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="原版邮件筛选项不明确，未提交"),
     "邮件筛选项不明确，未提交"),
    ("freebies", "Freebies", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="邮件筛选不属于本次操作，未提交"),
     "邮件筛选不属于本次操作，未提交"),
    ("shop_once", "ShopOnce", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="上次舰队商店扣费未核实，请先检查库存和舰队币"),
     "上次舰队商店扣费未核实，请检查库存和舰队币"),
    ("shop_once", "ShopOnce", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="未核实兑换奖励、舰队币、其他货币余额及实际库存变化，已保留回执，未重复提交"),
     "舰队商店兑换结果待核实，未重复提交"),
    ("shop_once", "ShopOnce", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="舰队商店刷新后余额或货架未核实，已保留回执，未重复提交"),
     "舰队商店刷新待核实，未重复提交"),
    ("shop_once", "ShopOnce", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="舰队商店存在尚未核实的扣费，未重复提交"),
     "舰队商店扣费待核实，未重复提交"),
    ("shop_once", "ShopOnce", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="舰队商店单件商品、数量或库存无法核实，未兑换"),
     "舰队商店商品或库存不明确，未兑换"),
    ("shop_once", "ShopOnce", "action-deferred",
     dict(type="AlasSemanticActionDeferred", message="舰队商店缺少可核实的库存，未兑换"),
     "舰队商店库存不明确，未兑换"),
])
def test_deferred_history_only_reports_public_reasons(instance, command, selected, outcome, error, reason):
    output, _ = publish(instance)
    data = read(output)
    task = data["tasks"][0]
    task.update(command=command, selected_task=selected, elapsed_seconds=1.25,
                task_outcome=dict(task=command, outcome=outcome),
                native_error=error, final_task_config=dict(Scheduler=dict(
                    Enable=True, Command=selected, NextRun="2026-12-27 20:13:42")))
    task["return"] = None
    write(output, data)
    report = instance.snapshot().report
    assert report.deferred == 1
    line, = report.history
    assert line.endswith(f" · {reason}，延后至 12-27 20:13")
    assert "private-data" not in str(report)


def test_deferred_totals_include_earlier_attempts_beyond_the_display_window(instance):
    output, _ = publish(instance)
    data = read(output)
    sample = data["tasks"][0]
    delayed = dict(sample, command="opsi_stronghold", selected_task="OpsiStronghold", elapsed_seconds=1.2,
                   task_outcome=dict(task="opsi_stronghold", outcome="navigation-pending"),
                   native_error=dict(type="SemanticNavigationPending", semantic_id="os/globe/zone/unpin",
                                     message="private-data"),
                   final_task_config=dict(Scheduler=dict(Enable=True, Command="OpsiStronghold",
                                                         NextRun="2026-12-27 19:01:02")))
    delayed["return"] = None
    failed = dict(delayed, task_outcome=dict(task="opsi_stronghold", outcome="raised"))
    data.update(passed=False, native_stop_exit=True, stop_file_requested=True,
                cooperative_stop_request=dict(reason="stop-file"),
                tasks=[delayed, *([sample] * 101), failed, delayed])
    write(output, data)
    report = instance.snapshot().report
    assert report.state == "stopped" and report.passed is False
    assert (report.total, report.failed, report.deferred) == (104, 3, 2)
    assert len(report.history) == 100
    assert "海域标记未收起，未重复拖动，延后至 12-27 19:01" in report.history[-1]
    assert "private-data" not in str(report) and "延后" not in report.history[-2]
    assert "2 次任务已延后，1 次未成功" in report.detail
    totals = next(row for row in report.statistics if row["command"] == "opsi_stronghold")
    assert (totals["failed"], totals["deferred"]) == (3, 2)


def test_read_only_cli_and_ledger(instance, capsys):
    publish(instance)
    files = {p: p.read_bytes() for p in instance.directory.parent.rglob("*") if p.is_file()}
    assert main(["--bundle", "日用=" + str(instance.directory), "--snapshot"]) == 0
    output = capsys.readouterr().out
    assert all(
        s not in output for s in [SERIAL, "sensitive", "private-data", "test.package", "manifest.json"]
    )
    public = json.loads(output)[0]
    assert public["stop_local"] == "23:59"
    assert public["report"]["state"] == "stopped"
    assert public["report"]["passed"] and public["report"]["cleanup"] and public["report"]["total"] == 1
    assert public["tasks"][0]["title"] == "困难"
    assert public["tasks"][0]["state"] == "pending"
    assert public["tasks"][-1]["state"] == "disabled"
    assert not any(public[k] for k in ("can_edit", "can_start", "can_stop"))
    view = instance.snapshot()
    doc = instance.document(view)
    assert doc.schema.get_all_configurable_tasks()[0] == ("Hard", "困难")
    assert len(doc.schema.get_all_configurable_tasks()) == len(doc.schema.args)
    assert "private-data" not in str(doc.groups("Hard")) and "sensitive" not in str(doc.groups("Alas"))
    assert "Command" not in str(doc.groups("Hard"))
    assert doc.groups("Hard")[0]["items"][0]["evidence"] == "有实机记录"
    for action in [instance.start, instance.stop, lambda v: instance.save(v, SWITCH)]:
        with pytest.raises(ConsoleError):
            action(view)
    assert files == {p: p.read_bytes() for p in instance.directory.parent.rglob("*") if p.is_file()}


def test_standalone_single_bundle(instance, capsys):
    assert main(["--snapshot", "--bundle", str(instance.directory / "nope")]) == 1
    assert json.loads(capsys.readouterr().out)[0]["report"]["state"] == "error"
    assert main(["--snapshot", "--demo"]) == 0
    (view,) = json.loads(capsys.readouterr().out)
    assert view["tasks"] and not view["hosted"] and "queue" not in view


def test_standalone_rejects_node_and_multiple_bundles():
    from alas_headless.webui.__main__ import main as web

    for entry in (main, web):
        for args in (["--node", "unused"], ["--queue-demo"], ["--bundle", "one", "--bundle", "two"]):
            with pytest.raises(SystemExit) as error:
                entry(args)
            assert error.value.code == 2
    for args in [
        ["--demo", "--control"],
        ["--bundle", "same", "--bundle", "same"],
        ["--snapshot", "--control", "--bundle", "bad"],
    ]:
        with pytest.raises(SystemExit):
            main(args)


@pytest.mark.parametrize(
    "key,value",
    [
        ("scheduler_config", "../x"),
        ("scheduler_managed", 1),
        ("runtime_config", "../config/profile.json"),
        ("scheduler_stop_local", "24:00"),
    ],
)
def test_bad_manifest_is_not_actionable(instance, key, value):
    manifest = instance.directory / "manifest.json"
    write(manifest, {**read(manifest), key: value})
    instance.control_enabled = True
    view = instance.snapshot()
    assert view.report.state == "error" and not (view.can_edit or view.can_start or view.can_stop)


def test_metadata_missing_preserves_independent_tasks(instance):
    bundle, _ = Bundle.load(instance.directory)
    (bundle.root / "module/config/i18n/zh-CN.json").unlink()
    view = instance.snapshot()
    assert view.warning and not view.can_edit
    assert view.tasks[0]["title"] == "Hard"
    (bundle.root / "module/config/argument/args.json").write_text('{"Hard":1,"Hard":2}')
    assert instance.snapshot().tasks


def test_invalid_or_stale_receipt_never_turns_into_idle(instance):
    instance.control_enabled = True
    receipt, stop = publish(instance, done=False)
    view = instance.snapshot()
    assert view.report.state == "unknown" and not view.report.current_task
    assert not view.can_start and not view.can_stop
    receipt.write_text("{")
    assert instance.snapshot().report.state == "unknown"
    receipt.unlink()
    assert instance.snapshot().report.state == "unknown"
    assert not stop.exists()
    assert instance.snapshot().tasks


@pytest.mark.parametrize("case", [
    "idle", "busy", "pid_alive", "changed", "owned", "emulator", "cleanup", "aborted",
    "mid_task", "unproven", "foreign", "routing", "partial", "manual", "other_machine",
    "agent", "not_native", "stage", "serial", "stop_file", "unknown",
])
def test_interrupted_mumu_idle_preserves_evidence_and_requires_a_new_lease(instance, monkeypatch, case):
    import psutil
    from contextlib import contextmanager
    from alas_headless.config_sync import PROTOCOL

    instance.control_enabled = True
    stem = "operator-tui-" + "7" * 32 if case != "agent" else "operator-agent-other"
    output, stop = publish(instance, done=False, stem=stem)
    original, _ = Bundle.load(instance.directory)
    manifest = instance.directory / "manifest.json"
    write(manifest, dict(read(manifest), schema="alas-headless.task-profile/v2", scheduler_stop_local="",
                         machine={"kind": "avd" if case == "other_machine" else "mumu"}))
    runtime = read(original.runtime_path)
    runtime.update(backend="external-adb", manage_angle_routing=case == "routing", launch_game=True,
                   allow_game_restart=True, package="com.bilibili.azurlane", unity_command_line="-force-gfx-st")
    write(original.runtime_path, runtime)
    config = read(original.config_path)
    config["Alas"]["Emulator"]["PackageName"] = runtime["package"]
    write(original.config_path, config)
    session = original.session_path
    write(session, dict(read(session), config_sync=PROTOCOL if case != "manual" else None))
    data = read(output)
    data.update(continuous=True, persistent_config=True, native_task_settings=case != "not_native",
                project=dict(serial=SERIAL if case != "serial" else "127.0.0.1:9999",
                             owned=case == "owned", boot_completed=True, package_manager_ready=True))
    data["tasks"][-1].update({"command": "goto_main" if case != "stage" else "hard",
                              "terminal": case != "mid_task", "return": case != "unproven"})
    if case == "emulator":
        data["project"]["started_emulator"] = True
    if case == "partial":
        data["tasks"][-1].pop("started_at")
    if case == "cleanup":
        data["project"]["cleanup_completed"] = False
    if case == "foreign":
        data["run_config"] = "other"
    if case == "aborted":
        data["cooperative_stop_request"] = {"reason": "stop-file"}
    if case == "stop_file":
        stop.touch()
    if case == "unknown":
        data["tasks"][-1]["exception"] = {"type": "SystemExit"}
    write(output, data)
    original_record = output.read_bytes(), session.read_bytes()
    monkeypatch.setattr(Session, "matches_process", lambda *_: False)
    monkeypatch.setattr(psutil, "pid_exists", lambda _: case == "pid_alive")
    observed = instance.snapshot()
    assert not observed.can_edit and not observed.can_stop
    if case not in ("idle", "busy", "changed"):
        assert not observed.can_start and not observed.report.interrupted_idle
        return
    assert observed.report.state == "failed" and observed.report.stale
    assert observed.report.cleanup is None and observed.can_start
    stages = []
    @contextmanager
    def acquire(bundle):
        stages.append("lease")
        if case == "busy":
            raise ConsoleError("occupied")
        if case == "changed":
            monkeypatch.setattr(psutil, "pid_exists", lambda _: True)
        yield
        stages.append("release")
    monkeypatch.setattr(control, "native_owner", acquire)
    monkeypatch.setattr(control, "launch_plan", lambda bundle, repo, path: path)
    monkeypatch.setattr(control, "spawn", lambda plan, repo: stages.append(plan))
    if case == "idle":
        instance.start(observed)
        assert stages[:2] == ["lease", "release"] and len(stages) == 3
        assert stages[-1] != output and stages[-1].parent == instance.directory
    else:
        with pytest.raises(ConsoleError):
            instance.start(observed)
        assert stages == ["lease"]
    assert (output.read_bytes(), session.read_bytes()) == original_record


def test_failed_terminal_and_cleanup_are_independent(instance):
    receipt, _ = publish(instance)
    data = read(receipt)
    data["tasks"][0]["return"] = False
    write(receipt, dict(data, passed=False))
    report = instance.snapshot().report
    assert report.failed == 1 and report.state == "failed" and report.cleanup
    data["project"]["cleanup_completed"] = False
    data["tasks"][0]["return"] = True
    write(receipt, data)
    report = instance.snapshot().report
    assert report.state == "failed" and not report.cleanup


def test_cross_config_validation_never_receives_stop(instance, monkeypatch):
    instance.control_enabled = True
    _, stop = publish(instance, config="separate_validation", done=False)
    monkeypatch.setattr(Session, "matches_process", lambda *a: True)
    view = instance.snapshot()
    assert view.report.state == "foreign" and not view.can_stop and not view.can_edit
    assert not view.report.history and not view.can_start
    with pytest.raises(ConsoleError):
        instance.stop(view)
    assert not stop.exists()


def test_log_delta_handles_split_utf8_truncation_and_private_lines(instance):
    view = instance.snapshot()
    directory = view.bundle.root / "log"
    directory.mkdir()
    log = directory / f"{date.today().isoformat()}_profile.txt"
    prefix = "2026-12-20 12:34:56.123 | INFO | "
    lines = [
        "Scheduler: End task",
        "password=hidden",
        "Login abc",
        "userId=12345",
        "http://private",
        "host 127.0.0.1",
        "\x1b[0mhidden",
        "OnePushConfig=secret",
    ]
    log.write_bytes("".join(prefix + s + "\n" for s in lines).encode() + (prefix + "中文").encode()[:-1])
    entries = instance.logs(view)
    assert len(entries) == 1 and "Scheduler" in entries[0]["text"]
    assert instance.logs(view) == []
    with log.open("ab") as stream:
        stream.write("中文".encode()[-1:] + b"\n")
    assert instance.logs(view)[0]["text"].endswith("中文")
    log.write_text(prefix + "reset\n", encoding="utf-8")
    assert instance.logs(view)[0]["text"].endswith("reset")


@windows
def test_edit_only_reviewed_changes_and_preserve_timers(instance):
    instance.control_enabled = True
    view = instance.snapshot()
    assert view.can_edit
    data = read(view.bundle.config_path)
    for path, value in (
        ("Commission.Scheduler.Enable", False),
        ("Hard.Scheduler.NextRun", "2020-01-01"),
        ("Main.Scheduler.Command", "other"),
        ("Hard.Scheduler.Enable", 1),
        ("Exercise.Exercise.ExerciseStrategy", "unknown"),
    ):
        with pytest.raises(ConsoleError):
            instance.save(view, [{"path": path, "value": value}])
        assert read(view.bundle.config_path) == data
    instance.save(view, [*SWITCH, {"path": "Exercise.Exercise.ExerciseStrategy", "value": "sat0"}])
    data["Hard"]["Scheduler"]["Enable"] = False
    data["Exercise"]["Exercise"]["ExerciseStrategy"] = "sat0"
    assert read(view.bundle.config_path) == data
    with pytest.raises(ConsoleError):
        instance.save(view, SWITCH)
    assert not list(view.bundle.config_path.parent.glob("*.tmp"))


@windows
def test_original_owner_blocks_changes_and_releases(instance, monkeypatch):
    from tests.test_scheduler_failure_screenshot import load_runner

    runner = load_runner(monkeypatch)
    instance.control_enabled = True
    view = instance.snapshot()
    with runner.scheduler_owner(view.bundle.root, SERIAL), pytest.raises(ConsoleError, match="占用"):
        instance.save(view, SWITCH)
    assert read(view.bundle.config_path)["Hard"]["Scheduler"]["Enable"]
    instance.save(view, SWITCH)
    assert not read(view.bundle.config_path)["Hard"]["Scheduler"]["Enable"]


@windows
def test_changed_config_or_session_cannot_be_overwritten(instance, monkeypatch):
    instance.control_enabled = True
    view = instance.snapshot()
    publish(instance, done=False)
    with pytest.raises(ConsoleError):
        instance.save(view, SWITCH)
    publish(instance)
    view = instance.snapshot()
    path = view.bundle.config_path
    original = path.read_bytes()

    def fail(*args):
        raise PermissionError

    monkeypatch.setattr(control.os, "replace", fail)
    with pytest.raises(PermissionError):
        instance.save(view, SWITCH)
    assert path.read_bytes() == original
    assert not list(path.parent.glob("*.tmp"))
    path.write_bytes(original + b"\n")
    with pytest.raises(ConsoleError):
        instance.save(view, SWITCH)


@windows
@pytest.mark.parametrize("other_writer", [False, True])
def test_windows_transient_read_during_atomic_settings_commit(instance, monkeypatch, other_writer):
    bundle, data = Bundle.load(instance.directory)
    path = bundle.config_path
    original = path.read_bytes()
    data["Hard"]["Scheduler"]["Enable"] = False
    replace = os.replace
    attempts = []

    def collide(source, target):
        attempts.append(target)
        if len(attempts) == 1:
            try:
                # Exercise the real Windows sharing violation on the first write.
                with path.open("rb"):
                    replace(source, target)
            except PermissionError:
                if other_writer:
                    path.write_bytes(original + b"\n")
                raise
        else:
            replace(source, target)

    monkeypatch.setattr(control.os, "replace", collide)
    if other_writer:
        with pytest.raises(ConsoleError, match="保存前配置已变化"):
            control.save_config(bundle, data)
        assert attempts == [path] and path.read_bytes() == original + b"\n"
    else:
        control.save_config(bundle, data)
        assert attempts == [path, path] and read(path) == data
    assert not list(path.parent.glob(".alas-tui-*.tmp"))


@windows
def test_changed_run_cannot_receive_stop(instance, monkeypatch):
    instance.control_enabled = True
    monkeypatch.setattr(Session, "matches_process", lambda *a: True)
    _, first = publish(instance, done=False)
    old = instance.snapshot()
    assert old.can_stop and old.report.current_task == "Hard"
    _, second = publish(instance, stem="operator-two", done=False)
    with pytest.raises(ConsoleError):
        instance.stop(old)
    assert not first.exists() and not second.exists()
    instance.stop(instance.snapshot())
    assert second.is_file()
    assert instance.snapshot().report.state == "stopping"
    with pytest.raises(ConsoleError):
        instance.stop(instance.snapshot())
    _, third = publish(instance, stem="verification", done=False)
    assert not instance.snapshot().can_stop and not third.exists()


@pytest.mark.parametrize("same", ["root", "runtime", "serial", "different"])
def test_non_managed_validation_conflict(instance, monkeypatch, same):
    import psutil

    bundle = instance.snapshot().bundle
    args = {
        "root": ["--alas-root", str(bundle.root)],
        "runtime": ["--runtime-config=" + str(bundle.runtime_path)],
        "serial": ["--serial", SERIAL],
        "different": ["--alas-root", str(bundle.root / "other")],
    }[same]
    other = SimpleNamespace(
        info={"name": "python.exe"},
        cmdline=lambda: ["python", "run_alas_opsi_archive_live_validation.py", *args],
    )
    monkeypatch.setattr(psutil, "process_iter", lambda attrs: [other])
    if same == "different":
        control.check_other_runners(bundle)
    else:
        with pytest.raises(ConsoleError, match="验证"):
            control.check_other_runners(bundle)


def test_launcher_validates_identity_not_task_or_purchase_preferences(instance):
    manifest = instance.directory / "manifest.json"
    write(manifest, {**read(manifest), "scheduler_budgets": ["ALAS_SEMANTIC_SHOP_PURCHASE_BUDGET=1"],
                     "scheduler_opsi_limits": {"daily_purchases": ["opsi_shop"]}})
    bundle, data = Bundle.load(instance.directory)
    assert not bundle.budgets and not bundle.opsi_limits
    data["Main"]["Scheduler"]["Enable"] = True
    data["Main"]["StopCondition"] = {"RunCount": 0, "StageIncrease": True}
    data["Research"]["Research"]["UseCube"] = "always"
    data["OpsiGeneral"] = {"OpsiGeneral": {"BuyActionPointLimit": 5}}
    control.validate_daily(bundle, data)
    data["Hard"]["Scheduler"]["Command"] = "Main"
    with pytest.raises(ConsoleError, match="原生命令"):
        control.validate_daily(bundle, data)


@windows
def test_new_tasks_use_installed_metadata_and_preserve_unlimited_run(instance):
    instance.control_enabled = True
    bundle, data = Bundle.load(instance.directory)
    path = bundle.root / "module/config/argument/args.json"
    args = read(path)
    args["Main"]["StopCondition"] = {"RunCount": {"type": "input", "value": 0},
                                     "StageIncrease": {"type": "checkbox"}}
    data["Main"]["StopCondition"] = {"RunCount": 0, "StageIncrease": False}
    data["NewTask"] = {"Scheduler": {**data["Main"]["Scheduler"], "Command": "NewTask"},
                       "NewGroup": {"Limit": 5, "Hidden": False, "State": False}}
    args["NewTask"] = {"Scheduler": args["Main"]["Scheduler"],
                       "NewGroup": {"Limit": {"type": "input", "value": 1},
                                    "Hidden": {"type": "checkbox", "display": "hide"},
                                    "State": {"type": "checkbox", "display": "disabled"}}}
    write(path, args)
    write(bundle.config_path, data)
    view = instance.snapshot()
    settings = instance.document(view)
    for bad in ("Hidden", "State", "Unknown"):
        with pytest.raises(ConsoleError):
            settings.apply([{"path": "NewTask.NewGroup." + bad, "value": True}])
    instance.save(view, [
        {"path": "NewTask.Scheduler.Enable", "value": True},
        {"path": "NewTask.NewGroup.Limit", "value": "999999"},
        {"path": "Main.Scheduler.Enable", "value": True},
        {"path": "Main.StopCondition.StageIncrease", "value": True},
    ])
    saved = read(bundle.config_path)
    assert saved["NewTask"]["Scheduler"]["Enable"]
    assert saved["NewTask"]["NewGroup"]["Limit"] == 999999
    assert saved["Main"]["StopCondition"] == {"RunCount": 0, "StageIncrease": True}
    control.validate_daily(bundle, saved)


def test_device_binding_and_session_consistency(instance):
    bundle = instance.snapshot().bundle
    runtime = read(bundle.runtime_path)
    write(bundle.runtime_path, {**runtime, "package": "unrelated"})
    assert instance.snapshot().report.state == "error"
    write(bundle.runtime_path, runtime)
    receipt, _ = publish(instance)
    write(receipt, {**read(receipt), "serial": "other"})
    view = instance.snapshot()
    assert view.report.state == "unknown" and not view.report.history
    assert view.tasks and not view.can_start


@pytest.fixture
def stub_service(instance, tmp_path):
    """Copy only the plan generator. This repo cannot reach a real runner."""
    if not shutil.which("pwsh.exe") or datetime.now().strftime("%H:%M") == "23:59":
        pytest.skip("Requires PowerShell 7 and a future local deadline")
    repo = tmp_path / "stub repo"
    launcher = Path("scripts/windows/run-alas-local-scheduler.ps1")
    (repo / launcher.parent).mkdir(parents=True)
    shutil.copyfile(ROOT / launcher, repo / launcher)
    runner = repo / "scripts/python/run_alas_configured_scheduler_live.py"
    runner.parent.mkdir()
    runner.write_text(
        """
import json, os, sys, time
from pathlib import Path
def arg(name):
    return sys.argv[sys.argv.index(name)+1]
assert arg('--restart-before-loop') == 'if-missing' and '--continuous' in sys.argv
assert '--budget' not in sys.argv and '--native-task-settings' in sys.argv
assert arg('--stop-at')
root = Path(arg('--runtime-config')).parent
receipt = Path(arg('--output'))
stop = Path(arg('--stop-file'))
serial = json.loads(Path(arg('--runtime-config')).read_text(encoding='utf-8'))['serial']
record = {'stop_file':str(stop),'serial':serial,'run_config':arg('--persistent-config')}
def report(done):
    payload = dict(record, schema='alas-headless.original-scheduler-live/v1', passed=done,
                   terminal=done, project={'cleanup_completed':done}, tasks=[])
    receipt.write_text(json.dumps(payload))
report(False)
(root/'operator-current.json').write_text(json.dumps(dict(record, pid=os.getpid(), output=str(receipt), config_sync="alas-config-lock/v1")))
until = time.monotonic()+12
while not stop.is_file() and time.monotonic()<until:
    time.sleep(.05)
report(True)
""",
        encoding="utf-8",
    )
    # The production runner scan also sees stubs launched by other test
    # processes. Reserve a distinct loopback serial without listening or
    # connecting to any device. Keep the real ownership checks enabled.
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        serial = "127.0.0.1:" + str(reservation.getsockname()[1])
        bundle = instance.snapshot().bundle
        write(bundle.runtime_path, {**read(bundle.runtime_path), "serial": serial})
        config = read(bundle.config_path)
        config["Alas"]["Emulator"]["Serial"] = serial
        write(bundle.config_path, config)
        yield ManagedInstance("日用", instance.directory, control_enabled=True, repo=repo)


@windows
def test_start_uses_real_plan_and_only_stub_runner(stub_service):
    """End-to-end from -Plan through a harmless replacement runner to the native stop marker."""
    service = stub_service
    original = service.snapshot()
    assert original.can_start
    service.start(original)
    process = service._pending[1]
    try:
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline and not service.snapshot().can_stop:
            time.sleep(0.05)
        view = service.snapshot()
        assert view.can_stop and view.report.state == "running"
        assert view.can_edit and not view.can_start
        # An older process without write coordination stays observable/stoppable.
        marker = view.bundle.session_path
        current = read(marker)
        write(marker, {**current, "config_sync": None})
        old = service.snapshot()
        assert not old.can_edit and old.can_stop
        with pytest.raises(ConsoleError):
            service.save(view, SWITCH)
        write(marker, current)
        with pytest.raises(ConsoleError):
            service.start(original)
        # A separate frontend can reconnect. No retained Popen or shared in-memory controller needed.
        other = ManagedInstance("other", service.directory, control_enabled=True, repo=service.repo)
        other.stop(other.snapshot())
        assert process.wait(timeout=4) == 0
        assert other.snapshot().report.state == "stopped"
    finally:
        if process.poll() is None:
            process.wait(timeout=15)


@windows
def test_reconnect_with_two_independent_terminal_apps(stub_service):
    pytest.importorskip("textual")
    from alas_headless.tui.app import HeadlessTUI

    async def wait_for(app, pilot, state):
        for _ in range(100):
            if app.view and app.view.report.state == state and not app.is_busy:
                await pilot.pause()
                return
            await pilot.pause(0.05)
        pytest.fail(f"Did not reach {state}")

    async def run():
        first = HeadlessTUI([stub_service])
        async with first.run_test(size=(80, 24)) as pilot:
            await wait_for(first, pilot, "idle")
            await pilot.press("s", "y")
            await wait_for(first, pilot, "running")
            session = first.view.session
            assert first.view.can_stop and first.view.can_edit
            await pilot.press("q")
        assert session.matches_process(first.view.bundle)
        assert not session.stop_file.exists()
        reconnect = ManagedInstance(
            "same", stub_service.directory, control_enabled=True, repo=stub_service.repo
        )
        second = HeadlessTUI([reconnect])
        async with second.run_test(size=(110, 30)) as pilot:
            await wait_for(second, pilot, "running")
            assert second.view.session == session
            await pilot.press("x", "y")
            await wait_for(second, pilot, "stopped")
            assert session.stop_file.is_file()
            assert second.view.report.cleanup
            await pilot.press("q")

    try:
        asyncio.run(run())
    finally:
        # Only this test's fake runner has a short self-termination deadline.
        record = stub_service.directory / "operator-current.json"
        if record.exists():
            import psutil

            with suppress(psutil.NoSuchProcess):
                psutil.Process(read(record)["pid"]).wait(timeout=15)


def test_standalone_demo_without_core():
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            """
import sys
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, "python")
sys.modules["autoscript_core"] = sys.modules["autoscript_host"] = None
from alas_headless.tui.__main__ import main
from alas_headless.webui.__main__ import main as web
raise SystemExit(main(["--demo", "--snapshot"]))
""",
        ],
        cwd=ROOT,
        capture_output=True,
        check=True,
        timeout=15,
    )
    (view,) = json.loads(result.stdout)
    assert view["tasks"] and not view["hosted"]


@windows
def test_active_server_options_defaults_and_upstream_morale_callback(instance, monkeypatch):
    from alas_headless.console import settings
    bundle, data = Bundle.load(instance.directory)
    args_path = bundle.root / "module/config/argument/args.json"
    args = read(args_path)
    args["Main"]["Campaign"] = {"Name": {"type": "input", "value": "12-4"}}
    args["Main"]["Emotion"] = {
        "Fleet1Value": {"type": "input", "value": 0},
        "Fleet1Record": {"type": "datetime", "display": "disabled"},
    }
    args["Main"]["Test"] = {"Stage": {"type": "input", "value": 0},
                             "Type": {"type": "select", "option_cn": [1, 2], "option": [3]}}
    data["Main"].update(Campaign={"Name": "9-1"}, Emotion={"Fleet1Value": 0, "Fleet1Record": "old"},
                        Test={"Stage": "d3", "Type": 1})
    write(args_path, args)
    package = "com.bilibili.azurlane"
    data["Alas"]["Emulator"]["PackageName"] = package
    write(bundle.runtime_path, {**read(bundle.runtime_path), "package": package})
    write(bundle.config_path, data)
    monkeypatch.setattr(settings, "_support", lambda: {})
    instance.control_enabled = True
    with pytest.raises(ConsoleError):
        instance.save(instance.snapshot(), [{"path": "Main.Test.Type", "value": "3"}])
    instance.save(instance.snapshot(), [
        {"path": "Main.Campaign.Name", "value": ""},
        {"path": "Main.Emotion.Fleet1Value", "value": "141"},
        {"path": "Main.Test.Stage", "value": "c2"},
        {"path": "Main.Test.Type", "value": "2"},
    ])
    panel = read(bundle.config_path)["Main"]
    assert panel["Campaign"]["Name"] == "12-4"
    assert panel["Emotion"]["Fleet1Value"] == 141 and panel["Emotion"]["Fleet1Record"] != "old"
    assert panel["Test"] == {"Stage": "c2", "Type": 2}


@pytest.mark.parametrize("reason,stop_file,clean,has_error,expected", [
    ("stop-file", True, True, False, "stopped"),
    ("deadline", False, True, False, "stopped"),
    ("", False, True, False, "failed"),
    ("stop-file", False, True, False, "failed"),
    ("stop-file", True, False, False, "failed"),
    ("stop-file", True, True, True, "failed"),
])
def test_clean_stop_while_starting_is_not_a_task_failure(instance, reason, stop_file, clean, has_error, expected):
    publish(instance)
    receipt = instance.directory / "operator-one.json"
    data = read(receipt)
    data.update(tasks=[], passed=False, cooperative_stop_request={"reason": reason},
                stopped_before_loop=True, stop_file_requested=stop_file, project={"cleanup_completed": clean})
    if has_error:
        data["error"] = {"type":"StartupError"}
    write(receipt, data)
    report = instance.snapshot().report
    assert report.state == expected and report.passed is False and report.total == 0


@windows
def test_stop_token_survives_live_profile_edits_but_never_another_worker(instance, monkeypatch):
    from alas_headless.config_sync import PROTOCOL
    from alas_headless.console.hub import Channel

    instance.control_enabled = True
    monkeypatch.setattr(Session, "matches_process", lambda *args: True)
    channel = Channel(instance, 0)
    marker = instance.directory / "operator-current.json"

    def start(stem):
        _, stop = publish(instance, stem=stem, done=False)
        write(marker, dict(read(marker), config_sync=PROTOCOL))
        return stop

    first = start("operator-live-1")
    begin = channel.state(-1)
    key = begin["stop_revision"]
    assert key and key != begin["revision"]
    config = instance.snapshot().bundle.config_path
    current = read(config)
    current["Hard"]["Scheduler"]["Enable"] = False
    write(config, current)
    with pytest.raises(ConsoleError):
        channel.execute(begin["revision"], "stop", [])
    with pytest.raises(ConsoleError):
        channel.execute(key, "save", [{"path":"Hard.Scheduler.Enable","value":True}])
    assert not first.exists()
    assert channel.state(-1)["stop_revision"] == key
    channel.execute(key, "stop", [])
    assert first.exists()
    second = start("operator-live-2")
    with pytest.raises(ConsoleError):
        channel.execute(key, "stop", [])
    assert not second.exists()
    channel.execute(channel.state(-1)["stop_revision"], "stop", [])
    assert second.exists()
