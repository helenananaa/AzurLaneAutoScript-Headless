"""Use the shared runtime for Android lifecycle and typed observations, without starting any task."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import alas_headless.angle_routes as angle_routes
from ..config_sync import endpoint_lock
from ..game_monitor import connection_observation
from ..console.files import ConsoleError, check, read_json
from ..console.service import ROOT
from ..oracle.errors import ObserverTransportError
from ..oracle.transport import AdbObserverBridge
from ..runtime_backends import ExternalAdbBackend, RuntimeBackendError, WslRedroidBackend, backend_from_config
from ..runtime_command import RuntimeCommandExecutor, RuntimeExecutionPolicy
from .host import endpoint, first_start
from .install import run
from .profiles import write_json
from .sources import ANGLE, CN, EN, digest, observer_identity

COMPONENT = CN + "/com.manjuu.azurlane.MainActivity"
SDK = CN + "/com.gsc.phone_login.PhoneLoginActivity"
AGREEMENT = CN + "/com.base.gsc_agreement_library.AgreementWebActivity"
MESSAGES = {
    "adb-ready-timeout": "无法连接 ADB。请检查实例是否启动、授权状态和端口。",
    "android-framework-ready-timeout": "Android 尚未完成启动，请稍后重试。",
    "observer-driver-revision-mismatch": "游戏加载的无渲染组件版本与实例不匹配。",
    "angle-routing-mismatch": "无渲染路由未生效，请关闭游戏后初始化。",
    "wsl-project-candidate-mismatch": "Redroid 镜像不匹配，请选择创建此容器时的镜像。",
    "wsl-project-candidate-unavailable": "找不到 Redroid 镜像说明，请检查本机镜像目录。",
    "wsl-container-inspect-failed": "找不到指定的 Redroid，请检查 Docker 和实例名称。",
    "wsl-project-start-failed": "Redroid 启动失败，请检查 WSL、Docker 和 Binder。",
    "wsl-project-stop-failed": "Redroid 未正常停止，请检查 WSL 和 Docker。",
}


def backend_for(runtime):
    endpoint(runtime["serial"])
    check(runtime["package"] in (CN, EN)
          and runtime["component"] == runtime["package"] + "/com.manjuu.azurlane.MainActivity"
          and runtime.get("angle_package", ANGLE) == ANGLE
          and runtime.get("unity_command_line", "-force-gfx-st") == "-force-gfx-st",
          "实例的游戏包、启动入口或无渲染组件不匹配。")
    backend = backend_from_config(runtime, RuntimeCommandExecutor(RuntimeExecutionPolicy(True, True)))
    check(isinstance(backend, (WslRedroidBackend, ExternalAdbBackend)) and backend.launch_game
          and backend.unity_command_line == "-force-gfx-st", "此实例没有匹配的本机无渲染连接。")
    return backend


def package_path(backend, package):
    result = backend._adb("setup-package", ("shell", "cmd", "package", "path", package))
    text = result.stdout.strip()
    if not text and result.returncode == 1 and not result.stderr.strip():
        return None
    check(result.succeeded, "无法读取 Android 应用列表，请确认已完成系统启动。")
    if not text:
        return None
    if package == ANGLE:
        from .mumu_angle import APK
        if text == "package:" + APK:
            return APK
        check(len(text.splitlines()) == 1, "无渲染组件存在多个路径，无法确认版本。")
    paths = [line[8:] for line in text.splitlines() if line.startswith("package:") and line.endswith("/base.apk")]
    check(len(paths) == 1 and re.fullmatch(r"/[a-zA-Z0-9+_.~=/\-]+", paths[0]), "无法验证已安装应用的路径。")
    return paths[0]


def current_pid(backend):
    response = backend._adb("setup-pid", ("shell", "pidof", backend.package))
    raw = response.stdout.strip()
    if not raw and response.returncode in (0, 1) and not response.stderr.strip():
        return None
    check(response.succeeded and raw.isdigit(), "无法唯一确认游戏进程。")
    return int(raw)


def verify_angle(backend, sha):
    apk = package_path(backend, ANGLE)
    check(apk and re.fullmatch("[a-f0-9]{64}", sha), "未安装匹配的无渲染组件，请先初始化。")
    result = backend._adb("setup-angle-sha", ("shell", "sha256sum", apk), timeout_seconds=30)
    check(result.succeeded and result.stdout.split() == [sha, apk],
          "Android 中的无渲染组件与所选 APK 不同。请选择匹配的组件或新建独立实例。")


def read_installed_observer(runtime, destination):
    """Import only the project's observer from the selected Android, never the game or its data."""
    check(runtime["backend"] == "external-adb", "只可从已连接的 Android 读取组件。")
    backend = backend_for(runtime)
    with endpoint_lock(backend.serial):
        try:
            instance = backend.start({})
            backend.wait_adb(instance, 8)
            backend.wait_android_ready(instance, 12)
            path = package_path(backend, ANGLE)
            from .mumu_angle import APK
            check(path and (path.startswith("/data/app/") or path == APK) and ".." not in path.split("/"),
                  "设备还没有安装可读取的无渲染组件，请返回运行环境页选择 APK。")
            result = backend._adb("setup-read-observer", ("pull", path, str(destination)), timeout_seconds=60)
            check(result.succeeded and destination.is_file(), "不能读取设备上的无渲染组件，请返回选择本机 APK。")
            info = observer_identity(destination)
            verify_angle(backend, info["sha256"])
            return info
        except RuntimeBackendError as exc:
            raise ConsoleError(MESSAGES.get(exc.code, "无法从目标设备读取无渲染组件，请检查连接。")) from exc


def check_ready_for_launch(backend, manifest):
    check(package_path(backend, backend.package), "尚未安装游戏，请在实例管理中安装。")
    verify_angle(backend, manifest["observer"]["sha256"])
    if backend.package == EN and manifest.get("machine", {}).get("kind") == "mumu":
        from .mumu_angle import verify_guest
        verify_guest(backend)
    check(angle_routes.matches(backend._read_angle_settings(), backend._expected_angle_settings()),
          "无渲染路由尚未生效，请关闭游戏后初始化。")


def validate_apk(python, path, package):
    check(path and path.is_file() and path.suffix.lower() == ".apk", "请选择对应的本机 APK。")
    name = run([python, "-B", "-c",
                "import sys,apkutils2; print(apkutils2.APK(sys.argv[1]).manifest.package_name)", path],
               ROOT, "无法读取 APK，请使用完整的 Android 安装包。", 90, capture=True)
    check(name.strip() == package.encode("ascii"), "APK 的包名与所选实例不符。请检查游戏客户端及无渲染组件。")


def install_missing(backend, python, path, package):
    validate_apk(python, path, package)
    check(not package_path(backend, package) and current_pid(backend) is None, "设备状态已变化，未覆盖安装。")
    # adb install defaults to -r on recent platform-tools. -R explicitly refuses replacement.
    flags = ("--force-queryable",) if package == ANGLE else ()
    result = backend._adb("setup-install", ("install", "-R", *flags, str(path)), timeout_seconds=600, mutating=True)
    check(result.succeeded and package_path(backend, package),
          "安装未成功。请检查 APK 架构、设备空间、ADB 安装权限和已安装版本。")


def initialize(backend, instance, bundle, manifest, sources, progress):
    check(current_pid(backend) is None, "请先在 Android 退出游戏，再初始化无渲染环境。")
    abi = backend._adb("setup-abi", ("shell", "getprop", "ro.product.cpu.abilist"))
    check(abi.succeeded and "x86_64" in abi.stdout.strip().split(","), "此无渲染组件需要 x86_64 Android。")
    info = manifest["observer"]
    check(re.fullmatch(r"[\w.-]+\.apk", info["file"]), "组件文件名无效。")
    observer = bundle.directory / info["file"]
    installed = package_path(backend, ANGLE)
    if not installed:
        check(observer.is_file() and digest(observer) == info["sha256"], "组件文件与运行包记录不符。")
        progress("安装无渲染组件")
        install_missing(backend, manifest["python"], observer, ANGLE)
    verify_angle(backend, info["sha256"])
    if not package_path(backend, CN):
        check(sources.game, "尚未安装游戏。请选择国服官方 APK 后再点初始化。")
        progress("正在安装游戏，较大的安装包需要几分钟")
        install_missing(backend, manifest["python"], sources.game, CN)
    progress("配置并核对 ANGLE NULL")
    values = backend._read_angle_settings()
    angle_routes.enable(values, {angle_routes.DRIVER: ANGLE, angle_routes.PACKAGES: CN, angle_routes.DIALOG: "0"})
    check(current_pid(backend) is None, "游戏进程已变化，请退出游戏后重试。")
    try:
        backend._configure_angle_routing(instance)
    except Exception:
        backend._restore_angle_routing(instance)
        raise


class TranslatedBridge(AdbObserverBridge):
    """Read the guest publisher for a translated ARM64 Unity process."""
    _SOCKET_PREFIX = "localabstract:alas.g3.arm64."


def measure(backend, revision, seconds, samples=3, *, observe=False):
    """Require an advancing, foreground, process-matched Unity publisher. No action is performed."""
    factory = TranslatedBridge if backend.package == EN else backend.bridge_factory
    bridge = factory(backend.serial, backend.package, adb=backend.adb,
                                    adb_server_port=backend.adb_server_port, command_timeout_seconds=6)
    deadline = time.monotonic() + seconds
    try:
        bridge.open()
        check(bridge.foreground_component() == backend.component, "请先将游戏切到前台。")
        readings = []
        while time.monotonic() < deadline:
            tick = time.monotonic()
            capture = observe and len(readings) == samples - 1
            sample = backend.read_observer_sample(bridge, revision, fresh=True, include_state=capture)
            elapsed = time.monotonic() - tick
            if sample and (not readings or sample["generation"] > readings[-1][0]):
                readings.append((sample["generation"], elapsed))
                if len(readings) == samples:
                    observation = None
                    if capture and sample.get("state"):
                        # This read is optional and confined to a user-requested check.
                        # The benchmark and running scheduler never pay for it.
                        try:
                            ui = bridge.request("GET /v1/ui\n")
                        except (ObserverTransportError, OSError, ValueError):
                            ui = {}
                        try:
                            if time.monotonic() - tick < 2.5:
                                observation = connection_observation(sample, ui)
                        except (KeyError, TypeError, AttributeError, ValueError):
                            pass
                    check(bridge.foreground_component() == backend.component and current_pid(backend) == bridge.pid,
                          "游戏前台或进程已变化，请重新检测。")
                    return {"generation": readings[-1][0], "samples": samples,
                            **({"observation": observation} if observation else {}),
                            "latency": round(sum(ms for _, ms in readings) * 1000 / samples, 1)}
            time.sleep(0.15)
        return None
    finally:
        bridge.close()


def show_login(backend, mirror, *, forwarded=False):
    if os.getenv("ALAS_NODE_FILE") and not forwarded:
        from ..remote.window import RemoteWindow
        return RemoteWindow()
    check(mirror and mirror.is_file(), "请先选择本机 scrcpy.exe，或使用 Android 自带的交互窗口。")
    env = dict(os.environ, ADB=str(backend.adb), ANDROID_ADB_SERVER_PORT=str(backend.adb_server_port))
    process = subprocess.Popen([str(mirror), "--serial", backend.serial, "--window-title", "ALAS · Android",
                                "--no-clipboard-autosync", *(["--force-adb-forward"] if forwarded else [])], cwd=mirror.parent, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        process.wait(timeout=1.2)
    except subprocess.TimeoutExpired:
        return process
    raise ConsoleError("无法打开 Android 窗口，请检查 scrcpy 版本、ADB 和显示环境。")


def native_login(bundle, manifest, stop):
    """The host owns the device lease, ALAS in its own Python owns the entire login flow."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("ALAS_SEMANTIC_")
           and key not in ("PYTHONHOME", "VIRTUAL_ENV", "PYTHONPATH")}
    env.update(PYTHONUTF8="1", PATH=manifest.get("adb_directory", str(Path(sys.executable).parent)) + os.pathsep + env.get("PATH", ""))
    if stop.is_set():
        return 2
    worker = ROOT / "scripts/python/run_alas_setup_login.py"
    with subprocess.Popen([manifest["python"], "-B", str(worker), str(bundle.directory)], cwd=ROOT, env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
        while process.poll() is None:
            if stop.wait(.3):
                process.stdin.close()
                break
        return process.wait()


def operate(bundle, sources, action, progress, stop=None):
    """Only a user-initiated launch may open the client. A check never starts a stopped container."""
    runtime = read_json(bundle.runtime_path, "设备配置")[0]
    manifest_path = bundle.directory / "manifest.json"
    manifest = read_json(manifest_path, "运行包")[0]
    backend = backend_for(runtime)
    result = {"steps": [], "ready": False, "action": action}

    def passed(title, text):
        result["steps"].append({"title": title, "text": text})

    def finish(message, state):
        return dict(result, message=message, state=state, ready=state == "ready",
                    at=datetime.now().astimezone().isoformat(timespec="seconds"))

    try:
        managed = isinstance(backend, WslRedroidBackend)
        progress("核对所选设备")
        if managed:
            fresh = manifest.get("create_project") is True
            if fresh:
                if action not in ("initialize", "startDevice"):
                    return finish("新实例尚未初始化，请先创建并启动 Redroid。", "pending")
                check(runtime["project_instance"] == "alas-" + bundle.directory.name, "新实例标识不匹配。")
                first_start(runtime, progress)
            project = backend.existing_project()
            if fresh:
                manifest["create_project"] = False
                write_json(manifest_path, manifest)
            if action == "stopDevice":
                if project["initially_running"]:
                    progress("正在停止 Redroid 并保留用户数据")
                    backend._stop_task("setup-stop")
                    check(not backend._task_running(), "Redroid 尚未停止。")
                return finish("Redroid 已停止，实例数据已保留。", "stopped")
            if not project["initially_running"] and action not in ("initialize", "startDevice", "launch"):
                return finish("容器已停止，请先启动实例。", "stopped")
            progress("等待 Redroid 启动")
            instance = backend.start(project)
            passed("Redroid", runtime["project_instance"] + " · 运行中")
        else:
            check(action not in ("startDevice", "stopDevice"), "外部 Android 的开关机由其自身管理。")
            instance = backend.start({})
        progress("连接 ADB 并等待 Android 就绪")
        backend.wait_adb(instance, 45 if managed else 8)
        passed("ADB", backend.serial)
        backend.wait_android_ready(instance, 90 if managed else 12)
        passed("Android", "启动完成，应用管理服务可用")
        if action == "initialize":
            initialize(backend, instance, bundle, manifest, sources, progress)
        if not package_path(backend, CN):
            return finish("未安装游戏，请选择国服官方 APK 并初始化。", "missing")
        passed("游戏客户端", CN)
        if not package_path(backend, ANGLE):
            return finish("未安装无渲染组件，请先初始化。", "missing")
        verify_angle(backend, manifest["observer"]["sha256"])
        if not angle_routes.matches(backend._read_angle_settings(), backend._expected_angle_settings()):
            return finish("尚未配置 ANGLE NULL，请退出游戏后初始化。", "missing")
        passed("ANGLE NULL", "组件和游戏路由已匹配")
        if action == "login":
            show_login(backend, sources.mirror)
            return finish("已打开本机 Android 窗口。请在 SDK 页面完成登录，再检测连接。", "login")
        cold = not current_pid(backend)
        if cold:
            if action != "launch":
                return finish("设备就绪。请启动游戏，再检测游戏状态。", "device")
            progress("正在以无渲染模式启动游戏")
            backend._launch_game_process(instance, 60, "setup-before-launch", "setup-launch")
        progress("正在确认前台游戏进程与连续状态")
        # On first boot Unity can publish a handful of frames before Android
        # hands off to the official agreement or SDK sign-in activity.
        wait = time.monotonic() + (35 if cold else 3)
        stable_since = None
        while True:
            activity = backend._adb("setup-foreground", ("shell", "dumpsys", "activity", "activities"))
            match = AdbObserverBridge._FOREGROUND_PATTERN.search(activity.stdout) if activity.succeeded else None
            foreground = match.group(1) if match else ""
            if foreground == backend.component:
                if stable_since is None:
                    stable_since = time.monotonic()
                if not cold or time.monotonic() - stable_since >= 5:
                    break
            else:
                stable_since = None
            if foreground == AGREEMENT:
                return finish("请在 Android 窗口查看并处理官方协议，随后重新检测连接。", "agreement")
            if foreground == SDK or (foreground != backend.component and foreground.startswith(CN + "/")
                                     and time.monotonic() >= wait):
                return finish("请在本机 Android 窗口完成客户端授权或登录，然后重新检测。", "login")
            if time.monotonic() >= wait:
                return finish("未检测到前台游戏。请检查 Android 中的启动或授权提示。", "waiting")
            time.sleep(.6)
        passed("前台进程", "已匹配游戏入口")
        readings = measure(backend, manifest["observer"]["revision"], 20 if action == "launch" else 6,
                           8 if action == "benchmark" else 3, observe=action == "check")
        if not readings:
            return finish("游戏状态尚未连续更新。请检查资源下载、SDK 登录或组件版本后重新检测。", "waiting")
        result.update(readings)
        passed("游戏状态", f'{readings["samples"]} 次连续更新 · 平均读取 {readings["latency"]} ms')
        if action == "enterGame":
            progress("ALAS 正在处理登录和游戏资源更新。首次下载可能需要较长时间。")
            status = native_login(bundle, manifest, stop)
            if status == 2 or stop.is_set():
                return finish("已停止 ALAS 登录，游戏仍保留在实例中。", "device")
            if status != 0:
                return finish("登录未完成。请检查 Android 窗口、区服和 ALAS 日志，再继续登录。", "login")
            passed("ALAS 登录", "已确认游戏主页")
            return finish("登录完成。可在任务管理中启动调度。", "ready")
        return finish("无渲染连接正常。首次使用请先完成官方授权，再由 ALAS 继续登录。", "ready")
    except RuntimeBackendError as exc:
        return finish(MESSAGES.get(exc.code, "设备检查未通过，请检查实例与组件版本。") + f"（{exc.code}）", "error")
    except ObserverTransportError:
        return finish("游戏状态通道暂不可用，请检查游戏前台、SDK 登录和组件版本。", "waiting")
    except ConsoleError as exc:
        return finish(str(exc), "error")
