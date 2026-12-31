"""Watch only a child of this controller, never adopt old sessions on startup."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import sys
from threading import Event, Thread
import time

from ..idle_recovery import eligible, resume_request
from ..recovery_policy import WINDOW
from .files import Bundle, check
from .receipts import Session

BACKOFF = (5, 30)


@dataclass
class Watch:
    output: Path
    process: object
    binding: str
    restarts: tuple = ()
    cancelled: Event = field(default_factory=Event)
    pending: bool = False
    notice: str = ""

    def owns(self, session):
        # A Windows venv launcher waits for a second python.exe. Require the
        # exact per-launch token even when the worker PID matches directly.
        return bool(session and session.output == self.output and session.launch_id
                    and session.launch_id == getattr(self.process, "alas_launch_id", None)
                    and (session.pid == self.process.pid
                         or (sys.platform == "win32" and session.parent_pid == self.process.pid)))

    def proof(self, bundle):
        session = Session.read(bundle)
        check(self.owns(session) and not self.cancelled.is_set()
              and self.binding == bundle.revision[:-64], "设备绑定或运行实例已更换")
        return resume_request(bundle, session)[0]

    def monitor(self, instance):
        try:
            status = self.process.wait()
            if not status or self.cancelled.is_set():
                return
            self.pending = True
            bundle, _ = Bundle.load(instance.directory)
            proof = self.proof(bundle)
            now = time.monotonic()
            recent = tuple(t for t in self.restarts if now - t < WINDOW)
            if len(recent) >= len(BACKOFF):
                self.notice = "30 分钟内已自动接续两次，已停止重启，请检查调度日志"
                return
            if self.cancelled.wait(BACKOFF[len(recent)]):
                return
            instance.resume_guard(instance, self, proof, recent + (time.monotonic(),))
        except Exception:
            # This thread never tries again on incomplete evidence, a busy lease
            # or a failed launch. Keep the original receipt untouched.
            if not self.cancelled.is_set():
                self.notice = "未能确认安全接续条件，已保留上次运行记录"
        finally:
            self.pending = False


def supervise(instance, bundle, data, output, process, restarts=()):
    old = instance._watch
    if old:
        old.cancelled.set()
    instance._watch = None
    try:
        if type(getattr(process, "pid", None)) is not int or not eligible(bundle, data):
            return
        watch = Watch(output, process, bundle.revision[:-64], restarts)
        instance._watch = watch
        Thread(target=watch.monitor, args=(instance,), name="alas-idle-recovery", daemon=True).start()
    except (OSError, RuntimeError, TypeError, ValueError, AttributeError):
        # The runner has already started and remains independently stoppable.
        instance._watch = None
