"""Native page edges reuse accepted receipts through their actual handoff."""
from copy import deepcopy
import json
from pathlib import Path
import time

import pytest

from alas_headless import AlasSemanticUnmapped, SemanticGateClosed
from tests.test_game_tips_loading_presence import host
from tests.semantic_support.observer_fixtures import make_button
from unittest.mock import Mock


def test_loading_academy_does_not_claim_a_campaign_withdrawal():
    from types import SimpleNamespace as NS
    _, oracle, adapter = host(False, 'commission-entry-loading-r157.json')
    oracle.academy_page_visible = lambda: True
    oracle.observation_target_present = lambda key: key == 'academy/page/back'
    oracle._blocking_rules = lambda *_: (NS(blocker_id='loading'), NS(blocker_id='academy-page'))
    assert not adapter.appear('WITHDRAW')
    assert not adapter.appear('CAMPAIGN_WITHDRAW_CONFIRM')
    assert oracle.input_dispatch_count == 0


def replace_frame(backend, fixture, *, generation=None):
    data = json.loads((Path(__file__).parent / 'fixtures' / fixture).read_text(encoding='utf8'))
    backend.snapshot = deepcopy(data['snapshot'])
    backend.buttons = deepcopy(data['buttons'])
    backend.ui = deepcopy(data['ui'])
    if generation is not None:
        # Offline replay ordering only; retained live fixtures remain untouched.
        for part in (backend.snapshot, backend.buttons, backend.ui):
            part['generation'] = generation


def handoff(direction, drift=False):
    entering = direction == 'enter'
    source = 'commission-return-reward-r157.json' if entering else 'commission-scrolled-r155.json'
    destination = 'commission-entry-loading-r157.json' if entering else 'commission-return-reward-r157.json'
    backend, oracle, adapter = host(drift, source)
    adapter._fresh_input_oracle = lambda: oracle
    name = 'REWARD_GOTO_COMMISSION' if entering else 'BACK_ARROW'
    first = adapter.click(name)
    assert len(backend.taps) == 1
    replace_frame(backend, destination, generation=first.generation + 1)
    return backend, oracle, adapter, name, first


@pytest.mark.parametrize('direction', ['enter', 'back'])
@pytest.mark.parametrize('drift', [False, True])
def test_real_accepted_edge_yields_same_receipt_without_repeating_input(direction, drift):
    backend, _, adapter, name, first = handoff(direction, drift)
    assert adapter.click(name) is first
    assert adapter.click(name) is first
    assert len(backend.taps) == 1


@pytest.mark.parametrize('case', ['expired', 'intervening-input', 'same-generation',
                                'stale', 'foreign-modal', 'unknown-destination'])
def test_old_receipt_never_bypasses_invalid_or_unrelated_current_state(case):
    backend, oracle, adapter, name, first = handoff('back')
    if case == 'expired':
        receipt, count, _ = adapter._commission_navigation_handoff
        adapter._commission_navigation_handoff = receipt, count, time.monotonic() - 1
    elif case == 'intervening-input':
        oracle.click('reward/page/back')
    elif case == 'same-generation':
        for part in (backend.snapshot, backend.buttons, backend.ui):
            part['generation'] = first.generation
    elif case == 'stale':
        backend.snapshot['age_ms'] = 10001
    elif case == 'foreign-modal':
        backend.buttons['buttons'].append(make_button('custom_button_1(Clone)',
            'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/button_container/custom_button_1(Clone)'))
        backend.buttons['button_count'] += 1
    else:
        backend.buttons['buttons'] = []
        backend.buttons['button_count'] = 0
    before = len(backend.taps)
    with pytest.raises((SemanticGateClosed, AlasSemanticUnmapped)):
        adapter.click(name)
    assert len(backend.taps) == before


def test_loading_with_foreign_modal_is_not_accepted_handoff():
    backend, _, adapter, name, _ = handoff('enter')
    backend.buttons['buttons'].append(make_button('custom_button_1(Clone)',
        'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/button_container/custom_button_1(Clone)'))
    backend.buttons['button_count'] += 1
    with pytest.raises(SemanticGateClosed):
        adapter.click(name)
    assert len(backend.taps) == 1


def test_real_reentry_after_another_input_can_send_new_back():
    backend, oracle, adapter, name, first = handoff('back')
    oracle.click('reward/page/back')
    replace_frame(backend, 'commission-scrolled-r155.json', generation=first.generation + 2)
    second = adapter.click(name)
    assert second is not first
    assert second.generation > first.generation
    assert len(backend.taps) == 3


@pytest.mark.parametrize('direction', ['enter', 'back'])
def test_accepted_source_screenshot_cannot_race_into_second_live_dispatch(direction):
    backend, _, adapter, name, first = handoff(direction)
    source = ('commission-return-reward-r157.json' if direction == 'enter'
              else 'commission-scrolled-r155.json')
    replace_frame(backend, source, generation=first.generation + 1)
    # r192 refused after this immutable source gave way to Loading at the
    # later live input reader. Do not enter that reader for an accepted edge.
    adapter._click_once = Mock(side_effect=AssertionError('duplicate live dispatch race'))
    assert adapter.click(name) is first
    adapter._click_once.assert_not_called()
    assert len(backend.taps) == 1


def test_accepted_source_wait_is_bounded_and_does_not_prevent_native_retry():
    backend, _, adapter, name, first = handoff('enter')
    replace_frame(backend, 'commission-return-reward-r157.json', generation=first.generation + 1)
    receipt, count, _ = adapter._commission_navigation_handoff
    adapter._commission_navigation_handoff = receipt, count, time.monotonic() - 1
    retry = adapter.click(name)
    assert retry is not first
    assert len(backend.taps) == 2


@pytest.mark.parametrize('name', ['GOTO_MAIN', 'BACK_ARROW'])
@pytest.mark.parametrize('covered', [True, False])
def test_en_back_waits_for_live_sidebar_after_one_accepted_input(name, covered):
    from types import SimpleNamespace
    from alas_headless.adapter.semantic.dispatch import DispatchAdapterPorts

    receipt = SimpleNamespace(semantic_id='commission/page/back', generation=100)
    live = Mock()
    live.fingerprint.package = 'com.YoStarEN.AzurLane'
    live.input_dispatch_count = 1
    adapter = SimpleNamespace(oracle=live, _live_oracle=live, _click_once=Mock(return_value=receipt))
    if covered:
        live.wait_for.side_effect = SemanticGateClosed('semantic wait timed out')
        with pytest.raises(SemanticGateClosed, match='timed out'):
            DispatchAdapterPorts.click(adapter, name)
    else:
        assert DispatchAdapterPorts.click(adapter, name) is receipt
    adapter._click_once.assert_called_once_with(name)
    live.wait_for.assert_called_once_with('reward/page/back', timeout_seconds=12.0, minimum_generation=100)


def test_reward_sidebar_home_handoff_reuses_latest_receipt_before_main_mounts():
    backend, oracle, adapter = host(fixture='commission-return-reward-r157.json')
    first = adapter.click('REWARD_GOTO_MAIN')
    assert first.semantic_id == 'reward/page/back'
    for part in (backend.snapshot, backend.buttons, backend.ui):
        part['generation'] += 1
    adapter._click_once = Mock(side_effect=AssertionError('departing sidebar dispatched twice'))
    assert adapter.click('REWARD_GOTO_MAIN') is first
    assert len(backend.taps) == 1


def test_covered_source_without_loading_never_reuses_accepted_edge():
    backend, _, adapter, name, first = handoff('enter')
    replace_frame(backend, 'commission-return-reward-r157.json', generation=first.generation + 1)
    target = next(b for b in backend.buttons['buttons'] if b['path'] == first.path)
    target['raycast_top'] = False
    with pytest.raises(SemanticGateClosed):
        adapter.click(name)
    assert len(backend.taps) == 1


@pytest.mark.parametrize('outcome', ['ready', 'stale', 'changed', 'modal', 'loading', 'covered'])
def test_sidebar_second_loading_frame_requires_same_actionable_source(outcome, monkeypatch):
    from types import SimpleNamespace as NS
    from alas_headless.adapter.semantic.dispatch_actions import DispatchActionsPorts

    monkeypatch.setattr(time, 'sleep', lambda _: None)
    live = Mock()
    live.read_state.side_effect = [NS(generation=10)] + [
        NS(generation=10 if outcome == 'stale' else 11 + i) for i in range(20)]
    loading = (NS(blocker_id='loading'),)
    def blockers(state, target):
        assert target == 'reward/page/back'
        if state.generation == 10 or outcome == 'loading':
            return loading
        return (NS(blocker_id='msgbox'),) if outcome == 'modal' else ()
    live._blocking_rules.side_effect = blockers
    live._unique.side_effect = lambda state, _: NS(
        path='other' if outcome == 'changed' and state.generation > 10 else 'sidebar',
        actionable=outcome != 'covered' and state.generation > 10)
    fresh = Mock()
    adapter = NS(oracle=Mock(), _live_oracle=live, _fresh_input_oracle=Mock(return_value=fresh),
                 _prepared_input_oracle=Mock())
    if outcome == 'ready':
        assert DispatchActionsPorts._click_reward_sidebar_back(adapter) is fresh.click.return_value
        fresh.click.assert_called_once_with('reward/page/back')
        assert adapter._prepared_input_oracle is None
    else:
        with pytest.raises(SemanticGateClosed):
            DispatchActionsPorts._click_reward_sidebar_back(adapter)
        fresh.click.assert_not_called()
    adapter.oracle.click.assert_not_called()
    live.click.assert_not_called()
