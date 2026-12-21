"""Read typed local files without importing the game runtime or running its launcher."""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path


# Public numeric fields only. The purchase list is reduced to a count separately.
OPSI_LIMITS = {
    "min_farming_ap": "最低行动力",
    "hazard_battle_starts": "练级出战计数阈值",
    "beacon_battles": "信标战斗",
    "meowfficer_cycles": "指挥喵循环",
    "abyssal_cycles": "深渊海域次数",
    "abyssal_loggers": "深渊记录仪用量",
    "stronghold_cycles": "要塞次数",
    "month_boss_cycles": "月度普通仲裁次数",
    "obscure_cycles": "隐秘海域次数",
}


class ConsoleError(ValueError):
    """A safe, user-visible diagnostic. Never include raw file contents."""


def check(condition, message: str) -> None:
    if not condition:
        raise ConsoleError(message)


def token(value, what: str) -> str:
    check(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value), f"{what} 无效")
    return value


def local_path(value, what: str) -> Path:
    check(
        isinstance(value, str)
        and value
        and not value.startswith(("\\\\", "//"))
        and "\0" not in value
        and Path(value).is_absolute(),
        f"{what} 需要本机绝对路径",
    )
    return Path(value)


def _unique(pairs):
    data = {}
    for key, value in pairs:
        check(key not in data, "JSON 对象有重复字段，请检查文件")
        data[key] = value
    return data


def _invalid_number(_):
    raise ConsoleError("JSON 中包含无效数字")


def read_json(path: Path, label: str, *, limit: int = 4 << 20) -> tuple[dict, str]:
    try:
        with path.open("rb") as source:
            check(os.fstat(source.fileno()).st_size <= limit, f"{label} 过大，已跳过")
            raw = source.read(limit + 1)
        check(len(raw) <= limit, f"{label} 过大，已跳过")
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique, parse_constant=_invalid_number)
        check(isinstance(data, dict), f"{label} 格式错误")
        return data, hashlib.sha256(raw).hexdigest()
    except ConsoleError:
        raise
    except (OSError, ValueError, RecursionError) as exc:
        raise ConsoleError(f"{label} 无法读取，请检查文件是否完整及可访问") from exc


@dataclass(frozen=True)
class Bundle:
    directory: Path
    root: Path
    name: str
    config_path: Path
    runtime_path: Path
    serial: str
    backend: str
    stop_local: str
    budgets: tuple[str, ...]
    revision: str
    stage: str = ""
    package: str = ""
    opsi_limits: str = ""

    @property
    def limits(self) -> dict[str, int]:
        """Never publish the list of purchase instructions or arbitrary manifest fields."""
        raw = json.loads(self.opsi_limits) if self.opsi_limits else None
        if not isinstance(raw, dict):
            return {}
        visible = {key: raw[key] for key in OPSI_LIMITS if type(raw.get(key)) is int}
        if isinstance(raw.get("daily_purchases"), list):
            visible["daily_purchases"] = len(raw["daily_purchases"])
        return visible

    @property
    def session_path(self):
        return self.runtime_path.with_name("operator-current.json")

    @classmethod
    def load(cls, directory: Path) -> tuple[Bundle, dict]:
        directory = directory.resolve()
        manifest, manifest_hash = read_json(directory / "manifest.json", "运行包 manifest.json")
        check(manifest.get("scheduler_managed") is True, "仅支持 scheduler_managed=true 的托管运行包")
        root = local_path(manifest.get("alas_root"), "ALAS 运行目录").resolve()
        name = token(manifest.get("scheduler_config"), "持久配置名")
        config_path = root / "config" / (name + ".json")
        check(config_path.resolve() == config_path, "持久配置路径不能重定向")
        relative = manifest.get("runtime_config")
        check(isinstance(relative, str) and relative and not Path(relative).anchor, "运行时配置路径无效")
        runtime_path = (directory / relative).resolve()
        check(
            runtime_path.is_relative_to(directory) and runtime_path.suffix == ".json",
            "运行时配置须在运行包内",
        )
        runtime, runtime_hash = read_json(runtime_path, "运行时配置")
        data, config_hash = read_json(config_path, "ALAS 持久配置")
        emulator = data.get("Alas", {}).get("Emulator", {})
        serial = runtime.get("serial")
        check(
            isinstance(serial, str)
            and serial
            and serial == emulator.get("Serial")
            and isinstance(runtime.get("package"), str)
            and runtime["package"]
            and emulator.get("PackageName") == runtime["package"],
            "ALAS 设备或包名与运行包不一致",
        )
        backend = token(runtime.get("backend"), "运行后端")
        stop = manifest.get("scheduler_stop_local") or ""
        check(
            isinstance(stop, str) and (not stop or re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", stop)),
            "请检查 scheduler_stop_local 时间",
        )
        budgets = manifest.get("scheduler_budgets", [])
        check(
            isinstance(budgets, list)
            and all(
                isinstance(b, str) and re.fullmatch(r"ALAS_SEMANTIC_[A-Z0-9_]+=\d{1,9}", b) for b in budgets
            )
            and len({b.partition("=")[0] for b in budgets}) == len(budgets),
            "运行包额度无效或重复",
        )
        hard = data.get("Hard", {}).get("Hard", {})
        stage = hard.get("HardStage", "")
        if not isinstance(stage, str) or not re.fullmatch(r"\d{1,2}-\d", stage):
            stage = ""
        return cls(
            directory,
            root,
            name,
            config_path,
            runtime_path,
            serial,
            backend,
            stop,
            tuple(budgets),
            manifest_hash + runtime_hash + config_hash,
            stage,
            runtime["package"],
            json.dumps(manifest["scheduler_opsi_limits"], sort_keys=True)
            if manifest.get("scheduler_opsi_limits") is not None
            else "",
        ), data
