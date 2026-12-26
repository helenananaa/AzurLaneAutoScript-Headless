"""Browser tests with all installed panels, one disposable profile, no device."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from alas_headless.console.files import ConsoleError
from alas_headless.console.hub import ConsoleHub
from alas_headless.console.service import ManagedInstance
from alas_headless.headless_settings import adapt_for_headless


def fixture(home):
    source = Path(os.environ["ALAS_TEST_ROOT"])
    for name in ("module/config/argument/args.json", "module/config/argument/menu.json", "module/config/i18n/zh-CN.json",
                 "module/config/config_manual.py", "config/template.json"):
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / name, home / name)
    data = json.loads((home / "config/template.json").read_text(encoding="utf-8"))
    runtime = {"serial": "127.0.0.1:52091", "package": "com.bilibili.azurlane", "backend": "external-adb",
               "launch_game": True, "allow_game_restart": True, "unity_command_line": "-force-gfx-st"}
    manifest = {"runtime_config": "runtime.json", "scheduler_managed": True, "scheduler_config": "verification",
                "alas_root": str(home)}
    data["Alas"]["Emulator"].update(Serial=runtime["serial"], PackageName=runtime["package"])
    data["Alas"]["Error"]["OnePushConfig"] = "private-test-string"
    adapt_for_headless(data)
    for filename, value in (("manifest.json", manifest), ("runtime.json", runtime), ("config/verification.json", data)):
        (home / filename).write_text(json.dumps(value), encoding="utf-8")

    def no_device(bundle):
        raise ConsoleError("离线配置验证 · 没有关联设备")

    instance = ManagedInstance("ALAS 模板", home, control_enabled=True)
    instance.start_check = no_device
    return ConsoleHub([instance])
