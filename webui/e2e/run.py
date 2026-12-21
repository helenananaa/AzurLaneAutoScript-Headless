"""Run Chromium against isolated in-memory instances on an OS-assigned loopback port."""

import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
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
        socket.socket() as sock,
        tempfile.TemporaryDirectory(prefix="web-") as temp,
        ExitStack() as stack,
    ):
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        queued = "--queue" in sys.argv
        if queued:
            from alas_headless.agent.demo import example
            from alas_headless.agent.runtime import background
            from alas_headless.console.agent import AgentEndpoint

            # Hold the simulated clock fixed so a slow browser can't race the next turn.
            node = stack.enter_context(background(example(Path(temp) / "state"), demo=True))
            hub = ConsoleHub.from_agents([AgentEndpoint(node, demo=True)], demo=True)
        else:
            hub = ConsoleHub(
                [
                    DemoInstance("日用", running=True),
                    DemoInstance("验证", running=False),
                ],
                demo=True,
            )
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(hub, port),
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
                ALAS_TEST_PYTHON=sys.executable,
                ALAS_RESULTS=str(Path(temp) / "results"),
                ALAS_TEST_QUEUE="1" if queued else "0",
                PYTHONPATH=str(ROOT / "python"),
                PYTHONIOENCODING="utf-8",
            )
            return subprocess.run(
                [
                    "node",
                    "node_modules/@playwright/test/cli.js",
                    "test",
                    *(arg for arg in sys.argv[1:] if arg != "--queue"),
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
