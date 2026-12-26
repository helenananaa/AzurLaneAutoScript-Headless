# SPDX-License-Identifier: GPL-3.0-only
# Adapted from wess09/AzurPilot module/config/task_priority.py @ c8ddc0c6f on 2026-12-22.
"""Pass an optional profile-local order to ALAS' original scheduler filter."""
from __future__ import annotations

import ast
import re
from functools import lru_cache

from .console.files import ConsoleError, check

PRIORITY_PATH = "Alas.Optimization.TaskPriority"
STORAGE_KEY = "HeadlessTaskPriority"


def parse_order(text):
    check(isinstance(text, str), "任务优先级需要任务命令列表")
    parts = []
    for line in text.splitlines():
        for part in re.split(r"[>＞﹥›˃ᐳ❯]", line.partition("#")[0]):
            if value := part.strip():
                parts.append(value)
    return tuple(dict.fromkeys(parts))


@lru_cache(maxsize=16)
def _read_manual(path, version):
    # Metadata inspection must never import a game module in the web service.
    check(version[1] < 2 << 20, "ALAS 手动配置过大")
    module = ast.parse(path.read_text(encoding="utf-8-sig"))
    for item in module.body:
        if not isinstance(item, ast.ClassDef) or item.name != "ManualConfig":
            continue
        for assignment in item.body:
            if isinstance(assignment, ast.Assign) and any(isinstance(t, ast.Name) and
                    t.id == "SCHEDULER_PRIORITY" for t in assignment.targets):
                return parse_order(ast.literal_eval(assignment.value))
    return ()


def default_order(path, args):
    try:
        stat = path.stat()
        raw = _read_manual(path, (stat.st_mtime_ns, stat.st_size, stat.st_ino))
    except (OSError, ValueError, SyntaxError, RecursionError):
        return ()
    available = tuple(task for task, groups in args.items() if isinstance(groups, dict) and "Scheduler" in groups)
    return tuple(t for t in raw if t in available) if raw else ()


def saved(data):
    store = data.get("Alas", {}).get("Storage", {}).get("Storage", {})
    value = store.get(STORAGE_KEY) if isinstance(store, dict) else None
    return value if isinstance(value, list) and all(type(v) is str for v in value) else []


def _insert_by_default_neighbors(ordered: list[str], task: str, default_order: list[str]) -> None:
    """参考默认顺序将新任务插入到既有排序列表的邻近相对位置。

    Args:
        ordered: 目标任务排序列表（就地修改）。
        task: 待插入的新任务名称。
        default_order: 官方默认的任务优先级列表。
    """
    if task in ordered:
        return

    try:
        default_index = default_order.index(task)
    except ValueError:
        ordered.append(task)
        return

    prev_task = None
    for candidate in reversed(default_order[:default_index]):
        if candidate in ordered:
            prev_task = candidate
            break

    next_task = None
    for candidate in default_order[default_index + 1:]:
        if candidate in ordered:
            next_task = candidate
            break

    if prev_task is not None:
        ordered.insert(ordered.index(prev_task) + 1, task)
    elif next_task is not None:
        ordered.insert(ordered.index(next_task), task)
    else:
        ordered.append(task)


def _merge(selected, data, default):
    # Use the same neighbour rule as the AP editor when an ALAS release adds a task.
    available = {task for task, groups in data.items() if isinstance(groups, dict) and "Scheduler" in groups}
    sequence = [task for task in default if task in available]
    ordered = list(dict.fromkeys(task for task in selected if task in available))
    if not ordered:
        ordered = sequence.copy()
    for task in sequence:
        if task not in ordered:
            _insert_by_default_neighbors(ordered, task, sequence)
    return tuple(ordered + [task for task in data if task in available and task not in ordered])


def effective(data, default):
    return _merge(saved(data), data, default)


def validated(value, data, default):
    check(default, "这个版本的 ALAS 没有可识别的原生优先级")
    selected = parse_order(value)
    canonical = effective({k: v for k, v in data.items() if k != "Alas"}, default)
    check(not set(selected).difference(canonical), "任务优先级包含未知命令，请检查名称")
    order = _merge(selected, data, default)
    return [] if order == canonical else list(order)


def write_priority(data, value):
    store = data.setdefault("Alas", {}).setdefault("Storage", {}).setdefault("Storage", {})
    check(isinstance(store, dict), "ALAS 的存储字段异常，请检查配置")
    if value:
        store[STORAGE_KEY] = value
    else:
        store.pop(STORAGE_KEY, None)


def bind_priority(config):
    """Leave the class default intact. Clear a previous override when this profile resets."""
    default = getattr(type(config), "SCHEDULER_PRIORITY", None)
    if not isinstance(default, str):
        return
    if not saved(config.data):
        vars(config).pop("SCHEDULER_PRIORITY", None)
        return
    order = effective(config.data, parse_order(default))
    # The ALAS Filter matches the native Scheduler.Command, not a display label.
    names = [config.data[name]["Scheduler"].get("Command", name) for name in order]
    if all(isinstance(key, str) and re.fullmatch("[A-Za-z0-9_]+", key) for key in names):
        config.SCHEDULER_PRIORITY = " > ".join(dict.fromkeys(names))
    else:
        raise ConsoleError("原生调度命令无效")
