"""Research for the typed ALAS boundary."""

from __future__ import annotations

import re
import time
from dataclasses import replace
from typing import Callable, List, Optional, Tuple, Union
from ...semantic_oracle import (
    ActionReceipt,
    ResearchDetailState,
    ResearchProjectState,
    ResearchProjectStatus,
    ResearchQueueState,
    SemanticGateClosed,
    SemanticOracleError,
    ShipyardState,
)
from .contracts import AlasSemanticActionDeferred, AlasSemanticUnmapped, _ResearchFlowContext, _research_detail_costs
from .dispatch_result import UNHANDLED
from .resources import RESEARCH_CLICK_RESOURCES, RESEARCH_VIRTUAL_RESOURCES
from ...oracle.input_outcome import input_result_scope
from ...oracle.errors import SemanticNavigationPending, SemanticResearchStatusUnavailable


def _research_start_allowed(detail, costs):
    # Native enforce mode may append the upstream fallback filter, including
    # equipment dismantling. The EN profile admits only free basic projects.
    from ..en_restart import current_profile
    profile = current_profile.get()
    return profile is None or getattr(profile, "native_schedule", False) or (
        not costs and detail.code in ("C-153-MI", "C-185-MI", "C-038-RF")
    )


class ResearchAdapterPorts:
    """Research ports on the shared adapter context."""

    def begin_research(self) -> None:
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
        self._research_context = _ResearchFlowContext(
            passive_transition_until=time.monotonic() + 20.0,
        )

    def end_research(self) -> None:
        self._research_context = None
        self._reset_storage_box()

    def _research_entry_completed(self) -> Optional[ActionReceipt]:
        """Acknowledge an actual entry after the destination replaces its source."""
        context = self._research_context
        receipt = context.navigation_receipts.get("research-menu/research") if context else None
        if receipt is None:
            return None
        if (
            self.oracle.enabled("research/page/back")
            and len(self.oracle.research_projects()) == 5
            and self.oracle.read_state().generation > receipt.generation
        ):
            return receipt
        return None

    def _known_research_surface_exists(self) -> bool:
        return any(
            self.oracle.exists(semantic_id)
            for semantic_id in (
                "reward/page/back",
                "main/tech",
                "research-menu/page/back",
                "research-menu/research",
                "research/page/back",
                "research/queue/enter",
                "research/detail/root",
            )
        )

    def _shipyard_page_visible(self) -> bool:
        """Read the optional shipyard probe without breaking narrow test ports."""

        probe = getattr(self.oracle, "shipyard_page_visible", None)
        return bool(probe()) if callable(probe) else False

    def research_projects(self) -> Tuple[ResearchProjectState, ...]:
        self._package_gate()
        if self._research_context is None:
            raise SemanticGateClosed("research projects used outside ALAS research flow")
        try:
            projects = self.oracle.research_projects()
        except SemanticResearchStatusUnavailable as exc:
            # Preserve page discovery and independent scheduled tasks. An
            # unknown card status cannot borrow an older card snapshot or
            # authorize resource input; ALAS owns its task-local retry.
            self._research_context.last_projects = None
            raise AlasSemanticUnmapped(str(exc)) from exc
        except SemanticGateClosed:
            if (
                self._research_context.last_projects is None
                or time.monotonic()
                - self._research_context.last_projects_observed_at
                > 5.0
            ):
                raise
            projects = self._research_context.last_projects
        else:
            self._research_context.last_projects = projects
            self._research_context.last_projects_observed_at = time.monotonic()
        if getattr(getattr(self.oracle, "fingerprint", None), "package", None) == "com.YoStarEN.AzurLane":
            # ALAS' sixth-project branch selects an existing E card with
            # resume_only. Keep the exact status on the input side and never
            # authorize Start, Stop, Queue or dismantling from the card.
            return tuple(replace(p, status=ResearchProjectStatus.RUNNING)
                         if p.status is ResearchProjectStatus.REQUIREMENTS_UNMET else p for p in projects)
        return projects

    def research_projects_for_alas(
        self, project_factory: Callable[..., object]
    ) -> Tuple[object, ...]:
        """Convert one complete typed five-card snapshot into ALAS projects.

        The upstream ``ResearchProject`` remains the owner of project metadata
        and consumption flags.  Unknown metadata remains ``valid=False`` so
        ALAS' selector can skip that card without losing the known projects.
        This boundary still rejects incomplete or malformed typed snapshots.
        """

        states = self.research_projects()
        if len(states) != 5:
            raise SemanticGateClosed("research decision requires exactly five cards")
        if {state.slot for state in states} != set(range(1, 6)):
            raise SemanticGateClosed("research card slots are incomplete or ambiguous")
        if {state.unity_index for state in states} != set(range(1, 6)):
            raise SemanticGateClosed("research Unity card identities are ambiguous")

        projects = []
        for state in states:
            if (
                not isinstance(state.code, str)
                or not state.code.strip()
                or not isinstance(state.series, int)
                or state.series < 1
                or not isinstance(state.duration_seconds, int)
                or state.duration_seconds < 0
            ):
                raise SemanticGateClosed("research card decision input is malformed")
            project = project_factory(name=state.code, series=state.series)
            validity = getattr(project, "valid", None)
            if validity is not True and validity is not False:
                raise SemanticGateClosed(
                    "research project validity is not classified by ALAS: " + state.code
                )
            projects.append(project)
        return tuple(projects)

    def click_research_project_code(
        self, code: str, *, position: Optional[int] = None,
        series: Optional[Union[int, str]] = None,
    ) -> ActionReceipt:
        """Click the one current card selected by upstream's project code.

        Upstream makes the policy decision over its previously typed project
        objects.  The client can reorder the visible Unity children before the
        later ``ENTRANCE_n`` input, so preserve that decision by resolving the
        selected code against one fresh semantic card snapshot at input time.
        """

        self._package_gate()
        if self._research_context is None:
            raise SemanticGateClosed("research project selection used outside ALAS research flow")
        normalized = code.strip() if isinstance(code, str) else ""
        if not normalized:
            raise SemanticGateClosed("research project code is absent")
        # ResearchProject accepts an integer but exposes its policy identity
        # as "S9". Normalize that ALAS representation only at this boundary;
        # observed cards, selected context and final input keep integer series.
        if isinstance(series, str):
            match = re.fullmatch(r"S([0-9]+)", series.strip(), re.IGNORECASE)
            if match is not None:
                series = int(match.group(1))
        if series is not None and (type(series) is not int or series < 1):
            raise SemanticGateClosed("selected research project series is invalid")
        # Input cannot reuse the five-second observation cache: re-resolve the
        # selected policy identity from a fresh live card snapshot.
        input_oracle = self._fresh_input_oracle()
        for attempt in range(2):
            try:
                projects = input_oracle.research_projects()
                break
            except SemanticGateClosed:
                if attempt:
                    raise
                time.sleep(0.1)
        matches = tuple(project for project in projects
                        if project.code == normalized
                        and (series is None or getattr(project, "series", None) == series))
        # A code is reused across research series. Legacy code-only callers
        # may proceed only when the current cards identify one project; an old
        # carousel position cannot supply the missing policy identity.
        if position is None or series is None:
            if len(matches) != 1:
                raise SemanticGateClosed(
                    "selected research project identity is ambiguous: " + normalized
                )
            project = matches[0]
        else:
            if not isinstance(position, int) or isinstance(position, bool):
                raise SemanticGateClosed("selected research project position is invalid")
            if position < 0 or position >= len(projects):
                raise SemanticGateClosed("selected research project position is out of range")
            project = projects[position]
            if project.code != normalized or getattr(project, "series", None) != series:
                # Returning from another detail recenters the carousel. Keep
                # ALAS' selected identity when exactly one current card has
                # that code; a stale position cannot disambiguate duplicates.
                if len(matches) != 1:
                    raise SemanticGateClosed(
                        "selected research project position no longer matches its code"
                    )
                project = matches[0]
        if project.status == ResearchProjectStatus.FINISHED:
            raise SemanticGateClosed("research policy cannot select a finished project")
        resolved_series = getattr(project, "series", None)
        identity = {"expected_code": normalized}
        if resolved_series is not None:
            identity["expected_series"] = resolved_series
        receipt = input_oracle.click_research_project(project.slot, **identity)
        self._record_direct_action('research', receipt)
        context = self._research_context
        # Selecting a card proves the previous navigation reached the list.
        # Queue exit and leaving Research for Storage share a Back control.
        # Neither that exit nor the preceding menu entries can acknowledge
        # a new navigation leg after this selection.
        context.navigation_receipts.clear()
        context.reset_stability_pending = False
        context.selected_slot = project.slot
        context.selected_code = project.code
        context.selected_series = resolved_series
        context.selected_status = project.status
        context.start_receipt = None
        context.start_confirm_receipt = None
        context.pending_resource_id = None
        context.pending_resource_required = None
        context.pending_resource_costs = ()
        context.queue_add_receipt = None
        context.queue_confirm_receipt = None
        context.queue_add_requires_start_grant = False
        context.stop_receipt = None
        context.stop_confirm_receipt = None
        return receipt

    def start_research_project_code(
        self, code: str, *, position: Optional[int] = None,
        series: Optional[Union[int, str]] = None, resume_only: bool = False,
    ) -> bool:
        """Start the upstream-selected current research card atomically.

        ALAS still chooses ``code`` through its own filter and resource-policy
        logic. Once that decision has been made, the selected-detail panel
        hides the card-list checker used by its pixel retry loop. Drive the
        typed card, start button, and exact resource-confirmation prompt as
        one semantic transition instead of letting that loop wait indefinitely.
        """

        self._package_gate()
        context = self._research_context
        if context is None:
            raise SemanticGateClosed("research start used outside ALAS research flow")
        # Reselecting after Storage clears the card's receipts. Keep the
        # unqueued start local until the fresh card and detail both agree.
        prior_identity = context.selected_code, context.selected_series
        prior_start = context.start_receipt, context.start_confirm_receipt
        can_resume_start = (
            resume_only and context.selected_series is not None
            and context.start_confirm_receipt is not None
            and context.queue_add_receipt is None and context.stop_receipt is None
        )
        self.click_research_project_code(code, position=position, series=series)
        self.research_detail_stable()
        # Stability does not make a later pair of live endpoint reads atomic.
        # Reuse the existing immutable input-frame acquisition for this final
        # identity/cost decision; keep the oracle's coherence checks unchanged.
        detail = self._fresh_input_oracle().research_detail_state()
        if detail.code != context.selected_code:
            raise SemanticGateClosed("selected research project identity changed")
        self._require_selected_research_identity(detail=detail)
        if (context.selected_status is ResearchProjectStatus.REQUIREMENTS_UNMET
                and getattr(getattr(self.oracle, "fingerprint", None), "package", None) == "com.YoStarEN.AzurLane"):
            if (not resume_only or not detail.is_running or detail.can_start or detail.is_finished
                    or not detail.code.startswith("E-") or detail.series != context.selected_series):
                raise AlasSemanticActionDeferred("美服科研项目尚未核实为已开始，未重复启动")
            context.selected_status = ResearchProjectStatus.RUNNING
        # The original Research command also selects an already-running sixth
        # project when a queue slot becomes free, then sends it through the
        # ordinary queue-add branch. It is not a new start and must not open a
        # resource confirmation here.
        if detail.is_running:
            if (can_resume_start and prior_identity == (context.selected_code, context.selected_series)
                    and context.selected_status in (
                        ResearchProjectStatus.RUNNING, ResearchProjectStatus.WAITING)):
                context.start_receipt, context.start_confirm_receipt = prior_start
            return True
        # A return from Storage must find the original running project.
        # A startable card with the same code is not a second authorization.
        if resume_only or not detail.can_start:
            self._record_direct_action('research', self.oracle.click("research/detail/root"))
            return False
        self._require_action_grant("research.start")

        detail_costs = _research_detail_costs(detail)
        if not _research_start_allowed(detail, detail_costs):
            self._record_direct_action('research', self.oracle.click("research/detail/root"))
            return False
        expected_costs = tuple(
            (resource_id, required)
            for resource_id, _owned, required in detail_costs
        )
        context.pending_resource_costs = tuple(sorted(expected_costs))
        if expected_costs:
            context.pending_resource_id, context.pending_resource_required = (
                expected_costs[0]
            )
        else:
            context.pending_resource_id = None
            context.pending_resource_required = None
        if not expected_costs:
            # Resource-free projects have no confirmation modal.  The exact
            # typed Start control is the one budgeted mutation in this path.
            receipt = self._dispatch_mutation(
                "research.start",
                lambda: self._click_selected_research_target("research/detail/start"),
            )
            self._record_direct_action('research', receipt)
            context.start_receipt = receipt
            context.start_confirm_receipt = receipt
            context.last_projects = None
        else:
            start_receipt = self._click_selected_research_target("research/detail/start")
            self._record_direct_action('research', start_receipt)
            context.start_receipt = start_receipt
            context.start_confirm_receipt = None
            expected_cost = tuple(sorted(expected_costs))

            deadline = time.monotonic() + 8.0
            last_prompt_error: Optional[SemanticGateClosed] = None
            while time.monotonic() < deadline:
                try:
                    prompt_cost = self.oracle.research_start_prompt_costs()
                except SemanticGateClosed as exc:
                    # The message box mounts its Button and typed text in separate
                    # Unity updates. Keep the exact-cost gate, but retry this
                    # documented transient until the bounded start transition ends.
                    last_prompt_error = exc
                    time.sleep(0.25)
                    continue
                if prompt_cost == expected_cost:
                    receipt = self._confirm_research_start(expected_cost)
                    self._record_direct_action('research', receipt)
                    context.start_confirm_receipt = receipt
                    context.last_projects = None
                    break
                time.sleep(0.25)
            else:
                raise SemanticGateClosed(
                    "research start confirmation did not show the selected exact cost"
                ) from last_prompt_error

        deadline = time.monotonic() + 8.0
        last_error: Optional[SemanticOracleError] = None
        while time.monotonic() < deadline:
            try:
                running = self.oracle.research_detail_state()
                self._require_selected_research_identity(detail=running)
                if running.code == context.selected_code and running.is_running:
                    return True
            except SemanticOracleError as exc:
                last_error = exc
            time.sleep(0.25)
        raise SemanticGateClosed(
            "research did not enter running state after exact-cost confirmation"
        ) from last_error

    def _confirm_research_start(self, expected_costs: Tuple[Tuple[str, int], ...]) -> ActionReceipt:
        """Bind the complete cost match and input to the same fresh frame."""
        oracle = self._fresh_input_oracle()
        if not expected_costs or oracle.research_start_prompt_costs() != expected_costs:
            raise SemanticGateClosed("research costs changed before confirmation input")
        self._require_selected_research_identity(oracle=oracle)
        return self._dispatch_mutation(
            "research.start", lambda: oracle.click("research/start/confirm")
        )

    def _require_selected_research_identity(self, *, oracle=None, detail=None):
        """Keep the ALAS-selected card identity through its cost/queue modal."""
        context = self._research_context
        if context is None or context.selected_code is None:
            return
        if detail is None:
            oracle = oracle or self.oracle
            reader = getattr(oracle, "research_detail_identity", None)
            if callable(reader):
                code, series = reader()
            else:
                detail = oracle.research_detail_state()
        if detail is not None:
            code, series = detail.code, getattr(detail, "series", None)
        if code != context.selected_code:
            raise SemanticGateClosed("selected research project identity changed")
        if context.selected_series is not None and series != context.selected_series:
            raise SemanticGateClosed("selected research project series changed or absent")

    def _click_selected_research_target(self, target):
        oracle = self._fresh_input_oracle()
        self._require_selected_research_identity(oracle=oracle)
        if target == "research/detail/start":
            from ..en_restart import current_profile
            if current_profile.get() is not None:
                detail = oracle.research_detail_state()
                self._require_selected_research_identity(detail=detail)
                if not detail.can_start or not _research_start_allowed(detail, _research_detail_costs(detail)):
                    raise SemanticGateClosed("EN research project is unavailable or outside the probe settings")
        if target == "research/detail/queue":
            return oracle.click_research_queue_add()
        return oracle.click(target)

    def validate_research_filter(self, filter_: object, value: str) -> None:
        """Use ALAS parsing as-is outside the strict filter replay checks."""
        if getattr(getattr(self, "_action_ledger", None), "in_native_task", False) is True:
            return
        if not isinstance(value, str):
            raise SemanticGateClosed("research filter must be text")
        normalized = re.sub(r"[ \t\r\n]", "", value)
        normalized = re.sub(r"[＞﹥›˃ᐳ❯]", ">", normalized)
        normalized = re.sub(r"[‐‑‒–—―−－﹣﹘⁃]", "-", normalized)
        tokens = normalized.split(">")
        regex = getattr(filter_, "regex", None)
        is_preset = getattr(filter_, "is_preset", None)
        if not hasattr(regex, "fullmatch") or not callable(is_preset):
            raise SemanticGateClosed("research filter contract is unavailable")
        invalid = tuple(
            token
            for token in tokens
            if not token
            or (not is_preset(token) and regex.fullmatch(token.lower()) is None)
        )
        if invalid:
            raise SemanticGateClosed(
                "research filter contains invalid token(s): " + ", ".join(invalid)
            )

    def _open_shipyard_series(self) -> ActionReceipt:
        # The page and its back button can appear before version_btn acquires
        # its hit area. Wait on the same shipyard, never retry a dispatched tap.
        count = self._live_oracle.input_dispatch_count
        previous = initial = pending_owner = None
        for attempt in range(16):
            if attempt:
                time.sleep(.15)
            reader = self._fresh_input_oracle()
            state = reader.read_state()
            generation = state.generation
            if previous is not None and generation < previous:
                raise SemanticGateClosed('shipyard series observation moved backwards')
            if generation == previous:
                continue
            previous = generation
            current, ready = reader.shipyard_series_entry()
            if current is None or pending_owner is not None:
                button = reader._unique(state, 'shipyard/series/open')
                owner = (state.snapshot['pid'], state.scene_handle, button.raw.get('instance_id'))
                if (type(owner[2]) is not int or (pending_owner is not None and pending_owner != owner)
                        or current is None and (ready or initial is not None)):
                    raise SemanticGateClosed('shipyard series owner changed while loading')
                pending_owner = owner
            if initial is None:
                initial = current
            if current != initial or self._live_oracle.input_dispatch_count != count:
                raise SemanticGateClosed('shipyard series changed before opening')
            if ready:
                return self._record_direct_action('shipyard', reader.click('shipyard/series/open'))
        raise AlasSemanticActionDeferred('开发船坞的期数按钮尚不可用，未打开选择页')

    def shipyard_select_series(self, series: int) -> ActionReceipt:
        self._package_gate()
        if type(series) is not int or series < 1:
            raise ValueError("shipyard series must be positive")
        self._shipyard_focus = None
        self._shipyard_selected_series = series
        opened = self._open_shipyard_series()
        deadline = time.monotonic() + 8.0
        while True:
            reader = self._fresh_input_oracle()
            if (reader.read_state().generation > opened.generation
                    and reader.shipyard_series_choice_available(series)):
                receipt = self._record_direct_action('shipyard', reader.click_shipyard_series(series))
                break
            if time.monotonic() >= deadline:
                raise SemanticGateClosed("shipyard series choices did not become actionable")
            time.sleep(0.25)
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            reader = self._fresh_input_oracle()
            if (reader.read_state().generation > receipt.generation
                    and reader.shipyard_page_visible() and not reader.shipyard_series_choices_visible()):
                try:
                    if reader.shipyard_series() == series:
                        return receipt
                except SemanticGateClosed:
                    pass
            time.sleep(0.25)
        raise SemanticGateClosed("shipyard series transition timed out")

    def shipyard_select_ship(self, index: int) -> ShipyardState:
        self._package_gate()
        self._shipyard_focus = None
        series = self._shipyard_selected_series
        for attempt in range(3):
            try:
                reader = self._fresh_input_oracle()
                if series is not None and reader.shipyard_series() != series:
                    raise SemanticGateClosed('shipyard series changed before ship selection')
                receipt = reader.click_shipyard_ship(index)
                break
            except SemanticGateClosed as exc:
                # This exact failure is raised before any tap. Reacquire the
                # two endpoints; never retry a dispatched/ambiguous action.
                if str(exc) != "shipyard input snapshots are not coherent" or attempt == 2:
                    raise
                time.sleep(0.1)
        self._record_direct_action('shipyard', receipt)
        if not receipt.semantic_id.endswith('/already'):
            # Preserve original ShipyardUI's 1.5-second detail transition
            # delay: the checked toggle can precede the new title/DEV pane.
            time.sleep(1.5)
        deadline = time.monotonic() + 8.0
        last_error: Optional[SemanticOracleError] = None
        while time.monotonic() < deadline:
            try:
                reader = self._fresh_input_oracle()
                ship = reader.shipyard_state(index)
                if series is not None:
                    if (reader.shipyard_series() != series or ship.ship_index != index
                            or (not receipt.semantic_id.endswith('/already') and ship.generation <= receipt.generation)):
                        raise SemanticGateClosed('shipyard focus does not match the selected ship')
                    self._shipyard_focus = (series, index, ship.ship_name)
                return ship
            except SemanticOracleError as exc:
                last_error = exc
                time.sleep(0.25)
        raise SemanticGateClosed("shipyard ship transition timed out") from last_error

    def shipyard_state(self, index: int) -> ShipyardState:
        self._package_gate()
        return self._frame_or_live_observation_oracle().shipyard_state(index)

    def shipyard_strengthen_panel(self, index):
        self._package_gate()
        return self._frame_or_live_observation_oracle().shipyard_strengthen_panel(index)

    def shipyard_active_phase(self):
        self._package_gate()
        return self._frame_or_live_observation_oracle().shipyard_active_phase()

    def shipyard_cannot_strengthen(self, index):
        self._package_gate()
        return self._frame_or_live_observation_oracle().shipyard_cannot_strengthen(index)

    def shipyard_fate_available(self):
        self._package_gate()
        return self._frame_or_live_observation_oracle().shipyard_fate_available()

    def shipyard_enter_fate(self, index):
        self._package_gate()
        return self._record_direct_action('shipyard', self.oracle.click_shipyard_fate(index))

    def shipyard_change_quantity(self, index, delta):
        self._package_gate()
        receipt, advanced = self.oracle.click_shipyard_quantity(index, delta)
        self._record_direct_action('shipyard', receipt)
        return advanced

    def _require_shipyard_focus(self, panel):
        # The same navbar position can be a different ship after a series
        # change. Retain ALAS' confirmed selection across DEV/FATE transitions.
        if (self._shipyard_selected_series is not None
                and self._shipyard_focus != (panel.series, panel.ship_index, panel.ship_name)):
            raise SemanticGateClosed('shipyard offer does not match the selected ship')

    def begin_shipyard_purchase(self, index, rarity, quantity, maximum_cost):
        """Bind the quantity and ordinary-coin budget selected by original ALAS."""
        self._package_gate()
        if (type(quantity) is not int or quantity <= 0 or type(maximum_cost) is not int
                or maximum_cost < 0 or rarity not in ('PR', 'DR')):
            raise ValueError('shipyard purchase request is malformed')
        before = self._fresh_input_oracle().shipyard_purchase_state(index)
        self._require_shipyard_focus(before.panel)
        if (before.rarity != rarity.lower() or before.panel.quantity != quantity
                or before.panel.total_price is None
                or not 0 <= before.panel.total_price <= maximum_cost
                or before.panel.total_price > before.coins):
            raise SemanticGateClosed('shipyard displayed purchase exceeds original ALAS request')
        self._shipyard_purchase_context = dict(before=before, submit=None, confirm=None)
        return before

    def end_shipyard_purchase(self):
        self._shipyard_purchase_context = None

    def shipyard_blueprint_count(self, index):
        self._package_gate()
        return self._frame_or_live_observation_oracle().shipyard_blueprint_count(index)

    def begin_shipyard_blueprint_use(self, index, quantity):
        self._package_gate()
        if type(quantity) is not int or quantity <= 0:
            raise ValueError('shipyard inventory use quantity must be positive')
        before = self._fresh_input_oracle().shipyard_blueprint_use_state(index)
        self._require_shipyard_focus(before.panel)
        if before.panel.quantity != quantity:
            raise SemanticGateClosed('shipyard inventory selection differs from original ALAS request')
        self._shipyard_blueprint_use_context = dict(before=before, submit=None)
        return before

    def end_shipyard_blueprint_use(self):
        self._shipyard_blueprint_use_context = None

    def _shipyard_blueprint_use_context_required(self):
        context = getattr(self, '_shipyard_blueprint_use_context', None)
        if context is None:
            raise SemanticGateClosed('shipyard inventory use requires an original ALAS request')
        return context

    def shipyard_blueprint_use_submit(self):
        self._package_gate()
        context = self._shipyard_blueprint_use_context_required()
        if context['submit'] is not None:
            return False
        context['submit'] = self._fresh_input_oracle().click_shipyard_blueprint_use(context['before'])
        return True

    def shipyard_blueprint_use_completed(self):
        self._package_gate()
        context = self._shipyard_blueprint_use_context_required()
        if context['submit'] is None:
            return False
        before = context['before']
        with input_result_scope(dispatched=not context.get('completed', False)):
            after = self.oracle.shipyard_blueprint_use_result(before.panel.ship_index)
            if after is None or after.blueprint_count == before.panel.blueprint_count:
                return False
            self.oracle.verify_shipyard_blueprint_use(before, after)
        context.setdefault('after', after)
        context['completed'] = True
        return True

    def verify_shipyard_blueprint_use(self):
        if not self.shipyard_blueprint_use_completed():
            raise SemanticGateClosed('shipyard inventory use has no exact consumption postcondition')

    def _shipyard_purchase_context_required(self):
        context = getattr(self, '_shipyard_purchase_context', None)
        if context is None:
            raise SemanticGateClosed('shipyard purchase requires an original ALAS request')
        return context

    def shipyard_purchase_submit(self):
        self._package_gate()
        context = self._shipyard_purchase_context_required()
        if context['submit'] is not None:
            return False
        self._require_action_grant('shop.purchase')
        context['submit'] = self._fresh_input_oracle().click_shipyard_purchase_submit(context['before'])
        return True

    def shipyard_purchase_confirm(self, text):
        self._package_gate()
        context = self._shipyard_purchase_context_required()
        if text != 'BP_BUY':
            raise SemanticGateClosed('shipyard inventory consumption is a separate operation')
        if context['confirm'] is not None:
            return False
        with input_result_scope(dispatched=context['submit'] is not None):
            reader = self._fresh_input_oracle()
            if not reader.shipyard_purchase_prompt(context['before']):
                return False
        if context['submit'] is None:
            raise SemanticGateClosed('shipyard purchase prompt has no matching submit')
        context['confirm'] = self._dispatch_mutation(
            'shop.purchase', lambda: reader.click_shipyard_purchase_confirm(context['before']))
        return True

    def shipyard_purchase_completed(self):
        self._package_gate()
        context = self._shipyard_purchase_context_required()
        if context['confirm'] is None:
            return False
        with input_result_scope(dispatched=not context.get('completed', False)):
            after = self.oracle.shipyard_purchase_result()
            if after is None or after.purchased == context['before'].purchased:
                return False
            self.oracle.verify_shipyard_purchase(context['before'], after)
        context.setdefault('after', after)
        context['completed'] = True
        return True

    def verify_shipyard_purchase(self):
        if not self.shipyard_purchase_completed():
            raise SemanticGateClosed('shipyard purchase has no exact consumption postcondition')

    def research_detail_state(self) -> ResearchDetailState:
        self._package_gate()
        return self.oracle.research_detail_state()

    def research_equipment_remaining(self, code: str, series: int, total: int) -> Optional[int]:
        self._package_gate()
        context = self._research_context
        if (context is None or (context.selected_code, context.selected_series) != (code, series)
                or context.selected_status not in (ResearchProjectStatus.RUNNING, ResearchProjectStatus.WAITING)
                or context.stop_receipt is not None or context.queue_add_receipt is not None
                or not self._action_ledger.allowed("research.start")):
            return None
        return self._require_frame_observation_oracle().research_equipment_remaining(code, series, total)

    def research_detail_available(self) -> bool:
        self._package_gate()
        if self._research_context is None:
            raise SemanticGateClosed("research detail used outside ALAS research flow")
        try:
            detail = self.oracle.research_detail_state()
            return bool(
                detail.can_start
                and self._action_ledger.allowed("research.start")
                and self._research_context.start_receipt is None
            )
        except SemanticGateClosed:
            if self._active_flow_allows_passive_probe():
                return False
            raise

    def research_detail_is_running(self) -> bool:
        self._package_gate()
        if self._research_context is None:
            raise SemanticGateClosed("research detail used outside ALAS research flow")
        return self.oracle.enabled("research/detail/stop")

    def research_detail_can_queue(self) -> bool:
        self._package_gate()
        if self._research_context is None:
            raise SemanticGateClosed("research detail used outside ALAS research flow")
        return self.oracle.research_queue_add_available()

    def research_queue_state(self) -> ResearchQueueState:
        self._package_gate()
        if self._research_context is None:
            raise SemanticGateClosed("research queue used outside ALAS research flow")
        return self.oracle.research_queue_state()

    def research_queue_empty_slots(self) -> int:
        return self.research_queue_state().empty_slots

    def research_queue_fill_slots(self) -> int:
        """Return the slots ALAS may fill under this run's mutation budget."""

        if self._research_context is None:
            raise SemanticGateClosed("research queue used outside ALAS research flow")
        if not self._action_ledger.allowed("research.start"):
            return 0
        # ALAS can ask for capacity immediately after closing a project.
        source = self._current_or_refreshed_observation()
        if source.enabled("research/queue/enter"):
            # ALAS calls get_queue_slot() from its card page. The queue modal
            # is not open there, so read its five status marks from the same
            # screenshot as that page check. Starting/queueing still validates
            # its own fresh input frame, rather than using this scan as proof.
            return source.research_queue_indicator_empty_slots()
        return self.research_queue_empty_slots()

    def research_queue_remaining_seconds(self) -> int:
        return self.research_queue_state().first_remaining_seconds

    def research_series(self) -> List[int]:
        return [project.series for project in self.research_projects()]

    def research_statuses(self) -> List[str]:
        # Upstream's coarse status means "not running or finished" here; it
        # treats a conditional card as detail and owns satisfying its task.
        # Keep the unmet condition in the typed model. Start/queue admission
        # still reads the actual detail controls and required resources.
        return ['detail' if project.status == ResearchProjectStatus.REQUIREMENTS_UNMET
                else project.status.value for project in self.research_projects()]

    def research_detail_stable(self) -> None:
        """Resolve ALAS' shared stability checker against the last accepted input."""

        self._package_gate()
        if self._research_context is None:
            raise SemanticGateClosed("research detail stability used outside ALAS research flow")
        # research_reset() calls the same native checker as selecting a
        # project, but the refresh confirmation returns to the five cards.
        if self._research_context.reset_stability_pending:
            self.research_page_stable()
            self._research_context.reset_stability_pending = False
            return
        deadline = time.monotonic() + 6.0
        previous: Optional[Tuple[object, ...]] = None
        last_error: Optional[SemanticGateClosed] = None
        while time.monotonic() < deadline:
            try:
                detail = self.oracle.research_detail_state()
                signature = (
                    detail.code,
                    detail.subtitle,
                    detail.duration_seconds,
                    detail.resource_id,
                    detail.resource_owned,
                    detail.resource_required,
                    _research_detail_costs(detail),
                    detail.requirement,
                    detail.can_start,
                    detail.can_queue,
                    detail.is_running,
                    detail.is_finished,
                )
                if signature == previous:
                    return
                previous = signature
                last_error = None
            except SemanticGateClosed as exc:
                last_error = exc
                previous = None
            time.sleep(0.25)
        raise SemanticGateClosed("research detail did not become stably typed") from last_error

    def research_page_stable(self) -> None:
        """Require two coherent identical typed research-card snapshots.

        Upstream uses a fixed image checker after leaving the queue.  In
        semantic mode the complete five-card projection is the equivalent
        observation: it must stay structurally identical across two fresh
        reads before ALAS continues its existing state machine.
        """

        self._package_gate()
        if self._research_context is None:
            raise SemanticGateClosed("research stability used outside ALAS research flow")
        deadline = time.monotonic() + 6.0
        previous: Optional[Tuple[Tuple[object, ...], ...]] = None
        last_error: Optional[SemanticGateClosed] = None
        while time.monotonic() < deadline:
            try:
                states = self.oracle.research_projects()
                if len(states) != 5 or {state.slot for state in states} != set(
                    range(1, 6)
                ):
                    raise SemanticGateClosed(
                        "research stability requires exactly five card slots"
                    )
                if {state.unity_index for state in states} != set(range(1, 6)):
                    raise SemanticGateClosed(
                        "research stability requires unique Unity card identities"
                    )
                signature = tuple(
                    sorted(
                        (
                            state.slot,
                            state.unity_index,
                            state.code,
                            state.series,
                            state.duration_seconds,
                            state.status.value,
                        )
                        for state in states
                    )
                )
                if signature == previous:
                    self._research_context.last_projects = states
                    self._research_context.last_projects_observed_at = time.monotonic()
                    return
                previous = signature
                last_error = None
            except SemanticResearchStatusUnavailable as exc:
                # Unknown labels remain a task-local capability gap even
                # immediately after ALAS has collected queue rewards.
                self._research_context.last_projects = None
                raise AlasSemanticUnmapped(str(exc)) from exc
            except SemanticGateClosed as exc:
                last_error = exc
                previous = None
            time.sleep(0.25)
        raise SemanticGateClosed("research page did not become stably typed") from last_error

    def research_finished_index(self) -> Optional[int]:
        finished = [
            project.slot - 1
            for project in self.research_projects()
            if project.status == ResearchProjectStatus.FINISHED
        ]
        if len(finished) > 1:
            raise SemanticGateClosed("multiple finished research projects are ambiguous")
        return finished[0] if finished else None

    def _inherited_research_cancel_target(self, oracle):
        # The original Research.run recovery port predates refresh support.
        # Neither kind of inherited dialog carries confirmation authority.
        context = self._research_context
        if context is None or context.selected_code is not None or any(
                receipt is not None for receipt in (
                    context.reset_entry_receipt, context.start_receipt, context.start_confirm_receipt,
                    context.queue_add_receipt, context.queue_confirm_receipt,
                    context.stop_receipt, context.stop_confirm_receipt)):
            return None
        for target in ("research/queue/cancel", "research/reset/cancel"):
            if oracle.enabled(target):
                return target
        return None

    def _confirm_research_queue_entry(self, receipt):
        try:
            self.oracle.research_queue_state()
        except SemanticGateClosed as exc:
            if str(exc) != "research queue has no typed identity anchor":
                raise
            # The queue and card list share Back. Only the original, still
            # actionable card page can yield to ALAS' task-local retry.
            reader = self._fresh_input_oracle()
            state = reader.read_state()
            if (state.generation <= receipt.generation
                    or not reader.research_page_visible()
                    or not reader.enabled(receipt.semantic_id)):
                raise
            raise SemanticNavigationPending(
                receipt.semantic_id,
                dict(semantic_id=receipt.semantic_id, generation=receipt.generation,
                     path=receipt.path),
                state.generation,
                "research queue did not open; the card page is still active",
            ) from exc
        return receipt

    def _appear_research(self, name):
        if name == "RESEARCH_INHERITED_QUEUE_CANCEL" and self._research_context is None:
            return False
        if name in RESEARCH_VIRTUAL_RESOURCES and self._research_context is not None:
            if name == "RESEARCH_INHERITED_QUEUE_CANCEL":
                return self._inherited_research_cancel_target(self.oracle) is not None
            if name == "RESET_AVAILABLE":
                return (self._research_context.reset_entry_receipt is None
                        and self._frame_or_live_observation_oracle().research_reset_available()
                        and self._action_ledger.allowed("research.start"))
            if name == "QUEUE_CHECK":
                try:
                    # The retained post-exit capacity is not page identity.
                    # ALAS must see the current queue before skipping entry.
                    self.oracle.research_queue_state()
                    return True
                except SemanticGateClosed:
                    return False
            if name == "RESEARCH_GOTO_QUEUE":
                return self.oracle.enabled("research/queue/enter")
            if name in ("DETAIL_NEXT", "RESEARCH_COST_CHECKER"):
                try:
                    self.oracle.research_detail_state()
                    return True
                except SemanticGateClosed:
                    return False
            if name == "RESEARCH_START":
                try:
                    detail = self.oracle.research_detail_state()
                except SemanticGateClosed:
                    return False
                return (
                    detail.can_start
                    and self._action_ledger.allowed("research.start")
                    and self._research_context.start_receipt is None
                )
            if name in ("POPUP_CANCEL", "POPUP_CONFIRM"):
                context = self._research_context
                if context.reset_entry_receipt is not None and context.reset_confirm_receipt is None:
                    target = "research/reset/cancel" if name == "POPUP_CANCEL" else "research/reset/confirm"
                    return self._frame_or_live_observation_oracle().enabled(target)
                if context.stop_receipt is not None:
                    return bool(context.stop_confirm_receipt is None and self.oracle.enabled(
                        "research/stop/cancel" if name == "POPUP_CANCEL" else "research/stop/confirm"))
                if context.queue_add_receipt is not None:
                    target = (
                        "research/queue/cancel"
                        if name == "POPUP_CANCEL"
                        else "research/queue/confirm"
                    )
                    return bool(
                        context.queue_confirm_receipt is None
                        and self.oracle.enabled(target)
                    )
                cost = self.oracle.research_start_prompt_costs()
                return bool(
                    context.start_receipt is not None
                    and context.start_confirm_receipt is None
                    and self._action_ledger.allowed("research.start")
                    and cost is not None
                    and cost == context.pending_resource_costs
                )
            if name == "RESEARCH_UNAVAILABLE":
                try:
                    self.oracle.research_detail_state()
                except SemanticGateClosed:
                    return False
                return not self.research_detail_available()
            if name == "RESEARCH_STOP":
                return self.research_detail_is_running()
            if name == "RESEARCH_QUEUE_ADD":
                return self.oracle.research_queue_add_visible()
            if name == "RESEARCH_DETAIL_QUIT":
                return self.oracle.enabled("research/detail/root")
            if name == "QUEUE_CLAIM_REWARD":
                try:
                    # Navigation's cached queue capacity can outlive its page
                    # after a claim. Action presence belongs to this screenshot.
                    queue = self._frame_or_live_observation_oracle().research_queue_state()
                except SemanticGateClosed:
                    return False
                return queue.reward_claimable and self._action_ledger.allowed(
                    "research.reward"
                )
            if name in ("GET_ITEMS_1", "GET_ITEMS_2", "GET_ITEMS_3", "GET_ITEMS_RESEARCH_SAVE"):
                return bool(
                    self._research_context.reward_receipts
                    and self._award_close_target() is not None
                )
            if name == "BACK_ARROW":
                return self.oracle.enabled("research/page/back")
        research_entrance = re.fullmatch(r"ENTRANCE_([1-5])", name)
        if research_entrance is not None and self._research_context is not None:
            slot = int(research_entrance.group(1))
            try:
                return any(
                    project.slot == slot and project.button.actionable
                    for project in self.oracle.research_projects()
                )
            except SemanticGateClosed:
                return False
        return UNHANDLED

    def _click_research(self, name):
        if self._research_context is not None and name in RESEARCH_CLICK_RESOURCES:
            context = self._research_context
            if name == "RESET_AVAILABLE":
                if context.reset_entry_receipt is not None:
                    return context.reset_entry_receipt
                self._require_action_grant("research.start")
                oracle = self._fresh_input_oracle()
                oracle.research_projects()
                context.reset_entry_receipt = oracle.click("research/reset/enter")
                return context.reset_entry_receipt
            if name == "RESEARCH_INHERITED_QUEUE_CANCEL":
                oracle = self._fresh_input_oracle()
                target = self._inherited_research_cancel_target(oracle)
                if target is None:
                    raise SemanticGateClosed("research recovery requires an inherited unsubmitted prompt")
                return oracle.click(target)
            if name in ('POPUP_CONFIRM', 'POPUP_CANCEL'):
                prompt_kind = self.oracle.observation_prompt_kind()
                if ((prompt_kind == 'opsi-exit'
                        and self.oracle.operation_siren_exit_prompt_visible())
                        or (name == 'POPUP_CONFIRM' and prompt_kind is None
                            and self._operation_siren_exit_receipt is not None
                            and time.monotonic() <= self._operation_siren_entry_transition_until)):
                    # The shared OS port also owns repeated old confirmation
                    # probes after exit; it proves the destination and returns
                    # its existing receipt without submitting another input.
                    return UNHANDLED
            if name == "RESEARCH_GOTO_QUEUE":
                target = "research/queue/enter"
                cached = context.navigation_receipts.get(target)
                if (
                    cached is not None
                    and time.monotonic() <= context.passive_transition_until
                ):
                    return self._confirm_research_queue_entry(cached)
                deadline = time.monotonic() + 6.0
                while True:
                    if self._input_frame_refresher is not None:
                        self._input_frame_refresher()
                    try:
                        receipt = self._record_mission_transition(
                            self.oracle.click(target)
                        )
                        break
                    except SemanticGateClosed as exc:
                        if (
                            str(exc) != "semantic target is not actionable"
                            or time.monotonic() >= deadline
                        ):
                            raise
                        time.sleep(0.25)
                context.navigation_receipts[target] = receipt
                # A new entry ends the previous exit transaction. The shared
                # transition deadline must not revive its cached BACK_ARROW.
                context.navigation_receipts.pop("research/page/back", None)
                # ALAS may poll again before the queue panel has mounted.
                # Wait for its exact typed identity here so a second click
                # cannot close the panel or repeat an input without progress.
                return self._confirm_research_queue_entry(receipt)
            if name == "RESEARCH_DETAIL_QUIT":
                target = "research/detail/root"
                prior = context.navigation_receipts.get(target)
                if prior is not None:
                    # ALAS can request the same exit twice after it fills the
                    # queue. A later card selection clears this receipt. Never
                    # issue another tap while a previous exit is in flight.
                    reader = self._fresh_input_oracle()
                    state = reader.read_state()
                    if (state.generation > prior.generation and not reader.exists(target)
                            and reader.research_page_visible()
                            and not reader._blocking_rules(state, "research/page/back")):
                        return prior
                    raise SemanticGateClosed("research detail exit has no verified card-page result")
                receipt = self.oracle.click(target)
                context.navigation_receipts[target] = receipt
                return receipt
            if name == "RESEARCH_START":
                detail = self.oracle.research_detail_state()
                if (
                    context.start_receipt is not None
                    or not detail.can_start
                ):
                    raise SemanticGateClosed(
                        "research start requires sufficient resources and an unsubmitted project"
                    )
                if context.selected_code is not None and detail.code != context.selected_code:
                    raise SemanticGateClosed("selected research project identity changed")
                self._require_selected_research_identity(detail=detail)
                self._require_action_grant("research.start")
                detail_costs = _research_detail_costs(detail)
                expected_costs = tuple(
                    (resource_id, required)
                    for resource_id, _owned, required in detail_costs
                )
                receipt = self._click_selected_research_target("research/detail/start")
                context.start_receipt = receipt
                context.start_confirm_receipt = None
                context.pending_resource_costs = tuple(sorted(expected_costs))
                if expected_costs:
                    context.pending_resource_id, context.pending_resource_required = (
                        expected_costs[0]
                    )
                else:
                    context.pending_resource_id = None
                    context.pending_resource_required = None
                return receipt
            if name == "POPUP_CONFIRM":
                if context.reset_entry_receipt is not None and context.reset_confirm_receipt is None:
                    oracle = self._fresh_input_oracle()
                    if oracle.read_state().generation <= context.reset_entry_receipt.generation:
                        raise SemanticGateClosed("research reset prompt did not advance after entry")
                    receipt = self._dispatch_mutation(
                        "research.start", lambda: oracle.click("research/reset/confirm"))
                    context.reset_confirm_receipt = receipt
                    context.reset_stability_pending = True
                    context.last_projects = None
                    self._live_oracle.wait_for("research/queue/enter", timeout_seconds=8,
                                               minimum_generation=receipt.generation)
                    return receipt
                if context.stop_receipt is not None:
                    if context.stop_confirm_receipt is not None:
                        return context.stop_confirm_receipt
                    receipt = self._click_selected_research_target("research/stop/confirm")
                    context.stop_confirm_receipt = receipt
                    context.last_projects = None
                    def stopped():
                        detail = self.oracle.research_detail_state()
                        self._require_selected_research_identity(detail=detail)
                        if detail.is_running:
                            raise SemanticGateClosed("research stop postcondition has not advanced")
                        if self.oracle.read_state().generation <= receipt.generation:
                            raise SemanticGateClosed("research stop generation has not advanced")
                        return detail
                    self.oracle._retry_transition_read(stopped, attempts=30, interval_seconds=0.1)
                    return receipt
                if context.queue_add_receipt is not None:
                    if context.queue_confirm_receipt is not None:
                        return context.queue_confirm_receipt
                    if context.queue_add_requires_start_grant:
                        receipt = self._dispatch_mutation(
                            "research.start",
                            lambda: self._click_selected_research_target("research/queue/confirm"),
                        )
                    else:
                        receipt = self._click_selected_research_target("research/queue/confirm")
                    context.queue_confirm_receipt = receipt
                    context.last_projects = None
                    return receipt
                expected = context.pending_resource_costs
                if (
                    context.start_receipt is None
                    or context.start_confirm_receipt is not None
                    or self.oracle.research_start_prompt_costs() != expected
                ):
                    raise SemanticGateClosed(
                        "research start confirmation does not match the budgeted project"
                    )
                receipt = self._confirm_research_start(expected)
                context.start_confirm_receipt = receipt
                context.last_projects = None
                return receipt
            if name == "RESEARCH_QUEUE_ADD":
                if (
                    context.queue_add_receipt is not None
                    and time.monotonic() <= context.passive_transition_until
                ):
                    return context.queue_add_receipt
                confirmed_start = context.start_confirm_receipt is not None
                existing_running = (
                    not confirmed_start
                    and context.selected_status in (
                        ResearchProjectStatus.RUNNING, ResearchProjectStatus.WAITING
                    )
                    and self.research_detail_is_running()
                    and self.research_detail_can_queue()
                )
                if not confirmed_start and not existing_running:
                    raise SemanticGateClosed(
                        "research queue add requires a confirmed start or one budgeted running project"
                    )
                if existing_running:
                    self._require_action_grant("research.start")
                receipt = self._click_selected_research_target("research/detail/queue")
                context.queue_add_receipt = receipt
                context.queue_confirm_receipt = None
                context.queue_add_requires_start_grant = existing_running
                context.last_projects = None
                return self._record_mission_transition(receipt)
            if name == "RESEARCH_STOP":
                if context.selected_code is None:
                    raise SemanticGateClosed("research stop requires an ALAS-selected project")
                if (context.selected_code.startswith("E-") and context.start_confirm_receipt is None
                        and context.selected_status in (ResearchProjectStatus.RUNNING, ResearchProjectStatus.WAITING)):
                    from .contracts import AlasSemanticActionDeferred
                    raise AlasSemanticActionDeferred("do not cancel an inherited equipment project")
                if context.stop_receipt is not None:
                    return context.stop_receipt
                receipt = self._click_selected_research_target("research/detail/stop")
                context.stop_receipt = receipt
                return receipt
            if name == "QUEUE_CLAIM_REWARD":
                input_oracle = self._fresh_input_oracle()
                queue = input_oracle.research_queue_state()
                if not queue.reward_claimable:
                    raise SemanticGateClosed("research queue has no claimable reward")
                receipt = self._dispatch_mutation(
                    "research.reward",
                    lambda: input_oracle.click("research/queue/claim"),
                )
                context.reward_receipts.append(receipt)
                context.last_projects = None
                return receipt
            if name in (
                "GET_ITEMS_1",
                "GET_ITEMS_2",
                "GET_ITEMS_3",
                "GET_ITEMS_RESEARCH_SAVE",
            ):
                if not context.reward_receipts:
                    raise SemanticGateClosed(
                        "research reward popup requires a budgeted queue claim"
                    )
                target = self._award_close_target()
                if target is None:
                    if (context.popup_close_receipts
                            and not self.oracle.observation_target_present('reward/award-info/close')
                            and not self.oracle.observation_target_present('reward/award-info1/close')):
                        previous = context.popup_close_receipts[-1]
                        self.oracle.research_queue_state()
                        if self.oracle.read_state().generation > previous.generation:
                            return previous
                    raise SemanticGateClosed("reviewed research reward popup is absent")
                receipt = self.oracle.click(target)
                context.popup_close_receipts.append(receipt)
                return receipt
            if name == "BACK_ARROW":
                cached = context.navigation_receipts.get("research/page/back")
                if (
                    cached is not None
                    and time.monotonic() <= context.passive_transition_until
                ):
                    return cached
                receipt = self._record_mission_transition(
                    self.oracle.click("research/page/back")
                )
                context.navigation_receipts["research/page/back"] = receipt
                # ALAS may return to the queue again within the same task.
                # Duplicate suppression belongs only to this navigation leg.
                context.navigation_receipts.pop("research/queue/enter", None)
                return receipt
        return UNHANDLED
