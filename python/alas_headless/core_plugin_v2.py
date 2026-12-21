"""Data-only AutoScript Host v2 adapter for the native ALAS console and queue."""

from __future__ import annotations

import re
from functools import wraps

from autoscript_core import AgentError
from autoscript_core.agent.model import require
from autoscript_host.sdk_v2 import (
    Action,
    Cell,
    Column,
    Console,
    Event,
    Facts,
    GamePlugin,
    Grid,
    Group,
    Page,
    Resource,
    Table,
    Timeline,
    Workspace,
    validate_changes,
)

from .console.agent import MODES, QueuedInstance
from .console.files import ConsoleError
from .console.logs import PRIVATE
from .console.service import READ_ERRORS
from .core_plugin import create_hub, demo, factory, observe, read_settings

LIMITS = {
    "min_farming_ap": "最低行动力",
    "hazard_battle_starts": "练级出战",
    "beacon_battles": "信标战斗",
    "meowfficer_cycles": "指挥喵循环",
    "daily_purchases": "独立购买任务数",
}
OPERATIONS = {
    "resume": ("start", "确认设备空闲并核对账号、区服、日用额度和截止时间后恢复排队？"),
    "pause": ("stop", "暂停托管并等待正在运行的原生任务安全交接？"),
}
# The native log tail filters credentials and Windows paths. Also reject shell
# arguments, Unix paths and raw response bodies on the shared host.
PRIVATE_TEXT = re.compile(
    r"(?:^|[\s=:])(?:/[\w.]|--[\w]|\\\\)|[{}]|[A-Za-z]:[\\/]|https?://|@|"
    r"\b\d+\.\d+\.\d+\.\d+\b|(?:token|secret|password|cookie|serial)\s*[:=]",
    re.IGNORECASE,
)


def _public(callback):
    @wraps(callback)
    def call(*args, **kwargs):
        try:
            return callback(*args, **kwargs)
        except AgentError:
            raise
        except ConsoleError as exc:
            if PRIVATE_TEXT.search(str(exc)):
                raise AgentError("原生校验未通过，请检查本机运行包") from None
            raise AgentError(str(exc)) from None
        except READ_ERRORS:
            raise AgentError("无法核对原生运行包或收据，请刷新并检查本机配置") from None

    return call


def _fact(key, label, value, unit="", *, hint="原生运行包未提供此项", stale=False):
    if value is None or value == "":
        return Resource(key, label, None, unit, status="unavailable", hint=hint)
    if stale:
        return Resource(key, label, value, unit, status="stale", hint="未确认调度进程身份，仅显示上次收据")
    return Resource(key, label, value, unit)


def _resources(view):
    report = view["report"]
    recorded = report["starts"] is not None or bool(report["history"])
    missing = "尚无可核对的本配置调度收据"
    counts = [
        _fact(key, label, report[key] if recorded else None, "次", hint=missing, stale=report["stale"])
        for key, label in (("total", "原生调用"), ("failed", "未成功"))
    ]
    budgets = dict(item.split("=") for item in view["budgets"])
    sorties = budgets.get("ALAS_SEMANTIC_CAMPAIGN_SORTIE_BUDGET")
    return [
        *counts,
        _fact("sorties", "每任务出击上限", int(sorties) if sorties is not None else None, "次"),
        _fact(
            "remaining",
            "最近任务结束时剩余出击额度",
            report["sorties_left"],
            "次",
            hint="最近任务未报告剩余额度",
            stale=report["stale"],
        ),
        _fact("cutoff", "日用截止（本地）", view["stop_local"]),
        _fact("stage", "困难关卡", view["stage"]),
        _fact("oil", "石油", None, hint="调度收据没有可核对的石油余额"),
        _fact("coins", "物资", None, hint="调度收据没有可核对的物资余额"),
    ]


def _budgets(view, resources):
    if not view["backend"]:
        return Page("budgets", "运行额度", [], status="unavailable", hint="无法核对运行包")
    report = view["report"]
    facts = Facts(
        "plan",
        "日用计划",
        [
            *(r for r in resources if r.id in {"sorties", "remaining", "cutoff", "stage"}),
            _fact(
                "deadline",
                "收据截止（本地）",
                report["stop_at"],
                hint="收据未提供截止时间",
                stale=report["stale"],
            ),
        ],
    )
    rows = []
    for entry in view["budgets"][:2000]:
        name, amount = entry.split("=")
        rows.append({"name": name.removeprefix("ALAS_SEMANTIC_")[:100], "amount": int(amount)})
    components = [
        facts,
        Table(
            "grants", "每个原生任务的动作上限", [Column("name", "额度项"), Column("amount", "授权上限")], rows
        ),
    ]
    if view["limits"]:
        components.append(
            Facts(
                "opsi",
                "大世界专项限制",
                [
                    _fact(
                        key, LIMITS[key], value if 0 <= value <= 2**53 - 1 else None, hint="额度超出有效范围"
                    )
                    for key, value in view["limits"].items()
                ],
            )
        )
    if len(view["budgets"]) > len(rows):
        return Page("budgets", "运行额度", components, status="stale", hint="仅显示前 2000 项，请核对运行包")
    return Page(
        "budgets",
        "运行额度",
        components,
        "Gauge",
        hint="额度按原生任务计算，剩余额度仅代表上次记录。" if rows else "运行包没有动作额度记录。",
    )


def _records(report, resources):
    if resources[0].status == "unavailable":
        return Page("records", "执行记录", [], status="unavailable", hint=resources[0].hint)
    stats = Facts(
        "stats",
        "本次或最近一次调度",
        [
            *resources[:2],
            _fact("passed", "调度通过", report["passed"], hint="尚无终态", stale=report["stale"]),
            _fact("cleanup", "清理完成", report["cleanup"], hint="清理未确认", stale=report["stale"]),
            _fact("reason", "停止原因", report["stop_reason"], hint="未报告停止原因", stale=report["stale"]),
        ],
    )
    history, starts = report["history"], report["starts"]
    title = "最近 100 次原生调用"
    if starts and len(starts) == len(history) and None not in starts:
        records = Timeline(
            "calls",
            title,
            [
                Event(at, line, "error" if " · 未成功" in line else "normal")
                for at, line in zip(reversed(starts), reversed(history), strict=True)
            ],
        )
    else:
        records = Table(
            "calls", title, [Column("entry", "调用记录")], [{"entry": line} for line in reversed(history)]
        )
    return Page("records", "执行记录", [stats, records], "History", resources[0].status, resources[0].hint)


def _instance(view, device, mode, policy):
    queue = view.get("queue")
    report = view["report"]
    state = queue["native_state"] if queue else report["state"]
    fields = [
        Resource("device", "设备", device),
        Resource("mode", "接入方式", mode),
        Resource("native", "原生状态", state),
        _fact("current", "当前任务", report["current_task"], hint="未报告正在执行的任务"),
        _fact("last", "最近原生命令", report["last_command"], hint="暂无记录", stale=report["stale"]),
    ]
    if queue and policy:
        fields.extend(
            [
                Resource("policy", "调度模式", MODES[queue["mode"]]),
                Resource("phase", "托管状态", queue["phase"]),
                Resource("priority", "优先级", queue["priority"]),
                Resource("slots", "节点槽位占用", f"{queue['used']}/{queue['slots']}"),
                Resource("closing", "节点正在退出", queue["closing"]),
                Resource("idle-release", "空闲让位阈值", policy.idle_release, "秒"),
                Resource("prewarm", "提前唤醒", policy.prewarm, "秒"),
                Resource("session", "轮换时间片上限", policy.max_session, "秒"),
            ]
        )
    cells = [
        Cell("edit", "配置保存", "可保存" if view["can_edit"] and mode != "观测" else "只读"),
        Cell("daily", "日用配置", "仅允许已审核的字段和任务"),
        Cell("dispatch", "任务执行", "由 ALAS 原生调度决定顺序和重试"),
    ]
    components = [Facts("status", "实例与托管", fields), Grid("limits", "运行限制", cells, 3)]
    if not view["backend"]:
        return Page("instance", "实例状态", components, status="unavailable", hint="无法核对运行包")
    return Page("instance", "实例状态", components, "Monitor", hint=view["warning"])


def _schedule_panel(task):
    # A newly installed task can predate its metadata. Keep it visible and
    # explicitly read-only without inventing editable schema or dropping it.
    name = task["name"]
    items = [
        {
            "path": f"{name}.Scheduler.{arg}",
            "title": title,
            "value": value,
            "type": kind,
            "editable": False,
            "help": "缺少原生设置元数据，仅显示调度快照",
        }
        for arg, title, value, kind in (
            ("Enable", "启用", task["enabled"], "checkbox"),
            ("NextRun", "下次到期", task["nextRun"], "datetime"),
        )
    ]
    return {
        "name": name,
        "title": task["title"],
        "category": "其他设置",
        "groups": [{"group_name": "Scheduler", "group_title": "任务设置", "items": items}],
    }


def _configuration(channel, observe):
    doc, view = read_settings(channel, describe_fields=True)
    panels = {panel["name"]: panel for panel in doc["panels"] if panel["groups"]}
    for task in view["tasks"]:
        if task["name"] not in panels:
            panels[task["name"]] = _schedule_panel(task)
    doc["panels"] = list(panels.values())
    for panel in doc["panels"]:
        for group in panel["groups"]:
            for item in group["items"]:
                value = item["value"]
                if isinstance(value, str) and PRIVATE_TEXT.search(value):
                    item.update(value="已隐藏", editable=False, options=[])
                elif item["editable"] and item["type"] == "select":
                    item["options"] = [(key, text) for key, text in item["options"] if type(key) is str]
    if observe and view["backend"]:
        doc["writable"] = False
        doc["note"] = "观测模式只读。" + (view["warning"] or "")
    return doc


def _console(channel, device, *, demo, observe):
    instance = channel.instance
    mode = "观测" if observe else "演示" if demo else "托管"
    managed = not (observe or demo) and isinstance(instance, QueuedInstance) and instance.control_enabled
    label = "碧蓝航线 · 日用" if demo else instance.label
    if PRIVATE_TEXT.search(label) or PRIVATE.search(label):
        label = f"碧蓝航线 · 实例 {channel.id + 1}"

    @_public
    def read():
        view = channel.state(-1)
        report = view["report"]
        return {
            "note": view["warning"] or report["detail"],
            "metrics": [[r.label, r.value if r.status == "ok" else r.hint] for r in _resources(view)],
            "tasks": [dict(task) for task in view["tasks"]],
            "logs": [dict(line) for line in view["logs"]["entries"] if not PRIVATE_TEXT.search(line["text"])],
            "history": list(reversed(report["history"])),
        }

    @_public
    def settings():
        return _configuration(channel, observe)

    @_public
    def save(revision, changes):
        require(type(revision) is str and revision, "配置版本无效")
        validate_changes(settings(), revision, changes)
        return channel.execute(revision, "save", changes)["message"]

    def actions(view):
        result = []
        for key, (native, confirmation) in OPERATIONS.items():
            enabled = bool(managed and view["can_" + native])
            reason = ""
            if not managed:
                reason = "演示队列由公共宿主管理" if demo else "此实例未授权托管控制"
            elif not enabled:
                reason = view["warning"] or "当前队列或运行状态不允许此操作"
            result.append(Action(key, key + "." + view["revision"], confirmation, enabled, reason))
        return result

    @_public
    def workspace():
        view = channel.state(-1)
        resources = _resources(view)
        policy = None if observe else instance.node.policy
        pages = [
            _budgets(view, resources),
            _records(view["report"], resources),
            _instance(view, device, mode, policy),
        ]
        return Workspace(resources, pages, actions(view))

    @_public
    def control(operation, revision):
        require(managed and type(operation) is str and operation in OPERATIONS, "未授权的队列操作")
        view = channel.state(-1)
        action = next(a for a in actions(view) if a.id == operation)
        require(type(revision) is str and action.revision == revision, "操作版本已变化，请重新确认")
        require(action.enabled, action.reason)
        return channel.execute(view["revision"], OPERATIONS[operation][0], [])["message"]

    @_public
    def observed():
        report = channel.state(-1)["report"]
        return report["state"], report["detail"]

    return Console(
        label,
        read,
        settings,
        save if managed or (demo and not observe) else None,
        current=_public(lambda: channel.summary()["currentTask"]),
        observed=observed if observe else None,
        device_label=device,
        workspace=workspace,
        control=control if managed else None,
    )


def bind(node, keys, views, demo, settings):
    if node is not None:
        require(
            all(k in node.profiles and node.profiles[k].game == "alas" for k in keys), "实例未绑定到 ALAS"
        )
    hub = create_hub(node, keys, views, demo)
    # Group identical observed devices without publishing the identity or any hash of it.
    identities = {}
    for key, channel in zip(keys, hub.channels, strict=True):
        if node is None:
            bundle = channel.instance.snapshot().bundle
        else:
            bundle = getattr(node.drivers[key], "bundle", None)
        serial = getattr(bundle, "serial", "")
        identities[key] = ("serial", serial) if serial else ("instance", key)
    prefix = "演示设备" if demo else "碧蓝设备"
    aliases = {identity: f"{prefix} {i:02}" for i, identity in enumerate(sorted(set(identities.values())), 1)}
    instances = {
        key: _console(channel, aliases[identities[key]], demo=demo, observe=node is None)
        for key, channel in zip(keys, hub.channels, strict=True)
    }
    return Group(instances, hub)


plugin = GamePlugin("alas", bind, demo, factory=factory, observe=observe)
