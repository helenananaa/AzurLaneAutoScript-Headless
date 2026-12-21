"""AutoScript host adapter. The native scheduler owns every ALAS task."""

from autoscript_core import AgentError
from autoscript_core.agent.demo import ExampleGame
from autoscript_core.agent.model import Profile
from autoscript_host.sdk import Console, GamePlugin, Group

from .agent.config import alas_factory
from .console.agent import AgentEndpoint
from .console.cli import instances_from_args
from .console.files import ConsoleError
from .console.hub import ConsoleHub
from .console.service import ROOT


def demo(clock):
    return [
        (
            Profile("C", "alas", "third", "elastic", enabled=True),
            ExampleGame("redroid1", clock, duration=12, period=60),
        )
    ]


def observe(args, stack):
    if hasattr(args, "ships"):
        return args.ships
    if not args.bundle:
        return []
    args.repo = args.repo or ROOT

    class Reject:
        @staticmethod
        def error(message):
            raise AgentError(message)

    return instances_from_args(Reject, args)


def read_settings(channel, *, describe_fields=False):
    view = channel.state(-1)
    if not view["backend"]:
        return {"writable": False, "panels": [], "note": "运行包不可用"}, view
    try:
        doc = channel.settings(view["revision"], describe_fields=describe_fields)
    except ConsoleError:
        # A queue transition may invalidate the short-lived state cache between reads.
        # Only retry the read when verification observed a newer revision. Never retry writes.
        current = channel.state(-1)
        if current["revision"] == view["revision"]:
            raise
        view = current
        doc = channel.settings(view["revision"], describe_fields=describe_fields)
    categories = {task: cat["title"] for cat in view["catalog"]["menu"].values() for task in cat["tasks"]}
    for panel in doc["panels"]:
        panel["category"] = categories.get(panel["name"], "其他设置")
    doc["note"] = (
        "只显示原生允许的可编辑字段，保存时复核运行包。"
        if doc["writable"]
        else "只读。托管实例须暂停后才能修改。"
    )
    return doc, view


def console(channel, demo):
    def read():
        view = channel.state(-1)
        report = view["report"]
        return {
            "note": view["warning"] or report["detail"],
            "metrics": [
                ["原生调用", report["total"]],
                ["未成功", report["failed"]],
                ["日用截止", view["stop_local"] or "—"],
                ["出击关卡", view["stage"] or "—"],
            ],
            "tasks": view["tasks"],
            "logs": view["logs"]["entries"],
            "history": list(reversed(report["history"])),
            "sections": [{"title": "运行额度", "rows": view["budgets"]}] if view["budgets"] else [],
        }

    def observed():
        report = channel.instance.snapshot().report
        return report.state, report.detail

    return Console(
        "碧蓝航线 · 日用" if demo else channel.instance.label,
        read,
        lambda: read_settings(channel)[0],
        lambda rev, changes: channel.execute(rev, "save", changes)["message"],
        lambda: channel.summary()["currentTask"] or "原生调度中",
        observed,
    )


def create_hub(node, keys, views, demo):
    if node is None:
        return ConsoleHub(views)
    return ConsoleHub.from_agents([AgentEndpoint(node, demo=demo, names=keys)], demo=demo)


def bind(node, keys, views, demo, settings):
    from .webui import server

    hub = create_hub(node, keys, views, demo)
    return Group({k: console(ch, demo) for k, ch in zip(keys, hub.channels, strict=True)}, hub, server)


def terminal(port, row, control):
    from .console.client import connect
    from .tui.app import HeadlessTUI

    views, demo_mode = connect(port, control, shared=True)
    i = row["index"]
    if not 0 <= i < len(views) or views[i].label not in {row["id"], row["name"]}:
        raise AgentError("ALAS 实例已切换")
    app = HeadlessTUI(views, demo=demo_mode)
    app.index = i
    return app


def factory(args):
    return lambda profile, options: alas_factory(profile, options, args.repo or ROOT)


plugin = GamePlugin("alas", bind, demo, factory, observe, terminal=terminal)
