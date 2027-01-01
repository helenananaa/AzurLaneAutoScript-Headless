"""Exercise the original Research and Storage methods across an E project."""
from types import MethodType, SimpleNamespace
from unittest.mock import Mock, call

import pytest

from alas_headless import ResearchProjectStatus
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from tests.test_alas_config_branch_compatibility import method
from tests.test_research_series_identity import selected_adapter
from tests.test_research_unknown_metadata import native_project_factory


class StorageFull(Exception):
    pass


def research_host(monkeypatch, amount=8):
    project = native_project_factory()(name='E-031-MI' if amount == 8 else 'E-315-MI', series=9)
    assert project.valid and project.equipment_amount == amount
    session = Mock()
    session.start_research_project_code.return_value = True
    monkeypatch.setattr('alas_headless.current_semantic_session', lambda: session)
    host = Mock(projects=[project], device=SimpleNamespace(semantic_adapter=session, screenshot=Mock()))
    host.research_queue_add.return_value = True
    host._storage_use_box_execute.side_effect = StorageFull
    host._storage_disassemble_equipment_execute.return_value = amount + 1
    host.research_project_list_init.side_effect = lambda: setattr(host, 'projects', [object(), project])
    for name in ('research_project_start', 'research_project_start_with_requirements'):
        native = method('module/research/research.py', 'RewardResearch', name, page_research='research')
        setattr(host, name, MethodType(native, host))
    storage = method('module/storage/storage.py', 'StorageHandler', 'storage_disassemble_equipment',
                     StorageFull=StorageFull)
    host.storage_disassemble_equipment = MethodType(storage, host)
    return host, project, session


@pytest.mark.parametrize('amount', [8, 15])
def test_full_storage_returns_to_recentered_project_before_queue(monkeypatch, amount):
    host, project, session = research_host(monkeypatch, amount)
    assert host.research_project_start_with_requirements(project) is True
    assert host.method_calls == [
        call.research_detail_quit(), call.ui_goto_storage(), call._storage_enter_material(),
        call._storage_use_box_execute(rarity=1, amount=amount), call._storage_enter_disassemble(),
        call._storage_disassemble_equipment_execute(rarity=1, amount=amount),
        call.ui_ensure('research'), call.research_project_list_init(), call.research_queue_add(),
    ]
    assert [c.kwargs['position'] for c in session.start_research_project_code.call_args_list] == [0, 1]
    assert [c.kwargs['resume_only'] for c in session.start_research_project_code.call_args_list] == [False, True]
    assert host.research_project_started is project


@pytest.mark.parametrize('missing', [False, True])
def test_missing_or_refused_start_never_consumes_boxes_or_equipment(monkeypatch, missing):
    host, project, session = research_host(monkeypatch)
    if missing:
        host.projects = []
    session.start_research_project_code.return_value = False
    result = host.research_project_start_with_requirements(project)
    assert result is (None if missing else False)
    host.ui_goto_storage.assert_not_called()
    host._storage_use_box_execute.assert_not_called()
    host.research_queue_add.assert_not_called()


@pytest.mark.parametrize('missing', [False, True])
def test_missing_project_or_failed_queue_does_not_keep_first_start_as_success(monkeypatch, missing):
    host, project, session = research_host(monkeypatch)
    if missing:
        host.research_project_list_init.side_effect = lambda: setattr(host, 'projects', [])
    host.research_queue_add.return_value = False
    result = host.research_project_start_with_requirements(project)
    assert result is (None if missing else False)
    assert host.research_project_started is None
    host._storage_disassemble_equipment_execute.assert_called_once_with(rarity=1, amount=8)
    assert host.research_queue_add.call_count == int(not missing)


def test_ordinary_project_does_not_enter_storage(monkeypatch):
    host, _, _ = research_host(monkeypatch)
    project = native_project_factory()(name='D-740-MI', series=9)
    host.projects = [project]
    assert host.research_project_start_with_requirements(project)
    assert host.method_calls == [call.research_queue_add()]


def test_storage_round_trip_does_not_reuse_queue_back_or_initial_menu_entries():
    adapter, oracle = selected_adapter()
    oracle.research_project_values[1].code = 'E-031-MI'
    adapter.click('MAIN_GOTO_RESHMENU')
    adapter.click('RESHMENU_GOTO_RESEARCH')
    adapter.click('RESEARCH_GOTO_QUEUE')
    queue_back = adapter.click('BACK_ARROW')
    assert adapter.click('BACK_ARROW') is queue_back

    # The card selection proves the queue was left. The same Back button
    # now belongs to navigation towards Storage, even within the grace time.
    adapter.click_research_project_code('E-031-MI', position=1, series=9)
    adapter.click('RESEARCH_DETAIL_QUIT')
    oracle.exists_values['research/page/back'] = True
    oracle.enabled_values['research/page/back'] = True
    page_back = adapter.click('GOTO_MAIN')
    assert page_back is not queue_back
    assert adapter.click('GOTO_MAIN') is page_back
    oracle.exists_values['research/page/back'] = False
    oracle.enabled_values['research/page/back'] = False
    oracle.exists_values['research-menu/page/back'] = True
    oracle.enabled_values['research-menu/page/back'] = True
    adapter.click('GOTO_MAIN')
    oracle.exists_values['research-menu/page/back'] = False
    oracle.enabled_values['research-menu/page/back'] = False
    adapter.click('MAIN_GOTO_STORAGE')
    oracle.storage_page_visible = lambda: True
    oracle.click_storage_page_back = lambda: oracle.click('storage/page/back')
    adapter.click('GOTO_MAIN')
    oracle.storage_page_visible = lambda: False
    adapter.click('MAIN_GOTO_RESHMENU')
    adapter.click('RESHMENU_GOTO_RESEARCH')
    assert oracle.click_calls == [
        'main/tech', 'research-menu/research', 'research/queue/enter',
        'research/page/back', 'research/project/2', 'research/detail/root',
        'research/page/back', 'research-menu/page/back', 'main/storage', 'storage/page/back',
        'main/tech', 'research-menu/research',
    ]


@pytest.mark.parametrize('running', [True, False])
def test_return_to_same_code_cannot_start_again_even_if_start_is_enabled(running):
    adapter, oracle = selected_adapter()
    oracle.research_project_values[1].code = 'E-031-MI'
    oracle.research_detail_value.code = 'E-031-MI'
    oracle.research_detail_value.is_running = running
    oracle.research_detail_value.can_start = not running
    assert adapter.start_research_project_code(
        'E-031-MI', position=0, series='S9', resume_only=True) is running
    assert oracle.click_calls == (['research/project/2'] if running else
                                  ['research/project/2', 'research/detail/root'])
    assert adapter._action_ledger.remaining('research.start') == 1


def equipment_adapter(code):
    adapter, oracle = selected_adapter()
    card = oracle.research_project_values[1]
    detail = oracle.research_detail_value
    card.code = detail.code = code
    # Both E projects start without a resource confirmation dialog.
    detail.resource_id = ''
    detail.resource_owned = detail.resource_required = 0
    oracle.research_prompt_cost = None
    click = oracle.click

    def start_without_cost(target):
        receipt = click(target)
        if target == 'research/detail/start':
            detail.can_start = False
            detail.is_running = True
            oracle.enabled_values['research/detail/stop'] = True
        return receipt

    oracle.click = start_without_cost
    return adapter, oracle, card


@pytest.mark.parametrize('amount', [8, 15])
def test_full_storage_and_queue_share_the_one_confirmed_start(monkeypatch, amount):
    host, project, session = research_host(monkeypatch, amount)
    adapter, oracle, card = equipment_adapter(project.name)
    session.start_research_project_code.side_effect = adapter.start_research_project_code
    host.research_detail_quit.side_effect = lambda: adapter.click('RESEARCH_DETAIL_QUIT')

    def disassemble(**kwargs):
        assert adapter._action_ledger.remaining('research.start') == 0
        card.status = ResearchProjectStatus.WAITING if amount == 8 else ResearchProjectStatus.RUNNING
        return amount

    def queue():
        adapter.click('RESEARCH_QUEUE_ADD')
        adapter.click('POPUP_CONFIRM')
        return True

    host._storage_disassemble_equipment_execute.side_effect = disassemble
    host.research_queue_add.side_effect = queue
    assert host.research_project_start_with_requirements(project)
    assert oracle.click_calls == [
        'research/project/2', 'research/detail/start',
        'research/detail/root', 'research/project/2', 'research/detail/queue',
        'research/queue/confirm',
    ]
    assert adapter._action_ledger.remaining('research.start') == 0


@pytest.mark.parametrize('case', ['series', 'code', 'queued', 'stopped', 'new-selection'])
def test_unrelated_or_spent_start_cannot_fund_a_running_project(case):
    adapter, oracle, card = equipment_adapter('E-031-MI')
    detail = oracle.research_detail_value
    assert adapter.start_research_project_code(card.code, series=9)
    if case == 'series':
        card.series = detail.series = 8
    elif case == 'code':
        card.code = detail.code = 'E-315-MI'
    elif case == 'queued':
        adapter.click('RESEARCH_QUEUE_ADD')
        adapter.click('POPUP_CONFIRM')
    elif case == 'stopped':
        adapter.click('RESEARCH_STOP')
    card.status = ResearchProjectStatus.RUNNING
    assert adapter.start_research_project_code(
        card.code, series=card.series, resume_only=case != 'new-selection')
    with pytest.raises(AlasSemanticActionDeferred):
        adapter.click('RESEARCH_QUEUE_ADD')
    assert oracle.click_calls[-1] == 'research/project/2'


@pytest.mark.parametrize("case", ["landed", "stale", "covered", "different-page", "still-open"])
def test_research_double_exit_requires_an_advancing_unblocked_card_page(case):
    from alas_headless import SemanticGateClosed
    adapter, oracle = selected_adapter()
    target = "research/detail/root"
    receipt = adapter.click("RESEARCH_DETAIL_QUIT")
    oracle.state_generation = receipt.generation + (case != "stale")
    oracle.exists_values[target] = case == "still-open"
    oracle.enabled_values["research/page/back"] = case != "different-page"
    if case == "covered":
        oracle.blocking_rules = ("unknown",)
    if case == "landed":
        assert adapter.click("RESEARCH_DETAIL_QUIT") is receipt
        assert oracle.click_calls == [target]
        adapter.click_research_project_code("G-412-MI", position=1, series=9)
        assert adapter.click("RESEARCH_DETAIL_QUIT") is not receipt
        assert oracle.click_calls.count(target) == 2
    else:
        with pytest.raises(SemanticGateClosed, match="no verified card-page result"):
            adapter.click("RESEARCH_DETAIL_QUIT")
        assert oracle.click_calls == [target]
