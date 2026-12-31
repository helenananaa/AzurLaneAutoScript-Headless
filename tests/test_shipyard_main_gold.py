"""Shipyard uses the actual home balance across the DR -> PR transition."""
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from tests.semantic_support.observer_fixtures import make_button
from tests.test_frame_post_input_foreground import session_for_meta

MAIN = [(716, 24, 780, 49)]
GOLD = 'OverlayCamera/Overlay/UIMain/NewMainMellowTheme(Clone)/frame/top/res/gold/Text'


def prepare(monkeypatch):
    b, session, _ = session_for_meta('main-tech-after-wait-r256.json')
    monkeypatch.setattr('alas_headless.adapter.task_lifecycle.current_semantic_task', lambda: 'shipyard')
    monkeypatch.setattr('alas_headless.adapter.semantic.session_tasks.time.sleep', lambda _: None)
    coin = next(t for t in b.ui['texts'] if t['path'] == GOLD)
    return b, session, coin


def tick(b):
    for part in b.snapshot, b.buttons, b.ui:
        part['generation'] += 1


@pytest.mark.parametrize('transition', ['missing', 'empty', 'loading', 'mounting', 'changed-input'])
def test_second_visit_waits_for_the_new_balance_without_reusing_the_first(monkeypatch, transition):
    b, session, coin = prepare(monkeypatch)
    assert session.ocr_text(MAIN, '0123456789IDSB') == '16955'
    if transition == 'loading':
        b.buttons['buttons'].append(make_button('Loading(Clone)', 'OverlayCamera/Overlay/UIOverlay/Loading(Clone)'))
        b.buttons['button_count'] += 1
    elif transition == 'mounting':
        coin['active_and_enabled'] = False
    elif transition == 'empty':
        coin['text'] = ''
    else:
        coin['active_in_hierarchy'] = False
    tick(b)
    session.refresh_frame()
    original = session.refresh_frame

    def mounted():
        if transition == 'changed-input':
            session.open()._live_oracle._mark_input_dispatched()
        if transition == 'loading':
            b.buttons['buttons'].pop()
            b.buttons['button_count'] -= 1
        coin.update(text='112578', active_and_enabled=True, active_in_hierarchy=True)
        tick(b)
        return original()

    session.refresh_frame = Mock(side_effect=mounted)
    if transition == 'changed-input':
        with pytest.raises(SemanticGateClosed, match='interrupted'):
            session.ocr_text(MAIN)
    else:
        assert session.ocr_text(MAIN, '0123456789IDSB') == '112578'
    session.refresh_frame.assert_called_once_with()
    assert not b.taps and not b.swipes


@pytest.mark.parametrize('case', ['duplicate', 'truncated', 'malformed', 'alphabet', 'popup', 'other-root',
                                  'never-mounts', 'stalled'])
def test_cannot_guess_coins_or_use_a_different_screen(monkeypatch, case):
    b, session, coin = prepare(monkeypatch)
    if case == 'duplicate':
        b.ui['texts'].append(dict(coin))
        b.ui['text_count'] += 1
    elif case == 'truncated':
        coin['flags'] |= 0x10
    elif case == 'malformed':
        coin['text'] = '1O00'
    elif case == 'popup':
        b.buttons['buttons'].append(make_button('confirm', 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/confirm'))
        b.buttons['button_count'] += 1
    elif case == 'other-root':
        coin['path'] = 'Other/' + GOLD
    elif case in ('never-mounts', 'stalled'):
        coin['active_in_hierarchy'] = False
    tick(b)
    session.refresh_frame()
    reader = session.open()._require_frame_observation_oracle()
    original = session.refresh_frame

    def refresh():
        if case == 'stalled':
            return reader
        tick(b)
        return original()

    session.refresh_frame = Mock(side_effect=refresh)
    if case in ('other-root', 'never-mounts', 'stalled'):
        with pytest.raises(AlasSemanticActionDeferred):
            session.ocr_text(MAIN)
        assert session.refresh_frame.call_count == 15
    else:
        with pytest.raises(SemanticGateClosed):
            session.ocr_text(MAIN, '123' if case == 'alphabet' else None)
        session.refresh_frame.assert_not_called()
    assert not b.taps and not b.swipes


@pytest.mark.parametrize('task,area', [('research', MAIN), ('shipyard', [(716, 24, 781, 49)])])
def test_unrelated_native_ocr_calls_still_reach_their_own_port(monkeypatch, task, area):
    _, session, _ = prepare(monkeypatch)
    monkeypatch.setattr('alas_headless.adapter.task_lifecycle.current_semantic_task', lambda: task)
    adapter = session.open()
    adapter.ocr_text = Mock(return_value='other')
    assert session.ocr_text(area) == 'other'
    adapter.ocr_text.assert_called_once_with(area, alphabet=None)
