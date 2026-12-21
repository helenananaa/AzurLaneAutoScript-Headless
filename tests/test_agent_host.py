"""Host composition, persisted state, read-only CLI, queue UI and plugin boundary."""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from alas_headless.agent.__main__ import main
from alas_headless.agent.alas import AlasDriver
from alas_headless.agent.config import SCHEMA, load_node, preflight
from alas_headless.agent.demo import Clock, ExampleGame, example
from alas_headless.agent.model import AgentError, Policy, Profile
from alas_headless.agent.node import LocalAgent
from alas_headless.agent.state import Journal
from alas_headless.console.agent import AgentEndpoint, host
from alas_headless.console.files import ConsoleError
from alas_headless.console.hub import ConsoleHub
from alas_headless.runtime_backend_redroid_wsl import WslRedroidBackend

from tests.test_agent_alas import complete
from tests.test_agent_alas import fake_driver as fake_driver  # noqa: PLC0414
from tests.test_operator_console import instance as instance  # noqa: PLC0414
from tests.test_operator_console import read, windows, write
from tests.test_operator_console import stub_service as stub_service  # noqa: PLC0414


def spec(directory, enabled=False):
    return {
        "schema": SCHEMA,
        "node": "desktop",
        "policy": {"slots": 1},
        "profiles": [
            {
                "id": "one",
                "game": "alas",
                "account": "private-key",
                "mode": "queued",
                "enabled": enabled,
                "options": {"bundle": str(directory)},
            }
        ],
    }


@windows
def test_default_preflight_writes_nothing(fake_driver, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    node_path = write(tmp_path / "node.json", spec(fake_driver.bundle.directory, enabled=True))
    before = {f: f.stat().st_mtime_ns for f in tmp_path.rglob("*") if f.is_file()}
    assert main(["--node", str(node_path), "--repo", str(fake_driver.instance.repo)]) == 0
    text = capsys.readouterr().out
    assert json.loads(text)["profiles"][0]["ready"]
    assert not json.loads(text)["executes_game"]
    assert all(s not in text for s in ("private-key", "sensitive", "127.0.0.1", "manifest", "userdata"))
    assert main(["--node", str(node_path), "--status"]) == 0
    assert json.loads(capsys.readouterr().out)["profiles"] == []
    assert before == {f: f.stat().st_mtime_ns for f in tmp_path.rglob("*") if f.is_file()}


def test_unregistered_driver_rejected_and_second_game_uses_same_agent(tmp_path):
    config = spec(tmp_path)
    config["profiles"][0].update(game="other", options={"world": "east"})
    path = write(tmp_path / "node.json", config)
    with pytest.raises(AgentError, match="注册"):
        load_node(path)
    clock = Clock()

    def factory(profile, options, repo):
        return ExampleGame(options["world"], clock)

    n = load_node(path, directory=tmp_path / "state", registry={"other": factory})
    n.clock = clock
    assert preflight(n)["profiles"][0]["ready"]
    with n.open():
        n.tick()
        assert n.used == 0
        n.wake("one")
        n.tick()
        assert n.used == 1
    with n.open():
        assert n.records["one"].reason == "pause"  # autostart was not authorized
        clock.now += 30
        n.tick()
        assert n.used == 0 and n.records["one"].phase == "paused"


@pytest.mark.parametrize("field,wrong", [("slots", 0), ("prewarm", 300), ("command", "external")])
def test_invalid_policy_rejected_before_any_claim(tmp_path, field, wrong):
    data = spec(tmp_path)
    data["policy"][field] = wrong
    path = write(tmp_path / "node.json", data)
    with pytest.raises(AgentError):
        load_node(path, directory=tmp_path / "new")
    assert not (tmp_path / "new").exists()


def test_cli_accelerated_demo_is_separate_from_run(capsys):
    assert main(["--demo", "--seconds", "210", "--json"]) == 0
    frames = [json.loads(s) for s in capsys.readouterr().out.splitlines()]
    assert [r["used"] for r in frames if r["elapsed"] in {0, 76, 190}] == [1, 0, 1]
    with pytest.raises(SystemExit):
        main(["--demo", "--run"])


def test_queue_shared_revision_and_redaction(tmp_path):
    with example(tmp_path).open() as node:
        node.tick()
        node.tick()
        endpoint = AgentEndpoint(node, demo=True)
        hub = ConsoleHub.from_agents([endpoint], demo=True)
        packet = hub.read(1)
        assert packet["nodes"][0]["used"] == 1
        assert packet["view"]["queue"]["position"] == 1
        first = packet["view"]
        text = json.dumps(packet)
        assert "first" not in text and node.records["A"].token not in text
        assert not first["can_edit"] and first["can_stop"]
        hub.at(1).execute(first["revision"], "stop", [])
        with pytest.raises(ConsoleError):
            hub.at(1).execute(first["revision"], "stop", [])
        assert node.records["B"].phase == "paused"
        second = hub.read(1)["view"]
        assert second["can_edit"] and second["can_start"]
        hub.at(1).execute(second["revision"], "start", [])
        assert node.records["B"].phase == "queued" and node.used == 1
        node.clock.now += 22
        node.tick()
        assert node.records["A"].phase == "draining" and node.used == 1


def test_direct_node_host_needs_opt_in():
    args = SimpleNamespace(node="absent", control=False, queue_demo=False)
    with pytest.raises(SystemExit), host(argparse.ArgumentParser(), args):
        pytest.fail("no implicit activation")


@windows
def test_paused_profile_reuses_edit_guard_without_starting(instance, tmp_path):
    complete(instance)
    driver = AlasDriver("A", instance.directory)
    node = LocalAgent(Journal(tmp_path, "host"), Policy(), [(Profile("A", "alas", "first"), driver)])
    with node.open():
        hub = ConsoleHub.from_agents([AgentEndpoint(node)])
        view = hub.read(0)["view"]
        assert view["can_edit"] and view["report"]["state"] == "paused"
        hub.at(0).execute(
            view["revision"],
            "save",
            [{"path": "Hard.Scheduler.Enable", "value": False}],
        )
        assert not read(driver.bundle.config_path)["Hard"]["Scheduler"]["Enable"]
        assert node.used == 0 and not driver.bundle.session_path.exists()


@windows
def test_orphan_cleanup_proof_read_only_and_operator_required(instance, tmp_path, monkeypatch):
    complete(instance)
    driver = AlasDriver("A", instance.directory)
    node = LocalAgent(Journal(tmp_path, "host"), Policy(), [(Profile("A", "alas", "first"), driver)])
    with node.open():
        original = node.records["A"]
        node.records["A"] = replace(original, phase="blocked", token="a" * 32)
        node._commit()

    def probe(backend):
        assert backend.executor.policy.allow_read_only
        assert not backend.executor.policy.allow_runtime_mutation
        return {
            "initially_running": active,
            "image_manifest_digest": driver.runtime.image_manifest_digest,
        }

    monkeypatch.setattr(WslRedroidBackend, "existing_project", probe)
    with node.open(recovery_only=True):
        active = True
        with pytest.raises(AgentError, match="保留"):
            node.reconcile("A")
        assert node.used == 1
        active = False
        node.reconcile("A")
        assert node.used == 0
        node.tick()
        assert node.records["A"].phase == "failed" and not driver.bundle.session_path.exists()


def test_cutoff_survives_sleep_and_midnight_restart(tmp_path):
    n = example(tmp_path)
    with n.open():
        for d in n.drivers.values():
            d.stop_at = n.clock() + 90
        n.tick()
        n.clock.now += 20
        n.tick()
        n.clock.now += 2
        n.tick()
        assert n.records["A"].phase == "sleeping"
        n.pause("B")
        n.clock.now += 32
        n.tick()
    n.clock.now += 86400
    for d in n.drivers.values():
        d.stop_at = n.clock() + 90
    with n.open():
        n.tick()
        assert n.records["A"].phase == "paused" and len(n.drivers["A"].starts) == 1
