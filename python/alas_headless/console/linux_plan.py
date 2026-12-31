"""Native Linux counterpart of the managed, continuous Windows launch plan."""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from .files import Bundle, check, local_path, read_json


def linux_plan(bundle: Bundle, repo: Path, output: Path) -> dict:
    manifest = read_json(bundle.directory / "manifest.json", "运行包")[0]
    check(Bundle.load(bundle.directory)[0] == bundle, "配置已变化，请重新打开。")
    runner = repo / "scripts/python/run_alas_configured_scheduler_live.py"
    check(runner.is_file() and output.parent == bundle.directory and output.resolve() == output,
          "未找到 Linux 调度器或运行目录已变化。")
    revision = manifest.get("observer", {}).get("revision") or ""
    check(re.fullmatch("[0-9a-f]{40}", revision), "请先在实例管理中启用无渲染。")
    worker = local_path(manifest.get("python"), "ALAS Python")
    check(worker.is_file(), "Linux 运行环境不完整，请在软件设置中准备环境。")
    args = [str(runner), "--alas-root", str(bundle.root), "--seed-config", manifest["scheduler_seed"],
            "--persistent-config", bundle.name, "--driver-revision", revision, "--output", str(output),
            "--continuous", "--restart-before-loop", "if-missing", "--runtime-config", str(bundle.runtime_path),
            "--stop-file", str(output) + ".stop", "--native-task-settings"]
    if bundle.package == "com.YoStarEN.AzurLane":
        path = (bundle.directory / (manifest.get("scheduler_en_restart_profile") or "")).resolve()
        check(path.parent == bundle.directory and path.is_file(), "美服需要匹配的转译镜像和登录配置。")
        args.extend(["--en-restart-profile", str(path)])
    elif server := manifest.get("scheduler_cn_login_server"):
        args.extend(["--cn-login-server", server])
    deadline = ""
    if bundle.stop_local:
        hour, minute = map(int, bundle.stop_local.split(":"))
        stop = datetime.now().replace(hour=hour, minute=minute, second=0, microsecond=0).astimezone()
        check(stop.timestamp() > datetime.now().timestamp(), "已过当前配置的截止时间。")
        deadline = stop.isoformat()
        args.extend(["--stop-at", deadline])
    return dict(managed=True, executes_game=False, executable=str(worker), arguments=args,
                output=str(output), config_path=str(bundle.config_path), stop_at=deadline,
                adb_directory=manifest.get("adb_directory"))
