#!/usr/bin/env python3
"""Exercise Web edits, native config updates, scheduling and entry points offline.

Run a child in a disposable source tree. Its only profile is generated from the
template. Stop at the constructor of the business task: no device or login.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import zipfile
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
INTEGRATION = ROOT / "integration/alas"
MATRIX = INTEGRATION / "web-task-validation.json"
GUIDE = ROOT / "docs/web-task-validation.zh-CN.md"
PROFILE = "webverification"
SERVERS = {"cn": "com.bilibili.azurlane", "en": "com.YoStarEN.AzurLane"}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def put_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def alternate(field):
    """A distinguishable wire value, including text, numeric and datetime inputs."""
    current = field["stored"]
    if field["type"] == "datetime":
        return "2024-05-06 00:01:02"
    if field["arg"] == "LastStage":
        return "d2"
    if current is None:
        return "DD"
    if type(current) is int:
        return str(current - 1 if current > 1 else current + 1)
    if type(current) is float:
        return str(current + 0.05)
    if field["arg"] == "Name":
        return "D2" if field["path"].split(".")[0] in ("Event", "Event2", "WarArchives") else "11-2"
    if field["arg"] == "HardStage":
        return "10-1"
    if "Weight" in field["arg"]:
        return "900, 1000, 1000"
    if "EquipmentCode" in field["path"]:
        return current + "\n# verification"
    return current.partition(">")[0].strip() if ">" in current else current + " > BookRedT3"


def save_edits(root, schema, changes):
    from alas_headless.config_sync import profile_lock
    from alas_headless.console.control import save_config
    from alas_headless.console.files import Bundle
    from alas_headless.console.settings import Document

    with profile_lock(root / "config" / (PROFILE + ".json")):
        bundle, data = Bundle.load(root)
        doc = Document(bundle, schema, data, True)
        doc.apply([{"path": path, "value": value} for path, value in changes.items()])
        save_config(bundle, data)
        persisted = Bundle.load(root)[1]
        require(persisted == data, "Web save round trip diverged")
        return persisted


def verify_values(config, fields, changes, persisted):
    from module.config.utils import path_to_arg

    by_panel = {}
    for path, wire in changes.items():
        panel, group, name = path.split(".")
        raw = persisted[panel][group][name]
        if fields[path]["type"] == "checkbox":
            require(raw is wire, f"{path} checkbox changed")
        else:
            require(str(raw) == wire, f"{path} wire value was rewritten")
        by_panel.setdefault(panel, []).append((path, group, name, raw))
    for panel, rows in by_panel.items():
        config.bind(panel)
        for path, group, name, raw in rows:
            actual = config.data[panel][group][name]
            expected = datetime.fromisoformat(raw) if isinstance(actual, datetime) else raw
            require(type(actual) is type(expected) and actual == expected, f"ConfigUpdater changed {path}")
            arg = path_to_arg(f"{group}.{name}")
            require(config.bound.get(arg) == path and getattr(config, arg) == expected, f"unbound {path}")


def dispatch(app, task):
    """Call the original ALAS router. Verify the real target's signature, stub only its constructor."""
    import inflection

    command = inflection.underscore(task.command)
    method = getattr(type(app), command)
    tree = ast.parse(textwrap.dedent(inspect.getsource(method)))
    sources = [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    require(len(sources) == 1 and len(sources[0].names) == 1, f"review changed router for {command}")
    source = sources[0]
    module = importlib.import_module(source.module)
    name = source.names[0].name
    original = getattr(module, name)
    cfg = app.config
    cfg.bind(task)
    cfg.task = task
    require(cfg.Scheduler_Command == task.command and cfg.Scheduler_Enable, f"disabled or misbound {command}")
    with patch.object(module, name) as target:
        require(app.run(command, skip_first_screenshot=True) is True, f"entry failed for {command}")
        target.assert_called_once()
        args, kwargs = target.call_args
        init = inspect.signature(original).bind(*args, **kwargs)
        require(init.arguments.get("config") is cfg and init.arguments.get("device") is app.device,
                f"wrong config/device for {command}")
        calls = target.return_value.method_calls
        require(len(calls) == 1, f"review business entry for {command}")
        endpoint, args, kwargs = calls[0]
        inspect.signature(getattr(original, endpoint)).bind(None, *args, **kwargs)
        if "folder" in kwargs:
            require(kwargs == dict(folder=cfg.Campaign_Event, name=cfg.Campaign_Name, mode=cfg.Campaign_Mode),
                    f"campaign parameters lost for {command}")
    return f"{name}.{endpoint}"


def verify_schedule(root, schema, config, commands, fields):
    from alas import AzurLaneAutoScript
    from alas_headless.task_priority import PRIORITY_PATH, saved

    app = AzurLaneAutoScript(PROFILE)
    app.__dict__.update(config=config, device=object())
    past = "2020-01-01 00:00:00"
    future = (datetime.now() + timedelta(hours=1)).isoformat(" ", timespec="seconds")
    due = {f"{task}.Scheduler.NextRun": past for task in commands}
    enabled = {p: True for p in fields if p.endswith(".Scheduler.Enable")}
    changes = {**enabled, **due, PRIORITY_PATH: ""}
    save_edits(root, schema, changes)
    config.load()
    config.get_next_task()
    default = [t.command for t in config.pending_task]
    require(len(commands) == len(default) and set(commands) == set(default), "native queue omitted a task")
    require(not saved(config.data), "reset retained custom priority")
    custom = list(reversed(default))
    save_edits(root, schema, {PRIORITY_PATH: " > ".join(custom)})
    config.load()
    config.get_next_task()
    require([t.command for t in config.pending_task] == custom, "priority did not reach ALAS")
    persisted = json.loads((root / "config" / (PROFILE + ".json")).read_text(encoding="utf-8"))
    web = schema.schedule(persisted, None, datetime.now())
    require([row["name"] for row in web] == custom, "Web and native priority differ")

    entries = {}
    # Keep every other task waiting, including the native always-on tasks.
    # Re-select in one persistent process, as with autosave during a live run.
    for index, task in enumerate(commands):
        changes = {p: future for p in due} if not index else {f"{commands[index-1]}.Scheduler.NextRun": future}
        changes[f"{task}.Scheduler.NextRun"] = past
        save_edits(root, schema, changes)
        require(config.should_reload(), f"missed live edit for {task}")
        config.load()
        chosen = config.get_next()
        require(chosen.command == task and len(config.pending_task) == 1, f"wrong selection for {task}")
        entries[task] = dispatch(app, chosen)

    save_edits(root, schema, {PRIORITY_PATH: "", **dict.fromkeys(enabled, False)})
    config.load()
    config.get_next_task()
    require(not saved(config.data) and "SCHEDULER_PRIORITY" not in vars(config), "priority reset failed")
    require(not {row.command for row in config.pending_task + config.waiting_task}
            .intersection(path.split(".")[0] for path in enabled), "disabled task remained scheduled")
    return entries


def verify_server(root, package):
    from alas_headless.config_sync import sync_native_config
    from alas_headless.console.settings import Document, Schema
    from alas_headless.console.task_fields import options
    from alas_headless.headless_settings import adapt_for_headless
    from module.config.config import AzurLaneConfig

    schema = Schema.load(root)
    require(not schema.warning and schema.template, "incomplete ALAS template/metadata")
    data = json.loads((root / "config/template.json").read_text(encoding="utf-8"))
    serial = "127.0.0.1:52111"
    data["Alas"]["Emulator"].update(Serial=serial, PackageName=package)
    adapt_for_headless(data)
    config_path = root / "config" / (PROFILE + ".json")
    put_json(config_path, data)
    put_json(root / "manifest.json", {"runtime_config": "runtime.json", "scheduler_managed": True,
                                     "alas_root": str(root), "scheduler_config": PROFILE})
    put_json(root / "runtime.json", {"serial": serial, "package": package, "backend": "external-adb"})
    doc = Document(None, schema, data, True)
    panels = dict(doc.panels())
    commands = [name for name in panels if "Scheduler" in data[name]]
    all_fields = [f for t in panels for group in doc.groups(t) for f in group["items"]]
    fields = {f["path"]: f for f in all_fields if f["editable"]}
    rounds = []
    for path, field in fields.items():
        if field["type"] == "select":
            cases = [value for value, _ in field["options"]]
        elif field["type"] == "checkbox":
            cases = [True, False]
        else:
            cases = [alternate(field)]
            require(cases[0] != field["value"], f"test value did not change {path}")
        require(cases and len(set(cases)) == len(cases), f"ambiguous options for {path}")
        for index, value in enumerate(cases):
            if len(rounds) <= index:
                rounds.append({})
            rounds[index][path] = value
    tests = Counter(p.split(".")[0] for changes in rounds for p in changes)
    bound = Counter(p.split(".")[0] for p in fields)
    totals = Counter(f["path"].split(".")[0] for f in all_fields)
    with sync_native_config(AzurLaneConfig, PROFILE, config_path):
        config = AzurLaneConfig(PROFILE)
        for panel in panels:
            meta = schema.args[panel].get("Campaign", {}).get("Event", {})
            if not meta:
                continue
            choices = options(meta, data)
            if choices:
                require(config.data[panel]["Campaign"]["Event"] in choices, f"invalid {panel} event at launch")
        for changes in rounds:
            persisted = save_edits(root, schema, changes)
            config.load()
            verify_values(config, fields, changes, persisted)
        entries = verify_schedule(root, schema, config, commands, fields)
        save_edits(root, schema, {
            **{f"{t}.Campaign.Name": "12-4" for t in ("Event", "Event2", "WarArchives")},
            "OpsiHazard1Leveling.Scheduler.Enable": True,
            "OpsiMeowfficerFarming.Scheduler.Enable": False,
        })
        config.load()
        require(config.data["OpsiMeowfficerFarming"]["Scheduler"]["Enable"] is True, "upstream dependency changed")
        for panel in ("Event", "Event2", "WarArchives"):
            require(config.data[panel]["Campaign"]["Name"] == "D3", f"upstream stage fallback changed for {panel}")
    return {
        "scheduled": len(entries), "visible": len(all_fields), "editable": len(fields), "checks": sum(tests.values()),
        "panels": {name: {"title": title, "entry": entries.get(name), "visible": totals[name],
                          "editable": bound[name], "checks": tests[name]} for name, title in panels.items()},
    }


def child():
    root = Path.cwd()
    require((root / ".verification").is_file(), "missing isolated workspace")
    from module.logger import logger

    logger.disabled = True
    require(Path.cwd() == root, "ALAS working directory escaped verification root")
    servers = {server: verify_server(root, package) for server, package in SERVERS.items()}
    put_json(root / "results.json", servers)


def stage_source(root, upstream, installed):
    if installed is not None:
        for folder in ("module", "campaign", "deploy"):
            shutil.copytree(installed / folder, root / folder, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        (root / "config").mkdir()
        for item in ("config/template.json", "config/deploy.template.yaml", "alas.py"):
            shutil.copyfile(installed / item, root / item)
        return {"source": "installed"}
    from build_alas_patch_series import check_generated_patch
    from verify_alas_patch_tree import CANONICAL_PATCH, SERIES_MANIFEST, pinned_upstream_commit

    commit = pinned_upstream_commit()
    series = check_generated_patch(SERIES_MANIFEST, CANONICAL_PATCH)
    require(commit == series["upstream_commit"], "patch series does not match lock")
    archive = root / "source.zip"
    subprocess.run(["git", "archive", "--format=zip", "--output", str(archive), commit, "alas.py", "campaign",
                    "module", "deploy", "config"], cwd=upstream, check=True)
    with zipfile.ZipFile(archive) as files:
        files.extractall(root)
    subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "--whitespace=error", str(CANONICAL_PATCH)], cwd=root, check=True)
    return {"source": commit, "patch": series["combined_sha256"], "members": series["member_count"]}


def verify(upstream=None, installed=None):
    with tempfile.TemporaryDirectory(prefix="alas-web-") as tmp:
        root = Path(tmp).resolve()
        identity = stage_source(root, upstream, installed)
        identity["args"] = hashlib.sha256((root / "module/config/argument/args.json").read_bytes()).hexdigest()
        (root / ".verification").touch()
        env = dict(os.environ, PYTHONPATH=os.pathsep.join((
            str(ROOT / "python"), str(ROOT / "scripts/python"), os.environ.get("PYTHONPATH", ""),
        )), ALAS_SEMANTIC_MODE="1", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
                   TMP=tmp, TEMP=tmp, TMPDIR=tmp)
        child_process = subprocess.run(
            [sys.executable, "-B", "-c", "from verify_alas_web_tasks import child; child()"],
            cwd=root, env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=240,
        )
        require(child_process.returncode == 0, child_process.stdout[-500:] + child_process.stderr[-2600:])
        results = json.loads((root / "results.json").read_text(encoding="utf-8"))
    return {"schema": "alas-headless.web-task-validation/v1", **identity, "servers": results}


def guide(result):
    cn, en = result["servers"]["cn"], result["servers"]["en"]
    lines = [
        "# Web 任务配置与 ALAS 调度核验",
        "",
        "本表由 `scripts/python/verify_alas_web_tasks.py` 从隔离运行的 ALAS 生成。",
        f"上游版本为 `{result['source']}`，使用项目的 {result['members']} 个补丁。",
        "完整版本信息见[核验数据](../integration/alas/web-task-validation.json)。",
        "",
        "## 覆盖范围",
        "",
        "| 客户端配置 | 面板 | 调度任务 | 可见字段 | 可编辑字段 | 取值检查 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for server, data in (("国服", cn), ("国际服", en)):
        lines.append(f"| {server} | {len(data['panels'])} | {data['scheduled']} | {data['visible']} | "
                     f"{data['editable']} | {data['checks']} |")
    lines += [
        "",
        "每次检查从模板生成配置，经 Web 使用的校验和原子写入保存，"
        "再用 ALAS 的 `ConfigUpdater` 加载并逐项检查 `bind` 后的属性、类型和来源路径。"
        "每个下拉选项、每个开关的两种状态都要通过，文本、数字和日期各检查一个不同于原值的输入。"
        "各面板重复出现的字段分别计数。",
        "",
        "验证调度时，先比对全部任务同时到期时的默认排序、自定义排序和重置，"
        "再让每个任务单独到期，检查运行中重新加载、原生选择、任务入口、配置和关卡传参。"
        "禁用普通任务后，检查它们是否退出队列。没有调度开关的面板只检查其配置。",
        "",
        "离线运行到 ALAS 业务类的构造入口就用测试替身接手，核对实际方法签名。"
        "未连接 Android，没有登录、战斗或消费。游戏中的执行情况需另查"
        "[配置支持矩阵](alas-config-support-matrix.md)和实机记录。"
        "两个客户端的配置通过核验，不代表支持对应区服的全部登录、活动与任务分支。",
        "",
        "## 上游处理的特殊情况",
        "",
        "- 新模板的活动目录占位值按客户端的 ALAS 选项补全，保留指定的非默认目录。"
        "目录存在与活动当前开放是两件事。",
        "- 活动图和作战档案的关卡名填入 `7-2` 或 `12-4` 时，ALAS 载入时采用 `D3`。",
        "- 开启侵蚀 1 练级时，ALAS 同时启用短猫相接。其余依赖及运行时重排交给 ALAS。",
        "",
        "## 分任务结果",
        "",
        "下表的两组数字分别对应国服和国际服。横线表示没有调度入口。",
        "",
        "| 面板 | ALAS 命令 | 可编辑项 | 取值检查 | 原生业务入口 |",
        "| --- | --- | ---: | ---: | --- |",
    ]
    for name, a in cn["panels"].items():
        b = en["panels"][name]
        require(a["entry"] == b["entry"], f"server entry mismatch for {name}")
        entry = f"`{a['entry']}`" if a["entry"] else "—"
        lines.append(f"| {a['title']} | `{name}` | {a['editable']} / {b['editable']} | "
                     f"{a['checks']} / {b['checks']} | {entry} |")
    lines += [
        "",
        "## 复现",
        "",
        "使用安装了 ALAS 运行依赖的 Python，设置 `PYTHONPATH=python`，并按本机约定隔离临时目录。"
        "在项目根目录执行以下命令。上游仓库需要包含锁定的提交，工作区内容不会被修改。",
        "",
        "```powershell",
        "python scripts/python/verify_alas_web_tasks.py --upstream ../AzurLaneAutoScript-upstream-readonly --check",
        "```",
        "",
        "更新锁定版本后用 `--write` 重建本表和核验数据。"
        "用 `--alas-root <已适配的 ALAS 目录>` 可另外核对已安装版本，仅复制代码和模板，不复制账号配置。",
        "",
    ]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--upstream", type=Path, help="ALAS git repository containing the pinned commit")
    source.add_argument("--alas-root", type=Path, help="installed headless ALAS source")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--write", action="store_true")
    output.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.alas_root and (args.write or args.check):
        parser.error("Only --upstream can produce or check the pinned evidence")
    result = verify(args.upstream, args.alas_root)
    if args.write:
        put_json(MATRIX, result)
        GUIDE.write_text(guide(result), encoding="utf-8", newline="\n")
    elif args.check:
        require(json.loads(MATRIX.read_text(encoding="utf-8")) == result, "stale Web task evidence")
        require(GUIDE.read_text(encoding="utf-8") == guide(result), "stale Web task guide")
    for server, data in result["servers"].items():
        print(server, {key: value for key, value in data.items() if key != "panels"})


if __name__ == "__main__":
    main()
