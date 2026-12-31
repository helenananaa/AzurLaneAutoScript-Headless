"""Enhancement for the typed ALAS boundary."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, replace
from typing import Dict, List, Optional, Tuple, Union
from .contracts import (
    ActionReceipt,
    EnhancementAttributeState,
    EnhancementDockCandidate,
    EnhancementExecutionReceipt,
    EnhancementMaterialState,
    EnhancementNoMaterialReceipt,
    EnhancementRejectedReceipt,
    EnhancementPreview,
    ImageState,
    OracleState,
    Point,
    TextState,
    ToggleState,
    UiState,
)
from .errors import SemanticGateClosed
from . import en_dock, en_inventory

_TEMPORARY_WARNINGS = {
    "com.bilibili.azurlane": "临时角色离开港区时，突破/强化所消耗的物资、材料无法返还，是否确认强化?",
    en_inventory.EN: ("If this Temporary Recruit leaves the port, any items or materials used to Enhance "
                      "her will NOT be refunded. Continue anyway?"),
}


def _materials_title(ui, title):
    return title.strip() in ("Add Materials", "Materials") if en_inventory.english(ui) else title == "添 加 素 材"


def _full_stat_label_settled(previous, current):
    """A maxed stat may finish changing its experience display from 0/N to MAX."""
    if len(previous) != len(current) or not previous or previous == current:
        return False
    return all(old == new or (
        old.current == old.maximum and old.current > 0 and old.addition == 0
        and old.exp_current == 0 and old.exp_total is not None and old.exp_total > 0
        and replace(old, exp_current=None, exp_total=None) == new
    ) for old, new in zip(previous, current))


def _enhancement_tips(ui):
    return tuple(item for item in ui.texts
                 if item.path == 'OverlayCamera/Overlay/UIOverlay/TipPanel(Clone)/Grid/toolTip(Clone)/Text'
                 and item.active_in_hierarchy and item.active_and_enabled)


@dataclass(frozen=True)
class EnhancementCardReceipt(ActionReceipt):
    """Record the exact candidate even if its detail never finishes mounting."""

    dock_name: str = ""
    dock_level: int = 0
    detail_identity: Optional[Tuple[str, str]] = None


class EnhancementDetailMismatch(SemanticGateClosed):
    """Preserve the two local labels for diagnosis, never as input authority."""

    def __init__(self, card, selected, observed, generation):
        super().__init__("enhancement detail does not match the selected Dock ship")
        self.detail = dict(card_generation=card.generation, card=card.semantic_id,
                           selected=selected, observed=observed, generation=generation)


class EnhancementOracle:
    """Enhancement operations sharing the oracle frame and input boundary."""

    def enhancement_dock_visible(self) -> bool:
        state = self.read_state()
        path = 'OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/index_button'
        if not any(b.path == path and b.active_in_hierarchy and b.active_and_enabled
                   for b in state.buttons):
            return False
        self._enhancement_dock_records()
        return True

    def enhancement_dock_back_control(self):
        state = self.read_state()
        filter_path = 'OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/index_button'
        if not any(b.path == filter_path and b.active_in_hierarchy for b in state.buttons):
            return None
        state, ui = self._enhancement_dock_records()
        path = 'OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/back'
        matches = tuple(i for i in ui.images if i.path == path
                        and i.sprite == 'icon_bg_front_1920'
                        and i.active_in_hierarchy and i.active_and_enabled)
        if len(matches) != 1:
            raise SemanticGateClosed('Dock back Image is absent or ambiguous')
        target = matches[0]
        if (target.raycast_top is False or not target.raycast_target
                or target.truncated or target.bounds is None
                or self._blocking_rules(state, 'enhancement/dock/exit')):
            raise SemanticGateClosed('Dock back Image is not actionable')
        return state, target

    def click_enhancement_dock_back(self) -> ActionReceipt:
        control = self.enhancement_dock_back_control()
        if control is None:
            raise SemanticGateClosed('Dock page is absent')
        receipt = self._click_exact_image(*control, 'enhancement/dock/exit')

        def departed():
            state = self.read_state()
            if state.generation <= receipt.generation or any(
                b.active_in_hierarchy and 'DockyardUI(Clone)/' in b.path
                for b in state.buttons
            ):
                raise SemanticGateClosed('Dock exit has not advanced')
            return state

        self._retry_transition_read(departed, attempts=30, interval_seconds=0.1)
        return receipt

    def _enhancement_dock_records(self) -> Tuple[OracleState, UiState]:
        """Read a coherent Dock page before enhancement navigation."""

        capacity_path = (
            "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/capacity/Text"
        )
        label_path = (
            "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/capacity/label"
        )
        capacity_label = self._dock_capacity_label()
        filter_path = (
            "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/index_button"
        )
        def read_records() -> Tuple[OracleState, UiState]:
            state, ui_state = self._retirement_records()
            capacity = tuple(
                item
                for item in ui_state.texts
                if item.path == capacity_path
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
                and re.fullmatch(r"[0-9]+/[0-9]+", item.text)
            )
            label = tuple(
                item
                for item in ui_state.texts
                if item.path == label_path
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
                and item.text == capacity_label
            )
            filter_buttons = tuple(
                item
                for item in state.buttons
                if item.path == filter_path
                and item.name == "index_button"
                and item.active_in_hierarchy
                and item.active_and_enabled
                and item.interactable
                and item.point is not None
                and item.bounds is not None
                and item.bounds.contains(item.point)
            )
            filter_images = tuple(
                item
                for item in ui_state.images
                if item.path == filter_path
                and item.sprite in ("shaixuan_on", "shaixuan_off")
                and item.active_in_hierarchy
                and item.active_and_enabled
                and item.bounds is not None
            )
            if (
                state.generation <= ui_state.generation <= state.generation + 2
                and ui_state.method_mask & 0xF == 0xF
                and len(capacity) == len(label) == len(filter_buttons) == 1
                and len(filter_images) == 1
                and filter_images[0].bounds.contains(filter_buttons[0].point)
            ):
                return state, ui_state
            raise SemanticGateClosed("enhancement Dock identity is incomplete")

        # A leased screenshot is immutable. Its transition reader performs
        # one attempt, allowing ALAS to refresh at its next screenshot; live
        # readers retain the bounded settling retry.
        return self._retry_transition_read(
            read_records, attempts=8, interval_seconds=0.05
        )

    @staticmethod
    def _enhancement_filter_option(
        ui_state: UiState,
        group: str,
        option: str,
        label: str,
    ) -> ImageState:
        if en_inventory.english(ui_state):
            label = en_inventory.FILTER.get(label, label)
        root = (
            "OverlayCamera/Overlay/UIMain/CustomIndexUI(Clone)/index_panel/"
            "layout/container/indexsort_{0}/bg/{1}"
        ).format(group, option)
        images = tuple(
            item
            for item in ui_state.images
            if item.path == root
            and item.sprite in ("btn_index_grey", "btn_index_blue", "btn_index_yellow")
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
            and item.bounds is not None
        )
        texts = tuple(
            item
            for item in ui_state.texts
            if item.path == root + "/Image"
            and item.text == label
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
        )
        if len(images) != 1 or len(texts) != 1:
            raise SemanticGateClosed("enhancement Dock filter option is incomplete")
        return images[0]

    def _wait_enhancement_filter_option(
        self,
        group: str,
        option: str,
        label: str,
    ) -> Tuple[OracleState, UiState, ImageState]:
        last_error: Optional[SemanticGateClosed] = None
        for attempt in range(30):
            try:
                state, ui_state = self._retirement_records()
                return (
                    state,
                    ui_state,
                    self._enhancement_filter_option(
                        ui_state, group, option, label
                    ),
                )
            except SemanticGateClosed as exc:
                last_error = exc
                if attempt < 29:
                    self._sleep(0.05)
        raise SemanticGateClosed(
            "enhancement Dock filter option did not stabilize"
        ) from last_error

    def _stable_dock_filter_control(self, semantic_id, choice=None):
        """Wait for the CustomIndex opening animation without any input."""
        root = "OverlayCamera/Overlay/UIMain/CustomIndexUI(Clone)/index_panel/"
        prior = owner = None
        after = 0
        started = 0
        dispatches = self.input_dispatch_count
        for attempt in range(30):
            if attempt:
                self._sleep(.09)
            state, ui = self._retirement_records()
            if self.input_dispatch_count != dispatches or state.generation < after:
                raise SemanticGateClosed("Dock filter input or generation changed")
            if (state.generation != ui.generation or self._blocking_rules(state, semantic_id)):
                prior = None
                continue
            if choice is None:
                path = root + "layout/btns/ok"
                matches = [v for v in ui.images if v.path == path and v.active_in_hierarchy]
                if len(matches) != 1 or matches[0].sprite != "btn_big_blue":
                    raise SemanticGateClosed("Dock filter confirmation is ambiguous")
                image = matches[0]
            else:
                image = self._enhancement_filter_option(ui, *choice)
                path = image.path
            buttons = [b for b in state.buttons if b.active_in_hierarchy and b.path == path]
            if (len(buttons) != 1 or not image.active_and_enabled or not image.raycast_target
                    or image.truncated or not image.bounds or image.raycast_top is False
                    or state.buttons_snapshot.get("truncated") is not False
                    or state.buttons_snapshot.get("error_count") != 0 or ui.snapshot.get("error_count") != 0
                    or not buttons[0].active_and_enabled or not buttons[0].interactable
                    or buttons[0].raycast_top is False or not buttons[0].bounds or not buttons[0].point):
                raise SemanticGateClosed("Dock filter control is incomplete or covered")
            button = buttons[0]
            current = (state.snapshot["pid"], state.scene_handle, button.raw.get("instance_id"), path)
            if (type(current[2]) is not int or not current[2] or current[0] != ui.snapshot.get("pid")
                    or owner is not None and owner != current):
                raise SemanticGateClosed("Dock filter control remounted")
            owner = current
            stamp = state.snapshot["snapshot_monotonic_ns"]
            key = (button.bounds, button.point, image.sprite)
            if (image.bounds != button.bounds or not image.bounds.contains(button.point)
                    or any(b is not button and b.active_in_hierarchy and b.active_and_enabled and b.interactable
                           and b.path.startswith(root) and b.path != root + "btn"
                           and b.bounds and b.bounds.contains(button.point) for b in state.buttons)):
                prior = None
            elif key != prior:
                prior, started = key, stamp
            elif state.generation > after and stamp - started >= 160_000_000:
                return state, ui, image
            after = state.generation
        raise SemanticGateClosed("Dock filter control did not stabilize")

    def set_enhancement_dock_favourite(self, enabled: bool) -> Optional[ActionReceipt]:
        """Set the Dock favourite scope using its currently rendered toggle."""

        if not isinstance(enabled, bool):
            raise TypeError("enhancement favourite scope must be boolean")
        root = (
            "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/switch/toggles/"
            "preference_toggle/"
        )
        state, ui_state = self._enhancement_dock_records()
        active = {
            suffix: tuple(
                item
                for item in ui_state.images
                if item.path == root + suffix
                and item.sprite == sprite
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
                and item.bounds is not None
            )
            for suffix, sprite in (
                ("on", "changyong_butten01"),
                ("off", "changyong_butten02"),
            )
        }
        if len(active["on"]) > 1 or len(active["off"]) > 1:
            raise SemanticGateClosed("Dock favourite state is ambiguous")
        # The live client keeps the off layer active when favourite is on;
        # the on layer is therefore the positive state discriminator.
        current = bool(active["on"])
        if current == enabled:
            return None
        target_name = "on" if enabled else "off"
        current_name = "on" if current else "off"
        if len(active[current_name]) != 1:
            raise SemanticGateClosed("Dock favourite state is incomplete")
        receipt = self._click_exact_image(
            state,
            active[current_name][0],
            "enhancement/dock/favourite/" + target_name,
        )
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            _, after = self._enhancement_dock_records()
            visible = {
                suffix: tuple(
                    item
                    for item in after.images
                    if item.path == root + suffix
                    and item.sprite == sprite
                    and item.active_in_hierarchy
                    and item.active_and_enabled
                    and not item.truncated
                    and item.bounds is not None
                )
                for suffix, sprite in (
                    ("on", "changyong_butten01"),
                    ("off", "changyong_butten02"),
                )
            }
            if enabled and len(visible["on"]) == 1:
                return receipt
            if (
                not enabled
                and not visible["on"]
                and len(visible["off"]) == 1
            ):
                return receipt
            self._sleep(0.05)
        raise SemanticGateClosed("Dock favourite state did not change")

    def set_enhancement_dock_filter(
        self,
        ship_type: Optional[str],
        *,
        enhanceable_only: bool = True,
        native_rarities=None,
        semantic_owner="enhancement",
        native_extra="no_limit",
    ) -> Tuple[ActionReceipt, ...]:
        """Apply ALAS's Dock type filter, optionally retaining maxed ships."""

        index_options = {
            None: ("tpl", "全部"),
            "dd": ("3", "驱逐"),
            "cl": ("4", "轻巡"),
            "ca": ("5", "重巡"),
            "bb": ("6", "战列"),
            "cv": ("7", "航母"),
            "repair": ("8", "维修"),
            "ss": ("9", "潜艇"),
            "others": ("10", "其他"),
        }
        if ship_type not in index_options:
            raise ValueError("enhancement ship type is unsupported")
        if not isinstance(enhanceable_only, bool):
            raise TypeError("enhancement Dock enhanceable_only must be boolean")
        rarity_options = {"N": ("1", "普通"), "R": ("2", "稀有"),
                          "SR": ("3", "精锐"), "SSR": ("4", "超稀有")}
        if isinstance(native_rarities, (str, bytes)):
            raise ValueError("native Dock rarity must be a collection")
        requested_rarities = tuple(native_rarities or ())
        if any(type(value) is not str or value not in rarity_options
               for value in requested_rarities):
            raise ValueError("native Dock rarity is unsupported")
        if native_extra not in ("no_limit", "not_level_max") or (enhanceable_only and native_extra != "no_limit"):
            raise ValueError("native Dock extra filter is unsupported or conflicting")
        extra_option = "3" if enhanceable_only else ("5" if native_extra == "not_level_max" else "tpl")
        state, ui_state = self._enhancement_dock_records()
        filter_path = (
            "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/index_button"
        )
        opener = next(item for item in ui_state.images if item.path == filter_path)
        receipts = [
            self._click_exact_image(state, opener, semantic_owner + "/dock/filter/open")
        ]
        self._sleep(0.1)
        # Match native Setting.reset_first.  These groups are multi-select:
        # seeing the desired option selected does not clear an old category
        # or an old extra constraint left by another task.
        choices = [
            ("sort", "1", "等级", "btn_index_yellow"),
            ("index", "tpl", "全部", "btn_index_blue"),
            ("camp", "tpl", "全阵营", "btn_index_blue"),
            ("rarity", "tpl", "全部", "btn_index_blue"),
            ("extraindex", "tpl", "无限制", "btn_index_blue"),
        ]
        for rarity in dict.fromkeys(requested_rarities):
            option, label = rarity_options[rarity]
            choices.append(("rarity", option, label, "btn_index_blue"))
        if ship_type is not None:
            option, label = index_options[ship_type]
            choices.append(("index", option, label, "btn_index_blue"))
        if enhanceable_only:
            choices.append(("extraindex", "3", "可强化", "btn_index_blue"))
        elif native_extra == "not_level_max":
            choices.append(("extraindex", "5", "未满级", "btn_index_blue"))
        for group, option, label, selected_sprite in choices:
            semantic_id = semantic_owner + "/dock/filter/{0}/{1}".format(
                group, option
            )
            state, _, image = self._wait_enhancement_filter_option(group, option, label)
            if image.sprite == selected_sprite:
                continue
            if image.sprite != "btn_index_grey":
                raise SemanticGateClosed("enhancement Dock filter state is unknown")
            state, _, image = self._stable_dock_filter_control(semantic_id, (group, option, label))
            if image.sprite == selected_sprite:
                continue
            if image.sprite != "btn_index_grey":
                raise SemanticGateClosed("enhancement Dock filter state changed")
            receipt = self._click_exact_image(state, image, semantic_id)
            receipts.append(receipt)
            for _ in range(30):
                self._sleep(.05)
                updated, ui, verified = self._wait_enhancement_filter_option(group, option, label)
                if updated.generation <= receipt.generation or ui.generation != updated.generation:
                    continue
                if verified.sprite == selected_sprite:
                    break
                if verified.sprite != "btn_index_grey":
                    raise SemanticGateClosed("enhancement Dock filter selection became unknown")
            else:
                raise SemanticGateClosed("enhancement Dock filter did not select; input not repeated")
        state, ui_state, _ = self._stable_dock_filter_control(semantic_owner + "/dock/filter/confirm")
        expected_selected = {
            "sort": {"1"},
            "index": {index_options[ship_type][0]},
            "camp": {"tpl"},
            "rarity": ({rarity_options[value][0] for value in requested_rarities}
                       if requested_rarities else {"tpl"}),
            "extraindex": {extra_option},
        }
        selected = {group: set() for group in expected_selected}
        option_pattern = re.compile(
            r"OverlayCamera/Overlay/UIMain/CustomIndexUI\(Clone\)/index_panel/"
            r"layout/container/indexsort_(sort|index|camp|rarity|extraindex)/"
            r"bg/([^/]+)"
        )
        for image in ui_state.images:
            match = option_pattern.fullmatch(image.path)
            if (
                match is None
                or not image.active_in_hierarchy
                or not image.active_and_enabled
                or image.sprite not in ("btn_index_blue", "btn_index_yellow")
            ):
                continue
            if image.truncated or image.bounds is None:
                raise SemanticGateClosed(
                    "enhancement Dock filter selection is incomplete"
                )
            selected[match.group(1)].add(match.group(2))
        if selected != expected_selected:
            raise SemanticGateClosed(
                "enhancement Dock filter selected set is incomplete"
            )
        confirm_path = (
            "OverlayCamera/Overlay/UIMain/CustomIndexUI(Clone)/index_panel/"
            "layout/btns/ok"
        )
        confirm = tuple(
            item
            for item in ui_state.images
            if item.path == confirm_path
            and item.sprite == "btn_big_blue"
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
        )
        confirm_text = tuple(
            item
            for item in ui_state.texts
            if item.path == confirm_path + "/Image"
            and item.text == ("Confirm" if en_inventory.english(ui_state) else "确 定")
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
        )
        if len(confirm) != 1 or len(confirm_text) != 1:
            raise SemanticGateClosed("enhancement Dock filter confirm is incomplete")
        receipts.append(
            self._click_exact_image(state, confirm[0], semantic_owner + "/dock/filter/confirm")
        )
        self._retry_transition_read(
            self._enhancement_dock_records,
            attempts=20,
            interval_seconds=0.1,
        )
        return tuple(receipts)

    def enhancement_dock_candidates(self, *, settled=False) -> Tuple[EnhancementDockCandidate, ...]:
        """Read a grid once for observation, or wait for the ALAS filter to settle."""
        if not settled:
            return self._enhancement_cards(*self._enhancement_dock_records())

        prior = None
        count = 0
        dispatches = self.input_dispatch_count
        for attempt in range(20):
            if attempt:
                self._sleep(.18)
            state, ui = self._enhancement_dock_records()
            if state.generation != ui.generation:
                continue
            if (self.input_dispatch_count != dispatches or ui.skipped_count or ui.image_truncated
                    or ui.snapshot.get('toggle_truncated') is not False
                    or self._blocking_rules(state, 'enhancement/dock/ship')):
                raise SemanticGateClosed('enhancement Dock is covered or incomplete')
            cards = self._enhancement_cards(state, ui)
            # A filter can recycle a button *in place*. Neither a stable
            # instance id nor a stable position alone identifies a ship.
            signature = tuple((c.position, c.ship_id, c.ship_name, c.level, c.button.raw.get('instance_id'),
                               c.button.bounds, c.button.point, c.portrait) for c in cards)
            if any(type(row[4]) is not int or not row[4] for row in signature) or len(
                    {row[4] for row in signature}) != len(signature):
                raise SemanticGateClosed('enhancement Dock grid instances are ambiguous')
            stamp = state.snapshot['snapshot_monotonic_ns']
            key = state.snapshot['pid'], state.scene_handle, signature
            if prior is not None and (state.generation < last or stamp < previous_stamp):
                raise SemanticGateClosed('enhancement Dock generation regressed')
            if key != prior:
                prior, start, count = key, stamp, 1
            elif state.generation > last and stamp > previous_stamp:
                count += 1
            if count >= 3 and stamp - start >= 300_000_000:
                return cards
            last, previous_stamp = state.generation, stamp
        raise SemanticGateClosed('enhancement Dock filter has not settled')

    def _enhancement_cards(self, state, ui_state):
        prefix = "UICamera/Canvas/UIMain/DockyardUI(Clone)/main/ship_container/ships/"
        buttons = tuple(
            item
            for item in state.buttons
            if re.fullmatch(r"[1-9][0-9]{5,7}", item.name)
            and item.path == prefix + item.name
            and item.actionable
            and item.bounds is not None
            and item.bounds.left >= 0
            and item.bounds.right <= self.fingerprint.width
            and item.bounds.top >= 0
            and item.bounds.bottom <= self.fingerprint.height + 20
        )
        ordered = tuple(
            sorted(buttons, key=lambda item: (item.bounds.top, item.bounds.left))
        )
        result = []
        for position, button in enumerate(ordered):
            root = button.path + "/content/"
            assert button.bounds is not None

            def belongs_to_button(item: Union[TextState, ImageState]) -> bool:
                if item.bounds is None:
                    return False
                return button.bounds.contains(
                    Point(
                        (item.bounds.left + item.bounds.right) / 2.0,
                        (item.bounds.top + item.bounds.bottom) / 2.0,
                    )
                )

            name = tuple(
                item
                for item in ui_state.texts
                if item.path == root + "info/name_mask/name"
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
                and item.text.strip()
                and belongs_to_button(item)
            )
            level = tuple(
                item
                for item in ui_state.texts
                if item.path == root + "dockyard/lv/Text"
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
                and re.fullmatch(r"[1-9][0-9]{0,2}", item.text)
                and belongs_to_button(item)
            )
            if (
                not name
                or not level
                or len({item.text.strip() for item in name}) != 1
                or len({item.text for item in level}) != 1
            ):
                raise SemanticGateClosed("enhancement Dock card identity is incomplete")
            result.append(
                EnhancementDockCandidate(
                    position=position,
                    ship_id=int(button.name),
                    ship_name=name[0].text.strip(),
                    level=int(level[0].text),
                    button=button,
                    portrait=en_dock.portrait(ui_state, name[0].text.strip(), button.path, belongs_to_button),
                )
            )
        return tuple(result)

    def _click_enhancement_card(self, state, candidate):
        target = candidate.button
        if self._blocking_rules(state, 'enhancement/dock/ship'):
            raise SemanticGateClosed('enhancement Dock candidate input is blocked')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('game activity changed before Dock ship input')
        self._tap(round(target.point.x), round(target.point.y))
        return EnhancementCardReceipt(f'enhancement/dock/ship/{candidate.ship_id}', state.generation,
                                      target.point, target.bounds, target.path,
                                      dock_name=candidate.ship_name, dock_level=candidate.level)

    def _click_enhancement_tab(self, state, toggle):
        if toggle.raycast_top is False:
            raise SemanticGateClosed('enhancement tab is covered')
        return self._click_exact_toggle(state, toggle, 'enhancement/detail/intensify')

    def open_enhancement_dock_candidate(
        self,
        position: int,
        ship_id: int,
        ship_name: str,
        level: int,
        *,
        expected=None,
    ) -> ActionReceipt:
        """Enter one exact Dock card and switch to its enhancement page."""

        for attempt in range(8):
            if attempt:
                self._sleep(.06)
            state, ui = self._enhancement_dock_records()
            if state.generation == ui.generation:
                break
        else:
            raise SemanticGateClosed('enhancement Dock card snapshots are not coherent')
        candidates = self._enhancement_cards(state, ui)
        matches = tuple(item for item in candidates if item.position == position
                        and item.ship_id == ship_id and item.ship_name == ship_name and item.level == level)
        if len(matches) != 1 or ui.skipped_count or ui.image_truncated or ui.snapshot.get('toggle_truncated'):
            raise SemanticGateClosed("enhancement Dock candidate changed")
        target = matches[0].button
        if expected is not None and (
                not expected.button.raw.get('instance_id')
                or target.raw.get('instance_id') != expected.button.raw['instance_id']
                or target.point != expected.button.point or target.bounds != expected.button.bounds):
            raise SemanticGateClosed("enhancement Dock candidate remounted before input")
        if any(c is not matches[0] and c.button.bounds.contains(target.point) for c in candidates):
            raise SemanticGateClosed('enhancement Dock card overlaps another target')
        icon = ""
        if self.fingerprint.package == en_inventory.EN and ship_name.endswith(".."):
            if not en_dock.complete(state, ui):
                raise SemanticGateClosed("shortened Dock card observations are incomplete")
            icon = en_dock.checked_portrait(matches[0], expected, candidates)
        receipt = self._click_enhancement_card(state, matches[0])
        dispatches = self.input_dispatch_count
        mismatch = matched = detail_scene = None
        last = receipt.generation
        rechecks = 0
        deadline = time.monotonic() + 5.0
        toggle_path = (
            "OverlayCamera/Overlay/UIMain/blur_panel/adapt/left_length/frame/root/"
            "intensify_toggle"
        )
        while time.monotonic() < deadline:
            detail_state, ui_state = self._retirement_records()
            if (detail_state.generation != ui_state.generation or detail_state.generation <= receipt.generation
                    or any('/DockyardUI(Clone)/' in b.path and b.active_in_hierarchy for b in detail_state.buttons)):
                self._sleep(.05)
                continue
            toggles = tuple(
                item
                for item in ui_state.toggles
                if item.path == toggle_path
                and item.name == "intensify_toggle"
                and item.active_in_hierarchy
                and item.active_and_enabled
                and item.interactable
                and item.point is not None
                and item.bounds is not None
                and item.bounds.contains(item.point)
            )
            if len(toggles) == 1:
                toggle = toggles[0]
                if (self.input_dispatch_count != dispatches or detail_state.generation < last
                        or detail_state.snapshot['pid'] != state.snapshot['pid']
                        or ui_state.snapshot['pid'] != state.snapshot['pid']):
                    raise SemanticGateClosed('enhancement detail owner changed while checking its name')
                blockers = self._blocking_rules(detail_state, 'enhancement/detail/intensify')
                if blockers:
                    if all(rule.blocker_id == 'loading' for rule in blockers):
                        last, matched = detail_state.generation, None
                        self._sleep(.08)
                        continue
                    raise SemanticGateClosed('enhancement detail is covered while checking its name')
                observed = self._enhancement_detail_ship_name(ui_state)
                if icon or mismatch is not None or observed != ship_name:
                    # Only the card has been clicked. The preceding ship's
                    # header can still be mounted. Never choose the tab or a
                    # material until the full expected name persists twice.
                    if detail_scene is None:
                        detail_scene = detail_state.scene_handle
                    if (detail_state.scene_handle != detail_scene
                            or detail_state.buttons_snapshot.get('error_count') != 0
                            or ui_state.skipped_count or ui_state.image_truncated
                            or ui_state.snapshot.get('text_truncated') is not False
                            or ui_state.snapshot.get('toggle_truncated') is not False
                            or ui_state.snapshot.get('error_count') != 0
                            or detail_state.buttons_snapshot.get('truncated') is not False):
                        raise EnhancementDetailMismatch(receipt, ship_name, observed, detail_state.generation)
                    generation = detail_state.generation
                    identity = (detail_state.scene_handle, toggle.checked, toggle.point, toggle.bounds, observed)
                    valid = observed == ship_name
                    if icon:
                        valid = en_dock.resolves(ui_state, observed, ship_name, icon)
                        if matched is None:
                            mismatch = EnhancementDetailMismatch(receipt, ship_name, observed, generation)
                    if not valid:
                        mismatch = EnhancementDetailMismatch(receipt, ship_name, observed, generation)
                        if matched is not None:
                            raise mismatch
                    elif generation > last:
                        if matched is not None and matched != identity:
                            raise SemanticGateClosed('enhancement detail tab changed after the name settled')
                        if matched is not None:
                            mismatch = None
                        matched = identity
                    last = generation
                    if mismatch is not None:
                        rechecks += 1
                        if rechecks >= 14:
                            raise mismatch
                        self._sleep(.08)
                        continue
                if not toggle.checked:
                    self._click_enhancement_tab(detail_state, toggle)
                preview = self._retry_transition_read(
                    self.enhancement_preview,
                    attempts=30,
                    interval_seconds=0.1,
                )
                if preview.target_name != observed or preview.materials:
                    raise SemanticGateClosed("enhancement target or selection changed on entry")
                return replace(receipt, detail_identity=(observed, icon)) if icon else receipt
            self._sleep(0.05)
        if mismatch is not None:
            raise mismatch
        raise SemanticGateClosed("ship enhancement tab did not become available")

    @staticmethod
    def _enhancement_detail_toggle(
        ui_state: UiState,
        *,
        name: str,
        path: str,
    ) -> ToggleState:
        if ui_state.method_mask & 0x1 == 0:
            raise SemanticGateClosed("typed Unity Toggle snapshot is incomplete")
        toggles = tuple(
            item
            for item in ui_state.toggles
            if item.name == name
            and item.path == path
            and item.active_in_hierarchy
            and item.active_and_enabled
            and item.interactable
            and item.bounds is not None
        )
        if len(toggles) != 1:
            raise SemanticGateClosed("enhancement detail toggle is incomplete")
        return toggles[0]

    def _wait_enhancement_detail_toggle(
        self,
        *,
        name: str,
        path: str,
        checked: Optional[bool] = None,
    ) -> Tuple[OracleState, UiState, ToggleState]:
        last_error: Optional[SemanticGateClosed] = None
        for attempt in range(30):
            try:
                state, ui_state = self._retirement_records()
                toggle = self._enhancement_detail_toggle(
                    ui_state, name=name, path=path
                )
                if checked is not None and toggle.checked is not checked:
                    raise SemanticGateClosed("enhancement detail toggle has not changed")
                return state, ui_state, toggle
            except SemanticGateClosed as exc:
                last_error = exc
                if attempt < 29:
                    self._sleep(0.05)
        raise SemanticGateClosed(
            "enhancement detail toggle did not stabilize"
        ) from last_error

    @staticmethod
    def _enhancement_detail_ship_name(
        ui_state: UiState,
    ) -> str:
        path = (
            "OverlayCamera/Overlay/UIMain/blur_panel/adapt/name/"
            "nameRect/name_mask/Text"
        )
        names = tuple(
            item.text.strip()
            for item in ui_state.texts
            if item.path == path
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
            and item.text.strip()
        )
        if len(names) != 1:
            raise SemanticGateClosed("enhancement detail ship identity is incomplete")
        return names[0]

    def _return_from_enhancement_detail_to_dock(self) -> ActionReceipt:
        """Leave the ship detail tab and prove the original Dock grid returns."""

        state = self.read_state()
        suffix = "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/back_btn"
        buttons = tuple(
            item
            for item in state.buttons
            if item.path.endswith(suffix) and item.name == "back_btn" and item.actionable
        )
        if len(buttons) != 1:
            raise SemanticGateClosed("enhancement detail back control is incomplete")
        target = buttons[0]
        assert target.point is not None and target.bounds is not None
        if self._blocking_rules(state, "enhancement/detail/back"):
            raise SemanticGateClosed("enhancement detail back input is blocked")
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed(
                "game activity changed before enhancement detail back input"
            )
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        receipt = ActionReceipt(
            semantic_id="enhancement/detail/back",
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )
        self._retry_transition_read(
            self._enhancement_dock_records,
            attempts=30,
            interval_seconds=0.1,
        )
        return receipt

    def set_enhancement_dock_candidate_favourite(
        self,
        position: int,
        ship_id: int,
        ship_name: str,
        level: int,
        enabled: bool,
    ) -> Tuple[ActionReceipt, ...]:
        """Set one exact Dock card's in-client common/favourite state.

        This is intentionally separate from the Dock scope toggle used by the
        task.  It gives live qualification a reversible way to seed and then
        restore a real favourite target without changing ALAS task control.
        """

        if not isinstance(enabled, bool):
            raise TypeError("enhancement candidate favourite must be boolean")
        receipts = [
            self.open_enhancement_dock_candidate(
                position, ship_id, ship_name, level
            )
        ]
        detail_path = (
            "OverlayCamera/Overlay/UIMain/blur_panel/adapt/left_length/frame/root/"
            "detail_toggle"
        )
        state, ui_state, detail = self._wait_enhancement_detail_toggle(
            name="detail_toggle", path=detail_path
        )
        if detail.checked is not True:
            receipts.append(
                self._click_exact_toggle(
                    state, detail, "enhancement/detail/tab"
                )
            )
        common_path = (
            "OverlayCamera/Overlay/UIMain/detail_container(Adapt)/detail_container/"
            "ShipDetailView(Clone)/common_toggle"
        )
        state, ui_state, common = self._wait_enhancement_detail_toggle(
            name="common_toggle", path=common_path
        )
        if self._enhancement_detail_ship_name(ui_state) != ship_name:
            raise SemanticGateClosed("enhancement detail ship changed")
        expected_sprite = "common_active" if enabled else "common_deactive"
        current_sprite = "common_active" if common.checked else "common_deactive"
        visible = tuple(
            item
            for item in ui_state.images
            if item.path == common_path + ("/on" if common.checked else "/off")
            and item.sprite == current_sprite
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
            and item.bounds is not None
        )
        if len(visible) != 1:
            raise SemanticGateClosed("enhancement candidate favourite state is incomplete")
        if common.checked != enabled:
            # The detail toggle exposes the control before its hit target is
            # ready on the live client.  Refresh the typed state once after
            # the panel has settled, then use its exact input point.
            self._sleep(0.2)
            state, ui_state, common = self._wait_enhancement_detail_toggle(
                name="common_toggle", path=common_path
            )
            if common.checked != enabled:
                if self._enhancement_detail_ship_name(ui_state) != ship_name:
                    raise SemanticGateClosed("enhancement detail ship changed")
                receipts.append(
                    self._click_exact_toggle(
                        state,
                        common,
                        "enhancement/detail/favourite/"
                        + ("on" if enabled else "off"),
                    )
                )
            _, after, common = self._wait_enhancement_detail_toggle(
                name="common_toggle", path=common_path, checked=enabled
            )
            after_visible = tuple(
                item
                for item in after.images
                if item.path == common_path + ("/on" if enabled else "/off")
                and item.sprite == expected_sprite
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
                and item.bounds is not None
            )
            if len(after_visible) != 1:
                raise SemanticGateClosed(
                    "enhancement candidate favourite did not change"
                )
        receipts.append(self._return_from_enhancement_detail_to_dock())
        return tuple(receipts)

    def _settled_rejected_enhancement(self, receipt, *, timeout_seconds=5.0):
        """Let the old in-battle toast leave before ALAS advances to another ship."""
        if (not isinstance(receipt, EnhancementRejectedReceipt)
                or receipt.confirmation.semantic_id != 'enhancement/confirm'
                or receipt.generation <= receipt.confirmation.generation):
            raise SemanticGateClosed('enhancement rejection has no confirmed order')
        deadline = self._monotonic() + timeout_seconds
        last, clear = receipt.generation, None
        dispatches = self.input_dispatch_count
        while self._monotonic() < deadline:
            state, ui = self._enhancement_records(same_generation=True)
            order = self._read_enhancement_order(state, ui, 'OverlayCamera/Overlay/UIMain/')
            if (state.generation < last or order.target_name != receipt.target_name
                    or order.materials != receipt.materials or order.attributes != receipt.attributes
                    or not order.material_protection_proven or ui.skipped_count
                    or self.input_dispatch_count != dispatches
                    or self._blocking_rules(state, 'enhancement/dock/back')):
                raise SemanticGateClosed('rejected enhancement changed before leaving its target')
            tips = _enhancement_tips(ui)
            if tips:
                if order.rejection_text != receipt.rejection_text:
                    raise SemanticGateClosed('unexpected tip after enhancement refusal')
                clear = None
            elif state.generation > last:
                if clear is not None:
                    return state
                clear = state.generation
            last = state.generation
            self._sleep(.12)
        raise SemanticGateClosed('prior enhancement rejection did not clear')

    def inherited_enhancement_selection(self):
        """Identify an intact preview only for a fresh restart, never for submission."""
        state, ui = self._enhancement_records(same_generation=True)
        root = 'OverlayCamera/Overlay/UIMain/'
        order = self._read_enhancement_order(state, ui, root)
        pid = self.fingerprint.expected_pid
        if (not pid or any(p.get('pid') != pid or p.get('package') != self.fingerprint.package
                           for p in (state.snapshot, state.buttons_snapshot, ui.snapshot))
                or not order.materials or not order.material_protection_proven
                or state.buttons_snapshot.get('truncated') is not False
                or state.buttons_snapshot.get('error_count') != 0 or ui.snapshot.get('error_count') != 0
                or ui.skipped_count or _enhancement_tips(ui)
                or self._blocking_rules(state, 'enhancement/dock/back')):
            raise SemanticGateClosed('inherited enhancement preview is incomplete')
        scene = 'UICamera/Canvas/UIMain/ShipMainScene(Clone)/main/character'
        header = root + 'blur_panel/'
        body = root + 'blur_panel(Adapt)/blur_panel/main/'
        paths = (scene, header + 'adapt/top/back_btn', body + 'ok_btn',
                 body + 'cancel_btn', body + 'select_btn')
        active = [b for b in state.buttons if b.active_in_hierarchy]
        if (any(b.path != scene and not b.path.startswith((header, body, root + 'ResPanel(Clone)/'))
                for b in active) or any(v.active_in_hierarchy and v.path.startswith('OverlayCamera/Overlay/')
                and v.path != 'OverlayCamera/Overlay/UIOverlay/FpsPanel'
                and not v.path.startswith((header, body, root + 'ResPanel(Clone)/', root + 'chat/'))
                for group in (ui.texts, ui.toggles, ui.images) for v in group)):
            raise SemanticGateClosed('another overlay covers the inherited enhancement preview')
        ids = []
        for path in paths:
            controls = [b for b in active if b.path == path]
            if (len(controls) != 1 or not controls[0].active_and_enabled
                    or path == paths[1] and not controls[0].actionable):
                raise SemanticGateClosed('inherited enhancement preview controls are incomplete')
            ids.append(controls[0].raw.get('instance_id'))
        if any(type(i) is not int or i == 0 for i in ids) or len(set(ids)) != len(ids):
            raise SemanticGateClosed('inherited enhancement preview identity is incomplete')
        return state.generation, (pid, state.scene_handle, tuple(ids), order.target_name,
                                  order.materials, order.attributes)

    def return_to_enhancement_dock(self, *, rejected=None) -> ActionReceipt:
        """Leave an accounted enhancement target and prove Dock recovery."""

        if rejected is not None:
            state = self._settled_rejected_enhancement(rejected)
        else:
            state, _ = self._enhancement_records()
        suffix = "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/back_btn"
        buttons = tuple(
            item
            for item in state.buttons
            if item.path.endswith(suffix) and item.name == "back_btn" and item.actionable
        )
        if len(buttons) != 1:
            raise SemanticGateClosed("enhancement back control is incomplete")
        target = buttons[0]
        assert target.point is not None and target.bounds is not None
        if self._blocking_rules(state, "enhancement/dock/back"):
            raise SemanticGateClosed("enhancement back input is blocked")
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("game activity changed before enhancement back input")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        receipt = ActionReceipt(
            semantic_id="enhancement/dock/back",
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )
        self._retry_transition_read(
            self._enhancement_dock_records,
            attempts=30,
            interval_seconds=0.1,
        )
        return receipt

    def reset_enhancement_dock(self) -> Tuple[ActionReceipt, ...]:
        """Restore ALAS's normal Dock filter after an enhancement task."""

        # The same native filter helper already resets every category. Do
        # not select Enhanceable first and reopen an animating second dialog.
        receipts = list(self.set_enhancement_dock_filter(None, enhanceable_only=False))
        favourite = self.set_enhancement_dock_favourite(False)
        if favourite is not None:
            receipts.append(favourite)
        return tuple(receipts)

    def _enhancement_records(self, *, same_generation=False) -> Tuple[OracleState, UiState]:
        """Read one coherent official enhancement-page slice."""

        last_error: Optional[SemanticGateClosed] = None
        for attempt in range(8):
            state = self.read_state()
            ui_state = self.read_ui_state(check_foreground=False) if same_generation else self.read_ui_state()
            if not state.generation <= ui_state.generation <= state.generation + (0 if same_generation else 2):
                last_error = SemanticGateClosed(
                    "enhancement button and UI snapshots are not coherent"
                )
            elif ui_state.method_mask & 0xF != 0xF:
                last_error = SemanticGateClosed(
                    "typed enhancement UI access is incomplete"
                )
            else:
                target_path = (
                    "OverlayCamera/Overlay/UIMain/blur_panel/adapt/name/"
                    "nameRect/name_mask/Text"
                )
                target = tuple(
                    item
                    for item in ui_state.texts
                    if item.path.endswith(target_path)
                    and item.active_in_hierarchy
                    and item.active_and_enabled
                    and not item.truncated
                    and item.text.strip()
                )
                toggle = tuple(
                    item
                    for item in ui_state.toggles
                    if item.name == "intensify_toggle"
                    and item.path.endswith(
                        "OverlayCamera/Overlay/UIMain/blur_panel/adapt/"
                        "left_length/frame/root/intensify_toggle"
                    )
                    and item.active_in_hierarchy
                    and item.active_and_enabled
                    and item.checked
                )
                title = tuple(
                    item
                    for item in ui_state.texts
                    if item.path.endswith(
                        "blur_panel(Adapt)/blur_panel/main/bg/"
                        "add_ship_panel/title/Image"
                    )
                    and item.active_in_hierarchy
                    and item.active_and_enabled
                )
                if (len(target) == len(toggle) == len(title) == 1
                        and not title[0].truncated
                        and ui_state.snapshot.get("text_truncated") is False
                        and ui_state.snapshot.get("toggle_truncated") is False
                        and _materials_title(ui_state, title[0].text)):
                    return state, ui_state
                last_error = SemanticGateClosed(
                    "official enhancement page identity is incomplete"
                )
            if attempt < 7:
                self._sleep(0.05)
        raise SemanticGateClosed(
            "enhancement snapshots did not stabilize"
        ) from last_error

    def enhancement_preview(self) -> EnhancementPreview:
        """Read target, attributes, and selected materials without consuming ships."""

        state, ui_state = self._enhancement_records()
        return self._read_enhancement_order(state, ui_state, "OverlayCamera/Overlay/UIMain/")

    def _read_enhancement_order(self, state, ui_state, root) -> EnhancementPreview:
        target_path = root + "blur_panel/adapt/name/nameRect/name_mask/Text"
        target = next(
            item.text.strip()
            for item in ui_state.texts
            if item.path.endswith(target_path)
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
            and item.text.strip()
        )
        attribute_root = root + "blur_panel(Adapt)/blur_panel/main/bg/property_panel/attrs/attr_"
        grouped: Dict[int, Dict[str, str]] = {}
        for item in ui_state.texts:
            if (
                not item.path.startswith(attribute_root)
                or not item.active_in_hierarchy
                or not item.active_and_enabled
                or item.truncated
            ):
                continue
            match = re.match(re.escape(attribute_root) + r"([0-9]+)/(.+)$", item.path)
            if match is None:
                continue
            index = int(match.group(1))
            suffix = match.group(2)
            keys = {
                "info/info_container/name": "name",
                "info/info_container/value": "current",
                "info/info_container/addition": "addition",
                "info/max_container/Text": "maximum",
                "exp_container/Text": "exp",
            }
            key = keys.get(suffix)
            if key is not None:
                grouped.setdefault(index, {})[key] = item.text.strip()
        attributes: List[EnhancementAttributeState] = []
        for index, values in sorted(grouped.items()):
            if set(values) != {"name", "current", "addition", "maximum", "exp"}:
                raise SemanticGateClosed("enhancement attribute row is incomplete")
            addition_match = re.fullmatch(r"\+([0-9]+)", values["addition"])
            if (
                addition_match is None
                or not values["current"].isdigit()
                or not values["maximum"].isdigit()
            ):
                raise SemanticGateClosed("enhancement attribute values are malformed")
            exp_current: Optional[int]
            exp_total: Optional[int]
            if values["exp"] == "MAX":
                exp_current = exp_total = None
            else:
                exp_match = re.fullmatch(r"([0-9]+)/([0-9]+)", values["exp"])
                if exp_match is None:
                    raise SemanticGateClosed("enhancement experience is malformed")
                exp_current, exp_total = map(int, exp_match.groups())
            attributes.append(
                EnhancementAttributeState(
                    index=index,
                    name=values["name"],
                    current=int(values["current"]),
                    maximum=int(values["maximum"]),
                    addition=int(addition_match.group(1)),
                    exp_current=exp_current,
                    exp_total=exp_total,
                )
            )
        if not attributes:
            raise SemanticGateClosed("enhancement attributes are absent")

        ship_root = root + "blur_panel(Adapt)/blur_panel/main/bg/add_ship_panel/ships/shiptpl"
        selected = tuple(
            button
            for button in state.buttons
            if re.fullmatch(re.escape(ship_root) + r"(?: \(([0-9]+)\))?", button.path)
            and button.name.startswith("shiptpl")
            and button.active_in_hierarchy
            and button.active_and_enabled
        )
        materials: List[EnhancementMaterialState] = []
        material_shapes: List[bool] = []
        for button in sorted(
            selected,
            key=lambda item: item.bounds.left if item.bounds is not None else 9999,
        ):
            suffix_match = re.fullmatch(
                re.escape(ship_root) + r"(?: \(([0-9]+)\))?", button.path
            )
            assert suffix_match is not None
            slot = 0 if suffix_match.group(1) is None else int(suffix_match.group(1))
            level = tuple(
                item
                for item in ui_state.texts
                if item.path == button.path + "/IconTpl/icon_bg/lv/Text"
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
                and item.text.isdigit()
            )
            # Unity keeps the material-slot Button objects active after the
            # official clear action.  The populated card identity is the
            # exact level Text plus rarity/icon Images, not the retained
            # parent Button alone.
            if not level:
                continue
            rarity = tuple(
                item
                for item in ui_state.images
                if item.path == button.path + "/IconTpl/icon_bg"
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
            )
            icon = tuple(
                item
                for item in ui_state.images
                if item.path == button.path + "/IconTpl/icon_bg/icon"
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
                and item.sprite
            )
            if len(level) != 1 or len(rarity) != 1 or len(icon) != 1:
                raise SemanticGateClosed("enhancement material identity is incomplete")
            child_images = tuple(
                item
                for item in ui_state.images
                if item.path.startswith(button.path + "/")
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
            )
            exact_signatures = {
                "/IconTpl/icon_bg/lv/lv_bg": "bg_lv",
                "/IconTpl/icon_bg/frame": "frame",
                "/IconTpl/bg": "white_dot",
                "/IconTpl": "white_dot",
                "/add": "sucai_butten",
            }
            observed_exact = {
                suffix: tuple(
                    item
                    for item in child_images
                    if item.path == button.path + suffix
                    and item.sprite == expected_sprite
                )
                for suffix, expected_sprite in exact_signatures.items()
            }
            star_background = tuple(
                item
                for item in child_images
                if re.fullmatch(
                    re.escape(button.path)
                    + r"/IconTpl/icon_bg/stars/startpl(?:\(Clone\))?",
                    item.path,
                )
                and item.sprite == "star_bg"
            )
            stars = tuple(
                item
                for item in child_images
                if re.fullmatch(
                    re.escape(button.path)
                    + r"/IconTpl/icon_bg/stars/startpl(?:\(Clone\))?/star",
                    item.path,
                )
                and item.sprite == "star"
            )
            allowed_paths = {button.path + suffix for suffix in exact_signatures} | {
                button.path + "/IconTpl/icon_bg",
                button.path + "/IconTpl/icon_bg/icon",
            }
            unexpected = tuple(
                item
                for item in child_images
                if item.path not in allowed_paths
                and item not in star_background
                and item not in stars
            )
            material_shapes.append(
                rarity[0].sprite == "bg1"
                and int(level[0].text) == 1
                and all(len(matches) == 1 for matches in observed_exact.values())
                and len(star_background) == 1
                and len(stars) == 1
                and not unexpected
            )
            materials.append(
                EnhancementMaterialState(
                    slot=slot,
                    level=int(level[0].text),
                    rarity_sprite=rarity[0].sprite,
                    ship_sprite=icon[0].sprite,
                )
            )
        source_complete = bool(
            not ui_state.image_truncated
            and ui_state.image_source_count is not None
            and ui_state.image_source_capacity is not None
            and ui_state.image_source_count <= ui_state.image_source_capacity
        )
        tips = _enhancement_tips(ui_state)
        rejection_text = (
            tips[0].text if len(tips) == 1 and not tips[0].truncated
            and tips[0].text in (("She's currently in battle!", "<color=white>She's currently in battle!</color>")
                                 if self.fingerprint.package == en_inventory.EN else
                                 ("该角色正在作战中！", "<color=white>该角色正在作战中！</color>"))
            else None
        )
        # A complete source enumeration plus a closed card-child whitelist
        # turns icon absence into positive evidence: any lock, favourite,
        # equipment, or other overlay adds an unexpected active child Image.
        return EnhancementPreview(
            generation=max(state.generation, ui_state.generation),
            target_name=target,
            attributes=tuple(attributes),
            materials=tuple(materials),
            image_snapshot_truncated=ui_state.image_truncated,
            material_protection_proven=bool(
                materials and source_complete and all(material_shapes)
            ),
            image_source_count=ui_state.image_source_count,
            image_source_capacity=ui_state.image_source_capacity,
            rejection_text=rejection_text,
        )

    def inherited_en_enhancement_reward(self, state, ui):
        """Identify the settled reward above an empty enhancement page, without input."""
        origin = "UICamera/Canvas/UIOrigin/"
        if (self.fingerprint.package != en_inventory.EN or not en_inventory.english(ui)
                or state.generation != ui.generation or state.snapshot.get("pid") != ui.snapshot.get("pid")
                or ui.skipped_count or ui.image_truncated or ui.snapshot.get('text_truncated') is not False
                or ui.snapshot.get('toggle_truncated') is not False or ui.method_mask & 0xF != 0xF
                or self._blocking_rules(state, "enhancement/equipment/reward/close")):
            return None
        tabs = [t for t in ui.toggles if t.active_in_hierarchy and t.active_and_enabled
                and t.path == origin + "blur_panel/adapt/left_length/frame/root/intensify_toggle"]
        close = [b for b in state.buttons if b.active_in_hierarchy
                 and b.path == 'OverlayCamera/Overlay/UIMain/AwardInfoUI(Clone)/items/close']
        if len(tabs) != 1 or not tabs[0].checked or len(close) != 1 or not close[0].actionable:
            return None

        def labels(path):
            return [t.text.strip() for t in ui.texts if t.active_in_hierarchy and t.active_and_enabled
                    and t.path == origin + path and not t.truncated and t.text.strip()]

        titles = labels("blur_panel(Adapt)/blur_panel/main/bg/add_ship_panel/title/Image")
        if (len(titles) != 1 or not _materials_title(ui, titles[0])
                or len(labels("blur_panel/adapt/name/nameRect/name_mask/Text")) != 1):
            return None
        order = self._read_enhancement_order(state, ui, origin)
        reward = self._retirement_reward_state((state, ui))
        if (order.materials or order.rejection_text or any(a.addition for a in order.attributes)
                or len(reward.rewards) != 1 or reward.rewards[0][0] != 'Coins'):
            return None
        return state.scene_handle, order.target_name, order.attributes, reward.rewards

    def _temporary_ship_warning(self, state, ui):
        """Identify the client-specific warning over a populated enhancement order."""
        warning = _TEMPORARY_WARNINGS.get(self.fingerprint.package)
        if warning is None or ui.snapshot.get("package") != self.fingerprint.package:
            return None
        modal = "OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/"
        origin = "UICamera/Canvas/UIOrigin/"

        def labels(path):
            return [t.text for t in ui.texts if t.path == path and t.active_in_hierarchy
                    and t.active_and_enabled and not t.truncated and t.bounds is not None]

        if labels(modal + "msg_panel/content") != [warning]:
            return None
        names = labels(origin + "blur_panel/adapt/name/nameRect/name_mask/Text")
        titles = labels(origin + "blur_panel(Adapt)/blur_panel/main/bg/add_ship_panel/title/Image")
        english = en_inventory.english(ui)
        if (state.generation != ui.generation or ui.skipped_count or ui.image_truncated
                or ui.snapshot.get("text_truncated") is not False or ui.method_mask & 0xF != 0xF
                or ui.snapshot.get("toggle_truncated") is not False
                or ui.snapshot.get("pid") != state.snapshot.get("pid")
                or len(names) != 1 or not names[0].strip()
                or len(titles) != 1 or not _materials_title(ui, titles[0])
                or (english and labels(modal + 'top/bg/infomation/title') != ['Info'])
                or [t.checked for t in ui.toggles if t.path == origin +
                    "blur_panel/adapt/left_length/frame/root/intensify_toggle"
                    and t.active_in_hierarchy and t.active_and_enabled] != [True]):
            raise SemanticGateClosed("临时角色强化预览不完整，未处理")
        if sum(b.active_in_hierarchy and b.path.startswith(modal + 'button_container/')
               for b in state.buttons) != 2:
            raise SemanticGateClosed("临时角色强化选项数量不符，未处理")
        choices = []
        for index, label, sprite in ((1, "Confirm" if english else "确 定", "btn_big_blue"),
                                     (2, "Cancel" if english else "取 消", "btn_big_grey")):
            path = modal + f"button_container/custom_button_{index}(Clone)"
            buttons = [b for b in state.buttons if b.path == path]
            if (len(buttons) != 1 or not buttons[0].actionable
                    or labels(path + "/pic") != [label]
                    or [(i.sprite, i.bounds) for i in ui.images if i.path == path and i.active_in_hierarchy
                        and i.active_and_enabled and not i.truncated] != [(sprite, buttons[0].bounds)]):
                raise SemanticGateClosed("临时角色强化按钮无法核实，未处理")
            choices.append(buttons[0])
        order = self._read_enhancement_order(state, ui, origin)
        if not order.materials or not order.material_protection_proven:
            raise SemanticGateClosed("临时角色强化材料无法核实，未处理")
        return order, choices

    def _temporary_ship_frame(self):
        for _ in range(8):
            state, ui = self.read_state(), self.read_ui_state()
            if state.generation == ui.generation:
                return state, self._temporary_ship_warning(state, ui)
            self._sleep(0.05)
        raise SemanticGateClosed("无法核对临时角色强化界面的帧，未处理")

    def temporary_ship_warning_visible(self):
        return self._temporary_ship_frame()[1] is not None

    def _confirm_temporary_ship(self, selected, confirmation):
        # Native _enhance_choose handles this modal only in the current
        # recommendation. A prior session's dialog never reaches this edge.
        state, warning = self._temporary_ship_frame()
        if warning is None:
            raise SemanticGateClosed("临时角色强化提示已变化，未确认")
        order, (confirm, cancel) = warning
        if (confirmation.semantic_id != "enhancement/confirm"
                or not selected.generation <= confirmation.generation < state.generation
                or not self.fingerprint.expected_pid or state.snapshot.get("pid") != self.fingerprint.expected_pid
                or order.target_name != selected.target_name or order.materials != selected.materials
                or order.attributes != selected.attributes or order.rejection_text
                or not selected.material_protection_proven
                or any(m.level != 1 or m.rarity_sprite != "bg1" for m in order.materials)):
            raise SemanticGateClosed("临时角色强化订单或进程已变化，未确认")
        semantic_id = "enhancement/temporary/confirm"
        point = confirm.point
        if (not 0 <= round(point.x) < self.fingerprint.width
                or not 0 <= round(point.y) < self.fingerprint.height
                or cancel.bounds.contains(point)
                or any(b is not confirm and b.actionable and b.bounds.contains(point) for b in state.buttons)
                or any(r.path_fragment != "/Msgbox(Clone)/" for r in self._blocking_rules(state, semantic_id))
                or self._foreground_component() != self.fingerprint.component):
            raise SemanticGateClosed("临时角色强化确认被遮挡或前台变化")
        self._tap(round(point.x), round(point.y))
        return ActionReceipt(semantic_id, state.generation, point, confirm.bounds, confirm.path)

    def _click_enhancement_control(
        self, semantic_id: str, name: str, sprite: str, *, expected=None, detail_identity=None
    ) -> ActionReceipt:
        # Only the observation can be repeated. Keep the actual input
        # outside the alignment loop, including when the backend raises.
        owner = None
        waiting = False
        for attempt in range(32):
            if attempt:
                if attempt >= 8 and not waiting:
                    raise SemanticGateClosed('enhancement control layers disagree')
                self._sleep(.1)
            state, button, image, refresh = self._enhancement_control_frame(
                semantic_id, name, sprite, expected, detail_identity)
            current = (state.snapshot['pid'], state.scene_handle, button.raw.get('instance_id'),
                       self.input_dispatch_count)
            if owner is not None and (current != owner or state.generation < prior_generation):
                raise SemanticGateClosed('enhancement control changed while its layers settled')
            if refresh is None and image.bounds.contains(button.point) and (
                    owner is None or state.generation > prior_generation):
                break
            if (expected is None or not current[2] or type(current[2]) is not int):
                raise SemanticGateClosed("enhancement control layers disagree")
            if refresh is not None:
                waiting = True
                expected = refresh
            owner, prior_generation = current, state.generation
        else:
            raise SemanticGateClosed("enhancement control did not settle before input")
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("game activity changed before enhancement input")
        self._tap(int(round(button.point.x)), int(round(button.point.y)))
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("game activity changed after enhancement input")
        return ActionReceipt(semantic_id, state.generation, button.point, button.bounds, button.path)

    def _enhancement_control_frame(self, semantic_id, name, sprite, expected, detail_identity=None):
        state, ui_state = self._enhancement_records(same_generation=True)
        if detail_identity is not None and (
                expected is None or expected.target_name != detail_identity[0]
                or not en_dock.complete(state, ui_state) or not en_dock.matches_detail(ui_state, *detail_identity)):
            raise SemanticGateClosed("enhancement target no longer matches the verified Dock portrait")
        refresh = None
        if expected is not None:
            current = self._read_enhancement_order(state, ui_state, 'OverlayCamera/Overlay/UIMain/')
            changed = current.attributes != expected.attributes
            covered = bool(_enhancement_tips(ui_state))
            if (current.generation < expected.generation or current.target_name != expected.target_name
                    or current.materials != expected.materials
                    or (current.materials and not current.material_protection_proven)
                    or ui_state.skipped_count or ui_state.image_truncated):
                raise SemanticGateClosed('enhancement order changed or is covered before input')
            if changed or covered:
                # Only a new, material-free recommendation may wait for a
                # resolved order. Never reinterpret a pending confirmation.
                if (semantic_id != 'enhancement/recommend' or current.materials
                        or current.rejection_text or expected.rejection_text
                        or (changed and (current.generation == expected.generation
                                         or not _full_stat_label_settled(expected.attributes, current.attributes)))):
                    raise SemanticGateClosed('enhancement order changed or is covered before input')
                refresh = current
        path = "OverlayCamera/Overlay/UIMain/blur_panel(Adapt)/blur_panel/main/" + name
        buttons = tuple(
            item
            for item in state.buttons
            if item.name == name
            and item.path == path
            and item.active_in_hierarchy
            and item.active_and_enabled
            and item.interactable
            and item.point is not None
            and item.bounds is not None
            and item.bounds.contains(item.point)
        )
        images = tuple(
            item
            for item in ui_state.images
            if item.name == name
            and item.path == path
            and item.sprite == sprite
            and item.active_in_hierarchy
            and item.active_and_enabled
            and item.raycast_target
            and item.bounds is not None
        )
        if len(buttons) != 1 or len(images) != 1:
            raise SemanticGateClosed("enhancement control identity is incomplete")
        button = buttons[0]
        assert button.point is not None and button.bounds is not None
        # These controls may omit optional raycast metadata on the qualified
        # client. An explicit negative result or a known overlay still closes
        # this action boundary; the underlying panel can remain mounted.
        if button.raycast_top is False or images[0].raycast_top is False:
            raise SemanticGateClosed("enhancement control is obscured")
        if self._blocking_rules(state, semantic_id):
            raise SemanticGateClosed("enhancement control is blocked")
        return state, button, images[0], refresh

    def recommend_enhancement_materials(
        self, timeout_seconds: float = 5.0
    ) -> EnhancementPreview:
        """Ask the official client to select materials, without confirming."""

        if timeout_seconds <= 0:
            raise ValueError("enhancement timeout must be positive")
        if self.enhancement_preview().materials:
            raise SemanticGateClosed("enhancement recommendation requires empty slots")
        self._click_enhancement_control(
            "enhancement/recommend", "select_btn", "recommand"
        )
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            try:
                preview = self.enhancement_preview()
            except SemanticGateClosed:
                preview = None
            if preview is not None and preview.materials:
                return preview
            self._sleep(0.05)
        raise SemanticGateClosed(
            "official enhancement recommendation found no material"
        )

    def clear_enhancement_materials(
        self, timeout_seconds: float = 5.0
    ) -> ActionReceipt:
        """Clear a recommendation and prove that no material was consumed."""

        if timeout_seconds <= 0:
            raise ValueError("enhancement timeout must be positive")
        if not self.enhancement_preview().materials:
            raise SemanticGateClosed("enhancement material slots are already empty")
        receipt = self._click_enhancement_control(
            "enhancement/clear", "cancel_btn", "qingkong_butten"
        )
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            try:
                preview = self.enhancement_preview()
            except SemanticGateClosed:
                preview = None
            if preview is not None and not preview.materials:
                return receipt
            self._sleep(0.05)
        raise SemanticGateClosed("enhancement materials did not clear")

    def enhance_with_official_recommendation(
        self, timeout_seconds: float = 5.0, *, preserve_equipment: bool = True,
        detail_identity: Optional[Tuple[str, str]] = None,
    ) -> Union[EnhancementExecutionReceipt, EnhancementNoMaterialReceipt, EnhancementRejectedReceipt]:
        """Use the official recommendation and confirm one protected enhancement.

        No material is a successful skip. Any incomplete card, non-level-1 or
        non-N material, unknown overlay, target change, or attribute mismatch
        closes the gate before another destructive input can be sent.
        """

        if timeout_seconds <= 0:
            raise ValueError("enhancement timeout must be positive")
        if type(preserve_equipment) is not bool:
            raise TypeError('enhancement equipment policy must be boolean')
        initial = self.enhancement_preview()
        if initial.materials:
            raise SemanticGateClosed("official enhancement requires empty slots")
        recommendation = self._click_enhancement_control(
            "enhancement/recommend", "select_btn", "recommand", expected=initial, detail_identity=detail_identity
        )
        deadline = time.monotonic() + timeout_seconds
        selected: Optional[EnhancementPreview] = None
        last_stable = initial
        while time.monotonic() < deadline:
            try:
                preview = self.enhancement_preview()
            except SemanticGateClosed:
                preview = None
            if preview is not None:
                last_stable = preview
                if preview.materials:
                    selected = preview
                    break
            self._sleep(0.05)
        if selected is None:
            if last_stable.target_name != initial.target_name or last_stable.materials:
                raise SemanticGateClosed(
                    "official enhancement no-material state is incoherent"
                )
            return EnhancementNoMaterialReceipt(
                generation=last_stable.generation,
                target_name=last_stable.target_name,
                recommendation=recommendation,
            )
        initial_attributes = {item.index: item for item in initial.attributes}

        def partial_experience_gain(item: EnhancementAttributeState) -> int:
            before = initial_attributes.get(item.index)
            if (before is None or item.addition != 0
                    or item.name != before.name or item.current != before.current
                    or item.maximum != before.maximum
                    or item.exp_total is None or item.exp_total != before.exp_total
                    or item.exp_current is None or before.exp_current is None
                    or not 0 <= before.exp_current < item.exp_current < item.exp_total):
                return 0
            return item.exp_current - before.exp_current

        materials_safe = bool(
            selected.material_protection_proven
            and all(
                material.level == 1 and material.rarity_sprite == "bg1"
                for material in selected.materials
            )
            and any(attribute.addition > 0 or partial_experience_gain(attribute) > 0
                    for attribute in selected.attributes)
        )
        if selected.target_name != initial.target_name:
            raise SemanticGateClosed("enhancement target changed during recommendation")
        if not materials_safe:
            try:
                self.clear_enhancement_materials(timeout_seconds=timeout_seconds)
            finally:
                raise SemanticGateClosed(
                    "official enhancement recommendation is not consumption-safe"
                )
        if selected.rejection_text is not None:
            raise SemanticGateClosed("enhancement has an unexpired prior rejection")
        confirmation = self._click_enhancement_control(
            "enhancement/confirm", "ok_btn", "qianghua_butten", expected=selected, detail_identity=detail_identity
        )

        def result_gain(preview: EnhancementPreview) -> Optional[int]:
            """Return the exact observed gain once the client has settled."""

            if preview.target_name != selected.target_name:
                return None
            before_by_index = {item.index: item for item in selected.attributes}
            after_by_index = {item.index: item for item in preview.attributes}
            if before_by_index.keys() != after_by_index.keys():
                return None
            gain = 0
            for index, before in before_by_index.items():
                after = after_by_index[index]
                expected = min(before.maximum, before.current + before.addition)
                if (
                    after.name != before.name
                    or after.maximum != before.maximum
                    or after.current != expected
                    or after.addition != 0
                ):
                    return None
                gain += after.current - before.current
                experience_gain = partial_experience_gain(before)
                if experience_gain:
                    if (after.exp_current != before.exp_current
                            or after.exp_total != before.exp_total):
                        return None
                    gain += experience_gain
            return gain if gain > 0 else None

        deadline = time.monotonic() + timeout_seconds
        completed: Optional[EnhancementPreview] = None
        temporary_confirmation = None
        equipment_result: Optional[
            Tuple[Tuple[Tuple[int, int], ...], Tuple[ActionReceipt, ...]]
        ] = None
        equipment_disassembled = False
        equipment_rewards = ()

        def finish_equipment():
            nonlocal equipment_disassembled, equipment_rewards
            if preserve_equipment:
                return self._finish_enhancement_equipment_preservation(
                    timeout_seconds=max(timeout_seconds, 30.0))
            quantities, actions, equipment_rewards = self._finish_dock_equipment_disassembly(
                owner='enhancement', timeout_seconds=max(timeout_seconds, 30.0))
            equipment_disassembled = bool(quantities)
            return quantities, actions

        while time.monotonic() < deadline:
            try:
                preview = self.enhancement_preview()
            except SemanticGateClosed:
                preview = None
            if preview is not None and preview.rejection_text is not None:
                if (preview.generation > confirmation.generation
                        and preview.target_name == selected.target_name
                        and preview.materials == selected.materials
                        and preview.attributes == selected.attributes):
                    return EnhancementRejectedReceipt(
                        generation=preview.generation,
                        target_name=preview.target_name,
                        confirmation=confirmation,
                        rejection_text=preview.rejection_text,
                        materials=preview.materials,
                        attributes=preview.attributes,
                    )
                raise SemanticGateClosed("enhancement rejection does not prove an unchanged order")
            # The live client clears its material slots one observer frame
            # before applying the corresponding attribute values.  Do not
            # mistake that transitional empty panel for the completed order.
            if (
                preview is not None
                and not preview.materials
                and result_gain(preview) is not None
            ):
                completed = preview
                break
            if preview is not None:
                # This remains the known enhancement panel, so avoid mixing
                # in a second page probe while its rows are still animating.
                self._sleep(0.05)
                continue
            state, ui_state = self._retirement_records()
            warning = _TEMPORARY_WARNINGS.get(self.fingerprint.package)
            if (warning is not None
                    and temporary_confirmation is None
                    and any(t.path == "OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/msg_panel/content"
                            and t.active_in_hierarchy and t.text == warning
                            for t in ui_state.texts)):
                temporary_confirmation = self._confirm_temporary_ship(selected, confirmation)
                deadline = time.monotonic() + timeout_seconds
                continue
            active_paths = tuple(
                item.path
                for item in state.buttons
                if item.active_in_hierarchy and item.active_and_enabled
            )
            equipment_visible = any(
                path.endswith("ResolveEquipmentUI(Clone)/main/cancel_btn")
                for path in active_paths
            )
            preserve_visible = bool(
                self._active_retirement_texts(
                    ui_state,
                    "Msgbox(Clone)/window/msg_panel/content",
                    "不进行任何操作，所有装备会放入"
                    "<color=#5f984d>仓库</color>\n是否退出？",
                )
            )
            if equipment_visible or preserve_visible:
                # The stock client's equipment-resolution handoff is visibly
                # slower than recommendation/confirmation (and has exceeded
                # the five-second transaction window on the live client).
                # It is an already-confirmed order at this point, so wait for
                # its normal preservation exit rather than misclassifying the
                # completed enhancement as retryable.
                equipment_result = finish_equipment()
                # Empty slots can precede the last increment of a stat even
                # after the equipment dialog is gone. Never reopen the order
                # or repeat equipment input while the values settle.
                settle_deadline = time.monotonic() + timeout_seconds
                while True:
                    completed = self.enhancement_preview()
                    if completed.materials:
                        raise SemanticGateClosed(
                            "enhancement material slots remained populated"
                        )
                    if completed.target_name != selected.target_name or completed.rejection_text:
                        raise SemanticGateClosed("enhancement result owner changed after equipment")
                    if completed.generation > confirmation.generation and result_gain(completed) is not None:
                        break
                    if time.monotonic() >= settle_deadline:
                        def stats(order):
                            return [(a.index, a.current, a.maximum, a.addition, a.exp_current, a.exp_total)
                                    for a in order.attributes]
                        raise SemanticGateClosed(
                            "enhancement attribute result does not match the preview; do not retry. "
                            f"素材栏已清空，建议数量 {len(selected.materials)}，"
                            f"临时角色已确认 {temporary_confirmation is not None}，"
                            f"预览 {stats(selected)}，结果 {stats(completed)}"
                        )
                    self._sleep(0.05)
                break
            self._sleep(0.05)
        if completed is None:
            raise SemanticGateClosed(
                "official enhancement result was not observed; do not retry"
            )
        if temporary_confirmation and completed.generation <= temporary_confirmation.generation:
            raise SemanticGateClosed("临时角色强化结果未更新，禁止重试")
        observed_gain = result_gain(completed)
        if observed_gain is None:
            raise SemanticGateClosed(
                "enhancement attribute result does not match the preview"
            )
        if equipment_result is None:
            equipment_result = finish_equipment()
        equipment_quantities, equipment_actions = equipment_result
        return EnhancementExecutionReceipt(
            target_name=completed.target_name,
            materials=selected.materials,
            attributes_before=selected.attributes,
            attributes_after=completed.attributes,
            confirmation=confirmation,
            equipment_quantities=equipment_quantities,
            equipment_actions=equipment_actions,
            equipment_preserved=preserve_equipment,
            equipment_policy='preserve' if preserve_equipment else 'disassemble',
            equipment_disassembled=equipment_disassembled,
            equipment_rewards=equipment_rewards,
            generation_after=completed.generation,
            temporary_confirmation=temporary_confirmation,
        )

    def _finish_enhancement_equipment_preservation(
        self, timeout_seconds: float
    ) -> Tuple[Tuple[Tuple[int, int], ...], Tuple[ActionReceipt, ...]]:
        """Preserve every piece of equipment after material consumption."""

        deadline = self._monotonic() + timeout_seconds
        actions: List[ActionReceipt] = []
        quantities: Optional[Tuple[Tuple[int, int], ...]] = None
        clean_samples = 0
        awaiting_preserve_completion = False
        while self._monotonic() < deadline:
            state, ui_state = self._retirement_records()
            active_paths = tuple(
                item.path
                for item in state.buttons
                if item.active_in_hierarchy and item.active_and_enabled
            )
            preserve_message = self._active_retirement_texts(
                ui_state,
                "Msgbox(Clone)/window/msg_panel/content",
                "不进行任何操作，所有装备会放入<color=#5f984d>仓库</color>\n是否退出？",
            )
            if preserve_message:
                actions.append(
                    self._click_retirement_button(
                        "enhancement/equipment/preserve/confirm",
                        "Msgbox(Clone)/window/button_container/custom_button_1(Clone)",
                        identity_text_suffix=("Msgbox(Clone)/window/msg_panel/content"),
                        identity_text=(
                            "不进行任何操作，所有装备会放入"
                            "<color=#5f984d>仓库</color>\n是否退出？"
                        ),
                    )
                )
                awaiting_preserve_completion = True
                clean_samples = 0
                self._sleep(0.2)
                continue
            if any("Msgbox(Clone)" in path for path in active_paths):
                raise SemanticGateClosed(
                    "unknown dialog interrupted enhancement equipment handling"
                )
            if awaiting_preserve_completion:
                # The resolve panel can remain reported for one observer
                # generation behind the preservation prompt.  Once its
                # affirmative exit is sent, only accept the settled
                # enhancement panel; do not issue a second cancellation.
                try:
                    preview = self.enhancement_preview()
                except SemanticGateClosed:
                    preview = None
                if preview is not None and not preview.materials:
                    clean_samples += 1
                    if clean_samples >= 3:
                        return quantities or (), tuple(actions)
                else:
                    clean_samples = 0
                self._sleep(0.2)
                continue
            if any(
                path.endswith("ResolveEquipmentUI(Clone)/main/cancel_btn")
                for path in active_paths
            ):
                equipment = self._retirement_equipment_state()
                if quantities is None:
                    quantities = equipment.item_quantities
                elif quantities != equipment.item_quantities:
                    raise SemanticGateClosed("enhancement equipment quantities changed")
                if equipment.selected_slots:
                    if not equipment.all_checked or set(equipment.selected_slots) != {
                        slot for slot, _ in equipment.item_quantities
                    }:
                        raise SemanticGateClosed(
                            "equipment preservation requires exact all-selection"
                        )
                    actions.append(
                        self._click_retirement_button(
                            "enhancement/equipment/deselect-all",
                            "ResolveEquipmentUI(Clone)/main/options/ALL",
                            identity_text_suffix=(
                                "ResolveEquipmentUI(Clone)/main/options/ALL/Label"
                            ),
                            identity_text="全部",
                        )
                    )
                else:
                    actions.append(
                        self._click_retirement_button(
                            "enhancement/equipment/cancel-disassembly",
                            "ResolveEquipmentUI(Clone)/main/cancel_btn",
                            identity_text_suffix=(
                                "ResolveEquipmentUI(Clone)/main/cancel_btn/Image"
                            ),
                            identity_text="取 消",
                        )
                    )
                    awaiting_preserve_completion = True
                clean_samples = 0
                self._sleep(0.2)
                continue
            try:
                preview = self.enhancement_preview()
            except SemanticGateClosed:
                preview = None
            if preview is not None and not preview.materials:
                clean_samples += 1
                if clean_samples >= 3:
                    return quantities or (), tuple(actions)
            else:
                clean_samples = 0
            self._sleep(0.2)
        raise SemanticGateClosed(
            "enhancement equipment preservation did not complete; do not retry"
        )
