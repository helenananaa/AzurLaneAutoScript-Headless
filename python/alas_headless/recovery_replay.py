"""Offline incident replay. No ALAS executable, credentials, Android or network required.

Example: python -m alas_headless.recovery_replay <receipt.json or profile directory>
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import zlib

from .console.files import read_json
from .game_monitor import PAGES
from .recovery_evidence import expand_task
from .recovery_policy import SCHEMA, escalation, evaluate, markers, surface, task_boundary, task_fault_detail, task_matches, verified_tower_result

_RECEIPT = "alas-headless.original-scheduler-live/v1"
_DEFERRED = frozenset(("action-deferred", "navigation-pending", "prerequisite-pending",
                       "observation-not-ready", "input-unavailable", "capability-unavailable",
                       "result-unproven"))


def _digest(payload):
    # Check the wire data independently of the game adapter and its native
    # dependencies. The portable controller has no ALAS or NumPy installation.
    raw = json.dumps(payload, allow_nan=False, sort_keys=True, separators=(",", ":")).encode("utf8")
    return hashlib.sha256(raw).hexdigest()


def replay_frame(raw):
    """Re-parse an exact stored frame, never merge it with later observations."""
    if (not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9._:-]*", raw["frame_id"])
            or not re.fullmatch("[a-f0-9]{64}", raw["fingerprint_sha256"])
            or type(raw["captured_monotonic_ns"]) is not int or raw["captured_monotonic_ns"] <= 0
            or type(raw["age_ms"]) not in (int, float) or not math.isfinite(raw["age_ms"])
            or raw["age_ms"] < 0):
        raise ValueError("bad frame header")
    if _digest(raw["projections"]) != raw["raw_state_sha256"]:
        raise ValueError("frame digest changed")
    return _parse(raw["projections"], raw["pid"], raw["generation"], raw["scene_handle"])


def replay_history(record):
    """Verify the new button-only incident history without inventing a missing UI."""
    state = record["state"]
    if _digest(state) != record["sha256"]:
        raise ValueError("history digest changed")
    pages = _parse(state, state["snapshot"]["pid"], record["generation"], record["scene"])
    if record["pages"] != pages:
        raise ValueError("replayed page markers differ")
    return pages


def _parse(projections, pid, generation, scene):
    from .semantic_oracle import OracleFingerprint, SemanticOracle

    if (type(pid) is not int or pid <= 0 or type(generation) is not int or generation < 0
            or type(scene) is not int):
        raise ValueError("invalid frame identity")
    snapshot = projections["snapshot"]

    def request(line):
        if line == "GET /v1/state\n":
            return dict(protocol_schema="alas-headless.observer/v1", status="ok",
                        snapshot=snapshot, buttons=projections["buttons"])
        if line == "GET /v1/ui\n":
            return projections["ui"]
        raise ValueError("unrecorded endpoint")

    def no_input(*_):
        raise AssertionError("offline replay attempted input or live foreground access")

    # The historical frame can test parsing and page recognition only. It
    # proves neither current foreground, user identity nor input authority.
    reader = SemanticOracle(request, no_input, no_input, OracleFingerprint(
        package=snapshot["package"], component="offline", driver_revision=snapshot["driver_revision"],
        expected_pid=pid), sleep=lambda _: None, swipe=no_input)
    state = reader.read_state(check_foreground=False)
    if state.generation != generation or scene != state.scene_handle:
        raise ValueError("frame changed")
    if "ui" in projections:
        ui = reader.read_ui_state(check_foreground=False)
        if ui.generation != state.generation:
            raise ValueError("mixed frame")
    return markers(b.path for b in state.buttons if b.active_in_hierarchy)


def _frames(task):
    for record in task.get("recovery_frames", ()):
        yield replay_history, record, "任务观测"
    failed = task.get("failed_presence") or {}
    for key in ("retained_screenshot_at_session_entry", "retained_screenshot_before_diagnostic_reads"):
        frame = (failed.get(key) or {}).get("frame")
        if frame is not None:
            yield replay_frame, frame, "开始读取" if key.endswith("_entry") else "诊断前"


def _timeline(event, label, generation, pages):
    if (event is not None and type(generation) is int and 0 < generation < 2**53
            and isinstance(pages, list) and all(isinstance(p, str) and p in PAGES for p in pages)):
        event.setdefault("timeline", []).append(dict(label=label, generation=generation, pages=pages))


def _web_event(task, event, titles, action):
    from .console.receipts import _deferred_reason
    from .recovery_policy import protective_stop_detail

    name, command = task.get("selected_task"), task.get("command")
    if task_matches(name, command) and name in titles:
        event["title"] = titles[name]
    elif command in ("goto_main", "restart"):
        event["title"] = "回港" if command == "goto_main" else "重启游戏"
    if action in ("disabled", "suspended", "stop_all"):
        event["action"] = action
    elif (task.get("recovery_step") or {}).get("action") == "restart-requested":
        event["action"] = "restart-requested"
    if event["decision"] in _DEFERRED and isinstance(command, str):
        # Use the console's fixed public descriptions, never raw error messages.
        detail = _deferred_reason(command, event["decision"], task.get("native_error"))
        if detail:
            event["detail"] = detail.rstrip("，")
    if event["decision"] == "defer-local" and (detail := task_fault_detail(task)):
        event["detail"] = detail if action else detail + "，交给 ALAS 延后"
    if event["decision"] != "mismatch" and (reason := protective_stop_detail(task)):
        event["detail"] = reason
    if (event["decision"] == "native-failure"
            and (task.get("native_error") or {}).get("type") == "GameStuckError"):
        event["detail"] = "等待页面变化超时，ALAS 判定任务卡住"


def _storage_activity(task):
    """Expose typed counts only. Neither a dispatch nor a drag proves an item was acquired."""
    counts = {}
    scrolls = task.get("storage_scrolls", [])
    if not isinstance(scrolls, list):
        raise ValueError("invalid storage scroll history")
    for entry in scrolls:
        if (not isinstance(entry, dict) or entry.get("semantic_id") not in (
                "storage/material/scroll", "storage/equipment/scroll")
                or any(type(entry.get(k)) is not int for k in ("generation", "post_generation"))
                or not 0 < entry["generation"] < entry["post_generation"]
                or any(type(entry.get(k)) not in (int, float) or not 0 <= entry[k] <= 1
                       for k in ("before_position", "after_position", "requested_position"))):
            raise ValueError("invalid storage scroll evidence")
    if scrolls:
        counts["storage_scrolls"] = len(scrolls)
    units = task.get("action_units")
    units = units if isinstance(units, dict) else {}
    for name, number in (("unverified_storage_scrolls", task.get("unverified_storage_scrolls", 0)),
                         ("box_units", units.get("storage.box_use", 0)),
                         ("gear_units", units.get("storage.disassemble", 0))):
        if type(number) is not int or not 0 <= number < 2**53:
            raise ValueError("invalid storage action units")
        if number:
            counts[name] = number
    return counts


def _port_activity(task):
    """Count only typed port evidence. A scroll alone says nothing about a debit."""
    if "port_shop_scrolls" not in task and not (
            task.get("command") == "opsi_shop" and "opsi_purchases" in task):
        return {}
    scrolls, orders = task.get("port_shop_scrolls", []), task.get("opsi_purchases", [])
    if (task.get("command") != "opsi_shop" or task.get("selected_task") != "OpsiShop"
            or not isinstance(scrolls, list) or not isinstance(orders, list)):
        raise ValueError("invalid port activity")

    def positive(n):
        return type(n) is int and 0 < n < 2**63

    def valid(entry):
        return (isinstance(entry, dict) and type(entry.get("index")) is int and entry["index"] >= 0
                and type(entry.get("verified")) is bool)

    counts = Counter()
    for entry in scrolls:
        if (not valid(entry) or entry.get("direction") not in ("up", "down")
                or not positive(entry.get("generation"))):
            raise ValueError("invalid port scroll")
        if entry["verified"]:
            if not positive(entry.get("after")) or entry["after"] <= entry["generation"]:
                raise ValueError("invalid port scroll outcome")
            counts["port_shop_scrolls"] += 1
        elif "after" in entry:
            raise ValueError("contradictory port scroll")
        else:
            counts["unverified_port_shop_scrolls"] += 1
    for order in orders:
        if (not valid(order) or not positive(order.get("price")) or not isinstance(order.get("item"), str)
                or not order["item"] or order.get("currency") != "SpecialExchangeTicket"
                or type(order.get("not_submitted", False)) is not bool):
            raise ValueError("invalid port exchange")
        if order["verified"]:
            if (order.get("not_submitted") or order.get("capability") != "shop.purchase"
                    or not positive(order.get("generation"))):
                raise ValueError("invalid port exchange outcome")
            counts["port_shop_confirmed"] += 1
        elif "generation" in order or "capability" in order:
            raise ValueError("contradictory port exchange")
        elif order.get("not_submitted"):
            counts["port_shop_not_submitted"] += 1
        else:
            counts["port_shop_unconfirmed"] += 1
    if orders:
        units = task.get("action_units", {})
        n = units.get("shop.purchase", 0) if isinstance(units, dict) else None
        if (type(n) is not int or not counts["port_shop_confirmed"] <= n
                <= counts["port_shop_confirmed"] + counts["port_shop_unconfirmed"]):
            raise ValueError("inconsistent port purchase count")
    return dict(counts)


def _effects(task):
    units = task.get("action_units")
    if not isinstance(units, dict) or any(type(value) is not int or value < 0 for value in units.values()):
        return None
    return sum(units.values())


def _exercise_yield(task):
    """An exercise stop may have earlier, fully recorded bouts in this call."""
    if (task.get("selected_task") != "Exercise" or task.get("command") != "exercise"
            or task.get("operator_interrupted") != "exercise-overview" or _effects(task) is None):
        return False
    actions, taps = task.get("actions"), task.get("native_taps")
    if (not isinstance(actions, list) or not isinstance(taps, list) or len(actions) != len(taps)
            or any(not isinstance(a, dict) or not isinstance(a.get("semantic_id"), str)
                   or not a["semantic_id"] for a in actions)
            or any(not isinstance(t, dict) or t.get("returned") is not True for t in taps)
            or any(task.get(k) for k in ("recording_error", "action_recording_errors",
                                         "resource_recording_error", "fault_frame_error"))):
        return False
    if "fault_frame" in task:
        fault = task["fault_frame"]
        if (not isinstance(fault, dict) or fault.get("pages") != ["exercise"]
                or fault.get("same_identity") is not True or fault.get("truncated") is not False
                or fault.get("uncertain") is not False or type(fault.get("units")) is not int
                or fault["units"] != _effects(task)):
            return False
    counts = Counter(a["semantic_id"] for a in actions)
    return Counter(task["action_units"]) == Counter({
        "exercise.execute": counts["exercise/execute"],
        "exercise.refresh": counts["exercise/opponent/refresh"],
    })


def _interruption(task, receipt):
    """Recognize only the final clean native yield, not just a stop file."""
    if (not receipt or receipt.get("terminal") is not True or receipt.get("native_stop_exit") is not True
            or any(receipt.get(k) for k in ("error", "cleanup_error", "project_cleanup_error"))
            or (receipt.get("project") or {}).get("cleanup_completed") is not True
            or task.get("return") is not None or task.get("exception") or task.get("failed_click")
            or (task.get("fault_frame") or {}).get("uncertain")
            or task.get("failure_isolation")):
        return None
    error = task.get("native_error") or {}
    if (error.get("type") != "SystemExit" or error.get("message") != "0"
            or error.get("input_outcome_uncertain")):
        return None
    command = task.get("command")
    exercise = _exercise_yield(task)
    if not exercise and _effects(task) != 0:
        return None
    startup = task.get("startup_interrupted") if command == "restart" else None
    if startup in ("agreement", "login"):
        return "login-required"
    reason = (receipt.get("cooperative_stop_request") or {}).get("reason")
    if ((reason == "stop-file" and receipt.get("stop_file_requested") is True)
            or (reason == "deadline" and receipt.get("stop_at"))):
        if startup == "stop":
            return "startup-stopped"
        if exercise:
            return "exercise-stopped"
        if command in ("commission", "tactical") and task.get("operator_interrupted") == command + "-reward":
            return "reward-stopped"
    return None


def _decision(task, *, final_receipt=None):
    """Recompute new decisions. Old untyped failures never become automatic retries."""
    err = task.get("native_error") or {}
    outcome = task.get("task_outcome") or {}
    case = task.get("recovery")
    result = task.get("return")
    if (("commission_gap" in task or err.get("type") == "SemanticCommissionStatusDeferred")
            and outcome.get("outcome") != "raised"):
        from .recovery_policy import verified_commission_gap

        if (case is not None or err.get("type") != "SemanticCommissionStatusDeferred"
                or result is not None or outcome.get("outcome") != "navigation-pending"
                or outcome.get("task") != "commission" or task.get("exception")
                or not verified_commission_gap(task)):
            return "mismatch"
    if "logging_tower_result" in task or (task.get("recovery_step") or {}).get("cause") == "logging-tower-result":
        if (case is not None or result is not None or task.get("exception")
                or err.get("type") != "AlasSemanticActionDeferred" or err.get("input_outcome_uncertain")
                or outcome.get("task") != task.get("command") or outcome.get("outcome") != "action-deferred"
                or not verified_tower_result(task)):
            return "mismatch"
    if case is not None:
        if (not isinstance(case, dict) or case.get("schema") != SCHEMA
                or task.get("selected_task") != case.get("task") or task.get("command") != case.get("command")
                or err.get("type") != case.get("cause") or case.get("units") != _effects(task)):
            return "mismatch"
        if "boundary" in case:
            proof = case["boundary"]
            if (not isinstance(proof, dict) or task_boundary(task, proof.get("origin")) != proof
                    or (task.get("recovery_step") or {}).get("isolate", True) is not True):
                return "mismatch"
        decision = evaluate(case)
        if decision != case.get("decision"):
            return "mismatch"
        if decision.startswith("defer-"):
            if (result is not None or outcome.get("outcome") != "recovery-deferred"
                    or outcome.get("task") != case["command"] or task.get("exception")
                    or (task.get("fault_frame") or {}).get("uncertain") is True
                    or err.get("input_outcome_uncertain") is True):
                return "mismatch"
            step = task.get("recovery_step")
            if "boundary" in case and not isinstance(step, dict):
                return "mismatch"
            if decision == "defer-local" and step is not None:
                if (type(step.get("attempts")) is not int or step["attempts"] <= 0
                        or type(step.get("distinct")) is not int or step["distinct"] <= 0
                        or type(step.get("isolate")) is not bool):
                    return "mismatch"
                expected = escalation(step["attempts"], step["distinct"], isolate=step["isolate"])
                action = (task.get("failure_isolation") or {}).get("action")
                if (step.get("escalation") != expected or (expected == "stop_all" and action != "stop_all")
                        or (action in ("suspended", "disabled") and expected != "isolate")
                        or (step.get("action") == "restart-requested"
                            and (step["attempts"] != 2 or case["samples"][-1]["page"] == "home"))):
                    return "mismatch"
        elif outcome.get("outcome") == "recovery-deferred" or result is True:
            return "mismatch"
        return decision
    if outcome.get("outcome") == "recovery-deferred":
        return "mismatch"
    if not task.get("terminal"):
        return "in-flight"
    if result is True and not task.get("exception"):
        return "returned"
    if outcome.get("outcome") in _DEFERRED and result is None and not task.get("exception"):
        return outcome["outcome"]
    if result is False:
        return "native-failure"
    if (interruption := _interruption(task, final_receipt)):
        return interruption
    if (err.get("input_outcome_uncertain") or (task.get("fault_frame") or {}).get("uncertain")
            or _effects(task)):
        return "effect-unverified"
    return "insufficient-evidence"


def replay_receipts(paths, *, frames=True, events=False, tail=None, titles=None):
    counts = Counter()
    resolutions = Counter()
    pages = Counter()
    actions = Counter()
    report = {"format": "alas-headless.recovery-replay/v1", "offline": True,
              "counts": counts, "decisions": resolutions, "actions": actions, "frames": pages}
    if events:
        report["events"] = []
    for idx, path in enumerate(paths, 1):
        try:
            data, _ = read_json(path, "调度收据", limit=96 << 20)
            tasks = data.get("tasks")
            if data.get("schema") != _RECEIPT or not isinstance(tasks, list):
                raise ValueError("not a scheduler receipt")
            counts["receipts"] += 1
            if data.get("terminal") is True:
                # The worker samples the stop file in finally. It may be
                # present even when a task failed instead of yielding.
                if data.get("error"):
                    counts["exceptional_exits"] += 1
                    request = data.get("cooperative_stop_request")
                    if (data.get("stop_file_requested") is True
                            or isinstance(request, dict) and request.get("reason") in ("stop-file", "deadline")):
                        counts["exceptional_with_stop"] += 1
                    if not tasks:
                        counts["before_task"] += 1
                if data.get("cleanup_error") or data.get("project_cleanup_error"):
                    counts["cleanup_failures"] += 1
            elif data.get("terminal") is False:
                # Offline replay cannot distinguish a running worker from
                # an interrupted one. A checkpoint is not proof of an exit.
                counts["without_exit"] += 1
                marker = data.get("idle_checkpoint")
                if (isinstance(marker, dict) and marker.get("schema") == "alas-headless.idle-checkpoint/v1"
                        and tasks and isinstance(tasks[-1], dict) and tasks[-1].get("command") == "goto_main"
                        and tasks[-1].get("terminal") is True and tasks[-1].get("return") is True):
                    counts["open_idle"] += 1
            if (data.get("worker_recovery") or {}).get("status") == "verified":
                counts["worker_recoveries"] += 1
            counts["total_tasks"] += len(tasks)
            start = max(0, len(tasks) - tail) if tail is not None else 0
            for ordinal, row in enumerate(tasks[start:], start + 1):
                counts["tasks"] += 1
                try:
                    task = expand_task(path, ordinal, row)
                    if task is not row:
                        counts["verified_archives"] += 1
                    decision = _decision(task, final_receipt=data if ordinal == len(tasks) else None)
                    if (task.get("recovery") or task.get("logging_tower_result")) and decision != "mismatch":
                        counts["replayed_decisions"] += 1
                    if decision == "mismatch":
                        counts["errors"] += 1
                    action = (task.get("failure_isolation") or {}).get("action")
                    if action in ("suspended", "disabled", "stop_all"):
                        actions[action] += 1
                    if (task.get("recovery_step") or {}).get("action") == "restart-requested":
                        actions["restart-requested"] += 1
                    resolutions[decision] += 1
                    try:
                        storage = _storage_activity(task)
                    except ValueError:
                        storage = {}
                        counts["invalid_storage_records"] += 1
                        counts["errors"] += 1
                    counts.update(storage)
                    try:
                        port = _port_activity(task)
                    except ValueError:
                        port = {}
                        counts["invalid_port_shop_records"] += 1
                        counts["errors"] += 1
                    counts.update(port)
                    timeline = None
                    if events and decision != "returned":
                        page = surface((task.get("fault_frame") or {}).get("pages"))
                        event = dict(receipt=idx, task=ordinal, decision=decision,
                                     page=page if page in PAGES else "unknown")
                        if storage:
                            event["storage"] = storage
                        if port:
                            event["port"] = port
                        if titles is not None:
                            _web_event(task, event, titles, action)
                            timeline = event
                        report["events"].append(event)
                    if frames:
                        for parser, raw, label in _frames(task):
                            try:
                                observed = parser(raw)
                            except (ValueError, KeyError, RuntimeError, TypeError, AttributeError, OverflowError):
                                counts["rejected_frames"] += 1
                                counts["errors"] += 1
                            else:
                                pages["+".join(observed) if observed else "unknown"] += 1
                                counts["parsed_frames"] += 1
                                _timeline(timeline, label, raw["generation"], observed)
                    if timeline is not None and decision != "mismatch":
                        for sample in (task.get("recovery") or {}).get("samples", ()):
                            _timeline(timeline, "恢复观测", sample.get("generation"), sample.get("pages"))
                except (OSError, ValueError, KeyError, RuntimeError, TypeError, AttributeError, OverflowError,
                        EOFError, zlib.error):
                    counts["invalid_tasks"] += 1
                    counts["errors"] += 1
        except (OSError, ValueError, KeyError, RuntimeError, TypeError, AttributeError, OverflowError):
            counts["invalid_receipts"] += 1
            counts["errors"] += 1
    if not counts["receipts"]:
        counts["errors"] += 1
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读回放托管收据和语义帧，不连接游戏。输出只含统计和匿名序号。")
    parser.add_argument("paths", type=Path, nargs="+", help="运行包目录或单份调度收据")
    parser.add_argument("--events", action="store_true", help="按收据序号、任务序号列出非成功结果")
    parser.add_argument("--no-frames", action="store_true", help="只重算决策，跳过旧语义帧解析")
    args = parser.parse_args(argv)
    paths = []
    for path in args.paths:
        if path.is_dir():
            paths.extend(p for p in sorted(path.glob("operator-tui-*.json"))
                         if re.fullmatch(r"operator-tui-[0-9a-f]{32}\.json", p.name))
        else:
            paths.append(path)
    report = replay_receipts(dict.fromkeys(paths), events=args.events, frames=not args.no_frames)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(bool(report["counts"]["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
