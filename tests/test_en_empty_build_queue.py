"""The EN empty-queue return is navigation, not an all-launch operation."""
from dataclasses import replace
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.en_restart import COMPONENT, PACKAGE
from alas_headless.oracle.errors import SemanticNavigationPending
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_oracle, make_text, make_toggle, make_ui,
)


def queue_page(gen, *, invalid=None, pool=False):
    queue = 'UICamera/Canvas/UIMain/BuildShipDetailUI1(Clone)/'
    blur = 'OverlayCamera/Overlay/UIMain/blur_panel/adapt/'
    tabs = blur + 'left_length/frame/tagRoot/'
    buttons = [make_button('back_btn', blur + 'top/back_btn')]
    if pool:
        gallery = 'UICamera/Canvas/UIMain/BuildShipUI(Clone)/BuildShipPoolsPageUI(Clone)/gallery/'
        buttons += [make_button('start_btn', gallery + 'start_btn')]
    else:
        buttons += [make_button('quick_count', queue + 'adapt/quick_count'),
                    make_button('all_launch', queue + 'adapt/all_launch', raycast_top=None)]
    if invalid == 'reward':
        buttons.append(make_button('claim', 'Foreign/Rewards/claim'))
    for index, button in enumerate(buttons, 1):
        button['instance_id'] = index + (100 if invalid == 'remount' else 0)
    labels = [make_text('2', queue + 'title/value'), make_text('25', queue + 'adapt/quick_count/value')]
    if invalid == 'timer':
        labels.append(make_text('00:12:00', queue + 'list_single_line/content/project_1/frame/buiding/timer/Text'))
    backend = FakeBackend(buttons)
    backend.ui = make_ui([] if pool else labels, toggles=[
        make_toggle(tabs+'queue_btn', checked=not pool),
        make_toggle(tabs+'build_btn', checked=pool, raycast_top=invalid != 'blocked')])
    backend.foreground = COMPONENT
    for part in (backend.buttons, backend.ui, backend.snapshot):
        part.update(package=PACKAGE, generation=gen)
    if invalid == 'truncated':
        backend.ui['image_truncated'] = True
    if invalid == 'mixed':
        backend.ui['generation'] += 1
    r = make_oracle(backend)
    r.fingerprint = replace(r.fingerprint, package=PACKAGE, component=COMPONENT)
    return backend, r


@pytest.mark.parametrize('case', ['ok', 'same', 'cover', 'no-progress', 'remount', 'timer', 'reward',
                                   'blocked', 'truncated', 'mixed', 'foreign', 'intervening'])
def test_native_finish_on_empty_queue_can_only_go_back_to_pools_once(monkeypatch, case):
    monkeypatch.setattr('alas_headless.adapter.semantic.build.time.sleep', lambda _: None)
    b, first = queue_page(10)
    adapter = AlasSemanticAdapter(first, lambda: None, build_submit_budget=1)
    adapter.begin_build()
    assert first.build_queue_empty()
    assert not first.build_queue_all_launch_available(allow_empty=True)
    with pytest.raises(SemanticGateClosed):
        first.click_build_empty_queue_return()
    assert not b.taps
    adapter._frame_or_live_observation_oracle = lambda: first
    assert adapter.appear('BUILD_FINISH_ORDERS')
    before, fresh = queue_page(10 if case == 'no-progress' else 11, invalid=case)
    if case == 'foreign':
        before.foreground = 'elsewhere'
    if case == 'intervening':
        fresh._mark_input_dispatched()
    destination = []
    for gen in (12, 13):
        _, after = queue_page(gen, pool=case == 'ok', invalid='reward' if case == 'cover' else None)
        after._mark_input_dispatched()
        destination.append(after)
    adapter._fresh_input_oracle = Mock(side_effect=[fresh] * 6 if case == 'no-progress'
                                      else [fresh, *destination] + [destination[-1]] * 30)
    if case == 'ok':
        assert adapter.click('BUILD_FINISH_ORDERS').semantic_id == 'build/nav/pools'
    else:
        with pytest.raises(SemanticNavigationPending if case == 'same' else SemanticGateClosed):
            adapter.click('BUILD_FINISH_ORDERS')
    sent = case in ('ok', 'same', 'cover')
    assert len(before.taps) == int(sent) and not b.taps
    if sent:
        assert not adapter.appear('BUILD_FINISH_ORDERS')
        with pytest.raises(SemanticGateClosed):
            adapter.click('BUILD_FINISH_ORDERS')
        assert len(before.taps) == 1
    assert adapter._action_ledger.remaining('build.submit') == 1


def test_empty_handoff_cannot_hide_the_new_order_queue():
    from types import SimpleNamespace as NS
    from alas_headless.oracle.contracts import BuildPool
    from alas_headless.semantic_oracle import ActionReceipt

    b, reader = queue_page(20, pool=True)
    a = AlasSemanticAdapter(reader, lambda: None, build_submit_budget=1)
    a.begin_build()
    c = a._build_context
    c.empty_return = c.prep_opened = c.prep_validated = True
    c.coins_owned = 4000
    c.prep_pool, c.prep_order = BuildPool.LIGHT, (1, 1, 600)
    reader.enabled = Mock(return_value=False)
    reader.build_selected_pool = lambda: BuildPool.LIGHT
    reader.build_submit_state = lambda: NS(count=1, cubes_owned=10, cubes_required=1, coins_required=600)
    target = reader.read_state().buttons[-1]
    reader.click = Mock(return_value=ActionReceipt('build/prep/confirm', 20,
                        target.point, target.bounds, target.path))
    assert a.click('POPUP_CONFIRM_GACHA_ORDER').capability_id == 'build.submit'
    assert not c.empty_return and c.empty_offer is None
    reader.click.assert_called_once_with('build/prep/confirm')
    _, latest = queue_page(21, invalid='timer')
    latest.build_queue_all_launch_visible = Mock(return_value=True)
    a._live_oracle = latest
    assert a.appear('BUILD_FINISH_ORDERS')
    latest.build_queue_all_launch_visible.assert_called_once()
    assert not b.taps


@pytest.mark.parametrize('case', ['countdown', 'missing-button', 'truncated', 'mixed', 'blocked', 'reward'])
def test_pending_construction_only_proves_readonly_startup(case):
    b, reader = queue_page(10, invalid=case)
    path = 'UICamera/Canvas/UIMain/BuildShipDetailUI1(Clone)/list_single_line/content/project_1/frame/buiding/'
    b.ui['texts'].append(make_text('01:01:59', path + 'timer/Text'))
    b.ui['text_count'] += 1
    if case != 'missing-button':
        b.buttons['buttons'].append(dict(make_button('quick_btn', path + 'quick_btn'), instance_id=50))
        b.buttons['button_count'] += 1
    state, ui = reader.read_state(), reader.read_ui_state()
    if case == 'countdown':
        assert reader.en_pending_build_queue(state, ui)[2] == (3719,)
        assert reader.en_empty_build_queue(state, ui) is None
    else:
        assert reader.en_pending_build_queue(state, ui) is None
    assert b.taps == []
