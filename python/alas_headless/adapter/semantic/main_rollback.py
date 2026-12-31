"""Read-only EN main-campaign checks for ALAS' own pre-sortie cancellation."""
from __future__ import annotations

from dataclasses import dataclass
import re
import time

from ...oracle.contracts import ActionReceipt
from ...oracle.en_dock import complete
from ...oracle.errors import SemanticGateClosed
from ..frame import _canonical_sha256

_FLEET = "OverlayCamera/Overlay/UIMain/LevelFleetSelectView(Clone)/"
_CHAPTER = "UICamera/Canvas/UIMain/LevelMainScene(Clone)/float/levels/items/Chapter_"
_CLEAR = {"campaign/fleet-preparation/fleet/2/clear": "fleet2",
          "campaign/fleet-preparation/submarine/1/clear": "submarine"}


def en_main(adapter, context):
    return (context.mode == "normal" and context.initial_fleet_state is not None
            and not context.initial_fleet_state.hard_mode and adapter._input_frame_refresher is not None
            and adapter._frame_observation_oracle is not None
            and getattr(getattr(adapter._live_oracle, "fingerprint", None), "package", None)
            == "com.YoStarEN.AzurLane"
            and re.fullmatch(r"[1-9][0-9]*-[1-9][0-9]*", context.stage_code) is not None)


def chapter_owner(state, stage=None):
    """Require the actual stage buttons, not just the scene or displayed chapter number."""
    items, containers = [], []
    for button in state.buttons:
        if not button.active_in_hierarchy or not button.path.startswith(_CHAPTER):
            continue
        suffix = button.path[len(_CHAPTER):]
        if re.fullmatch(r"[1-9][0-9]*", suffix) and button.name == "Chapter_"+suffix:
            containers.append((int(suffix), button.raw.get("instance_id")))
            continue
        match = re.fullmatch(r"([1-9][0-9]*)/main", suffix)
        if not match or button.name != "main":
            return None
        items.append((int(match[1]), button.raw.get("instance_id")))
    ids = [i for _, i in items+containers]
    if (not items or len(set(v for v, _ in items)) != len(items)
            or (containers and sorted(k for k, _ in containers) != sorted(k for k, _ in items))
            or not all(type(i) is int and i for i in ids) or len(set(ids)) != len(ids)):
        return None
    if stage is not None:
        chapter, index = map(int, stage.split("-"))
        if not any(value == chapter * 100 + index for value, _ in items):
            return None
    return _canonical_sha256({"chapter": (state.snapshot["pid"], state.scene_handle, sorted(items), sorted(containers))})


def _mounted(state, ui, context):
    if not complete(state, ui):
        raise SemanticGateClosed("incomplete campaign dropdown rollback frame")
    start = [b for b in state.buttons if b.active_in_hierarchy and b.path == _FLEET+"panel/Fixed/start_button"]
    expected = context.initial_fleet_state.sortie_button.raw.get("instance_id")
    if (len(start) != 1 or type(expected) is not int or not expected
            or start[0].raw.get("instance_id") != expected):
        raise SemanticGateClosed("campaign dropdown rollback panel changed")
    return state.snapshot["pid"], state.scene_handle, expected


def closing_prompt(reader, context, dropdown):
    state, ui = reader.read_state(), reader.read_ui_state()
    owner = _mounted(state, ui, context)
    mask = [b for b in state.buttons if b.active_in_hierarchy and b.path == _FLEET+"mask"]
    option_count = 2 if context.fleet_dropdown_row == "submarine" else 6
    if (len(mask) != 1 or type(mask[0].raw.get("instance_id")) is not int or not mask[0].raw["instance_id"]
            or dropdown.generation != state.generation or len(dropdown.options) != option_count
            or not dropdown.active_indices):
        raise SemanticGateClosed("campaign dropdown rollback owner is ambiguous")
    return owner, mask[0].raw["instance_id"], tuple(dropdown.active_indices)


def wait_for_close(adapter, context, receipt, source, sent):
    """Do not let a still-open mask hide the original failure during enter_map_cancel."""
    deadline = time.monotonic() + 6
    generation = receipt.generation
    closed = None
    while time.monotonic() < deadline:
        adapter._input_frame_refresher()
        reader = adapter._require_frame_observation_oracle()
        state, ui = reader.read_state(), reader.read_ui_state()
        if (state.generation < generation or adapter._live_oracle.input_dispatch_count != sent
                or _mounted(state, ui, context) != source[0]):
            raise SemanticGateClosed("campaign dropdown changed during rollback")
        dropdown = reader.campaign_fleet_dropdown_state()
        if dropdown is not None:
            if closed is not None or closing_prompt(reader, context, dropdown) != source:
                raise SemanticGateClosed("campaign dropdown reopened or remounted during rollback")
        elif state.generation > generation:
            panel = reader.campaign_fleet_selection_state(
                context.stage_code, fallback_oil_cost=context.map_preparation_oil_cost)
            rows = {row.row_key: row for row in panel.rows}
            row = rows.get(context.fleet_dropdown_row)
            signature = tuple(sorted((name, r.selected_fleet, r.ship_levels) for name, r in rows.items()))
            if (panel.generation != state.generation or panel.hard_mode or row is None
                    or row.selected_fleet != context.fleet_dropdown_previous_index
                    or panel.title != context.initial_fleet_state.title or panel.stage_code != context.stage_code
                    or (closed is not None and signature != closed)):
                raise SemanticGateClosed("campaign formation changed during dropdown rollback")
            if closed is not None:
                return
            closed = signature
        generation = state.generation
        time.sleep(.12)
    raise SemanticGateClosed("campaign dropdown did not finish closing")


@dataclass(frozen=True)
class VerifiedFleetCancel(ActionReceipt):
    """Optional evidence for the exact cancellation. No authority to issue it."""

    chapter_owner: str = ""
    stage_code: str = ""
    cleared_rows: tuple = ()
    first_fleet: int = 0


def cancel_proof(reader, context):
    """Validate the normal stage still underneath, and each cleared row, before native Back."""
    if context.sortie_receipt or context.prepared_fleet_state is not None:
        return None
    operations = tuple(r.semantic_id for r in context.fleet_mutation_receipts)
    if (operations != context.expected_fleet_mutations[:len(operations)]
            or any(op not in _CLEAR for op in operations) or len(set(operations)) != len(operations)):
        return None
    try:
        state, ui = reader.read_state(), reader.read_ui_state()
        _mounted(state, ui, context)
        owner = chapter_owner(state, context.stage_code)
        panel = reader.campaign_fleet_selection_state(
            context.stage_code, fallback_oil_cost=context.map_preparation_oil_cost)
    except SemanticGateClosed:
        return None
    initial = context.initial_fleet_state
    expected = {row.row_key: (row.selected_fleet, row.ship_levels) for row in initial.rows}
    for operation in operations:
        key = _CLEAR[operation]
        if not expected.get(key, (None,))[0]:
            return None
        expected[key] = (None, ())
    if (not owner or panel.generation != state.generation or panel.stage_code != context.stage_code
            or panel.title != initial.title or panel.hard_mode or len(panel.rows) != 3
            or set(expected) != {"fleet1", "fleet2", "submarine"}
            or {row.row_key: (row.selected_fleet, row.ship_levels) for row in panel.rows} != expected):
        return None
    first = expected["fleet1"][0]
    if type(first) is not int or first not in range(1, 7):
        return None
    return state.generation, owner, context.stage_code, operations, first
