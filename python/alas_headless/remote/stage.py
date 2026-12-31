"""Runs in a private Linux staging directory with system Python, before dependencies exist."""
import fcntl
import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path


def validate(value, reason):
    if not value:
        raise RuntimeError(reason)


def unpack(name, target):
    with zipfile.ZipFile(name) as source:
        for member in source.namelist():
            validate(not member.startswith("/") and ".." not in Path(member).parts, "安装包内路径不正确")
        source.extractall(target)


def release_id():
    """Identify the file tree independently of compression, timestamp or ZIP entry order."""
    digest = hashlib.sha256()
    with zipfile.ZipFile("app.zip") as archive:
        names = archive.namelist()
        validate(names and len(set(names)) == len(names), "程序安装包为空或存在重名文件。")
        for name in sorted(names):
            digest.update(name.encode("utf-8") + b"\0")
            digest.update(hashlib.sha256(archive.read(name)).digest())
    return digest.hexdigest()[:20]


def check_release(target):
    """A cached release is reusable only if all uploaded members are intact."""
    with zipfile.ZipFile("app.zip") as archive:
        for entry in archive.infolist():
            path = target / entry.filename
            validate(path.is_relative_to(target) and path.resolve() == path and path.is_file()
                     and path.stat().st_size == entry.file_size and path.read_bytes() == archive.read(entry),
                     "已有程序文件与上传版本不一致，请检查 Linux 执行端目录。")


def _select(current, target):
    link = Path("installed")
    link.symlink_to(target)
    os.replace(link, current)


def _idle(base, port):
    """Check the authenticated service again immediately before the swap."""
    def get(name):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=12)
        try:
            conn.request("GET", "/api/" + name, headers={
                "X-ALAS-Client": "1", "X-ALAS-Node": (base / "agent.key").read_text().strip()})
            with conn.getresponse() as response:
                validate(response.status == 200, "无法核验当前执行端，请重新连接。")
                return json.loads(response.read(12 << 20))
        finally:
            conn.close()

    state = get("setup")
    validate(state.get("running") is False and not state.get("anyRunning") and not (state.get("job") or {}).get("busy")
             and not any(row.get("login") for row in state["machines"]),
             "请等调度、设备操作或临时登录结束后再更新。")
    if state.get("active"):
        report = get("state/0")["view"]["report"]
        validate(report.get("state") in ("idle", "stopped") or (
            report.get("state") == "failed" and report.get("cleanup") is True), "请先确认 ALAS 已退出并完成清理。")


def upgrade(base, target, port):
    """Change only a managed deployment's release. Keep shared profiles and disks intact."""
    current = base / "current"
    old = current.resolve(strict=True)
    validate(current.is_symlink() and old.parent == base / "releases"
             and re.fullmatch(r"[a-f0-9]{20}", old.name), "无法核对原安装目录。")
    validate(port == int((base / "agent.port").read_text()) and 1024 <= port <= 65535,
             "控制端口已变化，请重新连接。")
    pid = int((base / "agent.pid").read_text())
    process = Path("/proc") / str(pid)
    marker = base / "agent.stop"
    args = (process / "cmdline").read_bytes().split(b"\x00")
    validate(process.stat().st_uid == os.getuid() and os.fsencode(old / "scripts/python/run_alas_webui.py") in args
             and os.fsencode(marker) in args and marker.is_file() and not marker.is_symlink(),
             "当前进程不是选定的 Linux 执行端，请重新连接。")
    for req in ("requirements-runtime.txt", "requirements-webui.txt", "requirements-core.txt"):
        validate((old / req).read_bytes() == (target / req).read_bytes(),
                 "本次升级涉及环境依赖。请在该主机服务停止后选择「更新并连接」。")
    for member in ("integration/alas/upstream-lock.json", "integration/alas/0001-semantic-oracle-hooks.patch"):
        validate((old / member).read_bytes() == (target / member).read_bytes(),
                 "本次升级涉及 ALAS 运行库变动，请先核对已安装的 ALAS 版本。")
    if target == old:
        return
    _idle(base, port)
    print("ALAS_STEP 切换空闲执行端，保留配置与模拟器", flush=True)
    with (base / "control.lock").open() as guard:
        validate(guard.readline().strip() == f"{port} agent", "已有其他控制台运行，请重新连接。")
        marker.touch(exist_ok=True)
        for _ in range(120):
            try:
                fcntl.flock(guard, fcntl.LOCK_SH | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(.1)
        else:
            raise RuntimeError("执行端仍在使用，未切换版本。请确认任务状态后再试。")

    def activate(release):
        _select(current, release)
        return subprocess.run([sys.executable, "-Bu", release / "scripts/python/linux_host.py",
                               "start", "--home", base, "--port", str(port)]).returncode == 0

    try:
        if activate(target):
            return
    except OSError:
        pass
    validate(activate(old), "执行端未能恢复，请检查 agent.log 后重新连接。")
    raise RuntimeError("新版未能启动，已恢复原版本。")


def apply(files):
    folder = Path.cwd()
    validate(re.fullmatch(r"\.stage-[a-f0-9]{24}", folder.name), "无效的安装目录")
    base = folder.parent
    current = base / "current"
    validate(current.is_symlink() or not current.exists(), "已有同名程序目录，请检查后重试")
    for name, expected in files.items():
        digest = hashlib.sha256()
        with Path(name).open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        validate(digest.hexdigest() == expected, "上传文件校验失败：" + name)
    releases = base / "releases"
    releases.mkdir(exist_ok=True)
    runtime = base / "runtime"
    runtime.mkdir(exist_ok=True)
    validate(releases.resolve() == releases and runtime.resolve() == runtime, "安装目录已重定向")
    target = releases / release_id()
    if not target.exists():
        unpack("app.zip", "source")
        Path("source").rename(target)
    else:
        validate(target.resolve() == target and target.is_dir(), "运行目录异常")
        check_release(target)
    if len(sys.argv) == 4 and sys.argv[2] == "--update":
        validate(set(files) == {"app.zip"}, "在线更新只能传输程序文件。")
        upgrade(base, target, int(sys.argv[3]))
        return
    if "alas.zip" in files and not (runtime / "alas").exists():
        unpack("alas.zip", "alas")
        Path("alas").rename(runtime / "alas")
    if "AngleLibraries.apk" in files and not (runtime / "AngleLibraries.apk").exists():
        Path("AngleLibraries.apk").rename(runtime / "AngleLibraries.apk")
    for key, name in (("image", "redroid"), ("translated", "translated")):
        if key + ".tar" in files and not (runtime / name).exists():
            sub = Path(name)
            sub.mkdir()
            Path(key + ".tar").rename(sub / "redroid-x86_64.oci.tar")
            Path(key + ".json").rename(sub / "redroid-x86_64.oci-build.json")
            sub.rename(runtime / name)
    result = subprocess.run([sys.executable, "-Bu", target / "scripts/python/linux_host.py", "install",
                             "--home", base, *sys.argv[2:]])
    if result.returncode != 0:
        sys.exit(result.returncode)
    _select(current, target)


if __name__ == "__main__":
    try:
        with Path("../deploy.lock").open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            apply(json.loads(sys.argv[1]))
    except RuntimeError as exc:
        print("ALAS_ERROR", exc)
        sys.exit(1)
