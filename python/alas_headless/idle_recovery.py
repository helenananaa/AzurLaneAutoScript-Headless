"""A narrowly scoped handoff between two workers of the same local launch."""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime

from .console.files import Bundle, check, read_json
from .console.receipts import Session, observe
from .recovery_evidence import pending_effects

ENV = "ALAS_HEADLESS_IDLE_RESUME"
LAUNCH_ENV = "ALAS_HEADLESS_CONTROLLER_LAUNCH"
SCHEMA = "alas-headless.idle-checkpoint/v1"


def eligible(bundle, data):
    if (bundle.backend != "external-adb" or bundle.budgets
            or data.get("Alas", {}).get("Error", {}).get("HandleError") is not True):
        return False
    manifest, _ = read_json(bundle.directory / "manifest.json", "运行包")
    runtime, _ = read_json(bundle.runtime_path, "运行时配置")
    return (manifest.get("schema") == "alas-headless.task-profile/v2"
            and manifest.get("machine", {}).get("kind") == "mumu"
            and runtime.get("manage_angle_routing") is False)


def _clean(bundle):
    return not any(pending_effects(bundle.directory / journal / bundle.name)
                   for journal in ("cn-exchanges", "en-exchanges"))


class _HomeUnavailable(ValueError):
    """A fixed, public diagnostic. Never forward transport messages to the log."""


class _HomeMounting(_HomeUnavailable):
    def __init__(self, sample):
        super().__init__("母港仍在加载或出击入口尚未就绪")
        self.sample = sample


def _home(session, runtime, pid, fingerprint):
    from .adapter.managed_recovery import _probe

    probe = _probe(session, runtime, pid, fingerprint)
    if not probe["identity"]:
        raise _HomeUnavailable("游戏身份或前台已变化")
    if not probe["complete"]:
        raise _HomeUnavailable("语义帧不完整")
    if probe["page"] == "home" and probe["actionable"] and not probe["blocked"]:
        return probe
    if probe["page"] == "loading" or (probe["page"] == "home" and not probe["blocked"]):
        raise _HomeMounting(probe)
    raise _HomeUnavailable("未确认无阻挡的母港")


def _settled_home(session, runtime, pid, fingerprint, stopped, stop_file):
    """Wait for an animating home only while arming, never when resuming."""
    try:
        return _home(session, runtime, pid, fingerprint)
    except _HomeMounting as exc:
        previous = exc.sample
    # Page arrival can precede the end of the entry animation. Require two
    # newer actionable frames after a miss. Never retry an identity/lease
    # error or accept a click, owner change or a regressing generation.
    ready = None
    for _ in range(8):
        if stop_file.exists() or stopped.wait(.25):
            return None
        try:
            current = _home(session, runtime, pid, fingerprint)
            actionable = True
        except _HomeMounting as exc:
            current = exc.sample
            actionable = False
        if (current["generation"] < previous["generation"] or current["scene"] != previous["scene"]
                or current["dispatches"] != previous["dispatches"]
                or current["generation"] == previous["generation"] and current != previous):
            raise _HomeUnavailable("等待母港时场景、输入或帧顺序发生变化")
        if current["generation"] > previous["generation"]:
            if actionable and ready is not None:
                return current
            ready = current if actionable else None
        previous = current
    raise _HomeUnavailable("等待后仍未连续确认母港出击入口")


def _retry_state(output, receipt, data):
    """Reconstruct outstanding local faults from the worker's own terminal rows.

    A waiting goto_main is filed under the *next* scheduled task. It must never
    clear that task's streak. No retry, launch or input is granted by this data.
    """
    from .recovery_evidence import expand_task
    from .recovery_policy import ATTEMPTS, fault_inputs, task_matches
    from .recovery_replay import _decision
    from .task_isolation import enabled

    prior = receipt.get("worker_recovery") or {}
    inherited = prior.get("retry_state", {})
    check(not inherited or prior.get("status") == "verified", "尚未核实上次接续")
    pending = dict(inherited.get("pending", {}))
    restarts = list(inherited.get("restarts", []))
    tails = {}
    for ordinal, row in enumerate(receipt["tasks"], 1):
        step = row.get("recovery_step") or {}
        if step.get("action") == "restart-requested":
            restarts.append(step.get("requested_at"))
        name = row.get("selected_task")
        if name not in pending and name not in tails and step.get("isolate") is not True:
            continue
        if not task_matches(name, row.get("command")):
            continue
        if ((row.get("recovery") or {}).get("decision") == "defer-local"
                and step.get("isolate") is True):
            tails.setdefault(name, []).append((ordinal, row))
        else:
            # A successful run or another outcome ends a purely local streak.
            pending.pop(name, None)
            tails.pop(name, None)

    for name, rows in tails.items():
        count = pending.get(name, {}).get("attempts", 0)
        check(type(count) is int and count >= 0 and count + len(rows) < ATTEMPTS,
              "任务连续失败次数与接续范围不符")
        for ordinal, row in rows:
            task = expand_task(output, ordinal, row)
            step = task["recovery_step"]
            count += 1
            proof = fault_inputs(task)
            check(task.get("terminal") is True and not task.get("failure_isolation")
                  and not task.get("failed_click") and proof and proof["taps"] == proof["dispatches"]
                  and task["fault_frame"]["uncertain"] is False and task["fault_frame"]["units"] == 0
                  and task["recovery"]["units"] == 0 and _decision(task) == "defer-local"
                  and proof["generation"] <= task["recovery"]["generation"]
                  and proof["dispatches"] <= task["recovery"]["dispatches"]
                  and step["attempts"] == count and step["escalation"] == "defer"
                  and step["action"] in ("defer", "restart-requested"), "延后任务的恢复记录无法核对")
        schedule = task["final_task_config"]["Scheduler"]
        check(schedule.get("Command") == name and schedule.get("Enable") is True,
              "上次延后任务的开关或命令已改变")
        pending[name] = dict(attempts=count, next_run=schedule["NextRun"])

    for name, saved in pending.items():
        schedule = data.get(name, {}).get("Scheduler", {})
        check(enabled(data) and isinstance(name, str) and schedule.get("Command") == name
              and schedule.get("Enable") is True and type(saved.get("attempts")) is int
              and 0 < saved["attempts"] < ATTEMPTS and isinstance(saved.get("next_run"), str)
              and saved["next_run"] and saved["next_run"] == schedule.get("NextRun"),
              "延后任务的排期、开关或失败次数发生变化")
    # Windows monotonic time is shared by processes on this boot. The usual
    # 30-minute filter still runs before the next native Restart request.
    restarts = restarts[-2:]
    check(all(type(at) in (float, int) and 0 < at <= time.monotonic() for at in restarts)
          and restarts == sorted(restarts), "无法核对本轮重启请求")
    return dict(pending=pending, restarts=restarts) if pending or restarts else {}


def _counts(retries):
    return {name: item["attempts"] for name, item in retries.get("pending", {}).items()}


def restore_retry_state(marker, isolation, worker_recovery, logger):
    """Restore only after the original controller, locks and live home have all been verified."""
    retries = marker.get("retry_state")
    if not retries:
        return
    check(not isolation.missing and not isolation.restart_requests, "接续前已有其他调度记录")
    isolation.missing.update(_counts(retries))
    isolation.restart_requests.extend(retries["restarts"])
    worker_recovery["retry_state"] = retries
    for name, count in isolation.missing.items():
        logger.warning(f"任务 {name} 已接续连续失败 {count} 次，保留 ALAS 原排期")


def _checkpoint(app, result, session, runtime, output, isolation):
    task = result["tasks"][-1] if result["tasks"] else {}
    project = result.get("project", {})
    if (not re.fullmatch(r"operator-tui-[a-f0-9]{32}\.json", output.name)
            or task.get("command") != "goto_main" or task.get("return") is not True
            or task.get("native_error") or not task.get("terminal") or project.get("owned") is not False
            or project.get("started_emulator") or app.stop_event.is_set()
            or result.get("cooperative_stop_request") or app.config.Error_HandleError is not True
            or app.config.Optimization_WhenTaskQueueEmpty != "goto_main"
            or any(app.failure_record.values()) or isolation.suspended
            or getattr(app, "_semantic_unavailable_tasks", None)
            or isolation.transient or isolation.shared_failures
            or any(row.get("exception") or row.get("failure_isolation")
                   or (row.get("task_outcome") or {}).get("outcome") == "result-unproven"
                   or (row.get("fault_frame") or {}).get("uncertain") for row in result["tasks"])):
        return None
    bundle, data = Bundle.load(output.parent)
    owner = Session.read(bundle)
    if (not eligible(bundle, data) or not owner or owner.pid != os.getpid() or owner.output != output
            or owner.stop_file.exists() or not _clean(bundle)):
        return None
    from .recovery_policy import WINDOW

    retries = _retry_state(output, result, data)
    now = time.monotonic()
    if (_counts(retries) != isolation.missing
            or [t for t in retries.get("restarts", []) if now - t < WINDOW]
            != [t for t in getattr(isolation, "restart_requests", ()) if now - t < WINDOW]):
        return None
    handle = session.runtime_handle
    pid, fingerprint = handle.pid, handle.fingerprint_sha256
    try:
        sample = _settled_home(session, runtime, pid, fingerprint, app.stop_event, owner.stop_file)
    finally:
        session._frame_clock.release_frame()
    if (sample is not None and not app.stop_event.is_set() and not owner.stop_file.exists()
            and Session.read(bundle) == owner and Bundle.load(output.parent)[0] == bundle and _clean(bundle)):
        marker = dict(schema=SCHEMA, worker=owner.pid, game_pid=pid, generation=sample["generation"],
                      scene=sample["scene"], fingerprint=fingerprint, revision=bundle.revision,
                      timestamp=int(time.time()))
        if retries:
            marker["retry_state"] = retries
        return marker


def install_idle_checkpoint(app, result, get_session, runtime, output, isolation, save, logger):
    """The original wait is the only code allowed to run with the checkpoint armed."""
    original = app.wait_until

    def wait(future):
        try:
            checkpoint = _checkpoint(app, result, get_session(), runtime, output, isolation)
        except Exception as exc:
            reason = str(exc) if isinstance(exc, _HomeUnavailable) else type(exc).__name__
            logger.warning(f"未建立自动接续记录（{reason}），继续 ALAS 原生等待")
            checkpoint = None
        if checkpoint is None:
            return original(future)
        result["idle_checkpoint"] = checkpoint
        try:
            save()
            return original(future)
        finally:
            # Until this publication succeeds the worker may not leave its wait
            # for another operation. The usual terminal path handles I/O faults.
            result.pop("idle_checkpoint", None)
            save()

    app.wait_until = wait


def resume_request(bundle, session, *, now=None):
    """Require the original managed PID to be gone and its exact idle receipt unchanged."""
    now = time.time() if now is None else now
    current, report = observe(bundle)
    check(current == session and report.interrupted_idle and session.config == bundle.name,
          "未确认上次调度在母港等待时中断")
    current_bundle, data = Bundle.load(bundle.directory)
    check(current_bundle == bundle and eligible(bundle, data) and _clean(bundle),
          "任务配置变化或仍有待核实交易")
    receipt, digest = read_json(session.output, "上次调度收据", limit=96 << 20)
    marker = receipt.get("idle_checkpoint")
    check(isinstance(marker, dict) and marker.get("schema") == SCHEMA
          and marker.get("worker") == session.pid and marker.get("revision") == bundle.revision
          and type(marker.get("timestamp")) is int and 0 <= now - marker["timestamp"]
          and type(marker.get("game_pid")) is int and marker["game_pid"] > 0
          and type(marker.get("generation")) is int and marker["generation"] > 0
          and type(marker.get("scene")) is int and isinstance(marker.get("fingerprint"), str)
          and re.fullmatch("[0-9a-f]{64}", marker["fingerprint"])
          and not receipt.get("stop_file_requested") and not receipt.get("native_stop_exit")
          and not session.stop_file.exists() and Session.read(bundle) == session, "接续记录不完整或已过期")
    # Reject JSON booleans or floats substituted for integer failure counts.
    expected_retries = _retry_state(session.output, receipt, data)
    check(json.dumps(marker.get("retry_state", {}), sort_keys=True, allow_nan=False)
          == json.dumps(expected_retries, sort_keys=True, allow_nan=False),
          "接续时延后任务记录已变化")
    deadline = receipt.get("stop_at")
    if deadline or bundle.stop_local:
        stop = datetime.fromisoformat(deadline)
        check(stop.tzinfo and stop.timestamp() > now
              and stop.astimezone().strftime("%H:%M") == bundle.stop_local, "上次运行截止时间已过或已变化")
    token = json.dumps(dict(receipt=digest, output=session.output.name, worker=session.pid,
                            launch=session.launch_id, parent=session.parent_pid))
    return token, marker


def consume_request(token, directory, output, name, source_hash):
    """Recheck while the replacement owns both native locks, before publishing a new session."""
    bundle, _ = Bundle.load(directory)
    session = Session.read(bundle)
    check(session and output.parent == directory and output != session.output
          and bundle.name == name and bundle.revision.endswith(source_hash),
          "恢复期间模板或调度实例发生变化")
    expected, marker = resume_request(bundle, session)
    check(token == expected, "自动接续凭据已失效")
    return marker


def verify_reentry(session, runtime, marker, startup, stop_event):
    """A new native run must prove the same live home again before any login or restart."""
    generations = startup.get("generations") or ()
    check(startup.get("pid") == marker["game_pid"] and startup.get("pages") == ["home"]
          and startup.get("foreground") == runtime.component and len(generations) == 2
          and marker["generation"] < generations[0] < generations[1]
          and (startup.get("mode") == "attach" or (startup.get("mode") == "restart"
               and startup.get("reason") == "verify-selected-server" and not startup.get("inherited"))),
          "上次等待的游戏或页面已变化，未自动接续")
    try:
        previous = generations[-1]
        for _ in range(12):
            check(not stop_event.wait(.25), "已请求停止，取消自动接续")
            sample = _home(session, runtime, marker["game_pid"], marker["fingerprint"])
            check(sample["scene"] == marker["scene"] and sample["generation"] >= previous,
                  "母港场景或语义帧发生变化，未自动接续")
            if sample["generation"] > previous:
                return
        raise ValueError("母港语义帧未继续更新，未自动接续")
    finally:
        session._frame_clock.release_frame()
