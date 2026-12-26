"""Local Android discovery and WSL Project creation. The Windows manager owns containers."""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import sys
from pathlib import Path

from ..console.files import ConsoleError, check
from .install import run
from .sources import CN, MANAGER, OCI, digest, image_identity

NATIVE = sys.platform == "linux"
PROJECT_PREFIX = "alas-redroid-linux-" if NATIVE else "alas-redroid-wsl-"
ADB_PORT = 5037
WSL = "wsl.exe"
DOCKER = ("docker", "--host", "unix:///var/run/docker.sock")
NO_DOCKER = "无法连接该发行版内的 Docker。请启动 Docker 服务，并确认当前 Linux 用户可以访问本地 Docker。"


def endpoint(value: str):
    serial = value.strip().replace("localhost:", "127.0.0.1:")
    match = re.fullmatch(r"(127\.0\.0\.1:|emulator-)([1-9][0-9]{0,4})", serial)
    check(match and 1024 <= int(match[2]) <= 65535 and int(match[2]) != ADB_PORT,
          "请输入本机 ADB 地址，如 127.0.0.1:5555 或 emulator-5554。")
    return serial


def devices(adb):
    check(adb, "请先准备运行环境或选择 adb.exe。")
    raw = run([adb, "-P", str(ADB_PORT), "devices"], adb.parent, "ADB 扫描失败，请检查 adb.exe 与本机 ADB 服务。",
              12, capture=True)
    output = {}
    for line in raw.decode("utf-8", "replace").splitlines():
        parts = line.strip().split()
        if len(parts) != 2 or parts[1] not in ("device", "offline", "unauthorized"):
            continue
        try:
            output[endpoint(parts[0])] = parts[1]
        except ConsoleError:
            continue
    return [{"serial": serial, "state": state} for serial, state in output.items()]


def distros():
    if NATIVE:
        return ["Linux"]
    if not shutil.which(WSL):
        return []
    raw = run([WSL, "--list", "--quiet"], MANAGER.parent, "读取 WSL 失败，请先安装 WSL 2 和 Ubuntu。", 12, capture=True)
    names = raw.decode("utf-16-le" if b"\x00" in raw else "utf-8", "ignore").lstrip("\ufeff")
    return [name.strip() for name in names.splitlines()
            if re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}", name.strip())
            and not name.strip().lower().startswith(("docker-desktop", "alas-android-build"))]


def linux(distro, *args, error=NO_DOCKER):
    if NATIVE:
        check(distro == "Linux", "此设备不属于当前 Linux 主机。")
        return run(args, Path.home(), error, 25, capture=True).decode("utf-8").strip()
    return run([WSL, "-d", distro, "--exec", *args], MANAGER.parent, error, 25, capture=True).decode("utf-8").strip()


def containers(distro):
    rows = linux(distro, *DOCKER, "ps", "-a", "--filter", "name=" + PROJECT_PREFIX, "--format", "{{.Names}}")
    names = [line for line in rows.splitlines() if re.fullmatch(PROJECT_PREFIX + r"[a-z][a-z0-9-]{0,47}", line)]
    if not names:
        return {}
    # A stopped container has no published ports in 'docker ps'. Its reserved port is still in HostConfig.
    fields = "{{.Name}} {{.State.Status}} {{json .HostConfig.PortBindings}}"
    if NATIVE:
        fields += '\t{{.Config.Image}}\t{{with .Config.Labels}}{{index . "io.github.alas-headless.runtime"}}{{end}}'
    raw = linux(distro, *DOCKER, "container", "inspect", "--format", fields, *names)
    result = {}
    for line in raw.splitlines():
        info, _, image = line.partition("\t")
        name, state, ports = info.split(" ", 2)
        bindings = (json.loads(ports) or {}).get("5555/tcp") or []
        if len(bindings) != 1 or bindings[0].get("HostIp") != "127.0.0.1":
            continue
        port = int(bindings[0]["HostPort"])
        row = {"port": port, "state": state}
        if NATIVE:
            digest, _, label = image.partition("\t")
            if label in ("redroid-wsl", "redroid-linux") and re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                row["dockerDigest"] = digest
        result[name.removeprefix("/" + PROJECT_PREFIX)] = row
    return result


def port_free(port):
    if not 1024 <= port <= 65535 or port == ADB_PORT:
        return False
    try:
        with socket.socket() as sock:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("127.0.0.1", port))
            return True
    except OSError:
        return False


def inspect_host(distro, reserved=()):
    names = distros()
    check(names, "未找到可用的 WSL 发行版。请先安装 WSL 2 和 Ubuntu，或连接已有 Android。")
    distro = distro or ("Ubuntu-22.04" if "Ubuntu-22.04" in names else names[0])
    check(distro in names, "发行版已变化，请重新检测。")
    result = {"distros": names, "distro": distro, "projects": [], "port": 0, "error": ""}
    try:
        check(NATIVE or shutil.which("pwsh.exe"), "请先安装 PowerShell 7。")
        check(linux(distro, "uname", "-m") == "x86_64", "托管 Redroid 需要 x86_64 Linux。")
        linux(distro, "grep", "-qw", "binder", "/proc/filesystems",
              error="内核未启用 Binder，请使用支持 Binder 的内核或连接已有 Android。")
        if NATIVE:
            linux(distro, *DOCKER, "info", "--format", "{{.OSType}}")
        else:
            linux(distro, "systemctl", "is-active", "--quiet", "docker")
        projects = containers(distro)
        result["projects"] = [{"name": name, **value} for name, value in sorted(projects.items())]
        busy = set(reserved) | {entry["port"] for entry in projects.values()}
        result["port"] = next((p for p in range(5556, 65536, 2) if p not in busy and port_free(p)), 0)
        check(result["port"], "本机没有可用的 ADB 端口。")
    except ConsoleError as exc:
        result["error"] = str(exc)
    return result


def external_config(serial, adb, package=CN):
    serial = endpoint(serial)
    return {
        "schema": "alas-headless.runtime-config/v1", "backend": "external-adb",
        "serial": serial, "package": package, "component": package + "/com.manjuu.azurlane.MainActivity",
        "host_class": "linux-local-android" if NATIVE else "windows-local-android", "adb": str(adb), "adb_server_port": ADB_PORT,
        "connect_transport": ":" in serial, "unity_command_line": "-force-gfx-st",
        "launch_game": True, "allow_game_restart": True, "manage_angle_routing": False,
    }


def manager(runtime, action):
    check(action in ("Config", "Start", "Stop"), "不支持的实例操作")
    check(MANAGER.is_file() and Path(runtime["manager_script"]).resolve() == MANAGER.resolve(),
          "实例管理器位置已变化，请重新选择本项目的运行环境。")
    shell = shutil.which("pwsh.exe")
    check(shell, "请先安装 PowerShell 7。")
    args = [shell, "-NoProfile", "-NonInteractive", "-File", MANAGER, "-Profile", "Project",
            "-Distro", runtime["distro"], "-ProjectArtifactDirectory", runtime["project_artifact_directory"],
            "-ProjectInstance", runtime["project_instance"], "-ProjectAdbPort", runtime["serial"].split(":")[1],
            "-Action", action]
    user_data = runtime.get("userdata_path")
    if user_data and not user_data.endswith("/.local/share/alas-redroid/" + runtime["project_instance"] + "-data"):
        args += ["-ProjectDataPath", user_data]
    env = dict(os.environ, PATH=str(Path(runtime["adb"]).parent) + os.pathsep + os.environ.get("PATH", ""))
    return run(args, MANAGER.parent, "Redroid 管理器执行失败，请检查 Docker、Binder、镜像、端口及数据目录。",
               600 if action == "Start" else 90, env, capture=True)


def project_config(sources, distro, name, port, cleanup, *, create, data_root=None):
    host = inspect_host(distro)
    check(not host["error"], host["error"])
    check(re.fullmatch(r"[a-z][a-z0-9-]{0,47}", name), "实例标识无效。")
    match = next((p for p in host["projects"] if p["name"] == name), None)
    if create:
        check(not match and not any(p["port"] == port for p in host["projects"]) and port_free(port),
              "ADB 端口或容器名已被占用，请重新检测。")
    else:
        check(match and match["port"] == port, "所选 Redroid 已变化，请重新检测。")
    # Use the retained Docker image only for a previously created Linux
    # project. Re-read its digest here instead of trusting a browser value.
    installed = match.get("dockerDigest") if NATIVE and not create else None
    if installed:
        metadata = {"manifest_digest": installed}
    else:
        check(sources.artifact, "请选择 Redroid 镜像目录。")
        metadata = image_identity(sources.artifact)
    request = {"project_instance": name, "serial": f"127.0.0.1:{port}", "distro": host["distro"],
               "manager_script": str(MANAGER), "project_artifact_directory": None if installed else str(sources.artifact),
               "adb": str(sources.adb)}
    if data_root:
        check(re.fullmatch(r"/[a-zA-Z0-9_./+-]+", data_root) and ".." not in data_root.split("/"),
              "请选择 WSL 内的英文目录。")
        fs = linux(distro, "findmnt", "-n", "-o", "FSTYPE", "--target", data_root, error="无法确认数据盘文件系统。")
        check(fs in ("ext4", "xfs", "btrfs", "tmpfs"), "Redroid 需要 Linux 文件系统，请使用发行版内的目录。")
        request["userdata_path"] = data_root.rstrip("/") + "/" + name + "-data"
    if NATIVE:
        from .linux import project
        return project(request, metadata, sources, cleanup, create)
    value = json.loads(manager(request, "Config").decode("utf-8-sig"))
    check(all(value.get(k) == v for k, v in request.items() if k != "adb")
          and value["image_manifest_digest"] == metadata["manifest_digest"]
          and value["container_id"] == "alas-redroid-wsl-" + name and value["package"] == CN,
          "管理器返回的镜像或实例与选择不一致。")
    value.update(adb=str(sources.adb), powershell="pwsh.exe", stop_container_on_cleanup=cleanup,
                 unity_command_line="-force-gfx-st")
    return value


def first_start(runtime, progress):
    """Called only for a new, randomly named profile. Never substitute a different container."""
    check(runtime["distro"] in distros(), "找不到此实例的 WSL 发行版。")
    projects = containers(runtime["distro"])
    if runtime["project_instance"] in projects:
        # A previous start may have finished after a timeout. The backend rechecks its full identity.
        return
    check(runtime.get("project_artifact_directory"), "已有容器已移除，请重新检测。不会自动重建。")
    image = Path(runtime["project_artifact_directory"])
    identity = image_identity(image)
    progress("校验 Redroid 镜像")
    check(identity["manifest_digest"] == runtime["image_manifest_digest"] and
          digest(image / (OCI + ".tar")) == identity["archive"]["sha256"], "镜像身份或 SHA-256 校验失败。")
    if NATIVE:
        from .linux import create_project
        create_project(runtime, identity, progress)
        return
    actual = json.loads(manager(runtime, "Config").decode("utf-8-sig"))
    check(all(runtime[k] == actual[k] for k in ("serial", "container_id", "userdata_path", "image_manifest_digest")),
          "实例路径或镜像已变化，未创建容器。")
    port = int(runtime["serial"].split(":")[1])
    check(not any(p["port"] == port for p in projects.values()) and port_free(port),
          "端口已被占用，请在实例设置中更改端口。")
    linux(runtime["distro"], "test", "!", "-e", runtime["userdata_path"], error="数据目录已存在，请新建独立实例。")
    progress("正在创建并启动 Redroid，首次载入镜像需要一些时间")
    manager(runtime, "Start")
