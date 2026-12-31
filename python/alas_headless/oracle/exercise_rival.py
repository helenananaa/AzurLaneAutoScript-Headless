"""Exact identities for a rival information panel that covers the Exercise lobby."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import re

from .contracts import ActionReceipt, Bounds, Point
from .errors import SemanticGateClosed

_DETAIL = "OverlayCamera/Overlay/UIMain/RivalInfoUI(Clone)/"
_PAGE = "UICamera/Canvas/UIMain/MilitaryExerciseUI(Clone)/"


@dataclass(frozen=True)
class RivalPanel:
    pid: int
    scene: int
    remaining: int
    powers: tuple
    selected: tuple
    levels: tuple
    owners: tuple
    bounds: Bounds
    anchor: Point
    path: str

    @property
    def key(self):
        return sha256(json.dumps(asdict(self), sort_keys=True, allow_nan=False).encode()).hexdigest()


@dataclass(frozen=True)
class RivalBackReceipt(ActionReceipt):
    remaining: int = 0
    rival_key: str = ""


def _control(reader, state, key, suffix):
    item = reader._unique(state, key)
    if not (item.path.endswith(suffix) and item.active_in_hierarchy and item.active_and_enabled
            and item.interactable and item.point is not None and item.bounds is not None
            and item.bounds.contains(item.point) and type(item.raw.get("instance_id")) is int
            and item.raw["instance_id"] != 0):
        raise SemanticGateClosed("Exercise rival control identity is incomplete")
    return item


def _layer(ui, owner, suffix, sprite, point):
    matches = [v for v in ui.images if v.active_in_hierarchy and v.path == owner.path + suffix]
    if (len(matches) != 1 or matches[0].truncated or not matches[0].active_and_enabled
            or matches[0].sprite != sprite or matches[0].bounds is None or not matches[0].bounds.contains(point)):
        raise SemanticGateClosed("Exercise rival visual control is incomplete")
    return matches[0]


def panel(reader, state, ui):
    """Inspect one immutable frame. Do not use the covered overview as a navigation target."""
    if (state.generation != ui.generation or state.snapshot["pid"] != ui.snapshot["pid"]
            or state.buttons_snapshot.get("truncated") is not False
            or state.buttons_snapshot.get("error_count") != 0 or ui.snapshot.get("error_count") != 0
            or ui.snapshot.get("toggle_truncated") is not False or ui.snapshot.get("text_truncated") is not False
            or ui.skipped_count or ui.image_truncated or not reader.exercise_page_visible()
            or not reader.exercise_opponent_detail_visible() or reader.daily_precombat_visible()
            or reader._blocking_rules(state, "exercise/opponent/back")):
        raise SemanticGateClosed("Exercise rival panel is incomplete or covered")
    bg = _control(reader, state, "exercise/opponent/back", _DETAIL + "bg")
    start = _control(reader, state, "exercise/opponent/start", _DETAIL + "ships_container/start_btn")
    back = _control(reader, state, "exercise/page/back", _PAGE + "blur_panel/adapt/top/backBtn")
    # The ALAS back arrow is a geometric anchor only. At that anchor the
    # frontmost recipient must be the rival panel's own full-screen button.
    point = back.point
    layer = _layer(ui, bg, "", "bg", point)
    _layer(ui, back, "/mask/Image", "back_btn", point)
    _layer(ui, start, "", "bat_start", start.point)
    owners = tuple(b.raw["instance_id"] for b in (bg, start, back))
    if (len(set(owners)) != 3 or bg.raycast_top is False or layer.raycast_target is not True
            or not bg.bounds.contains(point) or start.bounds.contains(point)
            or any(b.active_in_hierarchy and b is not bg and b is not start
                   and _DETAIL in b.path for b in state.buttons)
            or any(v.active_in_hierarchy and v.active_and_enabled and _DETAIL in v.path and v is not layer
                   and v.raycast_target and (v.truncated or v.bounds is None or v.bounds.contains(point))
                   for v in ui.images)):
        raise SemanticGateClosed("Exercise rival return target is ambiguous")
    selected = []
    for fleet in ("main", "vanguard"):
        path = _DETAIL + "ships_container/" + fleet + "_comprehensive/Text"
        values = [v for v in ui.texts if v.path.endswith(path) and v.active_in_hierarchy]
        if (len(values) != 1 or values[0].truncated or not values[0].active_and_enabled
                or not re.fullmatch(r"[1-9][0-9]*", values[0].text)):
            raise SemanticGateClosed("Exercise rival strength is incomplete")
        selected.append(int(values[0].text))
    powers = tuple(reader.exercise_opponent_power(i) for i in range(1, 5))
    if tuple(selected) not in powers:
        raise SemanticGateClosed("Exercise rival does not match its overview")
    return RivalPanel(state.snapshot["pid"], state.scene_handle, reader.exercise_remaining(),
                      powers, tuple(selected), reader.exercise_opponent_levels(), owners, bg.bounds, point, bg.path)
