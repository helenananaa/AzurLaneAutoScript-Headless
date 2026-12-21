"""Serve built frontend and the shared console API on the same loopback port."""

import argparse
import socket
import webbrowser
from pathlib import Path
from threading import Event, Thread, Timer

from ..console.agent import add_node_sources, host
from ..console.cli import add_sources


def _changed(path: Path):
    try:
        return path.stat().st_mtime_ns
    except FileNotFoundError:
        return None


def _watch_exit(server, path: Path, done: Event):
    # A desktop launcher may signal its own hidden WebUI. Never touch operator
    # stop files, send process signals, or expose server shutdown over HTTP.
    initial = _changed(path)
    while not done.wait(1):
        if _changed(path) != initial:
            server.should_exit = True
            return


def main(argv=None):
    parser = argparse.ArgumentParser(description="ALAS Headless WebUI · 仅监听本机，默认只读")
    add_node_sources(add_sources(parser))
    parser.add_argument("--port", type=int, help="本机端口，默认只读 25549、演示 25550、控制 25551、队列演示 25552")
    parser.add_argument("--open", action="store_true", help="启动后在浏览器中打开")
    parser.add_argument("--web-stop-file", type=Path, help="文件时间变化时仅关闭本 WebUI 进程")
    args = parser.parse_args(argv)
    default_port = 25552 if args.queue_demo else 25550 if args.demo else 25551 if args.control else 25549
    port = args.port if args.port is not None else default_port
    if not 1024 <= port <= 65535:
        parser.error("端口范围为 1024 到 65535")
    try:
        import uvicorn

        from .server import DIST, create_app
    except ModuleNotFoundError:
        parser.error("请先安装 requirements-webui.txt")
    if not (DIST / "index.html").is_file():
        parser.error("未找到前端产物，请运行 npm ci --prefix webui 和 npm run build --prefix webui")
    url = f"http://127.0.0.1:{port}/"
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            if args.open and not (args.control or args.node or args.queue_demo):
                from ..console.client import Client
                from ..console.files import ConsoleError

                try:
                    with host(parser, args) as hub:
                        current = Client(port).request("bootstrap")
                    if (
                        current.get("mode") == hub.mode
                        and current.get("version") == 1
                        and current.get("labels") == [i.instance.label for i in hub.channels]
                    ):
                        webbrowser.open(url)
                        return 0
                except ConsoleError:
                    pass
            parser.error(f"本机端口 {port} 不可用，请检查已有服务或使用 --port")
        with host(parser, args) as hub:
            app = create_app(hub, port)
            server = uvicorn.Server(
                uvicorn.Config(
                    app,
                    host="127.0.0.1",
                    port=port,
                    access_log=False,
                    proxy_headers=False,
                    ws="websockets-sansio",
                    ws_max_size=16384,
                    timeout_graceful_shutdown=3,
                )
            )
            print(
                f"ALAS Headless  ·  {hub.mode}  ·  {url}  ·  Ctrl+C 退出 Web 服务",
                flush=True,
            )
            if args.open:
                Timer(0.65, webbrowser.open, args=[url]).start()
            done = Event()
            if args.web_stop_file:
                Thread(
                    target=_watch_exit,
                    args=(server, args.web_stop_file, done),
                    daemon=True,
                ).start()
            try:
                server.run(sockets=[sock])
            finally:
                done.set()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
