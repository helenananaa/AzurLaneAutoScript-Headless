"""Standalone ALAS profiles. Device selection is a reference, never resource ownership."""
from __future__ import annotations

import copy
import os
import re
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from uuid import uuid4

from ..console.files import Bundle, ConsoleError, check, read_json
from ..console.settings import Schema
from ..console.task_fields import resolve_campaign_defaults
from ..headless_settings import adapt_for_headless
from . import profiles
from .sources import CN, EN, server_choices, server_label

SCHEMA = "alas-headless.task-profile/v2"


def delete_files(bundle: Bundle, remove_entry):
    """Delete a verified, idle desktop template. Leave locks and unrelated files alone."""
    directory = bundle.directory
    files = [bundle.config_path]
    for path in directory.iterdir():
        if (path.name in {"manifest.json", "runtime.json", "other-version.json", "en-profile.json"}
                or re.fullmatch(r"prior-session-[a-f0-9]{32}\.json", path.name)
                or re.fullmatch(r"operator-[A-Za-z0-9-]+(?:\.monitor)?\.json(?:\.stop|\.yield|\.agent\.json)?", path.name)):
            files.append(path)
    logs = bundle.root / "log"
    if logs.exists():
        check(logs.resolve() == logs, "日志目录重定向，未删除配置。")
        files.extend(path for path in logs.glob("????-??-??_" + bundle.name + ".txt")
                     if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", path.name[:10]))
    journals = []
    for kind in ("cn-exchanges", "en-exchanges", "opsi-allowances"):
        folder = directory / kind / bundle.name
        if folder.exists():
            check(folder.resolve() == folder, "运行记录目录重定向，未删除配置。")
            files.extend(folder.glob("*.json"))
            journals.extend((folder, folder.parent))
    check(all(path.is_file() and path.resolve() == path for path in files),
          "配置或日志路径异常，未删除配置。")

    # Stage only the owned files. If a file is busy or the index cannot be
    # saved, restore the entire set before returning control to the caller.
    pending = Path(mkdtemp(prefix=".deleting-", dir=directory.parent))
    moved = []
    try:
        for path in files:
            target = pending / str(len(moved))
            path.rename(target)
            moved.append((target, path))
        remove_entry()
    except Exception:
        for target, path in reversed(moved):
            target.rename(path)
        pending.rmdir()
        raise
    try:
        for target, _ in moved:
            target.unlink()
        pending.rmdir()
    except OSError as exc:
        raise ConsoleError(f"模板已移除，但部分文件未能删除。请检查配置目录下的 {pending.name}。") from exc
    for folder in [*journals, directory]:
        if not any(folder.iterdir()):
            folder.rmdir()


def include_retained(directory, config):
    """Round-trip fields unknown to this host without adding tasks to its ALAS scheduler."""
    path = directory / "other-version.json"
    if not path.is_file():
        return {}
    check(path.resolve() == path, "保留的模板字段路径异常。")
    retained = read_json(path, "保留的模板字段")[0]
    for task, groups in retained.items():
        for group, fields in groups.items():
            values = config.setdefault(task, {}).setdefault(group, {})
            for name, value in fields.items():
                values.setdefault(name, value)
    return retained


def retain_missing(directory, native, incoming):
    retained = {}
    for task, groups in incoming.items():
        check(isinstance(groups, dict), "配置中的任务格式无效。")
        for group, fields in groups.items():
            check(isinstance(fields, dict), "配置中的任务分组无效。")
            supported = native.get(task, {}).get(group, {})
            extra = {k: v for k, v in fields.items() if k not in supported}
            if extra:
                retained.setdefault(task, {})[group] = extra
    if retained:
        profiles.write_json(directory / "other-version.json", retained)


def unbound(package=CN):
    return {"schema": "alas-headless.unbound/v1", "backend": "unbound", "package": package, "serial": "auto"}


def create(sources, key, progress, imported=None, *, preserve=False):
    """Use a common ALAS installation, with a distinct native profile and receipt directory."""
    root = sources.root
    check(root and sources.python, "请先准备 ALAS 运行环境。")
    config = read_json(root / "config/template.json", "ALAS 模板")[0]
    if imported is not None:
        if preserve:
            config = copy.deepcopy(imported)
        else:
            profiles.merge_config(config, imported)
    emu = config["Alas"]["Emulator"]
    package = (imported or {}).get("Alas", {}).get("Emulator", {}).get("PackageName")
    package = EN if package == EN else CN
    emu.update(Serial="auto", PackageName=package, ServerName="disabled", AdbRestart=False)
    adapt_for_headless(config)
    schema = Schema.load(root)
    check(not schema.warning, schema.warning)
    schema.schedule(config, None, datetime.now())

    directory = sources.home / "config" / key
    check(not directory.exists() and directory.resolve() == directory, "配置目录已存在。")
    directory.parent.mkdir(parents=True, exist_ok=True)
    # Never write user profiles into a source bundle. Copy the install once,
    # leaving its accounts, logs, existing config and runtime locks untouched.
    shared = sources.home / "runtime/alas"
    if not shared.exists():
        shared.parent.mkdir(parents=True, exist_ok=True)
        progress("首次准备共享 ALAS 文件")
        with TemporaryDirectory(dir=shared.parent, prefix=".base-") as temp:
            stage = Path(temp) / "alas"
            profiles.copy_alas(sources, stage)
            stage.rename(shared)
    check(shared.resolve() == shared and (shared / "config").resolve() == shared / "config",
          "ALAS 目录异常，请检查安装。")
    profiles.prepare_deploy(sources, shared)
    name = "alas_" + key
    config_path = shared / "config" / (name + ".json")
    check(not config_path.exists() and config_path.resolve() == config_path, "配置名称已占用。")
    manifest = {
        "schema": SCHEMA, "scheduler_managed": True, "scheduler_config": name, "scheduler_seed": name,
        "alas_root": str(shared), "python": str(sources.python), "runtime_config": "runtime.json",
        "observer": {}, "auto_start": True, "auto_stop": False,
    }
    progress("保存任务配置")
    with TemporaryDirectory(dir=directory.parent, prefix=".template-") as temp:
        stage = Path(temp) / "profile"
        stage.mkdir()
        profiles.write_json(stage / "runtime.json", unbound(package))
        profiles.write_json(stage / "manifest.json", manifest)
        profiles.write_json(config_path, config)
        try:
            Bundle.load(stage)
            stage.rename(directory)
        except Exception:
            config_path.unlink(missing_ok=True)
            raise
    return directory


def bind(directory, spec, item, sources):
    """Publish a consistent native connection. Called while holding the old profile's lease."""
    bundle, data = Bundle.load(directory)
    manifest_path = directory / "manifest.json"
    manifest = read_json(manifest_path, "配置清单")[0]
    check(manifest.get("schema") == SCHEMA, "此配置须先迁移到独立配置目录。")
    old = read_json(bundle.runtime_path, "连接参数")[0]
    runtime = copy.deepcopy(item["runtime"]) if item else unbound(EN if spec.client == "en" else CN)
    package = runtime["package"]
    client = "en" if package == EN else "cn"
    check(package in (CN, EN) and spec.client in ("auto", client), "客户端与实例不匹配，请切换客户端或实例。")
    choices = {row["id"]: row["label"] for row in server_choices(bundle.root, client)}
    check(spec.server in choices, "请选择该客户端的服务器。")
    emu = data["Alas"]["Emulator"]
    emu.update(Serial=runtime["serial"], PackageName=package, ServerName=spec.server, AdbRestart=False)
    if item:
        resolve_campaign_defaults(data, Schema.load(bundle.root).args)
    for key in ("scheduler_cn_login_server", "scheduler_en_restart_profile", "device_id", "machine",
                "create_project", "adb_directory"):
        manifest.pop(key, None)
    manifest.update(auto_start=spec.autoStart, auto_stop=spec.cleanup, observer={})
    pending = {}
    if item:
        manifest.update(device_id=item["id"], observer=item.get("observer", {}),
                        machine={k: item[k] for k in ("kind", "index", "created", "manager", "avd", "distro", "name", "sdk",
                                                      "avdHome", "port", "linuxSdk", "linuxHome") if k in item})
        if runtime.get("adb"):
            manifest["adb_directory"] = str(Path(runtime["adb"]).parent)
        if runtime["backend"] == "redroid":
            runtime["stop_container_on_cleanup"] = spec.cleanup
            manifest["create_project"] = bool(item.get("pending"))
        if client == "en" and item.get("enProfile"):
            profile = dict(item["enProfile"], config=bundle.name, server_id=spec.server,
                           driver_revision=item.get("observer", {}).get("revision"))
            if spec.server != "disabled":
                profile["server"] = server_label(choices[spec.server])
            manifest["scheduler_en_restart_profile"] = "en-profile.json"
            pending[directory / "en-profile.json"] = profile
        elif client == "cn" and spec.server != "disabled":
            manifest["scheduler_cn_login_server"] = server_label(choices[spec.server])

    pending.update({bundle.config_path: data, bundle.runtime_path: runtime, manifest_path: manifest})
    check(Bundle.load(directory)[0] == bundle, "配置已更新，请重试。")
    backup = {}
    history = None
    try:
        if bundle.session_path.exists() and (old != runtime or bundle.serial != runtime["serial"]):
            history = directory / ("prior-session-" + uuid4().hex + ".json")
            os.replace(bundle.session_path, history)
        for path, content in pending.items():
            check(path.resolve() == path, "配置路径不能重定向。")
            if not path.exists() or read_json(path, "配置")[0] != content:
                backup[path] = path.read_bytes() if path.is_file() else None
                profiles.write_json(path, content)
        Bundle.load(directory)
    except Exception:
        for path, previous in reversed(backup.items()):
            if previous is None:
                path.unlink(missing_ok=True)
            else:
                profiles.atomic_write(path, previous)
        if history is not None and history.exists():
            os.replace(history, bundle.session_path)
        raise
