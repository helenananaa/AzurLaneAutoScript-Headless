"""Normal Arbiter waypoint, fleet and mission identity on a single typed frame."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock
from datetime import date

import numpy as np
import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.semantic.session_opsi import SessionOpsiPorts
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from alas_headless.adapter.task_lifecycle import semantic_task_scope
from tests.test_alas_config_branch_compatibility import method
from tests.test_opsi_daily_limits import policy, TaskEnd
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_ui,
)


TOP = "OverlayCamera/Overlay/UIMain/top/adapt/"
FLEET = TOP + "left_stage/other/fleet_bar"
RADAR = TOP + "right_stage/compass_panel/ring/compass/range/"
GRID = "LevelCamera/Canvas/UIMain/LevelGrid/DragLayer/plane/cells/"


def marker(code, sprite, x, y):
    cx, cy = 1140 + x * 11.7, 226 + y * 11.7
    return make_image(RADAR + code, sprite, dict(left=cx-4, top=cy-4, right=cx+4, bottom=cy+4))


def arena(*, boss=None, model=False, plate=False, buoy=False):
    backend = FakeBackend([
        make_button("back_button", TOP + "top_stage/back_button"),
        make_button("fleet_bar", FLEET),
    ])
    images = [make_image(FLEET + "/text_selected/x", "2"),
              make_image(GRID + "fleet_2/shadow", "shadow")]
    if boss is not None:
        images.append(marker("7032011", "boss", *boss))
    if model:
        images.append(make_image(GRID + "cell_4_6/attachments/event_7032011/char/shadow", "shadow"))
    if plate:
        images += [marker("7030060", "guidepost", 0, -2),
                   make_image(GRID + "cell_7_6/attachments/event_7030060/icon/model/taban_jinzhi(Clone)/taban",
                              "taban01")]
    if buoy:
        images += [marker("7030010", "guidepost", -1, 3),
                   make_image(GRID + "cell_12_5/attachments/event_7030010/icon/model/fubiao3(Clone)", "fubiao3")]
    backend.ui = make_ui([make_text("普通难度：仲裁者", TOP + "top_stage/title/name")], images=images)
    backend.ui["operation_siren_map_state"] = dict(
        schema_version=1, status=1, stage=5, truncated=False, stack_balanced=True, map_id=43002,
        active=True, valid=True, fleet_index=2, fleet_id=2, row=9, column=6, moving_known=True, moving=False)
    return backend


@pytest.mark.parametrize("reverse", [False, True])
def test_plate_and_buoy_are_distinct_and_neither_is_a_victory(reverse):
    backend = arena(plate=True, buoy=True)
    if reverse:
        backend.ui["images"].reverse()
    route = make_oracle(backend).operation_siren_month_boss_route()
    assert (route.boss, route.switch, route.buoy) == (None, (0, -2), (-1, 3))
    assert route.fleet == 2 and route.map_id == 43002
    assert not backend.taps


@pytest.mark.parametrize("model", [False, True])
def test_compass_can_prove_a_distant_month_boss_before_the_character_mounts(model):
    backend = arena(boss=(0, -5), model=model)
    assert make_oracle(backend).operation_siren_month_boss_route().boss == (0, -5)
    assert not backend.taps


def test_hard_room_has_to_be_selected_and_is_excluded_from_normal_service():
    backend = arena(plate=True, buoy=True)
    backend.ui["texts"][0]["text"] = "困难难度：仲裁者"
    backend.ui["operation_siren_map_state"]["map_id"] = 43012
    reader = make_oracle(backend)
    with pytest.raises(SemanticGateClosed):
        reader.operation_siren_month_boss_route()
    route = reader.operation_siren_month_boss_route("hard")
    assert (route.difficulty, route.map_id, route.switch) == ("hard", 43012, (0, -2))
    session = SessionOpsiPorts()
    session.opsi_limits = policy(month_boss_cycles=1)
    session.open = Mock()
    with semantic_task_scope(Mock(), "opsi_month_boss"):
        with pytest.raises(SemanticGateClosed):
            session.click_operation_siren_month_waypoint(route, (0, -2))
        with pytest.raises(SemanticGateClosed):
            session.operation_siren_month_boss_route("hard")
    assert not session.open.called and not backend.taps


@pytest.mark.parametrize("case", ["ok", "duplicate", "wrong cell", "event conflict", "wrong sprite", "hidden"])
def test_hard_rotation_may_replace_the_event_with_one_live_enemy(case):
    backend = arena(boss=(0, -1), model=case == "event conflict")
    ui = backend.ui
    ui["texts"][0]["text"] = "困难难度：仲裁者"
    ui["operation_siren_map_state"].update(map_id=43012, row=5)
    cell = "cell_3_6" if case == "wrong cell" else "cell_4_6"
    enemy = make_image(GRID + cell + "/attachments/enemy_315027/live/char/shadow",
                       "other" if case == "wrong sprite" else "shadow")
    if case == "hidden":
        enemy["active_in_hierarchy"] = False
    ui["images"].extend([enemy] * (2 if case == "duplicate" else 1))
    ui["image_count"] = len(ui["images"])
    oracle = make_oracle(backend)
    if case == "ok":
        assert oracle.operation_siren_month_boss_route("hard").boss == (0, -1)
    else:
        with pytest.raises(SemanticGateClosed):
            oracle.operation_siren_month_boss_route("hard")
    assert not backend.taps


@pytest.mark.parametrize("case", ["ok", "partial", "ambiguous", "unmarked", "boss", "plate"])
def test_exit_needs_the_full_portal_and_matching_radar_without_a_live_enemy(case):
    backend = arena(plate=case == "plate", boss=(0, -5) if case == "boss" else None)
    images = backend.ui["images"]
    if case != "unmarked":
        images.append(marker("7030021", "guidepost", 0, -2))
    path = GRID + "cell_7_6/attachments/event_7030021/icon/model/chuansong01(Clone)/Xyz/Ring"
    for i in {"partial": [1], "ambiguous": [1, 2, 2]}.get(case, [1, 2]):
        images.append(make_image(path + f"0{i}/01", f"chuansong0{i}"))
    backend.ui["image_count"] = len(images)
    oracle = make_oracle(backend)
    if case in ("ok", "unmarked"):
        assert oracle.operation_siren_month_boss_route().exit_portal == ((0, -2) if case == "ok" else None)
    else:
        with pytest.raises(SemanticGateClosed):
            oracle.operation_siren_month_boss_route()
    assert not backend.taps


@pytest.mark.parametrize("case", ["mismatch", "missing", "wrong fleet", "truncated", "moving", "hard",
                                  "wrong plate", "reward", "duplicate"])
def test_unsettled_or_covered_monthly_route_refuses_input(case):
    backend = arena(boss=(0, 0) if case == "mismatch" else (0, -1) if case == "missing" else (0, -5),
                    model=case != "missing", plate=case == "wrong plate")
    ui = backend.ui
    if case == "wrong fleet":
        ui["operation_siren_map_state"]["fleet_index"] = 3
    elif case == "truncated":
        ui["image_truncated"] = True
    elif case == "moving":
        ui["operation_siren_map_state"]["moving"] = True
    elif case == "hard":
        ui["texts"][0]["text"] = "困难难度：仲裁者"
    elif case == "wrong plate":
        ui["images"][-1]["sprite"] = "other"
    elif case == "reward":
        backend.buttons["buttons"].append(make_button("close", "OverlayCamera/Overlay/UIMain/AwardInfoUI(Clone)/items/close"))
        backend.buttons["button_count"] = len(backend.buttons["buttons"])
    elif case == "duplicate":
        ui["images"].append(dict(ui["images"][2]))
        ui["image_count"] += 1
    with pytest.raises(SemanticGateClosed):
        make_oracle(backend).operation_siren_month_boss_route()
    assert not backend.taps


@pytest.mark.parametrize("changed", ["task", "fleet", "map", "boss", "generation", "step", "none"])
def test_monthly_waypoint_is_rechecked_at_the_live_boundary(changed):
    route = make_oracle(arena(plate=True)).operation_siren_month_boss_route()
    reader = Mock()
    reader.operation_siren_month_boss_route.return_value = replace(route, **{
        "fleet": dict(fleet=4), "map": dict(map_id=1), "boss": dict(boss=(0, 0)),
        "generation": dict(generation=route.generation-1),
    }.get(changed, {}))
    adapter = SimpleNamespace(_package_gate=Mock(), _fresh_input_oracle=lambda: reader)
    session = SessionOpsiPorts()
    session.open = lambda: adapter
    step = (0, -4) if changed == "step" else (0, -2)
    with semantic_task_scope(Mock(), "opsi_daily" if changed == "task" else "opsi_month_boss"):
        if changed == "none":
            session.click_operation_siren_month_waypoint(route, step)
            reader.click_operation_siren_relative_grid.assert_called_once_with(
                step, prefer_adjacent_event=True, fleet_relative=True, previous_question=None)
        else:
            with pytest.raises(SemanticGateClosed):
                session.click_operation_siren_month_waypoint(route, step)
            reader.click_operation_siren_relative_grid.assert_not_called()


def test_daily_arbiter_selection_cannot_be_repeated_or_borrowed(tmp_path):
    today = date(2026, 12, 21)
    for invalid in (True, False, "1", -1, 2, 0.1):
        with pytest.raises(ValueError):
            policy(month_boss_cycles=invalid)
    assert not policy().reserve_month_boss(tmp_path, "opsi_month_boss", today)
    limits = policy(month_boss_cycles=1)
    assert not limits.reserve_month_boss(tmp_path, "opsi_stronghold", today)
    assert limits.reserve_month_boss(tmp_path, "opsi_month_boss", today)
    assert not limits.reserve_month_boss(tmp_path, "opsi_month_boss", today)
    assert limits.reserve_month_boss(tmp_path, "opsi_month_boss", date(2026, 12, 22))


@pytest.mark.parametrize("retained,available,shown,after,started", [
    (None, False, "normal", None, False),
    (None, True, "hard", None, False),
    ("hard", True, None, None, False),
    ("normal", False, None, "hard", True),
    (None, True, "normal", "hard", True),
    (None, True, "normal", "normal", True),
    (None, True, "normal", None, True),
])
def test_native_monthly_completion_needs_hard_mission_not_just_a_return_to_port(
        retained, available, shown, after, started):
    fn = method("module/os/tasks/month_boss.py", "OpsiMonthBoss", "clear_month_boss",
                validate_alas_opsi_month_boss_config=lambda **kw: SimpleNamespace(**kw),
                OS_MONTHBOSS_NORMAL="normal", OS_MONTHBOSS_HARD="hard", MAP_EXIT="exit", np=np)
    host = Mock()
    host.is_in_opsi_explore.return_value = False
    host.get_adaptability.return_value = (205, 206, 160)
    host.appear.side_effect = lambda resource, **kw: resource == shown
    host.boss_clear.return_value = True
    host.config = SimpleNamespace(OpsiMonthBoss_Mode="normal", OpsiMonthBoss_CheckAdaptability=True,
                                  OpsiMonthBoss_ForceRun=False, task_stop=Mock(side_effect=TaskEnd),
                                  task_delay=Mock())
    host.month_boss_delay.side_effect = TaskEnd
    session = host.device.semantic_adapter
    session.opsi_limits = policy(month_boss_cycles=1)
    session.opsi_month_boss_granted = available
    session.operation_siren_month_boss_retained.return_value = retained
    session.operation_siren_month_boss_mission.return_value = after
    rejected = started and after != "hard"
    with pytest.raises(AlasSemanticActionDeferred if rejected else TaskEnd):
        fn(host)
    assert host.boss_clear.call_count == host.fleet_repair.call_count == int(started)
    assert session.operation_siren_month_boss_mission.call_count == int(started)
    assert host.globe_goto.call_count == int(started and not retained)
    if rejected:
        host.month_boss_delay.assert_not_called()
    if started and after == "hard":
        host.month_boss_delay.assert_called_once_with(is_normal=True, result=True)


def test_normal_boss_requires_positive_marker_after_switch_and_skips_confirmed_exit():
    fn = method("module/os/fleet.py", "OSFleet", "semantic_prepare_month_boss",
                np=np, point_limit=lambda pos, area: (pos[0], max(-2, pos[1])),
                limit_walk=lambda step: step, Timer=Mock(), SemanticGateClosed=SemanticGateClosed)
    host = Mock()
    session = host.device.semantic_adapter
    plate = make_oracle(arena(plate=True, buoy=True)).operation_siren_month_boss_route()
    boss = replace(plate, boss=(0, -3), switch=None)
    session.operation_siren_month_boss_route.side_effect = [plate, boss, replace(boss, boss=None, exit_portal=(0, -2))]
    assert fn(host) is False
    session.click_operation_siren_month_waypoint.assert_called_once_with(plate, (0, -2), None)
    assert fn(host) is True
    assert session.click_operation_siren_month_waypoint.call_count == 1
    session.operation_siren_month_boss_route.side_effect = None
    session.operation_siren_month_boss_route.return_value = replace(boss, boss=None, buoy=None)
    with pytest.raises(AlasSemanticActionDeferred):
        fn(host)
    assert session.click_operation_siren_month_waypoint.call_count == 1


@pytest.mark.parametrize("opened", [False, True])
def test_monthly_fleet_change_stops_on_an_unchanged_selector(monkeypatch, opened):
    select = method("module/os/map_fleet_selector.py", "FleetSelector", "ensure_to_be")
    session = Mock()
    session.operation_siren_current_fleet.return_value = 4
    session.operation_siren_fleet_selector_open.return_value = opened
    monkeypatch.setattr("alas_headless.current_semantic_session", lambda: session)
    host = Mock()
    host.main.config.task.command = "OpsiMonthBoss"
    with pytest.raises(AlasSemanticActionDeferred):
        select(host, 2)
    assert session.click_operation_siren_fleet_bar.call_count == int(not opened)
    assert session.click_operation_siren_fleet_selector.call_count == int(opened)


AWARD = "OverlayCamera/Overlay/UIMain/AwardInfoUI(Clone)/items/"
STORY = "OverlayCamera/Overlay/UIOverlay/NewStoryUI(Clone)"
CONTENT = STORY + "/front/dialogue/1/"
CHOICE = CONTENT + "options_panel/options_c/option_tpl"
CLEAR_TEXT = ("成功击败了本月困难难度仲裁者量产型机体。回到作战港口后再次进入，"
              "可以重复挑战困难难度仲裁机关模拟战，但无法获取任何奖励。")


def settlement(names=None, *, dialogue=None):
    backend = arena()
    ui = backend.ui
    ui["texts"][0]["text"] = "困难难度：仲裁者·赫米忒·IX"
    ui["operation_siren_map_state"].update(map_id=43012, row=4)
    buttons = backend.buttons["buttons"]
    buttons.append(make_button("stamina", TOP + "top_stage/resources/WorldResPanel(Clone)/res/stamina"))
    if names:
        buttons.append(make_button("close", AWARD + "close"))
        root = AWARD + "items_scroll/content/item_tpl(Clone)/bg/"
        for name in names:
            ui["texts"].extend([make_text(name, root + "name_mask/name"), make_text("1", root + "icon_bg/count")])
    if dialogue:
        buttons.extend([make_button("NewStoryUI(Clone)", STORY),
                        make_button("skip_button", STORY + "/front/btns/btns/skip_button", raycast_top=None),
                        make_button("option_tpl", CHOICE, raycast_top=None)])
        ui["texts"].extend([make_text(dialogue, CONTENT + "content"), make_text("确认", CHOICE + "/content/Text")])
    backend.buttons["button_count"] = len(buttons)
    ui["text_count"] = len(ui["texts"])
    return backend


@pytest.mark.parametrize("case", ["ok", "unrelated", "missing-count", "wrong-map", "obscured", "truncated"])
def test_arbiter_phase_award_requires_complete_distinct_content(case):
    names = ["仲裁机关战利品回收箱（大）", "定向部件T4"] if case != "unrelated" else ["定向部件T4"]
    backend = settlement(names, dialogue=CLEAR_TEXT if case == "obscured" else None)
    if case == "missing-count":
        backend.ui["texts"].pop()
        backend.ui["text_count"] -= 1
    if case == "truncated":
        backend.ui["texts"][-1]["flags"] |= 0x10
    if case == "wrong-map":
        backend.ui["operation_siren_map_state"]["map_id"] = 43002
    reader = make_oracle(backend)
    if case == "ok":
        page = reader.operation_siren_arbiter_award()
        assert page == make_oracle(settlement(names[::-1])).operation_siren_arbiter_award()
        assert page != make_oracle(settlement(names + ["破碎的结晶"])).operation_siren_arbiter_award()
    else:
        with pytest.raises(SemanticGateClosed):
            reader.operation_siren_arbiter_award()
    assert not backend.taps


@pytest.mark.parametrize("case", ["ok", "defeat", "covered", "unselected", "other-fleet", "duplicate"])
def test_hard_clear_is_one_specific_choice_for_the_combat_fleet(case):
    backend = settlement(["仲裁机关战利品回收箱（大）"] if case == "covered" else None,
                         dialogue="挑战失败" if case == "defeat" else CLEAR_TEXT)
    if case == "duplicate":
        backend.buttons["buttons"].append(make_button("option_tpl", CHOICE))
        backend.buttons["button_count"] += 1
    session = SessionOpsiPorts()
    adapter = Mock(_arbiter_clear_confirmed=False, _operation_siren_combat_fleet=3 if case == "other-fleet" else 2)
    session.open = Mock(return_value=adapter)
    session._opsi_exchange_frame = lambda: make_oracle(backend)
    with semantic_task_scope(Mock(), "opsi_daily" if case == "unselected" else "opsi_month_boss"):
        if case == "ok":
            session.click_operation_siren_arbiter_confirmation()
        with pytest.raises(SemanticGateClosed):
            session.click_operation_siren_arbiter_confirmation()
    assert len(backend.taps) == int(case == "ok")


@pytest.mark.parametrize("case", ["award", "input", "stale", "pid", "other-fleet", "other-task", "other-error"])
def test_native_story_skip_yields_only_to_a_new_award_when_nothing_was_sent(case):
    skip = method("module/handler/info_handler.py", "InfoHandler", "story_skip", Timer=Mock())
    backend = settlement(["仲裁机关战利品回收箱（中）"])
    host = Mock()
    session = host.device.semantic_adapter = SessionOpsiPorts()
    adapter = Mock(_operation_siren_combat_fleet=1 if case == "other-fleet" else 2)
    session.open = Mock(return_value=adapter)
    session._opsi_exchange_frame = lambda: make_oracle(backend)
    session.refresh_frame = Mock()
    observation = adapter._frame_or_live_observation_oracle.return_value
    observation.event_story_skip_prompt_visible.return_value = False
    observation.event_story_dialogue_visible.return_value = True
    observation.event_story_option_count.return_value = 0
    observation.read_state.return_value = SimpleNamespace(
        generation=10 if case == "stale" else 9, snapshot={"pid": 4321 if case == "pid" else 1234})
    adapter.oracle.input_dispatch_count = 0

    def failed_skip():
        adapter.oracle.input_dispatch_count += int(case == "input")
        raise SemanticGateClosed("wrong target" if case == "other-error" else "event story dialogue identity is absent")

    session.click_event_story_skip = Mock(side_effect=failed_skip)
    with semantic_task_scope(Mock(), "opsi_daily" if case == "other-task" else "opsi_month_boss"):
        if case == "award":
            assert skip(host) is False
        else:
            with pytest.raises(SemanticGateClosed):
                skip(host)
    session.click_event_story_skip.assert_called_once()
    assert not backend.taps


def test_arbiter_reward_close_never_repeats_a_page_even_after_another_drop():
    from alas_headless.adapter.semantic.opsi import OpsiAdapterPorts

    adapter = Mock(_operation_siren_combat_fleet=2, _arbiter_awards=set(),
                   _meta_beacon_active=False, _meta_assist_active=False)
    close = OpsiAdapterPorts._click_operation_siren_reward_close
    first = ["仲裁机关战利品回收箱（中）", "仲裁机关战利品回收箱（小）"]
    second = ["仲裁机关战利品回收箱（大）", "定向部件T4"]
    final = second + ["破碎的结晶"]
    with semantic_task_scope(Mock(), "opsi_month_boss"):
        for names, accepted in [(first, True), (first[::-1], False), (second, True),
                                (first, False), (final, True), (final + ["超导铜"], False)]:
            backend = settlement(names)
            reader = make_oracle(backend)
            if accepted:
                assert close(adapter, reader).semantic_id == "os/combat/reward/close"
            else:
                with pytest.raises(SemanticGateClosed):
                    close(adapter, reader)
            assert len(backend.taps) == int(accepted)


def test_native_monthly_settlement_waits_through_two_drops_a_choice_and_final_drop():
    settle = method("module/os/fleet.py", "OSFleet", "semantic_month_boss_rewards",
                    SemanticGateClosed=SemanticGateClosed)
    host = Mock()
    session = host.device.semantic_adapter
    session.operation_siren_reward_visible.side_effect = [True, True, False, True] + [False] * 5
    observation = session.open.return_value._require_frame_observation_oracle.return_value
    observation.event_story_dialogue_visible.side_effect = [True] + [False] * 5
    session.operation_siren_map_visible.return_value = True
    settle(host)
    assert host.device.screenshot.call_count == 9
    assert host.handle_map_get_items.call_count == 3
    host.story_skip.assert_called_once()
    host.map_exit.assert_not_called()


@pytest.mark.parametrize("after", [None, "hard", "normal"])
def test_hard_clear_requires_the_mission_to_be_gone(after):
    from alas_headless import validate_alas_opsi_month_boss_config

    clear = method("module/os/tasks/month_boss.py", "OpsiMonthBoss", "clear_month_boss",
                   validate_alas_opsi_month_boss_config=validate_alas_opsi_month_boss_config,
                   OS_MONTHBOSS_NORMAL="normal", OS_MONTHBOSS_HARD="hard", MAP_EXIT="exit", np=np)
    host = Mock()
    host.is_in_opsi_explore.return_value = False
    host.config.configure_mock(OpsiMonthBoss_Mode="normal_hard", OpsiMonthBoss_CheckAdaptability=True,
                               OpsiMonthBoss_ForceRun=False)
    host.appear.side_effect = lambda button, **kw: button == "hard"
    host.get_adaptability.return_value = (205, 206, 160)
    host.boss_clear.return_value = True
    session = host.device.semantic_adapter
    session.opsi_limits = None
    session.operation_siren_month_boss_mission.return_value = after
    if after is None:
        clear(host)
        host.month_boss_delay.assert_called_once_with(is_normal=False, result=True)
    else:
        with pytest.raises(AlasSemanticActionDeferred):
            clear(host)
        host.month_boss_delay.assert_not_called()
    assert host.os_mission_enter.call_count == host.os_mission_quit.call_count == 2
    session.operation_siren_month_boss_mission.assert_called_once()
