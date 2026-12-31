"""Prove the shared full-Dock dialog on a named, idle Operation Siren map."""
from __future__ import annotations

from .errors import SemanticGateClosed
from .opsi_zones import en_zone_row

_TOP = "LevelCamera/Canvas/LevelOrigin/top/adapt/"
_MSG = "OverlayCamera/Overlay/UIMain/Msgbox(Clone)/"
_RETREAT = "LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/top/retreat"


def zone_dock_key(reader, state, ui, expected_zone=None):
    """Read a frozen frame. Never returns or activates a purchase target."""
    if (state.generation != ui.generation or state.snapshot["pid"] != ui.snapshot.get("pid")
            or state.snapshot["package"] != ui.snapshot.get("package") or ui.image_truncated
            or ui.skipped_count or ui.snapshot.get("text_truncated") is not False
            or ui.snapshot.get("toggle_truncated") is not False or ui.snapshot.get("error_count") != 0
            or state.buttons_snapshot.get("error_count") != 0 or state.buttons_snapshot.get("truncated") is not False):
        return None
    active = [b for b in state.buttons if b.active_in_hierarchy]
    if (not any(b.path.startswith(_MSG) for b in active)
            or any(not b.path.startswith((_TOP, _MSG)) and b.path != _RETREAT for b in active)
            or not reader.campaign_dock_full_visible("")):
        return None
    for mode in ("auto_fight", "auto_switch"):
        prefix = _TOP + "right_stage/btn_list/" + mode + "/"
        if [b.path for b in active if b.path.startswith(prefix)] != [prefix+"off"]:
            raise SemanticGateClosed("OpSi dock prompt does not cover an idle map")
    keys = []
    for path in (_TOP+"top_stage/back_button", _TOP+"top_stage/resources/WorldResPanel(Clone)/res/stamina",
                 _MSG+"window/top/btnBack"):
        found = [b for b in active if b.path == path]
        if len(found) != 1 or not found[0].active_and_enabled or not found[0].interactable:
            raise SemanticGateClosed("OpSi dock prompt owner is ambiguous")
        keys.append(found[0].raw.get("instance_id"))
    targets = reader._campaign_dock_full_targets(state, "")
    if (len([b for b in active if b.path.startswith(_MSG+"window/button_container/")]) != 3
            or any(b.actionable and b.path.startswith(_MSG) and b.path != _MSG+"window/top/btnBack"
                   and b not in targets.values() for b in active)):
        raise SemanticGateClosed("OpSi dock prompt contains another action")
    for label in ("organize", "enhance", "expand"):
        keys.append(targets[label].raw.get("instance_id"))
    if not all(type(i) is int and i for i in keys) or len(set(keys)) != len(keys):
        raise SemanticGateClosed("OpSi dock controls have no unique owner")
    title = reader.operation_siren_state().zone_name
    name = (en_zone_row(title)["cn"] if state.snapshot["package"] == "com.YoStarEN.AzurLane"
            else title.split("-", 1)[0].strip())
    if not name or expected_zone is not None and name != expected_zone:
        raise SemanticGateClosed("OpSi dock prompt belongs to a different zone")
    return (state.snapshot["pid"], state.scene_handle, title, tuple(keys),
            tuple(targets[k].bounds for k in ("organize", "enhance", "expand")))
