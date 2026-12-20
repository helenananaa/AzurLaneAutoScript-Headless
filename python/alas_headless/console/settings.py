# SPDX-License-Identifier: GPL-3.0-only
# Adapted 2026-12-20 from wess09/AzurPilot @ c8ddc0c6f06b55f054742f5deb782e45a4aec0ea.
# See THIRD_PARTY_NOTICES.md for source paths and changes.
"""Adapt AzurPilot's metadata-to-form translation to the installed ALAS tree."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from .files import Bundle, ConsoleError, check, read_json, token

LEDGER = Path(__file__).resolve().parents[3] / "integration/alas/support-matrix-ledger.json"
# Never make newly discovered ALAS controls writable by default.
DAILY_SWITCHES = frozenset(
    {
        "Daily",
        "Dorm",
        "Exercise",
        "Freebies",
        "Guild",
        "Hard",
        "Meowfficer",
        "OpsiDaily",
        "Tactical",
    }
)
NATIVE = frozenset({"Commission", "Reward", "Research", "Restart"})
EDITABLE = frozenset(
    {
        *(f"{name}.Scheduler.Enable" for name in DAILY_SWITCHES),
        "Reward.Reward.CollectCoin",
        "Reward.Reward.CollectExp",
        "Reward.Reward.CollectMission",
        "Reward.Reward.CollectOil",
        "Reward.Reward.CollectWeeklyMission",
        "Dorm.Dorm.Collect",
        "Freebies.BattlePass.Collect",
        "Freebies.DataKey.Collect",
        "Exercise.Exercise.OpponentChooseMode",
        "Exercise.Exercise.ExerciseStrategy",
    }
)
PRIVATE = re.compile(
    r"password|secret|token|account|email|onepush|url|credential|azurstatsid|apikey", re.IGNORECASE
)


def _text(value) -> str:
    return "".join(c for c in str(value) if c.isprintable())[:600]


def _display_value(current, info):
    if isinstance(current, bool):
        return "开启" if current else "关闭"
    if current is None:
        return "—"
    title = info.get(str(current))
    if title and title != str(current):
        return f"{_text(title)} ({_text(current)})"
    return _text(current)


@lru_cache(maxsize=16)
def _metadata(path: Path, version: tuple) -> dict:
    return read_json(path, "配置元数据", limit=12 << 20)[0]


def _load(path: Path) -> dict:
    stat = path.stat()
    return _metadata(path, (stat.st_ino, stat.st_size, stat.st_mtime_ns))


@lru_cache(maxsize=1)
def _support() -> dict:
    return {
        (panel, field["path"]): (field["support"], field["dimensions"]["live"])
        for field in _load(LEDGER)["fields"]
        for panel in field["panels"]
    }


@dataclass(frozen=True)
class Schema:
    args: dict
    menu: dict
    translations: dict
    evidence: dict
    warning: str = ""

    @classmethod
    def load(cls, root: Path):
        base = root / "module/config"
        metadata = []
        warnings = []
        for name in ("argument/args.json", "argument/menu.json", "i18n/zh-CN.json"):
            try:
                metadata.append(_load(base / name))
            except (ConsoleError, OSError):
                metadata.append({})
                warnings.append(Path(name).name)
        try:
            support = _support()
        except (ConsoleError, OSError, TypeError, KeyError):
            support = {}
            warnings.append("支持台账")
        return cls(*metadata, support, "无法读取 " + " / ".join(warnings) if warnings else "")

    def get_task_title(self, task: str) -> str:
        task_info = self.translations.get("Task", {}).get(task, {})
        return _text(task_info.get("name") or task) if isinstance(task_info, dict) else task

    def get_all_configurable_tasks(self):
        # Preserve the ALAS menu, then add new panels missing from older menus.
        names = dict.fromkeys(
            task
            for group in self.menu.values()
            if isinstance(group, dict)
            for task in group.get("tasks", [])
            if task in self.args
        )
        names.update(dict.fromkeys(self.args))
        return [(t, self.get_task_title(t)) for t in names]

    def get_task_config_schema(self, task: str, data: dict, *, writable: bool) -> list[dict]:
        groups_result = []
        for group, args_dict in self.args.get(task, {}).items():
            if not isinstance(args_dict, dict) or group == "Storage":
                continue
            group_info = self.translations.get(group, {})
            group_title = group_info.get("_info", {}).get("name", group)
            items = []
            for arg, meta in args_dict.items():
                if not isinstance(meta, dict) or meta.get("display") == "hide":
                    continue
                path = f"{task}.{group}.{arg}"
                info = group_info.get(arg, {})
                values = data.get(task, {}).get(group, {})
                current = values.get(arg)
                kind = meta.get("type", "input")
                support, live = self.evidence.get((task, f"{group}.{arg}"), ("unknown", "missing"))
                # Never echo credentials, endpoints, renderer paths, or notification settings.
                private = task == "Alas" or PRIVATE.search(path)
                if private:
                    current = "已隐藏"
                options = meta.get("option") or []
                choices = [
                    (opt, _text(info.get(str(opt), opt)))
                    for opt in options
                    if isinstance(opt, (str, int)) and not isinstance(opt, bool)
                ]
                editable = (
                    writable
                    and path in EDITABLE
                    and support == "supported"
                    and not private
                    and meta.get("display", "default") == "default"
                    and (
                        (kind == "checkbox" and isinstance(current, bool))
                        or (kind == "select" and isinstance(current, str) and current in dict(choices))
                    )
                )
                items.append(
                    {
                        "path": path,
                        "arg": arg,
                        "title": _text(info.get("name") or arg),
                        "help": _text(info.get("help") or ""),
                        "type": kind,
                        "value": current if editable else _display_value(current, info),
                        "native": kind in ("lock", "state"),
                        "options": choices if editable else [],
                        "editable": editable,
                        "evidence": "未支持"
                        if support == "unsupported"
                        else "未收录"
                        if support != "supported"
                        else {"complete": "有实机记录", "partial": "部分实机记录"}.get(live, "缺实机记录"),
                    }
                )
            if items:
                groups_result.append({"group_name": group, "group_title": _text(group_title), "items": items})
        return groups_result

    def schedule(self, data: dict, current: str | None, now: datetime) -> list[dict]:
        """Show persisted due times, never emulate ALAS priority or select a task."""
        tasks = []
        for name, value in data.items():
            if not isinstance(value, dict) or "Scheduler" not in value:
                continue
            token(name, "任务名")
            task = value["Scheduler"]
            check(isinstance(task, dict) and type(task.get("Enable")) is bool, f"{name} 的调度开关无效")
            enabled = task["Enable"]
            due = task.get("NextRun")
            check(isinstance(due, str), f"{name} 缺少 NextRun")
            try:
                parsed = datetime.fromisoformat(due)
            except ValueError:
                raise ConsoleError(f"{name} 的 NextRun 时间无效") from None
            if parsed.tzinfo:
                parsed = parsed.astimezone().replace(tzinfo=None)
            state = "running" if name == current else "pending" if parsed <= now else "waiting"
            tasks.append(
                {
                    "name": name,
                    "title": self.get_task_title(name),
                    "enabled": enabled,
                    "state": state if enabled else "disabled",
                    "nextRun": parsed.isoformat(" "),
                }
            )
        check(tasks, "配置未包含原生调度任务")
        order = {"running": 0, "pending": 1, "waiting": 2, "disabled": 3}
        return sorted(tasks, key=lambda row: (order[row["state"]], row["nextRun"] if row["enabled"] else ""))


@dataclass(frozen=True)
class Document:
    bundle: Bundle
    schema: Schema
    data: dict
    writable: bool

    def groups(self, task):
        return self.schema.get_task_config_schema(task, self.data, writable=self.writable)

    def panels(self):
        return self.schema.get_all_configurable_tasks()

    def apply(self, changes: list[dict]):
        """Validate the complete patch before changing any value in the fresh in-memory copy."""
        check(self.writable and changes, "配置只读或变更为空")
        seen = set()
        for change in changes:
            path = change["path"]
            check(path in EDITABLE and path not in seen, "存在重复或未开放的配置项")
            seen.add(path)
            task = path.split(".")[0]
            item = next(
                (
                    item
                    for group in self.groups(task)
                    for item in group["items"]
                    if item["path"] == path and item["editable"]
                ),
                None,
            )
            check(item is not None, "该配置项已变为只读")
            value = change["value"]
            check(
                type(value) is type(item["value"])
                and (item["type"] == "checkbox" or value in dict(item["options"])),
                "参数类型或取值无效",
            )
        for change in changes:
            task, group, arg = change["path"].split(".")
            self.data[task][group][arg] = change["value"]
