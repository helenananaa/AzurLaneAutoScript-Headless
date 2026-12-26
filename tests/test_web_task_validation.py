"""Native task settings, server-specific choices and repeatable verification."""
import importlib.util
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from alas_headless.console.files import ConsoleError
from alas_headless.console.settings import Document, Schema
from alas_headless.console.task_fields import resolve_campaign_defaults
from alas_headless.task_priority import PRIORITY_PATH, STORAGE_KEY, saved

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/python/verify_alas_web_tasks.py"
CN = "com.bilibili.azurlane"
EN = "com.YoStarEN.AzurLane"


def profile(package=CN):
    meta = {
        "type": "select", "value": "campaign_main", "option_bold": ["one", "two"],
        "option_cn": ["one"], "option_en": ["two"], "option": ["one", "two"],
    }
    data = {"Alas": {"Emulator": {"PackageName": package}, "Storage": {"Storage": {"native": 1}}},
            "Event": {"Campaign": {"Event": "campaign_main"}}}
    for task in ("Main", "Event", "Restart"):
        data.setdefault(task, {})["Scheduler"] = {"Enable": True, "NextRun": "2020-01-01 00:00:00"}
    schema = Schema({"Event": {"Campaign": {"Event": meta}}}, {}, {}, {}, priority=("Restart", "Event", "Main"))
    return Document(None, schema, data, True)


@pytest.mark.parametrize(("package", "expected"), [(CN, "one"), (EN, "two")])
def test_server_placeholder_matches_loaded_value_and_keeps_explicit_choice(package, expected):
    doc = profile(package)
    assert doc.groups("Event")[0]["items"][0]["value"] == expected
    resolve_campaign_defaults(doc.data, doc.schema.args)
    assert doc.data["Event"]["Campaign"]["Event"] == expected
    doc.data["Event"]["Campaign"]["Event"] = "old_folder"
    resolve_campaign_defaults(doc.data, doc.schema.args)
    assert doc.data["Event"]["Campaign"]["Event"] == "old_folder"
    assert doc.groups("Event")[0]["items"][0]["editable"]
    doc.apply([{"path": "Event.Campaign.Event", "value": expected}])
    assert doc.data["Event"]["Campaign"]["Event"] == expected


def test_unknown_package_does_not_guess_a_server():
    doc = profile("unknown")
    resolve_campaign_defaults(doc.data, doc.schema.args)
    assert doc.data["Event"]["Campaign"]["Event"] == "campaign_main"


def test_priority_is_profile_local_atomic_and_does_not_change_waiting_times():
    doc = profile()
    doc.apply([{"path": PRIORITY_PATH, "value": "Main > Event\n# note\n> Main ＞ Restart"}])
    assert saved(doc.data) == ["Main", "Event", "Restart"]
    assert not saved(profile().data)
    with pytest.raises(ConsoleError):
        doc.apply([{"path": PRIORITY_PATH, "value": "Restart"}, {"path": "Event.Campaign.Event", "value": "two"}])
    with pytest.raises(ConsoleError):
        doc.apply([{"path": PRIORITY_PATH, "value": "missing"}])
    assert saved(doc.data) == ["Main", "Event", "Restart"]
    doc.data["Main"]["Scheduler"]["NextRun"] = "2030-01-01 00:00:00"
    tasks = doc.schema.schedule(doc.data, None, datetime(2025, 1, 1))
    assert [row["name"] for row in tasks] == ["Event", "Restart", "Main"]
    doc.apply([{"path": PRIORITY_PATH, "value": doc.priority_field()["defaultValue"]}])
    assert doc.data["Alas"]["Storage"]["Storage"] == {"native": 1}
    assert STORAGE_KEY not in doc.data["Alas"]["Storage"]["Storage"]


def test_priority_places_new_commands_next_to_their_default_neighbor():
    doc = profile()
    doc.apply([{"path": PRIORITY_PATH, "value": "Main > Restart"}])
    assert saved(doc.data) == ["Main", "Restart", "Event"]
    doc.data["NewTask"] = {"Scheduler": {"Command": "NewTask"}}
    from alas_headless.task_priority import effective
    assert effective(doc.data, ("Restart", "NewTask", "Event", "Main")) == (
        "Main", "Restart", "NewTask", "Event")


def test_per_task_report_is_complete_and_matches_pinned_series():
    from scripts.python.build_alas_patch_series import check_generated_patch

    integration = ROOT / "integration/alas"
    patch = check_generated_patch(integration / "series/series.json", integration / "0001-semantic-oracle-hooks.patch")
    data = json.loads((integration / "web-task-validation.json").read_text(encoding="utf-8"))
    assert (data["source"], data["patch"]) == (patch["upstream_commit"], patch["combined_sha256"])
    assert set(data["servers"]) == {"cn", "en"}
    for report in data["servers"].values():
        rows = report["panels"]
        assert sum(row["entry"] is not None for row in rows.values()) == report["scheduled"] == 58
        assert len(rows) == 69
        for key in ("visible", "editable", "checks"):
            assert sum(row[key] for row in rows.values()) == report[key]
        assert all(row["checks"] >= row["editable"] for row in rows.values())
    spec = importlib.util.spec_from_file_location("verification", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert (ROOT / "docs/web-task-validation.zh-CN.md").read_text(encoding="utf-8") == module.guide(data)


@pytest.mark.skipif(not os.environ.get("ALAS_V2_UPSTREAM"), reason="requires local pinned ALAS repository")
def test_every_web_setting_reaches_native_config_and_scheduler():
    result = subprocess.run([sys.executable, "-B", str(SCRIPT), "--upstream", os.environ["ALAS_V2_UPSTREAM"], "--check"],
                            cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=300)
    assert result.returncode == 0, result.stdout[-400:] + result.stderr[-1900:]
