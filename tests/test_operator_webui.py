"""WebUI adapter tests. Nothing here may operate a real runtime."""

from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from alas_headless.console import control
from alas_headless.console.demo import DemoInstance
from alas_headless.console.files import Bundle, ConsoleError
from alas_headless.console.hub import ConsoleHub
from alas_headless.webui.server import create_app
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tests.test_operator_console import SERIAL, publish, read, write
from tests.test_operator_console import instance as instance  # noqa: PLC0414 - pytest fixture
from tests.test_operator_console import stub_service as stub_service  # noqa: PLC0414 - pytest fixture

BASE = "http://127.0.0.1:25549"
HEADERS = {"X-ALAS-Client": "1"}
HARD = [{"path": "Hard.Scheduler.Enable", "value": False}]


def browser(hub, dist=None):
    client = TestClient(create_app(hub, 25549, dist=dist), base_url=BASE, headers=HEADERS)
    response = client.get("/api/bootstrap")
    assert response.status_code == 200
    key = response.json()["session"]
    assert response.json()["version"] == 1
    client.headers.update({"X-ALAS-Session": key})
    return client


def state(client, index=0):
    response = client.get(f"/api/state/{index}")
    assert response.status_code == 200
    return response.json()["view"]


def cmd(view, action="save", changes=None):
    return {"revision": view["revision"], "action": action, "changes": changes or [], "confirmed": True}


@pytest.fixture
def demo():
    return ConsoleHub([DemoInstance("a", running=False), DemoInstance("b", running=True)], demo=True)


def test_readonly_and_data_minimization(instance):
    publish(instance)
    files = {p: p.read_bytes() for p in instance.directory.parent.rglob("*") if p.is_file()}
    client = browser(ConsoleHub([instance]))
    current = state(client)
    assert not any(current[k] for k in ["can_stop", "can_start", "can_edit"])
    rest = client.get("/api/settings/0", params={"revision": current["revision"]})
    assert rest.status_code == 200
    assert not rest.json()["writable"]
    for panel in rest.json()["panels"]:
        assert not any(item["editable"] for group in panel["groups"] for item in group["items"])
    flat = json.dumps([current, rest.json()])
    for value in [
        "private-data",
        "sensitive",
        SERIAL,
        "test.package",
        "operator-one.json",
        "config_path",
        "stop_file",
    ]:
        assert value not in flat
    for operation, changes in [("start", []), ("stop", []), ("save", HARD)]:
        assert client.post("/api/action/0", json=cmd(current, operation, changes)).status_code == 409
    assert files == {p: p.read_bytes() for p in instance.directory.parent.rglob("*") if p.is_file()}


def test_host_origin_and_session(demo, tmp_path):
    dist = tmp_path / "dist"
    write(dist / "index.html", {"ok": True})
    write(tmp_path / "private.json", {"secret": "private"})
    app = create_app(demo, 25549, dist=dist)
    client = TestClient(app, base_url=BASE)
    response = client.get("/")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert client.get("/private.json").status_code == 404
    assert client.get("/api/bootstrap").status_code == 403
    assert client.get("/api/bootstrap", headers={**HEADERS, "Host": "evil.invalid:25549"}).status_code == 403
    assert client.get("/api/bootstrap", headers={**HEADERS, "Origin": "null"}).status_code == 403
    client.headers.update(HEADERS)
    view = state(client)
    payload = cmd(view, "start")
    for headers in [{}, {"X-ALAS-Session": "stale"}]:
        assert client.post("/api/action/0", json=payload, headers=headers).status_code == 403
    client.headers.update({"X-ALAS-Session": client.get("/api/bootstrap").json()["session"]})
    assert (
        client.post("/api/action/0", json=payload, headers={"Origin": "https://evil.invalid"}).status_code
        == 403
    )
    assert client.post("/api/action/0", json=payload, headers={"Origin": BASE}).status_code == 200


@pytest.mark.parametrize(
    "change",
    [
        {"confirmed": False},
        {"confirmed": 1},
        {"action": "run_task"},
        {"path": "file"},
        {"changes": [{"path": "Hard.Scheduler.Enable", "value": 1}]},
        {"changes": [{"path": "../../other", "value": True}]},
    ],
)
def test_strict_commands(demo, change):
    client = browser(demo)
    view = state(client)
    assert client.post("/api/action/0", json={**cmd(view), **change}).status_code == 422
    assert (
        client.post("/api/action/0", content=b"{}", headers={"content-type": "text/plain"}).status_code == 415
    )
    assert (
        client.post(
            "/api/action/0", content=b" " * 17000, headers={"content-type": "application/json"}
        ).status_code
        == 413
    )
    assert not demo.at(0).instance.running


def test_stale_and_cross_instance_writes(demo):
    web = browser(demo)
    current = state(web)
    payload = cmd(current, changes=HARD)
    assert web.post("/api/action/1", json=payload).status_code == 409
    assert web.post("/api/action/0", json=payload).status_code == 200
    assert web.post("/api/action/0", json=payload).status_code == 409
    assert web.get("/api/settings/0", params={"revision": current["revision"]}).status_code == 409
    updated = state(web)
    assert not next(row for row in updated["tasks"] if row["name"] == "Hard")["enabled"]
    assert next(row for row in state(web, 1)["tasks"] if row["name"] == "Hard")["enabled"]
    invalid = cmd(updated, changes=[{"path": "Main.Scheduler.Enable", "value": True}])
    assert web.post("/api/action/0", json=invalid).status_code == 409
    assert not demo.at(0).instance.running


def test_confirmations_are_single_use_across_concurrent_clients(demo):
    initial = demo.read(0)["view"]

    def compete():
        try:
            demo.at(0).execute(initial["revision"], "start", [])
            return True
        except ConsoleError:
            return False

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(lambda _: compete(), range(4))) == 1
    assert demo.at(0).instance.running


def test_multiple_log_consumers_and_reconnect(demo):
    client = browser(demo)
    initial = state(client, 1)
    again = state(client, 1)
    assert initial["logs"] == again["logs"] and again["logs"]["entries"]
    cursor = initial["logs"]["cursor"]
    assert client.get(f"/api/state/1?after={cursor}").json()["view"]["logs"]["entries"] == []
    assert client.post("/api/action/1", json=cmd(initial, "stop")).status_code == 200
    delta = client.get(f"/api/state/1?after={cursor}").json()["view"]["logs"]
    assert len(delta["entries"]) == 1 and delta["cursor"] == cursor + 1
    assert state(client, 1)["logs"]["reset"]


def test_authenticated_socket_and_rejected_origins(demo):
    client = browser(demo)
    key = client.headers["X-ALAS-Session"]
    for origin, ticket in [("http://example.org", key), (BASE, "wrong")]:
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(
                "ws://127.0.0.1:25549/api/live/0",
                headers={"Origin": origin},
                subprotocols=["alas.v1", ticket],
            ),
        ):
            pytest.fail("Untrusted websocket accepted")
    with client.websocket_connect(
        "ws://127.0.0.1:25549/api/live/0", headers={"Origin": BASE}, subprotocols=["alas.v1", key]
    ) as socket:
        first = socket.receive_json()
        assert first["view"]["name"] == "a"
        assert socket.receive_json()["logs"]["entries"] == []


def test_extra_purchase_permissions_are_not_implicitly_confirmed(instance):
    manifest = instance.directory / "manifest.json"
    write(
        manifest,
        {**read(manifest), "scheduler_opsi_limits": {"daily_purchases": ["opsi_shop"], "min_farming_ap": 90}},
    )
    with pytest.raises(ConsoleError, match="购买"):
        control.validate_daily(*Bundle.load(instance.directory))
    client = browser(ConsoleHub([instance]))
    data = state(client)
    assert data["limits"] == {"min_farming_ap": 90, "daily_purchases": 1}
    assert "opsi_shop" not in json.dumps(data)


def test_broken_instance_does_not_break_another_client(instance):
    from alas_headless.console.service import ManagedInstance

    client = browser(ConsoleHub([ManagedInstance("bad", Path(instance.directory) / "missing"), instance]))
    assert state(client)["report"]["state"] == "error"
    assert state(client, 1)["report"]["state"] == "idle"
    assert client.get("/api/state/-1").status_code == 409
    assert client.get("/api/state/2").status_code == 409


def test_new_profile_resets_even_if_log_lengths_match(demo):
    from dataclasses import replace

    channel = demo.at(0)
    initial = channel.state(-1)
    channel.instance.bundle = replace(channel.instance.bundle, name="other")
    channel.instance.unread = True
    channel._read_at = 0
    changed = channel.state(initial["logs"]["cursor"])
    assert changed["config"] == "other"
    assert changed["logs"]["reset"]
    assert len(changed["logs"]["entries"]) == 1
    assert changed["logs"]["cursor"] > initial["logs"]["cursor"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows managed runner")
def test_web_launches_stub_only_and_shares_stop_with_native_service(stub_service):
    hub = ConsoleHub([stub_service])
    client = browser(hub)
    view = state(client)
    assert view["can_start"]
    assert client.post("/api/action/0", json=cmd(view, "start")).status_code == 200
    process = stub_service._pending[1]
    try:
        end = time.monotonic() + 6
        while time.monotonic() < end:
            current = state(client)
            if current["can_stop"]:
                break
            time.sleep(0.12)
        assert current["can_stop"] and not current["can_edit"]
        other = stub_service.snapshot()
        assert other.session and not other.session.stop_file.exists()
        assert client.post("/api/action/0", json=cmd(view, "stop")).status_code == 409
        assert not other.session.stop_file.exists()
        assert client.post("/api/action/0", json=cmd(current, "stop")).status_code == 200
        assert process.wait(timeout=6) == 0
        assert state(client)["report"]["cleanup"] is True
    finally:
        if process.poll() is None:
            process.wait(timeout=15)
