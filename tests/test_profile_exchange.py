"""Two independent profile libraries connected through the same APIs as the desktop."""
import json
import shutil
import time
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from alas_headless.console.files import ConsoleError
from alas_headless.instances.workspace import Workspace
from alas_headless.remote.profile_exchange import Exchange, exchange
from tests.test_desktop_instances import active, template
from tests.test_standalone_instances import instance as instance, standalone as standalone, signed, state, write

HOST = "c" * 16


@pytest.fixture
def pair(standalone, tmp_path):
    second = tmp_path / "remote"
    shutil.copytree(standalone.home, second)
    remote = Workspace(second)
    desktop, node = signed(standalone), signed(remote)
    hosts = desktop.app.state.hosts
    calls = []

    def request(path, session=None, body=None, **kwargs):
        if body is None:
            response = node.get("/api/" + path)
        else:
            calls.append(json.loads(body))
            response = node.post("/api/" + path, content=body,
                                 headers={"content-type": "application/json", "x-alas-session": session})
        return response.status_code, response.json()

    hosts.entries[HOST] = {"name": "Linux"}
    hosts.links[HOST] = NS(request=request, ready=True, client=None, spec={"name": "Linux"})
    template(desktop, "ALAS")
    template(desktop, "AAA")
    template(node, "111")
    return NS(local=standalone, remote=remote, desktop=desktop, node=node, calls=calls, hosts=hosts)


def assignment(pair, reverse=False, copy=None):
    a, b = (pair.node, pair.desktop) if reverse else (pair.desktop, pair.node)
    source, target = state(a), state(b)
    plan = dict(source=HOST if reverse else "", profile=source["active"], revision=source["revision"],
                destinationRevision=target["revision"], version=source["profileVersion"])
    if copy:
        plan["copyName"] = copy
    else:
        plan["binding"] = dict(action="bind", revision=target["revision"], serial="127.0.0.1:59334",
                               server="cn_android-1", client="cn", autoStart=False, cleanup=False)
    return dict(action="routeProfile", assignment=plan, **({} if reverse else {"id": HOST}))


def perform(pair, command, success=True):
    receipt = pair.desktop.post("/api/hosts", json=command)
    assert receipt.status_code == 200, receipt.text
    end = time.monotonic() + 12
    while time.monotonic() < end:
        job = pair.desktop.get("/api/hosts").json()["job"]
        if not job["busy"]:
            assert job["id"] == receipt.json()["id"] and job["success"] is success, job
            return job
        time.sleep(.01)
    pytest.fail("profile job timed out")


def test_assign_round_trip_preserves_native_changes_without_moving_secrets(pair):
    original, config = active(pair.local)
    config["Hard"]["Scheduler"].update(Enable=True, NextRun="2035-11-12 10:20:30")
    config["Alas"]["Error"]["OnePushConfig"] = "private-notification-value"
    write(original.config_path, config)
    before = original.config_path.read_bytes()
    key = pair.local.active
    perform(pair, assignment(pair))
    assert pair.remote.active == key and key not in pair.local.entries
    assert sorted(v[0] for v in pair.remote.entries.values()) == ["111", "AAA"]
    assert "private-notification-value" not in json.dumps(pair.calls)
    assert original.config_path.read_bytes() == before
    bundle, target = active(pair.remote)
    assert target["Hard"]["Scheduler"] == config["Hard"]["Scheduler"]
    assert bundle.serial == "127.0.0.1:59334" and target["Alas"]["Emulator"]["ServerName"] == "cn_android-1"
    assert "private-notification-value" not in str(target)
    assert Workspace(pair.remote.home).active == key and key not in Workspace(pair.local.home).entries
    target["Hard"]["Scheduler"]["NextRun"] = "2036-11-12 10:20:30"
    write(bundle.config_path, target)
    perform(pair, assignment(pair, reverse=True))
    assert pair.local.active == key and key not in pair.remote.entries
    assert active(pair.local)[1]["Hard"]["Scheduler"]["NextRun"] == "2036-11-12 10:20:30"
    assert original.config_path.read_bytes() == before


def test_cross_host_copy_never_rebinds_the_original(pair):
    old = pair.local.active
    perform(pair, assignment(pair, copy="副本"))
    assert old == pair.local.active and old != pair.remote.active
    assert pair.remote.entries[pair.remote.active][0] == "副本"
    assert active(pair.remote)[0].backend == "unbound"


@pytest.mark.parametrize("case", ["stale", "busy", "name", "device", "offline"])
def test_rejected_assignment_keeps_both_original_profiles(pair, case):
    command = assignment(pair)
    if case == "stale":
        bundle, config = active(pair.local)
        config["Hard"]["Scheduler"]["Enable"] = True
        write(bundle.config_path, config)
    elif case == "busy":
        pair.remote.job = {"busy": True}
    elif case == "name":
        template(pair.node, "AAA")
        command = assignment(pair)
    elif case == "device":
        command["assignment"]["binding"].update(device="d"*16, serial="")
    else:
        pair.hosts.links[HOST].ready = False
    before = [(w.active, w.entries.copy()) for w in (pair.local, pair.remote)]
    perform(pair, command, False)
    assert not pair.local.handing_off()
    assert before == [(w.active, w.entries) for w in (pair.local, pair.remote)]


def test_snapshot_requires_session_and_freezes_only_the_source_during_transfer(pair):
    arg = assignment(pair)["assignment"]
    cmd = Exchange(action="snapshot", **{k: arg[k] for k in ("profile", "version", "revision")})
    assert pair.desktop.post("/api/profile-exchange", json=cmd.model_dump(),
                             headers={"X-ALAS-Session": "wrong"}).status_code == 403
    snap = exchange(pair.local, cmd)
    assert not pair.remote.handing_off() and not pair.local.begin_update()
    with pytest.raises(ConsoleError, match="切换"):
        pair.local.execute(0, "", "start", [])
    with pytest.raises(ConsoleError, match="切换"):
        pair.local.submit(NS(action="switch"))
    exchange(pair.local, Exchange(action="release", ticket=snap["ticket"], profile=cmd.profile, revision=cmd.revision))
    assert not pair.local.handing_off()


def test_desktop_persists_only_tab_names_in_index_and_drops_forgotten_hosts(pair):
    from alas_headless.remote.registry import Registry, Target, Operation

    key = HOST
    pair.hosts.persist({key: Target(kind="wsl", address="Ubuntu", name="Linux").model_dump()})
    assert pair.desktop.get(f"/api/remote/{key}/setup").status_code == 200
    labels = [{"id": pair.remote.active, "name": "111"}]
    assert json.loads(pair.hosts.index_path.read_text("utf8")) == {key: labels}
    restarted = Registry(pair.local)
    row = restarted.state()["hosts"][0]
    assert not row["ready"] and row["profiles"] == labels
    # A late setup response cannot overwrite the catalog after disconnection.
    restarted.remember(key, pair.hosts.links[key], [])
    assert restarted.state()["hosts"][0]["profiles"] == labels
    restarted._perform(Operation(action="forget", id=key))
    assert json.loads(restarted.index_path.read_text("utf8")) == {}
    assert pair.remote.active and active(pair.remote)[0].config_path.is_file()


def test_offline_cache_uses_peer_menu_without_activation_or_secrets(pair):
    owner = pair.remote.active
    template(pair.node, "second")
    other = pair.remote.active
    bundle, config = active(pair.remote)
    config["Alas"]["Error"]["OnePushConfig"] = "private-token"
    config["Hard"]["Scheduler"]["Enable"] = True
    write(bundle.config_path, config)
    before = bundle.config_path.read_bytes()
    reply = pair.desktop.get(f"/api/remote/{HOST}/bootstrap")
    assert reply.status_code == 200
    assert pair.remote.active == other and not pair.remote.handing_off()
    assert all(cmd["action"] == "describe" for cmd in pair.calls)
    pair.hosts.links.clear()
    first = pair.desktop.get(f"/api/offline/{HOST}/{owner}").json()
    assert first["packet"]["view"]["name"] == "111"
    cached = pair.desktop.get(f"/api/offline/{HOST}/{other}")
    assert cached.status_code == 200
    assert "private-token" not in cached.text and reply.json()["session"] not in cached.text
    view = cached.json()["packet"]["view"]
    assert view["name"] == "second" and view["report"]["state"] == "unknown"
    assert not view["can_start"] and not view["can_stop"] and not view["can_edit"]
    assert next(t for t in view["tasks"] if t["name"] == "Hard")["enabled"]
    assert view["revision"] == cached.json()["settings"]["revision"]
    assert bundle.config_path.read_bytes() == before
    assert pair.desktop.get(f"/api/offline/{HOST}/{pair.local.active}").status_code == 409
    assert pair.desktop.post(f"/api/offline/{HOST}/{other}", json={"action":"start"}).status_code == 405


def test_offline_refresh_from_older_peer_checks_active_profile_and_revision(pair):
    link = pair.hosts.links[HOST]
    info = pair.node.get("/api/bootstrap").json()
    info.pop("offlineTemplate")
    pair.hosts.remember(HOST, link, info["profiles"])
    pair.hosts.refresh_templates(HOST, link, info, True)
    path = f"/api/offline/{HOST}/{pair.remote.active}"
    saved = pair.desktop.get(path).json()
    assert saved["settings"]["panels"]
    assert not pair.calls
    pair.hosts.links.clear()
    pair.hosts.refresh_templates(HOST, link, info, True)
    assert pair.desktop.get(path).json()["settings"] == saved["settings"]
    pair.hosts.index[HOST] = []
    assert pair.desktop.get(path).status_code == 409


def test_newer_fields_survive_a_return_trip_via_an_older_host(pair, monkeypatch):
    from dataclasses import replace
    from tests.test_standalone_instances import read

    newer = pair.remote.home / "runtime/alas"
    installed = pair.remote._discover()
    monkeypatch.setattr(pair.remote, "_discover", lambda: replace(installed, root=newer))
    schema_file = newer / "config/template.json"
    schema = read(schema_file)
    schema["IslandGeneral"] = {"Island": {"Mode": "default"}}
    schema["Hard"]["NewGroup"] = {"Policy": 0}
    write(schema_file, schema)

    old, data = active(pair.remote)
    data["IslandGeneral"] = {"Island": {"Mode": "custom"}}
    data["Hard"]["NewGroup"] = {"Policy": 12}
    data["Hard"]["Scheduler"]["Enable"] = True
    write(old.config_path, data)
    perform(pair, assignment(pair, reverse=True))
    legacy, config = active(pair.local)
    assert "IslandGeneral" not in config and "NewGroup" not in config["Hard"]
    assert config["Hard"]["Scheduler"]["Enable"]
    extra = read(legacy.directory / "other-version.json")
    assert extra["IslandGeneral"]["Island"]["Mode"] == "custom"
    assert extra["Hard"]["NewGroup"]["Policy"] == 12
    assert "OnePushConfig" not in str(extra)
    config["Hard"]["Scheduler"]["Enable"] = False
    write(legacy.config_path, config)

    perform(pair, assignment(pair))
    current, result = active(pair.remote)
    assert result["IslandGeneral"]["Island"]["Mode"] == "custom"
    assert result["Hard"]["NewGroup"]["Policy"] == 12
    assert not result["Hard"]["Scheduler"]["Enable"]
    assert not (current.directory / "other-version.json").exists()


def test_switch_view_is_scoped_to_a_valid_tab_and_session(pair):
    c = pair.desktop
    key, (name, _) = next(iter(pair.local.entries.items()))
    body = dict(id=key, name=name, action="switch", settings=True, revision=state(c)["revision"])
    path = "/api/profile-view"
    before = pair.local.active
    assert c.post(path, json=body, headers={"X-ALAS-Session": "bad"}).status_code == 403
    assert c.post(path, json={**body, "action": "deleteProfile"}).status_code == 422
    assert c.post(path, json={**body, "name": "wrong"}).status_code == 409
    assert c.post(path, json={**body, "revision": "old"}).status_code == 409
    assert pair.local.active == before
    reply = c.post(path, json=body)
    assert reply.status_code == 200
    view = reply.json()
    assert view["setup"]["active"] == view["bootstrap"]["active"] == key
    assert view["packet"]["view"]["name"] == name
    revision = view["packet"]["view"]["revision"]
    assert view["settings"]["revision"] == revision
    assert c.get("/api/settings/0", params={"revision": revision}).json() == view["settings"]
    assert "private-token" not in reply.text
    assert c.post(path, json={**body, "settings": False}).json()["settings"] is None


def test_switch_cache_never_reuses_another_profiles_fields_or_write_token(pair):
    c = pair.desktop

    def select(key):
        response = c.post("/api/profile-view", json={
            "action": "switch", "id": key, "name": pair.local.entries[key][0],
            "settings": True, "revision": state(c)["revision"]})
        assert response.status_code == 200
        return response.json()["settings"]

    first, second = pair.local.entries
    before = select(first)
    old_bundle, original = active(pair.local)
    select(second)
    after = select(first)
    assert after["revision"] != before["revision"]
    assert after["panels"] == before["panels"]
    payload = dict(action="save", revision=before["revision"], confirmed=True,
                   changes=[{"path": "Hard.Scheduler.Enable", "value": True}])
    assert c.post("/api/action/0", json=payload).status_code == 409
    select(second)
    original["Hard"]["Scheduler"]["Enable"] = True
    write(old_bundle.config_path, original)
    changed = select(first)
    assert changed["panels"] != before["panels"]
    assert changed["panels"] == c.get("/api/settings/0", params={"revision": changed["revision"]}).json()["panels"]


def test_gateway_only_allows_profile_switch_as_authenticated_post(pair):
    c = pair.desktop
    url = "/api/remote/" + HOST + "/profile-view"
    assert c.get(url).status_code == 409
    boot = c.get("/api/remote/" + HOST + "/bootstrap").json()
    request = {"action": "switch", "settings": True, "name": "111",
               "id": boot["active"], "revision": boot["revision"]}
    assert c.post(url, json=request).status_code == 403
    response = c.post(url, json=request, headers={"X-ALAS-Session": boot["session"]})
    assert response.status_code == 200
    assert response.json()["setup"]["remoteName"] == "Linux"
    assert response.json()["packet"]["view"]["name"] == "111"
    assert pair.local.active != boot["active"]
