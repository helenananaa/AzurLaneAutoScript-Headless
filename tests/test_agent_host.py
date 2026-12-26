"""Core lifecycle and ALAS ownership guards, using local fixtures."""

import json
from dataclasses import replace

import pytest
from autoscript_core import AgentError, Journal, LocalAgent
from autoscript_core.agent.demo import example
from autoscript_core.agent.model import Policy, Profile
from alas_headless.core_driver import AlasDriver
from alas_headless.core_instance import CoreInstance
from alas_headless.console.files import ConsoleError
from alas_headless.console.hub import ConsoleHub
from alas_headless.runtime_backend_redroid_wsl import WslRedroidBackend

from tests.test_agent_alas import complete
from tests.test_operator_console import instance as instance  # noqa: PLC0414
from tests.test_operator_console import read, windows


def test_queue_shared_revision_and_redaction(tmp_path):
    with example(tmp_path).open() as node:
        node.tick()
        node.tick()
        hub = ConsoleHub([CoreInstance(node, "B", demo=True)], demo=True)
        packet = hub.read(0)
        assert "nodes" not in packet and "queue" not in packet["view"]
        assert packet["view"]["hosted"]
        first = packet["view"]
        text = json.dumps(packet)
        assert "first" not in text and node.records["A"].token not in text
        assert not first["can_edit"] and first["can_stop"]
        hub.at(0).execute(first["revision"], "stop", [])
        with pytest.raises(ConsoleError):
            hub.at(0).execute(first["revision"], "stop", [])
        assert node.records["B"].phase == "paused"
        second = hub.read(0)["view"]
        assert second["can_edit"] and second["can_start"]
        hub.at(0).execute(second["revision"], "start", [])
        assert node.records["B"].phase == "queued" and node.used == 1
        node.clock.now += 22
        node.tick()
        assert node.records["A"].phase == "draining" and node.used == 1


@windows
def test_paused_profile_reuses_edit_guard_without_starting(instance, tmp_path):
    complete(instance)
    driver = AlasDriver("A", instance.directory)
    node = LocalAgent(Journal(tmp_path, "host"), Policy(), [(Profile("A", "alas", "first"), driver)])
    with node.open():
        hub = ConsoleHub([CoreInstance(node, "A")])
        view = hub.read(0)["view"]
        assert view["can_edit"] and view["report"]["state"] == "idle"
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
