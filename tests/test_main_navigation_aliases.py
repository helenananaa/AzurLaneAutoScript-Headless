"""Two native theme aliases must not press the same departing Main entry twice."""
import time

import pytest

from alas_headless import SemanticGateClosed
from tests.semantic_support.observer_fixtures import make_button
from tests.test_frame_post_input_foreground import session_for_meta


@pytest.mark.parametrize('entry', ['MAIN_GOTO_CAMPAIGN', 'MAIN_GOTO_SHOP', 'MAIN_GOTO_RESHMENU'])
@pytest.mark.parametrize('case', ['source', 'loading', 'expired', 'stale', 'other-input',
                                  'foreign', 'other-popup', 'missing', 'reset'])
def test_main_navigation_alias_during_transition(entry, case):
    b, session, _ = session_for_meta('main-tech-after-wait-r256.json')
    adapter = session.open()
    prior = adapter.click(entry)
    assert len(b.taps) == 1
    receipt, count, deadline = adapter._main_navigation_pending
    assert receipt is prior
    for part in (b.snapshot, b.buttons, b.ui):
        if case != 'stale':
            part['generation'] += 1
    if case in ('stale', 'foreign'):
        # Exercise the handoff itself, without waiting through the session's
        # full capture retry window on this deliberately frozen publication.
        adapter._fresh_input_oracle = lambda: adapter._live_oracle
    if case == 'loading':
        b.buttons['buttons'].append(make_button('Loading(Clone)', 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)'))
        b.buttons['button_count'] += 1
    elif case == 'expired':
        adapter._main_navigation_pending = (prior, count, time.monotonic() - 1)
    elif case == 'other-input':
        adapter._live_oracle._mark_input_dispatched()
    elif case == 'foreign':
        b.foreground = 'other/.Activity'
    elif case == 'other-popup':
        b.buttons['buttons'].append(make_button(
            'confirm', 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/button_container/confirm'))
        b.buttons['button_count'] += 1
    elif case == 'missing':
        b.buttons['buttons'] = [v for v in b.buttons['buttons'] if v['path'] != prior.path]
        b.buttons['button_count'] = len(b.buttons['buttons'])
    elif case == 'reset':
        adapter.reset_task_state()
        assert adapter._main_navigation_pending is None
    if case in ('source', 'loading'):
        assert adapter.click(entry + '_WHITE') is prior
        assert adapter._main_navigation_pending == (prior, count, deadline)
    elif case in ('other-input', 'reset'):
        second = adapter.click(entry + '_WHITE')
        assert second is not prior and second.generation > prior.generation
        assert len(b.taps) == 2
        return
    else:
        with pytest.raises(SemanticGateClosed):
            adapter.click(entry + '_WHITE')
    assert len(b.taps) == 1


@pytest.mark.parametrize('case', ['covered', 'reordered', 'missing', 'duplicate', 'foreign', 'popup',
                                  'inactive', 'wrong-link', 'other-screen'])
def test_shipyard_alias_only_reuses_a_main_tech_receipt_for_the_same_loading_menu(case):
    b, session, _ = session_for_meta('main-tech-after-wait-r256.json')
    adapter = session.open()
    entry = 'MAIN_GOTO_SHOP' if case == 'wrong-link' else 'MAIN_GOTO_RESHMENU'
    prior = adapter.click(entry)
    for part in b.snapshot, b.buttons, b.ui:
        part['generation'] += 8
    root = 'OverlayCamera/Overlay/UIMain/SelectTechnologyUI(Clone)/'
    paths = ['blur_panel/adapt/top/back', 'frame/bg/technology_btn', 'frame/bg/blueprint_btn', 'frame/bg/meta_btn']
    buttons = [make_button(path.rsplit('/', 1)[1], root + path, raycast_top=False) for path in paths]
    buttons.append(make_button('Loading(Clone)', 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)'))
    if case == 'reordered':
        buttons.reverse()
    elif case == 'missing':
        buttons.pop(2)
    elif case == 'duplicate':
        buttons.append(dict(buttons[2]))
    elif case == 'foreign':
        buttons[1]['path'] = 'Other/' + buttons[1]['path']
    elif case == 'inactive':
        buttons[1]['interactable'] = False
    elif case == 'popup':
        buttons.append(make_button('confirm', 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/button_container/confirm'))
    elif case == 'other-screen':
        buttons.pop()
    b.buttons.update(buttons=buttons, button_count=len(buttons))
    if case in ('covered', 'reordered'):
        assert adapter.click(entry + '_WHITE') is prior
    else:
        with pytest.raises(SemanticGateClosed):
            adapter.click(entry + '_WHITE')
    assert len(b.taps) == 1
