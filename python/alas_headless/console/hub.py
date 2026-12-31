"""Shared console sessions. A single tail per instance serves independent client cursors."""

from __future__ import annotations

import secrets
import time
from collections import deque
from datetime import datetime
from subprocess import SubprocessError
from threading import RLock

from ..game_monitor import read_game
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
        self._run_key = None
        self._device_check = None
        self._live_run = ""
        self._sequence = 0
        self._reset_before = 0
        self._log_error = ""
        self._timestamp = ""

    def refocus(self):
        """Keep the worker, log cursor and history, but expire old browser actions."""
        with self._lock:
            self._view = None
            self._run_key = None
            self._live_run = ""
            self._catalog = None

    def _read(self, *, force=False) -> Snapshot:
        if not force and self._view is not None and time.monotonic() - self._read_at < 0.65:
            return self._view

        view = self.instance.snapshot()
        bundle = view.bundle
        identity = (bundle.root, bundle.name, bundle.serial) if bundle else None
        # Keep an opaque run identity across ordinary ALAS progress writes.
        # Bundle revisions end with the profile digest, after manifest + runtime.
        run_key = ((identity, bundle.revision[:-64], view.session)
                   if bundle and (view.can_edit or view.report.recovery_pending)
                   and view.report.state == "running" else None)
        if run_key != self._run_key:
            self._run_key = run_key
            self._live_run = secrets.token_urlsafe(18) if run_key else ""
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
            or self._view.control_context != view.control_context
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

    def record_device_check(self, bundle, observation):
        with self._lock:
            self._device_check = (bundle, observation) if observation else None

    def _game(self, view):
        previous = read_game(view)
        if self._device_check is not None:
            checked, observation = self._device_check
            if (view.report.state not in ("idle", "stopped", "failed") or not view.bundle
                    or checked.root != view.bundle.root or checked.name != view.bundle.name
                    or checked.serial != view.bundle.serial or checked.revision[:-64] != view.bundle.revision[:-64]):
                self._device_check = None
            elif previous is None or previous["at"] < observation["at"]:
                return observation
        return previous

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
                "game": self._game(view),
                "id": self.id,
                "revision": self._revision,
                "stop_revision": self._stop_revision(view),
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

    def _stop_revision(self, view):
        # A native worker may save timers or accept a Web edit while the
        # confirmation is visible. The stop target is the exact running session.
        if view.can_stop and view.session and view.control_context is None:
            return self._live_run
        return ""

    def _verified(self, revision: str, *, stop=False) -> Snapshot:
        view = self._read(force=True)
        same_run = stop and revision and revision == self._stop_revision(view)
        check(self._revision == revision or same_run, "配置或运行状态已变化，请刷新后重试")
        check(view.bundle, "实例暂时不可用")
        return view

    def settings(self, revision: str, *, describe_fields=False):
        with self._lock:
            view = self._verified(revision)
            document = self.instance.document(view)
            return self._settings(view, document, revision, describe_fields)

    def switch_view(self, include_settings, panel_cache):
        """Read a single native revision for the setup, scheduler and settings views."""
        with self._lock:
            view = self._read(force=True)
            document = self.instance.document(view) if view.bundle else None
            if document and self._catalog is None:
                self._catalog = _catalog(document)
            packet = self.state(-1)
            settings = None
            if include_settings and document:
                # Only public field descriptions are reusable. Verify the
                # bundle, schema and editability and always issue fresh tokens.
                identity = (view.bundle.directory, view.bundle.revision, view.can_edit)
                previous = panel_cache.pop(identity, None)
                if previous and previous[0] == document.schema:
                    fields = previous[1]
                else:
                    fields = self._fields(document, False)
                if len(panel_cache) >= 4:
                    panel_cache.pop(next(iter(panel_cache)))
                panel_cache[identity] = (document.schema, fields)
                settings = dict(revision=packet["revision"], live_run=self._live_run,
                                writable=view.can_edit, **fields)
            return view, document, packet, settings

    def _settings(self, view, document, revision, describe_fields):
        return dict(revision=revision, live_run=self._live_run, writable=view.can_edit,
                    **self._fields(document, describe_fields))

    @staticmethod
    def _fields(document, describe_fields):
        return {
            **({"priority": document.priority_field(), "failureIsolation": document.isolation_field()}
               if not describe_fields else {}),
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
            view = self._verified(revision, stop=action == "stop")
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
                # Start/stop confirmations are single-use. A rejected settings
                # edit can be corrected against the same unchanged snapshot.
                if action != "save":
                    self._view = None
            if action == "save":
                # Publish the exact next version under the same channel lock.
                self._view = None
                self._read(force=True)
                return {"message": message, "revision": self._revision}
            return {"message": message}


class ConsoleHub:
    def __init__(self, instances, *, demo: bool = False):
        self.mode = "demo" if demo else "control" if any(i.control_enabled for i in instances) else "readonly"
        self.channels = [Channel(instance, index) for index, instance in enumerate(instances)]

    def at(self, index: int):
        check(0 <= index < len(self.channels), "实例不存在")
        return self.channels[index]

    def read(self, index: int, after: int = -1):
        view = self.at(index).state(after)
        return {
            "mode": self.mode,
            "instances": [channel.summary() for channel in self.channels],
            "view": view,
        }
