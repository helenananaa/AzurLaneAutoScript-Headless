"""Task-scoped observation recovery. Never re-enter a task or submit input."""
from __future__ import annotations

import sys
import time
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar

from ..oracle.errors import (
    ObserverConnectionInterrupted, ObserverForwardRestored, ObserverResponseTimeout, SemanticOracleError,
    SemanticGateClosed,
    PrecombatBackOffscreen, SemanticCampaignFleetIncomplete, SemanticCommissionViewportPending,
    SemanticFrameTransition, SemanticReadUnavailable, SemanticResearchStatusUnavailable,
    SemanticTacticalBookLoading, SemanticTargetMissing, SemanticViewportReanchorRequired,
)
from ..recovery_evidence import pending_effects
from ..recovery_policy import (
    LANDMARKS, LOCAL_READS, MAX_SAMPLES, SCHEMA, admission, evaluate, markers, surface, task_boundary,
)
from .errors import ExpiredFrameError, StaleFrameError

_active = ContextVar("alas_managed_recovery", default=None)
_CONNECTION = (ObserverConnectionInterrupted, ObserverResponseTimeout, ObserverForwardRestored)
_RECOVERABLE = _CONNECTION + (
    StaleFrameError, ExpiredFrameError, SemanticTargetMissing, SemanticReadUnavailable, SemanticFrameTransition,
    SemanticResearchStatusUnavailable, SemanticCommissionViewportPending, SemanticTacticalBookLoading,
    SemanticCampaignFleetIncomplete, SemanticViewportReanchorRequired, PrecombatBackOffscreen,
)


# Only task code is eligible. Config, device lifecycle, login, input preflight
# and the runtime contract retain their existing failure paths. In particular
# never catch SystemExit from ALAS or infer an error class from its text.
_TASK_ERRORS = (SemanticGateClosed, IndexError, KeyError, AttributeError, ValueError,
                TypeError, RuntimeError, NotImplementedError, ZeroDivisionError)


def _fault_origin(exc, script_error, *, known_read=False):
    # Resolve optional native modules only after ALAS has loaded them. A
    # same-named exception from a plugin or a shared service is not evidence.
    native_zone = type(exc) is getattr(sys.modules.get("module.os.globe_operation"), "OSExploreError", None)
    if ((not known_read and type(exc) not in _TASK_ERRORS and type(exc) is not script_error and not native_zone)
            or exc.__cause__ is not None or exc.__context__ is not None):
        return None
    tb = exc.__traceback__
    if tb is None:
        return None
    while tb.tb_next is not None:
        tb = tb.tb_next
    # Use the place that actually raised, not a task higher up the stack
    # that happened to call a failing shared service. Store no paths or locals.
    module = tb.tb_frame.f_globals.get("__name__")
    if not isinstance(module, str):
        return None
    if native_zone and not module.startswith(("module.os.", "module.os_handler.")):
        return None
    for prefix, kind, shared in (
        ("alas_headless.oracle.", "oracle", ("core", "transport", "input_outcome", "contracts", "login")),
        ("alas_headless.adapter.semantic.", "adapter", ("adapter", "core", "session", "legacy", "login",
                                                       "contracts", "shop_journal")),
        ("module.", "native", ("base", "config", "device", "logger", "notify", "handler", "server_checker",
                               "exception", "webui", "statistics")),
    ):
        if module.startswith(prefix):
            part = module[len(prefix):].partition(".")[0]
            if part and part not in shared:
                return kind
    return None


def _units(record):
    units = record.get("action_units")
    if not isinstance(units, dict) or any(type(x) is not int or x < 0 for x in units.values()):
        return None
    return sum(units.values())


def _globe_key(reader, state, ui, back, *, selector=False):
    """Identify either the pinned globe or its topmost selector. Never tap either."""
    root = "OverlayCamera/Overlay/UIMain/top/"
    panel = root + "SVFloatPanel(Clone)/"
    if (back.path != root + "adapt/top_chapter/back_button" or back.raycast_top is not None
            or not back.active_in_hierarchy or not back.active_and_enabled or not back.interactable
            or type(back.raw.get("instance_id")) is not int or not back.raw["instance_id"]
            or not back.point or not back.bounds or not back.bounds.contains(back.point)
            or not 0 <= back.point.x < reader.fingerprint.width
            or not 0 <= back.point.y < reader.fingerprint.height
            or any(v.active_in_hierarchy and v.path.startswith("OverlayCamera/Overlay/")
                   and v.path != "OverlayCamera/Overlay/UIOverlay/FpsPanel"
                   and not v.path.startswith((root + "adapt/", panel))
                   and v.path not in (root[:-1], panel[:-1])
                   for group in (state.buttons, ui.texts, ui.images, ui.toggles) for v in group)
            or not reader.operation_siren_globe_visible()):
        return None
    pins = reader._active_globe_pins(ui)
    if (len(pins) != 1 or pins[0].path != panel + "point" or not pins[0].active_and_enabled
            or pins[0].truncated or not pins[0].bounds or not pins[0].sprite):
        return None
    zone = reader.operation_siren_globe_state(selector=True) if selector else reader.operation_siren_globe_state()
    key = (back.raw["instance_id"], back.point.x, back.point.y, pins[0].sprite,
           zone.zone_name, zone.zone_type, zone.danger_level)
    if not selector:
        return key
    mask = reader._unique(state, "os/globe/zone-type-mask")
    owner = mask.raw.get("instance_id")
    if (mask.path != panel + "select_mask/bg" or type(owner) is not int or not owner
            or owner == back.raw["instance_id"] or not mask.point or not mask.bounds.contains(mask.point)
            or not 0 <= mask.point.x < reader.fingerprint.width
            or not 0 <= mask.point.y < reader.fingerprint.height
            or reader._blocking_rules(state, "os/globe/zone-type-mask")):
        return None
    options = reader.operation_siren_globe_zone_types()
    labels = sorted((v.text, v.bounds.left, v.bounds.top, v.bounds.right, v.bounds.bottom)
                    for v in ui.texts if v.active_in_hierarchy and v.bounds
                    and v.path.startswith(panel + "select_mask/marking/toggles/") and v.path.endswith("/Text"))
    if len(labels) != len(options):
        return None
    return (*key, owner, labels)


def _assist_list(reader, state):
    """Recognize the actual META Home option, never a list retained under preparation."""
    if (not reader.meta_page_visible() or reader._blocking_rules(state, "meta/home")
            or any(b.active_in_hierarchy and "/PreCombatUI(Clone)/" in b.path for b in state.buttons)
            or reader.daily_combat_visible() or reader.daily_battle_result_visible()):
        return None
    home = reader._unique(state, "meta/home")
    if (not home.active_in_hierarchy or not home.active_and_enabled or not home.interactable
            or home.raycast_top is not None or not home.point or not home.bounds or not home.bounds.contains(home.point)
            or not 0 <= home.point.x < reader.fingerprint.width or not 0 <= home.point.y < reader.fingerprint.height
            or type(home.raw.get("instance_id")) is not int or not home.raw["instance_id"]):
        return None
    status = reader.meta_assist_state()
    return dict(remaining=status.remaining_attempts, capacity=status.attempt_capacity,
                index=status.selected_candidate_index, level=status.selected_level, owner=home.raw["instance_id"])


def _probe(session, runtime, pid, fingerprint):
    """Capture one *new* immutable frame. No fallback to the live oracle on lease loss."""
    handle = session.runtime_handle
    handle.validate_input_process()
    frame = session._frame_clock.acquire(include_ui=True)
    reader = session.adapter._require_frame_observation_oracle()
    state = reader.read_state()
    ui = reader.read_ui_state()
    identity = (frame.pid == handle.pid == pid and frame.fingerprint_sha256 == fingerprint
                and all(part.get("pid") == pid and part.get("package") == runtime.package
                        for part in (state.snapshot, state.buttons_snapshot, ui.snapshot))
                and handle.foreground_component() == runtime.component)
    complete = (frame.generation == state.generation == ui.generation and not ui.skipped_count
                and not ui.image_truncated and ui.snapshot.get("text_truncated") is False
                and ui.snapshot.get("toggle_truncated") is False
                and state.buttons_snapshot.get("truncated") is False
                and all(part.get("error_count") == 0 for part in (state.buttons_snapshot, ui.snapshot)))
    pages = markers(button.path for button in state.buttons if button.active_in_hierarchy)
    page = surface(pages)
    sample = dict(generation=frame.generation, scene=frame.scene_handle, page=page, pages=pages,
                  identity=identity, complete=complete)
    if (identity and complete and page == "opsi"
            and any("/WorldInventoryUI(Clone)/" in b.path and b.active_in_hierarchy for b in state.buttons)):
        # A mounted inventory covers the globe. Its back Button uses the
        # OpSi activation contract, not the globe raycast or a generic click.
        from ..oracle.opsi_storage import inventory_page_key
        from .frame import _canonical_sha256

        key = inventory_page_key(reader, state, ui)
        sample.update(target="os/storage/back", actionable=key is not None, blocked=key is None)
        if key is not None:
            sample["inventory"] = _canonical_sha256({"inventory": key})
    elif identity and complete and page == "dock":
        from ..oracle.en_dock import full_dock, opening_dock
        from .frame import _canonical_sha256

        grid = full_dock(reader, state, ui)
        if grid:
            sample.update(target="dock/back", actionable=True, blocked=False, dock=dict(
                owner=_canonical_sha256({"mount": grid[:4]}), grid=_canonical_sha256({"grid": grid})))
        elif owner := opening_dock(reader, state, ui):
            sample.update(target="dock/back", actionable=False, blocked=True, dock=dict(
                owner=_canonical_sha256({"mount": owner}), opening=True))
    elif (identity and complete and page == "exercise" and any(
            "/RivalInfoUI(Clone)/" in b.path and b.active_in_hierarchy for b in state.buttons)):
        from ..oracle.exercise_rival import panel

        rival = panel(reader, state, ui)
        sample.update(target="exercise/opponent/back", actionable=True, blocked=False,
                      rival=dict(remaining=rival.remaining, key=rival.key))
    elif (identity and complete and page == "meta" and any(
            "/CurrentWorldBossChallengeUI(Clone)/" in b.path and b.active_in_hierarchy for b in state.buttons)):
        assist = _assist_list(reader, state)
        sample.update(target="meta/home", actionable=assist is not None, blocked=assist is None)
        if assist is not None:
            sample["assist"] = assist
    elif identity and complete and page == "campaign" and runtime.package == "com.YoStarEN.AzurLane":
        from .en_restart import inherited_main_chapter
        from .frame import _canonical_sha256
        from .semantic.main_rollback import chapter_owner

        panel = inherited_main_chapter((reader, state, ui))
        owner = chapter_owner(state)
        # The switch shows the destination; "hard" means Normal is open.
        if panel and panel[2] == "hard" and owner:
            back = reader._unique(state, "campaign-menu/page/back")
            back_id = back.raw.get("instance_id")
            if type(back_id) is int and back_id:
                stages = sorted(item.stage_code for item in reader.campaign_page_state().stages
                                if item.button.actionable)
                sample.update(target="campaign-menu/page/back", actionable=True, blocked=False,
                              chapter=dict(owner=owner, stages=stages,
                                           key=_canonical_sha256({"panel": panel, "back": back_id})))
    elif identity and complete and page in LANDMARKS:
        predicate, target = LANDMARKS[page]
        matches = reader._matches(state, target)
        if page == "opsi" and len(matches) == 1 and matches[0].raycast_top is None:
            from .frame import _canonical_sha256

            selector = any(b.active_in_hierarchy and b.path.endswith("SVFloatPanel(Clone)/select_mask/bg")
                           for b in state.buttons)
            if selector:
                target = "os/globe/zone-type-mask"
            key = _globe_key(reader, state, ui, matches[0], selector=selector)
            sample.update(target=target, actionable=key is not None, blocked=key is None)
            if key is not None:
                kind = "zone_selector" if selector else "globe"
                sample[kind] = _canonical_sha256({kind: key})
        else:
            sample.update(target=target, actionable=bool(
                len(matches) == 1 and matches[0].actionable and getattr(reader, predicate)()
                and reader.enabled(target)), blocked=bool(reader._blocking_rules(state, target)))
        if page == "home" and runtime.package == "com.YoStarEN.AzurLane":
            from .en_restart import home_ready
            sample["actionable"] = sample["actionable"] and home_ready(reader, state)
    # Re-validate the lease after all predicates, including any native transport delays.
    handle.validate_input_process()
    session._frame_clock.borrow(frame.frame_id, require_fresh=True)
    sample["dispatches"] = session.adapter.oracle.input_dispatch_count
    return sample


@contextmanager
def managed_recovery(app, session, runtime, record, directory, logger, page_error, *, script_error=None):
    """Bind to exactly one native ALAS command; parallel workers never share counters."""
    recovery = _Recovery(app, session, runtime, record, directory, logger, page_error, script_error)
    token = _active.set(recovery)
    try:
        yield
    finally:
        _active.reset(token)


def active_recovery(session):
    recovery = _active.get()
    return recovery if recovery is not None and recovery.session is session else None


class _Recovery:
    def __init__(self, app, session, runtime, record, directory, logger, page_error, script_error=None):
        self.app = app
        self.session = session
        self.runtime = runtime
        self.record = record
        self.directory = directory
        self.logger = logger
        self.page_error = page_error
        self.script_error = script_error
        self.oracle = session.adapter.oracle
        self.start_dispatches = self.oracle.input_dispatch_count
        self.pid = session.runtime_handle.pid
        self.fingerprint = session.runtime_handle.fingerprint_sha256
        self.frames = deque(maxlen=3 if getattr(app.config, "Error_SaveError", False) is True else 0)
        self.last_generation = 0
        self.tower_result = None

    def remember(self, frame):
        # References to immutable ALAS frames only. Encoding is deferred until
        # an incident and never forces a read on the successful path.
        self.frames.append(frame)
        self.last_generation = frame.generation
        if (getattr(self.runtime, 'package', None) == 'com.bilibili.azurlane'
                and self.record.get('actions') and 'ui' in frame.projections
                and any(b.get('active_in_hierarchy') and b.get('name') == 'SVGlobalBuff(Clone)'
                        for b in frame.projections['buttons']['buttons'])):
            self._observe_tower_result(frame)
        else:
            self.tower_result = None

    def _observe_tower_result(self, frame):
        """Acknowledge only ALAS's completed tower, never a generic reward or a prior task."""
        from ..oracle.opsi_logging import logging_tower_result
        from .semantic.contracts import AlasSemanticActionDeferred

        prior, self.tower_result = self.tower_result, None
        if (not self._owned() or frame.pid != self.pid or frame.fingerprint_sha256 != self.fingerprint
                or getattr(self.oracle, '_uncertain_dispatch_number', 0) > self.start_dispatches
                or pending_effects(self.directory)):
            return
        actions = self.record['actions']
        for action in reversed(actions):
            tag = action.get('semantic_id')
            if tag == 'os/map/energy-submit/confirm':
                break
            if not (tag == 'story/skip' or isinstance(tag, str) and tag.startswith('story/option/')):
                return
        else:
            return
        if type(action.get('generation')) is not int or not 0 < action['generation'] < frame.generation:
            return
        handle = self.session.runtime_handle
        handle.validate_input_process()
        reader = self.session.adapter._require_frame_observation_oracle()
        state = reader.read_state()
        key = logging_tower_result(reader, state, reader.read_ui_state())
        if (not key or key[0] != self.pid or state.generation != frame.generation
                or handle.foreground_component() != self.runtime.component):
            return
        identity = key, action['generation'], self.oracle.input_dispatch_count
        if not prior or prior[0] != identity or frame.generation <= prior[1]:
            self.tower_result = (identity, frame.generation)
            return
        self.record['logging_tower_result'] = dict(
            energy_generation=action['generation'], generations=[prior[1], frame.generation],
            before=int(key[-2]), after=int(key[-1]), dispatches=identity[-1] - self.start_dispatches)
        raise AlasSemanticActionDeferred('记录仪适应性提升已核实，结果页无法安全关闭，未重复提交能源')

    def _owned(self):
        return (self.session.adapter.oracle is self.oracle and self.app.config.Error_HandleError is True
                and self.app.config.task.command == self.record["selected_task"]
                and not self.app.stop_event.is_set())

    def capture(self, command, exc):
        """Preserve the original failure before any probe, without any device reads."""
        if command != self.record["command"] or "fault_frame" in self.record:
            return
        try:
            clock = self.session._frame_clock
            frame = getattr(clock, "_current", None)
            evidence = dict(leased=frame is not None, units=_units(self.record),
                            dispatches=self.oracle.input_dispatch_count - self.start_dispatches,
                            uncertain=bool(getattr(exc, "input_outcome_uncertain", False)
                                           or getattr(self.oracle, "_uncertain_dispatch_number", 0)
                                           > self.start_dispatches))
            if frame is not None:
                buttons = frame.projections["buttons"]
                evidence.update(generation=frame.generation, scene=frame.scene_handle,
                                pages=markers(b["path"] for b in buttons["buttons"] if b["active_in_hierarchy"]),
                                age_ms=int(frame.age_ms), button_count=buttons.get("button_count"),
                                truncated=buttons.get("truncated"),
                                same_identity=frame.pid == self.pid and frame.fingerprint_sha256 == self.fingerprint)
            if (evidence.get("pages") == ["dock"] and command.startswith("opsi_")
                    and self.runtime.package == "com.YoStarEN.AzurLane"):
                from .frame import _canonical_sha256

                # Use only the already published frame at the point of failure.
                prefix = "OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/"
                ids = [[b.get("instance_id") for b in buttons["buttons"] if b.get("active_in_hierarchy")
                        and b.get("path") == prefix+suffix] for suffix in ("back", "index_button")]
                if (all(len(v) == 1 and type(v[0]) is int and v[0] for v in ids) and ids[0] != ids[1]):
                    evidence["dock_owner"] = _canonical_sha256({
                        "mount": (frame.pid, frame.scene_handle, ids[0][0], ids[1][0])})
            self.record["fault_frame"] = evidence
            from ..oracle.errors import SemanticCommissionStatusDeferred
            if command == "commission" and isinstance(exc, SemanticCommissionStatusDeferred):
                from .task_lifecycle import _input_failure_observation_value

                self.record["commission_gap"] = dict(
                    generations=list(exc.generations), tab=exc.receipt.generation,
                    reward=_input_failure_observation_value(exc.reward))
            if self.frames and type(exc).__name__ != "TaskEnd":
                from .frame import _canonical_sha256
                from .task_lifecycle import _input_failure_observation_value

                history = []
                for retained in self.frames:
                    if retained.pid != self.pid or retained.fingerprint_sha256 != self.fingerprint:
                        continue
                    # Keep only the exact atomic state + button publications.
                    # No text, mail, toggle, Image or account configuration export.
                    state = _input_failure_observation_value({
                        key: retained.projections[key] for key in ("snapshot", "buttons")})
                    state_pages = markers(b["path"] for b in state["buttons"]["buttons"] if b["active_in_hierarchy"])
                    if "login" in state_pages:
                        continue
                    history.append(dict(generation=retained.generation, scene=retained.scene_handle,
                                        pages=state_pages, state=state, sha256=_canonical_sha256(state)))
                if history:
                    self.record["recovery_frames"] = history
        except Exception as error:
            self.record["fault_frame_error"] = type(error).__name__

    def commission_gap_allowed(self, command, error):
        from ..recovery_policy import verified_commission_gap
        from ..task_isolation import enabled

        self.capture(command, error)
        clock = self.session._frame_clock
        frame = getattr(clock, "_current", None)
        if (command != "commission" or not frame or not self._owned()
                or not enabled(self.app.config.data) or pending_effects(self.directory)
                or not verified_commission_gap(self.record)):
            return False
        self.session.runtime_handle.validate_input_process()
        clock.borrow(frame.frame_id, require_fresh=True)
        return (self.session.runtime_handle.foreground_component() == self.runtime.component
                and self.oracle.input_dispatch_count - self.start_dispatches ==
                self.record["fault_frame"]["dispatches"])

    def retry_read(self, error, attempt, started):
        """Retry only acquisition, never a partially executed command, on a short backoff."""
        if (type(error) not in (*_CONNECTION, SemanticFrameTransition)
                or attempt >= 4 or time.monotonic() - started >= 6 or not self._owned()
                or getattr(error, "input_outcome_uncertain", False)
                or getattr(self.oracle, "_uncertain_dispatch_number", 0) > self.start_dispatches):
            return False
        if self.app.stop_event.wait(0.25 * 2**attempt):
            return False
        retries = self.record.setdefault("observation_retries", {})
        cause = type(error).__name__
        retries[cause] = retries.get(cause, 0) + 1
        if retries[cause] == 1:
            self.logger.warning(f"观测暂时中断（{cause}），仅重新读取语义帧，不重放输入")
        return True

    def defer(self, command, exc):
        """Preserve the original exception on every refusal, even diagnostics failures."""
        if command != self.record["command"] or not isinstance(exc, Exception):
            return False
        try:
            classified = type(exc) in (*_RECOVERABLE, self.page_error)
            # A settled battle can precede a read failure in the same task.
            # Only a full, independently checked receipt chain can settle it.
            if classified:
                origin = (_fault_origin(exc, self.script_error, known_read=True)
                          if type(exc).__name__ in LOCAL_READS and _units(self.record) else None)
            else:
                origin = _fault_origin(exc, self.script_error)
            if type(exc).__name__ == "OSExploreError" and not command.startswith("opsi_"):
                return False
            if not (origin or classified or isinstance(exc, SemanticOracleError)):
                return False
            self.capture(command, exc)
            boundary = None
            if origin is not None:
                from ..task_isolation import enabled
                if self._owned() and enabled(self.app.config.data):
                    boundary = task_boundary(self.record, origin)
                    if classified and not (boundary and any(k in boundary for k in (
                            "assist", "exercise", "main_cancel"))):
                        boundary = None
                if boundary is None and not classified and not isinstance(exc, SemanticOracleError):
                    return False
            clock = self.session._frame_clock
            frame = getattr(clock, "_current", None)
            baseline = max(getattr(frame, "generation", 0), getattr(clock, "_invalidated_generation", 0) or 0,
                           self.last_generation, getattr(self.oracle, "_last_generation", 0) or 0,
                           getattr(exc, "generation", 0) or 0)
            case = dict(schema=SCHEMA, task=self.record["selected_task"], command=command,
                        cause=type(exc).__name__, classified=classified, units=_units(self.record),
                        dispatches=self.oracle.input_dispatch_count, generation=baseline,
                        handle_errors=self._owned(), stopping=self.app.stop_event.is_set(),
                        uncertain=bool(getattr(exc, "input_outcome_uncertain", False)
                                       or getattr(self.oracle, "_uncertain_dispatch_number", 0) > self.start_dispatches),
                        pending=pending_effects(self.directory), samples=[], probe_failed=False)
            if boundary is not None:
                case.update(boundary=boundary, classified=True)
            self.record["recovery"] = case
            if not admission(case):
                self._wait(case)
            case["decision"] = evaluate(case)
            if case["decision"] in ("defer-local", "defer-transient"):
                label = "任务内部异常" if boundary else "观测失败"
                self.logger.warning(f"任务 {case['task']} {label}（{case['cause']}），"
                                    "连续两帧已核实，按 ALAS 失败间隔延后，未重放操作")
                return True
            reason = {
                "stopping": "已请求停止",
                "disabled": "未开启错误处理或任务归属已变化",
                "effect-unverified": "资源操作、输入结果或待处理事务未核实",
                "unclassified": "异常缺少可隔离的任务证据",
                "probe-failed": "无法连续读取完整页面",
                "unsafe-surface": "页面、控件或遮挡状态未核实",
                "unsafe-frame": "设备身份、输入序号或页面数据异常",
                "generation-regressed": "游戏帧号倒退",
                "waiting": "未取得连续两个稳定的新帧",
            }.get(case["decision"], "不满足安全恢复条件")
            self.logger.warning(f"任务 {case['task']} {reason}（{case['decision']}），"
                                "未自动停用单个任务，保留原异常")
        except Exception as error:
            self.record["recovery_error"] = type(error).__name__
            if "recovery" in self.record:
                self.record["recovery"].update(probe_failed=True, decision="probe-failed")
        return False

    def _wait(self, case):
        deadline = time.monotonic() + 6
        gaps = 0
        for attempt in range(MAX_SAMPLES):
            if time.monotonic() >= deadline or self.app.stop_event.wait(0.25 if attempt else 0):
                break
            try:
                sample = _probe(self.session, self.runtime, self.pid, self.fingerprint)
            except (*_CONNECTION, SemanticFrameTransition):
                gaps += 1
                continue
            except Exception as error:
                case.update(probe_failed=True, probe_error=type(error).__name__)
                break
            case["samples"].append(dict(sample, gaps=gaps))
            if evaluate(case) != "waiting":
                break
        case["stopping"] = self.app.stop_event.is_set()
        case["pending"] = pending_effects(self.directory)
        if "boundary" in case:
            from ..task_isolation import enabled
            if (not enabled(self.app.config.data)
                    or task_boundary(self.record, case["boundary"]["origin"]) != case["boundary"]):
                case["probe_failed"] = True
        if (time.monotonic() >= deadline or not self._owned() or _units(self.record) != case["units"]
                or self.oracle.input_dispatch_count != case["dispatches"]):
            case["probe_failed"] = True
