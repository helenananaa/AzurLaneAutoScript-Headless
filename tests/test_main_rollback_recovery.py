"""Native cancellation is not sortie completion or permission to replay an input."""
from dataclasses import asdict, replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.managed_recovery import _probe
from alas_headless.adapter.semantic import main_rollback as rollback
from alas_headless.recovery_policy import SCHEMA, evaluate, task_boundary, task_fault_detail
from alas_headless.recovery_replay import _decision
from tests.test_en_main_fleet_recovery import formation
from tests.test_en_chapter_restart import chapter
from tests.test_task_isolation import case
from tests.test_operator_console import instance

ROOT = "campaign/fleet-preparation/"
CLEARS = (ROOT+"fleet/2/clear", ROOT+"submarine/1/clear")


def fleet(armed):
    b, reader = formation()
    for i, button in enumerate(b.buttons["buttons"]):
        button["path"] = button["path"].removeprefix("root/")
        button["instance_id"] = -100-i
    for group in ("images", "texts", "toggles"):
        for item in b.ui[group]:
            item["path"] = item["path"].removeprefix("root/")
        if not armed:
            b.ui[group] = [item for item in b.ui[group]
                           if "/fleet/2/" not in item["path"] and "/sub/1/" not in item["path"]]
            b.ui[group[:-1]+"_count"] = len(b.ui[group])
    if not armed:
        for item in b.ui["texts"]:
            item["text"] = {"2/2":"1/2", "1/1":"0/1"}.get(item["text"], item["text"])
    for section in (b.snapshot, b.buttons, b.ui):
        section["generation"] = 10 if armed else 30
    return b, reader


def main_page(mode):
    b, reader = chapter(mode)
    b.buttons["buttons"] = [i for i in b.buttons["buttons"] if "Chapter_1203/" not in i["path"]]
    b.buttons["button_count"] = len(b.buttons["buttons"])
    b.ui["texts"] = [i for i in b.ui["texts"] if "Chapter_1203/" not in i["path"]]
    b.ui["text_count"] = len(b.ui["texts"])
    for item in b.buttons["buttons"]:
        suffix = item["path"].split("/")[-2]
        item["instance_id"] = -100 if suffix == "Chapter_1204" else -303
        if item["name"] == "back_button":
            item["instance_id"] = -800
    return b, reader


def chapter_frame(generation, mode="normal"):
    b, reader = main_page(mode)
    for section in (b.snapshot, b.buttons, b.ui):
        section["generation"] = generation
    fp = reader.fingerprint
    state = reader.read_state()
    frame = NS(generation=generation, pid=fp.expected_pid, scene_handle=state.scene_handle,
               fingerprint_sha256="b"*64, frame_id=generation)
    handle = NS(validate_input_process=Mock(), pid=fp.expected_pid, foreground_component=lambda:fp.component)
    clock = NS(acquire=lambda **kw:frame, borrow=Mock())
    session = NS(_frame_clock=clock, runtime_handle=handle, adapter=NS(
        oracle=reader, _require_frame_observation_oracle=lambda:reader))
    sample = _probe(session, fp, fp.expected_pid, "b"*64)
    assert not b.taps and not b.swipes
    return dict(sample, dispatches=9, gaps=0)


def canceled():
    from alas_headless import AlasSemanticAdapter
    b, reader = fleet(False)
    adapter = AlasSemanticAdapter(reader, lambda: None)
    adapter._input_frame_refresher = lambda: None
    adapter._frame_observation_oracle = lambda: reader
    adapter.begin_campaign_pre_sortie("12-4")
    c = adapter._campaign_context
    c.entry_receipt, c.map_preparation_receipt = NS(generation=8), NS(generation=9)
    c.initial_fleet_state = fleet(True)[1].campaign_fleet_selection_state("12-4")
    c.requested_fleets = (1, 2, 0)
    c.expected_fleet_mutations = (*CLEARS, ROOT+"option/2")
    c.fleet_mutation_receipts = [NS(semantic_id=tag) for tag in CLEARS]
    receipt = adapter._click_campaign_preparation("MAP_PREPARATION_CANCEL", None)
    assert len(b.taps) == 1 and isinstance(receipt, rollback.VerifiedFleetCancel)
    tags = ["main/battle", "campaign-menu/normal", "campaign/stage/12-4",
            "campaign/map-preparation/proceed", *CLEARS, ROOT+"fleet/2/select", ROOT+"option/1"]
    actions = []
    for index, name in enumerate(tags, 1):
        cap = ("campaign.stage_entry" if name == tags[2] else
               "campaign.fleet_mutation" if name in CLEARS else None)
        actions.append(dict(semantic_id=name, generation=index+5, capability_id=cap,
                            policy_sha256="a"*64 if cap else None))
    actions.append(asdict(receipt))
    fault = dict(leased=True, generation=31, same_identity=True, truncated=False,
                 pages=["campaign"], units=3, dispatches=9, uncertain=False)
    row = dict(runtime_bound=True, selected_task="Main", command="main", actions=actions, fault_frame=fault,
               action_units={"campaign.stage_entry": 1, "campaign.fleet_mutation": 2},
               native_taps=[dict(returned=True) for _ in actions])
    case = dict(schema=SCHEMA, command="main", task="Main", classified=True, units=3, generation=31, dispatches=9,
                handle_errors=True, stopping=False, pending=False, uncertain=False, probe_failed=False,
                cause="SemanticGateClosed", samples=[chapter_frame(32), chapter_frame(33)],
                boundary=task_boundary(row, "adapter"), decision="defer-local")
    row.update(terminal=True, recovery=case, native_error=dict(type=case["cause"]),
               task_outcome=dict(task="main", outcome="recovery-deferred"),
               recovery_step=dict(action="defer", attempts=1, isolate=True, escalation="defer", distinct=1))
    row["return"] = None
    return row


def test_original_cancel_reenters_schedule_only_after_two_confirmed_chapter_frames():
    import json
    record = canceled()
    case = record["recovery"]
    assert evaluate(dict(case, samples=case["samples"][:1])) == "waiting"
    assert evaluate(case) == _decision(record) == "defer-local"
    assert _decision(json.loads(json.dumps(record))) == "defer-local"
    assert "未出击" in task_fault_detail(record)
    assert record["return"] is None


@pytest.mark.parametrize("change", [
    "wrong-stage", "not-main", "ambiguous", "changed-owner", "remounted", "hard", "missing",
    "stage-disabled", "pending", "underreported", "duplicate-clear", "sortie", "other-effect",
    "unknown-option", "not-cancel", "policy", "unconfirmed", "tap-missing", "invalid-target",
    "no-units", "missing-stage", "wrong-sequence", "foreign", "seam", "unknown-deployment",
])
def test_no_local_recovery_without_the_original_canceled_formation(change):
    record = canceled()
    case = record["recovery"]
    last = case["samples"][-1]
    actions = record["actions"]
    if change == "wrong-stage":
        actions[-1]["stage_code"] = "12-3"
    elif change == "not-main":
        record.update(command="hard", selected_task="Hard")
    elif change == "ambiguous":
        last["chapter"]["stages"].append("12-4")
    elif change == "changed-owner":
        last["chapter"]["owner"] = "b"*64
    elif change == "remounted":
        last["chapter"]["key"] = "b"*64
    elif change == "hard":
        case["samples"][-1] = chapter_frame(33, "hard")
    elif change == "missing":
        del actions[-1]["chapter_owner"]
    elif change == "stage-disabled":
        last["chapter"]["stages"] = []
    elif change == "pending":
        case["pending"] = True
    elif change == "underreported":
        record["fault_frame"]["dispatches"] -= 1
    elif change == "duplicate-clear":
        actions[5]["semantic_id"] = CLEARS[0]
    elif change == "sortie":
        actions[-2]["semantic_id"] = ROOT+"sortie"
    elif change == "other-effect":
        record["action_units"] = {"campaign.stage_entry": 1, "campaign.sortie": 2}
    elif change == "unknown-option":
        actions[-2]["semantic_id"] = ROOT+"option/2"
    elif change == "not-cancel":
        actions[-1]["semantic_id"] = ROOT+"sortie"
    elif change == "policy":
        actions[4]["policy_sha256"] = "0"*64
    elif change == "unconfirmed":
        record["native_taps"][-1]["returned"] = False
    elif change == "tap-missing":
        record["native_taps"].pop()
    elif change == "invalid-target":
        last.update(target="main/battle")
    elif change == "no-units":
        record["action_units"] = {}
    elif change == "missing-stage":
        actions[2]["semantic_id"] = "campaign/stage/12-3"
    elif change == "wrong-sequence":
        actions[5]["generation"] = actions[4]["generation"]
    elif change == "foreign":
        actions[-1]["chapter_owner"] = "f"*64
    elif change == "seam":
        case["samples"][1]["generation"] -= 1
    elif change == "unknown-deployment":
        actions[-1]["cleared_rows"] = []
    assert _decision(record) == "mismatch"
    case["boundary"] = task_boundary(record, "adapter")
    assert evaluate(case) != "defer-local"


def opened(generation, owner=-502):
    from tests.semantic_support.observer_fixtures import make_button, make_text, make_toggle

    b, reader = fleet(False)
    for part in (b.buttons, b.snapshot, b.ui):
        part["generation"] = generation
    path = "OverlayCamera/Overlay/UIMain/LevelFleetSelectView(Clone)/mask"
    b.buttons["buttons"].append(dict(make_button("mask", path, raycast_top=None), instance_id=owner))
    b.buttons["button_count"] += 1
    for n in range(1, 7):
        prefix = f"{path}/list/item{n}"
        b.ui["toggles"].append(make_toggle(prefix))
        state = "on" if n == 1 else "off"
        b.ui["texts"].append(make_text(str(n), f"{prefix}/{state}/mask/number"))
    b.ui["toggle_count"] += 6
    b.ui["text_count"] += 6
    return b, reader


@pytest.mark.parametrize("change", [
    "ready", "remounted", "reopens", "extra-input", "wrong-row", "other-stage", "replaced", "regression",
])
def test_native_rollback_waits_out_the_exact_mask_without_replaying(change, monkeypatch):
    from alas_headless import AlasSemanticAdapter

    initial = fleet(True)[1].campaign_fleet_selection_state("12-4")
    b, reader = opened(25)
    adapter = AlasSemanticAdapter(reader, lambda: None)
    adapter.begin_campaign_pre_sortie("12-4")
    context = adapter._campaign_context
    context.initial_fleet_state = initial
    context.fleet_dropdown_row = "fleet2"
    one, closed = fleet(False)
    two, ready = fleet(False)
    for part in (two.buttons, two.snapshot, two.ui):
        part["generation"] += 1
    prior, old = opened(24 if change == "regression" else 28, -503 if change == "remounted" else -502)
    if change == "replaced":
        two.buttons["buttons"][2]["instance_id"] -= 30
    if change == "wrong-row":
        context.fleet_dropdown_previous_index = 3
    if change == "other-stage":
        context.initial_fleet_state = replace(initial, title="other")
    if change == "reopens":
        two, ready = opened(31)
    sources = iter([reader, old, closed, ready])
    adapter._input_frame_refresher = lambda: None
    adapter._frame_observation_oracle = lambda: next(sources)
    if change == "extra-input":
        def refresh():
            if b.taps:
                reader._mark_input_dispatched()
        adapter._input_frame_refresher = refresh
    monkeypatch.setattr(rollback.time, "sleep", lambda _:None)
    if change == "ready":
        adapter.close_campaign_fleet_dropdown_for_rollback()
        assert context.fleet_dropdown_row is None
    else:
        with pytest.raises(SemanticGateClosed):
            adapter.close_campaign_fleet_dropdown_for_rollback()
    assert len(b.taps) == (0 if change == "wrong-row" else 1)
    assert not prior.taps and not one.taps and not two.taps


def test_injected_native_main_fault_only_defers_a_verified_return_to_chapter(case):
    from alas_headless import AlasSemanticSession
    from alas_headless.adapter.managed_recovery import managed_recovery
    from alas_headless.adapter.runtime_handle import semantic_runtime_fingerprint_sha256
    from tests.test_adapter_session_runtime_handle import FakeRuntimeHandle, REVISION
    from tests.test_managed_recovery import GamePageUnknownError, original_run
    from tests.test_task_fault_boundary import task_body

    b, oracle = main_page("normal")
    fp = oracle.fingerprint
    handle = FakeRuntimeHandle(semantic_runtime_fingerprint_sha256(
        package=fp.package, component=fp.component, driver_revision=REVISION, required_primary_abi="arm64-v8a"))
    handle.pid = fp.expected_pid
    handle.validate_input_process = Mock()
    handle.foreground_component = lambda: fp.component
    generation = 30

    def observe(line):
        nonlocal generation
        if line == "GET /v1/state\n":
            generation += 1
            for part in b.snapshot, b.buttons, b.ui:
                part["generation"] = generation
        return b.request(line)

    handle.observer_request = observe
    session = AlasSemanticSession(driver_revision=REVISION, runtime_handle=handle, package=fp.package,
                                  component=fp.component, required_primary_abi="arm64-v8a")
    adapter = session.open()
    known = canceled()
    row = {k: known[k] for k in ("actions", "native_taps", "selected_task", "command", "runtime_bound", "action_units")}
    config, app = case.config, case.app
    config.task.command = "Main"
    config.task_delay = Mock()
    config.task_call = Mock()
    app.device = NS(semantic_adapter=session, screenshot=session.refresh_frame)
    app._semantic_unavailable_tasks = set()
    app.stop_event.wait = Mock(return_value=False)

    def body():
        # Input records come from the offline transaction. The failed attempt
        # never sends a new tap to the device.
        for _ in row["native_taps"]:
            adapter.oracle._mark_input_dispatched()
        session.refresh_frame()
        task_body(SemanticGateClosed("original failure"), "module.map.map_fleet_preparation")()

    app.main = body
    try:
        with managed_recovery(app, session, fp, row, case.bundle.directory/"journal",
                              case.logger, GamePageUnknownError):
            row["return"] = original_run()(app, "main")
        case.policy.finish(app, session, row)
        row.update(terminal=True, task_outcome=session.last_task_outcome, native_error=session.last_task_error)
        assert _decision(row) == "defer-local"
        assert row["recovery"]["boundary"]["origin"] == "native"
        assert row["recovery_step"]["attempts"] == 1 and not app.stop_event.is_set()
        config.task_delay.assert_called_once_with(success=False)
        config.task_call.assert_not_called()
        assert not handle.taps and not handle.swipes
    finally:
        session.close()
