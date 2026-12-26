"""Project a managed ALAS session into a small, display-safe snapshot."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from ..config_sync import PROTOCOL
from .files import Bundle, ConsoleError, check, local_path, read_json, token


@dataclass(frozen=True)
class Session:
    pid: int
    output: Path
    stop_file: Path
    config: str
    serial: str
    config_sync: bool = False

    @classmethod
    def read(cls, bundle: Bundle):
        path = bundle.session_path
        try:
            path.stat()
        except FileNotFoundError:
            return None
        record, _ = read_json(path, "托管进程记录", limit=32 << 10)
        pid = record.get("pid")
        check(
            type(pid) is int and 0 < pid < 2**32 and record.get("serial") == bundle.serial,
            "进程记录与设备不匹配",
        )
        output = local_path(record.get("output"), "收据")
        stop_file = local_path(record.get("stop_file"), "停止标记")
        check(
            output.suffix == ".json"
            and output.name != "operator-current.json"
            and output.resolve() == output
            and stop_file.resolve() == stop_file
            and stop_file != output,
            "收据或停止路径异常",
        )
        return cls(pid, output, stop_file, token(record.get("run_config"), "运行配置"),
                   record["serial"], record.get("config_sync") == PROTOCOL)

    def managed_output(self, bundle: Bundle) -> bool:
        return (
            self.output.parent == bundle.directory
            and re.fullmatch(r"operator-[A-Za-z0-9-]+\.json", self.output.name) is not None
            and self.stop_file == Path(str(self.output) + ".stop")
        )

    def matches_process(self, bundle: Bundle, runner: Path | None = None) -> bool:
        # A live PID alone can belong to an unrelated process after a reboot.
        try:
            import psutil
        except ImportError:
            raise ConsoleError("核对运行进程需要安装 requirements-tui.txt") from None

        try:
            process = psutil.Process(self.pid)
            args = process.cmdline()
            script = Path(args[1]) if len(args) > 1 else None
            if not script:
                return False
            if script.name == "run_alas_agent_live.py":
                bridge = Path(__file__).resolve().parents[3] / "scripts/python/run_alas_agent_live.py"
                if script.resolve() != bridge or args[2:3] != ["--agent-runner"]:
                    return False
                if Path(args[3]).name != "run_alas_configured_scheduler_live.py":
                    return False
            elif script.name != "run_alas_configured_scheduler_live.py":
                return False
            if runner is not None and script.resolve() != runner.resolve():
                return False
            for flag, expected in (
                ("--output", self.output),
                ("--stop-file", self.stop_file),
                ("--runtime-config", bundle.runtime_path),
                ("--alas-root", bundle.root),
                ("--persistent-config", self.config),
            ):
                if args.count(flag) != 1:
                    return False
                actual = args[args.index(flag) + 1]
                if isinstance(expected, Path):
                    if Path(actual).resolve() != expected:
                        return False
                elif actual != expected:
                    return False
            return process.is_running()
        except (IndexError, OSError, ValueError, psutil.Error):
            return False


@dataclass(frozen=True)
class Report:
    state: str = "idle"
    detail: str = "尚无托管记录"
    last_command: str = ""
    current_task: str = ""
    total: int = 0
    failed: int = 0
    cleanup: bool | None = None
    passed: bool | None = None
    stop_at: str = ""
    stop_reason: str = ""
    history: tuple[str, ...] = ()
    # Aligned with history. None means no verified receipt, () a real empty run.
    starts: tuple[int | None, ...] | None = None
    stale: bool = False
    sorties_left: int | None = None
    statistics: tuple[dict, ...] = ()
    startup_interrupted: str = ""
    isolated_tasks: tuple[str, ...] = ()


@lru_cache(maxsize=16)
def _summary(session: Session, version: tuple) -> Report:
    # Keep summaries only. Receipts include private config, traces and large game state dumps.
    data, _ = read_json(session.output, "调度收据", limit=96 << 20)
    check(
        data.get("schema") == "alas-headless.original-scheduler-live/v1"
        and data.get("run_config") == session.config
        and data.get("serial") == session.serial
        and local_path(data.get("stop_file"), "停止标记") == session.stop_file,
        "收据与进程记录不属于同一次运行",
    )
    terminal = data.get("terminal")
    tasks = data.get("tasks")
    check(
        type(terminal) is bool and type(data.get("passed")) is bool and isinstance(tasks, list),
        "收据的运行状态不完整",
    )
    failed, command, current, history = 0, "", "", []
    starts = []
    totals = {}
    interrupted = ""
    isolated = []
    for i, task in enumerate(tasks):
        check(isinstance(task, dict) and type(task.get("terminal")) is bool, "任务收据不完整")
        command = token(task.get("command"), "原生命令")
        if (task["terminal"] and i == len(tasks) - 1 and command == "restart"
                and task.get("startup_interrupted") in ("stop", "agreement", "login")
                and not task.get("exception") and not task.get("return")):
            interrupted = task["startup_interrupted"]
            status = "等待授权" if interrupted != "stop" else "已停止"
        elif task["terminal"]:
            returned = task.get("return") is True
            failed += int(not returned)
            status = "已返回" if returned else "未成功"
            isolation = task.get("failure_isolation") or {}
            check(isinstance(isolation, dict), "任务隔离记录无效")
            action = isolation.get("action")
            if action in ("disabled", "suspended"):
                isolated.append(token(task.get("selected_task"), "隔离任务"))
                status = "报错自动关闭" if action == "disabled" else "报错自动暂停（本轮）"
            elif action == "stop_all":
                status = "报错保护，停止全部调度"
            stats = totals.setdefault(command, {"command": command, "returned": 0, "failed": 0, "duration": 0, "timed": 0})
            stats["returned" if returned else "failed"] += 1
            seconds = task.get("elapsed_seconds")
            if type(seconds) in (int, float) and 0 <= seconds <= 2**31:
                stats["duration"] = round(stats["duration"] + seconds, 2)
                stats["timed"] += 1
        else:
            check(i == len(tasks) - 1 and not terminal, "未结束的任务与收据冲突")
            # goto_main during idle time can record another task as selected_task.
            selected = token(task.get("selected_task"), "原生任务")
            current = selected if selected.lower() == command.replace("_", "").lower() else ""
            status = "未结束"
        if i >= len(tasks) - 100:
            at = task.get("started_at")
            if type(at) not in (int, float) or not 0 <= at <= 253402214400:
                at = None
            starts.append(int(at) if at is not None else None)
            stamp = datetime.fromtimestamp(at).strftime("%m-%d %H:%M:%S") if at is not None else "时间未知"
            duration = (
                f" · {float(task['elapsed_seconds']):.1f}s" if task.get("elapsed_seconds") is not None else ""
            )
            history.append(f"{stamp}  {command} · {status}{duration}")
    cleanup = data.get("project", {}).get("cleanup_completed")
    check(cleanup is None or type(cleanup) is bool, "清理回执无效")
    passed = data.get("passed") if terminal else None
    reason = data.get("cooperative_stop_request", {}).get("reason", "")
    deadline = data.get("stop_at")
    stop_at = datetime.fromisoformat(deadline).astimezone().strftime("%m-%d %H:%M") if deadline else ""
    if terminal:
        errors = any(data.get(key) for key in ("error", "cleanup_error", "project_cleanup_error"))
        cancelled = (not tasks and data.get("stopped_before_loop") is True
                     and ((reason == "stop-file" and data.get("stop_file_requested") is True)
                          or (reason == "deadline" and bool(stop_at))))
        stopped = interrupted == "stop" and ((reason == "stop-file" and data.get("stop_file_requested") is True)
                                             or (reason == "deadline" and bool(stop_at)))
        manual = interrupted in ("agreement", "login")
        state = "stopped" if (passed or cancelled or manual or stopped) and not failed and cleanup is True and not errors else "failed"
        if state == "stopped":
            detail = "启动期间已按请求停止，未执行任务" if cancelled else "上次调度已退出"
            if manual:
                detail = "等待官方授权，请在实例管理中使用临时登录"
            elif stopped:
                detail = "游戏启动期间已按请求停止"
        else:
            detail = ("任务故障保护已停止全部调度，请检查日志" if reason == "task-failures"
                      else "上次运行异常，请检查收据")
        if cleanup is not True:
            detail += " · 清理未确认"
        elif state == "stopped":
            detail += " · 清理已确认"
    else:
        state = "running"
        detail = f"执行中 · {command}" if tasks and not tasks[-1]["terminal"] else "等待原生调度"
    if None in starts:
        # A partial receipt is useful for display but must not establish a safe
        # start/stop boundary or release an existing queue reservation.
        state, current, detail = "unknown", "", "任务开始时间不完整，请核对原生收据"
    remaining = None
    if tasks and tasks[-1]["terminal"] and not tasks[-1].get("resource_recording_error"):
        grants = tasks[-1].get("remaining_action_grants")
        if isinstance(grants, dict):
            value = grants.get("campaign.sortie")
            if type(value) is int and 0 <= value <= 2**53 - 1:
                remaining = value
    return Report(
        state,
        detail,
        command,
        current,
        len(tasks),
        failed,
        cleanup,
        passed,
        stop_at,
        {"stop-file": "手动", "deadline": "定时", "task-failures": "任务故障保护"}.get(reason, ""),
        tuple(history),
        starts=tuple(starts),
        sorties_left=remaining,
        statistics=tuple(totals.values()),
        startup_interrupted=interrupted,
        isolated_tasks=tuple(isolated),
    )


def observe(bundle: Bundle) -> tuple[Session | None, Report]:
    session = Session.read(bundle)
    if session is None:
        return None, Report()
    stat = session.output.stat()
    result = _summary(session, (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
    check(Session.read(bundle) == session, "进程记录已切换，等待下一次刷新")
    if session.config != bundle.name:
        if result.state == "stopped":
            return session, Report("idle", "上次记录属于其他配置")
        return session, Report("foreign", "其他配置正在占用或尚未完成清理")
    if result.state == "running":
        if not session.matches_process(bundle):
            return session, replace(
                result, state="unknown", current_task="", detail="未确认进程身份，请检查收据", stale=True
            )
        if session.stop_file.is_file() or result.stop_reason:
            return session, replace(result, state="stopping", detail="已请求停止 · 等待退出回执")
    return session, result
