from types import SimpleNamespace
import pytest
from alas_headless import SemanticGateClosed
from alas_headless.adapter.semantic.contracts import StorageBoxCandidate
from tests.test_game_tips_loading_presence import host


def test_owned_disassembly_wait_yields_native_loop_but_never_authorizes_repeat():
    backend,o,a=host(fixture='storage-box-destroy-loading-r50.json')
    a._storage_box_candidate=StorageBoxCandidate('311','克洛希德科..','30001',1,3299)
    a._storage_box_use_receipt=SimpleNamespace(generation=o.read_state().generation-20)
    a._storage_box_use_quantity=1
    a._storage_box_equipment_receipt=SimpleNamespace(generation=o.read_state().generation-10)
    a._storage_box_destroy_receipt=SimpleNamespace(generation=o.read_state().generation-5)
    a._fresh_input_oracle=lambda:o
    for name in ('MATERIAL_CHECK','GET_ITEMS_1','BOX_AMOUNT_CONFIRM','EQUIP_CONFIRM','EQUIP_CONFIRM_2'):
        assert not a.appear(name)
    with pytest.raises(SemanticGateClosed):a.click('EQUIP_CONFIRM_2')
    assert not backend.taps


def test_loading_after_info_use_entry_waits_before_any_box_consumption():
    backend,o,a=host(fixture='storage-box-detail-loading-r53.json')
    a._storage_box_candidate=StorageBoxCandidate('311','克洛希德科..','30001',1,3298)
    a._fresh_input_oracle=lambda:o
    for name in ('MATERIAL_CHECK','GET_ITEMS_1','BOX_USE','BOX_AMOUNT_CONFIRM','EQUIP_CONFIRM_2'):
        assert not a.appear(name)
    with pytest.raises(SemanticGateClosed):a.click('BOX_USE')
    assert not backend.taps


def completed_batch(drift=False):
    backend, oracle, adapter = host(drift, 'storage-bottom-items-r37.json')
    item = oracle.storage_material_item('311')
    adapter._reset_storage_box(StorageBoxCandidate(
        item.slot, item.display_label, item.icon_sprite, 1, item.quantity + 15))
    adapter._storage_box_use_quantity = 15
    adapter._storage_box_use_receipt = SimpleNamespace(generation=item.generation - 20)
    adapter._storage_box_equipment_receipt = SimpleNamespace(generation=item.generation - 10)
    adapter._storage_box_destroy_receipt = SimpleNamespace(generation=item.generation - 5)
    return backend, oracle, adapter


@pytest.mark.parametrize('drift', [False, True])
def test_next_research_project_does_not_recheck_previous_box_slot(drift):
    backend, oracle, adapter = completed_batch(drift)
    assert adapter.appear('MATERIAL_CHECK')
    assert adapter._storage_box_candidate.slot == '311'
    assert not adapter.appear('EQUIP_CONFIRM_2')
    for name in ('candidate', 'use_quantity', 'use_receipt', 'equipment_receipt', 'destroy_receipt'):
        assert getattr(adapter, '_storage_box_' + name) is None
    # The new material page has a different viewport. No read of a previous
    # project slot is valid here.
    def old_slot(slot):
        raise AssertionError(slot)
    oracle.storage_material_item = old_slot
    assert adapter.appear('MATERIAL_CHECK')
    assert not backend.taps


@pytest.mark.parametrize('change', ['stale', 'wrong-count', 'missing-slot'])
def test_unproven_box_completion_never_discards_its_receipts(change):
    backend, oracle, adapter = completed_batch()
    if change == 'stale':
        adapter._storage_box_destroy_receipt.generation = oracle.read_state().generation
    elif change == 'wrong-count':
        adapter._storage_box_use_quantity = 8
    else:
        adapter._storage_box_candidate = StorageBoxCandidate('99999', '克洛希德科..', '30001', 1, 3316)
    receipt = adapter._storage_box_destroy_receipt
    with pytest.raises(SemanticGateClosed):
        adapter.appear('EQUIP_CONFIRM_2')
    assert adapter._storage_box_destroy_receipt is receipt
    assert adapter._storage_box_candidate is not None
    assert not backend.taps
