"""Desktop-owned ADB transport. Never deploy or call an ALAS service on the SSH host."""
from __future__ import annotations

import socket
import threading
from pathlib import Path

from ..console.files import ConsoleError
from ..instances import host, install
from . import transport

ONLINE_INTERVAL = 15


def listener(port=0, reserved=()):
    """Reserve the actual loopback listener, avoiding a free-port check/bind race."""
    for _ in range(32):
        sock = socket.socket()
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("127.0.0.1", port))
            if sock.getsockname()[1] not in reserved:
                sock.listen(8)
                sock.settimeout(0.5)
                return sock
        except OSError as exc:
            sock.close()
            raise ConsoleError("本机隧道端口被占用，请释放端口后重新连接。") from exc
        sock.close()
        if port:
            break
    raise ConsoleError("没有可用的本机 ADB 转发端口。")


def _copy(source, dest):
    try:
        while data := source.recv(65536):
            dest.sendall(data)
    except (OSError, EOFError):
        pass
    finally:
        for stream in (source, dest):
            try:
                stream.shutdown(socket.SHUT_RDWR)
            except (OSError, EOFError):
                pass


class AdbTunnel:
    """One immutable host key, destination and local serial per saved device."""

    def __init__(self, spec, port, sock, adb, password=None, keyfile=None):
        self.spec, self.port, self.sock = spec, port, sock
        self.serial = f"127.0.0.1:{sock.getsockname()[1]}"
        self.adb = Path(adb)
        self.password, self.keyfile = password, keyfile
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.link = None
        self.online = False
        self.streams = set()
        self.status = "正在连接 SSH"
        self.slots = threading.BoundedSemaphore(8)

    def _open(self):
        link = transport.Link(self.spec, self.password, self.keyfile)
        with self.lock:
            if self.stop.is_set():
                link.close()
                return
            self.link = link
            self.status = "SSH 已连接，等待 ADB"

    def start(self, *, background=False):
        if not background:
            self._open()
        for target in (self._accept, self._maintain):
            threading.Thread(target=target, daemon=True, name="alas-adb-tunnel").start()

    def _accept(self):
        while not self.stop.is_set():
            try:
                client, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with self.lock:
                if self.stop.is_set() or not self.link or not self.slots.acquire(False):
                    client.close()
                    continue
                self.streams.add(client)
                link = self.link
            threading.Thread(target=self._relay, args=(client, link), daemon=True, name="alas-adb-stream").start()

    def _relay(self, client, link):
        try:
            with client:
                # Do not expose a general TCP proxy. Only Android transport
                # handshakes may reach the configured guest's loopback port.
                client.settimeout(6)
                prefix = b""
                while len(prefix) < 4:
                    chunk = client.recv(4 - len(prefix))
                    if not chunk:
                        return
                    prefix += chunk
                if prefix != b"CNXN":
                    return
                client.settimeout(None)
                with link.channel(self.port) as remote:
                    remote.settimeout(None)
                    remote.sendall(prefix)
                    reader = threading.Thread(target=_copy, args=(remote, client), daemon=True)
                    reader.start()
                    _copy(client, remote)
        except Exception:
            # A broken stream is discarded. Never replay Android traffic.
            return
        finally:
            with self.lock:
                self.streams.discard(client)
            self.slots.release()

    def _adb(self, *args):
        return install.run([self.adb, "-P", str(host.ADB_PORT), *args], self.adb.parent,
                           "本机 ADB 不可用", 8, capture=True).strip()

    def _check_device(self):
        try:
            with self.lock:
                attached = bool(self.streams)
            if not attached:
                self._adb("connect", self.serial)
            return self._adb("-s", self.serial, "get-state") == b"device"
        except (ConsoleError, OSError):
            return False

    def _maintain(self):
        delay = 1
        while not self.stop.is_set():
            try:
                if not self.link:
                    self._open()
                link = self.link
                if not link:
                    return
                channel = link.client.get_transport()
                # A TCP half-open connection can otherwise stay active for hours.
                timer = threading.Timer(12, link.close)
                timer.start()
                try:
                    channel.global_request("keepalive@openssh.com", wait=True)
                finally:
                    timer.cancel()
                if not channel.is_active():
                    raise EOFError
                online = self.online = self._check_device()
                self.status = "ADB 已连接" if online else "SSH 已连接，等待实例启动或 ADB 授权"
                delay = 1
                self.stop.wait(ONLINE_INTERVAL if online else 5)
            except Exception as exc:
                self._drop()
                if isinstance(exc, ConsoleError) or type(exc).__name__ in (
                        "AuthenticationException", "BadAuthenticationType", "PasswordRequiredException"):
                    self.status = "SSH 身份校验失败，请核对指纹和凭据后重新连接"
                    self.password = self.keyfile = None
                    return
                self.status = "SSH 断开，正在自动重连"
                self.stop.wait(delay)
                delay = min(30, delay * 2)

    def _drop(self):
        with self.lock:
            self.online = False
            link, self.link = self.link, None
            for client in self.streams:
                try:
                    client.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
        if link:
            link.close()

    def close(self):
        self.stop.set()
        # On Linux a pending accept can keep the listener alive after close.
        # Stop accepting before tearing down the (potentially slow) SSH link.
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            # Windows can reject shutdown on a listening socket.
            pass
        self.sock.close()
        self._drop()
        self.password = self.keyfile = None
