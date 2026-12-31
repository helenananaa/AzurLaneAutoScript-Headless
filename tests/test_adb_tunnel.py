"""Exercise local scheduling through a disposable loopback SSH fixture. No real Android devices."""
import socket
import threading
import time
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

pytest.importorskip("httpx")
paramiko = pytest.importorskip("paramiko")
from alas_headless.console.files import ConsoleError
from alas_headless.instances import host
from alas_headless.remote import adb_tunnel, transport
from alas_headless.remote.registry import Operation, Registry
from tests.test_standalone_instances import instance as instance, standalone as standalone, signed, submit
from tests.test_desktop_instances import active, template


def wait_for(predicate):
    end = time.monotonic() + 6
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(.03)
    pytest.fail("tunnel condition timed out")


class Node(paramiko.ServerInterface):
    def __init__(self):
        self.destinations = []
        self.expect_key_rejection = False
        self.auth_attempts = 0
        self.reply_closed = threading.Event()

    def check_auth_password(self, username, password):
        self.auth_attempts += 1
        return paramiko.AUTH_SUCCESSFUL if (username, password) == ("fixture", "test-only") else paramiko.AUTH_FAILED

    def check_channel_direct_tcpip_request(self, chanid, origin, destination):
        self.destinations.append(destination)
        return paramiko.OPEN_SUCCEEDED


@pytest.fixture
def node():
    key = paramiko.RSAKey.generate(2048)
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(4)
    server.settimeout(.2)
    done = threading.Event()
    connections = []
    node = Node()

    def serve():
        while not done.is_set():
            try:
                peer, _ = server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with paramiko.Transport(peer) as ssh:
                connections.append(ssh)
                ssh.add_server_key(key)
                try:
                    ssh.start_server(server=node)
                except (ConnectionResetError, EOFError):
                    # A client rejecting the host key can close the socket
                    # before Paramiko returns from the server handshake.
                    if not node.expect_key_rejection:
                        raise
                    continue
                while ssh.is_active() and not done.is_set():
                    chan = ssh.accept(.1)
                    if chan:
                        with chan:
                            chan.settimeout(3)
                            seen = b""
                            while len(seen) < 8:
                                data = chan.recv(8)
                                if not data:
                                    break
                                seen += data
                            chan.sendall(b"reply:" + seen)
                        # Receiving the reply does not mean Paramiko has sent
                        # CHANNEL_CLOSE. Let the test close the SSH transport
                        # only after this disposable server is ready to listen.
                        node.reply_closed.set()

    worker = threading.Thread(target=serve, daemon=True)
    worker.start()
    try:
        spec = dict(kind="ssh", name="SSH 实例", address="127.0.0.1", user="fixture", auth="password",
                    port=server.getsockname()[1], fingerprint=transport.fingerprint(key), service=25557)
        yield NS(spec=spec, connections=connections, node=node)
    finally:
        done.set()
        server.close()
        worker.join(4)


def test_real_ssh_local_device_reconnect_and_pinned_identity(node, standalone, monkeypatch):
    monkeypatch.setattr(host, "devices", lambda adb: [])
    monkeypatch.setattr(adb_tunnel.AdbTunnel, "_check_device", lambda self: True)
    monkeypatch.setattr(adb_tunnel, "ONLINE_INTERVAL", .1)
    c = signed(standalone)
    registry = c.app.state.hosts
    registry.job = {}
    op = Operation(action="tunnel", target=node.spec, adbPort=5558, password="test-only")
    try:
        key = registry._perform(op)["target"]
        row, = registry.state()["tunnels"]
        assert row["connected"] and row["id"] == key
        assert not registry.state()["hosts"] and not registry.links
        assert "test-only" not in standalone.library.path.read_text(encoding="utf8")
        assert "test-only" not in repr(registry.state())
        endpoint = ("127.0.0.1", int(row["serial"].split(":")[1]))

        def exchange():
            with socket.create_connection(endpoint, timeout=3) as conn:
                conn.sendall(b"CNXNtest")
                assert conn.makefile("rb").read(14) == b"reply:CNXNtest"

        with socket.create_connection(endpoint, timeout=3) as conn:
            conn.sendall(b"GET ")
            assert not conn.recv(1)
        assert not node.node.destinations
        exchange()
        first = registry.tunnels[key].link
        assert node.node.reply_closed.wait(3), "fixture did not close the first reply channel"
        node.connections[0].close()
        wait_for(lambda: registry.tunnels[key].link and registry.tunnels[key].link is not first)
        exchange()
        assert node.node.destinations == [("127.0.0.1", 5558)] * 2
        template(c)
        submit(c, dict(action="bind", device=key, client="cn"))
        bundle, _ = active(standalone)
        assert bundle.serial == row["serial"] and bundle.backend == "external-adb"
        standalone._start_check(bundle)
        registry._perform(Operation(action="detachTunnel", id=key))
        with pytest.raises(ConsoleError, match="SSH 隧道"):
            standalone._start_check(bundle)
        wait_for(lambda: registry.state()["tunnels"][0]["connected"] is False)
        assert active(standalone)[0] == bundle
        with pytest.raises(OSError):
            socket.create_connection(endpoint, timeout=1)
    finally:
        registry.close()


def test_host_key_change_never_falls_back_to_unpinned_ssh(node, standalone, monkeypatch):
    monkeypatch.setattr(host, "devices", lambda adb: [])
    registry = Registry(standalone)
    registry.job = {}
    spec = dict(node.spec, fingerprint="SHA256:"+"A"*43)
    node.node.expect_key_rejection = True
    with pytest.raises(ConsoleError, match="指纹已改变"):
        registry._perform(Operation(action="tunnel", target=spec, adbPort=5555, password="test-only"))
    assert not registry.tunnels and not standalone.library.items
    assert node.node.auth_attempts == 0 and not node.node.destinations


def test_restore_agent_only_and_port_collision_fails_closed(standalone, monkeypatch):
    monkeypatch.setattr(host, "devices", lambda adb: [])
    monkeypatch.setattr(adb_tunnel.AdbTunnel, "_maintain", lambda self: None)
    connect = Mock(return_value=NS(close=Mock()))
    monkeypatch.setattr(transport, "Link", connect)
    registry = Registry(standalone)
    registry.job = {}
    spec = dict(name="本机隧道", address="fixture.invalid", user="fixture", fingerprint="SHA256:"+"A"*43)
    try:
        with pytest.raises(ConsoleError):
            registry._perform(Operation(action="tunnel", target=spec, adbPort=5037))
        assert not connect.called
        key = registry._perform(Operation(action="tunnel", target=spec, adbPort=5556))["target"]
        serial = registry.tunnels[key].serial
        port = int(serial.rsplit(":", 1)[1])
        registry.close()
        # Detaching must release the port without waiting for the accept timeout.
        with adb_tunnel.listener(port):
            registry.restore()
            assert not registry.tunnels
            assert "无法恢复" in registry.state()["tunnels"][0]["status"]
        registry.restore()
        assert registry.tunnels[key].serial == serial
        registry.close()
        standalone.library.items[key]["tunnel"]["host"]["auth"] = "password"
        registry.restore()
        assert not registry.tunnels
        assert "重新提供" in registry.state()["tunnels"][0]["status"]
    finally:
        registry.close()
