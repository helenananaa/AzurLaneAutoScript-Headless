"""The Web display consumes immutable frames, never a second device read."""
from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

import alas_headless.game_monitor as monitor
from alas_headless.console.receipts import Report, Session, _summary
from alas_headless.console.service import Snapshot

MAP = "campaign-dock-full-map-20261028.json"
DOCK = "awaken-dock-notice-r662.json"
COMMISSION = "tactical-sidebar-clipped-card-r288.json"


def capture(name=MAP):
    data = json.loads((Path(__file__).parent / "fixtures" / name).read_text("utf-8"))
    data = data.get("frame", data)
    data = data.get("projections", data)
    return NS(projections=data, pid=data["snapshot"]["pid"], generation=data["buttons"]["generation"], age_ms=9)


def step(frame):
    frame.generation += 1
    for key in ("snapshot", "buttons", "ui"):
        frame.projections[key]["generation"] = frame.generation
    return frame


def running(tmp_path):
    session = Session(os.getpid(), tmp_path / "operator-1.json", tmp_path / "stop", "p", "serial")
    return Snapshot("Monitor", Report(state="running"), bundle=NS(name="p", serial="serial"), session=session)


@pytest.mark.parametrize(("fixture", "page", "values"), [
    (MAP, "dialog", {"fleet": 1, "oil": 7380, "coins": 43336, "gems": 3505}),
    (DOCK, "dock", {"dock": 984, "dockMax": 1010}),
    ("research-award-after-claim-r143.json", "research",
     {"gems": 3470, "coins": 12307, "oil": 14115, "researchSlots": 4, "researchTime": 3281}),
    ("build-launch-animation-r27.json", "build", {"gems": 3470, "coins": 18325, "oil": 11207}),
    ("activity-archives-home-r158.json", "event", {}),
    (COMMISSION, "commission", {"commissions": 1, "commissionTime": 7605}),
    ("academy-entry-loading-r132.json", "loading", {"oil": 24417, "coins": 62, "gems": 5070}),
    ("opsi-adaptability-info-r61.json", "dialog", {"actionPoints": 94}),
    ("research-return-notice-menu-r537.json", "research_menu", {"gems": 3470, "coins": 10588, "oil": 17467}),
])
def test_retained_labels(fixture, page, values):
    assert monitor.project_frame(capture(fixture)) == (page, values)


@pytest.mark.parametrize(("route", "page"), [
    ("ShipBluePrintUI(Clone)/main", "shipyard"),
    ("MetaCharacterSynUI(Clone)/TaskPanel", "meta_sync"),
    ("ManualsUI(Clone)/pages/RefluxSummaryUI(Clone)/back", "return_summary"),
    ("ManualsUI(Clone)/top/left/back", None),
])
def test_task_pages_require_the_active_specific_surface_and_yield_to_dialogs(route, page):
    frame = capture()
    buttons = frame.projections["buttons"]
    entry = next(b for b in buttons["buttons"] if monitor._visible(b))
    buttons.update(button_count=1, buttons=[dict(entry, path="OverlayCamera/Overlay/UIMain/" + route)])
    assert monitor.project_frame(frame)[0] == page
    buttons["buttons"][0]["active_in_hierarchy"] = False
    assert monitor.project_frame(frame)[0] is None
    buttons["buttons"][0]["active_in_hierarchy"] = True
    buttons["buttons"].append(dict(entry, path="OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/back"))
    buttons["button_count"] += 1
    assert monitor.project_frame(frame)[0] == "dialog"


def test_frozen_session_reads_do_not_trigger_input_or_extra_transport(tmp_path):
    from tests.test_campaign_resource_frame import retained_runtime

    handle, _, clock, adapter = retained_runtime()
    frame = clock.acquire(include_ui=True)
    requests = list(handle.requests)
    calls = []
    session = NS(adapter=adapter, refresh_frame=lambda **kwargs: calls.append(kwargs) or frame)
    cache = monitor.GameMonitor(running(tmp_path).session.output, "p")
    assert monitor.project_frame(frame)[0] == "map"
    cache.bind(session)
    assert session.refresh_frame(include_ui=True) is frame
    assert calls == [{"include_ui": True}] and handle.requests == requests and handle.taps == []
    assert not cache.errors
    doc = json.loads(cache.path.read_text())
    assert doc["page"] == "map"
    assert doc["values"]["oil"]["value"] == 450
    assert doc["values"]["coins"]["value"] == 800


def test_monitor_is_bound_to_run_and_tracks_freshness(tmp_path):
    view = running(tmp_path)
    now = [1000.0]
    cache = monitor.GameMonitor(view.session.output, "p", clock=lambda: now[0])
    frame = capture()
    cache.observe(frame)
    assert not monitor.read_game(view, now=1000)["live"]
    now[0] += 0.2
    cache.observe(step(frame))
    game = monitor.read_game(view, now=1001)
    assert game["live"] and game["values"]["oil"]["current"]
    assert not monitor.read_game(view, now=1011)["live"]
    assert not monitor.read_game(replace(view, report=Report(state="stopped")), now=1001)["live"]
    assert not monitor.read_game(replace(view, report=Report(state="running", stale=True)), now=1001)["live"]
    for key, value in (("config", "other"), ("serial", "elsewhere"), ("pid", 1)):
        assert monitor.read_game(replace(view, session=replace(view.session, **{key: value})), now=1001) is None
    assert monitor.read_game(replace(view, report=Report(state="foreign")), now=1001) is None
    now[0] += 2
    cache.observe(frame)
    assert monitor.read_game(view, now=1003) == game
    frame.projections["ui"]["text_truncated"] = True
    cache.observe(step(frame))
    later = monitor.read_game(view, now=1003)
    assert later["live"] and not later["values"]["oil"]["current"]
    assert later["values"]["oil"]["at"] == game["at"]
    cache.observe(capture(DOCK))
    restarted = monitor.read_game(view, now=1003)
    assert not restarted["live"] and set(restarted["values"]) == {"dock", "dockMax"}
    assert "oil" not in restarted["values"]
    assert all(token not in cache.path.read_text() for token in ("package", "uid", "serial", "texts", "path"))


def test_bad_observations_and_files_never_report_live_or_interfere(tmp_path, monkeypatch):
    view = running(tmp_path)
    cache = monitor.GameMonitor(view.session.output, "p")
    frame = capture()
    frame.age_ms = 2501
    cache.observe(frame)
    assert not cache.path.exists()
    frame.age_ms = 10
    frame.projections["snapshot"]["pid"] += 1
    cache.observe(frame)
    assert not cache.path.exists()
    frame = capture()
    frame.projections["buttons"]["truncated"] = True
    cache.observe(frame)
    assert not cache.path.exists()
    frame = capture()
    frame.projections["ui"]["package"] = "other"
    assert monitor.project_frame(frame) == ("dialog", {})
    frame = capture()
    ui = frame.projections["ui"]
    oil = next(row for row in ui["texts"] if row["path"].endswith("oil/oil_value"))
    ui["texts"].append(dict(oil))
    ui["text_count"] += 1
    assert "oil" not in monitor.project_frame(frame)[1]
    oil["active_in_hierarchy"] = False
    ui["texts"][-1]["text"] = "0"
    assert monitor.project_frame(frame)[1]["oil"] == 0
    cache.path.write_text("{incomplete")
    assert monitor.read_game(view) is None
    session = NS(refresh_frame=lambda: frame)
    cache.bind(session)
    monkeypatch.setattr(monitor.os, "replace", lambda *args: (_ for _ in ()).throw(PermissionError()))
    assert session.refresh_frame() is frame
    assert cache.errors == 1 and not list(tmp_path.glob(".monitor-*"))


def test_sortie_and_combat_transitions_are_counted_once(tmp_path):
    view = running(tmp_path)
    cache = monitor.GameMonitor(view.session.output, "p")
    frame = capture()
    proof = NS(stage_code="12-4", prepared_fleets=(1, 2, 0), sortie_generation=frame.generation)
    adapter = NS(_campaign_context=NS(sortie_proof=proof))
    buttons = frame.projections["buttons"]
    buttons["buttons"] = [{"path": "LevelCamera/Canvas/UIMain/LevelGrid/move",
                           "active_in_hierarchy": True, "active_and_enabled": True}]
    buttons["button_count"] = 1
    cache.observe(frame, adapter)
    buttons["buttons"][0]["path"] = "UICamera/Canvas/CombatUI(Clone)/pause"
    cache.observe(step(frame), adapter)
    cache.observe(step(frame), adapter)
    doc = monitor.read_game(view)
    assert doc["live"] and doc["sorties"] == 1 and doc["combatTransitions"] == 1
    assert doc["page"] == "combat" and doc["stage"] == "12-4" and doc["formation"] == [1, 2, 0]
    buttons["buttons"][0]["path"] = "UICamera/Canvas/NewMainUI(Clone)/home"
    cache.observe(step(frame), adapter)
    doc = monitor.read_game(view)
    assert doc["stage"] is None and doc["formation"] == [] and doc["fleet"] is None


def test_run_stats_group_finished_calls_and_exclude_active_task(tmp_path):
    s = running(tmp_path).session
    s.output.write_text(json.dumps({
        "schema": "alas-headless.original-scheduler-live/v1",
        "run_config": "p", "serial": "serial", "stop_file": str(s.stop_file),
        "terminal": False, "passed": False,
        "tasks": [
            {"command": "daily", "started_at": 1700000000, "terminal": True, "return": True, "elapsed_seconds": 2.2},
            {"command": "daily", "started_at": 1700000000, "terminal": True, "return": False, "elapsed_seconds": 0.1},
            {"command": "hard", "started_at": 1700000020, "terminal": False, "selected_task": "Hard"},
        ],
    }))
    report = _summary(s, (1,))
    assert report.current_task == "Hard" and report.failed == 1
    assert report.statistics == ({"command": "daily", "returned": 1, "failed": 1, "duration": 2.3, "timed": 2},)


def test_check_observation_only_projects_compatible_current_labels():
    frame = capture()
    observation = {"pid": frame.pid, "generation": frame.generation, "atomic": True,
                   "state": {k: frame.projections[k] for k in ("snapshot", "buttons")}}
    ui = frame.projections["ui"]
    game = monitor.connection_observation(observation, ui, now=101)
    assert game["source"] == "check" and not game["live"]
    assert game["values"]["coins"] == {"value": 43336, "at": 101, "current": False}
    assert game["page"] == "dialog" and game["stage"] is None
    for altered in (dict(age_ms=4000), dict(driver_revision="another"), dict(generation=frame.generation + 1),
                    dict(pid=frame.pid + 1), dict(text_truncated=True), dict(package="test.other")):
        old = monitor.connection_observation(observation, {**ui, **altered})
        assert old["values"] == {} and old["page"] == "dialog"
    assert monitor.connection_observation({**observation, "atomic": False}, ui) is None


def test_connection_check_uses_one_ui_request_and_only_on_explicit_check(monkeypatch):
    from unittest.mock import Mock
    from alas_headless.instances import device

    frame = capture()
    backend = Mock(serial="emulator-5554", component="activity")
    bridge = backend.bridge_factory.return_value
    bridge.pid = frame.pid
    bridge.foreground_component.return_value = backend.component
    bridge.request.return_value = frame.projections["ui"]
    monkeypatch.setattr(device, "current_pid", lambda _: frame.pid)
    last = {"pid": frame.pid, "generation": frame.generation, "atomic": True,
            "state": {k: frame.projections[k] for k in ("snapshot", "buttons")}}
    for capture_once in (False, True):
        backend.read_observer_sample.side_effect = [{"generation": 1}, {"generation": 2}, last]
        readings = device.measure(backend, "test", 4, observe=capture_once)
        assert readings["samples"] == 3 and readings["generation"] == frame.generation
        if not capture_once:
            bridge.request.assert_not_called()
            assert "observation" not in readings
        else:
            bridge.request.assert_called_once_with("GET /v1/ui\n")
            assert readings["observation"]["values"]["oil"]["value"] == 7380
    assert bridge.close.call_count == 2
