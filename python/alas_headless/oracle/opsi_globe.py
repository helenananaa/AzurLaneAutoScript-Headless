"""Opsi globe for the typed ALAS boundary."""

from __future__ import annotations

import re
import math
from typing import Tuple
from .opsi_zones import EN_MARKINGS, EN_SPECIAL_ZONES, en_zone_row
from .opsi_file_selector import file_title, search_profile, verify_local_inputs
from .contracts import (
    ActionReceipt,
    Bounds,
    OperationSirenGlobeState,
    OperationSirenGlobeSwipeReceipt,
    Point,
    UiState,
)
from .errors import SemanticReadUnavailable
from .errors import SemanticGateClosed, SemanticTargetMissing, SemanticViewportReanchorRequired, SemanticGlobeSelectionMissed, SemanticInputBlocked, SemanticTargetNotActionable


class OpsiGlobeOracle:
    """Opsi globe operations sharing the oracle frame and input boundary."""

    def _en_globe_profile(self):
        if getattr(getattr(self, "fingerprint", None), "package", None) == "com.YoStarEN.AzurLane":
            from ..adapter.en_restart import current_profile
            from ..adapter.task_lifecycle import current_semantic_task
            profile = current_profile.get()
            if (profile and profile.active_command and profile.active_command == current_semantic_task()
                    and profile.verified_pid and profile.verified_pid == self.fingerprint.expected_pid):
                return profile
        return None

    def _en_exploration(self):
        profile = self._en_globe_profile()
        if profile and profile.active_command in ("opsi_explore", "opsi_stronghold"):
            return profile
        return None

    def _en_file_overlay(self, ui, expected, area_pos):
        """A zero-cost file overlay never proves a destination or permits zone entry."""
        profile = search_profile(self)
        if not profile or profile.pending_file_pin is not None or not self._en_file_panel(ui):
            return False
        if profile.active_command == 'opsi_stronghold':
            from .opsi_file_selector import stronghold_pin
            verify_local_inputs(profile, 1)
            pin = stronghold_pin(expected, ui.generation, area_pos, profile.verified_pid)
            if pin is None:
                return False
            profile.pending_file_pin = pin
            return True
        # Explore uses its own zone_has_safe route.
        if profile.active_command == 'opsi_explore' and expected == '卡利比安海D' and tuple(area_pos) == (378, 77):
            profile.pending_file_pin = (expected, ui.generation)
            return True
        return False

    def _en_file_panel(self, ui):
        root = "SVFloatPanel(Clone)/point/line/bg/"

        def texts(path):
            return [re.sub(r"<[^>]*>", "", t.text).strip() for t in ui.texts
                    if t.path.endswith(root + path) and t.active_in_hierarchy and t.active_and_enabled
                    and not t.truncated and t.bounds is not None]

        cost = texts("enter/cost/Text")
        label = file_title(self)
        if label == '档案海域' and (ui.snapshot.get('text_truncated') is not False
                              or ui.snapshot.get('toggle_truncated') is not False
                              or ui.snapshot.get('pid') != self.fingerprint.expected_pid):
            return False
        return (self.fingerprint.package in ("com.YoStarEN.AzurLane", "com.bilibili.azurlane")
                and not ui.skipped_count and not ui.image_truncated
                and texts("title/name/subText") == [label]
                and texts("icon/marking/Text") == [label]
                and len(cost) == 1 and re.fullmatch(r"[0-9]+/0", cost[0]) is not None)

    @staticmethod
    def _globe_reset_days(text: str, *, en=False) -> int:
        if en:
            days = re.fullmatch(r"Operation Siren resets in\s+([0-9]+)\s+day\(s\)", text)
            if days is not None:
                return int(days.group(1))
            tomorrow = re.fullmatch(r"Operation Siren resets tomorrow at\s+([0-9]{1,2})", text)
            if tomorrow is not None and int(tomorrow.group(1)) < 24:
                return 1
            raise SemanticGateClosed("operation siren globe reset text is malformed")
        days = re.fullmatch(r"距离大型作战重置\s*([0-9]+)\s*天", text)
        if days is not None:
            return int(days.group(1))
        tomorrow = re.fullmatch(r"大型作战将于明日\s*([0-9]{1,2})\s*点重置", text)
        if tomorrow is not None and 0 <= int(tomorrow.group(1)) < 24:
            # This native calendar label explicitly identifies the next day;
            # do not infer a duration or synthesize it from the host clock.
            return 1
        raise SemanticGateClosed("operation siren globe reset text is malformed")

    def _globe_zone_label(self, text):
        if self.fingerprint.package != "com.YoStarEN.AzurLane":
            return text
        # ALAS' shared globe ports use the CN labels for the zone type.
        if text not in EN_MARKINGS:
            raise SemanticGateClosed("unreviewed EN zone type: " + text)
        return EN_MARKINGS[text]

    def click_operation_siren_globe(self) -> ActionReceipt:
        """Open the world map from a proven Operation Siren local map."""

        self.operation_siren_state()
        state = self.read_state()
        target = self._unique(state, "os/map/globe")
        # A zone transfer can publish the local map before the loading
        # overlay has left. Wait only for that exact blocker, before input.
        blockers = self._blocking_rules(state, "os/map/globe")
        if blockers and all(rule.blocker_id == "loading" for rule in blockers):
            original, owner = state, target.raw.get("instance_id")
            if type(owner) is not int or not owner:
                raise SemanticInputBlocked("os/map/globe", state.generation, ["loading"])
            for _ in range(32):
                self._sleep(.25)
                if self._foreground_component() != self.fingerprint.component:
                    raise SemanticGateClosed("game activity is not top-resumed")
                current = self.read_state()
                if (current.generation < state.generation or current.scene_handle != original.scene_handle
                        or current.snapshot["pid"] != original.snapshot["pid"]):
                    raise SemanticGateClosed("world map owner changed during loading")
                state = current
                blockers = self._blocking_rules(state, "os/map/globe")
                if any(b.blocker_id != "loading" for b in blockers):
                    raise SemanticInputBlocked("os/map/globe", state.generation,
                                               [b.blocker_id for b in blockers])
                if not blockers and state.generation > original.generation:
                    self.operation_siren_state()
                    state = self.read_state()
                    target = self._unique(state, "os/map/globe")
                    if (target.raw.get("instance_id") != owner or state.scene_handle != original.scene_handle
                            or state.snapshot["pid"] != original.snapshot["pid"] or state.generation < current.generation):
                        raise SemanticGateClosed("world map entrance changed during loading")
                    break
            else:
                raise SemanticInputBlocked("os/map/globe", state.generation, ["loading"])
        if not (
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.raycast_top is None
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
            and not self._blocking_rules(state, "os/map/globe")
        ):
            raise SemanticGateClosed("operation siren globe entrance is not actionable")
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("game activity is not top-resumed")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        receipt = ActionReceipt(
            semantic_id="os/map/globe", generation=state.generation,
            point=target.point, bounds=target.bounds, path=target.path,
        )
        # A later panel error must not hide the already dispatched entry.
        if self._mission_action_sink is not None:
            self._mission_action_sink(receipt)
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("game activity changed after globe entry")

        def ready_globe():
            if self.operation_siren_exit_prompt_visible():
                if self.read_state().generation <= state.generation:
                    raise SemanticGateClosed("globe entry prompt is not newer than input")
                # Native navigation handles the expected leave confirmation
                # on its next screenshot; this port must not wait for that
                # loop to confirm while blocking inside its first click.
                return
            # The back Button can mount before its selected-zone panel. ALAS'
            # subsequent globe_update requires that complete typed panel.
            self.operation_siren_globe_state()
            if self.read_state().generation <= state.generation:
                raise SemanticGateClosed("globe entry destination is not newer than input")

        # One input, followed only by complete typed reads. This publication
        # wait leaves task selection and navigation with the original ALAS.
        self._retry_transition_read(ready_globe, attempts=32)
        return receipt

    def _operation_siren_globe_zone_name_from_ui(self, ui_state: UiState, *, marking=None) -> str:
        path = "SVFloatPanel(Clone)/point/line/bg/title/name/subText"
        matches = tuple(
            text
            for text in ui_state.texts
            if text.path.endswith(path)
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
        )
        if len(matches) != 1:
            raise SemanticGateClosed(
                "operation siren selected-zone title is absent or ambiguous"
            )
        decorated = re.sub(r"<[^>]*>", "", matches[0].text).strip()
        zone_name = re.split(r"\s*[-—–－]\s*", decorated, maxsplit=1)[0].strip()
        if not zone_name:
            raise SemanticGateClosed("operation siren selected-zone title is empty")
        if self.fingerprint.package == "com.YoStarEN.AzurLane":
            if decorated == "File Zones":
                return "档案海域"
            # Native globe selection passes zone.cn as the expected identity,
            # even when the local map reader uses the English zone title.
            return en_zone_row(decorated, marking=marking)["cn"]
        return zone_name

    def operation_siren_globe_state(self, *, selector=False) -> OperationSirenGlobeState:
        """Read a pin. Only explicit menu observations can use the moved marking."""

        button_state = self.read_state()
        back = self._unique(button_state, "os/globe/map")
        if not (
            back.active_in_hierarchy
            and back.active_and_enabled
            and back.interactable
            and back.raycast_top is None
            and back.point is not None
            and back.bounds is not None
            and back.bounds.contains(back.point)
        ):
            raise SemanticGateClosed("operation siren globe identity is absent")
        # ``read_state`` just proved the foreground component and package-pinned
        # observer identity.  Read the adjacent UI projection without another
        # expensive dumpsys call, then enforce generation coherence below.
        ui_state = self.read_ui_state(check_foreground=False)
        if not (
            button_state.generation
            <= ui_state.generation
            <= button_state.generation + 2
        ):
            raise SemanticGateClosed("operation siren globe snapshots are not coherent")

        def suffix(path: str) -> str:
            matches = tuple(
                text
                for text in ui_state.texts
                if text.path.endswith(path)
                and text.active_in_hierarchy
                and text.active_and_enabled
                and not text.truncated
                and text.bounds is not None
            )
            if len(matches) != 1:
                raise SemanticGateClosed(
                    "operation siren globe text is absent or ambiguous: " + path
                )
            return re.sub(r"<[^>]*>", "", matches[0].text).strip()

        # The globe pin decorates the canonical zone name with its current
        # state (for example ``NA海域西北D-安全海域``).  ALAS owns
        # zone resolution and its Zone table contains the undecorated name,
        # just like the local-map OCR path after it removes the same suffix.
        # Keep the typed boundary equivalent by exposing only that base name.
        marking_path = "SVFloatPanel(Clone)/point/line/bg/icon/marking/Text"
        if selector:
            # EN reparents the marking when opening the type selector. The
            # dropdown header, checked toggle and decorated title must agree.
            mask = self._unique(button_state, "os/globe/zone-type-mask")
            header = suffix("SVFloatPanel(Clone)/select_mask/marking/Text")
            if (self.fingerprint.package != "com.YoStarEN.AzurLane"
                    or ui_state.generation != button_state.generation or ui_state.skipped_count
                    or ui_state.image_truncated or ui_state.snapshot.get("text_truncated") is not False
                    or ui_state.snapshot.get("toggle_truncated") is not False
                    or not mask.active_in_hierarchy or not mask.active_and_enabled or not mask.interactable
                    or mask.raycast_top is False or not mask.bounds
                    or self._blocking_rules(button_state, "os/globe/zone-switch")
                    or not self._en_zone_selector_ready(ui_state, header)):
                raise SemanticGateClosed("EN globe selector is not ready")
            old = [t for t in ui_state.texts if t.active_in_hierarchy and t.path.endswith(marking_path)]
            if old and (len(old) != 1 or suffix(marking_path) != header):
                raise SemanticGateClosed("EN globe markings disagree")
            zone_type = self._globe_zone_label(header)
        else:
            zone_type = self._globe_zone_label(suffix(marking_path))
        zone_name = self._operation_siren_globe_zone_name_from_ui(ui_state, marking=zone_type)
        if self.fingerprint.package == "com.YoStarEN.AzurLane" and "档案海域" in (zone_name, zone_type):
            from ..adapter.task_lifecycle import current_semantic_task
            profile = self._en_exploration()
            switching = (profile and profile.pending_file_pin
                         and ui_state.generation >= profile.pending_file_pin[1])
            if (zone_name != zone_type or not (current_semantic_task() == "opsi_archive" or switching)
                    or not re.fullmatch(r"[0-9]+/0", suffix("SVFloatPanel(Clone)/point/line/bg/enter/cost/Text"))):
                raise SemanticGateClosed("unverified EN file zone or nonzero entry cost")
        danger = suffix("SVFloatPanel(Clone)/point/line/bg/danger_text")
        zone_progress = suffix(
            "SVFloatPanel(Clone)/point/line/bg/title/achievement/number"
        )
        world_root = "top/adapt/right_chapter/line/display_panel/world_info/"
        world_progress = suffix(world_root + "explore/achievement/number")
        suppression = suffix(world_root + "explore/pressing/number")
        mileage = suffix(world_root + "explore/mileage/number")
        fleet_power = suffix(world_root + "power/bg/Number")
        # Global buff 401 raises buff_attack. buff_damage is the third
        # adaptability value used by ALAS's monthly boss check.
        offense = suffix(world_root + "buff/buff_attack/Text")
        survival = suffix(world_root + "buff/buff_health/Text")
        tactical = suffix(world_root + "buff/buff_damage/Text")
        reset = suffix("top/adapt/top_chapter/reset_coutdown/Text")

        def fraction(value: str, label: str) -> Tuple[int, int]:
            match = re.fullmatch(r"([0-9]+)/([0-9]+)", value)
            if match is None:
                raise SemanticGateClosed("operation siren " + label + " is malformed")
            actual, capacity = map(int, match.groups())
            if actual > capacity:
                raise SemanticGateClosed(
                    "operation siren " + label + " is inconsistent"
                )
            return actual, capacity

        zone_actual, zone_capacity = fraction(zone_progress, "zone progress")
        world_actual, world_capacity = fraction(world_progress, "world progress")
        reset_days = self._globe_reset_days(reset, en=self.fingerprint.package == "com.YoStarEN.AzurLane")
        integer_values = (
            danger,
            suppression,
            mileage,
            fleet_power,
            offense,
            survival,
            tactical,
        )
        if (
            not zone_name
            or zone_type
            not in {
                "危险海域",
                "普通海域",
                "安全海域",
                "隐秘海域",
                "深渊海域",
                "塞壬要塞",
                "档案海域",
                "未知海域",
            }
            or world_capacity == 0
            or any(re.fullmatch(r"[0-9]+", value) is None for value in integer_values)
        ):
            raise SemanticGateClosed("operation siren globe summary is malformed")
        if self.fingerprint.package == "com.YoStarEN.AzurLane":
            levels = {"塞壬要塞": (7,), "深渊海域": range(3, 7), "隐秘海域": range(1, 7), "未知海域": (7,)}
            if zone_type in levels and int(danger) not in levels[zone_type]:
                raise SemanticGateClosed("EN special zone hazard does not match the selected type")
        if zone_type == "塞壬要塞":
            stronghold_images = {
                "SVFloatPanel(Clone)/point/line/bg/icon": "daxuanwo",
                "SVFloatPanel(Clone)/point/line/bg/icon/marking": "mark_danger",
                "SVFloatPanel(Clone)/point/line/bg/icon/marking/mark_bg": (
                    "mark_bg_danger"
                ),
                "SVFloatPanel(Clone)/point/line/bg/sairen": "sairen_mask",
                "SVFloatPanel(Clone)/point/line/bg": "bg_danger",
                "SVFloatPanel(Clone)/point": "click_point_danger",
            }
            for path, sprite in stronghold_images.items():
                matches = tuple(
                    image
                    for image in ui_state.images
                    if image.path.endswith(path)
                    and image.active_in_hierarchy
                    and image.active_and_enabled
                )
                if (len(matches) != 1 or matches[0].sprite != sprite
                        or matches[0].truncated or matches[0].bounds is None):
                    raise SemanticGateClosed(
                        "operation siren stronghold marker is absent or ambiguous"
                    )
        return OperationSirenGlobeState(
            zone_name=zone_name,
            zone_type=zone_type,
            danger_level=int(danger),
            zone_achievement=zone_actual,
            zone_achievement_capacity=zone_capacity,
            world_achievement=world_actual,
            world_achievement_capacity=world_capacity,
            suppression=int(suppression),
            mileage=int(mileage),
            fleet_power=int(fleet_power),
            offense_adaptability=int(offense),
            survival_adaptability=int(survival),
            tactical_adaptability=int(tactical),
            reset_days=reset_days,
        )

    def operation_siren_globe_visible(self) -> bool:
        """Recognize the ready globe, including an unpinned detail panel."""

        try:
            self._require_operation_siren_globe_visible()
        except (SemanticGateClosed, SemanticTargetMissing):
            return False
        return True

    def _require_operation_siren_globe_visible(self):
        """Keep the original identity failure visible at the input boundary."""
        state = self.read_state()
        back = self._unique(state, "os/globe/map")
        if not (
            back.active_in_hierarchy
            and back.active_and_enabled
            and back.bounds is not None
        ):
            raise SemanticGateClosed('globe drag identity is unavailable')
        blockers = self._blocking_rules(state, 'os/globe/map')
        if blockers:
            raise SemanticGateClosed('globe is obscured: ' + ','.join(rule.blocker_id for rule in blockers))
        return state

    def operation_siren_globe_unpin(self, *, precondition_oracle=None) -> OperationSirenGlobeSwipeReceipt:
        """Dismiss one exact selected-zone pin with its required short drag."""

        if self._swipe is None:
            raise SemanticGateClosed("operation siren globe swipe backend is absent")
        source = self if precondition_oracle is None else precondition_oracle
        # Camera/panel easing can briefly cover every exported native anchor.
        # Retry only complete observation before input. The gesture and its
        # postcondition stay outside this read helper and are not repeated.
        def prepare():
            nonlocal source
            try:
                ui_state, candidates = source._operation_siren_globe_unpin_targets()
            except SemanticGateClosed:
                # A screenshot acquired during panel easing cannot become
                # complete by rereading that same immutable frame. The existing
                # bounded preparation retry must observe the live publication.
                source = self
                raise
            # Re-read the complete native proof if foreground or easing changes
            # during preparation. No gesture has been dispatched at this point.
            foreground = self._foreground_component()
            if foreground != self.fingerprint.component:
                raise SemanticGateClosed('game activity is not top-resumed before globe unpin: ' + foreground)
            # The explicit check above owns this adjacent state read.
            adjacent = self.read_state(check_foreground=False)
            blockers = self._blocking_rules(adjacent, 'os/globe/map')
            if blockers:
                names = tuple(rule.blocker_id for rule in blockers)
                profile = self._en_exploration()
                if (profile and profile.active_command == 'opsi_stronghold' and not profile.pending_file_pin
                        and isinstance(blockers, tuple) and names
                        and all(name in ('loading', 'guild-message') for name in names)
                        and adjacent.snapshot.get('pid') == profile.verified_pid
                        and adjacent.snapshot.get('package') == self.fingerprint.package
                        and adjacent.generation >= ui_state.generation):
                    # The immutable projection was clear but the next live
                    # state is covered. Never reuse its old drag segments.
                    cover = SemanticInputBlocked('os/globe/zone/unpin', adjacent.generation,
                                                 names, observed_state=adjacent)
                    return ui_state, candidates, cover
                raise SemanticGateClosed(
                    'operation siren globe is obscured before unpin: foreground='
                    + foreground + '; blockers=' + ','.join(names))
            return ui_state, candidates, None

        ui_state, candidates, cover = self._retry_transition_read(prepare)
        ui_state, candidates = self._settle_search_pin(ui_state, candidates, cover=cover)
        # Unknown path proofs remain outside the read retry. Each native
        # candidate must still own its complete segment before one gesture.
        for start, end in candidates:
            if self.operation_siren_globe_drag_owned(start, end):
                break
        else:
            raise SemanticGateClosed('globe unpin path is outside the owned plane')
        foreground = self._foreground_component()
        final = self.read_state(check_foreground=False)
        blockers = self._blocking_rules(final, 'os/globe/map')
        if foreground == self.fingerprint.component and blockers:
            profile = self._en_exploration()
            if profile and profile.active_command == 'opsi_stronghold' and not profile.pending_file_pin:
                raise SemanticInputBlocked('os/globe/zone/unpin', final.generation,
                                           tuple(r.blocker_id for r in blockers), observed_state=final)
        if foreground != self.fingerprint.component or blockers:
            raise SemanticGateClosed(
                'globe changed after unpin drag proof: foreground=' + foreground
                + '; blockers=' + ','.join(rule.blocker_id for rule in blockers))
        # Let the Unity input loop observe movement across multiple frames.
        # A 600ms gesture has also selected its anchor instead of dragging.
        duration_ms = 2000
        self._swipe(*start, *end, duration_ms)
        for _ in range(16):
            self._sleep(0.25)
            after = self.read_ui_state(check_foreground=False)
            remaining = self._active_globe_pins(after)
            if after.generation > ui_state.generation and not remaining:
                # Selecting another zone can briefly hide this panel too.
                # Match ALAS' one-second absence confirmation, then require
                # another fresh generation rather than accepting that gap.
                self._sleep(1.0)
                settled = self.read_ui_state()
                if settled.generation <= after.generation or self._active_globe_pins(settled):
                    continue
                if not self.operation_siren_globe_visible():
                    # Pin and globe publication can settle on different ticks.
                    # Keep waiting within this existing postcondition budget;
                    # no second gesture or success receipt is authorized here.
                    continue
                return OperationSirenGlobeSwipeReceipt(
                    "os/globe/zone/unpin", ui_state.generation, settled.generation, start, end, duration_ms)
        self._check_unchanged_search_pin(ui_state, start, end)
        raise SemanticGateClosed("operation siren selected-zone unpin was not proven; no repeated drag")

    @staticmethod
    def _active_globe_pins(ui):
        # A partial projection may omit the selected pin. Even two advancing
        # generations do not prove its absence when either view is incomplete.
        if ui.image_truncated or ui.skipped_count:
            raise SemanticGateClosed("operation siren globe pin observation is incomplete")
        return tuple(image for image in ui.images if image.active_in_hierarchy
                     and image.path.endswith("SVFloatPanel(Clone)/point"))

    def _settle_search_pin(self, ui, candidates, *, cover=None):
        """Do not start an EN search drag during the selected panel's opening animation."""
        profile = self._en_exploration()
        if not profile or profile.active_command != 'opsi_stronghold' or profile.pending_file_pin:
            if cover is not None:
                raise SemanticGateClosed('globe search owner changed under cover')
            return ui, candidates

        def selection(frame):
            root = 'SVFloatPanel(Clone)/point/line/bg'
            values = []
            for suffix in ('/title/name/subText', '/icon/marking/Text'):
                matches = [t for t in frame.texts if t.active_in_hierarchy and t.path.endswith(root + suffix)]
                if (len(matches) != 1 or matches[0].truncated or not matches[0].active_and_enabled
                        or not matches[0].bounds or not matches[0].text.strip()):
                    raise SemanticGateClosed('globe search pin identity is incomplete')
                values.append(matches[0].text)
            return tuple(values)

        def layout(frame, paths):
            pins = self._active_globe_pins(frame)
            panels = [i for i in frame.images if i.active_in_hierarchy
                      and i.path.endswith('SVFloatPanel(Clone)/point/line/bg')]
            if (len(pins) != 1 or len(panels) != 1 or not panels[0].active_and_enabled
                    or panels[0].truncated or not panels[0].bounds):
                raise SemanticGateClosed('globe search pin layout is incomplete')
            return pins[0].sprite, pins[0].bounds, panels[0].bounds, frozenset(paths)

        identity, previous = selection(ui), layout(ui, candidates)
        inputs = self.input_dispatch_count
        obstructed = cover
        if cover is not None:
            previous = None
        for _ in range(8 if cover is not None else 4):
            # A clear plane can already be published while the panel moves.
            # Require a second settled observation before the live path proof.
            self._sleep(.5)
            reader, state, fresh = profile.bridge.frame()
            if (fresh.generation != state.generation or fresh.generation <= ui.generation
                    or cover is not None and (fresh.generation <= cover.generation
                                             or state.scene_handle != cover.observed_state.scene_handle)):
                raise SemanticGateClosed('globe search pin did not advance coherently')
            if (state.snapshot.get('pid') != profile.verified_pid
                    or state.snapshot.get('package') != self.fingerprint.package
                    or self.input_dispatch_count != inputs or profile.active_command != 'opsi_stronghold'
                    or profile.pending_file_pin):
                raise SemanticGateClosed('globe search owner changed before unpin')
            if selection(fresh) != identity:
                raise SemanticGateClosed('globe search selection changed before unpin')
            blockers = reader._blocking_rules(state, 'os/globe/map')
            if blockers:
                if not isinstance(blockers, tuple):
                    raise SemanticGateClosed('globe search blocker identity is incomplete')
                names = tuple(rule.blocker_id for rule in blockers)
                obstructed = SemanticInputBlocked('os/globe/zone/unpin', state.generation,
                                                  names, observed_state=state)
                if any(name not in ('loading', 'guild-message') for name in names):
                    raise obstructed
                # Only wait for a transient cover; never dismiss it here. Its
                # anchors and all earlier clear samples are no longer usable.
                previous, ui = None, fresh
                continue
            current, paths = reader._operation_siren_globe_unpin_targets()
            if current.generation != fresh.generation:
                raise SemanticGateClosed('globe search pin and anchors are not coherent')
            observed = layout(current, paths)
            if observed == previous:
                return current, paths
            previous, ui = observed, current
        if obstructed is not None:
            raise obstructed
        raise SemanticGateClosed('globe search pin did not settle before unpin')

    def _check_unchanged_search_pin(self, before, start, end):
        """Only an unchanged, healthy EN scan may yield to ALAS without re-dragging."""
        from .errors import SemanticNavigationPending

        profile = self._en_exploration()
        if not profile or profile.active_command != 'opsi_stronghold' or profile.pending_file_pin:
            return
        expected = self._operation_siren_globe_zone_name_from_ui(before)
        kinds = [t for t in before.texts if t.active_in_hierarchy
                 and t.path.endswith('SVFloatPanel(Clone)/point/line/bg/icon/marking/Text')]
        if (len(kinds) != 1 or kinds[0].truncated or not kinds[0].bounds or not kinds[0].active_and_enabled
                or before.skipped_count or before.image_truncated):
            return
        kind = self._globe_zone_label(kinds[0].text.strip())
        generation = before.generation
        for _ in range(2):
            self._sleep(.2)
            reader, state, ui = profile.bridge.frame()
            if (state.generation != ui.generation or ui.generation <= generation
                    or ui.skipped_count or ui.image_truncated
                    or state.snapshot.get('pid') != profile.verified_pid
                    or state.snapshot.get('package') != self.fingerprint.package
                    or reader._blocking_rules(state, 'os/globe/map')
                    or not reader.operation_siren_globe_visible()
                    or self._foreground_component() != self.fingerprint.component):
                return
            pin = reader.operation_siren_globe_state()
            if (pin.zone_name, pin.zone_type) != (expected, kind):
                return
            generation = ui.generation
        raise SemanticNavigationPending(
            'os/globe/zone/unpin', dict(zone=expected, generation=before.generation,
                                         start=list(start), end=list(end)), generation,
            f'要塞搜索仍停在{expected}，已核实原海域，未重复拖动')

    def _operation_siren_globe_unpin_targets(self):
        """Read the exact pin and existing native anchors without input."""
        self.operation_siren_globe_state()
        ui_state = self.read_ui_state(check_foreground=False)
        pins = self._active_globe_pins(ui_state)
        if (len(pins) != 1 or pins[0].name != "point"
                or pins[0].sprite not in {"click_point_safe", "click_point_danger", "click_point_normal"}
                or not pins[0].active_and_enabled or pins[0].truncated or pins[0].bounds is None):
            raise SemanticGateClosed(
                "operation siren selected-zone pin is absent or ambiguous"
            )
        geometry = ui_state.snapshot.get("globe_geometry", {})
        if (geometry.get("status") != 1 or geometry.get("truncated") is not False
                or geometry.get("error_count") != 0
                or geometry.get("camera_path") != "WorldMap3D/Main Camera"):
            raise SemanticGateClosed("operation siren unpin plane observation is unavailable")
        candidates = []
        for marker in geometry.get("objects", []):
            point = marker.get("input_point")
            port_point = marker.get('name') == 'port'
            map_point = marker.get('name') == 'map-projection' and marker.get('path') == 'WorldMap3D/entity/Plane/PointerInfo/GetMapScreenPos'
            if (not (port_point or map_point) or marker.get("truncated") is not False
                    or marker.get("plane_hit") is not True or marker.get("ui_clear") is not True
                    or marker.get("ui_top_path") not in ("", "WorldMap3D/entity/Plane")
                    or not marker.get("plane_instance_id")
                    or not isinstance(point, (list, tuple)) or len(point) != 2
                    or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in point)):
                continue
            start = tuple(int(round(v)) for v in point)
            # Preserve ALAS handle_zone_pinned's (50, -50) request. A shorter
            # gesture can be interpreted as selecting the anchor's zone.
            end = (start[0] + 50, start[1] - 50)
            if all(Bounds(20, 220, 980, 620).contains(Point(*p)) for p in (start, end)):
                candidates.append((start, end))
        if not candidates:
            raise SemanticGateClosed("operation siren unpin has no unobscured typed plane target")
        # Prefer a proven plane anchor away from the selected pin itself.
        # Its projection can coincide with the pin during recentering; other
        # exported anchors remain subject to the same complete drag proof.
        candidates.sort(key=lambda pair: any(
            pins[0].bounds.contains(Point(*point)) for point in pair))
        # A selected panel can cover the default gesture's end while the
        # native anchor itself remains clear. Keep every default path first,
        # then review the same-length reverse drag from those exact anchors.
        # The caller proves the full native path and sends at most one drag.
        for start, _ in tuple(candidates):
            end = (start[0] - 50, start[1] + 50)
            if Bounds(20, 220, 980, 620).contains(Point(*end)):
                candidates.append((start, end))
        if all(pins[0].bounds.contains(Point(*start)) for start, _ in candidates):
            # Recentering can leave the only native anchor inside the selected
            # marker. A short gesture there can reselect it (live r8). Move
            # the same reviewed 50/-50 gesture to its next segment, and prove
            # every input sample on the native plane before sending it. This
            # changes neither the original ALAS intent nor the one-drag limit.
            outside = []
            for start, end in candidates:
                next_end = tuple(2 * b - a for a, b in zip(start, end))
                if (all(Bounds(20, 220, 980, 620).contains(Point(*p))
                        and not pins[0].bounds.contains(Point(*p)) for p in (end, next_end))):
                    outside.append((end, next_end))
            # On the translated globe the floating panel can extend back
            # towards one candidate as it settles. Prefer the already
            # projected segment entirely beyond the opposite edge of the
            # selected pin. This creates no new gesture or fallback.
            if self.fingerprint.package == 'com.YoStarEN.AzurLane' and len(outside) > 1:
                panels = [i.bounds for i in ui_state.images
                          if i.path.endswith('SVFloatPanel(Clone)/point/line/bg')
                          and i.active_in_hierarchy and i.active_and_enabled
                          and i.bounds and not i.truncated]
                pin = pins[0].bounds
                if len(panels) == 1:
                    if panels[0].bottom < pin.top:
                        outside.sort(key=lambda pair: min(p[1] for p in pair) <= pin.bottom)
                    elif panels[0].top > pin.bottom:
                        outside.sort(key=lambda pair: max(p[1] for p in pair) >= pin.top)
            candidates = outside + candidates
        return ui_state, candidates

    def click_operation_siren_globe_map(self) -> ActionReceipt:
        """Return from the proven world map to its selected local zone."""

        state = self._require_operation_siren_globe_visible()
        target = self._unique(state, "os/globe/map")
        assert target.point is not None and target.bounds is not None
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="os/globe/map",
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def operation_siren_globe_port_projection(self, zone_id: int) -> Point:
        """Observe the live port projection, including outside the viewport."""
        if isinstance(zone_id, bool) or not isinstance(zone_id, int) or not 0 <= zone_id <= 7:
            raise SemanticGateClosed("operation siren port mapping is unavailable for this zone")
        if not self.operation_siren_globe_visible():
            raise SemanticGateClosed("operation siren globe identity is absent")
        ui = self.read_ui_state()
        geometry = ui.snapshot.get("globe_geometry", {})
        if (geometry.get("status") != 1 or geometry.get("truncated") is not False
                or geometry.get("error_count") != 0
                or geometry.get("camera_path") != "WorldMap3D/Main Camera"):
            raise SemanticGateClosed("operation siren port geometry is unavailable or incomplete")
        prefix = f"WorldMap3D/entity/sprite_scene/port_{zone_id + 1}/"
        markers = [row for row in geometry.get("objects", [])
                   if row.get("name") == "port" and row.get("path", "").startswith(prefix)]
        if len(markers) != 1 or markers[0].get("truncated") is not False:
            raise SemanticGateClosed("operation siren port marker is absent or ambiguous")
        anchor = markers[0].get("port_anchor")
        if (not isinstance(anchor, list) or len(anchor) != 3
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in anchor)):
            raise SemanticGateClosed("operation siren port root anchor is unavailable")
        projection = markers[0].get("screen")
        if (not isinstance(projection, list) or len(projection) != 3
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in projection)
                or projection[2] <= 0):
            raise SemanticGateClosed("operation siren port projection is unavailable")
        return Point(projection[0], projection[1])

    def _operation_siren_globe_map_projection_record(self, area_pos, *, check_foreground_on_return=True):
        return self._retry_transition_read(
            lambda: self._operation_siren_globe_map_projection_record_once(
                area_pos, check_foreground_on_return=check_foreground_on_return))

    def _operation_siren_globe_map_projection_record_once(self, area_pos, *, check_foreground_on_return=True):
        """Ask the game's PointerInfo to project the original ALAS area intent."""
        if (not isinstance(area_pos, (tuple, list)) or len(area_pos) != 2
                or any(isinstance(v, bool) or not isinstance(v, (int, float))
                       or not math.isfinite(v) for v in area_pos)):
            raise SemanticGateClosed('operation siren map intent is malformed')
        if not self.operation_siren_globe_visible():
            raise SemanticGateClosed('operation siren globe identity is absent')
        before = self.read_ui_state(check_foreground=False)
        ack = self._request('GET /v1/globe-projection %.9g %.9g\n' % tuple(area_pos))
        if (ack.get('status') != 'ok'
                or ack.get('scope') != 'read-only-map-projection'):
            raise SemanticGateClosed('native map projection capability is unavailable')
        for _ in range(20):
            self._sleep(0.1)
            ui = self.read_ui_state(check_foreground=False)
            geometry = ui.snapshot.get('globe_geometry', {})
            if ui.generation <= before.generation:
                continue
            if (geometry.get('status') != 1 or geometry.get('truncated') is not False
                    or geometry.get('error_count') != 0
                    or geometry.get('camera_path') != 'WorldMap3D/Main Camera'):
                raise SemanticGateClosed('native map geometry is incomplete')
            records = [r for r in geometry.get('objects', [])
                       if r.get('name') == 'map-projection'
                       and r.get('path') == 'WorldMap3D/entity/Plane/PointerInfo/GetMapScreenPos'
                       and isinstance(r.get('world_center'), list) and len(r['world_center']) == 3
                       and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                               for v in r['world_center'])
                       # Unity receives float32; nine-digit JSON publication
                       # may differ from the caller's decimal representation.
                       and all(math.isclose(v, expected, rel_tol=2**-23, abs_tol=1e-6)
                               for v, expected in zip(r['world_center'][:2], area_pos))]
            if not records:
                continue
            if len(records) != 1 or records[0].get('truncated') is not False:
                raise SemanticGateClosed('native map projection is ambiguous or truncated')
            screen = records[0].get('screen')
            if (not isinstance(screen, list) or len(screen) != 3
                    or any(isinstance(v, bool) or not isinstance(v, (int, float))
                           or not math.isfinite(v) for v in screen) or screen[2] <= 0):
                raise SemanticGateClosed('native map projection is invalid')
            # The globe read proved foreground before this adjacent async
            # query group. Recheck once on its accepted frame instead of a
            # dumpsys roundtrip on every poll; input checks again at dispatch.
            if (check_foreground_on_return
                    and self._foreground_component() != self.fingerprint.component):
                raise SemanticGateClosed('foreground changed during native map projection')
            return ui, records[0]
        raise SemanticGateClosed('fresh native map projection is unavailable for this intent')

    def operation_siren_globe_map_projection(self, area_pos) -> Point:
        _, record = self._operation_siren_globe_map_projection_record(area_pos)
        return Point(*record['screen'][:2])

    def click_operation_siren_globe_map_zone(self, expected_zone_name: str, area_pos) -> ActionReceipt:
        """Select a non-port through native projection, then prove its named panel."""
        if not expected_zone_name:
            raise SemanticGateClosed('operation siren zone intent is absent')
        for attempt in range(4):
            ui, record = self._operation_siren_globe_map_projection_record(
                area_pos, check_foreground_on_return=False)
            # Keep the accepted projection and blocker snapshot adjacent.
            # A foreground roundtrip here can advance three generations even
            # on an idle globe. Identity is checked before the projection;
            # the mandatory final foreground check remains below, before input.
            state = self.read_state(check_foreground=False)
            if ui.generation <= state.generation <= ui.generation + 2:
                loading_root = 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)'
                top = record.get('ui_top_path')
                loading = bool(
                    record.get('plane_hit') is True and record.get('ui_clear') is False
                    and isinstance(top, str)
                    and (top == loading_root or top.startswith(loading_root + '/'))
                    and all(rule.blocker_id == 'loading' for rule in
                            self._blocking_rules(state, 'os/globe/map')))
                if not loading or attempt == 3:
                    break
                # A known Loading hit can precede the actionable projection.
                # Reuse this existing read window; never tap its covered point.
            if attempt == 3:
                raise SemanticGateClosed('native zone projection snapshots are not coherent')
            self._sleep(0.25)
        point = record.get('input_point')
        if (record.get('plane_hit') is not True or record.get('ui_clear') is not True
                or not record.get('plane_instance_id')
                or not isinstance(point, list) or len(point) != 2
                or any(isinstance(v, bool) or not isinstance(v, (int, float))
                       or not math.isfinite(v) for v in point)):
            # No zone input was dispatched. Keep this readiness refusal in
            # the affected native task's existing failure/re-entry interval.
            raise SemanticTargetNotActionable('os/globe/zone/select', state.generation) from SemanticGateClosed(
                'native zone projection is not actionable: ' + repr(record))
        x, y = point
        if not Bounds(20, 220, 980, 620).contains(Point(x, y)):
            raise SemanticViewportReanchorRequired('native zone projection moved outside map sight; no input sent')
        blockers = self._blocking_rules(state, 'os/globe/map')
        foreground = self._foreground_component()
        if blockers or foreground != self.fingerprint.component:
            raise SemanticGateClosed('native zone projection is obscured or foreground changed: '
                + repr({'generation': state.generation,
                        'blockers': [rule.blocker_id for rule in blockers],
                        'foreground': foreground}))
        self._tap(int(round(x)), int(round(y)))
        for _ in range(24):
            self._sleep(0.25)
            candidate = self.read_ui_state()
            if candidate.generation <= ui.generation:
                continue
            try:
                name = self._operation_siren_globe_zone_name_from_ui(candidate)
            except SemanticGateClosed:
                continue
            if name == "档案海域" and self._en_file_overlay(candidate, expected_zone_name, area_pos):
                return ActionReceipt('os/globe/zone/file-overlay', ui.generation,
                                     Point(x, y), Bounds(x, y, x, y), record['path'])
            if name != expected_zone_name:
                if name == "档案海域" and self._en_file_panel(candidate):
                    from .errors import SemanticFileZoneOverlay
                    raise SemanticFileZoneOverlay(f'档案海域遮挡了{expected_zone_name}，无法确认实际海域，未进入')
                raise SemanticGateClosed('native zone selection resolved a different zone: ' + name)
            return ActionReceipt('os/globe/zone/select', ui.generation,
                                 Point(x, y), Bounds(x, y, x, y), record['path'])
        proof_generation = self._prove_unselected_globe_after_input(ui.generation)
        raise SemanticGlobeSelectionMissed(
            'native zone input produced no pin: ' + repr({
                'zone': expected_zone_name, 'area_pos': list(area_pos),
                'input_generation': ui.generation, 'proof_generation': proof_generation,
                'input_point': [x, y]}),
            unselected=('os/globe/zone/select', ui.generation, proof_generation))

    def _prove_unselected_globe_after_input(self, input_generation: int) -> int:
        # The original ALAS pin loop retries a missed selection. Only hand
        # that decision back after two complete newer unselected globe frames;
        # ambiguous titles, another pin, blockers and stale frames stay closed.
        previous = input_generation
        for _ in range(2):
            self._sleep(0.25)
            candidate = self.read_ui_state()
            current = self.read_state(check_foreground=False)
            back = self._unique(current, 'os/globe/map')
            if (candidate.generation <= previous or candidate.image_truncated
                    or candidate.method_mask & 0xF != 0xF
                    or not candidate.generation <= current.generation <= candidate.generation + 2
                    or not back.active_in_hierarchy or not back.active_and_enabled
                    or not back.interactable or back.bounds is None or back.point is None
                    or not back.bounds.contains(back.point)
                    or self._blocking_rules(current, 'os/globe/map')
                    or self._foreground_component() != self.fingerprint.component
                    or any(text.path.endswith('SVFloatPanel(Clone)/point/line/bg/title/name/subText')
                           for text in candidate.texts)
                    or any(image.path.endswith('SVFloatPanel(Clone)/point')
                           and image.active_in_hierarchy for image in candidate.images)):
                raise SemanticGateClosed('native zone selection postcondition is unavailable')
            previous = candidate.generation
        return previous

    def click_operation_siren_globe_port(self, expected_zone_name: str, zone_id: int, *, native_mask=False) -> ActionReceipt:
        """Select an ALAS-owned port ID through its exact live game marker."""
        if isinstance(zone_id, bool) or not isinstance(zone_id, int) or not 0 <= zone_id <= 7:
            raise SemanticGateClosed("operation siren port mapping is unavailable for this zone")
        if not expected_zone_name or not self.operation_siren_globe_visible():
            raise SemanticGateClosed("operation siren globe identity or port intent is absent")
        minimum_generation = 0
        if native_mask:
            minimum_generation = self.read_ui_state().generation
            ack = self._request('GET /v1/globe-port-input %d\n' % (zone_id + 1))
            if ack.get('status') != 'ok' or ack.get('scope') != 'read-only-port-input':
                self._prove_unselected_globe_after_input(minimum_generation)
                raise SemanticGlobeSelectionMissed('native port input identity capability is unavailable')
            self._sleep(0.1)
        state = self.read_state()
        ui = self.read_ui_state(check_foreground=False)
        if not state.generation <= ui.generation <= state.generation + 2:
            raise SemanticGateClosed("operation siren port frames are incoherent")
        geometry = ui.snapshot.get("globe_geometry", {})
        if (geometry.get("schema") != "alas-headless.globe-geometry/v1"
                or geometry.get("status") != 1 or geometry.get("truncated") is not False
                or geometry.get("error_count") != 0
                or geometry.get("camera_path") != "WorldMap3D/Main Camera"):
            raise SemanticGateClosed("operation siren port geometry is unavailable or incomplete")
        # ALAS port IDs are zero-based (NY=0); the game's port objects
        # use one-based IDs. ALAS retains the canonical name/map metadata.
        prefix = f"WorldMap3D/entity/sprite_scene/port_{zone_id + 1}/"
        markers = [row for row in geometry.get("objects", [])
                   if row.get("name") == ("port-mask-input" if native_mask else "port")
                   and row.get("path", "").startswith(prefix)]
        if native_mask and not markers:
            self._prove_unselected_globe_after_input(minimum_generation)
            raise SemanticGlobeSelectionMissed('no exact game-owned port input point is available')
        if len(markers) != 1:
            raise SemanticGateClosed("operation siren port marker is absent or ambiguous")
        marker = markers[0]
        if native_mask:
            identity = marker.get('game_input')
            if (ui.generation <= minimum_generation or not isinstance(identity, dict)
                    or type(identity.get('entrance_id')) is not int
                    or identity['entrance_id'] != zone_id + 1
                    or not isinstance(identity.get('mask_color'), str)
                    or re.fullmatch('[0-9A-F]{6}', identity['mask_color']) is None):
                raise SemanticGateClosed('native port input does not prove the requested entrance')
        anchor = marker.get("port_anchor")
        if (not isinstance(anchor, list) or len(anchor) != 3
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in anchor)):
            raise SemanticGateClosed("operation siren port root anchor is unavailable")
        point = marker.get("input_point")
        precise = marker.get("precise_input")
        proof = marker
        if "precise_input" in marker:
            if (not isinstance(precise, dict)
                    or precise.get("plane_hit") is not True
                    or precise.get("ui_clear") is not True
                    or not precise.get("plane_instance_id")):
                raise SemanticGateClosed("operation siren precise port projection is not actionable")
            point = precise.get("point")
            proof = precise
        if (marker.get("truncated") is not False or proof.get("plane_hit") is not True
                or proof.get("ui_clear") is not True or not proof.get("plane_instance_id")
                or not isinstance(point, list) or len(point) != 2
                or any(isinstance(v, bool) or not isinstance(v, (int, float))
                       or not math.isfinite(v) for v in point)):
            raise SemanticGateClosed("operation siren port marker is not actionable")
        x, y = map(float, point)
        if not Bounds(20, 220, 980, 620).contains(Point(x, y)):
            raise SemanticGateClosed("operation siren port marker is outside the map sight")
        if self._blocking_rules(state, "os/globe/map") or self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("operation siren port is obscured or foreground changed")
        if "precise_input" in marker:
            self._tap(x, y)
        else:
            self._tap(int(round(x)), int(round(y)))
        for _ in range(24):
            self._sleep(0.25)
            candidate = self.read_ui_state(check_foreground=False)
            if candidate.generation <= ui.generation:
                continue
            try:
                name = self._operation_siren_globe_zone_name_from_ui(candidate)
            except SemanticGateClosed:
                continue
            if name != expected_zone_name:
                raise SemanticGateClosed("operation siren port selection resolved a different zone: " + name)
            if self._foreground_component() != self.fingerprint.component:
                raise SemanticGateClosed("foreground changed after operation siren port selection")
            return ActionReceipt("os/globe/port/select", ui.generation,
                                 Point(x, y), Bounds(x, y, x, y), marker["path"])
        proof_generation = self._prove_unselected_globe_after_input(ui.generation)
        raise SemanticGlobeSelectionMissed(
            'native port input produced no pin: ' + repr({
                'zone': expected_zone_name, 'zone_id': zone_id,
                'input_generation': ui.generation, 'proof_generation': proof_generation,
                'input_point': [x, y],
                'port_path': marker['path'], 'port_anchor': anchor}),
            unselected=('os/globe/port/select', ui.generation, proof_generation))

    def click_operation_siren_globe_zone(
        self,
        expected_zone_name: str,
        point: Tuple[float, float],
    ) -> ActionReceipt:
        """Reject projected probes; selection requires a typed target."""
        raise SemanticGateClosed("operation siren projected zone probes are unsupported; use an exact typed marker")


    def operation_siren_globe_drag_proof(self, start, end):
        """Observe the native Plane IDragHandler without dispatching input."""
        from numbers import Integral
        if any(not isinstance(p, (tuple,list)) or len(p)!=2 for p in (start,end)):
            raise SemanticGateClosed('globe drag endpoint shape is invalid')
        if any(isinstance(v,bool) or not isinstance(v,Integral) or not 0<=v<limit
               for p in (start,end) for v,limit in zip(p,(1280,720))):
            raise SemanticGateClosed('globe drag endpoints are invalid')
        start=tuple(int(v) for v in start);end=tuple(int(v) for v in end)
        self._require_operation_siren_globe_visible()
        # The identity read just proved the foreground. These publications
        # form one read-only group; prove its foreground again before returning
        # rather than issuing dumpsys for every adjacent UI poll.
        before=self.read_ui_state(check_foreground=False)
        ack=self._request('GET /v1/globe-map-drag %d %d %d %d\n' % (*start,*end))
        if ack.get('status')!='ok' or ack.get('scope')!='read-only-globe-map-drag':
            raise SemanticGateClosed('globe native drag proof is unavailable')
        for _ in range(20):
            self._sleep(.1)
            ui=self.read_ui_state(check_foreground=False);proof=ui.snapshot.get('operation_siren_globe_drag',{})
            if ui.generation<=before.generation or proof.get('endpoints')!=list((*start,*end)):
                continue
            root='WorldMap3D/entity/Plane'
            if (proof.get('status')!=1 or proof.get('handler_path')!=root
                    or isinstance(proof.get('handler_instance_id'),bool)
                    or not isinstance(proof.get('handler_instance_id'),int)
                    or proof['handler_instance_id']==0):
                raise SemanticGateClosed('globe enabled drag handler is unavailable')
            samples=proof.get('samples')
            if not isinstance(samples,list) or len(samples)!=33:
                raise SemanticGateClosed('globe drag proof is incomplete')
            for i,row in enumerate(samples):
                expected=(start[0]+(end[0]-start[0])*i/32,start[1]+(end[1]-start[1])*i/32)
                if (not isinstance(row,dict) or not isinstance(row.get('owned'),bool)
                        or not isinstance(row.get('top_path'),str)
                        or any(isinstance(row.get(k),bool) or not isinstance(row.get(k),(int,float))
                            or not math.isfinite(row[k]) or abs(row[k]-value)>.002
                            for k,value in zip(('x','y'),expected))
                        or (row['owned'] and not (row['top_path']==root or row['top_path'].startswith(root+'/')))):
                    raise SemanticGateClosed('globe drag proof is malformed')
            if self._foreground_component() != self.fingerprint.component:
                raise SemanticGateClosed('game activity changed during globe drag proof')
            return ui.generation,proof
        raise SemanticGateClosed('fresh globe drag proof did not arrive')

    def operation_siren_globe_drag_owned(self, start, end):
        proof = self._settled_globe_drag_proof(start, end)
        return all(row['owned'] for row in proof['samples'])

    def operation_siren_globe_drag_candidate(self, start, end, *, box):
        """Propose at most one translation, preserving ALAS' complete vector.

        A rejected edge is only a placement hint. The translated integer path
        needs a new complete native proof; final dispatch proves it yet again.
        """
        proof = self._settled_globe_drag_proof(start, end)
        rows = proof['samples']
        if all(row['owned'] for row in rows):
            return tuple(start), tuple(end)
        owned = [i for i, row in enumerate(rows) if row['owned']]
        if not owned or owned != list(range(owned[0], owned[-1] + 1)):
            return None
        if owned[0] == 0:
            edge, anchor = rows[owned[-1]], end
        elif owned[-1] == len(rows) - 1:
            edge, anchor = rows[owned[0]], start
        else:
            return None
        offset = tuple(round(edge[key]) - value for key, value in zip(('x', 'y'), anchor))
        proposed_start = tuple(int(a + d) for a, d in zip(start, offset))
        proposed_end = tuple(int(a + d) for a, d in zip(end, offset))
        left, top, right, bottom = box
        if any(not (left <= x <= right and top <= y <= bottom)
               for x, y in (proposed_start, proposed_end)):
            return None
        fresh = self._settled_globe_drag_proof(proposed_start, proposed_end)
        if all(row['owned'] for row in fresh['samples']):
            return proposed_start, proposed_end
        return None

    def _settled_globe_drag_proof(self, start, end):
        # A loading overlay can appear between ALAS sampling and the final
        # handler proof. Reuse the existing loading-only wait before input.
        for attempt in range(30):
            blocked=self._blocking_rules(self.read_state(),'os/globe/map')
            if blocked:
                if any(v.blocker_id!='loading' for v in blocked):
                    raise SemanticGateClosed('globe is obscured during drag proof')
                if attempt==29:break
                self._sleep(.1);continue
            try:
                _,proof=self.operation_siren_globe_drag_proof(start,end)
            except SemanticGateClosed:
                blocked=self._blocking_rules(self.read_state(),'os/globe/map')
                if not blocked or any(v.blocker_id!='loading' for v in blocked):raise
                if attempt==29:break
                self._sleep(.1);continue
            blocked=self._blocking_rules(self.read_state(),'os/globe/map')
            if not blocked:
                if all(row['owned'] for row in proof['samples']):
                    return proof
                loading_path = 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)'
                if all(row['owned'] or row['top_path'] == loading_path
                       or row['top_path'].endswith('/' + loading_path)
                       for row in proof['samples']):
                    # The proof can contain Loading from a preceding frame
                    # even after the adjacent blocker read says it is gone.
                    # Re-prove the same path; never use that covered proof.
                    if attempt == 29:
                        break
                    self._sleep(.1)
                    continue
                return proof
            if any(v.blocker_id!='loading' for v in blocked):
                raise SemanticGateClosed('globe became obscured during drag proof')
            if attempt==29:break
            self._sleep(.1)
        raise SemanticGateClosed('globe loading did not settle during drag proof')

    def operation_siren_globe_swipe(
        self,
        start: Tuple[int, int],
        end: Tuple[int, int],
        duration_ms: int,
    ) -> OperationSirenGlobeSwipeReceipt:
        """Dispatch one bounded globe-camera gesture and prove the globe survived."""

        if self._swipe is None:
            raise SemanticGateClosed("operation siren globe swipe backend is absent")
        for attempt in range(30):
            state = self.read_state()
            blockers = self._blocking_rules(state, 'os/globe/map')
            if blockers:
                if attempt == 29 or any(rule.blocker_id != 'loading' for rule in blockers):
                    raise SemanticGateClosed('operation siren globe is obscured before swipe: '
                                             + ','.join(rule.blocker_id for rule in blockers))
                self._sleep(0.1)
                continue
            back = self._unique(state, "os/globe/map")
            if not (back.active_in_hierarchy and back.active_and_enabled and back.bounds is not None):
                raise SemanticGateClosed("operation siren globe identity is absent")
            if self._foreground_component() != self.fingerprint.component:
                raise SemanticGateClosed("foreground changed before operation siren globe swipe")
            if not self.operation_siren_globe_drag_owned(start,end):
                raise SemanticGateClosed('globe camera path is outside the owned plane')
            if self._foreground_component() != self.fingerprint.component:
                raise SemanticGateClosed('globe changed after camera drag proof')
            blockers = self._blocking_rules(self.read_state(), 'os/globe/map')
            if not blockers:
                break
            if attempt == 29 or any(rule.blocker_id != 'loading' for rule in blockers):
                raise SemanticGateClosed('globe changed after camera drag proof')
            # The same bounded loading wait also covers a layer mounting
            # during proof. No input occurred; re-prove the entire path after
            # it clears rather than using the earlier proof through a loader.
            self._sleep(0.1)
        pre_generation = self._last_generation or 0
        # Retain ALAS' exact path while giving Unity the same input-frame
        # exposure as the reviewed unpin gesture on this headless runtime.
        duration_ms = max(duration_ms, 2000)
        self._swipe(start[0], start[1], end[0], end[1], duration_ms)
        post_generation = None
        for _ in range(12):
            self._sleep(0.25)
            try:
                candidate = self.read_state()
                candidate_back = self._unique(candidate, "os/globe/map")
            except (SemanticGateClosed, SemanticTargetMissing):
                continue
            if (
                candidate.generation > pre_generation
                and candidate_back.active_in_hierarchy
                and candidate_back.active_and_enabled
                and candidate_back.bounds is not None
            ):
                post_generation = candidate.generation
                break
        if post_generation is None:
            raise SemanticGateClosed(
                "operation siren globe swipe post-state was not proven"
            )
        return OperationSirenGlobeSwipeReceipt(
            semantic_id="os/globe/swipe",
            pre_generation=pre_generation,
            post_generation=post_generation,
            start=start,
            end=end,
            duration_ms=duration_ms,
        )

    def click_operation_siren_globe_zone_enter(self, expected_zone_name=None, *, expected_pin=None) -> ActionReceipt:
        """Enter the exact currently pinned Operation Siren zone."""

        pinned = self.operation_siren_globe_state()
        profile = search_profile(self)
        if profile and (pinned.zone_type == "档案海域" or profile.pending_file_pin):
            raise SemanticGateClosed("exploration cannot enter an unresolved file overlay")
        if self.fingerprint.package == 'com.bilibili.azurlane':
            from ..adapter.task_lifecycle import current_semantic_task
            if (current_semantic_task() == 'opsi_stronghold'
                    and (not getattr(pinned, 'zone_type', None) or pinned.zone_type == '档案海域')):
                raise SemanticGateClosed("stronghold search cannot enter an unresolved file overlay")
        if (self.fingerprint.package == "com.YoStarEN.AzurLane" and pinned.zone_type == "未知海域"
                and expected_zone_name != "核心区前哨站"):
            raise SemanticGateClosed("EN Arbiter entrance requires the named forward base")
        if (self.fingerprint.package == "com.YoStarEN.AzurLane" and pinned.zone_type in EN_SPECIAL_ZONES
                and (not expected_zone_name or expected_pin is None)):
            raise SemanticGateClosed("EN special zone entrance requires the selected zone, type and hazard")
        if (self.fingerprint.package == "com.YoStarEN.AzurLane" and pinned.zone_type in EN_SPECIAL_ZONES
                and self._globe_zone_lock_visible(self.read_ui_state())):
            raise SemanticGateClosed("EN special zone is locked")
        if expected_zone_name is not None and pinned.zone_name != expected_zone_name:
            raise SemanticGateClosed('operation siren pinned zone changed before entrance')
        if expected_pin is not None and (pinned.zone_type, pinned.danger_level) != expected_pin:
            raise SemanticGateClosed('operation siren pinned type or hazard changed before entrance')
        state = self.read_state()
        targets = tuple(
            semantic_id
            for semantic_id in (
                "os/globe/zone-enter",
                "os/globe/zone-return",
                "os/globe/zone-back",
            )
            if len(self._matches(state, semantic_id)) == 1
        )
        if len(targets) != 1:
            raise SemanticGateClosed(
                "operation siren globe zone entrance is absent or ambiguous"
            )
        semantic_id = targets[0]
        target = self._unique(state, semantic_id)
        if not (
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.raycast_top is None
            and target.bounds is not None
        ):
            raise SemanticGateClosed(
                "operation siren globe zone entrance is not actionable"
            )
        point = Point(
            (target.bounds.left + target.bounds.right) / 2.0,
            (target.bounds.top + target.bounds.bottom) / 2.0,
        )
        blockers = self._blocking_rules(state, semantic_id)
        if blockers:
            raise SemanticInputBlocked(semantic_id, state.generation, tuple(rule.blocker_id for rule in blockers))
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before globe zone entrance')
        if not (0 <= point.x < self.fingerprint.width and 0 <= point.y < self.fingerprint.height):
            raise SemanticGateClosed('globe zone entrance is outside the screen')
        self._tap(int(round(point.x)), int(round(point.y)))
        return ActionReceipt(
            semantic_id=semantic_id,
            generation=state.generation,
            point=point,
            bounds=target.bounds,
            path=target.path,
        )

    def operation_siren_globe_zone_locked(self) -> bool:
        self.operation_siren_globe_state()
        return self._globe_zone_lock_visible(self.read_ui_state())

    def _globe_zone_lock_visible(self, ui):
        if ui.skipped_count or ui.snapshot.get("text_truncated") is not False:
            raise SemanticGateClosed('operation siren zone lock observation is incomplete')
        values = [v for v in ui.texts if v.active_in_hierarchy and v.active_and_enabled
                  and v.path.endswith('SVFloatPanel(Clone)/point/line/bg/lock/Text')]
        if not values:
            return False
        lock = 'Secure Nearby Zones' if self.fingerprint.package == 'com.YoStarEN.AzurLane' else '周边海域未压制'
        if len(values) != 1 or values[0].truncated or values[0].text != lock:
            raise SemanticGateClosed('operation siren zone lock reason is unsupported')
        return True

    def click_operation_siren_globe_zone_switch(self) -> ActionReceipt:
        """Open the exact zone-type selector on the currently pinned zone."""

        pinned = self.operation_siren_globe_state()
        state = self.read_state()
        target = self._unique(state, "os/globe/zone-switch")
        profile = search_profile(self)
        if profile and profile.pending_file_pin:
            if profile.active_command == 'opsi_stronghold':
                from .opsi_file_selector import verify_search_pin
                verify_search_pin(profile, profile.pending_file_pin)
                verify_local_inputs(profile, 1)
            if (pinned.zone_type != "档案海域" or target.raycast_top is False
                    or state.generation <= profile.pending_file_pin[1]
                    or self._blocking_rules(state, "os/globe/zone-switch")):
                raise SemanticGateClosed("EN file overlay switch is covered or changed")
        if not (
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.point is not None
            and target.bounds is not None
            and target.bounds.contains(target.point)
        ):
            raise SemanticGateClosed(
                "operation siren globe zone switch is not actionable"
            )
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("game activity changed before zone switch input")
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="os/globe/zone-switch",
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def en_file_selector_ready(self, ui):
        """The zone selector mask can mount before its children."""
        return self._en_zone_selector_ready(ui, file_title(self))

    def _en_zone_selector_ready(self, ui, selected):
        root = 'SVFloatPanel(Clone)/select_mask/marking/'
        labels = [t for t in ui.texts if t.active_in_hierarchy
                  and root + 'toggles/' in t.path and t.path.endswith('/Text')]
        toggles = [t for t in ui.toggles if t.active_in_hierarchy and root + 'toggles/' in t.path]
        if len(labels) < 2 or len(labels) != len(toggles):
            return False
        header = [t for t in ui.texts if t.active_in_hierarchy and t.path.endswith(root + 'Text')]
        if (len(header) != 1 or header[0].truncated or not header[0].active_and_enabled
                or not header[0].bounds or header[0].text != selected
                or sum(t.checked for t in toggles) != 1):
            raise SemanticGateClosed('EN file selector owner is ambiguous')
        for label in labels:
            matches = [t for t in toggles if t.path == label.path.removesuffix('/Text')
                       and t.bounds == label.bounds and t.point and t.bounds and t.bounds.contains(t.point)]
            if (label.truncated or not label.active_and_enabled or len(matches) != 1
                    or not matches[0].active_and_enabled or not matches[0].interactable
                    or matches[0].checked != (label.text == selected)
                    or matches[0].raycast_top is False):
                raise SemanticGateClosed('EN file selector control changed')
        return True

    def operation_siren_globe_zone_types(self) -> Tuple[str, ...]:
        """Return the exact ALAS zone types offered by the open selector."""

        state = self.read_state()
        mask = self._unique(state, "os/globe/zone-type-mask")
        if not (
            mask.active_in_hierarchy
            and mask.active_and_enabled
            and mask.interactable
            and mask.bounds is not None
        ):
            raise SemanticGateClosed("operation siren zone-type selector is absent")
        ui_state = self.read_ui_state()
        root = "SVFloatPanel(Clone)/select_mask/marking/toggles/"
        display_to_type = {
            "普通海域": "DANGEROUS",
            "危险海域": "DANGEROUS",
            "安全海域": "SAFE",
            "隐秘海域": "OBSCURE",
            "深渊海域": "ABYSSAL",
            "塞壬要塞": "STRONGHOLD",
            "档案海域": "ARCHIVE",
            "未知海域": "UNKNOWN",
        }
        labels = tuple(
            text
            for text in ui_state.texts
            if root in text.path
            and text.path.endswith("/Text")
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
        )
        names = tuple(self._globe_zone_label(t.text.strip()) for t in labels)
        if not names or any(name not in display_to_type for name in names):
            raise SemanticReadUnavailable("operation siren zone-type label is unknown")
        normalized = tuple(display_to_type[name] for name in names)
        if len(set(normalized)) != len(normalized):
            raise SemanticGateClosed("operation siren zone-type selector is ambiguous")
        return normalized

    def click_operation_siren_globe_zone_type(
        self, expected_type: str, *, expected_options=None, minimum_generation=None
    ) -> ActionReceipt:
        """Select one exact typed alternative from the open zone selector."""

        profile = search_profile(self)
        pending = profile.pending_file_pin if profile else None
        if expected_options is not None and (not pending or profile.active_command != 'opsi_stronghold'):
            raise SemanticGateClosed("EN file selector has no pending search")
        if pending and expected_type not in ("SAFE", "DANGEROUS"):
            raise SemanticGateClosed("EN file overlay requires an ordinary zone")
        if (pending and getattr(profile, 'active_command', None) == 'opsi_stronghold'
                and (expected_options is None or minimum_generation is None)):
            raise SemanticGateClosed('EN file selector needs the current fully observed stronghold search menu')
        if expected_type not in {
            "DANGEROUS", "SAFE", "OBSCURE", "ABYSSAL", "STRONGHOLD", "ARCHIVE"
        }:
            raise SemanticGateClosed("operation siren zone type is malformed")
        options = self.operation_siren_globe_zone_types()
        if expected_type not in options:
            raise SemanticGateClosed("operation siren zone type is unavailable")
        special_zone = None
        search_menu = None
        if pending:
            # The selector can animate while foreground checks run. Bind the
            # mask, label, toggle and blockers to one fresh EN projection.
            reader, state, ui_state = profile.bridge.frame()
            if minimum_generation is not None:
                for _ in range(5):
                    if state.generation != ui_state.generation or ui_state.generation > minimum_generation:
                        break
                    self._sleep(.1)
                    reader, state, ui_state = profile.bridge.frame()
            if expected_options is not None:
                from .opsi_file_selector import settle_search_menu
                search_menu, reader, state, ui_state = settle_search_menu(
                    self, profile, pending, expected_options, minimum_generation, reader, state, ui_state)
            if (ui_state.generation <= pending[1] or state.generation != ui_state.generation
                    or expected_type not in reader.operation_siren_globe_zone_types()
                    or reader._blocking_rules(state, "os/globe/zone-switch")):
                raise SemanticGateClosed("EN file selector is blocked or stale")
        elif (self.fingerprint.package == "com.YoStarEN.AzurLane"
              and set(options).intersection(("STRONGHOLD", "OBSCURE", "ABYSSAL"))):
            owner = self._en_globe_profile()
            if not owner:
                raise SemanticGateClosed("EN zone selector has no current task")
            reader, state, ui_state = owner.bridge.frame()
            if (state.generation != ui_state.generation
                    or state.snapshot.get("pid") != owner.verified_pid
                    or state.snapshot.get("package") != self.fingerprint.package
                    or reader._blocking_rules(state, "os/globe/zone-switch")
                    or set(reader.operation_siren_globe_zone_types()) != set(options)):
                raise SemanticGateClosed("EN special zone selector changed")
            selected = reader.operation_siren_globe_state(selector=True)
            special_zone = selected.zone_name
            if selected.zone_type == '档案海域':
                raise SemanticGateClosed("EN special zone selector is incomplete")
        else:
            ui_state = self.read_ui_state()
        type_to_labels = {
            "DANGEROUS": {"普通海域", "危险海域"},
            "SAFE": {"安全海域"},
            "OBSCURE": {"隐秘海域"},
            "ABYSSAL": {"深渊海域"},
            "STRONGHOLD": {"塞壬要塞"},
            "ARCHIVE": {"档案海域"},
        }
        root = "SVFloatPanel(Clone)/select_mask/marking/toggles/"
        targets = tuple(
            text
            for text in ui_state.texts
            if root in text.path
            and text.path.endswith("/Text")
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
            and self._globe_zone_label(text.text.strip()) in type_to_labels[expected_type]
        )
        if len(targets) != 1:
            raise SemanticGateClosed("operation siren zone-type target is ambiguous")
        target = targets[0]
        assert target.bounds is not None
        point = Point(
            (target.bounds.left + target.bounds.right) / 2.0,
            (target.bounds.top + target.bounds.bottom) / 2.0,
        )
        if pending or special_zone:
            controls = [toggle for toggle in ui_state.toggles
                        if toggle.path == target.path.removesuffix("/Text")
                        and toggle.active_in_hierarchy and toggle.active_and_enabled
                        and toggle.bounds and toggle.bounds.contains(point)]
            if (len(controls) != 1 or not controls[0].interactable or controls[0].checked
                    or controls[0].raycast_top is False):
                raise SemanticGateClosed("EN zone selector lacks an available matching toggle")
            if expected_options is not None or special_zone:
                point = controls[0].point
                if (not point or not target.bounds.contains(point)
                        or not 0 <= round(point.x) < self.fingerprint.width
                        or not 0 <= round(point.y) < self.fingerprint.height):
                    raise SemanticGateClosed('EN zone selector has no exact control point')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("game activity changed before zone-type input")
        self._tap(int(round(point.x)), int(round(point.y)))
        if search_menu is not None:
            receipt = ActionReceipt('os/globe/zone-type/' + expected_type.lower(),
                                    ui_state.generation, point, target.bounds, target.path)
            return search_menu.settle(self, receipt, type_to_labels[expected_type])
        for _ in range(12):
            self._sleep(0.25)
            after_reader = self
            if special_zone:
                after_reader, state, current = owner.bridge.frame()
                if (state.generation != current.generation or state.snapshot.get('pid') != owner.verified_pid
                        or state.snapshot.get('package') != self.fingerprint.package):
                    raise SemanticGateClosed("EN zone selector observation changed")
                if (state.generation <= ui_state.generation
                        or after_reader.observation_target_present("os/globe/zone-type-mask")
                        or after_reader._blocking_rules(state, "os/globe/zone-switch")):
                    continue
            try:
                after = after_reader.operation_siren_globe_state()
            except SemanticGateClosed:
                continue
            if after.zone_type in type_to_labels[expected_type]:
                if special_zone and after.zone_name != special_zone:
                    raise SemanticGateClosed("EN selected zone identity did not match")
                if pending:
                    if after.zone_name != pending[0] or self.read_state().generation <= ui_state.generation:
                        raise SemanticGateClosed("EN file selector resolved another zone")
                    profile.pending_file_pin = None
                break
        else:
            raise SemanticGateClosed(
                "operation siren zone-type selection was not proven"
            )
        return ActionReceipt(
            semantic_id="os/globe/zone-type/" + expected_type.lower(),
            generation=ui_state.generation,
            point=point,
            bounds=target.bounds,
            path=target.path,
        )
