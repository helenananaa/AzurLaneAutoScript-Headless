"""Exercise for the typed ALAS boundary."""

from __future__ import annotations

import re
from typing import List, Tuple
from .contracts import ActionReceipt
from .errors import SemanticGateClosed, SemanticTargetMissing, SemanticExerciseHpNotReady


class ExerciseOracle:
    """Exercise operations sharing the oracle frame and input boundary."""

    def inherited_exercise_overview(self, state, ui):
        """Identify a settled EN list for ALAS Restart, never for an opponent action."""
        root = 'UICamera/Canvas/UIMain/MilitaryExerciseUI(Clone)/'
        resources = 'OverlayCamera/Overlay/UIMain/ResPanel(Clone)/'
        if (not ui or self.fingerprint.package != 'com.YoStarEN.AzurLane'
                or ui.generation != state.generation or ui.skipped_count or ui.image_truncated
                or any(v.active_in_hierarchy and not v.path.startswith((root, resources))
                       and v.path not in (root.rstrip('/'), 'OverlayCamera/Overlay/UIOverlay/FpsPanel')
                       and not v.path.startswith(('OverlayCamera/Adpter/', '__Pool__/'))
                       for items in (state.buttons, ui.toggles, ui.texts, ui.images) for v in items)
                or self._blocking_rules(state, 'exercise/page/back')
                or not self.exercise_page_visible()):
            return None
        controls = [b for b in state.buttons if b.active_in_hierarchy and
                    (b.path == root + 'blur_panel/adapt/top/backBtn'
                     or b.path.startswith(root + 'center/rival_list/rivaltpl_'))]
        ids = [b.raw.get('instance_id') for b in controls]
        if (len(controls) != 5 or len({b.path for b in controls}) != 5
                or len(set(ids)) != 5 or any(type(i) is not int or not i for i in ids)
                or any(not b.active_and_enabled or not b.interactable or not b.bounds
                       or b.raycast_top is False for b in controls)):
            return None
        return (state.snapshot['pid'], state.scene_handle, self.exercise_remaining(),
                tuple(sorted((b.path, b.raw['instance_id']) for b in controls)))

    def click_exercise_home(self) -> ActionReceipt:
        """Use the reviewed home option, independently of the stack back."""
        if not self.exercise_page_visible():
            raise SemanticGateClosed('Exercise page identity is absent')
        state = self.read_state()
        target = self._unique(state, 'exercise/page/home')
        if not (target.active_in_hierarchy and target.active_and_enabled
                and target.interactable and target.raycast_top in (None, True)
                and target.point is not None and target.bounds is not None
                and target.bounds.contains(target.point)
                and not self._blocking_rules(state, 'exercise/page/home')):
            raise SemanticGateClosed('Exercise home option is not actionable')
        ui = self.read_ui_state()
        images = tuple(image for image in ui.images
                       if image.path == target.path and image.active_in_hierarchy
                       and image.active_and_enabled)
        if not (state.generation <= ui.generation <= state.generation + 2
                and len(images) == 1 and not images[0].truncated
                and images[0].sprite == 'viewall_1920'
                and images[0].raycast_target is True):
            raise SemanticGateClosed('Exercise home option identity is not proven')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before Exercise home input')
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(semantic_id='exercise/page/home', generation=state.generation,
                             point=target.point, bounds=target.bounds, path=target.path)

    def exercise_page_visible(self) -> bool:
        state = self.read_state()
        back = self._matches(state, "exercise/page/back")
        if not back:
            # An absent Exercise page needs no counter/text endpoint. Keep
            # failures in that optional capability out of other page probes.
            return False
        rivals = tuple(
            button
            for button in state.buttons
            if re.fullmatch(r"rivaltpl_[1-4]", button.name)
            and re.search(
                r"MilitaryExerciseUI\(Clone\)/center/rival_list/"
                r"rivaltpl_[1-4]$",
                button.path,
            )
            and button.active_in_hierarchy
            and button.active_and_enabled
            and button.interactable
            and button.bounds is not None
        )
        ui_state = self.read_text_state()
        counts = tuple(
            text
            for text in ui_state.texts
            if text.path.endswith("MilitaryExerciseUI(Clone)/center/season_info/count")
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
            and re.fullmatch(r"[0-9]+/[0-9]+", text.text.strip())
        )
        return bool(len(back) == 1 and len(rivals) == 4 and len(counts) == 1)

    def exercise_remaining(self) -> int:
        state = self.read_ui_state()
        counts = tuple(
            text.text.strip()
            for text in state.texts
            if text.path.endswith("MilitaryExerciseUI(Clone)/center/season_info/count")
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
        )
        if len(counts) != 1:
            raise SemanticGateClosed("exercise remaining count is ambiguous")
        match = re.fullmatch(r"([0-9]+)/([0-9]+)", counts[0])
        if match is None:
            raise SemanticGateClosed("exercise remaining count is malformed")
        remain, maximum = (int(value) for value in match.groups())
        if maximum != 10 or not 0 <= remain <= maximum:
            raise SemanticGateClosed("exercise remaining count is outside bounds")
        return remain

    def exercise_period_remaining_text(self) -> str:
        """Return ALAS-compatible season time from exact typed components."""

        if not self.exercise_page_visible():
            raise SemanticGateClosed("exercise page identity is not proven")
        state = self.read_ui_state()
        root = "MilitaryExerciseUI(Clone)/center/season_info/left_time_container/"
        days = tuple(
            text.text.strip() for text in state.texts
            if text.path.endswith(root + "day")
            and text.active_in_hierarchy and text.active_and_enabled
            and not text.truncated and text.bounds is not None
        )
        times = tuple(
            text.text.strip() for text in state.texts
            if text.path.endswith(root + "time")
            and text.active_in_hierarchy and text.active_and_enabled
            and not text.truncated and text.bounds is not None
        )
        if len(days) != 1 or len(times) != 1:
            raise SemanticGateClosed("exercise season time is ambiguous")
        if re.fullmatch(r"[0-9]+", days[0]) is None:
            raise SemanticGateClosed("exercise season day is malformed")
        match = re.fullmatch(r"([0-9]{1,2}):([0-9]{2}):([0-9]{2})", times[0])
        if match is None or int(match.group(1)) > 23 or int(match.group(2)) > 59 or int(match.group(3)) > 59:
            raise SemanticGateClosed("exercise season clock is malformed")
        return "{0}d{1}".format(days[0], times[0])

    def exercise_opponent_power(self, index: int) -> Tuple[int, int]:
        """Return exact main/vanguard power for one proven opponent card."""

        if isinstance(index, bool) or not isinstance(index, int) or index not in range(1, 5):
            raise ValueError("exercise opponent index must be in [1, 4]")
        if not self.exercise_page_visible():
            raise SemanticGateClosed("exercise page identity is not proven")
        state = self.read_ui_state()
        prefix = (
            "MilitaryExerciseUI(Clone)/center/rival_list/rivaltpl_{0}/"
            "comprehensive_panel/comprehensive/"
        ).format(index)
        result = []
        for fleet in ("main_fleet", "vanguard_fleet"):
            matches = tuple(
                text.text.strip() for text in state.texts
                if text.path.endswith(prefix + fleet + "/value")
                and text.active_in_hierarchy and text.active_and_enabled
                and not text.truncated and text.bounds is not None
            )
            if len(matches) != 1 or re.fullmatch(r"[0-9]+", matches[0]) is None:
                raise SemanticGateClosed("exercise opponent power is ambiguous")
            value = int(matches[0])
            if value <= 0:
                raise SemanticGateClosed("exercise opponent power is outside bounds")
            result.append(value)
        return (result[0], result[1])

    def exercise_opponent_detail_visible(self) -> bool:
        state = self.read_state()
        start = self._matches(state, "exercise/opponent/start")
        ui_state = self.read_ui_state()
        titles = tuple(
            text
            for text in ui_state.texts
            if text.path.endswith("RivalInfoUI(Clone)/info/title_miex")
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
        )
        levels = tuple(
            text
            for text in ui_state.texts
            if re.search(
                r"RivalInfoUI\(Clone\)/ships_container/ships/"
                r"(?:main|vanguard)/ShipCardTpl\(Clone\)/content/"
                r"dockyard/lv/Text$",
                text.path,
            )
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
            and re.fullmatch(r"[0-9]{1,3}", text.text.strip())
        )
        return bool(len(start) == 1 and len(titles) == 1 and 1 <= len(levels) <= 6)

    def exercise_opponent_levels(self) -> Tuple[int, int, int, int, int, int]:
        """Return packed main/vanguard levels, padding empty slots with zero."""

        if not self.exercise_opponent_detail_visible():
            raise SemanticGateClosed("exercise opponent detail identity is not proven")
        state = self.read_ui_state()
        result: List[int] = []
        for fleet in ("main", "vanguard"):
            suffix = (
                "RivalInfoUI(Clone)/ships_container/ships/{0}/"
                "ShipCardTpl(Clone)/content/dockyard/lv/Text"
            ).format(fleet)
            matches = sorted(
                (
                    text for text in state.texts
                    if text.path.endswith(suffix)
                    and text.active_in_hierarchy and text.active_and_enabled
                    and not text.truncated and text.bounds is not None
                    and re.fullmatch(r"[0-9]{1,3}", text.text.strip())
                ),
                key=lambda text: text.bounds.left if text.bounds is not None else -1,
            )
            if not 1 <= len(matches) <= 3:
                raise SemanticGateClosed("exercise opponent fleet levels are ambiguous")
            values = [int(text.text.strip()) for text in matches]
            if any(not 1 <= value <= 150 for value in values):
                raise SemanticGateClosed("exercise opponent level is outside bounds")
            result.extend(values + [0] * (3 - len(values)))
        return tuple(result)  # type: ignore[return-value]

    def click_exercise_opponent_back(self, *, expected=None) -> ActionReceipt:
        """Dismiss only the mounted rival panel, using the verified native back anchor."""
        from .exercise_rival import RivalBackReceipt, panel

        state = self.read_state()
        target = panel(self, state, self.read_ui_state())
        if ((expected is not None and target != expected)
                or self._foreground_component() != self.fingerprint.component):
            raise SemanticGateClosed("Exercise rival changed before closing")
        self._tap(round(target.anchor.x), round(target.anchor.y))
        return RivalBackReceipt(
            semantic_id="exercise/opponent/back", generation=state.generation, point=target.anchor,
            bounds=target.bounds, path=target.path, remaining=target.remaining, rival_key=target.key)


    def click_exercise_award_info_close(self) -> ActionReceipt:
        """Close the exact standalone Exercise AwardInfo result popup."""

        state = self.read_state()
        if not any(button.active_in_hierarchy and button.active_and_enabled
                   and '/AwardInfoUI(Clone)/' in button.path
                   for button in state.buttons):
            # The preceding presence read can describe a departing reward.
            # Classify absence before input, using this one current snapshot.
            raise SemanticTargetMissing("exercise award-info page is absent")
        matches = self._matches(state, "reward/award-info/close")
        if not matches:
            raise SemanticTargetMissing("exercise award-info close target is absent")
        if len(matches) != 1:
            raise SemanticGateClosed("exercise award-info close target is ambiguous")
        target = matches[0]
        if (
            not target.active_in_hierarchy or not target.active_and_enabled
            or not target.interactable or target.raycast_top is not True
            or target.point is None or target.bounds is None
            or not target.bounds.contains(target.point)
        ):
            raise SemanticGateClosed("exercise award-info close target is invalid")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="exercise/reward/close", generation=state.generation,
            point=target.point, bounds=target.bounds, path=target.path,
        )

    def exercise_reward_item_info_visible(self) -> bool:
        state = self.read_state()
        cancel = self._matches(state, "reward/item-info/cancel")
        ui_state = self.read_ui_state()
        item_texts = tuple(
            text for text in ui_state.texts
            if "/Msgbox(Clone)/window/single_item_panel/" in text.path
            and text.active_in_hierarchy and text.active_and_enabled
            and not text.truncated and text.bounds is not None
        )
        return bool(len(cancel) == 1 and cancel[0].actionable and item_texts)

    def click_exercise_reward_item_info_cancel(self) -> ActionReceipt:
        if not self.exercise_reward_item_info_visible():
            raise SemanticGateClosed("exercise reward item-info prompt is absent")
        state = self.read_state()
        target = self._unique(state, "reward/item-info/cancel")
        if target.point is None or target.bounds is None:
            raise SemanticGateClosed("exercise reward item-info cancel is invalid")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="exercise/reward/item-info/cancel",
            generation=state.generation, point=target.point,
            bounds=target.bounds, path=target.path,
        )

    def exercise_merit_shop_visible(self) -> bool:
        state = self.read_state()
        cards = tuple(
            button for button in state.buttons
            if re.fullmatch(r"[0-9]", button.name)
            and "/ShopSupplyShopUI(Clone)/scroll/content/" in button.path
            and button.active_in_hierarchy and button.active_and_enabled
        )
        return bool(
            len(cards) == 10
            and len(self._matches(state, "exercise/merit-shop/close")) == 1
        )

    def click_exercise_merit_shop_close(self) -> ActionReceipt:
        if not self.exercise_merit_shop_visible():
            raise SemanticGateClosed("exercise merit shop is absent")
        state = self.read_state()
        target = self._unique(state, "exercise/merit-shop/close")
        if (
            not target.active_in_hierarchy or not target.active_and_enabled
            or not target.interactable or target.raycast_top is not None
            or target.point is None or target.bounds is None
        ):
            raise SemanticGateClosed("exercise merit shop close is invalid")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="exercise/merit-shop/close", generation=state.generation,
            point=target.point, bounds=target.bounds, path=target.path,
        )

    def exercise_duel_hp(self) -> Tuple[float, float]:
        """Read the exact attacker/defender duel bars used by upstream Exercise."""

        state = self.read_state()
        pauses = self._matches(state, "exercise/combat/pause")
        if len(pauses) != 1:
            raise SemanticGateClosed("exercise combat identity is not proven")
        return self._exercise_duel_bars(self.read_ui_state())

    @staticmethod
    def _exercise_duel_bars(ui_state) -> Tuple[float, float]:
        values = []
        pending = False
        for side in ("leftDamageBar", "rightDamageBar"):
            suffix = (
                "CombatUIStandard(Clone)/DuelDamageRate/{0}/bar/progress"
            ).format(side)
            matches = tuple(
                image for image in ui_state.images
                if image.path.endswith(suffix)
                and image.active_in_hierarchy and image.active_and_enabled
            )
            if not matches:
                pending = True
                continue
            if (len(matches) != 1 or matches[0].bounds is None
                    or matches[0].truncated
                    or not 0.0 <= matches[0].fill_amount <= 1.0):
                raise SemanticGateClosed("exercise duel HP bar is ambiguous")
            values.append(float(matches[0].fill_amount))
        if pending:
            raise SemanticExerciseHpNotReady("exercise duel HP bars have not mounted")
        return (values[0], values[1])

    def inherited_exercise_grade(self, state, ui_state) -> bool:
        """Only the EN relogin route can inherit a completed duel."""
        return (self.fingerprint.package == 'com.YoStarEN.AzurLane'
                and self.exercise_duel_grade(state, ui_state))

    def exercise_duel_grade(self, state, ui_state) -> bool:
        """Read-only identity of a completed duel, never an active battle."""
        if (state.generation != ui_state.generation or ui_state.skipped_count
                or ui_state.image_truncated or ui_state.snapshot.get('text_truncated') is not False
                or ui_state.snapshot.get('toggle_truncated') is not False
                or not self.fingerprint.expected_pid or state.snapshot.get('pid') != self.fingerprint.expected_pid
                or ui_state.snapshot.get('pid') != self.fingerprint.expected_pid
                or self._matches(state, 'exercise/combat/pause')
                or self._matches(state, 'exercise/combat/leave')
                or self._matches(state, 'exercise/combat/quit-confirm')):
            return False
        pages = self._daily_battle_result_buttons(state)
        if (len(pages) != 1 or not pages[0].actionable
                or pages[0].path != 'OverlayCamera/Overlay/UIMain/NewBattleResultEmptyUI(Clone)/NewBattleResultGradePage(Clone)'
                or any(b is not pages[0] and b.actionable for b in state.buttons)
                or self._blocking_rules(state, 'daily/battle/result')):
            return False
        # A Daily or an Operation Siren grade alone is not duel evidence.
        vs = [i for i in ui_state.images if i.active_in_hierarchy
              and i.path == 'UICamera/Canvas/UIMain/CombatUIStandard(Clone)/DuelDamageRate/VSLabel']
        if (len(vs) != 1 or vs[0].truncated or not vs[0].active_and_enabled or not vs[0].bounds
                or vs[0].sprite != 'VS_hp_bar02'):
            return False
        titles = [t for t in ui_state.texts if t.active_in_hierarchy and t.path ==
                  'OverlayCamera/Overlay/UIMain/NewBattleResultEmptyUI(Clone)/Effect/bg03/Text']
        if (len(titles) != 1 or not titles[0].active_and_enabled or not titles[0].bounds
                or titles[0].truncated or titles[0].text.strip() not in ('VICTORY', 'DEFEAT')):
            return False
        self._exercise_duel_bars(ui_state)
        return True

    def click_exercise_combat_pause(self) -> ActionReceipt:
        self.exercise_duel_hp()
        state = self.read_state()
        if not self._matches(state, 'exercise/combat/pause'):
            # The pause control can disappear immediately after the HP
            # observation. Preserve the same pre-input refusal as above.
            raise SemanticGateClosed("exercise combat identity is not proven")
        target = self._unique(state, "exercise/combat/pause")
        if (
            not target.active_in_hierarchy or not target.active_and_enabled
            or not target.interactable or target.raycast_top is not None
            or target.point is None or target.bounds is None
            or not target.bounds.contains(target.point)
            or self._blocking_rules(state, 'exercise/combat/pause')
            or self._foreground_component() != self.fingerprint.component
        ):
            raise SemanticGateClosed("exercise pause target is invalid")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="exercise/combat/pause", generation=state.generation,
            point=target.point, bounds=target.bounds, path=target.path,
        )

    def exercise_combat_pause_menu_visible(self) -> bool:
        state = self.read_state()
        target = self._matches(state, "exercise/combat/leave")
        pause = self._matches(state, "exercise/combat/pause")
        return bool(
            len(target) == 1 and len(pause) == 1
            and target[0].active_in_hierarchy
            and target[0].active_and_enabled
            and target[0].interactable
            and target[0].raycast_top is None
            and target[0].point is not None
            and target[0].bounds is not None
            and target[0].bounds.contains(target[0].point)
        )

    def click_exercise_combat_leave(self) -> ActionReceipt:
        if not self.exercise_combat_pause_menu_visible():
            raise SemanticGateClosed("exercise pause menu is absent")
        state = self.read_state()
        target = self._unique(state, "exercise/combat/leave")
        if target.point is None or target.bounds is None:
            raise SemanticGateClosed("exercise leave target is invalid")
        if (self._blocking_rules(state, 'exercise/combat/leave')
                or self._foreground_component() != self.fingerprint.component):
            raise SemanticGateClosed('combat leave is covered or foreground changed')
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="exercise/combat/leave", generation=state.generation,
            point=target.point, bounds=target.bounds, path=target.path,
        )

    def exercise_combat_quit_confirm_visible(self) -> bool:
        state = self.read_state()
        confirm = self._matches(state, "exercise/combat/quit-confirm")
        cancel = tuple(
            button for button in state.buttons
            if button.path.endswith(
                "Overlay/UIMain/Msgbox(Clone)/window/button_container/"
                "custom_button_1(Clone)"
            )
            and button.active_in_hierarchy and button.active_and_enabled
            and button.interactable
        )
        pause = self._matches(state, "exercise/combat/pause")
        ui_state = self.read_ui_state()
        message = tuple(
            text for text in ui_state.texts
            if text.path.endswith("Overlay/UIMain/Msgbox(Clone)/window/msg_panel/content")
            and text.active_in_hierarchy and text.active_and_enabled
            and not text.truncated and bool(text.text.strip())
        )
        return bool(
            len(confirm) == 1 and len(cancel) == 1
            and len(pause) == 1 and len(message) == 1
            and confirm[0].active_in_hierarchy
            and confirm[0].active_and_enabled
            and confirm[0].interactable
            and confirm[0].raycast_top is None
            and confirm[0].point is not None
            and confirm[0].bounds is not None
            and confirm[0].bounds.contains(confirm[0].point)
        )

    def click_exercise_combat_quit_confirm(self) -> ActionReceipt:
        if not self.exercise_combat_quit_confirm_visible():
            raise SemanticGateClosed("exercise quit confirmation is absent")
        state = self.read_state()
        target = self._unique(state, "exercise/combat/quit-confirm")
        if target.point is None or target.bounds is None:
            raise SemanticGateClosed("exercise quit confirmation is invalid")
        if (self._blocking_rules(state, 'exercise/combat/quit-confirm')
                or self._foreground_component() != self.fingerprint.component):
            raise SemanticGateClosed('combat quit confirmation is covered or foreground changed')
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="exercise/combat/quit-confirm",
            generation=state.generation, point=target.point,
            bounds=target.bounds, path=target.path,
        )
