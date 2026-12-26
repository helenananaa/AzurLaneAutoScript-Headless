"""Local host book. Holds live transports only in memory, independently of ALAS profiles."""
from __future__ import annotations

import os
import re
import secrets
import threading
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from ..config_sync import profile_lock
from ..console.files import ConsoleError, check, read_json
from ..instances import host, profiles, sources
from . import adb_tunnel, deploy, offline, transport
from .profile_exchange import Assignment, assign

SCHEMA = "alas-headless.remote-hosts/v1"


class Target(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    kind: Literal["ssh", "wsl"] = "ssh"
    address: str = Field(min_length=1, max_length=253, pattern=r"^[A-Za-z0-9_][a-zA-Z0-9._:-]*$")
    name: str = Field(min_length=1, max_length=32)
    user: str = Field(default="", max_length=64, pattern=r"^[a-zA-Z0-9_.@-]*$")
    port: int = Field(default=22, ge=1, le=65535)
    service: int = Field(default=transport.DEFAULT_PORT, ge=1024, le=65535)
    auth: Literal["agent", "key", "password"] = "agent"
    fingerprint: str = Field(default="", max_length=80)


class Operation(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    action: Literal["routeProfile", "fingerprint", "key", "connect", "tunnel", "detachTunnel", "deploy", "update", "transfer", "start", "forget", "disconnect", "detect"]
    adbPort: int | None = Field(default=None, ge=1024, le=65535)
    id: str = Field(default="", pattern="^[a-f0-9]{16}$")
    target: Target | None = None
    assignment: Assignment | None = None
    keyId: str = Field(default="", max_length=50)
    password: SecretStr | None = Field(default=None, max_length=2048)
    media: Literal["observer", "game", "enGame", "obb", "image", "enImage"] | None = None
    observer: bool = True
    kvm: bool = False
    image: bool = False
    translated: bool = False


def explain(exc):
    if isinstance(exc, ConsoleError):
        return str(exc)
    if type(exc).__name__ in ("AuthenticationException", "BadAuthenticationType", "PasswordRequiredException"):
        return "SSH 身份验证失败，请检查用户名、密钥和密码。"
    if isinstance(exc, FileNotFoundError):
        return "未找到所需文件或程序，请检查 SSH 密钥和本机运行环境。"
    if isinstance(exc, TimeoutError):
        return "连接超时，请检查主机地址、SSH 和网络。"
    if isinstance(exc, ModuleNotFoundError):
        return "本机缺少 SSH 依赖，请使用 ALAS-Web.cmd 更新 Web 环境。"
    return "连接未完成，请检查 SSH、远端端口转发权限和 ALAS 服务。"


class Registry:
    def __init__(self, workspace):
        self.workspace = workspace
        self.path = workspace.home / "hosts.json"
        self.lock = threading.RLock()
        self.job = None
        self.links = {}
        self.tunnels = {}
        self.tunnel_errors = {}
        self.status = {}
        self.entries = {}
        self.version = None
        self.key_file = None
        self.key_id = ""
        self.distros = []
        self.index_path = workspace.home / "host-profile-index.json"
        self.index = {}
        self.snapshot_locks = {}
        self.snapshot_times = {}
        if self.path.exists():
            doc, self.version = read_json(self.path, "运行主机")
            check(doc.get("schema") == SCHEMA, "运行主机版本不兼容。")
            for key, raw in doc["hosts"].items():
                check(re.fullmatch("[a-f0-9]{16}", key), "运行主机编号错误。")
                self.entries[key] = Target.model_validate(raw).model_dump()

        if self.index_path.is_file():
            try:
                saved = read_json(self.index_path, "主机配置索引")[0]
                self.index = {key: self._labels(saved[key]) for key in self.entries if key in saved}
            except (ConsoleError, KeyError, TypeError, AttributeError):
                self.index = {}  # optional cache, rebuilt on the next connection

    @staticmethod
    def _labels(rows):
        check(isinstance(rows, list), "无效的配置列表。")
        result = []
        for row in rows:
            check(isinstance(row, dict) and isinstance(row.get("id"), str)
                  and re.fullmatch("[a-f0-9]{16}", row["id"])
                  and isinstance(row.get("name"), str), "无效的配置索引。")
            result.append({"id": row["id"], "name": profiles.label(row["name"])})
        return result

    def remember(self, key, link, rows):
        """Keep the tab index separate from offline task fields and live sessions."""
        with self.lock:
            if key not in self.entries or self.links.get(key) is not link:
                return
            try:
                names = self._labels(rows)
                if self.index.get(key) == names:
                    return
                for old in self.index.get(key, ()):
                    if old not in names:
                        offline.location(self.workspace.home, key, old["id"]).unlink(missing_ok=True)
                self.index[key] = names
                self.snapshot_times.pop(key, None)
                profiles.write_json(self.index_path, self.index)
            except (ConsoleError, OSError):
                pass  # a read-only desktop can still show live hosts

    def refresh_templates(self, key, link, info=None, force=False):
        with self.lock:
            guard = self.snapshot_locks.setdefault(key, threading.Lock())
        with guard:
            try:
                if self.require(key) is not link:
                    return
                if not force and time.monotonic() - self.snapshot_times.get(key, -60) < 60:
                    return
                if info is None:
                    status, info = link.request("bootstrap")
                    if status != 200:
                        return
                self.snapshot_times[key] = time.monotonic()
                offline.refresh(self, key, link, info)
            except Exception:
                # The desktop can always keep using the last successful copy.
                return

    def persist(self, entries):
        self.path.parent.mkdir(exist_ok=True, parents=True)
        with profile_lock(self.path):
            current = read_json(self.path, "运行主机")[1] if self.path.exists() else None
            check(current == self.version, "主机列表已被其他进程更新，请重启本机 Web。")
            profiles.write_json(self.path, {"schema": SCHEMA, "hosts": entries})
            self.version = read_json(self.path, "运行主机")[1]
            self.entries = entries

    def state(self):
        with self.lock:
            rows = []
            for key, spec in self.entries.items():
                link = self.links.get(key)
                stale = link and link.client and not (
                    link.client.get_transport() and link.client.get_transport().is_active())
                keepalive = getattr(link, "keepalive", None)
                if stale or (keepalive and keepalive.poll() is not None):
                    link.close()
                    self.links.pop(key, None)
                    link = None
                rows.append(dict(spec, id=key, info=self.status.get(key), profiles=self.index.get(key, []),
                                 connected=link is not None,
                                 ready=bool(link and link.ready)))
            assets = self.workspace.assets
            tunnels = []
            for key, item in self.workspace.library.items.items():
                if "tunnel" in item:
                    tunnel = self.tunnels.get(key)
                    tunnels.append(dict(**item["tunnel"]["host"], id=key, adbPort=item["tunnel"]["port"],
                                        serial=item["runtime"]["serial"], connected=bool(tunnel and tunnel.link),
                                        maintaining=bool(tunnel),
                                        status=tunnel.status if tunnel else self.tunnel_errors.get(key, "未连接")))
            return {"hosts": rows, "tunnels": tunnels, "distros": self.distros, "job": self.job, "windows": os.name == "nt",
                    "media": {key: bool(assets.get(key)) for key in ("observer", "image", "enImage")}}

    def require(self, key, ready=True, *, writing=False):
        with self.lock:
            if writing and self.job and self.job["busy"] and self.job["action"] == "update":
                check(self.job["target"] != key, "执行端正在更新，请稍后重试。")
            link = self.links.get(key)
            check(link and (not ready or link.ready), "运行主机未连接，请返回本机重新连接。")
            return link

    def progress(self, message):
        with self.lock:
            self.job = dict(self.job, message=message)

    def submit(self, cmd):
        with self.lock:
            check(not self.job or not self.job["busy"], "请等待当前主机操作完成。")
            self.job = dict(id=secrets.token_hex(8), action=cmd.action, target=cmd.id, busy=True, started=time.time(),
                            success=False, message="正在处理…")
            threading.Thread(target=self._worker, args=(cmd,), daemon=True, name="alas-host").start()
            return self.job.copy()

    def _worker(self, cmd):
        failure = None
        try:
            result = self._perform(cmd)
        except Exception as exc:
            failure = exc
            result = {"success": False, "message": explain(exc)}
        self.workspace.diagnostics.record("host", cmd.action, failure)
        with self.lock:
            self.job = {**self.job, "busy": False, "success": True, **result}

    def _keyfile(self, spec, cmd):
        if spec["auth"] != "key":
            return None
        check(self.key_file and cmd.keyId == self.key_id, "请重新选择本机 SSH 私钥。")
        file = self.key_file
        self.key_id, self.key_file = "", None
        return file

    def restore(self):
        """Only the agent/default-key mode can resume without a fresh secret."""
        for key, item in self.workspace.library.items.items():
            entry = item.get("tunnel")
            if not entry or entry.get("paused"):
                continue
            try:
                spec = Target.model_validate(entry["host"]).model_dump()
                if spec["auth"] != "agent":
                    self.tunnel_errors[key] = "请在管理主机中重新提供 SSH 凭据"
                    continue
                self._resume(key, item, spec, entry["port"], background=True)
            except (OSError, ValueError, KeyError, TypeError):
                self.tunnel_errors[key] = "无法恢复隧道，请核对设备和本机端口"

    def release(self, key):
        tunnel = self.tunnels.pop(key, None)
        self.tunnel_errors.pop(key, None)
        if tunnel:
            tunnel.close()

    def close(self):
        for key in list(self.tunnels):
            self.release(key)
        for link in self.links.values():
            link.close()
        self.links.clear()

    def check_tunnel(self, item):
        tunnel = self.tunnels.get(item["id"])
        check(tunnel and tunnel.serial == item["runtime"]["serial"] and tunnel.link,
              "SSH 隧道未连接，请在实例管理中检查连接状态。")

    def _resume(self, key, item, spec, port, *, password=None, file=None, background=False, sock=None):
        check(spec["kind"] == "ssh" and spec["user"] and re.fullmatch(r"SHA256:[a-zA-Z0-9+/]{43}", spec["fingerprint"]),
              "请填写 SSH 用户名并核对主机指纹。")
        host.endpoint(f"127.0.0.1:{port}")
        runtime = item["runtime"]
        check(runtime["backend"] == "external-adb" and runtime["serial"].startswith("127.0.0.1:"),
              "SSH 实例的本机地址无效。")
        self.release(key)
        sock = sock or adb_tunnel.listener(int(runtime["serial"].split(":")[1]))
        tunnel = adb_tunnel.AdbTunnel(spec, port, sock, runtime["adb"], password, file)
        try:
            tunnel.start(background=background)
        except Exception:
            tunnel.close()
            raise
        self.tunnels[key] = tunnel

    def _tunnel(self, cmd):
        from ..instances.commands import AddDevice

        ws = self.workspace
        # Connect outside the workspace lock. Revalidate before publishing a
        # device so slow SSH handshakes cannot block task views or overwrite edits.
        with ws.lock:
            check(not (ws.job and ws.job["busy"]) and not ws.handing_off() and not ws.updating,
                  "请等待设备操作完成。")
            revision = ws.revision
            key = cmd.id
            if key:
                item = ws.library.get(key)
                check("tunnel" in item and not item.get("login"), "请先结束临时登录或重新选择 SSH 实例。")
                if ws.active:
                    view = ws.hub.at(0).instance.snapshot()
                    if view.bundle and view.bundle.serial == item["runtime"]["serial"]:
                        ws._idle()
                if cmd.action == "detachTunnel":
                    item["tunnel"]["paused"] = True
                    ws.library.save(item)
                    self.release(key)
                    ws.revision = secrets.token_urlsafe(18)
                    return {"message": "已断开隧道，保留实例和模板。"}
                spec = Target.model_validate(item["tunnel"]["host"]).model_dump()
                port = item["tunnel"]["port"]
            else:
                check(cmd.action == "tunnel" and cmd.target and cmd.adbPort, "请填写远程实例的 ADB 端口。")
                spec = cmd.target.model_dump()
                port = cmd.adbPort
                check(not any(row["tunnel"]["port"] == port and
                              all(row["tunnel"]["host"][k] == spec[k] for k in ("address", "port"))
                              for row in ws.library.items.values() if "tunnel" in row),
                      "此 SSH 实例已添加，请在管理主机中重新连接。")
            file = self._keyfile(spec, cmd)
            sock = None
            if not key:
                selected = ws._discover()
                check(selected.adb, "请先在软件设置中准备本机 ADB。")
                reserved = ws._reserved() | {host.ADB_PORT}
                reserved.update(int(d["serial"].split(":")[1]) for d in host.devices(selected.adb)
                                if d["serial"].startswith("127.0.0.1:"))
                sock = adb_tunnel.listener(reserved=reserved)
                try:
                    serial = f"127.0.0.1:{sock.getsockname()[1]}"
                    request = AddDevice(action="machine", kind="adb", name=spec["name"], serial=serial, revision=revision)
                    item = ws.library.build(request, selected, reserved, self.progress)
                    key = item["id"]
                except Exception:
                    sock.close()
                    raise
        self.progress("正在验证 SSH 并建立本机 ADB 隧道")
        try:
            self._resume(key, item, spec, port, password=cmd.password.get_secret_value() if cmd.password else None,
                         file=file, sock=sock)
            with ws.lock:
                check(ws.revision == revision and not ws.handing_off(), "设备配置已变化，请重试。")
                item["tunnel"] = {"host": spec, "port": port}
                ws.library.save(item)
                ws.revision = secrets.token_urlsafe(18)
        except Exception:
            if sock:
                sock.close()
            self.release(key)
            raise
        return {"target": key, "message": "SSH 隧道已建立。请在本机模板中选择该实例。"}

    def _perform(self, cmd):
        action = cmd.action
        if action in ("tunnel", "detachTunnel"):
            return self._tunnel(cmd)
        if action == "routeProfile":
            return assign(self, cmd.id, cmd.assignment)
        if action == "detect":
            self.distros = host.distros() if os.name == "nt" else []
            return {"message": ""}
        if action == "key":
            path = sources.local_pick("sshKey")
            if not path:
                return {"message": ""}
            check(path.is_file() and path.stat().st_size < 1 << 20, "请选择 SSH 私钥。")
            self.key_id = secrets.token_hex(12)
            self.key_file = path
            return {"keyId": self.key_id, "filename": path.name, "message": ""}
        if action == "fingerprint":
            check(cmd.target and cmd.target.kind == "ssh", "请填写 SSH 地址。")
            self.progress("读取 SSH 主机指纹")
            return {"fingerprint": transport.inspect_key(cmd.target.address, cmd.target.port), "message": ""}
        key = cmd.id
        if action == "connect":
            spec = self.entries.get(key) if key else cmd.target.model_dump() if cmd.target else None
            check(spec and spec["service"] != 5037, "请检查主机信息和 ALAS 端口。")
            spec = dict(spec, name=profiles.label(spec["name"]))
            if not key:
                check(not any(h["name"] == spec["name"] or
                              all(h[k] == spec[k] for k in ("address", "user", "port", "kind", "service"))
                              for h in self.entries.values()), "主机名称或连接已存在，请从列表选择。")
            key = key or secrets.token_hex(8)
            if spec["kind"] == "ssh":
                check(spec["user"] and re.fullmatch(r"SHA256:[a-zA-Z0-9+/]{43}", spec["fingerprint"]),
                      "请填写 SSH 用户名并核对主机指纹。")
            file = self._keyfile(spec, cmd)
            self.progress("正在验证连接并检测运行环境")
            link = transport.Link(spec, cmd.password.get_secret_value() if cmd.password else None, file)
            try:
                info = deploy.connect(link)
                with self.lock:
                    if key not in self.entries:
                        self.persist({**self.entries, key: spec})
                    previous = self.links.get(key)
                    self.links[key] = link
                    self.status[key] = info
                    if previous:
                        previous.close()
            except Exception:
                link.close()
                raise
            return {"target": key, "message": "已连接独立控制台。" if link.ready else "主机检测完成。"}
        check(key in self.entries, "运行主机已移除。")
        if action in ("disconnect", "forget"):
            with self.lock:
                if action == "forget":
                    self.persist({k: v for k, v in self.entries.items() if k != key})
                    for row in self.index.get(key, ()):
                        offline.location(self.workspace.home, key, row["id"]).unlink(missing_ok=True)
                    if self.index.pop(key, None) is not None:
                        profiles.write_json(self.index_path, self.index)
                link = self.links.pop(key, None)
                self.status.pop(key, None)
                if link:
                    link.close()
            return {"message": "已断开本机连接。远端服务和任务保持原状。"}
        if action == "transfer":
            link = self.require(key)
            check(cmd.media and link.secret, "此连接不支持直接传输，请先在主机上安装执行端。")
            self.progress("请在本机选择需要传输的安装文件")
            path = sources.local_pick(cmd.media)
            if not path:
                return {"message": "已取消选择"}
            token = deploy.transfer(link, cmd.media, path, self.progress)
            return {"message": "传输完成", "token": token}
        if action == "update":
            link = self.require(key)
            check(link.secret, "独立手动启动的控制台请从原入口更新。")
            status, state = link.request("setup")
            check(status == 200 and isinstance(state, dict) and state.get("running") is False
                  and not (state.get("job") or {}).get("busy") and isinstance(state.get("machines"), list)
                  and not any(item.get("login") for item in state["machines"]),
                  "请等调度、设备操作或临时登录结束后再更新。")
            info = deploy.inspect(link)
            try:
                deploy.deploy(link, info, self.workspace._discover(), cmd.model_copy(update={"observer": False}),
                              self.progress)
            except Exception:
                # A failed rollout can leave a restored service or no listener at all.
                try:
                    link.attach()
                except Exception:
                    link.ready = False
                raise
            self.status[key] = deploy.inspect(link)
            return {"message": "已核对并连接最新执行端。"}
        link = self.require(key, ready=False)
        info = deploy.connect(link)
        self.status[key] = info
        if not link.ready:
            if action == "deploy":
                deploy.deploy(link, info, self.workspace._discover(), cmd, self.progress)
            elif action == "start":
                check(info["installed"], "请先部署执行端。")
                deploy.start(link, self.progress)
            self.status[key] = deploy.inspect(link)
        return {"message": "独立运行服务已连接。"}
