"""Evidence from a bounded cycle must reflect the original typed reads."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts.python.run_alas_opsi_farming_live_validation import (
    bounded_strategic_search, record_action_points,
)


@pytest.mark.parametrize('main', [True, False])
def test_native_interrupt_must_prove_main_and_restore_methods(main):
    class End(Exception):
        pass

    count = Mock()
    interrupt = Mock(side_effect=End)
    task = SimpleNamespace(on_auto_search_battle_count_add=count,
                           interrupt_auto_search=interrupt, is_in_main=lambda: main)
    receipt = dict(battle_starts=0, limit=2, returned_to_main=False)

    def run():
        for _ in range(5):
            task.on_auto_search_battle_count_add()
            if receipt['battle_starts'] >= receipt['limit']:
                task.interrupt_auto_search()

    with pytest.raises(End):
        bounded_strategic_search(task, run, receipt, End)
    assert count.call_count == receipt['battle_starts'] == 2
    interrupt.assert_called_once_with()
    assert receipt['returned_to_main'] is main
    assert task.on_auto_search_battle_count_add is count
    assert task.interrupt_auto_search is interrupt


@pytest.mark.parametrize('refused', [False, True])
def test_ap_observer_does_not_consume_an_extra_read_or_use_legacy_total(refused):
    state = SimpleNamespace(generation=19, current=150)
    reader = Mock(return_value=state)
    session = SimpleNamespace(operation_siren_action_point_state=reader)
    task = SimpleNamespace(device=SimpleNamespace(semantic_adapter=session), _action_point_total=0)
    calls = []

    def original(owner, *, cost, keep_current_ap):
        assert owner is task and cost == 0 and keep_current_ap
        assert session.operation_siren_action_point_state() is state
        if refused:
            raise RuntimeError('native refusal')
        return state

    if refused:
        with pytest.raises(RuntimeError, match='native refusal'):
            record_action_points(original, calls, task, cost=0, keep_current_ap=True)
    else:
        assert record_action_points(original, calls, task, cost=0, keep_current_ap=True) is state
    assert session.operation_siren_action_point_state is reader
    reader.assert_called_once_with()
    assert calls[0]['observations'] == [{'generation': 19, 'current': 150}]
    assert 'total' not in calls[0]
