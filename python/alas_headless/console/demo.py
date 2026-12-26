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

    def __init__(self, label, *, running, clock=datetime.now):
        self.label = label
        self.clock = clock
        self.bundle = Bundle(
            Path(),
            Path(),
            "demo",
            Path(),
            Path(),
            "",
            "redroid",
            "",
            ("ALAS_SEMANTIC_CAMPAIGN_SORTIE_BUDGET=3",),
            "demo",
            stage="12-4",
        )
        self.running = running
        self.unread = True
        self.log_count = 0
        now = self.clock()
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
                name: {"Scheduler": {"Enable": {"type": "checkbox", "value": name != "Main"}, "NextRun": {"type": "datetime", "value": "2020-01-01 00:00:00"}}}
                for name in TITLES
            },
            priority=tuple(TITLES),
            menu={
                "Farm": {"tasks": ["Main"]},
                "Reward": {"tasks": ["Commission", "Research", "Dorm", "Reward"]},
                "DailyMission": {"tasks": ["Hard", "Exercise"]},
                "Opsi": {"tasks": ["OpsiDaily"]},
            },
            translations={
                "Task": {name: {"name": title} for name, title in TITLES.items()},
                "Scheduler": {
                    "_info": {"name": "任务设置"},
                    "Enable": {"name": "启用该功能"},
                    "NextRun": {"name": "下一次运行时间"},
                },
                "Hard": {"_info": {"name": "困难图"}, "HardStage": {"name": "困难关卡"}},
            },
            evidence={(task, "Scheduler.Enable"): ("supported", "partial") for task in TITLES},
        )
        self.schema.args["Hard"]["Hard"] = {"HardStage": {"type": "input", "value": "12-4"}}
        self.data["Research"]["Research"] = {"Filter": "D-2 > 0:30 > reset"}
        self.schema.args["Research"]["Research"] = {"Filter": {"type": "textarea", "value": "D-2 > 0:30 > reset"}}
        self.schema.translations["Research"] = {"_info": {"name": "科研"}, "Filter": {"name": "科研筛选器"}}
        self.data["Exercise"]["Exercise"] = {"ExerciseStrategy": "sun0"}
        self.schema.args["Exercise"]["Exercise"] = {
            "ExerciseStrategy": {"type": "select", "option": ["sun0", "sat0"], "value": "sun0"}
        }
        self.schema.translations["Exercise"] = {
            "_info": {"name": "演习"},
            "ExerciseStrategy": {"name": "演习策略", "sun0": "周日零点", "sat0": "周六零点"},
        }
        self.schema.evidence["Exercise", "Exercise.ExerciseStrategy"] = ("supported", "partial")

    def snapshot(self):
        hard = self.data["Hard"]["Scheduler"]["Enable"]
        report = (
            Report(
                "running",
                "模拟战斗 · 困难 12-4" if hard else "模拟检查 · 委托",
                "hard" if hard else "commission",
                "Hard" if hard else "Commission",
                2,
                history=("委托 · 已返回", "困难图 · 未结束") if hard else ("科研 · 已返回", "委托 · 未结束"),
            )
            if self.running
            else Report("stopped", "模拟调度已退出")
        )
        return Snapshot(
            self.label,
            report,
            self.schema.schedule(self.data, report.current_task, self.clock()),
            self.bundle,
            can_edit=True,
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
            messages.extend(
                [
                    ("INFO", "模拟调度启动"),
                    ("DEBUG", "[Profile] 读取日用设置"),
                    ("INFO", "[Scheduler] 已加载 7 项任务"),
                    ("INFO", "───────────────── 委托 ─────────────────"),
                    ("INFO", "[Commission] 检查委托列表"),
                    ("INFO", "委托 · 检查完成，无需派发"),
                    ("DEBUG", "[Scheduler] 委托检查已返回"),
                    ("INFO", "───────────────── 困难图 ─────────────────"),
                    ("INFO", "[Hard] 困难图 · 进入 12-4"),
                    ("INFO", "[Fleet] 第一舰队"),
                    ("DEBUG", "[Stage] 自动寻敌已开启"),
                    ("INFO", "[Combat] 开始第 1 场战斗"),
                ]
            )
        messages.append(("INFO", self.label + " · " + view.report.detail))
        entries = []
        now = self.clock()
        for index, (level, message) in enumerate(messages):
            self.log_count += 1
            stamp = now - timedelta(seconds=(len(messages) - index - 1) * 4)
            entries.append(
                {"id": self.log_count, "level": level, "text": f"{stamp:%m-%d %H:%M:%S}  {message}"}
            )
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
        self.bundle = replace(self.bundle, revision=self.bundle.revision + ".")
        self.running = self.unread = True
        return "模拟启动"

    def stop(self, view):
        self.bundle = replace(self.bundle, revision=self.bundle.revision + ".")
        self.running, self.unread = False, True
        return "模拟停止"
