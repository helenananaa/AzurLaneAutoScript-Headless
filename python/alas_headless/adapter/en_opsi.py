"""EN admission policy for ALAS' existing Operation Siren commands."""
from __future__ import annotations

from contextlib import contextmanager
import json

from .en_restart import require


COMMANDS = {
    "OpsiDaily": "opsi_daily", "OpsiExplore": "opsi_explore",
    "OpsiAshBeacon": "opsi_ash_beacon", "OpsiAshAssist": "opsi_ash_assist",
    "OpsiMeowfficerFarming": "opsi_meowfficer_farming",
    "OpsiHazard1Leveling": "opsi_hazard1_leveling",
    "OpsiShop": "opsi_shop", "OpsiVoucher": "opsi_voucher", "OpsiArchive": "opsi_archive",
}
PURCHASES = {"OpsiShop", "OpsiVoucher", "OpsiArchive"}


def validate_panel(name, panel):
    if name in ("OpsiDaily", "OpsiExplore", "OpsiMeowfficerFarming", "OpsiHazard1Leveling", "OpsiArchive"):
        fleet = panel["OpsiFleet"]
        require(fleet["Fleet"] == 1 and fleet["Submarine"] is False, "OpSi fleet must be 1 without submarines")
    if name == "OpsiDaily":
        require(panel[name]["UseTuningSample"] is False, "daily tuning samples disabled")
    if name == "OpsiExplore":
        require(panel[name]["ForceRun"] is False, "forced exploration disabled")
    if name == "OpsiAshBeacon":
        beacon = panel[name]
        require(beacon["AttackMode"] == "current" and all(beacon[k] is False for k in (
            "OneHitMode", "DossierAutoAttackMode", "RequestAssist", "EnsureFullyCollected")),
            "current beacon only, no assist requests or automatic dossier attacks")
    if name == "OpsiShop":
        items = [v.strip() for v in panel[name]["CustomFilter"].split(">")]
        require(panel[name]["PresetFilter"] == "custom" and len(items) == len(set(items))
                and set(items) <= {"DevelopmentMaterialT1", "DevelopmentMaterialT2", "DevelopmentMaterialT3"},
                "only development materials may be exchanged")
    if name == "OpsiVoucher":
        require(panel[name]["Filter"] == "HECombatPlan", "only HECombatPlan may be exchanged")


def validate_shared(source):
    settings = source["OpsiGeneral"]["OpsiGeneral"]
    require(settings["BuyActionPointLimit"] == 0 and settings["UseLogger"] is False
            and settings["DoRandomMapEvent"] is False, "OpSi refills, loggers and random events disabled")
    validate_panel("OpsiAshBeacon", source["OpsiAshBeacon"])


def validate_limits(tasks, limits):
    active = set(tasks).intersection(COMMANDS)
    if not active:
        if limits is not None:
            raise ValueError("unexpected EN OpSi limits")
        return
    if limits is None or limits.min_farming_ap < 90 or limits.hazard_battle_starts > 2:
        raise ValueError("managed EN OpSi limits required")
    if set(limits.daily_purchases) != {COMMANDS[t] for t in active & PURCHASES}:
        raise ValueError("EN exchange grants must match enabled OpSi tasks")


@contextmanager
def voucher_without_loggers(operation_siren):
    """The native voucher task unconditionally calls logger_use after checkout."""
    from .task_lifecycle import current_semantic_task

    def preserve_inventory(task):
        require(current_semantic_task() == "opsi_voucher"
                and task.config.cross_get(keys="OpsiGeneral.OpsiGeneral.UseLogger") is False,
                "unexpected EN logger activation")

    require("logger_use" not in vars(operation_siren) and callable(operation_siren.logger_use),
            "review changed OperationSiren logger ownership")
    operation_siren.logger_use = preserve_inventory
    try:
        yield
    finally:
        del operation_siren.logger_use


@contextmanager
def exchange_grant(session, directory, command, attempt):
    """Lend one isolated grant to a checked exchange, never to the task as a whole."""
    from .capabilities import compatibility_profile
    from .ledger import ActionLedger, compatibility_policy_sha256
    adapter = session.open()
    previous = adapter._action_ledger
    require(previous.profile.profile_id == "legacy-session" and not previous.remaining("shop.purchase"),
            "unexpected global purchase budget")
    grants = {"shop.purchase": 1}
    key, policy = previous.profile.profile_id, previous.recovery_policy
    ledger = ActionLedger(profile=compatibility_profile(key, grants, policy),
                          grants=grants, inventory=previous.inventory, recovery_policy=policy,
                          policy_sha256=compatibility_policy_sha256(key, grants, policy))
    ledger.require_preflight()
    # The pilot and the daily service share this per-instance interlock.
    # Only a fully verified stock and balance change permits another grant.
    directory.mkdir(exist_ok=True, parents=True)
    pending = directory / (command + ".pending.json")
    with pending.open("x", encoding="utf-8") as f:
        json.dump(attempt, f)
    adapter._action_ledger = ledger
    try:
        yield
        require(ledger.remaining("shop.purchase") == 0, "exchange did not consume its grant")
        pending.unlink()
    finally:
        adapter._action_ledger = previous
        ledger.close()
