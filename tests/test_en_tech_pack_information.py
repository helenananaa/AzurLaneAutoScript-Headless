"""EN Tech Pack detail evidence stays bound to the exact inventory cell."""
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.en_capacity import inventory_selection
from alas_headless.adapter.en_restart import PACKAGE, COMPONENT
from alas_headless.instances import device
from alas_headless.oracle.en_tech_pack import ROOT, information
from tests.test_game_tips_loading_presence import host
from tests.test_original_scheduler_strategy_copy import module

DESCRIPTION = ('Contains 1 piece of Common Eagle faction gear:\nContains Common gear\n'
               'May combine <color=#ffde38>5</color> to craft <color=#ffde38>1</color> '
               '<color=#60a9ff>T2 Eagle Tech Pack</color>')


def grid(change=None, step=0):
    b, r, a = host(fixture='storage-bottom-items-r37.json')
    r.fingerprint = replace(r.fingerprint, package=PACKAGE, component=COMPONENT)
    b.foreground = COMPONENT
    for part in (b.snapshot, b.buttons, b.ui):
        part['package'] = PACKAGE
        part['generation'] += step
    for entry in b.ui['texts']:
        if entry['path'].endswith('/item_grid/311/bg/name'):
            entry['text'] = 'T1 Royal T..' if change == 'foreign-label' else 'T1 Eagle T..'
        if entry['path'].endswith('/item_grid/311/bg/icon_bg/count'):
            entry['text'] = '1' if change == 'one-left' else '3300' if change == 'used' else '3301'
    for btn in b.buttons['buttons']:
        if '/topItems/adapt/select_panel/' in btn['path']:
            btn['raycast_top'] = change == 'different-panel'
        if btn['name'] == '311':
            if change == 'covered':
                btn['raycast_top'] = False
            if change == 'remount':
                btn['instance_id'] -= 5000
    return b, r, a


def panel(change=None, step=0):
    b, r, a = host(fixture='storage-box-detail-r37.json')
    r.fingerprint = replace(r.fingerprint, package=PACKAGE, component=COMPONENT)
    b.foreground = COMPONENT
    for part in (b.snapshot, b.buttons, b.ui):
        part['package'] = PACKAGE
        part['generation'] += step
    labels = {
        'window/actions/use_one_button/pic': 'Use',
        'window/actions/compose_button/pic': 'Compose',
        'window/item/display_panel/name_container/name/Text': 'T1 Eagle Tech Pack',
        'window/item/display_panel/desc/Text': DESCRIPTION,
        'window/item/left/own/label': 'Owned:',
        'window/top/bg/infomation/title': 'Info',
    }
    if change == 'different-title':
        labels['window/item/display_panel/name_container/name/Text'] = 'T2 Eagle Tech Pack'
    if change == 'description':
        labels['window/item/display_panel/desc/Text'] = DESCRIPTION.replace('Eagle', 'Royal')
    if change == 'use-label':
        labels['window/actions/use_one_button/pic'] = 'Compose'
    for t in b.ui['texts']:
        if t['path'] == ROOT + 'window/item/left/own/Text' and change == 'amount':
            t['text'] = '30'
        if t['path'].removeprefix(ROOT) in labels:
            t['text'] = labels[t['path'].removeprefix(ROOT)]
        if t['path'].endswith('/item_grid/311/bg/name'):
            t['text'] = 'T1 Royal T..' if change == 'underlying' else 'T1 Eagle T..'
    for btn in b.buttons['buttons']:
        if btn['path'] in (ROOT + 'window/top/btnBack', ROOT + 'window/actions/use_one_button'):
            btn['raycast_top'] = change != 'covered'
        if btn['name'] == '311' and change == 'remount':
            btn['instance_id'] -= 5000
        if btn['name'] == 'compose_button' and change == 'other-input':
            btn['raycast_top'] = True
    if change == 'duplicate':
        b.buttons['buttons'].append(dict(next(v for v in b.buttons['buttons'] if v['name'] == '311')))
        b.buttons['button_count'] += 1
    if change == 'partial':
        b.ui['image_truncated'] = True
    if change == 'split':
        b.ui['generation'] += 1
    if change == 'wrong-icon':
        for image in b.ui['images']:
            if image['path'].endswith('/item_grid/311/bg/icon_bg/icon'):
                image['sprite'] = '30003'
    if change == 'reordered':
        b.ui['images'].reverse()
        b.ui['texts'].reverse()
    return b, r, a


def verify_startup(monkeypatch, first, second):
    pid = first.fingerprint.expected_pid
    runtime = NS(package=PACKAGE, component=COMPONENT)
    session = NS(runtime_handle=NS(pid=pid, foreground_component=lambda: COMPONENT), open=lambda: NS(oracle=second))
    bridge = NS(pid=pid, verify_environment=Mock(), frame=Mock(side_effect=[
        (r, r.read_state(), r.read_ui_state()) for r in (first, second)]))
    profile = NS(native_schedule=True, server='en-3', events=[], bridge=bridge)
    monkeypatch.setattr(device, 'current_pid', lambda _: pid)
    monkeypatch.setattr(module, 'time', NS(sleep=lambda _: None, monotonic=Mock(side_effect=[0, 13])))
    return module.verify_running_client(runtime, session, pid, en_profile=profile)


@pytest.mark.parametrize('change', ['complete', 'reordered', 'remount', 'different-title', 'description',
                                    'use-label', 'amount', 'underlying', 'other-input', 'covered',
                                    'duplicate', 'partial', 'split', 'wrong-icon'])
def test_inherited_pack_may_verify_the_selected_server_only(monkeypatch, change):
    b, first, _ = panel()
    c, second, _ = panel(change, step=1)
    assert information(first, first.read_state(), first.read_ui_state())
    if change in ('complete', 'reordered'):
        startup = verify_startup(monkeypatch, first, second)
        assert startup['mode'] == 'restart' and startup['inherited'] == 'storage-tech-pack-info'
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            verify_startup(monkeypatch, first, second)
    assert not b.taps and not c.taps


@pytest.mark.parametrize('change', ['valid', 'not-bound', 'different-slot', 'foreign', 'compose'])
def test_pack_detail_needs_current_typed_identity_before_opening_quantity(change):
    b, r, _ = panel()
    state = r.read_state()
    page = information(r, state, r.read_ui_state())
    key = page.key(state)
    if change == 'foreign':
        b.foreground = 'elsewhere/.Activity'
    if change == 'not-bound':
        key = None
    if change == 'different-slot':
        key = key[:-3] + (777,) + key[-2:]
    def open_quantity():
        return r.click_storage_box_detail('compose' if change == 'compose' else 'use',
            expected_name=page.name, expected_rarity=1, inspected=key)
    if change == 'valid':
        assert open_quantity().semantic_id == 'storage/box/detail/use'
        assert len(b.taps) == 1
    else:
        with pytest.raises(SemanticGateClosed):
            open_quantity()
        assert not b.taps


@pytest.mark.parametrize('change', ['ready', 'covered', 'different-panel', 'foreign-label', 'used', 'remount',
                                    'one-left', 'another-input', 'older'])
def test_inventory_inspection_needs_the_same_grid_and_the_same_info_source(change):
    original, a, _ = grid()
    inspection = inventory_selection(a, a.read_state(), a.read_ui_state(), a.storage_material_item('311'))
    assert inspection
    updated, r, _ = grid(change, -1 if change == 'older' else 1)
    if change == 'another-input':
        r._mark_input_dispatched()
    latest = inventory_selection(r, r.read_state(), r.read_ui_state(), r.storage_material_item('311'))
    assert inspection.unchanged(latest) is (change == 'ready')
    detail, reader, _ = panel()
    state = reader.read_state()
    assert inspection.origin == information(reader, state, reader.read_ui_state()).key(state)[:-2]
    assert not original.taps and not updated.taps and not detail.taps


@pytest.mark.parametrize('change', ['immediate', 'delayed', 'freeze', 'older', 'remount', 'used',
                                    'other-input', 'no-amount'])
def test_repeated_generation_waits_only_while_the_original_item_is_intact(change):
    from alas_headless.adapter.en_capacity import refresh_inspection
    from alas_headless.adapter.semantic.contracts import StorageBoxCandidate

    first, reader, adapter = grid()
    source = reader.storage_material_item('311')
    proof = inventory_selection(reader, reader.read_state(), reader.read_ui_state(), source)
    candidate = StorageBoxCandidate('311', 'T1 Eagle T..', '30001', 1, 3301, inspection=proof)
    if change != 'no-amount':
        candidate = candidate.for_requested_quantity(8)
    next_backend, newer, _ = grid(change, -1 if change == 'older' else 1)
    if change == 'other-input':
        newer._mark_input_dispatched()
    frames = [reader] * 6 if change == 'freeze' else [newer]
    if change == 'delayed':
        frames = [reader, reader, newer]
    adapter._fresh_input_oracle = Mock(side_effect=frames)
    reader._sleep = Mock()
    if change in ('immediate', 'delayed'):
        assert refresh_inspection(adapter, candidate) is newer
        assert adapter._fresh_input_oracle.call_count == len(frames)
    else:
        with pytest.raises(SemanticGateClosed):
            refresh_inspection(adapter, candidate)
        if change in ('remount', 'older', 'used', 'other-input'):
            assert adapter._fresh_input_oracle.call_count == 1
    assert not first.taps and not next_backend.taps
