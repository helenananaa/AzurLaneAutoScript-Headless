"""Only the one freshly opened Guild card can authorize a generic exchange dialog."""
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.semantic import guild_shop as port
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from alas_headless.oracle.guild_shop import ROOT, UNDERLAY
from tests.semantic_support.observer_fixtures import make_button, make_image, make_text
from tests.test_shop_cn_guild import advance, text_at
from tests.test_shop_guild_native import award, fixed_dialog, settled


WINDOW = ROOT + 'Msgbox(Clone)/window/'
STAMP = 10_000_000_000


def shelf(cn, step):
    backend, reader, item = fixed_dialog(cn)
    buttons = backend.buttons['buttons']
    texts, images = backend.ui['texts'], backend.ui['images']
    for values in (buttons, texts, images):
        values[:] = [v for v in values if '/Msgbox(Clone)/' not in v['path']]
        if step:
            for v in values:
                v['path'] = v['path'].replace(ROOT, UNDERLAY)
    buttons[5]['instance_id'] = -500
    if step:
        for b in buttons:
            b['raycast_top'] = False
        texts.extend([
            make_text('信息' if cn else 'Info', WINDOW + 'top/bg/infomation/title'),
            make_text('确认兑换该商品' if cn else 'Would you like to exchange for this item?',
                      WINDOW + 'msg_panel/content'),
        ])
        for i, (label, sprite, x) in enumerate([
            ('兑换' if cn else 'Exchange', 'btn_big_blue', 790),
            ('取消' if cn else 'Cancel', 'btn_big_grey', 490),
        ], 1):
            path = WINDOW + f'button_container/custom_button_{i}(Clone)'
            button = make_button(path.split('/')[-1], path, x, 515)
            buttons.append(dict(button, instance_id=-100 - i))
            texts.append(make_text(label, path + '/pic'))
            images.append(dict(make_image(path, sprite, button['adb_bounds']), raycast_target=True))
        reader._input_dispatch_count = 1
    backend.snapshot['snapshot_monotonic_ns'] = STAMP + step * 100_000_000
    for _ in range(step):
        advance(backend)
    backend.buttons['button_count'] = len(buttons)
    backend.ui['text_count'] = len(texts)
    backend.ui['image_count'] = len(images)
    return backend, reader, item


@pytest.mark.parametrize('cn', [False, True])
@pytest.mark.parametrize('case', [
    'ok', 'inherited', 'wrong-prompt', 'new-instance', 'balance', 'currency', 'price', 'stock', 'gems',
    'shelf', 'scene', 'pid', 'stale', 'old', 'regressed', 'input', 'dialog', 'foreign', 'duplicate', 'clock',
    'swapped', 'truncated', 'ambiguous', 'covered', 'sprite', 'underlay', 'other-item', 'overlap',
])
def test_fixed_exchange_requires_fresh_matching_opening(cn, case):
    before, original, item = shelf(cn, 0)
    opening = original.open_guild_fixed(item, 1200)
    assert len(before.taps) == 1 and opening.inputs == 1
    mounted, initial, _ = shelf(cn, 1)
    assert initial.inherited_guild_exchange_visible(initial.read_state(), initial.read_ui_state())
    quote = initial.guild_fixed_quote(item, 1200, opening)
    assert quote.kind == 'guild_shop_exchange_tip' and not mounted.taps
    b, reader, _ = shelf(cn, 1 if case == 'stale' else 2)
    controls = b.buttons['buttons']
    if case == 'inherited':
        opening = None
    elif case == 'wrong-prompt':
        text_at(b, '/msg_panel/content')['text'] = '刷新商品列表' if cn else 'Refresh?'
    elif case == 'new-instance':
        controls[5]['instance_id'] = -501
    elif case == 'balance':
        text_at(b, '/resList/res(Clone)/Text')['text'] = '1199'
    elif case == 'currency':
        b.ui['images'][6]['sprite'] = 'gem'
    elif case == 'price':
        text_at(b, '/content/3/consume/contain/Text')['text'] = '80'
    elif case == 'stock':
        text_at(b, '/content/3/count_contain/label')['text'] = '可兑换次数 0/1' if cn else 'Limit:0/1'
    elif case == 'gems':
        text_at(b, '/gem/Text')['text'] = '122'
    elif case == 'shelf':
        text_at(b, '/content/0/consume/contain/Text')['text'] = '250'
    elif case == 'scene':
        b.snapshot['scene_handle'] -= 1
    elif case == 'pid':
        opening = replace(opening, pid=1235)
    elif case == 'old':
        b.snapshot['snapshot_monotonic_ns'] = STAMP + 5_000_000_001
    elif case == 'regressed':
        b.snapshot['snapshot_monotonic_ns'] = STAMP
    elif case == 'clock':
        b.snapshot['snapshot_monotonic_ns'] = STAMP + 90_000_000
    elif case == 'input':
        reader._input_dispatch_count += 1
    elif case == 'dialog':
        controls[-2]['instance_id'] -= 3
    elif case == 'foreign':
        b.foreground = 'other/.Activity'
    elif case == 'duplicate':
        controls.append(controls[-2].copy())
        b.buttons['button_count'] += 1
    elif case == 'swapped':
        b.ui['texts'][-2]['text'] = b.ui['texts'][-1]['text']
    elif case == 'truncated':
        b.ui['text_truncated'] = True
    elif case == 'ambiguous':
        b.ui['texts'].append(make_text('50', WINDOW + 'price'))
        b.ui['text_count'] += 1
    elif case == 'covered':
        controls[-2]['raycast_top'] = False
    elif case == 'sprite':
        b.ui['images'][-2]['sprite'] = 'btn_big_grey'
    elif case == 'underlay':
        controls[0]['raycast_top'] = True
    elif case == 'other-item':
        item = replace(item, index=4)
    elif case == 'overlap':
        controls[-1].update(adb_point=controls[-2]['adb_point'], adb_bounds=controls[-2]['adb_bounds'])
        b.ui['images'][-1]['adb_bounds'] = controls[-2]['adb_bounds']
    if case == 'ok':
        assert reader.confirm_guild_fixed(item, 1200, quote, opening).semantic_id == 'shop/purchase/confirm'
        with pytest.raises(SemanticGateClosed):
            reader.confirm_guild_fixed(item, 1200, quote, opening)
        assert len(b.taps) == 1
    else:
        with pytest.raises(SemanticGateClosed):
            reader.confirm_guild_fixed(item, 1200, quote, opening)
        assert not b.taps


@pytest.mark.parametrize('case', ['mixed', 'missing-id', 'existing', 'duplicate', 'changed', 'unfunded'])
def test_no_opening_for_unproven_fixed_card(case):
    b, reader, item = shelf(False, 0)
    if case == 'mixed':
        b.ui['images'][0]['sprite'] = 'gem'
    elif case == 'missing-id':
        del b.buttons['buttons'][5]['instance_id']
    elif case == 'existing':
        b.buttons['buttons'].append(make_button('extra', WINDOW + 'extra'))
        b.buttons['button_count'] += 1
    elif case == 'duplicate':
        text_at(b, '/content/2/name_mask/name')['text'] = item.display_name
        b.ui['images'][5]['sprite'] = item.icon_sprite
    elif case == 'changed':
        text_at(b, '/content/3/consume/contain/Text')['text'] = '41'
    elif case == 'unfunded':
        text_at(b, '/resList/res(Clone)/Text')['text'] = '39'
    with pytest.raises(SemanticGateClosed):
        reader.open_guild_fixed(item, 39 if case == 'unfunded' else 1200)
    assert not b.taps


@pytest.mark.parametrize('cn', [False, True])
@pytest.mark.parametrize('case', ['ok', 'separate-input', 'price', 'lost-reward', 'wrong-icon', 'gold', 'stock'])
def test_exchange_receipt_survives_unverified_debit(monkeypatch, tmp_path, cn, case):
    monkeypatch.setattr(port, 'time', NS(sleep=lambda _: None, monotonic=iter(range(100)).__next__))
    _, first, item = shelf(cn, 0)
    opening = first.open_guild_fixed(item, 1200)
    opened = replace(opening.receipt) if case == 'separate-input' else opening.receipt
    _, entering, _ = shelf(cn, 1)
    _, quoted, _ = shelf(cn, 2)
    b, final, _ = shelf(cn, 3)
    if case == 'price':
        text_at(b, '/content/3/consume/contain/Text')['text'] = '100'
    rb, reward = award(cn, 1)
    text_at(rb, '/name_mask/name')['text'] = item.display_name
    if case != 'wrong-icon':
        rb.ui['images'][0]['sprite'] = item.icon_sprite
    sb, after = settled(cn, 1, case)
    text_at(sb, '/resList/res(Clone)/Text')['text'] = '1160'
    text_at(sb, '/content/3/name_mask/name')['text'] = item.display_name
    text_at(sb, '/content/3/consume/contain/Text')['text'] = '40'
    text_at(sb, '/content/3/count_contain/label')['text'] = (
        ('可兑换次数 ' if cn else 'Limit:') + ('1/1' if case == 'stock' else '0/1'))
    sb.ui['images'][7]['sprite'] = item.icon_sprite
    for _ in range(4):
        advance(rb)
        advance(sb)
    advance(sb)
    observers = iter([entering, quoted, final] + ([] if case == 'lost-reward' else [reward]) + [after] * 30)
    pending = tmp_path / 'guild-shop.pending.json'
    purchase = port.GuildPurchase(None, pending, {})
    recorded = []

    def collect(cmd, receipt):
        assert cmd == 'shop_once' and pending.exists()
        recorded.append(receipt.semantic_id)
        return receipt

    def run():
        adapter = NS(oracle=final, _fresh_input_oracle=lambda: next(observers), _record_direct_action=collect,
                     _dispatch_mutation=lambda _, action: action())
        return port.exchange_guild_item(adapter, purchase, item, 1200, opened, opening=opening)

    if case == 'ok':
        assert run().semantic_id == 'shop/purchase/confirm'
        assert recorded == ['shop/purchase/confirm', 'reward/award-info/close']
        attempt, = purchase.task['guild_shop_selections']
        assert attempt['verified'] and attempt['confirmation_kind'] == 'guild_shop_exchange_tip'
        assert (attempt['reward'], attempt['balance_after'], attempt['stock_after']) == (item.display_name, 1160, 0)
    else:
        with pytest.raises((SemanticGateClosed, AlasSemanticActionDeferred)):
            run()
    assert len(b.taps) == (case not in ('separate-input', 'price'))
    assert pending.exists() == (case not in ('ok', 'separate-input', 'price'))
    assert not sb.taps


def test_duplicate_guild_card_defers_without_opening_or_charging(tmp_path, monkeypatch):
    from unittest.mock import Mock
    from alas_headless.adapter.semantic import shop

    b, reader, item = shelf(True, 0)
    text_at(b, '/content/2/name_mask/name')['text'] = item.display_name
    b.ui['images'][5]['sprite'] = item.icon_sprite
    pending = tmp_path / 'guild-shop.pending.json'
    monkeypatch.setattr(shop, 'pending_guild_item', lambda: port.GuildPurchase(None, pending, {}))
    reader.general_shop_items = lambda: [item]
    reader.shop_currency_balance = lambda cost: 1200
    adapter = Mock(oracle=reader)
    adapter._native_guild_shop_active.return_value = True
    adapter._action_ledger.remaining.return_value = None
    adapter._fresh_input_oracle.return_value = reader
    with pytest.raises(AlasSemanticActionDeferred, match='同名同图标'):
        shop.ShopAdapterPorts.purchase_shop_item_once(
            adapter, item.index, item.canonical_name, item.cost, item.price, guild_order=lambda: None)
    assert not b.taps and not pending.exists()
    pending.write_text("unsettled")
    with pytest.raises(shop.AmbiguousGuildOffer):
        shop.ShopAdapterPorts.purchase_shop_item_once(
            adapter, item.index, item.canonical_name, item.cost, item.price, guild_order=lambda: None)
    assert not b.taps and pending.read_text() == "unsettled"
