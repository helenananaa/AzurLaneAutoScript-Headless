"""Child-only bridge to an unmodified ALAS managed scheduler.

The executable, native script and all native arguments come from the validated
PowerShell plan. Keep this module stdlib-only so --repo selects that repository's
own runtime, patches, semantic adapters and policy, never the UI checkout's.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import re
import sys
from datetime import datetime
from pathlib import Path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class IdleStop:
    """Consult the queue only inside the native wait. Combat sees the original event."""

    def __init__(self, native, marker):
        self.native = native
        self.marker = marker
        self.yielded = False

    def is_set(self):
        if not self.native.is_set() and self.marker.is_file():
            self.yielded = True
            self.native.set()
        return self.native.is_set()

    def __getattr__(self, name):
        return getattr(self.native, name)


class Bridge:
    def __init__(self, runner, output, config):
        self.runner = runner
        self.output = output
        self.config = config
        self.marker = Path(str(output) + ".yield")
        self.sidecar = Path(str(output) + ".agent.json")
        self.wake = None
        self.revision = ""
        self.yielded = False
        self.probe = None

    def publish(self, phase, **extra):
        self.runner.write_scheduler_receipt(
            self.sidecar,
            {
                "schema": "alas-headless.agent-worker/v1",
                "pid": os.getpid(),
                "output": self.output.name,
                "phase": phase,
                "next_run": self.wake,
                "revision": self.revision,
                "yielded": self.yielded,
                **extra,
            },
        )

    def attach(self, backend):
        """Keep the project manager in charge. Never adopt an already-running container."""
        self.probe = backend.existing_project

        def existing():
            project = self.probe()
            if project.get("initially_running") is not False:
                raise RuntimeError("agent refused a project already in use")
            return project

        if backend.config.stop_container_on_cleanup is not True:
            raise RuntimeError("agent requires verified project cleanup")
        backend.existing_project = existing
        return backend

    def native_loop(self, original, app, *args, **kwargs):
        wait, run, event = app.wait_until, app.run, app.stop_event
        active = False

        def checkpoint():
            if not active and self.marker.is_file():
                # ALAS has returned from the preceding task. Do not start another.
                self.yielded = True
                event.set()
                raise SystemExit(0)

        def invoke(*values, **options):
            nonlocal active
            checkpoint()
            prior = active
            active = True
            try:
                return run(*values, **options)
            finally:
                active = prior

        def idle(future):
            # ALAS also calls wait_until(now) to retry unavailable tasks. It isn't a sleep hint.
            # Compare at ALAS' datetime precision. On Windows the float conversion
            # can put datetime.now().timestamp() a ULP *after* a later time.time().
            if active or not isinstance(future, datetime) or future <= datetime.now(future.tzinfo):
                checkpoint()
                return wait(future)
            self.wake, self.revision = future.timestamp(), digest(self.config)
            self.publish("idle")
            gate = IdleStop(event, self.marker)
            app.stop_event = gate
            try:
                return wait(future)
            except SystemExit as exc:
                self.yielded = gate.yielded and exc.code in (None, 0)
                raise
            finally:
                app.stop_event = event
                if not self.yielded or digest(self.config) != self.revision:
                    self.wake, self.revision = None, ""
                self.publish("draining" if self.yielded else "busy")

        app.wait_until, app.run = idle, invoke
        self.publish("busy")
        try:
            return original(app, *args, **kwargs)
        finally:
            app.wait_until, app.run, app.stop_event = wait, run, event

    def execute(self, runtime, revision):
        runner = self.runner
        get_backend, loop, prepare = (
            runner.project_backend,
            runner.run_native_loop,
            runner.prepare_run_config,
        )
        manifest = self.output.parent / "manifest.json"

        def verify():
            if digest(manifest) + digest(runtime) + digest(self.config) != revision:
                raise RuntimeError("managed inputs changed after operator validation")

        def project(path):
            if path != runtime:
                raise RuntimeError("runtime identity changed")
            return self.attach(get_backend(path))

        def under_owner(*values, **options):
            # Native scheduler_owner is held at this point.
            verify()
            return prepare(*values, **options)

        verify()
        runner.project_backend = project
        runner.prepare_run_config = under_owner
        runner.run_native_loop = lambda *a, **kw: self.native_loop(loop, *a, **kw)
        self.publish("starting")
        try:
            code = runner.main()
            # A successful return or cleanup_completed alone doesn't prove capacity was released.
            released = self.probe is not None and self.probe().get("initially_running") is False
            self.publish("finished", released=released, code=code)
            return code
        finally:
            (
                runner.project_backend,
                runner.run_native_loop,
                runner.prepare_run_config,
            ) = get_backend, loop, prepare


def main():
    if len(sys.argv) < 6 or sys.argv[1] != "--agent-runner" or sys.argv[3] != "--agent-revision":
        raise ValueError("agent requires a reviewed native launch plan")
    native, revision = Path(sys.argv[2]).resolve(strict=True), sys.argv[4]
    if native.name != "run_alas_configured_scheduler_live.py" or not re.fullmatch("[0-9a-f]{192}", revision):
        raise ValueError("invalid agent runner")
    sys.argv[:] = [str(native), *sys.argv[5:]]

    def arg(flag):
        if sys.argv.count(flag) != 1:
            raise ValueError("invalid native arguments")
        return sys.argv[sys.argv.index(flag) + 1]

    output = Path(arg("--output")).resolve()
    if not re.fullmatch(r"operator-agent-[0-9a-f]{32}\.json", output.name):
        raise ValueError("invalid agent output")
    sys.path.insert(0, str(native.parent))
    spec = importlib.util.spec_from_file_location("run_alas_configured_scheduler_live", native)
    runner = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = runner
    spec.loader.exec_module(runner)
    config = runner.config_path(Path(arg("--alas-root")), arg("--persistent-config"))
    return Bridge(runner, output, config).execute(Path(arg("--runtime-config")).resolve(), revision)


if __name__ == "__main__":
    raise SystemExit(main())
