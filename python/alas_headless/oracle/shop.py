"""Shop for the typed ALAS boundary."""

from __future__ import annotations

import re
from typing import Optional, Tuple
from .contracts import (
    ActionReceipt,
    GeneralShopItemState,
    ImageState,
    OracleState,
    Point,
    TextState,
    UiState,
)
from .errors import SemanticReadUnavailable
from .errors import SemanticGateClosed, SemanticInputBlocked
from . import en_inventory, en_items
from .guild_shop import ROOT, UNDERLAY, GuildShopOracle, guild_fixed_offer, guild_item_name


# shop_template 60000 -> item_data_statistics 40000. A daily free gift
# and a paid weekly pack are both different offers.
_WEEKLY_SUPPLIES = {
    "com.bilibili.azurlane": ("每周免费礼包", ("0", "免费")),
    "com.YoStarEN.AzurLane": ("Weekly Free Supplies Pack", ("0", "Free")),
}


class ShopOracle(GuildShopOracle):
    """Shop operations sharing the oracle frame and input boundary."""

    def _shop_label(self, text):
        if self.fingerprint.package != "com.YoStarEN.AzurLane":
            return text
        return {"Supply": "补给商店", "Monthly": "月度商店", "Shop": "军火",
                "Merit": "军需", "Guild": "舰队", "META": "META", "Prize": "奖券",
                "Core (Ltd.)": "核心限定", "Core (Mo.)": "核心月度",
                "Medal": "勋章", "Proto": "原型"}.get(text, "")

    def academy_munitions_available(self) -> bool:
        if not self.academy_page_visible():
            return False
        state = self.read_state()
        matches = self._matches(state, "academy/munitions")
        if len(matches) != 1:
            return False
        target = matches[0]
        return bool(
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.raycast_top is None
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
            and not self._blocking_rules(state, "academy/munitions")
        )

    def munitions_page_visible(self) -> bool:
        """Identify the exact post-2025 Supply Shop surface."""

        # Live tab admission can straddle Button/UI publication. Re-acquire a
        # complete coherent view before input; immutable leased frames retain
        # one attempt through the existing transition-read override.
        return self._retry_transition_read(self._munitions_page_visible_once)

    def _munitions_page_visible_once(self) -> bool:
        state = self.read_state()
        ui_state = self.read_ui_state()
        return self._munitions_page_visible_from_states(state, ui_state)

    def _munitions_page_visible_from_states(self, state: OracleState, ui_state: UiState) -> bool:
        if (
            ui_state.generation < state.generation
            or ui_state.generation > state.generation + 2
        ):
            raise SemanticGateClosed("shop snapshots are not coherent")
        controls = {
            "closeBtn": "buttonList/top/closeBtn",
            "homeBtn": "buttonList/top/homeBtn",
        }
        for name, suffix in controls.items():
            matches = tuple(
                button
                for button in state.buttons
                if button.name == name
                and button.path.endswith(suffix)
                and button.active_in_hierarchy
                and button.active_and_enabled
                and button.bounds is not None
            )
            if len(matches) != 1:
                return False
        title = tuple(
            text
            for text in ui_state.texts
            if text.path.endswith("buttonList/top/title/Text")
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
            and text.text.strip() == ("Shop" if self.fingerprint.package == "com.YoStarEN.AzurLane" else "商店")
        )
        slots = tuple(
            button
            for button in state.buttons
            if re.fullmatch(r"[0-9]+", button.name)
            and re.search(
                r"ShopSupplyShopUI\(Clone\)/scroll/content/[0-9]+$",
                button.path,
            )
            and button.active_in_hierarchy
            and button.active_and_enabled
            and button.bounds is not None
        )
        slot_indexes = sorted(int(button.name) for button in slots)
        return bool(
            len(title) == 1
            and len(slot_indexes) >= 10
            and len(slot_indexes) % 5 == 0
            and slot_indexes == list(range(len(slot_indexes)))
        )

    def recommendation_shop_visible(self) -> bool:
        """Identify the exact top-level post-2025 Shop shell."""

        return self._retry_transition_read(self._recommendation_shop_visible_once)

    def _recommendation_shop_visible_once(self) -> bool:
        state = self.read_state()
        ui_state = self.read_ui_state()
        return self._recommendation_shop_visible_from_states(state, ui_state)

    def _recommendation_shop_visible_from_states(
        self, state: OracleState, ui_state: UiState
    ) -> bool:
        """Check the Shop shell from one coherent Button/UI frame pair."""

        if not state.generation <= ui_state.generation <= state.generation + 2:
            raise SemanticGateClosed("shop shell snapshots are not coherent")
        controls = tuple(
            button
            for button in state.buttons
            if button.name in ("homeBtn", "closeBtn")
            and button.path.endswith("buttonList/top/" + button.name)
            and button.active_in_hierarchy
            and button.active_and_enabled
            and button.bounds is not None
        )
        title = tuple(
            text
            for text in ui_state.texts
            if text.path.endswith("buttonList/top/title/Text")
            and text.text.strip() == ("Shop" if self.fingerprint.package == "com.YoStarEN.AzurLane" else "商店")
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
        )
        gift = self._toggle_matches(ui_state, "shop/gift-pack")
        return len(controls) == 2 and len(title) == 1 and len(gift) == 1

    def click_recommendation_shop_home(self) -> ActionReceipt:
        """Leave the exact Shop shell through its top home control."""

        state = self.read_state()
        ui_state = self.read_ui_state()
        if not state.generation <= ui_state.generation <= state.generation + 2:
            raise SemanticGateClosed("shop home snapshots are not coherent")
        if not self._recommendation_shop_visible_from_states(state, ui_state):
            raise SemanticGateClosed("shop shell identity is absent")
        targets = tuple(
            button
            for button in state.buttons
            if button.name == "homeBtn"
            and button.path.endswith("buttonList/top/homeBtn")
        )
        if len(targets) != 1:
            raise SemanticGateClosed("shop home target is absent or ambiguous")
        target = targets[0]
        if not (
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.raycast_top is None
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
            and not self._blocking_rules(state, "shop/home")
        ):
            raise SemanticGateClosed("shop home target is not actionable")
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("foreground changed immediately before input")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="shop/home",
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def shop_oil(self) -> int:
        return self._retry_transition_read(self._shop_oil_once)

    def _shop_oil_once(self) -> int:
        state = self.read_state()
        ui_state = self.read_ui_state()
        if not self._recommendation_shop_visible_from_states(state, ui_state):
            raise SemanticGateClosed("shop shell identity is absent")
        matches = tuple(
            text
            for text in ui_state.texts
            if (
                text.path.endswith("/adapt/top/resources/oil/Text")
                or text.path.endswith("buttonList/top/resources/oil/Text")
            )
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
            and re.fullmatch(r"[0-9]+", text.text.strip())
        )
        if len(matches) != 1:
            raise SemanticGateClosed("shop oil counter is absent or ambiguous")
        return int(matches[0].text.strip())

    def gift_pack_page_visible(self) -> bool:
        return self._retry_transition_read(self._gift_pack_page_visible_once)

    def _gift_pack_page_visible_once(self) -> bool:
        state = self.read_state()
        ui_state = self.read_ui_state()
        return self._gift_pack_page_visible_from_states(state, ui_state)

    def _gift_pack_page_visible_from_states(
        self, state: OracleState, ui_state: UiState
    ) -> bool:
        if not self._recommendation_shop_visible_from_states(state, ui_state):
            return False
        selected = tuple(
            toggle
            for toggle in self._toggle_matches(ui_state, "shop/gift-pack")
            if toggle.checked
        )
        labels = tuple(
            text
            for text in ui_state.texts
            if text.path.endswith(
                "ChargeGiftShopUI(Clone)/toggleGroup/Toggle/selected/Label"
            )
            and text.text.strip() == ("All" if self.fingerprint.package == "com.YoStarEN.AzurLane" else "全部")
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
        )
        return len(selected) == 1 and len(labels) == 1

    def free_weekly_supply_pack_available(self) -> bool:
        """Require one exact zero-price weekly pack; paid cards are never matches."""

        return self._retry_transition_read(self._free_weekly_supply_pack_available_once)

    def _free_weekly_supply_pack_available_once(self) -> bool:
        state = self.read_state()
        ui_state = self.read_ui_state()
        if not self._gift_pack_page_visible_from_states(state, ui_state):
            return False
        return self._free_weekly_supply_pack_root(state, ui_state) is not None

    def _free_weekly_supply_pack_root(
        self, state: OracleState, ui_state: UiState
    ) -> Optional[str]:
        offer = _WEEKLY_SUPPLIES.get(self.fingerprint.package)
        if (offer is None or ui_state.skipped_count or ui_state.image_truncated
                or ui_state.snapshot.get("text_truncated") is not False
                or ui_state.snapshot.get("toggle_truncated") is not False):
            raise SemanticGateClosed("weekly supply pack projection is incomplete")
        expected, free = offer
        suffix = "/toggleGroup/Toggle/selected/Label"
        owners = [t.path[:-len(suffix)] for t in ui_state.texts
                  if t.path.endswith("ChargeGiftShopUI(Clone)" + suffix) and t.active_in_hierarchy]
        if len(owners) != 1:
            raise SemanticGateClosed("weekly supply pack list is ambiguous")
        prefix = owners[0] + "/lScrollRect/content/"

        def label(path):
            rows = [t for t in ui_state.texts if t.path == path and t.active_in_hierarchy]
            if (len(rows) != 1 or rows[0].truncated or not rows[0].active_and_enabled
                    or rows[0].bounds is None or not rows[0].text.strip()):
                raise SemanticInputBlocked("shop/free-weekly-pack", state.generation,
                                           ("礼包名称或标价未能核实，未打开商品",))
            return rows[0].text.strip()

        matches = []
        for button in state.buttons:
            if not (button.active_in_hierarchy and re.fullmatch(r"[0-9]+", button.name)
                    and "ChargeGiftShopUI(Clone)/lScrollRect/content/" in button.path):
                continue
            if button.path != prefix + button.name:
                raise SemanticGateClosed("weekly supply pack card is outside the selected list")
            root = button.path + "/real_tpl/"
            name = label(root + "item_name_mask/item_name")
            price = label(root + "Price/Text")
            if name == expected:
                matches.append((button.path, price))
        if len(matches) > 1:
            raise SemanticGateClosed("free weekly supply pack is ambiguous")
        return matches[0][0] if matches and matches[0][1] in free else None

    def click_free_weekly_supply_pack(self) -> ActionReceipt:
        """Open only the exact zero-price weekly pack card."""

        state = self.read_state()
        ui_state = self.read_ui_state()
        if state.generation != ui_state.generation:
            raise SemanticGateClosed("free weekly supply pack snapshots are not coherent")
        if not self._gift_pack_page_visible_from_states(state, ui_state):
            raise SemanticGateClosed("gift pack page identity is absent")
        root = self._free_weekly_supply_pack_root(state, ui_state)
        if root is None:
            raise SemanticGateClosed("free weekly supply pack is unavailable")
        targets = tuple(button for button in state.buttons if button.path == root)
        if len(targets) != 1:
            raise SemanticGateClosed("free weekly supply pack target is ambiguous")
        target = targets[0]
        if not (
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.raycast_top is not False
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
            and 0 <= round(target.point.x) < self.fingerprint.width
            and 0 <= round(target.point.y) < self.fingerprint.height
            and target.bounds.contains(Point(round(target.point.x), round(target.point.y)))
            and not any(b.path != root and b.active_in_hierarchy and b.bounds is not None
                        and "ChargeGiftShopUI(Clone)/lScrollRect/content/" in b.path
                        and re.fullmatch(r"[0-9]+", b.name) and b.bounds.contains(target.point)
                        for b in state.buttons)
            and not self._blocking_rules(state, "shop/free-weekly-pack")
        ):
            raise SemanticGateClosed("free weekly supply pack is not actionable")
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("foreground changed immediately before input")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("foreground changed after weekly supply pack input")
        return ActionReceipt(
            semantic_id="shop/free-weekly-pack",
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def shop_general_nav_selected(self) -> bool:
        return self.shop_selected_nav_label() == "补给商店"

    def shop_selected_nav_label(self) -> str:
        if not self.munitions_page_visible():
            return ""
        state = self.read_ui_state()
        selected = tuple(
            text.text.strip()
            for text in state.texts
            if text.path.endswith("/selected/name")
            and "buttonList/shop1List/supplyShop/shop2List/" in text.path
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
            and text.text.strip()
        )
        if len(selected) > 1:
            raise SemanticGateClosed("selected shop navigation is ambiguous")
        return self._shop_label(selected[0]) if selected else ""

    def click_shop_nav(self, label: str) -> ActionReceipt:
        names = {"补给商店": "supplyShop", "月度商店": "monthShop"}
        toggle_name = names.get(label)
        if toggle_name is None:
            raise SemanticGateClosed("shop navigation label is invalid")
        state, target = self._retry_transition_read(
            lambda: self._shop_nav_target(label, toggle_name)
        )
        assert target.point is not None and target.bounds is not None
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("foreground changed immediately before input")
        # Retry only the complete observation. Never retry accepted or uncertain input.
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="shop/navigation/" + label,
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def _shop_nav_target(self, label: str, toggle_name: str):
        state = self.read_state()
        ui_state = self.read_ui_state()
        if (
            ui_state.generation < state.generation
            or ui_state.generation > state.generation + 2
        ):
            raise SemanticGateClosed("shop navigation snapshots are not coherent")
        if not self._munitions_page_visible_from_states(state, ui_state):
            raise SemanticGateClosed("shop page identity is absent")
        label_path = (
            "buttonList/shop1List/supplyShop/shop2List/" + toggle_name + "/name"
        )
        labels = tuple(
            text
            for text in ui_state.texts
            if text.path.endswith(label_path)
            and self._shop_label(text.text.strip()) == label
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
        )
        toggle_path = "buttonList/shop1List/supplyShop/shop2List/" + toggle_name
        toggles = tuple(
            toggle
            for toggle in ui_state.toggles
            if toggle.path.endswith(toggle_path)
            and toggle.name == toggle_name
            and toggle.active_in_hierarchy
            and toggle.active_and_enabled
            and toggle.interactable
            and toggle.raycast_top is not False
            and toggle.point is not None
            and toggle.bounds is not None
            and toggle.bounds.contains(toggle.point)
        )
        if len(labels) != 1 or len(toggles) != 1:
            raise SemanticGateClosed("shop navigation control is absent or ambiguous")
        return state, toggles[0]

    def shop_refresh_available(self) -> bool:
        """Read the exact refresh control state without pixel-color guessing."""

        if not self.munitions_page_visible():
            raise SemanticGateClosed("shop page identity is absent")
        state = self.read_state()
        ui_state = self.read_ui_state()
        if (
            ui_state.generation < state.generation
            or ui_state.generation > state.generation + 2
        ):
            raise SemanticGateClosed("shop refresh snapshots are not coherent")
        path = "ShopSupplyShopUI(Clone)/timeBtn"
        buttons = tuple(
            button
            for button in state.buttons
            if button.name == "timeBtn"
            and button.path.endswith(path)
            and button.active_in_hierarchy
            and button.active_and_enabled
            and button.raycast_top is not False
            and button.bounds is not None
        )
        icons = tuple(
            image
            for image in ui_state.images
            if image.path.endswith(path)
            and image.name == "timeBtn"
            and image.sprite == "item_refresh"
            and image.active_in_hierarchy
            and image.active_and_enabled
            and not image.truncated
            and image.bounds is not None
        )
        countdown_pattern = (r"Resets in [0-9]{2}:[0-5][0-9]:[0-5][0-9]"
                             if self.fingerprint.package == "com.YoStarEN.AzurLane"
                             else r"[0-9]{2}:[0-9]{2}:[0-9]{2}后刷新")
        countdowns = tuple(
            text
            for text in ui_state.texts
            if text.path.endswith(path + "/Text")
            and re.fullmatch(countdown_pattern, text.text.strip())
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
        )
        if len(buttons) != 1 or len(icons) != 1 or len(countdowns) != 1:
            raise SemanticGateClosed("shop refresh control is absent or ambiguous")
        return buttons[0].interactable

    def shop_general_tab_selected(self) -> bool:
        if not self.munitions_page_visible():
            return False
        state = self.read_ui_state()
        selected = tuple(
            text
            for text in state.texts
            if text.path.endswith(
                "ShopSupplyShopUI(Clone)/toggleGroup/Toggle/selected/Label"
            )
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
            and self._shop_label(text.text.strip()) == "军火"
        )
        return len(selected) == 1

    def shop_selected_tab_label(self) -> str:
        if not self.munitions_page_visible():
            raise SemanticGateClosed("shop page identity is absent")
        state = self.read_ui_state()
        labels = tuple(
            re.sub(r"<[^>]*>", "", text.text).strip()
            for text in state.texts
            if text.path.endswith("/selected/Label")
            and "ShopSupplyShopUI(Clone)/toggleGroup/" in text.path
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
            and re.sub(r"<[^>]*>", "", text.text).strip()
        )
        if len(labels) != 1:
            raise SemanticGateClosed("selected shop tab is absent or ambiguous")
        return self._shop_label(labels[0])

    def click_shop_tab(self, label: str) -> Optional[ActionReceipt]:
        if not isinstance(label, str) or not label:
            raise SemanticGateClosed("shop tab label is invalid")
        state, target = self._retry_transition_read(lambda: self._shop_tab_target(label))
        if target is None:
            # The native Switch may have observed the departing tab before
            # this fresh pair published the requested selection. No further
            # input is needed; its own next screenshot verifies the switch.
            return None
        bounds, point = target.bounds, target.point
        if (bounds is None or point is None or not bounds.contains(point)
                or target.raycast_top is False
                or not 0 <= round(point.x) < self.fingerprint.width
                or not 0 <= round(point.y) < self.fingerprint.height
                or self._blocking_rules(state, "ui/absence-probe")
                or self._foreground_component() != self.fingerprint.component):
            raise SemanticGateClosed("shop tab target is not actionable")
        # Only read preparation is retried. An accepted or uncertain input
        # never returns through that loop.
        self._tap(int(round(point.x)), int(round(point.y)))
        return ActionReceipt(
            semantic_id="shop/tab/" + label,
            generation=state.generation,
            point=point,
            bounds=bounds,
            path=target.path,
        )

    def _shop_tab_target(self, label: str):
        # Page identity and tab target must come from the same complete pair;
        # a second independent page read adds a publication race, not proof.
        state = self.read_state()
        ui_state = self.read_ui_state()
        if (
            ui_state.generation < state.generation
            or ui_state.generation > state.generation + 2
        ):
            raise SemanticGateClosed("shop tab snapshots are not coherent")
        if not self._munitions_page_visible_from_states(state, ui_state):
            raise SemanticGateClosed("shop page identity is absent")
        labels = tuple(
            text
            for text in ui_state.texts
            if text.path.endswith("/unselected/Label")
            and "ShopSupplyShopUI(Clone)/toggleGroup/" in text.path
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
            and self._shop_label(re.sub(r"<[^>]*>", "", text.text).strip()) == label
        )
        if not labels:
            selected = tuple(
                re.sub(r"<[^>]*>", "", text.text).strip()
                for text in ui_state.texts
                if text.path.endswith("/selected/Label")
                and "ShopSupplyShopUI(Clone)/toggleGroup/" in text.path
                and text.active_in_hierarchy
                and text.active_and_enabled
                and not text.truncated
                and text.bounds is not None
                and re.sub(r"<[^>]*>", "", text.text).strip()
            )
            if len(selected) == 1 and self._shop_label(selected[0]) == label:
                if self._blocking_rules(state, "ui/absence-probe"):
                    raise SemanticGateClosed("selected shop tab is obscured")
                return state, None
        if len(labels) != 1 or labels[0].bounds is None:
            raise SemanticReadUnavailable("shop tab label is absent or ambiguous")
        label_bounds = labels[0].bounds
        controls = tuple(
            button
            for button in state.buttons
            if button.name == "Toggle(Clone)"
            and button.path.endswith(
                "ShopSupplyShopUI(Clone)/toggleGroup/Toggle(Clone)"
            )
            and button.active_in_hierarchy
            and button.active_and_enabled
            and button.interactable
            and button.bounds is not None
            and button.bounds.left <= label_bounds.left
            and button.bounds.right >= label_bounds.right
            and button.bounds.top <= label_bounds.top
            and button.bounds.bottom >= label_bounds.bottom
        )
        if len(controls) != 1:
            raise SemanticGateClosed("shop tab control is absent or ambiguous")
        return state, controls[0]

    @staticmethod
    def _canonical_general_shop_name(display_name: str) -> str:
        book = re.fullmatch(r"舰艇(攻击|防御|辅助)教材T([1-4])", display_name)
        if book is not None:
            genre = {"攻击": "Red", "防御": "Blue", "辅助": "Yellow"}[book.group(1)]
            return f"Book{genre}T{book.group(2)}"
        box = re.fullmatch(r"(?:.+)?科技箱T([1-5])", display_name)
        if box is not None:
            return f"BoxT{box.group(1)}"
        plate = re.fullmatch(
            r"(主炮|鱼雷|防空炮|舰载机|通用)部件T([1-4])", display_name
        )
        if plate is not None:
            kind = {
                "主炮": "Gun",
                "鱼雷": "Torpedo",
                "防空炮": "Antiair",
                "舰载机": "Plane",
                "通用": "General",
            }[plate.group(1)]
            return f"Plate{kind}T{plate.group(2)}"
        if display_name == "心智魔方":
            return "Cube"
        if display_name == "心智单元":
            return "Chip"
        if display_name in ("心智单元Ⅱ", "心智单元II"):
            return "Array"
        if display_name == "九三式纯氧鱼雷":
            return "Type93PureOxygenTorpedo"
        if display_name == "一式穿甲弹":
            return "Type1ArmorPiercingShell"
        if display_name == "超重弹":
            return "SuperHeavyShell"
        if re.fullmatch(r"高级定向蓝图・[^・]+", display_name):
            return "DR"
        if re.fullmatch(r"定向蓝图・[^・]+", display_name):
            return "PR"
        if display_name == "满汉全席":
            return "FoodT6"
        if display_name == "皇家料理":
            return "FoodT5"
        if display_name == "快速完成工具":
            return "Drill"
        generic_book = re.fullmatch(r"舰艇教材T([1-4])", display_name)
        if generic_book is not None:
            return f"BookT{generic_book.group(1)}"
        generic_plate = re.fullmatch(r"强化部件T([1-4])", display_name)
        if generic_plate is not None:
            return f"PlateT{generic_plate.group(1)}"
        generic_retrofit = re.fullmatch(r"改造图纸T([1-4])", display_name)
        if generic_retrofit is not None:
            return f"RetrofitT{generic_retrofit.group(1)}"
        return "DefaultItem"

    def general_shop_items(self) -> Tuple[GeneralShopItemState, ...]:
        """Return the ten exact cards after a bounded passive transition read."""
        return self._retry_transition_read(self._general_shop_items_once)

    def _general_shop_items_once(self) -> Tuple[GeneralShopItemState, ...]:
        """Read one complete card snapshot without injecting input."""

        if not self.munitions_page_visible():
            raise SemanticGateClosed("supply shop is not selected")
        button_state = self.read_state()
        ui_state = self.read_ui_state()
        return self._general_shop_cards(button_state, ui_state)

    def _general_shop_cards(self, button_state, ui_state):
        if (
            ui_state.generation < button_state.generation
            or ui_state.generation > button_state.generation + 2
        ):
            raise SemanticGateClosed("general-shop item snapshots are not coherent")

        def one_text(suffix: str, *, digits: bool = False) -> str:
            matches = tuple(
                text
                for text in ui_state.texts
                if text.path.endswith(suffix)
                and text.active_in_hierarchy
                and text.active_and_enabled
                and not text.truncated
                and text.bounds is not None
                and (not digits or re.fullmatch(r"[0-9]+", text.text.strip()))
            )
            if len(matches) != 1:
                raise SemanticGateClosed(
                    "general-shop item text is absent or ambiguous"
                )
            return matches[0].text.strip()

        def one_image(suffix: str) -> ImageState:
            matches = tuple(
                image
                for image in ui_state.images
                if image.path.endswith(suffix)
                and image.active_in_hierarchy
                and image.active_and_enabled
                and not image.truncated
                and image.bounds is not None
            )
            if len(matches) != 1:
                raise SemanticGateClosed(
                    "general-shop item image is absent or ambiguous"
                )
            return matches[0]

        items = []
        for index in range(10):
            root = f"ShopSupplyShopUI(Clone)/scroll/content/{index}"
            buttons = tuple(
                button
                for button in button_state.buttons
                if button.name == str(index)
                and button.path.endswith(root)
                and button.active_in_hierarchy
                and button.active_and_enabled
                and button.bounds is not None
            )
            if len(buttons) != 1:
                raise SemanticGateClosed(
                    "general-shop item card is absent or ambiguous"
                )
            display_name = one_text(root + "/name_mask/name")
            amount = int(one_text(root + "/itemBg/item/icon_bg/count", digits=True))
            price = int(one_text(root + "/consume/contain/Text", digits=True))
            cost_sprite = one_image(root + "/consume/contain/icon").sprite
            cost_names = {
                "gold": "Coins",
                "gem": "Gems",
                "exploit": "Merit",
                "guildicon": "GuildCoins",
                "guild_coin": "GuildCoins",
                "res_guildicon": "GuildCoins",
                "core": "Core",
                "shuju": "Core",
                "medal": "Medal",
            }
            if cost_sprite not in cost_names:
                raise SemanticGateClosed("general-shop item currency is unknown")
            icon_sprite = one_image(root + "/itemBg/item/icon_bg/icon").sprite
            stock = tuple(text for text in ui_state.texts
                          if text.path.endswith(root + "/count_contain/label")
                          and text.active_in_hierarchy)
            if len(stock) > 1:
                raise SemanticGateClosed("shop item stock is ambiguous")
            remaining = total = None
            if stock:
                if not stock[0].active_and_enabled or stock[0].truncated or stock[0].bounds is None:
                    raise SemanticGateClosed("shop item stock is incomplete")
                if self.fingerprint.package == en_inventory.EN:
                    # Guild labels include a colon, Monthly Core omits it.
                    prefix = (r"(?:Limit:?\s*)?" if cost_names[cost_sprite] in ('Core', 'Medal')
                              else r"(?:Limit:\s*)?")
                else:
                    prefix = r"(?:可兑换次数\s*)?"
                match = re.fullmatch(prefix + r"([0-9]+)\s*/\s*([1-9][0-9]*)", stock[0].text.strip())
                if match is None:
                    raise SemanticGateClosed("shop item stock is malformed")
                remaining, total = map(int, match.groups())
                if remaining > total:
                    raise SemanticGateClosed("shop item stock exceeds its limit")
            package = self.fingerprint.package
            name = (guild_item_name(display_name, icon_sprite, package)
                    if cost_names[cost_sprite] == 'GuildCoins' else None)
            items.append(
                GeneralShopItemState(
                    generation=ui_state.generation,
                    index=index,
                    display_name=display_name,
                    canonical_name=name or (en_items.shop_item_name(display_name, icon_sprite)
                                            if package == en_inventory.EN
                                            else self._canonical_general_shop_name(display_name)),
                    amount=amount,
                    cost=cost_names[cost_sprite],
                    price=price,
                    icon_sprite=icon_sprite,
                    bounds=buttons[0].bounds,
                    remaining=remaining,
                    total=total,
                )
            )
        return tuple(items)

    def shop_currency_balance(self, currency: str) -> int:
        """Read the exact balance for the selected ordinary shop currency."""
        return self._shop_balance(currency)

    def _ordinary_card(self, state, item):
        path = f'ShopSupplyShopUI(Clone)/scroll/content/{item.index}'
        owners = [(b.path[:-len(path)], b) for b in state.buttons
                  if b.active_in_hierarchy and b.active_and_enabled
                  and any(b.path == root + path or b.path.endswith('/' + root + path) for root in (ROOT, UNDERLAY))]
        if len(owners) != 1:
            raise SemanticGateClosed('shop confirmation owner changed')
        root, card = owners[0]
        instance = card.raw.get('instance_id')
        if (not self.fingerprint.expected_pid or state.snapshot.get('pid') != self.fingerprint.expected_pid
                or not card.bounds or type(instance) is not int or not instance):
            raise SemanticGateClosed('shop card instance is unproven')
        return root, (state.snapshot['pid'], state.scene_handle, instance)

    def ordinary_shop_opening(self, item):
        state = self.read_state()
        root, key = self._ordinary_card(state, item)
        if not root.endswith(ROOT) or state.generation < item.generation:
            raise SemanticGateClosed('shop opening is stale or covered')
        return key, state.generation, self.input_dispatch_count

    def ordinary_shop_quote(self, selected, opening):
        """Revalidate the unique card and its resources under the pending modal."""
        state, ui = self._coherent_image_input_states()
        key, opened_generation, inputs = opening
        root, current = self._ordinary_card(state, selected)
        if (key != current or self.input_dispatch_count != inputs + 1
                or state.generation != ui.generation or state.generation <= opened_generation
                or ui.skipped_count or ui.snapshot.get('text_truncated') is not False
                or not self._munitions_page_visible_from_states(state, ui)):
            raise SemanticGateClosed('shop confirmation is not a fresh complete frame')
        cards = [c for c in self._general_shop_cards(state, ui)
                 if (c.display_name, c.icon_sprite, c.amount)
                 == (selected.display_name, selected.icon_sprite, selected.amount)]
        if len(cards) != 1 or not self._same_shop_offer(cards[0], selected):
            raise SemanticGateClosed('shop quote is no longer unique and unchanged')
        # Msgbox can reparent the shelf into UIOrigin. The card and balance
        # must share one root. A leftover top bar is not a balance source.
        keys = ('Coins', 'Gems') if selected.cost in ('Coins', 'Gems') else (selected.cost,)
        return {key: self._shop_balance(key, root) for key in keys}

    def _shop_balance(self, currency, owner=None):
        root = owner or ROOT
        if not self.munitions_page_visible():
            raise SemanticGateClosed("shop page identity is absent")
        nav = self.shop_selected_nav_label()
        tab = self.shop_selected_tab_label()
        allowed = {
            "Coins": ("补给商店", "军火"),
            "Gems": ("补给商店", "军火"),
            "Merit": ("补给商店", "军需"),
            "GuildCoins": ("补给商店", "舰队"),
            "Core": ("月度商店", "核心月度"),
            "Medal": ("月度商店", "勋章"),
        }
        if allowed.get(currency) != (nav, tab):
            raise SemanticGateClosed("shop currency does not match the selected tab")
        paths = {
            "Coins": root + "buttonList/top/resources/gold/Text",
            "Gems": root + "buttonList/top/resources/gem/Text",
            "Merit": root + "ShopSupplyShopUI(Clone)/bg/resList/res(Clone)/Text",
            "GuildCoins": root + "ShopSupplyShopUI(Clone)/bg/resList/res(Clone)/Text",
            "Core": root + "ShopSupplyShopUI(Clone)/bg/resList/res(Clone)/Text",
            "Medal": root + "ShopSupplyShopUI(Clone)/bg/resList/res(Clone)/Text",
        }
        state = self.read_ui_state()
        matches = tuple(
            text
            for text in state.texts
            if (text.path == paths[currency] or (owner is None and text.path.endswith('/' + paths[currency])))
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
            and re.fullmatch(r"[0-9]+", text.text.strip()) is not None
        )
        if len(matches) != 1:
            raise SemanticGateClosed("shop currency balance is absent or ambiguous")
        return int(matches[0].text.strip())

    def click_shop_refresh(self) -> ActionReceipt:
        """Open the exact selected shop's refresh confirmation."""

        if not self.shop_refresh_available():
            raise SemanticGateClosed("shop refresh is not available")
        state = self.read_state()
        path = "OverlayCamera/Overlay/UIMain/ShopSupplyShopUI(Clone)/timeBtn"
        buttons = tuple(
            button
            for button in state.buttons
            if button.path == path
            and button.name == "timeBtn"
            and button.active_in_hierarchy
            and button.active_and_enabled
            and button.interactable
            and button.raycast_top is not False
            and button.bounds is not None
        )
        if len(buttons) != 1:
            raise SemanticGateClosed("shop refresh control is absent or ambiguous")
        bounds = buttons[0].bounds
        assert bounds is not None
        point = Point(
            (bounds.left + bounds.right) / 2.0,
            (bounds.top + bounds.bottom) / 2.0,
        )
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("foreground changed immediately before input")
        self._tap(int(round(point.x)), int(round(point.y)))
        return ActionReceipt(
            semantic_id="shop/refresh/open",
            generation=state.generation,
            point=point,
            bounds=bounds,
            path=buttons[0].path,
        )

    def shop_refresh_prompt(self) -> Optional[Tuple[str, int]]:
        """Return the exact currency and price from a supported refresh prompt."""

        state = self.read_state()
        ui_state = self.read_ui_state()
        if not state.generation <= ui_state.generation <= state.generation + 2:
            raise SemanticGateClosed("shop refresh prompt snapshots are not coherent")
        root = "OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/"
        controls = {
            "confirm": root + "button_container/custom_button_1(Clone)",
            "cancel": root + "button_container/custom_button_2(Clone)",
        }
        buttons = {
            key: tuple(button for button in state.buttons if button.path.endswith(path))
            for key, path in controls.items()
        }
        contents = tuple(
            text
            for text in ui_state.texts
            if text.path.endswith(root + "msg_panel/content")
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
        )
        if not contents and not any(buttons.values()):
            return None
        if any(len(value) != 1 for value in buttons.values()) or len(contents) != 1:
            raise SemanticGateClosed("shop refresh prompt is incomplete or ambiguous")
        labels = {
            key: tuple(
                text
                for text in ui_state.texts
                if text.path.endswith(path + "/pic")
                and text.active_in_hierarchy
                and text.active_and_enabled
                and not text.truncated
            )
            for key, path in controls.items()
        }
        if (
            any(len(value) != 1 for value in labels.values())
            or "".join(labels["confirm"][0].text.split()) != "确定"
            or "".join(labels["cancel"][0].text.split()) != "取消"
        ):
            raise SemanticGateClosed("shop refresh prompt labels changed")
        for button in (value[0] for value in buttons.values()):
            if not (
                button.active_in_hierarchy
                and button.active_and_enabled
                and button.interactable
                and button.bounds is not None
            ):
                raise SemanticGateClosed("shop refresh prompt is not actionable")
        message = "".join(contents[0].text.split())
        match = re.fullmatch(
            r"是否花费([1-9][0-9]*)<color=#[0-9A-Fa-f]{6}>([^<]+)</color>刷新商品列表",
            message,
        )
        if match is None:
            raise SemanticGateClosed("shop refresh prompt cost is malformed")
        currency_names = {"舰队币": "GuildCoins"}
        currency = currency_names.get(match.group(2))
        if currency is None:
            raise SemanticGateClosed("shop refresh currency is unsupported")
        if self.shop_selected_tab_label() != "舰队":
            raise SemanticGateClosed("shop refresh prompt is on an unsupported tab")
        return currency, int(match.group(1))

    def click_shop_refresh_confirm(
        self, expected_currency: str, expected_price: int
    ) -> ActionReceipt:
        if self.shop_refresh_prompt() != (expected_currency, expected_price):
            raise SemanticGateClosed("shop refresh prompt changed")
        state = self.read_state()
        path = (
            "OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/"
            "button_container/custom_button_1(Clone)"
        )
        buttons = tuple(button for button in state.buttons if button.path.endswith(path))
        if len(buttons) != 1 or not buttons[0].actionable:
            raise SemanticGateClosed("shop refresh confirmation is not actionable")
        bounds = buttons[0].bounds
        point = buttons[0].point
        assert bounds is not None and point is not None
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("foreground changed immediately before input")
        self._tap(int(round(point.x)), int(round(point.y)))
        return ActionReceipt(
            semantic_id="shop/refresh/confirm",
            generation=state.generation,
            point=point,
            bounds=bounds,
            path=buttons[0].path,
        )

    @staticmethod
    def _same_shop_offer(left, right):
        return all(getattr(left, key) == getattr(right, key) for key in (
            'index', 'display_name', 'canonical_name', 'icon_sprite', 'amount',
            'cost', 'price', 'remaining', 'total'))

    def click_shop_item(self, index: int, *, selected=None) -> ActionReceipt:
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < 10:
            raise SemanticGateClosed("shop item index is invalid")
        state, ui = self._coherent_image_input_states()
        if (ui.generation != state.generation or ui.skipped_count
                or ui.snapshot.get('text_truncated') is not False
                or not self._munitions_page_visible_from_states(state, ui)
                or self._blocking_rules(state, f"shop/item/{index}")):
            raise SemanticGateClosed("shop card requires one unobstructed shop frame")
        items = self._general_shop_cards(state, ui)
        item = next(
            (candidate for candidate in items if candidate.index == index), None
        )
        if item is None or item.bounds is None or item.remaining == 0:
            raise SemanticGateClosed("shop item is absent")
        if selected is not None and (
            item.price <= 0 or item.amount <= 0 or item.canonical_name == 'DefaultItem'
            or not self._same_shop_offer(item, selected)
            or any(c.index != index and c.display_name == item.display_name
                   and c.icon_sprite == item.icon_sprite and c.amount == item.amount
                   and (c.cost, c.price) != (item.cost, item.price) for c in items)
        ):
            raise SemanticGateClosed("shop item offer changed before opening")
        root = f"ShopSupplyShopUI(Clone)/scroll/content/{index}"
        buttons = tuple(
            button
            for button in state.buttons
            if button.name == str(index)
            and button.path.endswith(root)
            and button.active_in_hierarchy
            and button.active_and_enabled
            and button.interactable
            and button.raycast_top is not False
            and button.bounds is not None
        )
        if len(buttons) != 1:
            raise SemanticGateClosed("shop item control is absent or ambiguous")
        bounds = buttons[0].bounds
        point = buttons[0].point
        if (point is None or bounds is None or not bounds.contains(point)
                or not (0 <= round(point.x) < self.fingerprint.width
                        and 0 <= round(point.y) < self.fingerprint.height)):
            raise SemanticGateClosed("shop card has no proven input point")
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("foreground changed immediately before input")
        self._tap(int(round(point.x)), int(round(point.y)))
        return ActionReceipt(
            semantic_id=f"shop/item/{index}/{item.canonical_name}",
            generation=state.generation,
            point=point,
            bounds=bounds,
            path=buttons[0].path,
        )

    def _single_exchange(self, state, ui, selected=None, *, guild=False):
        """A fixed bundle uses Msgbox, with the price still on the selected shop card."""
        root = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/'
        panel = root + 'single_item_panel/'
        en = self.fingerprint.package == en_inventory.EN
        if self.fingerprint.package not in ('com.bilibili.azurlane', en_inventory.EN) or not any(
                t.path.startswith(panel) and t.active_in_hierarchy for t in ui.texts):
            return None
        if en and selected is not None and (not guild or not guild_fixed_offer(selected, self.fingerprint.package)):
            raise SemanticGateClosed('unverified English fixed offer')
        if (state.generation != ui.generation or ui.image_truncated or ui.skipped_count
                or ui.snapshot.get('text_truncated') is not False
                or not self._munitions_page_visible_from_states(state, ui)):
            raise SemanticGateClosed('single exchange requires a complete same-generation shop')

        def one(entries, path):
            matches = [v for v in entries if v.path == path and v.active_in_hierarchy]
            if (len(matches) != 1 or not matches[0].active_and_enabled or not matches[0].bounds
                    or getattr(matches[0], 'truncated', False)):
                raise SemanticGateClosed('single exchange control or label is not unique and complete')
            return matches[0]

        choices = []
        labels = ('Exchange', 'Cancel') if en else ('兑换', '取消')
        for i, label in enumerate(labels, 1):
            path = root + f'button_container/custom_button_{i}(Clone)'
            button = one(state.buttons, path)
            text = one(ui.texts, path + '/pic')
            if not button.actionable or ''.join(text.text.split()) != label:
                raise SemanticGateClosed('single exchange buttons changed')
            choices.append(button)
        if any(b.path.startswith(root + 'button_container/') and b.active_in_hierarchy
               and b not in choices for b in state.buttons):
            raise SemanticGateClosed('unexpected single exchange choices')
        if any('Msgbox(Clone)' not in rule.path_fragment
               for rule in self._blocking_rules(state, 'shop/purchase/confirm')):
            raise SemanticGateClosed('single exchange is blocked')
        name = one(ui.texts, panel + 'display_panel/name_container/name/Text').text.strip()
        icon = panel + 'left/IconTpl/icon_bg/'
        amount = one(ui.texts, icon + 'count').text.strip()
        sprite = one(ui.images, icon + 'icon').sprite
        cards = [c for c in self._general_shop_cards(state, ui)
                 if c.display_name == name and str(c.amount) == amount and c.icon_sprite == sprite]
        if selected is None:
            # For recovery, only classify the orphaned surface. No payment
            # target is returned, even when a unique card happens to exist.
            if en:
                return len(cards) == 1 and guild_fixed_offer(cards[0], self.fingerprint.package)
            return bool(cards)
        if (len(cards) != 1 or cards[0].canonical_name == 'DefaultItem' or cards[0].remaining == 0
                or cards[0].price <= 0):
            raise SemanticGateClosed('single exchange does not match a unique available shop card')
        if not self._same_shop_offer(cards[0], selected):
            raise SemanticGateClosed('single exchange card or price changed')
        return choices[0]

    def single_exchange_visible(self):
        return self._retry_transition_read(
            lambda: bool(self._single_exchange(self.read_state(), self.read_ui_state())))

    def shop_purchase_dialog_quantity(
        self, expected_display_name: str, *, selected=None
    ) -> Optional[int]:
        state = self.read_state()
        ui_state = self.read_ui_state()
        if (
            ui_state.generation < state.generation
            or ui_state.generation > state.generation + 2
        ):
            raise SemanticGateClosed("shop purchase snapshots are not coherent")
        root = "OverlayCamera/Overlay/UIMain/ShopsUIMsgbox(Clone)"
        if selected is not None and self._single_exchange(state, ui_state, selected) is not None:
            return 1
        controls = {
            "confirm_button": root + "/actions/confirm_button",
            "cancel_button": root + "/actions/cancel_button",
        }
        matched_controls = {
            name: tuple(button for button in state.buttons if button.path == path)
            for name, path in controls.items()
        }
        name_path = root + "/item/panel_bg/display_panel/name_container/name/Text"
        names = tuple(text for text in ui_state.texts if text.path == name_path)
        if not names and not any(matched_controls.values()):
            return None
        if any(len(value) != 1 for value in matched_controls.values()):
            raise SemanticGateClosed("shop purchase controls are ambiguous")
        for button in (value[0] for value in matched_controls.values()):
            if not (
                button.active_in_hierarchy
                and button.active_and_enabled
                and button.interactable
                and button.raycast_top is None
                and button.bounds is not None
            ):
                raise SemanticGateClosed("shop purchase control is not actionable")

        def exact_text(
            path: str, expected: Optional[str] = None
        ) -> Tuple[TextState, ...]:
            return tuple(
                text
                for text in ui_state.texts
                if text.path == path
                and text.active_in_hierarchy
                and text.active_and_enabled
                and not text.truncated
                and text.bounds is not None
                and (expected is None or "".join(text.text.split()) == expected)
            )

        en = self.fingerprint.package == "com.YoStarEN.AzurLane"
        confirm = exact_text(controls["confirm_button"] + "/label", "Confirm" if en else "兑换")
        cancel = exact_text(controls["cancel_button"] + "/label", "Cancel" if en else "取消")
        names = exact_text(name_path)
        values = exact_text(root + "/count/number_panel/value")
        if en:
            from ..adapter.task_lifecycle import current_semantic_task
            tier = re.fullmatch(r"(T[123]) Developm\.\.", expected_display_name)
            if current_semantic_task() != "opsi_shop" or not tier or ui_state.image_truncated or ui_state.skipped_count:
                raise SemanticGateClosed("unexpected EN shop dialog")
            sprite = {"T1": "Wsucaixiang3", "T2": "Wsucaixiang2", "T3": "Wsucaixiang1"}[tier[1]]
            full_name = tier[1] + " Development Materials Container"
            for path in (name_path, root + "/got/panel_bg/list/item/name"):
                labels = exact_text(path)
                if len(labels) != 1 or labels[0].text.strip() != full_name:
                    raise SemanticGateClosed("EN shop reward name changed")
            for prefix in ("/item/panel_bg/left/IconTpl", "/got/panel_bg/list/item"):
                path = root + prefix + "/icon_bg/"
                icons = [i for i in ui_state.images if i.path == path + "icon"
                         and i.active_and_enabled and i.active_in_hierarchy]
                if (len(icons) != 1 or icons[0].sprite != sprite or icons[0].truncated
                        or not icons[0].bounds or len(exact_text(path + "count", "1")) != 1):
                    raise SemanticGateClosed("EN shop reward icon or quantity changed")
        if (
            len(confirm) != 1
            or len(cancel) != 1
            or len(names) != 1
            or not (
                names[0].text.strip() == expected_display_name
                or (
                    expected_display_name.endswith("..")
                    and names[0].text.strip().startswith(
                        expected_display_name[:-2]
                    )
                )
            )
            or len(values) != 1
            or re.fullmatch(r"[1-9][0-9]*", values[0].text.strip()) is None
        ):
            raise SemanticGateClosed("shop purchase dialog identity changed")
        return int(values[0].text.strip())

    def click_shop_purchase_confirm(
        self, expected_display_name: str, expected_quantity: int, *, selected=None
    ) -> ActionReceipt:
        if selected is not None:
            state, ui = self.read_state(), self.read_ui_state()
            button = self._single_exchange(state, ui, selected)
            if button is not None:
                point = button.point
                if (expected_quantity != 1 or expected_display_name != selected.display_name
                        or point is None or not button.bounds.contains(point)
                        or not (0 <= round(point.x) < self.fingerprint.width and 0 <= round(point.y) < self.fingerprint.height)
                        or self._foreground_component() != self.fingerprint.component):
                    raise SemanticGateClosed('single exchange confirmation is no longer valid')
                self._tap(round(point.x), round(point.y))
                return ActionReceipt('shop/purchase/confirm', state.generation, point, button.bounds, button.path)
        quantity = self.shop_purchase_dialog_quantity(expected_display_name)
        if quantity != expected_quantity:
            raise SemanticGateClosed("shop purchase quantity changed")
        state = self.read_state()
        path = (
            "OverlayCamera/Overlay/UIMain/ShopsUIMsgbox(Clone)/actions/confirm_button"
        )
        buttons = tuple(button for button in state.buttons if button.path == path)
        if len(buttons) != 1:
            raise SemanticGateClosed("shop purchase confirmation is ambiguous")
        button = buttons[0]
        if not (
            button.active_in_hierarchy
            and button.active_and_enabled
            and button.interactable
            and button.raycast_top is None
            and button.bounds is not None
        ):
            raise SemanticGateClosed("shop purchase confirmation is not actionable")
        bounds = button.bounds
        assert bounds is not None
        point = Point(
            (bounds.left + bounds.right) / 2, (bounds.top + bounds.bottom) / 2
        )
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("foreground changed immediately before input")
        self._tap(int(round(point.x)), int(round(point.y)))
        return ActionReceipt(
            semantic_id="shop/purchase/confirm",
            generation=state.generation,
            point=point,
            bounds=bounds,
            path=button.path,
        )
