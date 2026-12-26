"""Pinned SSH or local WSL transport. The browser never supplies shell text or a relay URL."""
from __future__ import annotations

import base64
import hashlib
import http.client
import io
import json
import os
import re
import shlex
import socket
import logging
import threading
import subprocess
import time
import zlib

from ..console.files import ConsoleError, check
from ..instances import host

DEFAULT_PORT = 25557
TIMEOUT = 12
BASE = 'export PATH="$HOME/.local/bin:/usr/local/bin:$PATH"; base="$HOME/.local/share/alas-headless"; '


def fingerprint(key):
    value = hashlib.sha256(key.asbytes()).digest()
    return "SHA256:" + base64.b64encode(value).decode("ascii").rstrip("=")


def inspect_key(address, port):
    import paramiko

    with socket.create_connection((address, port), TIMEOUT) as sock, paramiko.Transport(sock) as ssh:
        ssh.start_client(timeout=TIMEOUT)
        key = ssh.get_remote_server_key()
        return fingerprint(key)


def _connect(spec, password, keyfile):
    import paramiko

    class Pinned(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            check(spec["fingerprint"] == fingerprint(key), "SSH 主机指纹已改变。请核对服务器身份后重新添加。")

    client = paramiko.SSHClient()
    # A refused forward is expected when detecting an empty host.
    client.set_log_channel("alas.ssh")
    logger = logging.getLogger("alas.ssh")
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    client.set_missing_host_key_policy(Pinned())
    try:
        auto = spec["auth"] == "agent"
        client.connect(spec["address"], port=spec["port"], username=spec["user"],
                       key_filename=str(keyfile) if keyfile else None,
                       password=password if spec["auth"] == "password" else None,
                       passphrase=password if keyfile and password else None,
                       allow_agent=auto, look_for_keys=auto, timeout=TIMEOUT, auth_timeout=TIMEOUT,
                       banner_timeout=TIMEOUT, channel_timeout=TIMEOUT)
        client.get_transport().set_keepalive(20)
        return client
    except Exception:
        client.close()
        raise


# WSL localhost forwarding can be disabled or shadowed by a Windows console on the
# same port. Send the HTTP exchange through the selected distribution's stdio so
# no Windows listener receives the deployment credential. Requests always close.
_WSL_HTTP = """
import socket, sys
with socket.create_connection(("127.0.0.1", int(sys.argv[1])), 8) as sock:
    sock.settimeout(int(sys.argv[2]))
    sock.sendall(sys.stdin.buffer.read())
    remaining = (12 << 20) + 65536
    while remaining:
        data = sock.recv(min(65536, remaining))
        if not data:
            break
        sys.stdout.buffer.write(data)
        remaining -= len(data)
    if not remaining:
        sys.exit(2)
"""


class WslRequest:
    def __init__(self, wsl, port):
        self.command = [*wsl, "python3", "-IB", "-c", _WSL_HTTP, str(port)]
        self.payload = bytearray()
        self.timeout = TIMEOUT

    def settimeout(self, value):
        self.timeout = value

    def sendall(self, block):
        self.payload.extend(block)

    def makefile(self, mode):
        result = subprocess.run([*self.command, str(int(self.timeout))], input=bytes(self.payload),
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=self.timeout + 2,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise ConnectionError("WSL 服务未响应。")
        return io.BytesIO(result.stdout)

    def close(self):
        self.payload.clear()


class Link:
    def __init__(self, spec, password=None, keyfile=None):
        self.spec = spec
        self.port = spec["service"]
        self.secret = ""
        self.ready = False
        self.base = BASE
        self.client = None
        self.keepalive = None
        if spec["kind"] == "wsl":
            check(spec["address"] in host.distros() and os.name == "nt", "找不到所选 WSL 发行版。")
            self.wsl = ["wsl.exe", "-d", spec["address"], "--exec"]
        else:
            self.client = _connect(spec, password, keyfile)

    def close(self):
        self.ready = False
        if self.client:
            self.client.close()
        if self.keepalive:
            self.keepalive.stdin.close()
            self.keepalive = None

    def _local(self, *args, timeout=30, progress=None):
        options = dict(stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        argv = [*self.wsl, *args]
        if not progress:
            proc = subprocess.run(argv, timeout=timeout, **options)
            return proc.returncode, proc.stdout.decode("utf8", "replace").strip()

        # Keep the WSL installer's progress visible while packages are being installed.
        output = bytearray()
        with subprocess.Popen(argv, **options) as proc:
            def consume():
                for line in proc.stdout:
                    if line.startswith(b"ALAS_STEP "):
                        progress(line[10:180].decode("utf8", "replace").strip())
                    output.extend(line)
                    if len(output) > 65536:
                        del output[:-65536]

            reader = threading.Thread(target=consume, daemon=True)
            reader.start()
            try:
                status = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise
            finally:
                reader.join(timeout=2)
            return status, output.decode("utf8", "replace").strip()

    def run(self, script, *, timeout=45, error="Linux 命令未完成，请检查主机环境。", progress=None):
        script = "set -eu; umask 077; " + self.base + script
        if self.client is None:
            status, out = self._local("bash", "-c", script, timeout=timeout, progress=progress)
        else:
            transport = self.client.get_transport()
            check(transport and transport.is_active(), "SSH 连接已断开，请重新连接。")
            with transport.open_session(timeout=TIMEOUT) as channel:
                channel.set_combine_stderr(True)
                channel.settimeout(TIMEOUT)
                channel.exec_command("bash -c " + shlex.quote(script))
                channel.shutdown_write()
                limit = time.monotonic() + timeout
                data = bytearray()
                last = ""
                while not channel.exit_status_ready() or channel.recv_ready():
                    check(time.monotonic() < limit, "服务器响应超时，请检查部署状态。")
                    if channel.recv_ready():
                        data.extend(channel.recv(16384))
                        check(len(data) <= 1 << 20, "服务器输出过长。")
                        if progress:
                            for line in bytes(data).splitlines()[-2:]:
                                if line.startswith(b"ALAS_STEP "):
                                    item = line[10:180].decode("utf8", "replace")
                                    if item != last:
                                        progress(item)
                                        last = item
                    else:
                        time.sleep(.08)
                status = channel.recv_exit_status()
                out = data.decode("utf8", "replace").strip()
        if status:
            hint = next((line[11:230] for line in reversed(out.splitlines()) if line.startswith("ALAS_ERROR ")), "")
            raise ConsoleError(hint or error)
        return out

    def put(self, path, directory, name, progress):
        check(re.fullmatch(r"/[a-zA-Z0-9/._+-]+/\.stage-[a-f0-9]{24}", directory)
              and ".." not in directory.split("/") and re.fullmatch("[a-zA-Z0-9_.-]+", name)
              and name not in (".", ".."), "上传暂存目录无效。")
        dest = directory + "/" + name
        size = path.stat().st_size
        if self.client is None:
            status, source = self._local("wslpath", "-a", "-u", path.as_posix())
            check(status == 0 and source.startswith("/"), "WSL 无法访问安装来源。")
            status, _ = self._local("cp", "--", source, dest, timeout=1800)
            check(status == 0, "无法写入 WSL 暂存目录，请检查剩余空间。")
        else:
            last = 0

            def report(value, total):
                nonlocal last
                if value - last > 8 << 20 and total:
                    progress(f"上传 {name} · {value >> 20} / {total >> 20} MB")
                    last = value

            with self.client.open_sftp() as sftp:
                sftp.get_channel().settimeout(90)
                sftp.put(str(path), dest, callback=report, confirm=True)
        check(size == path.stat().st_size, "上传中来源文件发生变化，请重试。")

    def channel(self, port):
        if self.client is None:
            if port == self.port:
                return WslRequest(self.wsl, port)
            return socket.create_connection(("127.0.0.1", port), TIMEOUT)
        transport = self.client.get_transport()
        check(transport and transport.is_active(), "SSH 已断开，请重新连接。")
        return transport.open_channel("direct-tcpip", ("127.0.0.1", port), ("127.0.0.1", 0), timeout=TIMEOUT)

    def request(self, path, session=None, body=None, *, bulk=False):
        check(re.fullmatch(r"(?:bootstrap|setup|state/0|settings/0|action/0|host-file|login-view|profile-exchange|profile-view|diagnostics)(?:\?[A-Za-z0-9=%&_.~-]+)?",
                           path), "不支持该远程接口。")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=TIMEOUT)
        headers = {"X-ALAS-Client": "1", "Connection": "close", "Accept-Encoding": "gzip"}
        if session:
            headers["X-ALAS-Session"] = session
        if self.secret:
            headers["X-ALAS-Node"] = self.secret
        if body is not None:
            headers["Content-Type"] = "application/json"
        if bulk:
            headers["X-ALAS-Bulk"] = "1"
        try:
            conn.sock = self.channel(self.port)
            conn.sock.settimeout(25 if body else 10)
            conn.request("POST" if body is not None else "GET", "/api/" + path, body=body, headers=headers)
            # HTTPConnection closes a connection marked close immediately after the
            # headers. Unlike socket.makefile(), Channel.makefile() does not own a
            # reference to its transport: retain the channel through the entire body.
            with http.client.HTTPResponse(conn.sock) as result:
                result.begin()
                limit = 12 << 20
                raw = result.read(limit + 1)
                check(result.length in (None, 0) and len(raw) <= limit, "远端响应不完整。")
                if result.getheader("Content-Encoding") == "gzip":
                    unzip = zlib.decompressobj(16 + zlib.MAX_WBITS)
                    raw = unzip.decompress(raw, limit + 1)
                    check(unzip.eof and not unzip.unused_data, "远端响应不完整。")
            check(len(raw) <= 12 << 20 and result.getheader("content-type", "").startswith("application/json"),
                  "远端返回无效数据，请检查端口和版本。")
            return result.status, json.loads(raw)
        finally:
            conn.close()

    def attach(self):
        self.ready = False
        status, result = self.request("bootstrap")
        check(status == 200 and isinstance(result, dict) and result.get("standalone")
              and result.get("version") == 1 and result.get("mode") == "control" and result.get("session"),
              "端口未运行兼容的独立 ALAS 控制台。")
        if self.client is None and (not self.keepalive or self.keepalive.poll() is not None):
            # A systemd user service alone does not keep an idle WSL distribution alive.
            self.keepalive = subprocess.Popen([*self.wsl, "cat"], stdin=subprocess.PIPE,
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.ready = True
        return result
