"""Opsi for the typed ALAS boundary."""

from __future__ import annotations

import math
from numbers import Real
import re
import time
from dataclasses import replace
from typing import Any, Optional, Tuple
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
    SemanticTargetMissing,
)
from .contracts import _OperationSirenGlobeSwipeIntent, AlasSemanticActionDeferred, AlasSemanticUnmapped
from .dispatch_result import UNHANDLED
from ...oracle.opsi_map import FleetBetweenCells, OffscreenCellBoundsPending, OperationSirenMapSwipeIntent
from ...oracle.opsi_map import reviewed_logging_tower, reviewed_scanning_device
from ...oracle.opsi_merchant import FieldMerchant
from ...oracle.opsi_zones import EN_SPECIAL_ZONES
from ...oracle.contracts import Point
from ...oracle.errors import SemanticFrameTransition, SemanticInputBlocked


class OpsiAdapterPorts:
    """Opsi ports on the shared adapter context."""

    @staticmethod
    def _operation_siren_camera_grid(button):
        return (getattr(button, 'semantic_os_cell', None) is not None
                and (getattr(button, 'is_logging_tower', False) is True
                     or getattr(button, 'is_scanning_device', False) is True))

    def click_operation_siren_camera_grid(self, grid):
        """Adapt original reviewed map-event clicks, preserving native wait loops."""
        self._package_gate()
        cell = getattr(grid, 'semantic_os_cell', None)
        dimensions = getattr(grid, 'semantic_os_dimensions', None)
        if (not isinstance(cell, tuple) or len(cell) != 2
                or any(type(v) is not int or v < 0 for v in cell)
                or not isinstance(dimensions, tuple) or len(dimensions) != 2
                or not self._operation_siren_camera_grid(grid)):
            raise SemanticGateClosed('operation siren camera grid has no reviewed event input')
        state = self.oracle.operation_siren_map_geometry(
            getattr(grid, 'semantic_os_zone', None), rows=dimensions[0], columns=dimensions[1])
        targets = [c for c in state.cells if (c.column-1, c.row-1) == cell]
        attachments = [a for a in state.attachments if (a.column-1, a.row-1) == cell]
        reviewed_event = (reviewed_logging_tower if getattr(grid, 'is_logging_tower', False) is True
                          else reviewed_scanning_device)
        if (len(targets) != 1 or targets[0].button_path != getattr(grid, 'semantic_path', None)
                or len(attachments) != 1 or not reviewed_event(attachments[0])):
            raise SemanticGateClosed('operation siren camera event identity changed before input')
        centers = [c for c in state.cells if c.bounds.contains(Point(640.0, 360.0))]
        if len(centers) != 1:
            raise SemanticGateClosed('operation siren camera center is absent or ambiguous')
        target, center = targets[0], centers[0]
        receipt = self.oracle.click_operation_siren_relative_grid(
            (target.column-center.column, target.row-center.row), expected_path=target.button_path)
        # The selected cell is a destination, not evidence of arrival. Leave
        # the native walk loop in charge of story, combat and reward handling.
        self._operation_siren_event_walk = (
            receipt.generation, state.zone_name, dimensions, state.current_fleet, target.node, None)
        return receipt

    def _operation_siren_walk_arrived(self, reader):
        pending = self._operation_siren_event_walk
        if pending is None:
            return True
        initial, zone, shape, fleet, target, prior = pending
        ui = reader.read_ui_state()
        if ui.generation <= initial or (prior is not None and ui.generation <= prior):
            return False
        model = reader._operation_siren_selected_fleet_model(ui)
        if model is not None:
            if fleet and model['fleet_index'] != fleet:
                raise SemanticGateClosed('operation siren fleet changed during event walk')
            if type(model.get('moving_known')) is not bool or type(model.get('moving')) is not bool:
                raise SemanticGateClosed('operation siren event movement state is malformed')
            # The view reference can briefly disappear as a walk starts.
            # Unknown motion clears the prior sample and proves no arrival.
            if (not model['moving_known'] or model['moving']
                    or (model['column'], model['row']) != (ord(target[0])-65, int(target[1:])-1)):
                self._operation_siren_event_walk = (*pending[:5], None)
                return False
        # A stationary model can be published before its native shadow
        # arrives. Retain the exact original join, never use a nearest cell.
        try:
            grid = reader.operation_siren_map_geometry(zone, rows=shape[0], columns=shape[1])
        except (FleetBetweenCells, OffscreenCellBoundsPending):
            self._operation_siren_event_walk = (*pending[:5], None)
            return False
        if (not grid.current_fleet or (fleet and grid.current_fleet != fleet)
                or grid.generation != ui.generation):
            raise SemanticGateClosed('operation siren event walk fleet is not coherent')
        if dict(grid.fleet_cells).get(grid.current_fleet) != target:
            self._operation_siren_event_walk = (*pending[:5], None)
            return False
        if prior is None:
            self._operation_siren_event_walk = (initial, zone, shape, grid.current_fleet, target, ui.generation)
            return False
        self._operation_siren_event_walk = None
        return True

    def operation_siren_map_geometry(self, zone_name: str, *, rows: int, columns: int):
        # A failed observation must not leave the preceding camera view armed.
        self._operation_siren_camera_geometry = None
        self._package_gate()
        state = self._frame_or_live_observation_oracle().operation_siren_map_geometry(
            zone_name, rows=rows, columns=columns)
        self._operation_siren_camera_geometry = state
        return state

    def operation_siren_map_swipe_owned(self):
        return (self._campaign_context is None and self._operation_siren_camera_geometry is not None
                and self._operation_siren_allows_passive_probe())

    def begin_operation_siren_map_swipe_vector(self, vector, *, box, random_range, padding,
            duration, whitelist_area, blacklist_area, name, distance_check):
        self._package_gate()
        if not self.operation_siren_map_swipe_owned() or self._operation_siren_map_swipe_intent is not None:
            raise SemanticGateClosed('operation siren camera swipe is not owned or already armed')
        if not isinstance(name,str) or re.fullmatch(r'MAP_SWIPE_-?[0-9]+_-?[0-9]+',name) is None:
            raise SemanticGateClosed('operation siren camera gesture name is malformed')
        vector=self._campaign_swipe_pair(vector,'operation siren camera vector')
        bounds=self._campaign_swipe_box(box,'operation siren camera box')
        timing=self._campaign_swipe_pair(duration,'operation siren camera duration')
        self._campaign_swipe_areas(whitelist_area,'operation siren preferred areas')
        blacklist=self._campaign_swipe_areas(blacklist_area,'operation siren forbidden areas')
        # Padding chooses the original sampler's placement, not the input
        # target. Final endpoints still must match this intent, remain in its
        # box and pass the Oracle's fresh typed drag/movement proof. Likewise,
        # keep the original call's duration range instead of a baseline tuple.
        if (isinstance(padding,bool) or not isinstance(padding,Real)
                or not math.isfinite(padding) or padding<0
                or not 0<timing[0]<=timing[1]):
            raise SemanticGateClosed('operation siren camera selection arguments are malformed')
        if not 0<=bounds[0]<bounds[2]<=1280 or not 0<=bounds[1]<bounds[3]<=720:
            raise SemanticGateClosed('operation siren camera box left the semantic screen')
        if tuple(random_range)!=(0,0,0,0) or distance_check is not True:
            # These sampler modes need a different final-vector relationship.
            # No input has occurred; defer only this port's task until its mode
            # is understood, rather than terminating unrelated native tasks.
            raise AlasSemanticUnmapped('operation siren camera sampler mode is unsupported')
        intent=OperationSirenMapSwipeIntent(name,vector,bounds,timing,self._operation_siren_camera_geometry,blacklist)
        self._operation_siren_map_swipe_intent=intent
        return intent

    def end_operation_siren_map_swipe_vector(self,intent):
        if self._operation_siren_map_swipe_intent is not intent:
            raise SemanticGateClosed('operation siren camera swipe token changed')
        self._operation_siren_map_swipe_intent=None

    def _dispatch_operation_siren_map_swipe(self,p1,p2,*,duration,name,distance_check):
        intent=self._operation_siren_map_swipe_intent
        if intent is None or name!=intent.name or distance_check is not True:
            raise SemanticGateClosed('operation siren camera swipe final arguments changed')
        start=self._campaign_swipe_pair(p1,'operation siren camera start')
        end=self._campaign_swipe_pair(p2,'operation siren camera end')
        if any(not v.is_integer() for v in (*start,*end)):
            raise SemanticGateClosed('operation siren camera endpoints are not integral')
        start=tuple(map(int,start));end=tuple(map(int,end))
        left,top,right,bottom=intent.box
        if any(not left<=x<=right or not top<=y<=bottom for x,y in (start,end)):
            raise SemanticGateClosed('operation siren camera endpoint left original ALAS box')
        actual_vector=tuple(b-a for a,b in zip(start,end))
        # ALAS random_rectangle_vector_opted applies point_limit to both
        # endpoints. A requested vector can therefore shorten at the native
        # box boundary; interior changes, reversal and extension still differ
        # from that original gesture. The Oracle proves the actual drag path
        # and resulting native map movement below.
        for a,b,delta,requested,lower,upper in zip(
                start,end,actual_vector,map(round,intent.pixel_vector),
                (left,top),(right,bottom)):
            if delta==requested:
                continue
            if not ((requested<0 and requested<=delta<=0 and (a==upper or b==lower))
                    or (requested>0 and 0<=delta<=requested and (a==lower or b==upper))):
                # No input was sent: an unrecognized native sampler result
                # is a local port incompatibility. Reuse ALAS' task failure
                # interval instead of terminating unrelated scheduled tasks.
                raise AlasSemanticUnmapped('operation siren camera vector changed beyond native boundary clipping')
        if (isinstance(duration,bool) or not isinstance(duration,(int,float)) or not math.isfinite(duration)
                or not (intent.duration_range[0]<=duration<=intent.duration_range[1]
                        or intent.duration_range[0]*2.5<=duration<=intent.duration_range[1]*2.5)):
            raise SemanticGateClosed('operation siren camera swipe duration changed')
        # ALAS tests continuous path samples with threshold=0: only the
        # rectangle interior is forbidden. Rounding an intermediate point
        # onto an edge invents an intersection the native sampler rejected.
        count=int(math.hypot(*map(round,intent.pixel_vector))//70)+1
        for index in range(count+1):
            x,y=(b-v*index/count for b,v in zip(end,actual_vector))
            if any(area[0]<x<area[2] and area[1]<y<area[3]
                    for area in intent.blacklist_areas):
                # Native sampling can exhaust its bounded attempts and return
                # a rejected candidate. No input occurred: defer this port's
                # task while independent scheduled work remains usable.
                raise AlasSemanticUnmapped(
                    'operation siren camera sampler produced an ALAS forbidden path; no input submitted')
        return self.oracle.operation_siren_map_swipe(intent.geometry,start,end,round(duration*1000))

    def _operation_siren_allows_passive_probe(self) -> bool:
        now = time.monotonic()
        if self._meta_beacon_active or self._meta_assist_active:
            return True
        if self._operation_siren_combat_active:
            return True
        if self._operation_siren_auto_search_active:
            return True
        if (now <= self._operation_siren_entry_transition_until
                and getattr(self.oracle, 'daily_navigation_visible', lambda: False)()):
            # An exact unobscured Daily page ends the old OpSi entry/exit
            # observation lease. Otherwise its blanket passive misses hide
            # Daily's own detail check and repeat an already completed entry.
            self._operation_siren_entry_transition_until = 0.0
        if now <= max(
            self._operation_siren_entry_transition_until,
            self._operation_siren_auto_search_transition_until,
            self._operation_siren_page_remount_until,
        ):
            return True
        if (
            getattr(
                self.oracle,
                "operation_siren_local_map_visible",
                lambda: False,
            )()
            or getattr(
                self.oracle,
                "operation_siren_globe_visible",
                lambda: False,
            )()
        ):
            return True
        if self.oracle.exists("os/voucher/back"):
            return True
        return False

    def begin_operation_siren_startup_recovery(
        self,
        timeout_seconds: float = 300.0,
    ) -> None:
        """Own one bounded Operation Siren resume transition.

        ALAS can be restarted while an already-enabled Siren auto-search is
        loading or fighting. During that interval neither the local-map nor
        globe hierarchy is mounted, so a fresh adapter cannot infer the owner
        from UI alone. The Operation Siren task entry supplies that missing
        provenance explicitly and only for this bounded startup interval.
        Exact map/globe observations clear the lease early.
        """

        self._package_gate()
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(float(timeout_seconds))
            or float(timeout_seconds) <= 0.0
            or float(timeout_seconds) > 600.0
        ):
            raise ValueError(
                "Operation Siren startup recovery timeout must be in (0, 600]"
            )
        self._operation_siren_entry_transition_until = (
            time.monotonic() + float(timeout_seconds)
        )
        # A fresh process cannot distinguish a resumed long-running search
        # from a short page transition until the official switch is readable.
        # Keep only passive probes owned; operation_siren_auto_search_state()
        # clears this provisional owner as soon as exact OFF is observed.
        self._operation_siren_auto_search_active = True
        self._operation_siren_startup_search_provisional = True
        self._operation_siren_auto_search_completed_empty = False

    def begin_operation_siren_page_remount(
        self,
        timeout_seconds: float = 300.0,
    ) -> None:
        """Own one bounded OS map -> main -> OS lifecycle remount."""

        self._package_gate()
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(float(timeout_seconds))
            or float(timeout_seconds) <= 0.0
            or float(timeout_seconds) > 600.0
        ):
            raise ValueError(
                "Operation Siren page remount timeout must be in (0, 600]"
            )
        self._operation_siren_page_remount_until = (
            time.monotonic() + float(timeout_seconds)
        )

    def end_operation_siren_page_remount(self) -> None:
        self._operation_siren_page_remount_until = 0.0

    def operation_siren_state(self) -> OperationSirenState:
        self._package_gate()
        state = self.oracle.operation_siren_state()
        self._operation_siren_entry_transition_until = 0.0
        self._operation_siren_entry_receipt = None
        self._operation_siren_globe_map_receipt = None
        return state

    def operation_siren_mission_entry_available(self) -> bool:
        """Prove the local-map mission-list entrance is actionable now."""

        # The button remains mounted below some OS panels, so raw existence
        # is insufficient. ``enabled`` preserves the unique target, raycast,
        # bounds, blocker, foreground, and fresh-frame gates at this boundary.
        self._package_gate()
        if self.oracle.operation_siren_mission_list_visible():
            return False
        self.oracle.operation_siren_state()
        return self.oracle.enabled("os/map/mission-list")

    def operation_siren_mission_overview_remaining(self) -> int:
        """Only expose a partial batch after confirming its transfer."""
        if self._opsi_overview_pending is not None or self._opsi_expected_missions is not None:
            raise AlasSemanticActionDeferred("mission transfer still requires list confirmation")
        return self._opsi_overview_remaining

    def operation_siren_stronghold_percentage(self) -> int:
        self._package_gate()
        return self.oracle.operation_siren_stronghold_percentage()

    def operation_siren_auto_search_state(self, *, settle_return: bool = False) -> str:
        self._package_gate()
        previous = self._operation_siren_off_sample
        self._operation_siren_off_sample = None
        if time.monotonic() <= self._operation_siren_auto_search_transition_until:
            # The exact OFF control was just committed.  Its post-click route
            # legitimately unmounts the local-map shell while loading battle,
            # so map-option bookkeeping must not reinterpret that transition
            # as a second OFF state or an unknown page.
            return "on"
        # A secured zone can retain auto-search from the previous map. Use
        # the same frame as ALAS's map probe, not a later switch under a
        # reward or a loader. An exact ON owns this encounter even when the
        # native loop never needed to click OFF in the new zone.
        reader = (self._require_frame_observation_oracle() if settle_return
                  else self._frame_or_live_observation_oracle())
        self._check_operation_siren_merchant(reader)
        state = reader.operation_siren_auto_search_state()
        if settle_return and state == "off" and self._operation_siren_auto_search_active:
            # The map briefly exposes OFF between combat and its reward.
            # Give ALAS another screenshot before it commits an enable attempt.
            snapshot = reader.read_state()
            key = (snapshot.snapshot['pid'], snapshot.scene_handle, self.oracle.input_dispatch_count)
            now = time.monotonic()
            if (previous is None or previous[0] != key or snapshot.generation < previous[1]
                    or now - previous[2] > 6):
                previous = (key, snapshot.generation, now)
            if snapshot.generation == previous[1] or now - previous[2] < 0.35:
                self._operation_siren_off_sample = previous
                raise SemanticFrameTransition("Operation Siren OFF is settling after auto search")
        if state == "on":
            self._operation_siren_auto_search_transition_until = 0.0
            self._operation_siren_auto_search_active = True
            self._operation_siren_startup_search_provisional = False
            self._operation_siren_auto_search_completed_empty = False
        else:
            if (
                self._operation_siren_auto_search_active
                and not self._operation_siren_startup_search_provisional
            ):
                self._operation_siren_auto_search_completed_empty = True
            self._operation_siren_auto_search_active = False
            self._operation_siren_startup_search_provisional = False
        return state

    def operation_siren_auto_search_completed_empty(self) -> bool:
        """Whether an exact enable attempt naturally returned to OFF."""

        self._package_gate()
        return self._operation_siren_auto_search_completed_empty

    def mark_operation_siren_auto_search_completed_empty(self) -> None:
        """Record the original ALAS loop's exact settled-OFF conclusion."""

        self._package_gate()
        if self._operation_siren_auto_search_active:
            # The original loop owns a separate bounded unchanged-OFF timer.
            # It can therefore prove the no-event result before our longer
            # post-click loading allowance expires.  Re-read the exact typed
            # switch here and collapse that transition only for settled OFF.
            if self.oracle.operation_siren_auto_search_state() != "off":
                raise SemanticGateClosed(
                    "cannot complete auto search while its transition is active"
                )
            self._operation_siren_auto_search_transition_until = 0.0
            self._operation_siren_auto_search_active = False
            self._operation_siren_startup_search_provisional = False
        self._operation_siren_auto_search_completed_empty = True

    def operation_siren_auto_search_transition_active(self) -> bool:
        """Report the bounded post-enable transition separately from ON."""

        self._package_gate()
        return (
            time.monotonic()
            <= self._operation_siren_auto_search_transition_until
        )

    def operation_siren_auto_search_info_count(self) -> int:
        self._package_gate()
        return self._frame_or_live_observation_oracle().operation_siren_auto_search_info_count()

    def operation_siren_current_fleet(self) -> int:
        self._package_gate()
        return self.oracle.operation_siren_current_fleet()

    def operation_siren_current_fleet_defeated(self) -> bool:
        self._package_gate()
        fleet = self.oracle.operation_siren_current_fleet()
        # Skip only a fleet that already lost its own Month Boss attempt.
        # Map-chibi ``marks/damage/1`` can appear on a stacked neighbour
        # while another fleet walks, and is not original ALAS' left HUD.
        return self.operation_siren_fleet_already_defeated(fleet)

    def operation_siren_fleet_already_defeated(self, fleet: int) -> bool:
        """Return whether this exact fleet already lost its own Month Boss attempt.

        Boss-room clicks can remount the left ``fleet_bar`` onto a stacked
        neighbour.  Callers that already know the turn's fleet must not read
        that HUD number.
        """

        if type(fleet) is not int or fleet not in {1, 2, 3, 4}:
            raise SemanticGateClosed(
                "operation siren defeated-fleet index is malformed"
            )
        return fleet in self._operation_siren_defeated_fleets

    def operation_siren_current_fleet_needs_repair(self) -> bool:
        self._package_gate()
        return self.oracle.operation_siren_current_fleet_needs_repair()

    def operation_siren_precombat_visible(self) -> bool:
        self._package_gate()
        return self.oracle.operation_siren_precombat_visible()

    def operation_siren_precombat_info_visible(self) -> bool:
        self._package_gate()
        return self.oracle.operation_siren_precombat_info_visible()

    def operation_siren_low_resolve_prompt_visible(self) -> bool:
        self._package_gate()
        return self.oracle.operation_siren_low_resolve_prompt_visible()

    def click_operation_siren_low_resolve_cancel(self) -> ActionReceipt:
        self._package_gate()
        # The prompt belongs to the fleet the client currently has selected.
        # A stacked neighbour can remount fleet_bar after a boss click; using
        # a stale combat-fleet snapshot would mark the next turn as already
        # lost.
        fleet = self.oracle.operation_siren_current_fleet()
        receipt = self.oracle.click_operation_siren_low_resolve_cancel()
        self._operation_siren_defeated_fleets.add(fleet)
        return receipt

    def click_operation_siren_precombat_info(self) -> ActionReceipt:
        self._package_gate()
        return self.oracle.click_operation_siren_precombat_info()

    def click_operation_siren_precombat_start(self) -> ActionReceipt:
        self._package_gate()
        receipt = self.oracle.click_operation_siren_precombat_start()
        self._operation_siren_combat_active = True
        return receipt

    def operation_siren_combat_committed(self) -> bool:
        # Strategic search spans local auto-search ON/OFF cycles. Its accepted
        # task still owns the final battle/result and native interrupt after a
        # local OFF observation; this is ownership, not an executing assertion.
        return bool(self._operation_siren_combat_active or getattr(
            self, '_operation_siren_strategic_search_owned', False))

    def operation_siren_battle_result_visible(self) -> bool:
        self._package_gate()
        return self.oracle.operation_siren_battle_result_visible()

    def operation_siren_battle_result_grade(self) -> str:
        self._package_gate()
        return self.oracle.operation_siren_battle_result_grade()

    def click_operation_siren_battle_result(self) -> ActionReceipt:
        self._package_gate()
        if not self.oracle.operation_siren_battle_result_visible():
            raise SemanticGateClosed("operation siren battle result is absent")
        return self.oracle.click_daily_battle_result()

    def complete_operation_siren_combat_if_map_restored(self) -> bool:
        """Release combat ownership on an exact unobstructed OS map."""

        if (not self._operation_siren_combat_active
                or self._meta_beacon_active or self._meta_assist_active):
            # META shares the legacy combat-active latch, but its native
            # expected_end owns return to WorldBoss, never an OS map probe.
            return False
        # The map hierarchy remains mounted under grade and reward overlays.
        # Do not release ownership until those exact result surfaces are gone.
        if self.oracle.daily_battle_result_visible():
            return False
        if getattr(self.oracle, 'operation_siren_battle_statistics_visible', lambda: False)():
            return False
        if self.oracle.award_info_page_visible():
            return False
        if not self.oracle.operation_siren_local_map_visible():
            return False
        self._operation_siren_combat_active = False
        return True

    def begin_operation_siren_boss_combat(self) -> None:
        """Own a boss encounter reached directly from the local map.

        Operation Siren bosses can enter CombatUI without mounting a
        pre-combat start button.  Require an exact typed boss radar target
        before arming result ownership so the shared combat result hierarchy
        cannot fall through to the Daily task handler.
        """

        self._package_gate()
        if not self.oracle.operation_siren_radar_targets("boss"):
            raise SemanticGateClosed(
                "operation siren boss combat requires an exact boss target"
            )
        self._operation_siren_combat_fleet = self.oracle.operation_siren_current_fleet()
        self._arbiter_awards.clear()
        self._arbiter_clear_confirmed = False
        self._operation_siren_combat_active = True

    def mark_operation_siren_combat_fleet_defeated(self) -> None:
        """Remember the fleet that just received a Month Boss D-rank result.

        Later fleets must still take their turn.  Approach-time map-chibi
        damage marks are not this signal.
        """

        fleet = self._operation_siren_combat_fleet
        if fleet is None:
            fleet = self.oracle.operation_siren_current_fleet()
        self._operation_siren_defeated_fleets.add(fleet)

    def operation_siren_reward_visible(self) -> bool:
        """Return whether a standalone exact AwardInfo stack covers the map."""

        self._package_gate()
        return self._frame_or_live_observation_oracle().award_info_page_visible()

    def click_operation_siren_reward_close(self) -> ActionReceipt:
        """Close one exact standalone boss reward without pixel fallbacks."""

        return self._click_operation_siren_reward_close(self._fresh_input_oracle())

    def try_click_operation_siren_reward_close(self) -> Optional[ActionReceipt]:
        """Let the native map loop re-observe an unmounted or mounting reward."""

        return self._click_operation_siren_reward_close(
            self._fresh_input_oracle(), allow_passive=True
        )

    def _click_operation_siren_reward_close(self, reader, allow_passive=False):
        self._package_gate()
        if not self._operation_siren_allows_passive_probe():
            raise SemanticGateClosed("operation siren reward owner is absent")
        if not reader.award_info_page_visible():
            if allow_passive:
                return None
            raise SemanticGateClosed("operation siren reward page is absent")
        if (allow_passive
                and getattr(reader, 'reward_item_info_visible', lambda: False)()):
            # A map event can expose an item's description above AwardInfo.
            # Reuse its complete existing live action/postcondition parser;
            # this is only the description close, not an award completion.
            return self.oracle.click('reward/item-info/close')
        targets = tuple(
            semantic_id
            for semantic_id in (
                "reward/award-info/close",
                "reward/award-info1/close",
            )
            if reader.enabled(semantic_id)
        )
        if not targets and allow_passive:
            # AwardInfo ownership can precede its actionable close Button.
            # No input or completion receipt is produced; ALAS owns polling.
            return None
        if len(targets) != 1:
            raise SemanticGateClosed(
                "operation siren reward close target is absent or ambiguous"
            )
        from ..task_lifecycle import current_semantic_task
        if (current_semantic_task() == "opsi_month_boss"
                and not self._meta_beacon_active and not self._meta_assist_active
                and self._operation_siren_combat_fleet is not None):
            award = reader.operation_siren_arbiter_award()
            if award.fleet != self._operation_siren_combat_fleet or award in self._arbiter_awards:
                raise SemanticGateClosed("Arbiter reward fleet changed or the same page is still mounted")
            if len(self._arbiter_awards) >= 3:
                raise SemanticGateClosed("unexpected additional Arbiter reward page")
            self._arbiter_awards.add(award)
        receipt = replace(
            reader.click(targets[0]),
            semantic_id="os/combat/reward/close",
        )
        if self._meta_beacon_active or self._meta_assist_active:
            self._remember_meta_reward_close(receipt)
        else:
            self._operation_siren_reward_close_receipt = receipt
        return receipt

    def _operation_siren_reward_return_completed(self, reader):
        previous = self._operation_siren_reward_close_receipt
        if (previous is None
                or reader.observation_target_present('reward/award-info/close')
                or reader.observation_target_present('reward/award-info1/close')
                or not reader.operation_siren_local_map_visible()
                or reader.operation_siren_map_overlay_present()):
            return None
        state = reader.read_state()
        if state.generation <= previous.generation:
            return None
        # Original ALAS can repeat GET_ITEMS from its retained screenshot
        # after our exact reward close has returned to the map. Hand off the
        # accepted edge once; this acknowledgement sends no second input.
        self._package_gate()
        self._operation_siren_reward_close_receipt = None
        return previous

    def operation_siren_radar_targets(
        self, target_kind: str
    ) -> Tuple[Tuple[int, int], ...]:
        self._package_gate()
        return self.oracle.operation_siren_radar_targets(target_kind)

    def operation_siren_month_boss_room_difficulty(self) -> str:
        self._package_gate()
        return self.oracle.operation_siren_month_boss_room_difficulty()

    def click_operation_siren_radar_guidepost(
        self, relative_position: Tuple[int, int]
    ) -> ActionReceipt:
        self._package_gate()
        return self._fresh_input_oracle().click_operation_siren_radar_guidepost(
            relative_position
        )

    def click_operation_siren_radar_boss(
        self, relative_position: Tuple[int, int]
    ) -> ActionReceipt:
        self._package_gate()
        return self._fresh_input_oracle().click_operation_siren_radar_boss(relative_position)

    def operation_siren_obscure_exit_passage_position(
        self,
    ) -> Optional[Tuple[int, int]]:
        return self.oracle.operation_siren_obscure_exit_passage_position()

    def operation_siren_post_search_loot_visible(self) -> bool:
        return self.oracle.operation_siren_post_search_loot_visible()

    def click_operation_siren_post_search_loot_back(self) -> ActionReceipt:
        return self.oracle.click_operation_siren_post_search_loot_back()

    def operation_siren_obscure_exit_camera_swipe(
        self,
    ) -> OperationSirenGlobeSwipeReceipt:
        return self.oracle.operation_siren_obscure_exit_camera_swipe()

    def click_operation_siren_obscure_exit_passage(self) -> ActionReceipt:
        return self.oracle.click_operation_siren_obscure_exit_passage()

    def operation_siren_abyssal_exit_available(self) -> bool:
        self._package_gate()
        return self.oracle.operation_siren_abyssal_exit_available()

    def click_operation_siren_abyssal_exit(self) -> ActionReceipt:
        self._package_gate()
        return self.oracle.click_operation_siren_abyssal_exit()

    def click_operation_siren_relative_grid(
        self,
        relative_position: Tuple[int, int],
        *,
        prefer_adjacent_event: bool = False,
        fleet_relative: bool = False,
        previous_question: Optional[ActionReceipt] = None,
    ) -> ActionReceipt:
        self._package_gate()
        return self._fresh_input_oracle().click_operation_siren_relative_grid(
            relative_position,
            prefer_adjacent_event=prefer_adjacent_event,
            fleet_relative=fleet_relative,
            previous_question=previous_question,
        )

    def operation_siren_daemon_move_allowed(self) -> bool:
        return self._action_ledger.allowed("operation_siren.daemon_move")

    def operation_siren_nearest_daemon_target(
        self,
    ) -> Optional[OperationSirenDaemonTarget]:
        self._package_gate()
        return self._frame_or_live_observation_oracle().operation_siren_nearest_daemon_target()

    def click_operation_siren_daemon_target(
        self, expected: OperationSirenDaemonTarget, *, step=None
    ) -> ActionReceipt:
        from ..task_lifecycle import current_semantic_task

        self._package_gate()
        daemon = current_semantic_task() == "opsi_daemon"
        typed = isinstance(expected, OperationSirenDaemonTarget)

        def submit():
            # The action ledger must classify closed or exhausted grants
            # before any target access. The oracle owns final type validation.
            if not daemon and (step is not None or (typed and expected.actor)):
                raise SemanticGateClosed("only the selected Operation Siren daemon may approach an enemy")
            if daemon:
                if not typed:
                    raise TypeError("operation siren daemon target is not typed")
                if self.operation_siren_combat_committed() or self._meta_beacon_active or self._meta_assist_active:
                    raise SemanticGateClosed("operation siren daemon cannot move during an unresolved battle")
                if (expected.target_kind == "enemy" and not expected.approach_range
                        and (not expected.actor or not expected.map_origin or step is not None)):
                    raise SemanticGateClosed("operation siren daemon requires an exact enemy and fleet before battle")
            click = self._fresh_input_oracle().click_operation_siren_daemon_target
            return click(expected) if step is None else click(expected, step=step)

        receipt = self._dispatch_mutation("operation_siren.daemon_move", submit)
        if daemon and expected.target_kind == "enemy" and not expected.approach_range:
            # Direct encounters can bypass the preparation button. Only an
            # accepted click on the enemy's exact cell owns the result.
            if (not isinstance(receipt, ActionReceipt) or receipt.generation < expected.generation
                    or receipt.capability_id != "operation_siren.daemon_move"):
                raise SemanticGateClosed("daemon encounter did not produce an accepted movement receipt")
            self._operation_siren_combat_fleet = expected.map_origin[1]
            self._operation_siren_combat_active = True
        return receipt

    def click_operation_siren_fleet_bar(self) -> ActionReceipt:
        self._package_gate()
        return self._fresh_input_oracle().click_operation_siren_fleet_bar()

    def operation_siren_fleet_selector_open(self) -> bool:
        self._package_gate()
        return self.oracle.operation_siren_fleet_selector_open()

    def click_operation_siren_fleet_selector(
        self, fleet_index: int
    ) -> ActionReceipt:
        self._package_gate()
        return self._fresh_input_oracle().click_operation_siren_fleet_selector(fleet_index)

    def click_operation_siren_globe_zone_enter(self, expected_zone_name=None, *, expected_pin=None) -> ActionReceipt:
        """Keep passive map-event probes owned after the exact zone input."""
        from ..task_lifecycle import current_semantic_task

        self._package_gate()
        self._zone_transfer = None
        previous = self._en_special_pin
        if previous is not None:
            # Native globe_enter uses a placeholder for coordinate checkouts.
            # Preserve the exact zone, marking and hazard ALAS just read.
            name, pin, count, deadline = previous
            if (self._live_oracle.input_dispatch_count != count or time.monotonic() > deadline
                    or expected_zone_name not in (None, name) or expected_pin not in (None, pin)):
                raise SemanticGateClosed('EN special zone selection is no longer current')
            expected_zone_name, expected_pin = name, pin
        for attempt in range(4):
            before_input = getattr(self.oracle, 'input_dispatch_count', None)
            try:
                reader = self._fresh_input_oracle()
                entered_task = current_semantic_task()
                source = (reader.read_state() if entered_task and before_input is not None
                          and expected_zone_name and expected_pin is None else None)
                enter = reader.click_operation_siren_globe_zone_enter
                receipt = (enter(expected_zone_name) if expected_pin is None
                           else enter(expected_zone_name, expected_pin=expected_pin))
                break
            except SemanticInputBlocked as exc:
                if (exc.semantic_id not in ('os/globe/zone-enter', 'os/globe/zone-return', 'os/globe/zone-back')
                        or tuple(exc.blockers) != ('loading',)
                        or before_input is None
                        or self.oracle.input_dispatch_count != before_input
                        or attempt == 3):
                    raise
                # Selecting SAFE can briefly mount Loading over the pin.
                # Nothing was submitted: reacquire and re-prove the same
                # named zone. Never replay an accepted entrance.
                time.sleep(0.25)
        self._en_special_pin = None
        self._en_abyssal_pending = None
        if (expected_pin and expected_pin[0] == '深渊海域' and receipt.semantic_id == 'os/globe/zone-enter'
                and self._live_oracle.fingerprint.package == 'com.YoStarEN.AzurLane'):
            self._en_abyssal_pending = ((expected_zone_name, expected_pin[1], receipt.generation),
                                        self._live_oracle.input_dispatch_count, time.monotonic() + 30.0)
        self._operation_siren_entry_receipt = receipt
        self._zone_dock_prompt = self._zone_dock_choice = None
        if (source is not None and receipt.semantic_id == 'os/globe/zone-enter'
                and source.generation == receipt.generation
                and self._live_oracle.input_dispatch_count == before_input + 1):
            self._zone_transfer = (expected_zone_name, entered_task, source.snapshot['pid'], before_input + 1)
        self._operation_siren_entry_transition_until = time.monotonic() + 30.0
        return receipt

    def operation_siren_zone_transfer(self, receipt, zone, *, previously_active, dock_recovery=False):
        """A passive observation bound to this task's accepted, named zone entrance."""
        from ..task_lifecycle import current_semantic_task

        watch = self._zone_transfer
        if watch is None or receipt is not self._operation_siren_entry_receipt:
            return None
        if (zone, current_semantic_task()) != watch[:2]:
            raise SemanticGateClosed('operation siren zone transfer owner changed')
        if self._live_oracle.input_dispatch_count != watch[3]:
            self._zone_transfer = None
            return None
        self._package_gate()
        reader = self._require_frame_observation_oracle()
        state = reader.read_state()
        if state.snapshot['pid'] != watch[2] or state.generation < receipt.generation:
            raise SemanticGateClosed('operation siren zone transfer process or generation changed')
        if state.generation == receipt.generation:
            return None
        if any(b.active_in_hierarchy and "/Msgbox(Clone)/" in b.path for b in getattr(state, "buttons", ())):
            from ...oracle.opsi_dock import zone_dock_key

            key = zone_dock_key(reader, state, reader.read_ui_state(), zone)
            if key is not None:
                if not dock_recovery:
                    raise SemanticGateClosed("请更新托管 ALAS 的海域进入补丁，旧版无法在进图时处理满船坞")
                if self._zone_dock_prompt is not None:
                    raise SemanticGateClosed("OpSi dock prompt was already handed to ALAS")
                self._zone_dock_prompt = state.generation, key, time.monotonic() + 600, zone
                self._operation_siren_entry_transition_until = time.monotonic() + 30.0
                return "dock-full"
        phase = reader.zone_transfer_activity(state, zone, previously_active=previously_active)
        if phase:
            self._operation_siren_entry_transition_until = time.monotonic() + 30.0
        return phase

    def _zone_dock_owner(self, receipt, zone):
        from ..task_lifecycle import current_semantic_task

        watch = self._zone_transfer
        if (watch is None or receipt is not self._operation_siren_entry_receipt
                or watch[:2] != (zone, current_semantic_task()) or self._zone_dock_prompt is None
                or time.monotonic() > self._zone_dock_prompt[2]):
            raise SemanticGateClosed("OpSi dock visit no longer owns the zone entrance")
        self._package_gate()
        return watch

    def _click_zone_dock(self, choice):
        from ...oracle.opsi_dock import zone_dock_key

        zone = self._zone_dock_prompt[3]
        watch = self._zone_dock_owner(self._operation_siren_entry_receipt, zone)
        if (choice not in ("enhance", "organize") or self._zone_dock_choice is not None
                or self._live_oracle.input_dispatch_count != watch[3]):
            raise SemanticGateClosed("OpSi dock choice is not available")
        reader = self._fresh_input_oracle()
        state = reader.read_state()
        if (state.generation <= self._zone_dock_prompt[0]
                or self._live_oracle.input_dispatch_count != watch[3]
                or zone_dock_key(reader, state, reader.read_ui_state(), zone) != self._zone_dock_prompt[1]):
            raise SemanticGateClosed("OpSi dock prompt changed before the native choice")
        result = reader.click_campaign_dock_full_choice("", choice)
        if (result.generation != state.generation or result.semantic_id != "campaign/dock-full/" + choice
                or self._live_oracle.input_dispatch_count != watch[3] + 1):
            raise SemanticGateClosed("OpSi dock choice was not accounted for")
        self._zone_dock_choice = result
        return result

    def operation_siren_zone_dock_step(self, receipt, zone, *, completed=False):
        """Continue observation of the accepted entrance, never enter or spend AP again."""
        watch = self._zone_dock_owner(receipt, zone)
        chosen = self._zone_dock_choice
        reader = self._require_frame_observation_oracle()
        state = reader.read_state()
        sent = self._live_oracle.input_dispatch_count
        if (chosen is None or state.snapshot["pid"] != watch[2] or state.generation <= chosen.generation
                or sent < watch[3] + 1):
            raise SemanticGateClosed("OpSi dock visit identity is missing")
        if completed:
            if sent <= watch[3] + 1:
                raise SemanticGateClosed("OpSi dock visit did not complete")
            self._zone_transfer = (*watch[:3], sent)
            self._zone_dock_prompt = self._zone_dock_choice = None
            self._operation_siren_entry_transition_until = time.monotonic() + 30.0
            return True
        if sent != watch[3] + 1:
            raise SemanticGateClosed("unexpected input before entering the OpSi dock")
        if any(b.active_in_hierarchy and ("/Msgbox(Clone)/" in b.path or b.path.endswith("/Loading(Clone)"))
               for b in state.buttons):
            return False
        if chosen.semantic_id == "campaign/dock-full/enhance":
            return reader.enhancement_dock_visible()
        return reader.retirement_selection_visible()

    @staticmethod
    def _operation_siren_merchant(reader):
        value = getattr(reader, 'operation_siren_field_merchant_key', lambda: None)()
        return value if isinstance(value, FieldMerchant) else None

    def _check_operation_siren_merchant(self, reader):
        if self._operation_siren_merchant(reader) is not None:
            # An incidental merchant during radar movement is not a completed
            # walk or an empty auto search. Leave navigation to native ALAS.
            raise AlasSemanticActionDeferred('明石商店遮挡海域，未购买或点击底层地图，延后当前任务')

    def _return_from_operation_siren_merchant(self):
        """Handle only ALAS' explicit home/back edge from a proven field shop."""
        observed = self._frame_or_live_observation_oracle()
        generation = observed.read_state().generation
        key = self._operation_siren_merchant(observed)
        if key is None:
            raise AlasSemanticActionDeferred('明石商店身份不明确，未返回')
        prior = self._operation_siren_merchant_return
        if prior is not None and prior[1] == self._live_oracle.input_dispatch_count:
            if prior[0] != key:
                raise AlasSemanticActionDeferred('明石商店在返回后发生变化，未再次返回')
            receipt = prior[2]
        else:
            reader = self._fresh_input_oracle()
            if (reader.read_state().generation <= generation
                    or self._operation_siren_merchant(reader) != key):
                raise AlasSemanticActionDeferred('明石商店返回前状态未更新或身份变化，未点击')
            receipt = reader.click('os/shop/back')
            self._operation_siren_merchant_return = key, self._live_oracle.input_dispatch_count, receipt
        deadline = time.monotonic() + 6.0
        while True:
            reader = self._fresh_input_oracle()
            state = reader.read_state()
            if state.generation > receipt.generation:
                if reader.operation_siren_shop_covers_map():
                    if self._operation_siren_merchant(reader) != key:
                        raise AlasSemanticActionDeferred('明石商店返回后前景变化，未重复点击')
                elif (not reader.observation_target_present('os/shop/back')
                      and reader.operation_siren_local_map_visible()
                      and not reader.operation_siren_map_overlay_present()
                      and state.snapshot['pid'] == key.pid and state.scene_handle == key.scene
                      and reader.operation_siren_state().zone_name == key.title):
                    return receipt
            if time.monotonic() >= deadline:
                raise AlasSemanticActionDeferred('明石商店返回后未确认原海域，未重复点击')
            time.sleep(0.2)

    def operation_siren_map_visible(self) -> bool:
        self._package_gate()
        if self._archive_exit_question is not None or self._archive_exit_overview is not None:
            return False
        reader = self._frame_or_live_observation_oracle()
        self._check_operation_siren_merchant(reader)
        if not self._operation_siren_map_ready(reader):
            if self._operation_siren_event_walk is not None:
                self._operation_siren_event_walk = (*self._operation_siren_event_walk[:5], None)
            return False
        if not self._operation_siren_walk_arrived(reader):
            return False
        self._operation_siren_entry_transition_until = 0.0
        self._operation_siren_entry_receipt = None
        self._zone_transfer = None
        self._operation_siren_globe_map_receipt = None
        return True

    def _operation_siren_map_ready(self, reader) -> bool:
        """Share the exact header and overlay proof with ALAS's IN_MAP probe."""
        try:
            reader.operation_siren_state()
            # Resource texts remain mounted below inventory, order and reward
            # overlays. ALAS's is_in_map must not finish a UI transition from
            # that underlay before the foreground owner has gone away.
            if (reader.operation_siren_map_overlay_present()
                    or time.monotonic() <= self._event_story_transition_until):
                # Story choices remount their next dialogue asynchronously.
                # Use the same screenshot and passive transition as OS_CHECK,
                # so ALAS keeps processing map events during that handoff.
                return False
            return True
        except SemanticGateClosed:
            return False

    def operation_siren_globe_state(self) -> OperationSirenGlobeState:
        self._package_gate()
        self._en_special_pin = None
        last_error: Optional[SemanticGateClosed] = None
        for attempt in range(16):
            try:
                state = self.oracle.operation_siren_globe_state()
                if (getattr(getattr(self._live_oracle, 'fingerprint', None), 'package', None) == 'com.YoStarEN.AzurLane'
                        and state.zone_type in EN_SPECIAL_ZONES):
                    self._en_special_pin = (state.zone_name, (state.zone_type, state.danger_level),
                                            self._live_oracle.input_dispatch_count, time.monotonic() + 12.0)
                self._operation_siren_entry_transition_until = 0.0
                self._operation_siren_entry_receipt = None
                return state
            except SemanticGateClosed as exc:
                last_error = exc
                if not self.oracle.operation_siren_globe_visible():
                    raise
                if attempt < 15:
                    time.sleep(0.25)
        assert last_error is not None
        raise last_error

    def operation_siren_globe_visible(self) -> bool:
        self._package_gate()
        visible = self.oracle.operation_siren_globe_visible()
        if visible:
            self._operation_siren_entry_transition_until = 0.0
        return visible

    def operation_siren_globe_unpin(self, *, precondition_oracle=None) -> OperationSirenGlobeSwipeReceipt:
        self._package_gate()
        if precondition_oracle is not None:
            return self.oracle.operation_siren_globe_unpin(
                precondition_oracle=precondition_oracle)
        return self.oracle.operation_siren_globe_unpin()

    def operation_siren_storage_visible(self) -> bool:
        self._package_gate()
        # StorageHandler ends its screenshot loop on this observation, then
        # reads inventory samples from that same immutable screenshot frame.
        return self._frame_or_live_observation_oracle().operation_siren_storage_visible()

    def operation_siren_storage_state(self) -> OperationSirenStorageState:
        self._package_gate()
        if self.oracle.fingerprint.package == "com.YoStarEN.AzurLane":
            # The complete inventory and English item identities must belong
            # to the same generation. Refresh the read only, never a checkout.
            return self._fresh_input_oracle().operation_siren_storage_state()
        return self.oracle.operation_siren_storage_state()

    def click_operation_siren_storage_item(self, item_type: str) -> ActionReceipt:
        self._package_gate()
        return self.oracle.click_operation_siren_storage_item(item_type)

    def operation_siren_storage_scroll_for_abyssal(
        self,
    ) -> Optional[OperationSirenStorageScrollReceipt]:
        self._package_gate()
        return self.oracle.operation_siren_storage_scroll_for_abyssal()

    def click_operation_siren_storage_back(self) -> ActionReceipt:
        self._package_gate()
        return self.oracle.click_operation_siren_storage_back()

    def operation_siren_storage_detail(self) -> Optional[Tuple[str, str, int]]:
        self._package_gate()
        return self.oracle.operation_siren_storage_detail()

    def click_operation_siren_storage_detail_close(self) -> ActionReceipt:
        self._package_gate()
        return self.oracle.click_operation_siren_storage_detail_close()

    def operation_siren_coordinate_checkout_allowed(self) -> bool:
        return self._action_ledger.allowed("operation_siren.coordinate_checkout")

    def click_operation_siren_storage_detail_checkout(self) -> ActionReceipt:
        self._package_gate()
        return self._dispatch_mutation(
            "operation_siren.coordinate_checkout",
            self.oracle.click_operation_siren_storage_detail_checkout,
        )

    def operation_siren_storage_checkout_prompt_visible(self) -> bool:
        self._package_gate()
        return self.oracle.operation_siren_exit_prompt_visible()

    def click_operation_siren_storage_checkout_confirm(self) -> ActionReceipt:
        self._package_gate()
        receipt = self.oracle.click_operation_siren_exit(True)
        self._operation_siren_entry_transition_until = time.monotonic() + 30.0
        return receipt

    def operation_siren_map_exit_prompt_visible(self) -> bool:
        self._package_gate()
        return self.oracle.operation_siren_exit_prompt_visible()

    def _click_archive_exit(self) -> ActionReceipt:
        """Open the native exit once. ALAS owns its subsequent confirmation."""
        from ..task_lifecycle import current_semantic_task
        task, prior, count, deadline = self._archive_exit_intent
        self._archive_exit_intent = None
        reader = self._fresh_input_oracle()
        latest = reader.retained_archive_room()
        for _ in range(3):
            if latest != prior:
                break
            time.sleep(.15)
            reader = self._fresh_input_oracle()
            latest = reader.retained_archive_room()
        if (not latest or latest[1] != prior[1] or latest[0] <= prior[0]
                or count != self.oracle.input_dispatch_count or current_semantic_task() != task
                or time.monotonic() > deadline):
            raise SemanticGateClosed('File Zones exit lost its local owner')
        receipt = self._record_direct_action(task, reader.click_operation_siren_map_exit())

        key = self._observe_archive_exit(receipt, prior[1], allow_question=True)
        if key is not None:
            self._archive_exit_question = (task, key, receipt, self.oracle.input_dispatch_count, time.monotonic() + 25)
        return receipt

    def _observe_archive_exit(self, receipt, owner, *, allow_question):
        def observe():
            reader = self._fresh_input_oracle()
            state = reader.read_state()
            if state.generation <= receipt.generation or state.snapshot['pid'] != owner[0]:
                raise SemanticGateClosed('archive exit needs a newer observation of the same process')
            if any(b.active_in_hierarchy and '/Msgbox(Clone)/' in b.path for b in state.buttons):
                if allow_question:
                    key = reader.archive_reset_key(state, reader.read_ui_state())
                    if key and key[:3] == owner:
                        return key
                raise SemanticGateClosed('archive exit still has a blocking question')
            if any(b.active_in_hierarchy and '/WorldOverviewUI(Clone)/' in b.path for b in state.buttons):
                if receipt.semantic_id == 'os/archive/exit-confirm':
                    key = reader.archive_overview_key()
                    if key and key[:3] == owner:
                        return key
                raise SemanticGateClosed('archive overview is unverified or has not closed')
            if (any(b.active_in_hierarchy for b in reader._matches(state, 'os/map/exit'))
                    or not reader.operation_siren_local_map_visible()
                    or reader.operation_siren_state().zone_name in ('File Zones', '档案海域')):
                raise SemanticGateClosed('archive exit has not returned to an ordinary map')
            return None

        return self._live_oracle._retry_transition_read(observe, attempts=32)

    def _close_archive_overview(self):
        from ..task_lifecycle import current_semantic_task
        task, key, confirmation, count, deadline = self._archive_exit_overview
        self._archive_exit_overview = None
        reader = self._fresh_input_oracle()
        if (task != current_semantic_task() or count != self.oracle.input_dispatch_count
                or time.monotonic() > deadline or reader.archive_overview_key() != key
                or reader.read_state().generation <= confirmation.generation):
            raise SemanticGateClosed('archive overview changed before close')
        receipt = self._record_direct_action(task, reader.click_operation_siren_world_overview())
        self._observe_archive_exit(receipt, key[:3], allow_question=False)
        return receipt

    def click_operation_siren_map_exit_confirm(self) -> ActionReceipt:
        self._package_gate()
        if self._archive_exit_question is not None:
            from ..task_lifecycle import current_semantic_task
            task, key, opening, count, deadline = self._archive_exit_question
            self._archive_exit_question = None
            reader = self._fresh_input_oracle()
            if (task != current_semantic_task() or count != self.oracle.input_dispatch_count
                    or time.monotonic() > deadline):
                raise SemanticGateClosed('archive exit confirmation lost its task or input owner')
            receipt = self._record_direct_action(task, reader.confirm_archive_reset(key, opening))
            overview = self._observe_archive_exit(receipt, key[:3], allow_question=False)
            if overview is not None:
                self._archive_exit_overview = (task, overview, receipt, self.oracle.input_dispatch_count,
                                               time.monotonic() + 25)
            return receipt
        receipt = self.oracle.click_operation_siren_exit(True)
        self._operation_siren_entry_transition_until = time.monotonic() + 30.0
        return receipt

    def try_click_operation_siren_map_exit_confirm(
        self,
    ) -> Optional[ActionReceipt]:
        """Atomically confirm the exact exit prompt, or report it absent."""

        if self._archive_exit_overview is not None:
            return None
        try:
            return self.click_operation_siren_map_exit_confirm()
        except SemanticGateClosed as exc:
            if str(exc) == "operation siren exit prompt is absent":
                return None
            raise

    def operation_siren_globe_port_projection(self, zone_id: int):
        return self.oracle.operation_siren_globe_port_projection(zone_id)

    def operation_siren_globe_drag_owned(self, start, end):
        self._package_gate()
        return self.oracle.operation_siren_globe_drag_owned(start,end)

    def operation_siren_globe_drag_candidate(self, start, end, *, box):
        self._package_gate()
        intent = self._operation_siren_globe_swipe_intent
        bounds = self._campaign_swipe_box(box, 'operation siren globe swipe box')
        if intent is None or bounds != intent.box:
            raise SemanticGateClosed('globe candidate has no matching ALAS swipe intent')
        return self.oracle.operation_siren_globe_drag_candidate(start, end, box=bounds)

    def operation_siren_globe_map_projection(self, area_pos):
        self._package_gate()
        return self.oracle.operation_siren_globe_map_projection(area_pos)

    def click_operation_siren_globe_map_zone(self, expected_zone_name, area_pos):
        from ...oracle.opsi_file_selector import local_search
        self._package_gate()
        with local_search(self.oracle, self._fresh_input_oracle):
            return self._select_globe_map_zone(expected_zone_name, area_pos)

    def _select_globe_map_zone(self, expected_zone_name, area_pos):
        receipt = self.oracle.click_operation_siren_globe_map_zone(expected_zone_name, area_pos)
        if receipt.semantic_id == 'os/globe/zone/file-overlay':
            from ..task_lifecycle import current_semantic_task
            if current_semantic_task() == 'opsi_stronghold':
                # Stronghold scans (unlike Explore) do not call zone_has_safe
                # before inspecting the pin. Restore the requested named pin
                # here. The native scan still decides whether to enter it.
                self._record_direct_action('opsi_stronghold', receipt)
                return self._resolve_stronghold_pin(expected_zone_name, receipt)
        return receipt

    def _resolve_stronghold_pin(self, name, overlay):
        from ...oracle.opsi_file_selector import search_profile
        profile = search_profile(self.oracle)
        if (not profile or profile.active_command != 'opsi_stronghold'
                or not profile.pending_file_pin or profile.pending_file_pin[0] != name
                or profile.pending_file_pin[1] <= overlay.generation):
            raise SemanticGateClosed('unverified File Zones pin during stronghold search')
        # Acquiring a fresh lease can still return the frame which first
        # exposed File Zones. Wait for Unity to advance before any input.
        pending = profile.pending_file_pin
        for _ in range(12):
            reader = self._fresh_input_oracle()
            state, ui = reader.read_state(), reader.read_ui_state()
            if (profile.pending_file_pin != pending or state.generation != ui.generation
                    or state.generation < pending[1] or ui.snapshot.get('text_truncated') is not False
                    or not reader._en_file_panel(ui)
                    or reader._blocking_rules(state, 'os/globe/zone-switch')
                    or not reader.observation_target_present('os/globe/zone-switch')):
                raise AlasSemanticActionDeferred(f'档案海域遮挡了{name}，没有核实海域切换入口，未进入')
            if state.generation > pending[1]:
                break
            time.sleep(.15)
        else:
            raise AlasSemanticActionDeferred(f'{name}档案海域的状态没有更新，未切换')
        switched = reader.click_operation_siren_globe_zone_switch()
        self._record_direct_action('opsi_stronghold', switched)
        deadline = time.monotonic() + 5
        previous = None
        while time.monotonic() < deadline:
            time.sleep(.2)
            reader = self._fresh_input_oracle()
            state = reader.read_state()
            if (state.generation <= switched.generation
                    or not reader.observation_target_present('os/globe/zone-type-mask')):
                continue
            ui = reader.read_ui_state()
            if (state.generation != ui.generation or ui.skipped_count or ui.image_truncated
                    or ui.snapshot.get('text_truncated') is not False
                    or ui.snapshot.get('toggle_truncated') is not False
                    or reader._blocking_rules(state, 'os/globe/zone-switch')):
                raise SemanticGateClosed('incomplete or blocked File Zones selector')
            if not reader.en_file_selector_ready(ui):
                previous = None
                continue
            options = reader.operation_siren_globe_zone_types()
            if previous is None or previous[0] != set(options):
                previous = set(options), ui.generation
                continue
            if ui.generation <= previous[1]:
                continue
            # Only remove an archive overlay when every option is accounted
            # for. An unrecognised event or stronghold may not be skipped.
            if ('ARCHIVE' not in options or not set(options) <= {'ARCHIVE', 'SAFE', 'DANGEROUS'}
                    or not {'SAFE', 'DANGEROUS'}.intersection(options)):
                raise AlasSemanticActionDeferred(f'档案海域下的{name}类型尚未确认，未进入')
            expected = 'SAFE' if 'SAFE' in options else 'DANGEROUS'
            resolved = self.oracle.click_operation_siren_globe_zone_type(
                expected, expected_options=options, minimum_generation=ui.generation)
            if profile.pending_file_pin or resolved.generation <= switched.generation:
                raise SemanticGateClosed('File Zones selector did not resolve the requested zone')
            return resolved
        raise AlasSemanticActionDeferred(f'{name}的海域选择列表未就绪，未进入')

    def click_operation_siren_globe_port(self, expected_zone_name: str, zone_id: int, *, native_mask=False) -> ActionReceipt:
        if native_mask:
            return self.oracle.click_operation_siren_globe_port(expected_zone_name, zone_id, native_mask=True)
        return self.oracle.click_operation_siren_globe_port(expected_zone_name, zone_id)

    def click_operation_siren_globe_zone(
        self, expected_zone_name: str, point: Tuple[float, float]
    ) -> ActionReceipt:
        self._package_gate()
        return self.oracle.click_operation_siren_globe_zone(
            expected_zone_name, point
        )

    def click_operation_siren_globe_zone_switch(self) -> ActionReceipt:
        self._package_gate()
        return self.oracle.click_operation_siren_globe_zone_switch()

    def operation_siren_globe_zone_types(self) -> Tuple[str, ...]:
        self._package_gate()
        return self.oracle.operation_siren_globe_zone_types()

    def click_operation_siren_globe_zone_type(
        self, expected_type: str
    ) -> ActionReceipt:
        self._package_gate()
        return self.oracle.click_operation_siren_globe_zone_type(expected_type)

    def operation_siren_need_repair(self) -> Tuple[bool, ...]:
        self._package_gate()
        return self.oracle.operation_siren_need_repair()

    def operation_siren_action_point_state(
        self,
    ) -> OperationSirenActionPointState:
        self._package_gate()
        return self.oracle.operation_siren_action_point_state()

    def operation_siren_action_point_visible(self) -> bool:
        self._package_gate()
        return self.oracle.operation_siren_action_point_visible()

    def click_operation_siren_action_point_open(self) -> ActionReceipt:
        self._package_gate()
        return self._fresh_input_oracle().click_operation_siren_action_point_open()

    def click_operation_siren_action_point_item(
        self, item_index: int
    ) -> ActionReceipt:
        self._package_gate()
        return self.oracle.click_operation_siren_action_point_item(item_index)

    def click_operation_siren_action_point_control(
        self, use: bool
    ) -> ActionReceipt:
        self._package_gate()
        if not use:
            return self._fresh_input_oracle().click_operation_siren_action_point_control(False)
        return self._dispatch_mutation(
            "operation_siren.action_point_use",
            lambda: self._fresh_input_oracle().click_operation_siren_action_point_control(True),
        )

    def operation_siren_action_point_use_allowed(self) -> bool:
        return self._action_ledger.allowed("operation_siren.action_point_use")

    def operation_siren_port_repair_cost(self) -> Optional[int]:
        self._package_gate()
        return self._frame_or_live_observation_oracle().operation_siren_port_repair_cost()

    def click_operation_siren_port_repair(
        self, confirm: bool
    ) -> ActionReceipt:
        self._package_gate()
        if not confirm:
            return self._fresh_input_oracle().click_operation_siren_port_repair(False)
        return self._dispatch_mutation(
            "operation_siren.port_repair",
            lambda: self._fresh_input_oracle().click_operation_siren_port_repair(True),
        )

    def operation_siren_port_repair_allowed(self) -> bool:
        return self._action_ledger.allowed("operation_siren.port_repair")

    def operation_siren_low_resolve_visible(self) -> bool:
        self._package_gate()
        return self.oracle.operation_siren_low_resolve_visible()

    def begin_operation_siren_globe_swipe_vector(
        self,
        vector: Any,
        *,
        box: Any,
        random_range: Any,
        padding: Any,
        duration: Any,
        whitelist_area: Any,
        blacklist_area: Any,
        name: Any,
        distance_check: Any,
    ) -> _OperationSirenGlobeSwipeIntent:
        """Authorize one camera-only swipe selected by ALAS's globe logic."""

        self._package_gate()
        # Preparing an intent has not dispatched a gesture. A transient
        # publisher/loading edge may settle during the existing read-only
        # retry; retain the actual identity/blocker error if it does not.
        # The sampler and final swipe still prove the complete native path.
        self.oracle._retry_transition_read(
            self.oracle._require_operation_siren_globe_visible
        )
        if self._operation_siren_globe_swipe_intent is not None:
            raise SemanticGateClosed("operation siren globe swipe is already armed")
        if not isinstance(name, str) or re.fullmatch(
            r"GLOBE_SWIPE_-?[0-9]+_-?[0-9]+", name
        ) is None:
            raise SemanticGateClosed("operation siren globe swipe name is not canonical")
        pixel_vector = self._campaign_swipe_pair(
            vector, "operation siren globe pixel vector"
        )
        if not 10.0 <= math.hypot(*pixel_vector) <= 1200.0:
            raise SemanticGateClosed("operation siren globe swipe vector is outside limits")
        exact_box = self._campaign_swipe_box(box, "operation siren globe swipe box")
        # ALAS owns its sampling rectangle. Harmless upstream adjustments
        # remain compatible; every actual sampled path still needs the native
        # Plane proof, and final dispatch must stay inside this same box.
        if not (0 <= exact_box[0] < exact_box[2] <= 1280
                and 0 <= exact_box[1] < exact_box[3] <= 720):
            raise SemanticGateClosed("operation siren globe swipe box is outside the screen")
        if tuple(random_range) != (0, 0, 0, 0) or padding != 15:
            raise SemanticGateClosed("operation siren globe swipe selection changed")
        if whitelist_area is not None or blacklist_area is not None:
            raise SemanticGateClosed("operation siren globe swipe areas changed")
        duration_range = self._campaign_swipe_pair(
            duration, "operation siren globe swipe duration"
        )
        if duration_range != (0.1, 0.2) or distance_check is not True:
            raise SemanticGateClosed("operation siren globe swipe timing changed")
        intent = _OperationSirenGlobeSwipeIntent(
            name=name,
            pixel_vector=pixel_vector,
            box=exact_box,
            duration_range=duration_range,
        )
        self._operation_siren_globe_swipe_intent = intent
        return intent

    def end_operation_siren_globe_swipe_vector(
        self, intent: _OperationSirenGlobeSwipeIntent
    ) -> None:
        if self._operation_siren_globe_swipe_intent is not intent:
            raise SemanticGateClosed("operation siren globe swipe token changed")
        self._operation_siren_globe_swipe_intent = None

    def _read_en_order_frame(self):
        # A normal ALAS screenshot can span two otherwise identical map
        # snapshots. A command quote must instead use one publication.
        for _ in range(6):
            reader = self._fresh_input_oracle()
            state = reader.read_state()
            ui = reader.read_text_state()
            if (state.generation == ui.generation
                    and state.snapshot.get('snapshot_monotonic_ns') == ui.snapshot.get('snapshot_monotonic_ns')):
                return reader, state, ui
        raise SemanticGateClosed('EN Operation Siren order endpoints did not converge')

    def _begin_en_order(self, kind):
        from ...oracle.opsi_order import en_order_prompt, order_source
        if self._operation_siren_pending_order is not None or self._en_order_proof is not None:
            raise SemanticGateClosed('EN Operation Siren order is already pending')
        reader, state, ui = self._read_en_order_frame()
        source = order_source(reader, state, ui, kind)
        inputs = self._live_oracle.input_dispatch_count
        opened = reader._open_operation_siren_order(kind)
        for _ in range(12):
            time.sleep(.25)
            reader, state, ui = self._read_en_order_frame()
            if state.generation <= opened.generation or not reader._operation_siren_order_prompt_mounted(state):
                continue
            prompt = en_order_prompt(reader, state, ui, kind)
            if source != prompt.source or self._live_oracle.input_dispatch_count != inputs + 1:
                raise SemanticGateClosed('EN Operation Siren command changed during entry')
            self._en_order_proof = prompt, inputs + 1, time.monotonic() + 12
            self._operation_siren_pending_order = kind
            return opened
        raise SemanticGateClosed('EN Operation Siren order did not produce a command prompt')

    def _finish_en_order(self, kind, confirm):
        from ...oracle.opsi_order import en_order_prompt
        if self._en_order_proof is None:
            raise SemanticGateClosed('No matching EN Operation Siren command opening')
        previous, inputs, deadline = self._en_order_proof
        self._en_order_proof = None
        reader, state, ui = self._read_en_order_frame()
        prompt = en_order_prompt(reader, state, ui, kind)
        if (time.monotonic() > deadline or self._live_oracle.input_dispatch_count != inputs
                or not prompt.follows(previous)):
            raise SemanticGateClosed('EN Operation Siren order changed before confirmation')
        return reader._click_en_order_prompt(prompt, confirm=confirm)

    def _appear_opsi_order(self, name, semantic_id):
        pending_order = self._operation_siren_pending_order
        order_confirm_names = (
            "POPUP_CONFIRM",
            f"POPUP_CONFIRM_ORDER_{pending_order.upper()}"
            if pending_order is not None
            else "",
        )
        order_cancel_names = (
            "POPUP_CANCEL",
            f"POPUP_CANCEL_ORDER_{pending_order.upper()}"
            if pending_order is not None
            else "",
        )
        if pending_order is not None and name in (
            order_confirm_names + order_cancel_names
        ):
            return self.oracle.operation_siren_order_confirmation_visible(
                pending_order
            )
        if name == "OS_CHECK" and semantic_id == "os/page/back":
            if self.oracle.operation_siren_exit_prompt_visible():
                return False
            visible = self.oracle.operation_siren_local_map_visible()
            if visible:
                self._operation_siren_entry_transition_until = 0.0
                self._operation_siren_entry_receipt = None
                self._operation_siren_globe_map_receipt = None
            return visible
        if semantic_id == "os/map/exit":
            if self._archive_exit_question is not None or self._archive_exit_overview is not None:
                return False
            return self.oracle.exists(semantic_id)
        if (
            name == "AUTO_SEARCH_REWARD"
            and self.oracle.operation_siren_world_overview_visible()
        ):
            return True
        if semantic_id in ("os/map/fleet-lock/on", "os/map/fleet-lock/off"):
            return self.oracle.operation_siren_fleet_lock_state() == semantic_id.rsplit("/", 1)[-1]
        return UNHANDLED

    def _appear_opsi(self, name, semantic_id):
        if semantic_id == "os/page/back":
            # Unity may retain the old LevelOrigin hierarchy briefly after
            # leaving Operation Siren.  A proven main page wins over that
            # stale back button so ALAS does not click it repeatedly.
            if self.oracle.operation_siren_exit_prompt_visible():
                return False
            if self.oracle.main_page_visible():
                return False
            try:
                self.oracle.operation_siren_state()
                return True
            except SemanticGateClosed:
                return False
        if semantic_id == "os/map/globe":
            if self.oracle.operation_siren_exit_prompt_visible():
                return False
            try:
                self.oracle.operation_siren_state()
                if (name == "MAP_GOTO_GLOBE_FOG"
                        and getattr(self.oracle, "operation_siren_clear_port_transport", lambda: False)()):
                    return False
                return self.oracle.exists("os/map/globe")
            except SemanticGateClosed:
                return False
        if semantic_id in (
            "os/port/supply",
            "os/port/back",
            "os/shop/back",
            "os/voucher/back",
        ):
            return self.oracle.exists(semantic_id)
        if semantic_id == "os/globe/map":
            if (
                self._operation_siren_globe_map_receipt is not None
                and time.monotonic()
                <= self._operation_siren_entry_transition_until
            ):
                return False
            return self.oracle.operation_siren_globe_visible()
        if semantic_id == "os/globe/voucher":
            try:
                self.oracle.operation_siren_globe_state()
                return self.oracle.exists("os/globe/voucher")
            except SemanticGateClosed:
                return False
        if semantic_id == "os/globe/mission-overview":
            try:
                self.oracle.operation_siren_globe_state()
                return self.oracle.exists("os/globe/mission-overview")
            except SemanticGateClosed:
                return False
        if semantic_id == "os/mission-overview/back":
            return self.oracle.operation_siren_mission_overview_visible()
        if name == "MISSION_OVERVIEW_EMPTY":
            if self._opsi_overview_accept_receipt is not None:
                pending = self._opsi_overview_pending
                if pending is None:
                    raise AlasSemanticActionDeferred("mission overview acceptance already observed")
                if self.oracle.input_dispatch_count != pending[0]:
                    raise AlasSemanticActionDeferred("mission overview input changed during acceptance")
                try:
                    moved = self.oracle.operation_siren_overview_removed_titles(
                        self._opsi_overview_accept_receipt
                    )
                except SemanticGateClosed as exc:
                    raise AlasSemanticActionDeferred("unconfirmed mission overview acceptance") from exc
                if moved is None:
                    # ALAS owns the screenshot loop. Hide both submission
                    # aliases until the same offer is replaced by the result.
                    if time.monotonic() > pending[1]:
                        raise AlasSemanticActionDeferred("mission overview acceptance did not settle")
                    return False
                self._opsi_overview_pending = None
                self._opsi_expected_missions = moved
                self._opsi_overview_remaining = (
                    len(self._opsi_overview_accept_receipt.titles) - len(moved[1])
                )
                return True
            done, self._opsi_overview_remaining = self.oracle.operation_siren_mission_overview_status()
            return done
        if (name in ("MISSION_OVERVIEW_ACCEPT_SINGLE", "MISSION_OVERVIEW_ACCEPT")
                and self._opsi_overview_accept_receipt is not None):
            return False
        if name == "MISSION_OVERVIEW_ACCEPT_SINGLE":
            return self.oracle.operation_siren_mission_overview_accept_available()
        if name == "MISSION_OVERVIEW_ACCEPT":
            return self.oracle.operation_siren_mission_overview_accept_all_available()
        if semantic_id == "os/globe/zone-enter":
            try:
                self.oracle.operation_siren_globe_state()
                state = self.oracle.read_state()
                return sum(
                    len(self.oracle._matches(state, target))
                    for target in (
                        "os/globe/zone-enter",
                        "os/globe/zone-return",
                        "os/globe/zone-back",
                    )
                ) == 1
            except SemanticGateClosed:
                return False
        if semantic_id == "os/globe/zone-switch":
            try:
                self.oracle.operation_siren_globe_state()
                return self.oracle.exists("os/globe/zone-switch")
            except SemanticGateClosed:
                return False
        if semantic_id is not None and semantic_id.startswith("os/globe/zone-type/"):
            expected_type = semantic_id.rsplit("/", 1)[-1].upper()
            try:
                return expected_type in self.oracle.operation_siren_globe_zone_types()
            except SemanticGateClosed:
                return False
        if semantic_id == "os/map/order":
            try:
                self.oracle.operation_siren_state()
                return self.oracle.exists("os/map/order")
            except SemanticGateClosed:
                return False
        if semantic_id == "os/map/mission-list":
            try:
                self.oracle.operation_siren_state()
                return self.oracle.exists("os/map/mission-list")
            except SemanticGateClosed:
                return False
        if semantic_id == "os/mission-list/close":
            return self.oracle.operation_siren_mission_list_visible()
        if semantic_id == "os/storage/back":
            return self.oracle.operation_siren_storage_visible()
        if semantic_id == "os/storage/detail/checkout":
            return self.oracle.operation_siren_storage_detail() is not None
        if name == "MISSION_CHECK":
            if self.oracle.operation_siren_mission_list_visible():
                if self._opsi_expected_missions is not None:
                    try:
                        self.oracle.verify_operation_siren_mission_transfer(*self._opsi_expected_missions)
                    except SemanticGateClosed as exc:
                        raise AlasSemanticActionDeferred("accepted mission list is unconfirmed") from exc
                    self._opsi_expected_missions = None
                return True
        if name == "OS_MONTHBOSS_NORMAL":
            return self.oracle.operation_siren_month_boss_difficulty() == "normal"
        if name == "OS_MONTHBOSS_HARD":
            return self.oracle.operation_siren_month_boss_difficulty() == "hard"
        if name == "MISSION_FINISH":
            try:
                return self.oracle.operation_siren_mission_finish_available()
            except SemanticTargetMissing:
                return False
        if name == "MISSION_CHECKOUT":
            try:
                return self.oracle.operation_siren_mission_checkout_available()
            except SemanticTargetMissing:
                return False
        if semantic_id == "campaign-menu/os":
            if (
                self._operation_siren_entry_receipt is not None
                and time.monotonic()
                <= self._operation_siren_entry_transition_until
            ):
                return False
            return self.oracle.campaign_os_entrance_available()
        return UNHANDLED

    def _click_opsi_order(self, name):
        pending_order = self._operation_siren_pending_order
        order_confirm_names = (
            "POPUP_CONFIRM",
            f"POPUP_CONFIRM_ORDER_{pending_order.upper()}"
            if pending_order is not None
            else "",
        )
        order_cancel_names = (
            "POPUP_CANCEL",
            f"POPUP_CANCEL_ORDER_{pending_order.upper()}"
            if pending_order is not None
            else "",
        )
        if pending_order is not None and name in (
            order_confirm_names + order_cancel_names
        ):
            order_kind = pending_order
            if getattr(getattr(self._live_oracle, 'fingerprint', None), 'package', None) == 'com.YoStarEN.AzurLane':
                receipt = self._finish_en_order(order_kind, name in order_confirm_names)
            else:
                receipt = self.oracle.click_operation_siren_order_confirmation(
                    order_kind, confirm=name in order_confirm_names,
                )
            self._operation_siren_pending_order = None
            self._operation_siren_auto_search_transition_until = (
                time.monotonic() + 30.0
            )
            return receipt
        return UNHANDLED

    def _click_opsi_mission(self, name):
        if name in ("MISSION_OVERVIEW_ACCEPT", "MISSION_OVERVIEW_ACCEPT_SINGLE"):
            if getattr(self, "_opsi_overview_accept_receipt", None) is not None:
                raise AlasSemanticActionDeferred("mission overview acceptance already submitted")
        if name == "MISSION_OVERVIEW_ACCEPT":
            receipt = self._fresh_input_oracle().click_operation_siren_mission_overview_accept_all()
            self._opsi_overview_accept_receipt = receipt
            self._opsi_overview_pending = self.oracle.input_dispatch_count, time.monotonic() + 5.0
            return receipt
        if name == "MISSION_OVERVIEW_ACCEPT_SINGLE":
            return self.oracle.click_operation_siren_mission_overview_accept()
        if name == "MISSION_FINISH":
            return self.oracle.click_operation_siren_mission_finish()
        if name == "MISSION_CHECKOUT":
            return self.oracle.click_operation_siren_mission_checkout()
        return UNHANDLED
