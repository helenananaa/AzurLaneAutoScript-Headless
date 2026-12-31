"""Frame-bound ports for the CN survey, logger and daily coordinate checkouts."""

from __future__ import annotations

from dataclasses import asdict

from ...oracle.errors import SemanticGateClosed
from ..task_lifecycle import current_semantic_task
from .contracts import AlasSemanticActionDeferred


class SessionOpsiExchanges:
    def _opsi_selected_record(self, command):
        read = getattr(self, "opsi_current_record", None)
        record = read() if read else None
        if (not record or record.get("command") != command or current_semantic_task() != command
                or self.package != "com.bilibili.azurlane"):
            raise AlasSemanticActionDeferred("Operation Siren exchange has no selected CN task")
        return record

    def _opsi_exchange_frame(self):
        self.refresh_frame()
        adapter = self.open()
        adapter._package_gate()
        return adapter._require_frame_observation_oracle()

    def _survey_selected(self):
        limits = getattr(self, "opsi_limits", None)
        if limits is None:
            return (self.action_ledger.allowed("shop.purchase")
                    and self.action_ledger.remaining("shop.purchase") is None)
        return limits.accepts("opsi_daily", "LoggerAbyssal", 50, "SpecialExchangeTicket")

    def operation_siren_survey_available(self):
        if (current_semantic_task() != "opsi_daily" or not self._survey_selected()
                or not self.action_ledger.allowed("shop.purchase")):
            return False
        # ALAS probes after exhausting ordinary checkouts on both clients.
        # An empty EN list is not a request for a CN exchange grant.
        if self.package == "com.YoStarEN.AzurLane":
            view = self._opsi_exchange_frame()
            if view.fingerprint.package == self.package:
                state, ui, _, _, finish = view._operation_siren_mission_list_state()
                if not finish:
                    return False
                if view.en_supply_exchange_only(state, ui, finish) is True:
                    # ALAS asks specifically for the logger survey here. The
                    # separate coin exchange is not a free Collect action.
                    record = getattr(self, 'opsi_current_record', lambda: None)()
                    if record and record.get('command') == 'opsi_daily':
                        record['opsi_non_survey'] = dict(label='Supply Exchange II', generation=ui.generation,
                                                         submitted=False)
                    return False
            raise AlasSemanticActionDeferred("美服大世界存在待领取条目，暂无法核实调查兑换，未提交")
        record = self._opsi_selected_record("opsi_daily")
        return (not record.get("opsi_purchases")
                and self._opsi_exchange_frame().operation_siren_survey_offer_visible())

    def operation_siren_survey_inventory(self):
        return self._opsi_exchange_frame().operation_siren_survey_inventory()

    def click_operation_siren_survey_offer(self, before):
        if not self.operation_siren_survey_available():
            raise AlasSemanticActionDeferred("no approved survey offer")
        record = self._opsi_selected_record("opsi_daily")
        attempt = dict(item="LoggerAbyssal", price=50, currency="SpecialExchangeTicket",
                       verified=False, before=asdict(before))
        record.setdefault("opsi_purchases", []).append(attempt)
        receipt = self.open()._fresh_input_oracle().click_operation_siren_survey_offer(before)
        attempt["offer_generation"] = receipt.generation
        return receipt

    def operation_siren_survey_prompt_visible(self, before, offer):
        reader = self._opsi_exchange_frame()
        if not any("/Msgbox(Clone)/" in button.path and button.active_in_hierarchy
                   for button in reader.read_state().buttons):
            return False
        reader._operation_siren_survey_prompt(before, offer)
        return True

    def click_operation_siren_survey_confirm(self, before, offer):
        record = self._opsi_selected_record("opsi_daily")
        attempts = record.get("opsi_purchases", ())
        if (len(attempts) != 1 or attempts[0].get("offer_generation") != offer.generation
                or attempts[0].get("before") != asdict(before) or attempts[0].get("submitted")
                or not self._survey_selected()):
            raise AlasSemanticActionDeferred("survey offer changed or already submitted")
        adapter = self.open()
        adapter._package_gate()
        attempts[0]["submitted"] = True
        receipt = adapter._dispatch_mutation(
            "shop.purchase",
            lambda: adapter._fresh_input_oracle().click_operation_siren_survey_confirm(before, offer),
        )
        attempts[0].update(generation=receipt.generation, capability=receipt.capability_id)
        return receipt

    def operation_siren_survey_reward_visible(self, receipt):
        reader = self._opsi_exchange_frame()
        if not reader.award_info_page_visible():
            return False
        ui = reader.read_ui_state()
        icons = [v for v in ui.images if v.active_in_hierarchy and v.active_and_enabled
                 and not v.truncated and v.bounds and v.sprite == "Wsairenluopanputong"
                 and "/AwardInfoUI(Clone)/items/items_scroll/content/" in v.path
                 and v.path.endswith("/icon_bg/icon")]
        if ui.generation <= receipt.generation or len(icons) != 1 or not reader.enabled("reward/award-info/close"):
            raise SemanticGateClosed("survey reward is unconfirmed")
        return True

    def operation_siren_survey_list_returned(self, receipt):
        reader = self._opsi_exchange_frame()
        if not reader.operation_siren_mission_list_visible():
            return False
        _, ui, _, _, _ = reader._operation_siren_mission_list_state()
        return (ui.generation > receipt.generation and ui.snapshot.get("text_truncated") is False
                and not any(t.active_in_hierarchy and t.active_and_enabled and (t.truncated or t.text == "海域探索·III")
                            for t in ui.texts if t.path.endswith("/base_panel/base_show/title/Text")))

    def verify_operation_siren_survey(self, before, receipt):
        record = self._opsi_selected_record("opsi_daily")
        attempt, = record["opsi_purchases"]
        after = self.operation_siren_survey_inventory()
        if (attempt.get("generation") != receipt.generation or attempt["before"] != asdict(before)
                or receipt.capability_id != "shop.purchase" or receipt.generation >= after.generation
                or after.pid != before.pid or after.tickets != before.tickets - 50
                or after.loggers != before.loggers + 1):
            raise SemanticGateClosed("survey payment and logger inventory did not reconcile")
        attempt.update(verified=True, after=asdict(after))

    def operation_siren_retained_abyssal(self):
        return self._retained_coordinate("opsi_abyssal", "-深渊海域")

    def operation_siren_retained_obscure(self):
        return self._retained_coordinate("opsi_obscure", "-隐秘海域")

    def _retained_coordinate(self, command, suffix):
        if current_semantic_task() != command or self.package != "com.bilibili.azurlane":
            return False
        reader = self._opsi_exchange_frame()
        return (reader.operation_siren_local_map_visible() and reader.exists("os/map/exit")
                and reader.operation_siren_state().zone_name.endswith(suffix))

    def operation_siren_logger_detail_visible(self):
        reader = self._opsi_exchange_frame()
        return any(b.active_in_hierarchy and b.active_and_enabled and
                   b.path == "OverlayCamera/Overlay/UIMain/item_usage_panel/window/actions/use_button"
                   for b in reader.read_state().buttons)

    @staticmethod
    def _coordinate_inventory(reader):
        # The typed inventory also contains verified tuning sample stacks.
        # Keep them unchanged and separate from the coordinate identity.
        from ...opsi_monthstart import SAMPLE_TYPES
        samples = []
        coordinates = []
        for item in reader.operation_siren_storage_state().items:
            if item.item_id in SAMPLE_TYPES and item.item_type == SAMPLE_TYPES[item.item_id][0]:
                samples.append([item.item_id, item.count])
            else:
                coordinates.append(item)
        return sorted(samples), coordinates

    def click_operation_siren_abyssal_logger_card(self):
        record = self._opsi_selected_record("opsi_abyssal")
        if (not self.opsi_limits.abyssal_loggers or record.get("opsi_logger")
                or self.action_ledger.remaining("operation_siren.coordinate_checkout") != 2):
            raise AlasSemanticActionDeferred("single logger activation is not authorized")
        adapter = self.open()
        adapter._package_gate()
        reader = adapter._fresh_input_oracle()
        before = reader.operation_siren_survey_inventory()
        samples, coords = self._coordinate_inventory(reader)
        if coords or before.loggers != 1:
            return None
        record["opsi_logger"] = dict(before=asdict(before), samples=samples, verified=False)
        card = reader.click_operation_siren_abyssal_logger_card()
        record["opsi_logger"]["card_generation"] = card.generation
        return card

    def click_operation_siren_abyssal_logger_use(self, card):
        record = self._opsi_selected_record("opsi_abyssal")
        attempt = record.get("opsi_logger", {})
        if (not self.opsi_limits.abyssal_loggers or attempt.get("card_generation") != card.generation
                or attempt.get("submitted") or self.action_ledger.remaining("operation_siren.coordinate_checkout") != 2):
            raise AlasSemanticActionDeferred("abyssal logger changed or already used")
        adapter = self.open()
        adapter._package_gate()
        attempt["submitted"] = True
        receipt = adapter._dispatch_mutation(
            "operation_siren.coordinate_checkout",
            lambda: adapter._fresh_input_oracle().click_operation_siren_abyssal_logger_use(
                card, pid=attempt["before"]["pid"]),
        )
        attempt.update(generation=receipt.generation, capability=receipt.capability_id)
        return receipt

    def click_operation_siren_abyssal_logger_reward(self, used):
        record = self._opsi_selected_record("opsi_abyssal")
        attempt = record["opsi_logger"]
        if attempt.get("generation") != used.generation or attempt.get("reward_generation"):
            raise SemanticGateClosed("abyssal logger reward is not pending")
        reader = self._opsi_exchange_frame()
        receipt = reader.click_operation_siren_abyssal_logger_reward(used, pid=attempt["before"]["pid"])
        attempt["reward_generation"] = receipt.generation
        return receipt

    def verify_operation_siren_logger(self):
        record = self._opsi_selected_record("opsi_abyssal")
        attempt = record["opsi_logger"]
        reader = self._opsi_exchange_frame()
        after = reader.operation_siren_survey_inventory()
        samples, coords = self._coordinate_inventory(reader)
        if (samples != attempt["samples"] or after.generation <= attempt["reward_generation"]
                or after.pid != attempt["before"]["pid"]
                or after.tickets != attempt["before"]["tickets"] or after.loggers or len(coords) != 1
                or coords[0].item_type != "ABYSSAL" or coords[0].count != 1):
            raise SemanticGateClosed("logger did not create a single abyssal coordinate")
        attempt.update(verified=True, after=asdict(after), coordinate=coords[0].item_id)

    def _select_daily_coordinate(self, task, item_type):
        record = self._opsi_selected_record(task)
        if (("opsi_" + item_type.lower()) != task or item_type not in ("ABYSSAL", "OBSCURE")
                or "opsi_card" in record or "opsi_coordinate" in record
                or not self.action_ledger.allowed("operation_siren.coordinate_checkout")):
            raise AlasSemanticActionDeferred("coordinate card is outside the current daily selection")
        adapter = self.open()
        adapter._package_gate()
        reader = adapter._fresh_input_oracle()
        state, ui = reader.read_state(), reader.read_ui_state()
        items = [i for i in reader.operation_siren_storage_state(visible_only=True).items
                 if i.item_type == item_type and i.actionable]
        if (state.generation != ui.generation or ui.image_truncated or ui.skipped_count
                or ui.snapshot["text_truncated"] or not items or items[0].count != 1):
            raise SemanticGateClosed("a single coordinate card is not proven")
        chosen = items[0]
        if record.get("opsi_logger") and (not record["opsi_logger"].get("verified")
                                          or record["opsi_logger"].get("coordinate") != chosen.item_id):
            raise SemanticGateClosed("coordinate card does not match the activated logger")
        record["opsi_card"] = dict(item_id=chosen.item_id, pid=state.snapshot["pid"],
                                   generation=state.generation)
        return reader.click_operation_siren_storage_item(item_type)

    def click_operation_siren_abyssal_coordinate(self, zone_id: int, name: str, hazard: int):
        return self._checkout_coordinate("opsi_abyssal", zone_id, name, hazard)

    def click_operation_siren_obscure_coordinate(self, zone_id: int, name: str, hazard: int):
        return self._checkout_coordinate("opsi_obscure", zone_id, name, hazard)

    def _checkout_coordinate(self, task, zone_id, name, hazard):
        """Bind the detail action to the original ALAS zone and verified inventory identity."""
        command = self._opsi_selected_record(task)
        adapter = self.open()
        adapter._package_gate()
        obscure = task == "opsi_obscure"
        slot = self.opsi_limits.obscure_cycles if obscure else self.opsi_limits.abyssal_cycles
        if (not slot or "opsi_coordinate" in command
                or not self.action_ledger.allowed("operation_siren.coordinate_checkout")):
            raise AlasSemanticActionDeferred("daily coordinate is disabled or already submitted")
        if (type(zone_id) is not int or not 0 < zone_id < 1000 or not isinstance(name, str) or not name
                or type(hazard) is not int or not (2 if obscure else 4) <= hazard <= 6):
            raise SemanticGateClosed("coordinate destination or hazard is invalid")
        item_id = (100000 if obscure else 110000) + zone_id
        prefix = "海域坐标:" if obscure else "塞壬坐标:"
        sprite = ("Wluopanjihuo" if obscure else "Wsairenluopanjihuo") + str(hazard)
        logger = command.get("opsi_logger")
        if logger and (not logger.get("verified") or logger.get("coordinate") != item_id):
            raise SemanticGateClosed("abyssal coordinate differs from the activated logger")
        reader = adapter._fresh_input_oracle()
        state = reader.read_state()
        ui = reader.read_ui_state()
        card = command.get("opsi_card")
        if (not card or card["item_id"] != item_id or card["pid"] != state.snapshot.get("pid")
                or state.generation <= card["generation"]):
            raise SemanticGateClosed("coordinate detail does not follow the selected inventory card")
        detail = reader.operation_siren_storage_detail()
        source = ("LevelCamera/Canvas/LevelOrigin/WorldInventoryUI(Clone)/adapt/"
                  f"item_scrollview/Viewport/item_grid/{item_id}")
        panel = "OverlayCamera/Overlay/UIMain/item_usage_panel/window/"
        if (not detail or detail[0] != prefix + name or detail[2] != 1
                or ui.generation != state.generation or ui.image_truncated or ui.skipped_count
                or ui.snapshot.get("text_truncated") is not False
                or len([v for v in state.buttons if v.path == source and v.active_in_hierarchy
                        and v.active_and_enabled]) != 1):
            raise SemanticGateClosed("coordinate detail is not proven")
        for path in (source + "/bg/icon_bg/icon", panel + "item/left/IconTpl/icon_bg/icon"):
            icons = [v for v in ui.images if v.path == path and v.active_in_hierarchy and v.active_and_enabled]
            if (len(icons) != 1 or icons[0].truncated or not icons[0].bounds
                    or icons[0].sprite != sprite):
                raise SemanticGateClosed("coordinate inventory, detail and hazard do not match")
        for path, expected in ((source + "/bg/icon_bg/count", "1"), (panel + "actions/see_button/pic", "查看")):
            values = [v for v in ui.texts if v.path == path and v.active_in_hierarchy and v.active_and_enabled]
            if (len(values) != 1 or values[0].truncated or not values[0].bounds
                    or "".join(values[0].text.split()) != expected):
                raise SemanticGateClosed("coordinate checkout label or quantity changed")
        entry = command["opsi_coordinate"] = dict(item_id=item_id, zone=name, hazard=hazard, verified=False)
        receipt = adapter._dispatch_mutation(
            "operation_siren.coordinate_checkout", reader.click_operation_siren_storage_detail_checkout,
        )
        entry.update(generation=receipt.generation, capability=receipt.capability_id)
        return receipt

    def verify_operation_siren_abyssal_entry(self):
        self._verify_coordinate_entry("opsi_abyssal", "-深渊海域")

    def verify_operation_siren_obscure_entry(self):
        self._verify_coordinate_entry("opsi_obscure", "-隐秘海域")

    def _verify_coordinate_entry(self, command, suffix):
        entry = self._opsi_selected_record(command)["opsi_coordinate"]
        reader = self._opsi_exchange_frame()
        state = reader.operation_siren_state()
        if (reader.read_state().generation <= entry.get("entry_generation", entry["generation"])
                or state.zone_name != entry["zone"] + suffix or not reader.exists("os/map/exit")):
            raise SemanticGateClosed("coordinate checkout did not reach the expected room")
        entry.update(verified=True, action_points=state.action_points)
