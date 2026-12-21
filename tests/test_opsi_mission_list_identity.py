"""The selected all-tasks panel may share its label with the story tab."""

from dataclasses import replace
import pytest

from alas_headless.semantic_oracle import SemanticGateClosed
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_buttons, make_image, make_oracle, make_text, make_ui,
)

ROOT = 'OverlayCamera/Overlay/UIMain/WorldInformationUI(Clone)/adapt/'
TITLE = ROOT + 'right_panel/title/'
ROW = ROOT + 'right_panel/main/viewport/content/task_tpl/base_panel/'


def mission_panel():
    entrance = make_button('information_button',
        'LevelCamera/Canvas/LevelOrigin/top/adapt/right_stage/btn_list/dock/information_button',
        raycast_top=None)
    close = make_button('close_btn', TITLE + 'close_btn', raycast_top=None)
    go = make_button('btn_go', ROW + 'btn_go', x=1070, y=220,
                     bounds=dict(left=1024, top=203, right=1116, bottom=238), raycast_top=None)
    backend = FakeBackend([entrance, close, go])
    backend.ui = make_ui([
        make_text('主线历程', TITLE + 'task_main'),
        make_text('主线历程', TITLE + 'task_all'),
        make_text('作战情报', ROOT + 'left_panel/title/Text'),
        make_text('普通作战：仲裁机关', ROW + 'base_show/title/Text',
                  bounds=dict(left=568, top=181, right=775, bottom=212)),
    ], images=[make_image(TITLE + 'task_all/selected_line', 'white_dot')])
    return backend, make_oracle(backend)


def test_en_missions_excludes_arbiter_and_requires_active_tab(monkeypatch):
    backend, oracle = mission_panel()
    for item, text in zip(backend.ui["texts"], ("Story Progress", "Missions", "Operation Info ", "Arbiter (Normal)")):
        item["text"] = text
    with pytest.raises(SemanticGateClosed):
        oracle.operation_siren_month_boss_difficulty()
    for snapshot in (backend.snapshot, backend.buttons, backend.ui):
        snapshot["package"] = "com.YoStarEN.AzurLane"
    oracle.fingerprint = replace(oracle.fingerprint, package=backend.ui["package"])
    assert oracle.operation_siren_month_boss_difficulty() == "normal"
    assert not oracle.operation_siren_mission_checkout_available(exclude_monthly_boss=True)
    backend.ui["texts"][-1]["text"] = "Port Defense III"
    assert oracle.operation_siren_mission_checkout_available(exclude_monthly_boss=True)
    backend.ui["texts"][-1]["text"] = "File Mission 141-1"
    monkeypatch.setattr("alas_headless.adapter.task_lifecycle.current_semantic_task", lambda: "opsi_daily")
    assert not oracle.operation_siren_mission_checkout_available()
    with pytest.raises(SemanticGateClosed):
        oracle.click_operation_siren_mission_checkout()
    assert not backend.taps
    monkeypatch.setattr("alas_headless.adapter.task_lifecycle.current_semantic_task", lambda: "opsi_archive")
    assert oracle.operation_siren_mission_checkout_available()
    backend.ui["images"][0]["path"] = TITLE + "task_main/selected_line"
    assert not oracle.operation_siren_mission_list_visible()
    assert not backend.taps


def test_selected_all_tab_preserves_monthly_boss_exclusion_and_blocks_underlay():
    backend, oracle = mission_panel()
    backend.ui['texts'].reverse()
    backend.ui['extra_metadata'] = True
    assert oracle.operation_siren_mission_list_visible()
    assert oracle.operation_siren_month_boss_difficulty() == 'normal'
    assert not oracle.operation_siren_mission_checkout_available(exclude_monthly_boss=True)
    assert not oracle.enabled('os/map/mission-list')
    with pytest.raises(SemanticGateClosed):
        oracle.click('os/map/mission-list')
    assert not backend.taps
    assert oracle.click('os/mission-list/close').semantic_id == 'os/mission-list/close'
    backend.buttons = make_buttons(backend.buttons['buttons'][:1])
    backend.ui = make_ui([])
    assert oracle.enabled('os/map/mission-list')


def test_drifted_all_tab_still_exposes_normal_mission_below_arbiter():
    backend, oracle = mission_panel()
    daily = make_button('btn_go', ROW.replace('task_tpl/', 'task_tpl(Clone)/') + 'btn_go',
                        x=1070, y=350, bounds=dict(left=1024, top=333, right=1116, bottom=368),
                        raycast_top=None)
    backend.buttons = make_buttons([daily, *backend.buttons['buttons']])
    assert oracle.operation_siren_mission_checkout_available(exclude_monthly_boss=True)
    receipt = oracle.click_operation_siren_mission_checkout(exclude_monthly_boss=True)
    assert receipt.path == daily['path']
    assert backend.taps == [(1070, 350)]


@pytest.mark.parametrize('case', ['story', 'both', 'no-header', 'unknown', 'duplicate', 'truncated'])
def test_unproven_panel_cannot_authorize_rows_or_expose_the_map(case):
    backend, oracle = mission_panel()
    texts, images = backend.ui['texts'], backend.ui['images']
    if case == 'story':
        images[0]['path'] = TITLE + 'task_main/selected_line'
    elif case == 'both':
        images.append(make_image(TITLE + 'task_main/selected_line', 'white_dot'))
    elif case == 'no-header':
        texts.pop(2)
    elif case == 'unknown':
        texts[1]['text'] = '其他'
    elif case == 'duplicate':
        texts.append(dict(texts[1]))
    else:
        images[0]['flags'] |= 0x10
    backend.ui = make_ui(texts, images=images)
    assert not oracle.operation_siren_mission_list_visible()
    assert not oracle.enabled('os/map/mission-list')
    with pytest.raises(SemanticGateClosed):
        oracle.click_operation_siren_mission_checkout()
    assert not backend.taps
