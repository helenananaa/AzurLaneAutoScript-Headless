"""Explicit local operator actions. No device API or independent task scheduling."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from contextlib import contextmanager, nullcontext
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from .files import Bundle, ConsoleError, check, local_path, read_json
from .receipts import Session
from .settings import DAILY_SWITCHES, NATIVE, Schema


def eligible(bundle: Bundle) -> bool:
    return (
        sys.platform == "win32"
        and bundle.backend == "redroid"
        and re.fullmatch(r"127\.0\.0\.1:\d+", bundle.serial) is not None
    )


def check_other_runners(bundle: Bundle):
    """Standalone ALAS validation runs don't necessarily own operator-current.json."""
    import psutil

    for process in psutil.process_iter(["name"]):
        if not (process.info["name"] or "").lower().startswith("python"):
            continue
        try:
            args = process.cmdline()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if not any(
            Path(arg).name.startswith("run_alas_") and "live" in arg and arg.endswith(".py")
            for arg in args[1:5]
        ):
            continue
        for index, arg in enumerate(args):
            key, sep, value = arg.partition("=")
            if not sep and index + 1 < len(args):
                value = args[index + 1]
            if (
                (key == "--alas-root" and Path(value) == bundle.root)
                or (key == "--runtime-config" and Path(value) == bundle.runtime_path)
                or (key == "--serial" and value == bundle.serial)
            ):
                raise ConsoleError("检测到同一运行环境的 ALAS 验证或调度进程，请等待其退出")


@contextmanager
def native_owner(bundle: Bundle, *, queued=False):
    """Use the runner's scheduler_owner file and byte range, only during explicit operations."""
    check(eligible(bundle), "控制操作需要 Windows 本机托管 Redroid")
    import msvcrt

    from ..agent.state import lease

    path = bundle.root / (".scheduler-" + bundle.serial.partition(":")[2] + ".owner")
    check(path.resolve() == path, "归属锁路径异常")
    guard = nullcontext() if queued else lease(bundle.directory / ".agent-owner")
    with guard, path.open("a+b") as owner:
        owner.seek(0)
        try:
            msvcrt.locking(owner.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise ConsoleError("该设备已被其他调度器占用，未执行操作") from None
        try:
            check_other_runners(bundle)
            yield
        finally:
            owner.seek(0)
            msvcrt.locking(owner.fileno(), msvcrt.LK_UNLCK, 1)


def _existing_opsi(bundle: Bundle, data: dict, extra: set[str]):
    """Allow existing managed OpSi selections without enabling new switches or granting purchases."""
    schema = Schema.load(bundle.root)
    configured = schema.menu.get("Opsi", {}).get("tasks", [])
    for name in sorted(extra):
        check(
            name in configured
            and name.startswith("Opsi")
            and schema.args.get(name, {}).get("Scheduler", {}).get("Command", {}).get("value") == name
            and schema.evidence.get((name, "Scheduler.Enable"), ("unknown",))[0] == "supported",
            f"{name} 未在已适配的大世界调度菜单内，请检查日用配置",
        )
        check(
            name not in {"OpsiMeowfficerFarming", "OpsiHazard1Leveling", "OpsiCrossMonth"},
            f"{name} 的循环限额待验证，请从原入口核对",
        )
    limit = data.get("OpsiGeneral", {}).get("OpsiGeneral", {}).get("BuyActionPointLimit")
    check(type(limit) is int and limit == 0, "请检查大世界行动力购买上限")
    for grant in ("SHOP_PURCHASE", "OPSI_COORDINATE_CHECKOUT", "OPSI_ACTION_POINT_USE"):
        check(f"ALAS_SEMANTIC_{grant}_BUDGET=0" in bundle.budgets, "需要明确关闭购买、坐标兑换和行动力补充")


def validate_daily(bundle: Bundle, data: dict):
    """Restrict interactive launch to the managed daily profile, not validation runs."""
    if bundle.opsi_limits:
        limits = json.loads(bundle.opsi_limits)
        check(
            isinstance(limits, dict) and limits.get("daily_purchases") == [],
            "存在独立购买额度或未知授权，请在原日用入口核对；控制台不发起本次运行",
        )
    runtime, _ = read_json(bundle.runtime_path, "运行时配置")
    check(
        runtime.get("container_engine") == "wsl-docker"
        and runtime.get("unity_command_line", "-force-gfx-st") == "-force-gfx-st",
        "仅支持托管 WSL Redroid 及规定的 Unity 启动参数",
    )
    enabled = {
        name
        for name, entry in data.items()
        if isinstance(entry, dict) and entry.get("Scheduler", {}).get("Enable") is True
    }
    check(NATIVE <= enabled, "日用配置缺少原生必选任务")
    extra = enabled - DAILY_SWITCHES - NATIVE
    if extra:
        _existing_opsi(bundle, data, extra)
    check("Hard" not in enabled or bundle.stage, "请核对困难关卡配置")
    check(all(data[name]["Scheduler"].get("Command") == name for name in enabled), "原生调度命令不匹配")
    check(bundle.stop_local and bundle.budgets, "日用启动需要截止时间和明确额度")
    # No additional approval or budget can be granted through the console.
    for item in bundle.budgets:
        key, _, value = item.partition("=")
        if any(
            word in key
            for word in (
                "PURCHASE",
                "CHECKOUT",
                "ACTION_POINT_USE",
                "MAIL_",
                "RETIREMENT",
                "BUILD_SUBMIT",
                "GUILD_EXCHANGE",
            )
        ):
            check(int(value) == 0, "运行包包含非日用额度，请先核对")
    for task, group, key, expected in (
        ("Meowfficer", "Meowfficer", "BuyAmount", 0),
        ("Meowfficer", "MeowfficerTrain", "Enable", False),
        ("Dorm", "BuyFurniture", "Enable", False),
        ("Commission", "Commission", "DoMajorCommission", False),
        ("Research", "Research", "UseCube", "do_not_use"),
        ("Research", "Research", "UsePart", "do_not_use"),
        ("Freebies", "Mail", "DeleteCollected", False),
        ("Freebies", "SupplyPack", "Collect", False),
        ("OpsiDaily", "OpsiDaily", "UseTuningSample", False),
        ("Guild", "GuildOperation", "SelectNewOperation", False),
        ("Guild", "GuildOperation", "AttackBoss", False),
    ):
        if task in enabled:
            actual = data[task].get(group, {}).get(key)
            check(
                type(actual) is type(expected) and actual == expected, f"{task}.{group}.{key} 不符合日用设置"
            )


def save_config(bundle: Bundle, data: dict):
    """Atomically replace only the profile opened for editing; retain all other native values."""
    temp = None
    try:
        with NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=bundle.config_path.parent,
            prefix=".alas-tui-",
            suffix=".tmp",
            delete=False,
        ) as file:
            temp = Path(file.name)
            json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.flush()
            os.fsync(file.fileno())
        check(Bundle.load(bundle.directory)[0] == bundle, "保存前配置已变化，请重新打开")
        os.replace(temp, bundle.config_path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def request_stop(bundle: Bundle, session: Session, runner: Path):
    # -RequestStop re-reads operator-current.json. Pin the reviewed session instead,
    # so a new run can never receive the previous run's stop request.
    check(
        session.managed_output(bundle)
        and session.config == bundle.name
        and Session.read(bundle) == session
        and session.matches_process(bundle, runner),
        "运行身份已变化，未发送停止请求",
    )
    with session.stop_file.open("xb"):
        pass


def launch_plan(bundle: Bundle, repo: Path, output: Path) -> dict:
    launcher = repo / "scripts/windows/run-alas-local-scheduler.ps1"
    shell = shutil.which("pwsh.exe")
    check(shell and launcher.is_file(), "未找到 PowerShell 7 或托管启动脚本")
    # With CREATE_NO_WINDOW pwsh can inherit a legacy ANSI codepage. Force UTF-8
    # in the child. Pass paths as data, including spaces and non-ASCII names.
    command = (
        "$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); "
        "& $env:TUI_LAUNCHER -BundleDirectory $env:TUI_BUNDLE -Continuous -Plan -Output $env:TUI_OUTPUT"
    )
    result = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-Command", command],
        env=dict(
            os.environ, TUI_LAUNCHER=str(launcher), TUI_BUNDLE=str(bundle.directory), TUI_OUTPUT=str(output)
        ),
        capture_output=True,
        timeout=20,
        creationflags=subprocess.CREATE_NO_WINDOW,
        cwd=repo,
        check=False,
    )
    check(result.returncode == 0, "原生启动计划生成失败，请先检查 ALAS.cmd plan")
    plan = json.loads(result.stdout.decode("utf-8-sig"))
    args = plan["arguments"]
    if bundle.opsi_limits:
        check(
            args.count("--opsi-limits") == 1
            and json.loads(args[args.index("--opsi-limits") + 1]) == json.loads(bundle.opsi_limits),
            "启动器未保留大世界限额，请核对版本",
        )
    else:
        check("--opsi-limits" not in args, "启动计划新增了未确认的大世界限额")
    check(
        plan["managed"] is True
        and plan["executes_game"] is False
        and local_path(plan["output"], "收据") == output
        and local_path(plan["config_path"], "配置") == bundle.config_path
        and local_path(args[0], "原生运行器") == repo / "scripts/python/run_alas_configured_scheduler_live.py"
        and "--continuous" in args
        and "--restart-before-loop" in args,
        "启动计划与当前运行包不匹配",
    )
    for flag, value in (
        ("--runtime-config", bundle.runtime_path),
        ("--output", output),
        ("--stop-file", Path(str(output) + ".stop")),
        ("--alas-root", bundle.root),
        ("--persistent-config", bundle.name),
        ("--stop-at", plan["stop_at"]),
    ):
        check(args.count(flag) == 1, f"原生计划缺少或重复 {flag}")
        actual = args[args.index(flag) + 1]
        check((Path(actual) if isinstance(value, Path) else actual) == value, f"原生计划的 {flag} 不匹配")
    check(
        tuple(args[i + 1] for i, v in enumerate(args) if v == "--budget") == bundle.budgets, "计划额度不匹配"
    )
    deadline = datetime.fromisoformat(plan["stop_at"])
    check(
        deadline.tzinfo
        and deadline.astimezone().strftime("%H:%M") == bundle.stop_local
        and deadline.astimezone().date() == datetime.now().date()
        and deadline.timestamp() > datetime.now().timestamp(),
        "已过今日截止时间或截止时间不匹配",
    )
    return plan


def new_output(bundle: Bundle):
    return bundle.directory / f"operator-tui-{uuid4().hex}.json"


def spawn(plan: dict, repo: Path):
    """Run exactly the native -Plan command outside Textual's terminal and environment."""
    executable = local_path(plan["executable"], "托管 Python")
    check(executable.is_file() and executable.name.lower() == "python.exe", "找不到托管 Python")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "TEXTUAL"):
        env.pop(key, None)
    if plan.get("adb_directory"):
        env["PATH"] = plan["adb_directory"] + os.pathsep + env.get("PATH", "")
    return subprocess.Popen(
        [str(executable), *plan["arguments"]],
        cwd=repo,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
    )
