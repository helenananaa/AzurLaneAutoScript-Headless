"""Dispatch actions for the typed ALAS boundary."""

from __future__ import annotations

import time
from ...oracle.surfaces import ObservationSurface
from ...semantic_oracle import (
    MissionDisposition,
    ResearchProjectStatus,
    SemanticGateClosed,
    SemanticTargetMissing,
)
from ...oracle.errors import SemanticInputBlocked, SemanticInputTargetMissing, SemanticTargetNotActionable
from .contracts import AlasSemanticActionDeferred, AlasSemanticUnmapped
from .dispatch_result import UNHANDLED
from .resources import (
    BUILD_VIRTUAL_RESOURCES,
    CAMPAIGN_CLICK_RESOURCES,
    CAMPAIGN_FLEET_BAR_PATTERN,
    COMMISSION_CLICK_RESOURCES,
    DORM_VIRTUAL_RESOURCES,
    MAIL_CLICK_RESOURCES,
    MISSION_CLICK_RESOURCES,
    RESEARCH_CLICK_RESOURCES,
    REWARD_RESOURCE_FIELDS,
    TACTICAL_VIRTUAL_RESOURCES,
)


class DispatchActionsPorts:
    """Dispatch actions ports on the shared adapter context."""

    def click_network_reconnect(self, confirm):
        """Submit only the exact reviewed reconnect target, then retain its transition."""
        self._package_gate()
        target = ('overlay/network-reconnect/confirm' if confirm
                  else 'overlay/network-reconnect/cancel')
        try:
            receipt = self.oracle.click(target)
        except SemanticInputTargetMissing as exc:
            prior = self._network_reconnect_receipt
            if (not confirm or exc.semantic_id != target or prior is None
                    or self.oracle.input_dispatch_count != self._network_reconnect_input_count
                    or time.monotonic() > self._network_reconnect_transition_until):
                raise
            reader = self._fresh_input_oracle()
            state = reader.read_state()
            if (state.generation <= prior.generation or state.generation < exc.generation
                    or any('/Msgbox(Clone)/' in b.path and b.active_in_hierarchy for b in state.buttons)
                    or reader.retained_commission_exp(state, allow_loading=True) is None):
                raise
            # The reconnect has already exposed the interrupted result. A
            # loading layer may still cover it. Do not touch the result here.
            self._network_reconnect_receipt = None
            return prior
        self._network_reconnect_transition_until = time.monotonic() + 20.0
        self._network_reconnect_input_count = self.oracle.input_dispatch_count if confirm else None
        self._network_reconnect_receipt = receipt if confirm else None
        if self._campaign_context is not None:
            self._campaign_context.passive_transition_until = time.monotonic() + 20.0
        return receipt

    def _click_main_tech(self):
        return self._click_main_ready('main/tech')

    def _main_tech_entry_completed(self, *, wait=False):
        receipt = self._main_tech_entry_receipt
        if receipt is None:
            return None
        deadline = time.monotonic() + (12.0 if wait else 0.0)
        while True:
            if (self.oracle.observation_target_present('research-menu/page/back')
                    and self.oracle.enabled('research-menu/page/back')
                    and self.oracle.read_state().generation > receipt.generation):
                return receipt
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.2)

    def _main_storage_entry_completed(self, *, wait=False):
        receipt = self._main_storage_entry_receipt
        if receipt is None:
            return None
        oracle = self._live_oracle
        submitted = self._main_storage_entry_inputs
        if submitted is not None and oracle.input_dispatch_count != submitted:
            # A later operation, e.g. leaving the depot, owns a new visit.
            self._main_storage_entry_receipt = self._main_storage_entry_inputs = None
            return None
        deadline = time.monotonic() + (12.0 if wait else 0.0)
        state = None
        while True:
            # ALAS can retain the departing main screenshot after entry. Its
            # completed receipt belongs to a fresh destination observation.
            reader = getattr(oracle, '_storage_page_snapshot', None)
            if reader is not None:
                state, tabs = reader()
                if submitted is not None and oracle.input_dispatch_count != submitted:
                    raise SemanticGateClosed('depot navigation was interrupted by another input')
                if tabs is not None and state.generation > receipt.generation:
                    return receipt
            if time.monotonic() >= deadline:
                if wait and submitted is not None:
                    # The default and white Main pages can offer the same
                    # action during exit. Never repeat it on a timeout.
                    if (state is not None and state.generation > receipt.generation
                            and not oracle._blocking_rules(state, 'main/storage')
                            and oracle.main_page_visible() and oracle.enabled('main/storage')
                            and oracle.input_dispatch_count == submitted):
                        from ...oracle.errors import SemanticNavigationPending
                        proof = dict(generation=receipt.generation, source='home', destination='storage',
                                     observed_generation=state.generation)
                        raise SemanticNavigationPending('main/storage', proof, state.generation,
                                                        '仓库入口已点击，母港仍未切换，未重复点击')
                    raise SemanticGateClosed('depot navigation did not reach a verified page')
                return None
            time.sleep(0.2)

    def _click_main_ready(self, semantic_id):
        before_input = getattr(self.oracle, 'input_dispatch_count', 0)
        try:
            return self._fresh_input_oracle().click(semantic_id)
        except SemanticGateClosed as exc:
            prior = self._bulletin_close_handoff
            if (prior is not None and isinstance(exc, SemanticTargetNotActionable)
                    and exc.semantic_id == semantic_id
                    and self.oracle.input_dispatch_count == before_input == prior[1]
                    and time.monotonic() <= prior[2]):
                # A bulletin can reveal the return manual between page
                # classification and input. Keep the accepted close as the
                # only action. The next native scan owns the manual's Back.
                reader = self._fresh_input_oracle()
                state = reader.read_state()
                if (state.generation > prior[0].generation and state.generation >= exc.generation
                        and reader.enabled('login/return-info/back')
                        and not reader._blocking_rules(state, 'ui/absence-probe')):
                    self._bulletin_close_handoff = None
                    return prior[0]
            bulletin_loading = (
                ((semantic_id == 'main/battle' and self._main_battle_transition_receipt is None)
                 or (semantic_id == 'main/more' and self._main_more_entry_receipt is None))
                and isinstance(exc, SemanticInputBlocked)
                and set(exc.blockers) == {'loading', 'bulletin'})
            if semantic_id == 'main/guild' or bulletin_loading:
                # Main can be published just before Loading on a return
                # from Meowfficer or while the login bulletin is mounting.
                if (not isinstance(exc, SemanticInputBlocked)
                        or exc.semantic_id != semantic_id
                        or (not bulletin_loading and exc.blockers != ('loading',))
                        or (semantic_id == 'main/guild' and self._main_guild_entry_receipt is not None
                            and time.monotonic() <= self._main_guild_entry_until)):
                    raise
                deadline = time.monotonic() + 12.0
                while time.monotonic() < deadline:
                    if self.oracle.input_dispatch_count != before_input:
                        raise
                    time.sleep(0.2)
                    reader = self._fresh_input_oracle()
                    state = reader.read_state()
                    blockers = tuple(r.blocker_id for r in reader._blocking_rules(state, semantic_id))
                    if (self.oracle.input_dispatch_count != before_input or not reader.main_page_visible()
                            or not set(blockers).issubset(exc.blockers)):
                        raise
                    if (bulletin_loading and blockers == ('bulletin',)
                            and state.generation > exc.generation
                            and reader.enabled('overlay/bulletin/close')):
                        # ALAS ui_goto already handles a bulletin alone. Yield
                        # the newer blocker without ever pressing its underlay.
                        raise SemanticInputBlocked(semantic_id, state.generation, blockers) from exc
                    if not blockers and state.generation > exc.generation:
                        return reader.click(semantic_id)
                raise
            if semantic_id == 'main/storage' and self._main_storage_entry_receipt is not None:
                completed = self._main_storage_entry_completed(wait=True)
                if completed is not None:
                    return completed
            if semantic_id == 'main/tech' and self._main_tech_entry_receipt is not None:
                # Its accepted entry owns destination mounting, not another
                # attempt to make the departing Main source actionable.
                raise
            if semantic_id == 'main/live' and self._main_live_entry_receipt is not None:
                # Existing live-menu submission owns its destination checks.
                # Do not wait for or resubmit the departing source control.
                raise
            if (semantic_id == 'main/shop' and self._main_shop_transition_receipt is not None
                    and time.monotonic() <= self._main_shop_transition_until):
                # An accepted Shop entry already owns this transition.
                raise
            if (semantic_id == 'main/more' and self._main_more_entry_receipt is not None
                    and time.monotonic() <= self._main_more_entry_until):
                # A submitted sidebar entry has its own destination receipt
                # checks below. Waiting for the covered source again would
                # consume that transition window and risk another toggle.
                raise
            if (str(exc) != 'semantic target is not actionable'
                    or getattr(self.oracle, 'input_dispatch_count', 0) != before_input
                    or not self.oracle.main_page_visible()):
                raise
            # The home return can expose Main before its bottom controls regain
            # raycasts. Await fresh actionability; the ordinary click still owns
            # every input check, and no input is repeated after dispatch.
            deadline = time.monotonic() + 12.0
            while time.monotonic() < deadline:
                if not self.oracle.main_page_visible():
                    raise exc
                if self.oracle.enabled(semantic_id):
                    # Mounting may outlive the offered screenshot. Reacquire
                    # before final proof; never reuse an expired input lease.
                    return self._fresh_input_oracle().click(semantic_id)
                time.sleep(0.2)
            raise

    def _submit_storage_box_effect(self, operation, capability, quantity):
        """An opened box and a disassembly are separate effects, even on lost replies."""
        if self._storage_box_uncertain:
            raise SemanticGateClosed('storage box submission outcome is uncertain')
        before = self.oracle.input_dispatch_count
        try:
            if not self._action_ledger.in_native_task:
                return operation()
            if capability == 'storage.box_use':
                return self._dispatch_mutation('storage.box_use', operation, units=quantity)
            if capability == 'storage.disassemble':
                return self._dispatch_mutation('storage.disassemble', operation, units=quantity)
            raise SemanticGateClosed('unknown storage box operation')
        except Exception:
            if self.oracle.input_dispatch_count != before:
                self._storage_box_uncertain = True
            raise

    def _close_storage_box_reward(self):
        """ALAS dismisses the pack award before selection and the coin award after disassembly."""
        from ...oracle.en_inventory import EN, native_schedule

        target = 'reward/award-info/close'
        reader = self._fresh_input_oracle()
        if reader.fingerprint.package != EN:
            return reader.click(target)
        destroy = self._storage_box_destroy_receipt
        source = destroy or self._storage_box_use_receipt
        expected = 'storage/box/equipment/confirm' if destroy else 'storage/box/amount/confirm'
        count = self._storage_box_dispatches
        if (not native_schedule() or not self._action_ledger.in_native_task
                or not self._storage_box_amount_key or self._storage_box_uncertain
                or self._storage_box_reward_receipt is not None
                or (destroy is None and self._storage_box_equipment_receipt is not None)
                or source.semantic_id != expected or reader.input_dispatch_count != count
                or reader.read_state().generation <= source.generation or not reader.enabled(target)):
            raise SemanticGateClosed('EN Tech Pack reward does not follow the owned operation')
        # Do not absorb unrelated inputs by copying the live counter. A lost
        # reply also consumes the dispatch and cannot rearm the same close.
        receipt = reader.click(target)
        if (receipt.semantic_id != target or receipt.generation <= source.generation
                or reader.input_dispatch_count != count + 1):
            raise SemanticGateClosed('EN Tech Pack reward close was not verified')
        self._storage_box_reward_receipt = receipt
        self._storage_box_dispatches = count + 1
        return receipt

    def _click_priority(self, name):
        if name == 'POPUP_CONFIRM_WHITE' and not self._login_flow.active:
            notice = self._ack_fleet_notice()
            if notice is not UNHANDLED:
                return notice
        if name in ('GOTO_MAIN', 'GOTO_MAIN_WHITE', 'RPG_HOME'):
            oracle = self._frame_or_live_observation_oracle()
            if getattr(oracle, 'gems_farming_formation_visible', lambda: False)():
                self._package_gate()
                return self._fresh_input_oracle().click_gems_farming_formation_back()
        if (name in ('POPUP_CONFIRM', 'POPUP_CANCEL')
                and (self._commission_context is None
                     or self._commission_context.flow_kind != 'tactical')):
            prior = self._orphan_tactical_prompt_probe
            self._orphan_tactical_prompt_probe = None
            reader = self._frame_or_live_observation_oracle()
            if getattr(reader, 'tactical_continue_prompt_text', lambda: None)() is not None:
                # The shared native popup handler is an acknowledgement alias.
                # This exact inherited prompt always uses its reviewed Cancel.
                fresh = self._fresh_input_oracle()
                if fresh.tactical_continue_prompt_text() is None:
                    return None
                return fresh.click('tactical/continue/cancel')
            if (prior is not None and self.oracle.input_dispatch_count == prior[1]
                    and reader.read_state().generation >= prior[0]):
                # A queued replacement can mount between the native positive
                # probe and click. Consume that one probe without any input;
                # never reinterpret it as an unrelated Msgbox confirmation.
                return None
        if name in ('POPUP_CONFIRM', 'POPUP_CONFIRM_UI_ADDITIONAL',
                    'POPUP_CONFIRM_WHITE', 'POPUP_CONFIRM_WHITE_UI_ADDITIONAL'):
            oracle = self._frame_or_live_observation_oracle()
            if getattr(oracle, 'operation_siren_adaptability_info_visible', lambda: False)():
                receipt = self._fresh_input_oracle().click_operation_siren_adaptability_info()
                self._operation_siren_adaptability_info_receipt = receipt
                return receipt
            previous = self._operation_siren_adaptability_info_receipt
            if (previous is not None and oracle.read_state().generation > previous.generation
                    and oracle.operation_siren_local_map_visible()
                    and not oracle._blocking_rules(oracle.read_state(), 'os/page/back')):
                # The source screenshot can outlive its accepted dismissal.
                # Consume this handoff once, without reinterpreting the shared
                # confirmation alias as a login or unrelated popup action.
                self._operation_siren_adaptability_info_receipt = None
                return None
        if name == 'GOTO_MAIN' and getattr(
                self._frame_or_live_observation_oracle(), 'operation_siren_order_panel_visible', lambda: False)():
            return self._fresh_input_oracle().click_operation_siren_order_back()
        if getattr(self, '_storage_box_use_receipt', None) is not None:
            if (name == 'MATERIAL_ENTER' and
                    self._frame_or_live_observation_oracle().storage_equipment_full_prompt() is not None):
                proof = self._storage_box_use_receipt
                if getattr(proof, 'semantic_id', None) != 'storage/box/amount/confirm':
                    raise SemanticGateClosed('equipment-full close has no owned box confirmation')
                receipt = self._fresh_input_oracle().click_storage_equipment_full_close(
                    confirmation_generation=proof.generation)
                # Input invalidates its immutable frame. The independent
                # live postcondition must never read that expired lease.
                self.oracle.verify_storage_equipment_full_closed(receipt)
                self._reset_storage_box()
                return receipt
            if name == 'MATERIAL_ENTER' and self._frame_or_live_observation_oracle().enabled('reward/award-info/close'):
                return self._close_storage_box_reward()
            if name == 'EQUIP_CONFIRM':
                if self._storage_box_equipment_receipt is not None or self._storage_box_destroy_receipt is not None:
                    raise SemanticGateClosed('storage box equipment selection already submitted')
                oracle = self._fresh_input_oracle()
                self._storage_box_equipment_observation(oracle)
                receipt = oracle._click_retirement_button('storage/box/equipment/confirm-selection',
                    'ResolveEquipmentUI(Clone)/main/ok_btn',
                    identity_text_suffix='ResolveEquipmentUI(Clone)/main/ok_btn/Image',
                    identity_text='确 定')
                self._storage_box_equipment_receipt = receipt
                self._storage_box_dispatches = oracle.input_dispatch_count
                return receipt
            if name == 'EQUIP_CONFIRM_2':
                if self._storage_box_destroy_receipt is not None:
                    raise SemanticGateClosed('storage box disassembly already submitted')
                selection = getattr(self, '_storage_box_equipment_receipt', None)
                if selection is None:
                    raise SemanticGateClosed('storage equipment confirmation has no owned selection')
                if self.oracle.fingerprint.package == 'com.YoStarEN.AzurLane':
                    from ...oracle.en_inventory import native_schedule
                    if (not native_schedule() or not self._action_ledger.in_native_task
                            or not self._storage_box_amount_key
                            or selection.semantic_id != 'storage/box/equipment/confirm-selection'
                            or self.oracle.input_dispatch_count != self._storage_box_dispatches):
                        raise SemanticGateClosed('EN Tech Pack selection was superseded')
                oracle = self._fresh_input_oracle()
                def destroy():
                    return oracle.click_storage_box_equipment_confirmation(
                        selection_generation=selection.generation)
                receipt = self._submit_storage_box_effect(
                    destroy, 'storage.disassemble', self._storage_box_use_quantity)
                self._storage_box_destroy_receipt = receipt
                self._storage_box_dispatches = oracle.input_dispatch_count
                self._storage_box_reward_receipt = None
                return receipt
        if getattr(self, '_storage_box_candidate', None) is not None and name in (
                'BOX_USE', 'BOX_AMOUNT_CONFIRM', 'AMOUNT_MINUS', 'AMOUNT_PLUS'):
            self._package_gate()
            if self._storage_box_uncertain:
                raise SemanticGateClosed('storage box submission outcome is uncertain')
            if self._storage_box_use_receipt is not None:
                raise SemanticGateClosed('storage box use already submitted')
            oracle = self._fresh_input_oracle()
            if name == 'BOX_USE':
                if self._storage_box_detail_receipt is not None:
                    raise SemanticGateClosed('storage box amount entry already submitted')
                detail = oracle.storage_box_detail()
                self._validate_storage_box_identity(detail)
                if detail.proof:
                    offer = self._storage_box_detail_offer
                    for attempt in range(6):
                        if (not offer or detail.proof != offer[1] or detail.generation < offer[0]):
                            raise SemanticGateClosed('EN Tech Pack details changed after ALAS inspected them')
                        if detail.generation > offer[0]:
                            break
                        time.sleep(.12)
                        oracle = self._fresh_input_oracle()
                        detail = oracle.storage_box_detail()
                        self._validate_storage_box_identity(detail)
                    else:
                        raise SemanticGateClosed('EN Tech Pack info has not advanced')
                receipt = oracle.click_storage_box_detail('use', expected_name=detail.name,
                    expected_rarity=detail.rarity, inspected=detail.proof)
                self._storage_box_detail_receipt = receipt
                self._storage_box_dispatches = oracle.input_dispatch_count
                return receipt
            amount = oracle.storage_box_amount()
            self._validate_storage_box_identity(amount)
            action = {'BOX_AMOUNT_CONFIRM': 'confirm', 'AMOUNT_MINUS': 'minus', 'AMOUNT_PLUS': 'plus'}[name]
            previous = self._storage_box_adjustment
            if previous is not None:
                change = 1 if previous.semantic_id == 'storage/box/amount/plus' else -1
                if (amount.generation <= previous.generation or amount.name != previous.item_name
                        or amount.quantity != previous.quantity + change):
                    raise SemanticGateClosed('storage box adjustment has not reached the expected quantity')
            if action == 'confirm' and self._storage_box_inspection is not None:
                # ALAS reads the quantity again after its last adjustment.
                # A later frame cannot silently replace that selection.
                if self._storage_box_amount_observed != (amount.name, amount.quantity):
                    raise SemanticGateClosed('storage box quantity changed after native selection')
            requested = self._storage_box_candidate.requested
            if (action == 'confirm' and requested is not None
                    and (type(requested) is not int or not 0 < amount.quantity <= requested)):
                raise SemanticGateClosed('storage box quantity exceeds the remaining native request')
            if amount.proof:
                if (self._storage_box_amount_key != amount.proof[:-1]
                        or action == 'plus' and amount.quantity >= requested
                        or action == 'minus' and amount.quantity <= requested):
                    raise SemanticGateClosed('EN Tech Pack adjustment does not match native selection')
            def submit():
                return oracle.click_storage_box_amount(action, expected_name=amount.name,
                    expected_rarity=amount.rarity, expected_quantity=amount.quantity, inspected=amount.proof)
            if action == 'confirm':
                receipt = self._submit_storage_box_effect(submit, 'storage.box_use', amount.quantity)
            else:
                receipt = submit()
            if action == 'confirm':
                self._storage_box_use_receipt = receipt
                self._storage_box_use_quantity = amount.quantity
            else:
                self._storage_box_adjustment = receipt
                self._storage_box_amount_observed = None
            self._storage_box_dispatches = oracle.input_dispatch_count
            return receipt
        if name == 'GOTO_MAIN' and getattr(self._frame_or_live_observation_oracle(), 'storage_page_visible', lambda: False)():
            self._package_gate()
            return self._fresh_input_oracle().click_storage_page_back()
        if name == 'MATERIAL_ENTER' and getattr(self._frame_or_live_observation_oracle(), 'storage_page_visible', lambda: False)():
            self._package_gate()
            return self._fresh_input_oracle().click_storage_material_tab()
        if name == 'EQUIPMENT_ENTER' and self._frame_or_live_observation_oracle().storage_page_visible():
            self._package_gate()
            return self._fresh_input_oracle().click_storage_equipment_tab()
        if name.startswith('FILTER_RARITY_'):
            self._package_gate()
            parts = name.split('_')
            if len(parts) != 4 or parts[-1] != '0' or parts[-2] not in ('0','1','2','3','4','5'):
                raise SemanticGateClosed('equipment rarity alias is not reviewed')
            return self._fresh_input_oracle().click_storage_equipment_filter_option(int(parts[-2]))
        if name in ('DISASSEMBLE','DISASSEMBLE_CANCEL','EQUIPMENT_FILTER',
                    'EQUIPMENT_FILTER_CONFIRM','EQUIPMENT_FILTER_CANCEL'):
            self._package_gate()
            return self._fresh_input_oracle().click_storage_equipment_control(name)
        if (name in ('POPUP_CONFIRM_WHITE', 'POPUP_CONFIRM_WHITE_UI_ADDITIONAL')
                and getattr(self.oracle, 'campaign_timeout_prompt_visible', lambda: False)()):
            self._package_gate()
            receipt = self.oracle.click('campaign/map-timeout/confirm')
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline:
                state = self.oracle.read_state()
                if (state.generation > receipt.generation
                        and not any(b.active_in_hierarchy and b.active_and_enabled
                                    and ('/LevelGrid/' in b.path or '/LevelStageView(Clone)/' in b.path)
                                    for b in state.buttons)):
                    try:
                        if self.oracle.campaign_page_is_normal() or self.oracle.campaign_menu_is_entry():
                            self._package_gate()
                            return receipt
                    except SemanticGateClosed:
                        pass
                time.sleep(.1)
            raise SemanticGateClosed('expired campaign acknowledgement did not return to selection')
        if (name == 'GOTO_MAIN' and not self._login_flow.active
                and self._dorm_context is None
                and any(self._frame_or_live_observation_oracle().observation_target_present(target) for target in (
                    'dorm/feed/shop/cancel', 'dorm/feed/close'))):
            oracle = self._fresh_input_oracle()
            target = self._inherited_dorm_overlay_return(oracle)
            # Reacquire the normal final input frame; the existing reviewed
            # close enforces package/PID, freshness, ambiguity and blockers.
            if target is not None:
                return oracle.click(target)
        if name == 'MAP_PREPARATION_CANCEL':
            oracle = self._frame_or_live_observation_oracle()
            if self._inherited_exercise_precombat(oracle):
                self._package_gate()
                receipt = self.oracle.click_daily_precombat_back()
                deadline = time.monotonic() + 12.0
                while True:
                    state = self.oracle.read_state()
                    if (state.generation > receipt.generation
                            and not self.oracle.daily_precombat_visible()
                            and self.oracle.exercise_page_visible()
                            and not self.oracle._blocking_rules(state, 'exercise/page/home')):
                        return receipt
                    if time.monotonic() >= deadline:
                        raise SemanticGateClosed('inherited Exercise preparation cancel postcondition unavailable')
                    time.sleep(.1)
        if (name == 'GET_SHIP' and not self._login_flow.active
                and self._build_context is None and self._mission_context is None):
            # Acknowledging an already displayed ordinary acquisition is not
            # a new claim by the task that inherited it. Owned build/mission
            # flows retain their receipts and mutation accounting.
            self._package_gate()
            if not self.oracle.new_ship_reward_visible():
                raise SemanticGateClosed('reviewed inherited ship reward popup is absent')
            # NewShipLayer can ignore a click until its background is loaded.
            # Return the accepted input to ALAS' GET_SHIP loop, which owns the
            # next screenshot, subsequent acknowledgement and page completion.
            return self.oracle.click('reward/new-ship/continue')
        if name == 'AUTO_SEARCH_REWARD':
            oracle = self._frame_or_live_observation_oracle()
            if oracle.observation_target_present('os/auto-search/reward/close'):
                self._package_gate()
                receipt = self._fresh_input_oracle().click('os/auto-search/reward/close')
                deadline = time.monotonic()+4.0
                while time.monotonic() < deadline:
                    state = self.oracle.read_state()
                    if (state.generation > receipt.generation and not any(
                            button.active_in_hierarchy and '/WorldAutoFightRewardUI(Clone)/' in '/'+button.path
                            for button in state.buttons)):
                        self._package_gate()
                        return receipt
                    time.sleep(.1)
                raise SemanticGateClosed('auto-search reward close postcondition was not observed; do not retry')
        if name in ('POPUP_CONFIRM', 'POPUP_CANCEL') and not self._login_flow.active:
            oracle = self._frame_or_live_observation_oracle()
            if getattr(oracle, 'operation_siren_energy_submission_prompt_visible', lambda: False)():
                self._package_gate()
                # The live oracle re-proves input and observes the newer
                # postcondition after the submitted frame is invalidated.
                return self.oracle.click_operation_siren_energy_submission(
                    confirm=name == 'POPUP_CONFIRM')
        if name == 'COIN' and self._minigame_context is not None:
            self._package_gate()
            oracle = self._fresh_input_oracle()
            before = oracle.minigame_coin_amount()
            receipt = oracle.click('game-room/free-coins')
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline:
                state = self.oracle.read_state()
                if (state.generation > receipt.generation
                        and self.oracle.game_room_page_visible()
                        and not any(rule.blocker_id != 'award-info' for rule in
                                    self.oracle._blocking_rules(state, 'ui/absence-probe'))
                        and not self.oracle.observation_target_present('game-room/free-coins')
                        and self.oracle.minigame_coin_amount() > before):
                    self._package_gate()
                    return receipt
                time.sleep(.1)
            raise SemanticGateClosed('free minigame coin claim was not proven; do not retry')
        if name == 'GOTO_MAIN':
            oracle = self._frame_or_live_observation_oracle()
            if (oracle.observation_target_present('minigame/new-year/back')
                    and oracle.new_year_challenge_result() is not None):
                self._package_gate()
                receipt = self._fresh_input_oracle().click_new_year_challenge_result_close()
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    if (self.oracle.read_state().generation > receipt.generation
                            and self.oracle.new_year_challenge_result() is None
                            and (self.oracle.new_year_challenge_home_visible()
                                 or self.oracle.game_room_page_visible())):
                        return receipt
                    time.sleep(.1)
                raise SemanticGateClosed('retained Fushun result did not close; inspect before retry')
        inherited_tactical_award = (
            self._commission_context is not None
            and self._commission_context.flow_kind == 'tactical'
            and self._commission_context.tactical_reward_receipt is None
        )
        if (name == 'GET_ITEMS_1' and self._mission_context is None
                and self._build_context is None and self._research_context is None
                and (self._commission_context is None or inherited_tactical_award)
                and not self.daily_execution_active()
                and not self._meta_beacon_active and not self._meta_assist_active):
            oracle = self._frame_or_live_observation_oracle()
            if (oracle.award_info_page_visible()
                    and oracle.enabled('reward/award-info/close')):
                self._package_gate()
                receipt = self._fresh_input_oracle().click('reward/award-info/close')
                if inherited_tactical_award:
                    # Closing an already-open ordinary award does not claim a
                    # Tactical reward. Keep that claim's ledger and receipt
                    # untouched; original ALAS owns the subsequent page scan.
                    deadline = time.monotonic() + 12.0
                    while time.monotonic() < deadline:
                        state = self.oracle.read_state()
                        if (state.generation > receipt.generation
                                and not self.oracle.observation_target_present('reward/award-info/close')):
                            return receipt
                        time.sleep(.1)
                    raise SemanticGateClosed('inherited tactical award close postcondition not observed; do not retry')
                return receipt
        if self._campaign_context is None and name == 'AUTO_SEARCH_MENU_EXIT':
            self._package_gate()
            if self.oracle.observation_target_present('reward/campaign-total/exit'):
                receipt = self._fresh_input_oracle().click('reward/campaign-total/exit')
                deadline = time.monotonic() + 20.0
                while time.monotonic() < deadline:
                    if (self.oracle.read_state().generation > receipt.generation
                            and not self.oracle.observation_target_present('reward/campaign-total/exit')
                            and (self.oracle.event_campaign_page_visible()
                                 or self.oracle.campaign_page_is_normal())):
                        return receipt
                    time.sleep(.1)
                raise SemanticGateClosed('inherited total reward did not return to stage; do not retry')
        if self._campaign_context is None and name in ('WITHDRAW', 'CAMPAIGN_WITHDRAW_CONFIRM'):
            self._package_gate()
            oracle = self._fresh_input_oracle()
            confirm = name == 'CAMPAIGN_WITHDRAW_CONFIRM'
            receipt_field = '_inherited_withdraw_' + ('confirm' if confirm else 'open') + '_receipt'
            if getattr(self, receipt_field, None) is not None:
                raise SemanticGateClosed('inherited withdrawal input already submitted')
            if (confirm and getattr(getattr(oracle, 'fingerprint', None), 'package', None)
                    == 'com.YoStarEN.AzurLane'):
                opened = self._inherited_withdraw_open_receipt
                if (opened is None or opened.semantic_id != 'campaign/map/withdraw/open'
                        or oracle.read_state().generation <= opened.generation):
                    raise SemanticGateClosed('EN withdrawal requires this task to open the prompt')
            if oracle.inherited_campaign_withdraw_control(confirm=confirm) is None:
                raise SemanticGateClosed('inherited withdrawal target is not actionable')
            receipt = oracle.click_campaign_withdraw(confirm=confirm)
            setattr(self, receipt_field, receipt)
            # Input invalidates its leased frame. Observe the postcondition
            # from fresh live state, never borrow the submitted input frame.
            deadline = time.monotonic() + 12.0
            while time.monotonic() < deadline:
                if (self._input_frame_refresher is not None
                        and self._frame_observation_oracle is not None):
                    self._input_frame_refresher()
                    oracle = self._require_frame_observation_oracle()
                else:
                    oracle = self.oracle
                post = oracle.read_state()
                if post.generation > receipt.generation:
                    if confirm:
                        map_mounted = any(b.active_in_hierarchy and b.active_and_enabled
                                          and b.path.startswith('LevelCamera/Canvas/UIMain/LevelGrid/')
                                          for b in post.buttons)
                        if not map_mounted and oracle.campaign_withdraw_control(confirm=True) is None:
                            return receipt
                    elif oracle.campaign_withdraw_control(confirm=True) is not None:
                        return receipt
                time.sleep(.1)
            raise SemanticGateClosed('inherited withdrawal postcondition not observed; do not retry')
        if name == 'MAP_PREPARATION_CANCEL' and self._campaign_context is None:
            self._package_gate()
            oracle = self._fresh_input_oracle()
            detail = getattr(oracle, 'inherited_event_map_preparation_state', lambda: None)()
            if detail is not None:
                return oracle.cancel_campaign_map_preparation(detail.stage_code)
        if name in ('POPUP_CONFIRM', 'POPUP_CANCEL'):
            if getattr(self.oracle, 'meta_skill_full_prompt_visible', lambda: False)():
                self._package_gate()
                return self.oracle.click_meta_skill_full_prompt(name == 'POPUP_CONFIRM')
        if (name in ('GOTO_MAIN', 'GAME_ROOM_GOTO_MAIN')
                and self.oracle.observation_target_present('game-room/back')
                and getattr(self.oracle, 'game_room_page_visible', lambda: False)()
                and self.oracle.observation_target_present('game-room/home')):
            self._package_gate()
            receipt = self._fresh_input_oracle().click('game-room/home')
            deadline = time.monotonic() + 12.0
            while time.monotonic() < deadline:
                state = self.oracle.read_state()
                if (state.generation > receipt.generation
                        and self.oracle.main_page_visible()
                        and not self.oracle._blocking_rules(state, 'ui/absence-probe')):
                    self._package_gate()
                    return receipt
                time.sleep(.1)
            raise SemanticGateClosed('game-room home return was not proven; inspect before retry')
        if name == 'DOSSIER_REWARD_RECEIVE':
            self._package_gate()
            entered = getattr(self, '_meta_sync_expected', None)
            if entered is not None:
                progress, sent, deadline = entered
                reader = self._fresh_input_oracle()
                if (not self._meta_beacon_active or self._live_oracle.input_dispatch_count != sent
                        or time.monotonic() > deadline or reader.meta_dossier_progress() != progress):
                    raise SemanticGateClosed('META dossier reward request changed since entering the list')
                return reader.click_meta_dossier_sync_rewards(observe_after=self._fresh_input_oracle)
            return self.oracle.click_meta_dossier_sync_rewards()
        if (name in ('CLICK_SAFE_AREA', 'GET_ITEMS_1', 'GET_ITEMS_2')
                and self._meta_reward_close_receipt is not None
                and (self._meta_beacon_active or self._meta_assist_active)):
            prior = self._ack_meta_reward_return(self._fresh_input_oracle())
            if prior is not None:
                return prior
        if self._meta_beacon_active and name == 'DOSSIER_REWARD_ENTER':
            return self._open_dossier_sync()
        if (self._meta_beacon_active or self._meta_assist_active) and name == 'META_AUTO_CONFIRM':
            self._package_gate()
            return self.oracle.click_meta_dossier_auto_result_confirm()
        if self._meta_beacon_active and name == 'META_AUTO_ATTACK_CONFIRM':
            self._package_gate()
            return self.oracle.click_meta_dossier_auto_confirm()
        if self._meta_beacon_active and name == 'META_AUTO_ATTACK_START':
            self._package_gate()
            return self.oracle.click_meta_dossier_auto_start()
        if (name in ('SYNC_ENTER', 'SYNC_ENTER2', 'SYNC_TAP')
                and getattr(self.oracle, 'meta_character_sync_page_visible', lambda: False)()):
            self._package_gate()
            return self.oracle.click_meta_character_sync_rewards()
        if name == 'SYNC_ENTER':
            self._package_gate()
            receipt = self._fresh_input_oracle().click_meta_sync_progress()
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                if self.oracle.read_state().generation > receipt.generation and (
                        self.oracle.meta_character_sync_page_visible()
                        or self.oracle.award_info_page_visible()
                        or self.oracle.meta_character_menu_visible()):
                    return receipt
                time.sleep(0.2)
            raise SemanticGateClosed('META unlock did not reach a known reward page')
        if (name in ('GET_ITEMS_1', 'GET_ITEMS_2', 'CLICK_SAFE_AREA')
                and (getattr(self.oracle, 'meta_character_sync_page_visible', lambda: False)()
                     or ((self._meta_assist_active or self._meta_beacon_active)
                         and self.oracle.award_info_page_visible()))):
            self._package_gate()
            target = self._award_close_target()
            if target is None:
                if (not self.oracle.exists('reward/award-info/close')
                        and not self.oracle.exists('reward/award-info1/close')):
                    # AwardInfo can disappear between the positive native
                    # probe and this final target check. Reacquire the whole
                    # sync page, never click the reward underneath it.
                    if self._meta_reward_close_receipt is not None:
                        prior = self._ack_meta_reward_return(self._fresh_input_oracle(), sync_only=True)
                        if prior is not None:
                            return prior
                    if getattr(self.oracle, 'meta_character_sync_page_visible', lambda: False)():
                        self.oracle.meta_character_sync_rewards()
                    raise SemanticTargetMissing('META reward popup has disappeared')
                raise SemanticGateClosed('META synchronization reward close is not actionable')
            receipt = self.oracle.click(target)
            if self._meta_assist_active or self._meta_beacon_active:
                self._remember_meta_reward_close(receipt)
            return receipt
        if (self._build_context is not None
                and name in ('GET_ITEMS_1', 'GET_ITEMS_2')):
            self._package_gate()
            target = self._award_close_target()
            if target is None:
                if (not self.oracle.exists('reward/award-info/close')
                        and not self.oracle.exists('reward/award-info1/close')):
                    # ui_page_main_popups probes both aliases in one ALAS
                    # frame. The first may already have closed the reward;
                    # the second must re-enter the original loop without a
                    # duplicate tap, once the exact queue is proven again.
                    self.oracle.build_queue_timers()
                    raise SemanticTargetMissing('construction reward popup has disappeared')
                raise SemanticGateClosed('construction reward close is not actionable')
            return self._close_build_award(target)
        if (name in ('GET_ITEMS_1', 'GET_ITEMS_2', 'GET_ITEMS_3')
                and self.oracle.award_info_page_visible()
                and self.oracle.exists('guild/report/close')):
            self._package_gate()
            target = self._award_close_target()
            if target is None:
                raise SemanticGateClosed('guild report reward close is not actionable')
            return self.oracle.click(target)
        if (not self._login_flow.active
                and name in ("POPUP_CONFIRM", "POPUP_CANCEL")
                and self.oracle.exists("research/progress/confirm")):
            self._package_gate()
            target = "research/progress/confirm" if name == "POPUP_CONFIRM" else "research/progress/cancel"
            receipt = self.oracle.click(target)
            self._research_progress_close_receipt = receipt
            self._research_progress_close_until = time.monotonic() + 5.0
            return receipt
        if (not self._login_flow.active and name in ('POPUP_CONFIRM','POPUP_CANCEL')
                and self._research_progress_close_receipt is not None
                and time.monotonic() <= self._research_progress_close_until):
            prior = self._research_progress_close_receipt
            state = self.oracle.read_state()
            if (state.generation > prior.generation and self.oracle.main_page_visible()
                    and not self.oracle._blocking_rules(state, 'ui/absence-probe')):
                # A native popup handler can repeat its leased observation
                # while this already submitted dismissal reaches Main.
                # Complete the prior receipt; do not route a second input to
                # the unrelated generic network-confirm mapping.
                self._package_gate()
                return prior
        if name == "RESET_FLEET_PREPARATION":
            self._package_gate()
            receipt = self.oracle.click_operation_siren_reset_fleet()
            self.begin_operation_siren_page_remount(20.0)
            return receipt
        if name == "RESET_TICKET_POPUP":
            self._package_gate()
            receipt = self.oracle.click_operation_siren_reset_ticket()
            self.begin_operation_siren_page_remount(20.0)
            return receipt
        if (name == "POPUP_CONFIRM"
                and self._frame_or_live_observation_oracle().observation_surface_present(ObservationSurface.RESET_SHOP)):
            # This only classifies a shared popup; its chosen input below
            # still validates the actual current message and button label.
            # A split live pair here must not interrupt another popup owner.
            self._package_gate()
            receipt = self.oracle.click_operation_siren_reset_shop()
            self.begin_operation_siren_page_remount(20.0)
            return receipt
        if (
            not self._login_flow.active
            and name in ("POPUP_CONFIRM", "POPUP_CANCEL")
        ):
            reconnect_target = (
                "overlay/network-reconnect/confirm"
                if name == "POPUP_CONFIRM"
                else "overlay/network-reconnect/cancel"
            )
            if self.oracle.enabled(reconnect_target):
                # NetworkDown is a global topmost overlay.  Resolve its exact
                # typed target before any task context interprets ALAS'
                # generic POPUP_* name as a task-local confirmation.
                return self.click_network_reconnect(name == 'POPUP_CONFIRM')
        if name in (
            "RETIRE_APPEAR_1",
            "RETIRE_APPEAR_2",
            "RETIRE_APPEAR_3",
        ) and self.dock_full_recovery_owned():
            if name == "RETIRE_APPEAR_2":
                raise SemanticGateClosed(
                    "campaign dock expansion is not authorized"
                )
            return self.click_campaign_dock_full_choice(
                "organize" if name == "RETIRE_APPEAR_1" else "enhance"
            )
        if self._meta_beacon_active and self.oracle.daily_precombat_visible():
            if name == "BATTLE_PREPARATION":
                return self.click_meta_precombat_start()
            if name == "BACK_ARROW":
                return self.click_meta_precombat_back()
        if self._login_flow.active and name == 'GET_SHIP':
            if not self.oracle.new_ship_reward_visible():
                raise SemanticGateClosed('reviewed login new-ship popup is absent')
            from ..en_restart import PACKAGE
            if getattr(getattr(self.oracle, 'fingerprint', None), 'package', None) == PACKAGE:
                from ..en_signin import acknowledge
                receipt = acknowledge(self.oracle)
            else:
                receipt = self.oracle.click('reward/new-ship/continue')
            self._login_flow.extend_passive_transition(60.0)
            return receipt
        if (
            self._login_flow.active
            and name in ("GET_ITEMS_1", "GET_ITEMS_2")
        ):
            target = self._award_close_target()
            if target is None or name != "GET_ITEMS_1":
                raise SemanticGateClosed(
                    "reviewed login reward popup is absent"
                )
            receipt = self.oracle.click(target)
            self._login_flow.extend_passive_transition(60.0)
            return receipt
        return UNHANDLED

    def _click_back(self, name):
        if name == 'BACK_ARROW' and getattr(self.oracle, 'storage_page_visible', lambda: False)():
            self._package_gate()
            return self._fresh_input_oracle().click_storage_page_back()
        if name == 'BACK_ARROW':
            # This port reads its final live proof and then waits for a new
            # generation. A screenshot lease is invalidated by the tap and
            # cannot supply the postcondition reader.
            input_oracle = self.oracle
            if input_oracle.observation_target_present('meowfficer/buy/max'):
                try:
                    input_oracle.meowfficer_purchase_state()
                except SemanticGateClosed:
                    pass
                else:
                    self._package_gate()
                    return input_oracle.click('meowfficer/buy/close')
            if input_oracle.enhancement_dock_back_control() is not None:
                self._package_gate()
                receipt = input_oracle.click_enhancement_dock_back()
                if self._campaign_context is not None:
                    self._campaign_context.passive_transition_until = time.monotonic() + 20.0
                return receipt
        if name == 'BACK_ARROW' and self._meta_assist_active:
            if self.oracle.daily_precombat_visible():
                return self.click_meta_precombat_back()
            prior = self._meta_precombat_back_receipt
            if (prior is not None
                    and time.monotonic() <= self._meta_precombat_back_until
                    and self.oracle.read_state().generation > prior.generation):
                self.oracle.meta_assist_state()
                return prior
        if name == 'BACK_ARROW' and (
            self._commission_context is None
            or self._commission_context.flow_kind == 'tactical'
        ):
            input_oracle = self._fresh_input_oracle()
            if (self._commission_context is None
                    and input_oracle.observation_target_present('tactical/page/back')
                    and input_oracle.enabled('tactical/page/back')):
                # The original page graph may leave a classroom retained by
                # the preceding task. This is navigation, not a tactical grant.
                return input_oracle.click('tactical/page/back')
            if (input_oracle.observation_target_present('commission/page/back')
                    and input_oracle.enabled('commission/page/back')):
                # A different ALAS task may inherit this exact page. Its
                # normal page graph uses BACK_ARROW to leave it.
                receipt = input_oracle.click('commission/page/back')
                self._commission_return_transition_until = time.monotonic() + 12.0
                return receipt
        if name == "BACK_ARROW" and all(
            context is None
            for context in (
                self._mission_context,
                self._mail_context,
                self._commission_context,
                self._research_context,
                self._dorm_context,
                self._build_context,
                self._campaign_context,
            )
        ):
            if (self.oracle.observation_target_present('research/page/back')
                    and self.oracle.enabled('research/page/back')):
                return self._record_mission_transition(
                    self.oracle.click('research/page/back'))
            if self.oracle.observation_target_present("exercise/opponent/back"):
                # The lobby back button stays mounted underneath RivalInfo.
                return self._require_frame_observation_oracle().click_exercise_opponent_back()
            if (self.oracle.observation_target_present("exercise/page/back")
                    and self.oracle.exercise_page_visible()):
                receipt = self.oracle.click("exercise/page/back")
                self._exercise_page_back_transition_until = time.monotonic() + 20.0
                return receipt
            if (self.oracle.observation_target_present("daily/precombat/back")
                    and self.oracle.daily_precombat_visible()):
                return self.oracle.click_daily_precombat_back()
            if (self.oracle.observation_target_present("daily/page/back")
                    and self.oracle.daily_page_visible()):
                return self.oracle.click_daily_control("daily/page/back")
            oracle = self._frame_or_live_observation_oracle()
            current_raid_visible = (
                oracle.observation_surface_present(ObservationSurface.CURRENT_RAID)
                and oracle.raid_page_visible(oracle.current_raid_event())
            )
            if current_raid_visible:
                return self.click_raid_home(oracle.current_raid_event())
            input_oracle = self._fresh_input_oracle()
            if (
                input_oracle.observation_target_present("campaign-menu/page/back")
                and (
                    input_oracle.campaign_menu_is_entry()
                    or input_oracle.campaign_page_is_normal()
                )
                and input_oracle.enabled("campaign-menu/page/back")
            ):
                from_chapter = input_oracle.campaign_page_is_normal()
                receipt = input_oracle.click("campaign-menu/page/back")
                if from_chapter:
                    self._exercise_chapter_back_transition_until = time.monotonic() + 20.0
                return receipt
            raise AlasSemanticUnmapped(
                "ALAS resource is not semantically mapped for input: BACK_ARROW"
            )
        return UNHANDLED

    def _click_admission(self, name, semantic_id, campaign_stage_code, navbar_match, commission_row_match, build_side_navbar_match, build_pool_navbar_match):
        if (
            semantic_id is None
            and name not in MISSION_CLICK_RESOURCES
            and name not in MAIL_CLICK_RESOURCES
            and name not in CAMPAIGN_CLICK_RESOURCES
            and not (
                self._research_context is not None
                and name in RESEARCH_CLICK_RESOURCES
            )
            and not (
                self._dorm_context is not None
                and name in DORM_VIRTUAL_RESOURCES
            )
            and not (
                self._build_context is not None
                and name in BUILD_VIRTUAL_RESOURCES
            )
            and not (
                self._commission_context is not None
                and self._commission_context.flow_kind == "tactical"
                and (name in TACTICAL_VIRTUAL_RESOURCES or name == "GET_MISSION")
            )
            and not (
                self._commission_context is not None
                and name in COMMISSION_CLICK_RESOURCES
            )
            and campaign_stage_code is None
            and CAMPAIGN_FLEET_BAR_PATTERN.fullmatch(name) is None
            and navbar_match is None
            and commission_row_match is None
            and not (
                self._build_context is not None
                and (
                    build_side_navbar_match is not None
                    or build_pool_navbar_match is not None
                )
            )
        ):
            raise AlasSemanticUnmapped(
                "ALAS resource is not semantically mapped for input: {0}".format(name)
            )
        return UNHANDLED

    def _main_battle_destination_visible(self, reader=None):
        receipt = self._main_battle_transition_receipt
        if reader is None:
            reader = self.oracle
        if receipt is None or reader.read_state().generation <= receipt.generation:
            return False
        for probe in (reader.campaign_menu_is_entry,
                      reader.campaign_page_is_normal, reader.campaign_is_in_map):
            try:
                if probe():
                    return True
            except (SemanticGateClosed, SemanticTargetMissing):
                continue
        return False

    def _main_shop_destination_visible(self, reader=None):
        receipt = self._main_shop_transition_receipt
        if reader is None:
            reader = self.oracle
        return bool(
            receipt is not None
            and reader.read_state().generation > receipt.generation
            and reader.observation_target_present("shop/home")
            and reader.recommendation_shop_visible()
        )

    def _pending_main_navigation(self, semantic_id, *, reader=None):
        """Keep one accepted Main edge while ALAS observes the departing page."""
        pending = self._main_navigation_pending
        if pending is None:
            return None
        prior, count, deadline = pending
        if self._live_oracle.input_dispatch_count != count:
            self._main_navigation_pending = None
            return None
        if prior.semantic_id != semantic_id:
            return None
        if time.monotonic() > deadline:
            raise SemanticGateClosed('main navigation has no confirmed destination, not repeating input')
        if reader is None:
            reader = self._fresh_input_oracle()
        state = reader.read_state()
        if state.generation <= prior.generation:
            raise SemanticGateClosed('main navigation requires a newer observation')
        # The destination can mount between the first probe and this fresh
        # frame. Reuse only the accepted entry, never the fading Main button.
        if ((semantic_id == 'main/battle' and self._main_battle_destination_visible(reader))
                or (semantic_id == 'main/shop' and self._main_shop_destination_visible(reader))
                or (semantic_id == 'main/tech' and reader.observation_target_present('research-menu/page/back')
                    and reader.enabled('research-menu/page/back'))):
            return prior
        # The campaign menu itself obscures generic probes. Its own Back
        # control still requires the ordinary target-specific overlay checks.
        probe = semantic_id if semantic_id == 'campaign-menu/page/back' else 'ui/absence-probe'
        blockers = tuple(rule.blocker_id for rule in reader._blocking_rules(state, probe))
        if blockers == ('loading',):
            return prior
        if semantic_id == 'main/tech' and set(blockers) == {'loading', 'research-menu'}:
            # During the second Main theme probe the Tech menu can be fully
            # mounted under Loading. Acknowledge only the already sent Main
            # input. None of the covered menu controls may be used here.
            keys = ('page/back', 'research', 'shipyard', 'meta')
            groups = [reader._matches(state, 'research-menu/' + key) for key in keys]
            if all(len(group) == 1 and group[0].active_in_hierarchy and group[0].active_and_enabled
                   and group[0].interactable and group[0].raycast_top is False
                   and group[0].path.startswith('OverlayCamera/Overlay/UIMain/SelectTechnologyUI(Clone)/')
                   and group[0].point and group[0].bounds and group[0].bounds.contains(group[0].point)
                   for group in groups):
                return prior
        if blockers:
            raise SemanticInputBlocked(semantic_id, state.generation, blockers, observed_state=state)
        targets = reader._matches(state, semantic_id)
        if semantic_id == 'campaign-menu/page/back':
            if reader.main_page_visible() and reader.enabled('main/battle'):
                return prior
            source_visible = (reader.campaign_menu_is_entry()
                              and not reader.observation_target_present('os/page/back'))
        else:
            source_visible = reader.main_page_visible()
        if (source_visible and len(targets) == 1 and targets[0].active_in_hierarchy
                and targets[0].path == prior.path):
            return prior
        raise SemanticGateClosed('main navigation source changed without a proven destination')

    def _research_menu_return_completed(self):
        previous = self._research_back_receipt
        if (previous is None
                or previous.semantic_id != 'research-menu/page/back'
                or self.oracle.observation_target_present('research-menu/page/back')
                or not self.oracle.main_page_visible()):
            return None
        state = self.oracle.read_state()
        if (state.generation <= previous.generation
                or self.oracle._blocking_rules(state, 'ui/absence-probe')):
            return None
        # A retained ALAS screenshot can reissue the edge after its accepted
        # input reached Main. Consume that receipt once without another tap.
        self._package_gate()
        self._research_back_receipt = None
        return previous

    def _click_main(self, name, semantic_id):
        if (name in ('GOTO_MAIN', 'GOTO_MAIN_WHITE', 'RPG_HOME')
                and self.oracle.award_info_page_visible()
                and (self.oracle.meta_page_visible()
                     or self.oracle.exists('guild/report/close'))):
            target = self._award_close_target()
            if target is None:
                raise SemanticGateClosed('reward overlay has no actionable close target')
            return self._record_mission_transition(self.oracle.click(target))
        if (
            semantic_id == "reward/page/back"
            and not self.oracle.observation_target_present("reward/page/back")
            and self.oracle.main_page_visible()
            and self.oracle.enabled("main/battle")
        ):
            # ALAS may repeat the old sidebar edge while its closing frame is
            # fading. A fresh, unobstructed destination needs no second input.
            return self.oracle.main_page_receipt()
        if semantic_id is None and name == "GOTO_MAIN":
            reconnect_target = "overlay/network-reconnect/confirm"
            if self.oracle.enabled(reconnect_target):
                # NetworkDown is a global topmost owner.  It can mount after
                # ui_goto proved the current page but before the linked home
                # action is revalidated.  Consume only that exact reviewed
                # recovery target; ALAS' next ui_goto iteration retries the
                # unchanged page edge after the overlay is gone.
                return self.click_network_reconnect(True)
            if self._mail_context is not None and self.oracle.enabled("mail/manage/back"):
                return self._record_mission_transition(
                    self.oracle.click("mail/manage/back")
                )
            handoff = self._shop_home_handoff
            if (handoff is not None
                    and self.oracle.input_dispatch_count == handoff[1]
                    and time.monotonic() <= handoff[2]):
                observed = self._frame_or_live_observation_oracle()
                state = observed.read_state()
                if not any(rule.blocker_id != 'loading'
                           for rule in observed._blocking_rules(state, 'shop/home')):
                    # Our accepted Home can leave the old shop mounted while
                    # Main loads. Native ui_goto owns the next screenshot and
                    # destination proof; never repeat that accepted input or
                    # manufacture another action receipt during this handoff.
                    return handoff[0]
            target = self._goto_main_target()
            if target == 'os/shop/back':
                return self._return_from_operation_siren_merchant()
            if target in ('archive/activity-list/home', 'event/black-sun/home', 'settings/back', 'player/profile/back',
                          'login/return-info/back'):
                # This is ALAS' unknown-page Home edge. Its next screenshot
                # discovers Main and handles any newly mounted popup; an
                # unrelated battle button need not be actionable to arrive.
                previous = self._inherited_home_return_receipt
                if previous is not None and previous.semantic_id == target:
                    if time.monotonic() <= self._inherited_home_return_until:
                        # A fading source can remain mounted after its tap.
                        # Acknowledge only that accepted input; ALAS owns the
                        # next screenshot and destination decision.
                        return previous
                    raise SemanticTargetNotActionable(
                        target, self._frame_or_live_observation_oracle().read_state().generation)
                receipt = self._fresh_input_oracle().click(target)
                self._inherited_home_return_receipt = receipt
                self._inherited_home_return_until = time.monotonic() + 12.0
                return receipt
            if target == 'commission/detail/back':
                input_oracle = self._fresh_input_oracle()
                if not self._retained_commission_detail_visible(input_oracle):
                    raise SemanticGateClosed('retained commission detail changed before return')
                receipt = input_oracle.click(target)
                self.oracle.wait_for_any(('commission/page/back', 'reward/page/back'),
                                         timeout_seconds=12.0,
                                         minimum_generation=receipt.generation)
                return receipt
            if target in (None, 'research-menu/page/back'):
                completed = self._research_menu_return_completed()
                if completed is not None:
                    return completed
            if (target is None
                    and self.oracle.observation_target_present('campaign-menu/page/back')):
                # OS exit mounts LevelMainScene before its back button becomes
                # actionable. Await that exact existing edge using live reads.
                for attempt in range(24):
                    if not self.oracle.observation_target_present('campaign-menu/page/back'):
                        break
                    if self.oracle.enabled('campaign-menu/page/back'):
                        target = 'campaign-menu/page/back'
                        break
                    if attempt < 23:
                        time.sleep(0.2)
            if target in (None, 'research/page/back'):
                previous = self._research_back_receipt
                if (previous is not None
                        and getattr(previous, 'semantic_id', 'research/page/back') == 'research/page/back'
                        and not self.oracle.observation_target_present('research/page/back')
                        and (self.oracle.enabled('research-menu/page/back')
                             or self.oracle.main_page_visible())
                        and self.oracle.read_state().generation > previous.generation):
                    # The old ALAS page edge can outlive its actual return.
                    # Consume only our own receipt on a proven destination.
                    self._research_back_receipt = None
                    return previous
            if target in ('minigame/new-year/back', 'minigame/poke/back', 'minigame/shooting/back'):
                input_oracle = self._fresh_input_oracle()
                if target == 'minigame/poke/back':
                    receipt = input_oracle.click_poke_minigame_back()
                elif target == 'minigame/shooting/back':
                    receipt = input_oracle.click_shooting_minigame_back()
                else:
                    receipt = input_oracle.click_new_year_challenge_prepare_control('back')
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    if self.oracle.game_room_page_visible():
                        return receipt
                    time.sleep(0.1)
                raise SemanticGateClosed('minigame prepare back did not restore the game room')
            if target == 'private-quarters/home':
                return self.oracle.click_private_quarters_home()
            if target == 'meta/character/back':
                receipt = self._fresh_input_oracle().click_meta_character_back()
                self._inherited_home_return_receipt = receipt
                self._inherited_home_return_until = time.monotonic() + 12.0
                return receipt
            if target is None:
                if ((self._commission_context is None
                     or self._commission_context.flow_kind != 'tactical')
                        and self.oracle.observation_target_present('tactical/page/back')
                        and self._fresh_input_oracle().tactical_continue_prompt_text() is not None):
                    # A completed lesson can queue its modal after native page
                    # classification. Submit no stale Home edge or new receipt;
                    # the next native screenshot and existing InfoHandler own
                    # its reviewed cancellation before navigation continues.
                    return None
                previous = self._inherited_home_return_receipt
                if (previous is not None and previous.semantic_id == 'meta/character/back'
                        and time.monotonic() <= self._inherited_home_return_until):
                    # The accepted back can unmount META before ReshMenu is
                    # actionable. Yield once without another input; ALAS' next
                    # screenshot retains page discovery and completion checks.
                    self._inherited_home_return_receipt = None
                    return previous
                context = self._battle_pass_context
                if (
                    context is not None
                    and context.home_receipt is not None
                    and time.monotonic() <= context.passive_transition_until
                ):
                    # ui_goto may reissue GOTO_MAIN after the clicked page has
                    # unmounted but before the main root is fully observable.
                    # Return the proven receipt instead of issuing a second
                    # input into an unidentified transition frame.
                    return context.home_receipt
                if self.oracle.main_page_visible():
                    return self.oracle.main_page_receipt()
                # Valid observation with no mapped exit is a capability gap.
                # ALAS' existing task-local failure interval owns re-entry;
                # identity, freshness and ambiguity errors above keep their
                # original classification, and no input is authorized here.
                raise AlasSemanticUnmapped("GOTO_MAIN has no reviewed page target")
            if target == "os/page/back":
                previous = self._operation_siren_exit_receipt
                handoff = self._operation_siren_exit_handoff
                if (previous is None and handoff is not None
                        and handoff[1] == self.oracle.input_dispatch_count):
                    # The native popup loop can acknowledge the accepted
                    # close before its page graph consumes the old map edge.
                    # Retain that same input result until another real input;
                    # only a fresh, actionable destination can acknowledge it.
                    previous = handoff[0]
                if previous is not None and previous.semantic_id == 'os/exit/confirm':
                    # A retained map observation can clear the passive entry
                    # lease after confirmation. It must not cancel this
                    # bounded, input-free wait for the proven destination.
                    # Dialog acknowledgement can also precede the map fade;
                    # its retained handoff needs the same wait, not a second
                    # map-back attempt after just one still-mounted frame.
                    deadline = time.monotonic() + 5.0
                    while True:
                        input_oracle = self._fresh_input_oracle()
                        state = input_oracle.read_state()
                        if (state.generation > previous.generation
                                and tuple(rule.blocker_id for rule in
                                    input_oracle._blocking_rules(state, 'os/page/back')) == ('loading',)):
                            # An accepted exit can load longer than this
                            # adapter wait. Native navigation owns the next
                            # screenshot and timeout; never repeat map-back.
                            return None
                        if (state.generation > previous.generation
                                and not input_oracle.observation_target_present('os/page/back')
                                and ((input_oracle.main_page_visible()
                                      and input_oracle.enabled('main/battle'))
                                     or (input_oracle.campaign_menu_is_entry()
                                         and input_oracle.enabled('campaign-menu/page/back')))):
                            # The old screenshot can retain the map during
                            # its exit animation. Await fresh frames after the
                            # accepted confirmation, never send another back.
                            self._operation_siren_exit_receipt = None
                            return previous
                        if time.monotonic() >= deadline:
                            raise SemanticGateClosed('operation siren exit destination did not become actionable')
                        time.sleep(0.2)
                return self._record_mission_transition(
                    self._fresh_input_oracle().click_operation_siren_back()
                )
            if target == "os/globe/map":
                # The original unknown-page home recovery returns one level
                # to the local OS page, then its page graph owns the next edge.
                receipt = self.oracle.click_operation_siren_globe_map()
                self.begin_operation_siren_page_remount(20.0)
                return receipt
            if target == 'daily/page/back':
                return self._record_mission_transition(self.oracle.click_daily_control(target))
            if target == "meta/home":
                previous = self._meta_home_receipt
                if (previous is not None
                        and not self.oracle.observation_target_present('meta/home')
                        and self.oracle.main_page_visible()
                        and self.oracle.read_state().generation > previous.generation):
                    # ALAS can select its old home edge from the screenshot
                    # frame after the live page has already reached main.
                    self._meta_home_receipt = None
                    return previous
                receipt = self._fresh_input_oracle().click_meta_home()
                self._meta_home_receipt = receipt
                self._meta_home_input_count = self.oracle.input_dispatch_count
                self._meta_home_until = time.monotonic() + 12.0
                return self._record_mission_transition(receipt)
            if target == "raid/page/home":
                return self._record_mission_transition(
                    self.click_raid_home(event=self.oracle.current_raid_event())
                )
            if target == "battle-pass/home":
                context = self._battle_pass_context
                if (
                    context is not None
                    and context.home_receipt is not None
                    and time.monotonic() <= context.passive_transition_until
                ):
                    return context.home_receipt
                receipt = self._record_mission_transition(
                    self.oracle.click_battle_pass_home()
                )
                if context is not None:
                    context.home_receipt = receipt
                    context.passive_transition_until = time.monotonic() + 20.0
                return receipt
            if target == "shop/home":
                receipt = self._record_mission_transition(
                    self._fresh_input_oracle().click_recommendation_shop_home()
                )
                self._shop_home_handoff = (
                    receipt, self.oracle.input_dispatch_count, time.monotonic() + 12.0)
                context = self._battle_pass_context
                if context is not None:
                    context.home_receipt = receipt
                    context.passive_transition_until = time.monotonic() + 20.0
                return receipt
            if (
                self._research_context is not None
                and target in ("research/page/back", "research-menu/page/back")
            ):
                context = self._research_context
                cached = context.navigation_receipts.get(target)
                if (
                    cached is not None
                    and time.monotonic() <= context.passive_transition_until
                ):
                    return cached
                receipt = self._record_mission_transition(self.oracle.click(target))
                context.navigation_receipts[target] = receipt
                return receipt
            source_oracle = (self._fresh_input_oracle()
                             if target == 'campaign-menu/page/back' else self.oracle)
            # Keep chapter identity and the admitted Back target in the same
            # prepared input frame. Native page navigation checks arrival on
            # its next screenshot after this input invalidates the lease.
            exit_count = None
            if target == 'campaign-menu/page/back':
                pending = self._pending_main_navigation(target, reader=source_oracle)
                if pending is not None:
                    return pending
                handoff = self._operation_siren_exit_handoff
                if (handoff is not None and handoff[0].semantic_id == 'os/exit/confirm'
                        and handoff[1] == self.oracle.input_dispatch_count
                        and time.monotonic() <= self._operation_siren_entry_transition_until
                        and source_oracle.campaign_menu_is_entry()):
                    state = source_oracle.read_state()
                    back = source_oracle._unique(state, target)
                    if (state.generation > handoff[0].generation
                            and not source_oracle.observation_target_present('os/page/back')):
                        exit_count = handoff[1]
                    if (exit_count is not None and back.active_in_hierarchy and back.active_and_enabled
                            and back.interactable and back.raycast_top is not True
                            and back.point is not None and back.bounds is not None
                            and back.bounds.contains(back.point)
                            and not source_oracle._blocking_rules(state, target)):
                        # The accepted OS exit reached its known menu while
                        # Back's raycast is still mounting. No input is allowed;
                        # native ui_goto owns the next screenshot and retry.
                        return None
            receipt = self._record_mission_transition(source_oracle.click(target))
            if (exit_count is not None and receipt.semantic_id == target
                    and self._live_oracle.input_dispatch_count == exit_count + 1):
                # Both page_os and page_campaign_menu link to GOTO_MAIN.
                # Only coalesce the menu input immediately after a proven
                # OS exit. Chapter -> menu -> Main needs two distinct edges.
                self._main_navigation_pending = (receipt, exit_count + 1, time.monotonic() + 12.0)
            if target == 'academy/page/back':
                # Return one reviewed page edge; the original ALAS page graph
                # owns any further navigation after the Academy unmounts.
                self.oracle.wait_for_any(('main/battle', 'dorm-menu/academy'),
                                         timeout_seconds=12.0,
                                         minimum_generation=receipt.generation)
            if target == 'research/page/back':
                self._research_back_receipt = receipt
            if target == 'build/page/back':
                self._build_return_transition_until = time.monotonic() + 12.0
            if target == 'commission/page/back':
                self._commission_return_transition_until = time.monotonic() + 12.0
            # The receipt acknowledges this one reviewed page edge. Native
            # ui_goto owns its next screenshot, retry interval and exact
            # destination check, as for the shared Exercise Back port.
            context = self._battle_pass_context
            if context is not None:
                context.home_receipt = receipt
                context.passive_transition_until = time.monotonic() + 20.0
            return receipt
        return UNHANDLED

    def _click_confirmation(self, name):
        if name in ("POPUP_CONFIRM", "POPUP_CANCEL"):
            if (name == 'POPUP_CONFIRM' and self._mission_context is not None
                    and self.oracle.mission_overflow_prompt_visible()):
                return self._fresh_input_oracle().click_mission_overflow_confirm(
                    observe=self._live_oracle.read_state, retry_read=self._live_oracle._retry_transition_read)
            if (
                self._commission_context is not None
                and self._commission_context.start_receipt is not None
            ):
                context = self._commission_context
                cost = self.oracle.commission_start_prompt_cost()
                if cost is None or cost != context.selected_oil_cost:
                    raise SemanticGateClosed("commission start prompt changed")
                target = (
                    "commission/start/confirm"
                    if name == "POPUP_CONFIRM"
                    else "commission/start/cancel"
                )
                if getattr(getattr(self.oracle, 'fingerprint', None), 'package', None) == 'com.YoStarEN.AzurLane':
                    binding = context.start_oil_binding
                    if (not binding or context.start_confirm_receipt is not None or context.start_proof is not None
                            or context.flow_kind != 'commission'
                            or not binding[0].matches(context.selected_signature, cost)
                            or self._live_oracle.input_dispatch_count != binding[1]):
                        raise SemanticGateClosed('no current EN commission start owns this prompt')
                    reader = self._fresh_input_oracle()
                    context.start_oil_binding = None
                    if self._live_oracle.input_dispatch_count != binding[1]:
                        raise SemanticGateClosed('another input intervened before commission confirmation')
                    receipt = reader.click_en_commission_oil(target, binding[0], context.start_receipt.generation)
                    context.start_confirm_receipt = receipt
                    context.start_clicked_at = time.monotonic()
                    return receipt
                receipt = self.oracle.click(target)
                if name == "POPUP_CONFIRM":
                    context.start_confirm_receipt = receipt
                return receipt
            prompt_reader = self._frame_or_live_observation_oracle()
            prompt_kind = prompt_reader.observation_prompt_kind()
            prior_entry = self._operation_siren_abyssal_entry_receipt
            if (name == "POPUP_CONFIRM" and prompt_kind is None
                    and prior_entry is not None
                    and time.monotonic() <= self._operation_siren_entry_transition_until
                    and self._operation_siren_abyssal_entry_input_count is not None
                    and self.oracle.input_dispatch_count
                        == self._operation_siren_abyssal_entry_input_count):
                # globe_enter may still own the screenshot of a confirmation
                # already accepted by Unity. A newer, unobscured local map
                # completes that real input; it does not authorize another tap.
                destination = self._fresh_input_oracle()
                state = destination.read_state()
                if (state.generation > prior_entry.generation
                        and destination.operation_siren_local_map_visible()
                        and not destination.observation_surface_present(ObservationSurface.MESSAGE_BOX)
                        and not destination._blocking_rules(state, 'os/page/back')):
                    back = destination._unique(state, 'os/page/back')
                    if back.active_in_hierarchy and back.active_and_enabled:
                        self._operation_siren_abyssal_entry_receipt = None
                        self._operation_siren_abyssal_entry_input_count = None
                        return prior_entry
            prior_exit = self._operation_siren_exit_receipt
            if (name == "POPUP_CONFIRM" and prompt_kind is None
                    and prior_exit is not None
                    and time.monotonic() <= self._operation_siren_entry_transition_until):
                # Consume an already accepted dialog close from one fresh
                # observation. An abyss can return to its local map, and the
                # next page may still be mounting. Native ALAS owns that page
                # transition; this is no new input or exit-completion claim.
                observed = self._frame_or_live_observation_oracle()
                state = observed.read_state()
                if (state.generation > prior_exit.generation
                        and not observed.observation_surface_present(ObservationSurface.MESSAGE_BOX)):
                    self._operation_siren_exit_receipt = None
                    return prior_exit
            if (prompt_kind == "opsi-exit"
                    and prompt_reader.operation_siren_exit_prompt_visible()):
                opening = {}
                if (getattr(getattr(prompt_reader, 'fingerprint', None), 'package', None)
                        == 'com.YoStarEN.AzurLane'
                        and prompt_reader.en_file_exit_prompt(prompt_reader.read_state(),
                                                              prompt_reader.read_ui_state())):
                    prior = self._en_file_globe_opening
                    if (prior is None or prior[1] != self.oracle.input_dispatch_count
                            or time.monotonic() > self._operation_siren_entry_transition_until):
                        raise SemanticGateClosed("file zone exit was not opened by this navigation")
                    self._en_file_globe_opening = None
                    opening['globe_opening'] = prior[0]
                receipt = self._fresh_input_oracle().click_operation_siren_exit(
                    confirm=name == "POPUP_CONFIRM", **opening)
                if name == "POPUP_CONFIRM":
                    self._operation_siren_exit_receipt = receipt
                    self._operation_siren_exit_handoff = (receipt, self.oracle.input_dispatch_count)
                    self._operation_siren_entry_transition_until = (
                        time.monotonic() + 30.0
                    )
                return receipt
            if (prompt_kind == "opsi-abyssal-entry"
                    and self.oracle.operation_siren_abyssal_entry_prompt_visible()):
                reader = self._fresh_input_oracle()
                if getattr(getattr(reader, 'fingerprint', None), 'package', None) == 'com.YoStarEN.AzurLane':
                    pending = self._en_abyssal_pending
                    if (pending is None or self._live_oracle.input_dispatch_count != pending[1]
                            or time.monotonic() > pending[2]):
                        raise SemanticGateClosed('EN abyssal warning has no current entrance')
                    receipt = reader.click_operation_siren_abyssal_entry(
                        confirm=name == "POPUP_CONFIRM", entry=pending[0])
                    self._en_abyssal_pending = None
                else:
                    receipt = reader.click_operation_siren_abyssal_entry(confirm=name == "POPUP_CONFIRM")
                if name == "POPUP_CONFIRM":
                    self._operation_siren_abyssal_entry_receipt = receipt
                    self._operation_siren_abyssal_entry_input_count = getattr(
                        self.oracle, 'input_dispatch_count', None)
                    self._operation_siren_entry_transition_until = (
                        time.monotonic() + 30.0
                    )
                else:
                    self._operation_siren_abyssal_entry_receipt = None
                    self._operation_siren_abyssal_entry_input_count = None
                return receipt
            if (prompt_kind == "meta-simulation"
                    and self.oracle.meta_simulation_prompt_visible()):
                if name != "POPUP_CANCEL":
                    raise SemanticGateClosed(
                        "META simulation is not an authorized beacon action"
                    )
                return self.oracle.click_meta_simulation_cancel()
            if (prompt_kind == "meta-sortie"
                    and self.oracle.meta_assist_sortie_prompt_visible()):
                if self._meta_beacon_active:
                    receipt = self.oracle.click_meta_assist_sortie(
                        name == "POPUP_CONFIRM"
                    )
                    if name == "POPUP_CONFIRM":
                        self._operation_siren_combat_active = True
                    return receipt
                if name == "POPUP_CONFIRM":
                    if (self._meta_assist_active and self._meta_precombat_start_receipt is not None
                            and time.monotonic() < self._meta_precombat_start_until):
                        receipt = self.oracle.click_meta_assist_sortie(True)
                    else:
                        receipt = self._dispatch_mutation(
                            "meta.assist",
                            lambda: self.oracle.click_meta_assist_sortie(True),
                        )
                    self._operation_siren_combat_active = True
                    return receipt
                return self.oracle.click_meta_assist_sortie(False)
        return UNHANDLED

    def _click_reward_sidebar_back(self):
        # Closing Commission can put a second Loading curtain over an
        # already mounted sidebar. Never replay an accepted navigation.
        target = 'reward/page/back'
        reader = self._live_oracle
        state = reader.read_state()
        blockers = reader._blocking_rules(state, target)
        if not blockers or any(rule.blocker_id != 'loading' for rule in blockers):
            return self.oracle.click(target)
        source = reader._unique(state, target)
        for _ in range(20):
            time.sleep(.15)
            fresh = reader.read_state()
            if fresh.generation <= state.generation:
                continue
            state = fresh
            blockers = reader._blocking_rules(state, target)
            if any(rule.blocker_id != 'loading' for rule in blockers):
                break
            button = reader._unique(state, target)
            if button.path != source.path:
                break
            if not blockers and button.actionable:
                self._prepared_input_oracle = None
                return self._fresh_input_oracle().click(target)
        raise SemanticTargetNotActionable(target, state.generation)

    def _click_mapped(self, name, semantic_id):
        if semantic_id is not None:
            if semantic_id == 'main/storage':
                completed = self._main_storage_entry_completed(wait=self._main_storage_entry_inputs is not None)
                if completed is not None:
                    return completed
            if semantic_id == 'research-menu/page/back':
                completed = self._research_menu_return_completed()
                if completed is not None:
                    return completed
            if semantic_id == 'private-quarters/room/new-jersey':
                receipt = self.oracle.click(semantic_id)
                self._private_quarters_transition_until = time.monotonic() + 90.0
                return receipt
            if semantic_id == 'private-quarters/dialogue/continue':
                prior = getattr(self, '_private_quarters_dialogue_receipt', None)
                if (prior is not None
                        and not self.oracle.observation_target_present(semantic_id)
                        and self.oracle.private_quarters_room_visible()
                        and self.oracle.enabled('private-quarters/room/back')
                        and self.oracle.read_state().generation > prior.generation):
                    return prior
                receipt = self.oracle.click(semantic_id)
                self._private_quarters_dialogue_receipt = receipt
                return receipt
            if semantic_id in ('private-quarters/page/left', 'private-quarters/page/right'):
                return self.oracle.click_private_quarters_page(semantic_id.rsplit('/', 1)[1])
            if semantic_id == "research-menu/research":
                completed = self._research_entry_completed()
                if completed is not None:
                    return completed
            if semantic_id == 'private-quarters/room/back':
                return self.oracle.click_private_quarters_room_back()
            if semantic_id == 'private-quarters/home':
                if (not self.oracle.private_quarters_page_visible()
                        and self.oracle.main_page_visible()
                        and self.oracle.enabled('main/battle')):
                    return self.oracle.main_page_receipt()
                receipt = self.oracle.click_private_quarters_home()
                # The old page can unmount before the new main raycast settles.
                # Only ALAS' passive page scan gets this bounded transition.
                self._private_quarters_home_transition_until = time.monotonic() + 30.0
                return receipt
            if (semantic_id == 'dorm-menu/private-quarters' and self._private_quarters_entry_receipt is not None
                    and self.oracle.private_quarters_page_visible()
                    and self.oracle.enabled('private-quarters/home')
                    and self.oracle.read_state().generation > self._private_quarters_entry_receipt.generation):
                return self._private_quarters_entry_receipt
            if (semantic_id == 'main/live' and self._main_live_entry_receipt is not None
                    and self.oracle.observation_target_present('dorm-menu/dorm')
                    and self.oracle.enabled('dorm-menu/dorm')
                    and self.oracle.read_state().generation > self._main_live_entry_receipt.generation):
                return self._main_live_entry_receipt
            if (semantic_id == 'main/live' and self._minigame_context is not None
                    and self._main_live_entry_receipt is not None
                    and time.monotonic() <= self._minigame_context.passive_transition_until):
                # The panel may mount before its entry finishes its raycast
                # animation. Await that existing input's postcondition rather
                # than toggling the covered main-page button again.
                deadline = min(time.monotonic() + 5.0,
                               self._minigame_context.passive_transition_until)
                while time.monotonic() < deadline:
                    if (self.oracle.enabled('dorm-menu/academy')
                            and self.oracle.read_state().generation > self._main_live_entry_receipt.generation):
                        return self._main_live_entry_receipt
                    if self.oracle.observation_surface_present(ObservationSurface.MESSAGE_BOX):
                        break
                    time.sleep(0.1)
                raise SemanticGateClosed('live-menu academy entry did not become actionable')
            if (semantic_id == 'main/live' and self._main_live_entry_receipt is not None
                    and self._private_quarters_entry_receipt is not None
                    and self._private_quarters_entry_receipt.generation >= self._main_live_entry_receipt.generation
                    and self.oracle.private_quarters_page_visible()
                    and self.oracle.enabled('private-quarters/home')
                    and self.oracle.read_state().generation > self._private_quarters_entry_receipt.generation):
                # The same ALAS page scan can advance through the live menu
                # before reaching a fading main-page alias. Both entries have
                # completed; acknowledge arrival without another input.
                return self._private_quarters_entry_receipt
            if (semantic_id == 'research-menu/shipyard' and self._shipyard_entry_receipt is not None
                    and self.oracle.shipyard_page_visible()
                    and self.oracle.read_state().generation > self._shipyard_entry_receipt.generation):
                return self._shipyard_entry_receipt
            if (semantic_id == 'research-menu/meta' and self._meta_character_entry_receipt is not None
                    and (self.oracle.meta_character_page_visible() or self.oracle.meta_character_menu_visible())
                    and self.oracle.read_state().generation > self._meta_character_entry_receipt.generation):
                return self._meta_character_entry_receipt
            if semantic_id == 'meta/character/sync':
                return self.oracle.click_meta_character_sync()
            if semantic_id == 'main/tech':
                completed = self._main_tech_entry_completed()
                if completed is not None:
                    return completed
            if semantic_id == 'meta/current/list' and getattr(self.oracle, 'meta_dossier_assist_visible', lambda: False)():
                return self.oracle.click_meta_dossier_current()
            if semantic_id == 'meta/dossier/list':
                return self.oracle.click_meta_dossier_list()
            if (semantic_id == 'main/more' and self._main_more_entry_receipt is not None
                    and self.oracle.observation_target_present('reward/page/back')
                    and self.oracle.enabled('reward/page/back')
                    and self.oracle.read_state().generation > self._main_more_entry_receipt.generation):
                return self._main_more_entry_receipt
            if (semantic_id == 'main/more' and self._main_more_entry_receipt is not None
                    and time.monotonic() <= self._main_more_entry_until
                    and self.oracle.observation_target_present('reward/page/back')):
                state = self.oracle.read_state()
                blockers = self.oracle._blocking_rules(state, 'ui/absence-probe')
                if (state.generation > self._main_more_entry_receipt.generation
                        and blockers and all(rule.blocker_id == 'loading' for rule in blockers)):
                    # The sidebar exists beneath Loading after this exact entry.
                    # Preserve ALAS polling without toggling the source twice.
                    return self._main_more_entry_receipt
            if semantic_id == "campaign-menu/exercise":
                receipt = self.oracle.click_campaign_exercise_entrance()
                self._exercise_entry_receipt = receipt
                self._exercise_entry_transition_until = time.monotonic() + 20.0
                return receipt
            if semantic_id == "campaign-menu/normal" and self._campaign_context is None:
                receipt = self.oracle.click(semantic_id)
                self._exercise_chapter_entry_transition_until = time.monotonic() + 20.0
                return receipt
            if semantic_id == "campaign-menu/archive":
                if self._data_key_context is not None:
                    target = self._award_close_target()
                    if target is not None:
                        receipt = self.oracle.click(target)
                        self._data_key_context.passive_transition_until = (
                            time.monotonic() + 60.0
                        )
                        return receipt
                context = self._campaign_context
                previous = self._campaign_archive_entry_receipt
                if (previous is not None
                        and time.monotonic() <= self._campaign_archive_entry_transition_until
                        and self.oracle.war_archives_page_visible()
                        and self.oracle.read_state().generation > previous.generation):
                    return previous
                receipt = self.oracle.click_campaign_archive_entrance()
                self._campaign_archive_entry_receipt = receipt
                self._campaign_archive_entry_transition_until = time.monotonic() + 30.0
                if context is not None:
                    context.archive_menu_entry_receipt = receipt
                return receipt
            if semantic_id == "campaign-menu/os":
                if (
                    self._operation_siren_entry_receipt is not None
                    and time.monotonic()
                    <= self._operation_siren_entry_transition_until
                ):
                    return self._operation_siren_entry_receipt
                receipt = self.oracle.click_campaign_os_entrance()
                # The campaign card was actually pressed for a new visit.
                # A prior dialog receipt cannot own any edge in this visit.
                self._operation_siren_exit_receipt = None
                self._operation_siren_exit_handoff = None
                self._operation_siren_entry_receipt = receipt
                self._operation_siren_entry_transition_until = (
                    time.monotonic() + 30.0
                )
                return receipt
            if semantic_id == "campaign-menu/event":
                receipt = self.oracle.click_campaign_event_entrance()
                self._campaign_event_entry_transition_until = time.monotonic() + 12.0
                return receipt
            if semantic_id == "event/mode/story":
                return self.oracle.click_event_story_mode()
            if semantic_id == "event/mode/battle":
                return self.oracle.click_event_battle_mode()
            if semantic_id == "os/page/back":
                if self._archive_exit_overview is not None:
                    return self._close_archive_overview()
                return self._fresh_input_oracle().click_operation_siren_back()
            if semantic_id == "os/map/globe":
                receipt = self.oracle.click_operation_siren_globe()
                self._en_file_globe_opening = (receipt, self.oracle.input_dispatch_count)
                # The local-map hierarchy unmounts before the globe panel is
                # fully observable. Keep optional OS event probes passive only
                # across that bounded, exact navigation transition.
                self._operation_siren_entry_transition_until = (
                    time.monotonic() + 30.0
                )
                return receipt
            if semantic_id == "os/map/exit":
                if self._archive_exit_question is not None or self._archive_exit_overview is not None:
                    raise SemanticGateClosed('archive exit is already awaiting confirmation')
                if self._archive_exit_intent is not None:
                    return self._click_archive_exit()
                if getattr(getattr(self.oracle, 'fingerprint', None), 'package', None) in (
                        'com.YoStarEN.AzurLane', 'com.bilibili.azurlane'):
                    reader = self._fresh_input_oracle()
                    if reader.retained_archive_room() is not None:
                        raise SemanticGateClosed('File Zones exit needs a stable local owner')
                    return reader.click_operation_siren_map_exit()
                return self.oracle.click_operation_siren_map_exit()
            if name == "AUTO_SEARCH_REWARD":
                if self._archive_exit_overview is not None:
                    return self._close_archive_overview()
                if self._frame_or_live_observation_oracle().operation_siren_world_overview_visible():
                    return self._fresh_input_oracle().click_operation_siren_world_overview()
            if semantic_id == "os/globe/map":
                if (
                    self._operation_siren_globe_map_receipt is not None
                    and time.monotonic()
                    <= self._operation_siren_entry_transition_until
                ):
                    return self._operation_siren_globe_map_receipt
                receipt = self.oracle.click_operation_siren_globe_map()
                self._operation_siren_globe_map_receipt = receipt
                self._operation_siren_entry_transition_until = (
                    time.monotonic() + 30.0
                )
                return receipt
            if semantic_id == "os/globe/voucher":
                return self.oracle.click_operation_siren_voucher()
            if semantic_id == "os/globe/zone-enter":
                return self.oracle.click_operation_siren_globe_zone_enter()
            if semantic_id == "os/globe/zone-switch":
                return self.oracle.click_operation_siren_globe_zone_switch()
            if semantic_id.startswith("os/globe/zone-type/"):
                return self.oracle.click_operation_siren_globe_zone_type(
                    semantic_id.rsplit("/", 1)[-1].upper()
                )
            if semantic_id == "os/shop/back":
                reader = self._frame_or_live_observation_oracle()
                if (getattr(reader, 'operation_siren_shop_covers_map', lambda: False)() is True
                        and not reader.operation_siren_post_search_loot_visible()):
                    return self._return_from_operation_siren_merchant()
                return self.oracle.click("os/shop/back")
            if semantic_id == "os/voucher/back":
                return self.oracle.click("os/voucher/back")
            if semantic_id == "reward/meta/enter":
                previous = self._meta_entry_receipt
                if previous is not None and not self.oracle.meta_entrance_available():
                    self.oracle.meta_entrance_state()
                    if self.oracle.read_state().generation > previous.generation:
                        return previous
                receipt = self.oracle.click_meta_entrance()
                self._meta_entry_receipt = receipt
                return receipt
            if name in REWARD_RESOURCE_FIELDS:
                return self.oracle.click_reward_resource(
                    REWARD_RESOURCE_FIELDS[name]
                )
            if semantic_id == 'meta/category/back':
                return self._fresh_input_oracle().click_meta_category_back()
            if semantic_id in ("meta/current/open", "meta/dossier/open"):
                card_oracle = self._fresh_input_oracle()
                dossier_previous = self._meta_dossier_entry_receipt
                if (semantic_id == 'meta/dossier/open' and dossier_previous is not None
                        and not card_oracle.observation_target_present('meta/dossier/open')):
                    card_oracle.meta_dossier_empty_points()
                    if card_oracle.read_state().generation > dossier_previous.generation:
                        return dossier_previous
                previous = self._meta_current_entry_receipt
                if (semantic_id == 'meta/current/open' and previous is not None
                        and not card_oracle.observation_target_present('meta/current/open')):
                    try:
                        card_oracle.meta_current_empty_points()
                    except SemanticGateClosed:
                        card_oracle.meta_current_detail_state()
                    if card_oracle.read_state().generation > previous.generation:
                        return previous
                receipt = card_oracle.click_meta_card(
                    dossier=semantic_id == "meta/dossier/open"
                )
                if semantic_id == 'meta/current/open':
                    self._meta_current_entry_receipt = receipt
                else:
                    self._meta_dossier_entry_receipt = receipt
                return receipt
            if semantic_id == "meta/current/list":
                try:
                    self.oracle.meta_current_detail_state()
                except SemanticGateClosed:
                    pass
                else:
                    return self.oracle.click_meta_current_detail_list()
                return self.oracle.click_meta_current_list()
            if semantic_id == "meta/current/create":
                if self._meta_beacon_active:
                    try:
                        self.oracle.meta_dossier_empty_points(require_create=True)
                    except SemanticGateClosed:
                        pass
                    else:
                        return self.oracle.click_meta_dossier_create()
                return self._click_meta_current_create()
            if semantic_id == "meta/current/reward":
                if self._meta_beacon_active and self.oracle.meta_dossier_detail_visible():
                    return self.oracle.click_meta_dossier_reward()
                return self._fresh_input_oracle().click_meta_current_reward()
            if semantic_id == "meta/current/help":
                return self.oracle.click_meta_current_help()
            if semantic_id is not None and semantic_id.startswith("meta/help/"):
                return self.oracle.click_meta_help_control(
                    semantic_id.rsplit("/", 1)[1]
                )
            if semantic_id == "meta/assist/start":
                if self._meta_beacon_active and self.oracle.meta_dossier_detail_visible():
                    return self.oracle.click_meta_dossier_start()
                try:
                    self.oracle.meta_current_detail_state()
                except SemanticGateClosed:
                    pass
                else:
                    return self.oracle.click_meta_current_start()
                return self.click_meta_assist_entry()
            if semantic_id == "campaign-menu/daily":
                def arrived():
                    return (self._daily_entry_receipt is not None
                            and self.oracle.daily_entry_visible()
                            and self.oracle.read_state().generation > self._daily_entry_receipt.generation)
                if arrived():
                    return self._daily_entry_receipt
                before_input = self.oracle.input_dispatch_count
                try:
                    receipt = self.oracle.click_campaign_daily_entrance()
                except SemanticGateClosed:
                    # A source-frame retry may meet the newly mounted Daily page.
                    # Only acknowledge a real earlier entry and no new input.
                    if self.oracle.input_dispatch_count == before_input and arrived():
                        return self._daily_entry_receipt
                    raise
                self._daily_entry_receipt = receipt
                self._daily_entry_transition_until = time.monotonic() + 12.0
                if getattr(getattr(self.oracle, 'fingerprint', None), 'package', None) == 'com.YoStarEN.AzurLane':
                    # LevelMainScene may still be present on the next EN
                    # screenshot. Wait for the unobscured Daily overview
                    # before ALAS probes the destination for other popups.
                    while time.monotonic() < self._daily_entry_transition_until:
                        state = self._live_oracle.read_state()
                        if (state.generation > receipt.generation
                                and self._live_oracle._daily_navigation_visible(state)
                                and not self._live_oracle._daily_detail_visible(state)):
                            break
                        time.sleep(0.2)
                return receipt
            if semantic_id == "daily/precombat/start" and (
                    self._exercise_pending or self._exercise_execution_active):
                return self.click_exercise_precombat_start()
            if semantic_id == "daily/precombat/start":
                return self.click_daily_precombat_start()
            if semantic_id == "exercise/opponent/start":
                receipt = self.oracle.click(semantic_id)
                self._exercise_pending = True
                return receipt
            if semantic_id == "exercise/opponent/refresh":
                return self._dispatch_mutation(
                    "exercise.refresh", lambda: self.oracle.click(semantic_id)
                )
            if semantic_id in ("daily/next", "daily/prev"):
                return self.oracle.click_daily_control(semantic_id)
            if (
                self._dorm_context is not None
                and semantic_id in ("main/live", "dorm-menu/dorm", "dorm/page/back")
            ):
                cached = self._dorm_context.navigation_receipts.get(semantic_id)
                if (
                    cached is not None
                    and time.monotonic()
                    <= self._dorm_context.passive_transition_until
                ):
                    return cached
            if self._build_context is not None and semantic_id == "main/build":
                entry = self._build_context.entry_receipt
                if (
                    entry is not None
                    and time.monotonic() <= self._build_context.passive_transition_until
                    and self.oracle.exists("build/page/back")
                    and self.oracle.read_state().generation > entry.generation
                ):
                    return entry
                try:
                    self._build_context.coins_owned = self.oracle.main_gold()
                except SemanticGateClosed as exc:
                    entry_unavailable = (
                        str(exc) == "main build entry identity is not proven"
                        # During the same accepted transition the source button
                        # can outlive its coin text. This permits only the
                        # existing destination wait/receipt reuse, never a tap
                        # or an unproved construction spend.
                        or str(exc) == "main coin counter is absent or malformed"
                        or (isinstance(exc, SemanticTargetMissing)
                            and str(exc) == "semantic target is absent: main/build"))
                    if (not entry_unavailable
                            or entry is None
                            or time.monotonic() > self._build_context.passive_transition_until):
                        raise
                    # ALAS can repeat the entry while Build replaces main.
                    # Reuse only its real prior receipt after the typed
                    # destination becomes actionable; never submit another tap.
                    deadline = time.monotonic() + 5.0
                    while True:
                        if (self.oracle.exists("build/page/back")
                                and self.oracle.enabled("build/page/back")
                                and self.oracle.read_state().generation > entry.generation):
                            return entry
                        if time.monotonic() >= deadline:
                            raise
                        time.sleep(0.25)
            if (
                self._research_context is not None
                and semantic_id.startswith("research/project/")
            ):
                slot = int(semantic_id.rsplit("/", 1)[1])
                projects = self.oracle.research_projects()
                matches = tuple(project for project in projects if project.slot == slot)
                if len(matches) != 1:
                    raise SemanticGateClosed("research project slot identity is ambiguous")
                project = matches[0]
                project_identity = {"expected_code": project.code}
                if getattr(project, "series", None) is not None:
                    project_identity["expected_series"] = project.series
                if project.status == ResearchProjectStatus.FINISHED:
                    receipt = self._dispatch_mutation(
                        "research.reward",
                        lambda: self.oracle.click_research_project(
                            slot, **project_identity
                        ),
                    )
                    self._research_context.reward_receipts.append(receipt)
                    self._research_context.selected_slot = None
                    self._research_context.selected_code = None
                    self._research_context.selected_series = None
                    self._research_context.selected_status = None
                    self._research_context.start_receipt = None
                    self._research_context.start_confirm_receipt = None
                    self._research_context.pending_resource_id = None
                    self._research_context.pending_resource_required = None
                    self._research_context.pending_resource_costs = ()
                    self._research_context.last_projects = None
                    self._research_context.queue_add_receipt = None
                    self._research_context.queue_confirm_receipt = None
                    self._research_context.queue_add_requires_start_grant = False
                    return receipt
                receipt = self.oracle.click_research_project(
                    slot, **project_identity
                )
                self._research_context.selected_slot = slot
                self._research_context.selected_code = project.code
                self._research_context.selected_series = getattr(project, "series", None)
                self._research_context.selected_status = project.status
                self._research_context.start_receipt = None
                self._research_context.start_confirm_receipt = None
                self._research_context.pending_resource_id = None
                self._research_context.pending_resource_required = None
                self._research_context.pending_resource_costs = ()
                self._research_context.queue_add_receipt = None
                self._research_context.queue_confirm_receipt = None
                self._research_context.queue_add_requires_start_grant = False
                return receipt
            if self._mission_context is not None:
                if (
                    semantic_id == "main/more"
                    and self._mission_context.summary_entry_receipt is not None
                ):
                    previous = self._mission_context.summary_entry_receipt
                    deadline = time.monotonic() + 5.0
                    while time.monotonic() < deadline:
                        state = self._live_oracle.read_state()
                        blockers = self._live_oracle._blocking_rules(state, 'reward/page/back')
                        if any(rule.blocker_id != 'loading' for rule in blockers):
                            raise SemanticGateClosed('reward sidebar entry is obscured')
                        if (state.generation > previous.generation and not blockers
                                and self._live_oracle.reward_sidebar_entry_ready(state)):
                            # The Mellow sidebar root has no generic input
                            # listener; its exact root and actionable child
                            # prove the destination without another toggle.
                            # Reuse this validated sample instead of fetching
                            # separate live states for its root and child.
                            return previous
                        time.sleep(0.2)
                    raise SemanticGateClosed('reward sidebar entry postcondition was not observed')
                if (
                    semantic_id == "main/task"
                    and self._mission_context.entry_receipt is not None
                ):
                    return self._mission_context.entry_receipt
            if self._commission_context is not None and semantic_id in (
                "reward/commission/finish",
                "reward/tactical/finish",
            ):
                context = self._commission_context
                if semantic_id == "reward/commission/finish":
                    if context.flow_kind != "commission":
                        raise SemanticGateClosed(
                            "commission reward input used outside commission flow"
                        )
                    source = self._fresh_input_oracle()
                    if self._commission_reward_oil_maxed(source):
                        raise AlasSemanticActionDeferred(
                            'commission.reward: client oil capacity rejects the reward; '
                            'normal oil consumption and native retry are required; no input submitted')
                    previous_cycle = None
                    if context.reward_claim_receipt is not None:
                        if not self._commission_next_reward_cycle_ready():
                            return context.reward_claim_receipt
                        if (not context.reward_close_receipts
                                and getattr(getattr(source, 'fingerprint', None), 'package', None)
                                == 'com.YoStarEN.AzurLane'):
                            # A short EN toast may disappear before the next
                            # interval. The same Finish row is not a new claim.
                            raise AlasSemanticActionDeferred(
                                '未核实美服委托奖励到账，仍有待领取委托，未重复提交。')
                        previous_cycle = (context.reward_claim_receipt,
                            tuple(context.reward_close_receipts), context.reward_detected_count)
                    # Refresh the counter so the postcondition covers every
                    # observed row claimed by this single budgeted input.
                    if not self.commission_reward_pending():
                        raise SemanticGateClosed("commission reward requires finished rows")
                    receipt = self._dispatch_mutation(
                        "commission.reward",
                        lambda: self.oracle.click(semantic_id),
                    )
                    if previous_cycle is not None:
                        context.reward_prior_claims.append(previous_cycle)
                        context.reward_close_receipts.clear()
                        context.ship_exp_observation_generation = None
                        context.reward_proof = None
                    context.reward_claim_receipt = receipt
                    return self._record_mission_transition(receipt)
                if context.flow_kind != "tactical":
                    raise SemanticGateClosed(
                        "tactical reward requires the separate explicit opt-in"
                    )
                if context.tactical_reward_receipt is not None:
                    return context.tactical_reward_receipt
                context.tactical_reward_receipt = self._record_mission_transition(
                    self._dispatch_mutation(
                        "tactical.reward", lambda: self.oracle.click(semantic_id)
                    )
                )
                return context.tactical_reward_receipt
            if (
                self._research_context is not None
                and semantic_id in (
                    "main/tech",
                    "research-menu/research",
                    "research-menu/page/back",
                    "research/page/back",
                )
            ):
                cached = self._research_context.navigation_receipts.get(semantic_id)
                if (
                    cached is not None
                    and time.monotonic()
                    <= self._research_context.passive_transition_until
                ):
                    return cached
            if semantic_id in ('main/battle', 'main/tech', 'main/shop'):
                pending = self._pending_main_navigation(semantic_id)
                if pending is not None:
                    return pending
            if (
                semantic_id == "main/battle"
                and self._main_battle_transition_receipt is not None
                and self._main_battle_destination_visible()
            ):
                # ui_goto can still classify the fading main underlay after
                # the first exact battle-menu click has already mounted the
                # CampaignMenu, chapter or retained map. Reuse that receipt so the
                # original ALAS loop can observe its destination; never issue
                # the same underlay click through the new top raycast.
                return self._main_battle_transition_receipt
            if (
                semantic_id == "main/shop"
                and self._main_shop_transition_receipt is not None
                and time.monotonic() <= self._main_shop_transition_until
                and self._main_shop_destination_visible()
            ):
                # ALAS may still classify the departing main alias after the
                # exact Shop shell has mounted. The first click already owns
                # this edge; let ui_goto observe its destination.
                return self._main_shop_transition_receipt
            if (semantic_id == "main/dock"
                    and self._main_dock_transition_receipt is not None
                    and time.monotonic() <= self._main_dock_transition_until):
                state = self.oracle.read_state()
                blockers = self.oracle._blocking_rules(state, 'ui/absence-probe')
                dock_mounted = any(
                    button.active_in_hierarchy
                    and button.path == 'OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/index_button'
                    for button in state.buttons)
                if (state.generation > self._main_dock_transition_receipt.generation
                        and (dock_mounted
                             or time.monotonic() <= self._main_dock_transition_until - 10.0
                             or (blockers and all(
                            rule.blocker_id == 'loading' for rule in blockers)))):
                    return self._main_dock_transition_receipt
            if (semantic_id == "main/mail" and self._mail_context is not None
                    and self._mail_context.entry_receipt is not None
                    and time.monotonic() <= self._mail_context.passive_transition_until):
                state = self.oracle.read_state()
                blockers = self.oracle._blocking_rules(state, 'ui/absence-probe')
                if (state.generation > self._mail_context.entry_receipt.generation
                        and not any(rule.blocker_id not in ('loading', 'mail-page')
                                    for rule in blockers)):
                    return self._mail_context.entry_receipt
            if (semantic_id == "main/guild"
                    and self._main_guild_entry_receipt is not None
                    and self.oracle.input_dispatch_count == self._main_guild_entry_input_count
                    and time.monotonic() <= self._main_guild_entry_until):
                # A second theme alias can arrive while Main is still
                # actionable. Do not click through the gap before Loading.
                prior = self._main_guild_entry_receipt
                reader = self._fresh_input_oracle()
                state = reader.read_state()
                blockers = reader._blocking_rules(state, 'ui/absence-probe')
                if state.generation <= prior.generation:
                    raise SemanticGateClosed('guild entry has no newer observation')
                if not any(r.blocker_id not in ('loading', 'guild-page') for r in blockers):
                    if (blockers or reader.main_page_visible()
                            or reader.observation_target_present('guild/page/back')):
                        return prior
            if semantic_id in ("os/order/scan", "os/order/submarine"):
                order_kind = semantic_id.rsplit("/", 1)[1]
                if getattr(getattr(self._live_oracle, 'fingerprint', None), 'package', None) == 'com.YoStarEN.AzurLane':
                    return self._begin_en_order(order_kind)
                for attempt in range(12):
                    try:
                        receipt = self.oracle.click_operation_siren_order(
                            order_kind
                        )
                        break
                    except SemanticGateClosed as exc:
                        if (
                            str(exc)
                            != "operation siren order snapshots are not coherent"
                            or attempt == 11
                        ):
                            raise
                        time.sleep(0.25)
                self._operation_siren_pending_order = semantic_id.rsplit("/", 1)[1]
            elif semantic_id == "os/order/back":
                receipt = self.oracle.click_operation_siren_order_back()
                self._operation_siren_order_entry_receipt = None
            else:
                before_input = getattr(self.oracle, 'input_dispatch_count', 0)
                try:
                    if semantic_id in ('main/tech', 'main/more', 'main/live', 'main/mail', 'main/dock',
                                       'main/battle', 'main/storage', 'main/shop', 'main/guild'):
                        receipt = self._click_main_ready(semantic_id)
                    elif semantic_id == 'reward/page/back':
                        receipt = self._click_reward_sidebar_back()
                    elif semantic_id in ('research-menu/research', 'academy/munitions'):
                        # Navigation admission can outlive the offered frame.
                        # Reuse the existing fresh immutable input acquisition
                        # instead of splitting this proof across live reads.
                        receipt = self._fresh_input_oracle().click(semantic_id)
                    else:
                        receipt = self.oracle.click(semantic_id)
                except SemanticTargetMissing:
                    if (semantic_id == 'research-menu/page/back'
                            and getattr(self.oracle, 'input_dispatch_count', 0) == before_input):
                        completed = self._research_menu_return_completed()
                        if completed is not None:
                            return completed
                    if (semantic_id == "research-menu/research"
                            and getattr(self.oracle, 'input_dispatch_count', 0) == before_input):
                        completed = self._research_entry_completed()
                        if completed is not None:
                            return completed
                    if (semantic_id == 'main/tech'
                            and getattr(self.oracle, 'input_dispatch_count', 0) == before_input):
                        completed = self._main_tech_entry_completed(wait=True)
                        if completed is not None:
                            return completed
                    if (semantic_id == 'main/battle'
                            and self._main_battle_transition_receipt is not None
                            and getattr(self.oracle, 'input_dispatch_count', 0) == before_input
                            and self._main_battle_destination_visible()):
                        return self._main_battle_transition_receipt
                    if (semantic_id == 'main/shop'
                            and self._main_shop_transition_receipt is not None
                            and time.monotonic() <= self._main_shop_transition_until
                            and getattr(self.oracle, 'input_dispatch_count', 0) == before_input
                            and self._main_shop_destination_visible()):
                        return self._main_shop_transition_receipt
                    raise
                except SemanticGateClosed as exc:
                    if semantic_id == 'reward/tactical/go':
                        prior = self._accepted_tactical_entry_loading(exc, before_input)
                        if prior is not None:
                            return prior
                    if (semantic_id == 'main/live'
                            and str(exc) == 'semantic target is not actionable'
                            and self._main_live_entry_receipt is not None
                            and getattr(self.oracle, 'input_dispatch_count', 0) == before_input):
                        # The main theme checks can race the already dispatched
                        # live-area entry. Complete only that exact edge after
                        # the real destination is actionable; do not tap again.
                        deadline = time.monotonic() + 12.0
                        while time.monotonic() < deadline:
                            state = self.oracle.read_state()
                            if (state.generation > self._main_live_entry_receipt.generation
                                    and self.oracle.observation_target_present('dorm-menu/dorm')
                                    and self.oracle.enabled('dorm-menu/dorm')
                                    and not self.oracle.enabled('main/live')):
                                return self._main_live_entry_receipt
                            time.sleep(0.2)
                        raise
                    if (semantic_id == 'main/battle'
                            and str(exc) == 'semantic target is not actionable'
                            and self._main_battle_transition_receipt is not None
                            and getattr(self.oracle, 'input_dispatch_count', 0) == before_input):
                        # The destination can mount between the earlier probe
                        # and the input check. Its fresh proof completes the
                        # already owned edge without a second input.
                        deadline = time.monotonic() + 12.0
                        while time.monotonic() < deadline:
                            if self._main_battle_destination_visible():
                                return self._main_battle_transition_receipt
                            time.sleep(0.2)
                        raise
                    if (semantic_id == 'main/tech'
                            and str(exc) == 'semantic target is not actionable'
                            and getattr(self.oracle, 'input_dispatch_count', 0) == before_input):
                        completed = self._main_tech_entry_completed(wait=True)
                        if completed is not None:
                            return completed
                    if (semantic_id == 'main/shop'
                            and str(exc) == 'semantic target is not actionable'
                            and self._main_shop_transition_receipt is not None
                            and time.monotonic() <= self._main_shop_transition_until
                            and getattr(self.oracle, 'input_dispatch_count', 0) == before_input):
                        state = self.oracle.read_state()
                        blockers = self.oracle._blocking_rules(state, 'ui/absence-probe')
                        if (state.generation > self._main_shop_transition_receipt.generation
                                and blockers
                                and all(rule.blocker_id == 'loading' for rule in blockers)):
                            return self._main_shop_transition_receipt
                    if (semantic_id == 'main/more'
                            and str(exc) == 'semantic target is not actionable'
                            and self._main_more_entry_receipt is not None
                            and time.monotonic() <= self._main_more_entry_until
                            and getattr(self.oracle, 'input_dispatch_count', 0) == before_input):
                        state = self.oracle.read_state()
                        blockers = self.oracle._blocking_rules(state, 'ui/absence-probe')
                        if (state.generation > self._main_more_entry_receipt.generation
                                and not any(rule.blocker_id not in ('reward-page', 'loading')
                                            for rule in blockers)):
                            # ALAS can reissue the same main sidebar edge
                            # while CommissionInfoUI mounts. The first input
                            # already owns it; no second input is authorized.
                            return self._main_more_entry_receipt
                    raise
            if (semantic_id.startswith('main/')
                    and getattr(receipt, 'semantic_id', None) == 'overlay/bulletin/close'):
                return receipt
            if semantic_id in ('main/battle', 'main/tech', 'main/shop'):
                count = getattr(self._live_oracle, 'input_dispatch_count', None)
                if count is not None and count == before_input + 1 and receipt.semantic_id == semantic_id:
                    self._main_navigation_pending = (receipt, count, time.monotonic() + 12.0)
            if semantic_id == 'main/more':
                self._main_more_entry_receipt = receipt
                self._main_more_entry_until = time.monotonic() + 8.0
            if semantic_id == 'research-menu/shipyard':
                self._shipyard_entry_receipt = receipt
            if semantic_id == 'research-menu/meta':
                self._meta_character_entry_receipt = receipt
            if semantic_id == 'main/tech':
                self._main_tech_entry_receipt = receipt
            if semantic_id == 'main/storage':
                self._main_storage_entry_receipt = receipt
                self._main_storage_entry_inputs = getattr(self._live_oracle, 'input_dispatch_count', None)
            if semantic_id == 'os/map/order':
                self._operation_siren_order_entry_receipt = receipt
            if semantic_id == 'main/live':
                self._main_live_entry_receipt = receipt
                if self._minigame_context is not None:
                    self._minigame_context.passive_transition_until = time.monotonic() + 20.0
            if semantic_id == 'main/build' and self._build_context is not None:
                self._build_context.entry_receipt = receipt
            if semantic_id == 'dorm-menu/private-quarters':
                self._private_quarters_entry_receipt = receipt
                self._private_quarters_entry_transition_until = time.monotonic() + 30.0
            if semantic_id == "main/battle":
                self._main_battle_transition_receipt = receipt
            if semantic_id == "main/shop":
                self._main_shop_transition_receipt = receipt
                self._main_shop_transition_until = time.monotonic() + 20.0
            if semantic_id == "main/dock":
                self._main_dock_transition_receipt = receipt
                self._main_dock_transition_until = time.monotonic() + 12.0
            if semantic_id == "main/guild":
                self._main_guild_entry_receipt = receipt
                self._main_guild_entry_input_count = self.oracle.input_dispatch_count
                self._main_guild_entry_until = time.monotonic() + 12.0
            if semantic_id == "os/map/auto-search/off":
                self._operation_siren_auto_search_transition_until = (
                    time.monotonic() + 30.0
                )
                self._operation_siren_auto_search_active = True
                self._operation_siren_startup_search_provisional = False
                self._operation_siren_auto_search_completed_empty = False
            if semantic_id == "main/task" and self._mission_context is not None:
                self._mission_context.entry_clicked = True
                self._mission_context.entry_receipt = receipt
            if semantic_id == "main/more" and self._mission_context is not None:
                self._mission_context.summary_entry_clicked = True
                self._mission_context.summary_entry_receipt = receipt
            if semantic_id == "main/mail" and self._mail_context is not None:
                self._mail_context.entry_clicked = True
                self._mail_context.entry_receipt = receipt
                self._mail_context.passive_transition_until = time.monotonic() + 12.0
            if (
                self._minigame_context is not None
                and semantic_id
                in (
                    "main/live",
                    "dorm-menu/academy",
                    "academy/game-room",
                    "game-room/back",
                    "game-room/home",
                )
            ):
                self._minigame_context.passive_transition_until = (
                    time.monotonic() + 20.0
                )
            if (semantic_id == 'reward/tactical/go'
                    and self._commission_context is not None
                    and self._commission_context.flow_kind == 'tactical'):
                self._commission_context.tactical_entry_receipt = receipt
                self._commission_context.tactical_entry_input_count = self.oracle.input_dispatch_count
            receipt = self._record_mission_transition(receipt)
            if semantic_id == "dorm/page/back":
                self._dorm_return_transition_until = time.monotonic() + 8.0
            if (
                self._research_context is not None
                and semantic_id in (
                    "main/tech",
                    "research-menu/research",
                    "research-menu/page/back",
                    "research/page/back",
                )
            ):
                self._research_context.navigation_receipts[semantic_id] = receipt
            if (
                self._dorm_context is not None
                and semantic_id in ("main/live", "dorm-menu/dorm", "dorm/page/back")
            ):
                self._dorm_context.navigation_receipts[semantic_id] = receipt
            return receipt
        return UNHANDLED

    def _click_mission(self, name):
        context = self._require_mission_context()
        if name == "MISSION_MULTI":
            state = self._stable_mission_state()
            if (
                state is None
                or state.disposition != MissionDisposition.CLAIMABLE_ALL
                or state.claim_all is None
            ):
                raise SemanticGateClosed("stable mission claim-all is absent")
            receipt = self._dispatch_mutation(
                "mission.claim",
                lambda: self.oracle.click("task/claim/all"),
            )
            context.last_signature = None
            context.last_generation = -1
            context.stable_generations = 0
            context.stable_state = None
            return receipt
        if name == "MISSION_SINGLE":
            state = self._stable_mission_state()
            if (
                state is None
                or state.disposition != MissionDisposition.CLAIMABLE_ROW
                or len(state.claim_rows) != 1
            ):
                raise SemanticGateClosed("stable mission claim row is absent")
            expected_path = state.claim_rows[0].path
            receipt = self._dispatch_mutation(
                "mission.claim",
                lambda: self.oracle.click_mission_claim_row(expected_path),
            )
            context.last_signature = None
            context.last_generation = -1
            context.stable_generations = 0
            context.stable_state = None
            return receipt
        if name in ("GET_ITEMS_1", "GET_ITEMS_2"):
            # Use the same fresh input frame for both aliases and the click.
            # Live reads between them can cross a weekly award transition.
            reader = self._fresh_input_oracle()
            target = self._award_close_target(reader=reader)
            if target is None:
                if self._mission_award_close_completed():
                    raise SemanticTargetMissing('mission reward popup already closed by this flow')
                if (self.oracle.enabled("task/page/back")
                        and not self.oracle.exists("reward/award-info/close")
                        and not self.oracle.exists("reward/award-info1/close")):
                    raise SemanticTargetMissing("mission reward popup has disappeared")
                raise SemanticGateClosed("reviewed reward popup close is absent")
            receipt = reader.click(target)
            context.award_close_receipt = receipt
            return receipt
        if name == "GET_SHIP":
            if not self.oracle.new_ship_reward_visible():
                if self._mission_award_close_completed(('reward/new-ship/continue',)):
                    raise SemanticTargetMissing('mission ship reward already closed by this flow')
                raise SemanticGateClosed("reviewed ship reward popup is absent")
            receipt = self.oracle.click("reward/new-ship/continue")
            context.award_close_receipt = receipt
            return receipt
        raise AlasSemanticUnmapped(
            "ALAS resource is not semantically mapped for input: {0}".format(name)
        )
        return UNHANDLED
