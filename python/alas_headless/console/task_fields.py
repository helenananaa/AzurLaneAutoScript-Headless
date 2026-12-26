"""Translate installed ALAS argument metadata to wire values and back."""

from __future__ import annotations

import math
import re
from datetime import datetime

from .files import ConsoleError, check

SERVERS = {
    "com.bilibili.azurlane": "cn",
    "com.YoStarEN.AzurLane": "en",
    "com.YoStarJP.AzurLane": "jp",
    "com.hkmanjuu.azurlane.gp": "tw",
}


def options(meta, data):
    package = data.get("Alas", {}).get("Emulator", {}).get("PackageName")
    server = SERVERS.get(package)
    local = meta.get(f"option_{server}") if server else None
    return local if isinstance(local, list) and local else meta.get("option") or []


def campaign_default(current, meta, data):
    """Only resolve the upstream template placeholder, never an explicit event folder.

    The headless ConfigUpdater preserves missing campaign identities so that the
    loader can report them per task. A new ALAS template can still say
    campaign_main on panels where only a server-specific event is valid.
    """
    server = SERVERS.get(data.get("Alas", {}).get("Emulator", {}).get("PackageName"))
    local = meta.get(f"option_{server}") if server else None
    if (current == "campaign_main" and isinstance(local, list) and local and current not in local
            and isinstance(local[0], str)):
        return local[0]
    return current


def resolve_campaign_defaults(data, args):
    for panel, values in data.items():
        campaign = values.get("Campaign", {})
        if campaign.get("Event") == "campaign_main":
            meta = args.get(panel, {}).get("Campaign", {}).get("Event", {})
            campaign["Event"] = campaign_default(campaign["Event"], meta, data)


def field_value(kind, value, meta, choices):
    """Keep native values typed on disk. Web and the Core SDK exchange string option IDs."""
    if kind == "checkbox" and type(value) is bool:
        return kind, value, []
    if kind == "select":
        keys = [str(k) for k, _ in choices]
        if not keys or len(set(keys)) != len(keys):
            return None
        return kind, str(value), [(str(k), label) for k, label in choices]
    if kind in ("input", "textarea", "datetime") and (value is None or type(value) in (int, float, str)):
        if kind == "input":
            kind = "text"  # e.g. EventDaily.LastStage starts at 0, then stores "d3".
        return kind, "" if value is None else str(value), []
    return None


def decode(item, value, meta, data):
    """Mirror parse_pin_value, option validation and default reset in ALAS WebUI."""
    check(type(value) is type(item["value"]), "参数类型或取值无效")
    kind = item["type"]
    if kind == "checkbox":
        return value
    if kind == "select":
        check(value in dict(item["options"]), "选项已变化，请重新选择")
        return next(opt for opt in options(meta, data) if str(opt) == value)
    check(isinstance(value, str), "需要文本值")
    if value == "" and "value" in meta:
        return meta["value"]
    validator = meta.get("validate")
    if validator == "datetime" or kind == "datetime":
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            raise ConsoleError("请填写有效的本地日期和时间") from None
        check(parsed.tzinfo is None and len(value) >= 16, "请填写本地日期和时间")
        return parsed.isoformat(" ")
    if validator:
        check(re.fullmatch(validator, value), f"{item['title']} 不符合 ALAS 格式要求")
    if item["path"].endswith((".Campaign.Name", ".Hard.HardStage")):
        check(not any(part in value for part in ("/", "\\", "..", "\x00")), "关卡名不能包含文件路径")
    if meta.get("valuetype") == "str":
        return value
    try:
        number = float(value)
    except ValueError:
        return value
    check(math.isfinite(number), "需要有限数值")
    return int(number) if number.is_integer() else number
