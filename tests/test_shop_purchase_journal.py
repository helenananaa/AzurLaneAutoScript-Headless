"""Exercise the native clerk with a real, leased semantic frame at each input."""

import json
from types import SimpleNamespace as NS

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.semantic import shop, shop_journal
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from alas_headless.adapter.task_lifecycle import _current_task
from alas_headless.oracle.guild_shop import ROOT, UNDERLAY
from tests.semantic_support.observer_fixtures import make_button, make_text, make_image, offline_frame_session
from tests.test_original_scheduler_strategy_copy import module as runner
from tests.test_shop_cn_guild import localized, text_at
from tests.test_shop_en_guild import guild
from tests.test_shop_guild_native import award


def _shelf(step, case, gem=False, stocked=False):
    b, _ = localized(guild())
    buttons, texts, images = b.buttons['buttons'], b.ui['texts'], b.ui['images']
    buttons[5]['instance_id'] = -433 if step == 1 and case == 'instance' else -533
    if (step == 1 and case == 'scene') or (step == 2 and case == 'other-scene'):
        b.snapshot['scene_handle'] += 1
    text_at(b, '/selected/Label')['text'] = '军火'
    text_at(b, '/content/3/name_mask/name')['text'] = '舰艇防御教材T3'
    text_at(b, '/content/3/consume/contain/Text')['text'] = '80' if gem else '2400'
    text_at(b, '/content/3/count_contain/label')['text'] = '可兑换次数 1/1'
    if not stocked:
        texts.remove(text_at(b, '/content/3/count_contain/label'))
    for image in images:
        if image['path'].endswith('/consume/contain/icon'):
            image['sprite'] = 'gem' if gem else 'gold'
    images[7]['sprite'] = '16013'
    texts.extend([make_text('15000', ROOT + 'buttonList/top/resources/gold/Text'),
                  make_text('3500', ROOT + 'buttonList/top/resources/gem/Text')])
    if step == 1:
        if case != 'overlay':
            for v in buttons + texts + images:
                v['path'] = v['path'].replace(ROOT, UNDERLAY)
        root = ROOT + 'Msgbox(Clone)/window/'
        panel = root + 'single_item_panel/'
        left = panel + 'left/IconTpl/icon_bg/'
        texts.extend([make_text('舰艇防御教材T3', panel + 'display_panel/name_container/name/Text'),
                      make_text('1', left + 'count')])
        images.append(make_image(left + 'icon', '16013'))
        for i, label in enumerate(('兑换', '取消'), 1):
            name = f'custom_button_{i}(Clone)'
            path = root + 'button_container/' + name
            buttons.append(make_button(name, path, 1090 - 300 * i, 515))
            texts.append(make_text(label, path + '/pic'))
        if case == 'changed':
            text_at(b, '/content/3/consume/contain/Text')['text'] = '90'
        if case == 'gem-before':
            text_at(b, '/gem/Text')['text'] = '3400'
        if case == 'mixed':
            text_at(b, '/gold/Text')['path'] = ROOT + 'buttonList/top/resources/gold/Text'
        if case == 'truncated':
            b.ui['text_truncated'] = True
        if case == 'ambiguous':
            text_at(b, '/content/4/name_mask/name')['text'] = '舰艇防御教材T3'
            images[9]['sprite'] = '16013'
    if step >= 2:
        if case != 'no-debit':
            text_at(b, '/gem/Text' if gem else '/gold/Text')['text'] = '3420' if gem else '12600'
        if case == 'other-debit':
            text_at(b, '/gold/Text' if gem else '/gem/Text')['text'] = '1'
        if case == 'bundle':
            text_at(b, '/content/3/itemBg/item/icon_bg/count')['text'] = '2'
        if stocked and case != 'stock':
            text_at(b, '/content/3/count_contain/label')['text'] = '可兑换次数 0/1'
    if case == 'prefixed':
        for row in buttons + texts + images:
            if row['path'].startswith(UNDERLAY) or (not step and row['path'].startswith(ROOT)) or step >= 2:
                row['path'] = 'root/' + row['path']
    b.buttons['button_count'], b.ui['text_count'], b.ui['image_count'] = len(buttons), len(texts), len(images)
    return b


@pytest.mark.parametrize('case', [
    'ok', 'overlay', 'gems', 'stocked', 'award', 'pending', 'other-command', 'changed', 'truncated',
    'gem-before', 'mixed', 'ambiguous', 'foreign', 'timeout', 'backend', 'no-debit', 'other-debit',
    'bundle', 'stock', 'replaced', 'unproven-award', 'wrong-award', 'scene', 'instance', 'other-scene',
    'before-input', 'after-input', 'prefixed',
])
def test_record_ordinary_debit_at_most_once(tmp_path, monkeypatch, case):
    monkeypatch.setattr(shop, 'time', NS(sleep=lambda _: None, monotonic=iter(range(100)).__next__))
    monkeypatch.setattr(shop_journal, 'time', NS(sleep=lambda _: None))
    command = 'shop_once' if case in ('overlay', 'stocked', 'stock') else 'shop_frequent'
    pending = tmp_path / f'{command}.pending.json'
    if case == 'pending':
        pending.write_bytes(b'prior')
    gem = case == 'gems'
    stocked = case in ('stocked', 'stock')
    b = _shelf(0, case, gem, stocked)
    session, adapter, bridge, _ = offline_frame_session(b)
    task = dict(command=command, actions=[])
    runner.record_direct_actions(adapter, lambda: task, [])
    generation = b.snapshot['generation']

    def on_tap():
        step = len(b.taps)
        assert step <= 3
        if step == 1:
            assert not pending.exists()
        if step == 2:
            assert not json.loads(pending.read_text())['verified']
            if case == 'backend':
                raise SemanticGateClosed('backend error after submission')
            if case == 'replaced':
                pending.write_bytes(b'replaced')
        if step == 2 and case in ('award', 'unproven-award', 'wrong-award'):
            new, _ = award(True, 1)
            text_at(new, '/name_mask/name')['text'] = '舰艇防御教材T3'
            new.ui['images'][0]['sprite'] = '16012' if case == 'wrong-award' else '16013'
        elif (step == 3 and case == 'unproven-award') or (step == 2 and case == 'timeout'):
            return
        else:
            new = _shelf(step, case, gem, stocked)
        b.buttons, b.ui = new.buttons, new.ui
        b.snapshot['scene_handle'] = new.snapshot['scene_handle']
        if (step == 1 and case == 'before-input') or (step == 2 and case == 'after-input'):
            adapter.oracle._mark_input_dispatched()
        for doc in (b.snapshot, b.buttons, b.ui):
            doc['generation'] = generation + step
        if case == 'foreign':
            bridge.package_pid.return_value = bridge.pid + 1

    def buy():
        with runner.native_task(session, task, tmp_path, config=NS()):
            return adapter.purchase_shop_item_once(3, 'BookBlueT3', 'Gems' if gem else 'Coins', 80 if gem else 2400)

    b.on_tap = on_tap
    token = _current_task.set('tactical' if case == 'other-command' else command)
    try:
        if case in ('ok', 'overlay', 'gems', 'stocked', 'award', 'prefixed'):
            purchase = buy()
            assert purchase.semantic_id == 'shop/purchase/confirm'
            assert task['action_units'] == {'shop.purchase': 1}
            row, = task['shop_purchases']
            assert row['verified'] and row['currency'] == ('Gems' if gem else 'Coins')
            assert row['item'] == 'BookBlueT3' and row['quantity'] == row['amount'] == 1
            assert row['balances_before'] == {'Coins': 15000, 'Gems': 3500}
            assert row['balances_after'] == ({'Coins': 15000, 'Gems': 3420} if gem
                                             else {'Coins': 12600, 'Gems': 3500})
            assert row['balance_before'] - row['balance_after'] == row['total'] == row['unit_price']
            assert row['open_generation'] < row['confirm_generation'] < row['after_generation']
            assert row['stock_after'] == (0 if stocked else None)
            assert len(task['actions']) == len(b.taps) == (3 if case == 'award' else 2)
            assert row['pending'] is False and not pending.exists()
            if case == 'award':
                assert row['reward'] == '舰艇防御教材T3'
        elif case == 'pending':
            with pytest.raises(AlasSemanticActionDeferred, match='未重复提交'):
                buy()
            assert pending.read_bytes() == b'prior' and not b.taps
        else:
            with pytest.raises(SemanticGateClosed):
                buy()
            if case == 'other-command':
                assert not b.taps and 'shop_purchases' not in task
                return
            row, = task['shop_purchases']
            assert not row['verified']
            if case in ('changed', 'gem-before', 'mixed', 'truncated', 'ambiguous', 'foreign',
                        'scene', 'instance', 'before-input'):
                assert len(b.taps) == 1 and not pending.exists()
            else:
                assert len(b.taps) == (3 if case == 'unproven-award' else 2)
                assert pending.exists() and row['pending']
                if case == 'replaced':
                    assert pending.read_bytes() == b'replaced'
                with runner.native_task(session, task, tmp_path), pytest.raises(AlasSemanticActionDeferred):
                    shop_journal.ordinary_purchase(NS())
    finally:
        _current_task.reset(token)
    assert shop_journal.ordinary_purchase(NS()) is None


@pytest.mark.parametrize('state', ['verified', 'pending', 'unsubmitted', 'failed-log', 'untrusted'])
def test_web_log_distinguishes_a_verified_debit_and_an_unconfirmed_input(state):
    emitted = []
    row = dict(item='BookBlueT3', display_name='舰艇防御教材T3', currency='Coins', amount=1, total=2400,
               balance_before=15000, balance_after=12600, verified=True, pending=False)
    record = dict(shop_purchases=[row])
    if state in ('pending', 'unsubmitted'):
        row.update(verified=False, pending=state == 'pending')
    if state == 'untrusted':
        row.update(display_name='舰艇防御教材T3\n[ERROR] text')
    if state == 'failed-log':
        def emit(_):
            raise RuntimeError('sink closed')
    else:
        emit = emitted.append
    runner.log_shop_purchases(record, NS(info=emit, warning=emit))
    if state == 'failed-log':
        assert record['action_recording_errors'] == ['RuntimeError'] and row['verified']
    elif state == 'pending':
        assert len(emitted) == 1 and '待核实' in emitted[0] and '2400' not in emitted[0]
    elif state == 'unsubmitted':
        assert not emitted
    else:
        text, = emitted
        assert '2400 物资' in text and '15000 → 12600' in text and '\n' not in text
        assert ('BookBlueT3' if state == 'untrusted' else '舰艇防御教材T3') in text
