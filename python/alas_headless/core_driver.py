"""Adapter for existing ALAS managed bundles. Nothing here selects, rewrites or runs a task."""

from __future__ import annotations

import ast
import re
import time
from datetime import datetime
from pathlib import Path, PurePosixPath
from subprocess import SubprocessError

import psutil
from autoscript_core.agent.model import Observation, StartRefused, require
from autoscript_core.agent.state import lease

from .console import control
from .console.files import Bundle, ConsoleError, check, read_json
from .console.receipts import Session, observe
from .console.service import READ_ERRORS, ROOT, ManagedInstance, diagnostic
from .runtime_backends import WslRedroidBackend, backend_from_config
from .runtime_command import RuntimeCommandExecutor, RuntimeExecutionPolicy

BRIDGE = ROOT / "scripts/python/run_alas_agent_live.py"


def check_capabilities(runner: Path, root: Path):
    # Inspect only the two extension points. Don't import a game or invoke
    # its device initialization as part of preflight.
    try:
        module = ast.parse(runner.read_text(encoding="utf-8-sig"))
        game = ast.parse((root / "alas.py").read_text(encoding="utf-8-sig"))
    except (OSError, SyntaxError, UnicodeError):
        raise ConsoleError("未能读取原生调度器或 alas.py，请核对运行目录和 --repo") from None
    hooks = {n.name for n in module.body if isinstance(n, ast.FunctionDef)}
    required = {
        "main",
        "project_backend",
        "prepare_run_config",
        "run_native_loop",
        "write_scheduler_receipt",
        "config_path",
    }
    check(required <= hooks, "原生调度器缺少所需的托管入口，请核对 --repo")
    methods = {
        n.name
        for cls in game.body
        if isinstance(cls, ast.ClassDef) and cls.name == "AzurLaneAutoScript"
        for n in cls.body
        if isinstance(n, ast.FunctionDef)
    }
    check({"wait_until", "run", "loop"} <= methods, "ALAS 缺少原生等待或任务边界，请核对版本")


def runtime_identity(bundle):
    raw, revision = read_json(bundle.runtime_path, "运行时配置")
    check(revision == bundle.revision[64:128], "运行时配置已变化")
    backend = backend_from_config(raw, RuntimeCommandExecutor(RuntimeExecutionPolicy(False, False)))
    check(isinstance(backend, WslRedroidBackend), "Core 托管需要 Windows/WSL 或 Linux 的托管 Redroid")
    config = backend.config
    check(
        config.stop_container_on_cleanup and config.unity_command_line == "-force-gfx-st",
        "实例须保留 Unity 启动参数和退出时关闭容器的设置",
    )
    check(
        config.container_id == ("alas-redroid-linux-" if raw.get("container_engine") == "linux-docker"
                                else "alas-redroid-wsl-") + config.project_instance
        and PurePosixPath(config.userdata_path).name == config.project_instance + "-data",
        "容器和 userdata 与项目实例不一致",
    )
    check(
        re.fullmatch(r"127\.0\.0\.1:[1-9]\d{0,4}", bundle.serial)
        and int(bundle.serial.split(":")[1]) <= 65535,
        "须配置本机 ADB 端口",
    )
    return config


def output_path(bundle, token):
    require(isinstance(token, str) and re.fullmatch("[0-9a-f]{32}", token), "无效的启动标识")
    return bundle.directory / f"operator-agent-{token}.json"


def adjacent(output, suffix):
    path = Path(str(output) + suffix)
    check(path.resolve() == path, "运行记录路径发生重定向")
    return path


class AlasDriver:
    def __init__(self, label, directory, *, repo=ROOT):
        self.instance = ManagedInstance(label, directory, control_enabled=True, repo=repo, live_owner=self._live)
        self.bundle, _ = Bundle.load(self.instance.directory)
        b = self.bundle
        c = self.runtime = runtime_identity(b)
        self.resources = (
            "directory:" + str(b.directory).casefold(),
            "directory:" + str(b.root).casefold(),
            "config:" + str(b.config_path).casefold(),
            "session:" + str(b.session_path).casefold(),
            "adb:" + b.serial,
            "project:" + c.distro.casefold() + "/" + c.project_instance,
            "container:" + c.distro.casefold() + "/" + c.container_id,
            "userdata:" + c.distro.casefold() + "/" + str(PurePosixPath(c.userdata_path)),
        )
        self._process = None
        self.binding = (b.revision[:128], str(self.instance.repo).casefold())
        self._cached_revision = None

    def own(self):
        return lease(self.bundle.directory / ".agent-owner")

    def check_binding(self, bundle):
        check(
            bundle.revision[:128] == self.bundle.revision[:128]
            and bundle.config_path == self.bundle.config_path
            and bundle.runtime_path == self.bundle.runtime_path,
            "运行包绑定已改变，请重新核对",
        )

    def _current(self):
        bundle, data = Bundle.load(self.bundle.directory)
        self.check_binding(bundle)
        return bundle, data

    def revision(self):
        # Sleeping profiles can vastly outnumber slots. Don't parse every
        # ALAS document twice per second. A launch always reads fresh inputs.
        b = self.bundle
        files = b.directory / "manifest.json", b.runtime_path, b.config_path
        stamp = tuple((s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns) for s in map(Path.stat, files))
        now = time.monotonic()
        if self._cached_revision:
            prior, checked, digest = self._cached_revision
            if prior == stamp and now - checked < 30:
                return digest
        digest = self._current()[0].revision[128:]
        self._cached_revision = stamp, now, digest
        return digest

    def cutoff(self, now):
        if not self.bundle.stop_local:
            return None
        hour, minute = map(int, self.bundle.stop_local.split(":"))
        return (
            datetime.fromtimestamp(now).replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp()
        )

    def plan(self, token):
        bundle, data = self._current()
        check(control.eligible(bundle), "当前执行器需要 Windows/WSL 或 Linux 托管 Redroid")
        control.validate_daily(bundle, data)
        check_capabilities(self.instance.runner, bundle.root)
        view = self.instance.snapshot()
        check(
            view.bundle == bundle and view.can_start,
            view.warning or "运行包暂时不可启动，请检查原生收据",
        )
        output = output_path(bundle, token)
        for suffix in ("", ".stop", ".yield", ".agent.json"):
            check(not adjacent(output, suffix).exists(), "本次启动收据路径已使用")
        plan = control.launch_plan(bundle, self.instance.repo, output)
        check(BRIDGE.is_file(), "缺少托管会话入口")
        return view, plan

    def start(self, token):
        try:
            view, plan = self.plan(token)
            with control.native_owner(view.bundle, host_owned=True):
                self.instance._fresh(view, "can_start")
            argv = plan["arguments"]
            plan["arguments"] = [
                str(BRIDGE),
                "--agent-runner",
                argv[0],
                "--agent-revision",
                view.bundle.revision,
                *argv[1:],
            ]
        except (*READ_ERRORS, SubprocessError, psutil.Error) as exc:
            raise StartRefused(diagnostic(exc)) from None
        try:
            self._cached_revision = None
            self._process = control.spawn(plan, self.instance.repo)
        except ConsoleError as exc:
            raise StartRefused(diagnostic(exc)) from None

    def _session(self, token):
        output = output_path(self.bundle, token)
        session = Session.read(self.bundle)
        if not session or session.output != output:
            return None
        check(
            session.config == self.bundle.name and session.managed_output(self.bundle),
            "会话身份不匹配",
        )
        # Windows venv's python.exe can be a redirector. The native receipt is
        # written by its direct child. Both still have to exit before reuse.
        if self._process is not None and self._process.pid != session.pid and psutil.pid_exists(session.pid):
            check(
                psutil.Process(session.pid).ppid() == self._process.pid,
                "运行进程已变化",
            )
        return session

    def _live(self, session):
        if not session.matches_process(self.bundle, BRIDGE):
            return False
        args = psutil.Process(session.pid).cmdline()
        return (
            len(args) > 5
            and Path(args[3]).resolve() == self.instance.runner
            and args[4] == "--agent-revision"
            and args[5][:128] == self.bundle.revision[:128]
        )

    def request_yield(self, token, reason):
        session = self._session(token)
        if not session:
            return  # A starting worker has not published operator-current yet. Retry on next poll.
        marker = adjacent(session.output, ".yield")
        if marker.is_file():
            return
        check(
            self._live(session) and Session.read(self.bundle) == session,
            "会话已变化，未发出让位请求",
        )
        with marker.open("xb"):
            pass

    def prove_stopped(self, token):
        """Explicit crash recovery only. Don't start or stop anything to obtain evidence."""
        try:
            bundle, _ = self._current()
            check(control.eligible(bundle), "当前主机不支持核验")
            with control.native_owner(bundle, host_owned=True):
                prior = Session.read(bundle)
                if prior:
                    if prior.output != output_path(bundle, token):
                        check(
                            observe(bundle)[1].state in {"idle", "stopped"},
                            "另一个会话可能仍在执行",
                        )
                    elif psutil.pid_exists(prior.pid):
                        return False
                if self._process is not None and self._process.poll() is None:
                    return False
                raw, revision = read_json(bundle.runtime_path, "运行时配置")
                check(revision == bundle.revision[64:128], "运行时配置已变化")
                backend = backend_from_config(
                    raw, RuntimeCommandExecutor(RuntimeExecutionPolicy(True, False))
                )
                check(
                    isinstance(backend, WslRedroidBackend) and backend.config == self.runtime,
                    "设备绑定不符",
                )
                result = backend.existing_project()
                control.check_other_runners(bundle)
                return (
                    result.get("initially_running") is False
                    and result.get("image_manifest_digest") == self.runtime.image_manifest_digest
                    and self._current()[0] == bundle
                    and Session.read(bundle) == prior
                )
        except (OSError, ValueError, RuntimeError, psutil.Error):
            return False

    def observe(self, token):
        session = self._session(token)
        code = self._process.poll() if self._process is not None else None
        if not session:
            if code is not None:
                return Observation("unknown", detail="子进程提前退出，未取得本轮收据")
            return Observation("starting", detail="等待本轮原生收据")
        sidecar, _ = read_json(adjacent(session.output, ".agent.json"), "托管会话状态", limit=16384)
        check(
            sidecar.get("schema") == "alas-headless.agent-worker/v1"
            and sidecar.get("output") == session.output.name
            and sidecar.get("pid") == session.pid,
            "托管会话状态不属于本轮会话",
        )
        phase = sidecar["phase"]
        if phase == "finished":
            if psutil.pid_exists(session.pid) or (self._process is not None and code is None):
                return Observation("draining", detail="等待子进程退出")
            return self._terminal(session, sidecar, code)
        if code is not None or not self._live(session):
            return Observation("unknown", detail="进程身份或清理结果未确认")
        if session.stop_file.is_file() or adjacent(session.output, ".yield").is_file():
            return Observation("draining")
        check(phase in ("starting", "busy", "idle", "draining"), "未知的子进程阶段")
        return Observation(phase, sidecar["next_run"] if phase == "idle" else None, sidecar["revision"])

    def _terminal(self, session, sidecar, code):
        current, report = observe(self.bundle)
        check(
            current == session and report.state in ("stopped", "failed"),
            "原生终态与队列记录不一致",
        )
        receipt, _ = read_json(session.output, "调度收据", limit=96 << 20)
        project = receipt["project"]
        check(
            sidecar["released"] is True
            and type(sidecar["code"]) is int
            and type(sidecar["yielded"]) is bool
            and report.cleanup is True
            and project.get("owned") is True
            and project.get("initially_running") is False
            and project.get("container_id") == self.runtime.container_id
            and project.get("serial") == self.runtime.serial
            and project.get("image_manifest_digest") == self.runtime.image_manifest_digest
            and not receipt.get("project_cleanup_error")
            and Session.read(self.bundle) == session,
            "未确认本轮独占的容器已释放",
        )
        self._process = None
        # An interrupted Restart exits 1 to avoid counting an unplayed task as a
        # success. Do not requeue a manual login or a deliberate stop as a failure.
        if (report.state == "stopped" and report.passed is False
                and report.startup_interrupted in ("agreement", "login", "stop")
                and sidecar["code"] == 1 and code in (None, 1) and not sidecar["yielded"]):
            return Observation("stopped", detail=report.detail)
        if report.state != "stopped" or sidecar.get("code") != 0 or code not in (None, 0):
            return Observation("failed", detail="原生任务未成功，容器已释放，请检查收据")
        if (
            sidecar["yielded"] is not True
            or session.stop_file.is_file()
            or receipt.get("cooperative_stop_request", {}).get("reason")
        ):
            # A manual native stop must never be undone by automatic wake-up.
            return Observation("stopped", detail="原生入口已停止")
        return Observation("released", sidecar["next_run"], sidecar["revision"])
