"""Fetch the public EN game bundle. Verify both payloads before exposing the file."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..config_sync import profile_lock
from ..console.files import ConsoleError, check

# The publisher-signed 9.4.3 client and expansion match the Google Play
# install independently read from an existing Android instance.
URL = "https://d.apkpure.net/b/XAPK/com.YoStarEN.AzurLane?versionCode=94003"
APK = "com.YoStarEN.AzurLane.apk"
OBB = "Android/obb/com.YoStarEN.AzurLane/main.94003.com.YoStarEN.AzurLane.obb"
APK_SHA = "fe203986f023ac6bebf5523a4d762e284ca07fff012508b440bc0f8c255c53f7"
OBB_SHA = "3b4a593d49afde7e988efd10491ad5c150707029e70cfdeda7bbd598f7462f2b"
APK_SIZE = 73676447
OBB_SIZE = 1895523709
SIZE = 1969205426
BLOCK = 64 << 20


def verify(path):
    check(path.stat().st_size == SIZE, "美服安装包长度不符。")
    with zipfile.ZipFile(path) as archive:
        check(sorted(archive.namelist()) == sorted([APK, OBB, "manifest.json"]),
              "美服下载包内容已变化，请选择本地安装包。")
        for name, size, expected in ((APK, APK_SIZE, APK_SHA), (OBB, OBB_SIZE, OBB_SHA)):
            info = archive.getinfo(name)
            check(info.file_size == size and not info.flag_bits & 1, "美服下载包已变化，请更换来源。")
            with archive.open(info) as data:
                check(hashlib.file_digest(data, "sha256").hexdigest() == expected,
                      "美服游戏或扩展包校验失败，请改用本地原版文件。")


def _range(curl, dest, start, length, stop):
    """A public HTTPS range, without credentials or user-configured curl options."""
    check(dest.resolve() == dest, "下载目录已重定向。")
    if stop.is_set() or (dest.is_file() and dest.stat().st_size == length):
        return
    args = [str(curl), "--disable", "--fail", "--silent", "--location", "--proto", "=https",
            "--proto-redir", "=https", "--max-redirs", "4", "--connect-timeout", "25",
            "--speed-limit", "1024", "--speed-time", "90", "--max-time", "1200",
            "--retry", "3", "--retry-all-errors", "--retry-delay", "3", "--max-filesize", str(length),
            "--range", f"{start}-{start + length - 1}", "--output", str(dest), "--write-out", "%{http_code}", URL]
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
        while process.poll() is None:
            if stop.wait(.5):
                process.kill()
                return
        if (process.returncode or process.stdout.read().strip() != b"206"
                or not dest.is_file() or dest.stat().st_size != length):
            stop.set()
            raise ConsoleError("APKPure 下载中断。已保留完整分段，可以重新点击下载，也可选择本地美服安装包。")


def _curl():
    if os.name == "nt":
        root = os.environ.get("SystemRoot")
        curl = Path(root) / "System32/curl.exe" if root else None
        check(curl and curl.is_file(), "没有找到 Windows 自带的 curl.exe，请使用本地美服安装包。")
        return curl
    curl = shutil.which("curl")
    check(curl, "运行主机缺少 curl，请安装 curl 或上传本地美服安装包。")
    return Path(curl)


def download(base, progress):
    target = base / "en-9.4.3.xapk"
    with profile_lock(target):
        if target.is_file():
            verify(target)
            return target
        curl = _curl()
        cache = base / ".en-94003"
        check(cache.resolve() == cache, "下载缓存路径不可用。")
        cache.mkdir(exist_ok=True)
        pieces = [(cache / f"{i:03d}.part", start, min(SIZE - start, BLOCK))
                  for i, start in enumerate(range(0, SIZE, BLOCK))]
        check(shutil.disk_usage(base).free > 2 * SIZE + (1 << 30), "下载美服完整安装包请预留 5 GB 空间。")
        stop = threading.Event()
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="alas-en-download") as pool:
            tasks = [pool.submit(_range, curl, path, start, length, stop) for path, start, length in pieces]
            try:
                while not all(task.done() for task in tasks):
                    if any(task.done() and task.exception() for task in tasks):
                        stop.set()
                    downloaded = sum(path.stat().st_size for path, _, _ in pieces if path.is_file())
                    progress(f"从 APKPure 下载美服 9.4.3 · {downloaded >> 20} / {SIZE >> 20} MB")
                    time.sleep(1)
                for task in tasks:
                    task.result()
            finally:
                stop.set()
        progress("核对美服游戏包和 OBB 数据")
        with tempfile.TemporaryDirectory(prefix=".en-", dir=base) as folder:
            temp = Path(folder) / target.name
            with temp.open("xb") as output:
                for path, _, _ in pieces:
                    with path.open("rb") as data:
                        shutil.copyfileobj(data, output, 1 << 20)
            try:
                verify(temp)
                os.replace(temp, target)
            finally:
                for path, _, _ in pieces:
                    path.unlink(missing_ok=True)
        return target
