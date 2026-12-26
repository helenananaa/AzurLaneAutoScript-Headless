"""The refresh prompt must belong to this Research entry, even on retry."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_oracle, make_text, make_ui,
)


ROOT = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/'
ENTRY = 'UICamera/Canvas/UIMain/TechnologyUI(Clone)/main/base_page/adapt/refresh_btn'


def prompt():
    choices = [ROOT + f'button_container/custom_button_{i}(Clone)' for i in (1, 2)]
    backend = FakeBackend([make_button('refresh_btn', ENTRY, raycast_top=False),
                           *(make_button(p.split('/')[-1], p) for p in choices)])
    backend.ui = make_ui([make_text('确定刷新科研项目吗?', ROOT + 'msg_panel/content'),
                          make_text('确 定', choices[0] + '/pic'),
                          make_text('取 消', choices[1] + '/pic')])
    oracle = make_oracle(backend)
    oracle.wait_for = Mock()
    adapter = AlasSemanticAdapter(oracle, lambda: None, research_start_budget=1)
    adapter.begin_research()
    return backend, adapter


@pytest.mark.parametrize('case', ['paid', 'covered', 'unowned', 'label', 'stale', 'other-page'])
def test_reset_confirmation_rechecks_before_spending(case):
    backend, adapter = prompt()
    if case != 'unowned':
        adapter._research_context.reset_entry_receipt = SimpleNamespace(generation=10 if case == 'stale' else 9)
        assert adapter.appear('POPUP_CONFIRM')
    if case == 'paid':
        backend.ui['texts'][0]['text'] = '确定消耗50钻石刷新科研项目吗?'
    elif case == 'covered':
        backend.buttons['buttons'][1]['raycast_top'] = False
    elif case == 'label':
        backend.ui['texts'][1]['text'] = '购买'
    elif case == 'other-page':
        backend.buttons['buttons'][0]['path'] = 'OtherUI/refresh_btn'
    with pytest.raises(SemanticGateClosed):
        adapter.click('POPUP_CONFIRM')
    assert backend.taps == []
    assert adapter._action_ledger.remaining('research.start') == 1


def test_reset_returns_to_cards_once_and_invalidates_previous_candidates():
    backend, adapter = prompt()
    context = adapter._research_context
    context.reset_entry_receipt = SimpleNamespace(generation=9)
    context.last_projects = ('previous',)
    assert adapter.appear('POPUP_CANCEL') and adapter.appear('POPUP_CONFIRM')
    receipt = adapter.click('POPUP_CONFIRM')
    assert receipt.semantic_id == 'research/reset/confirm'
    adapter.oracle.wait_for.assert_called_once_with(
        'research/queue/enter', timeout_seconds=8, minimum_generation=receipt.generation)
    assert context.last_projects is None
    assert not adapter.appear('RESET_AVAILABLE')
    assert adapter._action_ledger.remaining('research.start') == 0
    with pytest.raises(SemanticGateClosed):
        adapter.click('POPUP_CONFIRM')
    assert len(backend.taps) == 1


def test_inherited_reset_is_cancel_only_and_never_cancels_an_owned_prompt():
    backend, adapter = prompt()
    port = 'RESEARCH_INHERITED_QUEUE_CANCEL'
    assert adapter.appear(port)
    assert adapter.click(port).semantic_id == 'research/reset/cancel'
    assert adapter._action_ledger.remaining('research.start') == 1
    adapter._research_context.reset_entry_receipt = SimpleNamespace(generation=9)
    assert not adapter.appear(port)
    with pytest.raises(SemanticGateClosed):
        adapter.click(port)
    assert len(backend.taps) == 1


def test_native_reset_stabilizes_cards_then_selection_stabilizes_detail(monkeypatch):
    from tests.test_alas_config_branch_compatibility import method
    from tests.test_research_series_identity import selected_adapter

    adapter, oracle = selected_adapter()
    monkeypatch.setattr('alas_headless.current_semantic_session', lambda: adapter)
    oracle.read_state = Mock(return_value=SimpleNamespace(generation=11))
    oracle.wait_for = Mock()
    oracle.research_detail_state = Mock(wraps=oracle.research_detail_state)
    host = Mock()
    host.appear_then_click.return_value = False
    # Recent ALAS uses match_template_color both for the initial availability
    # check and the two polls around the already-owned reset confirmation.
    # A bare Mock stays truthy forever and the native loop cannot advance.
    host.match_template_color.side_effect = [True, False, False]
    def confirm_once(_):
        if adapter._research_context.reset_confirm_receipt is None:
            return adapter.click('POPUP_CONFIRM')
        return False

    host.handle_popup_confirm.side_effect = confirm_once
    adapter._research_context.reset_entry_receipt = SimpleNamespace(generation=10)
    stable = method('module/research/ui.py', 'ResearchUI', 'ensure_research_stable')
    host.ensure_research_stable.side_effect = lambda: stable(host)
    native = method('module/research/research.py', 'RewardResearch', 'research_reset',
                    RESET_AVAILABLE='RESET_AVAILABLE')
    assert native(host, drop=Mock())
    assert len(adapter._research_context.last_projects) == 5
    oracle.research_detail_state.assert_not_called()
    adapter.click_research_project_code('G-412-MI', series=9)
    stable(host)
    assert oracle.research_detail_state.call_count == 2
