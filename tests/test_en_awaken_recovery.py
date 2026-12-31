"""No live payment can be inherited from a stale English Awakening dialog."""

from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.instances import device
from alas_headless.oracle import en_awaken as en
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_ui,
)
from tests.test_original_scheduler_strategy_copy import module


def frame(generation, page='offer', *, gold=42000, price=6000, ship='Example',
          cap=120, chip='15008', chips=8800, current=115, cost=600):
    texts = [make_text(str(gold), 'ui' + en.GOLD), make_text(ship, 'ui' + en.NAME),
             make_text(str(current), 'ui' + en.LEVEL + 'level_label/Text'),
             make_text('12/Max' if page in ('detail', 'offer') else '12/200', 'ui' + en.LEVEL + 'exp_info')]
    buttons, images = [make_button('view', 'ui/ShipDetailView(Clone)/view')], []
    if page == 'detail':
        buttons.append(dict(make_button('level_bg', 'ui' + en.LEVEL.rstrip('/')), instance_id=712))
        buttons.append(make_button('scene', 'ui/ShipMainScene(Clone)/back'))
        images.append(make_image('ui' + en.LEVEL + 'tip', 'renzhijuexing_icon',
                                 dict(left=630, top=350, right=650, bottom=370)))
    if page == 'offer':
        texts.extend([make_text('Awakening', en.ROOT + 'top/title_list/infomation/title'),
                      make_text(en.NOTICE, en.PANEL + 'content'),
                      make_text(f'{current}->{cap}', en.PANEL + 'content_num')])
        for number, (button, label) in enumerate((('confirm_btn', 'Confirm'), ('cancel_btn', 'Cancel'))):
            path = en.ROOT + 'btns/' + button
            buttons.append(dict(make_button(button, path, x=450+number*200), instance_id=911+number))
            texts.append(make_text(label, path + '/Image'))
        for i, (sprite, balance, amount) in enumerate((('gold', gold, price), (chip, chips, cost))):
            base = en.PANEL + 'items/item(Clone)/icon_bg/'
            bounds = dict(left=280+i*200, right=360+i*200, top=100, bottom=180)
            images.append(make_image(base + 'icon', sprite, bounds))
            texts.append(make_text(f'<color=#92fc63FF>{balance}</color>/{amount}', base + 'count', bounds))
    if page == 'result':
        path = en.RESULT
        buttons.append(dict(make_button('AwakenCompleteWindows(Clone)', path), instance_id=-412))
        texts.append(make_text("Cognitive Awakening Complete\nThis ship's Level Cap has increased to Level "
                               f"<color=#92fc63FF>{cap}</color>",
                               path + '/window/desc'))
    b = FakeBackend(buttons)
    b.ui = make_ui(texts, images=images)
    for value in (b.snapshot, b.ui, b.buttons):
        value.update(package=en.EN, generation=generation)
    b.foreground = en.EN + '/com.manjuu.azurlane.MainActivity'
    reader = make_oracle(b)
    reader.fingerprint = replace(reader.fingerprint, package=en.EN, component=b.foreground)
    return b, reader


def active_offer(**kwargs):
    owner, oracle = frame(10, 'detail')
    _, prior = frame(9, 'detail')
    detail = prior._awaken_detail_state(9, 'Example')
    _, order = frame(11, **kwargs)
    fresh = iter((prior, oracle, order)).__next__
    cost, _ = oracle.open_awaken_confirmation(detail, fresh=fresh)
    assert len(owner.taps) == 1
    return oracle, cost


def test_result_is_proved_after_one_current_quote_and_newer_message_and_detail():
    oracle, cost = active_offer()
    pairs = [frame(12), frame(13, 'result', gold=36000), frame(14, 'result', gold=36000),
             frame(15, 'returned', gold=36000)]
    reader = iter([r for b, r in pairs]).__next__
    seen = []
    receipt = oracle.commit_awaken_confirmation(cost, fresh=reader, report=seen.append)
    assert (receipt.current_level, receipt.target_level) == (115, 120)
    assert receipt.actions == tuple(seen)
    assert [r.generation for r in seen] == [12, 14]
    with pytest.raises(SemanticGateClosed, match='original quote'):
        oracle.commit_awaken_confirmation(cost, fresh=reader)
    assert [len(b.taps) for b, _ in pairs] == [1, 0, 1, 0]


@pytest.mark.parametrize('issue', ['balance', 'name', 'level', 'covered', 'unadvanced', 'duplicate', 'prompt'])
def test_completion_needs_the_same_ship_explicit_result_and_debited_balance(issue):
    _, cost = active_offer()
    b, reader = frame(15, 'result', gold=42000 if issue == 'balance' else 36000,
                      ship='Changed' if issue == 'name' else 'Example', cap=125 if issue == 'level' else 120)
    if issue == 'covered':
        b.buttons['buttons'][-1]['raycast_top'] = False
    elif issue == 'unadvanced':
        b.ui['texts'][3]['text'] = '120/Max'
    elif issue == 'duplicate':
        b.ui['texts'].append(dict(b.ui['texts'][-1]))
        b.ui['text_count'] += 1
    elif issue == 'prompt':
        b.buttons['buttons'].append(make_button('confirm_btn', en.ROOT + 'btns/confirm_btn'))
        b.buttons['button_count'] += 1
    assert not en.completion(reader, reader.read_state(), reader.read_ui_state(), cost=cost)
    assert not b.taps


@pytest.mark.parametrize('change', [dict(ship='Other'), dict(gold=43000), dict(price=6200), dict(chips=7890),
                                    dict(cap=125), dict(chip='15012'), dict(cost=800), dict(current=110),
                                    dict(price=0)])
def test_changed_offer_never_submits_either_copy(change):
    oracle, cost = active_offer()
    b, changed = frame(12, **change)
    with pytest.raises(SemanticGateClosed):
        oracle.commit_awaken_confirmation(cost, fresh=lambda: changed)
    with pytest.raises(SemanticGateClosed, match='original quote'):
        oracle.commit_awaken_confirmation(cost, fresh=lambda: frame(13)[1])
    assert not b.taps


@pytest.mark.parametrize('issue', ['stale', 'missing', 'ambiguous', 'covered', 'foreground', 'component',
                                   'changed-button', 'partial', 'mixed', 'replaced', 'unfunded', 'interleaved'])
def test_unverified_payment_is_rejected(issue):
    kwargs = dict(gold=1500) if issue == 'unfunded' else {}
    oracle, cost = active_offer(**kwargs)
    b, new = frame(11 if issue == 'stale' else 12, **kwargs)
    if issue == 'missing':
        b.ui['texts'].pop()
        b.ui['text_count'] -= 1
    elif issue == 'ambiguous':
        b.ui['texts'].append(dict(b.ui['texts'][-1]))
        b.ui['text_count'] += 1
    elif issue == 'covered':
        b.buttons['buttons'][1]['raycast_top'] = False
    elif issue == 'foreground':
        b.foreground = 'other/.Other'
    elif issue == 'component':
        new.fingerprint = replace(new.fingerprint, package='other')
    elif issue == 'changed-button':
        b.buttons['buttons'][1]['instance_id'] = 445
    elif issue == 'partial':
        b.ui['skipped_count'] = 1
    elif issue == 'mixed':
        b.ui['generation'] = 13
    elif issue == 'replaced':
        cost = replace(cost)
    elif issue == 'interleaved':
        oracle._tap(1, 1)
    with pytest.raises(SemanticGateClosed):
        oracle.commit_awaken_confirmation(cost, fresh=lambda: new)
    assert not b.taps


def test_just_reading_an_inherited_quote_does_not_authorize_submission():
    first, owner = frame(10)
    second, current = frame(11)
    cost = owner.awaken_cost_state(9, 'Example')
    with pytest.raises(SemanticGateClosed, match='original quote'):
        owner.commit_awaken_confirmation(cost, fresh=lambda: current)
    assert not first.taps and not second.taps


def test_insufficient_offer_cancels_once_and_restores_unchanged_detail():
    oracle, cost = active_offer(gold=800)
    pairs = [frame(12, gold=800), frame(13, 'detail', gold=800)]
    fresh = iter([r for b, r in pairs]).__next__
    action = oracle.cancel_awaken_confirmation(cost, fresh=fresh)
    assert action.semantic_id == 'awaken/confirm/cancel'
    assert [len(b.taps) for b, _ in pairs] == [1, 0]


def test_next_awakening_run_keeps_new_receipts_even_if_values_repeat():
    _, reader = frame(12)
    cost = reader.awaken_cost_state(9, 'Example')
    first = (cost, replace(cost, generation=22))
    assert module.task_receipt_offset(first, first) == 2
    assert module.task_receipt_offset(first, (*first, replace(cost, generation=39))) == 2
    assert module.task_receipt_offset(first, ()) == 0
    assert module.task_receipt_offset(first, (replace(cost),)) == 0
    replacement = tuple(replace(row) for row in first)
    assert first == replacement
    assert module.task_receipt_offset(first, replacement) == 0


def shift(entry, delta):
    b, _ = entry
    for row in (b.buttons['buttons'][1], b.ui['images'][0]):
        for side in ('left', 'right'):
            row['adb_bounds'][side] += delta
    b.buttons['buttons'][1]['adb_point']['x'] += delta
    return entry


def test_sliding_detail_waits_for_two_complete_stationary_frames_before_entry():
    frames = [shift(frame(10, 'detail'), 1598), shift(frame(11, 'detail'), 90),
              frame(12, 'detail'), frame(13, 'detail'), frame(14)]
    current = iter([r for _, r in frames])
    _, oracle = frames[0]
    detail = oracle._awaken_detail_state(9, 'Example')
    cost, action = oracle.open_awaken_confirmation(detail, fresh=current.__next__)
    assert cost.generation == 14 and action.generation == 13
    assert [b.taps for b, _ in frames] == [[], [], [], [(640, 360)], []]


@pytest.mark.parametrize('delta', [0, 1598, -880])
def test_frozen_or_offscreen_entry_never_opens_an_offer(delta):
    b, oracle = shift(frame(10, 'detail'), delta)
    detail = oracle._awaken_detail_state(9, 'Example')
    with pytest.raises(SemanticGateClosed, match='did not settle'):
        oracle.open_awaken_confirmation(detail, fresh=lambda: oracle)
    assert not b.taps


def test_detail_allows_only_an_observed_relogin_key():
    b, first = frame(10, 'detail')
    _, second = frame(11, 'detail')
    key = en.inherited_entry(first, first.read_state(), first.read_ui_state())
    assert key and key == en.inherited_entry(second, second.read_state(), second.read_ui_state())
    shift((b, first), 1598)
    assert en.inherited_entry(first, first.read_state(), first.read_ui_state()) is None
    assert not b.taps


@pytest.mark.parametrize('message', [
    'Awakening failed! Level Cap increased to 120', 'Awakening complete! Level Cap increased to 125',
    'Awakening complete! Level Cap not increased to 120', 'Awakening successful? Level Cap increased to 120',
    'Awakening complete! Level Cap increased to 120. Cost: 600',
])
def test_negative_or_ambiguous_message_never_counts_as_completion(message):
    assert not en.completion_text(message, 120)


@pytest.mark.parametrize('changed', [False, True])
@pytest.mark.parametrize(('page', 'reason'), [('offer', 'awaken-offer'), ('result', 'awaken-complete')])
def test_stable_inherited_offer_only_allows_relogin(changed, monkeypatch, page, reason):
    first, second = frame(10, page), frame(11, page, gold=35500 if changed else 42000)
    b, oracle = first
    runtime = NS(package=en.EN, component=b.foreground)
    handle = NS(pid=b.snapshot['pid'], foreground_component=b.foreground_component)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=oracle))
    pairs = iter((first, second))

    def current():
        _, reader = next(pairs)
        return reader, reader.read_state(), reader.read_ui_state()

    bridge = NS(pid=handle.pid, verify_environment=Mock(), frame=current)
    profile = NS(bridge=bridge, native_schedule=True, server='Washington', verified_pid=None)
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    if changed:
        monkeypatch.setattr(module.time, 'monotonic', iter((0, 13)).__next__)
        with pytest.raises(RuntimeError):
            module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
    else:
        result = module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
        assert result['mode'] == 'restart' and result['inherited'] == reason
    assert not b.taps and not second[0].taps
