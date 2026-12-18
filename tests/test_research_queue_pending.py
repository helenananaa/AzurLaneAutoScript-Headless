"""A missed queue entry must not resubmit or stop unrelated ALAS tasks."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.task_lifecycle import TaskCapabilityUnavailable, semantic_task_scope
from alas_headless.oracle.errors import SemanticNavigationPending
from tests.semantic_support.observer_fixtures import make_button, make_oracle
from tests.test_research_series_identity import real_card_backend


def queue_host(case):
    backend = real_card_backend(9)
    path = 'UICamera/Canvas/UIMain/TechnologyUI(Clone)/blur_panel/adapt/left/btn_queue'
    button = make_button('btn_queue', path)
    backend.buttons['buttons'].append(button)
    backend.buttons['button_count'] += 1

    def after_entry():
        if case != 'stale':
            for part in (backend.snapshot, backend.buttons, backend.ui):
                part['generation'] += 1
        if case == 'covered':
            button['raycast_top'] = False
        if case == 'no-cards':
            for item in backend.buttons['buttons']:
                if '/base_page/' in item['path']:
                    item['active_in_hierarchy'] = False

    backend.on_tap = after_entry
    oracle = make_oracle(backend)
    oracle._sleep = Mock()
    adapter = AlasSemanticAdapter(oracle, lambda: None)
    adapter.begin_research()
    return backend, adapter


def test_fresh_card_page_defers_only_research_after_one_queue_tap():
    backend, adapter = queue_host('unchanged')
    session = SimpleNamespace(discard_task_state=Mock(), trace=None)
    with pytest.raises(TaskCapabilityUnavailable) as pending:
        with semantic_task_scope(session, 'research'):
            adapter.click('RESEARCH_GOTO_QUEUE')
    assert isinstance(pending.value.cause, SemanticNavigationPending)
    assert session.last_task_outcome['outcome'] == 'navigation-pending'
    assert session.last_task_error['generation'] > session.last_task_error['navigation_receipt']['generation']
    assert len(backend.taps) == 1
    with semantic_task_scope(session, 'dorm'):
        pass
    assert session.last_task_outcome['outcome'] == 'returned'


@pytest.mark.parametrize('case', ['stale', 'covered', 'no-cards'])
def test_unproved_page_cannot_be_classified_as_pending(case):
    backend, adapter = queue_host(case)
    with pytest.raises(SemanticGateClosed) as denied:
        adapter.click('RESEARCH_GOTO_QUEUE')
    assert not isinstance(denied.value, SemanticNavigationPending)
    assert len(backend.taps) == 1
