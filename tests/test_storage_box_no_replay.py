"""Delayed panels must not turn one native research transaction into two."""
from types import SimpleNamespace as NS
from dataclasses import replace

import pytest

from alas_headless import AlasSemanticSession, SemanticGateClosed
from alas_headless.adapter.semantic.contracts import StorageBoxCandidate
from tests.test_game_tips_loading_presence import host


def stage(fixture, drift=False):
    b, reader, a = host(drift, fixture + '.json')
    a._reset_storage_box(StorageBoxCandidate('311', '克洛希德科..', '30001', 1, 3301))
    gen = reader.read_state().generation
    a._storage_box_inspection = NS(generation=gen - 40)
    a._fresh_input_oracle = lambda: reader
    for btn in b.buttons['buttons']:
        if btn['path'].endswith(('/window/actions/use_one_button', '/operate/actions/confirm_button',
                                 '/main/ok_btn', '/destroy_confirm/actions/destroy_button')):
            btn['raycast_top'] = True
    for i in b.ui['images']:
        if '/operate/count/number_panel/' in i['path']:
            i['raycast_top'] = True
    if 'amount' in fixture or 'equipment' in fixture or 'destroy' in fixture:
        a._storage_box_detail_receipt = NS(generation=gen - 30)
    if 'equipment' in fixture or 'destroy' in fixture:
        a._storage_box_use_receipt = NS(generation=gen - 20)
        a._storage_box_use_quantity = 1
    if 'destroy' in fixture:
        a._storage_box_equipment_receipt = NS(generation=gen - 10)
    session = AlasSemanticSession.__new__(AlasSemanticSession)
    session.open = lambda: a
    return b, reader, a, session


@pytest.mark.parametrize('fixture,control', [
    ('storage-box-detail-r37', 'BOX_USE'), ('storage-box-amount-r38', 'BOX_AMOUNT_CONFIRM'),
    ('storage-box-equipment-r41', 'EQUIP_CONFIRM'), ('storage-box-destroy-r46', 'EQUIP_CONFIRM_2'),
])
@pytest.mark.parametrize('drift', [True, False])
def test_unchanged_panel_neither_offers_nor_resubmits_accepted_action(fixture, control, drift):
    b, _, adapter, session = stage(fixture, drift)
    if control == 'BOX_AMOUNT_CONFIRM':
        assert session.storage_box_amount_quantity() == 1
    assert adapter.appear(control)
    first = adapter.click(control)
    assert first and not adapter.appear(control)
    with pytest.raises(SemanticGateClosed, match='already submitted'):
        adapter.click(control)
    assert len(b.taps) == 1
    adapter.reset_task_state()
    for field in ('inspection', 'detail_receipt', 'adjustment', 'amount_observed', 'use_receipt',
                  'equipment_receipt', 'destroy_receipt'):
        assert getattr(adapter, '_storage_box_' + field) is None


def test_unchanged_material_grid_cannot_reopen_an_inspected_box():
    b, _, a, session = stage('storage-bottom-items-r37')
    a._reset_storage_box()
    candidate = session.storage_box_candidate(1)
    assert session.click(candidate).semantic_id == 'storage/material/inspect/311'
    assert not a.appear('MATERIAL_CHECK')
    with pytest.raises(SemanticGateClosed, match='already submitted'):
        session.click(candidate)
    assert len(b.taps) == 1


def change_amount(b, count, remaining):
    for doc in (b.snapshot, b.buttons, b.ui):
        doc['generation'] += 1
    for t in b.ui['texts']:
        if t['path'].endswith('/operate/count/number_panel/InputField/Text'):
            t['text'] = str(count)
        if t['path'].endswith('/operate/item/left/own/Text'):
            t['text'] = str(remaining)


@pytest.mark.parametrize('case', ['unchanged', 'preview', 'changed', 'not-read', 'skipped', 'ok'])
def test_adjustment_must_advance_by_one_and_match_last_native_amount(case):
    b, reader, a, session = stage('storage-box-amount-r38')
    assert session.storage_box_amount_quantity() == 1
    a.click('AMOUNT_PLUS')
    if case == 'unchanged':
        with pytest.raises(SemanticGateClosed, match='adjustment'):
            a.click('AMOUNT_PLUS')
    else:
        count = 3 if case == 'skipped' else 2
        change_amount(b, count, 3300 if case == 'preview' else 3301 - count)
        if case in ('ok', 'changed'):
            assert session.storage_box_amount_quantity() == 2
        if case == 'changed':
            change_amount(b, 3, 3298)
        if case == 'ok':
            assert a.click('BOX_AMOUNT_CONFIRM').quantity == 2
        else:
            with pytest.raises(SemanticGateClosed):
                a.click('BOX_AMOUNT_CONFIRM')
    assert len(b.taps) == 1 + (case == 'ok')


@pytest.mark.parametrize('change', ['off', 'missing'])
def test_selection_needs_all_gear_in_the_same_batch(monkeypatch, change):
    b, r, a, _ = stage('storage-box-equipment-r41')
    current = r._retirement_equipment_state()
    broken = replace(current, all_checked=False) if change == 'off' else replace(current, selected_slots=())
    monkeypatch.setattr(r, '_retirement_equipment_state', lambda: broken)
    with pytest.raises(SemanticGateClosed):
        a.click('EQUIP_CONFIRM')
    assert not b.taps
