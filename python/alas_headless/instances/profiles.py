"""Materialize a self-contained native profile. Never clone another user's data or session."""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from ..config_sync import replace_settings
from ..console import control
from ..console.files import Bundle, check, read_json
from ..console.settings import Schema
from ..console.task_fields import resolve_campaign_defaults
from ..headless_settings import adapt_for_headless
from .host import endpoint, external_config, project_config
from .install import check_worker
from .sources import CN, EN, digest, installed, server_choices, server_label


def atomic_write(path, raw):
    check(path.resolve() == path, "文件路径已重定向。")
    temp = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".write-", delete=False) as f:
            temp = Path(f.name)
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        replace_settings(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def encoded(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8") + b"\n"


def write_json(path, data):
    atomic_write(path, encoded(data))


def label(value):
    name = value.strip()
    check(0 < len(name) <= 32 and name.isprintable(), "名称需要 1–32 个可显示字符。")
    return name


def validate_existing(directory):
    bundle, data = Bundle.load(directory)
    manifest = read_json(directory / "manifest.json", "实例")[0]
    check(installed(bundle.root), "找不到无渲染版 ALAS。普通 ALAS 请用“导入任务配置”。")
    if manifest.get("schema") == "alas-headless.task-profile/v2":
        check(bundle.package in (CN, EN) and control.eligible(bundle), "配置的模拟器地址无效。")
        return bundle
    check(bundle.package == CN or bundle.package == EN and manifest.get("scheduler_en_restart_profile"),
          "该客户端没有匹配的无渲染登录适配。")
    check(control.eligible(bundle) and re.fullmatch("[0-9a-f]{40}", manifest["observer"]["revision"]),
          "请选择具有无渲染组件信息的本机 Headless 运行包。")
    python = Path(manifest.get("python", ""))
    check(python.is_absolute() and python.is_file() and python.name.lower() in (("python", "python3", "python3.11") if os.name == "posix" else ("python.exe",)), "未找到运行包内的 Python。")
    if bundle.backend != "unbound":
        control.validate_daily(bundle, data)
    return bundle


def merge_config(template, imported):
    """Match upstream keys, retain native timers/progress, never import device paths or notification credentials."""
    check(isinstance(imported.get("Alas"), dict) and isinstance(imported["Alas"].get("Emulator"), dict),
          "请选择 ALAS 的 config 目录中的任务 JSON。")
    tasks = 0
    for task, default in template.items():
        if task not in imported or task == "Benchmark":
            continue
        section = imported[task]
        check(isinstance(section, dict), "ALAS 任务配置格式无效。")
        for group, values in default.items():
            if group not in section or task == "Alas" and group in ("Emulator", "EmulatorInfo", "DropRecord"):
                continue
            source = section[group]
            check(isinstance(source, dict), "ALAS 配置分组格式无效。")
            if group == "Scheduler":
                check(source.get("Command", values.get("Command")) == values.get("Command"),
                      "导入的任务与 ALAS 命令不匹配。")
                tasks += 1
            for key, original in values.items():
                if key not in source or key in ("OnePushConfig", "Command"):
                    continue
                incoming = source[key]
                check(not isinstance(incoming, (dict, list)) or isinstance(incoming, type(original)),
                      "ALAS 配置字段与当前版本不兼容。")
                if group == "Scheduler" and key == "Enable":
                    check(type(incoming) is bool, "任务开关格式无效。")
                values[key] = incoming
    check(tasks, "文件未包含匹配的 ALAS 任务。")


def copy_alas(sources, target):
    target.mkdir()
    exclude = shutil.ignore_patterns("__pycache__", "*.pyc", ".git", "*.log", ".pytest_cache", "node_modules")
    for name in ("campaign", "module", "deploy", "assets"):
        shutil.copytree(sources.root / name, target / name, ignore=exclude)
    shutil.copyfile(sources.root / "alas.py", target / "alas.py")
    folder = target / "config"
    folder.mkdir()
    for item in ("template.json", "deploy.template.yaml"):
        shutil.copyfile(sources.root / "config" / item, folder / item)
    prepare_deploy(sources, target)


def prepare_deploy(sources, target):
    """Initialize only a missing deployment file in the shared installation."""
    folder = target / "config"
    if (folder / "deploy.yaml").exists():
        return
    deploy = (folder / "deploy.template.yaml").read_text(encoding="utf-8-sig")
    for key, value in {
        "AdbExecutable": (sources.adb or Path("adb.exe")).as_posix(), "PythonExecutable": sources.python.as_posix(),
        "AutoUpdate": False, "InstallDependencies": False, "ReplaceAdb": False, "InstallUiautomator2": False,
    }.items():
        # ALAS deploy.utils.poor_yaml_read retains JSON double quotes in path values.
        literal = str(value).lower() if isinstance(value, bool) else value
        deploy, count = re.subn(r"(?m)^([ ]*" + key + r":)[^\n]*$",
                                lambda m: m[1] + " " + literal, deploy)
        check(count == 1, "ALAS 部署模板不匹配。")
    with (folder / "deploy.yaml").open("x", encoding="utf-8") as out:
        out.write(deploy)


def apply_server(root, server, manifest, emulator):
    choices = {entry["id"]: entry["label"] for entry in server_choices(root)}
    check(server in choices, "请选择此版本 ALAS 提供的区服。")
    emulator["ServerName"] = server
    if server != "disabled":
        manifest["scheduler_cn_login_server"] = server_label(choices[server])
    else:
        manifest.pop("scheduler_cn_login_server", None)


def create(sources, key, spec, progress, imported=None):
    check(sources.root and sources.python and sources.adb, "请先准备 ALAS 运行环境和 ADB。")
    use_installed = getattr(spec, "useInstalled", False)
    if use_installed:
        check(spec.mode == "adb", "请选择已连接的 Android。")
    else:
        check(sources.observer and sources.driver and sources.observer_sha, "请选择无渲染组件 APK。")
        check(digest(sources.observer) == sources.observer_sha, "无渲染组件已变化，请重新选择。")
    progress("检查 ALAS 运行依赖")
    check_worker(sources.python)
    data = read_json(sources.root / "config/template.json", "ALAS 模板")[0]
    if imported is not None:
        merge_config(data, imported)
    fresh = spec.mode == "new"
    if spec.mode == "adb":
        runtime = external_config(spec.serial, sources.adb)
    else:
        progress("检查 WSL 实例、端口与镜像")
        name = "alas-" + key if fresh else spec.project
        runtime = project_config(sources, spec.distro, name, spec.port, spec.cleanup, create=fresh)
    parent = sources.home / "instances"
    parent.mkdir(parents=True, exist_ok=True)
    directory = parent / key
    check(directory.resolve() == directory and not directory.exists(), "实例目录冲突，请重试。")
    manifest = {
        "schema": "alas-headless.local-profile/v1", "scheduler_managed": True, "scheduler_seed": "alas",
        "scheduler_config": "alas", "runtime_config": "runtime.json", "alas_root": str(directory / "alas"),
        "python": str(sources.python), "adb_directory": str(sources.adb.parent),
        "observer": {"revision": sources.driver, "file": "AngleLibraries.apk", "sha256": sources.observer_sha},
        "create_project": fresh,
    }
    emulator = data["Alas"]["Emulator"]
    emulator.update(Serial=runtime["serial"], PackageName=runtime["package"], AdbRestart=False)
    apply_server(sources.root, spec.server, manifest, emulator)
    resolve_campaign_defaults(data, Schema.load(sources.root).args)
    adapt_for_headless(data)
    with TemporaryDirectory(dir=parent, prefix=".setup-") as temp:
        stage = Path(temp) / "profile"
        stage.mkdir()
        apk = stage / "AngleLibraries.apk"
        if use_installed:
            from .device import read_installed_observer
            progress("从所选设备读取和校验已安装的无渲染组件")
            manifest["observer"].update(read_installed_observer(runtime, apk))
        else:
            shutil.copyfile(sources.observer, apk)
            check(digest(apk) == sources.observer_sha, "复制的无渲染组件不完整。")
        progress("生成独立的 ALAS 配置、任务目录和运行包")
        copy_alas(sources, stage / "alas")
        write_json(stage / "runtime.json", runtime)
        write_json(stage / "alas/config/alas.json", data)
        write_json(stage / "manifest.json", dict(manifest, alas_root=str(stage / "alas")))
        bundle, _ = Bundle.load(stage)
        control.validate_daily(bundle, data)
        schema = Schema.load(bundle.root)
        check(not schema.warning, "ALAS 设置元数据不完整，请重新准备运行环境。")
        schema.schedule(data, None, datetime.now())
        write_json(stage / "manifest.json", manifest)
        stage.rename(directory)
    return directory


def details(bundle, data):
    runtime = read_json(bundle.runtime_path, "设备配置")[0]
    manifest = read_json(bundle.directory / "manifest.json", "运行包")[0]
    emulator = data["Alas"]["Emulator"]
    push = data["Alas"].get("Error", {}).get("OnePushConfig") or ""
    return {
        "serial": "" if bundle.backend == "unbound" else bundle.serial,
        "device": manifest.get("device_id", ""), "autoStart": manifest.get("auto_start", True),
        "package": bundle.package, "backend": bundle.backend,
        "distro": runtime.get("distro", ""), "project": runtime.get("project_instance", ""),
        "server": emulator.get("ServerName") or "disabled", "loginServer": manifest.get("scheduler_cn_login_server", ""),
        "cleanup": manifest.get("auto_stop", runtime.get("stop_container_on_cleanup", False)),
        "notification": push.strip() not in ("", "provider: null"),
        "local": manifest.get("schema") == "alas-headless.local-profile/v1",
        "pending": manifest.get("create_project") is True,
    }


def reconnect_settings(bundle, data, spec):
    """Edit the coupled runtime/native identity only with the scheduler lease held."""
    path = bundle.directory / "manifest.json"
    manifest = read_json(path, "运行包")[0]
    runtime = read_json(bundle.runtime_path, "设备配置")[0]
    check(bundle.package == CN, "请在独立 EN 运行包中维护该区服。")
    emulator = data["Alas"]["Emulator"]
    if spec.server is not None:
        apply_server(bundle.root, spec.server, manifest, emulator)
    if spec.serial is not None:
        check(bundle.backend == "external-adb", "托管实例的地址由 Redroid 管理。")
        runtime["serial"] = emulator["Serial"] = endpoint(spec.serial)
        runtime["connect_transport"] = ":" in runtime["serial"]
    if spec.cleanup is not None:
        check(bundle.backend == "redroid", "外部设备不由本项目关机。")
        runtime["stop_container_on_cleanup"] = spec.cleanup
    if spec.port is not None:
        check(manifest.get("create_project") is True and bundle.backend == "redroid",
              "现有容器的端口由 Docker 保存，无法直接修改。")
        runtime["serial"] = emulator["Serial"] = endpoint(f"127.0.0.1:{spec.port}")
    originals = {}
    check(Bundle.load(bundle.directory)[0] == bundle, "实例设置已变化，请刷新。")
    try:
        for target, value in ((bundle.config_path, data), (bundle.runtime_path, runtime), (path, manifest)):
            if read_json(target, "实例文件")[0] != value:
                originals[target] = target.read_bytes()
                write_json(target, value)
        changed, _ = Bundle.load(bundle.directory)
        control.validate_daily(changed, data)
    except Exception:
        for target, raw in originals.items():
            atomic_write(target, raw)
        raise
