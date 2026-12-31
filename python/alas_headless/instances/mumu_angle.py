"""MuMu 15 private system-disk ANGLE installation and per-client recovery."""
from __future__ import annotations

import json
import re
import secrets
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from zipfile import ZipFile

import alas_headless.angle_routes as routes
from ..console.files import ConsoleError, check
from ..console.service import ROOT
from . import emulators
from .install import run
from .sources import ANGLE, CN, EN, digest

APP = "/system/app/AlasAngle"
APK = APP + "/AlasAngle.apk"
LIB = "/system/lib64/arm64"
EGL = LIB + "/libEGL.so"
PLATFORM = LIB + "/libEGL_alas_platform.so"
HOST_SHA = "5c62b5837fc3a4f3bf73adcd00e1224358303028de23941cd40a3f4a02a93680"
EARLY_SHA = "0ea5284f0f92b074479403936a81a1f53bc9b0e187d07ae3c4c1d478626b61ea"
BRIDGE_SHA = "1afe50941171be61a7190eb99306c0a8eb95ac76023a10a3037317a5dafb683a"
PLATFORM_SHA = "f88b1c57b89771cbffc1d2552ee94fb9bc98220d556366370700345bcfe4f791"
GUEST_SHA = "6f33d473a005b05aae6b9821dfdf645c91b0e2094233abf53fbfd88961a32671"
RESTORE_ONLY_SHA = "2b7fdca561ba83cdc8bf8fd0adccf5e2491e4b8985188ad850f33d3a3ef1273c"
GUEST_FILE = "mumu/arm64/" + GUEST_SHA + "/libEGL.so"
UNSUPPORTED_12 = ("这版 MuMu Android 12 能识别系统 ANGLE，但游戏启动时无法连续读取 Unity 状态。"
                  "请使用独立无头实例，或在 MuMu Android 15 上测试。原设备无需升级。")


def supported(item):
    return item.get("kind") == "mumu" and item.get("androidVersion", "").split(".")[0] == "15"


def guest_file(home, selected=None):
    paths = [home / "runtime" / GUEST_FILE, ROOT / "runtime" / GUEST_FILE]
    if selected:
        paths.insert(0, Path(selected))
    for path in paths:
        if path.is_file() and digest(path) == GUEST_SHA:
            return path
    return None


def _manager(item, *args):
    exe = Path(item["manager"])
    check(exe.name.lower() == "mumumanager.exe" and item.get("created"), "请刷新设备并核对 MuMu 编号。")
    row = emulators.mumu_record(item)
    check(row["version"].split(".")[0] == "15", "MuMu 系统已变化，请重新检测。")
    raw = run([exe, args[0], "-v", str(item["index"]), *args[1:]], exe.parent,
              "MuMu 多开器操作失败，请检查版本和系统盘设置。", 80, capture=True)
    return json.loads(raw.decode("utf-8-sig"))


def _settings(item):
    flags = _manager(item, "setting", "-k", "root_permission", "-k", "system_disk_readonly")
    check(flags.get("system_disk_readonly") in ("true", "false"), "多开器没有提供系统盘读写设置。")
    return flags["system_disk_readonly"] == "true", flags.get("root_permission") == "true"


def _adb(b, *args, timeout=60, write=False):
    result = b._adb("mumu-angle", args, timeout_seconds=timeout, mutating=write)
    if not result.succeeded:
        # Show the failing operation, never raw shell arguments or private paths.
        op = args[1].split()[0] if args[0] == "shell" else args[0]
        op = op if re.fullmatch("[a-z0-9_-]+", op) else "shell"
        error = (result.stderr + " " + result.stdout).lower()
        reason = next((message for keyword, message in (
            ("no space left", "独立系统盘空间不足"), ("read-only file system", "系统盘为只读"),
            ("permission denied", "请检查 Root 权限"), ("no such file", "文件未找到"),
            ("offline", "ADB 离线"), ("not found", "设备或组件未找到"),
            ("closed", "ADB 连接已关闭")) if keyword in error), "请检查 ADB、Root 和独立系统盘")
        raise ConsoleError(f"MuMu 操作失败（{op}，退出码 {result.returncode}），{reason}。")
    return result.stdout.strip()


def _shell(b, command, write=False):
    return _adb(b, "shell", command, write=write)


def _sha(b, path):
    result = _shell(b, "sha256sum " + path).split()
    check(len(result) == 2 and result[1] == path, "未能验证模拟器组件。")
    return result[0]


def _exists(b, path):
    return _shell(b, f"if test -e {path} || test -L {path}; then echo yes; fi") == "yes"


def _reconnect(item, b, uid=None):
    from . import operations
    from .device import RuntimeBackendError
    end = time.monotonic() + 70
    while time.monotonic() < end:
        try:
            b.wait_adb(b.start({}), 6)
            if _shell(b, "getprop sys.boot_completed") == "1" and (uid is None or _shell(b, "id -u") == uid):
                operations.check_target(item)
                check(_shell(b, "getprop ro.build.version.sdk") == "35", "Android 版本已变化。")
                return
        except (RuntimeBackendError, ConsoleError):
            pass
        time.sleep(1)
    raise ConsoleError("等待 MuMu 重新连接超时，请核对端口、Root 开关后重试。")


@contextmanager
def _root(item, b):
    before = _shell(b, "id -u")
    check(before in ("0", "2000"), "无法确认 ADB 权限。")
    try:
        if before != "0":
            response = _adb(b, "root", write=True)
            check("cannot" not in response.lower(), "请在 MuMu 设置开启 Root 并重启。")
            _reconnect(item, b, "0")
        mounts = _shell(b, "cat /proc/1/mounts")
        check(any(line.startswith("overlay /system overlay rw,") and "upperdir=/mnt/scratch/" in line
                  for line in mounts.splitlines()), "未找到 MuMu 独立系统写入层，未改动共享系统镜像。")
        yield
    finally:
        if before != "0":
            _adb(b, "unroot", write=True)
            _reconnect(item, b, before)


def _restart(item, b, readonly, progress):
    from . import operations
    operations.check_target(item)
    _idle(b)
    progress("正在重启此 MuMu，保留原游戏和数据")
    check(_manager(item, "control", "shutdown").get("errcode") == 0, "MuMu 关机失败。")
    for _ in range(90):
        if _manager(item, "info").get("is_process_started") is False:
            break
        time.sleep(1)
    else:
        raise ConsoleError("MuMu 尚未关机，未切换系统盘。")
    try:
        if _settings(item)[0] != readonly:
            _manager(item, "setting", "-k", "system_disk_readonly", "-val", "true" if readonly else "false")
            check(_settings(item)[0] == readonly, "系统盘模式没有切换成功。")
    finally:
        check(emulators.start(item) == b.serial, "重启后端口变化，请刷新设备。")
    _reconnect(item, b)


def _idle(b):
    from . import device, operations
    other = EN if b.package == CN else CN
    check(not _shell(b, f"pidof {other} || true"), "请先退出这台模拟器内的另一个游戏客户端。")
    foreground = _shell(b, "dumpsys window | grep mCurrentFocus | head -1")
    check("app.lawnchair/" in foreground or "com.android.launcher3/" in foreground,
          "系统盘切换需要重启模拟器。请先回到 MuMu 桌面。")
    pid = device.current_pid(b)
    if pid:
        # Android may bring back the game's service just after force-stop.
        # Only close that background process when no activity has returned.
        activities = _shell(b, "dumpsys activity activities")
        check(b.package in (CN, EN) and activities.startswith("ACTIVITY MANAGER ACTIVITIES")
              and "ActivityRecord" in activities and b.package + "/" not in activities,
              "请先退出游戏后再重试。")
        check(_shell(b, f"cat /proc/{pid}/cmdline").rstrip("\0") == b.package,
              "游戏进程已变化，未继续重启。")
        operations._close(b, pid)
        check(not device.current_pid(b), "游戏后台服务仍在运行，请稍后重试。")


def _push(b, source, target, sha):
    check(not _exists(b, target), "安装暂存目录已存在。")
    _adb(b, "push", str(source), target, timeout=180, write=True)
    check(_sha(b, target) == sha, "传输校验未通过。")
    _shell(b, f"chown 0:0 {target} && chmod 644 {target}", True)


def _install(item, b, apk):
    stage = "/system/alas-" + secrets.token_hex(12)
    with tempfile.TemporaryDirectory(prefix="alas-angle-") as tmp, ZipFile(apk) as archive:
        files = {}
        for name in archive.namelist():
            if re.fullmatch(r"lib/x86_64/lib[A-Za-z0-9_]+\.so", name):
                f = Path(tmp) / Path(name).name
                f.write_bytes(archive.read(name))
                files[name] = f
        check(len(files) == 7 and digest(apk) == HOST_SHA, "需要与当前运行库匹配的 ANGLE APK。")
        with _root(item, b):
            check(not _exists(b, APP) and _shell(b, "realpath /system/app") == "/system/app",
                  "已有其他系统组件，未覆盖。")
            _shell(b, f"mkdir {stage} && mkdir {stage}/lib {stage}/lib/x86_64 && "
                      f"chmod 755 {stage} {stage}/lib {stage}/lib/x86_64", True)
            try:
                _push(b, apk, stage + "/AlasAngle.apk", HOST_SHA)
                for name, f in files.items():
                    _push(b, f, stage + "/" + name, digest(f))
                _shell(b, f"test ! -e {APP} && mv {stage} {APP} && restorecon -R {APP} && sync", True)
            finally:
                if _exists(b, stage):
                    for path in ["AlasAngle.apk", *files]:
                        _shell(b, f"rm -f {stage}/{path}", True)
                    _shell(b, f"rmdir {stage}/lib/x86_64 {stage}/lib {stage}", True)


def verify_guest(b, *, restoring=False):
    allowed = (GUEST_SHA, RESTORE_ONLY_SHA) if restoring else (GUEST_SHA,)
    check(_sha(b, "/system/lib64/libnb.so") == BRIDGE_SHA and _sha(b, EGL) in allowed
          and _sha(b, PLATFORM) == PLATFORM_SHA, "MuMu 的美服图形组件已变化，请恢复后重新启用。")


def _guest(item, b, file=None):
    """Switch only the guest EGL provider, keeping the original in its library directory."""
    with _root(item, b):
        check(_shell(b, f"realpath {EGL}") == EGL, "ARM64 图形库路径异常。")
        current = _sha(b, EGL)
        if _exists(b, PLATFORM):
            check(_shell(b, f"realpath {PLATFORM}") == PLATFORM and _sha(b, PLATFORM) == PLATFORM_SHA,
                  "原图形库与备份不匹配，未替换。")
        if not file:
            if current in (GUEST_SHA, RESTORE_ONLY_SHA):
                verify_guest(b, restoring=True)
                _shell(b, f"mv -f {PLATFORM} {EGL} && restorecon {EGL} && sync", True)
            check(_sha(b, EGL) == PLATFORM_SHA, "无法确认原始 EGL，请在多开器核对系统盘。")
            return
        if current != GUEST_SHA:
            check(current == PLATFORM_SHA and _sha(b, "/system/lib64/libnb.so") == BRIDGE_SHA,
                  "这版 MuMu 的 ARM64 转译库不同，已保留原组件。")
            if not _exists(b, PLATFORM):
                _shell(b, f"cp -p {EGL} {PLATFORM} && restorecon {PLATFORM}", True)
            check(_sha(b, PLATFORM) == PLATFORM_SHA, "无法备份原图形库。")
            stage = LIB + "/alas-" + secrets.token_hex(12) + ".so"
            try:
                _push(b, file, stage, GUEST_SHA)
                _shell(b, f"mv -f {stage} {EGL} && restorecon {EGL} && sync", True)
            finally:
                if _exists(b, stage):
                    _shell(b, f"rm -f {stage}", True)
        verify_guest(b)


def _display(b, key):
    text = _shell(b, "wm " + key)
    patterns = {"size": r"\d{3,5}x\d{3,5}", "density": r"\d{2,4}"}
    values = re.findall(rf"(?m)^(Physical|Override) {key}: ({patterns[key]})\s*$", text)
    check(values and values[0][0] == "Physical", "无法读取 MuMu 显示设置，请手动设置为 1280 × 720。")
    return values[-1][1], (values[-1][1] if values[-1][0] == "Override" else "reset")


def _prepare_display(item, b, persist):
    size, previous = _display(b, "size")
    if size in ("720x1280", "1280x720"):
        return
    check(len(item["systemAngle"]["clients"]) == 1, "请先恢复另一客户端的显示设置。")
    width, height = map(int, size.split("x"))
    desired = "720x1280" if width < height else "1280x720"
    density = _display(b, "density")[1]
    item["systemAngle"]["display"] = {"size": [previous, desired], "density": [density, "240"]}
    persist(item)
    for key, value in (("size", desired), ("density", "240")):
        _shell(b, f"wm {key} {value}", True)
        check(_display(b, key)[0] == value, "MuMu 未应用临时分辨率，请在模拟器中手动选择 1280 × 720。")


def _restore_display(record, b):
    for key, pattern in (("size", r"\d{3,5}x\d{3,5}"), ("density", r"\d{2,4}")):
        if key not in record.get("display", {}):
            continue
        previous, requested = record["display"][key]
        check(previous == "reset" or re.fullmatch(pattern, previous), "无法确认先前的显示参数。")
        if _display(b, key)[1] == requested:
            _shell(b, f"wm {key} {previous}", True)
            check(_display(b, key)[1] == previous, "MuMu 未恢复显示参数，请重试。")


def _identity(b):
    from . import device
    path = device.package_path(b, b.package)
    check(path, "请先安装游戏。")
    return path, _shell(b, f"pm list packages -U {b.package}")


def _verify_driver(b):
    from . import device
    check(device.package_path(b, ANGLE) == APK and _sha(b, APK) == HOST_SHA
          and _shell(b, f"pm list packages -s {ANGLE}") == "package:" + ANGLE,
          "MuMu 没有识别系统 ANGLE，请恢复正常渲染。")
    result = _shell(b, "cmd package query-activities --brief -a android.app.action.ANGLE_FOR_ANDROID")
    check("1 activities found:" in result and result.count("Activity #") == 1
          and "org.chromium.angle/" in result, "系统 ANGLE 注册异常，请检查是否安装了其他驱动。")


def _target(item, b):
    from . import operations
    check(supported(item) and item.get("created"), "请重新检测 MuMu Android 版本。")
    operations.check_target(item)
    check(_shell(b, "getprop ro.build.version.sdk") == "35", "模拟器版本不匹配，请刷新。")


def _early_file(home):
    return home / "runtime" / "mumu" / (EARLY_SHA + ".apk")


def _backup_early(b, path, home):
    """Only the original G1 app is replaced when Android scans our newer system package."""
    check(path.startswith("/data/app/") and ".." not in path.split("/") and _sha(b, path) == EARLY_SHA,
          "已保留用户安装的其他 ANGLE 版本，未切换系统盘。")
    backup = _early_file(home)
    if not backup.exists():
        backup.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=backup.parent) as directory:
            apk = Path(directory) / "early.apk"
            _adb(b, "pull", path, str(apk))
            check(apk.is_file() and digest(apk) == EARLY_SHA, "原 ANGLE 备份校验失败。")
            apk.replace(backup)
    check(digest(backup) == EARLY_SHA, "本地旧组件备份已变化。")


def _restore_early(b, home):
    from . import device
    if not device.package_path(b, ANGLE):
        backup = _early_file(home)
        check(backup.is_file() and digest(backup) == EARLY_SHA, "需要原 ANGLE 备份才能恢复。")
        _adb(b, "install", "-R", str(backup), write=True, timeout=150)
    device.verify_angle(b, EARLY_SHA)


def restore(item, b, progress, persist, home=None):
    from . import operations
    _target(item, b)
    record = item.get("systemAngle", {})
    client = b.package
    check(client in record.get("clients", []), "请在该设备上选择之前启用的客户端。")
    progress("正在恢复客户端的图形设置")
    operations.restore(item, b)
    remaining = [p for p in record["clients"] if p != client]
    readonly, _ = _settings(item)
    if not readonly and client == EN and record.get("guest"):
        _guest(item, b)
        record.pop("guest", None)
    if not remaining:
        _restore_display(record, b)
    if not remaining and record["readonly"] and not readonly:
        check("angle" not in routes.entries(b._read_angle_settings()).values(),
              "其他应用也在使用 ANGLE，已保留系统盘。请结束其他应用的无渲染后重试。")
        _restart(item, b, True, progress)
        check(_settings(item)[0], "恢复系统盘失败，请在多开器检查。")
    if not remaining and record.get("early"):
        _restore_early(b, home)
    if remaining:
        record["clients"] = remaining
    else:
        item.pop("systemAngle", None)
    persist(item)


def enable(item, b, instance, sources, progress, persist):
    from . import device, operations
    from .library import observer

    _target(item, b)
    profile = observer(sources)
    check(profile and profile["sha256"] == HOST_SHA and sources.observer
          and digest(sources.observer) == HOST_SHA, "请在软件设置中选择匹配的 MuMu 无渲染组件。")
    identity = _identity(b)
    guest = guest_file(sources.home, sources.choices.get("mumuGuest")) if b.package == EN else None
    check(b.package != EN or guest, "缺少 MuMu 美服 ARM64 组件，请在软件设置中选择匹配的 libEGL.so。")
    readonly, root = _settings(item)
    check(root, "请在 MuMu 设置中开启 Root 权限，重启后再试。")
    previous = b._read_angle_settings()
    expected = routes.enable(previous, b._expected_angle_settings())
    owned = item.get("systemAngle")
    check(not owned or b.package not in owned["clients"], "上次切换未完成，请先恢复正常渲染。")
    check(not owned or not readonly, "系统盘模式已改变，请先恢复其他客户端。")
    check(not readonly or "angle" not in routes.entries(previous).values(),
          "已有其他应用使用 ANGLE，未更换系统盘。")
    installed = device.package_path(b, ANGLE)
    if installed and installed != APK:
        check(readonly and not owned, "已有用户安装的 ANGLE，无法在当前可写系统盘还原，未改动。")
        _backup_early(b, installed, sources.home)
    operations._close(b)
    if readonly or not device.package_path(b, ANGLE):
        _idle(b)
    record = item.setdefault("systemAngle", {"readonly": readonly, "clients": []})
    if installed and installed != APK:
        record["early"] = True
    record["clients"].append(b.package)
    item.setdefault("angleBaseline", previous)
    item["original"] = previous
    persist(item)  # Recovery remains reachable after a Web service interruption.
    try:
        if readonly:
            progress("为该 MuMu 启用独立可写系统盘")
            _restart(item, b, False, progress)
        if device.package_path(b, ANGLE) != APK:
            progress("安装系统版 ANGLE 并核对文件")
            _install(item, b, sources.observer)
            operations._close(b)
            _restart(item, b, False, progress)
        _verify_driver(b)
        check(_identity(b) == identity, "游戏安装或身份有变化，停止切换。")
        operations._close(b)
        _prepare_display(item, b, persist)
        if guest:
            progress("准备美服 ARM64 图形组件并保留原库")
            check(_sha(b, EGL) == PLATFORM_SHA and _sha(b, "/system/lib64/libnb.so") == BRIDGE_SHA,
                  "此版本的 ARM64 转译环境未匹配，已保留原库。")
            record["guest"] = True
            persist(item)
            _guest(item, b, guest)
        item["observer"] = profile
        operations._apply(b, previous, expected)
        progress("正在验证游戏前台、进程和连续 Unity 状态，首次资源更新可能需要两分钟")
        b._launch_game_process(instance, 60, "device-null-stop", "device-null-launch")
        state, message, sample = operations._probe(item, b, wait=True)
        if state in ("agreement", "login"):
            message += " 尚未确认 Unity 状态，授权后请再检测。"
        else:
            check(state == "ready" and sample and sample["samples"] >= 3, message)
        item.pop("driver_refusal", None)
        item["null"] = True
        return state, message, sample
    except Exception as error:
        try:
            restore(item, b, progress, persist, sources.home)
        except Exception as rollback:
            detail = str(error) if isinstance(error, ConsoleError) else "未完成无渲染验证。"
            raise ConsoleError(f"{detail} 恢复未完成。请在实例管理点击恢复正常渲染。{rollback}") from error
        raise ConsoleError(f"{error} 已恢复原渲染设置。") from error


def copy_upgrade(item, progress):
    """Use only the MuMu manager's data-preserving copy operation. Never bind a task."""
    from . import device
    check(item.get("kind") == "mumu" and item.get("created")
          and not item.get("login") and not item.get("systemAngle"), "请先结束登录，并恢复原图形设置。")
    manager = Path(item["manager"])
    index = str(item["index"])

    def call(*args):
        raw = run([manager, *args], manager.parent, "MuMu 操作失败，请在多开器检查设备和剩余空间。",
                  120, capture=True)
        return json.loads(raw.decode("utf-8-sig"))

    row = emulators.mumu_record(item)
    check(row["version"].split(".")[0] == "12", "仅支持从 MuMu Android 12 创建升级副本。")
    help_text = run([manager, "upgrade", "--help"], manager.parent,
                    "多开器不支持保留升级，请更新 MuMu。", capture=True)
    check(b"--no-keep" in help_text and b"--status" in help_text and b"--android_version" in help_text,
          "无法确认此多开器支持保留原实例，请在 MuMu 多开器中操作。")
    info = call("info", "-v", index)
    check(str(info.get("created_timestamp")) == item["created"], "来源 MuMu 身份已变化。")
    if info.get("is_process_started"):
        check(row["online"] and row["serial"] == item["runtime"]["serial"], "等待原实例启动完毕或手动将其关机。")
        b = device.backend_for(item["runtime"])
        check("angle" not in routes.entries(b._read_angle_settings()).values(), "请先恢复普通渲染。")
        _idle(b)
        progress("正在关闭原模拟器，原盘将保留")
        emulators.stop(item)
    for _ in range(45):
        info = call("info", "-v", index)
        if info.get("is_process_started") is False:
            break
        time.sleep(1)
    check(info.get("is_process_started") is False and str(info.get("created_timestamp")) == item["created"],
          "来源未关机或身份已变化，未开始复制。")
    before = {r["index"] for r in emulators.mumu_list(manager)}
    check(item["index"] in before, "请刷新设备。")
    progress("正在创建 Android 15 副本，请勿关闭 MuMu 多开器")
    result = call("upgrade", "-v", index, "--android_version", "15")
    for _ in range(1800):
        check(result.get("mode") == "copy_upgrade" and result.get("error_code") == 0
              and str(result.get("source_vmindex")) == index and str(result.get("target_version")).split(".")[0] == "15",
              "无法核对复制进度，请在多开器中检查。")
        if result.get("state") == "succeeded":
            break
        check(result.get("state") not in ("failed", "cancelled", "canceled"), "创建副本失败，请检查 MuMu 多开器。")
        pct = result.get("progress")
        if isinstance(pct, (int, float)) and 0 <= pct <= 100:
            progress(f"正在通过 MuMu 复制到 Android 15 · {pct}%")
        time.sleep(1)
        result = call("upgrade", "-v", index, "--status")
    else:
        raise ConsoleError("仍在复制，请等待 MuMu 完成后刷新设备。")
    target = result.get("new_vmindex")
    check(isinstance(target, int) and target not in before, "无法确认新增设备，请在多开器中检查。")
    emulators.mumu_record(item)
    new = next((r for r in emulators.mumu_list(manager) if r["index"] == target), None)
    check(new and new["created"] and new["version"].split(".")[0] == "15", "未找到已完成的 Android 15 副本。")
    progress("正在启动副本并核对端口")
    address = emulators.start(dict(kind="mumu", manager=str(manager), created=new["created"], index=target))
    check(address and address != item["runtime"]["serial"], "副本端口未就绪，请刷新设备。")
    return target, address, new["created"]
