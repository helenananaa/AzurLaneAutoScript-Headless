"""A list arrival after Finish is not proof of receiving any reward."""
import time
from types import SimpleNamespace

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.task_lifecycle import semantic_task_scope, TaskCapabilityUnavailable
from alas_headless.oracle.errors import SemanticSnapshotStale
from alas_headless.semantic_oracle import ActionReceipt
from tests.test_commission_finished_row import observed


def missing_popup():
    backend, oracle = observed()
    gen = backend.snapshot['generation']
    adapter = AlasSemanticAdapter(oracle, lambda: None, frame_observation_oracle=lambda: oracle)
    adapter.begin_commission()
    ctx = adapter._commission_context
    ctx.reward_detected_count = 1
    ctx.reward_claim_receipt = ActionReceipt('reward/commission/finish', gen-20, None, None, 'finish')
    go = ActionReceipt('reward/commission/go', gen-10, None, None, 'go')
    adapter._commission_navigation_handoff = go, oracle.input_dispatch_count, time.monotonic() + 12
    session = SimpleNamespace(discard_task_state=adapter.reset_task_state, trace=None)
    return backend, adapter, session


@pytest.mark.parametrize('drift', [False, True])
def test_list_after_claim_defers_only_commission_and_preserves_failure_details(drift):
    backend, adapter, session = missing_popup()
    if drift:
        backend.buttons['buttons'].reverse()
        backend.ui['future_field'] = True
    gen = backend.snapshot['generation']
    with pytest.raises(TaskCapabilityUnavailable):
        with semantic_task_scope(session, 'commission'):
            adapter.confirm_commission_reward()
    assert session.last_task_outcome['outcome'] == 'result-unproven'
    assert session.last_task_error['claim_generation'] == gen-20
    assert session.last_task_error['navigation_generation'] == gen-10
    assert session.last_task_error['generation'] == gen
    with semantic_task_scope(session, 'research'):
        adapter.begin_research()
    assert not backend.taps


@pytest.mark.parametrize('case', ['unrelated', 'no-go', 'other-input', 'expired', 'covered', 'stale'])
def test_no_task_local_handoff_without_fresh_owning_list(case):
    backend, adapter, session = missing_popup()
    go, count, until = adapter._commission_navigation_handoff
    if case == 'no-go':
        adapter._commission_navigation_handoff = None
    elif case == 'other-input':
        adapter._commission_navigation_handoff = go, count+1, until
    elif case == 'expired':
        adapter._commission_navigation_handoff = go, count, 0
    elif case == 'covered':
        next(b for b in backend.buttons['buttons'] if b['path'].endswith('/back_btn'))['raycast_top'] = False
    elif case == 'stale':
        backend.snapshot['age_ms'] = 10001
    with pytest.raises(SemanticGateClosed) as exc:
        with semantic_task_scope(session, 'research' if case == 'unrelated' else 'commission'):
            adapter.confirm_commission_reward()
    if case == 'stale':
        assert isinstance(exc.value, SemanticSnapshotStale) and exc.value.input_outcome_uncertain
    assert session.last_task_outcome['outcome'] == 'raised'
    assert not backend.taps
