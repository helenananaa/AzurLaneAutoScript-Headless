"""Native Linux host operations. Device and ALAS operations remain in their common adapters."""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import tempfile
from pathlib import Path
from zipfile import ZipFile

from ..console.files import ConsoleError, check
from ..console.service import ROOT
from . import emulators, host
from .install import run
from .sources import CN, OCI

PLATFORM = ("https://dl.google.com/android/repository/platform-tools_r37.0.3-linux.zip",
            "214548146cadb2ca3508143d8a1d4be4c59de5bb837253e3ede89ed74cf450d1")
MANAGER = ROOT / "scripts/wsl/manage-redroid-local-dev.sh"


def capabilities(sources, reserved):
    info = host.inspect_host("Linux", reserved)
    result = {**info, "available": [], "reasons": {}, "native": True,
              "locations": public_locations(sources.home)}
    if shutil.which("docker"):
        try:
            result["published"] = docker_endpoints()
        except (ConsoleError, ValueError, OSError):
            pass
    if platform.machine() != "x86_64":
        result["reasons"]["kvm"] = "当前系统镜像需要 x86_64。"
    elif not os.access("/dev/kvm", os.R_OK | os.W_OK):
        result["reasons"]["kvm"] = "无法访问 /dev/kvm，请检查虚拟化及当前用户的 kvm 组权限。"
    else:
        try:
            emulators.linux_sdk(sources, "Linux")
        except ConsoleError:
            result["kvmDownload"] = result["kvmImageDownload"] = True
        result["available"].append("kvm")
    reason = info["error"]
    if not reason and not (sources.artifact or sources.choices.get("enImage")):
        reason = "需要上传 Redroid 镜像或选择已部署的镜像目录。"
    if reason:
        result["reasons"]["redroid"] = reason
    else:
        result["available"].append("redroid")
    return result


def _extract(source, target, scratch, title, progress):
    from .packages import fetch
    path = scratch / source[0].rsplit("/", 1)[1]
    fetch(*source, path, 850 << 20, progress, title)
    with ZipFile(path) as archive:
        for member in archive.infolist():
            file = Path(archive.extract(member, target))
            if file.is_file() and (member.external_attr >> 16) & 0o111:
                file.chmod(0o755)
    path.unlink()


def prepare_adb(home, progress):
    base = home / "runtime"
    base.mkdir(parents=True, exist_ok=True)
    target = base / "platform-tools"
    if not target.exists():
        progress("从 Google 下载 Linux ADB")
        with tempfile.TemporaryDirectory(dir=base) as temp:
            stage = Path(temp)
            _extract(PLATFORM, stage, stage, "下载 ADB", progress)
            (stage / "platform-tools/adb").chmod(0o755)
            (stage / "platform-tools").rename(target)
    check(os.access(target / "adb", os.X_OK), "请检查 Linux ADB 的执行权限。")
    return target / "adb"


def prepare_sdk(sources, progress):
    from .packages import ANDROID_SDK, LINUX_EMULATOR
    try:
        return emulators.linux_sdk(sources, "Linux")
    except ConsoleError:
        pass
    base = sources.home / "runtime"
    target = base / "linux-sdk"
    check(not target.exists(), "Linux SDK 安装不完整，请检查目录。")
    prepare_adb(sources.home, progress)
    check(shutil.disk_usage(base).free > 6 << 30, "安装 Linux 模拟器需要 6 GB 可用空间。")
    with tempfile.TemporaryDirectory(dir=base) as temp:
        stage = Path(temp) / "sdk"
        progress("准备 Linux KVM 和系统镜像")
        shutil.copytree(base / "platform-tools", stage / "platform-tools")
        _extract(LINUX_EMULATOR, stage, Path(temp), "下载 Linux 模拟器", progress)
        name, sha, directory, label = ANDROID_SDK[-1]
        _extract(("https://dl.google.com/android/repository/" + name, sha), stage / directory,
                 Path(temp), "下载 " + label, progress)
        (stage / "emulator/emulator").chmod(0o755)
        check((stage / emulators.IMAGE / "system.img").is_file(), "Android 镜像不完整。")
        stage.rename(target)
    return emulators.linux_sdk(sources, "Linux")


def project(request, metadata, sources, cleanup, create):
    name = request["project_instance"]
    container = host.PROJECT_PREFIX + name
    if not create:
        raw = host.linux("Linux", *host.DOCKER, "container", "inspect", "--format", "{{json .Mounts}}", container)
        data = [row["Source"] for row in json.loads(raw)
                if row.get("Destination") == "/data" and row.get("Type") == "bind" and row.get("RW")]
        check(len(data) == 1 and Path(data[0]).name == name + "-data", "已有容器的数据卷身份不匹配。")
        request["userdata_path"] = data[0]
    check(request.get("userdata_path"), "请选择 Linux 数据目录。")
    cfg = dict(request, schema="alas-headless.runtime-config/v1", backend="redroid", host_class="linux-docker",
               container_engine="linux-docker", container_id=container, manager_script=str(MANAGER),
               image_manifest_digest=metadata["manifest_digest"], package=CN,
               component=CN + "/com.manjuu.azurlane.MainActivity", stop_container_on_cleanup=cleanup,
               unity_command_line="-force-gfx-st")
    if not create:
        from .device import backend_for
        backend_for(cfg).existing_project()
    return cfg


def create_project(runtime, metadata, progress):
    data = Path(runtime["userdata_path"])
    name = runtime["project_instance"]
    port = int(runtime["serial"].rsplit(":", 1)[1])
    check(data.is_absolute() and data.name == name + "-data" and data.resolve() == data
          and not data.exists() and not data.is_symlink(), "数据目录已存在或路径已改变。")
    check(host.port_free(port) and runtime["container_id"] == host.PROJECT_PREFIX + name
          and not any(row["port"] == port for row in host.containers("Linux").values()),
          "容器标识或 ADB 端口已变化，请刷新。")
    from ..linux_kernel_config import prepare as prepare_kernel_config
    archive = Path(runtime["project_artifact_directory"]) / (OCI + ".tar")
    kernel = prepare_kernel_config(data, runtime["image_manifest_digest"], archive)
    if kernel is not None:
        progress("已准备与当前内核匹配的只读 Android 配置")
    progress("正在创建 Linux Redroid，首次载入镜像需要一些时间")
    values = dict(CONTAINER=runtime["container_id"], IMAGE=runtime["image_manifest_digest"],
                  DATA_NAME=data.name, DATA=str(data), ADB_PORT=str(port), CONFIRM_IMMERSIVE="1",
                  OCI_TAR=str(archive), KERNEL_CONFIG=str(kernel or ""),
                  OCI_TAR_SHA256=metadata["archive"]["sha256"])
    env = {k: v for k, v in os.environ.items() if not k.startswith("ALAS_REDROID_LOCAL_")}
    env.update({"ALAS_REDROID_LOCAL_" + k: v for k, v in values.items()})
    run(["bash", MANAGER, "start"], ROOT,
        "Linux Redroid 创建失败，请检查 Binder 设备、Docker、镜像和数据盘剩余空间。", 420, env)


def locations(home):
    """The host chooses writable native data roots. Never accept a browser-supplied disk path."""
    import hashlib
    import psutil

    roots = [home / "disks", Path.home() / "Android"]
    for partition in psutil.disk_partitions():
        mount = Path(partition.mountpoint)
        if partition.fstype in ("ext4", "xfs", "btrfs", "zfs") and str(mount).startswith(("/mnt/", "/media/", "/srv/", "/data")):
            roots.append(mount / "alas-disks")
    result = {}
    for folder in roots:
        parent = folder if folder.exists() else folder.parent
        if not parent.is_dir() or folder.resolve() != folder or not os.access(parent, os.W_OK | os.X_OK):
            continue
        key = hashlib.sha256(str(folder).encode()).hexdigest()[:16]
        result[key] = folder
    return result


def public_locations(home):
    rows = []
    for token, path in locations(home).items():
        name = "主机数据目录" if path == home / "disks" else "~/Android" if path == Path.home() / "Android" else str(path)
        space = shutil.disk_usage(path if path.exists() else path.parent).free
        rows.append({"id": token, "label": f"{name} · {space >> 30} GB 可用"})
    return rows


def docker_endpoints(distro="Linux"):
    """Discover existing published Redroid endpoints without contacting or starting a guest."""
    raw = host.linux(distro, *host.DOCKER, "ps", "--filter", "publish=5555", "--format",
                     "{{.Names}} {{.Image}} {{.Ports}}")
    ports = set()
    for row in raw.splitlines():
        name, image, *published = row.split()
        if name.startswith(host.PROJECT_PREFIX) or "redroid" not in (name + image).lower():
            continue
        for port in re.findall(r"(?:127\.0\.0\.1|0\.0\.0\.0):(\d+)->5555/tcp\b", " ".join(published)):
            if 1024 <= int(port) <= 65535 and int(port) != host.ADB_PORT:
                ports.add("127.0.0.1:" + port)
    return sorted(ports)
