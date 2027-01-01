"""Deterministic decisions shared by the managed worker and offline replay.

Only the worker can collect evidence. No policy decision grants input authority.
"""
from __future__ import annotations

import re

SCHEMA = "alas-headless.recovery/v1"
ATTEMPTS = 3
WINDOW = 30 * 60
MAX_TASKS = 3
MAX_SAMPLES = 12
# A surface and its unique actionable navigation landmark, never a click list.
LANDMARKS = {
    "home": ("main_page_visible", "main/battle"),
    "academy": ("academy_page_visible", "academy/page/back"),
    "shop": ("munitions_page_visible", "shop/home"),
    "shipyard": ("shipyard_page_visible", "shipyard/page/back"),
    "research": ("research_page_visible", "research/page/back"),
    "tactical": ("tactical_slots", "tactical/page/back"),
    "commission": ("commission_rows", "commission/page/back"),
    "meta": ("meta_page_visible", "meta/page/back"),
    "exercise": ("exercise_page_visible", "exercise/page/back"),
    "daily": ("daily_page_visible", "daily/page/back"),
    "guild": ("guild_page_visible", "guild/page/back"),
    "opsi": ("operation_siren_globe_visible", "os/globe/map"),
}
LOCAL_READS = frozenset((
    "SemanticReadUnavailable", "SemanticTargetMissing", "SemanticResearchStatusUnavailable",
    "SemanticCommissionViewportPending", "SemanticTacticalBookLoading", "SemanticCampaignFleetIncomplete",
    "SemanticViewportReanchorRequired", "PrecombatBackOffscreen", "GamePageUnknownError",
))
TRANSIENT = frozenset(("ObserverConnectionInterrupted", "ObserverResponseTimeout",
                       "ObserverForwardRestored", "ExpiredFrameError", "StaleFrameError",
                       "SemanticFrameTransition"))


def _number(value, minimum=0):
    return type(value) is int and minimum <= value < 2**63


# These are the exact exception classes the native task runner can contain.
# A type name alone never upgrades a legacy recovery decision. The extra
# evidence is collected while the task and its current frame are still live.
TASK_ERRORS = frozenset((
    "SemanticGateClosed", "ScriptError", "OSExploreError", "IndexError", "KeyError", "AttributeError",
    "ValueError", "TypeError", "RuntimeError", "NotImplementedError", "ZeroDivisionError",
))
TASK_ORIGINS = ("adapter", "oracle", "native")


def _assist_counters(record):
    """Only completed assist sequences qualify for a later, independent counter check."""
    if record.get("selected_task") != "OpsiAshAssist" or record.get("command") != "opsi_ash_assist":
        return None
    units = record.get("action_units")
    count = units.get("meta.assist") if isinstance(units, dict) else None
    if (not _number(count, 1) or len(units) != 1 or record["fault_frame"].get("units") != count
            or record["fault_frame"].get("dispatches") != len(record["native_taps"])):
        return None
    total = before = capacity = generation = 0
    phase = "entry"
    for act in record["actions"]:
        tag = act["semantic_id"]
        if act["generation"] <= generation:
            return None
        generation = act["generation"]
        if tag == "daily/precombat/start":
            available, limit = act.get("attempts_before"), act.get("attempt_capacity")
            if (phase != "ready" or act.get("capability_id") != "meta.assist"
                    or not _number(available, 1) or not _number(limit, available)
                    or (total and (available != before - total or limit != capacity))):
                return None
            if not total:
                before, capacity = available, limit
            total += 1
            phase = "fighting"
        elif act.get("capability_id") is not None:
            return None
        elif phase in ("entry", "returned") and tag == "meta/assist/start":
            phase = "ready"
        elif phase == "ready" and tag == "os/precombat/info/confirm":
            continue
        elif phase == "fighting" and tag == "combat/resource/GET_ITEMS_1":
            phase = "award"
        elif phase in ("award", "returned") and tag == "daily/battle/result":
            phase = "returned"
        elif phase == "returned" and tag == "daily/precombat/back":
            phase = "entry"
        elif not total and phase == "entry" and tag in (
                "main/more", "task/page/back", "reward/meta/enter", "meta/current/open", "meta/current/list"):
            continue
        else:
            return None
    if (total != count or phase not in ("returned", "entry")
            or len(record["actions"]) != len(record["native_taps"]) + total):
        return None
    return dict(before=before, capacity=capacity, result_generation=generation)


def _exercise_counters(record):
    """Account for each prior duel before deferring a later rival-inspection error."""
    if record.get("selected_task") != "Exercise" or record.get("command") != "exercise":
        return None
    units = record.get("action_units")
    if not isinstance(units, dict):
        return None
    count = units.get("exercise.execute", 0)
    size = len(record["actions"])
    if (not _number(count) or set(units) - {"exercise.execute"}
            or record["fault_frame"].get("units") != count
            or size != len(record["native_taps"]) or size != record["fault_frame"].get("dispatches")):
        return None
    phase, before, total, spent, generation = "entry", None, 0, 0, 0
    for action in record["actions"]:
        tag = action["semantic_id"]
        if action["generation"] <= generation or action.get("capability_id") != (
                "exercise.execute" if tag == "exercise/execute" else None):
            return None
        generation = action["generation"]
        if phase == "entry" and tag in ("main/battle", "campaign-menu/exercise"):
            continue
        if phase in ("entry", "returned", "result", "withdrawn") and re.fullmatch(r"exercise/opponent/[1-4]", tag):
            phase = "detail"
        elif phase == "detail" and tag == "exercise/opponent/back":
            remaining = action.get("remaining")
            if not _number(remaining) or remaining > 10:
                return None
            if before is None:
                if total:
                    return None
                before = remaining
            if remaining != before - spent or not _digest(action.get("rival_key")):
                return None
            phase = "returned"
        elif phase == "detail" and tag == "exercise/opponent/start" and before is not None and spent < before:
            phase = "ready"
        elif phase == "ready" and tag == "exercise/execute":
            total += 1
            phase = "duel"
        elif phase == "duel" and tag == "operation-siren/battle/result":
            phase = "grade"
        elif phase == "grade" and tag == "daily/battle/result":
            phase = "statistics"
        elif phase in ("grade", "statistics") and tag == "exercise/reward/close":
            phase = "reward"
        elif phase == "reward" and tag == "daily/battle/result":
            spent += 1
            phase = "result"
        elif phase == "duel" and tag == "exercise/combat/pause":
            phase = "paused"
        elif phase == "paused" and tag == "exercise/combat/leave":
            phase = "quitting"
        elif phase == "quitting" and tag == "exercise/combat/quit-confirm":
            phase = "withdraw"
        elif phase == "withdraw" and tag == "daily/precombat/back":
            phase = "withdrawn"
        else:
            return None
    if phase != "returned" or total != count:
        return None
    return dict(before=before, spent=spent, last_generation=generation, rival_key=record["actions"][-1]["rival_key"])


def _digest(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _exercise_check(case):
    proof = case.get("boundary")
    if not isinstance(proof, dict) or not isinstance(proof.get("exercise"), dict):
        return False
    counters = proof["exercise"]
    return (case.get("task") == "Exercise" and case.get("command") == "exercise"
            and _number(case.get("units")) and _number(counters.get("spent"))
            and counters["spent"] <= case["units"] and _number(counters.get("before"), counters["spent"])
            and counters["before"] <= 10 and _digest(counters.get("rival_key"))
            and _number(counters.get("last_generation"), 1) and _number(proof.get("generation"), 1)
            and counters["last_generation"] < proof["generation"])


def verified_commission_gap(record):
    """Only a persistent empty status on the urgent tab, after any claim has settled."""
    gap = record.get("commission_gap")
    if (not isinstance(gap, dict) or record.get("command") != "commission"
            or record.get("selected_task") != "Commission" or not (inputs := fault_inputs(record))):
        return False
    acts = record["actions"]
    fault = record["fault_frame"]
    samples = gap.get("generations")
    if (not acts or len(acts) != inputs["taps"] or fault.get("pages") != ["commission"]
            or fault["uncertain"] or not isinstance(samples, (tuple, list)) or len(samples) != 2
            or any(not _number(g, 1) for g in samples)
            or acts[-1]["semantic_id"] != "commission/nav/urgent"
            or not acts[-1]["generation"] == gap.get("tab") < samples[0] < samples[1] == fault["generation"]):
        return False
    scrolls = record.get("commission_scrolls", [])
    if (not isinstance(scrolls, list) or any(not isinstance(s, dict) or not _number(s.get("count"), 1)
            or not _number(s.get("start"), 1) or not _number(s.get("end"), 1)
            or not s["start"] < s["end"] <= acts[-1]["generation"] for s in scrolls)
            or sum(s["count"] for s in scrolls) + len(acts) != inputs["dispatches"]):
        return False
    claims = [a for a in acts if a.get("capability_id") is not None]
    reward = gap.get("reward")
    if reward is None:
        return not fault["units"] and not claims and not record.get("action_units")
    if (not isinstance(reward, dict) or record.get("action_units") != {"commission.reward": 1}
            or fault["units"] != 1 or len(claims) != 1 or claims[0]["capability_id"] != "commission.reward"
            or claims[0]["semantic_id"] != "reward/commission/finish"
            or not _number(reward.get("before_finished_count"), 1)
            or reward.get("after_finished_count") != 0 or not _number(reward.get("generation"), 1)
            or not claims[0]["generation"] == reward.get("claim_generation") < reward["generation"] < gap["tab"]):
        return False
    closes = [a["semantic_id"] for a in acts if claims[0]["generation"] < a["generation"] < reward["generation"]
              and a["semantic_id"] in ("reward/ship-exp/close", "reward/award-info/close", "reward/award-info1/close")]
    return bool(closes) and closes == reward.get("close_semantic_ids")


def _main_cancel(record):
    """Only native Back from a proven, unsubmitted EN formation to its own chapter."""
    actions = record["actions"]
    fault = record["fault_frame"]
    if (record.get("command") != "main" or record.get("selected_task") != "Main"
            or fault.get("pages") != ["campaign"] or len(actions) != fault["dispatches"]
            or len(record["native_taps"]) != len(actions) or not 3 <= len(actions) <= 9
            or any(a["generation"] >= b["generation"] for a, b in zip(actions, actions[1:]))):
        return None
    back = actions[-1]
    root = "campaign/fleet-preparation/"
    clears = back.get("cleared_rows")
    stage, fleet = back.get("stage_code"), back.get("first_fleet")
    if (back["semantic_id"] != root+"cancel" or not _digest(back.get("chapter_owner"))
            or not isinstance(stage, str) or not re.fullmatch(r"[1-9][0-9]*-[1-9][0-9]*", stage)
            or not _number(fleet, 1) or fleet > 6 or not isinstance(clears, (list, tuple))
            or list(clears) not in ([], [root+"fleet/2/clear"], [root+"submarine/1/clear"],
                                    [root+"fleet/2/clear", root+"submarine/1/clear"])):
        return None
    tags = [a["semantic_id"] for a in actions]
    start = "campaign/stage/"+stage
    if start not in tags:
        return None
    i = tags.index(start)
    expected = [start, "campaign/map-preparation/proceed", *clears]
    suffix = tags[i+len(expected):-1]
    if (tags[:i] not in ([], ["campaign-menu/normal"], ["main/battle", "campaign-menu/normal"])
            or tags[i:i+len(expected)] != expected
            or suffix not in ([], [root+"fleet/2/select", root+"option/"+str(fleet)])
            or not _digest(actions[i].get("policy_sha256"))):
        return None
    for action in actions:
        kind = ("campaign.stage_entry" if action["semantic_id"] == start else
                "campaign.fleet_mutation" if action["semantic_id"] in clears else None)
        if (action.get("capability_id") != kind
                or action.get("policy_sha256") != (actions[i]["policy_sha256"] if kind else None)):
            return None
    units = record.get("action_units")
    if (not isinstance(units, dict) or set(units) - {"campaign.stage_entry", "campaign.fleet_mutation"}
            or not all(_number(n) for n in units.values()) or units.get("campaign.stage_entry") != 1
            or units.get("campaign.fleet_mutation", 0) != len(clears) or fault["units"] != 1 + len(clears)):
        return None
    return dict(owner=back["chapter_owner"], stage=stage, cleared=len(clears), generation=back["generation"])


def _main_check(case):
    proof = case.get("boundary")
    if not isinstance(proof, dict) or not isinstance(proof.get("main_cancel"), dict):
        return False
    cancel = proof["main_cancel"]
    return (case.get("task") == "Main" and case.get("command") == "main"
            and not any(key in proof for key in ("assist", "exercise", "dock_entry"))
            and _digest(cancel.get("owner")) and isinstance(cancel.get("stage"), str)
            and re.fullmatch(r"[1-9][0-9]*-[1-9][0-9]*", cancel["stage"]) is not None
            and _number(cancel.get("cleared")) and cancel["cleared"] <= 2
            and case.get("units") == 1 + cancel["cleared"]
            and _number(proof.get("generation"), 1) and _number(cancel.get("generation"), 1)
            and cancel["generation"] < proof["generation"] and _number(proof.get("taps"), 3)
            and proof["taps"] == proof.get("dispatches") and proof["taps"] <= 9)


def _dock_entry(record):
    """Only an empty, explicitly opened enhancement list before any resource use."""
    fault = record["fault_frame"]
    acts = record["actions"]
    if (not isinstance(record.get("command"), str) or not record["command"].startswith("opsi_")
            or fault.get("pages") != ["dock"]
            or not _digest(fault.get("dock_owner")) or fault["units"] or not acts
            or len(acts) != len(record["native_taps"]) or len(acts) != fault["dispatches"]
            or any(a.get("capability_id") is not None for a in acts)
            or any(a["generation"] >= b["generation"] for a, b in zip(acts, acts[1:]))
            or acts[-1]["semantic_id"] != "campaign/dock-full/enhance"):
        return None
    return dict(owner=fault["dock_owner"], generation=acts[-1]["generation"])


def _dock_check(case):
    proof = case.get("boundary")
    if not isinstance(proof, dict) or not isinstance(proof.get("dock_entry"), dict):
        return False
    entry = proof["dock_entry"]
    return (case["command"].startswith("opsi_") and case["units"] == 0 and _digest(entry.get("owner"))
            and _number(entry.get("generation"), 1) and entry["generation"] < proof["generation"]
            and proof["dispatches"] == proof["taps"] and proof["taps"] > 0)


def _assist_check(case):
    proof = case.get("boundary")
    if not isinstance(proof, dict) or not isinstance(proof.get("assist"), dict):
        return False
    counters = proof["assist"]
    return (case.get("task") == "OpsiAshAssist" and case.get("command") == "opsi_ash_assist"
            and _number(case.get("units"), 1) and _number(counters.get("before"), case["units"])
            and _number(counters.get("capacity"), counters["before"])
            and _number(counters.get("result_generation"), 1) and _number(proof.get("generation"), 1)
            and counters["result_generation"] < proof["generation"])


def fault_inputs(record):
    """Check the original lease and input accounting without classifying an exception."""
    fault = record.get("fault_frame")
    actions, taps = record.get("actions"), record.get("native_taps")
    if (record.get("runtime_bound") is not True
            or not isinstance(fault, dict) or fault.get("leased") is not True
            or fault.get("same_identity") is not True or fault.get("truncated") is not False
            or not _number(fault.get("generation"), 1) or not _number(fault.get("dispatches"))
            or not _number(fault.get("units")) or type(fault.get("uncertain")) is not bool
            or not isinstance(actions, list) or not isinstance(taps, list)
            or len(taps) > min(len(actions), fault["dispatches"])
            or any(not isinstance(t, dict) or t.get("returned") is not True for t in taps)
            or any(not isinstance(a, dict) or not isinstance(a.get("semantic_id"), str)
                   or not a["semantic_id"] or not _number(a.get("generation"), 1)
                   or a["generation"] >= fault["generation"] for a in actions)
            or any(record.get(k) for k in ("operator_interrupted", "startup_interrupted",
                   "recording_error", "action_recording_errors", "resource_recording_error",
                   "fault_frame_error", "failed_click_recording_error", "unverified_storage_scrolls"))):
        return None
    return dict(generation=fault["generation"], dispatches=fault["dispatches"], taps=len(taps))


def task_boundary(record, origin):
    """Reconstruct the pre-probe evidence, also from an expanded offline receipt."""
    if origin not in TASK_ORIGINS or not (inputs := fault_inputs(record)):
        return None
    proof = dict(origin=origin, isolate=True, **inputs)
    if counters := _assist_counters(record):
        proof["assist"] = counters
    elif counters := _exercise_counters(record):
        proof["exercise"] = counters
    elif main := _main_cancel(record):
        proof["main_cancel"] = main
    elif dock := _dock_entry(record):
        proof["dock_entry"] = dock
    return proof


def _valid_boundary(case):
    proof = case.get("boundary")
    return (isinstance(proof, dict) and proof.get("origin") in TASK_ORIGINS
            and proof.get("isolate") is True
            and (case["cause"] != "OSExploreError" or (
                proof["origin"] == "native" and case["command"].startswith("opsi_")))
            and (case["cause"] in TASK_ERRORS or (
                any(k in proof for k in ("assist", "exercise", "main_cancel")) and case["cause"] in LOCAL_READS))
            and _number(proof.get("generation"), 1) and proof["generation"] <= case["generation"]
            and _number(proof.get("dispatches")) and _number(proof.get("taps"))
            and proof["taps"] <= proof["dispatches"] <= case["dispatches"])


def verified_tower_result(record):
    """Verify the observed result against the native submission without granting input."""
    result = record.get("logging_tower_result")
    fault = record.get("fault_frame")
    actions = record.get("actions")
    if not isinstance(result, dict) or not isinstance(fault, dict) or not isinstance(actions, list):
        return False
    frames = result.get("generations")
    if (not isinstance(frames, list) or len(frames) != 2 or not all(_number(g, 1) for g in frames)
            or not _number(result.get("energy_generation"), 1) or not _number(result.get("dispatches"), 1)
            or not _number(result.get("before")) or not _number(result.get("after"))
            or result["after"] - result["before"] != 5 or result["after"] > 9999
            or not result["energy_generation"] < frames[0] < frames[1]
            or fault.get("uncertain") is not False or fault.get("same_identity") is not True
            or fault.get("leased") is not True or fault.get("generation") != frames[1]
            or fault.get("dispatches") != result["dispatches"]):
        return False
    for action in reversed(actions):
        if not isinstance(action, dict):
            return False
        tag = action.get("semantic_id")
        if tag == "os/map/energy-submit/confirm":
            return action.get("generation") == result["energy_generation"]
        if not (tag == "story/skip" or isinstance(tag, str) and re.fullmatch(r"story/option/[0-9]+", tag)):
            return False
    return False


def markers(paths):
    from .game_monitor import SURFACES

    roots = {part for path in paths for part in path.split("/")}
    return [page for page, labels in SURFACES if roots.intersection(labels)]


def surface(pages):
    if not isinstance(pages, list) or not all(isinstance(page, str) for page in pages):
        return "unknown"
    if "loading" in pages and not {"login", "combat", "prepare", "result", "dialog"}.intersection(pages):
        return "loading"
    return pages[0] if len(pages) == 1 else "unknown"


def task_matches(task, command):
    return (isinstance(task, str) and isinstance(command, str)
            and re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,95}", task) is not None
            and re.fullmatch(r"[a-z][a-z0-9_]{0,127}", command) is not None
            and task.lower() == command.replace("_", "")
            and command not in ("restart", "goto_main"))


def admission(case):
    """Refuse unclassified exceptions, unbound work and possible mutations before probing."""
    if case.get("schema") != SCHEMA or not task_matches(case.get("task"), case.get("command")):
        return "unbound"
    if case.get("stopping") is not False:
        return "stopping"
    if case.get("handle_errors") is not True:
        return "disabled"
    if (case.get("uncertain") is not False or case.get("pending") is not False
            or not _number(case.get("units")) or (case["units"] != 0 and not (
                _assist_check(case) or _exercise_check(case) or _main_check(case)))):
        return "effect-unverified"
    cause = case.get("cause")
    if case.get("classified") is not True or not isinstance(cause, str):
        return "unclassified"
    if not _number(case.get("generation")) or not _number(case.get("dispatches")):
        return "missing-baseline"
    if "boundary" in case:
        if (not _valid_boundary(case) or ("assist" in case["boundary"] and not _assist_check(case))
                or ("exercise" in case["boundary"] and not _exercise_check(case))
                or ("main_cancel" in case["boundary"] and not _main_check(case))
                or ("dock_entry" in case["boundary"] and not _dock_check(case))):
            return "unclassified"
    elif cause not in LOCAL_READS | TRANSIENT:
        return "unclassified"
    return ""


def evaluate(case):
    """Replay the chronological probes, including rejected and duplicate generations."""
    refused = admission(case)
    if refused:
        return refused
    samples = case.get("samples")
    if (case.get("probe_failed") is not False or not isinstance(samples, list)
            or not 1 <= len(samples) <= MAX_SAMPLES):
        return "probe-failed"
    previous = case["generation"]
    stable = None
    last = None
    gaps = 0
    for index, sample in enumerate(samples):
        if (not isinstance(sample, dict) or sample.get("identity") is not True
                or sample.get("complete") is not True or not _number(sample.get("dispatches"))
                or sample["dispatches"] != case["dispatches"]):
            return "unsafe-frame"
        generation = sample.get("generation")
        if not _number(sample.get("gaps"), gaps) or sample["gaps"] + index >= MAX_SAMPLES:
            return "unsafe-frame"
        if sample["gaps"] > gaps:
            stable = None
            last = None
            gaps = sample["gaps"]
        if not _number(generation, 1) or generation < previous:
            return "generation-regressed"
        if generation == previous and last is not None and last != sample:
            return "unsafe-frame"
        page = sample.get("page")
        if surface(sample.get("pages")) != page:
            return "unsafe-surface"
        inventory = sample.get("inventory")
        inventory_page = page == "opsi" and sample.get("target") == "os/storage/back"
        if inventory_page:
            if not isinstance(inventory, str) or not re.fullmatch(r"[a-f0-9]{64}", inventory):
                return "unsafe-surface"
        elif inventory is not None:
            return "unsafe-surface"
        selector = sample.get("zone_selector")
        selector_page = page == "opsi" and sample.get("target") == "os/globe/zone-type-mask"
        if selector_page:
            if (not _digest(selector) or not case["command"].startswith("opsi_") or case["units"] != 0):
                return "unsafe-surface"
        elif "zone_selector" in sample:
            return "unsafe-surface"
        globe = sample.get("globe")
        if "globe" in sample and (page != "opsi" or sample.get("target") != "os/globe/map"
                                  or not isinstance(globe, str) or not re.fullmatch(r"[a-f0-9]{64}", globe)):
            return "unsafe-surface"
        assist = sample.get("assist")
        assist_page = page == "meta" and sample.get("target") == "meta/home"
        if assist_page:
            if (not isinstance(assist, dict) or not _number(assist.get("remaining"))
                    or not _number(assist.get("capacity"), max(1, assist["remaining"]))
                    or not _number(assist.get("index"), 1) or not _number(assist.get("level"), 1)
                    or not _number(assist.get("owner"), -(2**31)) or not assist["owner"]):
                return "unsafe-surface"
        elif "assist" in sample:
            return "unsafe-surface"
        rival = sample.get("rival")
        rival_page = page == "exercise" and sample.get("target") == "exercise/opponent/back"
        if rival_page:
            if (not isinstance(rival, dict) or not _number(rival.get("remaining"))
                    or not _digest(rival.get("key")) or not _exercise_check(case)):
                return "unsafe-surface"
        elif "rival" in sample:
            return "unsafe-surface"
        chapter = sample.get("chapter")
        chapter_page = page == "campaign" and sample.get("target") == "campaign-menu/page/back"
        if _main_check(case) and page != "loading":
            cancel = case["boundary"]["main_cancel"]
            if (not chapter_page or not isinstance(chapter, dict) or chapter.get("owner") != cancel["owner"]
                    or not _digest(chapter.get("key")) or not isinstance(chapter.get("stages"), list)
                    or chapter["stages"].count(cancel["stage"]) != 1):
                return "effect-unverified"
        elif "chapter" in sample or chapter_page:
            return "unsafe-surface"
        elif _exercise_check(case) and page != "loading":
            expected = case["boundary"]["exercise"]
            if (not rival_page or rival["remaining"] != expected["before"] - expected["spent"]
                    or rival["key"] != expected["rival_key"]):
                return "effect-unverified"
        elif case["units"] and page != "loading":
            expected = case["boundary"]["assist"]
            if (not assist_page or assist["remaining"] != expected["before"] - case["units"]
                    or assist["capacity"] != expected["capacity"]):
                return "effect-unverified"
        dock = sample.get("dock")
        dock_page = page == "dock" and sample.get("target") == "dock/back"
        opening = False
        if dock_page:
            if (not _dock_check(case) or not isinstance(dock, dict)
                    or dock.get("owner") != case["boundary"]["dock_entry"]["owner"]):
                return "unsafe-surface"
            if "opening" in dock:
                if (dock["opening"] is not True or "grid" in dock or sample.get("blocked") is not True
                        or sample.get("actionable") is not False or not _number(sample.get("scene"), -(2**31))):
                    return "unsafe-surface"
                opening = True
            elif not _digest(dock.get("grid")):
                return "unsafe-surface"
        elif "dock" in sample or (_dock_check(case) and page != "loading"):
            return "unsafe-surface"
        if page == "loading" or opening:
            stable = None
        elif (not isinstance(page, str) or (not dock_page and not chapter_page and page not in LANDMARKS)
              or (not inventory_page and not selector_page and not assist_page and not rival_page
                  and not dock_page and not chapter_page and sample.get("target") != LANDMARKS[page][1])
              or sample.get("actionable") is not True or sample.get("blocked") is not False
              or not _number(sample.get("scene"), -(2**31))):
            return "unsafe-surface"
        elif generation > previous:
            current = (page, sample["scene"], inventory, globe, selector, assist, rival, dock, chapter)
            if stable == current:
                if index + 1 != len(samples):
                    return "extra-samples"
                return "defer-transient" if case["cause"] in TRANSIENT else "defer-local"
            stable = current
        previous = generation
        last = sample
    return "waiting"


def protective_stop_detail(task):
    """Explain a verified refusal without copying a private exception or error text."""
    if task.get("terminal") is not True or task.get("return") is True:
        return ""
    isolation = task.get("failure_isolation")
    if isinstance(isolation, dict) and isolation.get("action") == "stop_all":
        if isolation.get("task") != task.get("selected_task"):
            return ""
        reason = isolation.get("cause")
        if reason == "uncertain-dispatch":
            return "输入结果待核实，未自动重试"
        if reason == "invalid-recovery":
            return "恢复记录不完整，无法确认能否继续"
        if isolation.get("error"):
            return "无法确认报错任务已停用"
        attempts, distinct = isolation.get("attempts"), isolation.get("distinct")
        if (_number(attempts, ATTEMPTS) and isolation.get("window_seconds") == WINDOW):
            if _number(distinct, MAX_TASKS):
                return f"30 分钟内已有 {distinct} 个任务达到失败阈值"
            if distinct is None and (reason == "SemanticSnapshotStale" or (
                    isinstance(reason, str) and reason in TRANSIENT)):
                return f"30 分钟内连续 {attempts} 次无法稳定读取游戏状态"
            if _number(distinct, 1) and distinct < MAX_TASKS:
                return f"任务连续失败 {attempts} 次，未开启单任务隔离"
        return ""
    case, error = task.get("recovery"), task.get("native_error")
    if (not task.get("exception") or not isinstance(case, dict) or not isinstance(error, dict)
            or case.get("schema") != SCHEMA or case.get("command") != task.get("command")
            or case.get("task") != task.get("selected_task") or not task_matches(case.get("task"), case.get("command"))
            or not isinstance(case.get("cause"), str) or case["cause"] != error.get("type")):
        return ""
    decision = case.get("decision")
    if not isinstance(decision, str) or decision != evaluate(case):
        return ""
    if decision == "effect-unverified":
        if case.get("uncertain") is True:
            return "输入结果待核实，未自动重试"
        if case.get("pending") is True:
            return "存在未完成的交易记录，未重复提交"
        return "操作结果待核实，未自动重试"
    return {
        "stopping": "已请求停止，当前任务在退出前发生异常",
        "disabled": "错误处理未启用或任务归属已变化",
        "unclassified": "无法确认异常仅影响当前任务",
        "probe-failed": "无法连续读取完整的游戏页面",
        "unsafe-surface": "当前页面或遮挡状态未核实",
        "unsafe-frame": "游戏进程、输入记录或页面数据不一致",
        "generation-regressed": "游戏帧号倒退，未沿用上次的操作",
        "waiting": "未取得两个连续稳定的新帧",
    }.get(decision, "")


def task_fault_detail(task):
    """A short public label from typed evidence, never arbitrary exception text or paths."""
    case, step = task.get("recovery"), task.get("recovery_step")
    if (not isinstance(case, dict) or case.get("decision") != "defer-local"
            or "boundary" not in case or not isinstance(step, dict)
            or step.get("isolate") is not True or not _number(step.get("attempts"), 1)
            or not isinstance(case.get("cause"), str) or case["cause"] not in TASK_ERRORS | LOCAL_READS
            or case.get("task") != task.get("selected_task") or case.get("command") != task.get("command")
            or evaluate(case) != "defer-local"):
        return ""
    labels = {"native": "任务脚本", "adapter": "任务适配", "oracle": "游戏状态校验"}
    detail = f"{labels[case['boundary']['origin']]}异常（{case['cause']}），连续失败 {step['attempts']} 次"
    if "assist" in case["boundary"]:
        detail += f"，已核对 {case['units']} 场支援结算及剩余次数"
    elif "exercise" in case["boundary"]:
        spent = case["boundary"]["exercise"]["spent"]
        detail += f"，已核对演习结算 {spent} 场，剩余 {case['samples'][-1]['rival']['remaining']} 次"
    elif "main_cancel" in case["boundary"]:
        detail += "，出击前已取消编队并核实原章节，未出击"
    elif "dock_entry" in case["boundary"] and case["samples"][-1].get("dock"):
        detail += "，已核实船坞列表，未选择舰船"
    return detail


def escalation(attempts, distinct, *, isolate):
    """No settings are written by the decision function."""
    if attempts < ATTEMPTS:
        return "defer"
    if not isolate or distinct >= MAX_TASKS:
        return "stop_all"
    return "isolate"
