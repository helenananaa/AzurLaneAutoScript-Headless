"""Read-only EN Dock identities. Neither a shortened label nor an icon alone is sufficient."""
from __future__ import annotations

import re

from .en_inventory import EN, english
from .errors import SemanticGateClosed


def complete(state, ui):
    return (state.generation == ui.generation and state.snapshot.get("package") == EN
            and english(ui) and state.snapshot.get("pid") == ui.snapshot.get("pid")
            and state.buttons_snapshot.get("truncated") is False
            and state.buttons_snapshot.get("error_count") == 0
            and ui.snapshot.get("toggle_truncated") is False and ui.snapshot.get("text_truncated") is False
            and ui.snapshot.get("error_count") == 0 and not ui.skipped_count and not ui.image_truncated)


def clipped(label):
    return label.endswith("..") and len(label[:-2].encode("utf8")) == 11


def portrait(ui, label, path, belongs):
    """Read the icon within this cell. Duplicate copies may share Unity paths."""
    if not english(ui) or not clipped(label):
        return ""
    icons = [v for v in ui.images if v.path == path + "/content/ship_icon" and v.active_in_hierarchy
             and v.active_and_enabled and belongs(v)]
    if (len(icons) == 1 and not icons[0].truncated and isinstance(icons[0].sprite, str)
            and re.fullmatch(r"[A-Za-z0-9_]+", icons[0].sprite)):
        return icons[0].sprite
    return ""


def checked_portrait(card, expected, cards):
    """The same unique card, including its portrait, must survive the last re-read."""
    if (not clipped(card.ship_name) or not card.portrait or expected is None
            or expected.portrait != card.portrait
            or (card.position, card.ship_id, card.level, card.ship_name) != (
                expected.position, expected.ship_id, expected.level, expected.ship_name)
            or any(c is not card and (c.ship_id == card.ship_id or c.portrait == card.portrait
                                      or c.ship_name == card.ship_name) for c in cards)):
        raise SemanticGateClosed("shortened Dock card has no unique stable portrait")
    return card.portrait


def _official_title(label, full, icon):
    if not isinstance(label, str):
        return False
    # This variant uses its parent ship's official subtitle. The unique
    # variant portrait and both full strings remain mandatory.
    if full == "Little Formidable" or icon == "kewei_younv":
        return (full, icon, label) == ("Little Formidable", "kewei_younv", "HMS Formidable")
    return re.fullmatch(r"[A-Z]{2,5} " + re.escape(full), label) is not None


def matches_detail(ui, full, icon):
    """Match a full official title and the exact root painting, ignoring nested layers."""
    if not english(ui) or not icon or not full or full.endswith(".."):
        return False
    name = "OverlayCamera/Overlay/UIMain/blur_panel/adapt/name/"
    root = "UICamera/Canvas/UIMain/ShipMainScene(Clone)/main/character/painting/fitter/"
    labels = [t for t in ui.texts if t.path == name + "english_name" and t.active_in_hierarchy]
    titles = [t for t in ui.texts if t.path == name + "nameRect/name_mask/Text" and t.active_in_hierarchy]
    images = [v for v in ui.images if v.path.startswith(root) and "/" not in v.path[len(root):]
              and v.active_in_hierarchy]
    return (len(labels) == len(titles) == len(images) == 1
            and all(v.active_and_enabled and not v.truncated and v.bounds is not None
                    for v in (labels[0], titles[0], images[0]))
            and titles[0].text == full and _official_title(labels[0].text, full, icon)
            and images[0].path == root + icon + "(Clone)" and images[0].sprite == icon)


def resolves(ui, observed, label, icon):
    # The EN client displays exactly eleven UTF-8 bytes followed by two dots.
    raw = observed.encode("utf8")
    return (clipped(label) and len(raw) > 11 and raw[:11] == label[:-2].encode("utf8")
            and matches_detail(ui, observed, icon))


def dock_shell(state):
    """Recognize only a mounted, unselected EN list. This never authorizes input."""
    top = "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/"
    grid = "UICamera/Canvas/UIMain/DockyardUI(Clone)/main/ship_container/ships/"
    active = [b for b in state.buttons if b.active_in_hierarchy]
    if (state.snapshot.get("package") != EN or state.buttons_snapshot.get("truncated") is not False
            or state.buttons_snapshot.get("error_count") != 0
            or not any(b.path.startswith(grid) for b in active)
            or any(not b.path.startswith((grid, top)) for b in active)):
        return None
    ids = []
    for name in ("back", "index_button"):
        items = [b for b in active if b.path == top+name]
        if len(items) != 1 or not items[0].active_and_enabled or not items[0].interactable:
            return None
        ids.append(items[0].raw.get("instance_id"))
    if ids[0] == ids[1] or not all(type(i) is int and i for i in ids):
        return None
    return state.snapshot["pid"], state.scene_handle, *ids


def opening_dock(reader, state, ui):
    """Recognize a covered Back during mounting. This frame cannot prove readiness."""
    owner = dock_shell(state)
    if (not owner or not complete(state, ui) or reader._blocking_rules(state, "enhancement/dock/ship")
            or any(v.active_in_hierarchy and "/DockyardUI(Clone)/" in v.path and "/selected" in v.path
                   for v in ui.images)):
        return None
    back = next(b for b in state.buttons if b.active_in_hierarchy and
                b.path == "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/back")
    return owner if back.raycast_top is False else None


def full_dock(reader, state, ui):
    """Prove a full unselected grid in either native filter state. Never select a ship."""
    top = "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/"
    grid = "UICamera/Canvas/UIMain/DockyardUI(Clone)/main/ship_container/ships/"
    owner = dock_shell(state)
    if (not owner or not complete(state, ui) or reader._blocking_rules(state, "enhancement/dock/ship")
            or any(v.active_in_hierarchy and v.path.startswith(grid) and "/selected" in v.path
                   for v in ui.images)):
        return None
    back = [b for b in state.buttons if b.path == top + "back" and b.active_in_hierarchy]
    if (len(back) != 1 or not back[0].actionable or not back[0].raw.get("instance_id")
            or not back[0].bounds.contains(back[0].point)):
        return None
    for suffix, sprites in (("back/mask/Image", ("back_btn",)), ("index_button", ("shaixuan_on", "shaixuan_off"))):
        layer = [v for v in ui.images if v.active_in_hierarchy and v.path == top + suffix]
        if len(layer) != 1 or layer[0].truncated or not layer[0].active_and_enabled or layer[0].sprite not in sprites:
            return None
    for suffix, pattern in (("capacity/label", r"Dock capacity:"), ("capacity/Text", r"([1-9][0-9]*)/\1")):
        rows = [t for t in ui.texts if t.path == top + suffix and t.active_in_hierarchy]
        if (len(rows) != 1 or rows[0].truncated or not rows[0].active_and_enabled
                or not re.fullmatch(pattern, rows[0].text)):
            return None
    try:
        cards = reader._enhancement_cards(state, ui)
    except SemanticGateClosed:
        return None
    ids = [c.button.raw.get("instance_id") for c in cards]
    if (not ids or len(set(ids)) != len(ids) or not all(type(i) is int and i for i in ids)
            or any(clipped(c.ship_name) and not c.portrait for c in cards)):
        return None
    return (*owner, layer[0].sprite, rows[0].text,
            tuple((c.ship_id, c.ship_name, c.level, c.portrait, c.button.raw["instance_id"],
                   (c.button.bounds.left, c.button.bounds.top, c.button.bounds.right, c.button.bounds.bottom))
                  for c in cards))
