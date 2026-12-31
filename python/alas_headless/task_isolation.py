"""Optional task-local failure handling at the managed ALAS run boundary."""
from __future__ import annotations

import time

from .config_sync import profile_lock
from .console.files import Bundle, check
from .recovery_policy import ATTEMPTS, WINDOW, MAX_TASKS, escalation, evaluate, verified_tower_result

SETTING = "Alas.Error.IsolateFailedTask"
STORAGE_KEY = "HeadlessIsolateFailedTask"


def enabled(data):
    alas = data.get("Alas")
    group = alas.get("Storage", {}) if isinstance(alas, dict) else None
    storage = group.get("Storage", {}) if isinstance(group, dict) else None
    return isinstance(storage, dict) and storage.get(STORAGE_KEY, True) is True


def set_enabled(data, value):
    check(type(value) is bool, "任务隔离开关须为布尔值")
    group = data["Alas"].setdefault("Storage", {})
    check(isinstance(group, dict), "ALAS 存储分组无效")
    storage = group.setdefault("Storage", {})
    check(isinstance(storage, dict), "ALAS 存储字段无效")
    # Keep an explicit opt-out across imports, reloads and upgrades.
    storage[STORAGE_KEY] = value


class FailureIsolation:
    """ALAS owns retries, restart requests and queue order. Never retry an input here."""

    def __init__(self, runtime_path, config_path, logger):
        self.runtime_path = runtime_path
        self.config_path = config_path
        self.logger = logger
        # Includes missing ports, verified task faults and local ALAS
        # failures. Idle recovery checks this map before arming.
        self.missing = {}
        self.shared_failures = set()
        self.recent = {}
        self.suspended = set()
        self.transient = []
        self.restart_requests = []

    def _local_failure(self, task, *, native_before=0):
        # The original loop increments failure_record after run(False), but
        # skips it entirely for a deferral. Do not add that count twice.
        count = max(self.missing.get(task, 0), native_before) + 1
        self.missing[task] = count
        return count

    def _outage(self, app, record, task, cause, now):
        self.missing.pop(task, None)
        self.transient = [at for at in self.transient if now - at < WINDOW] + [now]
        record["recovery_step"] = dict(action="wait", attempts=len(self.transient))
        if len(self.transient) >= ATTEMPTS:
            record["failure_isolation"] = dict(task=task, action="stop_all", cause=cause,
                                               attempts=len(self.transient), window_seconds=WINDOW)
            self.logger.critical("30 分钟内观测连续失效 3 次，停止当前模板调度，未禁用任何任务")
            app.stop_event.set()

    def _recovered(self, app, record, task, cause, now):
        """Count only verified task-local faults. A shared outage must not disable tasks."""
        evidence = record.get("recovery")
        if (not isinstance(evidence, dict) or evidence.get("task") != task
                or evidence.get("command") != record["command"] or evidence.get("cause") != cause
                or evidence.get("decision") not in ("defer-local", "defer-transient")
                or evaluate(evidence) != evidence["decision"]):
            self.logger.critical(f"任务 {task} 恢复凭据不完整，停止当前模板调度")
            record["failure_isolation"] = dict(action="stop_all", task=task, cause="invalid-recovery")
            app.stop_event.set()
            return
        if evidence["decision"] == "defer-transient":
            self._outage(app, record, task, cause, now)
            return
        count = self._local_failure(task)
        step = record["recovery_step"] = dict(action="defer", attempts=count)
        # A second failed navigation from an identified non-home page can
        # ask ALAS to schedule Restart. Never synchronously restart a client.
        self.restart_requests = [at for at in self.restart_requests if now - at < WINDOW]
        if (count == 2 and evidence["samples"][-1]["page"] != "home"
                and len(self.restart_requests) < 2 and not app.stop_event.is_set()
                and app.config.task_call("Restart", force_call=False)):
            self.restart_requests.append(now)
            step.update(action="restart-requested", requested_at=now)
            self.logger.warning(f"任务 {task} 连续两次未完成，已请求 ALAS 调度 Restart")
        return count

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
        isolate = enabled(config.data)
        evidence = record.get("fault_frame", {})
        if result is not True and evidence.get("uncertain") and not app.stop_event.is_set():
            record["failure_isolation"] = dict(task=task, action="stop_all", cause="uncertain-dispatch")
            self.logger.critical(f"任务 {task} 的输入结果未确认，停止当前模板，未重放操作")
            app.stop_event.set()
            return result
        if result is True and task != "Restart":
            self.transient.clear()
            record.pop("fault_frame", None)  # Native TaskEnd is ordinary completion.
            record.pop("recovery_frames", None)
        if result is True or not app.failure_record.get(task):
            self.shared_failures.discard(task)
        if (task == "Restart" or app.stop_event.is_set() or result is True
                or config.Error_HandleError is not True):
            self.missing.pop(task, None)
            return result
        outcome = getattr(session, "last_task_outcome", None) or {}
        cause = (getattr(session, "last_task_error", None) or {}).get("type")
        if outcome.get("task") != record["command"] or config.task.command != task:
            return result
        now = time.monotonic()
        if (result is None and outcome.get("outcome") == "action-deferred"
                and cause == "AlasSemanticActionDeferred" and verified_tower_result(record)):
            self.restart_requests = [at for at in self.restart_requests if now - at < WINDOW]
            if (len(self.restart_requests) < 2 and not app.stop_event.is_set()
                    and app.config.task_call("Restart", force_call=False)):
                self.restart_requests.append(now)
                record["recovery_step"] = dict(action="restart-requested", requested_at=now,
                                               cause="logging-tower-result")
                self.logger.warning(f"任务 {task} 已核实记录仪结果，未重复提交，已请求 ALAS 调度 Restart")
            else:
                self.logger.warning(f"任务 {task} 已核实记录仪结果，Restart 未安排，请检查任务设置和重启次数")
            self.missing.pop(task, None)
            return result
        if (result is None and outcome.get("outcome") == "observation-not-ready"
                and cause == "SemanticSnapshotStale" and evidence.get("uncertain") is False
                and session.last_task_error.get("input_outcome_uncertain") is False):
            self._outage(app, record, task, cause, now)
            return result
        recovered = result is None and outcome.get("outcome") == "recovery-deferred"
        if recovered:
            count = self._recovered(app, record, task, cause, now)
            if count is None:
                return result
        elif not isolate:
            self.missing.pop(task, None)
            return result
        elif result is False:
            if outcome.get("outcome") != "raised" or cause not in (
                    "GameStuckError", "GameTooManyClickError", "GameBugError"):
                self.missing.pop(task, None)
                self.shared_failures.add(task)
                return result
            # The native failure counter also includes game/connection faults.
            # A mixed streak must retain the original recovery and stop path.
            if task in self.shared_failures:
                self.missing.pop(task, None)
                return result
            count = self._local_failure(task, native_before=app.failure_record.get(task, 0))
        elif (result is None and outcome.get("outcome") == "navigation-pending"
              and cause == "SemanticCommissionStatusDeferred" and task == "Commission"):
            from .recovery_policy import verified_commission_gap

            if not verified_commission_gap(record):
                self.missing.pop(task, None)
                self.logger.warning("紧急委托状态缺失，证据不足，未累计失败次数")
                return result
            count = self._local_failure(task)
            self.logger.warning(f"任务 Commission 紧急委托状态缺失，连续失败 {count}/{ATTEMPTS} 次，未重复领取或派遣")
        elif (result is None and outcome.get("outcome") == "capability-unavailable"
              and cause in ("AlasSemanticUnmapped", "UnknownObservationError", "UnsupportedPixelRead")):
            # Native deferrals have no failure_record. Count only repeated missing
            # ports, never cooldowns, uncertainty, prerequisites or pending UI.
            count = self._local_failure(task)
        else:
            self.missing.pop(task, None)
            return result
        self.recent = {name: at for name, at in self.recent.items() if now - at < WINDOW}
        distinct = len(set(self.recent) | {task})
        decision = escalation(count, distinct, isolate=isolate)
        if recovered:
            record["recovery_step"].update(distinct=distinct, isolate=isolate, escalation=decision)
        if decision == "defer":
            if recovered and record["recovery"].get("boundary"):
                self.logger.warning(f"任务 {task} 内部异常（{cause}），连续失败 {count}/{ATTEMPTS} 次，"
                                    "本次已延后，继续调度其他任务")
            return result
        event = record["failure_isolation"] = dict(task=task, cause=cause, attempts=count,
                                                 distinct=distinct, window_seconds=WINDOW)
        message = f"任务 {task} 连续失败 {count} 次（{cause}）"
        if decision == "stop_all":
            event["action"] = "stop_all"
            reason = f"30 分钟内 {distinct} 个不同任务达到阈值" if isolate else "未开启单任务隔离"
            self.logger.critical(f"{message}，{reason}，自动停止全部调度（仅当前模板）")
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
            self.missing.pop(task, None)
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
