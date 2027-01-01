"""Serve built frontend and the shared console API on the same loopback port."""

import argparse
import os
import socket
import sys
import webbrowser
from pathlib import Path
from threading import Event, Thread, Timer

from ..console.cli import add_sources, standalone_instance
from ..console.hub import ConsoleHub


def _changed(path: Path):
    try:
        return path.stat().st_mtime_ns
    except FileNotFoundError:
        return None


def _watch_exit(server, path: Path, done: Event, workspace=None):
    # A desktop launcher may signal its own hidden WebUI. Never touch operator
    # stop files, send process signals, or expose server shutdown over HTTP.
    initial = _changed(path)
    while not done.wait(1):
        current = _changed(path)
        if current != initial:
            initial = current
            if workspace and not workspace.begin_update():
                continue
            server.should_exit = True
            return


def _desktop_commands(server, workspace, stream):
    """Only the parent has this pipe. Never expose shutdown on the HTTP API."""
    for line in stream:
        if line.strip() != "stop":
            continue
        if workspace.begin_update():
            server.should_exit = True
            return
        print("ALAS_DESKTOP_BUSY", flush=True)
    # Parent crashed. Leave active schedulers and their tunnels intact.
    if workspace.begin_update():
        server.should_exit = True


def main(argv=None):
    parser = argparse.ArgumentParser(description="ALAS Headless WebUI · 仅监听本机，默认只读")
    add_sources(parser, required=False)
    parser.add_argument("--home", type=Path, help="独立实例库目录，默认使用本机用户数据")
    parser.add_argument("--default-bundle", type=Path, help="无已选实例时接入旧版默认运行包")
    parser.add_argument("--port", type=int, help="本机端口，默认只读 25549、演示 25550、控制 25551")
    parser.add_argument("--open", action="store_true", help="启动后在浏览器中打开")
    parser.add_argument("--web-stop-file", type=Path, help="文件时间变化时仅关闭本 WebUI 进程")
    parser.add_argument("--desktop", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.desktop and (not args.control or args.demo or args.web_stop_file or os.getenv("ALAS_NODE_FILE")):
        parser.error("桌面模式需要本机控制服务")
    workspace = None
    if args.control and not args.demo:
        from ..instances.workspace import Workspace
        from ..instances.sources import home_path
        from ..console.service import ManagedInstance
        from ..console.files import ConsoleError
        seed = standalone_instance(parser, args) if args.bundle else None
        if not seed and args.default_bundle and (args.default_bundle / "manifest.json").is_file():
            seed = ManagedInstance("ALAS", args.default_bundle, control_enabled=True, repo=args.repo)
        try:
            home = args.home or home_path()
            desktop = None
            if args.desktop:
                from ..instances.components import activate
                print("ALAS_DESKTOP_PREPARING", flush=True)
                desktop = activate(home)
            workspace = Workspace(home, seed, repo=args.repo, fallback=not args.bundle, desktop=desktop)
        except ConsoleError as exc:
            parser.error(str(exc))
        hub = workspace.hub
    else:
        instance = standalone_instance(parser, args)
        hub = ConsoleHub([instance], demo=args.demo)
    default_port = 25550 if args.demo else 25551 if args.control else 25549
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
    if args.control:
        url += "#/i/0/tasks" if hub.channels else "#/setup"
    with socket.socket() as sock:
        if sys.platform == "linux":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            if args.open:
                from ..console.client import Client
                from ..console.files import ConsoleError

                try:
                    current = Client(port).request("bootstrap")
                    if (
                        current.get("mode") == hub.mode
                        and current.get("version") == 1
                        and current.get("labels") == [i.instance.label for i in hub.channels]
                        and (not args.control or current.get("standalone") and not args.bundle and not args.home)
                    ):
                        webbrowser.open(url)
                        return 0
                except ConsoleError:
                    pass
            parser.error(f"本机端口 {port} 不可用，请检查已有服务或使用 --port")
        app = create_app(hub, port, workspace=workspace)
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
        if args.desktop:
            print("ALAS_DESKTOP_READY", flush=True)
            Thread(target=_desktop_commands, args=(server, workspace, sys.stdin), daemon=True).start()
        if args.web_stop_file:
            Thread(
                target=_watch_exit,
                args=(server, args.web_stop_file, done, workspace if os.getenv("ALAS_NODE_FILE") else None),
                daemon=True,
            ).start()
        try:
            server.run(sockets=[sock])
        except KeyboardInterrupt:
            # Uvicorn can replay SIGINT after completing graceful shutdown.
            return 0
        finally:
            done.set()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
