# SPDX-License-Identifier: GPL-3.0-only
# Adapted 2026-12-20 from wess09/AzurPilot @ c8ddc0c6f06b55f054742f5deb782e45a4aec0ea.
# See THIRD_PARTY_NOTICES.md for source paths and changes.
"""Textual interface over managed bundles. Nothing here starts a scheduler on mount."""

from __future__ import annotations

import asyncio
from datetime import datetime
from subprocess import SubprocessError

from rich.text import Text
from textual import events, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Footer, Label, Select

from ..console.files import check
from ..console.service import READ_ERRORS, Snapshot, diagnostic
from .dialogs import Confirm, InfoScreen
from .widgets.config_modal import ConfigModal
from .widgets.log_view import LogView
from .widgets.sidebar import Sidebar
from .widgets.task_table import TaskTable

STATES = {
    "queued": ("◷ 排队中", "cyan"),
    "sleeping": ("○ 休眠中", "blue"),
    "paused": ("○ 已暂停", "yellow"),
    "running": ("● 运行中", "bold green"),
    "starting": ("◐ 启动中", "yellow"),
    "idle": ("○ 未运行", "cyan"),
    "stopped": ("○ 已退出", "cyan"),
    "stopping": ("◐ 停止中", "yellow"),
    "error": ("! 读取失败", "bold red"),
    "failed": ("! 异常退出", "bold red"),
    "unknown": ("? 待核实", "yellow"),
    "foreign": ("◇ 其他配置", "yellow"),
}
HELP = """上下键浏览任务，Enter 或 E 查看当前任务的原版 ALAS 配置。
C 打开配置，Tab 切换控件，空格切换开关，Ctrl+S 核对改动。
只读项受 ALAS、适配范围或当前运行状态限制。

1–9 切换实例，I 列出实例。H 查看最近一次调度记录，B 查看额度。
P 暂停或恢复日志滚动，L 清屏，R 刷新。日志只显示筛选后的原生记录。
已到期仅表示 NextRun 已到，实际执行顺序由 ALAS 决定。
收据显示任务边界，不代表游戏当前画面或实时心跳。

默认只读。在可信主机上加 --control 后可进入控制模式。
S 启动，X 请求协作停止。控制模式下仍需确认。
启动前确认账号、区服、设备、日用任务和额度，确保没有其他操作进程。
Q 只退出界面，不向调度器发送停止请求。"""


def budgets(view: Snapshot):
    bundle = view.bundle
    enabled = [task["name"] for task in view.tasks if task["enabled"]]
    lines = [f"配置  {bundle.name}  ·  {bundle.backend}"]
    if bundle.package:
        lines.append(f"本机目标  {bundle.package}  ·  {bundle.serial}")
    if "Hard" in enabled:
        lines.append("困难关卡  " + (bundle.stage or "请核对任务配置"))
    lines.extend(
        [
            f"计划停止  {bundle.stop_local or '未设置'}  ·  启用 {len(enabled)} 项",
            " / ".join(enabled),
            "",
            "持续模式 · 每个原生任务的动作额度",
        ]
    )
    if bundle.limits:
        lines.insert(-1, "大世界专项限制")
        for key, value in bundle.limits.items():
            lines.insert(-1, f"{value:>4}   {key}")
        if bundle.limits.get("daily_purchases"):
            lines.insert(-1, "包含独立购买授权，请从原日用入口核对。")
        lines.insert(-1, "")
    for grant in bundle.budgets:
        key, _, value = grant.removeprefix("ALAS_SEMANTIC_").partition("=")
        lines.append(f"{value:>4}   {key.removesuffix('_BUDGET')}")
    return "\n".join(lines)


def history(view: Snapshot):
    report = view.report
    lines = [report.detail, f"共 {report.total} 次原生调用，{report.failed} 次未成功"]
    if report.stop_at:
        lines.append(f"本次收据截止  {report.stop_at}")
    if report.stop_reason:
        lines.append(f"停止原因  {report.stop_reason}")
    lines.extend(["", "最近 100 次调用 · 新到旧", *reversed(report.history)])
    return "\n".join(lines)


class HeadlessTUI(App):
    AUTO_FOCUS = "#tasks-datatable"
    CSS_PATH = "theme.tcss"
    TITLE = "ALAS Headless"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = (
        Binding("e", "config", "设置"),
        Binding("c", "config", "配置", show=False),
        Binding("h", "history", "记录"),
        Binding("b", "budget", "额度"),
        Binding("i", "instances", "实例"),
        Binding("s", "start", "启动"),
        Binding("x", "stop", "停止"),
        Binding("r", "refresh_data", "刷新"),
        Binding("p", "toggle_scroll", "滚屏", show=False),
        Binding("l", "clear_log", "清屏", show=False),
        Binding("question_mark", "help", "帮助", key_display="?"),
        Binding("f1", "help", "帮助", show=False),
        Binding("q", "quit", "退出", priority=True),
        *(Binding(str(i), f"switch_idx({i})", f"实例{i}", show=False) for i in range(1, 10)),
    )

    def __init__(self, instances, *, demo=False):
        super().__init__()
        self.instances = instances
        self.demo = demo
        self.index = 0
        self.views: list[Snapshot] = []
        self.view: Snapshot | None = None
        self.is_busy = False
        self._epoch = 0
        self._reading = False
        self._last_logs = [[] for _ in instances]

    def compose(self) -> ComposeResult:
        with Horizontal(id="mast"):
            yield Label("ALAS", id="brand")
            yield Label("读取中…", id="identity", markup=False)
            yield Label("", id="clock")
        yield Label("", id="activity", markup=False)
        yield Label("", id="summary", markup=False)
        yield Label("", id="feedback", markup=False)
        with Horizontal(id="main-layout"):
            yield Sidebar(id="sidebar")
            with Vertical(id="content-pane"):
                yield TaskTable(id="task-table")
                yield LogView(id="log-view")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#feedback").display = False
        self.set_interval(1, self._tick)
        self._tick()

    def on_resize(self, event: events.Resize):
        if not self.is_mounted or not self.query("#main-layout"):
            return
        layout = self.query_one("#main-layout")
        layout.set_class(event.size.width < 94, "narrow")
        layout.set_class(event.size.width < 54, "tiny")
        layout.set_class(event.size.height < 17, "short")
        self.query_one("#clock").display = event.size.width >= 66
        self.query_one("#summary").display = event.size.height >= 15

    def check_action(self, action, parameters):
        if len(self.screen_stack) > 1 or isinstance(self.focused, Select):
            return False
        if action == "start":
            return bool(self.view and self.view.can_start and not self.is_busy)
        if action == "stop":
            return bool(self.view and self.view.can_stop and not self.is_busy)
        return not self.is_busy or action in ("quit", "help")

    def _tick(self):
        if len(self.screen_stack) > 1:
            return
        self.query_one("#clock", Label).update(datetime.now().strftime("%H:%M:%S"))
        if not self.is_busy and not self._reading:
            self._reading = True
            self._load_dashboard(self._epoch, self.index)

    def _read(self, index):
        views = [inst.snapshot() for inst in self.instances]
        try:
            logs = self.instances[index].logs(views[index])
        except READ_ERRORS:
            logs = [{"level": "WARNING", "text": "日志暂不可读"}]
        return views, logs

    @work(group="data")
    async def _load_dashboard(self, epoch, index):
        try:
            views, logs = await asyncio.to_thread(self._read, index)
            if epoch != self._epoch or self.is_busy or len(self.screen_stack) > 1:
                return
            if self.view is None or self.views != views:
                self.views = views
                self.view = views[index]
                self._render_view()
            if logs:
                self._last_logs[index] = (self._last_logs[index] + logs)[-100:]
                self.query_one(LogView).write_entries(logs, logs[-1].get("id", 0))
        finally:
            self._reading = False
            if epoch != self._epoch:
                self._tick()

    def _render_view(self):
        view = self.view
        rep, bundle = view.report, view.bundle
        mode = "演示" if self.demo else "控制" if self.instances[self.index].control_enabled else "只读"
        state, color = STATES[rep.state]
        title = Text(f"{self.index + 1} {view.label}  ·  {mode}   ")
        title.append(state, style=color)
        if bundle:
            title.append(f"    {bundle.backend} / {bundle.name}", style="dim")
        self.query_one("#identity", Label).update(title)
        detail = rep.detail
        if rep.state in ("starting", "running", "stopping") and rep.stop_at:
            detail += "   ·   本次截止 " + rep.stop_at
        self.query_one("#activity", Label).update(Text(detail))
        summary = [f"调用 {rep.total}", f"未成功 {rep.failed}"]
        if rep.last_command:
            summary.append("最近 " + rep.last_command)
        if bundle and bundle.stop_local:
            summary.append("日用截止 " + bundle.stop_local)
        self.query_one("#summary", Label).update(Text("   ·   ".join(summary)))
        feedback = self.query_one("#feedback", Label)
        feedback.update(Text(view.warning))
        feedback.display = bool(view.warning)
        sidebar = self.query_one(Sidebar)
        sidebar.update_instances(
            [
                {"name": v.label, "status": v.report.state, "currentTask": v.report.current_task}
                for v in self.views
            ],
            view.label,
        )
        sidebar.update_button_states(view, self.is_busy)
        self.query_one(TaskTable).update_tasks(view.tasks)
        self.refresh_bindings()

    def action_refresh_data(self):
        self._tick()

    def action_switch_idx(self, idx):
        if self.is_busy or idx == self.index + 1 or not 1 <= idx <= len(self.instances):
            return
        self.index = idx - 1
        self._epoch += 1
        self.view = None
        self.query_one(LogView).clear_log()
        self.query_one(LogView).reset_cursor()
        recent = self._last_logs[self.index]
        if recent:
            self.query_one(LogView).write_entries(recent, recent[-1].get("id", 0))
        self.query_one(TaskTable).update_tasks([])
        self.query_one("#identity", Label).update("切换中…")
        for name in ("#summary", "#activity", "#feedback"):
            self.query_one(name, Label).update("")
        self.refresh_bindings()
        self._tick()

    def on_sidebar_instance_selected(self, event: Sidebar.InstanceSelected):
        self.action_switch_idx([i.label for i in self.instances].index(event.instance_name) + 1)

    def on_sidebar_action_triggered(self, event: Sidebar.ActionTriggered):
        actions = {
            "start": self.action_start,
            "stop": self.action_stop,
            "config": self.action_config,
            "history": self.action_history,
            "budget": self.action_budget,
            "refresh": self.action_refresh_data,
        }
        if not self.is_busy:
            actions[event.action]()

    def action_instances(self):
        lines = [
            f"{i}. {v.label}   {STATES[v.report.state][0]}   {v.report.detail}"
            for i, v in enumerate(self.views, 1)
        ]
        self.push_screen(InfoScreen("实例 · 返回后按对应数字切换", "\n".join(lines)))

    def action_help(self):
        self.push_screen(InfoScreen("ALAS Headless · 快捷键", HELP))

    def action_history(self):
        if self.view:
            self.push_screen(InfoScreen(self.view.label + " · 调度记录", history(self.view)))

    def action_budget(self):
        if self.view and self.view.bundle:
            self.push_screen(InfoScreen(self.view.label + " · 运行额度", budgets(self.view)))

    def action_clear_log(self):
        self._last_logs[self.index].clear()
        self.query_one(LogView).clear_log()

    def action_toggle_scroll(self):
        self.query_one(LogView).toggle_scroll()

    def on_task_table_task_edit_requested(self, event: TaskTable.TaskEditRequested):
        self.action_config(event.task_name)

    def action_config(self, task=None):
        if self.view and self.view.bundle and not self.is_busy:
            selected = task or self.query_one(TaskTable).get_selected_task()
            self._open_config(self.index, self.view, selected)

    @work(group="config", exclusive=True)
    async def _open_config(self, index, view, task):
        try:
            doc = await asyncio.to_thread(self.instances[index].document, view)
            check(doc.panels(), "任务元数据不可用，请检查 ALAS 安装")
            if self.index == index and len(self.screen_stack) == 1 and not self.is_busy:
                self.push_screen(
                    ConfigModal(doc, task),
                    lambda patch: self._execute(index, view, "save", patch) if patch else None,
                )
        except READ_ERRORS as exc:
            self.notify(diagnostic(exc), severity="error", markup=False)

    def action_start(self):
        if self.view and self.view.can_start:
            self._confirm(
                "start",
                "加入队列并允许到期唤醒？" if self.view.queue else "启动日用并重启游戏？",
                "请确认目标账号、区服和设备空闲，且未运行其他验证。\n\n" + budgets(self.view),
            )

    def action_stop(self):
        if self.view and self.view.can_stop:
            self._confirm(
                "stop",
                "暂停托管并取消自动唤醒？" if self.view.queue else "请求协作停止？",
                self.view.bundle.name
                + "\n"
                + self.view.report.detail
                + "\n\n当前任务可能继续运行，等待调度退出及清理回执。",
            )

    def _confirm(self, action, heading, body):
        index, view = self.index, self.view
        self.push_screen(
            Confirm(view.label + " · " + heading, body),
            lambda accepted: self._execute(index, view, action) if accepted else None,
        )

    @work(group="control")
    async def _execute(self, index, view, action, *args):
        if self.is_busy or self.index != index:
            return
        self._epoch += 1
        self.is_busy = True
        self.query_one(Sidebar).update_button_states(view, busy=True)
        self.refresh_bindings()
        try:
            service = self.instances[index]
            message = await asyncio.to_thread(getattr(service, action), view, *args)
            self.notify(message, markup=False)
        except (*READ_ERRORS, SubprocessError) as exc:
            self.notify(diagnostic(exc), severity="error", timeout=7, markup=False)
        finally:
            self.is_busy = False
            self.view = None
            self._tick()
