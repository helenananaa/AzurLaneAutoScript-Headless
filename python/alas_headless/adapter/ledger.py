"""Single-use action grant ledger for semantic mutation dispatch."""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from contextlib import contextmanager
from types import MappingProxyType
from typing import Callable, Generic, Mapping, TypeVar

from .capabilities import (
    CapabilityClosureReport,
    CapabilityInventory,
    TaskCapabilityProfile,
    capability_closure_report,
)
from .errors import ActionGrantExhausted, ActionLeaseError, CapabilityClosureError
from .policy import RecoveryPolicy


T = TypeVar("T")


def compatibility_policy_sha256(
    profile_id: str,
    grants: Mapping[str, int],
    recovery_policy: RecoveryPolicy = RecoveryPolicy.QUALIFICATION_STOP,
) -> str:
    """Bind a legacy compatibility ledger without inventing a RunPolicy."""

    document = {
        "schema": "alas-headless.legacy-policy-grants/v1",
        "profile_id": profile_id,
        "grants": dict(grants),
        "recovery_policy": recovery_policy.value,
    }
    try:
        encoded = json.dumps(
            document,
            allow_nan=False,
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("legacy compatibility policy is malformed") from exc
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class ActionGrantDispatch(Generic[T]):
    capability: str
    policy_sha256: str
    remaining_after_dispatch: int | None
    value: T


class ActionNotDispatched(Exception):
    """Internal signal that a reserved grant provably produced no input."""

    def __init__(self, cause: Exception) -> None:
        if not isinstance(cause, Exception):
            raise TypeError("undispatched action cause must be an Exception")
        self.cause = cause
        super().__init__("semantic action was not dispatched")


class ActionLedger:
    """Reserve before dispatch; refund only an explicit zero-input outcome."""

    def __init__(
        self,
        *,
        profile: TaskCapabilityProfile,
        inventory: CapabilityInventory,
        grants: Mapping[str, int],
        recovery_policy: RecoveryPolicy,
        policy_sha256: str,
    ) -> None:
        if not isinstance(policy_sha256, str) or len(policy_sha256) != 64:
            raise ValueError("action ledger policy hash is malformed")
        try:
            int(policy_sha256, 16)
        except ValueError as exc:
            raise ValueError("action ledger policy hash is malformed") from exc
        self.profile = profile
        self.inventory = inventory
        self.recovery_policy = recovery_policy
        self.policy_sha256 = policy_sha256.lower()
        self._remaining = dict(grants)
        self._initial = MappingProxyType(dict(grants))
        self._lock = threading.Lock()
        self._closed = False
        self._native_usage = None
        self._native_thread = None
        self._report = capability_closure_report(
            profile,
            inventory,
            grants,
            recovery_policy,
        )

    @property
    def initial_grants(self) -> Mapping[str, int]:
        return self._initial

    def preflight(self) -> CapabilityClosureReport:
        return self._report

    def require_preflight(self) -> CapabilityClosureReport:
        if not self._report.ready:
            raise CapabilityClosureError()
        return self._report

    @contextmanager
    def native_task(self):
        """Account for typed inputs made synchronously by the selected ALAS task.

        Qualification ledgers keep their exact budgets. Native execution never
        changes those budgets or leaves an authorization behind on the session.
        """
        self.require_preflight()
        usage = {}
        with self._lock:
            if self._closed or self._native_usage is not None or self.profile.profile_id != "legacy-session":
                raise ActionLeaseError()
            self._native_usage = usage
            self._native_thread = threading.get_ident()
        try:
            yield usage
        finally:
            with self._lock:
                self._native_usage = self._native_thread = None

    @property
    def in_native_task(self) -> bool:
        return self._native_usage is not None and self._native_thread == threading.get_ident()

    def _native(self, capability):
        return self.in_native_task and capability in self.inventory.actions

    def remaining(self, capability: str) -> int | None:
        with self._lock:
            return None if self._native(capability) else self._remaining.get(capability, 0)

    def checkpoint(self, capability: str) -> int:
        """Decreases by one per unit, including when there is no initial limit."""
        with self._lock:
            if self._native(capability):
                return -self._native_usage.get(capability, 0)
            return self._remaining.get(capability, 0)

    def used(self, capability: str) -> int:
        with self._lock:
            if self._native(capability):
                return self._native_usage.get(capability, 0)
            return self._initial.get(capability, 0) - self._remaining.get(capability, 0)

    def allowed(self, capability: str) -> bool:
        with self._lock:
            if self._closed or not self._report.ready:
                return False
            if self._native_usage is not None:
                return self._native(capability)
            return capability in self.profile.required_grants and self._remaining.get(capability, 0) > 0

    def require_available(self, capability: str, *, units: int = 1) -> None:
        """Classify a no-input budget refusal without reserving a grant.

        Compatibility profiles omit explicitly zero grants from required
        actions. They are still a budget refusal, whereas a closed ledger,
        missing capability, or incomplete preflight remains a contract error.
        Dispatch keeps its atomic reservation and authority checks.
        """
        if type(units) is not int or units <= 0:
            raise ValueError('action grant units must be a positive integer')
        self.require_preflight()
        with self._lock:
            if self._closed:
                raise ActionLeaseError()
            if self._native_usage is not None:
                if not self._native(capability):
                    raise ActionLeaseError()
                return
            if (capability in self._initial
                    and capability in self.inventory.actions
                    and self._remaining.get(capability, 0) < units):
                raise ActionGrantExhausted()
            if capability not in self.profile.required_grants:
                raise ActionLeaseError()

    def dispatch(
        self,
        capability: str,
        operation: Callable[[], T],
        *,
        units: int = 1,
    ) -> ActionGrantDispatch[T]:
        if not callable(operation):
            raise TypeError("action ledger operation is not callable")
        if type(units) is not int or units <= 0:
            raise ValueError('action grant units must be a positive integer')
        self.require_preflight()
        with self._lock:
            if self._closed:
                raise ActionLeaseError()
            usage = self._native_usage
            if usage is not None:
                if not self._native(capability):
                    raise ActionLeaseError()
                usage[capability] = usage.get(capability, 0) + units
                remaining = None
            else:
                if capability not in self.profile.required_grants or self._remaining.get(capability, 0) < units:
                    raise ActionLeaseError()
                self._remaining[capability] -= units
                remaining = self._remaining[capability]
        try:
            value = operation()
        except ActionNotDispatched as marker:
            with self._lock:
                if usage is not None:
                    usage[capability] -= units
                else:
                    self._remaining[capability] += units
            refusal = marker.cause
        else:
            return ActionGrantDispatch(
                capability=capability,
                policy_sha256=self.policy_sha256,
                remaining_after_dispatch=remaining,
                value=value,
            )
        # Leave the marker's except block before propagating the real
        # refusal. Preserve its original cause (especially transport errors)
        # without inserting the bookkeeping marker into its context.
        raise refusal

    def close(self) -> None:
        with self._lock:
            self._closed = True
