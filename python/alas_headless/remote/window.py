"""Desktop scrcpy over the authenticated link. No frames or credentials enter the Web API."""
from __future__ import annotations

import hashlib
import json
import re
import socket
import socketserver
import subprocess
import threading
import time
from contextlib import contextmanager

from ..console.files import ConsoleError, check
from ..instances import device, host

# Redroid shares the host kernel's boot ID. The PID namespace belongs to
# one Android instance and also changes when the container restarts.
BOOT = "cat /proc/sys/kernel/random/boot_id && readlink /proc/self/ns/pid"
IDENTITY_VERSION = 2


class RemoteWindow:
    """A lease with the same exit semantics as the local login window."""
    def __init__(self):
        self.done = threading.Event()
        self.expiry = time.monotonic() + 75

    def poll(self):
        if time.monotonic() >= self.expiry:
            self.done.set()
        return 0 if self.done.is_set() else None

    def wait(self, timeout=None):
        until = time.monotonic() + timeout if timeout is not None else None
        while self.poll() is None:
            if until is not None and time.monotonic() >= until:
                raise subprocess.TimeoutExpired("login", timeout)
            self.done.wait(.5)
        return 0

    def terminate(self):
        self.done.set()

    def touch(self):
        check(self.poll() is None, "登录窗口已退出。")
        self.expiry = time.monotonic() + 35


def boot_hash(backend):
    result = backend._adb("window-identity", ("shell", BOOT), timeout_seconds=8)
    identity = result.stdout.strip().splitlines()
    check(result.succeeded and len(identity) == 2
          and re.fullmatch(r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}", identity[0])
          and re.fullmatch(r"pid:\[[1-9][0-9]{0,9}\]", identity[1]),
          "无法核验 Android 启动标识和进程命名空间，未打开窗口。")
    return hashlib.sha256("\n".join(identity).encode("ascii")).hexdigest()


def verify_window_target(info, backend):
    check(info.get("identityVersion") == IDENTITY_VERSION, "请更新 Linux 执行端后重新打开窗口。")
    check(boot_hash(backend) == info.get("boot"), "隧道设备身份与运行主机不一致，未打开窗口。")


def remote_window(workspace, request):
    """Only the matching server-side job may issue or renew a viewer."""
    target, job_id = request.get("target"), request.get("job")
    ticket = request.get("ticket")
    with workspace.lock:
        item = workspace.library.get(target)
        identity = (item.get("login") or {}).get("id")
        if ticket:
            window = workspace.login_windows.get(identity)
            check(identity == ticket and isinstance(window, RemoteWindow), "临时登录已结束。")
            if request.get("finish"):
                window.terminate()
            else:
                window.touch()
            return {"ok": True}
        job = workspace.job or {}
        check(job.get("id") == job_id and job.get("target") == target and job.get("success")
              and job.get("operation") in ("login", "mirror"), "本次窗口操作已变化。")
        if job["operation"] == "login":
            window = workspace.login_windows.get(identity)
            check(isinstance(window, RemoteWindow), "请先结束之前的登录。")
            window.touch()
        else:
            identity = None
    return {"serial": item["runtime"]["serial"], "boot": boot_hash(device.backend_for(item["runtime"])),
            "identityVersion": IDENTITY_VERSION, "ticket": identity}


def _pipe(source, dest):
    try:
        while block := source.recv(65536):
            dest.sendall(block)
    except (OSError, EOFError):
        pass
    finally:
        try:
            dest.shutdown(socket.SHUT_WR)
        except (OSError, EOFError):
            pass


@contextmanager
def forward(link, serial):
    """Bind a random local loopback port only for the lifetime of this window."""
    serial = host.endpoint(serial)
    port = int(serial.split("-")[1]) + 1 if serial.startswith("emulator-") else int(serial.split(":")[1])
    check(1024 <= port <= 65535 and port != host.ADB_PORT, "设备的 ADB 端口无效。")

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            try:
                stream = link.channel(port)
                with stream:
                    stream.settimeout(None)
                    thread = threading.Thread(target=_pipe, args=(self.request, stream), daemon=True)
                    thread.start()
                    _pipe(stream, self.request)
            except Exception:
                return

    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler) as server:
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield "127.0.0.1:" + str(server.server_address[1])
        finally:
            server.shutdown()


def _watch(link, session, job, workspace):
    from ..instances import packages

    target = job["target"]
    ticket = None
    proc = None

    def event(**kwargs):
        request = json.dumps(dict(job=job["id"], target=target, ticket=ticket, **kwargs)).encode()
        status, result = link.request("login-view", session, request)
        check(status == 200, "登录已结束或远程控制台版本不兼容。")
        return result

    try:
        selected = workspace._discover()
        check(selected.adb, "本机缺少 ADB，请先在本机软件设置中准备。")
        mirror = selected.mirror
        if not mirror and not host.NATIVE:
            mirror = packages.download(selected, "mirror", lambda text: None)
        check(mirror, "请先在桌面主机安装 scrcpy。")
        for _ in range(240):
            status, data = link.request("setup")
            active = data.get("job") or {}
            if status != 200 or active.get("id") != job["id"]:
                return
            if not active.get("busy"):
                if not active.get("success"):
                    return
                break
            time.sleep(.5)
        info = event()
        ticket = info.get("ticket")
        with forward(link, info["serial"]) as serial:
            backend = device.backend_for(host.external_config(serial, selected.adb))
            adb = [str(selected.adb), "-P", str(host.ADB_PORT)]
            try:
                instance = backend.start({})
                backend.wait_adb(instance, 18)
                verify_window_target(info, backend)
                proc = device.show_login(backend, mirror, forwarded=True)
                while proc.poll() is None and link.ready:
                    try:
                        proc.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        if ticket:
                            event()
            finally:
                if proc and proc.poll() is None:
                    proc.terminate()
                subprocess.run([*adb, "disconnect", serial], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as exc:
        link.window_error = (target, str(exc) if isinstance(exc, ConsoleError) else
                             "无法打开远程窗口，请检查 SSH 端口转发、ADB 授权及本机 scrcpy。")
    finally:
        if ticket:
            try:
                event(finish=True)
            except Exception:
                pass  # The server-side lease expires independently.


def open_window(link, session, job, workspace):
    link.window_error = None
    threading.Thread(target=_watch, args=(link, session, job, workspace), daemon=True, name="alas-viewer").start()
