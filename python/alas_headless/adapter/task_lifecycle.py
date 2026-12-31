"""Task-local compatibility outcomes at the original ALAS run boundary."""

from contextlib import contextmanager
from contextvars import ContextVar
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
import traceback

from .errors import UnknownObservationError, UnsupportedPixelRead
from .semantic.contracts import (AlasSemanticActionDeferred, AlasSemanticUnmapped,
                                CommissionOilFull,
                                AlasSemanticDormFeedResultUnproven,
                                AlasSemanticCommissionRewardUnproven,
                                AlasSemanticCommissionStartUnproven,
                                AlasSemanticGuildDispatchUnproven)
from ..oracle.errors import (SemanticCommissionRowIncomplete, SemanticSnapshotStale, SemanticRaidUnavailable,
                             SemanticInputBlocked, SemanticTargetNotActionable,
                             SemanticNavigationPending,
                             SemanticGlobeSelectionMissed, SemanticGlobeDragPathUnavailable,
                             SemanticStrongholdEntryLocked, SemanticHardStageUnavailable,
                             SemanticGuildFormationUnavailable)


_current_task = ContextVar('alas_semantic_task', default=None)


def current_semantic_task():
    """Identify the native caller for task-local observation classification."""
    return _current_task.get()


class TaskCapabilityUnavailable(RuntimeError):
    """A typed port or exhausted action grant deferred only this task."""

    def __init__(self, task, cause):
        self.task = task
        self.cause = cause
        reason = ('semantic action deferred' if isinstance(cause, AlasSemanticActionDeferred)
                  else 'semantic navigation pending' if isinstance(cause, SemanticNavigationPending)
                  else 'semantic resource result unproven' if isinstance(cause, (
                      AlasSemanticDormFeedResultUnproven, AlasSemanticGuildDispatchUnproven,
                      AlasSemanticCommissionRewardUnproven))
                  else 'semantic input deferred' if isinstance(cause, (SemanticInputBlocked, SemanticTargetNotActionable))
                  else 'semantic observation not ready' if isinstance(cause, (SemanticCommissionRowIncomplete, SemanticSnapshotStale))
                  else 'game prerequisite pending' if isinstance(cause, (
                      SemanticStrongholdEntryLocked, SemanticHardStageUnavailable))
                  else 'semantic capability unavailable')
        super().__init__(f"{reason} for {task}: {cause}")


def _input_failure_observation_value(value):
    """Encode existing immutable evidence, without reading a runtime."""
    if is_dataclass(value):
        return {field.name: _input_failure_observation_value(getattr(value, field.name))
                for field in fields(value)}
    if isinstance(value, Mapping):
        return {key: _input_failure_observation_value(child) for key, child in value.items()}
    if isinstance(value, (tuple, list)):
        return [_input_failure_observation_value(child) for child in value]
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    raise TypeError('unsupported input-failure evidence type: ' + type(value).__name__)


@contextmanager
def semantic_task_scope(session, task):
    """Clean borrowed task state; ALAS still schedules, retries and recovers."""
    if session is None:
        yield
        return
    outcome = "returned"
    failure = None
    task_token = _current_task.set(task)
    try:
        yield
    except SemanticSnapshotStale as exc:
        if exc.input_outcome_uncertain:
            outcome, failure = 'raised', exc
            raise
        # No frame or input is accepted from this stale read. Preserve the
        # refusal, release this task's borrowed state and let ALAS choose its
        # existing failure interval. Other tasks still prove fresh frames.
        outcome, failure = 'observation-not-ready', exc
        raise TaskCapabilityUnavailable(task, exc) from exc
    except AlasSemanticDormFeedResultUnproven as exc:
        if task.lower() != 'dorm':
            outcome, failure = 'raised', exc
            raise
        # This accepted batch stopped with a complete fresh owning panel; it
        # never permits another food input or reports success. Original ALAS
        # chooses the failure interval and next task. Uncertain dispatch or
        # invalid observation never produces this narrow result classification.
        outcome, failure = 'result-unproven', exc
        raise TaskCapabilityUnavailable(task, exc) from exc
    except (AlasSemanticCommissionStartUnproven, AlasSemanticCommissionRewardUnproven) as exc:
        if task.lower() != 'commission':
            outcome, failure = 'raised', exc
            raise
        # Only a verified pending detail or a fresh list after a claim can
        # produce this result. Keep the spent grant and ALAS' failure interval.
        outcome, failure = 'result-unproven', exc
        raise TaskCapabilityUnavailable(task, exc) from exc
    except SemanticRaidUnavailable as exc:
        if task.lower() not in ('raid', 'raid_daily', 'raiddaily'):
            outcome, failure = 'raised', exc
            raise
        outcome, failure = 'capability-unavailable', exc
        raise TaskCapabilityUnavailable(task, exc) from exc
    except AlasSemanticGuildDispatchUnproven as exc:
        if task.lower() != 'guild':
            outcome, failure = 'raised', exc
            raise
        outcome, failure = 'result-unproven', exc
        raise TaskCapabilityUnavailable(task, exc) from exc
    except SemanticGuildFormationUnavailable as exc:
        if task.lower() != 'guild':
            outcome = 'raised'
            failure = exc
            raise
        outcome = 'capability-unavailable'
        failure = exc
        raise TaskCapabilityUnavailable(task, exc) from exc
    except SemanticCommissionRowIncomplete as exc:
        # The complete row read remains closed. Original ALAS applies its
        # configured failure interval while unrelated tasks keep running.
        if task.lower() != 'commission':
            outcome = 'raised'
            failure = exc
            raise
        outcome = 'observation-not-ready'
        failure = exc
        raise TaskCapabilityUnavailable(task, exc) from exc
    except (SemanticStrongholdEntryLocked, SemanticHardStageUnavailable) as exc:
        if isinstance(exc, SemanticHardStageUnavailable) and task != "hard":
            outcome, failure = "raised", exc
            raise
        # The exact native lock was observed before entrance. Keep this game
        # prerequisite local; ALAS applies its existing failure interval.
        outcome = 'prerequisite-pending'
        failure = exc
        raise TaskCapabilityUnavailable(task, exc) from exc
    except AlasSemanticActionDeferred as exc:
        outcome = "action-deferred"
        failure = exc
        raise TaskCapabilityUnavailable(task, exc) from exc
    except SemanticNavigationPending as exc:
        from ..oracle.errors import SemanticCommissionStatusDeferred
        if isinstance(exc, SemanticCommissionStatusDeferred):
            from .managed_recovery import active_recovery
            recovery = active_recovery(session)
            if recovery is None or not recovery.commission_gap_allowed(task, exc):
                outcome, failure = "raised", exc
                raise
        # The navigation owner proves a fresh healthy source/destination before
        # raising this result. No task success or replay of its accepted input
        # is implied; ALAS keeps the configured failure interval and next task.
        outcome, failure = 'navigation-pending', exc
        raise TaskCapabilityUnavailable(task, exc) from exc
    except (SemanticInputBlocked, SemanticTargetNotActionable) as exc:
        # These classified refusals are raised before the requested input.
        # After the caller's native retries, ALAS' existing failure interval
        # owns re-entry. Other tasks still prove their own fresh inputs;
        # uncertain accepted results and identity errors retain their failure.
        outcome = 'input-unavailable'
        failure = exc
        raise TaskCapabilityUnavailable(task, exc) from exc
    except (AlasSemanticUnmapped, UnknownObservationError, UnsupportedPixelRead,
            SemanticGlobeSelectionMissed, SemanticGlobeDragPathUnavailable) as exc:
        # A globe miss reaches this boundary only after ALAS' own bounded
        # focus retries. Each miss already proves fresh complete unselected
        # state; keep its port failure local to the task's failure interval.
        # Exhausted globe drag sampling likewise proves no candidate input
        # was dispatched. Defer that task without stopping unrelated tasks.
        outcome = "capability-unavailable"
        failure = exc
        raise TaskCapabilityUnavailable(task, exc) from exc
    except BaseException as exc:
        from .managed_recovery import active_recovery
        recovery = active_recovery(session)
        if recovery is not None and recovery.defer(task, exc):
            outcome, failure = "recovery-deferred", exc
            raise TaskCapabilityUnavailable(task, exc) from exc
        outcome = "raised"
        failure = exc
        raise
    finally:
        _current_task.reset(task_token)
        if failure is not None:
            from .managed_recovery import active_recovery
            recovery = active_recovery(session)
            if recovery is not None:
                recovery.capture(task, failure)
        session.discard_task_state()
        session.last_task_outcome = {"task": task, "outcome": outcome}
        session.last_task_error = (
            None if failure is None else
            {"type": type(failure).__name__, "message": str(failure)}
        )
        if isinstance(failure, CommissionOilFull):
            session.last_task_error.update(
                commission_remaining=failure.remaining, commission_award_seen=failure.award_seen)
        if isinstance(failure, AlasSemanticDormFeedResultUnproven):
            session.last_task_error.update(
                feed_generation=failure.receipt.generation,
                observed_generation=failure.observed_generation,
                feed_requested=failure.requested_count, feed_verified=failure.verified_count,
                inventory_debit=failure.observed_consumed, observed_food=failure.observed_food)
        if isinstance(failure, AlasSemanticCommissionRewardUnproven):
            session.last_task_error.update(
                claim_generation=failure.receipt.generation,
                navigation_generation=failure.navigation_generation,
                generation=failure.generation)
        if isinstance(failure, SemanticSnapshotStale):
            session.last_task_error.update(
                age_ms=failure.age_ms,
                max_age_ms=failure.max_age_ms,
                input_outcome_uncertain=failure.input_outcome_uncertain,
                read_stack=[{'file': frame.filename, 'line': frame.lineno,
                             'function': frame.name}
                            for frame in traceback.extract_tb(failure.__traceback__)],
            )
        if isinstance(failure, (SemanticInputBlocked, SemanticTargetNotActionable)):
            session.last_task_error.update(semantic_id=failure.semantic_id,
                                           generation=failure.generation)
            if isinstance(failure, SemanticInputBlocked):
                session.last_task_error['blockers'] = list(failure.blockers)
                observed = getattr(failure, 'observed_state', None)
                if observed is not None:
                    try:
                        session.last_task_error['input_admission_observation'] = {
                            'scope': 'exact existing state used for this input refusal; no additional read',
                            'state': _input_failure_observation_value(observed)}
                    except Exception as recording_error:
                        # Diagnostics must not replace the original classified
                        # refusal or trigger an input/retry to reconstruct it.
                        session.last_task_error['input_admission_recording_error'] = {
                            'type': type(recording_error).__name__,
                            'message': str(recording_error)}
        if (isinstance(failure, SemanticNavigationPending)
                and isinstance(failure.receipt, dict)):
            # Preserve the already collected source/destination/gesture facts;
            # later diagnostic reads cannot reconstruct a missed input frame.
            session.last_task_error.update(semantic_id=failure.semantic_id,
                generation=failure.generation, navigation_receipt=dict(failure.receipt))
        if session.trace is not None:
            session.trace.emit("semantic.task.end", fields=session.last_task_outcome)
