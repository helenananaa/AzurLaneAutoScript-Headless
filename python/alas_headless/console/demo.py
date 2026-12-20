"""Small, fully in-memory rehearsal. No file, scheduler or device access."""

from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from .files import Bundle
from .receipts import Report
from .service import Snapshot
from .settings import Document, Schema

TITLES = {
    "Commission": "委托",
    "Research": "科研",
    "Hard": "困难图",
    "Dorm": "后宅",
    "Reward": "任务奖励",
    "Exercise": "演习",
    "OpsiDaily": "大世界每日任务",
    "Main": "主线图",
}


class DemoInstance:
    control_enabled = False

    def __init__(self, label, *, running):
        self.label = label
        self.bundle = Bundle(
            Path(),
            Path(),
            "demo",
            Path(),
            Path(),
            "",
            "redroid",
            "22:30",
            ("ALAS_SEMANTIC_CAMPAIGN_SORTIE_BUDGET=3",),
            "demo",
            stage="12-4",
        )
        self.running = running
        self.unread = True
        self.log_count = 0
        now = datetime.now()
        self.data = {
            name: {
                "Scheduler": {
                    "Enable": name != "Main",
                    "NextRun": (now + timedelta(minutes=20 * i - 5)).isoformat(" ", "seconds"),
                }
            }
            for i, name in enumerate(TITLES)
        }
        self.data["Hard"]["Hard"] = {"HardStage": "12-4"}
        self.schema = Schema(
            args={
                name: {"Scheduler": {"Enable": {"type": "checkbox"}, "NextRun": {"type": "datetime"}}}
                for name in TITLES
            },
            menu={},
            translations={
                "Task": {name: {"name": title} for name, title in TITLES.items()},
                "Scheduler": {"Enable": {"name": "启用该功能"}, "NextRun": {"name": "下次到期"}},
                "Hard": {"HardStage": {"name": "困难关卡"}},
            },
            evidence={(task, "Scheduler.Enable"): ("supported", "partial") for task in TITLES},
        )
        self.schema.args["Hard"]["Hard"] = {"HardStage": {"type": "input"}}

    def snapshot(self):
        report = (
            Report(
                "running",
                "模拟战斗 · 困难 12-4",
                "hard",
                "Hard",
                2,
                history=("委托 · 已返回", "困难图 · 未结束"),
            )
            if self.running
            else Report("stopped", "模拟调度已退出")
        )
        return Snapshot(
            self.label,
            report,
            self.schema.schedule(self.data, report.current_task, datetime.now()),
            self.bundle,
            can_edit=not self.running,
            can_start=not self.running,
            can_stop=self.running,
            warning="演示数据 · 操作仅在内存中生效",
        )

    def logs(self, view):
        if not self.unread:
            return []
        self.unread = False
        messages = []
        if self.running and not self.log_count:
            messages.extend(["模拟调度启动", "委托 · 检查完成，无需派发", "困难图 · 进入 12-4"])
        messages.append(self.label + " · " + view.report.detail)
        entries = []
        for message in messages:
            self.log_count += 1
            entries.append({"id": self.log_count, "level": "INFO", "text": message})
        return entries

    def document(self, view):
        return Document(self.bundle, self.schema, deepcopy(self.data), view.can_edit)

    def save(self, view, changes):
        doc = self.document(view)
        doc.apply(changes)
        self.data = doc.data
        self.bundle = replace(self.bundle, revision=self.bundle.revision + ".")
        return "演示更改已应用"

    def start(self, view):
        self.running = self.unread = True
        return "模拟启动"

    def stop(self, view):
        self.running, self.unread = False, True
        return "模拟停止"
