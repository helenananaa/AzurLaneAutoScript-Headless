"""Local transport for a ConsoleHub. The application never accepts paths from the network."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import secrets
from contextlib import asynccontextmanager, nullcontext, suppress
import logging
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.middleware.gzip import GZipMiddleware

from ..console.files import ConsoleError
from ..console.hub import ConsoleHub
from ..console.service import READ_ERRORS, ROOT, diagnostic

DIST = ROOT / "webui/dist"
MAX_COMMAND = 16384
MAX_IMPORT = 1 << 20


class Change(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    path: str = Field(pattern=r"^[A-Za-z0-9_]+\.[A-Za-z0-9_]+\.[A-Za-z0-9_]+$", max_length=150)
    value: bool | str


class Command(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    revision: str = Field(min_length=1, max_length=80)
    action: Literal["start", "stop", "save"]
    confirmed: Literal[True]
    changes: list[Change] = Field(default_factory=list)


class LocalOnly:
    def __init__(self, app, port):
        self.app = app
        self.host = f"127.0.0.1:{port}"
        self.secret = None
        if path := os.getenv("ALAS_NODE_FILE"):
            self.secret = Path(path).read_text().strip().encode("ascii")
            if len(self.secret) != 64:
                raise RuntimeError("invalid Linux agent key")

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        if kind not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        origins = headers.getlist("origin")
        allowed = headers.getlist("host") == [self.host] and (
            origins == ["http://" + self.host] or (not origins and kind == "http")
        )
        if scope["path"].startswith("/api/") and kind == "http":
            allowed = allowed and headers.get("x-alas-client") == "1"
        if self.secret is not None:
            allowed = allowed and secrets.compare_digest(
                self.secret, headers.get("x-alas-node", "").encode("latin1"))
        if not allowed:
            if kind == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                await JSONResponse({"message": "仅允许本机同源访问"}, 403)(scope, receive, send)
            return

        async def secured(message):
            if message["type"] == "http.response.start":
                message.setdefault("headers", []).extend(
                    [
                        (b"x-content-type-options", b"nosniff"),
                        (b"referrer-policy", b"no-referrer"),
                        (b"cache-control", b"no-store"),
                        (
                            b"content-security-policy",
                            (
                                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                                f"connect-src 'self' ws://{self.host}; frame-ancestors 'none'; "
                                "base-uri 'none'; object-src 'none'; form-action 'none'"
                            ).encode("ascii"),
                        ),
                    ]
                )
            await send(message)

        return await self.app(scope, receive, secured)


def create_app(hub: ConsoleHub, port: int, *, dist: Path | None = DIST, workspace=None):
    async def maintain_logs():
        # Leave startup responsive and also run on unattended hosts without a browser.
        await asyncio.sleep(60)
        while True:
            try:
                await run_in_threadpool(workspace.diagnostics.execute)
            except READ_ERRORS:
                logging.getLogger(__name__).warning("日志清理未完成，请检查日志设置和文件权限。")
            await asyncio.sleep(3600)

    @asynccontextmanager
    async def lifespan(_app):
        hosts = getattr(_app.state, "hosts", None)
        if hosts:
            hosts.restore()
        worker = asyncio.create_task(maintain_logs()) if workspace else None
        try:
            yield
        finally:
            if hosts:
                hosts.close()
            if worker:
                worker.cancel()
                with suppress(asyncio.CancelledError):
                    await worker

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(GZipMiddleware, minimum_size=1500, compresslevel=3)
    app.add_middleware(LocalOnly, port=port)
    key = secrets.token_urlsafe(32)
    switch_waiters: set[asyncio.Event] = set()

    @app.exception_handler(ConsoleError)
    async def rejected(_request, exc):
        return JSONResponse({"message": diagnostic(exc)}, 409)

    def bootstrap_info(states=None):
        return {
            "version": 1,
            "session": key,
            "mode": hub.mode,
            "labels": [c.instance.label for c in hub.channels],
            **({"standalone": True, "profileExchange": 1, "active": workspace.active, "linux": sys.platform == "linux",
                "profileView": 1, "offlineTemplate": 1, "revision": workspace.revision,
                "profileStates": states if states is not None else workspace.profile_states(),
                "profiles": [{"id": uid, "name": name} for uid, (name, _) in workspace.entries.items()]}
               if workspace else {}),
        }

    @app.get("/api/bootstrap")
    def bootstrap():
        if workspace:
            with workspace.lock:
                return bootstrap_info()
        return bootstrap_info()

    if workspace:
        from ..instances.commands import COMMAND, Switch
        from ..instances.diagnostics import Request as DiagnosticRequest
        if workspace.hub is not hub or hub.mode != "control":
            raise ValueError("setup must own the standalone console")

        if not os.getenv("ALAS_NODE_FILE"):
            from ..remote.api import register
            register(app, workspace, key)
        else:
            from ..remote.window import remote_window

            @app.post("/api/login-view")
            async def login_view(request: Request):
                check_session = request.headers.get("x-alas-session")
                if check_session != key:
                    return JSONResponse({"message": "登录窗口会话已变化"}, 403)
                try:
                    raw = await request.body()
                    data = json.loads(raw) if len(raw) < 1024 else None
                    if not isinstance(data, dict) or not isinstance(data.get("target"), str):
                        raise ValueError()
                    return await run_in_threadpool(remote_window, workspace, data)
                except (ValueError, TypeError, KeyError):
                    return JSONResponse({"message": "窗口请求已失效"}, 409)

        from ..remote.profile_exchange import Exchange, exchange
        from ..remote.api import body as read_body

        @app.post("/api/profile-exchange")
        async def transfer_profile(request: Request):
            if request.headers.get("x-alas-session") != key:
                return JSONResponse({"message": "会话已失效，请刷新"}, 403)
            try:
                command = Exchange.model_validate_json(await read_body(request, MAX_IMPORT))
            except (ValueError, RecursionError):
                return JSONResponse({"message": "配置交接格式无效"}, 422)
            try:
                result = await run_in_threadpool(exchange, workspace, command)
            except READ_ERRORS as exc:
                raise ConsoleError(diagnostic(exc)) from exc
            if command.action in ("receive", "retire"):
                for waiter in switch_waiters:
                    waiter.set()
            return result

        def activate_view(command, label, include_settings):
            # A peer may already be serving this profile (including a running one).
            # Never switch to a different ID based on a stale directory.
            with workspace.lock:
                entry = workspace.entries.get(command.id)
                if not entry or entry[0] != label:
                    raise ConsoleError("目标配置已变化，请刷新后重新选择。")
                if workspace.active != command.id:
                    workspace.submit(command)
                    if not workspace.job["success"]:
                        raise ConsoleError(workspace.job["message"])
                channel = hub.at(0)
                try:
                    view, document, state, settings = channel.switch_view(include_settings, workspace.panel_cache)
                except READ_ERRORS:
                    # A running ALAS worker can advance its revision during a read.
                    # The ordinary session will fetch the latest settings in that case.
                    packet, settings = hub.read(0), None
                    setup = workspace.state()
                else:
                    packet = dict(mode=hub.mode, instances=[channel.summary()], view=state)
                    setup = workspace.state(view=view, document=document)
                packet["profileStates"] = setup["profileStates"]
                return dict(bootstrap=bootstrap_info(setup["profileStates"]), setup=setup, packet=packet, settings=settings)

        @app.post("/api/profile-view")
        async def profile_view(request: Request):
            if request.headers.get("x-alas-session") != key:
                return JSONResponse({"message": "会话已失效，请刷新"}, 403)
            try:
                data = json.loads(await read_body(request, 2048))
                if not isinstance(data, dict):
                    raise ValueError()
                label = data.pop("name")
                include_settings = data.pop("settings")
                command = Switch.model_validate(data)
                if command.action != "switch" or not isinstance(label, str) or type(include_settings) is not bool:
                    raise ValueError()
            except (ValueError, RecursionError, KeyError):
                return JSONResponse({"message": "配置切换请求格式无效"}, 422)
            try:
                return JSONResponse(await run_in_threadpool(activate_view, command, label, include_settings))
            finally:
                for waiter in switch_waiters:
                    waiter.set()

        @app.get("/api/setup")
        def setup():
            return workspace.state()

        @app.post("/api/diagnostics")
        async def diagnostics(request: Request):
            if request.headers.get("x-alas-session") != key:
                return JSONResponse({"message": "会话已失效，请刷新"}, 403)
            if request.headers.get("content-type", "").partition(";")[0] != "application/json":
                return JSONResponse({"message": "需要 JSON 请求"}, 415)
            raw = bytearray()
            async for chunk in request.stream():
                raw.extend(chunk)
                if len(raw) > 2048:
                    return JSONResponse({"message": "请求过大"}, 413)
            try:
                command = DiagnosticRequest.model_validate_json(raw)
            except ValidationError:
                return JSONResponse({"message": "请检查日志日期、保留天数和容量上限。"}, 422)
            try:
                return await run_in_threadpool(workspace.diagnostics.execute, command)
            except ConsoleError:
                raise
            except READ_ERRORS as exc:
                raise ConsoleError("无法处理日志，请检查文件权限和日志设置。") from exc

        @app.post("/api/setup")
        async def update_setup(request: Request):
            if request.headers.get("x-alas-session") != key:
                return JSONResponse({"message": "会话已失效，请刷新"}, 403)
            if request.headers.get("content-type", "").partition(";")[0] != "application/json":
                return JSONResponse({"message": "需要 JSON 请求"}, 415)
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > (MAX_IMPORT if request.headers.get("x-alas-bulk") == "1" else 65536):
                    return JSONResponse({"message": "请求过大"}, 413)
                body.extend(chunk)
            try:
                command = COMMAND.validate_json(body)
            except (ValueError, ValidationError, RecursionError):
                return JSONResponse({"message": "实例操作格式无效"}, 422)
            result = await run_in_threadpool(workspace.submit, command)
            if command.action == "switch":
                for waiter in switch_waiters:
                    waiter.set()
            return result

    @app.get("/api/state/{index}")
    def state(index: int, after: int = -1, profile: str | None = None):
        if workspace:
            with workspace.lock:
                if profile is not None and workspace.active != profile:
                    raise ConsoleError("已切换配置。")
                return dict(hub.read(index, after), profileStates=workspace.profile_states())
        return hub.read(index, after)

    @app.get("/api/settings/{index}")
    def settings(index: int, revision: str):
        try:
            with workspace.lock if workspace else nullcontext():
                return hub.at(index).settings(revision)
        except READ_ERRORS as exc:
            raise ConsoleError(diagnostic(exc)) from exc

    @app.post("/api/action/{index}")
    async def action(index: int, request: Request):
        if request.headers.get("x-alas-session") != key:
            return JSONResponse({"message": "会话已失效，请刷新"}, 403)
        if request.headers.get("content-type", "").partition(";")[0] != "application/json":
            return JSONResponse({"message": "需要 JSON 请求"}, 415)
        body = bytearray()
        limit = MAX_IMPORT if request.headers.get("x-alas-bulk") == "1" else MAX_COMMAND
        async for chunk in request.stream():
            if len(body) + len(chunk) > limit:
                return JSONResponse({"message": "请求过大"}, 413)
            body.extend(chunk)
        try:
            data = json.loads(body)
            if not isinstance(data, dict) or data.get("confirmed") is not True:
                return JSONResponse({"message": "请先确认操作"}, 422)
            command = Command.model_validate(data)
        except (ValueError, ValidationError, RecursionError):
            return JSONResponse({"message": "操作格式无效"}, 422)
        args = (command.revision, command.action, [change.model_dump() for change in command.changes])
        if workspace:
            result = await run_in_threadpool(workspace.execute, index, *args)
            # Let a completed autosave release its UI immediately, before
            # the next periodic heartbeat. Failed writes still retain drafts.
            for waiter in switch_waiters:
                waiter.set()
            return result
        return await run_in_threadpool(hub.at(index).execute, *args)

    @app.websocket("/api/live/{index}")
    async def stream(ws: WebSocket, index: int):
        if ws.scope["subprotocols"] != ["alas.v1", key] or not 0 <= index < len(hub.channels):
            await ws.close(code=1008)
            return
        channel = hub.at(index)
        await ws.accept(subprotocol="alas.v1")
        if workspace and ws.query_params.get("profile", workspace.active) != workspace.active:
            # A different window switched between bootstrap and this socket.
            await ws.close(code=4001)
            return
        after = -1
        previous = None
        switched = asyncio.Event()
        if workspace:
            switch_waiters.add(switched)
        try:
            while True:
                if workspace and channel not in hub.channels:
                    await ws.close(code=4001)
                    return
                try:
                    packet = await run_in_threadpool(state, index, after)
                except ConsoleError:
                    if not workspace or channel in hub.channels:
                        raise
                    # The last profile was removed before the next heartbeat.
                    await ws.close(code=4001)
                    return
                if workspace and channel not in hub.channels:
                    await ws.close(code=4001)
                    return
                view = packet["view"]
                after = view["logs"]["cursor"]
                # Send a heartbeat instead of retransmitting 50 tasks and 100 history lines at idle.
                identity = (
                    view["revision"],
                    view["report"],
                    view["warning"],
                    view["tasks"],
                    packet["instances"],
                    packet.get("profileStates"),
                    view["logs"]["error"],
                    view["catalog"],
                    view.get("game"),
                )
                if identity == previous:
                    await ws.send_json({"read_at": view["read_at"], "logs": view["logs"]})
                else:
                    await ws.send_json(packet)
                    previous = identity
                if workspace:
                    try:
                        await asyncio.wait_for(switched.wait(), timeout=1)
                    except asyncio.TimeoutError:
                        pass
                    switched.clear()
                else:
                    await asyncio.sleep(1)
        except (WebSocketDisconnect, OSError):
            return
        finally:
            switch_waiters.discard(switched)

    if dist is not None:
        app.mount("/", StaticFiles(directory=dist, html=True), name="webui")
    return app
