"""Admission policy for the translated EN daily scheduler, not a task runner."""
from __future__ import annotations

import time
from contextlib import contextmanager

from .en_restart import require
from . import en_opsi


TASKS = frozenset(("Daily", "Exercise", "Dorm", "Meowfficer", "Reward", "Freebies",
                   "Commission", "Research", "Guild", "Hard", "Tactical")).union(en_opsi.COMMANDS)
LIMITS = {
    "Daily": {"DAILY_EXECUTE": 12},
    "Exercise": {"EXERCISE_EXECUTE": 5, "EXERCISE_REFRESH": 1},
    "Dorm": {"DORM_COLLECT": 6, "DORM_FEED": 10},
    "Reward": {"MISSION_CLAIM": 16},
    "Commission": {"COMMISSION_REWARD": 12, "COMMISSION_START": 4},
    "Research": {"RESEARCH_REWARD": 8, "RESEARCH_START": 6},
    "Guild": {"GUILD_CLAIM": 6, "GUILD_DISPATCH": 6},
    "Hard": {"CAMPAIGN_STAGE_ENTRY": 3, "CAMPAIGN_FLEET_MUTATION": 12, "CAMPAIGN_SORTIE": 3},
    "OpsiAshAssist": {"META_ASSIST": 3},
    "Tactical": {"TACTICAL_ASSIGN": 4, "TACTICAL_REWARD": 4},
}


def validate_daily_settings(name, panel):
    """Recheck after native config reloads as well as before launch."""
    require(name in TASKS and panel["Scheduler"]["Command"] == name,
            "unexpected daily command")
    if name in en_opsi.COMMANDS:
        en_opsi.validate_panel(name, panel)
    if name == "Dorm":
        require(panel["BuyFurniture"]["Enable"] is False, "furniture disabled")
    if name == "Meowfficer":
        cat = panel["Meowfficer"]
        require(cat["BuyAmount"] == 0 and cat["OverflowCoins"] == -1
                and cat["FortChoreMeowfficer"] is True
                and panel["MeowfficerTrain"]["Enable"] is False, "fort chores only")
    if name == "Freebies":
        require(not any(panel["Mail"].values()) and panel["SupplyPack"]["Collect"] is False
                and panel["DataKey"]["ForceCollect"] is False, "free pass and ordinary keys only")
    if name == "Daily":
        require(panel["Daily"]["UseDailySkip"] is True, "daily quick mode required")
    if name == "Tactical":
        students = panel["AddNewStudent"]
        require(students["Enable"] is True and students["Favorite"] is True
                and students["MinLevel"] == 50 and panel["ControlExpOverflow"]["Enable"] is True
                and panel["Tactical"]["RapidTrainingSlot"] == "do_not_use",
                "EN tactical requires favorite students at level 50+, inventory books only")
    if name == "Commission":
        require(panel["Commission"]["DoMajorCommission"] is False, "major commissions disabled")
    if name == "Research":
        research = panel["Research"]
        require(all(research[k] == "do_not_use" for k in ("UseCube", "UseCoin", "UsePart")),
                "resource-consuming research disabled")
    if name == "Guild":
        logistics, operation = panel["GuildLogistics"], panel["GuildOperation"]
        require(logistics["Enable"] is False and logistics["SelectNewMission"] is False
                and operation["Enable"] is True and operation["SelectNewOperation"] is False
                and operation["AttackBoss"] is False and operation["BossFleetRecommend"] is False,
                "only guild lobby and existing operations enabled")
    if name == "Hard":
        from ..alas_hard_config_contract import validate_alas_hard_config
        hard = panel["Hard"]
        route = validate_alas_hard_config(hard_stage=hard["HardStage"], hard_fleet=hard["HardFleet"])
        require((route.hard_stage, route.hard_fleet) == ("12-2", 1), "expected hard 12-2, fleet 1")


def daily_scope(profile, source, budgets):
    names = profile.get("daily_tasks", [])
    if not isinstance(names, list) or len(names) != len(set(names)) or not set(names) <= TASKS:
        raise ValueError("Invalid EN daily allowlist")
    limits = {}
    if "capacity_recovery" in profile:
        from .en_capacity import LIMITS as capacity_limits, validate_recovery
        require(profile["capacity_recovery"] == "full_only" and bool(names),
                "EN capacity recovery requires a daily profile")
        validate_recovery(source)
        for key, cap in capacity_limits.items():
            limits["ALAS_SEMANTIC_" + key + "_BUDGET"] = cap
    if set(names).intersection(en_opsi.COMMANDS):
        en_opsi.validate_shared(source)
        limits["ALAS_SEMANTIC_OPSI_PORT_REPAIR_BUDGET"] = 2
    for name in names:
        validate_daily_settings(name, source[name])
        for key, cap in LIMITS.get(name, {}).items():
            limits["ALAS_SEMANTIC_" + key + "_BUDGET"] = cap
    if any(key not in limits or not 0 <= int(value) <= limits[key] for key, value in budgets.items()):
        raise ValueError("EN task budget outside the selected daily scope")
    return frozenset(names)


@contextmanager
def commission_names(model):
    """Only uppercase the input to ALAS' EN category dictionary.

    Unity returns title case. Keep the original name and row signature for
    the independent detail and post-dispatch comparisons.
    """
    parse = model.commission_name_parse

    def classify(row, text):
        return parse(row, text.upper())

    model.commission_name_parse = classify
    try:
        yield
    finally:
        model.commission_name_parse = parse


def verify_hard_clear(reader, stage):
    """The hard chapter list carries an explicit clear flag for completed maps."""
    from ..oracle.errors import SemanticHardStageUnavailable
    import re
    require(re.fullmatch(r"[1-9][0-9]*-[1-9][0-9]*", stage), "unexpected hard entrance")
    chapter, number = map(int, stage.split("-"))
    stage_id = 10000 + chapter * 100 + number
    root = f"UICamera/Canvas/UIMain/LevelMainScene(Clone)/float/levels/items/Chapter_{stage_id}/main"
    require(reader.campaign_stage_state(stage).button.path == root, "wrong hard chapter entry")
    ui = reader.read_ui_state()
    require(not ui.image_truncated and not ui.skipped_count, "incomplete hard map")
    flags = [i for i in ui.images if i.path == root + "/circle/clear_flag"
             and i.active_in_hierarchy and i.active_and_enabled]
    if not flags:
        raise SemanticHardStageUnavailable(f"EN Hard {stage} needs a cleared map before auto-search")
    require(len(flags) == 1 and not flags[0].truncated and flags[0].sprite == "clear_flag",
            "unrecognized hard clear indicator")


def dock_round_trip(app, profile):
    """Exercise the installed ALAS page graph without selecting a ship."""
    from module.ui.page import page_dock, page_main
    from module.ui.ui import UI
    from .task_lifecycle import semantic_task_scope

    class DockProbe(UI):
        # This diagnostic only exercises page links. A slow Dock mount may
        # leave ALAS with no current page for one sweep. Do not run unrelated
        # reward/dorm handlers during that gap or accept a popup as success.
        def ui_additional(self, get_ship=True):
            require(time.monotonic() < deadline, "dock navigation timed out")
            return False

    ui = DockProbe(app.config, device=app.device)
    session = app.device.semantic_adapter
    with semantic_task_scope(session, "dock_probe"):
        deadline = time.monotonic() + 15
        ui.ui_ensure(page_dock)
        app.device.screenshot()
        require(ui.ui_page_appear(page_dock), "dock identity missing")
        state = session.open().oracle.read_state()
        from .en_capacity import dock_capacity
        capacity = dock_capacity(session.open().oracle)
        filters = {}
        if profile.verify_storage:
            from .en_capacity import inspect_dock_filter
            filters = inspect_dock_filter(session)
            app.device.screenshot()
        deadline = time.monotonic() + 15
        ui.ui_goto(page_main)
        home = profile.verify_home()
        require(home["frames"][0]["generation"] > state.generation, "dock return did not advance")
        return dict(dock_generation=state.generation, capacity=capacity, filters=filters, home=home)
