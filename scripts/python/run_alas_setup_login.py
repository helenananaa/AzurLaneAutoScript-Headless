"""Run only ALAS LoginHandler for an explicitly selected foreground instance. No scheduler."""
from __future__ import annotations

import os
import sys
import threading
from contextlib import ExitStack
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class CancelLogin(Exception):
    pass


def main(directory):
    sys.path.insert(0, str(ROOT / "python"))
    from alas_headless.adapter.flows.login import require_cn_login_server
    from alas_headless.config_sync import sync_native_config
    from alas_headless.console.files import Bundle, read_json
    from alas_headless.instances.device import backend_for, check_ready_for_launch
    from alas_headless.runtime import bind_semantic_session, reset_semantic_session

    bundle, config = Bundle.load(directory)
    runtime = read_json(bundle.runtime_path, "设备配置")[0]
    manifest = read_json(bundle.directory / "manifest.json", "运行包")[0]
    backend = backend_for(runtime)
    backend.local_profile = manifest
    check_ready_for_launch(backend, manifest)
    # A closed pipe also cancels on WebUI service exit.
    stopped = threading.Event()
    def watch():
        try:
            os.read(0, 1)
        finally:
            stopped.set()
    threading.Thread(target=watch, daemon=True).start()
    os.environ.update(ALAS_SEMANTIC_MODE="1", ALAS_SEMANTIC_ADB=backend.adb,
                      ALAS_SEMANTIC_ADB_SERVER_PORT=str(backend.adb_server_port),
                      ANDROID_ADB_SERVER_PORT=str(backend.adb_server_port),
                      ALAS_SEMANTIC_DRIVER_REVISION=manifest["observer"]["revision"])
    sys.path.insert(1, str(bundle.root))
    os.chdir(bundle.root)
    if backend.package == "com.YoStarEN.AzurLane":
        from module.config import server
        server.set_server(backend.package)
    from alas import AzurLaneAutoScript
    from module.config.config import AzurLaneConfig
    from module.handler.login import LoginHandler

    with ExitStack() as stack:
        if backend.package == "com.YoStarEN.AzurLane":
            from alas_headless.adapter.en_restart import EnRestart
            profile_path = (bundle.directory / manifest["scheduler_en_restart_profile"]).resolve()
            if profile_path.parent != bundle.directory:
                raise ValueError("EN Restart configuration path mismatch")
            profile = read_json(profile_path, "EN Restart")[0]
            if profile["config"] != bundle.name:
                raise ValueError("EN Restart configuration mismatch")
            owner = EnRestart.from_config(profile, backend, config, manifest["observer"]["revision"],
                                          native_schedule=True)
            stack.enter_context(owner.bind())
        elif server := manifest.get("scheduler_cn_login_server"):
            stack.enter_context(require_cn_login_server(server))
        stack.enter_context(sync_native_config(AzurLaneConfig, bundle.name, bundle.config_path))
        app = AzurLaneAutoScript(bundle.name)
        app.config.override(Emulator_ScreenshotMethod="ADB", Emulator_ControlMethod="ADB")
        session = app.device.semantic_adapter
        stack.callback(session.close)
        stack.callback(reset_semantic_session, bind_semantic_session(session))
        session.open()
        refresh = app.device.screenshot

        def next_frame(*args, **kwargs):
            if stopped.is_set():
                raise CancelLogin()
            return refresh(*args, **kwargs)

        app.device.screenshot = next_frame
        if stopped.is_set():
            raise CancelLogin()
        LoginHandler(app.config, device=app.device).handle_app_login()
        return 0 if session.open().oracle.main_page_visible() else 3


if __name__ == "__main__":
    try:
        status = main(Path(sys.argv[1]))
    except CancelLogin:
        status = 2
    except (Exception, SystemExit):
        # The parent only receives a small status code. Native diagnostics stay on this machine.
        status = 3
    raise SystemExit(status)
