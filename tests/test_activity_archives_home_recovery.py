"""Original unknown-page recovery uses this list's typed Home control."""
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.frame import _FrameBoundSemanticOracle
from tests.semantic_support.observer_fixtures import FakeBackend, make_button, make_image, make_oracle, make_text, make_ui
from tests.test_game_tips_loading_presence import host


def frozen_host(drift=False):
    backend, live, _ = host(drift, 'activity-archives-home-r158.json')
    oracle = _FrameBoundSemanticOracle(backend.request, backend.foreground_component,
        backend.tap, live.fingerprint, frame_guard=lambda: None)
    adapter = AlasSemanticAdapter(live, lambda: None, frame_observation_oracle=lambda: oracle,
                                  input_frame_refresher=lambda: None)
    return backend, live, adapter


def _activity_summary():
    root = 'UICamera/Canvas/UIMain/BlackSunCoreActivityUI(Clone)/'
    top = root + 'adapt/TopPage/top/'
    page = root + 'page_list/BlackSunMainPage(Clone)/bg/'
    home = make_button('btn_home', top + 'btn_home', 1260, 52,
                       dict(left=1200, top=26, right=1260, bottom=78), raycast_top=None)
    b = FakeBackend([home, make_button('btn_back', top + 'btn_back', 35, 52),
                     make_button('Manualbtn', page + 'Manualbtn', 1000, 42),
                     make_button('fightbtn', page + 'list/fightbtn', 960, 615)])
    icon = make_image(home['path'], 'btn_home', dict(home['adb_bounds']))
    icon['raycast_target'] = True
    b.ui = make_ui([make_text('活动汇总', top + 'deco/Text'),
                    make_text('ACTIVITY', top + 'deco/Text/Text_1'),
                    make_text('纪念手册', page + 'Manualbtn/Manual')], images=[icon])
    live = make_oracle(b)
    reader = _FrameBoundSemanticOracle(b.request, b.foreground_component, b.tap, live.fingerprint,
                                        frame_guard=lambda: None)
    return b, reader, AlasSemanticAdapter(live, lambda: None, frame_observation_oracle=lambda: reader,
                                         input_frame_refresher=lambda: None)


@pytest.mark.parametrize('flow', ['commission', 'tactical', 'idle'])
def test_activity_summary_only_offers_original_return_to_home(flow):
    b, reader, adapter = _activity_summary()
    if flow == 'commission':
        adapter.begin_commission()
    if flow == 'tactical':
        adapter.begin_tactical()
    assert not adapter.appear('CAMPAIGN_WITHDRAW_CONFIRM')
    assert not adapter.appear('EVENT_LIST_CHECK')
    assert adapter.appear('GOTO_MAIN')
    b.buttons['buttons'].reverse()
    result = adapter.click('GOTO_MAIN')
    assert result.semantic_id == 'event/black-sun/home'
    assert adapter.click('GOTO_MAIN') == result
    assert b.taps == [(1230, 52)]


@pytest.mark.parametrize('case', ['duplicate', 'cover', 'title', 'button', 'bad_icon', 'moved', 'disabled',
                                  'blocked', 'skipped', 'truncated', 'stale', 'unsynced', 'foreign', 'other_page'])
def test_activity_summary_requires_the_same_unique_header_button_on_the_input_frame(case):
    b, reader, adapter = _activity_summary()
    assert adapter.appear('GOTO_MAIN')
    home = b.buttons['buttons'][0]
    if case == 'duplicate':
        b.buttons['buttons'].append(dict(home))
    if case == 'cover':
        b.buttons['buttons'].append(make_button('overlay', home['path'] + '/overlay', 1230, 52))
    if case == 'title':
        b.ui['texts'][0]['text'] = '其他活动'
    if case == 'button':
        home['raycast_top'] = False
    if case == 'bad_icon':
        home['raycast_top'] = True
        b.ui['images'][0]['sprite'] = 'buy'
    if case == 'moved':
        b.ui['images'][0]['adb_bounds']['left'] -= 2
    if case == 'disabled':
        home['interactable'] = False
    if case == 'blocked':
        b.buttons['buttons'].append(make_button('overlay', 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/x'))
    if case == 'skipped':
        b.ui['skipped_count'] = 1
    if case == 'truncated':
        b.ui['image_truncated'] = True
    if case == 'stale':
        b.snapshot['age_ms'] = 50000
    if case == 'unsynced':
        b.ui['generation'] += 1
    if case == 'foreign':
        b.foreground = 'other/.Activity'
    if case == 'other_page':
        b.buttons['buttons'].pop()
    b.buttons['button_count'] = len(b.buttons['buttons'])
    # The observation lease is frozen. Publish the change on the next
    # generation, just as the session does when preparing a real click.
    for projection in (b.snapshot, b.ui, b.buttons):
        projection['generation'] += 1
    current = _FrameBoundSemanticOracle(b.request, b.foreground_component, b.tap, reader.fingerprint,
                                        frame_guard=lambda: None)
    with adapter.prepared_input_frame(lambda: current), pytest.raises(SemanticGateClosed):
        adapter.click('GOTO_MAIN')
    assert not b.taps


@pytest.mark.parametrize('drift', [False, True])
def test_retained_activity_list_home_restores_main_without_archive_task_context(drift):
    backend, oracle, adapter = frozen_host(drift)
    assert adapter._goto_main_target() == 'archive/activity-list/home'
    assert adapter.appear('GOTO_MAIN') is True
    generation = backend.snapshot['generation']
    def arrive_main():
        backend.snapshot['generation'] = generation + 1
        backend.buttons['generation'] = generation + 1
        backend.buttons['buttons'] = [
            make_button('battle', 'UICamera/Canvas/UIOrigin/NewMainMellowTheme(Clone)/frame/right/1/battle'),
            make_button('formation', 'UICamera/Canvas/UIOrigin/NewMainMellowTheme(Clone)/frame/right/1/formation'),
        ]
        backend.buttons['button_count'] = 2
    backend.on_tap = arrive_main
    receipt = adapter.click('GOTO_MAIN')
    assert receipt.semantic_id == 'archive/activity-list/home'
    assert len(backend.taps) == 1
    assert oracle.main_page_visible()


@pytest.mark.parametrize('failure', ['duplicate', 'obscured', 'foreign', 'truncated',
                                    'wrong_sprite', 'image_obscured', 'wrong_bounds',
                                    'incoherent_ui', 'blocked'])
def test_invalid_activity_home_never_dispatches(failure):
    backend, oracle, adapter = frozen_host()
    home = next(b for b in backend.buttons['buttons'] if b['name'] == 'homeBtn')
    if failure == 'duplicate':
        backend.buttons['buttons'].append(dict(home))
        backend.buttons['button_count'] += 1
    elif failure == 'obscured':
        home['raycast_top'] = False
    elif failure == 'foreign':
        backend.snapshot['package'] = 'unrelated.package'
    elif failure == 'truncated':
        backend.buttons['truncated'] = True
    elif failure == 'blocked':
        backend.buttons['buttons'].append(make_button('custom_button_1(Clone)',
            'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/button_container/custom_button_1(Clone)'))
        backend.buttons['button_count'] += 1
    elif failure == 'incoherent_ui':
        backend.ui['generation'] += 5
    else:
        image = next(i for i in backend.ui['images'] if i['path'] == home['path'])
        if failure == 'wrong_sprite':
            image['sprite'] = 'purchase_button'
        elif failure == 'image_obscured':
            image['raycast_top'] = False
        else:
            image['adb_bounds'] = dict(image['adb_bounds'], right=image['adb_bounds']['right'] + 1)
    with pytest.raises(SemanticGateClosed):
        adapter.click('GOTO_MAIN')
    assert not backend.taps


def test_home_return_does_not_require_unrelated_main_battle_actionability():
    backend, oracle, adapter = frozen_host()
    oracle.wait_for = Mock(side_effect=AssertionError('ALAS owns navigation completion'))
    def arrive():
        backend.snapshot['generation'] += 1
        backend.buttons['generation'] += 1
        backend.buttons['buttons'] = [
            make_button('battle', 'root/frame/right/1/battle', raycast_top=False),
            make_button('formation', 'root/frame/right/1/formation', raycast_top=False),
        ]
        backend.buttons['button_count'] = 2
    backend.on_tap = arrive
    assert adapter.click('GOTO_MAIN').semantic_id == 'archive/activity-list/home'
    assert oracle.main_page_visible()
    assert oracle.enabled('main/battle') is False
    assert len(backend.taps) == 1
