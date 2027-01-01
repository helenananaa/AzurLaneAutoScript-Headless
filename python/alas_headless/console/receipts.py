"""Project a managed ALAS session into a small, display-safe snapshot."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, replace
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from ..config_sync import PROTOCOL
from ..recovery_policy import protective_stop_detail, task_fault_detail
from .files import Bundle, ConsoleError, check, local_path, read_json, token


@dataclass(frozen=True)
class Session:
    pid: int
    output: Path
    stop_file: Path
    config: str
    serial: str
    config_sync: bool = False
    launch_id: str = ""
    parent_pid: int | None = None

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
        launch_id = record.get("launch_id", "")
        parent_pid = record.get("parent_pid")
        check((launch_id == "" and parent_pid is None) or (
            isinstance(launch_id, str) and re.fullmatch("[0-9a-f]{32}", launch_id)
            and type(parent_pid) is int and 0 < parent_pid < 2**32), "调度启动标识无效")
        return cls(pid, output, stop_file, token(record.get("run_config"), "运行配置"),
                   record["serial"], record.get("config_sync") == PROTOCOL, launch_id, parent_pid)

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
    interrupted_idle: bool = False
    interrupted_reboot: bool = False
    # A verified subset of failed, so older consoles keep their original totals.
    deferred: int = 0
    recovery_pending: bool = False
    observation_retries: int = 0
    recovery_deferrals: int = 0
    recovery_restarts: int = 0
    worker_resumed: bool = False


@lru_cache(maxsize=16)
def _idle_checkpoint(session: Session, version: tuple) -> bool:
    """Keep the original, non-terminal receipt intact after an idle worker exits."""
    data, _ = read_json(session.output, "调度收据", limit=96 << 20)
    stat = session.output.stat()
    if (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns) != version:
        return False
    project = data.get("project") or {}
    tasks = data.get("tasks")
    return bool(
        data.get("terminal") is False and data.get("passed") is False
        and data.get("native_task_settings") is True and data.get("persistent_config") is True
        and data.get("continuous") is True and not data.get("cooperative_stop_request")
        and not any(data.get(k) for k in ("error", "cleanup_error", "project_cleanup_error"))
        and project.get("serial") == session.serial and project.get("owned") is False
        and project.get("boot_completed") is True and project.get("package_manager_ready") is True
        and not project.get("started_emulator") and "cleanup_completed" not in project
        and tasks and all(t.get("terminal") is True and not t.get("exception") for t in tasks)
        and tasks[-1].get("command") == "goto_main" and tasks[-1].get("return") is True
        and not tasks[-1].get("native_error")
    )


def _interrupted_reboot(bundle: Bundle, session: Session, version: tuple) -> bool:
    """A previous host boot permits a new manual launch, never an automatic resume."""
    if (bundle.backend != 'external-adb' or bundle.budgets or not session.config_sync
            or not session.launch_id or not session.managed_output(bundle)
            or not re.fullmatch(r'operator-tui-[a-f0-9]{32}\.json', session.output.name)
            or session.stop_file.exists()):
        return False
    import psutil
    from ..recovery_evidence import pending_effects

    try:
        boot = psutil.boot_time()
        if (not 0 < boot <= time.time() or psutil.pid_exists(session.pid)
                or session.output.stat().st_mtime >= boot or bundle.session_path.stat().st_mtime >= boot):
            return False
        receipt, _ = read_json(session.output, '调度收据', limit=96 << 20)
        project = receipt.get('project')
        tasks = receipt.get('tasks')
        if (not isinstance(project, dict) or not isinstance(tasks, list) or not tasks
                or receipt.get('terminal') is not False or receipt.get('passed') is not False
                or receipt.get('run_config') != bundle.name or receipt.get('serial') != bundle.serial
                or receipt.get('stop_file') != str(session.stop_file)
                or any(receipt.get(k) is not True for k in ('native_task_settings', 'persistent_config', 'continuous'))
                or any(receipt.get(k) for k in ('cooperative_stop_request', 'error', 'cleanup_error', 'project_cleanup_error'))
                or project.get('serial') != bundle.serial or project.get('owned') is not False
                or project.get('started_emulator') or 'cleanup_completed' in project
                or project.get('boot_completed') is not True or project.get('package_manager_ready') is not True
                or any(not isinstance(t, dict) or type(t.get('started_at')) not in (int, float)
                       or not 0 < t['started_at'] < boot for t in tasks)):
            return False
        runtime, _ = read_json(bundle.runtime_path, '运行时配置')
        manifest, _ = read_json(bundle.directory / 'manifest.json', '运行包')
        if (manifest.get('schema') != 'alas-headless.task-profile/v2'
                or (manifest.get('machine') or {}).get('kind') != 'mumu'
                or runtime.get('manage_angle_routing') is not False
                or runtime.get('serial') != session.serial or runtime.get('package') != bundle.package
                or runtime.get('unity_command_line') != '-force-gfx-st'
                or any(pending_effects(bundle.directory / kind / bundle.name)
                       for kind in ('cn-exchanges', 'en-exchanges'))):
            return False
        end = session.output.stat()
        return ((end.st_ino, end.st_size, end.st_mtime_ns, end.st_ctime_ns) == version
                and Session.read(bundle) == session and bundle.session_path.stat().st_mtime < boot
                and not session.stop_file.exists() and not psutil.pid_exists(session.pid))
    except (ConsoleError, OSError, ValueError, TypeError, AttributeError, psutil.Error):
        return False


def _interrupted_idle(bundle: Bundle, session: Session, version: tuple) -> bool:
    """A process mismatch alone is never proof that a device is free."""
    if (bundle.backend != "external-adb" or not session.config_sync
            or not session.managed_output(bundle) or session.stop_file.exists()
            or not re.fullmatch(r"operator-tui-[a-f0-9]{32}\.json", session.output.name)):
        return False
    import psutil
    from ..recovery_evidence import pending_effects

    if psutil.pid_exists(session.pid) or not _idle_checkpoint(session, version):
        return False
    # An old home marker is not proof of the current boot. In particular, a
    # denied reboot handoff must not fall through to the idle resume path.
    try:
        boot = psutil.boot_time()
        if (not 0 < boot <= time.time() or version[2] < boot * 1e9
                or bundle.session_path.stat().st_mtime < boot
                or any(pending_effects(bundle.directory / kind / bundle.name)
                       for kind in ('cn-exchanges', 'en-exchanges'))):
            return False
    except (OSError, ValueError, TypeError, psutil.Error):
        return False
    runtime, _ = read_json(bundle.runtime_path, "运行时配置")
    manifest, _ = read_json(bundle.directory / "manifest.json", "运行包")
    return (manifest.get("schema") == "alas-headless.task-profile/v2"
            and manifest.get("machine", {}).get("kind") == "mumu"
            and runtime.get("manage_angle_routing") is False
            and Session.read(bundle) == session)


_DEFERRED_REASONS = {
    "action-deferred": "",
    "input-unavailable": "当前控件不可操作，",
    "observation-not-ready": "页面状态尚未就绪，",
    "recovery-deferred": "已重新核实页面，未重放操作，",
    "navigation-pending": "页面切换尚未完成，",
    "prerequisite-pending": "前置条件尚未满足，",
    "result-unproven": "操作结果尚未确认，",
    "capability-unavailable": "所需功能暂不可用，",
}

_KNOWN_DEFERRED_ACTIONS = {
    ("shop_frequent", "上次商店扣费未核实，请先检查商品和余额，未重复提交"): "商店扣费待核实，未重复提交，",
    ("shop_once", "上次商店扣费未核实，请先检查商品和余额，未重复提交"): "商店扣费待核实，未重复提交，",
    ("tactical", "prior tactical course slot observation is unavailable"): "开课前学员记录不完整，未重复确认，",
    ("tactical", "未核实新增的上课学员，未重复确认"): "开课结果待确认，未重复提交，",
    ("dorm", "投喂面板未恢复可操作状态，未点击关闭或重复投喂"): "投喂面板尚未就绪，未重复投喂，",
    ("freebies", "每周免费礼包已点击，领取结果尚未确认，未重复提交"): "每周免费礼包领取结果待确认，未重复提交，",
    ("shipyard", "开发船坞的期数按钮尚不可用，未打开选择页"): "期数按钮暂不可用，",
    ("shipyard", "开发船坞返回母港后物资尚未加载，未提交操作"): "母港物资尚未加载，",
    ("opsi_daily", "unconfirmed mission overview acceptance"): "大世界任务接取结果尚未确认，",
    ("opsi_daily", "日常任务进入的档案海域无可搜索目标，已退出并延后大世界日常，未重复定位"): "档案海域无可搜索目标，已退出并延后大世界日常，",
    ("opsi_archive", "档案海域没有可自动搜索的目标，已退出并延后档案任务，未重复定位"): "档案海域无可搜索目标，已退出海域，",
    ("opsi_daily", "美服大世界存在待领取条目，暂无法核实调查兑换，未提交"): "有待领任务，调查兑换未提交，",
    ("freebies", "原版邮件筛选未完成，未领取或清理"): "邮件筛选未完成，未领取或清理，",
    ("freebies", "邮件实际筛选与原版请求不符，未领取或清理"): "邮件筛选已变化，未领取或清理，",
    ("freebies", "邮件缺少原版本次筛选结果，未领取或清理"): "缺少本次邮件筛选结果，未领取或清理，",
    ("freebies", "原版邮件筛选项不明确，未提交"): "邮件筛选项不明确，未提交，",
    ("freebies", "邮件筛选不属于本次操作，未提交"): "邮件筛选不属于本次操作，未提交，",
    ("shop_once", "上次舰队商店扣费未核实，请先检查库存和舰队币"): "上次舰队商店扣费未核实，请检查库存和舰队币，",
    ("shop_once", "未核实兑换奖励、舰队币、其他货币余额及实际库存变化，已保留回执，未重复提交"): "舰队商店兑换结果待核实，未重复提交，",
    ("shop_once", "舰队商店刷新后余额或货架未核实，已保留回执，未重复提交"): "舰队商店刷新待核实，未重复提交，",
    ("shop_once", "舰队商店存在尚未核实的扣费，未重复提交"): "舰队商店扣费待核实，未重复提交，",
    ("shop_once", "舰队商店单件商品、数量或库存无法核实，未兑换"): "舰队商店商品或库存不明确，未兑换，",
    ("shop_once", "舰队商店缺少可核实的库存，未兑换"): "舰队商店库存不明确，未兑换，",
    ("shop_once", "美服补给商店的商品名称未能匹配 ALAS 筛选器，未兑换或付费刷新"): "未匹配商品名，未兑换或付费刷新，",
}


def _deferred_reason(command: str, outcome: str, error: object) -> str:
    """Return public descriptions only. Never interpolate error text or target paths."""
    fallback = _DEFERRED_REASONS[outcome]
    if not isinstance(error, dict):
        return fallback
    kind, target, message = error.get("type"), error.get("semantic_id"), error.get("message")
    if command == "commission" and outcome == "navigation-pending" and kind == "SemanticCommissionStatusDeferred":
        return "紧急委托缺少状态标识，未派遣，"
    if (outcome == "capability-unavailable" and kind == "AlasSemanticUnmapped"
            and message == "美服科技箱详情和数量尚未核实，未打开或使用科技箱"):
        return "美服科技箱详情暂不支持，未打开或使用科技箱，"
    if command == "commission" and isinstance(message, str) and message.startswith("石油已达上限，游戏拒绝"):
        detail = "石油已满，"
        if kind == "CommissionOilFull":
            if error.get("commission_award_seen") is True:
                detail += "已出现结算页，"
            remaining = error.get("commission_remaining")
            if type(remaining) is int and remaining > 0:
                detail += f"仍有 {remaining} 项待领，"
        return detail
    if (command == "opsi_stronghold" and kind == "SemanticNavigationPending"
            and target == "os/globe/zone/unpin"):
        return "海域标记未收起，未重复拖动，"
    if (command == "research" and kind == "SemanticNavigationPending"
            and outcome == "navigation-pending" and target == "main/storage"):
        return "仓库入口已点击，母港仍未切换，未重复点击，"
    if (command == "opsi_stronghold" and kind == "SemanticNavigationPending"
            and outcome == "navigation-pending"
            and target in ("os/globe/zone-type/safe", "os/globe/zone-type/dangerous")):
        return "仍停在档案海域选择页，未重复切换或进入海域，"
    if (command == "opsi_stronghold" and kind == "SemanticInputBlocked"
            and target == "os/globe/zone/unpin" and outcome == "input-unavailable"):
        if error.get("blockers") == ["loading"]:
            return "海域标记被加载界面遮挡，未拖动，"
        if error.get("blockers") == ["guild-message"]:
            return "海域标记被舰队通知遮挡，未拖动，"
        return "海域标记受到遮挡，未拖动，"
    if command == "dorm" and kind == "AlasSemanticDormFeedResultUnproven" and outcome == "result-unproven":
        requested, verified = error.get("feed_requested"), error.get("feed_verified")
        if type(requested) is int and type(verified) is int and 0 < verified < requested:
            return f"本批计划投喂 {requested} 份，已核实 {verified} 份，后续结果待确认，"
        return "投喂结果尚未确认，未重复提交，"
    if kind == "AlasSemanticActionDeferred" and outcome == "action-deferred" and isinstance(message, str):
        if message == "记录仪适应性提升已核实，结果页无法安全关闭，未重复提交能源":
            return "已核实记录仪提升，未重复提交能源，"
        if message == "明石商店遮挡海域，未购买或点击底层地图，延后当前任务":
            return "明石商店遮挡地图，未购买，"
        if message in ("明石商店返回后前景变化，未重复点击", "明石商店返回后未确认原海域，未重复点击",
                       "明石商店在返回后发生变化，未再次返回"):
            return "未确认明石商店返回结果，未重复点击，"
        if message in ("明石商店身份不明确，未返回", "明石商店返回前状态未更新或身份变化，未点击"):
            return "未核实明石商店，未点击返回，"
        return _KNOWN_DEFERRED_ACTIONS.get((command, message), fallback)
    if command == "shipyard" and kind == "SemanticTargetNotActionable" and target == "shipyard/series/open":
        return "期数按钮暂不可用，"
    if (command in ("shop_frequent", "shop_once") and kind == "SemanticInputBlocked"
            and isinstance(target, str) and re.fullmatch(r"shop/item/[0-9]+", target)
            and error.get("blockers") == ["同款商品有多种价格或币种，兑换弹窗无法核实扣费，未购买"]):
        return "同款商品价格或币种不同，无法核实扣费，未购买，"
    return fallback


def _deferred_history(task: dict, started: int | None) -> str:
    """Use only the schedule recorded with this attempt, never today's live settings."""
    outcome = task.get("task_outcome")
    config = task.get("final_task_config")
    selected = task.get("selected_task")
    elapsed = task.get("elapsed_seconds")
    if (started is None or task.get("return") is not None or task.get("exception")
            or not isinstance(outcome, dict) or outcome.get("task") != task["command"]
            or not isinstance(outcome.get("outcome"), str) or outcome["outcome"] not in _DEFERRED_REASONS
            or not isinstance(selected, str) or selected.lower() != task["command"].replace("_", "").lower()
            or type(elapsed) not in (int, float) or not 0 <= elapsed <= 2**31
            or not isinstance(config, dict)):
        return ""
    scheduler = config.get("Scheduler")
    if (not isinstance(scheduler, dict) or scheduler.get("Enable") is not True
            or scheduler.get("Command") != selected):
        return ""
    value = scheduler.get("NextRun")
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}", value):
        return ""
    try:
        due = datetime.fromisoformat(value)
        if due.timestamp() <= task["started_at"] + elapsed:
            return ""
    except (ValueError, OSError, OverflowError):
        return ""
    detail = _deferred_reason(task["command"], outcome["outcome"], task.get("native_error"))
    return " · " + detail + "延后至 " + due.strftime("%m-%d %H:%M")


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
    failed, deferred, command, current, history = 0, 0, "", "", []
    stop_detail = ""
    starts = []
    totals = {}
    interrupted = ""
    isolated = []
    retries = recovered = restarts = 0
    for i, task in enumerate(tasks):
        check(isinstance(task, dict) and type(task.get("terminal")) is bool, "任务收据不完整")
        command = token(task.get("command"), "原生命令")
        at = task.get("started_at")
        if type(at) not in (int, float) or not 0 <= at <= 253402214400:
            at = None
        delayed = ""
        if (task["terminal"] and i == len(tasks) - 1 and command == "restart"
                and task.get("startup_interrupted") in ("stop", "agreement", "login")
                and not task.get("exception") and not task.get("return")):
            interrupted = task["startup_interrupted"]
            status = "等待授权" if interrupted != "stop" else "已停止"
        elif (task["terminal"] and i == len(tasks) - 1
              and (command, task.get("operator_interrupted")) in (
                  ("commission", "commission-reward"), ("tactical", "tactical-reward"),
                  ("exercise", "exercise-overview"))
              and task.get("return") is None and not task.get("exception")
              and data.get("cooperative_stop_request", {}).get("reason") in ("stop-file", "deadline")):
            status = "已在演习列表停止，未开启下一场" if command == "exercise" else "已请求停止，未完成"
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
                status = "报错保护，停止当前模板"
            stats = totals.setdefault(command, {"command": command, "returned": 0, "failed": 0, "duration": 0, "timed": 0})
            stats["returned" if returned else "failed"] += 1
            if status == "未成功":
                delayed = _deferred_history(task, at)
                if delayed:
                    deferred += 1
                    stats["deferred"] = stats.get("deferred", 0) + 1
            if detail := task_fault_detail(task):
                status += " · " + detail
            attempts = task.get("observation_retries")
            if isinstance(attempts, dict):
                reads = sum(n for n in attempts.values() if type(n) is int and 0 < n < 10**7)
                retries += reads
                if reads:
                    status += f" · 重读 {reads} 次"
            step = task.get("recovery_step")
            if isinstance(step, dict):
                if step.get("action") == "restart-requested":
                    restarts += 1
                    status += " · 已请求 ALAS 重启游戏"
                if (action is None and delayed and isinstance(task.get("recovery"), dict)
                        and task["recovery"].get("decision") in ("defer-local", "defer-transient")):
                    recovered += 1
            protection = protective_stop_detail(task)
            if protection:
                status += " · " + protection
                if i == len(tasks) - 1:
                    stop_detail = protection
            elif (not returned and task.get("exception") and isinstance(task.get("recovery"), dict)
                  and task["recovery"].get("decision") == "effect-unverified"):
                # Legacy receipts may lack the source metadata needed for the overview.
                status += " · 操作结果待核实，未自动重试"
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
            starts.append(int(at) if at is not None else None)
            stamp = datetime.fromtimestamp(at).strftime("%m-%d %H:%M:%S") if at is not None else "时间未知"
            duration = (
                f" · {float(task['elapsed_seconds']):.1f}s" if task.get("elapsed_seconds") is not None else ""
            )
            history.append(f"{stamp}  {command} · {status}{duration}{delayed}")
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
        # A cooperative exit after an earlier deferral does not turn that
        # task into a success, nor did the scheduler itself crash.
        requested = (data.get("native_stop_exit") is True and bool(tasks)
                     and all(t["terminal"] and not t.get("exception") for t in tasks)
                     and ((reason == "stop-file" and data.get("stop_file_requested") is True)
                          or (reason == "deadline" and bool(stop_at))))
        clean = requested or ((passed or cancelled or manual or stopped) and not failed)
        state = "stopped" if clean and cleanup is True and not errors else "failed"
        if state == "stopped":
            detail = "启动期间已按请求停止，未执行任务" if cancelled else "上次调度已退出"
            if manual:
                detail = "等待官方授权，请在实例管理中使用临时登录"
            elif stopped:
                detail = "游戏启动期间已按请求停止"
            elif requested and deferred:
                other = f"，{failed - deferred} 次未成功" if failed > deferred else ""
                detail = f"按请求停止 · {deferred} 次任务已延后{other}，请查看历史"
            elif requested and failed:
                detail = f"按请求停止 · {failed} 次任务未成功，请查看历史"
        else:
            if stop_detail:
                detail = "当前模板已停止 · " + stop_detail
            else:
                detail = ("任务故障保护已停止当前模板，请检查日志" if reason == "task-failures"
                          else "上次运行异常，请检查收据")
        if cleanup is not True:
            detail += " · 清理未确认"
        elif state == "stopped":
            detail += " · 清理已确认"
    else:
        state = "running"
        detail = f"执行中 · {command}" if tasks and not tasks[-1]["terminal"] else "等待原生调度"
    worker_recovery = data.get("worker_recovery")
    if isinstance(worker_recovery, dict):
        if worker_recovery.get("status") == "verified":
            detail += " · 已自动接续"
        elif worker_recovery.get("status") == "checking":
            detail = ("正在核实原游戏进程和母港" if not terminal
                      else "自动接续已停止，未确认原游戏进程和母港 · " + detail)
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
        deferred=deferred,
        observation_retries=retries,
        recovery_deferrals=recovered,
        recovery_restarts=restarts,
        worker_resumed=isinstance(worker_recovery, dict) and worker_recovery.get("status") == "verified",
    )


def observe(bundle: Bundle) -> tuple[Session | None, Report]:
    session = Session.read(bundle)
    if session is None:
        return None, Report()
    stat = session.output.stat()
    version = stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
    result = _summary(session, version)
    check(Session.read(bundle) == session, "进程记录已切换，等待下一次刷新")
    if session.config != bundle.name:
        if result.state == "stopped":
            return session, Report("idle", "上次记录属于其他配置")
        return session, Report("foreign", "其他配置正在占用或尚未完成清理")
    if result.state == "running":
        if not session.matches_process(bundle):
            if _interrupted_reboot(bundle, session, version):
                return session, replace(
                    result, state="failed", current_task="", stale=True, interrupted_reboot=True,
                    detail="电脑重启中断了上次调度，任务结果未确认。可手动启动，保留上次收据并重新核对设备。",
                )
            if _interrupted_idle(bundle, session, version):
                return session, replace(
                    result, state="failed", current_task="", stale=True, interrupted_idle=True,
                    detail="上次调度在返回母港后中断，缺少退出回执。重新启动时将核对设备占用，保留上次记录。",
                )
            return session, replace(
                result, state="unknown", current_task="", detail="未确认进程身份，请检查收据", stale=True
            )
        if session.stop_file.is_file() or result.stop_reason:
            return session, replace(result, state="stopping", detail="已请求停止 · 等待退出回执")
    return session, result
