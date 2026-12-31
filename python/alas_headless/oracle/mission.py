"""Mission for the typed ALAS boundary."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional, Tuple
from .contracts import (
    ActionReceipt,
    ButtonState,
    MissionDisposition,
    MissionPageState,
    OracleState,
    Point,
)
from .errors import SemanticGateClosed, SemanticOracleError


@dataclass(frozen=True, kw_only=True)
class MissionOverflowReceipt(ActionReceipt):
    """Rows shown as unavailable by the game, preserving duplicates and short titles."""

    overflow_items: Tuple[Tuple[str, int], ...]
    dismissed_generation: int


class MissionOverflowUnconfirmed(SemanticGateClosed):
    """The game may have processed the tap. Preserve its notice, never replay it."""

    def __init__(self, generation, items):
        self.generation = generation
        self.overflow_items = items
        self.input_outcome_uncertain = True
        super().__init__('mission overflow confirmation did not dismiss')


class MissionOracle:
    """Mission operations sharing the oracle frame and input boundary."""

    def inherited_mission_award(self, state, ui):
        """Read-only identity of a mission award. Never grant a claim or dismissal."""
        root = 'OverlayCamera/Overlay/UIMain/AwardInfoUI(Clone)'
        page = 'UICamera/Canvas/UIMain/TaskScene(Clone)/'
        if (state.generation != ui.generation or ui.skipped_count or ui.image_truncated
                or ui.snapshot.get('text_truncated') is not False
                or ui.snapshot.get('toggle_truncated') is not False
                or state.snapshot.get('pid') != self.fingerprint.expected_pid
                or state.snapshot.get('package') != self.fingerprint.package
                or not self.award_info_page_visible()):
            raise SemanticGateClosed('mission award is incomplete')
        close = self._unique(state, 'reward/award-info/close')
        back = self._unique(state, 'task/page/back')
        controls = [b for b in state.buttons if b.active_in_hierarchy]
        prefix = root + '/items/items_scroll/content/'
        names = [t for t in ui.texts if t.active_in_hierarchy and t.path.startswith(prefix)
                 and t.path.endswith('/bg/name_mask/name')]
        counts = [t for t in ui.texts if t.active_in_hierarchy and t.path.startswith(prefix)
                  and t.path.endswith('/bg/icon_bg/count')]
        icons = [i for i in ui.images if i.active_in_hierarchy and i.path.startswith(prefix)
                 and i.path.endswith('/bg/icon_bg/icon')]
        if (not close.actionable or close.path != root + '/items/close'
                or not back.active_in_hierarchy or not back.path.startswith(page) or back.raycast_top is not False
                or not close.raw.get('instance_id') or not back.raw.get('instance_id')
                or self._blocking_rules(state, 'reward/award-info/close')
                or any(b is not close and b.actionable for b in controls)
                or not all(b.path == root or b.path.startswith((root + '/', page)) for b in controls)
                or not names or len(names) != len(counts) or len(counts) != len(icons)
                or not all(v.active_and_enabled and v.bounds and not v.truncated for v in names + counts + icons)
                or not all(t.text.strip() for t in names) or not all(i.sprite for i in icons)
                or not all(re.fullmatch(r'[1-9][0-9]*', t.text.strip()) for t in counts)):
            raise SemanticGateClosed('mission award or owner changed')
        return (state.scene_handle, close.raw['instance_id'], back.raw['instance_id'],
                sorted(t.text for t in names), sorted(t.text for t in counts), sorted(i.sprite for i in icons))

    def _mission_overflow_prompt(self, *, for_input=False):
        state = self.read_state()
        root = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/'
        if not any(b.active_in_hierarchy and b.path == root+'button_container/custom_button_1(Clone)'
                   for b in state.buttons):
            return None
        ui = self._stable_msgbox_ui_state(state)
        if for_input and (
            state.generation != ui.generation or ui.skipped_count or ui.image_truncated
            or ui.snapshot.get('text_truncated') is not False or ui.snapshot.get('toggle_truncated') is not False
            or not self.fingerprint.expected_pid or state.snapshot.get('pid') != self.fingerprint.expected_pid
            or self.fingerprint.package not in ('com.bilibili.azurlane', 'com.YoStarEN.AzurLane')
        ):
            raise SemanticGateClosed('mission overflow requires a complete current frame')

        def text(path):
            values = [t for t in ui.texts if t.path == root+path and t.active_in_hierarchy]
            if len(values) > 1 or any(t.truncated or not t.active_and_enabled for t in values):
                raise SemanticGateClosed('mission overflow text is ambiguous')
            return re.sub(r'<[^>]*>', '', values[0].text).strip() if values else None

        if self.fingerprint.package == 'com.YoStarEN.AzurLane':
            expected = ('Resources or items that exceed the maximum limit will be lost. '
                        'Do you still wish to continue?')
            confirm, cancel = 'Confirm', 'Cancel'
        else:
            expected = '以下奖励因超出上限而无法获得，是否仍要领取？'
            confirm, cancel = '确定', '取消'
        if text('item_panel/Text') != expected:
            return None
        if (''.join((text('button_container/custom_button_1(Clone)/pic') or '').split()) != confirm
                or ''.join((text('button_container/custom_button_2(Clone)/pic') or '').split()) != cancel):
            raise SemanticGateClosed('mission overflow choice labels are unsupported')
        # The modal must belong to the existing mission page. A similarly
        # worded mail or shop dialog does not acquire this task's authority.
        self._unique(state, 'task/page/back')
        items = []
        item_paths = set()
        prefix = root+'item_panel/scrollview/list/'
        for t in ui.texts:
            if (t.path.startswith(prefix) and t.path.endswith('/IconTpl/name')
                    and t.active_in_hierarchy and t.active_and_enabled):
                if t.truncated or not t.text.strip():
                    raise SemanticGateClosed('mission overflow item is unreadable')
                if t.path in item_paths:
                    raise SemanticGateClosed('mission overflow item path is ambiguous')
                item_paths.add(t.path)
                item_root = t.path[:-len('name')]
                count = text(item_root[len(root):]+'icon_bg/count')
                if count is None or re.fullmatch(r'[1-9][0-9]*', count) is None:
                    raise SemanticGateClosed('mission overflow item count is unsupported')
                title = ' '.join(re.sub(r'<[^>]*>', '', t.text).split())
                if not title:
                    raise SemanticGateClosed('mission overflow item name is missing')
                items.append((title, int(count)))
        counts = {t.path for t in ui.texts if t.active_in_hierarchy and t.path.startswith(prefix)
                  and t.path.endswith('/IconTpl/icon_bg/count')}
        if not items or counts != {p[:-len('name')] + 'icon_bg/count' for p in item_paths}:
            raise SemanticGateClosed('mission overflow item list is incomplete')
        return state, tuple(items)

    def mission_overflow_prompt_visible(self) -> bool:
        return self._mission_overflow_prompt() is not None

    def click_mission_overflow_confirm(self, *, observe=None, retry_read=None) -> MissionOverflowReceipt:
        prompt = self._mission_overflow_prompt(for_input=True)
        if prompt is None:
            raise SemanticGateClosed('mission overflow prompt is absent')
        state, items = prompt
        path = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/button_container/custom_button_1(Clone)'
        choices = [b for b in state.buttons if b.path == path]
        if len(choices) != 1 or not choices[0].actionable:
            raise SemanticGateClosed('mission overflow confirm is not actionable')
        target = choices[0]
        if target.point is None or target.bounds is None or not target.bounds.contains(target.point):
            raise SemanticGateClosed('mission overflow confirm point is not proven')
        group = path.rsplit('/', 1)[0] + '/'
        others = [b for b in state.buttons if b.active_in_hierarchy and b.path.startswith(group)
                  and b is not target]
        if (len(others) != 1 or others[0].path != group + 'custom_button_2(Clone)'
                or not others[0].actionable or others[0].bounds.contains(target.point)):
            raise SemanticGateClosed('mission overflow has unexpected choices')
        if not (0 <= round(target.point.x) < self.fingerprint.width
                and 0 <= round(target.point.y) < self.fingerprint.height):
            raise SemanticGateClosed('mission overflow confirm is outside the screen')
        blockers = [r for r in self._blocking_rules(state, 'task/claim/all')
                    if 'Msgbox(Clone)' not in r.path_fragment]
        if blockers:
            raise SemanticGateClosed('mission overflow confirm is blocked')
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed('foreground changed before mission overflow confirm')
        # The input lease was invalidated by the tap. Only fresh live
        # observations may wait for the animation. The frozen reader cannot
        # poll its own screenshot and must never dispatch the tap again.
        read = self.read_state if observe is None else observe
        wait = self._retry_transition_read if retry_read is None else retry_read
        previous = state.generation
        before = self.input_dispatch_count

        def completed():
            nonlocal previous
            after = read()
            if (after.snapshot.get('pid') != state.snapshot['pid']
                    or after.snapshot.get('package') != state.snapshot['package']
                    or after.scene_handle != state.scene_handle or after.generation < previous
                    or self.input_dispatch_count != before + 1):
                return None
            previous = after.generation
            active = [b for b in after.buttons if b.active_in_hierarchy]
            if any(b.path == target.path and b.raw.get('instance_id') != target.raw.get('instance_id')
                   for b in active):
                return None
            if (after.generation <= state.generation
                    or any('/Msgbox(Clone)/' in b.path for b in active)):
                raise SemanticGateClosed('mission overflow confirmation did not dismiss')
            if not any('/TaskScene(Clone)/' in b.path for b in active):
                return None
            return after.generation

        try:
            self._tap(round(target.point.x), round(target.point.y))
            dismissed = wait(completed, attempts=20, interval_seconds=0.25)
        except Exception as exc:
            if self.input_dispatch_count == before:
                raise
            raise MissionOverflowUnconfirmed(state.generation, items) from exc
        if dismissed is None:
            raise MissionOverflowUnconfirmed(state.generation, items)
        return MissionOverflowReceipt('task/overflow/confirm', state.generation,
                                      target.point, target.bounds, target.path,
                                      overflow_items=items, dismissed_generation=dismissed)

    @staticmethod
    def _mission_rows(state: OracleState, button_name: str) -> Tuple[ButtonState, ...]:
        pattern = re.compile(
            r"(?:^|/)TaskScene\(Clone\)/pages/TaskList(?:ForWeek)?Page\(Clone\)/"
            r"right_panel/content/([0-9]+)/frame/" + re.escape(button_name) + r"$"
        )
        rows = []
        indexes = set()
        for button in state.buttons:
            if button.name != button_name:
                continue
            match = pattern.search(button.path)
            if match is None:
                continue
            index = int(match.group(1))
            if index in indexes:
                raise SemanticGateClosed(
                    "mission row Button index is ambiguous: {0}".format(index)
                )
            indexes.add(index)
            rows.append((index, button))
        rows.sort(key=lambda item: item[0])
        return tuple(button for _, button in rows)

    def mission_page_state(self) -> MissionPageState:
        """Classify the reviewed TaskScene without treating absence as empty."""

        return self._retry_transition_read(self._mission_page_state_once)

    def _mission_page_state_once(self) -> MissionPageState:
        state = self.read_state()
        back = self._unique(state, "task/page/back")
        if not back.actionable or self._blocking_rules(state, "task/page/back"):
            raise SemanticGateClosed("mission page identity is not safely actionable")

        claim_all_matches = self._matches(state, "task/claim/all")
        if len(claim_all_matches) > 1:
            raise SemanticGateClosed("mission claim-all target is ambiguous")
        claim_all = claim_all_matches[0] if claim_all_matches else None
        claim_rows = self._mission_rows(state, "get_btn")
        unfinished_rows = self._mission_rows(state, "go_btn")

        ui_state = self.read_ui_state()
        if (
            ui_state.generation < state.generation
            or ui_state.generation > state.generation + 2
        ):
            raise SemanticGateClosed(
                "button and mission text snapshots are not coherent"
            )
        empty_markers = tuple(
            item
            for item in ui_state.texts
            if item.name == "Text"
            and item.path.endswith("TaskScene(Clone)/TaskEmptyListUI(Clone)/Text")
            and item.text == "没有进行中的任务"
            and item.active_in_hierarchy
            and item.active_and_enabled
            and not item.truncated
            and item.bounds is not None
            and item.bounds.right > 0
            and item.bounds.bottom > 0
            and item.bounds.left < self.fingerprint.width
            and item.bounds.top < self.fingerprint.height
        )
        if len(empty_markers) > 1:
            raise SemanticGateClosed("mission empty marker is ambiguous")

        actionable_claim_rows = tuple(
            button for button in claim_rows if button.actionable
        )
        progress_path = 'TaskScene(Clone)/pages/TaskListForWeekPage(Clone)/task_progress/get_btn'
        if any(button.path.endswith(progress_path) for button in state.buttons):
            progress = self._weekly_mission_progress_claim_target_once(state, ui_state)
            if progress is not None:
                # This reviewed control delegates its target to the exact
                # enabled Image inside the native Button bounds.
                actionable_claim_rows += (progress,)
        weekly_selected = tuple(image for image in ui_state.images
                                if image.path.endswith('TaskScene(Clone)/blur_panel/adapt/left_length/frame/tagRoot/weekly/selected/Image')
                                and image.sprite == 'icon_week_sel' and image.active_in_hierarchy
                                and image.active_and_enabled and not image.truncated and image.bounds is not None)
        weekly_unfinished = tuple(image for image in ui_state.images
                                 if re.search(r'/TaskListForWeekPage\(Clone\)/right_panel/content/[0-9]+/frame/unfinish_bg$', image.path)
                                 and image.sprite == 'unfinish_frame' and image.active_in_hierarchy
                                 and image.active_and_enabled and not image.truncated and image.bounds is not None)
        actionable_unfinished_rows = tuple(
            button for button in unfinished_rows if button.actionable
        )
        if claim_all is not None and claim_all.actionable:
            disposition = MissionDisposition.CLAIMABLE_ALL
        elif actionable_claim_rows:
            disposition = MissionDisposition.CLAIMABLE_ROW
        elif claim_all is not None or claim_rows:
            # A claim object hidden by clipping or an overlay is not evidence of
            # a safe click, and it must not be misreported as no work.
            disposition = MissionDisposition.UNKNOWN
        elif actionable_unfinished_rows:
            disposition = MissionDisposition.UNFINISHED
        elif (len(weekly_selected) == 1 and weekly_unfinished
              and not ui_state.image_truncated):
            disposition = MissionDisposition.UNFINISHED
        elif empty_markers:
            disposition = MissionDisposition.EMPTY
        else:
            # Never infer EMPTY from mere absence while a page may still load.
            disposition = MissionDisposition.UNKNOWN

        return MissionPageState(
            disposition=disposition,
            generation=state.generation,
            back=back,
            claim_all=claim_all,
            claim_rows=actionable_claim_rows,
            unfinished_rows=actionable_unfinished_rows,
        )

    def mission_weekly_reward_available(self) -> bool:
        """Read the exact weekly-task badge on the current TaskScene."""

        return self._retry_transition_read(self._mission_weekly_reward_available_once)

    def _mission_weekly_reward_available_once(self) -> bool:
        state = self.read_state()
        back = self._unique(state, "task/page/back")
        if not back.actionable or self._blocking_rules(state, "task/page/back"):
            raise SemanticGateClosed("mission page identity is not safely actionable")
        ui_state = self.read_ui_state()
        matches = tuple(
            image
            for image in ui_state.images
            if image.name == "tip"
            and image.path.endswith(
                "TaskScene(Clone)/blur_panel/adapt/left_length/frame/"
                "tagRoot/weekly/tip"
            )
            and image.sprite == "exclamation_mark"
            and image.active_in_hierarchy
            and image.active_and_enabled
            and not image.truncated
            and image.bounds is not None
        )
        if len(matches) > 1:
            raise SemanticGateClosed("mission weekly badge is ambiguous")
        return bool(matches)

    def weekly_mission_progress_claim_available(self) -> bool:
        """Return whether the selected weekly tab exposes its progress reward."""

        return self._retry_transition_read(
            lambda: self._weekly_mission_progress_claim_target_once() is not None
        )

    def _weekly_mission_progress_claim_target_once(
        self, state=None, ui_state=None,
    ) -> Optional[ButtonState]:
        if state is None:
            state = self.read_state()
        back = self._unique(state, "task/page/back")
        if not back.actionable or self._blocking_rules(state, "task/page/back"):
            raise SemanticGateClosed("mission page identity is not safely actionable")
        path = (
            "TaskScene(Clone)/pages/TaskListForWeekPage(Clone)/task_progress/"
            "get_btn"
        )
        matches = tuple(
            button
            for button in state.buttons
            if button.name == "get_btn" and button.path.endswith(path)
        )
        if len(matches) > 1:
            raise SemanticGateClosed("weekly mission progress claim is ambiguous")
        if not matches:
            return None
        target = matches[0]
        if (
            not target.active_in_hierarchy
            or not target.active_and_enabled
            or not target.interactable
            or target.bounds is None
            or self._blocking_rules(state, "task/weekly-progress/claim")
        ):
            return None

        if ui_state is None:
            ui_state = self.read_ui_state()
        if (
            ui_state.generation < state.generation
            or ui_state.generation > state.generation + 2
            or ui_state.image_truncated
        ):
            raise SemanticGateClosed(
                "weekly mission button and UI snapshots are not coherent"
            )
        weekly_selected = tuple(
            image
            for image in ui_state.images
            if image.path.endswith(
                "TaskScene(Clone)/blur_panel/adapt/left_length/frame/"
                "tagRoot/weekly/selected/Image"
            )
            and image.sprite == "icon_week_sel"
            and image.active_in_hierarchy
            and image.active_and_enabled
            and not image.truncated
            and image.bounds is not None
        )
        button_images = tuple(
            image
            for image in ui_state.images
            if image.path.endswith(path)
            and image.sprite == "get_btn"
            and image.active_in_hierarchy
            and image.active_and_enabled
            and not image.truncated
            and image.bounds == target.bounds
        )
        enabled_images = tuple(
            image
            for image in ui_state.images
            if image.path.endswith(path + "/enable")
            and image.sprite == "finish_btn_tran_1"
            and image.active_in_hierarchy
            and image.active_and_enabled
            and not image.truncated
            and image.bounds is not None
            and target.bounds.contains(
                Point(
                    (image.bounds.left + image.bounds.right) / 2.0,
                    (image.bounds.top + image.bounds.bottom) / 2.0,
                )
            )
        )
        if len(weekly_selected) != 1:
            raise SemanticGateClosed("weekly mission tab identity is absent or ambiguous")
        if len(button_images) != 1 or len(enabled_images) > 1:
            raise SemanticGateClosed("weekly mission claim images are absent or ambiguous")
        if not enabled_images:
            return None
        return target

    def click_weekly_mission_progress_claim(self) -> ActionReceipt:
        """Claim the unique currently enabled weekly progress reward once."""

        target = self._retry_transition_read(
            self._weekly_mission_progress_claim_target_once
        )
        if target is None or target.bounds is None:
            raise SemanticGateClosed("weekly mission progress claim is absent")
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("foreground changed before weekly mission claim")
        point = Point(
            (target.bounds.left + target.bounds.right) / 2.0,
            (target.bounds.top + target.bounds.bottom) / 2.0,
        )
        if not target.bounds.contains(point):
            raise SemanticGateClosed("weekly mission claim point is invalid")
        self._tap(int(round(point.x)), int(round(point.y)))
        return ActionReceipt(
            semantic_id="task/weekly-progress/claim",
            generation=self._last_generation or 0,
            point=point,
            bounds=target.bounds,
            path=target.path,
        )

    def wait_for_mission_state(
        self,
        timeout_seconds: float,
        interval_seconds: float = 0.5,
        required_generations: int = 2,
    ) -> MissionPageState:
        if required_generations < 2:
            raise ValueError("mission state requires at least two generations")
        deadline = self._monotonic() + timeout_seconds
        last_state: Optional[MissionPageState] = None
        stable_generations = 0
        last_error: Optional[SemanticOracleError] = None
        while self._monotonic() < deadline:
            try:
                candidate = self.mission_page_state()
                if candidate.disposition == MissionDisposition.UNKNOWN:
                    last_state = None
                    stable_generations = 0
                elif last_state is None or candidate.signature != last_state.signature:
                    last_state = candidate
                    stable_generations = 1
                elif candidate.generation > last_state.generation:
                    last_state = candidate
                    stable_generations += 1
                if (
                    last_state is not None
                    and stable_generations >= required_generations
                ):
                    return last_state
            except SemanticOracleError as exc:
                last_error = exc
                last_state = None
                stable_generations = 0
            self._sleep(interval_seconds)
        if last_error is not None:
            raise SemanticGateClosed(
                "stable mission-state wait timed out"
            ) from last_error
        raise SemanticGateClosed("stable mission-state wait timed out")

    def click_mission_claim_row(self, expected_path: str) -> ActionReceipt:
        """Claim one uniquely actionable task row by its current typed path."""

        if not isinstance(expected_path, str) or not expected_path:
            raise ValueError("mission claim row path must be non-empty")
        if expected_path.endswith('TaskScene(Clone)/pages/TaskListForWeekPage(Clone)/task_progress/get_btn'):
            return self.click_weekly_mission_progress_claim()
        page = self.mission_page_state()
        if page.disposition != MissionDisposition.CLAIMABLE_ROW:
            raise SemanticGateClosed("mission page is not row-claimable")
        matches = tuple(
            row for row in page.claim_rows if row.path == expected_path
        )
        if len(page.claim_rows) != 1 or len(matches) != 1:
            raise SemanticGateClosed("mission claim row is absent or ambiguous")
        target = matches[0]
        match = re.search(r"/content/([0-9]+)/frame/get_btn$", target.path)
        if match is None:
            raise SemanticGateClosed("mission claim row path is malformed")
        if not target.actionable or target.point is None or target.bounds is None:
            raise SemanticGateClosed("mission claim row is not actionable")
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("foreground changed before mission row claim")
        click_point = Point(
            (target.bounds.left + target.bounds.right) / 2.0,
            (target.bounds.top + target.bounds.bottom) / 2.0,
        )
        if not target.bounds.contains(click_point):
            raise SemanticGateClosed("mission claim row click point is invalid")
        self._tap(int(round(click_point.x)), int(round(click_point.y)))
        return ActionReceipt(
            semantic_id="task/claim/row/" + match.group(1),
            generation=page.generation,
            point=click_point,
            bounds=target.bounds,
            path=target.path,
        )
