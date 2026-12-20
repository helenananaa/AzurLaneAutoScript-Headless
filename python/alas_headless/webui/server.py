"""Local transport for a ConsoleHub. The application never accepts paths from the network."""

from __future__ import annotations

import asyncio
import json
import secrets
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


class Change(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    path: str = Field(pattern=r"^[A-Za-z0-9_]+\.[A-Za-z0-9_]+\.[A-Za-z0-9_]+$", max_length=150)
    value: bool | str


class Command(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    revision: str = Field(min_length=1, max_length=80)
    action: Literal["start", "stop", "save"]
    confirmed: Literal[True]
    changes: list[Change] = Field(default_factory=list, max_length=32)


class LocalOnly:
    def __init__(self, app, port):
        self.app = app
        self.host = f"127.0.0.1:{port}"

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


def create_app(hub: ConsoleHub, port: int, *, dist: Path | None = DIST):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(GZipMiddleware, minimum_size=1500)
    app.add_middleware(LocalOnly, port=port)
    key = secrets.token_urlsafe(32)

    @app.exception_handler(ConsoleError)
    async def rejected(_request, exc):
        return JSONResponse({"message": diagnostic(exc)}, 409)

    @app.get("/api/bootstrap")
    def bootstrap():
        return {
            "version": 1,
            "session": key,
            "mode": hub.mode,
            "labels": [c.instance.label for c in hub.channels],
        }

    @app.get("/api/state/{index}")
    def state(index: int, after: int = -1):
        return hub.read(index, after)

    @app.get("/api/settings/{index}")
    def settings(index: int, revision: str):
        try:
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
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_COMMAND:
                return JSONResponse({"message": "请求过大"}, 413)
            body.extend(chunk)
        try:
            data = json.loads(body)
            if not isinstance(data, dict) or data.get("confirmed") is not True:
                return JSONResponse({"message": "请先确认操作"}, 422)
            command = Command.model_validate(data)
        except (ValueError, ValidationError, RecursionError):
            return JSONResponse({"message": "操作格式无效"}, 422)
        return await run_in_threadpool(
            hub.at(index).execute,
            command.revision,
            command.action,
            [change.model_dump() for change in command.changes],
        )

    @app.websocket("/api/live/{index}")
    async def stream(ws: WebSocket, index: int):
        if ws.scope["subprotocols"] != ["alas.v1", key] or not 0 <= index < len(hub.channels):
            await ws.close(code=1008)
            return
        await ws.accept(subprotocol="alas.v1")
        after = -1
        previous = None
        try:
            while True:
                packet = await run_in_threadpool(hub.read, index, after)
                view = packet["view"]
                after = view["logs"]["cursor"]
                # Send a heartbeat instead of retransmitting 50 tasks and 100 history lines at idle.
                identity = (
                    view["revision"],
                    view["report"],
                    view["warning"],
                    view["tasks"],
                    packet["instances"],
                    view["logs"]["error"],
                    view["catalog"],
                )
                if identity == previous:
                    await ws.send_json({"read_at": view["read_at"], "logs": view["logs"]})
                else:
                    await ws.send_json(packet)
                    previous = identity
                await asyncio.sleep(1)
        except (WebSocketDisconnect, OSError):
            return

    if dist is not None:
        app.mount("/", StaticFiles(directory=dist, html=True), name="webui")
    return app
