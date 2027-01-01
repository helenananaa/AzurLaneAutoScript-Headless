"""Interactive Android device tools. These operations never start the scheduler."""
from __future__ import annotations

import os
import secrets
import tempfile
import time
from datetime import datetime
from pathlib import Path

import alas_headless.angle_routes as angle_routes
from ..console.files import ConsoleError, check, read_json
from ..oracle.errors import ObserverTransportError
from . import device, emulators, host, packages, resources, mumu_angle
from .library import PACKAGES, client_id, observer
from .sources import ANGLE, CN, EN, digest


class UnsupportedDriver(ConsoleError):
    """The actual Android graphics loader refused the selected driver."""


def detect_client(sources, serial):
    backend = device.backend_for(host.external_config(serial, sources.adb))
    instance = backend.start({})
    backend.wait_adb(instance, 8)
    installed = [package for package in (CN, EN) if device.package_path(backend, package)]
    check(len(installed) == 1, "请明确选择游戏客户端，或先在实例管理中安装游戏。")
    return "cn" if installed[0] == CN else "en"


def _machine(item):
    return device.backend_for(item["runtime"])


def check_target(item):
    if item["kind"] == "mumu":
        row = emulators.mumu_record(item)
        check(row["serial"] == item["runtime"]["serial"] and row["online"], "MuMu 地址已变化，请重新启动或连接。")
    emulators.check_avd(item)


def boot(item, progress, *, power=False):
    """Connect to the exact selected device. A check must never start a stopped instance."""
    runtime = item["runtime"]
    backend = _machine(item)
    if item["kind"] == "redroid":
        if item.get("pending"):
            check(power, "请先启动新建的 Redroid。")
            host.first_start(runtime, progress)
            item["pending"] = False
        existing = backend.existing_project()
        check(power or existing["initially_running"], "模拟器已停止，请先启动。")
        instance = backend.start(existing)
    else:
        if power and item["kind"] in ("mumu", "avd", "kvm") and not emulators.running(item):
            progress("正在启动模拟器，第一次启动可能需要数分钟")
            actual = emulators.start(item, create=bool(item.get("pending")))
            check(actual == runtime["serial"], "启动后端口已变化，请刷新设备。")
            item["pending"] = False
        instance = backend.start({})
    progress("等待 ADB 和 Android 就绪")
    backend.wait_adb(instance, 90 if power else 8)
    backend.wait_android_ready(instance, 130 if power else 10)
    check_target(item)
    return backend, instance


def power_off(item):
    if item["kind"] == "redroid":
        if not item.get("pending"):
            backend = _machine(item)
            if backend.existing_project()["initially_running"]:
                backend._stop_task("device-shutdown")
                check(not backend._task_running(), "Redroid 尚未停止，请稍后重试。")
    else:
        emulators.stop(item)


def _close(backend, expected=None):
    pid = device.current_pid(backend)
    if pid is None:
        return
    check(expected is None or expected == pid, "游戏进程已变化，未关闭。")
    resp = backend._adb("device-game-stop", ("shell", "am", "force-stop", backend.package), mutating=True)
    check(resp.succeeded and not device.current_pid(backend), "游戏仍在运行，请先退出。")


def _apply(backend, before, after):
    check(backend._read_angle_settings() == before, "设备的图形设置已变化，请重新检测。")
    try:
        for key, value in after.items():
            if before[key] != value:
                backend._write_angle_setting(key, value)
        check(backend._read_angle_settings() == after, "Android 未应用图形设置。")
    except Exception:
        for key, value in before.items():
            if before[key] != after.get(key):
                backend._write_angle_setting(key, value)
        raise


def _normal(item, current, package):
    return angle_routes.restore(current, package, item.get("original"), item.get("angleBaseline"))


def restore(item, backend):
    current = backend._read_angle_settings()
    if angle_routes.matches(current, backend._expected_angle_settings()):
        _close(backend)
        normal = _normal(item, current, backend.package)
        _apply(backend, current, normal)
        if "angle" not in angle_routes.entries(normal).values():
            item.pop("angleBaseline", None)
    else:
        check(angle_routes.entries(current).get(backend.package) != "angle",
              "图形驱动已被其他应用修改，请先检查 Android 设置。")
    item["null"] = False
    item.pop("original", None)
    item.pop("login", None)


def inventory(backend):
    """Inspect both installed games without starting a process or changing ANGLE."""
    current = backend._read_angle_settings()
    driver = bool(device.package_path(backend, ANGLE))
    return {key: {"installed": bool(device.package_path(backend, package)),
                  "null": driver and angle_routes.matches(current, {
                      angle_routes.DRIVER: ANGLE, angle_routes.PACKAGES: package, angle_routes.DIALOG: "0"})}
            for key, package in PACKAGES.items()}


def _foreground(backend):
    result = backend._adb("device-foreground", ("shell", "dumpsys", "activity", "activities"))
    match = device.AdbObserverBridge._FOREGROUND_PATTERN.search(result.stdout) if result.succeeded else None
    return match.group(1) if match else ""


def _driver_refused(backend, pid):
    if not pid:
        return False
    log = backend._adb("device-driver-check", ("shell", "logcat", "-d", f"--pid={pid}", "-s", "GraphicsEnvironment:E"))
    return log.succeeded and ("Failed to find ANGLE package" in log.stdout
                              or "Invalid number of ANGLE packages" in log.stdout)


def root_info(backend):
    flag = backend._adb("device-debug-mode", ("shell", "getprop", "ro.debuggable"))
    debuggable = flag.succeeded and flag.stdout.strip() == "1"
    direct = backend._adb("device-shell-user", ("shell", "id", "-u"))
    if direct.succeeded and direct.stdout.strip() == "0":
        return debuggable, True
    result = backend._adb("device-root-option", ("shell", "which", "su"))
    if result.succeeded and result.stdout.strip():
        # An su file alone does not prove the emulator's Root option is on.
        try:
            result = backend._adb("device-root-user", ("shell", "su 0 id -u 2>/dev/null || su -c 'id -u'"),
                                  timeout_seconds=8)
            return debuggable, result.succeeded and result.stdout.strip() == "0"
        except device.RuntimeBackendError:
            pass
    return debuggable, False


def _probe(item, backend, *, wait=False, benchmark=False):
    stable = time.monotonic() + (5 if wait else 0)
    # On a cold MuMu start the resource updater can hold the first Unity
    # generation for over 30 s. Never accept that single frame as readiness.
    cold_timeout = 150 if mumu_angle.supported(item) else 32
    end = time.monotonic() + (cold_timeout if wait else 4)
    while True:
        pid = device.current_pid(backend)
        activity = _foreground(backend)
        if pid and _driver_refused(backend, pid):
            return "incompatible", "Android 拒绝加载外部 ANGLE。仅开启 Root 仍可能无效。可用 Windows AVD 或 Redroid 并复用游戏资源。", None
        if backend.package == CN and activity == device.AGREEMENT:
            return "agreement", "请打开登录窗口，在官方页面阅读并处理首次协议。", None
        if activity.startswith(backend.package + "/") and activity != backend.component:
            return "login", "请在官方窗口完成账号登录，再检测连接。", None
        if pid and activity == backend.component and time.monotonic() >= stable:
            try:
                sample = device.measure(backend, item["observer"]["revision"], 5 if wait else 3,
                                        8 if benchmark else 3, observe=not benchmark)
                if sample:
                    return "ready", f'游戏状态连续更新 {sample["samples"]} 次，平均读取 {sample["latency"]} ms。', sample
            except (ObserverTransportError, ConsoleError):
                pass
        if time.monotonic() >= end:
            return "waiting", "游戏状态尚未连续更新，检查前台、登录或组件版本后重新检测。", None
        time.sleep(.5)


def _ensure_observer(item, backend, sources, progress, backup):
    info = observer(sources)
    check(info and sources.observer and digest(sources.observer) == info["sha256"], "请在软件设置中选择匹配的无渲染组件 APK。")
    installed = device.package_path(backend, ANGLE)
    if installed:
        result = backend._adb("device-driver-sha", ("shell", "sha256sum", installed), timeout_seconds=60)
        check(result.succeeded and len(result.stdout.split()) == 2, "无法核对已安装的无渲染组件。")
        if result.stdout.split()[0] != info["sha256"]:
            check(result.stdout.split()[0] == "0ea5284f0f92b074479403936a81a1f53bc9b0e187d07ae3c4c1d478626b61ea",
                  "设备已有其他版本的 ANGLE，请选择对应组件或使用独立设备。")
            progress("备份并升级早期测试组件")
            backup_path = backup / "angle.apk"
            pulled = backend._adb("device-previous-driver", ("pull", installed, str(backup_path)), timeout_seconds=90)
            check(pulled.succeeded and backup_path.is_file() and digest(backup_path) == result.stdout.split()[0],
                  "原组件备份未完成，未更新。")
            device.validate_apk(sources.python, sources.observer, ANGLE)
            updated = backend._adb("device-update-driver", ("install", "-r", "--force-queryable", str(sources.observer)),
                                   timeout_seconds=180, mutating=True)
            check(updated.succeeded, "Android 拒绝更新 ANGLE，请核对签名。")
    else:
        progress("安装无渲染组件")
        device.install_missing(backend, sources.python, sources.observer, ANGLE)
    device.verify_angle(backend, info["sha256"])
    item["observer"] = info


def _enable(item, backend, instance, sources, progress, persist):
    check(device.package_path(backend, backend.package), "请先安装游戏。")
    if mumu_angle.supported(item):
        return mumu_angle.enable(item, backend, instance, sources, progress, persist)
    if backend.package == EN:
        check(item.get("enProfile"), "美服使用 ARM64 运行组件。请使用已适配的美服 Redroid 镜像。")
    before = backend._read_angle_settings()
    try:
        expected = angle_routes.enable(before, backend._expected_angle_settings())
    except ValueError as exc:
        raise ConsoleError(str(exc)) from exc
    if any(p != backend.package and mode == "angle" for p, mode in angle_routes.entries(before).items()):
        info = observer(sources)
        check(info, "请先选择无渲染组件。")
        # The APK is global. Never upgrade another app's live driver.
        device.verify_angle(backend, info["sha256"])
    debuggable, root = root_info(backend)
    if not debuggable and not root:
        raise ConsoleError("此 Android 没有可用的调试或 Root 能力。请在模拟器设置开启 Root 并重启后重测。")
    _close(backend)
    original_driver = item.get("observer", {})
    with tempfile.TemporaryDirectory(prefix="alas-driver-") as path:
        backup = Path(path)
        try:
            _ensure_observer(item, backend, sources, progress, backup)
            if before != expected:
                item.setdefault("angleBaseline", before)
                item["original"] = before
                persist(item)
                _apply(backend, before, expected)
            progress("按无渲染模式冷启动并核对游戏状态")
            backend._launch_game_process(instance, 60, "device-null-stop", "device-null-launch")
            result = _probe(item, backend, wait=True)
            if result[0] == "incompatible":
                raise UnsupportedDriver(result[1])
            if result[0] == "waiting":
                raise ConsoleError(result[1])
            item.pop("driver_refusal", None)
            item["null"] = True
            return result
        except Exception:
            if backend._read_angle_settings() == expected:
                _close(backend)
                _apply(backend, expected, before)
            item["null"] = before == expected
            if not item["null"]:
                item.pop("original", None)
                if "angle" not in angle_routes.entries(before).values():
                    item.pop("angleBaseline", None)
            old = backup / "angle.apk"
            if old.is_file() and digest(old) == "0ea5284f0f92b074479403936a81a1f53bc9b0e187d07ae3c4c1d478626b61ea":
                actual = device.package_path(backend, ANGLE)
                if actual and backend._adb("device-driver-checksum", ("shell", "sha256sum", actual)).stdout.split() == [
                        sources.observer_sha, actual]:
                    progress("恢复先前的 ANGLE 组件")
                    result = backend._adb("device-restore-driver", ("install", "-r", "-d", str(old)),
                                          timeout_seconds=180, mutating=True)
                    check(result.succeeded, "无法恢复原 ANGLE 组件，请在实例管理中检查。")
                    device.verify_angle(backend, digest(old))
            item["observer"] = original_driver
            raise


def _login(item, backend, instance, sources, persist):
    check(device.package_path(backend, backend.package), "请先安装游戏。")
    check(sources.mirror or os.getenv("ALAS_NODE_FILE"), "请安装 scrcpy 或通过桌面端远程登录。")
    current = backend._read_angle_settings()
    was_null = angle_routes.matches(current, backend._expected_angle_settings())
    normal = _normal(item, current, backend.package) if was_null else current
    _close(backend)
    item["login"] = {"id": secrets.token_hex(10), "restore": was_null, "normal": normal,
                     "client": client_id(backend.package), "before": current}
    persist(item)
    try:
        _apply(backend, current, normal)
        response = backend._adb("device-login-start", ("shell", "am", "start", "-W", "--es", "unity", "-force-gfx-st",
                                                       "-n", backend.component), mutating=True, timeout_seconds=60)
        check(response.succeeded and device.current_pid(backend), "官方登录窗口启动失败。")
        return device.show_login(backend, sources.mirror)
    except Exception:
        if was_null and backend._read_angle_settings() == normal:
            _close(backend)
            _apply(backend, normal, current)
        item.pop("login", None)
        raise


def _finish(item, backend, instance):
    info = item.get("login")
    check(info, "没有进行中的登录。")
    if not info["restore"]:
        item.pop("login", None)
        return "device", "登录窗口已关闭，保留原有渲染模式。", None
    current = backend._read_angle_settings()
    expected = info.get("before") or backend._expected_angle_settings()
    check(angle_routes.matches(expected, backend._expected_angle_settings()), "登录客户端与图形设置不一致。")
    check(current in (expected, info["normal"]), "登录期间图形设置被修改，已保留当前值。")
    _close(backend)
    _apply(backend, current, expected)
    item["null"] = True
    item.pop("login", None)
    backend._launch_game_process(instance, 60, "device-login-stop", "device-login-null")
    return _probe(item, backend, wait=True)


def continue_login(item, bundle, progress, stop):
    """Only ALAS may enter the game. The device manager does not handle credentials."""
    check(not item.get("login"), "请先关闭官方登录窗口。")
    backend, instance = boot(item, progress)
    manifest = read_json(bundle.directory / "manifest.json", "配置清单")[0]
    check(backend.package != EN or manifest.get("scheduler_en_restart_profile"),
          "美服请先选择已适配的 MuMu Android 15 或转译版 Redroid。")
    device.check_ready_for_launch(backend, manifest)
    cold = not device.current_pid(backend)
    if cold:
        backend._launch_game_process(instance, 60, "device-resume-stop", "device-resume-launch")
    state, message, sample = _probe(item, backend, wait=cold)
    if state == "ready" and sample:
        progress("ALAS 正在继续登录和检查资源更新")
        check_target(item)
        code = device.native_login(bundle, manifest, stop)
        if code == 2 or stop.is_set():
            state, message = "device", "已停止 ALAS 登录，游戏仍保留在实例中。"
        elif code:
            state, message = "login", "登录未完成。请检查客户端授权、所选服务器和游戏资源。"
        else:
            message = "ALAS 已确认游戏主页。"
    return {"action": "enterGame", "state": state, "message": message, "ready": state == "ready",
            "steps": [], "at": datetime.now().astimezone().isoformat(timespec="seconds")}


def operate(item, operation, sources, progress, persist, *, origin=None, watch=None, game_sources=None):
    """The host retains its normal endpoint lease, including during rendered login."""
    report = {"action": operation, "steps": [], "ready": False}
    def finish(state, message, sample=None):
        report.update(state=state, message=message, ready=state == "ready",
                      at=datetime.now().astimezone().isoformat(timespec="seconds"))
        if sample:
            report.update(sample)
        return report

    def step(title, text):
        report["steps"].append({"title": title, "text": text})

    check(not item.get("login") or operation in ("finishLogin", "mirror", "check"),
          "请先结束临时登录并恢复图形设置。")
    if operation in ("stop", "restart"):
        power_off(item)
        for row in item.get("clients", {}).values():
            row.pop("report", None)
        if operation == "stop":
            return finish("stopped", "已关闭模拟器，保留数据。")
    backend, instance = boot(item, progress, power=operation in ("start", "restart", "prepare"))
    step("Android", backend.serial)
    debuggable, root = root_info(backend)
    step("系统", "Root 已开启" if root else "调试系统" if debuggable else "Root 未开启")
    if operation in ("start", "check", "restart") and "clients" in item and not item.get("login"):
        status = inventory(backend)
        for key, row in status.items():
            if PACKAGES[key] != backend.package:
                state = item["clients"][key]
                if any(field in state and state[field] != value for field, value in row.items()):
                    state.pop("report", None)
                state.update(row)
    game = device.package_path(backend, backend.package)
    item["installed"] = bool(game)
    client_label = "国服" if backend.package == CN else "美服"
    step("游戏", client_label + " · " + packages.version(backend) if game else "未安装")
    game_step = report["steps"][-1]
    report["installed"] = bool(game)
    if operation == "mirror":
        device.show_login(backend, sources.mirror)
        return finish("device", "已打开 Android 窗口。")
    if operation == "login":
        process = _login(item, backend, instance, sources, persist)
        if watch:
            watch(item, process)
        return finish("login", "请在官方窗口中登录，关闭窗口后将自动恢复先前模式。")
    if operation == "finishLogin":
        return finish(*_finish(item, backend, instance))
    if operation == "restore":
        if backend.package in item.get("systemAngle", {}).get("clients", []):
            mumu_angle.restore(item, backend, progress, persist, sources.home)
        else:
            restore(item, backend)
        return finish("normal", "已恢复原图形设置，下次从模拟器打开游戏将正常渲染。")
    if operation == "importGame":
        source, _ = boot(origin, progress)
        value = packages.transfer_game(sources, source, backend, progress)
        item["installed"] = report["installed"] = True
        game_step["text"] = client_label + " · " + value
        return finish("device", "已从来源设备安装游戏 · " + value)
    if operation == "resources":
        source, _ = boot(origin, progress)
        return finish("device", resources.copy_resources(source, backend, progress,
                                                            upload=emulators.local_kvm_upload(item)))
    if operation == "installGame" or (operation == "prepare" and not game):
        if game_sources:
            sources = game_sources()
            check_target(item)
            check(game == device.package_path(backend, backend.package), "游戏下载期间设备状态已变化，请重新检测。")
        value = packages.install(sources, backend, progress)
        item["installed"] = report["installed"] = True
        game_step["text"] = client_label + " · " + value
        if operation == "installGame":
            return finish("device", "游戏安装完成 · " + value)
    if operation in ("enable", "prepare"):
        return finish(*_enable(item, backend, instance, sources, progress, persist))
    installed = device.package_path(backend, ANGLE)
    route = angle_routes.matches(backend._read_angle_settings(), backend._expected_angle_settings())
    if item.get("login"):
        return finish("login", "请先在官方窗口完成登录。")
    item["null"] = bool(installed and route)
    step("无渲染", "已配置，需核对游戏进程" if item["null"] else "未启用")
    if not game:
        return finish("missing", "已连接，请安装游戏。")
    if operation in ("start", "restart"):
        return finish("device", "Android 已启动。")
    if not item["null"]:
        if mumu_angle.supported(item):
            return finish("normal", "当前为普通渲染。可安装独立系统盘 ANGLE 并验证无渲染。")
        if item.get("kind") == "mumu" and item.get("androidVersion") == "12.0" and not debuggable:
            return finish("normal", mumu_angle.UNSUPPORTED_12)
        if item.get("driver_refusal") and not debuggable:
            return finish("incompatible", "该 Android 系统上次拒绝加载 ANGLE。可从此设备新建无头实例，复用游戏和公共资源。")
        if backend.package == EN and not item.get("enProfile"):
            return finish("normal", "美服需要 ARM64 转译组件。可从此设备新建美服 Redroid。")
        if not debuggable and not root:
            return finish("normal", "未检测到 Root，请在模拟器设置中开启 Root 并重启后检测。")
        return finish("normal", "当前为普通渲染。点击启用无渲染可进行实际加载验证。")
    if not item.get("observer"):
        item["observer"] = observer(sources)
    check(item.get("observer", {}).get("sha256"), "请在软件设置中指定无渲染组件。")
    device.verify_angle(backend, item["observer"]["sha256"])
    if operation == "launch" and not device.current_pid(backend):
        backend._launch_game_process(instance, 60, "device-game-stop", "device-game-launch")
    if not device.current_pid(backend):
        return finish("device", "Android 已连接，游戏未启动。")
    return finish(*_probe(item, backend, wait=operation == "launch", benchmark=operation == "benchmark"))
