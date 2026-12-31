"""Linux host, SSH gateway and ordinary upstream startup boundary regressions."""
from __future__ import annotations

import io
import json
import os
import sys
import threading
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from alas_headless.console.files import ConsoleError
from alas_headless.console.receipts import Session, _summary
from alas_headless.instances import emulators, host, linux
from alas_headless.remote import deploy, transport
from alas_headless.remote.registry import Operation, Registry
from alas_headless.remote.window import RemoteWindow
from tests.test_standalone_instances import instance as instance, standalone as standalone, signed, client
from tests.test_desktop_instances import active, template


def test_connection_secrets_are_ephemeral_and_host_is_persistent(standalone, monkeypatch):
    link = NS(ready=False, client=None, close=lambda: None)
    monkeypatch.setattr(transport, "Link", lambda s, password, file: link)
    monkeypatch.setattr(deploy, "connect", lambda _: {"arch": "x86_64"})
    registry = Registry(standalone)
    registry.job = {}
    target = dict(name="开发服务器", address="localhost", user="operator", auth="password",
                  fingerprint="SHA256:" + "A" * 43)
    op = Operation(action="connect", target=target, password="fixture-only-password")
    key = registry._perform(op)["target"]
    assert "fixture-only-password" not in repr(op)
    assert "fixture-only-password" not in registry.path.read_text(encoding="utf8")
    assert registry.state()["hosts"][0]["connected"]
    assert not Registry(standalone).state()["hosts"][0]["connected"]
    assert registry._perform(Operation(action="disconnect", id=key))
    assert not registry.state()["hosts"][0]["connected"]
    assert registry._perform(Operation(action="forget", id=key))
    assert not registry.state()["hosts"]


def test_controller_gates_and_fixed_remote_routes(standalone):
    c = client(standalone)
    assert c.post("/api/hosts", json={"action": "detect"}).status_code == 409
    c = signed(standalone)
    assert c.post("/api/hosts", json={"action": "connect", "user": "x", "script": "ignored"}).status_code == 422
    response = c.post("/api/hosts", json={"action": "connect", "password": "no-echo", "target": {"address": "x; y"}})
    assert response.status_code == 422 and "no-echo" not in response.text
    calls = []

    def handle(path, *args, **kwargs):
        calls.append(path)
        return 200, {"labels": ["Linux"]}

    reg = c.app.state.hosts
    reg.links["one"] = NS(ready=True, request=handle, spec={"name": "A"})
    reg.links["two"] = NS(ready=True, request=handle, spec={"name": "B"})
    assert c.get("/api/remote/one/bootstrap").json()["remoteName"] == "A"
    assert c.get("/api/remote/two/bootstrap").json()["remoteName"] == "B"
    assert c.get("/api/remote/one/hosts").status_code == 409
    assert c.get("/api/remote/one/state/0?url=any").status_code == 409
    assert c.post("/api/remote/one/bootstrap", json={}).status_code == 409
    assert calls == ["bootstrap", "bootstrap"]
    assert c.get("/api/bootstrap").json()["labels"] == []


def test_linux_service_requires_node_credential_and_excludes_host_admin(standalone, monkeypatch, tmp_path):
    secret = tmp_path / "test.key"
    secret.write_text("A"*64)
    monkeypatch.setenv("ALAS_NODE_FILE", str(secret))
    c = client(standalone)
    assert c.get("/api/bootstrap").status_code == 403
    c.headers["X-ALAS-Node"] = "A"*64
    assert c.get("/api/bootstrap").status_code == 200
    assert c.get("/api/hosts").status_code == 404


def test_large_ssh_response_stays_open_through_body():
    body = json.dumps({"data": "x"*500000}).encode()

    class Channel:
        def __init__(self):
            self.f = io.BytesIO(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n" +
                                f"Content-Length: {len(body)}\r\n\r\n".encode() + body)

        def makefile(self, *args):
            return self.f

        def settimeout(self, seconds):
            pass

        def sendall(self, data):
            pass

        def close(self):
            self.f.close()

    link = object.__new__(transport.Link)
    link.secret, link.port = "", 25557
    link.channel = lambda port: Channel()
    status, result = link.request("settings/0?revision=a-123")
    assert status == 200 and len(result["data"]) == 500000
    status, result = link.request("diagnostics", "test", b'{"action":"export"}')
    assert status == 200 and len(result["data"]) == 500000
    with pytest.raises(ConsoleError):
        link.request("//some-host:1234/")


def test_detect_existing_redroid_is_passive_and_skips_unrelated_ports(monkeypatch):
    seen = []

    def inventory(*args):
        seen.append(args)
        return ("existing redroid/redroid:14 127.0.0.1:5756->5555/tcp\n"
                "other service 127.0.0.1:5766->5555/tcp\n"
                "other2 redroid/redroid:14 127.0.0.1:5037->5555/tcp")

    monkeypatch.setattr(host, "linux", inventory)
    assert linux.docker_endpoints() == ["127.0.0.1:5756"]
    assert len(seen) == 1 and "ps" in seen[0]
    assert linux.docker_endpoints("Ubuntu-22.04") == ["127.0.0.1:5756"]
    assert seen[-1][0] == "Ubuntu-22.04"


def test_native_linux_capabilities_not_advertised_when_unavailable(monkeypatch, tmp_path):
    monkeypatch.setattr(host, "NATIVE", True)
    monkeypatch.setattr(host, "inspect_host", lambda *_: {"error": "no Binder"})
    monkeypatch.setattr(linux.shutil, "which", lambda *_: None)
    monkeypatch.setattr(linux, "public_locations", lambda _: [])
    monkeypatch.setattr(linux.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(linux.os, "access", lambda *_: False)
    info = emulators.capabilities(NS(home=tmp_path))
    assert info["available"] == [] and set(info["reasons"]) == {"kvm", "redroid"}


def test_no_windows_launcher_or_qualification_flags_for_linux(standalone, tmp_path):
    from alas_headless.console import control, linux_plan
    from tests.test_standalone_instances import read, write
    c = signed(standalone)
    template(c)
    bundle, _ = active(standalone)
    path = bundle.directory / "manifest.json"
    data = read(path)
    data.update(python=sys.executable, observer={"revision": "a"*40}, scheduler_cn_login_server="巴巴罗萨")
    write(path, data)
    bundle, _ = active(standalone)
    launch = linux_plan.linux_plan(bundle, control.Path(__file__).resolve().parents[1], control.new_output(bundle))
    args = launch["arguments"]
    assert "--native-task-settings" in args and "--continuous" in args
    assert "--budget" not in args and "--max-tasks" not in args
    assert args[args.index("--cn-login-server")+1] == "巴巴罗萨"


def test_remote_window_expires_and_cannot_reopen(monkeypatch):
    window = RemoteWindow()
    assert window.poll() is None
    window.touch()
    window.expiry = 0
    assert window.wait(1) == 0
    with pytest.raises(ConsoleError):
        window.touch()


@pytest.mark.parametrize("category", ["agreement", "stop"])
def test_restart_interrupt_stays_distinct_from_success(tmp_path, monkeypatch, category):
    from pathlib import Path
    from alas_headless.instances.device import AGREEMENT
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts/python"))
    from run_alas_configured_scheduler_live import managed_startup_poll

    task = {"started_at": 1750012345, "command": "restart", "terminal": True, "return": None}
    stopped = threading.Event()
    if category == "stop":
        stopped.set()
    poll = managed_startup_poll(stopped, lambda: task)
    for _ in range(2):
        with pytest.raises(SystemExit):
            poll(NS(foreground_component=lambda: AGREEMENT, pid=1, package_pid=lambda: 1))
    assert task["startup_interrupted"] == category
    rec = Session(os.getpid(), tmp_path / "result.json", tmp_path / "result.stop", "alas", "127.0.0.1:5624")
    doc = dict(schema="alas-headless.original-scheduler-live/v1", run_config=rec.config, serial=rec.serial,
               stop_file=str(rec.stop_file), terminal=True, passed=False, tasks=[task], project={"cleanup_completed": True})
    if category == "stop":
        doc.update(stop_file_requested=True, cooperative_stop_request={"reason": "stop-file"})
    rec.output.write_text(json.dumps(doc))
    report = _summary(rec, (1,))
    assert report.state == "stopped" and report.passed is False and report.failed == 0
    doc["cleanup_error"] = "error"
    rec.output.write_text(json.dumps(doc))
    assert _summary(rec, (2,)).state == "failed"


def test_connected_ssh_standalone_needs_no_installer_or_shell_probe():
    link = NS(client=object(), attach=lambda: {"linux": True}, ready=False)
    assert deploy.connect(link) == {"ready": True, "native": True}


@pytest.mark.parametrize("mode", ["standalone", "agent"])
def test_adopt_live_linux_control_lock_uses_actual_port_and_auth_mode(mode):
    operations = []

    def run(script, **kwargs):
        operations.append(script)
        if script == deploy.PROBE:
            return f"os=Linux\ncontrol=28421 {mode}\ninstalled=1"
        assert script == 'cat "$base/agent.key"'
        return "a" * 64

    def attach():
        assert link.port == 28421
        assert bool(link.secret) == (mode == "agent")
        link.ready = True
        return {"linux": True}

    link = NS(client=None, port=25557, run=run, attach=attach, ready=False, secret="")
    result = deploy.connect(link)
    assert link.ready and result["ready"] and result["controlPort"] == link.port
    assert len(operations) == (2 if mode == "agent" else 1)
    link.attach = lambda: (_ for _ in ()).throw(OSError())
    with pytest.raises(ConsoleError, match="28421"):
        deploy.connect(link)
    assert not link.ready


def test_wsl_control_never_sends_credential_to_a_windows_loopback_service(monkeypatch):
    link = object.__new__(transport.Link)
    link.client, link.secret, link.port = None, "a"*64, 25551
    link.wsl = ["wsl.exe", "-d", "isolated", "--exec"]

    def invoke(args, **kwargs):
        assert args[:4] == link.wsl and "25551" in args and link.secret not in str(args)
        assert b"X-ALAS-Node: " + link.secret.encode() in kwargs["input"]
        assert kwargs["input"].endswith(b'{"action":"scan"}')
        return NS(returncode=0, stdout=(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                                       b"Content-Length: 2\r\nConnection: close\r\n\r\n{}"))

    monkeypatch.setattr(transport.socket, "create_connection", lambda *_: pytest.fail("wrong host"))
    monkeypatch.setattr(transport.subprocess, "run", invoke)
    assert link.request("setup", "test", b'{"action":"scan"}') == (200, {})


@pytest.mark.parametrize("control", ["5037 agent", "4567 unknown", "99999 standalone", "none"])
def test_invalid_controller_metadata_does_not_offer_a_reinstall(control):
    link = NS(client=None, run=lambda *a, **kw: f"os=Linux\ncontrol={control}")
    with pytest.raises(ConsoleError):
        deploy.connect(link)


def test_fresh_ubuntu_optional_kernel_module_and_kvm_are_not_reported_as_installed():
    environment = ["os=Linux", "arch=x86_64", "admin=1", "apt=1", "python3=1", "kvmDevice=1", "kvmGroup=1",
                   "binderPackage=linux-modules-extra-6.8.0-155-generic"]
    changes = []

    def handle(cmd, **kw):
        if cmd == deploy.PROBE:
            return "\n".join(environment)
        changes.append(cmd)
        environment.extend(["docker=1", "dockerGroup=1", "binder=1", "mounted=1"])

    link = NS(run=handle)
    info = deploy.inspect(link)
    assert info["canKvm"] and info["canRedroid"] and not info["kvm"] and not info["binder"]
    deploy._system(link, info, False, False, lambda _: None)
    assert not changes
    deploy._system(link, info, True, True, lambda _: None)
    assert len(changes) == 1
    assert "linux-modules-extra-6.8.0-155-generic docker.io" in changes[0]
    assert "libnss3" in changes[0] and "modprobe binder_linux" in changes[0]
    assert "usermod" not in changes[0] and "chmod 666" not in changes[0]


@pytest.mark.parametrize("admin,package", [(False, "linux-modules-extra-6.8.0-155-generic"), (True, "linux-modules-extra-6;echo")])
def test_unprivileged_or_invalid_optional_package_does_not_offer_binder(admin, package):
    raw = f"os=Linux\napt=1\nkvmDevice=1\nadmin={int(admin)}\nbinderPackage={package}"
    info = deploy.inspect(NS(run=lambda *a, **kw: raw))
    assert not info["canKvm"] and not info["canRedroid"]


def test_linux_prepared_sdk_discovery_checks_full_install(tmp_path, monkeypatch):
    sdk = tmp_path / "runtime/linux-sdk"
    src = NS(home=tmp_path, choices={})
    for name in ("emulator/emulator", "platform-tools/adb", emulators.IMAGE + "/system.img"):
        file = sdk / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("data")
        file.chmod(0o755)
    assert emulators.native_sdk(src) == sdk.resolve()
    newer = tmp_path / "installed"
    sdk.rename(newer)
    monkeypatch.setenv("ANDROID_SDK_ROOT", str(newer))
    assert emulators.native_sdk(src) == newer.resolve()
    (newer / "platform-tools/adb").unlink()
    assert emulators.native_sdk(src) != newer.resolve()


def test_kernel_config_overlay_is_read_only_checked_and_refreshes_only_on_start(tmp_path, monkeypatch):
    import gzip
    import hashlib
    import tarfile
    import alas_headless.linux_kernel_config as cfg

    # Synthetic data only, no project libraries or application files in this fixture.
    fake = b"fixture\x00/proc/config.gz\x00unchanged"
    converted = fake.replace(b"/proc/config.gz", b"/system/kcfg.gz")
    hashes = hashlib.sha256(fake).hexdigest(), hashlib.sha256(converted).hexdigest()
    monkeypatch.setattr(cfg, "LIBRARIES", {name: hashes for name in cfg.LIBRARIES})
    layer = io.BytesIO()
    with tarfile.open(fileobj=layer, mode="w") as stream:
        for name in cfg.LIBRARIES:
            entry = tarfile.TarInfo("./system/lib64/" + name)
            entry.size = len(fake)
            stream.addfile(entry, io.BytesIO(fake))
    file = tmp_path / "oci.tar"
    with tarfile.open(file, "w") as image:
        entry = tarfile.TarInfo(cfg.SYSTEM_LAYER)
        entry.size = layer.tell()
        layer.seek(0)
        image.addfile(entry, layer)
    data = tmp_path / "android-data"
    source = tmp_path / "config-kernel"
    source.write_bytes(b"CONFIG_VMAP_STACK=y\n")
    monkeypatch.setattr(cfg, "kernel_source", lambda: None)
    digest = next(iter(cfg.IMAGES))
    assert cfg.prepare(data, digest, file) is None
    monkeypatch.setattr(cfg, "kernel_source", lambda: source)
    with pytest.raises(ConsoleError):
        cfg.prepare(data, "unknown", file)
    root = cfg.prepare(data, digest, file)
    assert not data.exists()
    assert gzip.decompress((root / "kernel.gz").read_bytes()) == source.read_bytes()
    mounts = [{"Destination": destination, "Source": str(root / name), "RW": False, "Type": "bind"}
              for name, destination in cfg.MOUNTS.items()]
    info = {"Mounts": mounts, "Config": {"Labels": {cfg.LABEL: cfg.MODE}}, "State": {"Running": True}}
    cfg.verify(info, data, digest)
    source.write_bytes(b"CONFIG_VMAP_STACK=n\n")
    with pytest.raises(ConsoleError):
        cfg.verify(info, data, digest)
    info["State"]["Running"] = False
    cfg.verify(info, data, digest, starting=True)
    assert gzip.decompress((root / "kernel.gz").read_bytes()) == source.read_bytes()
    mounts[0]["RW"] = True
    with pytest.raises(ConsoleError):
        cfg.verify(info, data, digest)
    mounts[0]["RW"] = False
    (root / "libvintf.so").write_bytes(fake)
    with pytest.raises(ConsoleError):
        cfg.verify(info, data, digest)


def test_linux_en_download_uses_native_curl_and_cached_file_without_a_tool(tmp_path, monkeypatch):
    from alas_headless.instances import en_download
    from pathlib import Path
    monkeypatch.setattr(en_download, "os", NS(name="posix"))
    monkeypatch.setattr(en_download.shutil, "which", lambda command: "/usr/bin/curl" if command == "curl" else None)
    assert en_download._curl() == Path("/usr/bin/curl")
    monkeypatch.setattr(en_download.shutil, "which", lambda _: None)
    with pytest.raises(ConsoleError, match="运行主机缺少 curl"):
        en_download._curl()
    existing = tmp_path / "en-9.4.3.xapk"
    existing.write_bytes(b"fixture")
    verified = []
    monkeypatch.setattr(en_download, "verify", verified.append)
    assert en_download.download(tmp_path, lambda _: None) == existing
    assert verified == [existing]


def test_ubuntu_deployment_can_prepare_curl_for_first_en_download():
    changes = []
    link = NS(run=lambda cmd, **kwargs: changes.append(cmd))
    info = dict(python3=True, apt=True, admin=True, curl=False)
    deploy._system(link, info, False, False, lambda _: None, download_en=True)
    assert len(changes) == 1 and "packages=curl;" in changes[0]


def test_login_window_is_scoped_to_android_pid_namespace():
    from alas_headless.remote.window import IDENTITY_VERSION, boot_hash, verify_window_target

    kernel = "fafc6fc3-0758-454e-9699-77a4eaea47c8"

    def android(output):
        return NS(_adb=lambda *a, **kw: NS(succeeded=True, stdout=output))

    first = android(kernel + "\r\npid:[4026532241]\r\n")
    second = android(kernel + "\npid:[4026532598]\n")
    info = dict(identityVersion=IDENTITY_VERSION, boot=boot_hash(first))
    verify_window_target(info, android(kernel + "\npid:[4026532241]"))
    with pytest.raises(ConsoleError, match="设备身份"):
        verify_window_target(info, second)
    with pytest.raises(ConsoleError, match="更新"):
        verify_window_target({"boot": info["boot"]}, first)
    for invalid in (kernel, kernel + "\npid:[0]", kernel + "\npid:[7]\nextra", "-"*36 + "\npid:[7]"):
        with pytest.raises(ConsoleError, match="命名空间"):
            boot_hash(android(invalid))


@pytest.mark.parametrize("label", ["redroid-wsl", "redroid-linux"])
def test_adopt_existing_linux_project_from_local_docker_without_an_archive(monkeypatch, tmp_path, label):
    from alas_headless.instances import device, library, sources

    name = "imported"
    digest = library.EN_IMAGE
    container = "alas-redroid-linux-" + name
    port = 5846
    volume = {"Source": "/home/user/disks/imported-data", "Type": "bind", "Destination": "/data", "RW": True}
    bindings = {"5555/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(port)}]}
    get = {"label": label, "image": digest}

    def inspect(_, *args, **kw):
        if args[0] == "uname":
            return "x86_64"
        if "ps" in args:
            return container
        if "inspect" in args:
            if "{{json .Mounts}}" in args:
                return json.dumps([volume])
            return f'/{container} exited {json.dumps(bindings)}\t{get["image"]}\t{get["label"]}'
        return ""

    monkeypatch.setattr(host, "linux", inspect)
    monkeypatch.setattr(host, "NATIVE", True)
    monkeypatch.setattr(host, "PROJECT_PREFIX", "alas-redroid-linux-")
    monkeypatch.setattr(host, "port_free", lambda _: True)
    validated = []
    monkeypatch.setattr(device, "backend_for", lambda cfg: NS(existing_project=lambda: validated.append(cfg)))
    source = sources.Sources(tmp_path, {}, adb=tmp_path / "adb")

    def attach():
        return host.project_config(source, "Linux", name, port, True, create=False)

    project = attach()
    assert project["project_artifact_directory"] is None and validated == [project]
    assert project["container_id"] == container and project["image_manifest_digest"] == digest
    assert project["userdata_path"] == volume["Source"]
    assert project["unity_command_line"] == "-force-gfx-st"
    with pytest.raises(ConsoleError, match="已变化"):
        host.project_config(source, "Linux", name, port + 1, True, create=False)
    with pytest.raises(ConsoleError, match="镜像"):
        host.project_config(source, "Linux", "other", port + 1, True, create=True)
    volume["RW"] = False
    with pytest.raises(ConsoleError, match="数据卷"):
        attach()
    volume["RW"] = True
    for claimed, image in (("unrelated", digest), (label, "redroid:latest")):
        get.update(label=claimed, image=image)
        with pytest.raises(ConsoleError, match="镜像"):
            attach()
    assert len(validated) == 1


@pytest.mark.parametrize(("credential", "status", "state", "reason"), [
    ("", 200, {"running": False}, "原入口"),
    ("managed", 503, {"running": False}, "调度"),
    ("managed", 200, {}, "调度"),
    ("managed", 200, {"running": True, "machines": []}, "调度"),
    ("managed", 200, {"running": False, "machines": None}, "调度"),
    ("managed", 200, {"running": False, "machines": [], "job": {"busy": True}}, "设备操作"),
    ("managed", 200, {"running": False, "machines": [{"login": True}]}, "临时登录"),
])
def test_controller_updates_only_an_idle_managed_service(standalone, credential, status, state, reason):
    reg = Registry(standalone)
    key = "e" * 16
    reg.entries[key] = {}
    reg.links[key] = NS(ready=True, secret=credential, request=lambda path: (status, state))
    with pytest.raises(ConsoleError, match=reason):
        reg._perform(Operation(action="update", id=key))


def test_managed_update_excludes_only_new_writes_to_selected_host(standalone):
    c = signed(standalone)
    reg = c.app.state.hosts
    first, second = "1" * 16, "2" * 16
    forwarded = []

    def relay(path, session, payload, **kwargs):
        forwarded.append(json.loads(payload)["action"] if payload else path)
        return 200, {}

    for key in (first, second):
        reg.links[key] = NS(ready=True, secret="", request=relay, spec={"name": key})
    reg.job = {"target": first, "busy": True, "action": "update"}
    root = "/api/remote/" + first + "/"
    assert c.get(root + "setup").status_code == 200
    assert c.post(root + "action/0", json={"action": "start"}).status_code == 409
    assert c.post(root + "setup", json={"action": "manage"}).status_code == 409
    assert c.post(root + "setup", json={"action": "cancelLogin"}).status_code == 200
    assert c.post(root + "action/0", json={"action": "stop"}).status_code == 200
    assert c.post("/api/remote/" + second + "/action/0", json={"action": "save"}).status_code == 200
    reg.job["busy"] = False
    assert c.post(root + "action/0", json={"action": "save"}).status_code == 200
    assert forwarded == ["setup", "cancelLogin", "stop", "save", "save"]


def test_agent_checks_for_racing_actions_before_shutdown(standalone, monkeypatch):
    w = standalone
    w.job = {"busy": True}
    assert not w.begin_update()
    w.job = None
    w.login_windows["device"] = object()
    assert not w.begin_update()
    w.login_windows.clear()
    w.library.items["test"] = {"login": True}
    assert not w.begin_update()
    w.library.items.clear()
    w.active = "test"
    view = NS(bundle=True, report=NS(state="running"))
    monkeypatch.setattr(w.hub, "at", lambda _: NS(instance=NS(snapshot=lambda: view)))
    assert not w.begin_update()
    assert not w.updating
    view.report.state = "idle"
    assert w.begin_update()
    with pytest.raises(ConsoleError, match="正在更新"):
        w.submit(NS(action="template"))
    with pytest.raises(ConsoleError, match="正在更新"):
        w.execute(0, "r", "start", {})


def test_desktop_pipe_checks_host_jobs_and_closes_admission(standalone, capsys):
    from io import StringIO
    from alas_headless.webui.__main__ import _desktop_commands

    hosts = standalone.remote_hosts = Registry(standalone)
    hosts.job = {"busy": True}
    server = NS(should_exit=False)
    _desktop_commands(server, standalone, StringIO("stop\n"))
    assert "ALAS_DESKTOP_BUSY" in capsys.readouterr().out
    assert not server.should_exit and not standalone.updating
    hosts.job = {"busy": False}
    _desktop_commands(server, standalone, StringIO("stop\n"))
    assert server.should_exit and standalone.updating
    with pytest.raises(ConsoleError, match="正在退出"):
        hosts.submit(NS(action="update"))


def test_busy_service_consumes_the_update_marker_once(monkeypatch):
    from alas_headless.webui import __main__ as web

    # First signal arrives while busy. Becoming idle alone must never stop the service.
    changes = iter([1, 2, 2, 2, 3])
    attempts = []
    monkeypatch.setattr(web, "_changed", lambda _: next(changes))
    service = NS(should_exit=False)

    def signal():
        attempts.append(1)
        return len(attempts) > 1

    web._watch_exit(service, None, NS(wait=lambda _: False), NS(begin_update=signal))
    assert service.should_exit and len(attempts) == 2
    assert list(changes) == []


@pytest.mark.parametrize("recovered", [True, False])
def test_failed_update_checks_the_restored_service_before_reporting_ready(standalone, monkeypatch, recovered):
    reg = Registry(standalone)
    key = "e" * 16
    reg.entries[key] = {}
    reg.job = {"busy": True, "action": "update", "target": key}

    def attach():
        link.ready = False
        if not recovered:
            raise OSError("not listening")
        link.ready = True

    def failed(link, info, sources, operation, progress):
        assert not operation.observer and operation.action == "update"
        raise ConsoleError("启动异常")

    link = NS(ready=True, secret="managed", request=lambda path: (200, {"running": False, "machines": []}),
              attach=attach)
    reg.links[key] = link
    monkeypatch.setattr(deploy, "inspect", lambda _: {"managed": True})
    monkeypatch.setattr(deploy, "deploy", failed)
    with pytest.raises(ConsoleError, match="启动异常"):
        reg._perform(Operation(action="update", id=key))
    assert link.ready is recovered


@pytest.fixture
def linux_stage(tmp_path, monkeypatch):
    import runpy

    if os.name == "nt":
        # Only directory validation runs here. Linux advisory locking is exercised on Linux.
        monkeypatch.setitem(sys.modules, "fcntl", NS())
    stage = runpy.run_path(str(deploy.ROOT / "python/alas_headless/remote/stage.py"))
    monkeypatch.chdir(tmp_path)
    return stage


def test_release_id_uses_uncompressed_members_not_desktop_zip_metadata(linux_stage):
    from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

    def release(compression, entries):
        with ZipFile("app.zip", "w", compression=compression) as package:
            for name, contents in entries:
                package.writestr(name, contents)
        return linux_stage["release_id"]()

    files = [("Z.py", b"first"), ("a.py", b"second")]
    expected = release(ZIP_DEFLATED, files)
    assert release(ZIP_STORED, files[::-1]) == expected
    assert release(ZIP_DEFLATED, [files[0], ("a.py", b"changed")]) != expected
    assert release(ZIP_DEFLATED, [files[0], ("A.py", b"second")]) != expected


def test_reusing_a_cached_linux_release_rechecks_all_files(tmp_path, linux_stage):
    from zipfile import ZipFile

    stage = linux_stage
    with ZipFile("app.zip", "w") as package:
        package.writestr("scripts/python/linux_host.py", b"original")
    target = tmp_path.resolve() / "release"
    stage["unpack"]("app.zip", target)
    stage["check_release"](target)
    (target / "scripts/python/linux_host.py").write_bytes(b"modified")
    with pytest.raises(RuntimeError, match="上传版本不一致"):
        stage["check_release"](target)
