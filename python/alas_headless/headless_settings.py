"""The few ALAS options that change meaning when the framebuffer is absent."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from .console.logs import LogTail

# Hide the original device editor. The standalone instance page binds these
# values as a unit, including the runtime, the native config and the launcher.
DEVICE_GROUPS = {"Emulator", "EmulatorInfo"}
DROP_IMAGES = ("ResearchRecord", "CommissionRecord", "CombatRecord",
               "OpsiRecord", "MeowfficerBuy", "MeowfficerTalent")
LABELS = {
    "Alas.Error.SaveError": (
        "出错时保存日志和状态摘要",
        "保存最近的脱敏日志、任务名和游戏状态刷新序号，不保存画面。",
    ),
    "Alas.Optimization.ScreenshotInterval": (
        "游戏状态刷新间隔",
        "两次读取游戏状态之间的最短间隔，单位为秒。使用 ALAS 的普通刷新规则。",
    ),
    "Alas.Optimization.CombatScreenshotInterval": (
        "战斗状态刷新间隔",
        "战斗中两次读取游戏状态之间的最短间隔，单位为秒。",
    ),
}


def hidden(task, group, arg):
    return (task == "Alas" and (
        group in DEVICE_GROUPS or group == "DropRecord"
        or group == "Error" and arg in {"ScreenshotLength", "OnePushConfig"}
    )) or (task == "Benchmark" and group == "Benchmark")


def adapt_for_headless(data):
    """Normalize unsupported pixel paths on the worker's copy, not user imports."""
    alas = data["Alas"]
    emulator = alas.get("Emulator", {})
    # These native selectors prevent upstream auto-benchmark and MaaTouch
    # prewarming. The patched Device intercepts every observation/input
    # before the legacy backend, including when no mapping exists.
    for key in ("ScreenshotMethod", "ControlMethod"):
        if key in emulator:
            emulator[key] = "ADB"
    if "ScreenshotDedithering" in emulator:
        emulator["ScreenshotDedithering"] = False
    error = alas.get("Error", {})
    if "ScreenshotLength" in error:
        error["ScreenshotLength"] = 1
    drop = alas.get("DropRecord", {})
    for key in DROP_IMAGES:
        if key in drop:
            drop[key] = "do_not"


def save_error_summary(root: Path, name: str, session, command: str):
    """Never read pixels or serialize raw frames, SDK data, tokens or input text."""
    frame = getattr(getattr(session, "_frame_clock", None), "_current", None)
    version = getattr(frame, "generation", None)
    lines = LogTail().read(SimpleNamespace(root=root, name=name))
    folder = root / "log" / "error"
    if folder.resolve() != folder:
        raise ValueError("unexpected error log path")
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now()
    payload = {
        "time": stamp.isoformat(timespec="seconds"),
        "command": command,
        "generation": version if type(version) is int else None,
        "logs": [line["text"] for line in lines],
    }
    path = folder / f"headless-{stamp:%Y%m%d-%H%M%S}-{uuid4().hex[:8]}.json"
    with path.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)
