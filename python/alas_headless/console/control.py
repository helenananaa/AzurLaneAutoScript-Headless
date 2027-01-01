"""Explicit local operator actions. No device API or independent task scheduling."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from contextlib import contextmanager, nullcontext
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from ..config_sync import endpoint_lock, replace_settings
from .files import Bundle, ConsoleError, check, local_path, read_json
from .receipts import Session
from .settings import Schema


def eligible(bundle: Bundle) -> bool:
    if bundle.backend == "unbound":
        return bundle.serial == "auto"
    if sys.platform not in ("win32", "linux") or bundle.backend not in ("redroid", "external-adb"):
        return False
    if bundle.backend == "external-adb" and re.fullmatch(r"emulator-\d+", bundle.serial):
        return True
    return re.fullmatch(r"127\.0\.0\.1:\d+", bundle.serial) is not None


def _separate_schedule(args, bundle):
    """Only a verified native schedule can share an installation with another profile."""
    script = Path(__file__).resolve().parents[3] / "scripts/python/run_alas_configured_scheduler_live.py"
    if (len(args) < 2 or Path(args[1]).resolve() != script or "--continuous" not in args
            or "--native-task-settings" not in args):
        return False
    try:
        flags = ("--alas-root", "--runtime-config", "--persistent-config")
        if any(sum(arg.partition("=")[0] == flag for arg in args) != 1 for flag in flags):
            return False
        root, runtime, name = (args[args.index(flag) + 1] for flag in flags)
        runtime = local_path(runtime, "运行时配置")
        other, _ = Bundle.load(runtime.parent)
        return (other.root == Path(root).resolve() == bundle.root and other.runtime_path == runtime
                and other.name == name and other.config_path != bundle.config_path
                and other.serial != bundle.serial and other.session_path != bundle.session_path
                and eligible(other) and other.backend != "unbound")
    except (ValueError, OSError, KeyError, TypeError, IndexError, AttributeError):
        return False


def check_other_runners(bundle: Bundle):
    """Standalone ALAS validation runs don't necessarily own operator-current.json."""
    import psutil

    for process in psutil.process_iter(["name"]):
        if not (process.info["name"] or "").lower().startswith("python"):
            continue
        try:
            args = process.cmdline()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if not any(
            Path(arg).name.startswith("run_alas_") and "live" in arg and arg.endswith(".py")
            for arg in args[1:5]
        ):
            continue
        for index, arg in enumerate(args):
            key, sep, value = arg.partition("=")
            if not sep and index + 1 < len(args):
                value = args[index + 1]
            if key == "--runtime-config" and Path(value).is_absolute() and not value.startswith(("\\\\", "//")):
                try:
                    other = read_json(Path(value), "设备")[0].get("serial")
                except ConsoleError:
                    other = None
                check(other != bundle.serial, "同一 ADB 设备正在运行 ALAS 验证或调度进程，请等待其退出。")
            if (
                (key == "--alas-root" and Path(value) == bundle.root and not _separate_schedule(args, bundle))
                or (key == "--runtime-config" and Path(value) == bundle.runtime_path)
                or (key == "--serial" and value == bundle.serial)
            ):
                raise ConsoleError("检测到同一运行环境的 ALAS 验证或调度进程，请等待其退出")


@contextmanager
def native_owner(bundle: Bundle, *, host_owned=False):
    """Use the runner's scheduler_owner file and byte range, only during explicit operations."""
    check(eligible(bundle), "控制操作需要本机 Redroid 或兼容的 Android 实例")
    if bundle.backend == "unbound":
        from ..config_sync import profile_lock
        with profile_lock(bundle.config_path):
            yield
        return
    from ..config_sync import lock_scheduler

    try:
        from autoscript_core.agent.state import lease
    except ModuleNotFoundError:
        raise ConsoleError("请安装 requirements-core.txt 中的共享运行库") from None

    path = bundle.root / (".scheduler-" + bundle.serial.replace("emulator-", "").split(":")[-1] + ".owner")
    check(path.resolve() == path, "归属锁路径异常")
    guard = nullcontext() if host_owned else lease(bundle.directory / ".agent-owner")
    with guard, endpoint_lock(bundle.serial), path.open("a+b") as owner:
        owner.seek(0)
        try:
            lock_scheduler(owner)
        except OSError:
            raise ConsoleError("该设备已被其他调度器占用，未执行操作") from None
        try:
            check_other_runners(bundle)
            yield
        finally:
            owner.seek(0)
            lock_scheduler(owner, release=True)


def _mumu_en(bundle, runtime):
    if runtime.get("package") != "com.YoStarEN.AzurLane":
        return False
    from ..instances import mumu_angle
    manifest, _ = read_json(bundle.directory / "manifest.json", "配置清单")
    machine = manifest.get("machine") or {}
    if (manifest.get("schema") != "alas-headless.task-profile/v2" or machine.get("kind") != "mumu"
            or not machine.get("created") or type(machine.get("index")) is not int
            or manifest.get("scheduler_en_restart_profile") != "en-profile.json"):
        return False
    path = bundle.directory / "en-profile.json"
    check(path.resolve() == path, "美服运行配置不能重定向。")
    profile, _ = read_json(path, "美服运行配置")
    check(profile.get("config") == bundle.name and profile.get("serial") == bundle.serial
          and profile.get("mumu") == {"index": machine["index"], "created": machine["created"]}
          and profile.get("hashes", {}).get("guest_egl") == mumu_angle.GUEST_SHA
          and profile.get("driver_revision") == manifest.get("observer", {}).get("revision"),
          "MuMu 美服绑定或组件已变化，请在实例管理核对无渲染组件，并重新保存设备连接。")
    return True


def validate_daily(bundle: Bundle, data: dict):
    """Validate the transport and command identity. ALAS owns all task settings."""
    check(bundle.backend != "unbound", "请在 ALAS 设置中选择模拟器，配置可先编辑。")
    runtime, _ = read_json(bundle.runtime_path, "运行时配置")
    check(
        ((bundle.backend == "redroid" and runtime.get("container_engine") == (
            "linux-docker" if sys.platform == "linux" else "wsl-docker"))
         or (bundle.backend == "external-adb" and (runtime.get("package") == "com.bilibili.azurlane"
              or _mumu_en(bundle, runtime))
             and runtime.get("launch_game") is True and runtime.get("allow_game_restart") is True
             and runtime.get("unity_command_line") == "-force-gfx-st"))
        and runtime.get("unity_command_line", "-force-gfx-st") == "-force-gfx-st",
        "请检查 Redroid 或本机 ADB 实例及 Unity 无渲染启动参数。",
    )
    schema = Schema.load(bundle.root)
    for name, panel in data.items():
        if not isinstance(panel, dict) or "Scheduler" not in panel:
            continue
        schedule = panel["Scheduler"]
        if schedule.get("Enable") is True:
            command = schema.args.get(name, {}).get("Scheduler", {}).get("Command", {}).get("value", name)
            check(isinstance(command, str) and schedule.get("Command") == command,
                  f"{name} 与安装的原生命令不一致，请检查配置")


def save_config(bundle: Bundle, data: dict):
    """Atomically replace only the profile opened for editing; retain all other native values."""
    temp = None
    try:
        with NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=bundle.config_path.parent,
            prefix=".alas-tui-",
            suffix=".tmp",
            delete=False,
        ) as file:
            temp = Path(file.name)
            json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.flush()
            os.fsync(file.fileno())
        def verify():
            check(Bundle.load(bundle.directory)[0] == bundle, "保存前配置已变化，请重新打开")

        replace_settings(temp, bundle.config_path, verify=verify)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def request_stop(bundle: Bundle, session: Session, runner: Path):
    # -RequestStop re-reads operator-current.json. Pin the reviewed session instead,
    # so a new run can never receive the previous run's stop request.
    check(
        session.managed_output(bundle)
        and session.config == bundle.name
        and Session.read(bundle) == session
        and session.matches_process(bundle, runner),
        "运行身份已变化，未发送停止请求",
    )
    with session.stop_file.open("xb"):
        pass


def launch_plan(bundle: Bundle, repo: Path, output: Path) -> dict:
    if sys.platform == "linux" or (sys.platform == "win32" and bundle.backend == "external-adb"
                                    and (repo / "runtime/components.json").is_file()):
        from .linux_plan import linux_plan
        return linux_plan(bundle, repo, output)
    launcher = repo / "scripts/windows/run-alas-local-scheduler.ps1"
    shell = shutil.which("pwsh.exe")
    check(shell and launcher.is_file(), "未找到 PowerShell 7 或托管启动脚本")
    # With CREATE_NO_WINDOW pwsh can inherit a legacy ANSI codepage. Force UTF-8
    # in the child. Pass paths as data, including spaces and non-ASCII names.
    command = (
        "$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); "
        "& $env:TUI_LAUNCHER -BundleDirectory $env:TUI_BUNDLE -Continuous -Plan -Output $env:TUI_OUTPUT"
    )
    result = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-Command", command],
        env=dict(
            os.environ, TUI_LAUNCHER=str(launcher), TUI_BUNDLE=str(bundle.directory), TUI_OUTPUT=str(output)
        ),
        capture_output=True,
        timeout=20,
        creationflags=subprocess.CREATE_NO_WINDOW,
        cwd=repo,
        check=False,
    )
    check(result.returncode == 0, "原生启动计划生成失败，请先检查 ALAS.cmd plan")
    plan = json.loads(result.stdout.decode("utf-8-sig"))
    args = plan["arguments"]
    check("--opsi-limits" not in args and "--budget" not in args and "--campaign-run-limit" not in args,
          "启动器仍在使用验证参数，请更新运行脚本")
    check(
        plan["managed"] is True
        and plan["executes_game"] is False
        and local_path(plan["output"], "收据") == output
        and local_path(plan["config_path"], "配置") == bundle.config_path
        and local_path(args[0], "原生运行器") == repo / "scripts/python/run_alas_configured_scheduler_live.py"
        and "--continuous" in args
        and args.count("--restart-before-loop") == 1
        and args.index("--restart-before-loop") + 1 < len(args)
        and args[args.index("--restart-before-loop") + 1] == "if-missing",
        "启动计划与当前运行包不匹配",
    )
    for flag, value in (
        ("--runtime-config", bundle.runtime_path),
        ("--output", output),
        ("--stop-file", Path(str(output) + ".stop")),
        ("--alas-root", bundle.root),
        ("--persistent-config", bundle.name),
    ):
        check(args.count(flag) == 1, f"原生计划缺少或重复 {flag}")
        actual = args[args.index(flag) + 1]
        check((Path(actual) if isinstance(value, Path) else actual) == value, f"原生计划的 {flag} 不匹配")
    if bundle.stop_local:
        check(args.count("--stop-at") == 1 and args[args.index("--stop-at") + 1] == plan["stop_at"],
              "原生计划截止时间不匹配")
        deadline = datetime.fromisoformat(plan["stop_at"])
        check(
            deadline.tzinfo
            and deadline.astimezone().strftime("%H:%M") == bundle.stop_local
            and deadline.astimezone().date() == datetime.now().date()
            and deadline.timestamp() > datetime.now().timestamp(),
            "已过今日截止时间或截止时间不匹配",
        )
    else:
        check("--stop-at" not in args, "运行计划新增了未配置的截止时间")
    check(args.count("--native-task-settings") == 1,
          "启动器与运行包版本不匹配，请更新运行脚本")
    return plan


def new_output(bundle: Bundle):
    return bundle.directory / f"operator-tui-{uuid4().hex}.json"


def spawn(plan: dict, repo: Path, *, resume=None):
    """Run exactly the native -Plan command outside Textual's terminal and environment."""
    executable = local_path(plan["executable"], "托管 Python")
    check(executable.is_file() and executable.name.lower() in (("python", "python3", "python3.11") if sys.platform == "linux" else ("python.exe",)), "找不到托管 Python")
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    from ..idle_recovery import ENV, LAUNCH_ENV
    env.pop(ENV, None)
    env[LAUNCH_ENV] = uuid4().hex
    if resume is not None:
        env[ENV] = resume
    for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "TEXTUAL"):
        env.pop(key, None)
    if plan.get("adb_directory"):
        env["PATH"] = plan["adb_directory"] + os.pathsep + env.get("PATH", "")
    child = subprocess.Popen(
        [str(executable), *plan["arguments"]],
        cwd=repo,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=os.name != "nt",
        creationflags=(subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0,
    )
    child.alas_launch_id = env[LAUNCH_ENV]
    if sys.platform == "linux":
        # Once the receipt identifies the process the UI drops its pending handle.
        # Reap it even when all browsers have gone away.
        from threading import Thread
        Thread(target=child.wait, daemon=True, name="alas-reap").start()
    return child
