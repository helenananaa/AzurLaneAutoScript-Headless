"""Per-host log inventory and shareable, bounded diagnostic reports."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import platform
import re
import shutil
import stat
import threading
import time
import zipfile
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..console.files import Bundle, ConsoleError, check, read_json
from ..console.logs import PRIVATE, RECORD
from ..recovery_evidence import SCHEMA as EVIDENCE_SCHEMA
from . import profiles, templates


class Policy(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    days: int = Field(30, ge=1, le=3650)
    mb: int = Field(1024, ge=1, le=1048576)


class Request(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    action: Literal["status", "save", "clean", "read", "export", "open", "replay"]
    run: str = Field("", pattern=r"^([0-9a-f]{32})?$")
    profile: str = Field("", pattern=r"^(?:[0-9a-f]{16}|system)?$")
    day: date | None = None
    policy: Policy | None = None
    revision: str = Field("", max_length=64)


@dataclass(frozen=True)
class Attachment:
    path: Path
    size: int
    modified: int
    inode: int
    digest: str


@dataclass(frozen=True)
class Entry:
    path: Path
    profile: str
    day: str
    kind: str
    size: int
    modified: int
    removable: bool
    inode: int
    attachments: tuple[Attachment, ...] = ()


def regular(path):
    if path.is_symlink() or path.resolve() != path:
        return None
    try:
        meta = path.stat()
    except FileNotFoundError:
        return None
    if stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1:
        return meta


def attachments(output):
    """Count only the fixed names referenced by this exact local scheduler receipt."""
    folder = output.with_suffix(".evidence")
    if (not re.fullmatch(r"operator-tui-[0-9a-f]{32}\.json", output.name)
            or not folder.is_dir() or folder.resolve() != folder):
        return ()
    data = read_json(output, "调度收据", limit=96 << 20)[0]
    if data.get("schema") != "alas-headless.original-scheduler-live/v1":
        return ()
    result = []
    check(isinstance(data.get("tasks"), list), "调度任务列表不完整")
    for i, task in enumerate(data["tasks"], 1):
        check(isinstance(task, dict), "任务格式异常")
        ref = task.get("evidence")
        if (not isinstance(ref, dict) or ref.get("schema") != EVIDENCE_SCHEMA
                or type(ref.get("ordinal")) is not int or ref["ordinal"] != i
                or not re.fullmatch("[a-f0-9]{64}", str(ref.get("compressed_sha256")))):
            continue
        path = folder / f"{i:08d}.json.gz"
        meta = regular(path)
        if meta:
            result.append(Attachment(path, meta.st_size, meta.st_mtime_ns, meta.st_ino, ref["compressed_sha256"]))
    return tuple(result)


def _unchanged(part):
    meta = regular(part.path)
    if not meta or (meta.st_ino, meta.st_mtime_ns, meta.st_size) != (part.inode, part.modified, part.size):
        return False
    if isinstance(part, Attachment):
        try:
            with part.path.open("rb") as source:
                return hashlib.file_digest(source, "sha256").hexdigest() == part.digest
        except OSError:
            return False
    return True


SENSITIVE = re.compile(
    r"email|phone|passwd|passcode|access.?key|api.?key|session|private.?key|authorization|"
    r"login|apikey|otp|pin\b|verification|[\w-]+\s*[:=]\s*['\"]|\bname\b|\buser\b|"
    r"cookie|验证码|手机号|电话|邮箱|令牌|密钥|用户名|账号|昵称|区服|地址|[\\/]|@|://|"
    r"\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b|[a-zA-Z0-9_-]{20,}|[\[\]{}].*[:=]", re.I)
FRAME = re.compile(r'File "([^"]+)", line (\d+), in ([\w<>]+)')
EXCEPTION = re.compile(r"^([\w.]+(?:Error|Exception|Exit|Interrupt|Timeout))(?::|$)")


def safe_line(raw):
    line = raw[:2048].strip()
    frame = FRAME.search(line)
    if frame:
        filename = re.split(r"[\\/]", frame[1])[-1]
        if re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]{0,60}\.py", filename):
            return f"  {filename}:{frame[2]} in {frame[3][:64]}"
        return ""
    error = EXCEPTION.match(line)
    if error:
        return error[1][:96]
    record = RECORD.fullmatch(line)
    if not record:
        return ""
    message = record[3]
    if not message.isprintable() or PRIVATE.search(message) or SENSITIVE.search(message):
        return ""
    return f"{record[1]}  {record[2]}  {message[:400]}"


def traceback_summary(value):
    if not isinstance(value, dict):
        return []
    trace = str(value.get("traceback", ""))[-16000:]
    return [s for line in trace.splitlines() if (FRAME.search(line) or EXCEPTION.match(line)) and (s := safe_line(line))][-24:]


def replay_runs(files, key, day):
    """Only return handles to local receipts found by this host's inventory."""
    selected = {}
    for item in files:
        if (item.kind != "run" or item.profile != key or (day and item.day != day.isoformat())
                or not re.fullmatch(r"operator-tui-[0-9a-f]{32}\.json", item.path.name)):
            continue
        handle = hashlib.sha256((key + "/" + item.path.name).encode()).hexdigest()[:32]
        selected[handle] = item
        if len(selected) >= 30:
            break
    return selected


def replay_run(item, folder):
    from ..console.settings import Schema
    from ..recovery_replay import replay_receipts

    check(item.path.parent == folder and regular(item.path), "运行记录已变化，请刷新日志")
    try:
        bundle, _ = Bundle.load(folder)
        schema = Schema.load(bundle.root)
        titles = {k: schema.get_task_title(k) for k in schema.args}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        # Keep offline replay usable even if the installation was moved.
        titles = {}
    result = replay_receipts([item.path], events=True, tail=100, titles=titles)
    check(not result["counts"]["invalid_receipts"], "收据不完整或格式不兼容，无法回放")
    return result


def run_summary(path):
    # Raw receipts include full configuration, device identifiers and diagnostic
    # observations. Project only task outcomes and stack locations.
    data = read_json(path, "运行记录", limit=96 << 20)[0]
    result = []
    tasks = data.get("tasks")
    for task in tasks[-80:] if isinstance(tasks, list) else ():
        if not isinstance(task, dict):
            continue
        command = task.get("command")
        if isinstance(command, str) and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,47}", command):
            status = "已返回" if task.get("return") is True else "未确认成功"
            isolation = task.get("failure_isolation")
            if isinstance(isolation, dict):
                status = {"disabled": "报错自动关闭", "suspended": "报错自动暂停", "stop_all": "故障保护停止"}.get(
                    isolation.get("action"), status)
            elif isinstance(task.get("recovery"), dict):
                status = {"defer-local": "核实页面后延后", "defer-transient": "观测恢复后延后",
                          "effect-unverified": "操作结果待核实，未重放"}.get(task["recovery"].get("decision"), status)
            result.append(command + " · " + status)
        result.extend(traceback_summary(task.get("exception")))
        result.extend(traceback_summary(task))
    result.extend(traceback_summary(data.get("error")))
    result.extend(traceback_summary(data))
    result.append("运行结束" if data.get("terminal") else "未记录结束状态")
    return result


def tail(item):
    if not regular(item.path):
        return []
    if item.kind == "run":
        return run_summary(item.path)
    with item.path.open("rb") as stream:
        stream.seek(max(0, item.size - (256 << 10)))
        if stream.tell():
            stream.readline(256 << 10)
        lines = stream.read(256 << 10).decode("utf-8", errors="replace").splitlines()
    if item.kind == "system":
        # Only structured event codes written by record() are accepted.
        return [line for line in lines if re.fullmatch(
            r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d (?:device|host) [a-zA-Z]{1,32} (?:ok|failed)(?: [a-zA-Z]{1,64})?(?: [\w.]+:\d+)?", line)]
    if item.kind in ("agent", "install"):
        # Do not forward access logs, command lines or package index URLs.
        lines = [line for line in lines if FRAME.search(line) or EXCEPTION.match(line)]
    return [s for line in lines if (s := safe_line(line))]


class Diagnostics:
    def __init__(self, workspace):
        self.workspace = workspace
        self.home = workspace.home
        self.settings = self.home / "log-policy.json"
        self.events = self.home / "logs"
        self.lock = threading.Lock()

    def record(self, scope, action, error=None):
        # Never persist request bodies, user-chosen names, command lines or exception text.
        try:
            now = datetime.now()
            path = self.events / f"{now.date()}.log"
            if path.resolve() != path or (path.exists() and not regular(path)):
                return
            self.events.mkdir(exist_ok=True, parents=True)
            with path.open("a", encoding="utf-8") as stream:
                outcome = "ok" if error is None else "failed " + type(error).__name__
                if error is not None and error.__traceback__:
                    frame = error.__traceback__
                    while frame.tb_next:
                        frame = frame.tb_next
                    filename = Path(frame.tb_frame.f_code.co_filename).name
                    if re.fullmatch(r"[a-zA-Z_0-9]+\.py", filename):
                        outcome += f" {filename}:{frame.tb_lineno}"
                stream.write(f"{now:%Y-%m-%d %H:%M:%S} {scope} {action} {outcome}\n")
        except (OSError, RuntimeError, ValueError):
            pass

    def policy(self):
        if not self.settings.exists():
            return Policy()
        check(regular(self.settings), "日志设置文件路径异常。")
        return Policy.model_validate(read_json(self.settings, "日志设置")[0])

    def scan(self):
        w = self.workspace
        with w.lock:
            entries, active = w.entries.copy(), w.active
        files = {}
        today = date.today().isoformat()

        def add(path, key, kind, day=None, managed=False):
            meta = regular(path)
            if not meta:
                return
            stamp = datetime.fromtimestamp(meta.st_mtime).date().isoformat()
            day = day or stamp
            can_remove = managed and day < today and stamp < today
            if path in files:  # Shared profiles never grant deletion rights.
                can_remove = False
            parts = attachments(path) if kind == "run" else ()
            if any(part.modified > meta.st_mtime_ns for part in parts):
                can_remove = False
            size = meta.st_size + sum(part.size for part in parts)
            files[path] = Entry(path, key, day, kind, size, meta.st_mtime_ns, can_remove, meta.st_ino, parts)

        def daily(folder, suffix, key, kind, owned):
            if folder.resolve() != folder or not folder.is_dir():
                return
            for path in folder.glob("????-??-??" + suffix):
                try:
                    day = date.fromisoformat(path.name[:10]).isoformat()
                except ValueError:
                    continue
                if path.name == day + suffix:
                    add(path, key, kind, day, owned)

        daily(self.events, ".log", "system", "system", True)
        if self.events.is_dir() and self.events.resolve() == self.events:
            for path in self.events.glob("*.log"):
                match = re.fullmatch(r"(\d{4}-\d\d-\d\d)-(agent|install)-[0-9a-f]{16}\.log", path.name)
                if match:
                    add(path, "system", match[2], match[1], True)
        for filename in ("agent.log", "install.log"):
            add(self.home / filename, "system", filename[:-4])
        unavailable = []
        for key, (_, folder) in entries.items():
            try:
                manifest = read_json(folder / "manifest.json", "配置清单")[0]
                name = manifest["scheduler_config"]
                root = Path(manifest["alas_root"])
                check(root.is_absolute() and re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", name)
                      and folder.resolve() == folder, "配置路径异常。")
                owned = (folder.parent == self.home / "config" and re.fullmatch("[a-f0-9]{16}", folder.name)
                         and name == "alas_" + folder.name and root == self.home / "runtime/alas"
                         and manifest.get("schema") == templates.SCHEMA)
                if not owned:
                    bundle, _ = Bundle.load(folder)
                    root, name = bundle.root, bundle.name
                # A long-running ALAS process can still append to yesterday's file.
                # Protect its log and the receipt referenced by operator-current.
                session = folder / "operator-current.json"
                output, finished = None, True
                if session.exists():
                    try:
                        check(regular(session), "运行记录路径异常。")
                        output = Path(read_json(session, "当前运行记录")[0]["output"])
                        check(output.parent == folder and re.fullmatch(r"operator-[a-zA-Z0-9-]+\.json", output.name)
                              and regular(output), "当前运行记录不可用。")
                        finished = read_json(output, "当前运行记录", limit=96 << 20)[0].get("terminal") is True
                    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
                        # Keep the native logs accessible even if the scheduler crashed mid-write.
                        owned = False
                        unavailable.append(key)
                daily(root / "log", "_" + name + ".txt", key, "alas", bool(owned and finished))
                for path in folder.glob("operator-*.json"):
                    if path != session and re.fullmatch(r"operator-[a-zA-Z0-9-]+\.json", path.name):
                        add(path, key, "run", managed=bool(owned and path != output))
            except (OSError, ValueError, KeyError, TypeError, RuntimeError):
                unavailable.append(key)
                for path, info in list(files.items()):
                    if info.profile == key:
                        files[path] = replace(info, removable=False)
        return entries, active, sorted(files.values(), key=lambda e: e.modified, reverse=True), unavailable

    def report(self):
        w = self.workspace
        with w.lock:
            machines = w.library.public()["machines"]
            assets = {k: bool(w.assets.get(k)) for k in ("adb", "observer", "image", "sdk", "kvm", "game", "enGame")}
        devices = []
        for row in machines:
            devices.append({
                "kind": row["kind"] if row["kind"] in ("mumu", "adb", "kvm", "avd", "project", "redroid") else "other",
                "android": row["androidVersion"] if re.fullmatch(r"\d{1,2}(?:\.\d{1,2}){0,2}", str(row["androidVersion"])) else None,
                "online": bool(row["online"]), "loginWindow": bool(row["login"]),
                "clients": {client: {field: bool(row["clients"][client].get(field))
                                     for field in ("installed", "null", "routingKnown", "supported")}
                            for client in ("cn", "en")},
            })
        root = Path(__file__).resolve().parents[3]
        lock = root / "integration/alas/upstream-lock.json"
        build = hashlib.sha256((root / "webui/dist/index.html").read_bytes()).hexdigest()[:12] if (root / "webui/dist/index.html").is_file() else None
        return {"format": 1, "application": "ALAS Headless", "webBuild": build,
                "release": root.name if re.fullmatch("[0-9a-f]{20}", root.name) else "local",
                "diskFreeMB": shutil.disk_usage(self.home).free // (1 << 20) if self.home.exists() else None,
                "cpus": os.cpu_count(),
                "alasBaseline": read_json(lock, "上游版本")[0]["commit"],
                "created": datetime.now().astimezone().isoformat(timespec="seconds"),
                "system": platform.system(), "release": platform.release(), "architecture": platform.machine(),
                "python": platform.python_version(), "assets": assets, "devices": devices}

    def content(self, files, key, day, export):
        parts, skipped = [], 0
        for profile in dict.fromkeys([key, "system"] if export else [key]):
            selected = [f for f in files if f.profile == profile and (not day or f.day == day.isoformat())]
            for item in selected[:12]:
                try:
                    text = "\n".join(tail(item))[-64000:]
                except (OSError, ValueError, KeyError, TypeError, RecursionError):
                    skipped += 1
                    continue
                if text:
                    parts.append(f"--- {item.day} · {item.kind} ---\n{text}")
        if skipped:
            parts.append(f"{skipped} 份记录不可读或过大，已跳过。")
        return "\n\n".join(parts) or "没有匹配的可显示日志。"

    def archive(self, text):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("environment.json", json.dumps(self.report(), ensure_ascii=False, indent=2))
            archive.writestr("diagnostics.txt", text)
        return {"zip": base64.b64encode(buf.getvalue()).decode("ascii")}

    def execute(self, command=None):
        # None is reserved for the periodic maintenance job.
        with self.lock:
            return self._execute(command)

    def _execute(self, command):
        action = command.action if command else "auto"
        if action == "open":
            check(os.name == "nt" and not os.getenv("ALAS_NODE_FILE"), "请在 Windows 本机打开日志目录。")
            folder = self.home / "runtime/alas/log"
            check(folder.resolve() == folder, "日志目录异常。")
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(str(folder))
            return {}
        entries, active, files, unavailable = self.scan()
        if action in ("read", "export", "replay"):
            key = command.profile or active or "system"
            check(key == "system" or key in entries, "模板已变化，请刷新。")
            runs = replay_runs(files, key, command.day)
            if action == "replay":
                check(command.profile in entries and command.run in runs, "运行记录已变化，请重新选择模板和日期")
                return replay_run(runs[command.run], entries[key][1])
            text = self.content(files, key, command.day, action == "export")
            if action == "export":
                return self.archive(text)
            return {"text": text, "runs": [
                {"id": k, "time": datetime.fromtimestamp(v.modified / 1e9).strftime("%Y-%m-%d %H:%M:%S")}
                for k, v in runs.items()]}
        policy = self.policy()
        if action == "save":
            check(command.policy is not None, "请填写日志保留设置。")
            policy = command.policy
            self.home.mkdir(parents=True, exist_ok=True)
            profiles.write_json(self.settings, policy.model_dump())
        removable = [item for item in reversed(files) if item.removable]
        revision = hashlib.sha256(repr(removable).encode()).hexdigest()
        total = sum(f.size for f in files)
        removed = 0
        if action in ("clean", "auto"):
            if action == "clean":
                check(command.revision == revision, "历史日志已变化，请刷新后重试。")
            cutoff = (time.time() - policy.days * 86400) * 1e9
            for item in removable:
                if action == "auto" and item.modified >= cutoff and total <= policy.mb * (1 << 20):
                    break
                own_size = item.size - sum(part.size for part in item.attachments)
                if (_unchanged(replace(item, size=own_size))
                        and all(_unchanged(part) for part in item.attachments)):
                    try:
                        item.path.unlink()
                    except (PermissionError, FileNotFoundError):
                        continue
                    total -= own_size
                    for part in item.attachments:
                        if _unchanged(part):
                            try:
                                part.path.unlink()
                                total -= part.size
                            except (PermissionError, FileNotFoundError):
                                pass
                    if item.attachments:
                        try:
                            item.path.with_suffix(".evidence").rmdir()  # Only if already empty.
                        except OSError:
                            pass
                    removed += 1
            if action == "auto":
                return
            return {**self._execute(Request(action="status")), "removed": removed}
        dates = {k: set() for k in [*entries, "system"]}
        for item in files:
            dates[item.profile].add(item.day)
        return {"policy": policy.model_dump(), "bytes": total, "count": len(files),
                "cleanBytes": sum(f.size for f in removable), "cleanCount": len(removable), "revision": revision,
                "profiles": [{"id": k, "name": v[0]} for k, v in entries.items()], "active": active,
                "days": {k: sorted(v, reverse=True) for k, v in dates.items()}, "unavailable": unavailable,
                "canOpen": os.name == "nt" and not os.getenv("ALAS_NODE_FILE")}
