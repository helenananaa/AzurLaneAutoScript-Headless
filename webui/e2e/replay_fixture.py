"""A retained Unity projection under a test clock, isolated from production hubs."""
from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from alas_headless.console.demo import DemoInstance
from alas_headless.console.receipts import Session
from alas_headless.game_monitor import GameMonitor


class ReplayInstance(DemoInstance):
    def __init__(self, tmp):
        super().__init__("科研回放", running=True)
        path = Path(__file__).resolve().parents[2] / "tests/fixtures/research-award-after-claim-r143.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data = data.get("frame", data)
        self.state = data.get("projections", data)
        self.session = Session(os.getpid(), tmp / "test.json", tmp / "stop", "demo", "")
        self.monitor = GameMonitor(self.session.output, "demo")
        self._frame()

    def _frame(self):
        for name in ("snapshot", "ui", "buttons"):
            self.state[name]["generation"] += 1
        snapshot = self.state["snapshot"]
        self.monitor.observe(SimpleNamespace(
            pid=snapshot["pid"], generation=snapshot["generation"], age_ms=8, projections=self.state,
        ))

    def snapshot(self):
        view = super().snapshot()
        if self.running:
            self._frame()
        report = replace(view.report, current_task="Research" if self.running else "", last_command="research",
                         worker_resumed=True, observation_retries=2,
                         total=5, failed=1, deferred=1, history=(
                             "12-27 10:47:09  commission · 未成功 · 2.4s · 石油已满，已出现结算页，仍有 2 项待领，延后至 12-27 11:25",
                             "12-27 10:47:15  daily · 已返回 · 16.5s",
                         ), statistics=(
                             dict(command="commission", returned=2, failed=1, deferred=1, duration=7.2, timed=3),
                             dict(command="daily", returned=1, failed=0, duration=16.5, timed=1),
                         ))
        return replace(view, session=self.session, report=report,
                       tasks=self.schema.schedule(self.data, report.current_task, self.clock()),
                       warning="留存帧回放 · 仅用于界面测试，不连接设备")
