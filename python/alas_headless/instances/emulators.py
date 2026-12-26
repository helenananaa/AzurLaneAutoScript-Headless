"""Discovery and lifecycle for local Android instances, without any ALAS profile."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from ..console.files import ConsoleError, check
from ..console.service import ROOT
from . import host
from .install import run
from .sources import first_file

AVD_SCRIPT = ROOT / "scripts/windows/start-android-image-foundation-avd.ps1"
IMAGE = "system-images/android-32/default/x86_64"


def mumu_manager(sources):
    candidates = [sources.choices.get("mumu"), shutil.which("MuMuManager.exe")]
    for executable in (sources.adb, shutil.which("adb.exe")):
        if executable:
            candidates.append(Path(executable).parent / "MuMuManager.exe")
    if os.name == "nt":
        import winreg

        for key in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\MuMuPlayer",
                    r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\MuMuPlayer"):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as reg:
                    candidates.append(Path(winreg.QueryValueEx(reg, "InstallLocation")[0]) / "nx_main/MuMuManager.exe")
            except OSError:
                pass
    return first_file(*candidates)


def mumu_list(manager):
    if not manager:
        return []
    raw = run([manager, "info", "-v", "all"], manager.parent, "无法读取 MuMu，检查多开器版本。", 10, capture=True)
    values = json.loads(raw.decode("utf-8-sig", "replace"))
    records = values.values() if isinstance(values, dict) else values
    result = []
    for row in records:
        if not isinstance(row, dict) or not str(row.get("index", "")).isdigit():
            continue
        index = int(row["index"])
        port = str(row.get("adb_port", ""))
        address = "127.0.0.1:" + port if port.isdigit() and 1024 <= int(port) <= 65535 else ""
        result.append({"index": index, "name": str(row.get("name") or f"MuMu {index}")[:64],
                       "serial": address, "online": row.get("player_state") == "start_finished",
                       "version": str(row.get("android_version") or ""), "created": str(row.get("created_timestamp") or "")})
    return result


def mumu_record(item):
    match = next((row for row in mumu_list(Path(item["manager"])) if row["index"] == item["index"]), None)
    check(match and (not item.get("created") or item["created"] == match["created"]),
          "MuMu 实例已删除或重建，请重新选择。")
    return match


def sdk_root(sources):
    candidates = [sources.choices.get("sdk"), os.getenv("ANDROID_SDK_ROOT"), os.getenv("ANDROID_HOME"),
                  sources.home / "runtime/sdk"]
    if sources.adb:
        candidates.append(sources.adb.parent.parent)
    if os.environ.get("LOCALAPPDATA"):
        candidates.append(Path(os.environ["LOCALAPPDATA"]) / "Android/Sdk")
    for candidate in candidates:
        if candidate and (Path(candidate) / ("platform-tools/adb" if host.NATIVE else "platform-tools/adb.exe")).is_file():
            return Path(candidate).resolve()


def java_home(sdk):
    java = first_file(sdk.parent / "OpenJDK/bin/java.exe",
                      Path(os.environ["JAVA_HOME"]) / "bin/java.exe" if os.getenv("JAVA_HOME") else None,
                      Path(os.getenv("ProgramFiles", "C:/Program Files")) / "Android/Android Studio/jbr/bin/java.exe",
                      shutil.which("java"))
    return java.parent.parent if java else None


def windows_ready(sdk):
    check(sdk and (sdk / "emulator/emulator.exe").is_file(), "未找到 Windows Android Emulator，请选择 Android SDK。")
    check((sdk / IMAGE / "system.img").is_file(), "Android SDK 缺少 API 32 默认版 x86_64 镜像。")
    check(shutil.which("pwsh.exe"), "请安装 PowerShell 7。")
    response = run([sdk / "emulator/emulator.exe", "-accel-check"], sdk, "Windows 硬件加速不可用。", 15, capture=True)
    check(re.search(rb"(?m)^0\s*$", response), "请检查固件虚拟化和 Windows 虚拟机监控程序平台。")


def native_sdk(sources):
    """Identify a complete SDK, whether provisioned through SSH or already on the Linux host."""
    choices = [sources.choices.get("kvm"), sources.home / "runtime/linux-sdk",
               os.getenv("ANDROID_SDK_ROOT"), os.getenv("ANDROID_HOME"),
               Path.home() / "Android/Sdk", Path.home() / "Android/sdk", "/opt/android-sdk"]
    for candidate in choices:
        if not candidate:
            continue
        root = Path(candidate)
        if (root.is_absolute() and (root / IMAGE / "system.img").is_file()
                and all((root / exe).is_file() and os.access(root / exe, os.X_OK)
                        for exe in ("emulator/emulator", "platform-tools/adb"))):
            return root.resolve()


def linux_sdk(sources, distro):
    if host.NATIVE:
        sdk = native_sdk(sources)
        check(sdk, "Linux 缺少 Android SDK、模拟器或 Android 12L x86_64 镜像。")
        return str(sdk)
    home = host.linux(distro, "printenv", "HOME", error="无法读取 WSL 用户目录。")
    paths = [f"{home}/Android/Sdk", f"{home}/Android/sdk", "/opt/android-sdk"]
    if value := sources.choices.get("kvm"):
        paths.insert(0, wsl_path(value, distro))
    for sdk in paths:
        try:
            host.linux(distro, "test", "-x", sdk + "/emulator/emulator", error="缺少 Linux 模拟器。")
            host.linux(distro, "test", "-x", sdk + "/platform-tools/adb", error="缺少 Linux 平台工具。")
            host.linux(distro, "test", "-f", sdk + "/" + IMAGE + "/system.img", error="缺少 x86_64 系统镜像。")
            return sdk
        except ConsoleError:
            continue
    raise ConsoleError("WSL 缺少 Linux Android SDK、Emulator 或 API 32 x86_64 镜像。")


def wsl_path(folder, distro):
    if host.NATIVE:
        return str(Path(folder).resolve())
    path = str(folder).replace("\\", "/")
    for host_name in ("wsl.localhost", "wsl$"):
        prefix = "//" + host_name + "/" + distro + "/"
        if path.casefold().startswith(prefix.casefold()):
            return "/" + path[len(prefix):]
    check(not path.startswith("//"), "请选择当前 WSL 发行版的目录。")
    return host.linux(distro, "wslpath", "-a", "-u", path, error="WSL 无法访问选择的目录。")


def windows_acceleration():
    if os.name != "nt" or not shutil.which("pwsh.exe"):
        return False
    import ctypes

    try:
        whp = ctypes.WinDLL("WinHvPlatform.dll", winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
        enabled, written = ctypes.c_int(), ctypes.c_uint()
        result = whp.WHvGetCapability(0, ctypes.byref(enabled), ctypes.sizeof(enabled), ctypes.byref(written))
        return result == 0 and written.value == ctypes.sizeof(enabled) and enabled.value == 1
    except (AttributeError, OSError):
        return False


def capabilities(sources, distro="", reserved=()):
    if host.NATIVE:
        from .linux import capabilities as native_capabilities
        return native_capabilities(sources, reserved)
    result = {"available": [], "reasons": {}, "distros": [], "distro": "", "projects": []}
    try:
        windows_ready(sdk_root(sources))
        result["available"].append("avd")
    except (OSError, ConsoleError) as exc:
        sdk = sdk_root(sources)
        if windows_acceleration() and not (sdk and (sdk / IMAGE / "system.img").is_file()
                                           and (sdk / "emulator/emulator.exe").is_file()):
            result["available"].append("avd")
            result["sdkDownload"] = True
        else:
            result["reasons"]["avd"] = str(exc)
    try:
        names = host.distros()
        result["distros"] = names
        check(names, "未安装可用的 WSL 2 发行版。")
        distro = distro or ("Ubuntu-22.04" if "Ubuntu-22.04" in names else names[0])
        check(distro in names, "请选择本机发行版。")
        result["distro"] = distro
        check("microsoft" in host.linux(distro, "uname", "-r", error="无法启动 WSL。").lower(),
              "请检查 WSL 2 运行环境。")
    except (ConsoleError, OSError) as exc:
        result["reasons"].update(redroid=str(exc), kvm=str(exc))
        return result
    try:
        host.linux(distro, "test", "-w", "/dev/kvm", error="当前发行版没有可用的 /dev/kvm，请检查嵌套虚拟化和 kvm 权限。")
        try:
            linux_sdk(sources, distro)
        except ConsoleError:
            sdk = sdk_root(sources)
            result["kvmImageDownload"] = not (sdk and (sdk / IMAGE / "system.img").is_file())
            result["kvmDownload"] = True
        result["available"].append("kvm")
    except (ConsoleError, OSError) as exc:
        result["reasons"]["kvm"] = str(exc)
    try:
        info = host.inspect_host(distro, reserved)
        check(not info["error"], info["error"])
        result.update(projects=info["projects"], port=info["port"])
        # Offer already published WSL ports without taking over the container.
        from .linux import docker_endpoints
        try:
            result["published"] = docker_endpoints(distro)
        except (ConsoleError, OSError):
            pass
        check(sources.artifact or sources.choices.get("enImage"), "请先选择已构建的 Redroid 镜像。")
        result["available"].append("redroid")
    except (ConsoleError, OSError) as exc:
        result["reasons"]["redroid"] = str(exc)
    return result


def prepare_kvm(sources, distro, progress):
    if host.NATIVE:
        from .linux import prepare_sdk
        return prepare_sdk(sources, progress)
    try:
        linux_sdk(sources, distro)
        return
    except ConsoleError:
        pass
    from .packages import LINUX_EMULATOR, fetch
    from tempfile import TemporaryDirectory
    from zipfile import ZipFile

    sdk = sdk_root(sources)
    check(sdk and (sdk / IMAGE / "system.img").is_file(), "请先选择 Linux SDK 或带 API 32 系统镜像的 Windows SDK。")
    target = sources.home / "runtime/linux-sdk"
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent, prefix=".linux-") as td:
            root = Path(td)
            progress("下载 Google 官方 Linux 模拟器")
            for url, sha in (LINUX_EMULATOR, (
                    "https://dl.google.com/android/repository/platform-tools_r37.0.3-linux.zip",
                    "214548146cadb2ca3508143d8a1d4be4c59de5bb837253e3ede89ed74cf450d1")):
                path = root / url.split("/")[-1]
                fetch(url, sha, path, 550 << 20, progress, "下载 Linux Android SDK")
                with ZipFile(path) as z:
                    z.extractall(root / "sdk")
            progress("复用本地 API 32 x86_64 镜像")
            shutil.copytree(sdk / IMAGE, root / "sdk" / IMAGE)
            (root / "sdk").rename(target)
    sources.choices["kvm"] = str(target)
    linux_sdk(sources, distro)


def free_avd_port(reserved, requested=None):
    for port in ([requested] if requested else range(5554, 5681, 2)):
        if (5554 <= port <= 5680 and port % 2 == 0 and port not in reserved and port + 1 not in reserved
                and host.port_free(port) and host.port_free(port + 1)):
            return port
    raise ConsoleError("模拟器端口不可用，请选择 5554–5680 间未占用的偶数端口。")


def avd_spec(sources, spec, key, reserved, storage):
    port = free_avd_port(reserved, spec.port)
    name = "alas_" + key
    item = {"avd": name, "port": port, "distro": spec.distro}
    if spec.kind == "avd":
        sdk = sdk_root(sources)
        windows_ready(sdk)
        directory = (storage or sources.home / "disks") / name
        check(not directory.exists() and directory.resolve() == directory, "请选择其他磁盘目录。")
        item.update(sdk=str(sdk), avdHome=str(directory))
    else:
        check(spec.distro in host.distros(), "请选择 WSL 2 发行版。")
        host.linux(spec.distro, "test", "-w", "/dev/kvm", error="WSL 没有 KVM 权限。")
        sdk = linux_sdk(sources, spec.distro)
        if host.NATIVE and not storage:
            storage = sources.home / "disks"
        base = wsl_path(storage, spec.distro) if storage else host.linux(spec.distro, "printenv", "HOME") + "/.local/share/alas-kvm"
        check(base.startswith("/") and ".." not in base.split("/"), "WSL 目录无效。")
        item.update(linuxSdk=sdk, linuxHome=base + "/" + name)
    return item


def external_adb(item, *args, timeout=12):
    cfg = item["runtime"]
    raw = run([cfg["adb"], "-P", str(cfg.get("adb_server_port", 5037)), "-s", cfg["serial"], *args],
              ROOT, "模拟器通信失败，请检查设备。", timeout, capture=True)
    return raw.decode("utf-8", "replace").strip()


def check_avd(item):
    if item["kind"] in ("avd", "kvm"):
        actual = external_adb(item, "shell", "getprop", "ro.boot.qemu.avd_name")
        check(actual == item["avd"], "端口已由其他模拟器占用，请重新连接。")


def kvm_command(item):
    distro = item["distro"]
    script = wsl_path(ROOT / "scripts/python/launch_wsl_avd.py", distro)
    prefix = [sys.executable] if host.NATIVE else ["wsl.exe", "-d", distro, "--exec", "python3"]
    return [*prefix, script, item["linuxSdk"],
            item["linuxHome"], item["avd"], str(item["port"])]


def local_kvm_upload(item):
    """Use the host SDK beside the KVM process for large public files only."""
    if host.NATIVE or item["kind"] != "kvm":
        return None
    distro, name = item["distro"], item["avd"]
    port = item["port"]
    check(re.fullmatch(r"alas_[0-9a-f]{16}", name) and 5554 <= port <= 5680
          and item["runtime"]["serial"] == f"127.0.0.1:{port+1}", "KVM 设备标识无效。")
    # The Linux emulator registers its own console serial with the SDK's
    # local adb server. Never infer its identity from that port alone.
    command = [item["linuxSdk"] + "/platform-tools/adb", "-s", f"emulator-{port}"]
    try:
        actual = host.linux(distro, *command, "shell", "getprop", "ro.boot.qemu.avd_name",
                            error="无法读取本地 KVM 名称。")
    except ConsoleError:
        return None  # Windows can still use its verified loopback transport.
    check(actual == name, "WSL 和 Windows 所连接的 KVM 不一致。")

    def upload(path, remote):
        check(re.fullmatch(r"/data/local/tmp/alas-assets-[a-f0-9]{32}/block\.tar", remote),
              "KVM 资源暂存位置无效。")
        scratch = remote.rsplit("/", 1)[0]
        value = host.linux(distro, *command, "shell",
                           f"test -d {scratch} && test ! -L {remote} && getprop ro.boot.qemu.avd_name",
                           error="请检查 KVM 是否仍是本次传输的目标。")
        check(value == name, "KVM 已重启或更换，停止资源传输。")
        try:
            run([host.WSL, "-d", distro, "--exec", *command, "push", "-Z", wsl_path(path, distro), remote],
                ROOT, "KVM 资源分段传输失败。", 180)
            return True
        except ConsoleError:
            return False

    return upload


def running(item):
    if item["kind"] == "mumu":
        return mumu_record(item)["online"]
    try:
        connected = external_adb(item, "get-state") == "device"
    except ConsoleError:
        return False
    if connected:
        check_avd(item)
    return connected


def start(item, *, create=False):
    kind = item["kind"]
    if kind == "mumu":
        manager = Path(item["manager"])
        if not running(item):
            run([manager, "control", "-v", str(item["index"]), "launch"], manager.parent, "MuMu 启动失败。", 60)
        until = time.monotonic() + 100
        while time.monotonic() < until:
            row = mumu_record(item)
            if row["online"] and row["serial"]:
                return row["serial"]
            time.sleep(1)
        raise ConsoleError("MuMu 启动超时，请打开多开器检查。")
    if kind == "avd":
        sdk = Path(item["sdk"])
        home = Path(item["avdHome"])
        env = dict(os.environ, ANDROID_USER_HOME=str(home / ".android"), ANDROID_HOME=str(sdk), ANDROID_SDK_ROOT=str(sdk))
        args = [shutil.which("pwsh.exe") or "pwsh.exe", "-NoProfile", "-NonInteractive", "-File", AVD_SCRIPT,
                "-AndroidSdkRoot", sdk, "-Adb", item["runtime"]["adb"], "-AvdHome", home,
                "-AvdName", item["avd"], "-ConsolePort", str(item["port"]), "-LogDirectory", home / "logs"]
        if create:
            args += ["-CreateIfMissing", "-ConfigureAlasDevice"]
        run(args, ROOT, "Windows AVD 启动失败，请检查 SDK、Java、WHPX 和数据目录。", 210, env=env)
    elif kind == "kvm":
        # A supervised user-space emulator. No build tree, kernel or root access.
        command = kvm_command(item)
        if create:
            command.append("--create")
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=host.NATIVE,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        until = time.monotonic() + 130
        cfg = item["runtime"]
        while time.monotonic() < until:
            if process.poll() is not None and process.returncode:
                raise ConsoleError("KVM 启动失败，请检查 Linux 模拟器、目录和端口。")
            if running(item):
                return cfg["serial"]
            if host.NATIVE:
                time.sleep(1)
                continue
            try:
                run([cfg["adb"], "-P", str(cfg.get("adb_server_port", 5037)), "connect", cfg["serial"]],
                    ROOT, "ADB 连接失败。", 10)
            except ConsoleError:
                # adbd starts before Android's first-boot setup is complete.
                pass
            time.sleep(1)
        raise ConsoleError("KVM 等待 ADB 超时，请检查模拟器日志和端口。")
    return item["runtime"]["serial"]


def stop(item):
    if item["kind"] == "mumu":
        manager = Path(item["manager"])
        if running(item):
            run([manager, "control", "-v", str(item["index"]), "shutdown"], manager.parent, "MuMu 关机失败。", 50)
    else:
        check(item["kind"] in ("avd", "kvm"), "请通过模拟器自己的界面关机。")
        check_avd(item)
        if item["kind"] == "kvm":
            run([*kvm_command(item), "--stop"], ROOT, "无法确认 KVM 实例的进程身份。", 20)
        else:
            external_adb(item, "emu", "kill", timeout=30)
    for _ in range(70):
        if item["kind"] == "mumu":
            if not running(item):
                return
        else:
            # During shutdown adbd can outlive getprop for a short interval.
            try:
                alive = external_adb(item, "get-state") == "device"
            except ConsoleError:
                alive = False
            if not alive and host.port_free(item["port"]):
                if item["kind"] == "kvm" and not host.NATIVE:
                    cfg = item["runtime"]
                    run([cfg["adb"], "-P", str(cfg.get("adb_server_port", 5037)), "disconnect", cfg["serial"]],
                        ROOT, "已关机，请刷新 ADB 列表。", 10)
                return
        time.sleep(.5)
    raise ConsoleError("模拟器尚未停止，请稍后再试。")
