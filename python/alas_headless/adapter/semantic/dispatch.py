"""Dispatch for the typed ALAS boundary."""

from __future__ import annotations

import time
from typing import Union
from ...oracle.private_quarters import PrivateQuartersPhysicsReceipt

from typing import Any
from ...semantic_oracle import ActionReceipt
from .dispatch_result import UNHANDLED
from .resources import (
    BUILD_POOL_NAVBAR_PATTERN,
    BUILD_SIDE_NAVBAR_PATTERN,
    CAMPAIGN_FLEET_BAR_PATTERN,
    COMMISSION_ROW_PATTERN,
    MISSION_NAVBAR_PATTERN,
    UI_PAGE_CHECK_RESOURCES,
)


class DispatchAdapterPorts:
    """Dispatch ports on the shared adapter context."""

    def _appear_once(self, button: Any) -> bool:
        if self._observation_oracle_override is not None:
            return self._appear_once_bound(button)
        self._observation_oracle_override = self._frame_or_live_observation_oracle()
        try:
            return self._appear_once_bound(button)
        finally:
            self._observation_oracle_override = None

    def _appear_once_bound(self, button: Any) -> bool:
        name = self._button_name(button)
        result = self._appear_priority(name)
        if result is not UNHANDLED:
            return result
        result = self._appear_guild(name)
        if result is not UNHANDLED:
            return result
        campaign_stage_code = getattr(
            button, "semantic_campaign_stage_code", None
        )
        result = self._appear_campaign_stage(name, campaign_stage_code)
        if result is not UNHANDLED:
            return result
        semantic_id = self._meowfficer_contextual_target(name)
        if semantic_id is None:
            semantic_id = self._mappings.get(name)
        if semantic_id is None and name in ("EVENT_CHECK", "SP_CHECK"):
            # Original event families request either page marker for the
            # LevelSelectSPFullUI selector. Both keep the complete typed proof;
            # neither enters the generic input mapping.
            semantic_id = "event/mode/story"
        if (
            not self._login_flow.active
            and semantic_id is None
            and name in UI_PAGE_CHECK_RESOURCES
            and name != "RESHMENU_CHECK"
            and self.oracle.exists("research-menu/page/back")
        ):
            # SelectTechnologyUI is an owned top-level menu.  Once its exact
            # root is present, unmapped ALAS page probes cannot describe the
            # current page and must not fan out into unrelated task readers.
            # RESHMENU_CHECK is the one virtual page marker handled below.
            return False
        result = self._appear_opsi_order(name, semantic_id)
        if result is not UNHANDLED:
            return result
        result = self._appear_tactical(name, semantic_id)
        if result is not UNHANDLED:
            return result
        result = self._appear_confirmation(name)
        if result is not UNHANDLED:
            return result
        result = self._appear_opsi(name, semantic_id)
        if result is not UNHANDLED:
            return result
        result = self._appear_event(name, semantic_id)
        if result is not UNHANDLED:
            return result
        result = self._appear_meta(name, semantic_id)
        if result is not UNHANDLED:
            return result
        result = self._appear_login(name)
        if result is not UNHANDLED:
            return result
        result = self._appear_mail_entry(name)
        if result is not UNHANDLED:
            return result
        result = self._appear_rewards(name)
        if result is not UNHANDLED:
            return result
        result = self._appear_blocking_overlay(name)
        if result is not UNHANDLED:
            return result
        result = self._appear_event_selector(name, semantic_id)
        if result is not UNHANDLED:
            return result
        result = self._appear_passive_surface(name, semantic_id)
        if result is not UNHANDLED:
            return result
        result = self._appear_unmapped(name, semantic_id)
        if result is not UNHANDLED:
            return result
        self._package_gate()
        result = self._appear_context(name, semantic_id)
        if result is not UNHANDLED:
            return result
        result = self._appear_pages(name)
        if result is not UNHANDLED:
            return result
        result = self._appear_campaign(name)
        if result is not UNHANDLED:
            return result
        result = self._appear_research(name)
        if result is not UNHANDLED:
            return result
        result = self._appear_dorm(name)
        if result is not UNHANDLED:
            return result
        result = self._appear_minigame(name, button)
        if result is not UNHANDLED:
            return result
        result = self._appear_build(name)
        if result is not UNHANDLED:
            return result
        result = self._appear_navigation(name, semantic_id)
        if result is not UNHANDLED:
            return result
        result = self._appear_mail(name)
        if result is not UNHANDLED:
            return result
        result = self._appear_fallback(name, semantic_id)
        if result is not UNHANDLED:
            return result

    def click(self, button: Any) -> Union[ActionReceipt, PrivateQuartersPhysicsReceipt]:
        name = button if isinstance(button, str) else getattr(button, 'name', None)
        target = {'BACK_ARROW': 'commission/page/back',
                  'REWARD_GOTO_COMMISSION': 'reward/commission/go',
                  'REWARD_GOTO_COMMISSION_WHITE': 'reward/commission/go',
                  'REWARD_GOTO_MAIN': 'reward/page/back',
                  'MAIN_GOTO_REWARD': 'main/more',
                  'MAIN_GOTO_REWARD_WHITE': 'main/more',
                  'MAIN_GOTO_DORMMENU': 'main/live',
                  'MAIN_GOTO_DORMMENU_WHITE': 'main/live',
                  'MAIN_GOTO_FLEET': 'main/formation',
                  'MAIN_GOTO_FLEET_WHITE': 'main/formation',
                  'DORMMENU_GOTO_ACADEMY': 'dorm-menu/academy'}.get(name) if isinstance(name, str) else None
        prior = getattr(self, '_commission_navigation_handoff', None)
        if (target is not None and prior is not None
                and prior[0].semantic_id == target
                and self.oracle.input_dispatch_count == prior[1]
                and time.monotonic() <= prior[2]):
            reader = self._frame_or_live_observation_oracle()
            state = reader.read_state()
            blockers = reader._blocking_rules(state, target)
            destination = {'commission/page/back': 'reward/page/back',
                           'reward/commission/go': 'commission/page/back',
                           'reward/page/back': 'main/battle',
                           'main/more': 'reward/page/back',
                           'main/live': 'dorm-menu/dorm',
                           'main/formation': None,
                           'dorm-menu/academy': 'academy/page/back'}[target]
            sources = reader._matches(state, target)
            source_pending = bool(not blockers and len(sources) == 1
                                  and sources[0].actionable
                                  and sources[0].path == prior[0].path)
            if (state.generation > prior[0].generation
                    and (source_pending
                         or (blockers and all(rule.blocker_id == 'loading' for rule in blockers))
                         or (not reader.observation_target_present(target)
                             and (reader.gems_farming_formation_visible()
                                  if target == 'main/formation'
                                  else reader.enabled(destination))))):
                # Native ui_goto can repeat its departing screenshot edge.
                # Main's two theme aliases can also repeat an accepted live
                # menu entry while its source is still actionable (r602).
                # Reuse only our latest accepted navigation; native polling
                # still owns the destination and no additional input is sent.
                return prior[0]
        receipt = self._click_once(button)
        if (getattr(receipt, 'semantic_id', None) == 'academy/game-room'
                and getattr(getattr(self.oracle, 'fingerprint', None), 'package', None)
                == 'com.YoStarEN.AzurLane'):
            # The translated client can still publish Academy during the
            # transition. Wait for the destination before ALAS probes again.
            # GameHall controls use delegated raycasts. Observe the page
            # landmarks rather than waiting for a direct Button raycast.
            deadline = time.monotonic() + 12.0
            while time.monotonic() < deadline:
                state = self._live_oracle.read_state()
                if (state.generation > receipt.generation
                        and self._live_oracle.game_room_page_visible()
                        and not self._live_oracle._blocking_rules(state, 'game-room/back')):
                    break
                time.sleep(.2)
        if (target is not None and getattr(receipt, 'semantic_id', None) == target
                and type(self.oracle.input_dispatch_count) is int):
            self._commission_navigation_handoff = (
                receipt, self.oracle.input_dispatch_count, time.monotonic() + 12.0)
        if (getattr(receipt, 'semantic_id', None) == 'commission/page/back'
                and getattr(getattr(self.oracle, 'fingerprint', None), 'package', None)
                == 'com.YoStarEN.AzurLane'):
            # GOTO_MAIN and BACK_ARROW both leave Commission via the
            # sidebar. Its root mounts before Loading releases its raycast.
            # Wait on live state, never on the pre-navigation ALAS frame.
            self._live_oracle.wait_for('reward/page/back', timeout_seconds=12.0,
                                       minimum_generation=receipt.generation)
        return receipt

    def _click_once(self, button: Any) -> Union[ActionReceipt, PrivateQuartersPhysicsReceipt]:
        if self._operation_siren_camera_grid(button):
            return self.click_operation_siren_camera_grid(button)
        if self._campaign_grid_location(button) is not None:
            return self.click_campaign_combat_grid(button)
        name = self._button_name(button)
        result = self._click_priority(name)
        if result is not UNHANDLED:
            return result
        campaign_stage_code = getattr(
            button, "semantic_campaign_stage_code", None
        )
        result = self._click_archives(name)
        if result is not UNHANDLED:
            return result
        result = self._click_login(name)
        if result is not UNHANDLED:
            return result
        semantic_id = self._meowfficer_contextual_target(name)
        if semantic_id is None:
            semantic_id = self._mappings.get(name)
        result = self._click_opsi_order(name)
        if result is not UNHANDLED:
            return result
        result = self._click_campaign_confirmation(name)
        if result is not UNHANDLED:
            return result
        navbar_match = MISSION_NAVBAR_PATTERN.fullmatch(name)
        commission_row_match = COMMISSION_ROW_PATTERN.fullmatch(name)
        build_side_navbar_match = BUILD_SIDE_NAVBAR_PATTERN.fullmatch(name)
        build_pool_navbar_match = BUILD_POOL_NAVBAR_PATTERN.fullmatch(name)
        campaign_fleet_bar_match = CAMPAIGN_FLEET_BAR_PATTERN.fullmatch(name)
        result = self._click_rewards(name)
        if result is not UNHANDLED:
            return result
        result = self._click_opsi_mission(name)
        if result is not UNHANDLED:
            return result
        result = self._click_minigame(name)
        if result is not UNHANDLED:
            return result
        result = self._click_mail_blocked(name)
        if result is not UNHANDLED:
            return result
        result = self._click_campaign_strategy(name)
        if result is not UNHANDLED:
            return result
        result = self._click_back(name)
        if result is not UNHANDLED:
            return result
        result = self._click_daily(name)
        if result is not UNHANDLED:
            return result
        result = self._click_guild(name)
        if result is not UNHANDLED:
            return result
        result = self._click_admission(name, semantic_id, campaign_stage_code, navbar_match, commission_row_match, build_side_navbar_match, build_pool_navbar_match)
        if result is not UNHANDLED:
            return result
        self._package_gate()
        result = self._click_campaign_stage(name, campaign_stage_code)
        if result is not UNHANDLED:
            return result
        result = self._click_campaign_fleet(name, campaign_fleet_bar_match)
        if result is not UNHANDLED:
            return result
        result = self._click_campaign_preparation(name, semantic_id)
        if result is not UNHANDLED:
            return result
        result = self._click_build_nav(build_side_navbar_match, build_pool_navbar_match)
        if result is not UNHANDLED:
            return result
        result = self._click_tactical(name)
        if result is not UNHANDLED:
            return result
        result = self._click_research(name)
        if result is not UNHANDLED:
            return result
        result = self._click_dorm(name)
        if result is not UNHANDLED:
            return result
        result = self._click_build(name)
        if result is not UNHANDLED:
            return result
        result = self._click_main(name, semantic_id)
        if result is not UNHANDLED:
            return result
        result = self._click_mail_manager(name)
        if result is not UNHANDLED:
            return result
        result = self._click_confirmation(name)
        if result is not UNHANDLED:
            return result
        result = self._click_mapped(name, semantic_id)
        if result is not UNHANDLED:
            return result
        result = self._click_commission(name, button, semantic_id, commission_row_match)
        if result is not UNHANDLED:
            return result
        result = self._click_mail(name)
        if result is not UNHANDLED:
            return result
        result = self._click_reward_navigation(name, navbar_match)
        if result is not UNHANDLED:
            return result
        result = self._click_mission(name)
        if result is not UNHANDLED:
            return result
