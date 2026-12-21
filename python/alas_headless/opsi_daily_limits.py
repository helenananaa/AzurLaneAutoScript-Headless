"""Operator limits for opt-in native Operation Siren tasks, independent of timers."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from datetime import date
import json
import os
from pathlib import Path
import re


PURCHASE_TASKS = frozenset(("opsi_shop", "opsi_voucher", "opsi_archive", "opsi_daily"))


@dataclass(frozen=True)
class OpsiDailyLimits:
    meowfficer_cycles: int
    hazard_battle_starts: int
    min_farming_ap: int
    beacon_battles: int
    daily_purchases: tuple[str, ...]
    abyssal_cycles: int = 0
    abyssal_loggers: int = 0
    stronghold_cycles: int = 0
    month_boss_cycles: int = 0
    obscure_cycles: int = 0

    @classmethod
    def parse(cls, value: str) -> OpsiDailyLimits:
        data = json.loads(value)
        if isinstance(data, dict):
            data.setdefault("abyssal_cycles", 0)
            data.setdefault("abyssal_loggers", 0)
            data.setdefault("stronghold_cycles", 0)
            data.setdefault("month_boss_cycles", 0)
            data.setdefault("obscure_cycles", 0)
        if not isinstance(data, dict) or set(data) != set(cls.__annotations__):
            raise ValueError("invalid Operation Siren daily limit fields")
        for key, low, high in (("meowfficer_cycles", 1, 1), ("hazard_battle_starts", 1, 10),
                               ("min_farming_ap", 70, 200), ("beacon_battles", 1, 2),
                               ("abyssal_cycles", 0, 1), ("abyssal_loggers", 0, 1),
                               ("stronghold_cycles", 0, 1), ("month_boss_cycles", 0, 1),
                               ("obscure_cycles", 0, 1)):
            if type(data[key]) is not int or not low <= data[key] <= high:
                raise ValueError(f"{key} must be an integer from {low} to {high}")
        tasks = data["daily_purchases"]
        if (not isinstance(tasks, list) or not all(isinstance(t, str) for t in tasks)
                or not set(tasks) <= PURCHASE_TASKS or len(tasks) != len(set(tasks))):
            raise ValueError("invalid Operation Siren purchase tasks")
        if data["abyssal_loggers"] > data["abyssal_cycles"]:
            raise ValueError("abyssal loggers require a bounded abyssal cycle")
        return cls(**dict(data, daily_purchases=tuple(tasks)))

    def validate_native(self, root: Path, config: dict, budgets: dict) -> None:
        # Don't silently run the old unbounded loops with a new bundle.
        required = [
            ("os/tasks/meowfficer_farming.py", {"meowfficer_cycles"}),
            ("os/tasks/hazard_leveling.py", {"opsi_limits"}),
            ("os/tasks/explore.py", {"opsi_limits"}),
            ("os/map.py", {"hazard_battle_starts", "OpsiAshBeacon.OpsiAshBeacon.EnsureFullyCollected"}),
            ("os_handler/action_point.py", {"min_farming_ap"}),
            ("os_ash/meta.py", {"beacon_battles"}),
        ]
        if ("opsi_daily" in self.daily_purchases or self.abyssal_cycles
                or self.stronghold_cycles or self.month_boss_cycles or self.obscure_cycles):
            if config.get("Alas", {}).get("Emulator", {}).get("PackageName") != "com.bilibili.azurlane":
                raise ValueError("survey and managed special zones require the CN client")
        if self.obscure_cycles:
            required.extend([
                ("os/tasks/obscure.py", {"obscure_cycles", "operation_siren_retained_obscure"}),
                ("os/map.py", {"OpsiObscure", "operation_siren_retained_obscure"}),
                ("os_handler/storage.py", {"click_operation_siren_obscure_coordinate",
                                           "verify_operation_siren_obscure_entry"}),
            ])
            panel = config.get("OpsiObscure", {})
            fleet = panel.get("OpsiFleet", {})
            if (panel.get("OpsiObscure", {}).get("ForceRun") is not False
                    or fleet.get("Submarine") is not False or type(fleet.get("Fleet")) is not int
                    or fleet["Fleet"] not in (1, 2, 3, 4)
                    or config.get("OpsiGeneral", {}).get("OpsiGeneral", {}).get("UseLogger") is not False):
                raise ValueError("managed obscure runs require a single fleet without submarines, forced runs or loggers")
        if self.month_boss_cycles:
            required.extend([
                ("os/tasks/month_boss.py", {"month_boss_cycles", "opsi_month_boss_granted",
                                            "operation_siren_month_boss_mission"}),
                ("os/fleet.py", {"semantic_prepare_month_boss", "semantic_month_boss_rewards",
                                 "click_operation_siren_month_waypoint", "exit_portal"}),
            ])
            panel = config.get("OpsiMonthBoss", {})
            settings = panel.get("OpsiMonthBoss", {})
            if (settings.get("Mode") != "normal" or settings.get("CheckAdaptability") is not True
                    or settings.get("ForceRun") is not False):
                raise ValueError("managed Arbiter requires normal mode with adaptability checks and no forced runs")
            self._check_fleet_order(panel, "Arbiter")
            if int(budgets.get("ALAS_SEMANTIC_OPSI_ACTION_POINT_USE_BUDGET", "0")):
                raise ValueError("managed Arbiter requires zero global action point budget")
        if self.stronghold_cycles:
            required.extend([
                ("os/tasks/stronghold.py", {"stronghold_cycles", "operation_siren_select_stronghold",
                                            "operation_siren_finish_stronghold", "opsi_stronghold_granted"}),
                ("os/map.py", {"OpsiStronghold", "operation_siren_stronghold_room"}),
                ("os/globe_operation.py", {"stronghold_cycles", "OpsiStronghold"}),
            ])
            panel = config.get("OpsiStronghold", {})
            if panel.get("OpsiStronghold", {}).get("ForceRun") is not False:
                raise ValueError("disable forced stronghold runs")
            self._check_fleet_order(panel, "stronghold")
            if int(budgets.get("ALAS_SEMANTIC_OPSI_ACTION_POINT_USE_BUDGET", "0")):
                raise ValueError("managed stronghold requires zero global action point budget")
        if "opsi_daily" in self.daily_purchases:
            required.append(("os_handler/mission.py", {"operation_siren_survey_available",
                                                       "verify_operation_siren_survey"}))
        if self.abyssal_cycles:
            required.extend([
                ("os/tasks/abyssal.py", {"abyssal_cycles", "abyssal_loggers"}),
                ("os/map.py", {"OpsiAbyssal", "operation_siren_retained_abyssal"}),
                ("os/fleet.py", {"previous_question"}),
                ("os_handler/storage.py", {"click_operation_siren_abyssal_coordinate",
                                           "verify_operation_siren_abyssal_entry"}),
            ])
            panel = config.get("OpsiAbyssal", {})
            self._check_fleet_order(panel, "abyssal")
            if (panel.get("OpsiAbyssal", {}).get("ForceRun") is not False
                    or config.get("OpsiGeneral", {}).get("OpsiGeneral", {}).get("UseLogger") is not False):
                raise ValueError("disable forced abyssal runs, submarine calls and global logger use")
        if self.abyssal_cycles or self.obscure_cycles:
            for kind in ("COORDINATE_CHECKOUT", "ACTION_POINT_USE"):
                if int(budgets.get(f"ALAS_SEMANTIC_OPSI_{kind}_BUDGET", "0")):
                    raise ValueError("managed special zones require zero global coordinate and action point budgets")
        for relative, fields in required:
            path = root / "module" / relative
            if not path.is_file():
                raise ValueError(f"Install the daily OpSi limits patch before running {relative}")
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            names = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
            names.update(node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)
                         and isinstance(node.value, str))
            if not fields <= names:
                raise ValueError(f"Install the daily OpSi limits patch before running {relative}")
        if int(budgets.get("ALAS_SEMANTIC_SHOP_PURCHASE_BUDGET", "0")):
            raise ValueError("daily OpSi purchases require a zero global shop budget")
        beacon = config.get("OpsiAshBeacon", {}).get("OpsiAshBeacon", {})
        if (beacon.get("RequestAssist") is not False or beacon.get("OneHitMode") is not False
                or beacon.get("DossierAutoAttackMode") is not False or beacon.get("AttackMode") != "current"):
            raise ValueError("use current beacons with RequestAssist, OneHitMode and DossierAutoAttackMode disabled")
        if config.get("OpsiGeneral", {}).get("OpsiGeneral", {}).get("BuyActionPointLimit") != 0:
            raise ValueError("disable oil purchases of action points for managed OpSi")

    @staticmethod
    def _check_fleet_order(panel: dict, task: str) -> None:
        value = panel.get("OpsiFleetFilter", {}).get("Filter", "")
        if not isinstance(value, str) or not re.fullmatch(r"\s*Fleet-[1-4](?:\s*>\s*Fleet-[1-4])*\s*", value):
            raise ValueError(f"managed {task} requires a fleet order without submarine calls")
        fleets = [item.strip() for item in value.split(">")]
        if len(fleets) != len(set(fleets)):
            raise ValueError(f"managed {task} fleets must be unique")

    def reserve_purchase(self, directory: Path, command: str, day: date) -> int:
        """One grant per native task and local date, including after a crash.

        Reserve before task entry. A skipped or uncertain purchase does not
        re-arm the task when ALAS calls it again or the operator restarts.
        """
        if command not in self.daily_purchases:
            return 0
        return self._reserve(directory, command, day)

    def reserve_abyssal(self, directory: Path, command: str, day: date) -> int:
        """At most one checkout, plus an optional unopened logger, in the selected daily task."""
        if command != "opsi_abyssal" or not self.abyssal_cycles:
            return 0
        return self._reserve(directory, command, day) * (1 + self.abyssal_loggers)

    def reserve_stronghold(self, directory: Path, command: str, day: date) -> bool:
        """A retained room can finish even if its original entry used today's slot."""
        return bool(command == "opsi_stronghold" and self.stronghold_cycles
                    and self._reserve(directory, command, day))

    def reserve_month_boss(self, directory: Path, command: str, day: date) -> bool:
        return bool(command == "opsi_month_boss" and self.month_boss_cycles
                    and self._reserve(directory, command, day))

    def reserve_obscure(self, directory: Path, command: str, day: date) -> int:
        if command != "opsi_obscure" or not self.obscure_cycles:
            return 0
        return self._reserve(directory, command, day)

    @staticmethod
    def _reserve(directory: Path, command: str, day: date) -> int:
        directory.mkdir(parents=True, exist_ok=True)
        marker = directory / f"{day.isoformat()}-{command}.json"
        try:
            with marker.open("x", encoding="utf-8") as stream:
                json.dump({"date": day.isoformat(), "command": command, "grant": 1}, stream)
                stream.flush()
                os.fsync(stream.fileno())
        except FileExistsError:
            return 0
        return 1

    def accepts(self, command: str, name: str, price: int, currency: str, *, en: bool = False) -> bool:
        if command not in self.daily_purchases or type(price) is not int:
            return False
        if command == "opsi_daily":
            return not en and (name, price, currency) == ("LoggerAbyssal", 50, "SpecialExchangeTicket")
        if command == "opsi_shop":
            if en:
                return currency == "SpecialExchangeTicket" and (name, price) in (
                    ("DevelopmentMaterialT1", 1), ("DevelopmentMaterialT2", 5), ("DevelopmentMaterialT3", 20))
            return (name, price, currency) == ("DevelopmentMaterialT3", 1, "SpecialExchangeTicket")
        if command == "opsi_voucher":
            return (name, price, currency) == ("HECombatPlan", 100, "Voucher")
        archive = r"LoggerArchiveT(?:[1-9]|10)" if en else r"LoggerArchiveT(?:[2-9]|10)"
        return (command == "opsi_archive" and currency == "Voucher" and price == 800
                and isinstance(name, str) and re.fullmatch(archive, name) is not None)
