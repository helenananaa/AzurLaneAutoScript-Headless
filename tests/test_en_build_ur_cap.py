"""EN permanent UR point-cap notice does not authorize the subsequent build order."""
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.en_restart import COMPONENT, PACKAGE
from alas_headless.oracle.contracts import BuildPool
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_oracle, make_text, make_toggle, make_ui,
)


def warning(gen, change='ready'):
    root = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/'
    gallery = 'UICamera/Canvas/UIMain/BuildShipUI(Clone)/BuildShipPoolsPageUI(Clone)/gallery/'
    confirm = root + 'button_container/custom_button_1(Clone)'
    cancel = root + 'button_container/custom_button_2(Clone)'
    buttons = [
        make_button('custom_button_1(Clone)', confirm, raycast_top=change != 'covered'),
        make_button('custom_button_2(Clone)', cancel),
        make_button('btnBack', root + 'top/btnBack'),
        make_button('start_btn', gallery + 'start_btn', raycast_top=False),
    ]
    if change == 'extra':
        buttons.append(make_button('another', 'Unrelated/another'))
    for index, button in enumerate(buttons):
        button['instance_id'] = index + (30 if change == 'remount' else 20)
    b = FakeBackend(buttons)
    title = "You've hit the points cap. You won't be able to gain any more points until you exchange for a UR. Build anyway?"
    text = [make_text(title + (' Spend gems?' if change == 'different' else ''), root + 'msg_panel/content'),
            make_text('Info', root + 'top/bg/infomation/title'),
            make_text('Purchase' if change == 'purchase' else 'Confirm', confirm + '/pic'),
            make_text('Cancel', cancel + '/pic')]
    pool = 'heavy' if change == 'pool' else 'light'
    toggles = [make_toggle(gallery + 'toggle_bg/bg/toggles/' + name + '(Clone)/frame', checked=pool == name)
               for name in ('light', 'heavy', 'special')]
    toggles += [make_toggle('UICamera/Canvas/UIOrigin/blur_panel/adapt/left_length/frame/tagRoot/build_btn',
                            checked=True), make_toggle(root + 'stopRemind', checked=change == 'reminder')]
    b.ui = make_ui(text, toggles, generation=gen)
    b.foreground = COMPONENT
    for doc in (b.snapshot, b.buttons, b.ui):
        doc['package'] = PACKAGE
        doc['generation'] = gen
    if change == 'mixed':
        b.ui['generation'] += 1
    if change == 'truncated':
        b.ui['image_truncated'] = True
    reader = make_oracle(b)
    reader.fingerprint = replace(reader.fingerprint, package=PACKAGE, component=COMPONENT)
    return b, reader


@pytest.mark.parametrize('case', ['ready', 'repeat', 'older', 'unowned', 'unprobed', 'pool', 'different',
                                  'purchase', 'reminder', 'extra', 'remount', 'mixed', 'covered', 'truncated',
                                  'foreign', 'changed-input', 'generic', 'order'])
def test_ur_warning_needs_native_preparation_and_fresh_matching_proof(monkeypatch, case):
    monkeypatch.setattr('alas_headless.adapter.semantic.build.time.sleep', lambda _: None)
    first, r = warning(10)
    second, later = warning({'repeat': 10, 'older': 9}.get(case, 11), case)
    a = AlasSemanticAdapter(r, lambda: None)
    a.begin_build()
    a._fresh_input_oracle = lambda: later
    a._frame_or_live_observation_oracle = lambda: r
    c = a._build_context
    c.prep_opened = case != 'unowned'
    c.prep_pool, c.prep_entry = BuildPool.LIGHT, NS(generation=6)
    if case == 'foreign':
        second.foreground = 'elsewhere'
    if case == 'changed-input':
        later._mark_input_dispatched()
    if case not in ('unprobed', 'unowned'):
        assert a.appear('POPUP_CANCEL') and a.appear('POPUP_CONFIRM')
    alias = {'generic': 'POPUP_CONFIRM', 'order': 'POPUP_CONFIRM_GACHA_ORDER'}.get(case, 'POPUP_CONFIRM_GACHA_PREP')
    if case == 'ready':
        assert a.click(alias).semantic_id == 'build/warning/confirm'
        assert not a.appear('BUILD_SUBMIT_ORDERS')
    with pytest.raises(SemanticGateClosed):
        a.click(alias)
    assert not first.taps and len(second.taps) == int(case == 'ready')


@pytest.mark.parametrize('change', ['pool', 'count', 'cost', 'not-validated'])
def test_build_order_check_preserves_the_pool_and_accepted_quote(change):
    b, reader = warning(14)
    a = AlasSemanticAdapter(reader, lambda: None)
    a.begin_build()
    c = a._build_context
    c.prep_opened = True
    c.prep_validated = change != 'not-validated'
    c.prep_order, c.prep_pool = (1, 1, 600), BuildPool.LIGHT
    c.coins_owned = 20000
    reader.enabled = Mock(return_value=False)
    reader.build_selected_pool = lambda: BuildPool.HEAVY if change == 'pool' else BuildPool.LIGHT
    reader.build_submit_state = lambda: NS(count=2 if change == 'count' else 1,
        cubes_owned=10, cubes_required=1, coins_required=700 if change == 'cost' else 600)
    with pytest.raises(SemanticGateClosed, match='pool, amount or quote'):
        a.click('POPUP_CONFIRM_GACHA_ORDER')
    assert not b.taps
