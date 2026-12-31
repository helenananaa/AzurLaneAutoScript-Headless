"""Build for the typed ALAS boundary."""

from __future__ import annotations

import time
from ...semantic_oracle import (
    BuildCostState,
    BuildPool,
    BuildSubmitState,
    SemanticGateClosed,
    SemanticTargetMissing,
)
from ...oracle.en_inventory import EN
from .contracts import _BuildFlowContext, _BuildShipHandoff
from .dispatch_result import UNHANDLED
from .resources import (
    BUILD_POOL_NAVBAR_TARGETS,
    BUILD_SIDE_NAVBAR_TARGETS,
    BUILD_VIRTUAL_RESOURCES,
)


class BuildAdapterPorts:
    """Build ports on the shared adapter context."""

    def begin_build(self) -> None:
        self._package_gate()
        if self._login_flow.active or any(
            context is not None
            for context in (
                self._mission_context,
                self._mail_context,
                self._commission_context,
                self._research_context,
                self._dorm_context,
                self._supply_pack_context,
                self._minigame_context,
                self._build_context,
                self._campaign_context,
            )
        ):
            raise SemanticGateClosed("nested semantic ALAS flow is not allowed")
        self._build_context = _BuildFlowContext(
            passive_transition_until=time.monotonic() + 20.0,
        )

    def end_build(self) -> None:
        self._build_context = None

    def _known_build_surface_exists(self) -> bool:
        if any(
            self.oracle.exists(semantic_id)
            for semantic_id in (
                "reward/page/back",
                "main/build",
            )
        ):
            return True
        return self._current_build_surface_exists()

    def _current_build_surface_exists(self) -> bool:
        if any(
            self.oracle.exists(semantic_id)
            for semantic_id in (
                "build/page/start",
                "build/page/back",
                "build/prep/confirm",
            )
        ):
            return True
        try:
            self.oracle.build_queue_timers()
        except SemanticGateClosed:
            return False
        return True

    def build_selected_pool(self) -> BuildPool:
        self._package_gate()
        return self.oracle.build_selected_pool()

    def build_costs(self) -> BuildCostState:
        self._package_gate()
        return self.oracle.build_costs()

    def build_submit_state(self) -> BuildSubmitState:
        self._package_gate()
        state = self.oracle.build_submit_state()
        if self._build_context is not None:
            self._build_context.prep_validated = True
        return state

    def build_set_count(self, target: int) -> BuildSubmitState:
        """Set and prove the exact pending construction quantity (1..10)."""

        self._package_gate()
        if self._build_context is None:
            raise SemanticGateClosed(
                "construction count used outside ALAS build flow"
            )
        if type(target) is not int or not 1 <= target <= 10:
            raise SemanticGateClosed(
                "construction count must be an integer from 1 to 10"
            )
        state = self.build_submit_state()
        for _ in range(10):
            if state.count == target:
                self._build_context.prep_order = (state.count, state.cubes_required, state.coins_required)
                return state
            control = "build/prep/add" if state.count < target else "build/prep/minus"
            # The complete typed construction dialog can take longer to read
            # than one immutable frame lease.  Refresh immediately before
            # each exact quantity mutation; SemanticOracle then re-reads the
            # target and the runtime still invalidates that fresh lease at the
            # final tap boundary.
            if self._input_frame_refresher is not None:
                self._input_frame_refresher()
            self.oracle.click(control)
            state = self.build_submit_state()
        raise SemanticGateClosed("construction count did not reach requested value")

    def build_coins_owned(self) -> int:
        if self._build_context is None:
            raise SemanticGateClosed(
                "construction coin count used outside ALAS build flow"
            )
        if self._build_context.coins_owned is None:
            # A task may legitimately start while ALAS is already on page_build,
            # so MAIN_GOTO_BUILD is not guaranteed to run.  The proven Build
            # resource panel supplies the same owned-coin value in that case.
            self._build_context.coins_owned = self.oracle.build_coins_owned()
        return self._build_context.coins_owned

    def _appear_build(self, name):
        if self._build_context is not None and name in ("POPUP_CONFIRM", "POPUP_CANCEL"):
            if (self.oracle.observation_prompt_kind() == "opsi-exit"
                    and self.oracle.operation_siren_exit_prompt_visible()):
                return UNHANDLED
        if name in BUILD_VIRTUAL_RESOURCES and self._build_context is not None:
            if name in ("BUILD_QUEUE_EMPTY", "BUILD_FINISH_ORDERS", "POPUP_CONFIRM", "POPUP_CANCEL"):
                # Native Gacha checks its queue before waiting for the launch
                # animation/new-ship reward. The animation owns this frame;
                # leave the queue probes absent for the next ALAS screenshot.
                if self.oracle.build_animation_visible():
                    return False
                if self._queue_entry_loading():
                    return False
                # Original Gacha checks these before handle_retirement(). A
                # proven dock modal owns the page; do not read its queue
                # underlay or prevent the original recovery handler running.
                if self.campaign_dock_full_visible():
                    return False
            if name == "BUILD_SUBMIT_ORDERS":
                return not self._build_context.prep_opened and self.oracle.enabled("build/page/start")
            if (name in ("POPUP_CANCEL", "POPUP_CONFIRM", "POPUP_CONFIRM_GACHA_PREP")
                    and self._build_context.prep_opened
                    and getattr(getattr(self.oracle, 'fingerprint', None), 'package', None) == EN):
                reader = self._frame_or_live_observation_oracle()
                state = reader.read_state()
                if reader._matches(state, 'build/warning/confirm'):
                    context = self._build_context
                    if context.warning_confirmed or context.prep_validated:
                        return False
                    key = reader.en_build_warning_key(state, reader.read_ui_state())
                    if (not key or not context.prep_entry or state.generation <= context.prep_entry.generation
                            or key[2] != context.prep_pool):
                        return False
                    if name != 'POPUP_CANCEL':
                        context.warning_proof = state.generation, key, reader.input_dispatch_count
                    return True
            if name in ("BUILD_SUBMIT_WW_ORDERS", "BUILD_WW_CHECK", "SHOP_MEDAL_CHECK"):
                return False
            if name in ("GET_SHIP", "STORY_SKIP"):
                return self.oracle.new_ship_reward_visible()
            if name in ("GET_ITEMS_SHIP_1", "BUILD_FINISH_RESULTS"):
                visible = self._award_close_target() is not None
                prior = self._build_context.ship_handoff
                if prior is not None:
                    prior.award_probe = name if visible else None
                return visible
            if name == "BUILD_QUEUE_EMPTY":
                try:
                    queue_selected = self.oracle.toggle_selected("build/nav/queue")
                except SemanticGateClosed as exc:
                    if (
                        str(exc)
                        == "semantic toggle target is absent or ambiguous: build/nav/queue"
                        and (
                            # Evaluate the monotonic transition window before
                            # inspecting other transient result surfaces.  Each
                            # typed inspection is itself a device round-trip;
                            # doing those first can consume the whole window
                            # immediately after the batch-finish tap.
                            time.monotonic()
                            <= self._build_context.queue_finish_transition_until
                            or self._post_submit_transition()
                            or self.oracle.build_queue_finish_prompt_cost() is not None
                            or self.oracle.new_ship_reward_visible()
                            or self.oracle.new_ship_reward_page_visible()
                            or self.oracle.award_info_page_visible()
                            or self._award_close_target() is not None
                        )
                    ):
                        return False
                    raise
                if not queue_selected:
                    return False
                try:
                    empty = self.oracle.build_queue_empty()
                except SemanticGateClosed as exc:
                    if str(exc) == "construction queue tab is not selected":
                        # ALAS polls this queue sentinel immediately after a
                        # successful tab change. A new coherent frame may
                        # already be on pools, where the sentinel is absent.
                        return False
                    if (
                        str(exc) == "construction queue page identity is not proven"
                        and (
                            self._queue_entry_loading()
                            or
                            # A selected background queue tab can be observed
                            # before the foreground NewShip/AwardInfo page has
                            # finished publishing its own typed identity.
                            # Preserve the same bounded post-finish grace used
                            # when the queue toggle itself is absent.
                            time.monotonic()
                            <= self._build_context.queue_finish_transition_until
                            or self._post_submit_transition()
                            or self.oracle.new_ship_reward_visible()
                            or self.oracle.new_ship_reward_page_visible()
                            or self.oracle.award_info_page_visible()
                            or self._award_close_target() is not None
                        )
                    ):
                        # The selected queue tab remains in the background
                        # while a typed construction result page owns the
                        # foreground.  It is not valid to read queue timers
                        # through that page; let the result aliases close it.
                        return False
                    raise
                return empty
            if name == "BUILD_FINISH_ORDERS":
                # Gacha polls the batch-finish sentinel after it returns from
                # the queue to a pool.  A pool frame has no queue control; it
                # is an ordinary negative probe, not an invalid queue state.
                try:
                    queue_selected = self.oracle.toggle_selected("build/nav/queue")
                except SemanticGateClosed as exc:
                    if (
                        str(exc)
                        == "semantic toggle target is absent or ambiguous: build/nav/queue"
                        and (
                            # See BUILD_QUEUE_EMPTY above.  Keep the bounded
                            # post-tap grace before any slow typed state probe.
                            time.monotonic()
                            <= self._build_context.queue_finish_transition_until
                            or self._post_submit_transition()
                            or self.oracle.build_queue_finish_prompt_cost() is not None
                            or self.oracle.new_ship_reward_visible()
                            or self.oracle.new_ship_reward_page_visible()
                            or self.oracle.award_info_page_visible()
                            or self._award_close_target() is not None
                        )
                    ):
                        return False
                    raise
                if not queue_selected:
                    return False
                try:
                    context = self._build_context
                    if getattr(getattr(self.oracle, 'fingerprint', None), 'package', None) == EN:
                        if context.empty_return:
                            return False
                        reader = self._frame_or_live_observation_oracle()
                        state = reader.read_state()
                        if reader.build_queue_empty():
                            key = reader.en_empty_build_queue(state, reader.read_ui_state())
                            if not key:
                                raise SemanticGateClosed('empty EN build queue or return tab is not verified')
                            context.empty_offer = state.generation, key, reader.input_dispatch_count
                            return True
                        context.empty_offer = None
                    # The original load sentinel matches the visible button
                    # on an empty queue too; the click port independently
                    # requires a nonempty queue and an actionable control.
                    return getattr(self.oracle, 'build_queue_all_launch_visible',
                                   self.oracle.build_queue_all_launch_available)()
                except SemanticGateClosed as exc:
                    if str(exc) == "construction queue tab is not selected":
                        return False
                    if (
                        str(exc) == "construction queue page identity is not proven"
                        and (
                            self._queue_entry_loading()
                            or
                            time.monotonic()
                            <= self._build_context.queue_finish_transition_until
                            or self._post_submit_transition()
                            or self.oracle.new_ship_reward_visible()
                            or self.oracle.new_ship_reward_page_visible()
                            or self.oracle.award_info_page_visible()
                            or self._award_close_target() is not None
                        )
                    ):
                        return False
                    raise
            if name == "BUILD_MINUS":
                return self.oracle.enabled("build/prep/minus")
            if name == "BUILD_PLUS":
                return self.oracle.enabled("build/prep/add")
            if name in ("POPUP_CONFIRM", "POPUP_CONFIRM_GACHA_PREP"):
                if self.oracle.enabled("build/warning/confirm"):
                    if getattr(getattr(self.oracle, 'fingerprint', None), 'package', None) == EN:
                        return False
                    return not self._build_context.warning_confirmed
                if (
                    name == "POPUP_CONFIRM"
                    and self.oracle.build_queue_finish_prompt_cost() is not None
                ):
                    return True
                if name == "POPUP_CONFIRM":
                    return bool(
                        self._build_context.prep_validated
                        and self.oracle.enabled("build/prep/confirm")
                        and self._build_context.prep_opened
                    )
                return False
            if name == "POPUP_CONFIRM_GACHA_ORDER":
                return bool(
                    self.oracle.enabled("build/prep/confirm")
                    and self._build_context.prep_opened
                )
            if name == "POPUP_CANCEL":
                return bool(
                    self.oracle.enabled("build/warning/cancel")
                    or self.oracle.enabled("build/prep/cancel")
                    or self.oracle.build_queue_finish_prompt_cost() is not None
                )
        return UNHANDLED

    def _click_build_nav(self, build_side_navbar_match, build_pool_navbar_match):
        if self._build_context is not None and build_side_navbar_match is not None:
            index = int(build_side_navbar_match.group(1))
            if index not in (0, 1):
                raise SemanticGateClosed(
                    "construction side navigation input is outside build/queue"
                )
            target = BUILD_SIDE_NAVBAR_TARGETS[index]
            # The native queue-cleanup loop can request this exact navigation
            # immediately after a stable queue sentinel.  On the CN client a
            # short-lived foreground layer can still be published between
            # those two observer turns.  Re-read only this same typed toggle
            # while it is blocked; click_toggle remains the sole input gate
            # and will not tap until the blocker is gone.
            deadline = time.monotonic() + 8.0
            while True:
                try:
                    receipt = self.oracle.click_toggle(target)
                    if target == "build/nav/queue":
                        self._build_context.queue_entry_receipt = receipt
                        self._build_context.empty_return = False
                        self._build_context.empty_offer = None
                        self._build_context.passive_transition_until = time.monotonic() + 8.0
                    return receipt
                except SemanticGateClosed as exc:
                    if (
                        str(exc) != "semantic toggle action is blocked"
                        or time.monotonic() >= deadline
                    ):
                        raise
                    time.sleep(0.25)
        if self._build_context is not None and build_pool_navbar_match is not None:
            index = int(build_pool_navbar_match.group(1))
            target = BUILD_POOL_NAVBAR_TARGETS.get(index)
            if target is None:
                raise SemanticGateClosed("construction pool index is not qualified")
            return self.oracle.click_toggle(target)
        return UNHANDLED

    def _queue_entry_loading(self) -> bool:
        if self._build_context is None:
            return False
        state = self.oracle.read_state()
        # The queue can already be selected when ALAS enters Gacha. Its
        # inherited loading overlay has no opening receipt in this task.
        # Exact loading proves the underlay is unavailable; ALAS owns the
        # next screenshot and its existing stuck timeout. No input is granted.
        return any(
            rule.blocker_id == "loading"
            for rule in self.oracle._blocking_rules(state, "ui/absence-probe")
        )

    def _post_submit_transition(self) -> bool:
        context = self._build_context
        return bool(
            context is not None
            and context.submit_receipt is not None
            and time.monotonic() <= context.submit_transition_until
        )

    def _continue_build_ship(self):
        self._build_context.ship_handoff = None
        reader = self._fresh_input_oracle()
        if not reader.new_ship_reward_visible():
            raise SemanticGateClosed("construction ship reward is absent")
        ship = reader.build_ship_identity()
        receipt = reader.click("reward/new-ship/continue")
        if ship is not None and ship.generation == receipt.generation:
            self._build_context.ship_handoff = _BuildShipHandoff(
                receipt, ship, self.oracle.input_dispatch_count, time.monotonic() + 5.0)
        return receipt

    def _close_build_award(self, target, *, reader=None):
        oracle = self.oracle
        receipt = (reader if reader is not None else oracle).click(target)
        for attempt in range(20):
            state = oracle.read_state()
            if state.generation > receipt.generation and not any(
                button.active_in_hierarchy and any(root in button.path for root in (
                    '/AwardInfoUI(Clone)/', '/AwardInfoUI1(Clone)/'))
                for button in state.buttons
            ):
                return receipt
            if attempt < 19:
                time.sleep(0.1)
        raise SemanticGateClosed('construction reward did not close after one input')

    def _leave_empty_en_queue(self):
        # On EN, "Finish all" stays mounted even when the queue is empty
        # and clicking it has no effect. ALAS is asking to return to pools.
        from ...oracle.errors import SemanticNavigationPending
        c = self._build_context
        if c.empty_return or not c.empty_offer:
            raise SemanticGateClosed('empty build queue return is not owned or already sent')
        generation, expected, dispatches = c.empty_offer
        for attempt in range(6):
            if attempt:
                time.sleep(.12)
            reader = self._fresh_input_oracle()
            state = reader.read_state()
            if (state.generation < generation or reader.input_dispatch_count != dispatches
                    or reader.en_empty_build_queue(state, reader.read_ui_state()) != expected):
                raise SemanticGateClosed('empty build queue changed before return')
            if state.generation > generation:
                break
        else:
            raise SemanticGateClosed('empty build queue did not advance')
        c.empty_offer = None
        c.empty_return = True
        receipt = reader.click_toggle('build/nav/pools')
        previous = None
        for _ in range(24):
            time.sleep(.15)
            reader = self._fresh_input_oracle()
            state = reader.read_state()
            if (state.snapshot.get('pid') != expected[0] or state.generation < receipt.generation
                    or reader.input_dispatch_count != dispatches + 1):
                raise SemanticGateClosed('build navigation owner changed after leaving the empty queue')
            if state.generation <= receipt.generation:
                continue
            blockers = reader._blocking_rules(state, 'build/nav/pools')
            if blockers:
                if any(v.blocker_id != 'loading' for v in blockers):
                    raise SemanticGateClosed('build navigation is covered')
                previous = None
                continue
            if (reader._matches(state, 'build/page/start') and reader.enabled('build/page/start')
                    and reader.toggle_selected('build/nav/pools') and not reader.toggle_selected('build/nav/queue')):
                return receipt
            key = reader.en_empty_build_queue(state, reader.read_ui_state())
            if key == expected:
                if previous is not None and state.generation > previous:
                    raise SemanticNavigationPending('build/nav/pools', receipt, state.generation,
                                                    '建造空队列未切回建造池，未重复点击')
                previous = state.generation
            else:
                previous = None
        raise SemanticGateClosed('unverified return from empty build queue')

    def _click_en_build_warning(self, context):
        """One warning acknowledgement, never an order or a reminder change."""
        proof = context.warning_proof
        if not proof or not context.prep_opened or context.warning_confirmed or context.prep_validated:
            raise SemanticGateClosed("EN build warning has no active preparation")
        generation, key, dispatches = proof
        for attempt in range(5):
            if attempt:
                time.sleep(.12)
            reader = self._fresh_input_oracle()
            state = reader.read_state()
            if (state.generation < generation or reader.input_dispatch_count != dispatches
                    or reader.en_build_warning_key(state, reader.read_ui_state()) != key):
                raise SemanticGateClosed("EN build warning changed before acknowledgement")
            if state.generation > generation:
                # Consume the proof first. A lost reply cannot authorize a second tap.
                context.warning_confirmed = True
                context.warning_proof = None
                return reader.click("build/warning/confirm")
        raise SemanticGateClosed("EN build warning did not advance")

    def _click_build(self, name):
        if self._build_context is not None and name in BUILD_VIRTUAL_RESOURCES:
            context = self._build_context
            if name in ("POPUP_CONFIRM", "POPUP_CANCEL"):
                prompt_kind = self.oracle.observation_prompt_kind()
                if ((prompt_kind == "opsi-exit"
                        and self.oracle.operation_siren_exit_prompt_visible())
                        or (name == "POPUP_CONFIRM" and prompt_kind is None
                            and self._operation_siren_exit_receipt is not None
                            and time.monotonic() <= self._operation_siren_entry_transition_until)):
                    # Original UI navigation can leave OS while the build
                    # context is active. Its existing exit port owns this
                    # prompt and the proven return after confirmation.
                    return UNHANDLED
            if name == "BUILD_SUBMIT_ORDERS":
                # Queue collection shares the existing build grant. Refuse
                # before opening preparation if it used the last allowance;
                # otherwise a deferred submit strands unrelated native tasks
                # behind this modal. Final dispatch still reserves the grant.
                self._require_action_grant("build.submit")
                if context.prep_opened:
                    raise SemanticGateClosed("build preparation already open")
                reader = self._fresh_input_oracle()
                if getattr(getattr(reader, 'fingerprint', None), 'package', None) == EN:
                    context.prep_pool = reader.build_selected_pool()
                receipt = reader.click("build/page/start")
                context.prep_entry = receipt
                context.warning_proof = context.prep_order = None
                context.prep_opened = True
                context.prep_validated = False
                context.warning_confirmed = False
                return receipt
            if name == "BUILD_MINUS":
                return self.oracle.click("build/prep/minus")
            if name == "BUILD_PLUS":
                return self.oracle.click("build/prep/add")
            if name in (
                "BUILD_QUEUE_EMPTY",
                "BUILD_SUBMIT_WW_ORDERS",
                "BUILD_WW_CHECK",
                "SHOP_MEDAL_CHECK",
            ):
                raise SemanticGateClosed(
                    "construction observation resource is not an admitted input"
                )
            if name in ("GET_SHIP", "STORY_SKIP"):
                return self._continue_build_ship()
            if name in ("GET_ITEMS_SHIP_1", "BUILD_FINISH_RESULTS"):
                prior, context.ship_handoff = context.ship_handoff, None
                reader = self._fresh_input_oracle()
                target = self._award_close_target(reader=reader)
                if target is None:
                    # The final AwardInfo can disappear between ALAS' positive
                    # probe and click. Return our own acknowledgement once,
                    # without touching the uncovered pool or placing an order.
                    if (prior is not None and prior.award_probe == name
                            and self.oracle.input_dispatch_count == prior.input_count
                            and time.monotonic() <= prior.until
                            and reader.build_ship_result_returned(prior.ship)):
                        return prior.receipt
                    raise SemanticGateClosed("construction reward popup is absent")
                return self._close_build_award(target, reader=reader)
            if name == "BUILD_FINISH_ORDERS":
                if self.oracle.new_ship_reward_visible():
                    return self._continue_build_ship()
                target = self._award_close_target()
                if target is not None:
                    return self._close_build_award(target)
                if (getattr(getattr(self.oracle, 'fingerprint', None), 'package', None) == EN
                        and (context.empty_return or context.empty_offer)):
                    return self._leave_empty_en_queue()
                if self.oracle.build_queue_empty():
                    return self.oracle.click_build_empty_queue_return()
                if not self.oracle.build_queue_all_launch_available():
                    # Native appear_then_click is a negative probe when the
                    # exact batch control is covered.
                    raise SemanticTargetMissing("construction batch-finish target is unavailable")
                return self._dispatch_mutation(
                    "build.submit",
                    self.oracle.click_build_queue_all_launch,
                )
            if name == "POPUP_CANCEL":
                if self.oracle.build_queue_finish_prompt_cost() is not None:
                    return self.oracle.click("build/queue/finish-cancel")
                target = (
                    "build/warning/cancel"
                    if self.oracle.enabled("build/warning/cancel")
                    else "build/prep/cancel"
                )
                return self.oracle.click(target)
            if name in ("POPUP_CONFIRM", "POPUP_CONFIRM_GACHA_PREP"):
                if (getattr(getattr(self.oracle, 'fingerprint', None), 'package', None) == EN
                        and (name == "POPUP_CONFIRM_GACHA_PREP" or context.prep_opened
                             or self.oracle.enabled("build/warning/confirm"))):
                    if name != "POPUP_CONFIRM_GACHA_PREP":
                        raise SemanticGateClosed("EN construction warning needs the native prep alias")
                    return self._click_en_build_warning(context)
                if (
                    name == "POPUP_CONFIRM"
                    and self.oracle.build_queue_finish_prompt_cost() is not None
                ):
                    receipt = self.oracle.click("build/queue/finish-confirm")
                    context.queue_finish_transition_until = time.monotonic() + 15.0
                    return receipt
                if (
                    not self.oracle.enabled("build/warning/confirm")
                    or context.warning_confirmed
                ):
                    raise SemanticGateClosed(
                        "construction preparation alias requires the exact warning"
                    )
                receipt = self.oracle.click("build/warning/confirm")
                deadline = time.monotonic() + 8.0
                while self.oracle.enabled("build/warning/confirm"):
                    if time.monotonic() >= deadline:
                        raise SemanticGateClosed(
                            "construction warning did not close after confirmation"
                        )
                    time.sleep(0.25)
                context.warning_confirmed = True
                return receipt
            if name == "POPUP_CONFIRM_GACHA_ORDER":
                if self.oracle.enabled("build/warning/confirm"):
                    raise SemanticGateClosed(
                        "construction order alias cannot confirm a warning"
                    )
                reader = self._fresh_input_oracle()
                submit = reader.build_submit_state()
                if (getattr(getattr(reader, 'fingerprint', None), 'package', None) == EN
                        and (reader.build_selected_pool() != context.prep_pool or not context.prep_validated
                             or context.prep_order != (submit.count, submit.cubes_required, submit.coins_required))):
                    raise SemanticGateClosed("EN construction pool, amount or quote changed")
                if (
                    not 1 <= submit.count <= 10
                    or submit.cubes_owned < submit.cubes_required
                    or context.coins_owned is None
                    or context.coins_owned < submit.coins_required
                    or not context.prep_opened
                ):
                    raise SemanticGateClosed(
                        "construction submit requires 1..10 builds, sufficient resources, and an open preparation"
                    )
                receipt = self._dispatch_mutation(
                    "build.submit",
                    lambda: reader.click("build/prep/confirm"),
                )
                context.submit_receipt = receipt
                # A new order has its own queue. The consumed empty-queue
                # handoff cannot hide ALAS' BUILD_FINISH_ORDERS sentinel.
                context.empty_offer = None
                context.empty_return = False
                context.submit_transition_until = time.monotonic() + 15.0
                context.prep_opened = False
                context.prep_validated = False
                return receipt
        return UNHANDLED
