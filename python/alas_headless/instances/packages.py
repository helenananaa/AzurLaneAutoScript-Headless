"""Install signed game packages and the official scrcpy client from local or pinned sources."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
import urllib.request
import zipfile
from contextlib import contextmanager
from pathlib import Path

from ..console.files import ConsoleError, check
from ..console.service import ROOT
from . import device, emulators, en_download
from .install import run
from .sources import CN, EN, digest

# Original publisher releases verified during CN and EN qualification.
CN_SHA = "0530e2188fba8402fd912333245e7f6507d413c47e1ea5df06e2161ad33a7e5e"
EN_SHA = en_download.APK_SHA
CERT = {
    CN: "8d9975b308c79d52b1703900afe35f39afd5d40a4d01c8d29064288078a7af7d",
    EN: "0f58c16ce654f109515374682ca7ce595346b228627223e9e4c6a9a7978ffce9",
}
CN_URL = "https://pkg.biligame.com/games/blhx_9.8.3_202611161705_20261126_043553_abcf8.apk"
MIRROR_URL = "https://github.com/Genymobile/scrcpy/releases/download/v5.1/scrcpy-win64-v5.1.zip"
MIRROR_SHA = "c605b06a5875f54dcceecc499dcee0eca0e3102ecfacf738660c12dbcbdc78d4"
LINUX_EMULATOR = ("https://dl.google.com/android/repository/emulator-linux_x64-16970787.zip",
                  "a4405349d8a9c52136ab7861e5331dc40e85574bd91cb8889a298a2ff4c52e26")


def fetch(url, checksum, destination, limit, progress, title):
    sha = hashlib.sha256()
    request = urllib.request.Request(url, headers={"User-Agent": "ALAS-Headless"})
    with urllib.request.urlopen(request, timeout=60) as response, destination.open("xb") as stream:
        check(response.url.startswith("https://") and response.status == 200, "下载地址已变化，请重新检查来源。")
        total = int(response.headers.get("Content-Length") or 0)
        size = 0
        while block := response.read(1 << 20):
            size += len(block)
            check(size <= limit, "下载文件大小超过预期。")
            sha.update(block)
            stream.write(block)
            if size % (8 << 20) == 0:
                progress(f"{title} · {size >> 20} MB" + (f" / {total >> 20} MB" if total else ""))
    check(sha.hexdigest() == checksum, "下载文件与发布记录不符，未安装。请改用本地原版文件。")


# The packages are downloaded from Google on the user's machine. They are
# kept separate from any Unity or Android Studio installation.
ANDROID_SDK = (
    ("platform-tools_r37.0.3-win.zip", "89d108360a3bf2924d3bea837239edaccc22fd6ff5befd3787c4348a9fe4f09d", ".", "ADB"),
    ("emulator-windows_x64-16970787.zip", "d069eab462ea1da4a18e21b0887c4f95ea240ffba26a1760db056a6f1b0c0338",
     ".", "Windows 模拟器"),
    ("sys-img/android/x86_64-32_r02.zip", "909e42c2b1f0966bbe135db2bd2e5c54e9ca40c70cf414739cea653a9fe28f42",
     "system-images/android-32/default", "Android 12L 系统镜像"),
)


def _sdk(base, temp, progress):
    target = base / "sdk-32-16970787"
    if not target.exists():
        check(shutil.disk_usage(temp).free > 6 << 30, "准备 Android 环境需至少 6 GB 空间。")
        stage = temp / "sdk"
        for name, checksum, directory, label in ANDROID_SDK:
            path = temp / Path(name).name
            progress("正在下载 " + label)
            fetch("https://dl.google.com/android/repository/" + name, checksum, path,
                  800 << 20, progress, "下载 " + label)
            progress("正在准备 " + label)
            with zipfile.ZipFile(path) as archive:
                archive.extractall(stage / directory)
        stage.rename(target)
    check(all((target / file).is_file() for file in
              ("platform-tools/adb.exe", "emulator/emulator.exe", Path(emulators.IMAGE) / "system.img")),
          "本机 SDK 文件不完整，请在软件设置中重新指定 SDK。")
    return target


def download(sources, kind, progress):
    base = sources.home / "runtime"
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base, prefix=".cache-") as tmp:
        part = Path(tmp) / "download"
        try:
            if kind == "enGame":
                return en_download.download(base.resolve(), progress)
            if kind == "sdk":
                return _sdk(base, Path(tmp), progress)
            if kind == "game":
                target = base / "cn-9.8.3.apk"
                if target.is_file() and digest(target) == CN_SHA:
                    return target
                progress("从哔哩哔哩下载国服 9.8.3")
                fetch(CN_URL, CN_SHA, part, 3 << 30, progress, "下载国服安装包")
                os.replace(part, target)
                return target
            check(kind == "mirror", "未知安装来源。")
            result = base / "scrcpy-win64-v5.1"
            if not result.exists():
                progress("下载官方 scrcpy 5.1")
                fetch(MIRROR_URL, MIRROR_SHA, part, 80 << 20, progress, "下载登录窗口")
                with zipfile.ZipFile(part) as archive:
                    archive.extractall(tmp)
                (Path(tmp) / result.name).rename(result)
            check((result / "scrcpy.exe").is_file(), "登录窗口不完整，请重新选择 scrcpy。")
            return result / "scrcpy.exe"
        except (OSError, zipfile.BadZipFile) as exc:
            raise ConsoleError("下载未完成，请检查网络或选择本机文件重试。") from exc


def verify_signature(sources, apk, package):
    if digest(apk) == (CN_SHA if package == CN else EN_SHA):
        return
    sdk = emulators.sdk_root(sources)
    jars = sorted(sdk.glob("build-tools/*/lib/apksigner.jar")) if sdk else []
    java = emulators.java_home(sdk) if sdk else None
    if os.name == "posix" and (signer := shutil.which("apksigner")):
        command = [signer]
    else:
        check(jars and java, "校验其他版本需要 Android SDK Build Tools 和 Java。请在软件设置选择 SDK。")
        command = [java / "bin/java.exe", "-jar", jars[-1]]
    info = run([*command, "verify", "--print-certs", apk],
               ROOT, "Android 安装包验签失败。", 180, capture=True)
    certificates = re.findall(rb"Signer #\d+ certificate SHA-256 digest: ([0-9a-fA-F]{64})", info)
    check([value.decode().lower() for value in certificates] == [CERT[package]],
          "安装包签名与所选客户端不一致。请选择原版安装包。")


def _copy_member(archive, member, target):
    with archive.open(member) as source, target.open("xb") as out:
        shutil.copyfileobj(source, out, 1 << 20)


@contextmanager
def unpack(path, package):
    """Avoid extracting arbitrary member names, and never execute installer wrappers."""
    check(path and path.is_file(), "请先选择安装包或从另一台设备导入。")
    if path.suffix.lower() == ".apk":
        yield [path], []
        return
    check(path.suffix.lower() in (".xapk", ".apks"), "请选择 APK、XAPK 或 APKS。")
    with tempfile.TemporaryDirectory(prefix="alas-apk-") as tmp, zipfile.ZipFile(path) as archive:
        apks, obbs = [], []
        members = [m for m in archive.infolist() if m.filename.lower().endswith((".apk", ".obb"))]
        check(0 < len(members) <= 100 and sum(m.file_size for m in members) <= 12 << 30,
              "分包数量或大小异常。")
        for i, member in enumerate(members):
            name = member.filename.split("/")[-1]
            if name.lower().endswith(".obb"):
                check(re.fullmatch(r"(main|patch)\.\d+\." + re.escape(package) + r"\.obb", name), "OBB 与客户端不符。")
                output = Path(tmp) / name
                obbs.append(output)
            else:
                output = Path(tmp) / f"part-{i}.apk"
                apks.append(output)
            _copy_member(archive, member, output)
        check(apks, "压缩包里没有可安装的 APK。")
        yield apks, obbs


def version(backend):
    result = backend._adb("game-version", ("shell", "dumpsys", "package", backend.package), timeout_seconds=15)
    match = re.search(r"\bversionCode=(\d+)", result.stdout)
    check(result.succeeded and match, "请确认设备上已安装游戏。")
    return match[1]


def push_obb(backend, path, progress):
    package = backend.package
    check(path.is_file() and re.fullmatch(r"(main|patch)\." + version(backend) + r"\." + re.escape(package) + r"\.obb",
                                          path.name), "OBB 版本或包名不一致。")
    directory = "/sdcard/Android/obb/" + package
    dest = f"{directory}/{path.name}"
    progress("核对游戏数据包")
    sha = digest(path)
    if package == EN and path.name.startswith("main.94003."):
        check(sha == en_download.OBB_SHA,
              "美服 OBB 校验失败，请选择匹配的原始数据包。")
    previous = backend._adb("existing-obb", ("shell", "sha256sum", dest), timeout_seconds=120)
    if previous.succeeded:
        check(previous.stdout.split()[0] == sha, "已有不同版本的 OBB，保留设备原文件。")
        return
    check(backend._adb("obb-folder", ("shell", "mkdir", "-p", directory), mutating=True).succeeded,
          "无法写入 Android/obb，请检查存储权限。")
    progress("安装游戏数据包")
    temp = dest + ".alas-part"
    check(backend._adb("obb-transfer", ("push", str(path), temp), timeout_seconds=600, mutating=True).succeeded,
          "数据包传输失败，请检查 ADB 和可用空间。")
    checked = backend._adb("obb-verify", ("shell", "sha256sum", temp), timeout_seconds=180)
    check(checked.succeeded and checked.stdout.split()[0] == sha, "设备上的数据包不完整，请重试。")
    check(backend._adb("obb-commit", ("shell", "mv", "-n", temp, dest), mutating=True).succeeded,
          "数据包保存失败，请关闭游戏后重试。")


def install(sources, backend, progress, *, files=None, obbs=None):
    package = backend.package
    check(package in CERT and not device.current_pid(backend), "请先关闭该实例的游戏，再安装或更新。")
    if files is None:
        path = sources.game if package == CN else Path(sources.choices.get("enGame") or "")
        with unpack(path, package) as (apks, assets):
            if package == EN and not assets and sources.choices.get("obb"):
                assets.append(Path(sources.choices["obb"]))
            return install(sources, backend, progress, files=apks, obbs=assets)
    check(sources.python, "请先准备运行环境。")
    progress("核对游戏包名、原始签名和架构")
    architectures = set()
    for path in files:
        device.validate_apk(sources.python, path, package)
        verify_signature(sources, path, package)
        with zipfile.ZipFile(path) as archive:
            architectures.update(n.split("/")[1] for n in archive.namelist()
                                 if n.startswith("lib/") and n.endswith("/libil2cpp.so"))
    abi = backend._adb("device-abi", ("shell", "getprop", "ro.product.cpu.abilist"))
    check(abi.succeeded and architectures.intersection(abi.stdout.strip().split(",")),
          "游戏架构和 Android 不匹配，请更换安装包或使用支持 ARM64 转译的镜像。")
    previous = device.package_path(backend, package)
    flag = "-r" if previous else "-R"
    command = "install" if len(files) == 1 else "install-multiple"
    progress("更新游戏并保留数据" if previous else "安装游戏")
    result = backend._adb("game-install", (command, flag, *(str(path) for path in files)),
                          mutating=True, timeout_seconds=900)
    check(result.succeeded and "Success" in result.stdout and device.package_path(backend, package),
          "安装失败，请检查游戏版本、文件完整性和磁盘空间。没有卸载已有游戏。")
    for obb in obbs or ():
        push_obb(backend, obb, progress)
    return version(backend)


def transfer_game(sources, origin, target, progress):
    """Only the published APK, splits and an optional expansion. No account data."""
    check(origin.serial != target.serial and origin.package == target.package, "请选择同一客户端的其他实例。")
    package = target.package
    info = origin._adb("source-package", ("shell", "pm", "path", package))
    paths = [p.removeprefix("package:").strip() for p in info.stdout.splitlines() if p.startswith("package:")]
    check(info.succeeded and paths and all(re.fullmatch(r"/data/app/[\w.+~=/\-]+\.apk", p) and ".." not in p
                                          for p in paths), "来源设备未安装该游戏。")
    with tempfile.TemporaryDirectory(prefix="alas-transfer-") as folder:
        files, assets = [], []
        def pull(remote, local):
            check(origin._adb("copy-game", ("pull", remote, str(local)), timeout_seconds=900).succeeded,
                  "读取安装文件失败，请检查来源设备和 ADB。")
        for i, path in enumerate(sorted(paths, key=lambda p: not p.endswith("/base.apk"))):
            progress(f"读取游戏安装包 {i+1} / {len(paths)}")
            apk = Path(folder) / f"game-{i}.apk"
            pull(path, apk)
            files.append(apk)
        if package == EN:
            name = f"main.{version(origin)}.{package}.obb"
            remote = f"/sdcard/Android/obb/{package}/{name}"
            if origin._adb("check-obb", ("shell", "test", "-f", remote)).succeeded:
                progress("读取美服 OBB 数据包")
                pull(remote, Path(folder) / name)
                assets.append(Path(folder) / name)
        return install(sources, target, progress, files=files, obbs=assets)
