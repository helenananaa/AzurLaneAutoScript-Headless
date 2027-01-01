"""Session opsi for the typed ALAS boundary."""

from __future__ import annotations

from dataclasses import replace
import time
from typing import Any, List, Optional, Tuple
from ...semantic_oracle import (
    ActionReceipt,
    OperationSirenActionPointState,
    OperationSirenDaemonTarget,
    OperationSirenGlobeState,
    OperationSirenGlobeSwipeReceipt,
    OperationSirenState,
    OperationSirenStorageScrollReceipt,
    OperationSirenStorageState,
    SemanticGateClosed,
)
from .contracts import _OperationSirenGlobeSwipeIntent
from .session_opsi_exchanges import SessionOpsiExchanges
from ...oracle.errors import SemanticVoucherIconPending
from ..task_lifecycle import current_semantic_task


_CN_AZUR_PORTS = frozenset(("NY", "利维浦", "直布罗特", "圣彼得伯格"))


class SessionOpsiPorts(SessionOpsiExchanges):
    """Session opsi on the shared immutable frame."""

    def operation_siren_retained_archive(self) -> bool:
        """Only a stable local archive may bypass ordinary zone-name lookup."""
        task = current_semantic_task()
        read_record = getattr(self, 'opsi_current_record', None)
        record = read_record() if callable(read_record) else None
        proof = {}
        if isinstance(record, dict) and task and record.get('command') == task:
            record['archive_room_probe'] = proof
        if self.package not in ('com.YoStarEN.AzurLane', 'com.bilibili.azurlane') or not task or not task.startswith('opsi_'):
            proof['status'] = 'not-applicable'
            return False
        adapter = self.open()
        adapter._archive_exit_intent = None
        first = self._opsi_exchange_frame()
        proof.update(status='checking', generation=first.read_state().generation)
        before = first.retained_archive_room()
        if before is None:
            proof['status'] = 'not-file-zone'
            return False
        inputs = adapter.oracle.input_dispatch_count
        for _ in range(4):
            time.sleep(.15)
            after = self._opsi_exchange_frame().retained_archive_room()
            if (not after or after[1] != before[1] or after[0] < before[0]
                    or inputs != adapter.oracle.input_dispatch_count):
                break
            if after[0] > before[0]:
                adapter._archive_exit_intent = (task, after, inputs, time.monotonic() + 10)
                proof.update(status='stable', confirmed_generation=after[0])
                return True
        proof['status'] = 'changed'
        raise SemanticGateClosed('File Zones changed before the native special-zone exit')

    def operation_siren_map_swipe_owned(self):
        return self.open().operation_siren_map_swipe_owned()

    def begin_operation_siren_map_swipe_vector(self,vector,**options):
        return self.open().begin_operation_siren_map_swipe_vector(vector,**options)

    def end_operation_siren_map_swipe_vector(self,intent):
        self.open().end_operation_siren_map_swipe_vector(intent)

    def operation_siren_shop_items(self):
        for attempt in range(8):
            try:
                return self.open().oracle.operation_siren_shop_items()
            except SemanticGateClosed as exc:
                if (
                    str(exc) != "Operation Siren shop snapshots are not coherent"
                    or attempt == 7
                ):
                    raise
                time.sleep(0.2)
        raise AssertionError("unreachable Operation Siren shop retry")

    def operation_siren_shop_currency(self) -> int:
        for attempt in range(8):
            try:
                return self.open().oracle.operation_siren_shop_currency()
            except SemanticGateClosed as exc:
                if (
                    str(exc) != "Operation Siren shop snapshots are not coherent"
                    or attempt == 7
                ):
                    raise
                time.sleep(0.2)
        raise AssertionError("unreachable Operation Siren shop retry")

    def purchase_operation_siren_shop_item_once(
        self, index: int, expected_name: str, expected_price: int
    ) -> ActionReceipt:
        self.refresh_frame()
        record = self.opsi_current_record() if hasattr(self, "opsi_current_record") else None
        history = record.setdefault("port_shop_scrolls", []) if record is not None else []
        return self.open().purchase_operation_siren_shop_item_once(
            index, expected_name, expected_price, scroll_history=history
        )

    def resume_operation_siren_shop_purchase_once(
        self,
        index: int,
        expected_name: str,
        expected_display_name: str,
        expected_price: int,
        before_remaining: int,
        before_currency: int,
    ) -> ActionReceipt:
        self.refresh_frame()
        return self.open().resume_operation_siren_shop_purchase_once(
            index,
            expected_name,
            expected_display_name,
            expected_price,
            before_remaining,
            before_currency,
        )

    def operation_siren_voucher_items(self):
        # On both clients card frames can precede the item sprites. Only wait for
        # absent icons during catalog observation, never retry a purchase.
        for attempt in range(5):
            try:
                return self.open().oracle.operation_siren_voucher_items()
            except SemanticVoucherIconPending:
                if attempt == 4:
                    raise
                time.sleep(0.2)
                self.refresh_frame()

    def operation_siren_voucher_currency(self) -> int:
        return self.open().oracle.operation_siren_voucher_currency()

    def purchase_operation_siren_voucher_item_once(
        self,
        index: int,
        expected_name: str,
        expected_price: int,
        expected_currency: str = "Voucher",
    ) -> ActionReceipt:
        self.refresh_frame()
        details = {}
        if expected_name.startswith('LoggerArchiveT') and current_semantic_task() == 'opsi_archive':
            read_record = getattr(self, 'opsi_current_record', None)
            record = read_record() if callable(read_record) else None
            if isinstance(record, dict) and record.get('command') == 'opsi_archive':
                evidence = dict(item=expected_name, slot=index, price=expected_price, currency=expected_currency)
                record.setdefault('archive_voucher_checks', []).append(evidence)
                details['evidence'] = evidence
        return self.open().purchase_operation_siren_voucher_item_once(
            index,
            expected_name,
            expected_price,
            expected_currency,
            **details,
        )

    def operation_siren_state(self) -> OperationSirenState:
        return self.open().operation_siren_state()

    def operation_siren_map_geometry(self, zone_name: str, *, rows: int, columns: int):
        return self.open().operation_siren_map_geometry(zone_name, rows=rows, columns=columns)

    def operation_siren_mission_entry_available(self) -> bool:
        return self.open().operation_siren_mission_entry_available()

    def operation_siren_mission_overview_remaining(self) -> int:
        return self.open().operation_siren_mission_overview_remaining()

    def operation_siren_stronghold_percentage(self) -> int:
        if self._managed_stronghold():
            attempt = self._opsi_selected_record("opsi_stronghold").get("opsi_stronghold")
            if attempt:
                progress = self.operation_siren_stronghold_room(attempt["zone"])
                if progress is None:
                    raise SemanticGateClosed("selected stronghold progress is missing")
                attempt["remaining"] = progress
                return progress
        return self.open().operation_siren_stronghold_percentage()

    def _managed_stronghold(self):
        return (current_semantic_task() == "opsi_stronghold"
                and getattr(getattr(self, "opsi_limits", None), "stronghold_cycles", 0) == 1)

    def operation_siren_stronghold_room(self, zone_name):
        self._opsi_selected_record("opsi_stronghold")
        reader = self._opsi_exchange_frame()
        state = reader.operation_siren_state()
        if not state.zone_name.endswith("-塞壬要塞海域"):
            return None
        if state.zone_name != zone_name + "-塞壬要塞海域" or not reader.operation_siren_local_map_visible():
            raise SemanticGateClosed("stronghold map is obstructed or belongs to another zone")
        return reader.operation_siren_stronghold_percentage()

    def operation_siren_select_stronghold(self, zone_name, *, retained=None):
        record = self._opsi_selected_record("opsi_stronghold")
        if (not self._managed_stronghold() or not zone_name or "opsi_stronghold" in record
                or self.action_ledger.allowed("operation_siren.action_point_use")):
            raise SemanticGateClosed("invalid managed stronghold selection")
        if retained is None:
            if not self.opsi_stronghold_granted:
                raise SemanticGateClosed("daily stronghold slot already used")
        elif self.operation_siren_stronghold_room(zone_name) != retained:
            raise SemanticGateClosed("retained stronghold changed before selection")
        self.opsi_stronghold_granted = False
        record["opsi_stronghold"] = dict(zone=zone_name, retained=retained,
                                         remaining=retained, verified=False)

    def operation_siren_finish_stronghold(self, cleared):
        attempt = self._opsi_selected_record("opsi_stronghold")["opsi_stronghold"]
        if cleared is not True or attempt.get("remaining") != 0:
            raise SemanticGateClosed("daily stronghold ended without confirmed suppression")
        state = self._opsi_exchange_frame().operation_siren_state()
        if state.zone_name not in _CN_AZUR_PORTS:
            raise SemanticGateClosed("stronghold repair port was not confirmed")
        attempt.update(verified=True, port=state.zone_name, after_ap=state.action_points)

    def operation_siren_auto_search_state(self) -> str:
        return self.open().operation_siren_auto_search_state(settle_return=True)

    def operation_siren_strategic_search_state(self) -> str:
        return self.open().oracle.operation_siren_strategic_search_state()

    def _en_strategic_transition(self, *, stabilize=False):
        """Wait through an automatic encounter. Never infer search from combat."""
        from .contracts import AlasSemanticActionDeferred
        from ..task_lifecycle import current_semantic_task
        ready_since = None
        for _ in range(150):
            oracle = self.open().oracle
            snapshot = oracle.read_state()
            if (current_semantic_task() == "opsi_hazard1_leveling"
                    and oracle._daily_combat_visible(snapshot)):
                # The client may already be fighting on arrival. ALAS's
                # existing os_auto_search_daemon must count that first battle.
                return "encounter"
            if oracle._matches(snapshot, "os/auto-search/reward/close"):
                raise AlasSemanticActionDeferred("EN strategic search reached a retained reward")
            ready = False
            if (oracle._matches(snapshot, "os/page/back")
                    or oracle._matches(snapshot, "os/strategic-search/confirm")):
                blockers = oracle._blocking_rules(snapshot, "os/map/strategic-search/off")
                if {rule.blocker_id for rule in blockers} != {"loading"}:
                    # The first map after zone entry may still be replaced
                    # by CombatLoadUI. Require a continuously unblocked map.
                    if not stabilize or not oracle._matches(snapshot, "os/map/strategic-search/off"):
                        return oracle.operation_siren_strategic_search_state()
                    if not blockers:
                        ready = True
                        if ready_since is None:
                            ready_since = time.monotonic()
                        if time.monotonic() - ready_since >= 3:
                            return oracle.operation_siren_strategic_search_state()
            if not ready:
                ready_since = None
            time.sleep(0.35)
            self.refresh_frame()
        raise AlasSemanticActionDeferred("EN strategic search still awaiting the local map")

    def start_operation_siren_strategic_search(self) -> Tuple[ActionReceipt, ...]:
        """Configure and start the reviewed secured-zone strategic search."""

        receipts: List[ActionReceipt] = []
        en = getattr(self, "package", None) == "com.YoStarEN.AzurLane"

        def adopt_encounter():
            adapter = self.open()
            adapter._operation_siren_combat_active = True
            adapter._operation_siren_auto_search_active = True
            adapter._operation_siren_startup_search_provisional = False
            adapter._operation_siren_auto_search_completed_empty = False
            return tuple(receipts)

        for _attempt in range(3):
            self.refresh_frame()
            oracle = self.open().oracle
            state = (self._en_strategic_transition(stabilize=True) if en
                     else oracle.operation_siren_strategic_search_state())
            if state == "encounter":
                return adopt_encounter()
            if state == "on":
                adapter = self.open()
                adapter._operation_siren_strategic_search_owned = True
                adapter._operation_siren_auto_search_transition_until = (
                    time.monotonic() + 30.0
                )
                adapter._operation_siren_auto_search_active = True
                adapter._operation_siren_startup_search_provisional = False
                adapter._operation_siren_auto_search_completed_empty = False
                return tuple(receipts)
            if state == "off":
                receipts.append(oracle.click("os/map/strategic-search/off"))
            for _ in range(24):
                time.sleep(0.25)
                self.refresh_frame()
                current = (self._en_strategic_transition() if en
                           else self.open().oracle.operation_siren_strategic_search_state())
                if current == "encounter":
                    return adopt_encounter()
                if current == "configuring":
                    break
            else:
                if en:
                    from .contracts import AlasSemanticActionDeferred
                    raise AlasSemanticActionDeferred("EN strategic settings did not open after one input")
                continue
            break
        else:
            raise SemanticGateClosed(
                "operation siren strategic-search popup did not open"
            )

        for semantic_id in (
            "os/strategic-search/tab/secured",
            "os/strategic-search/zone-mode/repeat",
            "os/strategic-search/merchant/stop",
            "os/strategic-search/device/stop",
            "os/strategic-search/auto-submit/on",
        ):
            selected = False
            for _attempt in range(3):
                self.refresh_frame()
                oracle = self.open().oracle
                toggle = oracle.toggle_state(semantic_id)
                if toggle.checked:
                    selected = True
                    break
                if (
                    semantic_id == "os/strategic-search/auto-submit/on"
                    and (
                        toggle.point is None
                        or not 0 <= toggle.point.x < oracle.fingerprint.width
                        or not 0 <= toggle.point.y < oracle.fingerprint.height
                    )
                ):
                    receipts.append(
                        oracle.operation_siren_strategic_search_scroll_to_bottom()
                    )
                    continue
                receipts.append(oracle.click_toggle(semantic_id))
                for _ in range(16):
                    time.sleep(0.25)
                    self.refresh_frame()
                    try:
                        if self.open().oracle.toggle_selected(semantic_id):
                            selected = True
                            break
                    except SemanticGateClosed:
                        continue
                if selected:
                    break
            if not selected:
                raise SemanticGateClosed(
                    "operation siren strategic-search option did not settle: "
                    + semantic_id
                )

        self.refresh_frame()
        oracle = self.open().oracle
        if oracle.operation_siren_strategic_search_state() != "configuring":
            raise SemanticGateClosed(
                "operation siren strategic-search popup disappeared before confirm"
            )
        receipts.append(oracle.click("os/strategic-search/confirm"))
        adapter = self.open()
        adapter._operation_siren_auto_search_transition_until = (
            time.monotonic() + 30.0
        )
        adapter._operation_siren_auto_search_active = True
        adapter._operation_siren_startup_search_provisional = False
        adapter._operation_siren_auto_search_completed_empty = False
        for _ in range(40):
            time.sleep(0.25)
            self.refresh_frame()
            try:
                if (
                    self.open().oracle.operation_siren_strategic_search_state()
                    == "on"
                ):
                    adapter._operation_siren_strategic_search_owned = True
                    return tuple(receipts)
            except SemanticGateClosed:
                continue
        raise SemanticGateClosed(
            "operation siren strategic-search did not reach exact on state"
        )

    def begin_operation_siren_startup_recovery(
        self,
        timeout_seconds: float = 300.0,
    ) -> None:
        self.open().begin_operation_siren_startup_recovery(timeout_seconds)

    def begin_operation_siren_page_remount(
        self,
        timeout_seconds: float = 300.0,
    ) -> None:
        self.open().begin_operation_siren_page_remount(timeout_seconds)

    def end_operation_siren_page_remount(self) -> None:
        if self.adapter is not None:
            self.adapter.end_operation_siren_page_remount()

    def operation_siren_auto_search_transition_active(self) -> bool:
        return self.open().operation_siren_auto_search_transition_active()

    def operation_siren_auto_search_completed_empty(self) -> bool:
        return self.open().operation_siren_auto_search_completed_empty()

    def mark_operation_siren_auto_search_completed_empty(self) -> None:
        self.open().mark_operation_siren_auto_search_completed_empty()

    def operation_siren_auto_search_info_count(self) -> int:
        return self.open().operation_siren_auto_search_info_count()

    def operation_siren_current_fleet(self) -> int:
        return self.open().operation_siren_current_fleet()

    def operation_siren_current_fleet_defeated(self) -> bool:
        return self.open().operation_siren_current_fleet_defeated()

    def operation_siren_fleet_already_defeated(self, fleet: int) -> bool:
        return self.open().operation_siren_fleet_already_defeated(fleet)

    def operation_siren_current_fleet_needs_repair(self) -> bool:
        return self.open().operation_siren_current_fleet_needs_repair()

    def operation_siren_low_resolve_prompt_visible(self) -> bool:
        return self.open().operation_siren_low_resolve_prompt_visible()

    def click_operation_siren_low_resolve_cancel(self) -> ActionReceipt:
        self.refresh_frame()
        return self.open().click_operation_siren_low_resolve_cancel()

    def operation_siren_battle_result_visible(self) -> bool:
        return self.open().operation_siren_battle_result_visible()

    def operation_siren_battle_result_grade(self) -> str:
        return self.open().operation_siren_battle_result_grade()

    def click_operation_siren_battle_result(self) -> ActionReceipt:
        self.refresh_frame()
        return self.open().click_operation_siren_battle_result()

    def operation_siren_reward_visible(self) -> bool:
        return self.open().operation_siren_reward_visible()

    def click_operation_siren_reward_close(self) -> ActionReceipt:
        self.refresh_frame()
        adapter = self.open()
        with adapter.prepared_input_frame(adapter._require_frame_observation_oracle):
            return adapter.click_operation_siren_reward_close()

    def try_click_operation_siren_reward_close(self) -> Optional[ActionReceipt]:
        """Atomically re-observe and close, or accept a passive unmount."""

        self.refresh_frame()
        adapter = self.open()
        with adapter.prepared_input_frame(adapter._require_frame_observation_oracle):
            return adapter.try_click_operation_siren_reward_close()

    def operation_siren_radar_targets(
        self, target_kind: str
    ) -> Tuple[Tuple[int, int], ...]:
        return self.open().operation_siren_radar_targets(target_kind)

    def operation_siren_month_boss_room_difficulty(self) -> str:
        return self.open().operation_siren_month_boss_room_difficulty()

    def operation_siren_story_replaced_by_arbiter_award(self, prior):
        """Prove a passive transition, without treating a phase reward as a win."""
        if current_semantic_task() != "opsi_month_boss":
            return False
        reader = self._opsi_exchange_frame()
        state = reader.read_state()
        if (state.generation <= prior.generation or state.snapshot["pid"] != prior.snapshot["pid"]
                or not reader.award_info_page_visible()):
            return False
        award = reader.operation_siren_arbiter_award()
        return award.fleet == self.open()._operation_siren_combat_fleet

    def click_operation_siren_arbiter_confirmation(self):
        self._check_arbiter_owner("hard")
        reader = self._opsi_exchange_frame()
        adapter = self.open()
        if (adapter._arbiter_clear_confirmed or not reader.operation_siren_arbiter_clear_confirmation()
                or reader.operation_siren_current_fleet() != adapter._operation_siren_combat_fleet):
            raise SemanticGateClosed("Arbiter confirmation is no longer selected or already submitted")
        adapter._arbiter_clear_confirmed = True
        return adapter._record_event_story_transition(reader.click_event_story_option(0))

    def _check_arbiter_owner(self, difficulty):
        if (current_semantic_task() != "opsi_month_boss" or difficulty not in ("normal", "hard")
                or (difficulty == "hard" and getattr(getattr(self, "opsi_limits", None), "month_boss_cycles", 0))):
            raise SemanticGateClosed("Arbiter difficulty not selected for this task")

    def operation_siren_month_boss_route(self, difficulty="normal"):
        self._check_arbiter_owner(difficulty)
        return self._opsi_exchange_frame().operation_siren_month_boss_route(difficulty)

    def click_operation_siren_month_waypoint(self, route, step, previous=None):
        from ...oracle.opsi_navigation import MonthBossRoute
        if (current_semantic_task() != "opsi_month_boss" or not isinstance(route, MonthBossRoute)
                or route.boss is not None or route.exit_portal is not None or not (route.switch or route.buoy)
                or not isinstance(step, tuple) or len(step) != 2 or not all(type(n) is int for n in step)
                or not 1 <= sum(abs(n) for n in step) <= 3):
            raise SemanticGateClosed("invalid monthly waypoint request")
        self._check_arbiter_owner(route.difficulty)
        adapter = self.open()
        adapter._package_gate()
        reader = adapter._fresh_input_oracle()
        current = reader.operation_siren_month_boss_route(route.difficulty)
        if current.generation < route.generation or current != replace(route, generation=current.generation):
            raise SemanticGateClosed("monthly waypoint changed before input")
        return reader.click_operation_siren_relative_grid(
            step, prefer_adjacent_event=True, fleet_relative=True, previous_question=previous)

    def operation_siren_month_boss_mission(self):
        if current_semantic_task() != "opsi_month_boss":
            raise SemanticGateClosed("monthly task required to verify the Arbiter mission")
        reader = self._opsi_exchange_frame()
        difficulty = reader.operation_siren_month_boss_difficulty()
        if getattr(getattr(self, "opsi_limits", None), "month_boss_cycles", 0):
            record = self._opsi_selected_record("opsi_month_boss")
            attempt = record.get("opsi_month_boss")
            if attempt:
                attempt.update(mission=difficulty, mission_generation=reader.read_state().generation,
                               verified=difficulty == "hard")
        return difficulty

    def operation_siren_month_boss_retained(self):
        self._opsi_selected_record("opsi_month_boss")
        reader = self._opsi_exchange_frame()
        if not reader.exists("os/map/exit"):
            return None
        return reader.operation_siren_month_boss_room_difficulty()

    def operation_siren_select_month_boss(self, *, retained):
        record = self._opsi_selected_record("opsi_month_boss")
        if ("opsi_month_boss" in record or not self.opsi_limits.month_boss_cycles
                or self.action_ledger.allowed("operation_siren.action_point_use")
                or (self.operation_siren_month_boss_retained() != "normal" if retained
                    else not self.opsi_month_boss_granted)):
            raise SemanticGateClosed("normal Arbiter is not authorized for this task")
        self.opsi_month_boss_granted = False
        record["opsi_month_boss"] = dict(mode="normal", retained=retained, verified=False)

    def click_operation_siren_radar_boss(
        self, relative_position: Tuple[int, int]
    ) -> ActionReceipt:
        return self.open().click_operation_siren_radar_boss(relative_position)

    def click_operation_siren_radar_guidepost(
        self, relative_position: Tuple[int, int]
    ) -> ActionReceipt:
        return self.open().click_operation_siren_radar_guidepost(
            relative_position
        )

    def operation_siren_obscure_exit_passage_position(
        self,
    ) -> Optional[Tuple[int, int]]:
        return self.open().operation_siren_obscure_exit_passage_position()

    def operation_siren_post_search_loot_visible(self) -> bool:
        return self.open().operation_siren_post_search_loot_visible()

    def click_operation_siren_post_search_loot_back(self) -> ActionReceipt:
        return self.open().click_operation_siren_post_search_loot_back()

    def operation_siren_obscure_exit_camera_swipe(
        self,
    ) -> OperationSirenGlobeSwipeReceipt:
        return self.open().operation_siren_obscure_exit_camera_swipe()

    def click_operation_siren_obscure_exit_passage(self) -> ActionReceipt:
        return self.open().click_operation_siren_obscure_exit_passage()

    def operation_siren_abyssal_exit_available(self) -> bool:
        return self.open().operation_siren_abyssal_exit_available()

    def click_operation_siren_abyssal_exit(self) -> ActionReceipt:
        return self.open().click_operation_siren_abyssal_exit()

    def click_operation_siren_relative_grid(
        self,
        relative_position: Tuple[int, int],
        *,
        prefer_adjacent_event: bool = False,
        fleet_relative: bool = False,
        previous_question: Optional[ActionReceipt] = None,
    ) -> ActionReceipt:
        return self.open().click_operation_siren_relative_grid(
            relative_position,
            prefer_adjacent_event=prefer_adjacent_event,
            fleet_relative=fleet_relative,
            previous_question=previous_question,
        )

    def operation_siren_daemon_move_allowed(self) -> bool:
        return self.open().operation_siren_daemon_move_allowed()

    def operation_siren_nearest_daemon_target(
        self,
    ) -> Optional[OperationSirenDaemonTarget]:
        return self.open().operation_siren_nearest_daemon_target()

    def click_operation_siren_daemon_target(
        self, expected: OperationSirenDaemonTarget, *, step=None
    ) -> ActionReceipt:
        adapter = self.open()
        if step is not None:
            return adapter.click_operation_siren_daemon_target(expected, step=step)
        receipt = adapter.click_operation_siren_daemon_target(expected)
        if (isinstance(expected, OperationSirenDaemonTarget) and expected.actor
                and expected.target_kind == "enemy" and not expected.approach_range):
            self._reset_operation_siren_result_tracking()
        return receipt

    def click_operation_siren_fleet_bar(self) -> ActionReceipt:
        return self.open().click_operation_siren_fleet_bar()

    def operation_siren_fleet_selector_open(self) -> bool:
        return self.open().operation_siren_fleet_selector_open()

    def click_operation_siren_fleet_selector(
        self, fleet_index: int
    ) -> ActionReceipt:
        return self.open().click_operation_siren_fleet_selector(fleet_index)

    def click_operation_siren_globe_zone_enter(self, expected_zone_name=None) -> ActionReceipt:
        command = current_semantic_task()
        limits = getattr(self, "opsi_limits", None)
        if limits and ((command == "opsi_abyssal" and limits.abyssal_cycles)
                       or (command == "opsi_obscure" and limits.obscure_cycles)):
            entry = self._opsi_selected_record(command).get("opsi_coordinate")
            if entry and not entry["verified"]:
                if "entry_generation" in entry or expected_zone_name not in (None, entry["zone"]):
                    raise SemanticGateClosed("unexpected or repeated coordinate destination")
                kind = "隐秘海域" if command == "opsi_obscure" else "深渊海域"
                receipt = self.open().click_operation_siren_globe_zone_enter(
                    entry["zone"], expected_pin=(kind, entry["hazard"]))
                entry["entry_generation"] = receipt.generation
                return receipt
        if (current_semantic_task() == "opsi_month_boss"
                and getattr(getattr(self, "opsi_limits", None), "month_boss_cycles", 0)):
            record = self._opsi_selected_record("opsi_month_boss")
            if expected_zone_name in _CN_AZUR_PORTS:
                pin = ("普通海域", 1)
            elif expected_zone_name == "核心区前哨站" and record.get("opsi_month_boss"):
                pin = ("普通海域", 7)
            else:
                raise SemanticGateClosed("unexpected destination during a normal Arbiter run")
            return self.open().click_operation_siren_globe_zone_enter(expected_zone_name, expected_pin=pin)
        if self._managed_stronghold():
            record = self._opsi_selected_record("opsi_stronghold")
            attempt = record.get("opsi_stronghold")
            if expected_zone_name in _CN_AZUR_PORTS:
                pin = ("普通海域", 1)
            elif attempt and expected_zone_name == attempt["zone"] and attempt["remaining"] != 0:
                pin = ("塞壬要塞", 7)
            else:
                raise SemanticGateClosed("unselected destination during managed stronghold travel")
            return self.open().click_operation_siren_globe_zone_enter(expected_zone_name, expected_pin=pin)
        return self.open().click_operation_siren_globe_zone_enter(expected_zone_name)

    def operation_siren_zone_transfer(self, receipt, zone, *, previously_active):
        return self.open().operation_siren_zone_transfer(receipt, zone, previously_active=previously_active)

    def operation_siren_zone_transfer_with_dock(self, receipt, zone, *, previously_active):
        return self.open().operation_siren_zone_transfer(
            receipt, zone, previously_active=previously_active, dock_recovery=True)

    def operation_siren_zone_dock_step(self, receipt, zone, *, completed=False):
        return self.open().operation_siren_zone_dock_step(receipt, zone, completed=completed)

    def operation_siren_map_visible(self) -> bool:
        return self.open().operation_siren_map_visible()

    def operation_siren_globe_state(self) -> OperationSirenGlobeState:
        return self.open().operation_siren_globe_state()

    def operation_siren_globe_visible(self) -> bool:
        return self.open().operation_siren_globe_visible()

    def operation_siren_globe_unpin(self) -> OperationSirenGlobeSwipeReceipt:
        # Native globe focusing reads the pinned zone and its projection first.
        # That work can outlive its entry screenshot. Reacquire the input lease;
        # the live oracle still owns path proof, the one drag and its postcondition.
        self.refresh_frame()
        adapter = self.open()
        return adapter.operation_siren_globe_unpin(
            precondition_oracle=adapter._require_frame_observation_oracle())

    def operation_siren_storage_visible(self) -> bool:
        return self.open().operation_siren_storage_visible()

    def operation_siren_storage_state(self) -> OperationSirenStorageState:
        return self.open().operation_siren_storage_state()

    def operation_siren_sample_buttons(self, template_name):
        adapter = self.open()
        adapter._package_gate()
        # The inventory also contains coordinates whose item identity must
        # come from one generation, even when ALAS is only looking for samples.
        return adapter._current_or_refreshed_observation().operation_siren_sample_buttons(template_name)

    def operation_siren_sample_use(self, selected):
        from ...opsi_monthstart import sample_use
        return sample_use(self, selected)

    def click_operation_siren_storage_item(self, item_type: str) -> ActionReceipt:
        command = current_semantic_task()
        limits = getattr(self, "opsi_limits", None)
        if limits and ((command == "opsi_abyssal" and limits.abyssal_cycles)
                       or (command == "opsi_obscure" and limits.obscure_cycles)):
            return self._select_daily_coordinate(command, item_type)
        return self.open().click_operation_siren_storage_item(item_type)

    def operation_siren_storage_scroll_for_abyssal(
        self,
    ) -> Optional[OperationSirenStorageScrollReceipt]:
        return self.open().operation_siren_storage_scroll_for_abyssal()

    def click_operation_siren_storage_back(self) -> ActionReceipt:
        return self.open().click_operation_siren_storage_back()

    def operation_siren_storage_detail(self) -> Optional[Tuple[str, str, int]]:
        return self.open().operation_siren_storage_detail()

    def click_operation_siren_storage_detail_close(self) -> ActionReceipt:
        return self.open().click_operation_siren_storage_detail_close()

    def operation_siren_coordinate_checkout_allowed(self) -> bool:
        return self.open().operation_siren_coordinate_checkout_allowed()

    def click_operation_siren_storage_detail_checkout(self) -> ActionReceipt:
        return self.open().click_operation_siren_storage_detail_checkout()

    def operation_siren_storage_checkout_prompt_visible(self) -> bool:
        return self.open().operation_siren_storage_checkout_prompt_visible()

    def click_operation_siren_storage_checkout_confirm(self) -> ActionReceipt:
        return self.open().click_operation_siren_storage_checkout_confirm()

    def operation_siren_map_exit_prompt_visible(self) -> bool:
        return self.open().operation_siren_map_exit_prompt_visible()

    def click_operation_siren_map_exit_confirm(self) -> ActionReceipt:
        return self.open().click_operation_siren_map_exit_confirm()

    def try_click_operation_siren_map_exit_confirm(
        self,
    ) -> Optional[ActionReceipt]:
        return self.open().try_click_operation_siren_map_exit_confirm()

    def operation_siren_globe_port_projection(self, zone_id: int):
        return self.open().operation_siren_globe_port_projection(zone_id)

    def operation_siren_globe_drag_owned(self, start, end):
        return self.open().operation_siren_globe_drag_owned(start,end)

    def operation_siren_globe_drag_candidate(self, start, end, *, box):
        return self.open().operation_siren_globe_drag_candidate(start, end, box=box)

    def operation_siren_globe_map_projection(self, area_pos):
        return self.open().operation_siren_globe_map_projection(area_pos)

    def click_operation_siren_globe_map_zone(self, expected_zone_name, area_pos):
        # Native projection/focus follows a swipe or a passive wait. Refresh
        # its input lease before recomputing the full current zone proof;
        # never dispatch from the invalidated navigation screenshot.
        self.refresh_frame()
        from ...oracle.errors import SemanticFileZoneOverlay
        from .contracts import AlasSemanticActionDeferred
        try:
            return self.open().click_operation_siren_globe_map_zone(expected_zone_name, area_pos)
        except SemanticFileZoneOverlay as exc:
            if current_semantic_task() != 'opsi_stronghold':
                raise
            raise AlasSemanticActionDeferred(str(exc)) from exc

    def click_operation_siren_globe_port(self, expected_zone_name: str, zone_id: int, *, native_mask=False) -> ActionReceipt:
        if native_mask:
            return self.open().click_operation_siren_globe_port(expected_zone_name, zone_id, native_mask=True)
        return self.open().click_operation_siren_globe_port(expected_zone_name, zone_id)

    def click_operation_siren_globe_zone(
        self, expected_zone_name: str, point: Tuple[float, float]
    ) -> ActionReceipt:
        return self.open().click_operation_siren_globe_zone(
            expected_zone_name, point
        )

    def click_operation_siren_globe_zone_switch(self) -> ActionReceipt:
        return self.open().click_operation_siren_globe_zone_switch()

    def operation_siren_globe_zone_types(self) -> Tuple[str, ...]:
        return self.open().operation_siren_globe_zone_types()

    def click_operation_siren_globe_zone_type(
        self, expected_type: str
    ) -> ActionReceipt:
        return self.open().click_operation_siren_globe_zone_type(expected_type)

    def operation_siren_need_repair(self) -> Tuple[bool, ...]:
        return self.open().operation_siren_need_repair()

    def operation_siren_action_point_state(
        self,
    ) -> OperationSirenActionPointState:
        return self.open().operation_siren_action_point_state()

    def operation_siren_action_point_visible(self) -> bool:
        return self.open().operation_siren_action_point_visible()

    def click_operation_siren_action_point_open(self) -> ActionReceipt:
        self.refresh_frame()
        adapter = self.open()
        with adapter.prepared_input_frame(adapter._require_frame_observation_oracle):
            receipt = adapter.click_operation_siren_action_point_open()
        # A slowly mounting panel can retain its previous resource button.
        # Use the original observation window without submitting that edge again.
        for _ in range(48):
            time.sleep(0.25)
            self.refresh_frame()
            frame = self.open()._require_frame_observation_oracle()
            if frame.read_state().generation <= receipt.generation:
                continue
            try:
                frame.operation_siren_action_point_state()
            except SemanticGateClosed:
                continue
            return receipt
        raise SemanticGateClosed("operation siren action point panel did not open after one input")

    def click_operation_siren_action_point_item(
        self, item_index: int
    ) -> ActionReceipt:
        return self.open().click_operation_siren_action_point_item(item_index)

    def click_operation_siren_action_point_control(
        self, use: bool
    ) -> ActionReceipt:
        self.refresh_frame()
        adapter = self.open()
        with adapter.prepared_input_frame(adapter._require_frame_observation_oracle):
            receipt = adapter.click_operation_siren_action_point_control(use)
        if use:
            self.refresh_frame()
            return receipt
        for _ in range(16):
            time.sleep(0.25)
            self.refresh_frame()
            adapter = self.open()
            frame = adapter._require_frame_observation_oracle()
            if (frame.read_state().generation <= receipt.generation
                    or frame.operation_siren_action_point_visible()):
                continue
            if frame.operation_siren_local_map_visible():
                if adapter._operation_siren_map_ready(frame):
                    return receipt
            elif frame.operation_siren_globe_visible():
                return receipt
        raise SemanticGateClosed("operation siren action point panel did not close")

    def operation_siren_action_point_use_allowed(self) -> bool:
        return self.open().operation_siren_action_point_use_allowed()

    def operation_siren_port_repair_cost(self) -> Optional[int]:
        return self.open().operation_siren_port_repair_cost()

    def click_operation_siren_port_repair(
        self, confirm: bool
    ) -> ActionReceipt:
        return self.open().click_operation_siren_port_repair(confirm)

    def operation_siren_port_repair_allowed(self) -> bool:
        return self.open().operation_siren_port_repair_allowed()

    def operation_siren_low_resolve_visible(self) -> bool:
        return self.open().operation_siren_low_resolve_visible()

    def begin_operation_siren_globe_swipe_vector(
        self, vector: Any, **kwargs: Any
    ) -> _OperationSirenGlobeSwipeIntent:
        return self.open().begin_operation_siren_globe_swipe_vector(
            vector, **kwargs
        )

    def end_operation_siren_globe_swipe_vector(
        self, intent: _OperationSirenGlobeSwipeIntent
    ) -> None:
        self.open().end_operation_siren_globe_swipe_vector(intent)
