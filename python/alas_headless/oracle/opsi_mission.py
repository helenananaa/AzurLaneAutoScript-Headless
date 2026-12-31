"""Opsi mission for the typed ALAS boundary."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple
from .contracts import ActionReceipt, ButtonState, OracleState, Point, UiState
from .errors import SemanticGateClosed
from .opsi_mission_view import MissionRowReceipt, mission_row, reveal_mission_row


# world_chapter_random distinguishes the real rooms from the practice map
# (43020). Award pages share the same controls across all three rotations.
_ARBITERS = (
    ("天帕岚斯·XIV", "Temperance XIV"),
    ("司特莲库斯·VIII", "Strength VIII"),
    ("赫米忒·IX", "The Hermit IX"),
)
_ARBITER_ROOMS = {
    package: {
        prefix + names[index]: (difficulty, first + offset)
        for prefix, difficulty, first in ((normal, "normal", 43000), (hard, "hard", 43010))
        for offset, names in enumerate(_ARBITERS)
    }
    for package, index, normal, hard in (
        ("com.bilibili.azurlane", 0, "普通难度：仲裁者·", "困难难度：仲裁者·"),
        ("com.YoStarEN.AzurLane", 1, "Normal - Arbiter: ", "Hard - Arbiter: "),
    )
}


@dataclass(frozen=True)
class MissionAcceptAllReceipt(ActionReceipt):
    """Retain the submitted list, including repeated titles, across frames."""

    titles: Tuple[str, ...] = ()


@dataclass(frozen=True)
class SurveyInventory:
    pid: int
    generation: int
    tickets: int
    loggers: int


@dataclass(frozen=True)
class ArbiterAward:
    """A phase drop, including drops from unsuccessful challenges."""

    pid: int
    map_id: int
    fleet: int
    names: Tuple[str, ...]
    counts: Tuple[str, ...]


class OpsiMissionOracle:
    """Opsi mission operations sharing the oracle frame and input boundary."""

    def operation_siren_month_boss_room_difficulty(self) -> str:
        """Return the exact difficulty encoded in a retained Arbiter room."""

        if not self.operation_siren_local_map_visible():
            raise SemanticGateClosed("operation siren local-map identity is absent")
        return self._arbiter_room(self.read_ui_state())[0]

    def _arbiter_room(self, ui):
        titles = [t for t in ui.texts if t.active_in_hierarchy
                  and t.path.endswith("top/adapt/top_stage/title/name")]
        if (len(titles) != 1 or titles[0].truncated or not titles[0].active_and_enabled or not titles[0].bounds
                or ui.skipped_count or ui.snapshot.get("text_truncated") is not False):
            raise SemanticGateClosed("operation siren month boss room title is absent or ambiguous")
        title = titles[0].text.strip()
        room = _ARBITER_ROOMS.get(self.fingerprint.package, {}).get(title)
        if room is not None:
            return room
        # Older CN clients can abbreviate the name. Preserve the existing
        # difficulty reader, but never authorize a settlement by prefix.
        if self.fingerprint.package == "com.bilibili.azurlane" and re.fullmatch(r"(?:普通|困难)难度[：:].+", title):
            return ("normal" if title.startswith("普通难度") else "hard"), None
        raise SemanticGateClosed("operation siren month boss room title is unsupported")

    def _arbiter_overlay(self, owner):
        state = self.read_state()
        ui = self.read_ui_state()
        blockers = {b.blocker_id for b in self._blocking_rules(state, "ui/absence-probe")}
        if (state.generation != ui.generation
                or ui.skipped_count or ui.image_truncated or ui.snapshot["text_truncated"]
                or not self.operation_siren_local_map_visible()
                or blockers != {"operation-siren-map", owner}):
            raise SemanticGateClosed("Arbiter overlay is incomplete or covered")
        _, room_id = self._arbiter_room(ui)
        model = self._operation_siren_selected_fleet_model(ui)
        if not model or room_id is None or model["map_id"] != room_id:
            raise SemanticGateClosed("unreviewed Arbiter settlement room")
        return state, ui, model

    def operation_siren_arbiter_award(self) -> ArbiterAward:
        """Distinguish consecutive pages sharing the same AwardInfo close button."""
        state, ui, model = self._arbiter_overlay("award-info")
        if (not self.event_story_surface_absent() or not self.award_info_page_visible()
                or not self.enabled("reward/award-info/close") or self.enabled("reward/award-info1/close")):
            raise SemanticGateClosed("Arbiter reward has no unique close button")
        root = "OverlayCamera/Overlay/UIMain/AwardInfoUI(Clone)/items/items_scroll/content/item_tpl(Clone)/bg/"

        def values(path):
            rows = [t for t in ui.texts if t.path == root + path and t.active_in_hierarchy]
            if any(t.truncated or not t.active_and_enabled or t.bounds is None or not t.text.strip() for t in rows):
                raise SemanticGateClosed("Arbiter reward rows are incomplete")
            return tuple(sorted(t.text.strip() for t in rows))

        names, counts = values("name_mask/name"), values("icon_bg/count")
        crate = (r"Arbiter Battle Reward Crate \([SML]\)" if self.fingerprint.package == "com.YoStarEN.AzurLane"
                 else r"仲裁机关战利品回收箱（[小中大]）")
        if (not names or len(names) != len(counts) or any(not re.fullmatch(r"[1-9][0-9]*", n) for n in counts)
                or not any(re.fullmatch(crate, name) for name in names)):
            raise SemanticGateClosed("Arbiter reward list is not identified")
        return ArbiterAward(state.snapshot["pid"], model["map_id"], model["fleet_index"], names, counts)

    def operation_siren_arbiter_clear_confirmation(self):
        """Recognize the single CN hard-clear choice before the final reward."""
        if (self.fingerprint.package != "com.bilibili.azurlane" or not self.event_story_dialogue_visible()
                or self.operation_siren_month_boss_room_difficulty() != "hard"):
            return False
        state, ui, _ = self._arbiter_overlay("event-story")
        root = "OverlayCamera/Overlay/UIOverlay/NewStoryUI(Clone)/front/dialogue/1/"
        option = root + "options_panel/options_c/option_tpl"
        content = ("成功击败了本月困难难度仲裁者量产型机体。回到作战港口后再次进入，"
                   "可以重复挑战困难难度仲裁机关模拟战，但无法获取任何奖励。")
        options, _ = self._event_story_options(state)
        rows = [t for t in ui.texts if t.active_in_hierarchy and "/NewStoryUI(Clone)/" in t.path]
        if (len(options) != 1 or options[0].path != option or len(rows) != 2
                or any(t.truncated or not t.active_and_enabled or t.bounds is None for t in rows)
                or {t.path: t.text for t in rows} != {root + "content": content, option + "/content/Text": "确认"}):
            raise SemanticGateClosed("unreviewed hard Arbiter confirmation")
        return True

    def click_operation_siren_mission_overview(self) -> ActionReceipt:
        """Open the daily-mission overview from the proven world-map footer."""

        # The overview is a globe-level action and remains available while no
        # zone detail panel is pinned.  Require the exact globe surface and
        # entrance target, but do not fabricate a selected-zone prerequisite.
        if not self.operation_siren_globe_visible():
            raise SemanticGateClosed("operation siren globe is not visible")
        state = self.read_state()
        target = self._unique(state, "os/globe/mission-overview")
        if not (
            target.active_in_hierarchy
            and target.active_and_enabled
            and target.interactable
            and target.raycast_top is None
            and target.bounds is not None
            and 0 <= target.bounds.left < target.bounds.right <= self.fingerprint.width
            and 0 <= target.bounds.top < target.bounds.bottom <= self.fingerprint.height
            and not self._blocking_rules(state, "os/globe/mission-overview")
        ):
            raise SemanticGateClosed(
                "operation siren mission-overview entrance is not actionable"
            )
        point = Point(
            (target.bounds.left + target.bounds.right) / 2.0,
            (target.bounds.top + target.bounds.bottom) / 2.0,
        )
        self._tap(int(round(point.x)), int(round(point.y)))
        return ActionReceipt(
            semantic_id="os/globe/mission-overview",
            generation=state.generation,
            point=point,
            bounds=target.bounds,
            path=target.path,
        )

    def _operation_siren_mission_overview_state(
        self,
    ) -> Tuple[
        OracleState, ButtonState, Tuple[ButtonState, ...], Tuple[ButtonState, ...], UiState
    ]:
        """Read the pinned WorldDailyTaskUI without inferring from pixels."""

        state = self.read_state()
        back = self._unique(state, "os/mission-overview/back")
        if (
            not back.active_in_hierarchy
            or not back.active_and_enabled
            or not back.interactable
            or back.raycast_top is not None
            or back.point is None
            or back.bounds is None
            or not back.bounds.contains(back.point)
            or self._blocking_rules(state, "os/mission-overview/back")
        ):
            raise SemanticGateClosed(
                "operation siren mission overview is not actionable"
            )

        ui_state = self.read_ui_state()
        if (
            ui_state.generation < state.generation
            or ui_state.generation > state.generation + 2
            or ui_state.image_truncated
            or ui_state.method_mask & 0x8 == 0
        ):
            raise SemanticGateClosed(
                "operation siren mission overview snapshots are incomplete"
            )
        titles = tuple(
            image
            for image in ui_state.images
            if image.path.endswith("Overlay/UIMain/blur_panel/adapt/top/title/title")
            and image.name == "title"
            and image.sprite == "task_daily_task"
            and image.active_in_hierarchy
            and image.active_and_enabled
            and not image.truncated
            and image.bounds is not None
        )
        if len(titles) != 1:
            raise SemanticGateClosed(
                "operation siren mission overview title is absent or ambiguous"
            )

        row_pattern = re.compile(
            r"(?:^|/)Overlay/UIMain/blur_panel/adapt/tasks/frame/viewport/"
            r"content/task_tpl(?:\(Clone\))?/button/(active|inactive)$"
        )
        active_rows = []
        inactive_rows = []
        for candidate in state.buttons:
            match = row_pattern.search(candidate.path)
            if match is None or candidate.name != match.group(1):
                continue
            if not candidate.active_in_hierarchy or not candidate.active_and_enabled:
                continue
            (active_rows if match.group(1) == "active" else inactive_rows).append(
                candidate
            )
        return state, back, tuple(active_rows), tuple(inactive_rows), ui_state

    def operation_siren_mission_overview_visible(self) -> bool:
        try:
            self._operation_siren_mission_overview_state()
        except SemanticGateClosed:
            return False
        return True

    def _operation_siren_overview_accept_all(self, overview):
        """The CN overview can offer one title action above inactive rows."""
        state, _, active_rows, inactive_rows, ui = overview
        if self.fingerprint.package != "com.bilibili.azurlane" or active_rows or not inactive_rows:
            return None
        root = "OverlayCamera/Overlay/UIMain/blur_panel/adapt/"
        path = root + "top/title/btn_accept_all"
        buttons = [b for b in state.buttons if b.active_in_hierarchy and b.active_and_enabled]
        images = [i for i in ui.images if i.active_in_hierarchy and i.active_and_enabled]
        targets = [b for b in buttons if b.path == path]
        graphics = [i for i in images if i.path == path]
        if not targets and not graphics:
            return None
        if (len(targets) != 1 or len(graphics) != 1 or state.generation != ui.generation
                or ui.snapshot.get("text_truncated") is not False
                or self._blocking_rules(state, "os/mission-overview/accept-all")):
            raise SemanticGateClosed("mission overview accept-all owner is incomplete")
        target, graphic = targets[0], graphics[0]
        bounds = target.bounds
        if (target.name != "btn_accept_all" or not target.interactable or target.raycast_top is False
                or bounds is None or target.point is None or not bounds.contains(target.point)
                or not 0 <= bounds.left < bounds.right <= self.fingerprint.width
                or not 0 <= bounds.top < bounds.bottom <= self.fingerprint.height
                or graphic.truncated or graphic.sprite != "btn_accept_all"
                or graphic.bounds != bounds or not graphic.raycast_target or graphic.raycast_top is False
                or graphic.color[3] != 1.0):
            raise SemanticGateClosed("mission overview accept-all control is not actionable")
        titles = self._overview_inactive_titles(overview)
        # This title control has a corner pivot. Derive the exact center from
        # the matching Button and Image bounds, as for the globe entrance.
        point = Point(round((bounds.left + bounds.right) / 2), round((bounds.top + bounds.bottom) / 2))
        if (not bounds.contains(point) or any(
                b is not target and b.interactable and b.bounds and b.bounds.contains(point) for b in buttons)
                or any(i is not graphic and i.raycast_target and i.path.startswith("OverlayCamera/")
                       and i.bounds and i.bounds.contains(point) for i in images)):
            raise SemanticGateClosed("mission overview accept-all center is covered")
        return target, point, titles

    @staticmethod
    def _overview_inactive_titles(overview) -> Tuple[str, ...]:
        _, _, _, inactive_rows, ui = overview
        root = "OverlayCamera/Overlay/UIMain/blur_panel/adapt/"
        rows = root + "tasks/frame/viewport/content/"
        names = [t for t in ui.texts if t.active_in_hierarchy and t.active_and_enabled
                 and t.path.startswith(rows) and t.path.endswith("/name/Text")]
        row_icons = [i for i in ui.images if i.active_in_hierarchy and i.active_and_enabled
                     and i.path.startswith(rows) and i.path.endswith("/button/inactive")]
        expected = Counter(b.path for b in inactive_rows)
        if (Counter(i.path for i in row_icons) != expected
                or any(i.truncated or i.sprite != "btn_inactive_2" for i in row_icons)
                or any(t.truncated or t.bounds is None or not t.text.strip() for t in names)
                or Counter(t.path.removesuffix("/name/Text") + "/button/inactive" for t in names) != expected
                or any(t.path == root + "tasks/frame/empty/Text" and t.active_in_hierarchy
                       and t.active_and_enabled for t in ui.texts)):
            raise SemanticGateClosed("mission overview accept-all rows are not proven")
        return tuple(t.text.strip() for t in names)

    def operation_siren_mission_overview_accept_all_available(self) -> bool:
        return self._operation_siren_overview_accept_all(self._operation_siren_mission_overview_state()) is not None

    def click_operation_siren_mission_overview_accept_all(self) -> MissionAcceptAllReceipt:
        overview = self._operation_siren_mission_overview_state()
        ready = self._operation_siren_overview_accept_all(overview)
        if ready is None or self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("mission overview accept-all is unavailable")
        target, point, titles = ready
        self._tap(point.x, point.y)
        return MissionAcceptAllReceipt(
            semantic_id="os/mission-overview/accept-all", generation=overview[0].generation,
            point=point, bounds=target.bounds, path=target.path, titles=titles,
        )

    def operation_siren_overview_removed_titles(
        self, receipt: MissionAcceptAllReceipt,
    ) -> Optional[Tuple[int, Tuple[str, ...]]]:
        """Return None only for a newer, identical offer still awaiting publication."""
        overview = self._operation_siren_mission_overview_state()
        state, _, active, inactive, ui = overview
        path = "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/title/btn_accept_all"
        if (self.fingerprint.package != "com.bilibili.azurlane" or receipt.path != path
                or receipt.semantic_id != "os/mission-overview/accept-all"
                or state.generation <= receipt.generation or state.generation != ui.generation
                or ui.snapshot.get("text_truncated") is not False or active):
            raise SemanticGateClosed("mission overview acceptance is unconfirmed")
        before = Counter(receipt.titles)
        if any(item.path == path and item.active_in_hierarchy and item.active_and_enabled
               for item in (*state.buttons, *ui.images)):
            offer = self._operation_siren_overview_accept_all(overview)
            if (offer is not None and offer[0].bounds == receipt.bounds and offer[1] == receipt.point
                    and Counter(offer[2]) == before):
                return None
            raise SemanticGateClosed("mission overview offer changed during acceptance")
        if not self._overview_has_no_available_rows(overview):
            raise SemanticGateClosed("mission overview acceptance is unconfirmed")
        after = Counter(self._overview_inactive_titles(overview)) if inactive else Counter()
        removed = before - after
        if not removed or after - before:
            raise SemanticGateClosed("mission overview titles did not form a smaller subset")
        return state.generation, tuple(removed.elements())

    def operation_siren_mission_overview_empty(self) -> bool:
        """Check whether any acceptance action remains on the current overview."""
        return self.operation_siren_mission_overview_status()[0]

    def operation_siren_mission_overview_status(self) -> Tuple[bool, int]:
        """Distinguish a full CN mission list from an explicitly empty overview."""
        overview = self._operation_siren_mission_overview_state()
        state, _, _, inactive, ui = overview
        done = self._overview_has_no_available_rows(overview)
        if done and inactive and self.fingerprint.package == "com.bilibili.azurlane":
            if state.generation != ui.generation or ui.snapshot.get("text_truncated") is not False:
                raise SemanticGateClosed("mission overview remainder is incomplete")
            return True, len(self._overview_inactive_titles(overview))
        return done, 0

    def _overview_has_no_available_rows(self, overview) -> bool:
        state, _, active_rows, inactive_rows, ui_state = overview
        if active_rows or self._operation_siren_overview_accept_all(overview) is not None:
            return False
        if not inactive_rows:
            if (state.generation <= ui_state.generation <= state.generation + 2
                    and ui_state.snapshot.get('text_truncated') is False):
                empty = tuple(text for text in ui_state.texts
                    if text.path.endswith('Overlay/UIMain/blur_panel/adapt/tasks/frame/empty/Text')
                    and text.active_in_hierarchy and text.active_and_enabled
                    and not text.truncated and text.text.strip())
                if len(empty) == 1:
                    # The client explicitly renders its empty-list marker.
                    # No rows alone is insufficient, but this existing page
                    # and coherent typed marker prove the zero-task branch.
                    return True
            raise SemanticGateClosed(
                "operation siren mission overview has no typed task rows"
            )
        return True

    def operation_siren_mission_overview_accept_available(self) -> bool:
        _, _, active_rows, _, _ = self._operation_siren_mission_overview_state()
        return any(
            row.actionable
            and row.point is not None
            and 0 <= row.point.x < self.fingerprint.width
            and 0 <= row.point.y < self.fingerprint.height
            for row in active_rows
        )

    def click_operation_siren_mission_overview_accept(self) -> ActionReceipt:
        state, _, active_rows, _, _ = self._operation_siren_mission_overview_state()
        actionable = tuple(
            row
            for row in active_rows
            if row.actionable
            and row.point is not None
            and row.bounds is not None
            and 0 <= row.point.x < self.fingerprint.width
            and 0 <= row.point.y < self.fingerprint.height
        )
        if len(actionable) != 1:
            raise SemanticGateClosed(
                "operation siren mission overview accept row is absent or ambiguous"
            )
        target = actionable[0]
        assert target.point is not None
        assert target.bounds is not None
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed(
                "game activity changed before mission overview input"
            )
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="os/mission-overview/accept",
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def click_operation_siren_mission_overview_back(self) -> ActionReceipt:
        if not self.operation_siren_mission_overview_visible():
            raise SemanticGateClosed("operation siren mission overview is absent")
        return self.click("os/mission-overview/back")

    def _operation_siren_mission_list_state(
        self,
    ) -> Tuple[
        OracleState,
        UiState,
        ButtonState,
        Tuple[ButtonState, ...],
        Tuple[ButtonState, ...],
    ]:
        state = self.read_state()
        close = self._unique(state, "os/mission-list/close")
        if (
            not close.active_in_hierarchy
            or not close.active_and_enabled
            or not close.interactable
            or close.raycast_top is not None
            or close.point is None
            or close.bounds is None
            or not close.bounds.contains(close.point)
            or self._blocking_rules(state, "os/mission-list/close")
        ):
            raise SemanticGateClosed("operation siren mission list is not actionable")
        ui_state = self.read_text_state()
        if (
            ui_state.generation < state.generation
            or ui_state.generation > state.generation + 2
        ):
            raise SemanticGateClosed(
                "operation siren mission list snapshots are not coherent"
            )
        titles = tuple(
            text
            for text in ui_state.texts
            if text.path.endswith(
                "WorldInformationUI(Clone)/adapt/right_panel/title/task_all"
            )
            and text.active_in_hierarchy
            and text.active_and_enabled
        )
        if len(titles) != 1 or titles[0].truncated or titles[0].bounds is None:
            raise SemanticGateClosed(
                "operation siren mission list title is absent or ambiguous"
            )
        en = self.fingerprint.package == "com.YoStarEN.AzurLane"
        if en or titles[0].text == "主线历程":
            if en and titles[0].text != "Missions":
                raise SemanticGateClosed("operation siren mission list title is unknown")
            # Both tabs can export the same caption. The active underline,
            # not the caption alone, distinguishes all tasks from story.
            root = titles[0].path[:-len("right_panel/title/task_all")]
            headers = [t for t in ui_state.texts
                       if t.path == root + "left_panel/title/Text"
                       and t.active_in_hierarchy and t.active_and_enabled]
            marks = [i for i in ui_state.images
                     if i.path.startswith(root + "right_panel/title/")
                     and i.path.endswith("/selected_line")
                     and i.active_in_hierarchy and i.active_and_enabled]
            if (len(headers) != 1
                    or (headers[0].text.strip() != "Operation Info" if en else headers[0].text != "作战情报")
                    or headers[0].truncated or headers[0].bounds is None
                    or ui_state.image_truncated or len(marks) != 1
                    or marks[0].path != titles[0].path + "/selected_line"
                    or marks[0].truncated or marks[0].bounds is None):
                raise SemanticGateClosed("operation siren all-tasks tab is not proven")
        elif titles[0].text != "任务总汇":
            raise SemanticGateClosed("operation siren mission list title is unknown")
        row_pattern = re.compile(
            r"(?:^|/)WorldInformationUI\(Clone\)/adapt/right_panel/main/"
            r"viewport/content/task_tpl(?:\(Clone\))?/base_panel/(btn_go|btn_get)$"
        )
        go_rows = []
        finish_rows = []
        for button in state.buttons:
            match = row_pattern.search(button.path)
            if match is None or button.name != match.group(1):
                continue
            if not button.active_in_hierarchy or not button.active_and_enabled:
                continue
            (go_rows if button.name == "btn_go" else finish_rows).append(button)
        key = lambda item: (
            item.bounds.top if item.bounds is not None else math.inf,
            item.path,
        )
        return (
            state,
            ui_state,
            close,
            tuple(sorted(go_rows, key=key)),
            tuple(sorted(finish_rows, key=key)),
        )

    def operation_siren_mission_list_visible(self) -> bool:
        try:
            self._operation_siren_mission_list_state()
        except SemanticGateClosed:
            return False
        return True

    def verify_operation_siren_mission_transfer(self, generation: int, titles: Tuple[str, ...]) -> None:
        """Verify every removed title in the first subsequently mounted all-tasks list."""
        state, ui, _, _, _ = self._operation_siren_mission_list_state()
        if (not titles or self.fingerprint.package != "com.bilibili.azurlane"
                or state.generation <= generation or state.generation != ui.generation
                or ui.snapshot.get("text_truncated") is not False):
            raise SemanticGateClosed("mission list does not prove a fresh transfer")
        mounted = Counter(
            t.text.strip() for t in ui.texts
            if "WorldInformationUI(Clone)/adapt/right_panel/main/viewport/content/" in t.path
            and t.path.endswith("/base_panel/base_show/title/Text")
            and t.active_in_hierarchy and t.active_and_enabled and not t.truncated
            and t.bounds is not None
        )
        if Counter(titles) - mounted:
            raise SemanticGateClosed("accepted missions are missing from the task list")

    def _is_arbiter_title(self, title):
        return ("Arbiter" if self.fingerprint.package == "com.YoStarEN.AzurLane" else "仲裁机关") in title

    def _operation_siren_monthly_boss_rows(
        self, ui_state: UiState, rows: Sequence[ButtonState]
    ) -> Tuple[ButtonState, ...]:
        title_suffix = "/base_panel/base_show/title/Text"
        titles = tuple(
            text
            for text in ui_state.texts
            if "WorldInformationUI(Clone)/adapt/right_panel/main/viewport/content/"
            in text.path
            and text.path.endswith(title_suffix)
            and self._is_arbiter_title(re.sub(r"<[^>]*>", "", text.text))
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
        )
        monthly_rows = []
        for title in titles:
            assert title.bounds is not None
            candidates = tuple(
                row
                for row in rows
                if row.bounds is not None
                and row.bounds.bottom >= title.bounds.top
                and row.bounds.top <= title.bounds.bottom
            )
            if len(candidates) != 1:
                raise SemanticGateClosed(
                    "operation siren monthly boss row is absent or ambiguous"
                )
            if candidates[0] not in monthly_rows:
                monthly_rows.append(candidates[0])
        return tuple(monthly_rows)

    def _mission_checkout_rows(self, ui_state, rows, exclude_monthly_boss):
        if exclude_monthly_boss:
            monthly = self._operation_siren_monthly_boss_rows(ui_state, rows)
            rows = tuple(row for row in rows if row not in monthly)
        if self.fingerprint.package == "com.YoStarEN.AzurLane":
            from ..adapter.task_lifecycle import current_semantic_task
            if current_semantic_task() == "opsi_daily":
                # File Missions use the dedicated archive route. Do not let
                # an unfinished file take over ordinary daily navigation.
                files = [t for t in ui_state.texts if "WorldInformationUI(Clone)/adapt/right_panel/" in t.path
                         and t.path.endswith("/base_panel/base_show/title/Text")
                         and t.active_in_hierarchy and t.active_and_enabled
                         and re.sub(r"<[^>]*>", "", t.text).strip().startswith("File Mission ")]
                for title in files:
                    if title.truncated or not title.bounds:
                        raise SemanticGateClosed("incomplete EN file mission title")
                    rows = tuple(r for r in rows if r.bounds and (
                        r.bounds.top > title.bounds.bottom or r.bounds.bottom < title.bounds.top))
        return rows

    def operation_siren_mission_checkout_available(
        self, *, exclude_monthly_boss: bool = False
    ) -> bool:
        return self._mission_choice('checkout', exclude_monthly_boss) is not None

    def en_supply_exchange_only(self, state, ui, finish):
        """Identify a distinct, non-survey offer. This grants no input."""
        if (self.fingerprint.package != 'com.YoStarEN.AzurLane' or len(finish) != 1
                or state.generation != ui.generation or ui.skipped_count or ui.image_truncated
                or ui.snapshot.get('text_truncated') is not False):
            return False
        root = ('OverlayCamera/Overlay/UIMain/WorldInformationUI(Clone)/adapt/right_panel/'
                'main/viewport/content/task_tpl/base_panel/')
        button = finish[0]
        if (button.path != root + 'btn_get' or not button.bounds
                or not self._operation_siren_actionable_rows(finish, self.fingerprint.width, self.fingerprint.height)):
            return False

        def values(entries, suffix):
            return [x for x in entries if x.path == root + suffix and x.active_in_hierarchy]

        for suffix, label in (('base_show/title/Text', 'Supply Exchange II'),
                              ('base_show/desc', 'Exchange Operation Supply Coins for valuable supplies.'),
                              ('btn_get/Text', 'Collect')):
            texts = values(ui.texts, suffix)
            if (len(texts) != 1 or not texts[0].active_and_enabled or texts[0].truncated
                    or texts[0].text != label or not texts[0].bounds
                    or texts[0].bounds.top > button.bounds.bottom or texts[0].bounds.bottom < button.bounds.top):
                return False
        kind, graphic = values(ui.images, 'type'), values(ui.images, 'btn_get')
        reward = 'base_show/award/IconTpl(Clone)/icon_bg/'
        icons, counts = values(ui.images, reward + 'icon'), values(ui.texts, reward + 'count')
        expected = {'Wshengminghuifu3': '3', '100000': '10'}
        if (len(kind) != 1 or len(graphic) != 1 or len(icons) != 2 or len(counts) != 2
                or any(not x.bounds or x.truncated or not x.active_and_enabled
                       for x in kind + graphic + icons + counts)
                or kind[0].sprite != 'type_build' or graphic[0].sprite != 'btn_big_blue'
                or graphic[0].bounds != button.bounds or {i.sprite for i in icons} != set(expected)):
            return False
        return all([c.text for c in counts if self._bounds_overlap(c.bounds, i.bounds)] == [expected[i.sprite]]
                   for i in icons)

    def _mission_free_reward_rows(self, ui, rows):
        # Both clients label an exchange and a free reward 领取 / Collect.
        # Unknown or incomplete rows cannot use the free-reward action.
        if not rows:
            return rows
        if ui.image_truncated or ui.snapshot.get("text_truncated") is not False:
            return ()
        free = []
        for row in rows:
            if not row.bounds or not row.point or not row.bounds.contains(row.point):
                continue
            root = row.path.removesuffix("btn_get")
            kinds = [i for i in ui.images if i.path == root + "type"
                     and i.active_in_hierarchy and i.active_and_enabled
                     and i.bounds and i.bounds.top <= row.point.y <= i.bounds.bottom]
            descriptions = [t for t in ui.texts if t.path == root + "base_show/desc"
                            and t.active_in_hierarchy and t.active_and_enabled
                            and t.bounds and t.bounds.top <= row.bounds.bottom
                            and t.bounds.bottom >= row.bounds.top]
            if (len(kinds) == len(descriptions) == 1
                    and not kinds[0].truncated and not descriptions[0].truncated
                    and kinds[0].sprite in ("type_defience", "type_search", "type_fight")
                    and descriptions[0].text.strip()
                    and not re.search(r"提交|兑换|消耗|\b(?:exchange|spend|submit|consume)\b",
                                      descriptions[0].text, re.IGNORECASE)):
                free.append(row)
        return tuple(free)

    def operation_siren_mission_finish_available(self) -> bool:
        return self._mission_choice('finish', False) is not None

    def operation_siren_survey_inventory(self) -> SurveyInventory:
        """Read CN item 101 and the unopened Siren coordinate logger, 2100003."""
        state = self.read_state()
        ui = self.read_ui_state()
        if (self.fingerprint.package != "com.bilibili.azurlane"
                or not self.operation_siren_storage_visible()
                or not self.fingerprint.expected_pid or self.fingerprint.expected_pid != state.snapshot.get("pid")
                or ui.generation != state.generation or ui.skipped_count or ui.image_truncated
                or ui.snapshot.get("text_truncated") is not False
                or self._blocking_rules(state, "os/storage/back")):
            raise SemanticGateClosed("survey inventory is incomplete")
        root = "OverlayCamera/Overlay/UIMain/WorldInventoryUI(Clone)/adapt/item_scrollview/Viewport/item_grid/"

        def count(item_id, sprite, label, optional=False):
            path = root + item_id
            buttons = [b for b in state.buttons if b.path == path]
            icons = [i for i in ui.images if i.path.startswith(root) and
                     (i.path == path + "/bg/icon_bg/icon" or i.sprite == sprite)]
            if optional and not buttons and not icons:
                return 0
            if (len(buttons) != 1 or not buttons[0].active_in_hierarchy or not buttons[0].active_and_enabled
                    or len(icons) != 1 or icons[0].path != path + "/bg/icon_bg/icon" or icons[0].sprite != sprite
                    or not icons[0].active_in_hierarchy or not icons[0].active_and_enabled or icons[0].truncated):
                raise SemanticGateClosed("survey inventory item is not unique")

            def text(suffix):
                found = [v for v in ui.texts if v.path == path + "/bg/" + suffix
                         and v.active_in_hierarchy and v.active_and_enabled]
                if len(found) != 1 or found[0].truncated or not found[0].bounds:
                    raise SemanticGateClosed("survey inventory text is incomplete")
                return found[0].text.strip()

            value = text("icon_bg/count")
            if text("name") != label or not re.fullmatch(r"[0-9]+", value):
                raise SemanticGateClosed("survey inventory identity changed")
            return int(value)

        return SurveyInventory(self.fingerprint.expected_pid, state.generation,
                               count("101", "Wdashijiezhaungbeibi", "特别兑换凭证"),
                               count("2100003", "Wsairenluopanputong", "塞壬坐标记录仪", optional=True))

    def _operation_siren_survey_offer(self):
        """Only the reviewed CN tier III exchange, after all ordinary checkouts."""
        state, ui, _, go, finish = self._operation_siren_mission_list_state()
        if self.fingerprint.package != "com.bilibili.azurlane" or not finish:
            return None
        panel = "OverlayCamera/Overlay/UIMain/WorldInformationUI(Clone)/"
        root = panel + "adapt/right_panel/main/viewport/content/task_tpl/base_panel/"
        texts = [t for t in ui.texts if t.path.startswith(root) and t.active_in_hierarchy
                 and t.active_and_enabled]
        if not any(t.path == root + "base_show/title/Text" and t.text == "海域探索·III" for t in texts):
            return None
        if (ui.generation != state.generation or ui.skipped_count or ui.image_truncated
                or ui.snapshot.get("text_truncated") is not False
                or self._blocking_rules(state, "os/mission-list/survey-offer")):
            raise SemanticGateClosed("survey offer is incomplete")
        if self._mission_checkout_rows(ui, go, True):
            return None
        if (len(finish) != 1 or finish[0].path != root + "btn_get"
                or not self._operation_siren_actionable_rows(finish, self.fingerprint.width, self.fingerprint.height)):
            raise SemanticGateClosed("survey offer button is not unique and actionable")
        target = finish[0]
        images = [i for i in ui.images if i.path.startswith(root) and i.active_in_hierarchy and i.active_and_enabled]

        def one(values, suffix):
            matches = [v for v in values if v.path == root + suffix]
            if len(matches) != 1 or matches[0].truncated or not matches[0].bounds:
                raise SemanticGateClosed("survey offer row is incomplete")
            return matches[0]

        for suffix, expected in (("base_show/title/Text", "海域探索·III"),
                                 ("base_show/desc", "提交特别兑换凭证兑换海域坐标记录仪。"),
                                 ("btn_get/Text", "领取")):
            label = one(texts, suffix)
            if (label.text != expected or label.bounds.top > target.bounds.bottom
                    or label.bounds.bottom < target.bounds.top):
                raise SemanticGateClosed("survey offer label changed")
        graphic = one(images, "btn_get")
        # The full-screen background closes WorldInformationUI. Only its
        # reviewed backdrop and the two owning row/panel graphics may overlap.
        overlapping = [b for b in state.buttons if b is not target and b.active_in_hierarchy
                       and b.active_and_enabled and b.interactable and b.bounds and b.bounds.contains(target.point)]
        if overlapping:
            bg = overlapping[0]
            if (len(overlapping) != 1 or bg.path != panel + "bg" or bg.name != "bg"
                    or bg.raycast_top is not None or bg.bounds.left != 0 or bg.bounds.top != 0
                    or bg.bounds.right != self.fingerprint.width or bg.bounds.bottom != self.fingerprint.height):
                raise SemanticGateClosed("survey offer has an overlapping control")
        parents = {(root.rstrip("/"), "white_dot"), (panel + "adapt/right_panel", "panel_bg_right")}
        if (one(images, "type").sprite != "type_special" or graphic.sprite != "btn_big_blue"
                or graphic.bounds != target.bounds or not graphic.raycast_target or graphic.raycast_top is False
                or graphic.color[3] != 1 or any(
                    i is not graphic and i.active_in_hierarchy and i.active_and_enabled and i.raycast_target
                    and i.path.startswith("OverlayCamera/") and i.bounds and i.bounds.contains(target.point)
                    and (i.path, i.sprite) not in parents for i in ui.images)):
            raise SemanticGateClosed("survey offer button is inconsistent or covered")
        reward = root + "base_show/award/IconTpl(Clone)/icon_bg/"
        icons = [i for i in images if i.path == reward + "icon"]
        counts = [t for t in texts if t.path == reward + "count"]
        if (len(icons) != 2 or len(counts) != 2
                or any(v.truncated or not v.bounds for v in icons + counts)
                or {v.sprite for v in icons} != {"100000", "Wsairenluopanputong"}):
            raise SemanticGateClosed("survey reward preview is incomplete")
        for icon in icons:
            expected = "1" if icon.sprite == "Wsairenluopanputong" else "20"
            if [t.text for t in counts if self._bounds_overlap(t.bounds, icon.bounds)] != [expected]:
                raise SemanticGateClosed("survey reward count is unconfirmed")
        return state, target

    def operation_siren_survey_offer_visible(self) -> bool:
        return self._operation_siren_survey_offer() is not None

    def click_operation_siren_survey_offer(self, before: SurveyInventory) -> ActionReceipt:
        offer = self._operation_siren_survey_offer()
        if (offer is None or before.tickets < 50 or offer[0].generation <= before.generation
                or not before.pid or before.pid != self.fingerprint.expected_pid
                or offer[0].snapshot.get("pid") != before.pid
                or self._foreground_component() != self.fingerprint.component):
            raise SemanticGateClosed("survey exchange does not have a fresh funded offer")
        state, target = offer
        self._tap(round(target.point.x), round(target.point.y))
        return ActionReceipt("os/mission-list/survey-offer", state.generation,
                             target.point, target.bounds, target.path)

    def _operation_siren_survey_prompt(self, before: SurveyInventory, offer: ActionReceipt):
        state = self.read_state()
        ui = self.read_ui_state()
        row = "WorldInformationUI(Clone)/adapt/right_panel/main/viewport/content/task_tpl/base_panel/"
        owner = "LevelCamera/Canvas/LevelOrigin/" + row
        window = "OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/"
        if (self.fingerprint.package != "com.bilibili.azurlane" or not before.pid
                or before.pid != self.fingerprint.expected_pid or before.pid != state.snapshot.get("pid")
                or before.tickets < 50 or offer.semantic_id != "os/mission-list/survey-offer"
                or offer.path != "OverlayCamera/Overlay/UIMain/" + row + "btn_get"
                or not before.generation < offer.generation < state.generation == ui.generation
                or ui.skipped_count or ui.image_truncated or ui.snapshot.get("text_truncated") is not False
                or self._blocking_rules(state, "os/mission-list/survey-confirm")):
            raise SemanticGateClosed("survey confirmation is stale or obstructed")
        texts = [v for v in ui.texts if v.active_in_hierarchy and v.active_and_enabled]
        images = [v for v in ui.images if v.active_in_hierarchy and v.active_and_enabled]
        buttons = [v for v in state.buttons if v.active_in_hierarchy and v.active_and_enabled]
        container = window + "button_container/"
        item = window + "item_panel/scrollview/list/item/IconTpl/"
        yes, no = (container + f"custom_button_{i}(Clone)" for i in (1, 2))

        def exact(values, path):
            matches = [v for v in values if v.path == path]
            if len(matches) != 1 or not matches[0].bounds or getattr(matches[0], "truncated", False):
                raise SemanticGateClosed("survey confirmation field is absent or ambiguous")
            return matches[0]

        # The task list moves under LevelOrigin while this modal is on top.
        # A generic item submission on another page must never be accepted.
        exact(buttons, owner + "btn_get")
        for path, label in (
            (owner + "base_show/title/Text", "海域探索·III"),
            (owner + "base_show/desc", "提交特别兑换凭证兑换海域坐标记录仪。"),
            (window + "item_panel/Text", "是否提交以下物品?"),
            (item + "name", "特别兑换凭证"), (item + "icon_bg/count", "50"),
        ):
            if exact(texts, path).text.strip() != label:
                raise SemanticGateClosed("survey confirmation item or amount changed")
        entries = window + "item_panel/scrollview/list/"
        if ([v.path for v in buttons if v.path.startswith(entries)] != [entries + "item"]
                or [v.path for v in images if v.path.startswith(entries) and v.path.endswith("/icon_bg/icon")]
                != [item + "icon_bg/icon"]
                or Counter(v.path for v in texts if v.path.startswith(entries)) != Counter(
                    (item + "name", item + "icon_bg/count"))
                or exact(images, item + "icon_bg/icon").sprite != "Wdashijiezhaungbeibi"
                or Counter(b.path for b in buttons if b.path.startswith(container)) != Counter((yes, no))):
            raise SemanticGateClosed("survey confirmation contains unreviewed items or choices")
        for path, label, sprite in ((yes, "确定", "btn_big_blue"), (no, "取消", "btn_big_grey")):
            target = exact(buttons, path)
            graphic = exact(images, path)
            if (not target.actionable or not 0 <= round(target.point.x) < self.fingerprint.width
                    or not 0 <= round(target.point.y) < self.fingerprint.height
                    or "".join(exact(texts, path + "/pic").text.split()) != label
                    or graphic.bounds != target.bounds or graphic.sprite != sprite
                    or graphic.raycast_top is False or not graphic.raycast_target or graphic.color[3] != 1):
                raise SemanticGateClosed("survey confirmation choice changed")
        return state, exact(buttons, yes)

    def click_operation_siren_survey_confirm(self, before: SurveyInventory, offer: ActionReceipt) -> ActionReceipt:
        state, target = self._operation_siren_survey_prompt(before, offer)
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("game activity changed before survey confirmation")
        self._tap(round(target.point.x), round(target.point.y))
        return ActionReceipt("os/mission-list/survey-confirm", state.generation,
                             target.point, target.bounds, target.path)

    def operation_siren_month_boss_difficulty(self) -> Optional[str]:
        """Read the monthly Arbiter task title from the mounted mission list."""

        _, ui_state, _, _, _ = self._operation_siren_mission_list_state()
        title_suffix = "/base_panel/base_show/title/Text"
        titles = tuple(
            re.sub(r"<[^>]*>", "", text.text).strip()
            for text in ui_state.texts
            if "WorldInformationUI(Clone)/adapt/right_panel/main/viewport/content/"
            in text.path
            and text.path.endswith(title_suffix)
            and text.active_in_hierarchy
            and text.active_and_enabled
            and not text.truncated
            and text.bounds is not None
        )
        matches = tuple(title for title in titles if self._is_arbiter_title(title))
        if not matches:
            return None
        if len(matches) != 1:
            raise SemanticGateClosed("operation siren monthly boss task is ambiguous")
        title = matches[0]
        if self.fingerprint.package == "com.YoStarEN.AzurLane":
            if title in ("Arbiter (Normal)", "Arbiter (Hard)"):
                return "normal" if title == "Arbiter (Normal)" else "hard"
            raise SemanticGateClosed("unreviewed Arbiter mission title")
        if title.startswith("普通作战"):
            return "normal"
        if title.startswith("困难作战"):
            return "hard"
        raise SemanticGateClosed("operation siren monthly boss difficulty is unknown")

    def _mission_choice(self, action, exclude_monthly_boss, *, expected=None):
        if action not in ("checkout", "finish"):
            raise ValueError("operation siren mission action is unsupported")
        frame = self._operation_siren_mission_list_state()
        _, ui, _, go, finish = frame
        if action == "checkout":
            rows = self._mission_checkout_rows(ui, go, exclude_monthly_boss)
        else:
            rows = self._mission_free_reward_rows(ui, finish)
        return mission_row(self, frame, rows, expected=expected)

    # The native checkout calls the live oracle directly. A scroll consumes
    # that input lease, so a session supplies a new frame before the row tap.
    _mission_input_frame = None
    _mission_action_sink = None

    def _click_operation_siren_mission_row(
        self, action: str, *, exclude_monthly_boss: bool = False
    ) -> ActionReceipt:
        frame = self._mission_input_frame or (lambda: self)
        reader = frame()
        choice = reader._mission_choice(action, exclude_monthly_boss)
        if choice is None:
            raise SemanticGateClosed("operation siren mission row is absent")
        if choice.state.generation != choice.ui.generation:
            raise SemanticGateClosed("mission row input requires a coherent frame")
        if not choice.visible:
            reader, choice = reveal_mission_row(reader, choice, frame, action, exclude_monthly_boss,
                                                self._sleep, self._mission_action_sink)
        target = choice.button
        point = choice.tap_point()
        if reader._foreground_component() != reader.fingerprint.component:
            raise SemanticGateClosed("game activity changed before mission row input")
        receipt = MissionRowReceipt(
            semantic_id="os/mission-list/" + action,
            generation=choice.state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
            target_instance=target.raw.get("instance_id"),
            mission_title=choice.identity[3] if choice.identity else "",
        )
        reader._tap(point.x, point.y)
        if self._mission_action_sink is not None:
            self._mission_action_sink(receipt)
        return receipt

    def click_operation_siren_mission_checkout(
        self, *, exclude_monthly_boss: bool = False
    ) -> ActionReceipt:
        return self._click_operation_siren_mission_row(
            "checkout", exclude_monthly_boss=exclude_monthly_boss
        )

    def click_operation_siren_mission_finish(self) -> ActionReceipt:
        return self._click_operation_siren_mission_row("finish")
