"""A previously started EN E project must not be started or paid twice."""
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import ResearchProjectStatus, SemanticGateClosed
from alas_headless.adapter.en_restart import COMPONENT, PACKAGE, inherited_research_page
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from alas_headless.adapter.task_lifecycle import semantic_task_scope, TaskCapabilityUnavailable
from alas_headless.instances import device
from alas_headless.oracle.errors import SemanticResearchStatusUnavailable
from tests.semantic_support.observer_fixtures import make_button
from tests.test_game_tips_loading_presence import host
from tests.test_original_scheduler_strategy_copy import module
from tests.test_research_series_identity import selected_adapter


def english(gen=9400, change=None):
    backend, reader, adapter = host(False, 'research-requirements-unmet-r31.json')
    reader.fingerprint = replace(reader.fingerprint, package=PACKAGE, component=COMPONENT)
    backend.foreground = COMPONENT
    for record in (backend.snapshot, backend.buttons, backend.ui):
        record.update(generation=gen, package=PACKAGE)
    for text in backend.ui['texts']:
        path = text['path']
        if path.endswith('/marks/Text'):
            marker = 'Details'
            if '/content/1/' in path:
                marker = 'Not reviewed' if change == 'unknown' else 'Requirements Not Met'
            if change == 'conflict' and '/content/2/' in path:
                marker = 'In Progress'
            text['text'] = '<color=#4B7BC6FF><size=16>' + marker + '</size></color>'
        if '/content/1/' in path and path.endswith('/marks/time') and change == 'timer':
            text['text'] = '00:03:00'
        if '/content/1/' in path and path.endswith('/name_bg/Text'):
            text['text'] = 'H-031-MI' if change == 'wrong-kind' else 'E-031-MI'
    if change == 'green':
        for image in backend.ui['images']:
            if image['sprite'] == 'status_bg_green':
                image['sprite'] = 'status_bg_blue'
    if change == 'overlay':
        backend.buttons['buttons'].append(make_button('other', 'another/input/owner'))
        backend.buttons['button_count'] += 1
    if change == 'remount':
        for b in backend.buttons['buttons']:
            if b['path'].endswith('/srcoll_rect/content/1'):
                b['instance_id'] -= 3
    reader._sleep = lambda _: None
    adapter.begin_research()
    return backend, reader, adapter


def test_en_expired_equipment_objective_is_exposed_only_to_native_resume():
    backend, r, a = english()
    cards = r.research_projects()
    assert [p.code for p in cards if p.status is ResearchProjectStatus.REQUIREMENTS_UNMET] == ['E-031-MI']
    a.research_page_stable()
    selected = a.research_statuses().index('running')
    assert a.research_projects()[selected].code == 'E-031-MI'
    assert a._research_context.last_projects[selected].status is ResearchProjectStatus.REQUIREMENTS_UNMET
    assert not backend.taps and not backend.swipes


@pytest.mark.parametrize('change', ['unknown', 'timer', 'green', 'wrong-kind', 'conflict'])
def test_unreviewed_status_after_queue_claim_is_a_local_gap(change):
    backend, r, a = english(change=change)
    with pytest.raises(SemanticResearchStatusUnavailable):
        r.research_projects()
    session = NS(discard_task_state=Mock(), trace=None)
    a._research_context.last_projects = ('obsolete',)
    with pytest.raises(TaskCapabilityUnavailable):
        with semantic_task_scope(session, 'research'):
            a.research_page_stable()
    assert a._research_context.last_projects is None
    with semantic_task_scope(session, 'commission'):
        assert r.read_state().generation > 0
    assert not backend.taps and not backend.swipes


@pytest.mark.parametrize('change', [None, 'startable', 'not-running', 'finished', 'not-resuming'])
def test_unmet_card_never_authorizes_a_new_start(change):
    a, r = selected_adapter()
    r.fingerprint = NS(package=PACKAGE)
    card = r.research_project_values[1]
    card.code = r.research_detail_value.code = 'E-031-MI'
    card.status = ResearchProjectStatus.REQUIREMENTS_UNMET
    detail = r.research_detail_value
    detail.is_running = change != 'not-running'
    detail.is_finished = change == 'finished'
    detail.can_start = change == 'startable'
    args = dict(position=1, series=9, resume_only=change != 'not-resuming')
    if change is None:
        assert a.start_research_project_code('E-031-MI', **args)
    else:
        with pytest.raises(AlasSemanticActionDeferred):
            a.start_research_project_code('E-031-MI', **args)
    assert r.click_calls == ['research/project/2']
    assert a._action_ledger.remaining('research.start') == 1


@pytest.mark.parametrize('change', [None, 'overlay', 'remount', 'unknown'])
def test_reclaim_research_by_relogin_only(monkeypatch, change):
    one, a, _ = english()
    two, b, _ = english(9403, change)
    assert inherited_research_page((a, a.read_state(), a.read_ui_state()))
    queue = iter([a, b])
    def frame():
        r = next(queue)
        return r, r.read_state(), r.read_ui_state()
    pid = a.fingerprint.expected_pid
    runtime = NS(package=PACKAGE, component=COMPONENT)
    session = NS(runtime_handle=NS(pid=pid, foreground_component=lambda: COMPONENT),
                 open=lambda: NS(oracle=b))
    profile = NS(native_schedule=True, server='en-3', events=[],
                 bridge=NS(pid=pid, frame=frame, verify_environment=lambda: None))
    monkeypatch.setattr(device, 'current_pid', lambda _: pid)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    if change is None:
        result = module.verify_running_client(runtime, session, pid, en_profile=profile)
        assert result['mode'] == 'restart' and result['inherited'] == 'research-base'
    else:
        with pytest.raises((RuntimeError, SemanticGateClosed)):
            module.verify_running_client(runtime, session, pid, en_profile=profile)
    assert not one.taps and not two.taps


@pytest.mark.parametrize('text,remaining', [
    ('Scrap 8 pieces of gear.(0/8)', 8),
    ('Scrap 8 pieces of gear.(5/8)', 3),
    ('Scrap 8 pieces of gear.(8/8)', None),
    ('Scrap 15 pieces of gear.(0/8)', None),
    ('Scrap 8 pieces of gear.(0/15)', None),
    ('Scrap 8 pieces of gear.(9/8)', None),
    ('Scrap 8 pieces of gear.(0/8) extra', None),
    ('Enhance 8 pieces of gear.(0/8)', None),
    ('分解8件装备(0/8)', None),
])
def test_english_remaining_requires_exact_accepted_objective(text, remaining):
    from tests.test_research_waiting_equipment import locked_detail
    reader, state, ui, detail = locked_detail()
    reader.fingerprint.package = PACKAGE
    ui.texts[0].text = 'Research Requirements'
    ui.texts[1].text = text
    assert reader.research_equipment_remaining('E-031-MI', 9, 8) == remaining
    assert reader.research_equipment_remaining('E-031-MI', 8, 8) is None
    detail.is_running = False
    assert reader.research_equipment_remaining('E-031-MI', 9, 8) is None
    detail.is_running = True
    ui.texts[0].text = 'Research Rewards'
    assert reader.research_equipment_remaining('E-031-MI', 9, 8) is None
