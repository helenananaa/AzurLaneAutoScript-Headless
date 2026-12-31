"""Typed oil rejection reaches native ALAS instead of another finish input."""
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from alas_headless import SemanticGateClosed
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from tests.test_game_tips_loading_presence import host
from tests.test_alas_config_branch_compatibility import method


def retained(drift=False):
    backend, oracle, adapter = host(drift, 'commission-oil-maxed-r182.json')
    # Retain the original immutable pair; no repeated old transport responses.
    state, ui = oracle.read_state(), oracle.read_ui_state()
    oracle.read_state = lambda: state
    oracle.read_ui_state = lambda **_kwargs: ui
    adapter.begin_commission()
    return backend, oracle, adapter


@pytest.mark.parametrize('drift', [False, True])
def test_actual_client_oil_rejection_yields_to_native_oil_maxed_handler(drift):
    backend, oracle, adapter = retained(drift)
    assert oracle.commission_reward_oil_maxed()
    assert adapter.appear('OIL_MAXED') is True
    assert adapter.appear('REWARD_1') is False
    assert adapter.appear('REWARD_1_WHITE') is False
    before = adapter._action_ledger.remaining('commission.reward')
    with pytest.raises(AlasSemanticActionDeferred, match='client oil capacity'):
        adapter.click('REWARD_1')
    assert adapter._action_ledger.remaining('commission.reward') == before
    assert not backend.taps


def test_original_receive_loop_raises_original_oil_maxed_without_a_new_claim():
    backend, _, adapter = retained()
    class OilMaxed(Exception): pass
    stat = Mock()
    stat.new.return_value.__enter__ = Mock(return_value=None)
    stat.new.return_value.__exit__ = Mock(return_value=False)
    owner = SimpleNamespace(stat=stat, config=SimpleNamespace(DropRecord_CommissionRecord='none', SERVER='cn'),
        device=SimpleNamespace(screenshot=Mock()), ui_page_appear=lambda *a, **kw: False,
        interval_reset=Mock(), ui_main_appear_then_click=lambda *a, **kw: False,
        appear=lambda name, **kw: adapter.appear(name) if name == 'OIL_MAXED' else False,
        appear_then_click=lambda name, **kw: adapter.appear(name) if name in ('REWARD_1', 'REWARD_1_WHITE') else False)
    receive = method('module/commission/commission.py', 'RewardCommission', '_commission_receive',
        Timer=Mock(), OilMaxed=OilMaxed, page_commission='page_commission', page_reward='page_reward',
        EXP_INFO_S_REWARD='EXP', GET_ITEMS_1='AWARD1', GET_ITEMS_2='AWARD2', GET_ITEMS_3='AWARD3',
        REWARD_1='REWARD_1', REWARD_1_WHITE='REWARD_1_WHITE',
        REWARD_GOTO_COMMISSION='GO', REWARD_GOTO_COMMISSION_WHITE='GO_WHITE', OIL_MAXED='OIL_MAXED')
    with pytest.raises(OilMaxed): receive(owner)
    assert not backend.taps


@pytest.mark.parametrize('change', ['unrelated-message', 'missing-owner', 'foreign-package', 'incoherent', 'truncated'])
def test_unknown_tip_is_not_promoted_to_oil_recovery(change):
    backend, oracle, _ = host(fixture='commission-oil-maxed-r182.json')
    tip = next(t for t in backend.ui['texts'] if '/toolTip(Clone)/Text' in t['path'])
    if change == 'unrelated-message': tip['text'] = '其他通知'
    elif change == 'missing-owner':
        backend.buttons['buttons'] = [b for b in backend.buttons['buttons'] if not b['path'].endswith('/event/frame/finish_btn')]
        backend.buttons['button_count'] = len(backend.buttons['buttons'])
    elif change == 'foreign-package': backend.snapshot['package'] = 'unrelated.package'
    elif change == 'incoherent': backend.ui['generation'] += 10
    else: tip['flags'] |= 0x10
    if change in ('unrelated-message', 'missing-owner'):
        assert not oracle.commission_reward_oil_maxed()
    else:
        with pytest.raises(SemanticGateClosed): oracle.commission_reward_oil_maxed()
    assert not backend.taps


def english_reward(*, toast=True, previous=True):
    from dataclasses import replace
    from tests.test_commission_next_reward_cycle import next_cycle
    from tests.semantic_support.observer_fixtures import make_text
    b, o, a = next_cycle()
    en = 'com.YoStarEN.AzurLane'
    for part in (b.snapshot, b.buttons, b.ui):
        part['package'] = en
    o.fingerprint = replace(o.fingerprint, package=en)
    if toast:
        b.ui['texts'].append(make_text(
            "<color=white>You can't hold any more Oil. Unable to collect commission reward.</color>",
            'OverlayCamera/Overlay/UIOverlay/TipPanel(Clone)/Grid/toolTip(Clone)/Text'))
        b.ui['text_count'] += 1
    if not previous:
        a._commission_context.reward_claim_receipt = None
    a._commission_context.reward_close_receipts.clear()
    return b, o, a


@pytest.mark.parametrize('method,button', [
    ('appear', 'REWARD_1'), ('appear', 'REWARD_1_WHITE'), ('click', 'REWARD_1'), ('click', 'REWARD_1_WHITE'),
])
def test_en_oil_full_rejection_leaves_native_receive_loop_without_another_claim(method, button):
    b, o, a = english_reward()
    assert o.commission_reward_oil_maxed()
    with pytest.raises(AlasSemanticActionDeferred, match='拒绝领取委托奖励'):
        getattr(a, method)(button)
    assert a._action_ledger.remaining('commission.reward') == 1
    assert not b.taps


@pytest.mark.parametrize('case', ['after-award', 'before-award', 'exp-only', 'no-claim', 'invalid-counter'])
def test_oil_defer_records_only_current_award_cycle_and_remaining_frame_counter(case):
    from alas_headless.adapter.task_lifecycle import semantic_task_scope, TaskCapabilityUnavailable

    b, live, a = english_reward(previous=case != 'no-claim')
    counter = Mock(return_value=2)
    if case == 'invalid-counter':
        counter.side_effect = SemanticGateClosed('counter ambiguous')
    frame = SimpleNamespace(
        fingerprint=live.fingerprint, commission_reward_oil_maxed=live.commission_reward_oil_maxed,
        reward_summary_count=counter,
    )
    live.reward_summary_count = Mock(side_effect=AssertionError('must not reopen live summary'))
    a._frame_observation_oracle = lambda: frame
    a._commission_context.reward_close_receipts = [SimpleNamespace(
        semantic_id='reward/ship-exp/close' if case == 'exp-only' else 'reward/award-info/close',
        generation=b.snapshot['generation'] - (3 if case == 'before-award' else 1))]
    session = SimpleNamespace(discard_task_state=Mock(), trace=None)
    with pytest.raises(TaskCapabilityUnavailable, match='石油已达上限'):
        with semantic_task_scope(session, 'commission'):
            a._commission_reward_oil_maxed(frame)
    assert session.last_task_outcome['outcome'] == 'action-deferred'
    error = session.last_task_error
    assert error['commission_award_seen'] is (case in ('after-award', 'invalid-counter'))
    assert error['commission_remaining'] == (None if case == 'invalid-counter' else 2)
    assert ('已出现结算页' in error['message']) is error['commission_award_seen']
    assert ('仍有 2 项待领取' in error['message']) is (case != 'invalid-counter')
    assert not b.taps


def test_en_expired_toast_cannot_repeat_the_same_unproven_claim():
    b, o, a = english_reward(toast=False, previous=False)
    first = a.click('REWARD_1')
    assert len(b.taps) == 1
    for part in (b.snapshot, b.buttons, b.ui):
        part['generation'] += 1
    with pytest.raises(AlasSemanticActionDeferred, match='未重复提交'):
        a.click('REWARD_1_WHITE')
    assert a._commission_context.reward_claim_receipt == first
    assert len(b.taps) == 1


@pytest.mark.parametrize('change', ['accept', 'unrelated', 'other', 'duplicate', 'skipped', 'split'])
def test_en_reward_rejection_must_belong_to_this_commission_and_complete_frame(change):
    b, oracle, _ = english_reward()
    tip = b.ui['texts'][-1]
    if change == 'accept':
        tip['text'] = "You can't hold any more Oil. Unable to accept commission"
    elif change == 'unrelated':
        tip['text'] += 'other'
    elif change == 'other':
        tip['path'] = 'other/Text'
    elif change == 'duplicate':
        b.ui['texts'].append(dict(tip))
        b.ui['text_count'] += 1
    elif change == 'skipped':
        b.ui['skipped_count'] = 1
    else:
        b.ui['generation'] += 1
    if change in ('duplicate', 'skipped', 'split'):
        with pytest.raises(SemanticGateClosed):
            oracle.commission_reward_oil_maxed()
    else:
        assert not oracle.commission_reward_oil_maxed()
    assert not b.taps
