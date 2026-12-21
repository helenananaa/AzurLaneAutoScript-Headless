"""Metadata decoration does not become another reported native dispatch."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from alas_headless.semantic_oracle import ActionReceipt, Point, Bounds
from tests.test_original_scheduler_strategy_copy import module


def test_enhancement_history_survives_dock_resets_without_leaking_between_tasks():
    history = [{'generation': 1}]
    record = {'enhancement_receipts': []}

    def choose(*generations):
        history.extend({'generation': n} for n in generations)
        if not generations:
            raise RuntimeError('no result')
        return True, 1

    session = SimpleNamespace(enhancement_choose=choose, enhancement_receipts=lambda: tuple(history))
    module.record_session_enhancements(session, lambda: record)
    history.clear()
    assert session.enhancement_choose(2, 3) == (True, 1)
    history.clear()
    session.enhancement_choose(4)
    session.enhancement_choose(5)
    assert [r['generation'] for r in record['enhancement_receipts']] == [2, 3, 4, 5]
    record = {'enhancement_receipts': []}
    with pytest.raises(RuntimeError, match='no result'):
        session.enhancement_choose()
    assert record['enhancement_receipts'] == []


@pytest.mark.parametrize('when', ['before', 'after'])
def test_enhancement_recorder_errors_do_not_change_native_selection(when):
    error = RuntimeError('unavailable')
    session = SimpleNamespace(enhancement_choose=Mock(return_value=(False, 0)),
        enhancement_receipts=Mock(side_effect=[error] if when == 'before' else [(), error]))
    record = {'enhancement_receipts': []}
    module.record_session_enhancements(session, lambda: record)
    assert session.enhancement_choose(1) == (False, 0)
    assert record == {'enhancement_receipts': [], 'enhancement_recording_errors': ['unavailable']}


def receipt():
    return ActionReceipt('reward/commission/finish', 17595, Point(465, 285),
                         Bounds(400, 250, 500, 300), 'exact/event/frame/finish_btn')


def test_authorization_copy_updates_one_actual_input_record():
    raw = receipt()
    authorized = replace(raw, policy_sha256='a' * 64, capability_id='commission.reward')
    record, seen = {'actions': [], 'native_taps': [{'point': [465, 285]}]}, []
    module.record_action_receipt(record, raw, seen)
    module.record_action_receipt(record, authorized, seen)
    module.record_action_receipt(record, authorized, seen)
    assert len(record['actions']) == 1
    assert record['actions'][0]['policy_sha256'] == 'a' * 64
    assert record['actions'][0]['capability_id'] == 'commission.reward'


def test_two_real_inputs_at_the_same_generation_are_both_retained():
    record, seen = {'actions': [], 'native_taps': []}, []
    for _ in range(2):
        record['native_taps'].append({'point': [465, 285]})
        raw = receipt()
        module.record_action_receipt(record, raw, seen)
        module.record_action_receipt(record,
            replace(raw, policy_sha256='a' * 64, capability_id='commission.reward'), seen)
    assert len(record['actions']) == 2


@pytest.mark.parametrize('change', ['extra-input', 'different-target', 'different-generation', 'no-input-counter'])
def test_annotation_is_not_collapsed_without_the_same_dispatch_evidence(change):
    raw = receipt()
    record, seen = {'actions': [], 'native_taps': [{}]}, []
    if change == 'no-input-counter': record.pop('native_taps')
    module.record_action_receipt(record, raw, seen)
    if change == 'extra-input': record['native_taps'].append({})
    authorized = replace(raw, policy_sha256='a' * 64, capability_id='commission.reward',
        semantic_id='another/target' if change == 'different-target' else raw.semantic_id,
        generation=raw.generation+1 if change == 'different-generation' else raw.generation)
    module.record_action_receipt(record, authorized, seen)
    assert len(record['actions']) == 2


@pytest.mark.parametrize('decorated', [True, False])
def test_research_confirmation_has_one_card_identity_even_after_cached_acknowledgement(decorated):
    raw = replace(receipt(), semantic_id='research/queue/confirm')
    accepted = replace(raw, policy_sha256='a' * 64, capability_id='research.start') if decorated else raw
    add = replace(raw, semantic_id='research/detail/queue', generation=raw.generation - 1)
    context = SimpleNamespace(selected_slot=3, selected_series=9, selected_code='E-031-MI',
                              queue_add_receipt=add, queue_confirm_receipt=accepted)
    session = SimpleNamespace(adapter=SimpleNamespace(_research_context=context))
    record, seen = {'command': 'research', 'actions': [], 'native_taps': [{}]}, []
    module.record_action_receipt(record, add, seen)
    record['native_taps'].append({})
    module.record_action_receipt(record, raw, seen)
    click = module.recorded_click(lambda _: accepted, lambda: record, seen, session=session)
    assert click('POPUP_CONFIRM') is accepted
    context.selected_code = 'G-412-MI'
    assert click('POPUP_CONFIRM') is accepted
    assert len(record['actions']) == 2
    assert record['research_queue_confirmations'] == [{
        'action_index': 1, 'generation': raw.generation, 'queue_add_generation': add.generation,
        'slot': 3, 'series': 9, 'code': 'E-031-MI',
    }]
    assert 'research_queue_recording_errors' not in record


@pytest.mark.parametrize('case', ['foreign', 'missing', 'changed', 'same-frame', 'no-series', 'bad-slot'])
def test_research_confirmation_never_guesses_a_project_or_replays_input(case):
    action = replace(receipt(), semantic_id='research/queue/confirm')
    add = replace(action, semantic_id='research/detail/queue',
                  generation=action.generation - int(case != 'same-frame'))
    context = SimpleNamespace(selected_slot=0 if case == 'bad-slot' else 3,
                              selected_series=None if case == 'no-series' else 9, selected_code='E-031-MI',
                              queue_add_receipt=add,
                              queue_confirm_receipt=replace(action) if case == 'changed' else action)
    session = SimpleNamespace(adapter=SimpleNamespace(_research_context=None if case == 'missing' else context))
    record = {'command': 'daily' if case == 'foreign' else 'research', 'actions': [], 'native_taps': [{}]}
    native = Mock(return_value=action)
    click = module.recorded_click(native, lambda: record, [], session=session)
    assert click('POPUP_CONFIRM') is action
    native.assert_called_once()
    assert len(record['actions']) == 1
    assert 'research_queue_confirmations' not in record
    assert bool(record.get('research_queue_recording_errors')) == (case != 'foreign')
