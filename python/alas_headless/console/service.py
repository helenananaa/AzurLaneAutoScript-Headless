"""Shared, per-bundle interface for the terminal and WebUI."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from subprocess import SubprocessError
from threading import RLock

from ..config_sync import profile_lock
from . import control, supervisor
from .files import Bundle, ConsoleError, check
from .logs import LogTail
from .receipts import Report, Session, observe
from .settings import Document, Schema

ROOT = Path(__file__).resolve().parents[3]
READ_ERRORS = (
    OSError,
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    AttributeError,
    OverflowError,
    RuntimeError,
)
IDLE = {"idle", "stopped"}


@dataclass(frozen=True)
class Snapshot:
    label: str
    report: Report
    tasks: list[dict] = field(default_factory=list)
    bundle: Bundle | None = None
    session: Session | None = None
    can_edit: bool = False
    can_start: bool = False
    can_stop: bool = False
    warning: str = ""
    control_context: object | None = field(default=None, repr=False)

    def limits(self):
        return self.bundle.limits if self.bundle else {}

    def public(self):
        return {
            "name": self.label,
            "backend": self.bundle.backend if self.bundle else None,
            "config": self.bundle.name if self.bundle else None,
            "stop_local": self.bundle.stop_local if self.bundle else None,
            "limits": self.limits(),
            "report": asdict(self.report),
            "tasks": self.tasks,
            "can_edit": self.can_edit,
            "can_start": self.can_start,
            "can_stop": self.can_stop,
            "warning": self.warning,
            "hosted": self.control_context is not None,
            "native_settings": isinstance(self.bundle, Bundle) and not self.bundle.budgets,
        }

    def check_same(self, previous: Snapshot):
        check(
            previous.bundle and self.bundle == previous.bundle and self.session == previous.session,
            "配置或运行实例已变化，请刷新后重试",
        )


def diagnostic(exc: Exception) -> str:
    if isinstance(exc, ConsoleError):
        return str(exc)
    if isinstance(exc, ValueError):
        try:
            from autoscript_core import AgentError
        except ModuleNotFoundError:
            pass  # A read-only console may have no device library installed.
        else:
            if isinstance(exc, AgentError):
                return str(exc)
    if isinstance(exc, SubprocessError):
        return "启动器超时或运行失败，请检查托管入口"
    if isinstance(exc, OSError):
        return "无法访问运行文件，请检查路径和权限"
    return "配置或收据格式不兼容，请核对运行包"


class ManagedInstance:
    def __init__(self, label: str, directory: Path, *, control_enabled=False, repo: Path = ROOT, live_owner=None):
        self.label = label
        self.directory = directory.resolve()
        self.repo = repo.resolve()
        self.control_enabled = control_enabled
        self.live_owner = live_owner
        self.runner = self.repo / "scripts/python/run_alas_configured_scheduler_live.py"
        self._lock = RLock()
        self._pending = None
        self._watch = None
        self.resume_guard = ManagedInstance._resume
        self._logs = LogTail()
        self._log_profile = None

    def snapshot(self) -> Snapshot:
        with self._lock:
            try:
                return self._snapshot()
            except READ_ERRORS as exc:
                return Snapshot(self.label, Report("error", diagnostic(exc)))

    def _activity(self, bundle):
        try:
            session, report = observe(bundle)
        except READ_ERRORS as exc:
            session, report = None, Report("unknown", diagnostic(exc))
        pending = self._pending
        if pending:
            output, process = pending
            if session and session.output == output:
                if self._pending is pending:
                    self._pending = None
            elif process.poll() is not None:
                if (report.interrupted_idle and self._watch and self._watch.process is process
                        and self._watch.restarts):
                    # The replacement declined before publishing a session.
                    # Keep explicit launch available against the prior receipt.
                    report = replace(report, detail="自动接续未能启动，已保留原运行记录，可重新核查后启动")
                    if self._pending is pending:
                        self._pending = None
                else:
                    report = Report("error", "启动进程已退出，未收到新收据，请核查原生启动条件")
            else:
                report = Report("starting", "启动请求已发出 · 等待新收据")
        watch = self._watch
        if watch and watch.owns(session) and report.interrupted_idle:
            if watch.pending and not watch.cancelled.is_set():
                report = replace(report, state="running", recovery_pending=True,
                                 detail="等待时调度进程意外退出，准备自动接续。点击停止可取消。")
            elif watch.notice:
                report = replace(report, detail=watch.notice)
        return session, report

    def activity(self):
        """Read a background worker without building panels or calling start_check."""
        try:
            bundle, _ = Bundle.load(self.directory)
            return bundle, self._activity(bundle)[1]
        except READ_ERRORS as exc:
            return None, Report("error", diagnostic(exc))

    def _snapshot(self):
        bundle, data = Bundle.load(self.directory)
        schema = Schema.load(bundle.root)
        session, report = self._activity(bundle)
        tasks = schema.schedule(data, report.current_task, datetime.now())
        if report.state in ("running", "stopping") and report.isolated_tasks:
            for task in tasks:
                if task["name"] in report.isolated_tasks:
                    # A locked task stays enabled in the profile for the next run.
                    task["state"] = "disabled"
        enabled = self.control_enabled and control.eligible(bundle)
        released = report.state in IDLE or (report.state == "failed" and report.cleanup is True)
        can_stop = bool(
            enabled
            and report.state == "running"
            and session
            and session.managed_output(bundle)
            and (report.recovery_pending or session.matches_process(bundle, self.runner))
        )
        live_edit = bool(
            enabled and report.state == "running" and not report.recovery_pending and session and session.config_sync
            and session.managed_output(bundle)
            and (can_stop or (self.live_owner and self.live_owner(session)))
        )
        editable = enabled and (released or live_edit or report.interrupted_reboot) and not schema.warning
        warning = schema.warning
        can_start = False
        # Only the controller supervising this exact launch can resume it.
        # Old interrupted runs remain available for explicit launch.
        if report.recovery_pending:
            warning = report.detail
        elif enabled and not schema.warning and (released or report.interrupted_idle or report.interrupted_reboot):
            try:
                control.validate_daily(bundle, data)
                if getattr(self, "start_check", None):
                    self.start_check(bundle)
                check(self.runner.is_file(), "托管运行器未找到，请检查 --repo")
                check(not bundle.stop_local or bundle.stop_local > datetime.now().strftime("%H:%M"), "已过今日截止时间")
                can_start = True
            except READ_ERRORS as exc:
                warning = diagnostic(exc)
        elif self.control_enabled and not enabled:
            warning = "此后端仅支持查看"
        elif can_stop and not live_edit:
            warning = "当前进程不支持运行中保存，请使用新版持续调度器。"
        elif self.control_enabled and report.state == "running" and not live_edit:
            warning = "此运行不属于当前托管入口，仅可查看"
        return Snapshot(self.label, report, tasks, bundle, session, editable, can_start, can_stop, warning)

    def logs(self, view: Snapshot):
        with self._lock:
            if not view.bundle or view.report.state in ("foreign", "unknown", "error"):
                return []
            profile = view.bundle.root, view.bundle.name
            if profile != self._log_profile:
                self._logs = LogTail()
                self._log_profile = profile
            return self._logs.read(view.bundle)

    def document(self, view: Snapshot):
        with self._lock:
            bundle, data = Bundle.load(self.directory)
            check(view.bundle == bundle, "配置已变化，请刷新后重新打开")
            return Document(bundle, Schema.load(bundle.root), data, view.can_edit)

    def _fresh(self, view, action):
        check(self.control_enabled and view.bundle and control.eligible(view.bundle), "此实例为只读")
        current = self._snapshot()
        current.check_same(view)
        check(getattr(view, action) and getattr(current, action), current.warning or "当前状态不允许此操作")
        return current

    def save(self, view: Snapshot, changes: list[dict], *, host_owned=False):
        with self._lock:
            self._fresh(view, "can_edit")
            running = view.report.state == "running"
            # The live runner retains its device lease. Only the config file
            # changes hands, for the duration of a single read/modify/write.
            guard = (profile_lock(view.bundle.config_path) if running
                     else control.native_owner(view.bundle, host_owned=host_owned))
            with guard:
                doc = self.document(self._fresh(view, "can_edit"))
                doc.apply(changes)
                control.save_config(doc.bundle, doc.data)
        return "配置已保存，ALAS 将在下次读取时应用" if running else "配置已保存，下次启动生效"

    def start(self, view: Snapshot):
        with self._lock:
            self._launch(view)
        return "已提交启动请求，等待托管进程"

    def _launch(self, view, *, watch=None, proof=None, restarts=()):
        self._fresh(view, "can_start")
        output = control.new_output(view.bundle)
        bundle, data = Bundle.load(self.directory)
        check(bundle == view.bundle, "配置已变化，请刷新")
        control.validate_daily(bundle, data)
        plan = control.launch_plan(bundle, self.repo, output)
        with control.native_owner(bundle):
            self._fresh(view, "can_start")
            if watch:
                check(watch.proof(bundle) == proof, "自动接续条件已变化")
        # The original runner takes the same locks, checks the old session
        # and verifies the game independently before attempting any action.
        process = (control.spawn(plan, self.repo, resume=proof) if watch else control.spawn(plan, self.repo))
        self._pending = output, process
        supervisor.supervise(self, bundle, data, output, process, restarts)

    def _resume(self, watch, proof, restarts):
        with self._lock:
            check(self._watch is watch and watch.pending and not watch.cancelled.is_set(),
                  "自动接续已取消")
            watch.pending = False
            view = self._snapshot()
            check(view.report.interrupted_idle and watch.owns(view.session), "已切换运行实例")
            self._launch(view, watch=watch, proof=proof, restarts=restarts)

    def stop(self, view: Snapshot):
        with self._lock:
            current = self._fresh(view, "can_stop")
            watch = self._watch
            if watch and watch.owns(current.session):
                watch.cancelled.set()
                if current.report.recovery_pending:
                    watch.notice = "已取消自动接续，已保留上次运行记录"
                    return watch.notice
            control.request_stop(current.bundle, current.session, self.runner)
        return "已请求协作停止，等待原任务退出"
