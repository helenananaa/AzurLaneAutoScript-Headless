"""Linux user installation and independent desktop worker. No SSH daemon or public listener."""
from __future__ import annotations

import argparse
import fcntl
import grp
import hashlib
import os
import platform
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UV_URL = ("https://files.pythonhosted.org/packages/a7/96/b45e5b4fe983d24d331b0466184ac7047d2498e666731606322408f5cf09/"
          "uv-0.13.12-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl")
UV_SHA = "b474962e22ab0a1ee00921698763df427e944c166e27b0699c7f87db4dc80f7a"


def progress(message):
    print("ALAS_STEP " + message, flush=True)


def verify(condition, message):
    if not condition:
        raise RuntimeError(message)


def service_log(name):
    """Rotate only when opening a new writer. Never truncate an active descriptor."""
    path = BASE / (name + ".log")
    verify(not path.is_symlink(), "日志路径异常。")
    if path.exists():
        meta = path.stat()
        verify(path.is_file() and meta.st_nlink == 1, "日志文件异常。")
        stamp = date.fromtimestamp(meta.st_mtime)
        if stamp < date.today() or meta.st_size >= 8 << 20:
            history = BASE / "logs"
            verify(not history.is_symlink(), "日志目录异常。")
            history.mkdir(exist_ok=True, mode=0o700)
            path.rename(history / f"{stamp}-{name}-{secrets.token_hex(8)}.log")
    return path.open("ab")


def run(argv, message, timeout=1200):
    with service_log("install") as out:
        result = subprocess.run(argv, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=out,
                                stderr=subprocess.STDOUT, timeout=timeout)
    verify(result.returncode == 0, message + "，请查看 Linux 数据目录的 install.log。")


def uv_path():
    existing = shutil.which("uv")
    if existing:
        return existing
    dest = BASE / "bin/uv"
    dest.parent.mkdir(exist_ok=True)
    if not dest.is_file():
        progress("准备独立 Python 安装工具")
        with tempfile.TemporaryDirectory(dir=BASE) as temp:
            wheel = Path(temp) / "uv.whl"
            with urllib.request.urlopen(UV_URL, timeout=90) as response, wheel.open("wb") as out:
                shutil.copyfileobj(response, out)
            verify(hashlib.sha256(wheel.read_bytes()).hexdigest() == UV_SHA, "uv 安装文件校验失败")
            with zipfile.ZipFile(wheel) as archive:
                entry, = [name for name in archive.namelist() if name.endswith("/scripts/uv")]
                temp_bin = Path(temp) / "uv"
                temp_bin.write_bytes(archive.read(entry))
                temp_bin.chmod(0o700)
                temp_bin.rename(dest)
    return str(dest)


def install(args):
    progress("正在准备 Linux 运行环境")
    verify(platform.machine() == "x86_64", "当前 Android 镜像需要 x86_64 的 Linux 主机")
    uv = uv_path()
    os.environ["PATH"] = str(Path(uv).parent) + os.pathsep + os.environ["PATH"]
    if not WEB.is_file():
        run([uv, "venv", "--python", "3.11", str(WEB.parents[1])], "无法准备 Python 3.11")
    run([uv, "pip", "install", "--python", WEB, "-r", ROOT / "requirements-webui.txt"], "Web 依赖安装失败")
    if not (ROOT / "python/autoscript_core/runtime_command.py").is_file():
        from bootstrap_alas_webui import shared_library
        shared_library(uv, ROOT / "python")
    if not (ROOT / "webui/dist/index.html").is_file():
        run(["npm", "ci", "--prefix", "webui", "--no-audit", "--no-fund"], "请安装 Node.js 22.12+")
        run(["npm", "run", "build", "--prefix", "webui"], "构建 Web 界面失败")
    invocation = [str(WEB), "-Bu", str(Path(__file__).resolve()), "prepare", "--home", str(BASE)]
    if args.kvm:
        invocation.append("--kvm")
    subprocess.run(invocation, cwd=ROOT, check=True)


def prepare(kvm):
    sys.path.insert(0, str(ROOT / "python"))
    from alas_headless.instances import install as environment, linux
    from alas_headless.instances.sources import Sources
    source = Sources.discover(BASE, {})
    if not source.adb:
        linux.prepare_adb(BASE, progress)
    environment.prepare(source, progress)
    if kvm:
        verify(os.access("/dev/kvm", os.R_OK | os.W_OK), "未取得 KVM 权限")
        linux.prepare_sdk(Sources.discover(BASE, {}), progress)
    progress("Linux 运行环境已就绪")


def device_access(args):
    """Limit added groups to this unprivileged service, without editing the login account."""
    if os.getuid() == 0 or args.device_groups:
        return
    groups = set(os.getgroups())
    for selected, name, path in (
        (args.kvm, "kvm", Path("/dev/kvm")),
        (args.redroid, "docker", Path("/var/run/docker.sock")),
    ):
        if not selected or os.access(path, os.R_OK | os.W_OK):
            continue
        if not (path.is_char_device() if name == "kvm" else path.is_socket()):
            continue
        try:
            gid = grp.getgrnam(name).gr_gid
        except KeyError:
            continue
        if gid > 0 and path.stat().st_gid == gid:
            groups.add(gid)
    if groups == set(os.getgroups()):
        return
    if (not Path("/usr/bin/setpriv").is_file() or not Path("/usr/bin/sudo").is_file()
            or subprocess.run(["/usr/bin/sudo", "-n", "true"], stderr=subprocess.DEVNULL).returncode):
        return
    # setpriv changes the uid/gid before any user-owned interpreter or code runs.
    os.execv("/usr/bin/sudo", ["/usr/bin/sudo", "-n", "/usr/bin/setpriv", "--reuid=" + str(os.getuid()),
                               "--regid=" + str(os.getgid()), "--groups=" + ",".join(map(str, sorted(groups))),
                               "--reset-env", sys.executable, "-Bu", *sys.argv, "--device-groups"])


def reserve_console(port, mode):
    """One server per Linux data directory. Its lock survives exec and the starter's exit."""
    verify(1024 <= port <= 65535 and port != 5037, "请选择有效的 ALAS 控制端口")
    guard = (BASE / "control.lock").open("a+")
    try:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        guard.close()
        raise RuntimeError("此数据目录已有独立控制台运行，请连接已有服务") from None
    guard.truncate(0)
    guard.write(f"{port} {mode}\n")
    if os.access("/dev/kvm", os.R_OK | os.W_OK):
        guard.write("kvm=1\n")
    if os.access("/var/run/docker.sock", os.R_OK | os.W_OK):
        guard.write("dockerAccess=1\n")
    guard.flush()
    return guard


def launch(port, guard):
    verify(1024 <= port <= 65535, "端口无效")
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            raise RuntimeError("Linux 控制端口已被占用，请连接已有服务或更换端口") from None
    key = BASE / "agent.key"
    if not key.exists():
        with key.open("x") as f:
            f.write(secrets.token_hex(32))
    verify(key.is_file() and not key.is_symlink() and key.stat().st_uid == os.getuid()
           and not key.stat().st_mode & 0o077, "请检查 agent.key 的所有者和访问权限")
    verify(WEB.is_file(), "尚未准备 Linux 服务，请先部署")
    os.environ["ALAS_NODE_FILE"] = str(key)
    os.environ["ALAS_HOME"] = str(BASE)
    os.environ["PATH"] = str(BASE / "bin") + os.pathsep + os.environ["PATH"]
    command = [str(WEB), "-Bu", str(ROOT / "scripts/python/run_alas_webui.py"),
               "--home", str(BASE), "--control", "--port", str(port), "--web-stop-file", str(BASE / "agent.stop")]
    if not (BASE / "agent.stop").exists():
        (BASE / "agent.stop").touch(exist_ok=False)
    progress("启动仅监听本机的独立控制台")
    with service_log("agent") as log:
        proc = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                start_new_session=True, pass_fds=(guard.fileno(),))
    for _ in range(150):
        verify(proc.poll() is None, "启动失败，请查看 Linux 数据目录的 agent.log")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=.5):
                (BASE / "agent.pid").write_text(str(proc.pid))
                (BASE / "agent.port").write_text(str(port))
                return
        except OSError:
            time.sleep(.2)
    raise RuntimeError("启动超时，请重新检测，或查看 agent.log")


def main():
    global BASE, WEB
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["install", "start", "prepare", "serve"])
    parser.add_argument("--home", type=Path, default=Path.home() / ".local/share/alas-headless")
    parser.add_argument("--port", type=int, default=25557)
    parser.add_argument("--kvm", action="store_true")
    parser.add_argument("--redroid", action="store_true")
    parser.add_argument("--device-groups", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    os.umask(0o077)
    BASE = args.home.expanduser().resolve()
    BASE.mkdir(exist_ok=True, parents=True, mode=0o700)
    WEB = BASE / "web/bin/python"
    if args.action == "prepare":
        prepare(args.kvm)
        return
    if args.action == "start":
        args.kvm = (BASE / "enable-kvm").is_file()
        args.redroid = (BASE / "enable-redroid").is_file()
    device_access(args)
    with (BASE / "install.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        guard = reserve_console(args.port, "agent" if args.action == "start" else "standalone")
        if args.action in ("install", "serve"):
            if args.redroid:
                run(["docker", "--host", "unix:///var/run/docker.sock", "info", "--format", "{{.OSType}}"],
                    "无法访问 Docker，请检查用户权限和本机服务", timeout=20)
            install(args)
            if args.kvm:
                (BASE / "enable-kvm").touch()
            if args.redroid:
                (BASE / "enable-redroid").touch()
        if args.action == "serve":
            os.set_inheritable(guard.fileno(), True)
            os.execv(WEB, [str(WEB), "-Bu", str(ROOT / "scripts/python/run_alas_webui.py"),
                           "--home", str(BASE), "--control", "--port", str(args.port)])
        if args.action == "start":
            launch(args.port, guard)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        message = str(error) if isinstance(error, (ValueError, RuntimeError)) else "初始化失败，请检查运行环境、网络及 install.log。"
        print("ALAS_ERROR " + message, flush=True)
        sys.exit(1)
