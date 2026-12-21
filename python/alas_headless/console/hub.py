"""Shared console sessions. A single tail per instance serves independent client cursors."""

from __future__ import annotations

import secrets
import time
from collections import deque
from datetime import datetime
from subprocess import SubprocessError
from threading import RLock

from .files import ConsoleError, check
from .service import READ_ERRORS, Snapshot, diagnostic

MENU = {
    "Alas": "系统",
    "Farm": "出击",
    "Event": "活动",
    "EventDaily": "活动每日任务",
    "Reward": "自动收获",
    "DailyMission": "每日任务",
    "Opsi": "大世界",
    "Tool": "工具",
}


def _catalog(document):
    schema = document.schema
    tasks = dict(document.panels())
    labels = schema.translations.get("Menu", {})
    menu = {}
    assigned = set()
    for key, group in schema.menu.items():
        if not isinstance(group, dict):
            continue
        names = [name for name in group.get("tasks", []) if name in tasks and name not in assigned]
        if names:
            assigned.update(names)
            title = labels.get(key, {}).get("name") or MENU.get(key, key)
            menu[key] = {"title": str(title), "tasks": list(dict.fromkeys(names))}
    rest = [name for name in tasks if name not in assigned]
    if rest:
        menu["Other"] = {"title": "其他设置", "tasks": rest}
    return {"menu": menu, "titles": tasks}


class Channel:
    """Bind a revision to a server-owned snapshot, never to paths or arguments sent by a browser."""

    def __init__(self, instance, index: int):
        self.instance = instance
        self.id = index
        self._lock = RLock()
        self._view = None
        self._read_at = 0.0
        self._revision = ""
        self._logs = deque(maxlen=1000)
        self._catalog = None
        self._identity = None
        self._sequence = 0
        self._reset_before = 0
        self._log_error = ""
        self._timestamp = ""

    def _read(self, *, force=False) -> Snapshot:
        if not force and self._view is not None and time.monotonic() - self._read_at < 0.65:
            return self._view

        view = self.instance.snapshot()
        bundle = view.bundle
        identity = (bundle.root, bundle.name, bundle.serial) if bundle else None
        if identity != self._identity:
            self._identity = identity
            self._logs.clear()
            self._catalog = None
            # A new profile may start with the same number of lines. Never let
            # its cursor collide with one still held by a connected browser.
            if self._sequence:
                self._sequence += 1
                self._reset_before = self._sequence
        if self._view and view.warning != self._view.warning:
            self._catalog = None
        if self._view is None or (
            self._view.bundle != view.bundle
            or self._view.session != view.session
            or self._view.report.state != view.report.state
            or self._view.can_start != view.can_start
            or self._view.can_stop != view.can_stop
            or self._view.can_edit != view.can_edit
            or self._view.queue != view.queue
        ):
            self._revision = secrets.token_urlsafe(18)
        self._view = view
        try:
            for entry in self.instance.logs(view):
                self._sequence += 1
                self._logs.append({"id": self._sequence, "level": entry["level"], "text": entry["text"]})
            self._log_error = ""
        except READ_ERRORS:
            self._log_error = "日志暂不可读"
        self._timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
        self._read_at = time.monotonic()
        return view

    def summary(self):
        with self._lock:
            view = self._read()
            return {
                "id": self.id,
                "name": view.label,
                "status": view.report.state,
                "currentTask": view.report.current_task,
            }

    def state(self, after: int):
        with self._lock:
            view = self._read()
            bundle = view.bundle
            warning = view.warning
            if bundle and self._catalog is None:
                try:
                    self._catalog = _catalog(self.instance.document(view))
                except READ_ERRORS as exc:
                    warning = diagnostic(exc)
            reset = (
                after < self._reset_before
                or after > self._sequence
                or bool(self._logs and after < self._logs[0]["id"] - 1)
            )
            entries = [line for line in self._logs if reset or line["id"] > after]
            return {
                **view.public(),
                "id": self.id,
                "revision": self._revision,
                "warning": warning,
                "read_at": self._timestamp,
                "catalog": self._catalog or {"menu": {}, "titles": {}},
                "budgets": list(bundle.budgets) if bundle else [],
                "stage": bundle.stage if bundle else "",
                "logs": {
                    "entries": entries,
                    "cursor": self._sequence,
                    "reset": reset,
                    "error": self._log_error,
                },
            }

    def _verified(self, revision: str) -> Snapshot:
        view = self._read(force=True)
        check(self._revision == revision, "配置或运行状态已变化，请刷新后重试")
        check(view.bundle, "实例暂时不可用")
        return view

    def settings(self, revision: str, *, describe_fields=False):
        with self._lock:
            view = self._verified(revision)
            document = self.instance.document(view)
            return {
                "revision": revision,
                "writable": view.can_edit,
                "panels": [
                    {
                        "name": name,
                        "title": title,
                        "groups": document.schema.get_task_config_schema(
                            name, document.data, writable=not document.schema.warning
                        )
                        if describe_fields
                        else document.groups(name),
                    }
                    for name, title in document.panels()
                ],
            }

    def execute(self, revision: str, action: str, changes: list[dict]):
        with self._lock:
            view = self._verified(revision)
            try:
                if action == "save":
                    check(view.can_edit and changes, "此时不能保存设置")
                    message = self.instance.save(view, changes)
                elif action == "start":
                    check(view.can_start and not changes, "当前不允许启动")
                    message = self.instance.start(view)
                elif action == "stop":
                    check(view.can_stop and not changes, "当前不允许停止")
                    message = self.instance.stop(view)
                else:
                    raise ConsoleError("未知操作")
            except (*READ_ERRORS, SubprocessError) as exc:
                raise ConsoleError(diagnostic(exc)) from exc
            finally:
                # A confirmation is single-use, including a failed or interrupted operation.
                self._view = None
            return {"message": message}


class ConsoleHub:
    def __init__(self, instances, *, demo: bool = False):
        self.mode = "demo" if demo else "control" if any(i.control_enabled for i in instances) else "readonly"
        self.channels = [Channel(instance, index) for index, instance in enumerate(instances)]
        self.agents = ()

    @classmethod
    def from_agents(cls, agents, *, demo=False):
        agents = tuple(agents)
        hub = cls([instance for agent in agents for instance in agent.instances], demo=demo)
        hub.agents = agents
        return hub

    def at(self, index: int):
        check(0 <= index < len(self.channels), "实例不存在")
        return self.channels[index]

    def read(self, index: int, after: int = -1):
        view = self.at(index).state(after)
        return {
            "mode": self.mode,
            "instances": [channel.summary() for channel in self.channels],
            **({"nodes": [agent.status() for agent in self.agents]} if self.agents else {}),
            "view": view,
        }
