"""Research for the typed ALAS boundary."""

from __future__ import annotations

import re
from typing import Optional, Tuple
from .contracts import (
    ActionReceipt,
    OracleState,
    ResearchDetailState,
    ResearchProjectState,
    ResearchProjectStatus,
    ResearchQueueEntryState,
    ResearchQueueState,
    ResearchResourceCostState,
)
from .errors import SemanticGateClosed, SemanticResearchStatusUnavailable


class ResearchOracle:
    """Research operations sharing the oracle frame and input boundary."""

    def research_page_visible(self) -> bool:
        """Recognize the card page without parsing optional project metadata.

        TechnologyUI's queue and detail retain the same back Button. The
        active card container distinguishes the base page from those owners.
        This presence check grants no project input authority.
        """
        state = self.read_state()
        if not self.enabled("research/page/back") or self.enabled("research/detail/root"):
            return False
        pattern = re.compile(
            r"(?:^|/)TechnologyUI\(Clone\)/main/base_page/srcoll_rect/content/([1-5])$"
        )
        return any(
            (match := pattern.search(button.path)) is not None
            and button.name == match.group(1)
            and button.active_in_hierarchy and button.active_and_enabled
            for button in state.buttons
        )

    def research_reset_available(self) -> bool:
        """The daily text also appears on a clickable entry. It grants no confirmation."""
        return self._research_reset_entry_ready(self.read_state())

    def _research_reset_entry_ready(self, state: OracleState) -> bool:
        if (not self._unique(state, "research/page/back").actionable
                or self._blocking_rules(state, "research/page/back")):
            raise SemanticGateClosed("research reset page is absent or obscured")
        ui = self.read_ui_state()
        if not state.generation <= ui.generation <= state.generation + 2:
            raise SemanticGateClosed("research reset frames are incoherent")
        root = "UICamera/Canvas/UIMain/TechnologyUI(Clone)/main/base_page/"
        paths = (root + "refresh_btn", root + "adapt/refresh_btn")
        labels = [t for t in ui.texts if t.path in tuple(path + "/Text" for path in paths)
                  and t.active_in_hierarchy and t.active_and_enabled and not t.truncated]
        icons = [i for i in ui.images if i.path in paths and i.active_in_hierarchy
                 and i.active_and_enabled and not i.truncated]
        if (len(labels) != 1 or len(icons) != 1 or icons[0].sprite != "refresh"
                or labels[0].path != icons[0].path + "/Text"):
            raise SemanticGateClosed("research reset state is absent or ambiguous")
        reset_label = ("Can be reset at midnight daily."
                       if self.fingerprint.package == "com.YoStarEN.AzurLane" else "每日0点后可刷新")
        if labels[0].text.strip() != reset_label:
            raise SemanticGateClosed("research reset ready state and input are not yet reviewed")
        matches = self._matches(state, "research/reset/enter")
        if len(matches) > 1 or ui.image_truncated:
            raise SemanticGateClosed("research reset button is incomplete or ambiguous")
        return bool(matches and matches[0].path == icons[0].path and icons[0].raycast_target
                    and matches[0].actionable and matches[0].raycast_top is True
                    and not self._blocking_rules(state, "research/reset/enter"))

    def _research_reset_prompt_matches(self, state: OracleState) -> bool:
        # The standard message box is shared with purchases and project costs.
        entries = self._matches(state, "research/reset/enter")
        if len(entries) != 1 or not entries[0].active_in_hierarchy:
            return False
        choices = [b for b in state.buttons if b.active_in_hierarchy and b.active_and_enabled
                   and "/Msgbox(Clone)/window/button_container/" in b.path]
        if len(choices) != 2 or not all(b.actionable for b in choices):
            return False
        parts = self._msgbox_prompt_parts(state)
        if self.fingerprint.package == "com.YoStarEN.AzurLane":
            return parts == ("Would you like to update the Research Project list?", "Cancel", "Confirm")
        return bool(parts and parts[0] in ("确定刷新科研项目吗?", "确定刷新科研项目吗？")
                    and parts[1:] == ("取消", "确定"))

    def _research_progress_prompt_matches(self, state: OracleState) -> bool:
        parts = self._msgbox_prompt_parts(state)
        return bool(parts and parts[1:] == ("取消", "确定") and re.fullmatch(
            r"当前研究中的[^<>\r\n]+有新的进展，请去开发船坞确认", parts[0]
        ))

    def research_projects(self) -> Tuple[ResearchProjectState, ...]:
        """Read the five visible research cards from typed Unity state."""

        return self._retry_transition_read(
            self._research_projects_once,
            attempts=12,
            interval_seconds=0.5,
        )

    def _research_projects_once(self) -> Tuple[ResearchProjectState, ...]:
        """Read one exact, internally coherent five-card snapshot."""

        return self._research_projects_snapshot()[1]

    def _research_projects_snapshot(
        self,
    ) -> Tuple[OracleState, Tuple[ResearchProjectState, ...]]:
        """Return the Button frame together with the cards derived from it."""

        button_state = self.read_state()
        back = self._unique(button_state, "research/page/back")
        if not back.actionable or self._blocking_rules(
            button_state, "research/page/back"
        ):
            raise SemanticGateClosed("research page identity is not proven")
        indexed = []
        pattern = re.compile(
            r"(?:^|/)TechnologyUI\(Clone\)/main/base_page/srcoll_rect/"
            r"content/([1-5])$"
        )
        for button in button_state.buttons:
            match = pattern.search(button.path)
            if (
                match is not None
                and button.name == match.group(1)
                and button.actionable
                and button.point is not None
                and 0 <= button.point.x < self.fingerprint.width
                and 0 <= button.point.y < self.fingerprint.height
            ):
                indexed.append((int(match.group(1)), button))
        if len(indexed) != 5 or len({item[0] for item in indexed}) != 5:
            raise SemanticGateClosed("research project Buttons are incomplete")
        indexed.sort(key=lambda item: (item[1].point.x, item[0]))

        ui_state = self.read_ui_state()
        if ui_state.image_truncated or ui_state.method_mask & 0x8 == 0:
            raise SemanticGateClosed("typed research Image snapshot is incomplete")
        if (
            ui_state.generation < button_state.generation
            or ui_state.generation > button_state.generation + 2
        ):
            raise SemanticGateClosed("research snapshots are not coherent")

        def text_at(path: str) -> str:
            matches = tuple(
                item
                for item in ui_state.texts
                if item.path == path
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
                and item.bounds is not None
            )
            if len(matches) != 1:
                raise SemanticGateClosed(
                    "research project text is absent or ambiguous: " + path
                )
            return matches[0].text.strip()

        projects = []
        for slot, (unity_index, button) in enumerate(indexed, start=1):
            root = button.path + "/frame/"
            code = text_at(root + "name_bg/Text")
            subtitle = text_at(root + "sub_name")
            marker = re.sub(r"<[^>]*>", "", text_at(root + "marks/Text")).strip()
            status = self._research_status_from_text(marker)
            duration = self.parse_countdown_seconds(text_at(root + "marks/time"))
            version_path = root + "top/label/version"
            versions = tuple(
                image
                for image in ui_state.images
                if image.path == version_path
                and image.active_in_hierarchy
                and image.active_and_enabled
                and not image.truncated
                and image.bounds is not None
            )
            if len(versions) != 1:
                raise SemanticGateClosed("research project series is ambiguous")
            version = re.fullmatch(r"version_([1-9][0-9]*)", versions[0].sprite)
            if version is None or not code:
                raise SemanticGateClosed("research project identity is malformed")
            projects.append(
                ResearchProjectState(
                    slot=slot,
                    unity_index=unity_index,
                    code=code,
                    subtitle=subtitle,
                    series=int(version.group(1)),
                    status=status,
                    duration_seconds=duration,
                    button=button,
                )
            )
        if self.fingerprint.package == "com.YoStarEN.AzurLane":
            unmet = [p for p in projects if p.status is ResearchProjectStatus.REQUIREMENTS_UNMET]
            if unmet:
                # The completed timer of a single ongoing E project can
                # coexist with an outstanding equipment objective. No other
                # card may be running, and the label alone is insufficient.
                card = unmet[0]
                prefix = card.button.path + "/frame/"
                indicators = [(i.path, i.sprite) for i in ui_state.images
                              if i.active_in_hierarchy and i.active_and_enabled
                              and i.path.startswith(prefix + "marks/line/") and not i.truncated]
                if (len(unmet) != 1 or not re.fullmatch(r"E-[0-9]{3}-[A-Z]{2}", card.code)
                        or card.duration_seconds != 0
                        or indicators != [(prefix + "marks/line/green", "status_bg_green")]
                        or any(p is not card and (p.status is not ResearchProjectStatus.DETAIL
                               or (p.series, p.code) == (card.series, card.code)) for p in projects)):
                    raise SemanticResearchStatusUnavailable("unconfirmed equipment requirement")
        return button_state, tuple(projects)

    def click_research_project(
        self, slot: int, *, expected_code: Optional[str] = None,
        expected_series: Optional[int] = None,
    ) -> ActionReceipt:
        if slot not in range(1, 6):
            raise ValueError("research project slot must be 1 through 5")
        if expected_code is not None and (
            not isinstance(expected_code, str) or not expected_code.strip()
        ):
            raise ValueError("expected research project code must be non-empty")
        if expected_series is not None and (type(expected_series) is not int or expected_series < 1):
            raise ValueError("expected research project series must be positive")
        state, projects = self._retry_transition_read(
            self._research_projects_snapshot,
            attempts=12,
            interval_seconds=0.5,
        )
        matches = tuple(project for project in projects if project.slot == slot)
        if len(matches) != 1:
            raise SemanticGateClosed("research project slot identity changed")
        expected = matches[0]
        if expected_code is not None and expected.code != expected_code.strip():
            raise SemanticGateClosed("research project code changed before input")
        if expected_series is not None and expected.series != expected_series:
            raise SemanticGateClosed("research project series changed before input")
        target = expected.button
        if self._blocking_rules(state, "research/project/{0}".format(slot)):
            raise SemanticGateClosed("research project input is blocked")
        if self._foreground_component() != self.fingerprint.component:
            raise SemanticGateClosed("foreground changed immediately before input")
        assert target.point is not None and target.bounds is not None
        self._tap(int(round(target.point.x)), int(round(target.point.y)))
        return ActionReceipt(
            semantic_id="research/project/{0}".format(slot),
            generation=state.generation,
            point=target.point,
            bounds=target.bounds,
            path=target.path,
        )

    def _research_status_from_text(self, value: str) -> ResearchProjectStatus:
        plain = re.sub(r"<[^>]*>", "", value).strip()
        statuses = {
            "查看详情": ResearchProjectStatus.DETAIL,
            "条件未达成": ResearchProjectStatus.REQUIREMENTS_UNMET,
            "进行中": ResearchProjectStatus.RUNNING,
            "等待中": ResearchProjectStatus.WAITING,
            # The live CN queue currently labels a queued item as
            # “等待进行”, rather than the older “等待中” wording.
            "等待进行": ResearchProjectStatus.WAITING,
            "研究完成": ResearchProjectStatus.FINISHED,
        }
        if self.fingerprint.package == "com.YoStarEN.AzurLane":
            statuses = {
                "Details": ResearchProjectStatus.DETAIL,
                "Requirements Not Met": ResearchProjectStatus.REQUIREMENTS_UNMET,
                "Complete": ResearchProjectStatus.FINISHED,
                "In Progress": ResearchProjectStatus.RUNNING,
                "Queued": ResearchProjectStatus.WAITING,
            }
        try:
            return statuses[plain]
        except KeyError as exc:
            raise SemanticResearchStatusUnavailable(plain) from exc

    def research_detail_state(self) -> ResearchDetailState:
        """Read the selected research detail and its exact action state."""

        button_state = self.read_state()
        root_button = self._unique(button_state, "research/detail/root")
        if not root_button.actionable or self._blocking_rules(
            button_state, "research/detail/root"
        ):
            raise SemanticGateClosed("research detail identity is not proven")
        ui_state = self.read_ui_state()
        if (
            ui_state.image_truncated
            or ui_state.generation < button_state.generation
            or ui_state.generation > button_state.generation + 2
        ):
            raise SemanticGateClosed("research detail snapshots are incomplete")

        root = "TechnologyUI(Clone)/main/base_page/selecte_panel/technology_card/frame/"
        panel = "TechnologyUI(Clone)/main/base_page/selecte_panel/"

        def exact_text(suffix: str) -> str:
            path = root + suffix
            matches = tuple(
                item
                for item in ui_state.texts
                if item.path.endswith(path)
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
                and item.bounds is not None
            )
            if len(matches) != 1:
                raise SemanticGateClosed(
                    "research detail text is absent or ambiguous: " + suffix
                )
            return matches[0].text.strip()

        code = exact_text("name_bg/Text")
        subtitle = exact_text("sub_name")
        versions = tuple(image for image in ui_state.images
                         if image.path.endswith(root + "top/label/version")
                         and image.active_in_hierarchy and image.active_and_enabled)
        series = None
        if versions:
            version = (re.fullmatch(r"version_([1-9][0-9]*)", versions[0].sprite)
                       if len(versions) == 1 and not versions[0].truncated else None)
            if version is None:
                raise SemanticGateClosed("research detail series is ambiguous")
            series = int(version.group(1))

        def panel_text(suffix: str) -> str:
            path = panel + suffix
            matches = tuple(
                item
                for item in ui_state.texts
                if item.path.endswith(path)
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
                and item.bounds is not None
            )
            if len(matches) != 1:
                raise SemanticGateClosed(
                    "research detail text is absent or ambiguous: " + suffix
                )
            return matches[0].text.strip()

        action_ids = {
            "start": "research/detail/start",
            "stop": "research/detail/stop",
            "finish": "research/detail/finish",
            "queue": "research/detail/queue",
        }
        actions = {}
        for key, semantic_id in action_ids.items():
            matches = self._matches(button_state, semantic_id)
            if len(matches) > 1:
                raise SemanticGateClosed("research detail action is ambiguous: " + key)
            if key == "queue":
                actions[key] = self._research_queue_add_proven(
                    button_state, ui_state=ui_state
                )
            else:
                actions[key] = bool(matches and matches[0].actionable)

        duration = self.parse_countdown_seconds(panel_text("timer/bg/Text"))
        if not code:
            raise SemanticGateClosed("research detail code is absent")

        # A running or finished project no longer has a start cost panel in
        # the native client.  Its stop/finish action is sufficient to prove
        # the non-startable detail state; inventing a resource for it would
        # make a later confirmation unsafe.  Some idle projects likewise cost
        # no resource.  Their live detail has no cost count or resource icon,
        # and starts directly without a confirmation prompt.
        if actions["stop"] or actions["finish"]:
            resource_id = ""
            owned = 0
            required = 0
            resource_costs: Tuple[ResearchResourceCostState, ...] = ()
            requirement = ""
        else:
            container = panel + "consume_panel/bg/container/"
            costs = []
            for instance in ("item_tpl", "item_tpl(Clone)"):
                resource_count_path = container + instance + "/icon_bg/count"
                resource_path = container + instance + "/icon_bg/icon"
                resource_counts = tuple(
                    item
                    for item in ui_state.texts
                    if item.path.endswith(resource_count_path)
                    and item.active_in_hierarchy
                    and item.active_and_enabled
                    and not item.truncated
                    and item.bounds is not None
                )
                icons = tuple(
                    item
                    for item in ui_state.images
                    if item.path.endswith(resource_path)
                    and item.active_in_hierarchy
                    and item.active_and_enabled
                    and not item.truncated
                    and item.bounds is not None
                )
                if not resource_counts and not icons:
                    continue
                if len(resource_counts) != 1 or len(icons) != 1:
                    raise SemanticGateClosed(
                        "research detail resource identity is ambiguous"
                    )
                resource = re.fullmatch(
                    r"([0-9]+)/([1-9][0-9]*)",
                    re.sub(r"<[^>]*>", "", resource_counts[0].text),
                )
                if resource is None:
                    raise SemanticGateClosed("research detail resource state is malformed")
                if re.fullmatch(r"[A-Za-z0-9_.-]+", icons[0].sprite) is None:
                    raise SemanticGateClosed(
                        "research detail resource identity is ambiguous"
                    )
                item_owned, item_required = map(int, resource.groups())
                # Research Q projects display the numeric inventory sprite on
                # their detail card, while the confirmation prompt names the
                # component by family and tier. Keep the reviewed legacy
                # carrier-aircraft aliases; other component families retain
                # their exact numeric item ids so both observations agree.
                item_resource_id = {
                    "17041": "research_part_t1",
                    "17042": "research_part_t2",
                    "17043": "research_part_t3",
                    "17044": "research_part_t4",
                }.get(icons[0].sprite, icons[0].sprite)
                costs.append(
                    ResearchResourceCostState(
                        resource_id=item_resource_id,
                        owned=item_owned,
                        required=item_required,
                    )
                )
            resource_costs = tuple(costs)
            if not resource_costs:
                resource_id = ""
                owned = 0
                required = 0
                requirement = ""
            else:
                primary = resource_costs[0]
                resource_id = primary.resource_id
                owned = primary.owned
                required = primary.required
                requirement = re.sub(
                    r"<[^>]*>",
                    "",
                    panel_text("consume_panel/bg/task_panel/slider/Text"),
                ).strip()
        return ResearchDetailState(
            code=code,
            subtitle=subtitle,
            duration_seconds=duration,
            resource_id=resource_id,
            resource_owned=owned,
            resource_required=required,
            requirement=requirement,
            can_start=actions["start"] and all(
                cost.owned >= cost.required for cost in resource_costs
            ),
            can_queue=actions["queue"],
            is_running=actions["stop"],
            is_finished=actions["finish"],
            resource_costs=resource_costs,
            series=series,
        )

    def research_detail_identity(self) -> Tuple[str, Optional[int]]:
        """Read the selected card under its resource or queue confirmation.

        The modal covers its Buttons, so actionability belongs to the modal's
        own input gate. These active typed card labels bind that exact modal
        to the project ALAS selected before opening it.
        """
        state, ui = self.read_state(), self.read_ui_state()
        if ui.image_truncated or not state.generation <= ui.generation <= state.generation + 2:
            raise SemanticGateClosed("research detail identity snapshots are incomplete")
        root = "TechnologyUI(Clone)/main/base_page/selecte_panel/technology_card/frame/"
        codes = tuple(text for text in ui.texts
                      if text.path.endswith(root + "name_bg/Text")
                      and text.active_in_hierarchy and text.active_and_enabled)
        versions = tuple(image for image in ui.images
                         if image.path.endswith(root + "top/label/version")
                         and image.active_in_hierarchy and image.active_and_enabled)
        if len(codes) != 1 or codes[0].truncated or not codes[0].text.strip():
            raise SemanticGateClosed("research detail identity is absent or ambiguous")
        series = None
        if versions:
            version = (re.fullmatch(r"version_([1-9][0-9]*)", versions[0].sprite)
                       if len(versions) == 1 and not versions[0].truncated else None)
            if version is None:
                raise SemanticGateClosed("research detail series is ambiguous")
            series = int(version.group(1))
        return codes[0].text.strip(), series

    def _research_queue_add_proven(
        self, state: OracleState, ui_state: Optional[UIState] = None
    ) -> bool:
        matches = self._matches(state, "research/detail/queue")
        if len(matches) > 1:
            raise SemanticGateClosed("research queue-add target is ambiguous")
        if not matches:
            return False
        target = matches[0]
        if self._blocking_rules(state, "research/detail/queue"):
            return False
        if target.actionable:
            return True
        if (
            target.raycast_top is not None
            or not target.active_in_hierarchy
            or not target.active_and_enabled
            or not target.interactable
            or target.point is None
            or target.bounds is None
            or not target.bounds.contains(target.point)
        ):
            return False

        # The live 9.7.10 join_btn delegates raycasts to its same-path Image,
        # so the observer cannot assign a top-raycast result to the parent
        # Button.  Admit only this reviewed structure while a concurrently
        # actionable stop button proves that the selected project is running.
        stop = self._matches(state, "research/detail/stop")
        root = self._matches(state, "research/detail/root")
        if (
            len(stop) != 1
            or not stop[0].actionable
            or len(root) != 1
            or not root[0].actionable
        ):
            return False
        if ui_state is None:
            ui_state = self.read_ui_state()
        if (
            ui_state.image_truncated
            or ui_state.generation < state.generation
            or ui_state.generation > state.generation + 2
        ):
            raise SemanticGateClosed("research queue-add snapshots are incomplete")
        images = tuple(
            image
            for image in ui_state.images
            if image.path == target.path
            and image.sprite == "join_btn"
            and image.active_in_hierarchy
            and image.active_and_enabled
            and image.raycast_target
            and not image.truncated
            and image.bounds is not None
            and image.bounds.contains(target.point)
        )
        if len(images) > 1:
            raise SemanticGateClosed("research queue-add image is ambiguous")
        return len(images) == 1

    def research_equipment_remaining(self, code: str, series: int, total: int) -> Optional[int]:
        """Read the remaining native objective from one already accepted E detail."""
        if (self.fingerprint.package not in ("com.bilibili.azurlane", "com.YoStarEN.AzurLane")
                or not code.startswith("E-")
                or type(series) is not int or type(total) is not int or total not in (0, 8, 15)):
            return None
        detail = self.research_detail_state()
        if (detail.code != code or detail.series != series or not detail.is_running
                or detail.can_start or detail.is_finished):
            return None
        if detail.can_queue:
            return 0
        # Not every E card requires dismantling. A locked E card with no
        # native equipment requirement never authorizes a visit to Storage.
        if not total:
            return None
        state = self.read_state()
        ui = self.read_ui_state(check_foreground=False)
        if ui.image_truncated or ui.generation != state.generation:
            return None
        panel = "TechnologyUI(Clone)/main/base_page/selecte_panel/"
        buttons = panel + "technology_card/frame/btns/"
        join = [b.name for b in state.buttons if b.active_in_hierarchy and b.active_and_enabled
                and b.path.endswith((buttons + "join_btn", buttons + "lock_join_btn"))]
        if join != ["lock_join_btn"]:
            return None

        def field(suffix):
            values = [t for t in ui.texts if t.active_in_hierarchy and t.active_and_enabled
                      and t.path.endswith(panel + "consume_panel/bg/task_panel/" + suffix)]
            if len(values) != 1 or values[0].truncated or values[0].bounds is None:
                return ""
            return values[0].text.strip()

        if self.fingerprint.package == "com.YoStarEN.AzurLane":
            if field("label/Text") != "Research Requirements":
                return None
            pattern = r"Scrap ([1-9][0-9]?) pieces of gear\.\((0|[1-9][0-9]?)/([1-9][0-9]?)\)"
        elif field("label/Text") == "研发完成条件":
            pattern = r"分解([1-9][0-9]?)件装备[(](0|[1-9][0-9]?)/([1-9][0-9]?)[)]"
        else:
            return None
        match = re.fullmatch(pattern, field("slider/Text"))
        if not match:
            return None
        expected, done, goal = map(int, match.groups())
        return total - done if expected == goal == total and done < total else None

    def research_queue_add_visible(self) -> bool:
        """Observe Queue even when unmet requirements disable its action.

        Native ALAS checks availability separately and closes a locked detail.
        Hiding that control would strand its existing queue loop.
        """
        state = self.read_state()
        root = self._matches(state, "research/detail/root")
        if (len(root) != 1 or not root[0].active_in_hierarchy
                or not root[0].active_and_enabled
                or self._blocking_rules(state, "research/detail/queue")):
            return False
        prefix = "TechnologyUI(Clone)/main/base_page/selecte_panel/technology_card/frame/btns/"
        controls = tuple(button for button in state.buttons
            if button.name in ("join_btn", "lock_join_btn")
            and button.path.endswith(prefix + button.name)
            and button.active_in_hierarchy and button.active_and_enabled
            and button.bounds is not None)
        if len(controls) > 1:
            raise SemanticGateClosed("research queue presence is ambiguous")
        return len(controls) == 1

    def research_queue_add_available(self) -> bool:
        return self._retry_transition_read(
            self._research_queue_add_available_once,
            attempts=12,
            interval_seconds=0.5,
        )

    def _research_queue_add_available_once(self) -> bool:
        state = self.read_state()
        return self._research_queue_add_proven(state)

    def click_research_queue_add(self) -> ActionReceipt:
        def exact_state() -> OracleState:
            state = self.read_state()
            if not self._research_queue_add_proven(state):
                raise SemanticGateClosed("research queue-add input is not proven")
            return state

        self._retry_transition_read(
            exact_state,
            attempts=12,
            interval_seconds=0.5,
        )
        # Use the common checked input boundary. Native ALAS observes the
        # subsequent exact queue confirmation; a successful tap invalidates
        # this immutable frame, so it cannot be borrowed for a post-tap read.
        return self.click("research/detail/queue")

    def research_queue_state(self) -> ResearchQueueState:
        """Read all non-empty queue slots and the reviewed claim control."""

        return self._retry_transition_read(self._research_queue_state_once)

    def research_queue_indicator_empty_slots(self) -> int:
        """Read the five queue markers on the Research card page."""

        state = self.read_state()
        enter = self._unique(state, "research/queue/enter")
        if not enter.actionable or enter.raycast_top is not True:
            raise SemanticGateClosed("research card-page queue control is not actionable")
        ui = self.read_ui_state()
        if (ui.image_truncated or not state.generation <= ui.generation <= state.generation + 2):
            raise SemanticGateClosed("research queue indicators are incoherent")
        root = "TechnologyUI(Clone)/blur_panel/adapt/left/btn_queue/"
        markers = {
            "empty": ("empty", "mark_empty"),
            "complete": ("complete", "mark_complete"),
            "waiting": ("waiting", "mark_wait"),
            "doing": ("doing", "mark_doing_bg"),
        }
        empty = 0
        seen_empty = False
        for slot in range(1, 6):
            prefix = root + str(slot) + "/"
            matches = [image for image in ui.images
                       if image.path.endswith(tuple(prefix + path for path, _ in markers.values()))
                       and image.active_in_hierarchy and image.active_and_enabled]
            if len(matches) != 1 or matches[0].truncated:
                raise SemanticGateClosed("research queue indicator is missing or ambiguous")
            marker = next((kind for kind, (path, sprite) in markers.items()
                           if matches[0].path.endswith(prefix + path) and matches[0].sprite == sprite), None)
            if marker is None:
                raise SemanticGateClosed("research queue indicator is unsupported")
            if marker == "empty":
                seen_empty = True
                empty += 1
            elif seen_empty:
                raise SemanticGateClosed("research queue indicators are out of order")
        return empty

    def _research_queue_state_once(self) -> ResearchQueueState:
        """Read one coherent Research queue snapshot without relaxing gates."""

        button_state = self.read_state()
        back = self._unique(button_state, "research/page/back")
        ui_state = self.read_ui_state()
        queue_title = tuple(
            image
            for image in ui_state.images
            if image.path.endswith(
                "TechnologyUI(Clone)/blur_panel/adapt/top/title_queue"
            )
            and image.active_in_hierarchy
            and image.active_and_enabled
            and not image.truncated
        )
        if (
            not back.actionable
            or len(queue_title) > 1
            or ui_state.image_truncated
            or ui_state.generation < button_state.generation
            or ui_state.generation > button_state.generation + 2
        ):
            raise SemanticGateClosed("research queue identity is not proven")

        def optional_text(path: str) -> Optional[str]:
            matches = tuple(
                item
                for item in ui_state.texts
                if item.path.endswith(path)
                and item.active_in_hierarchy
                and item.active_and_enabled
                and not item.truncated
                and item.bounds is not None
            )
            if len(matches) > 1:
                raise SemanticGateClosed("research queue text is ambiguous: " + path)
            return matches[0].text.strip() if matches else None

        entries = []
        for slot in range(1, 6):
            root = "TechnologyUI(Clone)/main/queue_page/queue_rect/content/{0}/frame/".format(
                slot
            )
            code = optional_text(root + "name_bg/Text")
            marker = optional_text(root + "marks/Text")
            remain = optional_text(root + "marks/time")
            version_path = root + "top/label/version"
            versions = tuple(
                image
                for image in ui_state.images
                if image.path.endswith(version_path)
                and image.active_in_hierarchy
                and image.active_and_enabled
                and not image.truncated
                and image.bounds is not None
            )
            if code is None and marker is None and remain is None and not versions:
                continue
            if code is None or marker is None or remain is None or len(versions) != 1:
                raise SemanticGateClosed("research queue slot is incomplete")
            version = re.fullmatch(r"version_([1-9][0-9]*)", versions[0].sprite)
            if version is None or not code:
                raise SemanticGateClosed("research queue identity is malformed")
            entries.append(
                ResearchQueueEntryState(
                    slot=slot,
                    code=code,
                    series=int(version.group(1)),
                    status=self._research_status_from_text(marker),
                    remaining_seconds=self.parse_countdown_seconds(remain),
                )
            )
        if not queue_title and not entries:
            raise SemanticGateClosed("research queue has no typed identity anchor")
        claim_matches = self._matches(button_state, "research/queue/claim")
        if len(claim_matches) > 1:
            raise SemanticGateClosed("research queue claim target is ambiguous")
        claimable = bool(claim_matches and claim_matches[0].actionable)
        if claimable and not any(
            entry.status == ResearchProjectStatus.FINISHED for entry in entries
        ):
            raise SemanticGateClosed("research queue claim state is inconsistent")
        return ResearchQueueState(tuple(entries), claimable)

    def _research_start_prompt_costs(
        self, state: OracleState
    ) -> Optional[Tuple[Tuple[str, int], ...]]:
        parts = self._msgbox_prompt_parts(state)
        if parts is None:
            return None
        plain, cancel, confirm = parts
        if self.fingerprint.package == "com.YoStarEN.AzurLane":
            prefix = "The following resources or items will be spent to commence research: "
            if not plain.startswith(prefix) or (cancel, confirm) != ("Cancel", "Confirm"):
                return None
            # EN uses a Chinese list separator even with English item names.
            # The complete sorted cost must also match the selected card on
            # the fresh input frame before the adapter may press Confirm.
            from .en_items import PART_SPRITES
            resources = {**PART_SPRITES, "Coins": "gold", "Wisdom Cube": "20001"}
            for tier in (1, 2, 3):
                resources[f"T{tier} Aircraft Part"] = f"research_part_t{tier}"
            costs = {}
            for term in plain[len(prefix):].split("、"):
                match = re.fullmatch(r"(.+)x([1-9][0-9]{0,8})", term)
                if not match or match[1] not in resources:
                    return None
                identity = resources[match[1]]
                if identity in costs:
                    return None
                costs[identity] = int(match[2])
            return tuple(sorted(costs.items()))
        prefix = re.match(r"开启该科研项目需要消耗\s*:\s*", plain)
        if prefix is None or cancel != "取消" or confirm != "确定":
            return None
        item = r"(物资|心智魔方|(?:通用|主炮|鱼雷|防空炮|舰载机)部件T[1-4])x([1-9][0-9]*)"
        body = plain[prefix.end():]
        # Observed as a sole cost on S8 E-164-MI. Bind to the exact item
        # sprite, never to an arbitrary T3 box or an unparsed suffix.
        pack = re.fullmatch(r"伯鲁克科技箱T3x([1-9][0-9]*)", body)
        if pack:
            return (("30003", int(pack.group(1))),)
        # Consume the whole prompt: never accept just the first recognized cost.
        if re.fullmatch(item + r"(?:[\s,，、]+" + item + r")*", body) is None:
            return None
        resource_ids = {
            "物资": "gold",
            "心智魔方": "20001",
            "舰载机部件T1": "research_part_t1",
            "舰载机部件T2": "research_part_t2",
            "舰载机部件T3": "research_part_t3",
            "舰载机部件T4": "research_part_t4",
            "通用部件T1": "17001",
            "通用部件T2": "17002",
            "通用部件T3": "17003",
            "通用部件T4": "17004",
            "主炮部件T1": "17011",
            "主炮部件T2": "17012",
            "主炮部件T3": "17013",
            "主炮部件T4": "17014",
            "鱼雷部件T1": "17021",
            "鱼雷部件T2": "17022",
            "鱼雷部件T3": "17023",
            "鱼雷部件T4": "17024",
            "防空炮部件T1": "17031",
            "防空炮部件T2": "17032",
            "防空炮部件T3": "17033",
            "防空炮部件T4": "17034",
        }
        costs = tuple((resource_ids[name], int(amount)) for name, amount in re.findall(item, body))
        if len({resource_id for resource_id, _ in costs}) != len(costs):
            return None
        return tuple(sorted(costs))

    def _research_start_prompt_cost(self, state: OracleState) -> Optional[Tuple[str, int]]:
        """Legacy single-cost observation must not silently drop companion costs."""
        costs = self._research_start_prompt_costs(state)
        return costs[0] if costs is not None and len(costs) == 1 else None

    def _research_stop_prompt_matches(self, state: OracleState) -> bool:
        return self._msgbox_prompt_parts(state) == (
            "确定终止研发吗？将不返还材料", "取消", "确定"
        )

    def _research_queue_prompt_matches(self, state: OracleState) -> bool:
        parts = self._msgbox_prompt_parts(state)
        if parts is None:
            return False
        if self.fingerprint.package == "com.YoStarEN.AzurLane":
            return parts == (
                "Do you want to add this research to your queue? All research in your queue "
                "will be completed automatically in order. You cannot unqueue research.",
                "Cancel", "Confirm",
            )
        plain, cancel, confirm = parts
        return bool(
            plain
            == "确定将该科研项目加入研究队列吗，加入队列的研究项目将顺序完成，不可取消"
            and cancel == "取消"
            and confirm == "确定"
        )

    def research_start_prompt_cost(self) -> Optional[Tuple[str, int]]:
        costs = self.research_start_prompt_costs()
        return costs[0] if costs is not None and len(costs) == 1 else None

    def research_start_prompt_costs(self) -> Optional[Tuple[Tuple[str, int], ...]]:
        state = self.read_state()
        target = self._matches(state, "research/start/confirm")
        if len(target) > 1:
            raise SemanticGateClosed("research start prompt is ambiguous")
        if not target or not target[0].actionable:
            return None
        return self._research_start_prompt_costs(state)
