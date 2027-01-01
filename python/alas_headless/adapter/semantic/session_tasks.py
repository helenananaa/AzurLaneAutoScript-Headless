"""Session tasks for the typed ALAS boundary."""

from __future__ import annotations

import time
from ...oracle.errors import SemanticInputBlocked, SemanticNavigationPending
from typing import Any, Callable, List, Optional, Sequence, Tuple, Union
from ...adapter import SemanticFrame, StaleFrameError
from ...alas_enemy_priority_config_contract import AlasEnemyPriorityConfigSnapshot
from ...alas_fleet_config_contract import AlasFleetConfigSnapshot
from ...alas_hp_control_config_contract import AlasHpControlConfigSnapshot
from ...alas_mail_config_contract import AlasMailConfigSnapshot
from ...alas_submarine_config_contract import AlasSubmarineConfigSnapshot
from ...semantic_oracle import (
    ActionReceipt,
    AwakenCostState,
    AwakenExecutionReceipt,
    Bounds,
    BuildCostState,
    BuildPool,
    BuildSubmitState,
    CampaignAutoSearchRoleState,
    CampaignFleetSelectionState,
    CampaignMapAchievementState,
    CampaignMapState,
    CampaignMapViewportSwipeIntent,
    CampaignMapViewportSwipeProof,
    CampaignPageState,
    CommissionDetailState,
    CommissionRewardProof,
    CommissionRowState,
    CommissionScrollProof,
    CommissionScrollState,
    CommissionStartProof,
    DormFeedState,
    DormFurniturePurchaseState,
    DormFurnitureShopBalance,
    DormFurnitureThemePurchaseState,
    DormState,
    EnhancementExecutionReceipt,
    EnhancementNoMaterialReceipt,
    EnhancementRejectedReceipt,
    GemsFarmingDockCandidate,
    GemsFarmingEquipmentLoadout,
    GeneralShopItemState,
    MeowfficerAcquisitionState,
    MeowfficerDockState,
    MeowfficerPurchaseState,
    MeowfficerQueueState,
    MeowfficerTrainingState,
    MetaAssistState,
    MetaCurrentDetailState,
    MetaEntranceState,
    ObserverTransportError,
    OperationSirenGlobeSwipeReceipt,
    RaidMultipleSortieState,
    ResearchDetailState,
    ResearchProjectState,
    ResearchQueueState,
    OldRetirementExecutionReceipt,
    RetirementExecutionReceipt,
    RetirementNoCandidateReceipt,
    SemanticGateClosed,
    SemanticTargetMissing,
    ShipyardState,
    TacticalBookState,
    TacticalCandidateShipState,
    TacticalSkillState,
    TacticalSlotState,
)
from .adapter import AlasSemanticAdapter
from .contracts import (
    AlasSemanticUnmapped,
    CampaignAutoSearchCompletionProof,
    CampaignAutoSearchEvidenceBundle,
    CampaignCameraPositioningAdmission,
    CampaignFleetPreparationProof,
    CampaignPreSortieProof,
    CampaignSortieProof,
    MissionClaimReceipt,
    MissionRunReceipt,
)
from .resources import DEFAULT_ALAS_BUTTON_TARGETS


def _report_exercise_input(adapter, receipt):
    """Preserve each issued receipt even if the next transition times out."""
    report = getattr(adapter, '_record_direct_action', None)
    if report is not None and isinstance(receipt, ActionReceipt):
        report('exercise', receipt)


class SessionTasksPorts:
    """Session tasks on the shared immutable frame."""

    def refresh_tactical_input_frame(self) -> SemanticFrame:
        """Acquire the Dock action lease without requiring its truncated UI tree."""

        return self.refresh_frame(include_ui=False)

    def refresh_gems_farming_dock_input_frame(self) -> SemanticFrame:
        """Acquire a Gems Dock lease before its focused typed projections."""

        return self.refresh_frame(include_ui=False)

    def __enter__(self) -> AlasSemanticAdapter:
        return self.open()

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()

    def semantic_id_for(self, button: Any) -> str:
        # Name validation is cheap and happens before the bridge is opened, so
        # unmapped ALAS calls fail without touching ADB or the game.
        if self.adapter is None:
            name = AlasSemanticAdapter._button_name(button)
            try:
                return DEFAULT_ALAS_BUTTON_TARGETS[name]
            except KeyError as exc:
                raise AlasSemanticUnmapped(
                    "ALAS resource is not semantically mapped: {0}".format(name)
                ) from exc
        return self.adapter.semantic_id_for(button)

    def campaign_result_ready(self) -> bool:
        """Report an exact campaign result that arrived before ALAS polled it."""

        adapter = self.open()
        oracle = adapter.oracle
        return bool(
            adapter.campaign_combat_committed()
            and oracle.daily_battle_result_visible()
            and not oracle.operation_siren_battle_result_visible()
        )

    def campaign_boss_returned_to_stage(self) -> bool:
        """Report the typed stage page reached after a committed boss combat."""

        adapter = self.open()
        oracle = adapter.oracle
        returned = bool(
            adapter._campaign_context is not None
            and adapter._campaign_context.combat_receipt is not None
            and not oracle.daily_battle_result_visible()
            and not oracle.operation_siren_battle_result_visible()
            and oracle.campaign_page_is_normal()
        )
        if returned:
            # This is the same typed result that the original CampaignBase
            # uses to raise CampaignEnd. Retain it for its next outer run;
            # do not infer completion from an arbitrary map disappearance.
            adapter._campaign_context.manual_completion_proven = True
        return returned

    def close_campaign_battle_fail_tip_if_present(self) -> bool:
        self.refresh_frame()
        return self.open().oracle.close_campaign_battle_fail_tip_if_present()

    def bounds(self, button: Any) -> Bounds:
        self.semantic_id_for(button)
        return self.open().bounds(button)

    def ocr_text(
        self,
        areas: Sequence[Any],
        alphabet: Optional[str] = None,
    ) -> Union[str, List[str]]:
        from ..task_lifecycle import current_semantic_task

        adapter = self.open()
        # Native Shipyard reads MAIN_OCR_COIN on each return to the white
        # Main theme. The page arrives before its resource panel can mount.
        if (current_semantic_task() == 'shipyard'
                and adapter._ocr_bounds(areas) == (Bounds(716, 24, 780, 49),)):
            return self._shipyard_home_coins(adapter, alphabet)
        return adapter.ocr_text(areas, alphabet=alphabet)

    def _shipyard_home_coins(self, adapter, alphabet):
        from .contracts import AlasSemanticActionDeferred

        adapter._package_gate()
        count = adapter._live_oracle.input_dispatch_count
        previous = None
        for attempt in range(16):
            if attempt:
                time.sleep(.15)
                self.refresh_frame()
            reader = adapter._require_frame_observation_oracle()
            state = reader.read_state()
            if adapter._live_oracle.input_dispatch_count != count:
                raise SemanticGateClosed('shipyard resource read was interrupted by another input')
            if previous is not None and state.generation <= previous:
                if state.generation < previous:
                    raise SemanticGateClosed('shipyard home observation moved backwards')
                continue
            previous = state.generation
            coins = reader.shipyard_home_coin_text()
            if coins is not None:
                if alphabet is not None and any(c not in alphabet for c in coins):
                    raise SemanticGateClosed('typed text violates the ALAS OCR alphabet contract')
                return coins
        raise AlasSemanticActionDeferred('开发船坞返回母港后物资尚未加载，未提交操作')

    def general_shop_items(self) -> Tuple[GeneralShopItemState, ...]:
        oracle = self.open().oracle
        cards = oracle.general_shop_items()
        # The EN OpSi dialog has a different identity and cannot authorize
        # ordinary Supply purchases. Do not report an unparsed list as sold out.
        if (oracle.fingerprint.package == "com.YoStarEN.AzurLane" and cards
                and all(item.canonical_name == "DefaultItem" for item in cards)):
            from .contracts import AlasSemanticActionDeferred
            raise AlasSemanticActionDeferred("美服补给商店的商品名称未能匹配 ALAS 筛选器，未兑换或付费刷新")
        return cards

    def shop_purchase_allowed(self) -> bool:
        return self.open()._action_ledger.allowed("shop.purchase")

    def refresh_shop_once(self) -> ActionReceipt:
        self.refresh_frame()
        return self.open().refresh_shop_once()

    def retirement_allowed(self) -> bool:
        return self.open().retirement_allowed()

    def awaken_allowed(self) -> bool:
        return self.open().awaken_allowed()

    def begin_awaken_task(self, favourite: bool) -> None:
        self.refresh_frame()
        self.open().begin_awaken_task(favourite)

    def prepare_awaken_phase(self, use_array: bool) -> None:
        self.refresh_frame()
        self.open().prepare_awaken_phase(use_array)

    def awaken_next(self, use_array: bool) -> str:
        self.refresh_frame()
        return self.open().awaken_next(use_array)

    def finish_awaken_task(self) -> None:
        self.refresh_frame()
        self.open().finish_awaken_task()

    def awaken_receipts(self) -> Tuple[AwakenExecutionReceipt, ...]:
        return self.open().awaken_receipts()

    def awaken_cost_observations(self) -> Tuple[AwakenCostState, ...]:
        return self.open().awaken_cost_observations()

    def enhancement_allowed(self) -> bool:
        return self.open().enhancement_allowed()

    def gems_farming_admit_live_mode(
        self,
        stage_code: str,
        campaign_mode: str,
        change_flagship: str,
        change_vanguard: str,
        attacking_fleet: int,
    ) -> None:
        self.open().gems_farming_admit_live_mode(
            stage_code,
            campaign_mode,
            change_flagship,
            change_vanguard,
            attacking_fleet,
        )

    def gems_farming_select_fleet_index(self, fleet_index: int) -> int:
        self.refresh_frame()
        return self.open().gems_farming_select_fleet_index(fleet_index)

    def gems_farming_open_slot(self, role: str) -> ActionReceipt:
        self.refresh_frame()
        return self.open().gems_farming_open_slot(role)

    def gems_farming_hard_slot_occupied(
        self, stage_code: str, fleet_index: int, role: str
    ) -> bool:
        self.refresh_frame()
        return self.open().gems_farming_hard_slot_occupied(
            stage_code, fleet_index, role
        )

    def gems_farming_hard_fleet_preparation_visible(self, stage_code: str) -> bool:
        self.refresh_frame(include_ui=False)
        return self.open().gems_farming_hard_fleet_preparation_visible(stage_code)

    def gems_farming_hard_unmount(
        self, stage_code: str, fleet_index: int, role: str
    ) -> ActionReceipt:
        self.refresh_frame()
        return self.open().gems_farming_hard_unmount(
            stage_code, fleet_index, role
        )

    def gems_farming_hard_open_slot(
        self, stage_code: str, fleet_index: int, role: str
    ) -> ActionReceipt:
        self.refresh_frame()
        return self.open().gems_farming_hard_open_slot(
            stage_code, fleet_index, role
        )

    def gems_farming_equipment_take_off(
        self, role: str
    ) -> GemsFarmingEquipmentLoadout:
        self.refresh_frame()
        return self.open().gems_farming_equipment_take_off(role)

    def gems_farming_equipment_take_on(
        self, role: str
    ) -> GemsFarmingEquipmentLoadout:
        self.refresh_frame()
        return self.open().gems_farming_equipment_take_on(role)

    def gems_farming_candidates(
        self,
        *,
        role: str,
        selector: str,
        max_level: int,
        min_emotion: int,
        fleet_index: int,
    ) -> Tuple[GemsFarmingDockCandidate, ...]:
        self.refresh_gems_farming_dock_input_frame()
        return self.open().gems_farming_candidates(
            role=role,
            selector=selector,
            max_level=max_level,
            min_emotion=min_emotion,
            fleet_index=fleet_index,
        )

    def gems_farming_select_candidate(
        self, candidate: GemsFarmingDockCandidate
    ) -> ActionReceipt:
        self.refresh_gems_farming_dock_input_frame()
        return self.open().gems_farming_select_candidate(candidate)

    def gems_farming_cancel_candidate_selection(self) -> ActionReceipt:
        self.refresh_gems_farming_dock_input_frame()
        return self.open().gems_farming_cancel_candidate_selection()

    def gems_farming_confirm_candidate_selection(
        self, candidate: GemsFarmingDockCandidate, role: str
    ) -> ActionReceipt:
        self.refresh_gems_farming_dock_input_frame()
        return self.open().gems_farming_confirm_candidate_selection(candidate, role)

    def begin_enhancement_task(
        self,
        ship_to_enhance: str,
        check_per_category: int,
        filter_expression: Optional[str],
    ) -> None:
        self.refresh_frame()
        self.open().begin_enhancement_task(
            ship_to_enhance, check_per_category, filter_expression
        )

    def enhancement_enter(
        self, favourite: bool, ship_type: Optional[str]
    ) -> bool:
        self.refresh_frame()
        return self.open().enhancement_enter(favourite, ship_type)

    def enhancement_choose(self, ship_count: int) -> Tuple[bool, int]:
        self.refresh_frame()
        return self.open().enhancement_choose(ship_count)

    def enhancement_leave_category(self) -> None:
        self.refresh_frame()
        self.open().enhancement_leave_category()

    def finish_enhancement_task(self) -> None:
        self.refresh_frame()
        self.open().finish_enhancement_task()

    def enhancement_receipts(
        self,
    ) -> Tuple[Union[EnhancementExecutionReceipt, EnhancementNoMaterialReceipt, EnhancementRejectedReceipt], ...]:
        return self.open().enhancement_receipts()

    def retire_ships_one_click(self, keep_limit_break: bool) -> int:
        return self.open().retire_ships_one_click(keep_limit_break)

    def retirement_receipt(
        self,
    ) -> Optional[Union[RetirementExecutionReceipt, RetirementNoCandidateReceipt, OldRetirementExecutionReceipt]]:
        return self.open().retirement_receipt()

    def purchase_shop_item_once(
        self,
        index: int,
        expected_name: str,
        expected_cost: str,
        expected_price: int,
        *,
        guild_order=None,
    ) -> ActionReceipt:
        self.refresh_frame()
        return self.open().purchase_shop_item_once(
            index, expected_name, expected_cost, expected_price, guild_order=guild_order
        )

    def shop_refresh_available(self) -> bool:
        return self.open().oracle.shop_refresh_available()

    def research_projects(self) -> Tuple[ResearchProjectState, ...]:
        return self.open().research_projects()

    def research_projects_for_alas(
        self, project_factory: Callable[..., object]
    ) -> Tuple[object, ...]:
        return self.open().research_projects_for_alas(project_factory)

    def click_research_project_code(
        self, code: str, *, position: Optional[int] = None,
        series: Optional[Union[int, str]] = None,
    ) -> ActionReceipt:
        return self.open().click_research_project_code(code, position=position, series=series)

    def start_research_project_code(
        self, code: str, *, position: Optional[int] = None,
        series: Optional[Union[int, str]] = None, resume_only: bool = False,
    ) -> bool:
        return self.open().start_research_project_code(
            code, position=position, series=series, resume_only=resume_only)

    def validate_research_filter(self, filter_: object, value: str) -> None:
        self.open().validate_research_filter(filter_, value)

    def shipyard_select_series(self, series: int) -> ActionReceipt:
        return self.open().shipyard_select_series(series)

    def shipyard_select_ship(self, index: int) -> ShipyardState:
        return self.open().shipyard_select_ship(index)

    def shipyard_state(self, index: int) -> ShipyardState:
        return self.open().shipyard_state(index)

    def shipyard_strengthen_panel(self, index):
        return self.open().shipyard_strengthen_panel(index)

    def shipyard_active_phase(self):
        return self.open().shipyard_active_phase()

    def shipyard_cannot_strengthen(self, index):
        return self.open().shipyard_cannot_strengthen(index)

    def shipyard_fate_available(self):
        return self.open().shipyard_fate_available()

    def shipyard_enter_fate(self, index):
        return self.open().shipyard_enter_fate(index)

    def shipyard_change_quantity(self, index, delta):
        return self.open().shipyard_change_quantity(index, delta)

    def begin_shipyard_purchase(self, index, rarity, quantity, maximum_cost):
        return self.open().begin_shipyard_purchase(index, rarity, quantity, maximum_cost)

    def end_shipyard_purchase(self):
        self.open().end_shipyard_purchase()

    def shipyard_blueprint_count(self, index):
        return self.open().shipyard_blueprint_count(index)

    def begin_shipyard_blueprint_use(self, index, quantity):
        return self.open().begin_shipyard_blueprint_use(index, quantity)

    def end_shipyard_blueprint_use(self):
        self.open().end_shipyard_blueprint_use()

    def shipyard_blueprint_use_submit(self):
        return self.open().shipyard_blueprint_use_submit()

    def shipyard_blueprint_use_completed(self):
        return self.open().shipyard_blueprint_use_completed()

    def verify_shipyard_blueprint_use(self):
        return self.open().verify_shipyard_blueprint_use()

    def shipyard_purchase_submit(self):
        return self.open().shipyard_purchase_submit()

    def shipyard_purchase_confirm(self, text):
        return self.open().shipyard_purchase_confirm(text)

    def shipyard_purchase_completed(self):
        return self.open().shipyard_purchase_completed()

    def verify_shipyard_purchase(self):
        return self.open().verify_shipyard_purchase()

    def research_detail_state(self) -> ResearchDetailState:
        return self.open().research_detail_state()

    def research_equipment_remaining(self, code, series, total):
        return self.open().research_equipment_remaining(code, series, total)

    def research_detail_available(self) -> bool:
        return self.open().research_detail_available()

    def research_detail_is_running(self) -> bool:
        return self.open().research_detail_is_running()

    def research_detail_can_queue(self) -> bool:
        return self.open().research_detail_can_queue()

    def research_queue_state(self) -> ResearchQueueState:
        return self.open().research_queue_state()

    def research_queue_empty_slots(self) -> int:
        return self.open().research_queue_empty_slots()

    def research_queue_fill_slots(self) -> int:
        return self.open().research_queue_fill_slots()

    def research_queue_remaining_seconds(self) -> int:
        return self.open().research_queue_remaining_seconds()

    def build_selected_pool(self) -> BuildPool:
        return self.open().build_selected_pool()

    def build_costs(self) -> BuildCostState:
        return self.open().build_costs()

    def dorm_state(self) -> DormState:
        return self.open().dorm_state()

    def meowfficer_dock_state(self) -> MeowfficerDockState:
        return self.open().meowfficer_dock_state()

    def meowfficer_purchase_state(self) -> MeowfficerPurchaseState:
        return self.open().meowfficer_purchase_state()

    def buy_meowfficer_boxes(
        self, count: int, *, timeout_seconds: float = 45.0
    ) -> MeowfficerDockState:
        return self.open().buy_meowfficer_boxes(
            count, timeout_seconds=timeout_seconds
        )

    def meowfficer_fort_chore_available(self) -> bool:
        return self.open().meowfficer_fort_chore_available()

    def run_meowfficer_fort_chores(
        self, *, timeout_seconds: float = 30.0
    ) -> Tuple[ActionReceipt, ...]:
        return self.open().run_meowfficer_fort_chores(
            timeout_seconds=timeout_seconds
        )

    def admit_meowfficer_training_plan(self, *, mode: str, sunday: bool) -> None:
        self.open().admit_meowfficer_training_plan(mode=mode, sunday=sunday)

    def enhance_meowfficer(
        self,
        *,
        index: int,
        max_feed_level: int,
        timeout_seconds: float = 90.0,
    ) -> str:
        return self.open().enhance_meowfficer(
            index=index,
            max_feed_level=max_feed_level,
            timeout_seconds=timeout_seconds,
        )

    def meowfficer_acquisition_state(self) -> MeowfficerAcquisitionState:
        return self.open().meowfficer_acquisition_state()

    def finish_meowfficer_acquisition(
        self,
        *,
        retain_talented_gold: bool,
        retain_talented_purple: bool,
        timeout_seconds: float = 45.0,
    ) -> int:
        return self.open().finish_meowfficer_acquisition(
            retain_talented_gold=retain_talented_gold,
            retain_talented_purple=retain_talented_purple,
            timeout_seconds=timeout_seconds,
        )

    def meowfficer_training_state(self) -> MeowfficerTrainingState:
        return self.open().meowfficer_training_state()

    def meowfficer_queue_state(self) -> MeowfficerQueueState:
        return self.open().meowfficer_queue_state()

    def dorm_furniture_purchase_state(self) -> DormFurniturePurchaseState:
        return self.open().dorm_furniture_purchase_state()

    def dorm_furniture_shop_balance(self) -> DormFurnitureShopBalance:
        return self.open().dorm_furniture_shop_balance()

    def dorm_furniture_theme_purchase_state(
        self,
    ) -> DormFurnitureThemePurchaseState:
        return self.open().dorm_furniture_theme_purchase_state()

    def buy_dorm_furniture_with_gold(self) -> ActionReceipt:
        return self.open().buy_dorm_furniture_with_gold()

    def buy_dorm_furniture_theme_with_gold(self) -> ActionReceipt:
        return self.open().buy_dorm_furniture_theme_with_gold()

    def run_current_dorm_furniture_purchase(
        self, buy_option: str
    ) -> Tuple[ActionReceipt, ...]:
        return self.open().run_current_dorm_furniture_purchase(buy_option)

    def begin_meta_beacon(self) -> None:
        self._meta_beacon_active = True
        self.open().begin_meta_beacon()

    def begin_meta_assist(self) -> None:
        self._meta_assist_active = True
        self.open().begin_meta_assist()

    def end_meta_assist(self) -> None:
        self._meta_assist_active = False
        if self.adapter is not None:
            self.adapter.end_meta_assist()

    def complete_meta_assist_combat(self) -> None:
        self.refresh_frame()
        self.open().complete_meta_assist_combat()

    def end_meta_beacon(self) -> None:
        self._meta_beacon_active = False
        if self.adapter is not None:
            self.adapter.end_meta_beacon()

    def meta_beacon_active(self) -> bool:
        return self._meta_beacon_active

    def click_meta_beacon_sortie_confirm(self) -> ActionReceipt:
        self.refresh_tactical_input_frame()
        adapter = self.open()
        if not self._meta_beacon_active:
            raise SemanticGateClosed("META beacon task owner is absent")
        if not adapter.meta_beacon_active():
            adapter.begin_meta_beacon()
        return adapter.click_meta_beacon_sortie_confirm()

    def meta_entrance_state(self) -> MetaEntranceState:
        return self.open().meta_entrance_state()

    def meta_page_visible(self) -> bool:
        return self.open().meta_page_visible()

    def private_quarters_daily_count(self) -> int:
        return self.open()._frame_or_live_observation_oracle().private_quarters_overview().remaining

    def private_quarters_room_back_control_identity(self) -> str:
        return self.open().oracle.private_quarters_room_back_control_identity()

    def private_quarters_entry_destination_visible(self) -> bool:
        return self.open()._frame_or_live_observation_oracle().private_quarters_entry_destination_visible()

    def meta_assist_state(self) -> MetaAssistState:
        return self.open().meta_assist_state()

    def click_meta_assist_next_candidate(
        self, *, expected_index: int, expected_level: int
    ) -> ActionReceipt:
        self.refresh_tactical_input_frame()
        return self.open().click_meta_assist_next_candidate(
            expected_index=expected_index,
            expected_level=expected_level,
        )

    def meta_current_empty_points(self) -> Tuple[int, int]:
        return self.open().meta_current_empty_points()

    def meta_dossier_empty_points(self) -> Tuple[int, int]:
        return self.open().meta_dossier_empty_points()

    def meta_current_detail_state(self) -> MetaCurrentDetailState:
        return self.open().meta_current_detail_state()

    def dorm_feed_state(self) -> DormFeedState:
        return self.open().dorm_feed_state()

    def dorm_food_counts(self) -> Tuple[int, ...]:
        return self.open().dorm_food_counts()

    def dorm_feed_food(self, item_index: int, count: int) -> Tuple[ActionReceipt, ...]:
        # ALAS can spend a long time waiting for BackYardFeedUI's typed text
        # after its last screenshot. Acquire a new immutable frame at the
        # exact mutation boundary instead of allowing that observation to
        # expire before the oracle re-proves the selected food card.
        self.refresh_frame()
        return self.open().dorm_feed_food(item_index, count)

    def build_submit_state(self) -> BuildSubmitState:
        return self.open().build_submit_state()

    def build_set_count(self, target: int) -> BuildSubmitState:
        return self.open().build_set_count(target)

    def build_coins_owned(self) -> int:
        return self.open().build_coins_owned()

    def campaign_page_state(self) -> CampaignPageState:
        return self.open().campaign_page_state()

    def event_points(self) -> int:
        return self.open().event_points()

    def event_coin(self) -> int:
        return self.open().event_coin()

    def campaign_oil(self) -> int:
        return self.open().campaign_oil()

    def campaign_map_achievement_state(self) -> CampaignMapAchievementState:
        return self.open().campaign_map_achievement_state()

    def campaign_map_clear_percentage(self) -> float:
        return self.open().campaign_map_clear_percentage()

    def campaign_map_preparation_mode_state(self) -> str:
        return self.open().campaign_map_preparation_mode_state()

    def set_campaign_map_preparation_mode(
        self, destination: str
    ) -> ActionReceipt:
        return self.open().set_campaign_map_preparation_mode(destination)

    def campaign_auto_search_selected(self) -> bool:
        adapter = self.open()
        previous = adapter._observation_oracle_override
        adapter._observation_oracle_override = adapter._frame_or_live_observation_oracle()
        try:
            return adapter.campaign_auto_search_selected()
        finally:
            adapter._observation_oracle_override = previous

    def campaign_map_formation(self) -> str:
        return self.open().campaign_map_formation()

    def campaign_fleet_hp(self) -> Tuple[float, ...]:
        return self.open().campaign_fleet_hp()

    def campaign_hp_control_snapshot(self, fleet_index: int):
        return self.open().campaign_hp_control_snapshot(fleet_index)

    def wait_campaign_repair_ready(self):
        return self.open().wait_campaign_repair_ready()

    def campaign_repair_postcondition(self):
        return self.open().campaign_repair_postcondition()

    def change_campaign_scout_position(self, source_slot, destination_slot):
        return self.open().change_campaign_scout_position(source_slot, destination_slot)

    def campaign_fleet_levels(self) -> Tuple[int, ...]:
        return self.open().campaign_fleet_levels()

    def campaign_map_state(
        self,
        *,
        columns: int,
        rows: int,
        land_cells: Sequence[Tuple[int, int]],
        expected_fleet_count: int,
    ) -> CampaignMapState:
        return self.open().campaign_map_state(
            columns=columns,
            rows=rows,
            land_cells=land_cells,
            expected_fleet_count=expected_fleet_count,
        )

    def authorize_campaign_camera_positioning(
        self, target_node: str, state: CampaignMapState
    ) -> CampaignCameraPositioningAdmission:
        return self.open().authorize_campaign_camera_positioning(
            target_node, state
        )

    def begin_campaign_map_swipe_vector(
        self, vector: Any, **kwargs: Any
    ) -> CampaignMapViewportSwipeIntent:
        return self.open().begin_campaign_map_swipe_vector(vector, **kwargs)

    def recover_campaign_map_network_reconnect(self) -> bool:
        return self.open().recover_campaign_map_network_reconnect()

    def end_campaign_map_swipe_vector(
        self, intent: CampaignMapViewportSwipeIntent
    ) -> None:
        self.open().end_campaign_map_swipe_vector(intent)

    def swipe(
        self,
        p1: Any,
        p2: Any,
        *,
        duration: Any,
        name: Any,
        distance_check: Any,
    ) -> Union[CampaignMapViewportSwipeProof, OperationSirenGlobeSwipeReceipt]:
        return self.open().swipe(
            p1,
            p2,
            duration=duration,
            name=name,
            distance_check=distance_check,
        )

    def campaign_map_viewport_swipe_committed(self) -> bool:
        return self.open().campaign_map_viewport_swipe_committed()

    def campaign_map_viewport_swipe_proof(
        self,
    ) -> CampaignMapViewportSwipeProof:
        return self.open().campaign_map_viewport_swipe_proof()

    def campaign_camera_positioning_committed(self) -> bool:
        return self.open().campaign_camera_positioning_committed()

    def complete_campaign_camera_positioning(
        self, state: CampaignMapState
    ) -> Tuple[CampaignMapViewportSwipeProof, ...]:
        return self.open().complete_campaign_camera_positioning(state)

    def campaign_camera_positioning_proof(
        self,
    ) -> CampaignMapViewportSwipeProof:
        return self.open().campaign_camera_positioning_proof()

    def campaign_camera_positioning_proofs(
        self,
    ) -> Tuple[CampaignMapViewportSwipeProof, ...]:
        return self.open().campaign_camera_positioning_proofs()

    def campaign_camera_state(self) -> CampaignMapState:
        return self.open().campaign_camera_state()

    def campaign_camera_target_node(self) -> Optional[str]:
        return self.open().campaign_camera_target_node()

    def handle_campaign_ambush(self, *, evade: bool) -> bool:
        return self.open().handle_campaign_ambush(evade=evade)

    def campaign_ambush_present(self) -> bool:
        return self.open().campaign_ambush_present()

    def campaign_ambush_outcome(self) -> Optional[str]:
        return self.open().campaign_ambush_outcome()

    def finish_campaign_ambush(self) -> None:
        self.open().finish_campaign_ambush()

    def campaign_ambush_info_count(self) -> int:
        adapter = self.open()
        if adapter._campaign_context is None:
            return 0
        notice = adapter._frame_or_live_observation_oracle().campaign_ambush_notice()
        return int(notice in ("success", "failed"))

    def campaign_remaining_attempts(self):
        return self.open().campaign_remaining_attempts()

    def campaign_stage_entry_allowed(self) -> bool:
        return self.open().campaign_stage_entry_allowed()

    def campaign_map_preparation_committed(self) -> bool:
        return self.open().campaign_map_preparation_committed()

    def confirm_campaign_pre_sortie(self) -> CampaignPreSortieProof:
        return self.open().confirm_campaign_pre_sortie()

    def authorize_campaign_fleet_preparation(
        self, fleet1: int, fleet2: int, submarine: int
    ) -> bool:
        return self.open().authorize_campaign_fleet_preparation(
            fleet1, fleet2, submarine
        )

    def campaign_fleet_preparation_required(self) -> bool:
        return self.open().campaign_fleet_preparation_required()

    def campaign_fleet_row_allowed(self, row_key: str) -> bool:
        return self.open().campaign_fleet_row_allowed(row_key)

    def prepare_campaign_hard_fleets(self) -> CampaignFleetSelectionState:
        return self.open().prepare_campaign_hard_fleets()

    def campaign_fleet_operator_is_hard(self, row_key: str) -> bool:
        return self.open().campaign_fleet_operator_is_hard(row_key)

    def campaign_fleet_operator_hard_satisfied(
        self, row_key: str
    ) -> Optional[bool]:
        return self.open().campaign_fleet_operator_hard_satisfied(row_key)

    def campaign_fleet_operator_in_use(self, row_key: str) -> bool:
        return self.open().campaign_fleet_operator_in_use(row_key)

    def campaign_fleet_operator_selected_fleet(
        self, row_key: str
    ) -> Optional[int]:
        return self.open().campaign_fleet_operator_selected_fleet(row_key)

    def campaign_fleet_dropdown_opened(self) -> bool:
        return self.open().campaign_fleet_dropdown_opened()

    def campaign_fleet_options(self, row_key: str) -> Tuple[Tuple[int, bool], ...]:
        return self.open().campaign_fleet_options(row_key)

    def campaign_fleet_selected_indices(self, row_key: str) -> List[int]:
        return self.open().campaign_fleet_selected_indices(row_key)

    def confirm_campaign_fleet_selection(self) -> CampaignFleetSelectionState:
        return self.open().confirm_campaign_fleet_selection()

    def ensure_campaign_auto_search_roles(
        self, fleet_order: str
    ) -> CampaignAutoSearchRoleState:
        return self.open().ensure_campaign_auto_search_roles(fleet_order)

    def campaign_auto_search_running(self) -> bool:
        return self.open().campaign_auto_search_running()

    def campaign_auto_search_owned(self) -> bool:
        return self.open().campaign_auto_search_owned()

    def campaign_auto_search_sortie_roles(self) -> Optional[CampaignAutoSearchRoleState]:
        return self.open().campaign_auto_search_sortie_roles()

    def campaign_auto_search_map_running(self) -> bool:
        return self.open().campaign_auto_search_map_running()

    def campaign_auto_search_result_visible(self) -> bool:
        return self.open().campaign_auto_search_result_visible()

    def campaign_inherited_auto_search_visible(self) -> bool:
        return self.open().campaign_inherited_auto_search_visible()

    def recover_inherited_campaign_auto_search(
        self,
        stage_code: str,
        fleet_order: str,
        timeout_seconds: float = 1800.0,
    ) -> CampaignAutoSearchCompletionProof:
        return self.open().recover_inherited_campaign_auto_search(
            stage_code,
            fleet_order,
            timeout_seconds=timeout_seconds,
        )

    def close_orphan_campaign_auto_search_result(self) -> bool:
        return self.open().close_orphan_campaign_auto_search_result()

    def confirm_campaign_auto_search_started(self) -> CampaignSortieProof:
        return self.open().confirm_campaign_auto_search_started()

    def wait_campaign_auto_search_completion(
        self, stage_code: str, timeout_seconds: float = 1800.0,
        *, keep_result: bool = False, recovery_handler=None, submarine_handler=None,
    ) -> CampaignAutoSearchCompletionProof:
        return self.open().wait_campaign_auto_search_completion(
            stage_code, timeout_seconds=timeout_seconds, keep_result=keep_result,
            recovery_handler=recovery_handler, submarine_handler=submarine_handler,
        )

    def campaign_submarine_call_battle(self):
        adapter = self.open()
        if adapter._campaign_context is None:
            return False  # Not a Campaign task; leave its original handler untouched.
        return adapter.campaign_submarine_call_battle()

    def campaign_submarine_grid(self, location):
        return self.open().campaign_submarine_grid(location)

    def authorize_campaign_auto_search_continue(self, **values) -> bool:
        return self.open().authorize_campaign_auto_search_continue(**values)

    def continue_campaign_hard_auto_search(self) -> ActionReceipt:
        self.refresh_frame()
        return self.open().continue_campaign_hard_auto_search()

    def ensure_campaign_submarine_auto_mode(self, desired: str) -> str:
        return self.open().ensure_campaign_submarine_auto_mode(desired)

    def campaign_retirement_visible(self) -> bool:
        oracle = self.open().oracle
        # The native campaign recovery handler owns both retirement selection
        # and the enhance-first Dock inherited after an interrupted task.
        return oracle.retirement_selection_visible() or oracle.enhancement_dock_visible()

    def last_campaign_auto_search_completion(
        self,
    ) -> Optional[CampaignAutoSearchCompletionProof]:
        return self.open().last_campaign_auto_search_completion()

    def bind_next_campaign_evidence_owner(self, owner: str) -> None:
        self.open().bind_next_campaign_evidence_owner(owner)

    def consume_campaign_auto_search_evidence(
        self,
        *,
        expected_owner: str,
        expected_stage_code: str,
        expected_mode: str,
    ) -> Optional[CampaignAutoSearchEvidenceBundle]:
        return self.open().consume_campaign_auto_search_evidence(
            expected_owner=expected_owner,
            expected_stage_code=expected_stage_code,
            expected_mode=expected_mode,
        )

    def close_campaign_fleet_dropdown_for_rollback(self) -> None:
        self.open().close_campaign_fleet_dropdown_for_rollback()

    def confirm_campaign_fleet_preparation(
        self,
    ) -> CampaignFleetPreparationProof:
        return self.open().confirm_campaign_fleet_preparation()

    def authorize_campaign_sortie(
        self,
        *,
        use_auto_search: bool,
        use_2x_book: bool,
        submarine_mode: str,
        fleet_order: str,
    ) -> bool:
        return self.open().authorize_campaign_sortie(
            use_auto_search=use_auto_search,
            use_2x_book=use_2x_book,
            submarine_mode=submarine_mode,
            fleet_order=fleet_order,
        )

    def campaign_clear_mode_available(self) -> bool:
        return self.open().campaign_clear_mode_available()

    def campaign_2x_book_selected(self) -> bool:
        return self.open().campaign_2x_book_selected()

    def handle_campaign_2x_book_popup(self) -> bool:
        return self.open().handle_campaign_2x_book_popup()

    def campaign_sortie_committed(self) -> bool:
        return self.open().campaign_sortie_committed()

    def campaign_dock_full_visible(self) -> bool:
        return self.open().campaign_dock_full_visible()

    def campaign_precombat_visible(self) -> bool:
        adapter = self.open()
        adapter._require_campaign_context()
        return adapter._frame_or_live_observation_oracle().campaign_precombat_visible()

    def click_campaign_precombat_back(self) -> ActionReceipt:
        adapter = self.open()
        context = adapter._require_campaign_context()
        oracle = adapter._fresh_input_oracle()
        # Optional recovery evidence must not prevent full-fleet back navigation.
        # A failed correlation leaves the existing six-slot requirement intact.
        try:
            index, identity = oracle.campaign_precombat_fleet_identity()
        except SemanticGateClosed:
            index, identity = None, None
        receipt = oracle.click_campaign_precombat_back()
        context.inherited_fleet_identity = identity
        context.inherited_fleet_index = index
        return receipt

    def click_campaign_dock_full_choice(self, choice: str) -> ActionReceipt:
        return self.open().click_campaign_dock_full_choice(choice)

    def arm_daemon_campaign_map_preparation(self) -> bool:
        return self.open().arm_daemon_campaign_map_preparation()

    def authorize_daemon_campaign_sortie(
        self,
        *,
        fleet1: int,
        fleet2: int,
        submarine: int,
        use_auto_search: bool,
        use_2x_book: bool,
        submarine_mode: str,
        fleet_order: str,
    ) -> bool:
        return self.open().authorize_daemon_campaign_sortie(
            fleet1=fleet1,
            fleet2=fleet2,
            submarine=submarine,
            use_auto_search=use_auto_search,
            use_2x_book=use_2x_book,
            submarine_mode=submarine_mode,
            fleet_order=fleet_order,
        )

    def confirm_daemon_campaign_sortie(self) -> CampaignSortieProof:
        return self.open().confirm_daemon_campaign_sortie()

    def confirm_war_archives_entry_if_present(self) -> Optional[ActionReceipt]:
        return self.open().confirm_war_archives_entry_if_present()

    def confirm_campaign_sortie(self) -> CampaignSortieProof:
        return self.open().confirm_campaign_sortie()

    def research_series(self) -> List[int]:
        return self.open().research_series()

    def research_statuses(self) -> List[str]:
        return self.open().research_statuses()

    def research_detail_stable(self) -> None:
        self.open().research_detail_stable()

    def storage_material_scroll_state(self):
        # Keep the original ALAS Scroll call site and name. StorageUI also
        # uses this resource for its equipment list.
        adapter = self.open()
        adapter._package_gate()
        oracle = adapter._frame_or_live_observation_oracle()
        return oracle.storage_native_scrollbar_state()

    def storage_material_item(self, slot):
        return self.open()._frame_or_live_observation_oracle().storage_material_item(slot)

    def storage_equipment_inventory(self):
        return self.open()._frame_or_live_observation_oracle().storage_equipment_inventory()

    def storage_equipment_selected_count(self):
        return self.open()._frame_or_live_observation_oracle().storage_equipment_selected_count()

    def storage_equipment_selection_result(self):
        """Observe the pending input on the original caller's screenshot boundary.

        No screenshot, wait, or retry is introduced here. A following input
        must first prove this cell's marker and the full stack count delta.
        """
        receipt = getattr(self, '_storage_equipment_selection_pending', None)
        if receipt is None:
            raise SemanticGateClosed('equipment selection has no submitted input')
        return self.open()._frame_or_live_observation_oracle().storage_equipment_selection_postcondition(receipt)

    def _storage_equipment_record_selection(self, oracle):
        pending = getattr(self, '_storage_equipment_selection_pending', None)
        if pending is not None:
            if not oracle.storage_equipment_selection_postcondition(pending):
                raise SemanticGateClosed('equipment selection already submitted; no input replay')
            proven = list(getattr(self, '_storage_equipment_selections_proven', ()))
            if pending not in proven:
                proven.append(pending)
            self._storage_equipment_selections_proven = tuple(proven)
        return getattr(self, '_storage_equipment_selections_proven', ())

    def _storage_equipment_owned_summary(self, oracle):
        opened = getattr(self, '_storage_equipment_summary_open_receipt', None)
        if opened is None:
            return None
        summary = oracle.storage_equipment_summary()
        if summary is not None and summary.generation <= opened.generation:
            raise SemanticGateClosed('equipment summary is older than its entry input')
        return summary

    def _storage_equipment_observe_cancellation(self, oracle):
        if getattr(self, '_storage_equipment_destroy_pending', None) is not None:
            return False  # Cancellation cannot erase an unknown destructive input.
        cancelled = (getattr(self, '_storage_equipment_cancel_receipt', None)
                     or getattr(self, '_storage_equipment_summary_cancel_receipt', None))
        if cancelled is None:
            return False
        if oracle.storage_equipment_summary() is not None:
            return False
        mode = oracle.storage_equipment_mode()
        if mode is None or mode[0].generation <= cancelled.generation:
            return False
        if mode[1] != 'equipment' and not (
                mode[1] == 'selection' and oracle.storage_equipment_selected_count() == 0):
            return False
        self._storage_equipment_last_cancelled = dict(
            action=cancelled, generation=mode[0].generation,
            selections=getattr(self, '_storage_equipment_selections_proven', ()),
            pending=getattr(self, '_storage_equipment_selection_pending', None))
        self._storage_equipment_selection_pending = None
        self._storage_equipment_selections_proven = ()
        self._storage_equipment_summary_open_receipt = None
        self._storage_equipment_summary_cancel_receipt = None
        self._storage_equipment_cancel_receipt = None
        self._storage_equipment_destroy_intent = None
        return True

    def _storage_equipment_observe_destruction(self, oracle):
        request = getattr(self, '_storage_equipment_destroy_pending', None)
        if request is None:
            return False
        def observed(value):
            self._storage_equipment_destroy_last_observation = value
        result = oracle.storage_equipment_destroy_postcondition(request, observe=observed)
        if result is None:
            return False
        self._storage_equipment_destroy_receipts = (
            *getattr(self, '_storage_equipment_destroy_receipts', ()), result)
        self._storage_equipment_selection_pending = None
        self._storage_equipment_selections_proven = ()
        self._storage_equipment_summary_open_receipt = None
        self._storage_equipment_summary_cancel_receipt = None
        self._storage_equipment_cancel_receipt = None
        self._storage_equipment_destroy_intent = None
        self._storage_equipment_destroy_pending = None
        if result.reward_overlay:
            self._storage_equipment_award_request = request
        return True

    def _storage_equipment_observe_reward_close(self, oracle):
        request = getattr(self, '_storage_equipment_award_request', None)
        if request is None or oracle.storage_equipment_disassembly_award(request) is not None:
            return False
        state, ui = oracle._storage_equipment_records()
        closed = getattr(self, '_storage_equipment_award_close_receipt', None)
        if (state.snapshot['pid'] != request.intent.pid
                or state.generation <= (closed.generation if closed else request.action.generation)
                or oracle._storage_equipment_capacity(ui) != (request.intent.capacity_used-request.intent.quantity, request.intent.capacity_total)
                or oracle._storage_equipment_count(ui) != 0):
            raise SemanticGateClosed('equipment reward departure result is unproven')
        self._storage_equipment_last_award_closed = closed
        self._storage_equipment_award_request = None
        self._storage_equipment_award_close_receipt = None
        return True

    def storage_equipment_disassembly_receipts(self):
        return getattr(self, '_storage_equipment_destroy_receipts', ())

    def storage_equipment_disassembly_pending(self):
        return getattr(self, '_storage_equipment_destroy_pending', None)

    def storage_equipment_stability_sample(self):
        return self.open()._frame_or_live_observation_oracle().storage_equipment_stability_sample()

    def storage_stability_sample(self):
        return self.open()._frame_or_live_observation_oracle().storage_stability_sample()

    def storage_equipment_items(self):
        from .contracts import StorageEquipmentCandidate
        observed = self.storage_equipment_inventory()
        pending_filter = getattr(self, '_storage_equipment_filter_pending', None)
        if (pending_filter is not None and observed.selected_count == 0
                and observed.generation > pending_filter['action'].generation
                and all(item.pid == pending_filter['pid'] for item in observed.items)):
            self._storage_equipment_filter_applied = pending_filter
            self._storage_equipment_filter_pending = None
        items = observed.items
        from ...oracle import en_inventory
        if getattr(self, "package", None) == en_inventory.EN and not en_inventory.native_schedule():
            from ..task_lifecycle import current_semantic_task
            if current_semantic_task() != "storage_capacity" or observed.selected_count:
                raise SemanticGateClosed("EN equipment needs an empty, owned recovery selection")
            remaining = self.open()._action_ledger.remaining("storage.disassemble")
            items = tuple(item for item in items if not item.selected and item.fully_visible
                          and item.background_sprite == "bg1" and item.upgrade_level == 0
                          and 0 < item.quantity <= remaining)
        return tuple(StorageEquipmentCandidate(item) for item in items)

    def storage_box_candidate(self, rarity):
        """Replace only native ALAS' box-template observation boundary."""
        from .contracts import StorageBoxCandidate
        if rarity != 1:
            raise AlasSemanticUnmapped('Storage equipment-box candidate mapping is currently available only for T1')
        oracle = self.open()._frame_or_live_observation_oracle()
        if not oracle.storage_material_visible():
            raise SemanticGateClosed('storage material page is absent during box recognition')
        state = oracle.read_state()
        ui = oracle.read_ui_state(check_foreground=False)
        if ui.image_truncated or not state.generation <= ui.generation <= state.generation + 2:
            raise SemanticGateClosed('storage box recognition snapshots are incomplete or incoherent')
        buttons = state.buttons
        pending = False
        for button in sorted(buttons, key=lambda b: (b.point.y, b.point.x) if b.point else (0, 0)):
            if (not button.actionable or '/StoreHouseUI(Clone)/' not in button.path
                    or '/item_scrollview/item_grid/' not in button.path
                    or not button.name.isascii() or not button.name.isdecimal()
                    or not 0 <= button.point.x < oracle.fingerprint.width
                    or not 0 <= button.point.y < oracle.fingerprint.height):
                continue
            icons = tuple(i for i in ui.images if i.path == button.path + '/bg/icon_bg/icon'
                          and i.active_in_hierarchy and i.active_and_enabled and not i.truncated and i.sprite)
            if not icons:
                pending = True
                continue
            if len(icons) != 1:
                raise SemanticGateClosed('storage material icon is ambiguous')
            if icons[0].sprite != '30001':
                continue
            item = oracle.storage_material_item(button.name)
            # This observed T1 appearance only selects an information dialog.
            # The full dialog name/description proves rarity before any use.
            if item.icon_sprite == '30001' and item.background_sprite == 'bg1':
                inspection = None
                if oracle.fingerprint.package == 'com.YoStarEN.AzurLane':
                    from ..en_capacity import inventory_selection
                    from ...oracle.en_inventory import native_schedule
                    if native_schedule() and self.open()._action_ledger.in_native_task:
                        inspection = inventory_selection(oracle, state, ui, item)
                    if not inspection:
                        raise AlasSemanticUnmapped('美服科技箱详情和数量尚未核实，未打开或使用科技箱')
                return StorageBoxCandidate(item.slot, item.display_label, item.icon_sprite, rarity, item.quantity,
                                           inspection=inspection)
        if pending:
            from ...oracle.storage import StorageMaterialItemsPending
            raise StorageMaterialItemsPending('storage item graphics are still loading; native screenshot retry required')
        return None

    def storage_box_amount_quantity(self):
        adapter = self.open()
        # A final native quantity read must see the accepted +/- transition
        # before ALAS computes another multi-click from a stale preview.
        _, amount = adapter._settled_storage_box_amount(adapter._frame_or_live_observation_oracle())
        adapter._storage_box_amount_observed = amount.name, amount.quantity
        if amount.proof:
            adapter._storage_box_amount_key = amount.proof[:-1]
        return amount.quantity

    def storage_box_confirmed_quantity(self, receipt):
        """Return the actual count proved by the fresh confirmation input."""
        quantity = getattr(receipt, 'quantity', None)
        if (getattr(receipt, 'semantic_id', None) != 'storage/box/amount/confirm'
                or type(quantity) is not int or quantity <= 0):
            raise AlasSemanticUnmapped('Storage box count requires its accepted typed confirmation receipt')
        return quantity

    def inspect_storage_material_item(self, slot, *, expected_label, expected_icon):
        return self.open()._fresh_input_oracle().click_storage_material_item(
            slot, expected_label=expected_label, expected_icon=expected_icon)

    def click_storage_box_detail(self, action, *, expected_name, expected_rarity):
        return self.open()._fresh_input_oracle().click_storage_box_detail(
            action, expected_name=expected_name, expected_rarity=expected_rarity)

    def click_storage_box_amount(self, action, *, expected_name, expected_rarity,
                                 expected_quantity):
        return self.open()._fresh_input_oracle().click_storage_box_amount(
            action, expected_name=expected_name, expected_rarity=expected_rarity,
            expected_quantity=expected_quantity)

    def storage_material_scroll_drag_toward(self, position):
        # Pointer-down routing is an asynchronous native observation. The live
        # oracle owns its fresh query and single drag; ALAS owns retries/target.
        # Each query/progress poll needs a new coherent immutable frame, not
        # a split live state/UI pair. Reuse the existing frame acquisition and
        # preserve the final live routing, foreground and progress checks.
        def observe():
            self.refresh_frame()
            return self.open()._require_frame_observation_oracle()

        adapter = self.open()
        adapter._package_gate()
        return adapter._live_oracle.drag_storage_native_scroll_toward(
            position, observation_oracle=observe)

    def research_page_stable(self) -> None:
        self.open().research_page_stable()

    def research_finished_index(self) -> Optional[int]:
        return self.open().research_finished_index()

    def tactical_slots(self) -> Tuple[TacticalSlotState, ...]:
        return self.open().tactical_slots()

    def tactical_remaining_seconds(self) -> Tuple[int, ...]:
        return self.open().tactical_remaining_seconds()

    def tactical_candidate_ships(self) -> Tuple[TacticalCandidateShipState, ...]:
        return self.open().tactical_candidate_ships()

    def tactical_skills(self) -> Tuple[TacticalSkillState, ...]:
        return self.open().tactical_skills()

    def tactical_books(self) -> Tuple[TacticalBookState, ...]:
        from ...oracle.errors import SemanticTacticalBookLoading
        from .contracts import AlasSemanticActionDeferred

        adapter = self.open()
        try:
            return adapter.tactical_books()
        except SemanticTacticalBookLoading as missing:
            generation = missing.generation
        # Native ALAS compares consecutive lists. Give it only a complete
        # list, never a partial grid with changed indices or a fabricated
        # empty list. A frozen lease cannot acquire the later item icons.
        for _ in range(10):
            time.sleep(.15)
            self.refresh_frame()
            reader = adapter._require_frame_observation_oracle()
            state = reader.read_state()
            if state.generation <= generation:
                continue
            if reader._blocking_rules(state, 'tactical/book/item'):
                raise AlasSemanticActionDeferred('战术学院教材列表被遮挡，未选择教材')
            try:
                return adapter.tactical_books()
            except SemanticTacticalBookLoading as missing:
                generation = missing.generation
        raise AlasSemanticActionDeferred('战术学院教材图标未加载完整，未选择教材')

    def tactical_select_book(self, position: int) -> ActionReceipt:
        return self.open().tactical_select_book(position)

    def tactical_book_selected(self, position: int) -> bool:
        return self.open().tactical_book_selected(position)

    def tactical_select_suitable_ship(
        self, favourite: bool, min_level: int, start_index: int
    ) -> bool:
        return self.open().tactical_select_suitable_ship(
            favourite, min_level, start_index
        )

    def tactical_select_first_trainable_skill(self) -> bool:
        return self.open().tactical_select_first_trainable_skill()

    def commission_rows(self) -> Tuple[CommissionRowState, ...]:
        from ...oracle.errors import (SemanticCommissionStatusDeferred, SemanticCommissionStatusMissing,
                                      SemanticCommissionViewportPending)
        adapter = self.open()
        context = adapter._commission_context
        receipt = context.tab_receipt if context else None
        if receipt is None:
            return adapter.commission_rows()
        context.tab_receipt = None
        # Native Switch.set can see the tab highlight before its rows move
        # into view. Refresh observations only, never repeat the accepted tap.
        sent = getattr(getattr(adapter, "_live_oracle", None), "input_dispatch_count", None)
        gap = previous = None
        for attempt in range(12):
            view = adapter._require_frame_observation_oracle()
            generation = view.read_state().generation
            if generation <= receipt.generation or not view.image_selected(receipt.semantic_id):
                raise SemanticCommissionViewportPending("委托列表与本次切页不一致")
            try:
                rows = adapter.commission_rows()
            except SemanticCommissionStatusMissing as exc:
                previous = None
                if (receipt.semantic_id != "commission/nav/urgent" or exc.generation != generation
                        or adapter._live_oracle.input_dispatch_count != sent
                        or context.start_receipt is not None or context.selected_signature is not None
                        or context.reward_prior_claims):
                    raise
                if attempt == 11 or time.monotonic() >= context.passive_transition_until:
                    if gap is None or gap[0] != exc.key or gap[1] >= generation:
                        raise
                    reward = context.reward_proof
                    claim = context.reward_claim_receipt
                    if (claim is None) != (reward is None) or (claim is not None and (
                            claim.semantic_id != "reward/commission/finish"
                            or reward.claim_generation != claim.generation
                            or not claim.generation < reward.generation < receipt.generation
                            or reward.after_finished_count != 0 or reward.before_finished_count <= 0
                            or not reward.close_semantic_ids)):
                        raise
                    raise SemanticCommissionStatusDeferred(receipt, (gap[1], generation), reward) from exc
                gap = exc.key, generation
            except SemanticCommissionViewportPending:
                gap = previous = None
            else:
                gap = None
                # A recycled Unity row may show another commission's title
                # for one frame. Ignore only running countdown changes.
                layout = tuple((r.index, r.name, r.level, r.status, r.type_sprite, r.button.bounds)
                               for r in rows)
                if previous and generation > previous[0] and layout == previous[1]:
                    return rows
                previous = generation, layout
            if attempt == 11 or time.monotonic() >= context.passive_transition_until:
                raise SemanticNavigationPending(receipt.semantic_id, receipt, generation,
                                                '委托标签已切换，列表尚未稳定')
            time.sleep(.15)
            self.refresh_frame()

    def commission_is_empty(self) -> bool:
        return self.open().commission_is_empty()

    def commission_scroll_state(self) -> CommissionScrollState:
        return self.open().commission_scroll_state()

    def _observe_commission_scroll(self, operation):
        from ..managed_recovery import active_recovery
        recovery = active_recovery(self)
        if recovery is None:
            return operation()
        before = recovery.oracle.input_dispatch_count
        proof = operation()
        if proof is not None:
            recovery.record.setdefault("commission_scrolls", []).append(dict(
                start=proof.before_generation, end=proof.after_generation,
                count=recovery.oracle.input_dispatch_count - before))
        return proof

    def commission_scroll_next(self) -> Optional[CommissionScrollProof]:
        return self._observe_commission_scroll(self.open().commission_scroll_next)

    def commission_scroll_to_top(self) -> Optional[CommissionScrollProof]:
        return self._observe_commission_scroll(self.open().commission_scroll_to_top)

    def minigame_scroll_visible(self) -> bool:
        return self.open().minigame_scroll_visible()

    def minigame_scroll_set(self, position: float) -> bool:
        self.refresh_frame()
        return self.open().minigame_scroll_set(position)

    def commission_reward_pending(self) -> bool:
        return self.open().commission_reward_pending()

    def commission_reward_allowed(self) -> bool:
        return self.open().commission_reward_allowed()

    def commission_reward_claimed(self) -> bool:
        return self.open().commission_reward_claimed()

    def confirm_commission_reward(self) -> CommissionRewardProof:
        return self.open().confirm_commission_reward()

    def commission_reward_arrived_after_claim(self, minimum_generation: int) -> bool:
        return self.open().commission_reward_arrived_after_claim(minimum_generation)

    def commission_start_allowed(self) -> bool:
        return self.open().commission_start_allowed()

    def commission_selection_active(self) -> bool:
        return self.open().commission_selection_active()

    def commission_detail_state(self) -> CommissionDetailState:
        return self.open().commission_detail_state()

    def commission_start_confirmed(self) -> bool:
        return self.open().commission_start_confirmed()

    def commission_start_proof(self) -> CommissionStartProof:
        return self.open().commission_start_proof()

    def close_started_commission_detail(self) -> ActionReceipt:
        return self.open().close_started_commission_detail()

    def cancel_tactical_continue_if_present(self) -> bool:
        return self.open().cancel_tactical_continue_if_present()

    def click_if_present(self, button: Any) -> Optional[ActionReceipt]:
        """Dispatch a presence-driven ALAS click only if its target remains."""

        try:
            return self.click(button, require_present=True)
        except SemanticTargetMissing:
            return None
        except SemanticInputBlocked as exc:
            if (exc.semantic_id == 'os/map/order'
                    and exc.blockers in (('loading',), ('operation-siren-order',))):
                adapter = self.open()
                entry = getattr(adapter, '_operation_siren_order_entry_receipt', None)
                if entry is None or exc.generation <= entry.generation:
                    raise
                self.refresh_frame()
                oracle = adapter._frame_or_live_observation_oracle()
                state = oracle.read_state()
                blockers = oracle._blocking_rules(state, 'os/map/order')
                if (state.generation >= exc.generation
                        and tuple(rule.blocker_id for rule in blockers) == ('operation-siren-order',)
                        and oracle.operation_siren_order_panel_visible()):
                    # The already accepted entry reached its panel between
                    # native presence detection and input admission. Let
                    # order_enter recognize it on its next screenshot.
                    return None
                if (state.generation >= exc.generation
                        and len(oracle._matches(state, 'os/map/order')) == 1
                        and blockers and all(rule.blocker_id == 'loading' for rule in blockers)):
                    # An earlier accepted entry owns this loading handoff.
                    # No input is repeated; the original Order loop takes
                    # its next screenshot and handles the resulting page.
                    return None
                raise
            if exc.semantic_id != 'os/map/order' or exc.blockers != ('event-story',):
                raise
            # A first-visit story can mount after ORDER_ENTER's presence
            # check. No order input occurred. Give the original Order loop
            # its new screenshot so its existing handle_map_event owns it.
            self.refresh_frame()
            if not self.open()._frame_or_live_observation_oracle().event_story_dialogue_visible():
                raise
            return None

    def campaign_story_black(self) -> bool:
        oracle = self.open().oracle
        if oracle.daily_combat_visible():
            self._daily_combat_seen_at = time.monotonic()
            return False
        if oracle.daily_battle_result_visible():
            return False
        if time.monotonic() - getattr(
            self, "_daily_combat_seen_at", float("-inf")
        ) <= 20.0:
            return False
        return self.open().campaign_story_black()

    def daily_current_active(self) -> bool:
        return self.open().daily_current_active()

    def daily_current_kind(self) -> str:
        return self.open().daily_current_kind()

    def daily_current_remain(self) -> int:
        return self.open().daily_current_remain()

    def daily_detail_visible(self) -> bool:
        return self.open().daily_detail_visible()

    def daily_fleet_index(self) -> int:
        return self.open().daily_fleet_index()

    def click_daily_fleet(self, direction: str) -> ActionReceipt:
        self.refresh_frame()
        return self.open().click_daily_fleet(direction)

    def daily_execution_receipts(self) -> Tuple[ActionReceipt, ...]:
        return self.open().daily_execution_receipts()

    def daily_quick_complete(self) -> bool:
        return self.open().daily_quick_complete()

    def complete_daily_battle_result(self) -> Tuple[ActionReceipt, ...]:
        return self.open().complete_daily_battle_result()

    def daily_execution_active(self) -> bool:
        return self.open().daily_execution_active()

    def current_raid_result_active(self) -> bool:
        return self.open().current_raid_result_active()

    def exercise_execute_allowed(self) -> bool:
        return self.open().exercise_execute_allowed()

    def exercise_refresh_allowed(self) -> bool:
        return self.open().exercise_refresh_allowed()

    def exercise_duel_hp(self) -> Tuple[float, float]:
        return self.open()._frame_or_live_observation_oracle().exercise_duel_hp()

    def exercise_quit_low_hp(self) -> Tuple[ActionReceipt, ...]:
        """Quit an Exercise duel through the exact official pause flow."""

        adapter = self.open()
        oracle = adapter.oracle
        receipts = []
        # During a live run bind both HP and the pause target to a single
        # fresh ALAS frame. The native result handler owns a finished duel.
        pause = getattr(adapter, '_fresh_input_oracle', lambda: oracle)()
        if not pause.exercise_combat_pause_menu_visible():
            before_inputs = oracle.input_dispatch_count
            try:
                receipts.append(pause.click_exercise_combat_pause())
            except SemanticGateClosed as exc:
                if (str(exc) != 'exercise combat identity is not proven'
                        or oracle.input_dispatch_count != before_inputs
                        or oracle._matches(oracle.read_state(), 'exercise/combat/pause')):
                    raise
                # A duel can finish between native ALAS' leased HP read and
                # this fresh pause input. Await only the exact result within
                # the existing pause deadline; do not submit another action
                # or decide victory here. Native ALAS reads the next frame.
                deadline = time.monotonic() + 10.0
                while time.monotonic() < deadline:
                    if (oracle.input_dispatch_count != before_inputs
                            or oracle._matches(oracle.read_state(), 'exercise/combat/pause')):
                        raise exc
                    if oracle.daily_battle_result_visible():
                        return ()
                    time.sleep(0.2)
                raise exc
            _report_exercise_input(adapter, receipts[-1])
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            if oracle.exercise_combat_pause_menu_visible():
                break
            if receipts:
                # The duel can also finish *after* a single accepted pause.
                # Keep its receipt, but leave the grade (and outcome) to ALAS.
                state = oracle.read_state()
                if (state.generation > receipts[-1].generation
                        and oracle._daily_battle_result_buttons(state)
                        and oracle.exercise_duel_grade(state, oracle.read_ui_state())
                        and oracle.input_dispatch_count == before_inputs + 1):
                    return ()
            time.sleep(0.2)
        else:
            raise SemanticGateClosed("Exercise pause menu did not appear")
        receipts.append(oracle.click_exercise_combat_leave())
        _report_exercise_input(adapter, receipts[-1])
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            if oracle.exercise_combat_quit_confirm_visible():
                break
            time.sleep(0.2)
        else:
            raise SemanticGateClosed("Exercise quit confirmation did not appear")
        receipts.append(oracle.click_exercise_combat_quit_confirm())
        _report_exercise_input(adapter, receipts[-1])
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            if (oracle.daily_precombat_visible() and oracle.exercise_page_visible()
                    and not oracle._blocking_rules(oracle.read_state(), 'daily/precombat/back')):
                return tuple(receipts)
            time.sleep(0.25)
        raise SemanticGateClosed("Exercise quit did not return to preparation")

    def exercise_wait_overview(self, timeout_seconds: float = 15.0) -> None:
        """Wait for Exercise ownership after its preparation overlay is gone."""

        oracle = self.open().oracle
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            if (
                oracle.exercise_page_visible()
                and not oracle.daily_precombat_visible()
                and not oracle.exercise_opponent_detail_visible()
            ):
                return
            time.sleep(0.25)
        raise SemanticGateClosed("Exercise overview did not stabilize")

    def _close_inspected_rival(self, reader, powers, power, levels, receipt, before_inputs):
        adapter = self.open()
        oracle = adapter.oracle
        from ...oracle.exercise_rival import panel

        state = reader.read_state()
        # A newly mounted panel can already contain all the level labels
        # while its background still ignores input. Never resend a close.
        identity = panel(reader, state, reader.read_ui_state())
        if (identity.powers != powers or identity.selected != power or identity.levels != levels
                or state.generation <= receipt.generation or type(before_inputs) is not int
                or oracle.input_dispatch_count != before_inputs + 1):
            raise SemanticGateClosed("Exercise rival changed after selection")
        time.sleep(.25)
        self.refresh_frame()
        reader = adapter._require_frame_observation_oracle()
        if (reader.read_state().generation <= state.generation
                or oracle.input_dispatch_count != before_inputs + 1):
            raise SemanticGateClosed("Exercise rival did not advance before closing")
        _report_exercise_input(adapter, reader.click_exercise_opponent_back(expected=identity))

    def exercise_opponents(self) -> Tuple[Tuple[Tuple[int, int], Tuple[int, ...]], ...]:
        """Inspect all four rivals with a fresh, closed-loop detail transition."""

        adapter = self.open()
        oracle = adapter.oracle
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            try:
                self.refresh_frame()
                reader = adapter._require_frame_observation_oracle()
                powers = tuple(
                    reader.exercise_opponent_power(index) for index in range(1, 5)
                )
                break
            except SemanticGateClosed:
                time.sleep(0.25)
        else:
            raise SemanticGateClosed("Exercise rival powers did not stabilize")
        result = []
        for index, power in enumerate(powers, start=1):
            deadline = time.monotonic() + 20.0
            target = "exercise/opponent/{0}".format(index)
            while True:
                # Powers, or the previous detail's confirmed return, already
                # supplied this overview frame. Input still enforces its age.
                before_inputs = getattr(oracle, 'input_dispatch_count', None)
                try:
                    receipt = reader.click(target)
                    break
                except StaleFrameError:
                    if (type(before_inputs) is not int
                            or oracle.input_dispatch_count != before_inputs
                            or time.monotonic() >= deadline):
                        raise
                    self.refresh_frame()
                    reader = adapter._require_frame_observation_oracle()
                except SemanticInputBlocked as exc:
                    # The preceding rival's return can briefly mount Loading
                    # over the overview. Re-read within the existing detail
                    # deadline only after a classified no-input refusal.
                    if (exc.semantic_id != target or exc.blockers != ('loading',)
                            or type(before_inputs) is not int
                            or oracle.input_dispatch_count != before_inputs
                            or time.monotonic() >= deadline
                            or not reader.exercise_page_visible()):
                        raise
                    time.sleep(0.25)
                    self.refresh_frame()
                    reader = adapter._require_frame_observation_oracle()
            _report_exercise_input(adapter, receipt)
            while time.monotonic() < deadline:
                try:
                    self.refresh_frame()
                    reader = adapter._require_frame_observation_oracle()
                    if reader.exercise_opponent_detail_visible():
                        # Identity, fleet levels and the closing input share
                        # one fresh detail frame rather than repeated ADB polls.
                        levels = reader.exercise_opponent_levels()
                        break
                except SemanticGateClosed:
                    pass
                time.sleep(0.25)
            else:
                # A submitted selection may leave the original four rivals
                # visible. Do not click again or assume that a level was read.
                # Only a fresh, unobstructed overview permits task-local delay.
                self.refresh_frame()
                reader = adapter._require_frame_observation_oracle()
                state = reader.read_state()
                if (receipt.semantic_id == target and state.generation > receipt.generation
                        and type(before_inputs) is int and oracle.input_dispatch_count == before_inputs + 1
                        and reader.exercise_page_visible()
                        and not reader.daily_precombat_visible()
                        and not any(b.active_in_hierarchy and '/RivalInfoUI(Clone)/' in b.path
                                    for b in state.buttons)
                        and not reader._blocking_rules(state, target)
                        and tuple(reader.exercise_opponent_power(i) for i in range(1, 5)) == powers):
                    raise SemanticNavigationPending(
                        target, receipt, state.generation, "Exercise rival detail did not appear")
                raise SemanticGateClosed("Exercise rival detail did not appear")
            if receipt.generation > reader.read_ui_state().generation:
                raise SemanticGateClosed("Exercise rival detail predates its selection")
            self._close_inspected_rival(reader, powers, power, levels, receipt, before_inputs)
            deadline = time.monotonic() + 20.0
            while time.monotonic() < deadline:
                self.refresh_frame()
                reader = adapter._require_frame_observation_oracle()
                if (reader.exercise_page_visible()
                        and not any(button.active_in_hierarchy
                                    and '/RivalInfoUI(Clone)/' in button.path
                                    for button in reader.read_state().buttons)):
                    # Overview controls remain mounted below RivalInfo while
                    # its closing animation still intercepts input. The next
                    # rival needs the actual detail departure, not its underlay.
                    break
                time.sleep(0.25)
            else:
                raise SemanticGateClosed("Exercise rival detail did not close")
            result.append((power, levels))
        return tuple(result)

    def complete_exercise_battle_result(self, timeout_seconds: float = 60.0) -> Tuple[ActionReceipt, ...]:
        """Drain the exact Exercise grade/reward/statistics stack to its page."""

        deadline = time.monotonic() + timeout_seconds
        receipts: List[ActionReceipt] = []
        while time.monotonic() < deadline:
            award_action = False
            try:
                # Result waits may outlive the previous screenshot lease.
                # Classify and act on one newly captured immutable frame;
                # dispatch still performs the live input preflight.
                self.refresh_frame()
                adapter = self.open()
                oracle = adapter._require_frame_observation_oracle()
                if oracle.exercise_page_visible():
                    return tuple(receipts)
                if oracle.exercise_merit_shop_visible():
                    action = oracle.click_exercise_merit_shop_close
                elif oracle.exercise_reward_item_info_visible():
                    action = oracle.click_exercise_reward_item_info_cancel
                elif oracle.award_info_page_visible():
                    action = oracle.click_exercise_award_info_close
                    award_action = True
                elif oracle.daily_battle_result_visible():
                    action = oracle.click_daily_battle_result
                else:
                    action = None
            except SemanticGateClosed as exc:
                # A busy result transition may briefly stop publishing. Retry
                # observation inside the existing deadline; never retry input.
                if str(exc) != 'observer snapshot is stale':
                    raise
                time.sleep(0.25)
                continue
            if action is None:
                time.sleep(0.25)
                continue
            before_inputs = getattr(oracle, 'input_dispatch_count', None)
            try:
                receipts.append(action())
            except SemanticTargetMissing:
                # A reward layer may unmount between the presence read and
                # its guarded click. Re-observe inside the same deadline;
                # never turn a dispatched/uncertain input into a retry.
                if (not award_action or not isinstance(before_inputs, int)
                        or oracle.input_dispatch_count != before_inputs):
                    raise
                time.sleep(0.25)
                continue
            _report_exercise_input(adapter, receipts[-1])
            time.sleep(1.0)
        raise SemanticGateClosed("Exercise result stack did not return to overview")

    def click_daily_back(self) -> ActionReceipt:
        self.refresh_frame()
        return self.open().click_daily_back()

    def begin_mission_reward(self, daily: bool, weekly: bool) -> None:
        self.open().begin_mission_reward(daily=daily, weekly=weekly)

    def begin_login(self) -> None:
        adapter = self.open()
        adapter.begin_login()
        if self._game_manager_restart_pending:
            adapter._login_flow.extend_passive_transition(120.0)
            self._game_manager_restart_pending = False

    def end_login(self) -> None:
        if self.adapter is not None:
            self.adapter.end_login()

    def end_mission_reward(self) -> None:
        if self.adapter is not None:
            self.adapter.end_mission_reward()

    def mission_reward_active(self) -> bool:
        return bool(
            self.adapter is not None and self.adapter.mission_reward_active()
        )

    def mail_reward_active(self) -> bool:
        return bool(self.adapter is not None and self.adapter.mail_reward_active())

    def validate_mail_config(self, **values: object) -> AlasMailConfigSnapshot:
        return self.open().validate_mail_config(**values)

    def mission_claim_allowed(self) -> bool:
        return self.open().mission_claim_allowed()

    def claim_weekly_mission_progress_once(self) -> Optional[ActionReceipt]:
        return self.open().claim_weekly_mission_progress_once()

    def begin_mail(self) -> None:
        self.open().begin_mail()

    def end_mail(self) -> None:
        if self.adapter is not None:
            self.adapter.end_mail()

    def begin_supply_pack(self) -> None:
        self.open().begin_supply_pack()

    def begin_battle_pass(self) -> None:
        self.open().begin_battle_pass()

    def end_battle_pass(self) -> None:
        if self.adapter is not None:
            self.adapter.end_battle_pass()

    def battle_pass_active(self) -> bool:
        return bool(
            self.adapter is not None and self.adapter.battle_pass_active()
        )

    def begin_data_key(self, *, force_collect: bool) -> None:
        self.open().begin_data_key(force_collect=force_collect)

    def end_data_key(self) -> None:
        if self.adapter is not None:
            self.adapter.end_data_key()

    def war_archives_campaign_visible(self) -> bool:
        self.refresh_frame()
        return self.open().war_archives_campaign_visible()

    def war_archives_data_key_count(self) -> Tuple[int, int]:
        self.refresh_frame()
        return self.open().war_archives_data_key_count()

    def open_war_archives_campaign(
        self, event: str, category: str
    ) -> ActionReceipt:
        self.refresh_frame()
        return self.open().open_war_archives_campaign(event, category)

    def end_supply_pack(self) -> None:
        if self.adapter is not None:
            self.adapter.end_supply_pack()

    def supply_pack_active(self) -> bool:
        return bool(
            self.adapter is not None and self.adapter.supply_pack_active()
        )

    def begin_minigame(self) -> None:
        self.open().begin_minigame()

    def end_minigame(self) -> None:
        if self.adapter is not None:
            self.adapter.end_minigame()

    def minigame_active(self) -> bool:
        return bool(self.adapter is not None and self.adapter.minigame_active())

    def minigame_play_allowed(self) -> bool:
        return self.open().minigame_play_allowed()

    def minigame_prepare_default_ticket(self) -> int:
        self.refresh_frame()
        return self.open().minigame_prepare_default_ticket()

    def minigame_ticket_selection(self) -> Tuple[int, int]:
        self.refresh_frame()
        return self.open()._frame_or_live_observation_oracle().new_year_challenge_ticket_count()

    def minigame_help_visible(self) -> bool:
        self.refresh_frame()
        return self.open().oracle.new_year_challenge_help_visible()

    def minigame_close_help(self) -> ActionReceipt:
        self.refresh_frame()
        return self.open().oracle.click_new_year_challenge_help()

    def minigame_result(self) -> Optional[Tuple[int, int]]:
        self.refresh_frame()
        return self.open()._frame_or_live_observation_oracle().new_year_challenge_result()

    def minigame_attack_state(self) -> Tuple[int, int, bool]:
        self.refresh_frame()
        return self.open().oracle.new_year_challenge_attack_state()

    def minigame_attack(self, key: str) -> Optional[ActionReceipt]:
        self.refresh_frame()
        context = self.open()._require_minigame_context()
        if context.play_receipt is None:
            raise SemanticGateClosed("minigame attack used before admitted start")
        return self.open().oracle.click_new_year_challenge_attack_key(key)

    def minigame_attack_combo(
        self, first_key: str
    ) -> Tuple[ActionReceipt, ...]:
        self.refresh_frame()
        context = self.open()._require_minigame_context()
        if context.play_receipt is None:
            raise SemanticGateClosed("minigame combo used before admitted start")
        return self.open().oracle.click_new_year_challenge_attack_combo(first_key)

    def minigame_tick(
        self, first_key: str
    ) -> Tuple[Optional[Tuple[int, int]], int, Tuple[ActionReceipt, ...]]:
        self.refresh_frame()
        context = self.open()._require_minigame_context()
        if context.play_receipt is None:
            raise SemanticGateClosed("minigame tick used before admitted start")
        return self.open().oracle.new_year_challenge_tick(first_key)

    def minigame_exit_new_year(self) -> Tuple[ActionReceipt, ...]:
        """Return from Fushun prepare/list to the stable game-room page."""

        self.refresh_frame()
        adapter = self.open()
        context = adapter._require_minigame_context()
        receipts = []
        if adapter.oracle.new_year_challenge_result() is not None:
            receipts.append(adapter.oracle.click_new_year_challenge_result_close())
            context.passive_transition_until = time.monotonic() + 12.0
            time.sleep(0.5)
            self.refresh_frame()
        try:
            adapter.oracle.new_year_challenge_ticket_count()
        except SemanticGateClosed:
            pass
        else:
            receipts.append(
                adapter.oracle.click_new_year_challenge_prepare_control("back")
            )
            context.passive_transition_until = time.monotonic() + 12.0
            time.sleep(0.75)
            self.refresh_frame()
        if not adapter.oracle.game_room_page_visible():
            raise SemanticGateClosed(
                "new-year challenge exit did not restore the game room"
            )
        return tuple(receipts)

    def begin_commission(self) -> None:
        self.open().begin_commission()

    def end_commission(self) -> None:
        if self.adapter is not None:
            self.adapter.end_commission()

    def begin_tactical(self) -> None:
        self.open().begin_tactical()

    def end_tactical(self) -> None:
        if self.adapter is not None:
            self.adapter.end_commission()

    def begin_research(self) -> None:
        self.open().begin_research()

    def end_research(self) -> None:
        if self.adapter is not None:
            self.adapter.end_research()

    def begin_dorm(self, *, commission_recovery: bool = False) -> None:
        self.open().begin_dorm(commission_recovery=commission_recovery)

    def end_dorm(self) -> None:
        if self.adapter is not None:
            self.adapter.end_dorm()

    def begin_build(self) -> None:
        self.open().begin_build()

    def end_build(self) -> None:
        if self.adapter is not None:
            self.adapter.end_build()

    def begin_campaign_pre_sortie(
        self, stage_code: str, mode: str = "normal"
    ) -> None:
        self.open().begin_campaign_pre_sortie(stage_code, mode=mode)

    def prepare_campaign_run(self) -> None:
        self.open().prepare_campaign_run()

    def campaign_pre_sortie_stage_code(self) -> str:
        return self.open().campaign_pre_sortie_stage_code()

    def end_campaign_pre_sortie(self) -> None:
        if self.adapter is not None:
            self.adapter.end_campaign_pre_sortie()

    def campaign_pre_sortie_active(self) -> bool:
        return bool(
            self.adapter is not None
            and self.adapter.campaign_pre_sortie_active()
        )

    def validate_campaign_fleet_config(
        self, **values: object
    ) -> AlasFleetConfigSnapshot:
        return self.open().validate_campaign_fleet_config(**values)

    def validate_campaign_hp_control_config(
        self, **values: object
    ) -> AlasHpControlConfigSnapshot:
        return self.open().validate_campaign_hp_control_config(**values)

    def validate_campaign_enemy_priority_config(
        self, **values: object
    ) -> AlasEnemyPriorityConfigSnapshot:
        return self.open().validate_campaign_enemy_priority_config(**values)

    def validate_campaign_submarine_config(
        self, **values: object
    ) -> AlasSubmarineConfigSnapshot:
        return self.open().validate_campaign_submarine_config(**values)

    def campaign_hard_remain(self) -> int:
        return self.open().campaign_hard_remain()

    def supports_raid_layout(self, event: str) -> bool:
        return self.open().supports_raid_layout(event)

    def raid_remain(self, event: str, mode: str) -> int:
        return self.open().raid_remain(event=event, mode=mode)

    def raid_page_visible(self, event: str) -> bool:
        return self.open().raid_page_visible(event=event)

    def click_event_story_skip_confirm(self) -> ActionReceipt:
        return self.open().click_event_story_skip_confirm()

    def click_event_story_option(self, option_index: int) -> ActionReceipt:
        adapter = self.open()
        if (option_index == -2 and getattr(getattr(adapter.oracle, 'fingerprint', None), 'package', None)
                == 'com.bilibili.azurlane'):
            from ..opsi_scanner import resource_scan, wait_for_return
            from ..task_lifecycle import current_semantic_task
            # InfoHandler refreshed this lease after selecting the native
            # index. Keep the label proof and dispatch on that same frame.
            reader = adapter._require_frame_observation_oracle()
            source = resource_scan(reader)
            if source:
                adapter._package_gate()
                receipt = adapter._record_event_story_transition(reader.click_event_story_option(option_index))
                adapter._record_direct_action(current_semantic_task(), receipt)
                try:
                    wait_for_return(self, adapter, source, receipt)
                except Exception as exc:
                    error = SemanticGateClosed('扫描装置已选择资源，本次结果未核实，未再次提交')
                    error.input_outcome_uncertain = True
                    raise error from exc
                return receipt
        return adapter.click_event_story_option(option_index)

    def click_event_story_skip(self) -> ActionReceipt:
        return self.open().click_event_story_skip()

    def click_raid_stage(self, event: str, mode: str) -> ActionReceipt:
        return self.open().click_raid_stage(event=event, mode=mode)

    def click_raid_advanced_challenge(self, event: str) -> ActionReceipt:
        return self.open().click_raid_advanced_challenge(event=event)

    def enter_raid_page(self, event: str) -> ActionReceipt:
        return self.open().enter_raid_page(event=event)

    def click_raid_home(self, event: str) -> ActionReceipt:
        return self.open().click_raid_home(event=event)

    def raid_fleet_selection_visible(self, event: str) -> bool:
        return self.open().raid_fleet_selection_visible(event=event)

    def raid_fleet_ready(self, event: str) -> bool:
        return self.open().raid_fleet_ready(event=event)

    def click_raid_fleet_back(self, event: str) -> ActionReceipt:
        return self.open().click_raid_fleet_back(event=event)

    def click_raid_fleet_start(self, event: str) -> ActionReceipt:
        return self.open().click_raid_fleet_start(event=event)

    def click_raid_fleet_recommend(self, event: str) -> ActionReceipt:
        return self.open().click_raid_fleet_recommend(event=event)

    def raid_multiple_sortie_visible(self, event: str) -> bool:
        return self.open().raid_multiple_sortie_visible(event=event)

    def raid_multiple_sortie_state(self, event: str) -> RaidMultipleSortieState:
        return self.open().raid_multiple_sortie_state(event=event)

    def click_raid_multiple_sortie_back(self, event: str) -> ActionReceipt:
        return self.open().click_raid_multiple_sortie_back(event=event)

    @staticmethod
    def _login_probe_is_transient(adapter: AlasSemanticAdapter, exc: Exception) -> bool:
        snapshot = adapter._login_flow.snapshot()
        return bool(
            snapshot.active
            and time.monotonic() <= snapshot.passive_transition_until
            and (
                isinstance(exc, ObserverTransportError)
                or str(exc)
                in (
                    "observer snapshot is stale",
                    "observer endpoints are not generation-coherent",
                    "Msgbox snapshots are not coherent",
                    "game activity is not top-resumed",
                )
            )
        )

    def server_maintenance_visible(self) -> bool:
        adapter = self.open()
        try:
            if adapter._frame_or_live_observation_oracle().enabled("overlay/network-reconnect/confirm"):
                # This passive owner probe shares the login boot grace with
                # maintenance; a transient SDK activity can hide Unity here.
                # ui_additional still owns actual NetworkDown input.
                return False
            return adapter.server_maintenance_visible()
        except (SemanticGateClosed, ObserverTransportError) as exc:
            if self._login_probe_is_transient(adapter, exc):
                return False
            raise

    def client_version_update_required(self) -> bool:
        return self.open()._frame_or_live_observation_oracle().client_version_update_required()

    def login_update_in_progress(self) -> bool:
        adapter = self.open()
        try:
            return adapter.login_update_in_progress()
        except (SemanticGateClosed, ObserverTransportError) as exc:
            if self._login_probe_is_transient(adapter, exc):
                return False
            raise

    def _login_update_restart_required_on_frame(
        self, adapter: AlasSemanticAdapter
    ) -> bool:
        """Evaluate update completion from one coherent immutable frame."""

        live_oracle = adapter.oracle
        from ...adapter.errors import StaleFrameError
        refreshed = False
        try:
            frame_oracle = adapter._require_frame_observation_oracle()
        except StaleFrameError:
            self.refresh_frame()
            refreshed = True
            frame_oracle = adapter._require_frame_observation_oracle()

        def evaluate(reader):
            # The latch belongs to this process; a provisional positive must
            # not consume it before the fresh restart proof is evaluated.
            reader._login_update_seen = live_oracle._login_update_seen
            reader._login_update_restart_consumed = live_oracle._login_update_restart_consumed
            return reader.login_update_restart_required()

        required = evaluate(frame_oracle)
        if required and not refreshed:
            self.refresh_frame()
            frame_oracle = adapter._require_frame_observation_oracle()
            required = evaluate(frame_oracle)
        if frame_oracle._login_update_restart_consumed:
            live_oracle._login_update_restart_consumed = True
        return required

    def restart_game_for_manager(self) -> bool:
        """Cold-restart the configured game for ALAS GameManager ownership."""

        factory = self._runtime_handle_factory
        if factory is None or self.package_process_lease is not None:
            raise SemanticGateClosed(
                "game-manager restart requires an owned ADB runtime"
            )
        if self.adapter is not None:
            self.adapter.end_login()
        self.adapter = None
        self._release_owned_runtime_handle()
        factory.restart_game(self.component)
        # GameManager's LoginHandler owns the next login-flow boundary.  Mark
        # the freshly restarted process so that boundary receives the same
        # boot grace as an in-flow post-update restart without nesting flows.
        self._game_manager_restart_pending = True
        if self.trace is not None:
            self.trace.emit("semantic.game_manager.restart")
        return True

    def run_mission_reward(
        self,
        daily: bool = True,
        weekly: bool = True,
        timeout_seconds: float = 30.0,
        allow_claim_once: bool = False,
    ) -> Union[MissionRunReceipt, MissionClaimReceipt]:
        return self.open().run_mission_reward(
            daily=daily,
            weekly=weekly,
            timeout_seconds=timeout_seconds,
            allow_claim_once=allow_claim_once,
        )

    def claim_mission_rewards_once(
        self,
        timeout_seconds: float = 30.0,
    ) -> MissionClaimReceipt:
        return self.open().claim_mission_rewards_once(
            timeout_seconds=timeout_seconds,
        )

    @staticmethod
    def reject_raw_input(operation: str) -> None:
        AlasSemanticAdapter.reject_raw_input(operation)
