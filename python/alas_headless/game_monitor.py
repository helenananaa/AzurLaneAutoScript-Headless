"""Read-only Web monitoring from immutable observations already acquired by ALAS.

No extra bridge requests, UI input, screenshots, or task decisions. Only explicitly
typed counters and our own fixed page names cross the worker/console boundary.
"""
from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Mapping
from functools import wraps
from pathlib import Path
from tempfile import NamedTemporaryFile

from .console.files import read_json

FORMAT = "alas-headless.game-observation/v1"
MAX_VALUE = 2**31 - 1
FRESH_SECONDS = 10
RESOURCES = ("oil", "coins", "gems", "cubes", "dock", "dockMax", "oilMax", "coinsMax", "actionPoints")
TRACKED = RESOURCES + ("researchTime", "commissionTime", "commissions", "researchSlots")
STAGE = re.compile(r"[0-9A-Za-z][0-9A-Za-z_-]{0,31}")
ROOTS = ("OverlayCamera/Overlay/UIMain", "UICamera/Canvas/UIOrigin", "LevelCamera/Canvas/LevelOrigin")
# Higher overlay surfaces win when Unity has not yet unloaded the underlying page.
_OVERLAYS = (
    ("loading", ("Loading(Clone)", "CombatLoadUI(Clone)", "CombatLoadUI")),
    ("login", ("LoginUI2(Clone)", "LoginUI(Clone)")),
    ("dialog", ("Msgbox(Clone)", "DialogPanel", "BattleFailTipUI(Clone)")),
    ("result", ("NewBattleResultEmptyUI(Clone)", "BattleResultUI(Clone)", "BattleResultUI")),
    ("combat", ("CombatUIStandard(Clone)", "CombatUI(Clone)", "CombatUI", "CombatUIStandard")),
    ("formation", ("LevelFleetSelectView(Clone)", "LevelFleetSelectView", "FleetSelectView(Clone)")),
    ("prepare", ("LevelInfoView(Clone)", "BattlePreCombatUI(Clone)", "ChapterPreCombatUI(Clone)", "PreCombatUI(Clone)")),
    ("dock", ("DockyardUI(Clone)", "DockYardUI(Clone)", "DockyardUI")),
)
_TASK_PAGES = (
    ("research", ("TechnologyUI(Clone)", "TechnologyUI")),
    ("commission", ("EventUI(Clone)", "CommissionInfoUI4Mellow(Clone)", "CommissionInfoUI(Clone)")),
    ("build", ("BuildShipUI(Clone)", "BuildShipDetailUI1(Clone)", "BuildShipPoolsPageUI(Clone)")),
    ("shop", ("ShopUI(Clone)", "NewShopUI(Clone)", "ShopsUI(Clone)")),
    ("dorm", ("BackYardUI(Clone)", "BackyardUI(Clone)", "BackYardUI", "CourtYardUI(Clone)",
              "BackYardFeedUI(Clone)", "BackYardStatisticsUI(Clone)")),
    ("guild", ("GuildMainUI(Clone)", "GuildOfficeUI(Clone)", "GuildMainScene(Clone)", "GuildEventPage(Clone)",
               "GuildEmptyUI(Clone)", "GuildMissionInfoPage(Clone)")),
    ("academy", ("NavalAcademyUI", "NavalAcademyUI(Clone)")),
    ("game_room", ("GameHallUI(Clone)",)),
    ("tactical", ("NavalTacticsUI(Clone)", "ClassRoomUI(Clone)", "NewNavalTacticsUI(Clone)")),
    ("daily", ("DailyLevelUI(Clone)",)),
    ("event", ("ActivityMainUI(Clone)", "ActivityRemasterUI(Clone)", "BlackSunCoreActivityUI(Clone)")),
    ("mail", ("MailUI(Clone)", "MailMgrMsgboxUI(Clone)")),
    ("meta", ("WorldBossUI(Clone)", "MetaCharacterUI(Clone)", "CurrentWorldBossDetailUI(Clone)")),
)
_OTHER_PAGES = (
    ("cat", ("CommanderCatUI(Clone)", "CommanderCatDockUI(Clone)", "CommanderReserveUI(Clone)")),
    ("missions", ("TaskUI(Clone)", "NewTaskUI(Clone)", "TaskScene(Clone)")),
    ("battle_pass", ("WorldCruiseUI(Clone)",)),
    ("exercise", ("MilitaryExerciseUI(Clone)", "MilitaryExerciseUI")),
    ("storage", ("StoreHouseUI(Clone)", "StoreHouseUI", "EquipmentUI(Clone)")),
    ("opsi", ("WorldResPanel(Clone)", "WorldMapUI(Clone)", "WorldUI(Clone)", "WorldMapScene(Clone)",
              "WorldInventoryUI(Clone)")),
    ("map", ("LevelGrid", "LevelStageView(Clone)")),
    ("campaign", ("LevelMainScene(Clone)", "LevelMainScene", "LevelMainView(Clone)")),
    ("home", ("NewMainUI(Clone)", "NewMainMellowTheme(Clone)", "MainUI(Clone)")),
)
# A label for the dashboard must never admit a new startup surface or
# bypass the selected server's own return-summary and META checks.
STARTUP_SURFACES = _OVERLAYS + _TASK_PAGES + _OTHER_PAGES
SURFACES = _OVERLAYS + (
    ("return_summary", ("RefluxSummaryUI(Clone)",)),
    ("shipyard", ("ShipBluePrintUI(Clone)",)),
    ("meta_sync", ("MetaCharacterSynUI(Clone)",)),
) + _TASK_PAGES + (
    ("research_menu", ("SelectTechnologyUI(Clone)",)),
) + _OTHER_PAGES
PAGES = frozenset(page for page, _ in SURFACES)
METERS = {
    "oil": "/oil/oil_value", "oilMax": "/oil/oil_max_value",
    "coins": "/gold/gold_value", "coinsMax": "/gold/gold_max_value", "gems": "/gem/gem_value",
}
COUNTERS = {root + "/ResPanel(Clone)/frame" + path: name
            for name, path in METERS.items() for root in ROOTS}
RESEARCH = re.compile(r".*/TechnologyUI\(Clone\)/main/queue_page/queue_rect/content/([1-5])/frame/marks/time")
COMMISSION = re.compile(
    r".*/CommissionInfoUI[^/]*\(Clone\)/frame/main/content/event/list/mission_\d+/unlock/ongoging/time"
)


def _visible(item):
    return (isinstance(item, Mapping) and item.get("active_in_hierarchy") is True
            and item.get("active_and_enabled") is True and not item.get("truncated")
            and isinstance(item.get("path"), str))


def _amount(text):
    if isinstance(text, str) and re.fullmatch(r"[0-9]{1,10}", text):
        number = int(text)
        if number <= MAX_VALUE:
            return number
    return None


def _countdown(text):
    match = re.fullmatch(r"([0-9]{1,3}):([0-5][0-9]):([0-5][0-9])", text)
    return int(match[1]) * 3600 + int(match[2]) * 60 + int(match[3]) if match else None


def project_frame(frame):
    """A missing, duplicate, stale or truncated label is not a zero balance."""
    return _project(frame.pid, frame.generation, frame.projections)


def _project(pid, generation, state):
    buttons = state.get("buttons", {})
    ui = state.get("ui", {})
    snapshot = state.get("snapshot", {})
    entries = buttons.get("buttons", ())
    if (not _number(pid) or pid == 0 or not _number(generation, 2**53 - 1)
            or any(part.get("generation") != generation or part.get("status") != "ok"
                   or part.get("pid") != pid for part in (snapshot, buttons))
            or not snapshot.get("package") or snapshot.get("package") != buttons.get("package")
            or buttons.get("truncated") is not False or buttons.get("error_count") != 0
            or buttons.get("button_count") != len(entries)):
        return None
    button_paths = {b["path"] for b in entries if _visible(b)}
    roots = {part for path in button_paths for part in path.split("/")}
    page = next((key for key, parts in SURFACES if roots.intersection(parts)), None)
    values = {}
    texts = ui.get("texts", ())
    if (ui.get("generation") != generation or ui.get("status") != "ok"
            or ui.get("package") != snapshot.get("package") or ui.get("error_count") != 0
            or ui.get("text_truncated") is not False or ui.get("skipped_count") != 0
            or ui.get("text_count") != len(texts) or ui.get("pid") != pid):
        return page, values
    found, capacities, labels, research, commissions = {}, {}, {}, {}, {}
    for item in texts:
        if not _visible(item) or not isinstance(item.get("text"), str):
            continue
        path, text = item["path"], item["text"].strip()
        field = COUNTERS.get(path)
        if path.endswith("/BuildShipUI(Clone)/BuildShipPoolsPageUI(Clone)/gallery/res_items/item/Text"):
            field = "cubes"
        elif path.endswith("/top/adapt/top_stage/resources/WorldResPanel(Clone)/res/stamina/value"):
            field = "actionPoints"
        elif path.endswith("/LevelStageView(Clone)/top_stage/msg_panel/fleet_info/number"):
            if path.split("/msg_panel/")[0] + "/back_button" in button_paths and text in ("1", "2"):
                field = "fleet"
        if field:
            found.setdefault(field, []).append(_amount(text))
        elif path.endswith("/blur_panel/adapt/top/capacity/Text"):
            capacities.setdefault(path.rsplit("/", 1)[0], []).append(text)
        elif path.endswith("/blur_panel/adapt/top/capacity/label"):
            labels.setdefault(path.rsplit("/", 1)[0], []).append(text.rstrip(" :："))
        elif match := RESEARCH.fullmatch(path):
            research.setdefault(int(match[1]), []).append(_countdown(text))
        elif COMMISSION.fullmatch(path):
            commissions.setdefault(path, []).append(_countdown(text))
    for name, numbers in found.items():
        if len(numbers) == 1 and numbers[0] is not None:
            values[name] = numbers[0]
    if len(capacities) == 1:
        root, rows = next(iter(capacities.items()))
        if len(rows) == 1 and labels.get(root) in (["船坞容量"], ["Dock Capacity"], ["船塢容量"]):
            match = re.fullmatch(r"(\d{1,6})\s*/\s*([1-9]\d{0,5})", rows[0])
            if match and int(match[1]) <= int(match[2]):
                values.update(dock=int(match[1]), dockMax=int(match[2]))
    if research and all(len(v) == 1 and v[0] is not None for v in research.values()):
        values.update(researchSlots=len(research), researchTime=research[min(research)][0])
    if commissions and all(len(v) == 1 and v[0] is not None for v in commissions.values()):
        values.update(commissions=len(commissions), commissionTime=min(v[0] for v in commissions.values()))
    return page, values


def connection_observation(sample, ui, *, now=None):
    """One explicit connection test. Never combine UI labels from different generations."""
    from .oracle.contracts import OBSERVER_SCHEMA, UI_SCHEMA

    state = sample["state"]
    snapshot, buttons = state["snapshot"], state["buttons"]
    if not sample["atomic"] or not _number(sample["generation"], 2**53 - 1):
        return None
    def fresh(record):
        return type(record.get("age_ms")) in (int, float) and 0 <= record["age_ms"] <= 2500
    if not fresh(snapshot) or not fresh(buttons):
        return None
    if not (isinstance(ui, Mapping) and fresh(ui) and ui.get("protocol_schema") == OBSERVER_SCHEMA
            and ui.get("semantic_schema") == UI_SCHEMA and ui.get("schema") == 1
            and ui.get("driver_revision") == snapshot.get("driver_revision")):
        ui = {}
    result = _project(sample["pid"], sample["generation"], {**state, "ui": ui})
    if result is None:
        return None
    page, values = result
    stamp = time.time() if now is None else now
    return {
        "source": "check", "live": False, "page": page, "generation": sample["generation"],
        "at": stamp, "stage": None, "formation": [], "fleet": values.get("fleet") if page == "map" else None,
        "sorties": None, "combatTransitions": None,
        "values": {key: {"value": value, "at": stamp, "current": False}
                   for key, value in values.items() if key in TRACKED},
    }


def _publish(path, payload):
    tmp = None
    try:
        with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=".monitor-", delete=False) as stream:
            tmp = Path(stream.name)
            json.dump(payload, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


class GameMonitor:
    """Per-scheduler display cache, independent of scheduling and config revisions."""
    def __init__(self, receipt, profile, *, clock=time.time):
        self.path = Path(receipt).with_suffix(".monitor.json")
        self.clock = clock
        self.profile = profile
        self.last = None
        self.last_publish = None
        self.advanced = False
        self.last_sortie = None
        self.sorties = 0
        self.battles = 0
        self.last_page = None
        self.values = {}
        self.errors = 0

    def bind(self, session):
        refresh = getattr(session, "refresh_frame", None)
        if not callable(refresh):
            return

        @wraps(refresh)
        def observed(*args, **kwargs):
            frame = refresh(*args, **kwargs)
            try:
                self.observe(frame, getattr(session, "adapter", None))
            except Exception:
                # A locked file or an unknown optional observation must not affect ALAS.
                self.errors += 1
            return frame

        session.refresh_frame = observed

    def observe(self, frame, adapter=None):
        now = self.clock()
        if not (type(frame.generation) is int and frame.generation >= 0 and 0 <= frame.age_ms <= 2500):
            return
        if self.last and self.last[0] == frame.pid and frame.generation <= self.last[1]:
            return
        projected = project_frame(frame)
        if not projected:
            return
        page, readings = projected
        if self.last and self.last[0] != frame.pid:
            self.values.clear()
            self.last_page = None
            self.last_sortie = None
            self.last_publish = None
        context = getattr(adapter, "_campaign_context", None)
        proof = getattr(context, "sortie_proof", None)
        if proof and not _number(getattr(proof, "sortie_generation", None), frame.generation):
            proof = None
        stage = getattr(proof, "stage_code", None)
        if proof:
            marker = (frame.pid, proof.sortie_generation)
            if marker != self.last_sortie:
                self.last_sortie = marker
                self.sorties += 1
        advanced = bool(self.last and frame.pid == self.last[0])
        self.last = frame.pid, frame.generation
        if page == "combat" and self.last_page not in (None, "combat", "dialog"):
            self.battles += 1
        changed = page != self.last_page
        self.last_page = page
        for key, taken in readings.items():
            if key in TRACKED:
                self.values[key] = {"value": taken, "at": now, "generation": frame.generation}
        if (not changed and self.last_publish is not None and self.advanced == advanced
                and 0 <= now - self.last_publish < 1):
            return
        campaign = page in ("map", "combat", "result", "prepare", "formation")
        fleet = getattr(proof, "prepared_fleets", ()) if campaign else ()
        _publish(self.path, {
            "schema": FORMAT, "owner": os.getpid(), "profile": self.profile,
            "at": now, "advanced": advanced, "generation": frame.generation, "page": page,
            "stage": stage if campaign and isinstance(stage, str) and STAGE.fullmatch(stage) else None,
            "fleet": readings.get("fleet") if campaign else None,
            "formation": list(fleet), "sorties": self.sorties, "combatTransitions": self.battles,
            "values": self.values,
        })
        self.last_publish = now
        self.advanced = advanced


def _number(value, upper=MAX_VALUE):
    return type(value) is int and 0 <= value <= upper


def _stamp(value, now):
    return type(value) in (int, float) and 0 < value <= now + 2


def read_game(view, *, now=None):
    """No monitoring state is trusted across profiles, runs or stale process identities."""
    now = time.time() if now is None else now
    bundle, session = view.bundle, view.session
    if (not session or not bundle or view.report.state in ("unknown", "foreign", "error", "idle")
            or session.config != bundle.name or session.serial != bundle.serial):
        return None
    try:
        path = session.output.with_suffix(".monitor.json")
        if not path.is_file() or path.resolve() != path:
            return None
        doc = read_json(path, "游戏状态", limit=32 << 10)[0]
        if (doc.get("schema") != FORMAT or doc.get("owner") != session.pid or doc.get("profile") != bundle.name
                or not _number(doc.get("generation"), 2**53 - 1) or not _stamp(doc.get("at"), now)):
            return None
        current = (view.report.state in ("running", "stopping") and not view.report.stale
                   and doc.get("advanced") is True and 0 <= now - doc["at"] <= FRESH_SECONDS)
        values = {}
        for key, entry in doc.get("values", {}).items():
            if (key in TRACKED and isinstance(entry, dict) and _number(entry.get("value"))
                    and _stamp(entry.get("at"), doc["at"]) and _number(entry.get("generation"), doc["generation"])):
                values[key] = {"value": entry["value"], "at": entry["at"],
                               "current": current and entry["generation"] == doc["generation"]}
        stage = doc.get("stage")
        formation = doc.get("formation", [])
        return {
            "live": current, "at": doc["at"], "generation": doc["generation"], "values": values,
            "page": doc.get("page") if doc.get("page") in PAGES else None,
            "stage": stage if isinstance(stage, str) and STAGE.fullmatch(stage) else None,
            "formation": formation if isinstance(formation, list) and len(formation) == 3
            and all(_number(x, 9) for x in formation) else [],
            **{key: doc[key] if _number(doc.get(key), high) else None
               for key, high in (("fleet", 6), ("sorties", MAX_VALUE), ("combatTransitions", MAX_VALUE))},
        }
    except (OSError, ValueError, TypeError, AttributeError, KeyError, OverflowError):
        return None
