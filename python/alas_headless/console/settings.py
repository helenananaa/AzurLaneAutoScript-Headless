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

from ..headless_settings import LABELS, hidden
import alas_headless.task_priority as task_priority
import alas_headless.task_isolation as task_isolation
from .task_fields import campaign_default, decode, field_value, options
from .files import Bundle, ConsoleError, check, read_json, token

LEDGER = Path(__file__).resolve().parents[3] / "integration/alas/support-matrix-ledger.json"
PRIVATE = re.compile(
    r"password|secret|token|account|email|onepush|(?<!az)url|credential|azurstatsid|apikey", re.IGNORECASE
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
    priority: tuple[str, ...] = ()
    template: dict | None = None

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
            # Coverage is independent of whether ALAS exposes a setting.
        try:
            template = _load(root / "config/template.json")
        except (ConsoleError, OSError):
            template = {}
        return cls(*metadata, support, "无法读取 " + " / ".join(warnings) if warnings else "",
                   task_priority.default_order(base / "config_manual.py", metadata[0]), template)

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
        # The original pixel benchmark is replaced by a live state test on the device page.
        return [(t, self.get_task_title(t)) for t in names if t != "Benchmark"]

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
                if hidden(task, group, arg) or PRIVATE.search(path):
                    continue
                info = group_info.get(arg, {})
                title, help_text = LABELS.get(path, (info.get("name") or arg, info.get("help") or ""))
                values = data.get(task, {}).get(group, {})
                current = values.get(arg, meta.get("value"))
                kind = meta.get("type", "input")
                support, live = self.evidence.get((task, f"{group}.{arg}"), ("unknown", "missing"))
                choices = [
                    (opt, _text(info.get(str(opt), opt)))
                    for opt in options(meta, data)
                    if type(opt) in (str, int, float)
                ]
                if (group, arg) == ("Campaign", "Event"):
                    current = campaign_default(current, meta, data)
                if (kind == "select" and len(choices) == 1 and current in (choices[0][0], "campaign_main")
                        and choices[0][0] in meta.get("option_bold", [])):
                    kind = "state"
                native = kind in ("lock", "state") or meta.get("display") in ("readonly", "disabled")
                field = None
                if (writable and not native and arg != "Command"
                        and meta.get("valuetype") != "ignore"):
                    field = field_value(kind, current, meta, choices)
                editable = field is not None
                extra = {}
                if editable:
                    raw = current
                    defaults = (self.template or {}).get(task, {}).get(group, {})
                    default = defaults.get(arg, meta.get("value"))
                    if kind == "select" and default not in [option for option, _ in choices] and choices:
                        default = choices[0][0]
                    if "value" in meta or arg in defaults:
                        base = field_value(kind, default, meta, choices)
                        if base is not None:
                            extra["defaultValue"] = base[1]
                    if raw is None or type(raw) in (str, int, float, bool):
                        extra["stored"] = raw
                    kind, current, choices = field
                items.append(
                    {
                        **extra,
                        "path": path,
                        "arg": arg,
                        "title": _text(title),
                        "help": _text(help_text),
                        "type": kind,
                        "value": current if editable else _display_value(current, info),
                        "native": native,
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
        priority = {task: index for index, task in enumerate(task_priority.effective(data, self.priority))}
        return sorted(tasks, key=lambda row: (order[row["state"]],
            row["nextRun"] if row["state"] == "waiting" else "", priority.get(row["name"], len(priority))))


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

    def priority_field(self):
        if not self.schema.priority:
            return None
        default = task_priority.effective({k: v for k, v in self.data.items() if k != "Alas"}, self.schema.priority)
        return {"path": task_priority.PRIORITY_PATH, "arg": "TaskPriority", "title": "任务优先级",
                "type": "task_priority", "editable": self.writable, "native": False, "options": [],
                "value": "\n> ".join(task_priority.effective(self.data, self.schema.priority)),
                "defaultValue": "\n> ".join(default), "help": "由 ALAS 在多个任务同时到期时采用", "evidence": ""}

    def isolation_field(self):
        if "HandleError" not in self.schema.args.get("Alas", {}).get("Error", {}):
            return None
        return {"path": task_isolation.SETTING, "arg": "IsolateFailedTask", "title": "报错自动停用单个任务",
                "type": "checkbox", "editable": self.writable, "native": False, "options": [],
                "value": task_isolation.enabled(self.data), "defaultValue": True, "evidence": "",
                "help": "需开启 ALAS 错误处理。任务脚本、界面识别等异常经核实可安全延后时，也计入连续失败次数。"
                        "连续失败 3 次后自动关闭该任务，固定任务仅暂停到本轮结束。"
                        "30 分钟内第 3 个不同任务达到阈值时停止当前模板。断连或操作结果不明时不会自动禁用任务。"}

    def apply(self, changes: list[dict]):
        """Validate the complete patch before changing any value in the fresh in-memory copy."""
        check(self.writable and changes, "配置只读或变更为空")
        updates = {}
        priority = None
        isolation = None
        cache = {}
        for change in changes:
            path = change["path"]
            check(isinstance(path, str) and path.count(".") == 2 and tuple(path.split(".")) not in updates,
                  "存在重复或未开放的配置项")
            task = path.split(".")[0]
            if path == task_isolation.SETTING:
                check(isolation is None and self.isolation_field() and type(change["value"]) is bool,
                      "任务隔离开关无效或重复提交")
                isolation = change["value"]
                continue
            if path == task_priority.PRIORITY_PATH:
                check(priority is None, "任务优先级重复提交")
                priority = task_priority.validated(change["value"], self.data, self.schema.priority)
                continue
            if task not in cache:
                cache[task] = {i["path"]: i for g in self.groups(task) for i in g["items"] if i["editable"]}
            item = cache[task].get(path)
            check(item is not None, "该配置项已变为只读")
            panel, section, name = path.split(".")
            meta = self.schema.args[panel][section][name]
            updates[(panel, section, name)] = decode(item, change["value"], meta, self.data)
            # ALAS ConfigUpdater.save_callback refreshes the morale timestamp.
            if section == "Emotion" and name.endswith("Value") and change["value"] != "":
                record = name[:-5] + "Record"
                if record in self.schema.args[panel][section]:
                    updates[(panel, section, record)] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if isolation is not None:
            task_isolation.set_enabled(self.data, isolation)
        if priority is not None:
            task_priority.write_priority(self.data, priority)
        for (task, group, arg), value in updates.items():
            self.data.setdefault(task, {}).setdefault(group, {})[arg] = value
