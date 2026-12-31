"""The native META catalogue remains its page after leaving focused detail."""
import copy
import pytest

from alas_headless import SemanticGateClosed, AlasSemanticUnmapped
from tests.test_game_tips_loading_presence import host
from tests.semantic_support.observer_fixtures import make_button


def catalogue(drift=False):
    backend, oracle, adapter = host(drift, 'meta-catalogue-exercise-r715.json')
    generation = max(p['generation'] for p in (backend.snapshot, backend.buttons, backend.ui))
    for part in (backend.snapshot, backend.buttons, backend.ui): part['generation'] = generation
    adapter._exercise_pending = True
    return backend, oracle, adapter


@pytest.mark.parametrize('drift', [False, True])
def test_retained_catalogue_reaches_existing_native_meta_back_edge(drift):
    backend, oracle, adapter = catalogue(drift)
    assert oracle.meta_character_page_visible()
    assert adapter.appear('META_CHECK') is True
    assert adapter.appear('EXERCISE_CHECK') is False
    assert adapter.appear('GOTO_MAIN') is True
    receipt = adapter.click('GOTO_MAIN')
    assert receipt.semantic_id == 'meta/character/back'
    assert len(backend.taps) == 1


@pytest.mark.parametrize('damage', ['foreign', 'stale', 'truncated', 'duplicate-back', 'modal', 'covered-back'])
def test_catalogue_does_not_authorize_invalid_or_obscured_return(damage):
    backend, oracle, adapter = catalogue()
    back = next(b for b in backend.buttons['buttons'] if b['path'].endswith('/adapt/top/back'))
    if damage == 'foreign': backend.foreground = 'other/.Activity'
    elif damage == 'stale': backend.snapshot['age_ms'] = 100000
    elif damage == 'truncated': backend.buttons['truncated'] = True
    elif damage == 'duplicate-back': backend.buttons['buttons'].append(copy.deepcopy(back))
    elif damage == 'covered-back': back['raycast_top'] = False
    else: backend.buttons['buttons'].append(make_button('confirm',
        'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/button_container/custom_button_1(Clone)'))
    backend.buttons['button_count'] = len(backend.buttons['buttons'])
    with pytest.raises((SemanticGateClosed, AlasSemanticUnmapped)):
        adapter.click('GOTO_MAIN')
    assert not backend.taps


def test_shared_back_without_catalogue_never_invents_meta_page():
    backend, oracle, _ = catalogue()
    backend.buttons['buttons'] = [b for b in backend.buttons['buttons'] if '/MetaCharacterUI(Clone)/' not in b['path']]
    backend.buttons['button_count'] = len(backend.buttons['buttons'])
    assert oracle.meta_character_page_visible() is False


@pytest.mark.parametrize('probe', [
    'CAMPAIGN_WITHDRAW_CONFIRM', 'WITHDRAW', 'GET_ITEMS_1', 'GET_ITEMS_2', 'GET_ITEMS_3', 'GET_SHIP',
    'MAP_PREPARATION', 'FLEET_PREPARATION', 'RAID_FLEET_PREPARATION',
    'GAME_TIPS', 'RPG_HOME', 'GET_MISSION', 'MONTHLY_PASS_NOTICE', 'GOTO_MAIN_WHITE', 'PLAYER_CHECK',
])
@pytest.mark.parametrize('drift', [False, True])
def test_shop_can_probe_retained_catalogue_before_menu_mounts(probe, drift):
    from alas_headless.adapter.task_lifecycle import _current_task
    b, o, a = catalogue(drift)
    a._exercise_pending = False
    token = _current_task.set('shop_frequent')
    try:
        assert o.meta_catalogue_navigation_visible()
        assert not o.meta_character_menu_visible()
        assert not a.appear(probe)
        assert a.appear('META_CHECK')
        assert a.appear('GOTO_MAIN')
        assert not b.taps
    finally:
        _current_task.reset(token)


@pytest.mark.parametrize('case', ['story', 'unknown', 'award', 'covered', 'no-banner', 'duplicate'])
def test_retained_catalogue_never_overrides_a_different_foreground(case):
    b, o, _ = catalogue()
    controls = b.buttons['buttons']
    if case == 'covered':
        next(v for v in controls if v['path'].endswith('/adapt/top/back'))['raycast_top'] = False
    elif case == 'no-banner':
        controls[:] = [v for v in controls if 'BannerTpl' not in v['path']]
    elif case == 'duplicate':
        controls.append(copy.deepcopy(next(v for v in controls if v['path'].endswith('/adapt/top/back'))))
    else:
        controls.append(make_button('extra', 'OverlayCamera/Overlay/UIMain/' + {
            'award': 'AwardInfoUI(Clone)/items/close', 'story': 'StoryUI(Clone)/skip',
            'unknown': 'UnknownPanel(Clone)/extra'}[case]))
    b.buttons['button_count'] = len(controls)
    if case == 'duplicate':
        with pytest.raises(SemanticGateClosed):
            o.meta_catalogue_navigation_visible()
    else:
        assert not o.meta_catalogue_navigation_visible()
    assert not b.taps
