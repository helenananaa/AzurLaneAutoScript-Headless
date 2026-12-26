"""Same-origin desktop gateway. Route requests per browser tab, never globally swap a hub."""
from __future__ import annotations

import asyncio
import json
import secrets
from urllib.parse import urlencode

from fastapi import BackgroundTasks, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from ..console.files import ConsoleError, check
from . import offline
from .registry import Operation, Registry


async def body(request, limit):
    check(request.headers.get("content-type", "").partition(";")[0] == "application/json", "需要 JSON 请求。")
    raw = bytearray()
    async for part in request.stream():
        check(len(raw) + len(part) <= limit, "请求过大。")
        raw.extend(part)
    return bytes(raw)


def relay(link, path, session=None, data=None, *, bulk=False):
    try:
        return link.request(path, session, data, bulk=bulk)
    except Exception as exc:
        raise ConsoleError("远程连接中断，请返回本机检查运行主机。操作结果不明时请先刷新。") from exc


def register(app, workspace, key):
    hosts = Registry(workspace)
    workspace.remote_hosts = hosts
    app.state.hosts = hosts
    listeners: dict[asyncio.Event, str] = {}

    @app.get("/api/hosts")
    def index():
        return hosts.state()

    @app.get("/api/offline/{target}/{profile}")
    def offline_profile(target: str, profile: str):
        return offline.view(hosts, target, profile)

    @app.post("/api/hosts")
    async def operate(request: Request):
        check(request.headers.get("x-alas-session") == key, "本机会话已变化，请刷新。")
        try:
            op = Operation.model_validate_json(await body(request, 8192))
        except (ValueError, RecursionError):
            return JSONResponse({"message": "请检查运行主机信息。"}, 422)
        return hosts.submit(op)

    @app.api_route("/api/remote/{target}/{path:path}", methods=["GET", "POST"])
    async def proxy(target: str, path: str, request: Request, background: BackgroundTasks):
        post = request.method == "POST"
        link = hosts.require(target)
        session = request.headers.get("x-alas-session", "")
        bulk = request.headers.get("x-alas-bulk") == "1"
        payload = None
        if post:
            check(path in ("setup", "action/0", "profile-view", "diagnostics") and session, "无效的远程操作。")
            payload = await body(request, (1 << 20) if bulk else 65536)
            try:
                data = json.loads(payload)
            except (ValueError, RecursionError):
                return JSONResponse({"message": "请检查远程操作格式。"}, 422)
            if not isinstance(data, dict):
                return JSONResponse({"message": "请检查远程操作格式。"}, 422)
            if path == "diagnostics":
                check(data.get("action") != "open", "只能打开本机日志目录。")
            if data.get("action") not in ("stop", "cancelLogin"):
                check(hosts.require(target, writing=True) is link, "连接已变化，请刷新。")
        else:
            check(path in ("bootstrap", "setup", "settings/0", "state/0"), "无效的远程读取请求。")
            if request.query_params:
                check(set(request.query_params) <= {"revision", "after"}, "无效的远程参数。")
                path += "?" + urlencode(request.query_params)
        status, data = await run_in_threadpool(relay, link, path, session, payload, bulk=bulk)
        if post and path == "profile-view" and status == 200:
            data["setup"]["remoteName"] = link.spec["name"]
            await run_in_threadpool(hosts.remember, target, link, data["setup"]["profiles"])
            background.add_task(hosts.refresh_templates, target, link, data["bootstrap"], True)
        if post and path == "action/0" and status == 200 and json.loads(payload).get("action") == "save":
            background.add_task(hosts.refresh_templates, target, link, None, True)
        if path in ("bootstrap", "setup") and not post and status == 200:
            data["remoteName"] = link.spec["name"]
            if "profiles" in data and not (data.get("job") or {}).get("busy"):
                await run_in_threadpool(hosts.remember, target, link, data.get("profiles"))
                if path == "bootstrap":
                    background.add_task(hosts.refresh_templates, target, link, data)
            if path == "setup" and getattr(link, "window_error", None):
                device_id, message = link.window_error
                for machine in data.get("machines", []):
                    if machine["id"] == device_id:
                        machine["windowError"] = message
        if post and path == "setup" and link.secret and status == 200 and data.get("id"):
            command = json.loads(payload)
            if command.get("action") == "manage" and command.get("operation") in ("login", "mirror"):
                from .window import open_window
                open_window(link, session, dict(id=data["id"], target=command["target"]), workspace)
        if post and status == 200 and path in ("action/0", "profile-view"):
            for event, owner in listeners.items():
                if owner == target:
                    event.set()
        return JSONResponse(data, status)

    @app.websocket("/api/remote/{target}/live/0")
    async def live(ws: WebSocket, target: str):
        # Forward only the selected profile's state. No catch-up replay of writes.
        wake = asyncio.Event()
        try:
            link = hosts.require(target)
            status, boot = await run_in_threadpool(relay, link, "bootstrap")
            protocols = ws.scope.get("subprotocols", [])
            if (status != 200 or protocols[:1] != ["alas.v1"] or len(protocols) != 2
                    or not secrets.compare_digest(protocols[1], boot["session"])):
                await ws.close(code=1008)
                return
            await ws.accept(subprotocol="alas.v1")
            profile = ws.query_params.get("profile", "")
            if not profile or profile != boot["active"]:
                await ws.close(code=4001)
                return
            after = -1
            listeners[wake] = target
            while hosts.require(target) is link:
                path = "state/0?" + urlencode({"after": after, "profile": profile})
                status, packet = await run_in_threadpool(relay, link, path)
                if status != 200:
                    await ws.close(code=4001 if status == 409 else 1011)
                    return
                after = packet["view"]["logs"]["cursor"]
                await ws.send_json(packet)
                try:
                    await asyncio.wait_for(wake.wait(), timeout=1)
                except asyncio.TimeoutError:
                    pass
                wake.clear()
            await ws.close(code=4001)
        except (WebSocketDisconnect, OSError):
            return
        except (ConsoleError, KeyError, TypeError, ValueError):
            await ws.close(code=1011)
        finally:
            listeners.pop(wake, None)
