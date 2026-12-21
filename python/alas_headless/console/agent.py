"""Hub-facing node adapter. No native execution decisions are made in either frontend."""

from __future__ import annotations

import tempfile
import time
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from ..agent.config import load_node
from ..agent.demo import example
from ..agent.model import AgentError
from ..agent.runtime import background
from .demo import DemoInstance
from .files import ConsoleError, check
from .receipts import Report
from .service import Snapshot

MODES = {"resident": "常驻", "elastic": "弹性", "queued": "轮换"}
STATES = {
    "queued": "queued",
    "sleeping": "sleeping",
    "starting": "starting",
    "busy": "running",
    "idle": "running",
    "draining": "stopping",
    "blocked": "unknown",
    "failed": "failed",
    "paused": "paused",
}


def describe(row):
    phase = row["phase"]
    if phase == "sleeping":
        return "已让位 · " + datetime.fromtimestamp(row["wake_at"]).strftime("%m-%d %H:%M:%S") + " 唤醒"
    if phase == "queued":
        return f"排队第 {row['position']} 位"
    if phase == "draining":
        return "等待任务交接" + (" → " + row["successor"] if row["successor"] else "")
    if phase == "idle":
        return "原生调度等待中"
    if phase == "starting":
        return row["detail"] or "已预留槽位，等待实例就绪"
    if phase == "paused":
        return row["detail"] or "已暂停托管"
    return row["detail"]


class QueuedInstance:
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
            status = self.node.status()
            row = next(p for p in status["profiles"] if p["id"] == self.label)
            queue = {
                **row,
                **{k: status[k] for k in ("node", "used", "slots", "closing")},
            }
            phase = row["phase"]
            if self.demo:
                running = phase == "busy"
                if self.inner.running != running:
                    self.inner.running, self.inner.unread = running, True
                view = self.inner.snapshot()
            queue["native_state"] = view.report.state
            if not view.bundle:
                return replace(view, queue=queue)
            state = STATES[phase]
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
            if phase == "paused" and view.report.state not in ("idle", "stopped"):
                state = view.report.state
            summary = f"{queue['node']} · {MODES[row['mode']]} · 槽位 {queue['used']}/{queue['slots']}"
            text = describe(row) or view.report.detail
            if self.node.closing:
                text = "节点已停止分配新会话"
            return replace(
                view,
                report=replace(view.report, state=state, detail=summary + " · " + text),
                queue=queue,
                can_edit=active and phase == "paused" and view.can_edit,
                can_start=can_start,
                can_stop=can_stop,
                warning="" if phase in ("busy", "idle", "draining", "starting") else view.warning,
            )

    def logs(self, view):
        if view.queue["native_state"] in ("foreign", "unknown", "error"):
            return []
        return self.inner.logs(view)

    def document(self, view):
        return self.inner.document(view)

    def _verify(self, view, permission):
        current = self.snapshot()
        current.check_same(view)
        check(
            current.queue == view.queue and getattr(current, permission) and getattr(view, permission),
            "队列或运行状态已变化，请刷新",
        )

    def start(self, view):
        with self.node.synchronized():
            self._verify(view, "can_start")
            self.node.wake(self.label)
        return "已加入本机队列，空出槽位后由原生调度接管"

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
            return self.inner.save(view, changes, queued=True)


class AgentEndpoint:
    def __init__(self, agent, *, demo=False, names=None):
        self.node = agent
        keys = agent.profiles if names is None else names
        self.instances = [QueuedInstance(agent, name, demo=demo) for name in keys]

    def status(self):
        return self.node.status()


def add_node_sources(source):
    source.add_argument("--node", type=Path, help="运行本机排队节点，须同时显式给出 --control")
    source.add_argument("--queue-demo", action="store_true", help="演示单槽排队和自动唤醒，不访问设备")


@contextmanager
def host(parser, args):
    from .cli import instances_from_args
    from .hub import ConsoleHub

    if not args.node and not args.queue_demo:
        yield ConsoleHub(instances_from_args(parser, args), demo=args.demo)
        return
    if args.queue_demo and args.control:
        parser.error("队列演示不可启用实际控制")
    if args.node and not args.control:
        parser.error(
            "托管排队需显式 --control，只读预检请使用 python -m alas_headless.agent --node 文件 --plan"
        )
    args.demo = args.queue_demo
    try:
        directory = tempfile.TemporaryDirectory(prefix="alas-example-") if args.demo else nullcontext()
        with directory as path:
            if args.demo:
                node = example(Path(path), clock=time.time)
            else:
                node = load_node(args.node, repo=args.repo)
            with background(node, demo=args.demo):
                yield ConsoleHub.from_agents([AgentEndpoint(node, demo=args.demo)], demo=args.demo)
    except (AgentError, ConsoleError) as exc:
        parser.error(str(exc))
