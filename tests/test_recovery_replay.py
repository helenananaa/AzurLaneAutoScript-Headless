"""Replay failures, prove safe output, and keep large evidence out of hot receipts."""
from copy import deepcopy
import json

import pytest

from alas_headless.adapter.task_lifecycle import TaskCapabilityUnavailable
from alas_headless.console.files import Bundle
from alas_headless.console.receipts import Session, _summary
from alas_headless.recovery_evidence import compact_task, expand_task
from alas_headless.recovery_replay import main, replay_frame, replay_receipts
from tests.test_managed_recovery import case as case, instance as instance, run_case as run_case, fail
from tests.test_operator_console import publish, read, write
from alas_headless.oracle.errors import SemanticReadUnavailable


@pytest.mark.parametrize("change", [
    "ok", "not-submitted", "unknown", "scroll-only", "same-generation", "invalid-index", "mixed",
    "broken-scroll", "unknown-order", "wrong-task", "no-confirmation", "no-units", "wrong-quote",
])
def test_port_shop_replay_keeps_scrolls_separate_from_real_exchanges(tmp_path, change):
    path = tmp_path / "port.json"
    scroll = dict(index=13, generation=61, direction="down", verified=True, after=74, note="PRIVATE")
    order = dict(index=13, price=1, item="PRIVATE", currency="SpecialExchangeTicket",
                 generation=83, verified=True, capability="shop.purchase")
    task = dict(command="opsi_shop", selected_task="OpsiShop", terminal=True,
                opsi_purchases=[order], port_shop_scrolls=[scroll], action_units={"shop.purchase": 1})
    if change == "ok":
        task["return"] = True
    if change in ("not-submitted", "unknown", "scroll-only"):
        scroll["verified"] = False
        del scroll["after"]
        task["action_units"] = {}
        order["verified"] = False
        del order["generation"], order["capability"]
        if change == "not-submitted":
            order["not_submitted"] = True
        if change == "scroll-only":
            task["opsi_purchases"] = []
    if change == "same-generation":
        scroll["after"] = scroll["generation"]
    if change == "invalid-index":
        scroll["index"] = True
    if change == "mixed":
        order["not_submitted"] = True
    if change == "broken-scroll":
        scroll["verified"] = False
    if change == "unknown-order":
        order["verified"] = "yes"
    if change == "wrong-task":
        task["selected_task"] = "Research"
    if change == "no-confirmation":
        del order["generation"]
    if change == "no-units":
        task["action_units"] = {}
    if change == "wrong-quote":
        order["price"] = True
    write(path, dict(schema="alas-headless.original-scheduler-live/v1", tasks=[task]))
    report = replay_receipts([path], events=True, titles={})
    counts = report["counts"]
    assert "PRIVATE" not in json.dumps(report)
    if change == "ok":
        assert counts["port_shop_confirmed"] == counts["port_shop_scrolls"] == 1
        assert not counts["errors"] and not report["events"]
    elif change in ("not-submitted", "unknown", "scroll-only"):
        assert not counts["errors"] and counts["unverified_port_shop_scrolls"] == 1
        assert not counts["port_shop_confirmed"] and not counts["port_shop_scrolls"]
        assert counts["port_shop_not_submitted"] == int(change == "not-submitted")
        assert counts["port_shop_unconfirmed"] == int(change == "unknown")
        assert report["events"][0]["port"]["unverified_port_shop_scrolls"] == 1
    else:
        assert counts["errors"] == counts["invalid_port_shop_records"] == 1
        assert not counts["port_shop_confirmed"] and "port" not in report["events"][0]


def large():
    return {"command": "hard", "selected_task": "Hard", "terminal": True, "return": None,
            "native_error": {"type": "SemanticGateClosed", "proof": {"secret": "TOKEN" * 10000}},
            "exception": {"type": "SystemExit", "traceback": "SENSITIVE"},
            "started_at": 1770000000, "action_units": {"shop.purchase": 1},
            "final_task_config": {"Scheduler": {"Enable": True}, "Storage": {"secret": "private"}}}


@pytest.mark.parametrize("stop,reason,failed,cleanup,terminal,expected", [
    (True, "stop-file", True, False, True, (1, 1, 0)),
    (False, "deadline", True, False, True, (1, 1, 0)),
    (False, "task-failures", True, True, True, (1, 0, 1)),
    (True, None, False, False, True, (0, 0, 0)),
    (True, "stop-file", False, True, True, (0, 0, 1)),
    (True, "stop-file", True, True, False, (0, 0, 0)),
])
def test_stop_request_never_hides_terminal_errors(tmp_path, stop, reason, failed, cleanup, terminal, expected):
    output = tmp_path / "session.json"
    write(output, dict(schema="alas-headless.original-scheduler-live/v1", tasks=[],
                       stop_file_requested=stop, cooperative_stop_request={"reason": reason},
                       terminal=terminal, error={"type": "SystemExit", "message": "SENSITIVE"} if failed else None,
                       cleanup_error="SENSITIVE" if cleanup else "", project_cleanup_error="SENSITIVE" if cleanup else ""))
    report = replay_receipts([output], events=True, titles={})
    c = report["counts"]
    assert (c["exceptional_exits"], c["exceptional_with_stop"], c["cleanup_failures"]) == expected
    assert c["before_task"] == expected[0] and not c["errors"]
    assert "SENSITIVE" not in json.dumps(report)


@pytest.mark.parametrize("change", ["manual", "deadline", "missing-tap", "spent", "unknown", "lost-stop",
                                    "other-page", "counter", "foreign", "recording-error", "invalid-id"])
def test_exercise_stop_preserves_recorded_bouts(tmp_path, change):
    output = tmp_path / "scheduler.json"
    task = dict(command="exercise", selected_task="Exercise", terminal=True,
                operator_interrupted="exercise-overview", native_error=dict(type="SystemExit", message="0"),
                actions=[dict(semantic_id="exercise/execute"), dict(semantic_id="daily/battle/result")],
                native_taps=[dict(returned=True), dict(returned=True)], action_units={"exercise.execute": 1})
    data = dict(schema="alas-headless.original-scheduler-live/v1", tasks=[task], terminal=True,
                native_stop_exit=True, project=dict(cleanup_completed=True), stop_file_requested=True,
                cooperative_stop_request=dict(reason="stop-file"))
    task["fault_frame"] = dict(pages=["exercise"], same_identity=True, truncated=False, uncertain=False, units=1)
    if change == "other-page":
        task["fault_frame"]["pages"] = ["combat"]
    elif change == "counter":
        task["fault_frame"]["units"] = 0
    elif change == "foreign":
        task["fault_frame"]["same_identity"] = False
    elif change == "recording-error":
        task["action_recording_errors"] = ["unknown"]
    elif change == "invalid-id":
        task["actions"][-1]["semantic_id"] = True
    if change == "deadline":
        data.update(stop_file_requested=False, stop_at="2026-12-31T22:25:00+08:00",
                    cooperative_stop_request=dict(reason="deadline"))
    elif change == "missing-tap":
        task["native_taps"].pop()
    elif change == "spent":
        task["action_units"]["other"] = 1
    elif change == "unknown":
        task["native_error"]["input_outcome_uncertain"] = True
    elif change == "lost-stop":
        data["stop_file_requested"] = False
    write(output, data)
    decision = "exercise-stopped" if change in ("manual", "deadline") else "effect-unverified"
    assert replay_receipts([output])["decisions"] == {decision: 1}


@pytest.mark.parametrize("change,decision", [
    ("stopped", "startup-stopped"), ("deadline", "startup-stopped"), ("agreement", "login-required"),
    ("login", "login-required"), ("commission", "reward-stopped"), ("tactical", "reward-stopped"),
    ("error", "insufficient-evidence"), ("missing-code", "insufficient-evidence"),
    ("bad-code", "insufficient-evidence"), ("missing-stop", "insufficient-evidence"),
    ("missing-cleanup", "insufficient-evidence"), ("not-last", "insufficient-evidence"),
    ("no-yield", "insufficient-evidence"), ("uncertain", "effect-unverified"), ("spent", "effect-unverified"),
])
def test_terminal_stop_and_prior_native_failure_are_distinct(tmp_path, change, decision):
    output = tmp_path / "scheduler.json"
    stuck = dict(command="opsi_daily", selected_task="OpsiDaily", terminal=True,
                 native_error=dict(type="GameStuckError", message="SENSITIVE"))
    stuck["return"] = False
    final = dict(command="restart", selected_task="Restart", terminal=True, startup_interrupted="stop",
                 action_units={}, native_error=dict(type="SystemExit", message="0"))
    data = dict(schema="alas-headless.original-scheduler-live/v1", tasks=[stuck, final], terminal=True,
                native_stop_exit=True, project=dict(cleanup_completed=True), stop_file_requested=True,
                cooperative_stop_request=dict(reason="stop-file"))
    if change in ("agreement", "login"):
        final["startup_interrupted"] = change
        data.update(stop_file_requested=False, cooperative_stop_request={})
    elif change in ("commission", "tactical"):
        final.pop("startup_interrupted")
        final.update(command=change, selected_task=change.title(), operator_interrupted=change + "-reward")
    elif change == "error":
        data["error"] = dict(type="SystemExit", message="SENSITIVE")
    elif change == "deadline":
        data.update(cooperative_stop_request=dict(reason="deadline"), stop_file_requested=False,
                    stop_at="2026-12-30T22:25:00+08:00")
    elif change == "missing-cleanup":
        data["project"] = {}
    elif change == "missing-code":
        final["native_error"].pop("message")
    elif change == "bad-code":
        final["native_error"]["message"] = "1"
    elif change == "missing-stop":
        data["stop_file_requested"] = False
    elif change == "not-last":
        data["tasks"].append(stuck)
    elif change == "no-yield":
        data["native_stop_exit"] = False
    elif change == "uncertain":
        final["native_error"]["input_outcome_uncertain"] = True
    elif change == "spent":
        final["action_units"] = {"commission.claim": 1}
    write(output, data)
    report = replay_receipts([output], events=True, titles={"OpsiDaily": "大世界日常"})
    assert report["events"][0]["decision"] == "native-failure"
    assert "卡住" in report["events"][0]["detail"]
    assert report["events"][1]["decision"] == decision
    assert "SENSITIVE" not in json.dumps(report) and not report["counts"]["errors"]


@pytest.mark.parametrize("case", ["idle", "resumed", "active", "wrong-marker", "terminal", "checking"])
def test_no_exit_record_is_distinct_from_a_verified_replacement(tmp_path, case):
    output = tmp_path / "operator.json"
    task = dict(command="goto_main" if case != "active" else "exercise", terminal=True)
    task["return"] = True
    data = dict(schema="alas-headless.original-scheduler-live/v1", tasks=[task], terminal=case == "terminal")
    if case in ("resumed", "checking"):
        data["worker_recovery"] = dict(status="verified" if case == "resumed" else "checking")
    else:
        schema = "other" if case == "wrong-marker" else "alas-headless.idle-checkpoint/v1"
        data["idle_checkpoint"] = dict(schema=schema, revision="SENSITIVE")
    write(output, data)
    report = replay_receipts([output], events=True, titles={})
    counts = report["counts"]
    assert counts["without_exit"] == int(case != "terminal")
    assert counts["open_idle"] == int(case == "idle")
    assert counts["worker_recoveries"] == int(case == "resumed")
    assert not counts["exceptional_exits"] and not counts["errors"] and not report["events"]
    assert "SENSITIVE" not in json.dumps(report)


def test_roundtrip_large_evidence_keeps_history_and_never_exports_game_data(instance, capsys):
    output, _ = publish(instance, stem="operator-tui-" + "6" * 32)
    data = read(output)
    task = large()
    row = compact_task(output, 1, task)
    assert len(json.dumps(row)) < 1100 and "TOKEN" not in json.dumps(row)
    assert "SENSITIVE" not in json.dumps(row) and "private" not in json.dumps(row)
    assert expand_task(output, 1, row) == task
    write(output, dict(data, tasks=[row]))
    report = _summary(Session.read(Bundle.load(instance.directory)[0]), (1,))
    assert report.failed == 1 and "未成功" in report.history[0]
    assert main([str(output.parent), "--events"]) == 0
    text = capsys.readouterr().out
    assert all(bad not in text for bad in ("TOKEN", "SENSITIVE", str(output.parent), "private", "127.0.0.1"))
    stats = json.loads(text)
    assert stats["counts"]["verified_archives"] == 1
    assert stats["decisions"] == {"effect-unverified": 1}


@pytest.mark.parametrize("change", ["checksum", "ordinal", "size", "modified", "truncated", "missing"])
def test_wrong_evidence_never_accepted(tmp_path, change):
    output = tmp_path / "test.json"
    row = compact_task(output, 1, large())
    path = output.with_suffix(".evidence") / "00000001.json.gz"
    if change == "checksum":
        row["evidence"]["sha256"] = "0" * 64
    elif change == "ordinal":
        row["evidence"]["ordinal"] = 2
    elif change == "size":
        row["evidence"]["size"] = 10
    elif change == "modified":
        row["return"] = True
    elif change == "truncated":
        path.write_bytes(path.read_bytes()[:12])
    elif change == "missing":
        path.unlink()
    write(output, dict(schema="alas-headless.original-scheduler-live/v1", tasks=[row]))
    counts = replay_receipts([output])["counts"]
    assert counts["errors"] == counts["invalid_tasks"] == 1


def test_archive_conflict_preserves_both_originals(tmp_path):
    output = tmp_path / "session.json"
    first = compact_task(output, 1, large())
    second = dict(large(), command="exercise")
    fallback = compact_task(output, 1, second)
    assert fallback.pop("archive_error") == "FileExistsError"
    assert fallback == second and expand_task(output, 1, first) == large()


def test_live_failure_record_can_be_replayed_without_device(run_case, tmp_path, monkeypatch):
    c = run_case
    with pytest.raises(TaskCapabilityUnavailable):
        fail(c, SemanticReadUnavailable("sensitive failure info"))
    c.record.update(native_error=c.session.last_task_error, task_outcome=c.session.last_task_outcome, terminal=True)
    c.record["return"] = None
    c.policy.finish(c.app, c.session, c.record)
    receipt = tmp_path / "session.json"
    payload = dict(schema="alas-headless.original-scheduler-live/v1", tasks=[c.record])
    write(receipt, payload)
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: pytest.fail("launched external process"))
    monkeypatch.setattr("socket.create_connection", lambda *a, **k: pytest.fail("opened socket"))
    c.session.adapter.oracle._request = lambda *_: pytest.fail("live read")
    report = replay_receipts([receipt], events=True)
    assert report["counts"]["replayed_decisions"] == 1
    assert "sensitive" not in json.dumps(report)
    assert report["decisions"] == {"defer-local": 1}
    for key, value in (("identity", False), ("blocked", True), ("pages", ["dialog", "home"]),
                       ("scene", 100), ("dispatches", 1), ("generation", 11), ("complete", False)):
        changed = deepcopy(payload)
        changed["tasks"][0]["recovery"]["samples"][-1][key] = value
        write(receipt, changed)
        assert replay_receipts([receipt])["decisions"] == {"mismatch": 1}
    c.record["recovery_step"]["attempts"] = 3
    write(receipt, payload)
    assert replay_receipts([receipt])["decisions"] == {"mismatch": 1}


def test_frozen_frame_reuses_real_parser_with_no_runtime_access(run_case, monkeypatch):
    from alas_headless.adapter.task_lifecycle import _input_failure_observation_value
    c = run_case
    raw = _input_failure_observation_value(c.session.refresh_frame())
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: pytest.fail("launched a process"))
    monkeypatch.setattr("socket.create_connection", lambda *a, **k: pytest.fail("opened socket"))
    c.session.adapter.oracle._request = lambda *_: pytest.fail("live read")
    assert replay_frame(raw) == ["home"]
    raw["projections"]["snapshot"]["generation"] += 1
    with pytest.raises(ValueError, match="digest"):
        replay_frame(raw)


def test_empty_or_unrelated_receipts_cannot_pass(tmp_path, capsys):
    assert main([str(tmp_path)]) == 1
    bad = tmp_path / "receipt.json"
    bad.write_text('{"Alas":{"password":"sensitive"}}', encoding="utf8")
    assert main([str(bad)]) == 1
    assert "sensitive" not in capsys.readouterr().out


@pytest.mark.parametrize("enabled", [True, False])
def test_keep_only_last_three_immutable_frames_before_failure(run_case, tmp_path, enabled):
    from alas_headless.adapter.task_lifecycle import semantic_task_scope
    c = run_case
    c.config.Error_SaveError = enabled
    with pytest.raises(TaskCapabilityUnavailable), c.managed(), semantic_task_scope(c.session, "hard"):
        for _ in range(8):
            c.session.refresh_frame()
        raise SemanticReadUnavailable("field")
    history = c.record.get("recovery_frames", [])
    assert [row["generation"] for row in history] == ([16, 17, 18] if enabled else [])
    assert all(set(row["state"]) == {"snapshot", "buttons"} for row in history)
    c.record.update(native_error=c.session.last_task_error, task_outcome=c.session.last_task_outcome, terminal=True)
    c.record["return"] = None
    path = tmp_path / "receipt.json"
    write(path, dict(schema="alas-headless.original-scheduler-live/v1", tasks=[compact_task(path, 1, c.record)]))
    report = replay_receipts([path])
    assert not report["counts"]["errors"]
    assert report["frames"]["home"] == (3 if enabled else 0)
    public = replay_receipts([path], events=True, titles={"Hard": "困难"})
    event, = public["events"]
    assert event["title"] == "困难"
    expected = [16, 17, 18, 19, 20] if enabled else [19, 20]
    assert [f["generation"] for f in event["timeline"]] == expected
    assert all(f["label"] == "恢复观测" for f in event["timeline"][-2:])
    assert "snapshot" not in json.dumps(public) and "fingerprint" not in json.dumps(public)


@pytest.mark.parametrize("change", ["verified", "wrong-owner", "no-post", "invalid-units",
                                    "out-of-range", "complete", "no-scrolls"])
def test_replay_separates_warehouse_navigation_from_resource_operations(tmp_path, change):
    path = tmp_path / "session.json"
    drag = dict(semantic_id="storage/material/scroll", generation=100, post_generation=103,
                requested_position=1, before_position=0, after_position=0.99, extra="SENSITIVE")
    task = dict(command="research", selected_task="Research", terminal=True, storage_scrolls=[drag],
                unverified_storage_scrolls=1, action_units={"storage.box_use": 8, "storage.disassemble": 8},
                native_error={"type": "SemanticGateClosed", "message": "SENSITIVE"})
    if change == "wrong-owner":
        drag["semantic_id"] = "other/SENSITIVE"
    if change == "no-post":
        drag["post_generation"] = 100
    if change == "invalid-units":
        task["unverified_storage_scrolls"] = True
    if change == "out-of-range":
        drag["after_position"] = 1.1
    if change == "complete":
        task["return"] = True
        task.pop("native_error")
    if change == "no-scrolls":
        del task["storage_scrolls"], task["unverified_storage_scrolls"]
    write(path, dict(schema="alas-headless.original-scheduler-live/v1", tasks=[task]))
    report = replay_receipts([path], events=True, titles={})
    assert "SENSITIVE" not in json.dumps(report)
    counts = report["counts"]
    if change not in ("verified", "complete", "no-scrolls"):
        assert counts["errors"] == counts["invalid_storage_records"] == 1
        assert "storage" not in report["events"][0]
    else:
        assert not counts["errors"]
        assert counts["box_units"] == counts["gear_units"] == 8
        if change != "no-scrolls":
            assert counts["storage_scrolls"] == counts["unverified_storage_scrolls"] == 1
        if change == "complete":
            assert not report["events"]
        else:
            event = report["events"][0]
            assert event["decision"] == "effect-unverified"
            assert event["storage"]["box_units"] == event["storage"]["gear_units"] == 8
