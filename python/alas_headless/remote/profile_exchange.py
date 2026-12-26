"""Move the active ALAS task profile without moving its Android or desktop credentials."""
from __future__ import annotations

import secrets
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..console import control
from ..console.files import Bundle, ConsoleError, check, read_json
from ..console.settings import PRIVATE
from ..instances import profiles, templates
from ..instances.commands import Bind, ID, Name


class Assignment(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    source: str = Field(pattern="^(?:[a-f0-9]{16})?$")
    profile: ID
    revision: str = Field(min_length=1, max_length=80)
    version: str = Field(default="", max_length=256)
    destinationRevision: str = Field(min_length=1, max_length=80)
    binding: Bind | None = None
    copyName: Name | None = None


class Exchange(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    action: Literal["snapshot", "receive", "release", "retire", "describe"]
    profile: ID
    revision: str = Field(min_length=1, max_length=80)
    version: str = Field(default="", max_length=256)
    ticket: str = Field(default="", max_length=64)
    name: Name | None = None
    data: dict | None = None
    binding: Bind | None = None
    copying: bool = False


def portable(config):
    # Keep ALAS timers and progress. Never export machine paths, login data or OnePush.
    def clean(value):
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items() if not PRIVATE.search(k)}
        if isinstance(value, list):
            return [clean(v) for v in value]
        return value

    check(isinstance(config.get("Alas"), dict) and isinstance(config["Alas"].get("Emulator"), dict),
          "未找到可用的 ALAS 模板。")
    result = clean(config)
    alas = result["Alas"]
    alas["Emulator"] = {"PackageName": config["Alas"]["Emulator"].get("PackageName")}
    for field in ("EmulatorInfo", "DropRecord"):
        alas.pop(field, None)
    result.pop("Benchmark", None)
    return result


def _catalog(workspace):
    return {"active": workspace.active, "profiles": [
        {"id": key, "name": name} for key, (name, _) in workspace.entries.items()]}


def exchange(workspace, request):
    w, key = workspace, request.profile
    with w.lock:
        if request.action in ("release", "retire"):
            check(w.handoff and w.handoff["ticket"] == request.ticket and w.handoff["profile"] == key,
                  "配置交接已失效，请刷新主机列表。")
            if request.action == "release":
                w.handoff = None
                return {}
            check(w.handing_off() and w.active == key and w.revision == request.revision,
                  "配置交接已过期，两端的配置均已保留。")
            old = w.entries[key][1]
            bundle, _ = Bundle.load(old)
            with control.native_owner(bundle):
                w._idle()
                check(Bundle.load(old)[0].revision == w.handoff["version"], "原配置已变化，已保留两端的配置。")
                # Withdraw only the index entry. Never delete a profile, device or run history.
                entries = dict(w.entries)
                del entries[key]
                w._persist(entries=entries, active=next(iter(entries), ""),
                           hidden_default=str(old) if old == w.seed_directory else w.hidden_default)
                w.revision = secrets.token_urlsafe(18)
                w.handoff = None
            w._refresh()
            return _catalog(w)

        check(not w.handing_off() and not w.updating and not (w.job or {}).get("busy"),
              "主机正在处理其他操作，请稍后重试。")
        check(w.revision == request.revision, "主机上的配置或设备已变化，请刷新后重试。")
        if request.action == "describe":
            from ..console.settings import Schema
            from .offline import describe

            check(key in w.entries, "未找到来源配置。")
            name, directory = w.entries[key]
            bundle, config = Bundle.load(directory)
            return dict(name=name, profile=key, **describe(Schema.load(bundle.root), config))
        if request.action == "snapshot":
            check(key in w.entries, "未找到来源配置。")
            name, directory = w.entries[key]
            bundle, config = Bundle.load(directory)
            if not request.copying:
                check(key == w.active and bundle.revision == request.version, "任务配置已变化，请刷新后重新保存连接。")
                w._idle()
                with control.native_owner(bundle):
                    check(Bundle.load(directory)[0] == bundle, "任务配置已更新，请刷新。")
            template = read_json(bundle.root / "config/template.json", "ALAS 模板")[0]
            profiles.merge_config(template, config)
            templates.include_retained(directory, template)
            result = dict(name=name, data=portable(template), ticket="")
            if not request.copying:
                result["ticket"] = secrets.token_hex(24)
                w.handoff = dict(ticket=result["ticket"], profile=key, version=bundle.revision,
                                 until=time.monotonic() + 90)
            return result

        check(request.data and request.name and key not in w.entries, "目标主机已有此配置，请核对两端的配置。")
        check(request.copying == (request.binding is None), "请核对目标设备。")
        w._idle()
        name = w._available_name(request.name)
        selected = w._discover()
        check(selected.root and selected.python, "请先在目标主机的软件设置中准备 ALAS。")
        spec = request.binding
        if spec:
            check(spec.revision == request.revision, "设备信息已变化，请刷新。")
        item = w.connection_item(spec, selected) if spec else None
        # Use a fresh directory even on a return trip, retaining the previous local copy.
        payload = portable(request.data)
        directory = templates.create(selected, secrets.token_hex(8), lambda _: None, payload)
        templates.retain_missing(directory, Bundle.load(directory)[1], payload)
        if spec:
            templates.bind(directory, spec, item, selected)
        w._persist(entries={**w.entries, key: (name, directory)}, active=key)
        w.revision = secrets.token_urlsafe(18)
        w._refresh()
        return _catalog(w)


def assign(hosts, target, plan):
    check(plan and plan.source != target and bool(plan.binding) != bool(plan.copyName),
          "请选择不同的来源和目标主机。")

    def peer(host):
        if not host:
            return lambda command: exchange(hosts.workspace, command)
        link = hosts.require(host, writing=True)
        status, info = link.request("bootstrap")
        check(status == 200 and info.get("profileExchange") == 1, "请先在管理主机中更新执行端，再跨主机保存配置。")

        def send(command):
            check(hosts.require(host, writing=True) is link, "主机连接已变化，请刷新。")
            status, reply = link.request("profile-exchange", info["session"],
                                         command.model_dump_json().encode("utf8"), bulk=True)
            check(status == 200, reply.get("message") or "配置同步未完成，请检查目标主机。")
            if command.action in ("receive", "retire"):
                hosts.remember(host, link, reply.get("profiles"))
            return reply
        return send

    source, destination = peer(plan.source), peer(target)
    copying = bool(plan.copyName)
    key = secrets.token_hex(8) if copying else plan.profile
    args = dict(profile=plan.profile, revision=plan.revision)
    hosts.progress("核对配置版本与运行状态")
    snapshot = source(Exchange(action="snapshot", **args, version=plan.version, copying=copying))
    ticket = snapshot["ticket"]
    try:
        hosts.progress("同步 ALAS 任务设置和排期")
        received = destination(Exchange(action="receive", profile=key, revision=plan.destinationRevision,
                                        data=snapshot["data"], binding=plan.binding, copying=copying,
                                        name=plan.copyName or snapshot["name"]))
        check(received.get("active") == key, "目标主机未确认配置，请刷新后检查。")
        if not copying:
            try:
                source(Exchange(action="retire", **args, ticket=ticket))
                ticket = ""
            except Exception as exc:
                raise ConsoleError("目标已保存，原主机未确认交接。请刷新并核对两端配置，未自动启动任务。") from exc
    finally:
        if ticket:
            try:
                source(Exchange(action="release", **args, ticket=ticket))
            except Exception:
                pass  # the source lease also expires on loss of the connection
    return {"profile": key, "message": "任务配置已同步。"}
