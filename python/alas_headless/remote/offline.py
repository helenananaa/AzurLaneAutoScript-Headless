"""Desktop copies of portable ALAS settings. Never persist a session or a live view."""
from __future__ import annotations

import re
from datetime import datetime

from ..console.files import check, read_json
from ..console.hub import Channel, _catalog
from ..console.receipts import Report
from ..console.service import Snapshot
from ..console.settings import Document, Schema, PRIVATE
from ..headless_settings import hidden
from ..instances import profiles
from .profile_exchange import Exchange, portable


def location(home, host, profile):
    check(all(re.fullmatch("[a-f0-9]{16}", value) for value in (host, profile)), "无效的模板标识。")
    path = home / "offline-templates" / host / (profile + ".json")
    check(path.resolve() == path, "离线配置目录已重定向。")
    return path


def describe(schema: Schema, source):
    check(not schema.warning, schema.warning)
    doc = Document(None, schema, portable(source), True)
    return dict(tasks=schema.schedule(doc.data, None, datetime.now()),
                catalog=_catalog(doc), **Channel._fields(doc, False))


def save(home, host, profile, name, source):
    # Keep public ALAS task fields only. Never store a profile-view, state
    # packet or bootstrap response, even if the peer adds fields later.
    tasks = [{k: task[k] for k in ("name", "title", "enabled", "nextRun")} for task in source["tasks"]]
    panels = source["panels"]
    check(tasks and panels and source["catalog"].get("titles"), "任务配置不完整。")
    for panel in panels:
        for group in panel["groups"]:
            for field in group["items"]:
                task, section, arg = field["path"].split(".")
                check(not PRIVATE.search(field["path"]) and not hidden(task, section, arg)
                      and section != "Storage", "不缓存设备或私有字段。")
    path = location(home, host, profile)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(host=host, profile=profile, name=name, tasks=tasks, catalog=source["catalog"],
                   panels=panels, priority=source.get("priority"), failureIsolation=source.get("failureIsolation"))
    if path.exists() and path.read_bytes() == profiles.encoded(payload):
        return
    profiles.write_json(path, payload)


def refresh(hosts, host, link, info):
    """Read without selecting, pausing or handing off any remote profile."""
    if info.get("profileExchange") != 1:
        return
    for row in info.get("profiles") or []:
        try:
            key = row["id"]
            if row not in hosts.index.get(host, ()):
                continue
            if hosts.require(host) is not link:
                return
            if info.get("offlineTemplate") == 1:
                command = Exchange(action="describe", profile=key, revision=info["revision"])
                status, snap = link.request("profile-exchange", info["session"],
                                            command.model_dump_json().encode(), bulk=True)
                if status != 200 or snap["name"] != row["name"] or snap["profile"] != key:
                    continue
            elif key == info.get("active"):
                # Older peers expose only their active task form. The profile
                # guard and opaque revision bind both reads to the same view.
                status, packet = link.request("state/0?profile=" + key)
                if status != 200 or packet["view"]["name"] != row["name"]:
                    continue
                state = packet["view"]
                status, fields = link.request("settings/0?revision=" + state["revision"])
                if status != 200 or fields["revision"] != state["revision"] or not fields["writable"]:
                    continue
                snap = dict(fields, tasks=state["tasks"], catalog=state["catalog"])
            else:
                continue
            with hosts.lock:
                if hosts.links.get(host) is link and row in hosts.index.get(host, ()):
                    save(hosts.workspace.home, host, key, row["name"], snap)
        except Exception:
            # An older peer, busy profile or interrupted read must not replace a good snapshot.
            continue


def view(hosts, host, profile):
    with hosts.lock:
        rows = hosts.index.get(host, [])
        row = next((r for r in rows if r["id"] == profile), None)
        check(host in hosts.entries and row, "未找到此主机的模板，请刷新列表。")
        label = hosts.entries[host]["name"]
        path = location(hosts.workspace.home, host, profile)
        snapshot, revision = read_json(path, "离线模板", limit=12 << 20) if path.is_file() else (None, "missing")
    tasks, menu, settings, stamp = [], {"menu": {}, "titles": {}}, None, ""
    if snapshot and snapshot.get("panels") and (snapshot.get("host"), snapshot.get("profile"), snapshot.get("name")) == (
            host, profile, row["name"]):
        tasks, menu = snapshot["tasks"], snapshot["catalog"]
        now = datetime.now()
        for task in tasks:
            due = datetime.fromisoformat(task["nextRun"])
            task["state"] = ("pending" if due <= now else "waiting") if task["enabled"] else "disabled"
        settings = dict(revision=revision, writable=True, priority=snapshot["priority"], panels=snapshot["panels"],
                        failureIsolation=snapshot.get("failureIsolation"))
        stamp = datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(timespec="seconds")
    report = Report(state="unknown", detail="运行主机未连接，无法确认调度状态。")
    state = Snapshot(row["name"], report, tasks).public()
    state.update(id=0, native_settings=True, revision=revision, config=profile if settings else None,
                 read_at=stamp, catalog=menu, budgets=[], stage="", game=None,
                 logs=dict(cursor=0, entries=[], reset=True, error=""))
    return dict(host=host, profile=profile, label=label, profiles=rows, settings=settings,
                packet=dict(mode="control", view=state, instances=[
                    dict(id=0, name=row["name"], status="unknown", currentTask="")]))
