import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SERIES = ROOT / "integration/alas/series"


def changes(*modules):
    return "".join((SERIES / (name + ".patch")).read_text(encoding="utf-8") for name in modules)


class AlasOpsiAutoSearchContractTests(unittest.TestCase):
    def test_init_defers_only_the_exact_offscreen_fleet_state(self):
        source = changes("opsi/map")
        self.assertIn("defer_if_offscreen=True", source)
        self.assertIn("selected-fleet map anchor is absent or '", source)
        self.assertIn("if not (", source)
        self.assertIn("raise", source)
        self.assertIn("return False", source)

    def test_off_state_is_probed_once_instead_of_declared_locked(self):
        source = changes("opsi/map", "opsi/tasks", "opsi/handlers")
        self.assertIn("operation_siren_auto_search_state()", source)
        self.assertIn("_semantic_auto_search_enable_attempted", source)
        self.assertIn("Allow ALAS one natural enable attempt", source)
        self.assertIn("semantic_off_settled", source)
        self.assertIn("Timer(\n+                            2, count=4", source)
        self.assertIn("accepted and returned to '", source)
        self.assertIn("'off; no searchable event remains'", source)
        self.assertNotIn("auto search remains off after", source)
        self.assertNotIn("semantic_auto_search_locked", source)
        self.assertNotIn("auto search is locked; cannot run", source)
        self.assertNotIn("skip the initial clear", source)

    def test_tasks_and_daemon_no_longer_treat_off_as_locked(self):
        opsi = changes("opsi/map", "opsi/tasks")
        daemon = changes("runtime/tools")
        self.assertIn("if not daily_config.do_mission:", opsi)
        self.assertNotIn("auto_search_locked", opsi)
        self.assertNotIn("auto_search_locked", daemon)
        self.assertNotIn("oracle.exists('os/map/auto-search/off')", daemon)

    def test_post_combat_map_projection_waits_for_exact_toggle_mount(self):
        source = changes("opsi/handlers")
        self.assertIn("except SemanticGateClosed:", source)
        self.assertIn("transient non-actionable frame", source)
        self.assertIn("return False", source)
        start = source.index("transient non-actionable frame")
        guard = source[start:source.index("return False", start)]
        self.assertNotIn("device.click", guard)

    def test_farming_search_uses_typed_strategic_controls_and_exact_empty_end(self):
        source = changes("opsi/handlers", "opsi/map")
        self.assertIn("start_operation_siren_strategic_search()", source)
        self.assertIn("Strategic search configured through exact Unity controls", source)
        self.assertIn("operation_siren_auto_search_completed_empty()", source)
        self.assertIn("mark_operation_siren_auto_search_completed_empty()", source)
        self.assertIn("Skip pixel map rescan: exact strategic search returned", source)

    def test_explore_safe_zone_uses_typed_unpin_and_adaptive_reanchor(self):
        source = changes("opsi/globe")
        self.assertIn("semantic_adapter.operation_siren_globe_unpin()", source)
        self.assertIn("semantic_adapter.operation_siren_globe_port_projection(zone.zone_id)", source)
        self.assertIn("semantic_adapter.operation_siren_globe_map_projection(zone.area_pos)", source)
        self.assertIn("semantic_adapter.operation_siren_globe_map_projection(pinned_zone.area_pos)", source)
        self.assertIn("for attempt in range(3):", source)
        self.assertIn("except (SemanticViewportReanchorRequired, SemanticGlobeSelectionMissed)", source)
        self.assertIn("if not semantic_adapter.operation_siren_globe_visible():", source)
        self.assertIn("Semantic globe target did not move after inspected camera retry", source)
        self.assertNotIn("begin_campaign_map_swipe_vector", source)

    def test_explore_inventory_uses_only_typed_sample_entries_in_semantic_mode(self):
        source = changes("opsi/inventory")
        self.assertIn("operation_siren_storage_state()", source)
        begin = source.index("items = semantic_adapter.operation_siren_sample_buttons(sample_type.name)")
        end = source.index("else:", begin)
        self.assertNotIn("rgb2gray", source[begin:end])
        scope = source.index("with semantic_adapter.operation_siren_sample_use(items[0]):", end)
        self.assertIn("self._storage_item_use(items[0])", source[scope:])

    def test_obscure_typed_runtime_skips_campaign_rescan_only_in_special_zone(self):
        source = changes("opsi/tasks")
        self.assertIn("semantic_adapter = getattr(self.device, 'semantic_adapter', None)", source)
        self.assertIn("if not self.is_in_special_zone():", source)
        self.assertIn("raise SemanticGateClosed(", source)
        self.assertIn("rescan = False", source)
        self.assertIn("self.run_auto_search(rescan=rescan)", source)
        self.assertIn("rescan = 'current'", source)

    def test_coordinate_checkout_owns_exit_prompt_and_retries_exact_entry(self):
        source = changes("opsi/globe", "opsi/inventory")
        self.assertIn("operation_siren_storage_checkout_prompt_visible()", source)
        self.assertIn("click_operation_siren_storage_checkout_confirm()", source)
        self.assertNotIn("handle_popup_confirm('STORAGE_CHECKOUT')", source[source.index("checkout_confirmed = False"):])
        self.assertIn("for attempt in range(80):", source)
        self.assertIn("attempt % 20 == 0", source)
        self.assertIn("Retry exact typed zone entrance", source)
        self.assertIn("detail_timeout = Timer(20, count=1).start()", source)
        self.assertIn("Re-prove the typed card before retrying", source)
        self.assertIn("click_operation_siren_storage_item(item)", source)
        self.assertIn("'OBSCURE': '隐秘海域'", source)
        self.assertIn("state.zone_type == special_types[pinned]", source)
        self.assertIn("Unable to restore typed {pinned} coordinate pin", source)

    def test_coordinate_checkout_rejects_a_stale_pin_of_the_wrong_type(self):
        source = changes("opsi/inventory")
        self.assertIn("self.pinned_to_name(pinned) == item", source)
        self.assertIn("transition_timer = Timer(30, count=1).start()", source)
        self.assertIn("checkout did not produce an exact typed zone pin", source)
        self.assertNotIn("if self.is_zone_pinned():", source[source.index("checkout_confirmed = False"):])
        self.assertIn("not semantic_adapter.operation_siren_storage_visible()", source)
        self.assertIn("semantic_adapter.operation_siren_globe_visible()", source)

    def test_special_zone_exit_confirmation_marks_transition_complete(self):
        source = changes("opsi/map")
        self.assertIn("if self.handle_popup_confirm('MAP_EXIT'):", source)
        self.assertIn("self.interval_reset(MAP_EXIT)\n+                    changed = True", source)

    def test_semantic_map_exit_owns_exact_confirmation(self):
        source = changes("opsi/map")
        self.assertIn("try_click_operation_siren_map_exit_confirm()", source)
        self.assertIn("if receipt is not None:", source)
        self.assertNotIn("operation_siren_map_exit_prompt_visible()", source)
        self.assertIn("semantic_adapter.refresh_frame()", source)
        self.assertIn("else:\n+                if self.handle_popup_confirm('MAP_EXIT'):", source)

    def test_guidepost_uses_exact_radar_event_without_campaign_camera(self):
        source = changes("opsi/map")
        self.assertIn("(location, 'guidepost' if location in guideposts else 'port')", source)
        self.assertIn("click_operation_siren_radar_guidepost(target)", source)
        self.assertIn("prefer_adjacent_event=True", source)

    def test_month_boss_question_routes_click_the_owned_world_event(self):
        source = changes("opsi/map")
        self.assertIn("prefer_adjacent_event=prefer_adjacent_event", source)
        self.assertIn("'is_question': 'question'", source)
        self.assertIn("operation_siren_radar_targets(\n+                            'switch'", source)
        self.assertIn("operation_siren_radar_targets('task')", source)
        self.assertIn("switches = set(", source)

    def test_guidepost_retries_only_while_the_exact_target_remains(self):
        source = changes("opsi/map")
        self.assertIn("attempts = 3 if target_kind == 'guidepost' else 1", source)
        self.assertIn("operation_siren_radar_targets('guidepost')", source)
        self.assertIn("if target in remaining:", source)
        self.assertIn("Exact guidepost click was swallowed", source)

    def test_guidepost_waits_for_delayed_exact_story_before_retry(self):
        source = changes("opsi/map")
        self.assertIn("delayed_event_timer = Timer(12, count=1).start()", source)
        self.assertIn("event == 'story_skip'", source)
        self.assertIn("self.ensure_no_map_event()", source)
        self.assertIn("Handled delayed exact guidepost story event", source)

    def test_evicted_fleet_panel_remounts_complete_os_page_once(self):
        source = changes("opsi/map")
        self.assertIn("fleet portraits are absent or incomplete", source)
        self.assertIn("self.ui_goto_main()", source)
        self.assertIn("self.ui_ensure(page_os)", source)
        self.assertIn("self.zone_init()", source)
        self.assertNotIn("fleet_reset_view", source[source.index("fleet portraits are absent or incomplete"):source.index("end_operation_siren_page_remount()")])

    def test_coordinate_pin_is_accepted_only_after_exact_checkout_confirm(self):
        source = changes("opsi/inventory")
        self.assertIn("checkout_confirmed = False", source)
        self.assertIn("checkout_confirmed = True", source)
        self.assertRegex(source, r"pinned is not None\s*\+\s*and self.pinned_to_name\(pinned\) == item")
        self.assertRegex(source, r"checkout_confirmed\s*\+\s*or \(\s*\+\s*not semantic_adapter.operation_siren_storage_visible\(\)\s*\+\s*and semantic_adapter.operation_siren_globe_visible\(\)")

    def test_page_remount_declares_bounded_operation_siren_owner(self):
        source = changes("opsi/map")
        self.assertIn("begin_operation_siren_page_remount()", source)
        self.assertIn("finally:", source)
        self.assertIn("end_operation_siren_page_remount()", source)

    def test_obscure_exit_uses_exact_passage_before_map_exit(self):
        source = changes("opsi/map")
        self.assertIn(
            "operation_siren_obscure_exit_passage_position()", source
        )
        self.assertIn("handle_os_map_fleet_lock(enable=False)", source)
        self.assertIn("operation_siren_obscure_exit_camera_swipe()", source)
        self.assertIn("click_operation_siren_obscure_exit_passage()", source)
        self.assertIn("operation_siren_post_search_loot_visible()", source)
        self.assertIn("click_operation_siren_post_search_loot_back()", source)
        self.assertIn("try_click_operation_siren_map_exit_confirm()", source)
        self.assertIn("outside safe view", source)
        self.assertNotIn("click_operation_siren_obscure_exit_step", source)

    def test_opsi_startup_owns_interrupted_auto_search_and_fleet_states_split(self):
        source = changes("opsi/globe", "opsi/handlers", "opsi/map", "opsi/tasks", "runtime/navigation")
        self.assertIn("begin_operation_siren_startup_recovery()", source)
        self.assertIn("semantic_current_fleet_unavailable", source)
        self.assertIn("needs port repair", source)
        self.assertIn("has low resolve", source)
        self.assertIn("Stronghold is already 0%, skip initial auto search", source)
        self.assertIn("Recover retained Operation Siren order panel", source)
        self.assertIn(
            "if not self.is_in_map_order():",
            source,
        )
        self.assertIn("if not in_order and self.is_in_map():", source)
        self.assertIn("Retry exact Operation Siren order back", source)
        self.assertIn("excluded_zone_ids", source)
        self.assertIn("Skip cleared stronghold zone", source)
        self.assertIn("No exact question mark above current fleet", source)
        self.assertIn("semantic_adapter.operation_siren_globe_map_projection(zone.area_pos)", source)
        self.assertIn("not managed_hold and not auto_arrival and attempt and attempt % 20 == 0", source)
        self.assertIn("and semantic_adapter.operation_siren_globe_visible()", source)
        self.assertIn("previously_active=auto_arrival", source)
        self.assertIn("BOSS clear before fleet rotation", source)
        self.assertIn("operation_siren_map_visible()", source)

    def test_month_boss_restores_turn_fleet_instead_of_stacked_hud_skip(self):
        source = changes("opsi/map")
        self.assertIn("intended_fleet = semantic_session.operation_siren_current_fleet()", source)
        self.assertIn("Covering fleet {current} stole the boss click", source)
        self.assertIn("semantic_month_boss_leave_boss_cell", source)
        self.assertIn("operation_siren_fleet_already_defeated(", source)
        self.assertIn("fleet.fleet_index", source)
        self.assertNotIn(
            "unavailable = any(\n+                            self.semantic_current_fleet_unavailable()",
            source,
        )

    def test_month_boss_result_clicks_event_trigger_continue(self):
        source = changes("opsi/map", "sortie/combat")
        self.assertIn("operation_siren_battle_result_visible()", source)
        self.assertIn("click_operation_siren_battle_result()", source)
        self.assertIn("Recover retained Operation Siren battle result", source)
        self.assertIn("Recover retained Operation Siren battle statistics", source)
        self.assertIn("grade == 'DEFEAT'", source)


if __name__ == "__main__":
    unittest.main()
