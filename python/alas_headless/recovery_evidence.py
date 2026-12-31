"""Keep the hot scheduler receipt small without discarding private task evidence."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
from pathlib import Path

DETAIL_LIMIT = 128 << 20
INLINE_LIMIT = 8192
SCHEMA = "alas-headless.task-evidence/v1"

# Keep the full native scheduling decision, timeline, counters and recovery proofs
# in the hot receipt. Large observation trees stay in the local task archive.
_SUMMARY = (
    "selected_task", "command", "terminal", "return", "started_at", "elapsed_seconds", "task_outcome",
    "failure_isolation", "recovery", "recovery_step", "fault_frame", "observation_retries", "action_units",
    "logging_tower_result",
    "startup_interrupted", "operator_interrupted", "runtime_bound", "remaining_action_grants",
)
_NATIVE = (
    "type", "semantic_id", "generation", "blockers", "input_outcome_uncertain", "feed_requested",
    "feed_verified", "commission_remaining", "commission_award_seen",
)


def _path(output: Path, ordinal: int):
    if type(ordinal) is not int or ordinal < 1:
        raise ValueError("invalid evidence ordinal")
    directory = output.with_suffix(".evidence")
    if directory.resolve() != directory.absolute():
        raise ValueError("unexpected evidence directory")
    return directory / f"{ordinal:08d}.json.gz"


def _summary(task):
    result = {key: task[key] for key in _SUMMARY if key in task}
    error = task.get("native_error")
    if error:
        result["native_error"] = {key: error[key] for key in _NATIVE if key in error}
        if isinstance(error.get("message"), str):
            result["native_error"]["message"] = error["message"][:512]
    if task.get("exception"):
        result["exception"] = {"type": task["exception"].get("type")}
    config = task.get("final_task_config")
    if isinstance(config, dict):
        result["final_task_config"] = {"Scheduler": config.get("Scheduler")}
    for key in ("recording_error", "resource_recording_error", "recovery_error", "fault_frame_error"):
        if task.get(key):
            result[key] = True
    return result


def compact_task(output, ordinal, task):
    """Write once before publishing a reference. No path in a receipt is followed."""
    if task.get("terminal") is not True or "evidence" in task:
        return task
    try:
        raw = json.dumps(task, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
        if len(raw) <= INLINE_LIMIT:
            return task
        if len(raw) > DETAIL_LIMIT:
            raise ValueError("oversized evidence")
        summary = _summary(task)
        path = _path(output, ordinal)
        path.parent.mkdir(exist_ok=True)
        # Publication of the scheduler receipt is atomic. A crash before then
        # leaves the task marked in flight, never a false completion.
        payload = gzip.compress(raw, compresslevel=2, mtime=0)
        with path.open("xb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        summary["evidence"] = dict(schema=SCHEMA, ordinal=ordinal, size=len(raw),
                                   sha256=hashlib.sha256(raw).hexdigest(),
                                   compressed_sha256=hashlib.sha256(payload).hexdigest())
        return summary
    except (OSError, ValueError, TypeError, AttributeError, OverflowError, RecursionError) as exc:
        # Do not throw away an inline original or turn a failed archive into a
        # successful task. The regular receipt writer still reports I/O failure.
        return dict(task, archive_error=type(exc).__name__)


def expand_task(output, ordinal, record):
    """Validate bounded local evidence and its exact relationship to the summary."""
    if "evidence" not in record:
        return record
    ref = record["evidence"]
    if (not isinstance(ref, dict) or ref.get("schema") != SCHEMA or type(ref.get("ordinal")) is not int
            or ref["ordinal"] != ordinal or type(ref.get("size")) is not int
            or not 0 < ref["size"] <= DETAIL_LIMIT):
        raise ValueError("invalid evidence reference")
    path = _path(output, ordinal)
    if path.resolve() != path.absolute() or path.stat().st_size > DETAIL_LIMIT + (1 << 20):
        raise ValueError("invalid evidence path or size")
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != ref.get("compressed_sha256"):
            raise ValueError("compressed evidence checksum mismatch")
        source.seek(0)
        with gzip.GzipFile(fileobj=source) as handle:
            raw = handle.read(ref["size"] + 1)
    if len(raw) != ref["size"] or hashlib.sha256(raw).hexdigest() != ref.get("sha256"):
        raise ValueError("evidence checksum mismatch")
    detail = json.loads(raw)
    if not isinstance(detail, dict) or dict(_summary(detail), evidence=ref) != record:
        raise ValueError("evidence summary mismatch")
    return detail


def pending_effects(directory):
    """Missing storage is normal. A journal we cannot inspect is not a clean journal."""
    try:
        entries = list(directory.iterdir())
    except FileNotFoundError:
        return False
    except OSError:
        return True
    for entry in entries:
        if entry.name.endswith(".pending.json"):
            return True
        if entry.name == "commission-food.json":
            try:
                food = json.loads(entry.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return True
            if not isinstance(food, dict) or food.get("state") not in ("confirmed", "not-dispatched", "approved"):
                return True
    return False
