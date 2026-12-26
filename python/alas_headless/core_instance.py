"""Expose one host-bound ALAS session through the Core SDK."""

from dataclasses import replace
from datetime import datetime

from .console.demo import DemoInstance
from .console.files import ConsoleError, check
from .console.receipts import Report
from .console.service import Snapshot


class CoreInstance:
    """Expose the existing snapshot, logs, settings and command interface to a Hub."""

    def __init__(self, node, key, *, demo=False):
        self.node, self.label, self.demo = node, key, demo
        self.driver = node.drivers[key]
        self.inner = (
            DemoInstance(key, running=False, clock=lambda: datetime.fromtimestamp(node.clock()))
            if demo
            else self.driver.instance
        )
        self.control_enabled = not demo and self.inner.control_enabled

    def snapshot(self):
        # Polling a large native receipt must not stall other games on the node.
        # Mutations still recheck both snapshots inside synchronized() in _verify.
        if not self.demo:
            view = self.inner.snapshot()
            if view.bundle and hasattr(self.driver, "check_binding"):
                try:
                    self.driver.check_binding(view.bundle)
                except ConsoleError:
                    view = Snapshot(self.label, Report("error", "运行包绑定已改变，请重新核对"))
        with self.node.synchronized():
            check(self.node.drivers[self.label] is self.driver, "节点驱动已切换，请重新绑定")
            record = self.node.records[self.label]
            phase = record.phase
            if self.demo:
                running = phase == "busy"
                if self.inner.running != running:
                    self.inner.running, self.inner.unread = running, True
                view = self.inner.snapshot()
            if not view.bundle:
                return view
            # Keep host identity private. A change also invalidates confirmations
            # when the native report has not caught up with a Core transition.
            context = (phase, record.since, record.token, self.node.closing)
            active = not self.node.closing and (
                self.demo or (self.control_enabled and self.inner.control_enabled)
            )
            can_start = active and phase in ("paused", "failed") and view.can_start
            can_stop = active and phase in (
                "queued",
                "sleeping",
                "starting",
                "busy",
                "idle",
            )
            live = (phase in ("busy", "idle") and view.report.state == "running"
                    and (self.demo or (view.session is not None
                         and view.session.output.name == f"operator-agent-{record.token}.json")))
            return replace(
                view,
                control_context=context,
                can_edit=active and (phase in ("paused", "sleeping") or live) and view.can_edit,
                can_start=can_start,
                can_stop=can_stop,
                warning="" if phase in ("busy", "idle", "draining", "starting") else view.warning,
            )

    def logs(self, view):
        if view.report.state in ("foreign", "unknown", "error"):
            return []
        return self.inner.logs(view)

    def document(self, view):
        return self.inner.document(view)

    def _verify(self, view, permission):
        current = self.snapshot()
        current.check_same(view)
        check(
            current.control_context == view.control_context
            and getattr(current, permission)
            and getattr(view, permission),
            "队列或运行状态已变化，请刷新",
        )

    def start(self, view):
        with self.node.synchronized():
            self._verify(view, "can_start")
            self.node.wake(self.label)
        return "已向 AutoScriptCore 请求恢复托管"

    def stop(self, view):
        with self.node.synchronized():
            self._verify(view, "can_stop")
            self.node.pause(self.label)
        return "已暂停托管，运行中的任务将在安全边界交接"

    def save(self, view, changes):
        with self.node.synchronized():
            self._verify(view, "can_edit")
            if self.demo:
                return self.inner.save(view, changes)
            return self.inner.save(view, changes, host_owned=True)
