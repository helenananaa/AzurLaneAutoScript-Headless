"""Read-only kernel configuration for the project's Android 14 images on generic Linux.

Android's native Debug.isVmapStack() requires libkernelconfigs to read the running
kernel's Kconfig. Some distributions supply only /boot/config-$(uname -r). Keep
the original OCI and userdata untouched. For the two exact project builds below,
give the two statically linked readers a mountable file name of equal length in
private copies. Keep all code and config checks intact. Never guess kernel flags.
"""

from __future__ import annotations

import gzip
import hashlib
import os
import platform
import tarfile
import tempfile
from pathlib import Path

from .console.files import ConsoleError, check

IMAGES = {
    "sha256:2e6e03e3ef33c08acf91a13b1cd9cc4a6a5d33d2d579511760c85ea7bb6c8e5a",
    "sha256:22f52838d6adc545eb9cd396a0b66372532315550f1fcd83aa7ff0a78809bfbc",
}
SYSTEM_LAYER = "blobs/sha256/be628db2765b89b4f7bdf3cfd0184f59e5ac4628501f2120d36ff004706ac691"
# Original and derived SHA-256. A different build needs its own compatibility evidence.
LIBRARIES = {
    "libandroid_runtime.so": ("d0dd2b4e3af3e53270202a74517a9299820a6978af5b9a1ab950b2362a9181e1",
                              "ea859e4b5e74c4710eed77126925d01282994ea9f9ec99df119cca07ceef9c0d"),
    "libvintf.so": ("83acb899cde1396f76f8d5e790b9dd33c8317cbfddd576865bf1ee20c9eba7bb",
                    "c999989369d24dc7ab14afa5c9236cba44c0471a1bb5cc3894b5411463509e88"),
}
LABEL = "io.github.alas-headless.kernel-config"
MODE = "boot-v1"
MOUNTS = {"kernel.gz": "/system/kcfg.gz", **{name: "/system/lib64/" + name for name in LIBRARIES}}
CONFIG_ERROR = "缺少当前内核的 /proc/config.gz 或对应的 /boot/config 文件，请使用支持内核配置读取的系统。"
INTEGRITY_ERROR = "Android 内核配置适配文件与镜像不匹配，请检查实例目录和镜像版本。"


def kernel_source():
    if os.access("/proc/config.gz", os.R_OK):
        return None
    source = Path("/boot") / ("config-" + platform.release())
    check(source.is_file() and source.resolve() == source, CONFIG_ERROR)
    info = source.stat()
    check(info.st_uid == 0 and not info.st_mode & 0o022 and 0 < info.st_size <= 4 << 20
          and os.access(source, os.R_OK), CONFIG_ERROR)
    return source


def directory(data):
    return data.with_name(data.name + "-kernel")


def _write_config(folder, raw):
    check(b"CONFIG_" in raw and len(raw) <= 4 << 20, CONFIG_ERROR)
    with tempfile.TemporaryDirectory(dir=folder) as staging:
        path = Path(staging) / "kernel.gz"
        path.write_bytes(gzip.compress(raw, mtime=0))
        path.chmod(0o644)
        path.replace(folder / "kernel.gz")


def _readers(archive, folder):
    old, new = b"/proc/config.gz\x00", b"/system/kcfg.gz\x00"
    with tarfile.open(archive, "r:") as image:
        with tarfile.open(fileobj=image.extractfile(SYSTEM_LAYER), mode="r:") as layer:
            for name, (before, after) in LIBRARIES.items():
                entry = layer.getmember("./system/lib64/" + name)
                check(entry.isfile() and entry.size <= 4 << 20, INTEGRITY_ERROR)
                raw = layer.extractfile(entry).read()
                check(hashlib.sha256(raw).hexdigest() == before and raw.count(old) == 1, INTEGRITY_ERROR)
                derived = raw.replace(old, new)
                check(len(derived) == len(raw) and hashlib.sha256(derived).hexdigest() == after, INTEGRITY_ERROR)
                path = folder / name
                path.write_bytes(derived)
                path.chmod(0o644)


def _validate_files(folder):
    check(folder.resolve() == folder and folder.is_dir(), INTEGRITY_ERROR)
    for name in MOUNTS:
        path = folder / name
        check(path.is_file() and not path.is_symlink() and path.stat().st_size <= 4 << 20, INTEGRITY_ERROR)
        if name in LIBRARIES:
            check(hashlib.sha256(path.read_bytes()).hexdigest() == LIBRARIES[name][1], INTEGRITY_ERROR)


def prepare(data: Path, image: str, archive: Path):
    source = kernel_source()
    if not source:
        return None
    check(image in IMAGES, "此版本的镜像尚不支持从 /boot 读取内核配置，请使用带 /proc/config.gz 的主机。")
    folder = directory(data)
    folder.parent.mkdir(parents=True, exist_ok=True)
    check("," not in str(folder) and not folder.is_symlink(), INTEGRITY_ERROR)
    if not folder.exists():
        try:
            with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
                stage = Path(tmp) / "overlay"
                stage.mkdir(mode=0o700)
                _readers(archive, stage)
                _write_config(stage, source.read_bytes())
                stage.rename(folder)
        except (KeyError, tarfile.TarError, OSError) as exc:
            raise ConsoleError(INTEGRITY_ERROR) from exc
    _validate_files(folder)
    return folder


def verify(info, data: Path, image: str, *, starting=False):
    """Recheck all three immutable bind mounts before every native lifecycle operation."""
    mode = (info.get("Config", {}).get("Labels") or {}).get(LABEL)
    mounts = [m for m in info.get("Mounts", []) if m.get("Destination") in MOUNTS.values()]
    if mode is None and not mounts:
        return
    check(mode == MODE and image in IMAGES and len(mounts) == len(MOUNTS), INTEGRITY_ERROR)
    folder = directory(data)
    _validate_files(folder)
    for name, target in MOUNTS.items():
        check(any(m.get("Destination") == target and m.get("Source") == str(folder / name)
                  and m.get("Type") == "bind" and m.get("RW") is False for m in mounts), INTEGRITY_ERROR)
    running = info["State"]["Running"]
    if not starting and not running:
        return
    source = kernel_source()
    if source is None:
        # A kernel upgrade may have added IKCONFIG, but this container still uses its bind mounts.
        with gzip.open("/proc/config.gz", "rb") as f:
            config = f.read((4 << 20) + 1)
    else:
        config = source.read_bytes()
    check(b"CONFIG_" in config and len(config) <= 4 << 20, CONFIG_ERROR)
    with gzip.open(folder / "kernel.gz", "rb") as f:
        current = f.read(len(config) + 1)
    if config != current:
        check(starting and not running, "运行内核配置已变化，请检查 Linux 主机及实例状态。")
        _write_config(folder, config)
