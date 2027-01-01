"""Meta for the typed ALAS boundary."""

from __future__ import annotations

from typing import Tuple
import time
from ...oracle.errors import PrecombatBackOffscreen
from ...semantic_oracle import (
    ActionReceipt,
    MetaAssistState,
    MetaCurrentDetailState,
    MetaEntranceState,
    SemanticGateClosed,
    SemanticOracle,
)
from .dispatch_result import UNHANDLED
from .contracts import AlasSemanticUnmapped
from .resources import REWARD_RESOURCE_FIELDS


class MetaAdapterPorts:
    """Meta ports on the shared adapter context."""

    def _remember_meta_reward_close(self, receipt):
        self._meta_reward_close_receipt = receipt
        self._meta_reward_close_count = getattr(self._live_oracle, 'input_dispatch_count', None)
        self._meta_reward_close_until = time.monotonic() + 12

    def _ack_meta_reward_return(self, reader, *, sync_only=False):
        """Consume an existing close only on a newer, uncovered META destination."""
        prior = self._meta_reward_close_receipt
        if prior is None or not (self._meta_assist_active or self._meta_beacon_active):
            return None
        count = self._meta_reward_close_count
        if count is not None and (self._live_oracle.input_dispatch_count != count
                                  or time.monotonic() > self._meta_reward_close_until):
            self._meta_reward_close_receipt = None
            return None
        if (reader.observation_target_present('reward/award-info/close')
                or reader.observation_target_present('reward/award-info1/close')):
            return None
        state = reader.read_state()
        if state.generation <= prior.generation:
            return None
        # After AwardInfo closes, the client briefly remounts the sync
        # page under Loading before it publishes the duplicate ship.
        loading = 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)'
        dossier = None
        for _ in range(24):
            if not any(b.active_in_hierarchy and b.path == loading for b in getattr(state, 'buttons', ())):
                break
            if (count is None
                    or {b.blocker_id for b in reader._blocking_rules(state, 'meta/character/rewards')} != {'loading'}):
                return None
            if self._meta_beacon_active and reader.observation_target_present('meta/dossier/sync/back'):
                key = reader.claimed_dossier_key(state, reader.read_ui_state())
                if not key or (dossier is not None and key != dossier):
                    raise SemanticGateClosed('META dossier changed while closing rewards')
                dossier = key
            elif dossier is not None or not reader.meta_character_sync_page_visible():
                return None
            time.sleep(.15)
            reader = self._fresh_input_oracle()
            current = reader.read_state()
            if (self._live_oracle.input_dispatch_count != count or time.monotonic() > self._meta_reward_close_until
                    or current.generation < state.generation
                    or reader.observation_target_present('reward/award-info/close')
                    or reader.observation_target_present('reward/award-info1/close')):
                return None
            state = current
        else:
            raise SemanticGateClosed('META reward transition did not settle')
        if (dossier is not None
                and (reader.claimed_dossier_key(state, reader.read_ui_state()) != dossier
                     or reader._blocking_rules(state, 'meta/dossier/sync/rewards'))):
            raise SemanticGateClosed('META dossier reward return is not proven')
        if any(b.active_in_hierarchy and '/NewShipUI(Clone)/' in b.path for b in getattr(state, 'buttons', ())):
            if count is None or not reader.completed_meta_repeat(state, reader.read_ui_state()):
                raise SemanticGateClosed('META acquisition after reward is not proven')
        elif dossier is not None:
            if reader.meta_dossier_sync_reward_available():
                raise SemanticGateClosed('META dossier reward is still pending')
        elif getattr(reader, 'meta_character_sync_page_visible', lambda: False)():
            _, eligible, claimed = reader.meta_character_sync_rewards()
            if sync_only and (not eligible or eligible != claimed):
                return None
        elif sync_only:
            return None
        elif not reader.meta_page_visible():
            if (getattr(getattr(reader, 'fingerprint', None), 'package', None)
                    != 'com.YoStarEN.AzurLane' or not reader.meta_character_page_visible()):
                return None
            reader.meta_character_pending_sync()
        self._package_gate()
        self._meta_reward_close_receipt = None
        return prior

    def begin_meta_assist(self) -> None:
        self._package_gate()
        self._meta_assist_active = True

    def end_meta_assist(self) -> None:
        self._meta_assist_active = False
        self._meta_assist_return_probe = None
        self._meta_reward_close_receipt = None
        self._operation_siren_combat_active = False
        self._meta_precombat_start_receipt = None
        self._meta_precombat_start_until = 0.0
        self._meta_precombat_back_receipt = None
        self._meta_precombat_back_until = 0.0
        self._meta_assist_entry_receipt = None
        self._meta_assist_entry_until = 0.0

    def complete_meta_assist_combat(self) -> None:
        self._package_gate()
        summary = self.oracle.meta_assist_state()
        if (summary.remaining_attempts != 0 or self.oracle.daily_precombat_visible()
                or self.oracle.daily_combat_visible() or self.oracle.daily_battle_result_visible()):
            raise SemanticGateClosed('META assist combat has no proven exhausted return')
        self._operation_siren_combat_active = False
        self._meta_precombat_start_receipt = None
        self._meta_precombat_start_until = 0.0

    def click_meta_assist_entry(self) -> ActionReceipt:
        self._package_gate()
        prior = self._meta_assist_entry_receipt
        if (self._meta_assist_active and prior is not None
                and time.monotonic() <= self._meta_assist_entry_until
                and self.oracle.daily_precombat_visible()
                and self.oracle.read_state().generation > prior.generation):
            return prior
        receipt = self.oracle.click_meta_assist_start()
        if self._meta_assist_active:
            self._meta_assist_entry_receipt = receipt
            self._meta_assist_entry_until = time.monotonic() + 20.0
        return receipt

    def _open_dossier_sync(self) -> ActionReceipt:
        """An accepted navigation request cannot be another tap on the departing page."""
        self._package_gate()
        previous = self._meta_dossier_sync_open_receipt
        if previous is None:
            receipt, progress = self._fresh_input_oracle().open_meta_dossier_progress()
            self._meta_dossier_sync_open_receipt = receipt
            self._meta_sync_expected = (progress, self._live_oracle.input_dispatch_count,
                                        time.monotonic() + 12)
            return receipt

        # DossierReward checks DOSSIER_LIST before checking arrival. The old
        # list may still be present on the next ALAS frame, then unmount
        # between that check and this input request. Only observe from here.
        progress, sent, until = self._meta_sync_expected
        while time.monotonic() <= until:
            reader = self._fresh_input_oracle()
            state, ui = reader._coherent_image_input_states()
            if (self._live_oracle.input_dispatch_count != sent or not self._meta_beacon_active
                    or state.generation <= previous.generation or state.generation != ui.generation
                    or ui.skipped_count or ui.snapshot.get('text_truncated') is not False
                    or reader._foreground_component() != reader.fingerprint.component):
                raise SemanticGateClosed('META dossier sync request is stale or no longer owned')
            blockers = {r.blocker_id for r in reader._blocking_rules(state, 'ui/absence-probe')}
            if blockers and blockers != {'loading'}:
                raise SemanticGateClosed('META dossier sync arrival is obstructed')
            if not blockers:
                if reader.observation_target_present('meta/dossier/sync/back'):
                    if (reader.observation_target_present('meta/dossier/sync/open')
                            or reader.meta_dossier_progress() != progress):
                        raise SemanticGateClosed('META dossier sync selection changed during entry')
                    self._package_gate()
                    self._meta_dossier_sync_open_receipt = None
                    return previous
                _, button, current = reader.meta_dossier_sync_entry()
                if (button.path != previous.path or button.bounds != previous.bounds
                        or current != progress):
                    raise SemanticGateClosed('META dossier entry changed after dispatch')
            time.sleep(.12)
        raise SemanticGateClosed('META dossier sync arrival not observed, entry was not repeated')

    def begin_meta_beacon(self) -> None:
        """Own one complete META beacon task until its explicit finally block."""

        self._package_gate()
        self._meta_beacon_active = True
        self._meta_dossier_sync_open_receipt = self._meta_sync_expected = None
        self._meta_current_create_handoff = None

    def end_meta_beacon(self) -> None:
        self._meta_beacon_active = False
        self._meta_current_create_handoff = None
        self._meta_dossier_sync_open_receipt = self._meta_sync_expected = None
        self._meta_reward_close_receipt = None
        self._meta_precombat_start_receipt = None
        self._meta_precombat_start_until = 0.0

    def meta_beacon_active(self) -> bool:
        return self._meta_beacon_active

    def click_meta_beacon_sortie_confirm(self) -> ActionReceipt:
        self._package_gate()
        if not self._meta_beacon_active:
            raise SemanticGateClosed("META beacon task owner is absent")
        receipt = self.oracle.click_meta_assist_sortie(True)
        self._operation_siren_combat_active = True
        return receipt

    def meta_entrance_state(self) -> MetaEntranceState:
        self._package_gate()
        return self.oracle.meta_entrance_state()

    def meta_page_visible(self) -> bool:
        self._package_gate()
        return self.oracle.meta_page_visible()

    def meta_assist_state(self) -> MetaAssistState:
        self._package_gate()
        for attempt in range(5):
            try:
                return self.oracle.meta_assist_state()
            except SemanticGateClosed as exc:
                if str(exc) != 'META assist snapshots are not coherent' or attempt == 4:
                    raise
                time.sleep(.05)

    def click_meta_assist_next_candidate(
        self, *, expected_index: int, expected_level: int
    ) -> ActionReceipt:
        self._package_gate()
        return self.oracle.click_meta_assist_next_candidate(
            expected_index=expected_index,
            expected_level=expected_level,
        )

    def meta_current_empty_points(self) -> Tuple[int, int]:
        self._package_gate()
        return self._frame_or_live_observation_oracle().meta_current_empty_points()

    def _click_meta_current_create(self) -> ActionReceipt:
        """Submit one create input; native META polling owns its page change."""
        self._package_gate()
        reader = self._fresh_input_oracle()
        previous = self._meta_current_create_handoff
        if previous is not None and self.oracle.input_dispatch_count == previous[1]:
            state = reader.read_state()
            blockers = reader._blocking_rules(state, 'meta/home')
            if blockers and all(rule.blocker_id == 'loading' for rule in blockers):
                return previous[0]
            try:
                reader.meta_current_detail_state()
            except SemanticGateClosed:
                # The accepted create may still leave its exact empty page
                # mounted. Do not spend another beacon while ALAS polls it.
                reader.meta_current_empty_points(require_create=True)
            # This is the same accepted input, not another create or a claim
            # of task success. Unknown pages and blockers cannot reach here.
            return previous[0]
        receipt = reader.click_meta_current_create()
        self._meta_current_create_handoff = (receipt, self.oracle.input_dispatch_count)
        return receipt

    def meta_dossier_empty_points(self) -> Tuple[int, int]:
        self._package_gate()
        return self._frame_or_live_observation_oracle().meta_dossier_empty_points()

    def meta_current_detail_state(self) -> MetaCurrentDetailState:
        self._package_gate()
        return self.oracle.meta_current_detail_state()

    def meta_precombat_visible(self) -> bool:
        self._package_gate()
        return self.oracle.daily_precombat_visible()

    def click_meta_precombat_start(self) -> ActionReceipt:
        self._package_gate()
        if (self._meta_assist_active and self._meta_precombat_start_receipt is not None
                and time.monotonic() < self._meta_precombat_start_until):
            return self._meta_precombat_start_receipt
        prior = self._meta_precombat_start_receipt
        if (self._meta_beacon_active and prior is not None
                and time.monotonic() < self._meta_precombat_start_until):
            # The original loop can request start again from its prior frame
            # while the live UI has already accepted this sortie.
            deadline = self._meta_precombat_start_until
            while True:
                state = self.oracle.read_state()
                blockers = self.oracle._blocking_rules(state, 'daily/precombat/start')
                if state.generation > prior.generation and (
                        self.oracle.daily_combat_visible()
                        or getattr(self.oracle, 'daily_battle_loading_visible', lambda: False)()
                        or self.oracle.daily_battle_result_visible()
                        or self.oracle.meta_assist_sortie_prompt_visible()
                        or (blockers and all(b.blocker_id == 'loading' for b in blockers))):
                    return prior
                if time.monotonic() >= deadline:
                    break
                time.sleep(.1)
            raise SemanticGateClosed(
                'META sortie start did not reach a reviewed transition: '
                f'generation={state.generation}, start={prior.generation}, '
                f'blockers={[b.blocker_id for b in blockers]}'
            )
        if self._meta_assist_active:
            self._require_action_grant('meta.assist')
        if not self.oracle.meta_precombat_fleet_ready():
            raise SemanticGateClosed(
                "META precombat requires non-empty main and vanguard fleets"
            )
        operation = (self.oracle.click_meta_assist_precombat_start
                     if self._meta_assist_active else self.oracle.click_daily_precombat_start)
        if isinstance(self.oracle, SemanticOracle) and self._input_frame_refresher is not None:
            live_operation = operation
            operation = lambda: live_operation(input_frame=self._fresh_input_oracle)
        if self._meta_assist_active:
            receipt = self._dispatch_mutation('meta.assist', operation)
            self._meta_assist_return_probe = None
        else:
            receipt = operation()
        if self._meta_assist_active or self._meta_beacon_active:
            self._meta_precombat_start_receipt = receipt
            self._meta_precombat_start_until = time.monotonic() + 20.0
        self._operation_siren_combat_active = True
        return receipt

    def _click_assist_back_when_visible(self) -> ActionReceipt:
        reader = self._fresh_input_oracle()
        before = self.oracle.input_dispatch_count
        try:
            return reader.click_meta_assist_precombat_back()
        except PrecombatBackOffscreen:
            # An immutable reader cannot see the sliding bar move. Renew the
            # whole frame, without resending a Back or starting another assist.
            if self.oracle.input_dispatch_count != before:
                raise
            owner = reader.meta_assist_state()
            generation = reader.read_state().generation
            for _ in range(20):
                time.sleep(.1)
                reader = self._fresh_input_oracle()
                state = reader.read_state()
                if (self.oracle.input_dispatch_count != before or state.generation < generation
                        or reader.meta_assist_state() != owner):
                    raise SemanticGateClosed('META assist changed while waiting for the preparation bar')
                if state.generation == generation:
                    continue
                generation = state.generation
                try:
                    return reader.click_meta_assist_precombat_back()
                except PrecombatBackOffscreen:
                    if self.oracle.input_dispatch_count != before:
                        raise
            raise

    def click_meta_precombat_back(self) -> ActionReceipt:
        self._package_gate()
        receipt = (self._click_assist_back_when_visible()
                   if self._meta_assist_active else self.oracle.click_daily_precombat_back())
        if self._meta_assist_active:
            self._meta_precombat_back_receipt = receipt
            self._meta_precombat_back_until = time.monotonic() + 20.0
        if self._meta_beacon_active or self._meta_assist_active:
            # Both the dossier HP and the next assist candidate can appear
            # under a departing preparation bar. Do not borrow that old start.
            for _ in range(20):
                state = self._live_oracle.read_state()
                if (state.generation > receipt.generation
                        and not any(b.active_in_hierarchy and '/PreCombatUI(Clone)/' in b.path
                                    for b in state.buttons)):
                    return receipt
                time.sleep(.1)
            raise SemanticGateClosed("META 返回后战斗准备页仍未退出，未重复点击")
        return receipt

    def _assist_list_ready(self, name):
        """META may flash the list before restoring the previous preparation overlay."""
        reader = self.oracle
        state = reader.read_state()
        if any(b.active_in_hierarchy and ('/PreCombatUI(Clone)/' in b.path
                or b.path == 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)') for b in state.buttons):
            self._meta_assist_return_probe = None
            return False
        previous = self._meta_precombat_start_receipt
        if previous is None or name not in ('BEACON_MY', 'ASH_START'):
            return True
        if (state.generation <= previous.generation or reader.daily_battle_result_visible()
                or reader.daily_combat_visible() or reader._blocking_rules(state, 'meta/assist/start')):
            self._meta_assist_return_probe = None
            return False
        try:
            summary = reader.meta_assist_state()
        except SemanticGateClosed:
            if not getattr(reader, 'en_meta_empty_assist_list', lambda: False)():
                self._meta_assist_return_probe = None
                return False
            summary = None
        if (summary is not None and hasattr(previous, 'attempts_before')
                and (summary.attempt_capacity != previous.attempt_capacity
                     or summary.remaining_attempts != previous.attempts_before - 1)):
            self._meta_assist_return_probe = None
            return False
        key = (state.scene_handle, self._live_oracle.input_dispatch_count, summary)
        prior = self._meta_assist_return_probe
        now = time.monotonic()
        if prior is None or key != prior[0] or state.generation < prior[1]:
            self._meta_assist_return_probe = (key, state.generation, now)
            return False
        # Only a second advancing list after the transition can finish
        # expected_end. If PreCombatUI mounts, ALAS owns its BACK_ARROW.
        if state.generation == prior[1] or now - prior[2] < 0.8:
            return False
        self._meta_assist_return_probe = None
        self._meta_precombat_start_receipt = None
        self._meta_precombat_start_until = 0.0
        return True

    def _departing_meta_landing(self, frame):
        """Keep an accepted home transition out of the next task's popup probes."""
        prior = self._meta_home_receipt
        owner = getattr(prior, "landing_owner", ())
        if (not owner or prior.semantic_id != "meta/home" or self._login_flow.active
                or self._campaign_context is not None or frame.generation <= prior.generation
                or self.oracle.input_dispatch_count != self._meta_home_input_count):
            return False
        from ...oracle.meta import landing_owner
        from ...oracle.errors import SemanticNavigationPending

        reader = self._require_frame_observation_oracle()
        state = reader.read_state()
        if (state.generation != frame.generation or landing_owner(state) != owner
                or {b.blocker_id for b in reader._blocking_rules(state, "ui/absence-probe")} != {"meta-entrance"}
                or reader._blocking_rules(state, "meta/home")):
            return False
        target = reader._unique(state, "meta/home")
        ui = reader.read_ui_state()
        if (target.path != prior.path or target.bounds != prior.bounds or target.point != prior.point
                or target.raycast_top is not None or ui.generation != frame.generation
                or ui.skipped_count or ui.image_truncated or ui.snapshot.get("text_truncated") is not False
                or ui.snapshot.get("toggle_truncated") is not False or ui.snapshot.get("error_count") != 0):
            return False
        try:
            reader.meta_entrance_state()
        except SemanticGateClosed:
            return False
        if time.monotonic() > self._meta_home_until:
            raise SemanticNavigationPending("meta/home", prior, state.generation,
                                            "META entrance still present after Home; no repeated input")
        return True

    def _appear_meta(self, name, semantic_id):
        if (self._meta_assist_active and name in ('BEACON_MY', 'BEACON_LIST', 'ASH_SHOWDOWN', 'ASH_START')
                and not self._assist_list_ready(name)):
            return False
        if (name in ('GET_ITEMS_1', 'GET_ITEMS_2', 'GOTO_MAIN')
                and self._meta_home_receipt is not None
                and self.oracle.input_dispatch_count == self._meta_home_input_count
                and time.monotonic() <= self._meta_home_until):
            # Native ui_additional can probe rewards while the departing
            # dossier still owns Main's return animation. Only hide that
            # exact source, never an overlaid reward or another page.
            prior = self._meta_home_receipt
            state = self.oracle.read_state()
            sources = self.oracle._matches(state, 'meta/home')
            if (state.generation > prior.generation and len(sources) == 1
                    and sources[0].path == prior.path and self.oracle.meta_page_visible()
                    and all(r.blocker_id == 'meta-current-detail' for r in
                            self.oracle._blocking_rules(state, 'ui/absence-probe'))
                    and not self.oracle.award_info_page_visible()
                    and not self.oracle.new_ship_reward_page_visible()):
                return False
        if ((self._meta_beacon_active or self._meta_assist_active)
                and name in ('ASH_SHOWDOWN', 'BEACON_LIST', 'DOSSIER_LIST',
                             'HELP_ENTER', 'BEACON_REWARD', 'BATTLE_START',
                             'META_AUTO_CONFIRM', 'META_AUTO_ATTACK_START',
                             'META_AUTO_ATTACKING', 'META_AUTO_ATTACK_CONFIRM')):
            loading_probe_target = 'meta/home'
            if (name == 'META_AUTO_CONFIRM'
                    and self.oracle.observation_target_present('meta/dossier/auto/result/confirm')):
                # The completed result is itself a foreground blocker for
                # meta/home. Its reviewed confirm owns this passive probe.
                loading_probe_target = 'meta/dossier/auto/result/confirm'
            blockers = self.oracle._blocking_rules(
                self.oracle.read_state(), loading_probe_target)
            if blockers and all(rule.blocker_id == 'loading' for rule in blockers):
                # The original META loop must take its next screenshot before
                # classifying a detail page covered by the loading curtain.
                # META's own page markers allow meta/home; they protect other
                # tasks and must not turn this passive loading yield fatal.
                return False
        if ((self._meta_beacon_active or self._meta_assist_active)
                and name in ('ASH_SHOWDOWN', 'BEACON_LIST', 'DOSSIER_LIST',
                             'HELP_ENTER', 'BEACON_REWARD', 'BATTLE_START',
                             'META_AUTO_ATTACK_START', 'META_AUTO_ATTACKING',
                             'META_AUTO_ATTACK_CONFIRM')
                and (self.oracle.observation_target_present('meta/dossier/auto/result/confirm')
                     or any(rule.blocker_id == 'meta-dossier-auto-result'
                            for rule in self.oracle._blocking_rules(
                                self.oracle.read_state(), 'ui/absence-probe')))):
            # The original map-event handler owns this result before the
            # covered detail can classify a new challenge or claim rewards.
            # Its root can mount before the confirm child is published; the
            # full result reader still owns confirmation on a later frame.
            return False
        if (self._meta_beacon_active or self._meta_assist_active) and name == 'META_AUTO_CONFIRM':
            return self.oracle.meta_dossier_auto_result() is not None
        if self._meta_beacon_active and name in ('META_AUTO_ATTACK_START', 'META_AUTO_ATTACKING', 'META_AUTO_ATTACK_CONFIRM'):
            prompt = self.oracle.meta_dossier_auto_prompt() is not None
            summary = self.oracle.meta_dossier_detail_state(allow_auto_prompt=prompt)
            if summary.current_hp == 0 and summary.auto_sprite is None:
                return False
            if summary.auto_sprite == 'auto_01':
                return summary.current_hp > 0 and (name == 'META_AUTO_ATTACK_START'
                    or (name == 'META_AUTO_ATTACK_CONFIRM' and prompt))
            if summary.auto_sprite == 'auto_02':
                return name == 'META_AUTO_ATTACKING' and self.oracle.meta_dossier_auto_remaining_seconds() is not None
            if summary.auto_sprite != 'auto_03':
                raise AlasSemanticUnmapped('META dossier auto phase is unsupported: '+str(summary.auto_sprite))
            # The captured client tooltip proves auto_03 is locked until one
            # ordinary challenge completes. ALAS owns that challenge branch.
            return False
        if name == 'META_MENU_CHECK':
            return self.oracle.meta_character_menu_visible()
        if name == 'META_CHECK':
            return (self.oracle.meta_character_page_visible()
                    or self.oracle.meta_character_menu_visible())
        if name in ('SYNC_ENTER', 'SYNC_ENTER2', 'SYNC_REWARD_NOTICE', 'SYNC_TAP',
                    'META_REWARD_NOTICE', 'REWARD_ENTER'):
            if (self.oracle.award_info_page_visible()
                    or getattr(self.oracle, 'new_ship_reward_page_visible', lambda: False)()):
                return False
            if self.oracle.meta_character_sync_page_visible():
                _, eligible, claimed = self.oracle.meta_character_sync_rewards()
                if name == 'SYNC_REWARD_NOTICE':
                    return eligible > claimed
                return name == 'REWARD_ENTER' and eligible == claimed
            # These belong to MetaCharacterUI, never WorldBoss's reward preview.
            if self.oracle.meta_sync_progress_target() is not None:
                return name == 'SYNC_REWARD_NOTICE'
            self.oracle.meta_character_pending_sync()
            return name == 'SYNC_ENTER'
        if name == 'BEACON_MY':
            try:
                self.oracle.meta_assist_state()
                return True
            except SemanticGateClosed:
                return getattr(self.oracle, 'en_meta_empty_assist_list', lambda: False)()
        if semantic_id == 'meta/current/list' and getattr(self.oracle, 'meta_dossier_assist_visible', lambda: False)():
            return True
        if semantic_id == 'meta/dossier/list':
            if self.oracle.meta_dossier_detail_visible():
                return True
            try:
                self.oracle.meta_dossier_empty_points()
                return True
            except SemanticGateClosed:
                return False
        if semantic_id == "reward/meta/enter":
            return self.oracle.meta_entrance_available()
        if name in REWARD_RESOURCE_FIELDS:
            return self.oracle.reward_resource_available(
                REWARD_RESOURCE_FIELDS[name]
            )
        if semantic_id == 'meta/category/back':
            if not self.oracle.observation_target_present(semantic_id):
                return False
            self.oracle.meta_category_back_control()
            return True
        if semantic_id == "meta/page/back":
            try:
                self.oracle.meta_entrance_state()
                return True
            except SemanticGateClosed:
                return False
        if semantic_id in ("meta/current/open", "meta/dossier/open"):
            try:
                self.oracle.meta_entrance_state()
                return True
            except SemanticGateClosed:
                return False
        if semantic_id == "meta/current/list":
            try:
                self.oracle.meta_current_detail_state()
                return True
            except SemanticGateClosed:
                pass
            try:
                self.oracle.meta_current_empty_points()
                return True
            except SemanticGateClosed:
                return False
        if semantic_id == "meta/current/create":
            if self._meta_beacon_active:
                try:
                    self.oracle.meta_dossier_empty_points(require_create=True)
                    return True
                except SemanticGateClosed:
                    pass
            try:
                self.oracle.meta_current_empty_points(require_create=True)
                return True
            except SemanticGateClosed:
                return False
        if semantic_id == "meta/current/help":
            if self._meta_beacon_active and self.oracle.meta_dossier_detail_visible():
                return self.oracle.meta_dossier_detail_state(
                    allow_auto_prompt=self.oracle.meta_dossier_auto_prompt() is not None).current_hp > 0
            try:
                return self.oracle.meta_current_detail_state().current_hp > 0
            except SemanticGateClosed:
                return False
        if semantic_id == "meta/current/reward":
            if self._meta_beacon_active and self.oracle.meta_dossier_auto_prompt() is not None:
                return False
            if self._meta_beacon_active and self.oracle.meta_dossier_detail_visible():
                return self.oracle.meta_dossier_reward_visible()
            return self.oracle.meta_current_reward_visible()
        if semantic_id is not None and semantic_id.startswith("meta/help/"):
            return self.oracle.meta_help_visible()
        if semantic_id == "meta/assist/start":
            if self._meta_beacon_active and self.oracle.meta_dossier_detail_visible():
                return self.oracle.meta_dossier_detail_state().current_hp > 0
            try:
                self.oracle.meta_current_detail_state()
                return True
            except SemanticGateClosed:
                pass
            try:
                self.oracle.meta_assist_state()
                return True
            except SemanticGateClosed:
                return False
        return UNHANDLED
