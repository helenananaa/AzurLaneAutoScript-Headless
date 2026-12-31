"""Disposable receipt writer for test_idle_recovery. No device or task implementation."""
import os
from pathlib import Path
import sys
from threading import Event
import time
from types import SimpleNamespace as NS


def archived_failure(output, data):
    """One verified, input-free task error before the test worker waits at home."""
    from alas_headless.recovery_policy import SCHEMA, task_boundary
    from alas_headless.recovery_evidence import compact_task

    task = dict(selected_task="Hard", command="hard", terminal=True, started_at=time.time() - 10,
                runtime_bound=True, actions=[], native_taps=[], action_units={},
                fault_frame=dict(generation=5, same_identity=True, leased=True, truncated=False,
                                 units=0, dispatches=0, uncertain=False),
                native_error=dict(type="SemanticGateClosed"),
                task_outcome=dict(task="hard", outcome="recovery-deferred"),
                recovery_step=dict(isolate=True, action="defer", attempts=1, distinct=1, escalation="defer"),
                final_task_config=dict(Scheduler=data["Hard"]["Scheduler"]), padding="offline"*2048)
    task["return"] = None
    samples = [dict(generation=g, page="home", pages=["home"], scene=-72, identity=True, complete=True,
                    target="main/battle", actionable=True, blocked=False, dispatches=0, gaps=0)
               for g in (6, 7)]
    task["recovery"] = dict(schema=SCHEMA, task="Hard", command="hard", generation=5,
                            cause="SemanticGateClosed", classified=True, units=0, dispatches=0,
                            handle_errors=True, stopping=False, uncertain=False, pending=False,
                            boundary=task_boundary(task, "oracle"), samples=samples,
                            probe_failed=False, decision="defer-local")
    archived = compact_task(output, 1, task)
    assert "evidence" in archived
    return archived


def main():
    sys.path.insert(0, sys.argv[1])
    sys.path.insert(0, str(Path(sys.argv[1]).parent / "scripts/python"))
    from run_alas_configured_scheduler_live import write_scheduler_receipt
    import alas_headless.idle_recovery as idle
    from alas_headless.config_sync import PROTOCOL
    from alas_headless.console.files import Bundle

    output = Path(sys.argv[2])
    bundle, data = Bundle.load(output.parent)
    assert bundle.name == "profile" and bundle.root.name == "test ALAS"
    launch = os.environ.pop(idle.LAUNCH_ENV)
    token = os.environ.pop(idle.ENV, "")
    mode = sys.argv[3]
    policy = NS(suspended=set(), missing={}, transient=[], shared_failures=set(), restart_requests=[])
    if token:
        marker = idle.consume_request(token, bundle.directory, output, bundle.name, bundle.revision[-64:])
    stop = str(output) + ".stop"
    result = dict(schema="alas-headless.original-scheduler-live/v1", continuous=True, persistent_config=True,
                  native_task_settings=True, run_config=bundle.name, serial=bundle.serial, stop_file=stop,
                  terminal=False, passed=False, project=dict(serial=bundle.serial, owned=False,
                  boot_completed=True, package_manager_ready=True),
                  tasks=[{"selected_task": "Hard", "command": "goto_main", "terminal": True,
                          "started_at": time.time(), "return": True}])

    def save():
        write_scheduler_receipt(output, result)

    if not token and mode == "retry":
        result["tasks"].insert(0, archived_failure(output, data))
        policy.missing["Hard"] = 1
    if token and mode in ("resume", "retry"):
        result.update(terminal=True, passed=True, worker_recovery={"status": "verified"})
        idle.restore_retry_state(marker, policy, result["worker_recovery"], NS(warning=lambda *_: None))
        assert policy.missing == ({"Hard": 1} if mode == "retry" else {})
        result["project"]["cleanup_completed"] = True
    save()
    owner = dict(pid=os.getpid(), parent_pid=os.getppid(), launch_id=launch, output=str(output),
                 stop_file=stop, run_config=bundle.name, serial=bundle.serial, config_sync=PROTOCOL)
    write_scheduler_receipt(bundle.session_path, owner)
    if result["terminal"]:
        return
    app = NS(stop_event=Event(), failure_record={}, wait_until=lambda _: os._exit(17),
             config=NS(Error_HandleError=True, Optimization_WhenTaskQueueEmpty="goto_main"))
    session = NS(runtime_handle=NS(pid=100, fingerprint_sha256="2" * 64),
                 _frame_clock=NS(release_frame=lambda: None))
    idle._home = lambda *_: dict(generation=11, scene=-72)
    idle.install_idle_checkpoint(app, result, lambda: session, NS(), output, policy, save, NS())
    app.wait_until(None)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        Path(sys.argv[2]).with_suffix(".failure").write_text(traceback.format_exc(), encoding="utf8")
        raise
