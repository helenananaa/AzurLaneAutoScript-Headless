"""Run Chromium against isolated in-memory instances on an OS-assigned loopback port."""

import os
from contextlib import ExitStack
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn

WEB = Path(__file__).resolve().parents[1]
ROOT = WEB.parent
sys.path.insert(0, str(ROOT / "python"))

from alas_headless.console.demo import DemoInstance
from alas_headless.console.hub import ConsoleHub
from alas_headless.webui.server import create_app


def main():
    with (
        ExitStack() as stack,
        socket.socket() as sock,
        tempfile.TemporaryDirectory(prefix="web-") as temp,
    ):
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        hub = ConsoleHub(
            [DemoInstance("日用", running=True), DemoInstance("验证", running=False)],
            demo=True,
        )
        workspace = None
        native = "--native" in sys.argv
        if native:
            from native_fixture import fixture
            sys.argv.remove("--native")
            hub = fixture(Path(temp).resolve())
        replay = "--replay" in sys.argv
        if replay:
            from replay_fixture import ReplayInstance
            sys.argv.remove("--replay")
            hub = ConsoleHub([ReplayInstance(Path(temp).resolve()), DemoInstance("空白实例", running=False)], demo=True)
        paired = "--paired" in sys.argv
        if paired:
            sys.argv.remove("--paired")
        if paired or "--setup" in sys.argv:
            from setup_fixture import fixture
            if not paired:
                sys.argv.remove("--setup")
            workspace = fixture(Path(temp).resolve(), stack)
            hub = workspace.hub
        app = create_app(hub, port, workspace=workspace)
        if paired:
            from setup_fixture import attach_peer
            attach_peer(app, workspace, stack)
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                host="127.0.0.1",
                port=port,
                ws="websockets-sansio",
                access_log=False,
                log_level="warning",
                proxy_headers=False,
            )
        )
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                if not worker.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("Demo server did not start")
                time.sleep(0.03)
            env = dict(
                os.environ,
                ALAS_TEST_PORT=str(port),
                ALAS_TEST_PAIRED="1" if paired else "",
                ALAS_TEST_SETUP="1" if workspace else "",
                ALAS_TEST_REPLAY="1" if replay else "",
                ALAS_TEST_NATIVE="1" if native else "",
                ALAS_TEST_PYTHON=sys.executable,
                ALAS_RESULTS=str(Path(temp) / "results"),
                PYTHONPATH=str(ROOT / "python"),
                PYTHONIOENCODING="utf-8",
            )
            return subprocess.run(
                [
                    "node",
                    "node_modules/@playwright/test/cli.js",
                    "test",
                    *sys.argv[1:],
                ],
                check=False,
                cwd=WEB,
                env=env,
            ).returncode
        finally:
            server.should_exit = True
            worker.join(8)
            if worker.is_alive():
                raise RuntimeError("The isolated web server did not stop")


if __name__ == "__main__":
    raise SystemExit(main())
