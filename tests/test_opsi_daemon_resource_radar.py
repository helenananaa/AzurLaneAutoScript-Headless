"""Typed resource radar identity and original fleet-cell exclusion."""
import json
from pathlib import Path

import pytest

from alas_headless import SemanticGateClosed
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_image, make_oracle, make_ui

RADAR = 'OverlayCamera/Overlay/UIMain/top/adapt/right_stage/compass_panel/ring/compass/range/'


def image(name, sprite, position):
    x, y = 1140 + 11.7 * position[0], 226 + 11.7 * position[1]
    return make_image(RADAR + name, sprite, dict(left=x-5, top=y-5, right=x+5, bottom=y+5))


def backend(images):
    result = FakeBackend([
        make_button('back_button', 'OverlayCamera/Overlay/UIMain/top/adapt/top_stage/back_button'),
        make_button('fleet_bar', 'OverlayCamera/Overlay/UIMain/top/adapt/left_stage/other/fleet_bar'),
    ])
    result.ui = make_ui([], images=images)
    return result


def test_exp_resource_retains_original_nearest_object_order_without_selecting_fleet():
    b = backend([image('10220151', 'exp', (0, -2)), image('10220151', 'exp', (1, 2)),
                 image('10220251', 'battle', (0, -5)), image('10220252', 'battle', (0, 0))])
    target = make_oracle(b).operation_siren_nearest_daemon_target()
    assert target.target_kind == 'resource'
    assert target.source_position == target.relative_position == (0, -2)
    assert not b.taps


def test_daemon_move_uses_fleet_origin_when_camera_is_offset():
    from tests.test_opsi_question_fleet_relative import scene, PLANE
    b, oracle = scene()
    b.ui['images'].append(image('10220151', 'exp', (0, -2)))
    b.ui['image_count'] = len(b.ui['images'])
    target = oracle.operation_siren_nearest_daemon_target()
    receipt = oracle.click_operation_siren_daemon_target(target)
    assert receipt.path == PLANE + 'quads/world_quad_6_6/walk_quad'
    assert b.taps == [(640, 430)]


def test_daemon_mutation_uses_existing_fresh_frame_boundary():
    from unittest.mock import Mock
    from alas_headless import AlasSemanticAdapter
    from alas_headless.adapter.capabilities import DEFAULT_CAPABILITY_INVENTORY, compatibility_profile
    from alas_headless.adapter.ledger import ActionLedger, compatibility_policy_sha256
    from alas_headless.adapter.policy import RecoveryPolicy
    from tests.test_opsi_question_fleet_relative import scene, PLANE
    b, prepared = scene()
    b.ui['images'].append(image('10220151', 'exp', (0, -2)))
    b.ui['image_count'] = len(b.ui['images'])
    target = prepared.operation_siren_nearest_daemon_target()
    live = make_oracle(backend([]))
    live.click_operation_siren_daemon_target = Mock(side_effect=AssertionError('mixed live reads used'))
    grants = {'operation_siren.daemon_move': 1}
    profile = compatibility_profile('test-daemon-frame', grants)
    ledger = ActionLedger(profile=profile, inventory=DEFAULT_CAPABILITY_INVENTORY,
                          grants=grants, recovery_policy=RecoveryPolicy.QUALIFICATION_STOP,
                          policy_sha256=compatibility_policy_sha256(profile.profile_id, grants))
    refresh = Mock()
    adapter = AlasSemanticAdapter(live, lambda: None, action_ledger=ledger,
                                  input_frame_refresher=refresh,
                                  frame_observation_oracle=lambda: prepared)
    receipt = adapter.click_operation_siren_daemon_target(target)
    assert receipt.path == PLANE + 'quads/world_quad_6_6/walk_quad'
    refresh.assert_called_once_with()
    live.click_operation_siren_daemon_target.assert_not_called()
    assert ledger.remaining('operation_siren.daemon_move') == 0


@pytest.mark.parametrize('sprite', ['battle', 'exp', 'unreviewed'])
def test_original_radar_fleet_cell_is_not_an_object(sprite):
    b = backend([image('1001', sprite, (0, 0))])
    assert make_oracle(b).operation_siren_nearest_daemon_target() is None
    assert not b.taps


@pytest.mark.parametrize('images,reason', [
    ([image('1001', 'unreviewed', (0, -1))], 'kind is not reviewed'),
    ([image('1001', 'exp', (1, 0)), image('1002', 'battle', (0, 1))], 'nearest.*ambiguous'),
    ([image('1001', 'exp', (1, 0)), image('1002', 'exp', (1, 0))], 'targets are ambiguous'),
])
def test_resource_support_retains_unknown_kind_and_ambiguity_refusals(images, reason):
    b = backend(images)
    with pytest.raises(SemanticGateClosed, match=reason):
        make_oracle(b).operation_siren_nearest_daemon_target()
    assert not b.taps


def test_retained_native_daemon_failure_selects_the_reviewed_resource():
    path = Path(__file__).resolve().parents[1] / 'artifacts/full-feature-live-20261025/opsi-daemon-r1.json'
    if not path.exists():
        pytest.skip('private native daemon failure unavailable')
    frame = json.loads(path.read_text(encoding='utf-8'))['retained_immutable_frame']['frame']['projections']
    b = FakeBackend(frame['buttons']['buttons'])
    ui = frame['ui']
    b.ui = make_ui(ui['texts'], images=ui['images'], toggles=ui['toggles'])
    target = make_oracle(b).operation_siren_nearest_daemon_target()
    assert target.target_kind == 'resource'
    assert target.source_position == target.relative_position == (0, -2)
    assert not b.taps


@pytest.mark.parametrize("position", [(4, 0), (0, 4), (0, -4), (3, 1)])
def test_daemon_does_not_clip_a_distant_event_to_a_different_cell(position):
    b = backend([image("101", "exp", position)])
    with pytest.raises(SemanticGateClosed, match="typed EMP"):
        make_oracle(b).operation_siren_nearest_daemon_target()
    assert not b.taps


@pytest.mark.parametrize("change", ["id", "sprite", "other-zone", "row", "moving", "partial", "truncated",
                                    "missing-bounds", "popup", "pid", "lost-model"])
def test_daemon_rechecks_the_selected_event_and_fleet_before_moving(change):
    from dataclasses import replace
    from tests.test_opsi_selected_fleet_model import model_scene

    b, oracle = model_scene()
    marker = image("10220151", "exp", (0, -2))
    b.ui["images"].append(marker)
    b.ui["image_count"] += 1
    target = oracle.operation_siren_nearest_daemon_target()
    assert target.map_origin == (1022, 1, 8, 6)
    if change == "id":
        marker.update(name="10220152", path=RADAR + "10220152")
    elif change == "sprite":
        marker.update(sprite="boss")
    elif change == "other-zone":
        b.ui["operation_siren_map_state"]["map_id"] += 1
    elif change == "row":
        b.ui["operation_siren_map_state"]["row"] -= 1
    elif change == "moving":
        b.ui["operation_siren_map_state"].update(moving_known=True, moving=True)
    elif change == "partial":
        b.ui["image_truncated"] = True
    elif change == "truncated":
        marker["flags"] |= 0x10
    elif change == "missing-bounds":
        marker.pop("adb_bounds")
    elif change == "popup":
        b.buttons["buttons"].append(make_button("close", "OverlayCamera/Overlay/UIMain/AwardInfoUI(Clone)/items/close"))
        b.buttons["button_count"] += 1
    elif change == "pid":
        target = replace(target, pid=target.pid + 1)
    elif change == "lost-model":
        b.ui.pop("operation_siren_map_state")
    with pytest.raises(SemanticGateClosed):
        oracle.click_operation_siren_daemon_target(target)
    assert not b.taps


@pytest.mark.parametrize("available,accepted", [(False, False), (True, False), (True, True)])
def test_original_daemon_move_status_requires_an_accepted_target(available, accepted):
    from unittest.mock import Mock
    from tests.test_alas_config_branch_compatibility import method

    select = method("module/os/fleet.py", "OSFleet", "click_nearest_object",
                    MAP_GOTO_GLOBE="world", PORT_ENTER="port")
    host = Mock()
    host.appear.side_effect = lambda button, **kw: button == "world"
    session = host.device.semantic_adapter
    session.operation_siren_nearest_daemon_target.return_value = object() if available else None
    session.click_operation_siren_daemon_target.return_value = object() if accepted else None
    assert select(host) is accepted
    assert session.click_operation_siren_daemon_target.call_count == int(available)
    host._nearest_object_click_timer.reset.assert_called_once()


def distant_enemy():
    from tests.semantic_support.observer_fixtures import make_text
    from tests.test_opsi_selected_fleet_model import model_scene
    from tests.test_opsi_question_fleet_relative import PLANE

    b, reader = model_scene()
    b.ui["operation_siren_map_state"].update(row=4)
    top = "OverlayCamera/Overlay/UIMain/top/adapt/top_stage/"
    texts = [make_text("NA海域西南B-安全海域", top + "title/name")]
    images = b.ui["images"]
    images.extend([image("10220151", "exp", (-4, 4)), image("10220251", "battle", (-4, 1)),
                   make_image(PLANE + "cells/cell_5_2/attachments/enemy_210014/live/icon/pic", "qz1")])
    for col, x in [(6, 640), (3, 340)]:
        grid = make_image(PLANE + f"quads/world_quad_4_{col}/walk_quad", "cell_white",
                          dict(left=x - 44, top=325, right=x + 44, bottom=395))
        grid["adb_point"] = dict(x=x, y=360)
        images.append(grid)
    for group, sprites in [("status_field/global_buffs", ["4010", "4020", "4030"]),
                           ("fleet_field/cmd_skills", ["3002", "4001"])]:
        for n, sprite in enumerate(sprites):
            name = "buff(Clone)" if n else "buff"
            path = top + "features/" + group + "/" + name
            b.buttons["buttons"].append(make_button(name, path))
            images.append(make_image(path + "/icon", sprite))
            texts.append(make_text("Lv.1" if group.startswith("fleet_") else "200", path + "/floor"))
    b.buttons["button_count"] = len(b.buttons["buttons"])
    b.ui.update(texts=texts, text_count=len(texts), image_count=len(images))
    return b, reader


@pytest.mark.parametrize("reverse", [False, True])
def test_accepted_approach_uses_original_fleet_step_and_observed_origin(reverse):
    from unittest.mock import Mock
    import numpy as np
    from tests.test_alas_config_branch_compatibility import method

    b, reader = distant_enemy()
    if reverse:
        b.ui["images"].reverse()
        b.ui["texts"].reverse()
        b.buttons["buttons"].reverse()
    target = reader.operation_siren_nearest_daemon_target()
    assert target.source_position == (-4, 1) and target.approach_range == 3
    host = Mock()
    host.fleet_walk_limit = method("module/os/fleet.py", "OSFleet", "fleet_walk_limit", np=np)
    host.appear.side_effect = lambda button, **kwargs: button == "world"
    session = host.device.semantic_adapter
    session.operation_siren_nearest_daemon_target.return_value = target
    session.click_operation_siren_daemon_target.side_effect = reader.click_operation_siren_daemon_target
    select = method("module/os/fleet.py", "OSFleet", "click_nearest_object", np=np,
                    point_limit=lambda pos, area: pos, MAP_GOTO_GLOBE="world", PORT_ENTER="port")
    assert select(host) is True
    session.click_operation_siren_daemon_target.assert_called_once_with(target, step=(-3, 0))
    assert b.taps == [(340, 360)]


@pytest.mark.parametrize("fault", ["emp", "limit", "changing-fleet", "missing-icon", "other-buff",
                                    "actor", "lost-actor", "ambiguous", "occupied", "wrong-title", "no-value"])
def test_daemon_approach_rechecks_map_fleet_effects_and_destination(fault):
    from tests.test_opsi_question_fleet_relative import PLANE

    b, reader = distant_enemy()
    target = reader.operation_siren_nearest_daemon_target()
    images = b.ui["images"]
    actor = next(i for i in images if i["sprite"] == "qz1")
    top = "OverlayCamera/Overlay/UIMain/top/adapt/top_stage/features/"
    if fault == "emp":
        images.append(make_image(top + "fleet_field/fleet_buffs/buff/icon", "3050"))
    elif fault == "limit":
        images.append(make_image(top + "status_field/move_limit/icon", "3070"))
    elif fault == "changing-fleet":
        b.ui["operation_siren_map_state"].update(fleet_index=2)
    elif fault == "missing-icon":
        images.pop()
    elif fault == "other-buff":
        next(i for i in images if i["sprite"] == "4010")["sprite"] = "3040"
    elif fault == "actor":
        actor["sprite"] = "qz2"
    elif fault == "lost-actor":
        images.remove(actor)
    elif fault == "ambiguous":
        images.append(dict(actor))
    elif fault == "occupied":
        images.append(make_image(PLANE + "cells/cell_4_3/attachments/event_123/icon", "exp"))
    elif fault == "wrong-title":
        b.ui["texts"][0]["text"] = "NA海域西南B-普通海域"
    elif fault == "no-value":
        b.ui["texts"][-1]["text"] = ""
    b.ui["image_count"] = len(images)
    with pytest.raises(SemanticGateClosed):
        reader.click_operation_siren_daemon_target(target, step=(-3, 0))
    assert not b.taps


@pytest.mark.parametrize("step", [None, (0, 0), (0, -3), (-4, 1), (-2, 0), (-3, True)])
def test_daemon_does_not_approximate_a_missing_or_invalid_approach(step):
    b, reader = distant_enemy()
    target = reader.operation_siren_nearest_daemon_target()
    with pytest.raises(SemanticGateClosed):
        reader.click_operation_siren_daemon_target(target, step=step)
    assert not b.taps


@pytest.mark.parametrize("case", ["direct", "approach", "wrong-task", "target-lost", "unresolved", "no-actor"])
def test_only_accepted_enemy_arrival_arms_a_preparation_free_daemon_result(case):
    from dataclasses import replace
    from unittest.mock import Mock
    from alas_headless import AlasSemanticAdapter, AlasSemanticSession
    from alas_headless.adapter.capabilities import DEFAULT_CAPABILITY_INVENTORY, compatibility_profile
    from alas_headless.adapter.ledger import ActionLedger, compatibility_policy_sha256
    from alas_headless.adapter.policy import RecoveryPolicy
    from alas_headless.adapter.task_lifecycle import semantic_task_scope
    from tests.semantic_support.adapter_fixtures import NamedButton
    from tests.test_opsi_question_fleet_relative import PLANE

    b, oracle = distant_enemy()
    approach = case == "approach"
    if not approach:
        b.ui["operation_siren_map_state"].update(column=3)
        marker = next(i for i in b.ui["images"] if i["sprite"] == "battle")
        marker.update(image("10220251", "battle", (-1, 1)))
        cell = make_image(PLANE + "quads/world_quad_5_2/walk_quad", "cell_white",
                          dict(left=496, top=395, right=584, bottom=465))
        cell["adb_point"] = dict(x=540, y=430)
        b.ui["images"].append(cell)
        b.ui["image_count"] += 1
    grants = {"operation_siren.daemon_move": 1}
    profile = compatibility_profile("test-daemon-result", grants)
    ledger = ActionLedger(profile=profile, inventory=DEFAULT_CAPABILITY_INVENTORY,
                          grants=grants, recovery_policy=RecoveryPolicy.QUALIFICATION_STOP,
                          policy_sha256=compatibility_policy_sha256(profile.profile_id, grants))
    adapter = AlasSemanticAdapter(oracle, lambda: None, action_ledger=ledger,
                                  frame_observation_oracle=lambda: oracle, input_frame_refresher=Mock())
    session = AlasSemanticSession("emulator-test", "506b76f698b5089aaa29c4e7908b48edb8532a44")
    session.adapter = adapter
    session.open = lambda: adapter
    old = session._combat_last_result_receipt = Mock()
    with semantic_task_scope(Mock(), "opsi_daily" if case == "wrong-task" else "opsi_daemon"):
        target = session.operation_siren_nearest_daemon_target()
        if case == "target-lost":
            next(i for i in b.ui["images"] if i["sprite"] == "qz1")["sprite"] = "qz2"
        if case == "unresolved":
            adapter._operation_siren_combat_active = True
        if case == "no-actor":
            target = replace(target, actor=None)
        if case in ("direct", "approach"):
            session.click_operation_siren_daemon_target(target, step=(-3, 0) if approach else None)
        else:
            with pytest.raises(SemanticGateClosed):
                session.click_operation_siren_daemon_target(target)
        assert len(b.taps) == int(case in ("direct", "approach"))
        assert adapter.operation_siren_combat_committed() == (case in ("direct", "unresolved"))
        if case != "direct":
            assert session._combat_last_result_receipt is old
            return
        assert session._combat_last_result_receipt is None
        assert adapter._operation_siren_combat_fleet == 1
        oracle.operation_siren_battle_result_visible = Mock(return_value=True)
        oracle.operation_siren_battle_result_grade = Mock(return_value="VICTORY")
        assert session.appear(NamedButton("BATTLE_STATUS_S"))
        assert not session.appear(NamedButton("BATTLE_STATUS_D"))
        oracle.operation_siren_battle_result_visible.return_value = False
        assert adapter.complete_operation_siren_combat_if_map_restored()
        assert not adapter.operation_siren_combat_committed()
