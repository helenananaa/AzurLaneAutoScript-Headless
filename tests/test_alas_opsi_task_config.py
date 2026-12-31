import ast
import re
import unittest
from itertools import product
from pathlib import Path

from alas_headless.alas_opsi_task_config_contract import (
    OPSI_ASH_BEACON_ATTACK_MODES,
    OPSI_HAZARD1_TARGET_ZONES,
    OPSI_FLEET_INDEXES,
    OPSI_MEOWFFICER_HAZARD_LEVELS,
    OPSI_MONTH_BOSS_MODES,
    validate_alas_opsi_daily_config,
    validate_alas_opsi_action_point_purchase,
    validate_alas_opsi_ash_beacon_attack_mode,
    validate_alas_opsi_ash_beacon_dossier_auto_attack,
    validate_alas_opsi_ash_beacon_one_hit_mode,
    validate_alas_opsi_ash_beacon_request_assist,
    validate_alas_opsi_ash_assist_tier,
    validate_alas_opsi_ash_beacon_ensure_fully_collected,
    validate_alas_opsi_akashi_filter,
    validate_alas_opsi_shop_custom_filter,
    validate_alas_opsi_shop_filter,
    validate_alas_opsi_shop_preset,
    validate_alas_opsi_voucher_filter,
    validate_alas_opsi_delay_task_config,
    validate_alas_opsi_explore_config,
    validate_alas_opsi_explore_last_zone,
    validate_alas_opsi_fleet_selection,
    validate_alas_opsi_fleet_filter,
    validate_alas_opsi_hazard1_config,
    validate_alas_opsi_meowfficer_config,
    validate_alas_opsi_month_boss_config,
    validate_alas_opsi_order,
    validate_alas_opsi_obscure_config,
    validate_alas_opsi_repair_config,
    validate_alas_opsi_rescan_config,
    validate_alas_opsi_storage_config,
)
from alas_headless.alas_opsi_task_config_replay import verify_opsi_task_config
from alas_headless.semantic_oracle import SemanticGateClosed
from tests.alas_test_source import patched_alas_root


ROOT = Path(__file__).resolve().parents[1]


class AlasOpsiTaskConfigTests(unittest.TestCase):
    def test_single_trailing_fleet_separator_on_import(self):
        for separator in ">＞﹥›˃ᐳ❯":
            for prefix in ("Fleet-1", "Fleet-1>Fleet-2 > Fleet-4 > Fleet-3", "Fleet－2 ＞ CallSubmarine"):
                for allow_empty in (False, True):
                    self.assertEqual(validate_alas_opsi_fleet_filter(
                        value=prefix + " " + separator + "\n\t", allow_empty=allow_empty), prefix)
        for value in (">", " ＞ ", "Fleet-1 >>", "> Fleet-1", "Fleet-1 ＞ > Fleet-2", "unknown >"):
            for allow_empty in (False, True):
                with self.assertRaises(SemanticGateClosed):
                    validate_alas_opsi_fleet_filter(value=value, allow_empty=allow_empty)

    def test_exact_live_tree_replay_when_available(self):
        source_root = patched_alas_root()
        if not source_root.joinpath("module/os/tasks/month_boss.py").is_file():
            self.skipTest("local pinned/patched ALAS verification tree is unavailable")
        daily_source = source_root.joinpath("module/os/tasks/daily.py").read_text(
            encoding="utf-8"
        )
        scheduler_source = source_root.joinpath("module/config/config.py").read_text(
            encoding="utf-8"
        )
        if (
            "OpsiDaily_DoMission" not in daily_source
            or "OpsiMonthBoss.ForceRun" not in scheduler_source
        ):
            self.skipTest("local patched ALAS tree predates current Opsi contract")
        result = verify_opsi_task_config(source_root)
        self.assertTrue(result["passed"])
        self.assertEqual(result["field_count"], 31)
        self.assertEqual(result["accepted_case_count"], 170)
        self.assertEqual(result["invalid_case_count"], 246)
        self.assertEqual(result["zero_runtime_consumers"], {})
        self.assertEqual(result["mutation_budget"], 0)
        self.assertFalse(result["android_input_injected"])
        self.assertEqual(
            result["validated_runtime_boundaries"],
            {
                "OpsiFleet.Fleet": "OSFleet.fleet_set",
                "OpsiFleet.Submarine": "MapOrderHandler.os_order_execute",
                "OpsiMeowfficerFarming.ActionPointPreserve": (
                    "OpsiMeowfficerFarming.os_meowfficer_farming"
                ),
                "OpsiMeowfficerFarming.TargetZone": (
                    "ZoneManager.name_to_zone -> "
                    "OpsiMeowfficerFarming.os_meowfficer_farming"
                ),
                "OpsiGeneral.UseLogger": "StorageHandler.storage_get_next_item",
                "OpsiGeneral.BuyActionPointLimit": (
                    "ActionPointHandler.action_point_buy"
                ),
                "OpsiGeneral.OilLimit": "ActionPointHandler.action_point_buy",
                "OpsiGeneral.RepairThreshold": "OSMap.handle_fleet_repair",
                "OpsiGeneral.DoRandomMapEvent": "OSMap.run_auto_search",
                "OpsiGeneral.AkashiShopFilter": (
                    "Selector.items_filter_in_akashi_shop"
                ),
                "OpsiShop.PresetFilter": "Selector.items_filter_in_os_shop",
                "OpsiShop.CustomFilter": "Selector.items_filter_in_os_shop",
                "OpsiVoucher.Filter": "VoucherShop.shop_filter",
                "OpsiExplore.LastZone": "OpsiExplore._os_explore",
                "OpsiAshAssist.Tier": "AshBeaconAssist._ensure_meta_level",
                "OpsiAshBeacon.AttackMode": "OpsiAshBeacon._begin_meta",
                "OpsiAshBeacon.OneHitMode": (
                    "OpsiAshBeacon._satisfy_attack_condition + "
                    "OpsiAshBeacon._pre_attack"
                ),
                "OpsiAshBeacon.RequestAssist": "OpsiAshBeacon._pre_attack",
                "OpsiAshBeacon.DossierAutoAttackMode": (
                    "OpsiAshBeacon._pre_attack"
                ),
                "OpsiFleetFilter.Filter": (
                    "OSFleet.parse_fleet_filter + AzurLaneConfig.opsi_task_delay"
                ),
                "OpsiAshBeacon.EnsureFullyCollected": (
                    "OpsiHazard1Leveling.os_hazard1_leveling + "
                    "OpsiMeowfficerFarming.os_meowfficer_farming"
                ),
            },
        )

    def test_valid_values_are_classified(self):
        for attack_mode in OPSI_ASH_BEACON_ATTACK_MODES:
            self.assertEqual(
                validate_alas_opsi_ash_beacon_attack_mode(
                    attack_mode=attack_mode,
                ),
                attack_mode,
            )
        for validator, keyword in (
            (validate_alas_opsi_ash_beacon_one_hit_mode, "one_hit_mode"),
            (validate_alas_opsi_ash_beacon_request_assist, "request_assist"),
            (
                validate_alas_opsi_ash_beacon_dossier_auto_attack,
                "dossier_auto_attack",
            ),
        ):
            for value in (False, True):
                self.assertEqual(validator(**{keyword: value}), value)
        for value in (False, True):
            self.assertEqual(
                validate_alas_opsi_ash_beacon_ensure_fully_collected(
                    ensure_fully_collected=value,
                ),
                value,
            )
        for value in (
            "Fleet-4 > CallSubmarine > Fleet-2 > Fleet-3 > Fleet-1",
            "Fleet4 > Fleet2",
            "Fleet－2 ＞ CallSubmarine",
            "Fleet-1 > Fleet1 > Fleet-2",
            "Fleet-9",
            "CallSubmarine",
        ):
            self.assertEqual(validate_alas_opsi_fleet_filter(value=value), value)
        self.assertEqual(
            validate_alas_opsi_fleet_filter(value="", allow_empty=True),
            "",
        )
        for tier in (-1, 0, 1, 15, 16):
            self.assertEqual(
                validate_alas_opsi_ash_assist_tier(tier=tier),
                tier,
            )
        for mode in OPSI_MONTH_BOSS_MODES:
            for check in (False, True):
                for force in (False, True):
                    snapshot = validate_alas_opsi_month_boss_config(
                        mode=mode,
                        check_adaptability=check,
                        force_run=force,
                    )
                    self.assertEqual(
                        (
                            snapshot.mode,
                            snapshot.check_adaptability,
                            snapshot.force_run,
                        ),
                        (mode, check, force),
                    )
        for force in (False, True):
            self.assertEqual(
                validate_alas_opsi_obscure_config(force_run=force).force_run,
                force,
            )
        for do_mission, use_tuning_sample in product((False, True), repeat=2):
            snapshot = validate_alas_opsi_daily_config(
                do_mission=do_mission,
                use_tuning_sample=use_tuning_sample,
            )
            self.assertEqual(snapshot.do_mission, do_mission)
            self.assertEqual(snapshot.use_tuning_sample, use_tuning_sample)
        for target_zone in OPSI_HAZARD1_TARGET_ZONES:
            self.assertEqual(
                validate_alas_opsi_hazard1_config(
                    target_zone=target_zone
                ).target_zone,
                target_zone,
            )
        for hazard_level in OPSI_MEOWFFICER_HAZARD_LEVELS:
            self.assertEqual(
                validate_alas_opsi_meowfficer_config(
                    action_point_preserve=1000,
                    hazard_level=hazard_level,
                    target_zone=0,
                ).hazard_level,
                hazard_level,
            )
        for action_point_preserve in (0, 1000, 2500):
            self.assertEqual(
                validate_alas_opsi_meowfficer_config(
                    action_point_preserve=action_point_preserve,
                    hazard_level=5,
                    target_zone=0,
                ).action_point_preserve,
                action_point_preserve,
            )
        for target_zone in (
            0,
            51,
            "51",
            "东南洋脊A",
            "Southeast Ocean Ridge A",
            "南東海嶺A",
            "東南洋脊A",
        ):
            self.assertEqual(
                validate_alas_opsi_meowfficer_config(
                    action_point_preserve=1000,
                    hazard_level=5,
                    target_zone=target_zone,
                ).target_zone,
                target_zone,
            )
        fields = (
            "explore_force_run",
            "obscure_force_run",
            "abyssal_force_run",
            "stronghold_force_run",
            "month_boss_force_run",
            "special_radar",
        )
        for values in product((False, True), repeat=6):
            kwargs = dict(zip(fields, values, strict=True))
            snapshot = validate_alas_opsi_delay_task_config(**kwargs)
            self.assertEqual(
                snapshot.force_run,
                any(values[:5]),
            )
            self.assertEqual(snapshot.special_radar, values[5])
            self.assertEqual(
                validate_alas_opsi_explore_config(
                    special_radar=values[5]
                ).special_radar,
                values[5],
            )
        for fleet in OPSI_FLEET_INDEXES:
            self.assertEqual(
                validate_alas_opsi_fleet_selection(fleet=fleet).fleet,
                fleet,
            )
        for recon_scan, submarine_call in product((False, True), repeat=2):
            snapshot = validate_alas_opsi_order(
                recon_scan=recon_scan,
                submarine_call=submarine_call,
            )
            self.assertEqual(
                (snapshot.recon_scan, snapshot.submarine_call),
                (recon_scan, submarine_call),
            )
        for use_logger in (False, True):
            self.assertEqual(
                validate_alas_opsi_storage_config(
                    use_logger=use_logger
                ).use_logger,
                use_logger,
            )
        for buy_limit, oil_limit in product(range(6), (0, 1000, 50_000)):
            snapshot = validate_alas_opsi_action_point_purchase(
                buy_limit=buy_limit,
                oil_limit=oil_limit,
            )
            self.assertEqual((snapshot.buy_limit, snapshot.oil_limit), (buy_limit, oil_limit))
        for threshold in (-1, 0, 0.4, 1):
            self.assertEqual(
                validate_alas_opsi_repair_config(
                    threshold=threshold
                ).threshold,
                float(threshold),
            )
        for do_random_map_event in (False, True):
            self.assertEqual(
                validate_alas_opsi_rescan_config(
                    do_random_map_event=do_random_map_event
                ).do_random_map_event,
                do_random_map_event,
            )
        filter_contract = type(
            "FilterContract",
            (),
            {
                "regex": re.compile(
                    r"^(actionpoint|purplecoins|logger)(abyssal)?(t[1-6])?$",
                    re.IGNORECASE,
                )
            },
        )()
        for parser in (
            "ActionPoint",
            "ActionPoint > PurpleCoins",
            "ActionPoint ＞ PurpleCoins",
            "LoggerAbyssalT6",
        ):
            self.assertEqual(
                validate_alas_opsi_akashi_filter(filter_contract, parser),
                parser,
            )
        explore_zones = {
            0: 0,
            22: 22,
            "22": 22,
            "NA Ocean SW Sector B": 22,
        }
        resolver = lambda value: type(
            "Zone",
            (),
            {"zone_id": explore_zones[value]},
        )()
        for value in explore_zones:
            self.assertEqual(
                validate_alas_opsi_explore_last_zone(
                    value=value,
                    order=(22, 51),
                    resolver=resolver,
                ),
                explore_zones[value],
            )
        presets = {
            name: "ActionPoint > PurpleCoins"
            for name in ("max_benefit", "max_benefit_meta", "no_meta", "all")
        }
        for preset in (*presets, "custom"):
            self.assertEqual(
                validate_alas_opsi_shop_preset(presets, preset),
                preset,
            )
        for custom_filter in ("", "ActionPoint > PurpleCoins"):
            self.assertEqual(
                validate_alas_opsi_shop_custom_filter(custom_filter),
                custom_filter,
            )
        self.assertEqual(
            validate_alas_opsi_shop_filter(filter_contract, "ActionPoint"),
            "ActionPoint",
        )
        voucher_contract = type(
            "VoucherFilterContract",
            (),
            {
                "regex": re.compile(
                    r"^(coin|fragment|logger)(abyssal|obscure)?(t[1-6])?$",
                    re.IGNORECASE,
                )
            },
        )()
        for parser in (
            "",
            "Coin",
            "Coin > Fragment",
            "LoggerAbyssal > LoggerObscure",
            "Coin ＞ Fragment",
        ):
            self.assertEqual(
                validate_alas_opsi_voucher_filter(voucher_contract, parser),
                parser,
            )

    def test_invalid_values_fail_closed(self):
        for value in ("", "dossier", None, True, 0, [], {}):
            with self.subTest(field="opsi_ash_beacon_attack_mode", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_ash_beacon_attack_mode(attack_mode=value)
        for validator, keyword, field in (
            (
                validate_alas_opsi_ash_beacon_one_hit_mode,
                "one_hit_mode",
                "opsi_ash_beacon_one_hit",
            ),
            (
                validate_alas_opsi_ash_beacon_request_assist,
                "request_assist",
                "opsi_ash_beacon_request_assist",
            ),
            (
                validate_alas_opsi_ash_beacon_dossier_auto_attack,
                "dossier_auto_attack",
                "opsi_ash_beacon_dossier_auto_attack",
            ),
        ):
            for value in ("true", None, 0, 1, [], {}):
                with self.subTest(field=field, value=value), self.assertRaises(
                    SemanticGateClosed
                ):
                    validator(**{keyword: value})
        for value in (0, 1, "true", None, [], {}):
            with self.subTest(field="opsi_ash_beacon_ensure", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_ash_beacon_ensure_fully_collected(
                    ensure_fully_collected=value,
                )
        for value in ("", "Fleet-1 >> Fleet-2", "unknown", None, True, 1, [], {}):
            with self.subTest(field="opsi_fleet_filter", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_fleet_filter(value=value)
        for value in (None, True, False, "15", 15.0, [], {}):
            with self.subTest(field="opsi_ash_assist_tier", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_ash_assist_tier(tier=value)
        for mode in ("", "hard", None, 0, True, [], {}):
            with self.subTest(mode=mode), self.assertRaises(SemanticGateClosed):
                validate_alas_opsi_month_boss_config(
                    mode=mode, check_adaptability=True
                )
        for value in (0, 1, "true", None, [], {}):
            with self.subTest(field="check", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_month_boss_config(
                    mode="normal", check_adaptability=value
                )
            with self.subTest(field="force", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_obscure_config(force_run=value)
            with self.subTest(field="month_force", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_month_boss_config(
                    mode="normal",
                    check_adaptability=True,
                    force_run=value,
                )
            with self.subTest(field="daily_tuning", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_daily_config(
                    do_mission=True, use_tuning_sample=value
                )
            with self.subTest(field="daily_mission", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_daily_config(
                    do_mission=value, use_tuning_sample=True
                )
        for value in (-1, 1, 23, 45, None, True, "22", 22.0, [], {}):
            with self.subTest(field="hazard_target", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_hazard1_config(target_zone=value)
        for value in (0, 1, 2, 7, 9, 11, None, True, "5", 5.0, [], {}):
            with self.subTest(field="meow_hazard", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_meowfficer_config(
                    action_point_preserve=1000,
                    hazard_level=value,
                    target_zone=0,
                )
        for value in (-1, None, True, False, "1000", 1000.0, [], {}):
            with self.subTest(field="meow_preserve", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_meowfficer_config(
                    action_point_preserve=value,
                    hazard_level=5,
                    target_zone=0,
                )
        for value in (-1, "", "   ", None, True, False, 51.0, [], {}):
            with self.subTest(field="meow_target", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_meowfficer_config(
                    action_point_preserve=1000,
                    hazard_level=5,
                    target_zone=value,
                )
        fields = (
            "explore_force_run",
            "obscure_force_run",
            "abyssal_force_run",
            "stronghold_force_run",
            "month_boss_force_run",
            "special_radar",
        )
        for value in (0, 1, "true", None, [], {}):
            for field in fields:
                kwargs = {name: False for name in fields}
                kwargs[field] = value
                with self.subTest(field=field, value=value), self.assertRaises(
                    SemanticGateClosed
                ):
                    validate_alas_opsi_delay_task_config(**kwargs)
        for value in (-1, 0, 5, None, True, False, "1", 1.0, [], {}):
            with self.subTest(field="fleet", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_fleet_selection(fleet=value)
        for value in (0, 1, "true", None, [], {}):
            for field in ("recon_scan", "submarine_call"):
                kwargs = {"recon_scan": False, "submarine_call": False}
                kwargs[field] = value
                with self.subTest(field=field, value=value), self.assertRaises(
                    SemanticGateClosed
                ):
                    validate_alas_opsi_order(**kwargs)
            with self.subTest(field="use_logger", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_storage_config(use_logger=value)
        for value in (-1, 6, None, True, False, "1", 1.0, [], {}):
            with self.subTest(field="buy_limit", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_action_point_purchase(
                    buy_limit=value,
                    oil_limit=1000,
                )
        for value in (-1, None, True, False, "1000", 1000.0, [], {}):
            with self.subTest(field="oil_limit", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_action_point_purchase(
                    buy_limit=0,
                    oil_limit=value,
                )
        for value in (1.1, float("nan"), float("inf"), float("-inf"), None, True, False, "0.4", [], {}):
            with self.subTest(field="repair_threshold", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_repair_config(threshold=value)
        for value in (0, 1, "true", None, [], {}):
            with self.subTest(field="do_random_map_event", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_rescan_config(do_random_map_event=value)
        filter_contract = type(
            "FilterContract",
            (),
            {"regex": re.compile(r"^actionpoint$", re.IGNORECASE)},
        )()
        for value in ("ActionPoint > invalid", "ActionPoint >", None, True, 1, [], {}):
            with self.subTest(field="akashi_filter", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_akashi_filter(filter_contract, value)
        presets = {"max_benefit": "ActionPoint"}
        for value in ("", "unknown", None, 0, True, [], {}):
            with self.subTest(field="opsi_shop_preset", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_shop_preset(presets, value)
        for value in (None, 0, True, [], {}):
            with self.subTest(field="opsi_shop_custom", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_shop_custom_filter(value)
        for value in ("ActionPoint >", "unknown"):
            with self.subTest(field="opsi_shop_filter", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_shop_filter(filter_contract, value)
        voucher_contract = type(
            "VoucherFilterContract",
            (),
            {"regex": re.compile(r"^(coin|fragment)$", re.IGNORECASE)},
        )()
        for value in ("Coin > unknown", "Coin >", None, True, 1, [], {}):
            with self.subTest(field="opsi_voucher_filter", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_voucher_filter(voucher_contract, value)
        resolver = lambda value: type("Zone", (), {"zone_id": int(value)})()
        for value in (None, True, "", "missing zone", 44):
            with self.subTest(field="opsi_explore_last_zone", value=value), self.assertRaises(
                SemanticGateClosed
            ):
                validate_alas_opsi_explore_last_zone(
                    value=value,
                    order=(22, 51),
                    resolver=resolver,
                )

    def test_patch_gates_original_task_entries(self):
        patch = ROOT.joinpath(
            "integration/alas/series/opsi/tasks.patch"
        ).read_text(encoding="utf-8")
        series = ROOT / "integration/alas/series"
        for name in ("opsi/map", "opsi/handlers", "opsi/meta", "opsi/shop", "opsi/inventory", "base/shop"):
            patch += (series / (name + ".patch")).read_text(encoding="utf-8")
        self.assertEqual(patch.count("validate_alas_opsi_month_boss_config("), 2)
        self.assertEqual(patch.count("validate_alas_opsi_obscure_config("), 2)
        self.assertEqual(patch.count("validate_alas_opsi_daily_config("), 1)
        self.assertIn("do_mission=self.config.OpsiDaily_DoMission", patch)
        self.assertIn("if not daily_config.do_mission:", patch)
        self.assertEqual(patch.count("validate_alas_opsi_hazard1_config("), 1)
        self.assertEqual(patch.count("validate_alas_opsi_meowfficer_config("), 1)
        self.assertEqual(patch.count("validate_alas_opsi_explore_config("), 1)
        self.assertEqual(patch.count("validate_alas_opsi_fleet_selection("), 1)
        self.assertEqual(patch.count("validate_alas_opsi_order("), 1)
        self.assertEqual(patch.count("validate_alas_opsi_storage_config("), 1)
        self.assertEqual(
            patch.count("validate_alas_opsi_action_point_purchase("), 2
        )
        self.assertEqual(patch.count("validate_alas_opsi_repair_config("), 1)
        self.assertEqual(patch.count("validate_alas_opsi_rescan_config("), 1)
        self.assertEqual(patch.count("validate_alas_opsi_akashi_filter("), 1)
        self.assertEqual(patch.count("validate_alas_opsi_shop_custom_filter("), 1)
        self.assertEqual(patch.count("validate_alas_opsi_shop_filter("), 1)
        self.assertEqual(patch.count("validate_alas_opsi_shop_preset("), 1)
        self.assertEqual(patch.count("validate_alas_opsi_voucher_filter("), 1)
        self.assertEqual(patch.count("validate_alas_opsi_explore_last_zone("), 1)
        self.assertEqual(patch.count("validate_alas_opsi_ash_assist_tier("), 1)
        self.assertEqual(
            patch.count("validate_alas_opsi_ash_beacon_attack_mode("),
            1,
        )
        self.assertEqual(
            patch.count("validate_alas_opsi_ash_beacon_one_hit_mode("),
            2,
        )
        self.assertEqual(
            patch.count("validate_alas_opsi_ash_beacon_request_assist("),
            1,
        )
        self.assertEqual(
            patch.count("validate_alas_opsi_ash_beacon_dossier_auto_attack("),
            1,
        )
        self.assertEqual(patch.count("validate_alas_opsi_fleet_filter("), 1)
        self.assertEqual(
            patch.count("validate_alas_opsi_ash_beacon_ensure_fully_collected("),
            2,
        )
        scheduler_patch = ROOT.joinpath(
            "integration/alas/series/runtime/scheduler.patch"
        ).read_text(encoding="utf-8")
        self.assertEqual(
            scheduler_patch.count("validate_alas_opsi_delay_task_config("), 1
        )
        self.assertIn(
            'keys=f"{task}.OpsiMonthBoss.ForceRun"', scheduler_patch
        )
        self.assertEqual(
            scheduler_patch.count("validate_alas_opsi_fleet_filter("), 1
        )

    def test_mission_entry_patch_single_commits_and_waits_for_list(self):
        patch = ROOT.joinpath(
            "integration/alas/series/opsi/handlers.patch"
        ).read_text(encoding="utf-8")

        self.assertIn("operation_siren_mission_entry_available()", patch)
        self.assertIn("self.device.click(MISSION_ENTER)", patch)
        self.assertIn("mission_entry_committed = True", patch)
        self.assertIn("mission_entry_timer = Timer(20)", patch)
        self.assertIn("elif not mission_entry_timer.reached():", patch)
        self.assertIn(
            "operation_siren_mission_list_visible()", patch
        )
        self.assertIn(
            "if semantic_adapter is None and self.is_in_map():", patch
        )

    def test_shop_runtime_patch_owns_typed_entry_and_atomic_purchase(self):
        patch = ROOT.joinpath(
            "integration/alas/series/opsi/shop.patch"
        ).read_text(encoding="utf-8")
        self.assertIn("semantic_adapter.operation_siren_shop_items()", patch)
        patch += (ROOT / "integration/alas/series/opsi/inventory.patch").read_text(encoding="utf-8")
        patch += (ROOT / "integration/alas/series/opsi/map.patch").read_text(encoding="utf-8")
        self.assertIn("oracle.click('os/port/supply')", patch)
        self.assertIn("skip initial auto search", patch)
        self.assertIn("items = port_items(records)", patch)
        projection = (ROOT / "python/alas_headless/adapter/opsi_port_items.py").read_text(encoding="utf-8")
        self.assertIn("semantic_index=record.index", projection)
        self.assertIn("name=record.canonical_name", projection)
        self.assertNotIn("Item(synthetic", patch)
        self.assertNotIn("OS_SHOP_SEMANTIC_", patch)
        self.assertIn(
            "semantic_adapter.purchase_operation_siren_shop_item_once(",
            patch,
        )
        self.assertIn("item.price > currency", patch)
        self.assertIn("Unified OpsiShop purchase budget exhausted", patch)

    def test_sources_compile(self):
        for relative in (
            "python/alas_headless/alas_opsi_task_config_contract.py",
            "python/alas_headless/alas_opsi_task_config_replay.py",
            "scripts/python/verify_alas_opsi_task_config.py",
        ):
            ast.parse(ROOT.joinpath(relative).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
