"""Optional task-local failure handling at the managed ALAS run boundary."""
from __future__ import annotations

import time

from .config_sync import profile_lock
from .console.files import Bundle, check

SETTING = "Alas.Error.IsolateFailedTask"
STORAGE_KEY = "HeadlessIsolateFailedTask"
ATTEMPTS = 3
WINDOW = 30 * 60
MAX_TASKS = 3


def enabled(data):
    group = data.get("Alas", {}).get("Storage")
    storage = group.get("Storage") if isinstance(group, dict) else None
    return isinstance(storage, dict) and storage.get(STORAGE_KEY) is True


def set_enabled(data, value):
    check(type(value) is bool, "任务隔离开关须为布尔值")
    group = data["Alas"].setdefault("Storage", {})
    check(isinstance(group, dict), "ALAS 存储分组无效")
    storage = group.setdefault("Storage", {})
    check(isinstance(storage, dict), "ALAS 存储字段无效")
    if value:
        storage[STORAGE_KEY] = True
    else:
        storage.pop(STORAGE_KEY, None)


class FailureIsolation:
    """ALAS owns retries, restart requests and queue order. Never retry an input here."""

    def __init__(self, runtime_path, config_path, logger):
        self.runtime_path = runtime_path
        self.config_path = config_path
        self.logger = logger
        self.missing = {}
        self.shared_failures = set()
        self.recent = {}
        self.suspended = set()

    def _disable(self, config, task):
        from .console.control import save_config

        # Reopen the current profile under the same lock used by live Web edits.
        # Never save the runner's stale in-memory copy over a concurrent edit.
        with profile_lock(self.config_path):
            bundle, data = Bundle.load(self.runtime_path.parent)
            check(bundle.runtime_path == self.runtime_path and bundle.config_path == self.config_path
                  and bundle.name == config.config_name, "运行包绑定已改变")
            if not enabled(data) or data["Alas"]["Error"].get("HandleError") is not True:
                return None
            targets = [key for key, row in data.items() if isinstance(row, dict)
                       and row.get("Scheduler", {}).get("Command") == task]
            check(targets == [task], "无法唯一识别报错任务")
            scheduler = data[task]["Scheduler"]
            meta = config.args[task]["Scheduler"]["Enable"]
            if meta["type"] == "checkbox" and meta.get("display") not in ("hide", "readonly", "disabled"):
                if scheduler["Enable"] is True:
                    scheduler["Enable"] = False
                    save_config(bundle, data)
                check(Bundle.load(bundle.directory)[1][task]["Scheduler"]["Enable"] is False,
                      "未确认任务开关已关闭")
                return "disabled"
            check(meta["type"] in ("lock", "state"), "无法识别任务开关")
            return "suspended"

    def finish(self, app, session, record):
        """Preserve the actual result in the receipt, including on automatic shutdown."""
        result = record["return"]
        task = record["selected_task"]
        config = app.config
        if result is True or not app.failure_record.get(task):
            self.shared_failures.discard(task)
        if (task == "Restart" or app.stop_event.is_set() or result is True
                or not enabled(config.data) or config.Error_HandleError is not True):
            self.missing.pop(task, None)
            return result
        outcome = getattr(session, "last_task_outcome", None) or {}
        cause = (getattr(session, "last_task_error", None) or {}).get("type")
        if outcome.get("task") != record["command"] or config.task.command != task:
            return result
        if result is False:
            # The original loop increments this counter *after* run returns.
            self.missing.pop(task, None)
            if outcome.get("outcome") != "raised" or cause not in (
                    "GameStuckError", "GameTooManyClickError", "GameBugError"):
                self.shared_failures.add(task)
                return result
            # The native failure counter also includes game/connection faults.
            # A mixed streak must retain the original recovery and stop path.
            if task in self.shared_failures:
                return result
            count = app.failure_record.get(task, 0) + 1
        elif (result is None and outcome.get("outcome") == "capability-unavailable"
              and cause in ("AlasSemanticUnmapped", "UnknownObservationError", "UnsupportedPixelRead")):
            # Native deferrals have no failure_record. Count only repeated missing
            # ports, never cooldowns, uncertainty, prerequisites or pending UI.
            count = self.missing[task] = self.missing.get(task, 0) + 1
        else:
            self.missing.pop(task, None)
            return result
        if count < ATTEMPTS:
            return result

        now = time.monotonic()
        self.recent = {name: at for name, at in self.recent.items() if now - at < WINDOW}
        distinct = len(set(self.recent) | {task})
        event = record["failure_isolation"] = dict(task=task, cause=cause, attempts=count,
                                                 distinct=distinct, window_seconds=WINDOW)
        message = f"任务 {task} 连续失败 {count} 次（{cause}）"
        if distinct >= MAX_TASKS:
            event["action"] = "stop_all"
            self.logger.critical(f"{message}，30 分钟内 {distinct} 个不同任务达到阈值，自动停止全部调度")
            app.stop_event.set()
            return result
        try:
            action = self._disable(config, task)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            event.update(action="stop_all", error=type(exc).__name__)
            self.logger.critical(f"{message}，未能确认任务隔离，自动停止全部调度")
            app.stop_event.set()
            return result
        if not action:
            record.pop("failure_isolation")
            return result
        self.recent[task] = now
        self.missing.pop(task, None)
        self.suspended.add(task)
        event["action"] = action
        label = "报错自动关闭，已保存禁用状态" if action == "disabled" else "报错自动暂停，固定任务仅本轮停用"
        self.logger.warning(f"{message}，{label}，继续调度其他任务（30 分钟内 {distinct}/{MAX_TASKS}）")
        # Use the installed semantic loop's deferred outcome. Do not manufacture
        # success or cancel a Restart that ALAS already requested.
        app.failure_record.pop(task, None)
        return None
