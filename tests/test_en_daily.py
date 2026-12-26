"""Offline checks for scoped translated EN tasks."""
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import pytest

from alas_headless.adapter.en_daily import commission_names, daily_scope, validate_daily_settings, verify_hard_clear
from alas_headless.adapter.en_restart import EnRestart, restart_only_config
from alas_headless.oracle.errors import SemanticGateClosed, SemanticHardStageUnavailable
from alas_headless.oracle.transport import AdbObserverBridge


def panel(name):
    return dict(Scheduler=dict(Command=name, Enable=True),
                Daily=dict(UseDailySkip=True), BuyFurniture=dict(Enable=False),
                Meowfficer=dict(BuyAmount=0, OverflowCoins=-1, FortChoreMeowfficer=True),
                MeowfficerTrain=dict(Enable=False), Mail=dict(DeleteCollected=False),
                DataKey=dict(ForceCollect=False), SupplyPack=dict(Collect=False),
                Commission=dict(DoMajorCommission=False),
                Research=dict(UseCoin="do_not_use", UsePart="do_not_use", UseCube="do_not_use"),
                GuildLogistics=dict(Enable=False, SelectNewMission=False),
                GuildOperation=dict(Enable=True, SelectNewOperation=False, AttackBoss=False,
                                    BossFleetRecommend=False),
                Hard=dict(HardStage="12-2", HardFleet=1))


@pytest.mark.parametrize("name,group,key,value", [
    ("Daily", "Daily", "UseDailySkip", False),
    ("Dorm", "BuyFurniture", "Enable", True),
    ("Meowfficer", "Meowfficer", "BuyAmount", 1),
    ("Meowfficer", "MeowfficerTrain", "Enable", True),
    ("Meowfficer", "Meowfficer", "OverflowCoins", 0),
    ("Freebies", "SupplyPack", "Collect", True),
    ("Freebies", "Mail", "DeleteCollected", True),
    ("Freebies", "DataKey", "ForceCollect", True),
    ("Reward", "Scheduler", "Command", "Shop"),
    ("Commission", "Commission", "DoMajorCommission", True),
    ("Guild", "GuildLogistics", "Enable", True),
    ("Guild", "GuildOperation", "AttackBoss", True),
    ("Guild", "GuildOperation", "SelectNewOperation", True),
    ("Research", "Research", "UseCoin", "always_use"),
    ("Research", "Research", "UseCube", "only_no_project"),
    ("Research", "Research", "UsePart", "always_use"),
    ("Hard", "Hard", "HardStage", "11-4"),
    ("Hard", "Hard", "HardFleet", 2),
])
def test_guard_config_reloads(name, group, key, value):
    p = panel(name)
    validate_daily_settings(name, p)
    p[group][key] = value
    with pytest.raises(SemanticGateClosed):
        validate_daily_settings(name, p)


@pytest.mark.parametrize("names,key,value", [
    (["Dorm"], "DORM_FEED", 11), (["Reward"], "SHOP_PURCHASE", 1),
    (["Daily"], "EXERCISE_EXECUTE", 1), ([], "MISSION_CLAIM", 1),
    (["Exercise"], "EXERCISE_EXECUTE", 6), (["Exercise"], "EXERCISE_REFRESH", 2),
    (["Daily", "Daily"], "DAILY_EXECUTE", 1), (["Hard"], "DAILY_EXECUTE", 1),
    (["Guild"], "GUILD_EXCHANGE", 1), (["Research"], "STORAGE_DISASSEMBLE", 1),
    (["Commission"], "COMMISSION_START", 5), (["Hard"], "CAMPAIGN_SORTIE", 4),
    (["Hard"], "RETIREMENT", 1),
    (["Hard"], "CAMPAIGN_COMBAT", 1), (["Hard"], "CAMPAIGN_VIEWPORT_SWIPE", 1),
])
def test_no_grants_across_tasks(names, key, value):
    with pytest.raises(ValueError):
        daily_scope({"daily_tasks": names}, {name: panel(name) for name in names},
                    {"ALAS_SEMANTIC_" + key + "_BUDGET": str(value)})


def test_en_classifier_does_not_change_identity_or_leak_on_failure():
    class Model:
        name = "Daily Resource Extraction Ⅲ"

        def commission_name_parse(self, text):
            return "DAILY RESOURCE EXTRACTION" in text

    row = Model()
    original = Model.commission_name_parse
    with pytest.raises(RuntimeError), commission_names(Model):
        assert row.commission_name_parse(row.name)
        assert row.name == "Daily Resource Extraction Ⅲ"
        raise RuntimeError()
    assert Model.commission_name_parse is original


def test_research_fallback_cannot_start_costly_or_dismantling_project():
    from alas_headless.adapter.semantic.research import _research_start_allowed
    profile = EnRestart("serial", "Washington", "a"*40, {}, daily_tasks=frozenset({"Research"}))
    costs = (("gold", 1500, 1000),)
    with profile.bind():
        for code in ("C-153-MI", "C-185-MI", "C-038-RF"):
            assert _research_start_allowed(NS(code=code), ())
            assert not _research_start_allowed(NS(code=code), costs)
        for code in ("E-031-MI", "E-315-MI", "C-153", "C-153-MI ", "D-732-MI"):
            assert not _research_start_allowed(NS(code=code), ())
    assert _research_start_allowed(NS(code="E-031-MI"), costs)


def test_hard_requires_own_completed_stage_before_entry():
    root = "UICamera/Canvas/UIMain/LevelMainScene(Clone)/float/levels/items/Chapter_11202/main"
    reader = Mock()
    reader.campaign_stage_state.return_value = NS(button=NS(path=root))
    flag = NS(path=root + "/circle/clear_flag", active_in_hierarchy=True,
              active_and_enabled=True, sprite="clear_flag", truncated=False)
    ui = NS(image_truncated=False, skipped_count=0, images=[flag])
    reader.read_ui_state.return_value = ui
    verify_hard_clear(reader, "12-2")
    with pytest.raises(SemanticGateClosed):
        verify_hard_clear(reader, "12-4")
    ui.images.append(flag)
    with pytest.raises(SemanticGateClosed):
        verify_hard_clear(reader, "12-2")
    ui.images = [flag]
    flag.path = flag.path.replace("11202", "11201")
    with pytest.raises(SemanticHardStageUnavailable):
        verify_hard_clear(reader, "12-2")
    reader.click.assert_not_called()
    flag.path = flag.path.replace("11201", "11204")
    reader.campaign_stage_state.return_value = NS(button=NS(path=root.replace("11202", "11204")))
    ui.images = [flag]
    verify_hard_clear(reader, "12-4")


def test_daily_input_requires_same_task_and_verified_pid():
    p = EnRestart("serial", "Washington", "a"*40, {}, daily_tasks=frozenset({"Dorm"}))
    b = p.make_bridge("serial", "com.YoStarEN.AzurLane")
    b.pid = 20
    with pytest.raises(SemanticGateClosed), p.daily_command("Dorm", "dorm", panel("Dorm")):
        pytest.fail("unverified home")
    p.verified_pid = b.pid
    b.package_pid = Mock(return_value=20)
    b.foreground_component = Mock(return_value="com.YoStarEN.AzurLane/com.manjuu.azurlane.MainActivity")
    with p.daily_command("Dorm", "dorm", panel("Dorm")), patch.object(AdbObserverBridge, "tap") as send:
        with pytest.raises(SemanticGateClosed):
            b.tap(1, 2)
        with patch("alas_headless.adapter.task_lifecycle.current_semantic_task", return_value="dorm"):
            b.tap(1, 2)
            b.package_pid.return_value = 21
            with pytest.raises(SemanticGateClosed):
                b.tap(1, 2)
        send.assert_called_once()
    assert p.active_command is None


def test_config_scope_preserves_selected_tasks_only():
    cls = type("Config", (), {"config_override": lambda self: None})
    cfg = cls()
    cfg.data = {name: panel(name) for name in ("Restart", "Dorm", "Reward", "Research")}
    cfg.modified = {"Reward.Scheduler.Enable": True, "Dorm.Scheduler.NextRun": "later"}
    with restart_only_config(cls, {"Dorm"}):
        cfg.config_override()
    assert [k for k, v in cfg.data.items() if v["Scheduler"]["Enable"]] == ["Restart", "Dorm"]
    assert cfg.modified == {"Dorm.Scheduler.NextRun": "later"}


def test_dock_probe_only_accepts_two_distinct_links():
    p = EnRestart("serial", "Washington", "a"*40, {}, verify_dock=True)
    bridge = p.make_bridge("serial", "com.YoStarEN.AzurLane")
    bridge.pid = 20
    oracle = Mock()
    oracle._blocking_rules.return_value = ()
    oracle._unique.return_value = NS(point=NS(x=5, y=9), actionable=True)
    back = NS(path="OverlayCamera/Overlay/UIMain/blur_panel/adapt/top/back",
              point=NS(x=10, y=10), actionable=True)
    state = NS(generation=3, buttons=[back])
    bridge.frame = lambda: (oracle, state, None)
    with pytest.raises(SemanticGateClosed):
        bridge._check_dock_probe(10, 10)
    bridge._check_dock_probe(5, 9)
    with pytest.raises(SemanticGateClosed):
        bridge._check_dock_probe(10, 10)
    state.generation = 4
    bridge._check_dock_probe(10, 10)
    with pytest.raises(SemanticGateClosed):
        bridge._check_dock_probe(10, 10)
