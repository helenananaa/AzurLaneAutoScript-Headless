"""Validated host configuration. Only a trusted program can register game factories."""

from __future__ import annotations

import os
from pathlib import Path
from subprocess import SubprocessError
from uuid import uuid4

from ..console.files import ConsoleError, read_json
from ..console.service import READ_ERRORS, ROOT
from .model import AgentError, Policy, Profile, require
from .node import LocalAgent
from .state import Journal

SCHEMA = "alas-headless.node/v1"


def state_directory():
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "ALAS-Headless" / "agent"
    return Path.home() / ".local" / "state" / "alas-headless" / "agent"


def alas_factory(profile, options, repo):
    try:
        from .alas import AlasDriver
    except ModuleNotFoundError as exc:
        if exc.name != "psutil":
            raise
        raise AgentError(
            "ALAS 驱动需要 psutil，请安装 requirements-tui.txt 或 requirements-webui.txt"
        ) from None

    require(
        set(options) == {"bundle"}
        and isinstance(options["bundle"], str)
        and Path(options["bundle"]).is_absolute(),
        "ALAS 需要本机运行包绝对路径",
    )
    return AlasDriver(profile.id, Path(options["bundle"]), repo=repo)


BUILTINS = {"alas": alas_factory}


def load_node(path, *, repo=ROOT, directory=None, registry=None):
    factories = BUILTINS if registry is None else registry
    try:
        doc, _ = read_json(Path(path), "节点配置", limit=256 << 10)
        require(
            set(doc) == {"schema", "node", "policy", "profiles"} and doc["schema"] == SCHEMA,
            "节点配置版本或字段不兼容",
        )
        journal = Journal(directory or state_directory(), doc["node"])
        policy = Policy(**doc["policy"])
        require(isinstance(doc["profiles"], list), "实例列表无效")
        bindings = []
        for item in doc["profiles"]:
            values = dict(item)
            options = values.pop("options")
            require(isinstance(options, dict), "实例 options 须为对象")
            profile = Profile(**values)
            require(profile.game in factories, f"{profile.id} 缺少已注册的游戏驱动")
            driver = factories[profile.game](profile, options, repo)
            bindings.append((profile, driver))
        return LocalAgent(journal, policy, bindings)
    except (ConsoleError, AgentError):
        raise
    except (ValueError, KeyError, AttributeError, OSError, TypeError, OverflowError):
        raise AgentError("节点、实例或托管运行包参数无效，请核对版本和字段") from None


def preflight(node):
    """No ownership locks, state writes, game commands, executable paths or account keys."""
    rows = []
    for key, p in node.profiles.items():
        driver = node.drivers[key]
        error = ""
        try:
            if hasattr(driver, "plan"):
                driver.plan(uuid4().hex)
        except (ConsoleError, AgentError) as exc:
            error = str(exc)
        except (*READ_ERRORS, SubprocessError):
            error = "无法核对原生启动计划"
        rows.append(
            {
                "id": key,
                "game": p.game,
                "mode": p.mode,
                "priority": p.priority,
                "enabled": p.enabled,
                "ready": not error,
                "error": error,
            }
        )
    return {
        "node": node.journal.node,
        "slots": node.policy.slots,
        "executes_game": False,
        "profiles": rows,
    }
