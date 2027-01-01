"""Reconcile a managed MuMu installation only during an owned, explicit launch."""
from __future__ import annotations

import re

from .. import angle_routes
from ..console.files import ConsoleError, check, read_json
from ..console.service import ROOT
from . import device, mumu_angle as mu
from .sources import ANGLE, CN, EN, digest

# Retain previously qualified release identities when the current pair changes.
# The early platform APK and other applications' EGL providers are never update inputs.
HOSTS = frozenset({"5c62b5837fc3a4f3bf73adcd00e1224358303028de23941cd40a3f4a02a93680"})
GUESTS = frozenset({"6f33d473a005b05aae6b9821dfdf645c91b0e2094233abf53fbfd88961a32671"})


def owned(item, package):
    return (mu.supported(item) and bool(item.get("created"))
            and package in item.get("systemAngle", {}).get("clients", [])
            and item.get("observer", {}).get("sha256") in HOSTS | {mu.HOST_SHA})


def target(home, manifest, runtime):
    """A task profile alone never grants permission to replace a system file."""
    path = home / "devices.json"
    ident = manifest.get("device_id")
    machine = manifest.get("machine", {})
    if (not ident or machine.get("kind") != "mumu" or not path.is_file() or
            manifest.get("schema") != "alas-headless.task-profile/v2"):
        return None
    check(path.resolve() == path, "设备库路径已重定向。")
    item = read_json(path, "设备库")[0].get("devices", {}).get(ident)
    if not item or not owned(item, runtime.get("package")):
        return None
    check(not item.get("login") and not item.get("pending") and item.get("id") == ident
          and all(item.get(k) == machine.get(k) for k in ("index", "created", "manager"))
          and all(item["runtime"].get(k) == runtime.get(k) for k in ("serial", "adb", "adb_server_port", "backend"))
          and runtime["backend"] == "external-adb" and re.fullmatch(r"127\.0\.0\.1:\d+", runtime["serial"])
          and not item.get("tunnel"), "MuMu 实例已变化，请在实例管理中核对连接。")
    return item


def _replace_host(item, b, apk, old, identity, progress):
    """The installer verifies each native library. Keep the old package outside /system/app."""
    check(old in HOSTS and old != mu.HOST_SHA and digest(apk) == mu.HOST_SHA, "系统驱动来源不匹配。")
    backup = "/system/alas-previous-" + old
    failed = "/system/alas-failed-" + mu.HOST_SHA
    with mu._root(item, b):
        check(not mu._exists(b, backup) and not mu._exists(b, failed) and mu._sha(b, mu.APK) == old
              and mu._shell(b, "realpath " + mu.APK) == mu.APK, "已有备份或系统组件变化，未覆盖。")
        mu._shell(b, f"mv {mu.APP} {backup} && sync", True)
    try:
        mu._install(item, b, apk)
        mu._restart(item, b, False, progress)
        mu._verify_driver(b)
        check(mu._identity(b) == identity, "游戏安装身份变化。")
    except Exception as error:
        try:
            mu._target(item, b)
            mu._idle(b)
            with mu._root(item, b):
                check(mu._sha(b, backup + "/AlasAngle.apk") == old, "旧组件备份不匹配。")
                if mu._exists(b, mu.APP):
                    check(mu._sha(b, mu.APK) == mu.HOST_SHA and not mu._exists(b, failed), "组件来源已变化。")
                    mu._shell(b, f"mv {mu.APP} {failed}", True)
                mu._shell(b, f"mv {backup} {mu.APP} && restorecon -R {mu.APP} && sync", True)
            mu._restart(item, b, False, progress)
            device.verify_angle(b, old)
        except Exception as recovery:
            raise ConsoleError(f"系统组件更新中断，已保留备份，请先恢复正常渲染。{recovery}") from error
        raise ConsoleError("系统组件更新失败，已退回旧组件。") from error


def _replace_guest(item, b, file, old):
    """Replace a recognized observer atomically, retaining the original platform provider."""
    check(old in GUESTS | {mu.RESTORE_ONLY_SHA} and old != mu.GUEST_SHA and digest(file) == mu.GUEST_SHA,
          "无法确认旧版 ARM64 组件。")
    with mu._root(item, b):
        check(mu._sha(b, mu.EGL) == old and mu._sha(b, mu.PLATFORM) == mu.PLATFORM_SHA
              and mu._sha(b, "/system/lib64/libnb.so") == mu.BRIDGE_SHA
              and all(mu._shell(b, "realpath " + p) == p for p in (mu.EGL, mu.PLATFORM)),
              "原始 EGL 备份或转译库不匹配，请核对模拟器。")
        backup = mu.LIB + "/alas-previous-" + old + ".so"
        if not mu._exists(b, backup):
            mu._shell(b, f"cp -p {mu.EGL} {backup} && sync", True)
        check(mu._shell(b, "realpath " + backup) == backup and mu._sha(b, backup) == old, "旧版 EGL 备份不匹配。")
        # A completed file is renamed into place in one step. Never touch libEGL_alas_platform.so.
        stage = mu.LIB + "/alas-update-" + mu.GUEST_SHA + ".so"
        check(not mu._exists(b, stage), "存在未完成的 ARM64 更新，请核对独立系统盘。")
        try:
            mu._push(b, file, stage, mu.GUEST_SHA)
            check(mu._sha(b, mu.EGL) == old, "系统组件在准备期间已变化。")
            mu._shell(b, f"mv -f {stage} {mu.EGL} && restorecon {mu.EGL} && sync", True)
            mu.verify_guest(b)
        except Exception:
            if mu._sha(b, mu.EGL) == mu.GUEST_SHA and mu._sha(b, backup) == old:
                mu._shell(b, f"mv -f {backup} {mu.EGL} && restorecon {mu.EGL} && sync", True)
                check(mu._sha(b, mu.EGL) == old, "恢复 ARM64 图形组件失败。")
            raise
        finally:
            if mu._exists(b, stage):
                mu._shell(b, "rm -f " + stage, True)


def reconcile(b, home, progress):
    """No task, UI polling, background update or auto-resume should trigger a reboot."""
    profile = b.local_profile
    if (not home or not (ROOT / "python/alas_headless/_desktop_build.py").is_file()
            or profile.get("observer", {}).get("sha256") != mu.HOST_SHA):
        return
    raw = b.desktop_machine["runtime"]
    item = target(home, profile, raw)
    if not item:
        return
    check(b.serial == raw["serial"] and b.package == raw["package"] and b.package in (CN, EN),
          "启动设备或包名变化，未更新。")
    mu._target(item, b)
    check(device.package_path(b, ANGLE) == mu.APK and angle_routes.matches(
        b._read_angle_settings(), b._expected_angle_settings()), "无渲染配置已变化，请在实例管理中恢复后再启用。")
    host = mu._sha(b, mu.APK)
    guest = mu._sha(b, mu.EGL) if b.package == EN else None
    if host == mu.HOST_SHA and guest in (None, mu.GUEST_SHA):
        return
    check(host in HOSTS | {mu.HOST_SHA} and (guest is None or guest in GUESTS | {mu.GUEST_SHA, mu.RESTORE_ONLY_SHA}
          and item["systemAngle"].get("guest") is True), "不是可更新的托管组件，已保留原安装。")
    check(not device.current_pid(b), "无渲染组件待更新，请退出游戏回到 MuMu 桌面，再点启动。")
    check(mu._settings(item) == (False, True), "请开启本实例 Root 权限并保留原独立系统盘，再启动以更新组件。")
    mu._idle(b)
    identity = mu._identity(b)
    if host != mu.HOST_SHA:
        check({app for app, route in angle_routes.entries(b._read_angle_settings()).items() if route == "angle"}
              <= set(item["systemAngle"]["clients"]),
              "另有应用使用图形路由，未切换系统组件。")
        progress("正在自动更新 MuMu 系统 ANGLE")
        _replace_host(item, b, ROOT / "runtime/AngleLibraries.apk", host, identity, progress)
    if guest and guest != mu.GUEST_SHA:
        progress("正在自动更新美服 ARM64 观察组件")
        mu._target(item, b)
        mu._idle(b)
        _replace_guest(item, b, ROOT / "runtime" / mu.GUEST_FILE, guest)
    check(mu._identity(b) == identity, "更新期间游戏安装身份已变化，未启动。")
    progress("已更新并校验 MuMu 无渲染组件")
