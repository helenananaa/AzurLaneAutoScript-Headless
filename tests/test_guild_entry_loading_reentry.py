"""An accepted Guild entry owns Loading; no fresh underlay input is sent."""
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.frame import _FrameBoundSemanticOracle
from tests.test_game_tips_loading_presence import host
from tests.test_frame_post_input_foreground import session_for_meta
from tests.semantic_support.observer_fixtures import make_button


def frozen_host(drift=False):
    b, original, _ = host(drift, 'guild-entry-loading-r151.json')
    o = _FrameBoundSemanticOracle(b.request, b.foreground_component, b.tap,
        original.fingerprint, frame_guard=lambda: None)
    a = AlasSemanticAdapter(o, lambda: None, frame_observation_oracle=lambda: o)
    # The retained r151 native action was accepted at generation13576.
    receipt = SimpleNamespace(semantic_id='main/guild', generation=13576)
    a._main_guild_entry_receipt = receipt
    a._main_guild_entry_input_count = o.input_dispatch_count
    a._main_guild_entry_until = time.monotonic() + 12
    return b, o, a, receipt


@pytest.mark.parametrize('drift', [False, True])
def test_exact_loading_reuses_entry_without_independent_underlay_read(drift):
    b, o, a, receipt = frozen_host(drift)
    assert o.read_state().generation == 13578
    assert [x.blocker_id for x in o._blocking_rules(o.read_state(), 'ui/absence-probe')] == ['loading']
    o.enabled = Mock(side_effect=AssertionError('independent underlay read adds a publication race'))
    assert a.click('MAIN_GOTO_GUILD_WHITE') is receipt
    o.enabled.assert_not_called()
    assert not b.taps


def test_departing_main_guild_alias_waits_for_loading_and_does_not_renew_entry():
    b, session, _ = session_for_meta('main-tech-after-wait-r256.json')
    a = session.open()
    first = a.click('MAIN_GOTO_GUILD')
    deadline = a._main_guild_entry_until
    for loading in (False, True):
        for data in (b.snapshot, b.buttons, b.ui):
            data['generation'] += 1
        if loading:
            b.buttons['buttons'].append(make_button('Loading(Clone)',
                'OverlayCamera/Overlay/UIOverlay/Loading(Clone)'))
            b.buttons['button_count'] = len(b.buttons['buttons'])
        assert a.click('MAIN_GOTO_GUILD_WHITE') is first
        assert a._main_guild_entry_until == deadline
        assert len(b.taps) == 1


def test_loading_after_an_intervening_input_cannot_acknowledge_an_old_guild_entry():
    b, o, a, _ = frozen_host()
    o._input_dispatch_count += 1
    with pytest.raises(SemanticGateClosed):
        a.click('MAIN_GOTO_GUILD')
    assert not b.taps


@pytest.mark.parametrize('case', ['no-entry', 'expired', 'foreign', 'truncated', 'mixed-modal'])
def test_loading_continuation_keeps_input_and_identity_boundaries(case, monkeypatch):
    b, o, a, receipt = frozen_host()
    if case in ('no-entry', 'expired'):
        # A retained, unchanged Loading frame must time out without input.
        now = time.monotonic()
        clock = SimpleNamespace(monotonic=Mock(side_effect=(now + t for t in range(0, 100, 5))), sleep=Mock())
        monkeypatch.setattr('alas_headless.adapter.semantic.dispatch_actions.time', clock)
    if case == 'no-entry':
        a._main_guild_entry_receipt = None
    elif case == 'expired':
        a._main_guild_entry_until = time.monotonic() - 1
    elif case == 'foreign':
        b.snapshot['package'] = 'other.package'
    elif case == 'truncated':
        b.buttons['truncated'] = True
    else:
        b.buttons['buttons'].append(make_button('custom_button_1(Clone)',
            'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/button_container/custom_button_1(Clone)'))
        b.buttons['button_count'] = len(b.buttons['buttons'])
    with pytest.raises(SemanticGateClosed):
        a.click('MAIN_GOTO_GUILD_WHITE')
    assert not b.taps


@pytest.mark.parametrize('change', ['clear', 'foreign', 'modal', 'intervening-input', 'unchanged'])
def test_guild_wait_before_dispatch_requires_a_new_uncovered_main_frame(monkeypatch, change):
    b, session, _ = session_for_meta('guild-entry-loading-r151.json')
    a = session.open()
    generation = b.snapshot['generation']
    def advance(_):
        assert not b.taps
        for data in (b.snapshot, b.buttons, b.ui):
            data['generation'] += change != 'unchanged'
        buttons = b.buttons['buttons']
        buttons[:] = [item for item in buttons if not item['path'].endswith('/Loading(Clone)')]
        if change == 'foreign':
            b.foreground = 'foreign/.Activity'
        elif change == 'modal':
            buttons.append(make_button('custom_button_1(Clone)',
                'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/button_container/custom_button_1(Clone)'))
        elif change == 'intervening-input':
            a._live_oracle._input_dispatch_count += 1
        b.buttons['button_count'] = len(buttons)
    clock = SimpleNamespace(monotonic=Mock(side_effect=range(0, 100, 5)), sleep=Mock(side_effect=advance))
    monkeypatch.setattr('alas_headless.adapter.semantic.dispatch_actions.time', clock)
    if change == 'clear':
        receipt = a.click('MAIN_GOTO_GUILD')
        assert receipt.semantic_id == 'main/guild' and receipt.generation > generation
        assert len(b.taps) == 1
    else:
        with pytest.raises(SemanticGateClosed):
            a.click('MAIN_GOTO_GUILD')
        assert not b.taps
    assert clock.sleep.called
