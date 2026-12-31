"""Bind the ALAS box loop to a single request and account for each irreversible step."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter import (
    ActionLedger, DEFAULT_CAPABILITY_INVENTORY, RecoveryPolicy,
    compatibility_policy_sha256, compatibility_profile,
)
from alas_headless.adapter.semantic.contracts import StorageBoxCandidate
from tests.test_alas_config_branch_compatibility import method
from tests.test_storage_box_no_replay import change_amount, stage


def native(adapter):
    grants = {'storage.disassemble': 0}
    adapter._action_ledger = ActionLedger(
        profile=compatibility_profile('legacy-session', grants),
        inventory=DEFAULT_CAPABILITY_INVENTORY, grants=grants,
        recovery_policy=RecoveryPolicy.QUALIFICATION_STOP,
        policy_sha256=compatibility_policy_sha256('legacy-session', grants))
    return adapter._action_ledger.native_task()


@pytest.mark.parametrize('invalid', [None, 0, True, -1, '8', 8.0])
def test_remaining_quantity_is_a_single_native_integer(invalid):
    candidate = StorageBoxCandidate('311', '克洛希德科..', '30001', 1, 3301)
    with pytest.raises(SemanticGateClosed):
        candidate.for_requested_quantity(invalid)
    current = candidate.for_requested_quantity(8)
    assert current.requested == 8 and candidate.requested is None
    with pytest.raises(SemanticGateClosed):
        current.for_requested_quantity(16)


def test_partial_first_batch_cannot_offer_the_original_quantity_twice():
    candidate = StorageBoxCandidate('311', '克洛希德科..', '30001', 1, 3301)
    session = NS(storage_box_candidate=Mock(return_value=candidate))
    timer = Mock()
    timer.start.return_value = timer
    timer.reached.return_value = False
    run = method('module/storage/storage.py', 'StorageHandler', '_storage_use_box_in_page',
                 Timer=Mock(return_value=timer), rgb2gray=Mock(side_effect=AssertionError('pixels')))
    host = NS(device=NS(semantic_adapter=session, screenshot=Mock()),
              _storage_use_one_box=Mock(side_effect=[3, 5]))
    assert run(host, 1, 8) == 8
    assert [call.args[0].requested for call in host._storage_use_one_box.call_args_list] == [8, 5]
    assert host.device.screenshot.call_count == 2


@pytest.mark.parametrize('asked,selected', [(8, 8), (3, 2), (3, 4), (123, 123)])
def test_confirmation_proves_native_quantity_and_is_counted_only_once(asked, selected):
    b, _, a, session = stage('storage-box-amount-r38')
    a._storage_box_candidate = a._storage_box_candidate.for_requested_quantity(asked)
    change_amount(b, selected, 3301 - selected)
    with native(a) as counts:
        assert session.storage_box_amount_quantity() == selected
        if selected <= asked:
            receipt = a.click('BOX_AMOUNT_CONFIRM')
            assert receipt.quantity == selected and receipt.capability_id == 'storage.box_use'
            assert counts == {'storage.box_use': selected}
            with pytest.raises(SemanticGateClosed, match='already submitted'):
                a.click('BOX_AMOUNT_CONFIRM')
            assert counts == {'storage.box_use': selected} and len(b.taps) == 1
        else:
            with pytest.raises(SemanticGateClosed, match='remaining native request'):
                a.click('BOX_AMOUNT_CONFIRM')
            assert not counts and not b.taps


def test_disassembly_uses_its_own_receipt_and_count():
    b, _, a, _ = stage('storage-box-destroy-r46')
    with native(a) as counts:
        receipt = a.click('EQUIP_CONFIRM_2')
        assert receipt.capability_id == 'storage.disassemble'
        assert counts == {'storage.disassemble': 1} and len(b.taps) == 1


def test_blocked_confirmation_is_not_counted_as_input():
    b, _, a, session = stage('storage-box-amount-r38')
    with native(a) as counts:
        assert session.storage_box_amount_quantity() == 1
        for button in b.buttons['buttons']:
            if button['path'].endswith('/operate/actions/confirm_button'):
                button['raycast_top'] = False
        with pytest.raises(SemanticGateClosed):
            a.click('BOX_AMOUNT_CONFIRM')
        assert counts.get('storage.box_use', 0) == 0 and not b.taps and not a._storage_box_uncertain


@pytest.mark.parametrize('fixture,button,capability', [
    ('storage-box-amount-r38', 'BOX_AMOUNT_CONFIRM', 'storage.box_use'),
    ('storage-box-destroy-r46', 'EQUIP_CONFIRM_2', 'storage.disassemble'),
])
def test_lost_reply_retains_units_and_blocks_a_second_submission(fixture, button, capability):
    b, reader, a, session = stage(fixture)
    def lose_reply(x, y):
        b.tap(x, y)
        raise TimeoutError('lost after dispatch')
    reader._tap_backend = lose_reply
    with native(a) as counts:
        if button == 'BOX_AMOUNT_CONFIRM':
            assert session.storage_box_amount_quantity() == 1
        with pytest.raises(TimeoutError):
            a.click(button)
        assert a._storage_box_uncertain
        for probe in (a.appear, a.click):
            with pytest.raises(SemanticGateClosed, match='uncertain'):
                probe(button)
        assert counts == {capability: 1} and len(b.taps) == 1
