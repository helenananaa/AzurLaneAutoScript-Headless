"""A TUI can attach to the same loopback service as a browser without loading FastAPI."""

from __future__ import annotations

import json
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
from urllib.parse import urlencode

from .files import ConsoleError, check
from .receipts import Report
from .service import Snapshot


class Client:
    def __init__(self, port: int, *, shared=False):
        check(1024 <= port <= 65535, "WebUI 端口无效")
        self.port = port
        self.prefix = "/alas" if shared else ""
        self.session = ""

    def request(self, path: str, command=None):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=25 if command else 4)
        try:
            headers = {"X-ALAS-Client": "1"}
            if command:
                headers.update({"Content-Type": "application/json", "X-ALAS-Session": self.session})
            connection.request(
                "POST" if command else "GET",
                self.prefix + "/api/" + path,
                json.dumps(command) if command else None,
                headers,
            )
            response = connection.getresponse()
            data = json.loads(response.read(4 << 20))
        except (OSError, HTTPException, ValueError):
            raise ConsoleError(f"无法访问本机 WebUI 端口 {self.port}，请检查服务") from None
        finally:
            connection.close()
        check(isinstance(data, dict), "WebUI 响应无效")
        check(response.status == 200, data.get("message", "服务拒绝请求，请重新连接"))
        return data


@dataclass(frozen=True)
class PublicTarget:
    name: str
    backend: str
    stop_local: str
    budgets: tuple[str, ...]
    stage: str
    revision: str
    limits: dict[str, int]
    package: str = ""
    native_settings: bool = False


@dataclass
class PublicSettings:
    bundle: PublicTarget
    writable: bool
    rows: list[dict]

    def panels(self):
        return [(p["name"], p["title"]) for p in self.rows]

    def groups(self, task):
        return next(p["groups"] for p in self.rows if p["name"] == task)


class ConnectedInstance:
    def __init__(self, client, index, label, control_enabled):
        self.client, self.id, self.label = client, index, label
        self.control_enabled = control_enabled
        self._cursor = -1
        self._entries = []

    def snapshot(self):
        try:
            packet = self.client.request(f"state/{self.id}?after={self._cursor}")
            data = packet["view"]
            check("queue" not in data, "旧版托管服务请从 AutoScriptCore 连接")
            check(data["name"] == self.label, "服务实例已更换，请重新连接")
            self._entries = data["logs"]["entries"]
            self._cursor = data["logs"]["cursor"]
            target = (
                PublicTarget(
                    data["config"],
                    data["backend"],
                    data["stop_local"],
                    tuple(data["budgets"]),
                    data["stage"],
                    data["revision"],
                    data["limits"],
                    native_settings=data.get("native_settings", False),
                )
                if data["config"]
                else None
            )
            return Snapshot(
                self.label,
                Report(**data["report"]),
                data["tasks"],
                target,
                can_edit=self.control_enabled and data["can_edit"],
                can_start=self.control_enabled and data["can_start"],
                can_stop=self.control_enabled and data["can_stop"],
                warning=data["warning"],
                control_context=True if data.get("hosted") else None,
            )
        except ConsoleError as exc:
            self._entries = []
            return Snapshot(self.label, Report("error", str(exc)))

    def logs(self, view):
        return self._entries

    def document(self, view):
        query = urlencode({"revision": view.bundle.revision})
        result = self.client.request(f"settings/{self.id}?{query}")
        for panel in result["panels"]:
            for group in panel["groups"]:
                for item in group["items"]:
                    if not view.can_edit:
                        item["editable"] = False
        return PublicSettings(view.bundle, view.can_edit and result["writable"], result["panels"])

    def _command(self, view, action, changes=None):
        check(self.control_enabled and view.bundle, "此连接为只读")
        result = self.client.request(
            f"action/{self.id}",
            {
                "action": action,
                "changes": changes or [],
                "confirmed": True,
                "revision": view.bundle.revision,
            },
        )
        return result["message"]

    def start(self, view):
        return self._command(view, "start")

    def stop(self, view):
        return self._command(view, "stop")

    def save(self, view, changes):
        return self._command(view, "save", changes)


def connect(port: int, control: bool, *, shared=False):
    client = Client(port, shared=shared)
    bootstrap = client.request("bootstrap")
    check(bootstrap.get("version") == 1, "WebUI 协议版本不兼容")
    client.session = bootstrap["session"]
    mode = bootstrap["mode"]
    check(not control or mode == "control", "请在控制模式 WebUI 上使用 --control")
    return [
        ConnectedInstance(client, i, name, control or mode == "demo")
        for i, name in enumerate(bootstrap["labels"])
    ], mode == "demo"
