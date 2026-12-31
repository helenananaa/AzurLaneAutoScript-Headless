"""A Reward page sweep can start before the Hard chapter has unmounted."""

import pytest

from alas_headless import AlasSemanticAdapter, AlasSemanticUnmapped, SemanticGateClosed
from alas_headless.adapter.task_lifecycle import _current_task
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_oracle, make_text, make_ui,
)

ROOT = 'UICamera/Canvas/UIMain/LevelMainScene(Clone)/'


def make_chapter(kind='chapter'):
    buttons = [make_button('back_button', ROOT + 'top/top_chapter/back_button', 58, 54)]
    texts = []
    if kind != 'shell':
        buttons.append(make_button('btn_normal', ROOT + 'main/left_chapter/buttons/btn_normal', 100, 520))
        texts.append(make_text('马里亚纳风云上', ROOT + 'top/top_chapter/title_chapter/name'))
        for index in range(1, 5):
            base = ROOT + f'float/levels/items/Chapter_1120{index}/main'
            buttons.append(make_button('main', base, 175 + index * 135, 375, raycast_top=True))
            label = base + '/info/bk/title_form/'
            texts.extend((make_text(f'12–{index}  ', label + 'title_index'),
                          make_text(f'战斗{index}', label + 'title')))
    if kind == 'covered':
        buttons.append(make_button('custom_button_1(Clone)',
                                   'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/button_container/custom_button_1(Clone)'))
    if kind == 'disabled':
        buttons[0]['raycast_top'] = False
    if kind == 'other':
        buttons.append(make_button('btnHome', 'OverlayCamera/Overlay/UIMain/GameHallUI(Clone)/ad/topPanel/btnHome'))
    if kind == 'mixed':
        buttons.append(make_button('enter_main', ROOT + 'entrance/enters/enter_main', 339, 336))
    b = FakeBackend(buttons)
    b.ui = make_ui(texts)
    if kind == 'incoherent':
        b.ui['generation'] += 10
    return b, make_oracle(b)


@pytest.mark.parametrize('drift', [False, True])
def test_after_hard_original_reward_probe_distinguishes_chapter_and_entrance_without_input(drift):
    b, chapter = make_chapter()
    if drift:
        b.buttons['buttons'].reverse()
        b.ui['texts'].reverse()
        b.snapshot['optional'] = 27
    menu = FakeBackend([
        make_button('back_button', ROOT + 'top/top_chapter/back_button', 58, 54),
        make_button('enter_main', ROOT + 'entrance/enters/enter_main', 339, 336),
    ])
    for data in (menu.buttons, menu.ui, menu.snapshot):
        data['generation'] += 3
    entrance = make_oracle(menu)
    current = chapter
    adapter = AlasSemanticAdapter(entrance, lambda: None, frame_observation_oracle=lambda: current)
    token = _current_task.set('reward')
    try:
        adapter.begin_mission_reward(True, True)
        assert chapter.campaign_page_is_normal()
        assert adapter.appear('GAME_ROOM_CHECK') is False
        assert adapter.appear('CAMPAIGN_CHECK')
        assert adapter.appear('CAMPAIGN_MENU_CHECK') is False
        with pytest.raises((SemanticGateClosed, AlasSemanticUnmapped)):
            adapter.click('GAME_ROOM_CHECK')
        current = entrance
        assert adapter.appear('GAME_ROOM_CHECK') is False
        assert adapter.appear('CAMPAIGN_MENU_CHECK') is True
        assert not adapter.appear('CAMPAIGN_CHECK')
    finally:
        _current_task.reset(token)
    assert not b.taps and not menu.taps


@pytest.mark.parametrize('drift', [False, True])
def test_guild_inherits_chapter_during_dock_probe_without_mission(drift):
    b, reader = make_chapter()
    if drift:
        b.buttons['buttons'].reverse()
        b.ui['texts'].reverse()
    adapter = AlasSemanticAdapter(reader, lambda: None, frame_observation_oracle=lambda: reader)
    token = _current_task.set('guild')
    try:
        assert not adapter.appear('DOCK_CHECK')
        assert adapter.appear('CAMPAIGN_CHECK')
    finally:
        _current_task.reset(token)
    assert not b.taps


@pytest.mark.parametrize('kind', ['shell', 'incoherent', 'foreign'])
def test_unproven_chapter_without_mission_cannot_hide_dock(kind):
    b, reader = make_chapter(kind)
    if kind == 'foreign':
        b.snapshot['package'] = 'elsewhere'
    adapter = AlasSemanticAdapter(reader, lambda: None, frame_observation_oracle=lambda: reader)
    with pytest.raises((SemanticGateClosed, AlasSemanticUnmapped)):
        adapter.appear('DOCK_CHECK')
    assert not b.taps


@pytest.mark.parametrize('case', ['shell', 'covered', 'disabled', 'mixed', 'incoherent', 'foreign', 'other'])
def test_chapter_back_alone_never_grants_a_game_room_input(case):
    b, oracle = make_chapter(case)
    adapter = AlasSemanticAdapter(oracle, lambda: None, frame_observation_oracle=lambda: oracle)
    adapter.begin_mission_reward(True, True)
    if case == 'foreign':
        b.snapshot['package'] = 'other.package'
    if case == 'covered':
        # A reviewed overlay can already suppress page enumeration.
        assert adapter.appear('GAME_ROOM_CHECK') is False
    else:
        with pytest.raises((SemanticGateClosed, AlasSemanticUnmapped)):
            adapter.appear('GAME_ROOM_CHECK')
    with pytest.raises((SemanticGateClosed, AlasSemanticUnmapped)):
        adapter.click('GAME_ROOM_CHECK')
    assert not b.taps


def test_installed_ui_goto_from_chapter_sweeps_game_room_then_returns_via_menu():
    from copy import deepcopy
    from types import SimpleNamespace as NS
    from unittest.mock import Mock

    from tests.test_alas_config_branch_compatibility import method
    from tests.test_campaign_back_native_navigation import actual, advance

    backend, session = actual()
    menu = tuple(deepcopy(p) for p in (backend.snapshot, backend.buttons, backend.ui))
    source, _ = make_chapter()
    for dst, src in zip((backend.snapshot, backend.buttons, backend.ui),
                        (source.snapshot, source.buttons, source.ui)):
        fields = {k: dst[k] for k in ('generation', 'pid', 'package', 'driver_revision')}
        dst.clear()
        dst.update(src)
        dst.update(fields)
    destination = object()
    home = NS(name='GOTO_MAIN', clear_offset=Mock())
    pages = [NS(check_button=NS(name=name), parent=destination, links={destination: home})
             for name in ('GAME_ROOM_CHECK', 'CAMPAIGN_MENU_CHECK', 'CAMPAIGN_CHECK')]
    inputs, checked = [], []

    def update():
        if len(backend.taps) == 1:
            backend.snapshot, backend.buttons, backend.ui = menu
            advance(backend)
        else:
            advance(backend, arrived=True)

    def observe(button, **_):
        result = session.appear(button.name)
        if result:
            checked.append(button.name)
        return result

    def click(button):
        assert len(backend.taps) < 2
        result = session.click(button.name)
        inputs.append(result.semantic_id)

    backend.on_tap = update
    runner = NS(device=NS(semantic_adapter=session, screenshot=session.refresh_frame, click=click),
                interval_clear=Mock(), ui_button_interval_reset=Mock(), _check_semantic_client_version=Mock(),
                _handle_semantic_orphan_result=lambda: False, appear=observe,
                ui_page_appear=lambda **_: session.open()._require_frame_observation_oracle().main_page_visible(),
                ui_additional=Mock(side_effect=AssertionError('lost the chapter or menu')))
    native = method('module/ui/ui.py', 'UI', 'ui_goto', GOTO_MAIN=home,
                    Page=NS(init_connection=Mock(), iter_check_buttons=lambda: [],
                            iter_pages=lambda: pages, clear_connection=Mock()))
    token = _current_task.set('reward')
    try:
        session.refresh_frame()
        session.begin_mission_reward(True, True)
        native(runner, destination)
        assert checked == ['CAMPAIGN_CHECK', 'CAMPAIGN_MENU_CHECK']
        assert inputs == ['campaign-menu/page/back'] * 2
        assert len(backend.taps) == 2 and session.open().oracle.main_page_visible()
    finally:
        _current_task.reset(token)
        session.close()
