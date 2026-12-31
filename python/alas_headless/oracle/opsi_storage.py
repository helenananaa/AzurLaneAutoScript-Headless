"""Opsi storage for the typed ALAS boundary."""

from __future__ import annotations

import re
from typing import Dict, Optional, Tuple
from .contracts import (
    ActionReceipt,
    Bounds,
    ButtonState,
    OperationSirenStorageItemState,
    OperationSirenStorageScrollReceipt,
    OperationSirenStorageState,
    Point,
)
from .errors import SemanticReadUnavailable
from .errors import SemanticGateClosed, SemanticTargetMissing


_INVENTORY = "OverlayCamera/Overlay/UIMain/WorldInventoryUI(Clone)/"
_GRID = _INVENTORY + "adapt/item_scrollview/Viewport/item_grid/"
_EN_MAP_LABEL = "Map Coordinat.."


def inventory_page_key(reader, state, ui):
    """Identity of the unselected OpSi inventory, never an item-use grant."""
    if reader is None or ui is None:
        return None
    pid = reader.fingerprint.expected_pid
    if (not pid or state.generation != ui.generation or ui.skipped_count or ui.image_truncated
            or ui.snapshot.get("text_truncated") is not False or ui.snapshot.get("toggle_truncated") is not False
            or state.buttons_snapshot.get("truncated") is not False
            or any(part.get("pid") != pid or part.get("package") != reader.fingerprint.package
                   for part in (state.snapshot, state.buttons_snapshot, ui.snapshot))
            or any(part.get("error_count") != 0 for part in (state.buttons_snapshot, ui.snapshot))
            or reader._blocking_rules(state, "os/storage/back")):
        return None
    back = reader._matches(state, "os/storage/back")
    if len(back) != 1:
        return None
    target = back[0]
    header = _INVENTORY + "adapt/blur_panel/adapt/top/"
    if (target.path != header + "back_btn" or not target.active_in_hierarchy or not target.active_and_enabled
            or not target.interactable or target.raycast_top is False or not target.bounds or not target.point
            or not target.bounds.contains(target.point)
            or not 0 <= target.point.x < reader.fingerprint.width
            or not 0 <= target.point.y < reader.fingerprint.height):
        return None
    cells = []
    for b in state.buttons:
        if not b.active_in_hierarchy:
            continue
        if b.path.startswith("LevelCamera/Canvas/LevelOrigin/top/") and not b.actionable:
            continue
        if b is target or b.path in (header + "option", _INVENTORY + "adapt/topItems/bottom_back/reset_exchange/capcity"):
            continue
        if not re.fullmatch(re.escape(_GRID) + r"[1-9][0-9]*", b.path):
            return None
        cells.append((b.path, b.raw.get("instance_id")))
    ids = [target.raw.get("instance_id")] + [v for _, v in cells]
    if (not cells or any(type(i) is not int or not i for i in ids) or len(set(ids)) != len(ids)
            or len({p for p, _ in cells}) != len(cells)):
        return None
    group = _INVENTORY + "adapt/topItems/bottom_back/types/"
    selected = [v for v in ui.toggles if v.active_in_hierarchy and v.path.startswith(group) and v.checked]
    if (len(selected) != 1 or selected[0].path != group + "properties"
            or not selected[0].active_and_enabled or not selected[0].bounds):
        return None
    for part in (ui.images, ui.texts, ui.toggles):
        if any(v.active_in_hierarchy and v.path.startswith("OverlayCamera/Overlay/")
               and not v.path.startswith(_INVENTORY) and v.path != "OverlayCamera/Overlay/UIOverlay/FpsPanel"
               for v in part):
            return None
    return pid, state.scene_handle, ids[0], tuple(sorted(cells))


def _en_map_coordinate(state, ui, item_id):
    """The shortened English title alone cannot identify an activated coordinate."""
    if (state.generation != ui.generation or ui.image_truncated or ui.skipped_count
            or ui.snapshot.get("text_truncated") is not False or not 100000 < item_id < 101000):
        return False
    root = _GRID + str(item_id) + "/bg/"

    def one(values, suffix):
        entries = [v for v in values if v.path == root + suffix and v.active_in_hierarchy]
        return (entries[0] if len(entries) == 1 and entries[0].active_and_enabled
                and entries[0].bounds and not entries[0].truncated else None)

    name = one(ui.texts, "name")
    icon = one(ui.images, "icon_bg/icon")
    count = one(ui.texts, "icon_bg/count")
    return bool(name and icon and count and name.text.strip() == _EN_MAP_LABEL
                and re.fullmatch(r"Wluopanjihuo[2-6]", icon.sprite or "") and count.text.strip() == "1")


class OpsiStorageOracle:
    """Opsi storage operations sharing the oracle frame and input boundary."""

    def click_operation_siren_abyssal_logger_card(self) -> ActionReceipt:
        """Open the single CN logger's detail without activating it."""
        state = self.read_state()
        inventory = self.operation_siren_survey_inventory()
        path = ("OverlayCamera/Overlay/UIMain/WorldInventoryUI(Clone)/adapt/"
                "item_scrollview/Viewport/item_grid/2100003")
        targets = [b for b in state.buttons if b.path == path]
        if (len(targets) != 1 or inventory.loggers != 1 or inventory.generation != state.generation
                or self._blocking_rules(state, "os/storage/abyssal-logger/card")):
            raise SemanticGateClosed("single abyssal logger is not proven")
        target = targets[0]
        if (not target.interactable or not target.active_in_hierarchy or not target.active_and_enabled
                or target.name != "2100003" or target.raycast_top is False or not target.point or not target.bounds
                or not target.bounds.contains(target.point) or not 80 <= target.bounds.top < target.bounds.bottom <= 602
                or not 0 <= target.bounds.left < target.bounds.right <= 1230
                or any(b is not target and b.active_in_hierarchy and b.active_and_enabled and b.interactable
                       and b.bounds and b.bounds.contains(target.point) for b in state.buttons)
                or self._foreground_component() != self.fingerprint.component):
            raise SemanticGateClosed("abyssal logger card is not actionable")
        self._tap(round(target.point.x), round(target.point.y))
        return ActionReceipt("os/storage/abyssal-logger/card", state.generation,
                             target.point, target.bounds, target.path)

    def click_operation_siren_abyssal_logger_use(self, card: ActionReceipt, *, pid: int) -> ActionReceipt:
        """Activate one logger only in the detail view opened from its inventory card."""
        state = self.read_state()
        ui = self.read_ui_state()
        action = "os/storage/abyssal-logger/use"
        path = "WorldInventoryUI(Clone)/adapt/item_scrollview/Viewport/item_grid/2100003"
        panel = "OverlayCamera/Overlay/UIMain/item_usage_panel/"
        window = panel + "window/"
        use = window + "actions/use_button"
        owner = "LevelCamera/Canvas/LevelOrigin/" + path
        if (self.fingerprint.package != "com.bilibili.azurlane" or not pid
                or pid != state.snapshot.get("pid") or pid != self.fingerprint.expected_pid
                or card.semantic_id != "os/storage/abyssal-logger/card"
                or card.path != "OverlayCamera/Overlay/UIMain/" + path
                or not card.generation < state.generation == ui.generation
                or ui.skipped_count or ui.image_truncated or ui.snapshot.get("text_truncated") is not False
                or not self.operation_siren_storage_visible() or self._blocking_rules(state, action)):
            raise SemanticGateClosed("abyssal logger detail has no fresh inventory owner")

        def one(values, expected):
            matches = [v for v in values if v.active_in_hierarchy and v.active_and_enabled and v.path == expected]
            if len(matches) != 1 or not matches[0].bounds or getattr(matches[0], "truncated", False):
                raise SemanticGateClosed("abyssal logger detail field is incomplete")
            return matches[0]

        one(state.buttons, owner)
        for suffix, label in (
            ("item/left/IconTpl/icon_bg/count", "1"),
            ("item/display_panel/name_container/name/Text", "塞壬坐标记录仪"),
            ("actions/use_button/text", "1"),
            ("actions/use_button/pic", "使用个"),
        ):
            if "".join(one(ui.texts, window + suffix).text.split()) != label:
                raise SemanticGateClosed("abyssal logger detail item or quantity changed")
        if (one(ui.images, window + "item/left/IconTpl/icon_bg/icon").sprite != "Wsairenluopanputong"
                or one(ui.images, owner + "/bg/icon_bg/icon").sprite != "Wsairenluopanputong"
                or one(ui.texts, owner + "/bg/icon_bg/count").text != "1"):
            raise SemanticGateClosed("abyssal logger detail and source card disagree")
        target = one(state.buttons, use)
        graphic = one(ui.images, use)
        if (not target.interactable or target.name != "use_button" or target.raycast_top is False
                or target.point is None or not target.bounds.contains(target.point)
                or not 0 <= round(target.point.x) < self.fingerprint.width
                or not 0 <= round(target.point.y) < self.fingerprint.height
                or graphic.sprite != "btn_big_blue" or graphic.bounds != target.bounds
                or not graphic.raycast_target or graphic.raycast_top is False or graphic.color[3] != 1):
            raise SemanticGateClosed("abyssal logger use button is not actionable")
        backdrop = one(state.buttons, panel + "bg")
        parents = {(panel + "bg", ""), (panel + "bg/bg", "add"), (panel + "window", "msg_bg")}
        if (backdrop.raycast_top is not None or any(
                v is not target and v is not backdrop and v.active_in_hierarchy and v.active_and_enabled
                and v.interactable and v.bounds and v.bounds.contains(target.point) for v in state.buttons)
                or any(v is not graphic and v.active_in_hierarchy and v.active_and_enabled and v.raycast_target
                       and v.path.startswith("OverlayCamera/") and v.bounds and v.bounds.contains(target.point)
                       and (v.path, v.sprite) not in parents for v in ui.images)
                or self._foreground_component() != self.fingerprint.component):
            raise SemanticGateClosed("abyssal logger use control is covered")
        self._tap(round(target.point.x), round(target.point.y))
        return ActionReceipt(action, state.generation, target.point, target.bounds, target.path)

    def click_operation_siren_abyssal_logger_reward(self, used: ActionReceipt, *, pid: int) -> ActionReceipt:
        """Close only the newly created coordinate over its matching inventory record."""
        state = self.read_state()
        ui = self.read_ui_state()
        action = "os/storage/abyssal-logger/reward"
        if (self.fingerprint.package != "com.bilibili.azurlane" or not pid
                or pid != self.fingerprint.expected_pid or pid != state.snapshot.get("pid")
                or used.semantic_id != "os/storage/abyssal-logger/use"
                or used.capability_id != "operation_siren.coordinate_checkout"
                or not used.generation < state.generation == ui.generation
                or ui.skipped_count or ui.image_truncated or ui.snapshot.get("text_truncated") is not False
                or self._blocking_rules(state, action) or not self.award_info_page_visible()):
            raise SemanticGateClosed("abyssal logger award provenance is incomplete")
        award = "OverlayCamera/Overlay/UIMain/AwardInfoUI(Clone)/items/items_scroll/content/"
        inventory = ("LevelCamera/Canvas/LevelOrigin/WorldInventoryUI(Clone)/adapt/"
                     "item_scrollview/Viewport/item_grid/")
        if any(v.active_in_hierarchy and v.path == inventory + "2100003" for v in state.buttons):
            raise SemanticGateClosed("abyssal logger is still present")
        texts = [v for v in ui.texts if v.active_in_hierarchy and v.active_and_enabled]
        for suffix, pattern in (("name_mask/name", r"塞壬坐标:[^.:\s]+"), ("icon_bg/count", "1")):
            values = [v for v in texts if v.path.startswith(award) and v.path.endswith("/bg/" + suffix)]
            if (len(values) != 1 or values[0].truncated or not values[0].bounds
                    or not re.fullmatch(pattern, values[0].text)):
                raise SemanticGateClosed("unexpected abyssal logger award name or quantity")
        icons = [i for i in ui.images if i.active_in_hierarchy and i.active_and_enabled
                 and i.path.endswith("/icon_bg/icon")]
        drops = [i for i in icons if i.path.startswith(award)]
        if (len(drops) != 1 or drops[0].truncated or not drops[0].bounds
                or not re.fullmatch(r"Wsairenluopanjihuo[456]", drops[0].sprite)):
            raise SemanticGateClosed("abyssal logger award icon is unsupported")
        cards = [i for i in icons if i.sprite == drops[0].sprite and not i.truncated and i.bounds
                 and re.fullmatch(re.escape(inventory) + r"110[0-9]{3}/bg/icon_bg/icon", i.path)]
        if (len(cards) != 1 or [v.text for v in texts if not v.truncated and v.bounds
                and v.path == cards[0].path.removesuffix("icon") + "count"] != ["1"]):
            raise SemanticGateClosed("activated coordinate is not proven in the inventory")
        target = self._unique(state, "reward/award-info/close")
        if (not target.actionable or not 0 <= round(target.point.x) < self.fingerprint.width
                or not 0 <= round(target.point.y) < self.fingerprint.height
                or self._foreground_component() != self.fingerprint.component):
            raise SemanticGateClosed("abyssal logger award is covered")
        self._tap(round(target.point.x), round(target.point.y))
        return ActionReceipt(action, state.generation, target.point, target.bounds, target.path)

    def operation_siren_storage_loggers_absent(self) -> bool:
        """Prove the complete current inventory contains only reviewed non-loggers."""

        # Inventory Buttons can mount before their item Image identity even
        # within the same generation. Re-read the complete view using the
        # existing bounded helper; never turn a missing icon into absence.
        # Immutable screenshot leases remain a single read-only attempt.
        return self._retry_transition_read(self._operation_siren_storage_loggers_absent_once)

    def _operation_siren_storage_loggers_absent_once(self) -> bool:
        state = self.read_state()
        back = self._unique(state, "os/storage/back")
        if not (back.active_in_hierarchy and back.active_and_enabled):
            raise SemanticGateClosed("operation siren storage identity is absent")
        ui = self.read_ui_state()
        if (not state.generation <= ui.generation <= state.generation + 2
                or ui.skipped_count):
            raise SemanticGateClosed("operation siren inventory is incomplete")
        root = _GRID
        ids = [int(match.group(1)) for button in state.buttons
               if (match := re.fullmatch(re.escape(root) + r"([0-9]+)", button.path))]
        if not ids or len(ids) != len(set(ids)):
            raise SemanticGateClosed("operation siren inventory cards are absent or ambiguous")
        nonlogger_sprites = {
            "jingtidianchi", "Wdashijiezhaungbeibi", "Wdashijiehuobi",
            "Wshengminghuifu1", "Wshengminghuifu2", "Wshengminghuifu3",
            "Wshengminghuifu4", "Wshengminghuifu5", "Wxingdonglihuifu1",
            "Wxingdonglihuifu2", "Wxingdonglihuifu3",
            "Wyangben1", "Wyangben2", "Wyangben3", "Wyangben4",
            "Wyangben5", "Wyangben6",
        }
        arbiter_materials = {103: 'Wsairencailiao3', 104: 'Wsairencailiao1', 105: 'Wsairencailiao2'}
        for item_id in ids:
            path = root + str(item_id) + "/bg/icon_bg/icon"
            icons = [image for image in ui.images if image.path == path
                     and image.active_in_hierarchy and image.active_and_enabled
                     and not image.truncated]
            if len(icons) != 1:
                raise SemanticGateClosed("operation siren inventory icon is missing or ambiguous")
            if self.fingerprint.package == "com.YoStarEN.AzurLane" and 100000 < item_id < 101000:
                if not _en_map_coordinate(state, ui, item_id):
                    raise SemanticReadUnavailable("EN Map Coordinate identity is not proven")
                continue
            if item_id in arbiter_materials:
                if icons[0].sprite != arbiter_materials[item_id]:
                    raise SemanticGateClosed('arbiter material identity changed')
                continue
            if icons[0].sprite not in nonlogger_sprites:
                # Activated coordinates belong to coordinate checkout,
                # not the original logger activation flow. Require the same
                # typed name identity used by operation_siren_storage_state;
                # the sprite alone must not admit an unopened logger.
                names = [text for text in ui.texts
                         if text.path == root + str(item_id) + "/bg/name"
                         and text.active_in_hierarchy and text.active_and_enabled
                         and not text.truncated and text.bounds is not None]
                if (len(names) == 1 and re.sub(r"<[^>]*>", "", names[0].text)
                        .strip().startswith(("海域坐标:", "塞壬坐标:"))):
                    # Reuse storage_state's typed category identity. Visual
                    # variants do not turn an activated coordinate into a logger.
                    continue
                raise SemanticReadUnavailable("operation siren logger inventory requires typed use support")
        return True

    def operation_siren_storage_visible(self) -> bool:
        """Recognize the Operation Siren inventory by its exact page back control."""

        try:
            state = self.read_state()
            back = self._unique(state, "os/storage/back")
        except (SemanticGateClosed, SemanticTargetMissing):
            return False
        return bool(
            back.active_in_hierarchy
            and back.active_and_enabled
            and back.bounds is not None
        )

    def operation_siren_sample_buttons(self, template_name):
        from ..opsi_monthstart import sample_buttons
        return sample_buttons(self, template_name)

    def click_operation_siren_sample(self, selected):
        from ..opsi_monthstart import select_sample
        return select_sample(self, selected)

    def operation_siren_storage_state(
        self, *, visible_only: bool = False
    ) -> OperationSirenStorageState:
        """Read visible coordinate records from the typed inventory hierarchy."""

        button_state = self.read_state()
        back = self._unique(button_state, "os/storage/back")
        if not (
            back.active_in_hierarchy
            and back.active_and_enabled
            and back.bounds is not None
        ):
            raise SemanticGateClosed("operation siren storage identity is absent")
        ui_state = self.read_ui_state()
        if not (
            button_state.generation
            <= ui_state.generation
            <= button_state.generation + 2
        ):
            raise SemanticGateClosed(
                "operation siren storage snapshots are not coherent"
            )

        suffix = "/WorldInventoryUI(Clone)/adapt/item_scrollview/Viewport/item_grid/"
        item_buttons: Dict[int, ButtonState] = {}
        for button in button_state.buttons:
            match = re.search(re.escape(suffix) + r"([0-9]+)$", button.path)
            if match is None:
                continue
            item_id = int(match.group(1))
            if item_id in item_buttons:
                raise SemanticGateClosed("operation siren storage item is ambiguous")
            item_buttons[item_id] = button

        items = []
        for item_id, button in sorted(item_buttons.items()):
            if (visible_only and button.bounds is not None
                    and (button.bounds.bottom <= 80
                         or button.bounds.top >= 602
                         or button.bounds.right <= 0
                         or button.bounds.left >= 1230)):
                # ScrollRect can retain an active clipped card while its
                # text projection disappears. The scroll postcondition only
                # needs the positive fully visible destination, not that row.
                continue
            root = button.path + "/bg/"
            names = tuple(
                text
                for text in ui_state.texts
                if text.path == root + "name"
                and text.active_in_hierarchy
                and text.active_and_enabled
                and not text.truncated
                and text.bounds is not None
            )
            counts = tuple(
                text
                for text in ui_state.texts
                if text.path == root + "icon_bg/count"
                and text.active_in_hierarchy
                and text.active_and_enabled
                and not text.truncated
                and text.bounds is not None
            )
            if len(names) != 1 or len(counts) != 1:
                raise SemanticGateClosed(
                    "operation siren storage item text is incomplete"
                )
            display_name = re.sub(r"<[^>]*>", "", names[0].text).strip()
            count_text = counts[0].text.strip()
            sample_types = {
                301: ("SAMPLE_OFFENSE", "Wyangben1"),
                302: ("SAMPLE_SURVIVAL", "Wyangben3"),
                303: ("SAMPLE_COMBAT", "Wyangben5"),
                304: ("SAMPLE_QUALITY_OFFENSE", "Wyangben2"),
                305: ("SAMPLE_QUALITY_SURVIVAL", "Wyangben4"),
                306: ("SAMPLE_QUALITY_COMBAT", "Wyangben6"),
            }
            if item_id in sample_types:
                item_type, expected_sprite = sample_types[item_id]
                icons = tuple(
                    image
                    for image in ui_state.images
                    if image.path == root + "icon_bg/icon"
                    and image.active_in_hierarchy
                    and image.active_and_enabled
                    and not image.truncated
                    and image.bounds is not None
                )
                if len(icons) != 1 or icons[0].sprite != expected_sprite:
                    raise SemanticGateClosed(
                        "operation siren tuning sample identity changed"
                    )
            elif (self.fingerprint.package == "com.YoStarEN.AzurLane"
                  and (100000 < item_id < 101000 or display_name == _EN_MAP_LABEL)):
                if not _en_map_coordinate(button_state, ui_state, item_id):
                    raise SemanticReadUnavailable("EN Map Coordinate identity is not proven")
                item_type = "OBSCURE"
            elif display_name.startswith("海域坐标:"):
                item_type = "OBSCURE"
            elif display_name.startswith("塞壬坐标:"):
                item_type = "ABYSSAL"
            else:
                # Other inventory objects belong to logger flows and
                # must not be inferred as a coordinate from their numeric id.
                continue
            if re.fullmatch(r"[1-9][0-9]*", count_text) is None:
                raise SemanticGateClosed(
                    "operation siren coordinate count is malformed"
                )
            bounds = button.bounds
            if bounds is None:
                raise SemanticGateClosed("operation siren coordinate bounds are absent")
            actionable = bool(
                button.active_in_hierarchy
                and button.active_and_enabled
                and button.interactable
                and button.point is not None
                and bounds.contains(button.point)
                and 0 <= button.point.x < self.fingerprint.width
                and 0 <= button.point.y < self.fingerprint.height
                and 80 <= bounds.top < bounds.bottom <= 602
                and 0 <= bounds.left < bounds.right <= 1230
                and not self._blocking_rules(button_state, "os/storage/back")
            )
            items.append(
                OperationSirenStorageItemState(
                    generation=button_state.generation,
                    item_id=item_id,
                    item_type=item_type,
                    display_name=display_name,
                    count=int(count_text),
                    bounds=bounds,
                    actionable=actionable,
                )
            )
        return OperationSirenStorageState(
            generation=button_state.generation,
            items=tuple(items),
        )

    def click_operation_siren_storage_item(self, item_type: str) -> ActionReceipt:
        """Select one fully visible coordinate card without confirming its use."""

        if item_type not in ("OBSCURE", "ABYSSAL"):
            raise ValueError("operation siren storage item type is invalid")
        storage = self.operation_siren_storage_state(visible_only=True)
        candidates = tuple(
            item
            for item in storage.items
            if item.item_type == item_type and item.actionable
        )
        if not candidates:
            raise SemanticTargetMissing(
                "actionable operation siren coordinate is absent: " + item_type
            )
        selected = candidates[0]
        if selected.display_name == _EN_MAP_LABEL:
            # This proof is sufficient to distinguish a map coordinate
            # from an unopened logger or an Abyssal coordinate. The detail
            # and checkout mappings still require a verified destination.
            raise SemanticReadUnavailable("美服海域坐标详情和目的地尚未核实，未打开或使用坐标")
        state = self.read_state()
        path_suffix = (
            "/WorldInventoryUI(Clone)/adapt/item_scrollview/Viewport/"
            "item_grid/" + str(selected.item_id)
        )
        matches = tuple(
            button for button in state.buttons if button.path.endswith(path_suffix)
        )
        if len(matches) != 1:
            raise SemanticGateClosed("operation siren coordinate changed before input")
        button = matches[0]
        if button.bounds is None or button.point is None:
            raise SemanticGateClosed("operation siren coordinate geometry disappeared")
        if not (
            button.active_in_hierarchy
            and button.active_and_enabled
            and button.interactable
            and button.bounds.contains(button.point)
            and 80 <= button.bounds.top < button.bounds.bottom <= 602
            and 0 <= button.bounds.left < button.bounds.right <= 1230
        ):
            raise SemanticGateClosed(
                "operation siren coordinate is no longer actionable"
            )
        visible = Bounds(
            max(0.0, button.bounds.left),
            max(0.0, button.bounds.top),
            min(float(self.fingerprint.width), button.bounds.right),
            min(float(self.fingerprint.height), button.bounds.bottom),
        )
        if visible.left >= visible.right or visible.top >= visible.bottom:
            raise SemanticGateClosed("operation siren coordinate is outside the screen")
        point = Point(
            (visible.left + visible.right) / 2.0,
            (visible.top + visible.bottom) / 2.0,
        )
        self._tap(int(round(point.x)), int(round(point.y)))
        return ActionReceipt(
            semantic_id="os/storage/item/" + item_type.lower(),
            generation=state.generation,
            point=point,
            bounds=button.bounds,
            path=button.path,
        )

    def operation_siren_storage_scroll_for_abyssal(
        self, timeout_seconds: float = 5.0
    ) -> Optional[OperationSirenStorageScrollReceipt]:
        """Move the inventory viewport until an abyssal coordinate is fully visible."""

        if self._swipe is None:
            raise SemanticGateClosed("operation siren storage swipe backend is absent")
        before = self._retry_transition_read(self.operation_siren_storage_state)
        if any(
            item.item_type == "ABYSSAL" and item.actionable for item in before.items
        ):
            # A fresh read can find the native requested destination already
            # visible. Continue without a gesture or a manufactured receipt.
            return None
        if not any(item.item_type == "ABYSSAL" for item in before.items):
            raise SemanticTargetMissing("operation siren abyssal coordinate is absent")
        input_state, start, end = self._retry_transition_read(self._operation_siren_storage_scrollbar_plan)
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("game activity changed before storage scroll")
        self._swipe(start[0], start[1], end[0], end[1], 450)
        deadline = self._monotonic() + timeout_seconds
        while self._monotonic() < deadline:
            self._sleep(0.25)
            after = self.operation_siren_storage_state(visible_only=True)
            actionable = tuple(
                item
                for item in after.items
                if item.item_type == "ABYSSAL" and item.actionable
            )
            if after.generation > input_state.generation and actionable:
                return OperationSirenStorageScrollReceipt(
                    semantic_id="os/storage/scroll/abyssal",
                    pre_generation=input_state.generation,
                    post_generation=after.generation,
                    start=start,
                    end=end,
                    visible_abyssal_count=len(actionable),
                )
        raise SemanticGateClosed("operation siren storage scroll was not proven")

    def _operation_siren_storage_scrollbar_plan(self):
        """Resolve one drag to the lower endpoint of the owned Unity scrollbar."""
        state = self.read_state()
        back = self._unique(state, 'os/storage/back')
        if (not back.active_in_hierarchy or not back.active_and_enabled
                or self._blocking_rules(state, 'os/storage/back')):
            raise SemanticGateClosed('operation siren storage scrollbar owner is not proven')
        ui = self.read_ui_state()
        if (not state.generation <= ui.generation <= state.generation + 2
                or ui.image_truncated or ui.skipped_count or not ui.method_mask & 8):
            raise SemanticGateClosed('operation siren storage scrollbar images are incomplete')
        path = 'OverlayCamera/Overlay/UIMain/WorldInventoryUI(Clone)/adapt/item_scrollview/Scrollbar'
        def control(control_path):
            matches = tuple(image for image in ui.images if image.path == control_path
                and image.active_in_hierarchy and image.active_and_enabled
                and not image.truncated and image.raycast_target
                and image.raycast_top is not False and image.bounds is not None)
            if len(matches) != 1:
                raise SemanticGateClosed('operation siren storage scrollbar is absent or ambiguous')
            return matches[0].bounds
        track, handle = control(path), control(path + '/Handle')
        if not (0 <= track.left < track.right <= self.fingerprint.width
                and 0 <= track.top < track.bottom <= self.fingerprint.height
                and 0 <= handle.left < handle.right <= self.fingerprint.width
                and 0 <= handle.top < handle.bottom <= self.fingerprint.height):
            raise SemanticGateClosed('operation siren storage scrollbar geometry is invalid')
        left, right = max(track.left, handle.left), min(track.right, handle.right)
        if left >= right:
            raise SemanticGateClosed('operation siren storage scrollbar handle is detached')
        x = (left + right) / 2
        start = (round(x), round((handle.top + handle.bottom) / 2))
        end = (round(x), round(track.bottom - (handle.bottom - handle.top) / 2))
        if (not handle.contains(Point(*start)) or not track.contains(Point(*start))
                or not track.contains(Point(*end)) or end[1] <= start[1]):
            raise SemanticGateClosed('operation siren storage scrollbar cannot move downward')
        return state, start, end

    def click_operation_siren_storage_back(self) -> ActionReceipt:
        """Leave the proven Operation Siren inventory through its exact back control."""

        if not self.operation_siren_storage_visible():
            raise SemanticGateClosed("operation siren storage identity is absent")
        state = self.read_state()
        target = self._unique(state, "os/storage/back")
        if not (
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
            and not self._blocking_rules(state, "os/storage/back")
        ):
            raise SemanticGateClosed("operation siren storage back is not actionable")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="os/storage/back",
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def operation_siren_storage_detail(self) -> Optional[Tuple[str, str, int]]:
        """Return the selected coordinate detail without authorizing checkout."""

        state = self.read_state()
        close_matches = self._matches(state, "os/storage/detail/close")
        checkout_matches = self._matches(state, "os/storage/detail/checkout")
        if not close_matches and not checkout_matches:
            return None
        if len(close_matches) != 1 or len(checkout_matches) != 1:
            raise SemanticGateClosed("operation siren storage detail is ambiguous")
        for target in (close_matches[0], checkout_matches[0]):
            if not (
                target.active_in_hierarchy
                and target.active_and_enabled
                and target.interactable
                and target.point is not None
                and target.bounds is not None
                and target.bounds.contains(target.point)
            ):
                raise SemanticGateClosed(
                    "operation siren storage detail is not actionable"
                )
        ui_state = self.read_ui_state()
        if not state.generation <= ui_state.generation <= state.generation + 2:
            raise SemanticGateClosed(
                "operation siren storage detail snapshots are not coherent"
            )

        def exact_text(suffix: str) -> str:
            matches = tuple(
                text
                for text in ui_state.texts
                if text.path.endswith(suffix)
                and text.active_in_hierarchy
                and text.active_and_enabled
                and not text.truncated
                and text.bounds is not None
            )
            if len(matches) != 1:
                raise SemanticGateClosed(
                    "operation siren storage detail text is incomplete"
                )
            return re.sub(r"<[^>]*>", "", matches[0].text).strip()

        name = exact_text(
            "item_usage_panel/window/item/display_panel/name_container/name/Text"
        )
        description = exact_text("item_usage_panel/window/item/display_panel/desc/Text")
        count = exact_text("item_usage_panel/window/item/left/IconTpl/icon_bg/count")
        if not (
            name.startswith(("海域坐标:", "塞壬坐标:"))
            and description
            and re.fullmatch(r"[1-9][0-9]*", count)
        ):
            raise SemanticGateClosed("operation siren storage detail is malformed")
        return name, description, int(count)

    def click_operation_siren_storage_detail_close(self) -> ActionReceipt:
        """Close the proven coordinate detail without consuming its item."""

        if self.operation_siren_storage_detail() is None:
            raise SemanticGateClosed("operation siren storage detail is absent")
        state = self.read_state()
        target = self._unique(state, "os/storage/detail/close")
        assert target.point is not None and target.bounds is not None
        if self._blocking_rules(state, "os/storage/detail/close"):
            raise SemanticGateClosed("operation siren storage detail close is blocked")
        point = Point(
            (target.bounds.left + target.bounds.right) / 2.0,
            (target.bounds.top + target.bounds.bottom) / 2.0,
        )
        self._tap(int(round(point.x)), int(round(point.y)))
        return ActionReceipt(
            semantic_id="os/storage/detail/close",
            generation=state.generation,
            point=point,
            bounds=target.bounds,
            path=target.path,
        )

    def click_operation_siren_storage_detail_checkout(self) -> ActionReceipt:
        """Commit the selected coordinate through its exact blue checkout button."""

        if self.operation_siren_storage_detail() is None:
            raise SemanticGateClosed("operation siren storage detail is absent")
        state = self.read_state()
        target = self._unique(state, "os/storage/detail/checkout")
        if not (
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.raycast_top is not False
            and target.bounds is not None
            and not self._blocking_rules(state, "os/storage/detail/checkout")
        ):
            raise SemanticGateClosed(
                "operation siren storage checkout is not actionable"
            )
        point = Point(
            (target.bounds.left + target.bounds.right) / 2.0,
            (target.bounds.top + target.bounds.bottom) / 2.0,
        )
        if (not 0 <= round(point.x) < self.fingerprint.width or not 0 <= round(point.y) < self.fingerprint.height
                or self._foreground_component() != self.fingerprint.component):
            raise SemanticGateClosed("operation siren checkout target or foreground changed")
        self._tap(int(round(point.x)), int(round(point.y)))
        return ActionReceipt(
            semantic_id="os/storage/detail/checkout",
            generation=state.generation,
            point=point,
            bounds=target.bounds,
            path=target.path,
        )
