"""Read an activated map coordinate without granting access to its detail or logger."""
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from alas_headless.adapter.en_restart import COMPONENT, PACKAGE
from alas_headless.adapter.task_lifecycle import TaskCapabilityUnavailable
from alas_headless.instances import device
from alas_headless.oracle.errors import SemanticReadUnavailable
from alas_headless.oracle.opsi_storage import inventory_page_key
from alas_headless.recovery_policy import evaluate
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_toggle, make_ui,
)
from tests.test_managed_recovery import case as case, fail, instance as instance, run_case as run_case
from tests.test_original_scheduler_strategy_copy import module
from tests.test_semantic_oracle_opsi_storage_loggers import ROOT, GRID


def inventory(generation=10, change=None, *, en=True):
    item = '110012' if change == 'wrong-id' else '100012'
    header = ROOT + 'adapt/blur_panel/adapt/top/'
    buttons = [
        dict(make_button('back_btn', header + 'back_btn', raycast_top=False if change == 'covered' else None),
             instance_id=-1),
        dict(make_button(item, GRID + item, raycast_top=None), instance_id=-3 if change == 'remount' else -2),
    ]
    if change == 'dialog':
        buttons.append(make_button('use', 'OverlayCamera/Overlay/UIMain/item_usage_panel/window/use_button'))
    if change == 'duplicate':
        buttons.append(dict(buttons[1], instance_id=-4))
    b = FakeBackend(buttons)
    root = GRID + item + '/bg/'
    texts = [make_text('Map Logger' if change == 'logger' else 'Map Coordinat..', root + 'name'),
             make_text('2' if change == 'quantity' else '1', root + 'icon_bg/count')]
    if change == 'double-name':
        texts.append(dict(texts[0]))
    if change == 'truncated-name':
        texts[0]['flags'] |= 0x10
    sprite = 'Wsairenluopanjihuo5' if change == 'wrong-icon' else 'Wluopanjihuo5'
    icon = make_image(root + 'icon_bg/icon', sprite)
    if change == 'overlay':
        texts.append(make_text('other', 'OverlayCamera/Overlay/UIMain/OtherPanel/Text'))
    tabs = [make_toggle(ROOT + 'adapt/topItems/bottom_back/types/' + tab, checked=(
        tab == ('material' if change == 'material' else 'properties')))
        for tab in ('material', 'properties', 'siren_weapon')]
    b.ui = make_ui(texts, toggles=tabs, images=[icon])
    if change == 'partial':
        b.ui['image_truncated'] = True
    if en:
        b.foreground = COMPONENT
    for part in (b.snapshot, b.buttons, b.ui):
        if en:
            part['package'] = PACKAGE
        part['generation'] = generation
    if change == 'split':
        b.ui['generation'] += 1
    r = make_oracle(b)
    if en:
        r.fingerprint = replace(r.fingerprint, package=PACKAGE, component=COMPONENT)
    return b, r


@pytest.mark.parametrize('case', ['expired', 'leased', 'foreign'])
def test_sample_scan_reacquires_only_an_expired_inventory_frame(case):
    from unittest.mock import Mock
    from alas_headless import AlasSemanticAdapter, AlasSemanticSession

    b, frozen = inventory(change='wrong-icon' if case == 'foreign' else None)
    _, live = inventory(change='split')
    live.operation_siren_sample_buttons = Mock(side_effect=AssertionError('live split read'))
    lease = [None if case == 'expired' else frozen]
    refresh = Mock(side_effect=lambda: lease.__setitem__(0, frozen))
    adapter = AlasSemanticAdapter(live, lambda: None, frame_observation_oracle=lambda: lease[0],
                                  input_frame_refresher=refresh)
    session = AlasSemanticSession.__new__(AlasSemanticSession)
    session.open = lambda: adapter
    if case == 'foreign':
        with pytest.raises(SemanticReadUnavailable):
            session.operation_siren_sample_buttons('TEMPLATE_STORAGE_OFFENSE')
    else:
        assert session.operation_siren_sample_buttons('TEMPLATE_STORAGE_OFFENSE') == ()
    assert refresh.call_count == int(case == 'expired')
    assert not b.taps and not b.swipes


def test_map_coordinate_is_not_a_logger_or_abyssal_checkout():
    b, r = inventory()
    assert r.operation_siren_storage_loggers_absent()
    items = r.operation_siren_storage_state().items
    assert [(i.item_type, i.item_id, i.count) for i in items] == [('OBSCURE', 100012, 1)]
    with pytest.raises(SemanticReadUnavailable, match='未打开或使用'):
        r.click_operation_siren_storage_item('OBSCURE')
    assert not b.taps and not b.swipes


@pytest.mark.parametrize('change', ['cn', 'wrong-id', 'wrong-icon', 'quantity', 'logger', 'partial',
                                    'truncated-name', 'double-name', 'split'])
def test_english_coordinate_requires_matching_typed_evidence(change):
    b, r = inventory(change=change, en=change != 'cn')
    with pytest.raises(SemanticReadUnavailable):
        # A split read has already seen generation 11. Looping the same
        # fixture back to 10 would test a regressing clock instead.
        r._operation_siren_storage_loggers_absent_once()
    assert not b.taps


@pytest.mark.parametrize('change', [None, 'covered', 'dialog', 'overlay', 'duplicate', 'remount',
                                    'partial', 'material', 'split'])
def test_relogin_requires_stable_unselected_inventory(monkeypatch, change):
    first, a = inventory()
    second, b = inventory(11, change)
    assert inventory_page_key(a, a.read_state(), a.read_ui_state())
    frames = iter((a, b))
    def frame():
        r = next(frames)
        return r, r.read_state(), r.read_ui_state()
    runtime = NS(component=COMPONENT, package=PACKAGE)
    session = NS(runtime_handle=NS(pid=1234, foreground_component=lambda: COMPONENT), open=lambda: NS(oracle=b))
    profile = NS(native_schedule=True, server='en-3', events=[],
                 bridge=NS(frame=frame, verify_environment=lambda: None, pid=1234))
    monkeypatch.setattr(device, 'current_pid', lambda _: 1234)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    if change is None:
        result = module.verify_running_client(runtime, session, 1234, en_profile=profile)
        assert result['mode'] == 'restart' and result['inherited'] == 'opsi-inventory'
    else:
        with pytest.raises(RuntimeError):
            module.verify_running_client(runtime, session, 1234, en_profile=profile)
    assert not first.taps and not second.taps


def test_inventory_recovery_needs_two_matching_owners_and_no_effects(run_case):
    c = run_case
    c.backend, _ = inventory(en=False)
    with pytest.raises(TaskCapabilityUnavailable):
        fail(c, SemanticReadUnavailable('unrecognized inventory'))
    case = c.record['recovery']
    assert case['decision'] == evaluate(case) == 'defer-local'
    a, b = case['samples']
    assert a['target'] == b['target'] == 'os/storage/back'
    assert a['inventory'] == b['inventory']
    for replacement, expected in [(None, 'unsafe-surface'), ('g' * 64, 'unsafe-surface'), ('a' * 64, 'waiting')]:
        altered = deepcopy(case)
        altered['samples'][1]['inventory'] = replacement
        assert evaluate(altered) == expected
    assert evaluate(dict(case, samples=[a, dict(b, target='os/globe/map')])) == 'unsafe-surface'
    assert evaluate(dict(case, pending=True)) == evaluate(dict(case, units=1)) == 'effect-unverified'
