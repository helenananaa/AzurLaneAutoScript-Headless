"""English Guild supply stock, and the offer on the final input frame."""

from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.oracle.en_inventory import EN
from alas_headless.oracle.guild_shop import PANEL, LIST, UNDERLAY, REFRESH_TEXT
from alas_headless.adapter.semantic import guild_shop as port
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from alas_headless.adapter.task_lifecycle import _current_task
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_ui,
)


ROOT = 'OverlayCamera/Overlay/UIMain/'
SHOP = ROOT + 'ShopSupplyShopUI(Clone)/'


def test_native_choice_uses_current_template_only(tmp_path):
    _, oracle = guild()
    item = oracle.general_shop_items()[3]
    token = _current_task.set('shop_once')
    try:
        with pytest.raises(AlasSemanticActionDeferred):
            port.native_guild_choice(oracle, item)
        for choice in ('plane', 'gun'):
            with port.guild_shop_scope(NS(GuildShop_PLATE_T4=choice), tmp_path, {}):
                configured = port.native_guild_choice(oracle, item)
                assert configured.choice == choice
        with port.guild_shop_scope(NS(GuildShop_PLATE_T4='invalid'), tmp_path, {}):
            with pytest.raises(AlasSemanticActionDeferred):
                port.native_guild_choice(oracle, item)
        with pytest.raises(AlasSemanticActionDeferred):
            port.native_guild_choice(oracle, item)
    finally:
        _current_task.reset(token)


@pytest.mark.parametrize('sent', [True, False])
def test_uncertain_exchange_keeps_receipt_and_never_repeats(tmp_path, sent, monkeypatch):
    monkeypatch.setattr(port.time, 'sleep', lambda *_: None)
    journal = tmp_path / 'guild-shop.pending.json'
    oracle = NS(input_dispatch_count=2)
    adapter = NS(oracle=oracle, _fresh_input_oracle=lambda: oracle,
                 _dispatch_mutation=lambda _, action: action())
    writes = []
    def fail(reader):
        writes.append(1)
        assert journal.exists()
        if sent:
            reader.input_dispatch_count += 1
        raise SemanticGateClosed('unproven')
    with pytest.raises(SemanticGateClosed):
        port._submit(adapter, journal, {'item': 'PlateT4'}, fail)
    assert journal.exists() is sent
    if sent:
        with pytest.raises(AlasSemanticActionDeferred):
            port._submit(adapter, journal, {'item': 'PlateT4'}, fail)
        assert writes == [1]


def test_refresh_only_if_native_guild_setting_is_enabled(tmp_path):
    token = _current_task.set('shop_once')
    try:
        with port.guild_shop_scope(NS(GuildShop_Refresh=False), tmp_path, {}):
            with pytest.raises(AlasSemanticActionDeferred):
                port.refresh_guild_shop(NS())
    finally:
        _current_task.reset(token)


def test_en_ordinary_shop_cannot_inherit_an_operation_siren_confirmation():
    b, oracle = guild()
    offer = replace(oracle.general_shop_items()[3], cost='Core', price=35,
                    display_name='Cognitive Chips', icon_sprite='15008', canonical_name='Chip')
    oracle.general_shop_items = lambda: (offer,)
    adapter = AlasSemanticAdapter(oracle, lambda: None, shop_purchase_budget=1)
    with pytest.raises(AlasSemanticActionDeferred, match='未购买'):
        adapter.purchase_shop_item_once(offer.index, 'Chip', 'Core', 35)
    assert not b.taps and adapter._action_ledger.remaining('shop.purchase') == 1


def guild():
    buttons = [make_button(k, ROOT + 'buttonList/top/' + k) for k in ('homeBtn', 'closeBtn')]
    texts = [
        make_text('Shop', ROOT + 'buttonList/top/title/Text'),
        make_text('Supply', ROOT + 'buttonList/shop1List/supplyShop/shop2List/supplyShop/selected/name'),
        make_text('Guild', SHOP + 'toggleGroup/Toggle(Clone)/selected/Label'),
        make_text('1200', SHOP + 'bg/resList/res(Clone)/Text'),
    ]
    images = []
    for index in range(10):
        path = SHOP + f'scroll/content/{index}'
        buttons.append(make_button(str(index), path, x=80 + 95 * index, raycast_top=None))
        texts.extend((
            make_text('T4 Gear Part' if index == 3 else 'Rare Ship', path + '/name_mask/name'),
            make_text('1', path + '/itemBg/item/icon_bg/count'),
            make_text('60' if index == 3 else '300', path + '/consume/contain/Text'),
            make_text('Limit:5/5' if index == 3 else 'Limit:1/1', path + '/count_contain/label'),
        ))
        images.extend((
            make_image(path + '/consume/contain/icon', sprite='res_guildicon'),
            make_image(path + '/itemBg/item/icon_bg/icon', sprite='54014' if index == 3 else '54000'),
        ))
    backend = FakeBackend(buttons)
    backend.ui = make_ui(texts, images=images)
    oracle = make_oracle(backend)
    oracle.fingerprint = replace(oracle.fingerprint, package=EN)
    for projection in (backend.ui, backend.snapshot, backend.buttons):
        projection['package'] = EN
    return backend, oracle


def chooser(choices=None):
    b, oracle = guild()
    for collection in (b.ui['images'], b.ui['texts'], b.buttons['buttons']):
        for value in collection:
            value['path'] = value['path'].replace(ROOT, UNDERLAY)
    buttons = b.buttons['buttons']
    texts, images = b.ui['texts'], b.ui['images']
    buttons.extend((make_button('confirm', PANEL + 'confirm', 640, 654, raycast_top=None),
                    make_button('got', PANEL + 'got', raycast_top=None)))
    texts.extend([
        make_text('Select an item to exchange for：', PANEL + 'got/top/title'),
        make_text('Stock', PANEL + 'got/top/exchange/label'),
        make_text('<color=#92FC63FF>5</color>/5', PANEL + 'got/top/exchange/Text'),
        make_text('0', PANEL + 'confirm/consume/Text'),
        make_text('Cost', PANEL + 'confirm/consume/label'),
        make_text('Confirm', PANEL + 'confirm/Text'),
    ])
    images.extend([
        make_image(UNDERLAY + 'ShopSupplyShopUI(Clone)/bg/resList/res(Clone)/icon', sprite='guildIcon'),
        make_image(PANEL + 'confirm', sprite='btn_big_yellow'),
        make_image(PANEL + 'confirm/consume/icon', sprite='res3'),
    ])
    if choices is None:
        choices = [(f'T4 {family} Part', f'170{index}4') for index, family in enumerate(
            ('General', 'Main Gun', 'Torpedo', 'Anti-Air Gun', 'Aircraft'))]
    for index, (title, sprite) in enumerate(choices):
        left = 100 + index * 175
        path = LIST + ('tpl' if not index else 'tpl(Clone)')
        buttons.append(make_button(path.split('/')[-1], path, x=left+60, y=300, raycast_top=None,
                                   bounds=dict(left=left, right=left+120, top=220, bottom=380)))
        texts.extend((
            make_text(title, path + '/name_bg/Text',
                      bounds=dict(left=left-15, right=left+135, top=340, bottom=370)),
            make_text('1', path + '/item/bg/icon_bg/count',
                      bounds=dict(left=left+80, right=left+100, top=305, bottom=320)),
        ))
        images.append(make_image(path + '/item/bg/icon_bg/icon', sprite=sprite,
                                 bounds=dict(left=left+5, right=left+115, top=225, bottom=335)))
    b.ui = make_ui(list(reversed(texts)), images=images)
    b.ui['package'] = EN
    b.buttons['button_count'] = len(buttons)
    return b, oracle


@pytest.mark.parametrize('family,title,sprite,tier,variants', [
    ('Book', 'Skill Book', '5400', tier, {
        'yellow': ('Support', '1602'), 'red': ('Offensive', '1600'), 'blue': ('Defensive', '1601'),
    }) for tier in (2, 3)
] + [
    ('Retrofit', 'Retrofit Blueprint', '5403', tier, {
        'bb': ('Battleship', '1802'), 'cl': ('Cruiser', '1801'),
        'cv': ('Carrier', '1803'), 'dd': ('Destroyer', '1800'),
    }) for tier in (2, 3)
] + [
    ('Box', 'Tech Pack', '3000', tier, {
        'sakura': ('Sakura', '3000'), 'royal': ('Royal', '3000'),
        'ironblood': ('Iron Blood', '3000'), 'eagle': ('Eagle', '3000'),
    }) for tier in (3, 4)
])
def test_variant_follows_native_choice_with_reordered_cards(tmp_path, family, title, sprite, tier, variants):
    b, oracle = chooser([(f'T{tier} {label} {title}', prefix + str(tier))
                         for label, prefix in variants.values()])
    next(t for t in b.ui['texts'] if t['path'].endswith('/content/3/name_mask/name'))['text'] = f'T{tier} {title}'
    next(i for i in b.ui['images'] if i['sprite'] == '54014')['sprite'] = sprite + str(tier)
    item = oracle.general_shop_items()[3]
    assert item.canonical_name == f'{family}T{tier}'
    field = f'GuildShop_{family.upper()}_T{tier}'
    token = _current_task.set('shop_once')
    try:
        for column, key in enumerate(variants):
            with port.guild_shop_scope(NS(**{field: key}), tmp_path, {}):
                purchase = port.native_guild_choice(oracle, item)
                modal = oracle.guild_shop_choice(item, purchase.choice, 1200)
                assert modal.target.point.x == 160 + column * 175
        # A specific Tech Pack shares its icon with the generic selector.
        # A specific product, wrong sprite or unrelated setting cannot select a variant.
        with port.guild_shop_scope(NS(**{field: key}), tmp_path, {}):
            for wrong in (replace(item, icon_sprite='other'),
                          replace(item, display_name=f'T{tier} Eagle {title}')):
                with pytest.raises(AlasSemanticActionDeferred):
                    port.native_guild_choice(oracle, wrong)
        with port.guild_shop_scope(NS(GuildShop_PLATE_T4='gun'), tmp_path, {}):
            with pytest.raises(AlasSemanticActionDeferred):
                port.native_guild_choice(oracle, item)
        labels = [t for t in b.ui['texts'] if t['path'].endswith('/name_bg/Text')]
        labels[0]['text'] = labels[1]['text']
        with pytest.raises(SemanticGateClosed):
            oracle.guild_shop_choice(item, key, 1200)
        assert not b.taps
    finally:
        _current_task.reset(token)


def selected_choice():
    b, oracle = chooser()
    child = LIST + 'tpl(Clone)'
    texts = b.ui['texts'] + [
        make_text('0', child + '/cnt/Text', bounds=dict(left=312, top=225, right=358, bottom=253))]
    images = b.ui['images'] + [
        make_image(child + '/selected', 'selected',
                   bounds=dict(left=265, top=215, right=405, bottom=386)),
        make_image(child + '/cnt/add', 'add', bounds=dict(left=360, top=211, right=410, bottom=260)),
        make_image(child + '/cnt/minus', 'minus', bounds=dict(left=260, top=211, right=310, bottom=260)),
    ]
    for control in images[-3:]:
        control['raycast_target'] = True
    b.ui = make_ui(texts, images=images)
    b.ui['package'] = EN
    return b, oracle


def refreshing():
    b, oracle = guild()
    for collection in (b.ui['images'], b.ui['texts'], b.buttons['buttons']):
        for value in collection:
            value['path'] = value['path'].replace(ROOT, UNDERLAY)
    popup = ROOT + 'Msgbox(Clone)/window/'
    control = UNDERLAY + 'ShopSupplyShopUI(Clone)/timeBtn'
    b.buttons['buttons'].append(make_button('timeBtn', control, raycast_top=None))
    texts = b.ui['texts'] + [
        make_text('123', UNDERLAY + 'buttonList/top/resources/gold/Text'),
        make_text('234', UNDERLAY + 'buttonList/top/resources/gem/Text'),
        make_text('Resets in 42:27:15', control + '/Text'),
        make_text('Info', popup + 'top/bg/infomation/title'),
        make_text(REFRESH_TEXT, popup + 'msg_panel/content'),
    ]
    for i, label in enumerate(('Confirm', 'Cancel'), 1):
        key = f'custom_button_{i}(Clone)'
        path = popup + 'button_container/' + key
        b.buttons['buttons'].append(make_button(key, path, 1030 - i * 250, 510))
        texts.append(make_text(label, path + '/pic'))
    b.buttons['button_count'] = len(b.buttons['buttons'])
    b.ui = make_ui(texts, images=b.ui['images'] + [
        make_image(UNDERLAY + 'ShopSupplyShopUI(Clone)/bg/resList/res(Clone)/icon', sprite='guildIcon'),
        make_image(control, sprite='item_refresh'),
    ])
    b.ui['package'] = EN
    return b, oracle


@pytest.mark.parametrize('case', [
    'ok', 'stale', 'tab', 'label', 'extra', 'currency', 'price', 'gem', 'stock',
    'funds', 'foreign', 'blocked', 'covered', 'truncated', 'stale_offer',
])
def test_refresh_price_and_guild_owner_are_reproved_before_one_payment(case):
    b, oracle = refreshing()
    quote = oracle.en_guild_refresh_quote()
    if case != 'stale':
        for part in (b.buttons, b.ui, b.snapshot):
            part['generation'] += 1
    if case == 'ok':
        assert oracle.confirm_en_guild_refresh(quote).semantic_id == 'shop/refresh/confirm'
        assert len(b.taps) == 1
        return
    texts, buttons = b.ui['texts'], b.buttons['buttons']
    if case == 'tab':
        texts[2]['text'] = 'Merit'
    if case == 'label':
        texts[-2]['text'] = 'Buy'
    if case in ('extra', 'blocked'):
        path = ('Msgbox(Clone)/window/button_container/custom_button_3(Clone)'
                if case == 'extra' else 'Other(Clone)/action')
        buttons.append(make_button('other', ROOT + path))
        b.buttons['button_count'] += 1
    if case == 'currency':
        texts[-3]['text'] = REFRESH_TEXT.replace('Guild Tokens', 'Gems')
    if case == 'price':
        texts[-3]['text'] = REFRESH_TEXT.replace('50', '150')
    if case == 'gem':
        texts[-3]['text'] = REFRESH_TEXT.replace('guildicon', 'gem')
    if case == 'funds':
        texts[3]['text'] = '49'
    if case == 'foreign':
        b.ui['images'][-2]['sprite'] = 'gold'
    if case == 'covered':
        buttons[-2]['raycast_top'] = False
    if case == 'truncated':
        texts[-3]['flags'] |= 0x10
    if case == 'stock':
        texts[19]['text'] = 'Limit:2/5'
    if case == 'stale_offer':
        texts[-4]['text'] = 'Refresh unavailable'
    with pytest.raises(SemanticGateClosed):
        oracle.confirm_en_guild_refresh(quote)
    assert not b.taps


def quoting():
    b, oracle = selected_choice()
    item = oracle.general_shop_items()[3]
    modal = oracle.guild_shop_choice(item, 'gun', 1200)
    added = NS(semantic_id='shop/guild/add', path=modal.add.path, bounds=modal.add.bounds, generation=8)
    def text_at(suffix):
        return next(x for x in b.ui['texts'] if x['path'].endswith(suffix))
    text_at('cnt/Text')['text'] = '1'
    text_at('confirm/consume/Text')['text'] = '60'
    text_at('got/top/exchange/Text')['text'] = '<color=#92FC63FF>4</color>/5'
    for key in ('gold', 'gem'):
        b.ui['texts'].append(make_text('123', UNDERLAY + 'buttonList/top/resources/' + key + '/Text'))
        b.ui['text_count'] += 1
    confirm = next(x for x in b.ui['images'] if x['path'] == PANEL + 'confirm')
    confirm['raycast_target'] = True
    confirm['adb_bounds'] = next(x for x in b.buttons['buttons'] if x['path'] == PANEL + 'confirm')['adb_bounds']
    return b, oracle, item, added, text_at


@pytest.mark.parametrize('case', ['ok', 'stock', 'quantity', 'balance', 'gems', 'stale', 'label',
                                  'offer', 'top', 'currency', 'stock_not_reserved', 'control', 'other'])
def test_guild_quote_checks_reservation_and_original_offer_on_final_frame(case):
    b, oracle, item, added, text_at = quoting()
    quote = oracle.guild_shop_quote(item, 'gun', 1200, added)
    if case != 'stale':
        for part in (b.buttons, b.ui, b.snapshot):
            part['generation'] += 1
    if case == 'ok':
        result = oracle.confirm_guild_shop_unit(item, 'gun', 1200, added, quote)
        assert result.semantic_id == 'shop/guild/confirm' and len(b.taps) == 1
        return
    if case == 'stock':
        text_at('/content/3/count_contain/label')['text'] = 'Limit:4/5'
    if case == 'stock_not_reserved':
        text_at('got/top/exchange/Text')['text'] = '<color=#92FC63FF>5</color>/5'
    if case == 'quantity':
        text_at('cnt/Text')['text'] = '2'
    if case == 'balance':
        text_at('/resList/res(Clone)/Text')['text'] = '1000'
    if case == 'gems':
        text_at('/resources/gem/Text')['text'] = '122'
    if case == 'label':
        text_at('confirm/Text')['text'] = 'Buy'
    if case == 'offer':
        text_at('confirm/consume/Text')['text'] = '59'
    if case == 'currency':
        next(x for x in b.ui['images'] if x['path'].endswith('/confirm/consume/icon'))['sprite'] = 'gem'
    if case == 'other':
        b.buttons['buttons'].append(make_button('x', ROOT + 'OtherPage(Clone)/x'))
        b.buttons['button_count'] += 1
    if case == 'top':
        next(x for x in b.buttons['buttons'] if x['path'] == PANEL + 'confirm')['raycast_top'] = False
    if case == 'control':
        next(x for x in b.ui['images'] if x['path'] == PANEL + 'confirm')['raycast_target'] = False
    with pytest.raises(SemanticGateClosed):
        oracle.confirm_guild_shop_unit(item, 'gun', 1200, added, quote)
    assert not b.taps


@pytest.mark.parametrize('stock,valid', [
    ('<color=#92FC63FF>3</color>/4', True),
    ('<color=#92FC63FF>3</color>/5', False),
    ('<color=#92FC63FF>4</color>/4', False),
])
def test_partial_guild_inventory_is_the_chooser_capacity(stock, valid):
    b, oracle, _, added, text_at = quoting()
    text_at('/content/3/count_contain/label')['text'] = 'Limit:4/5'
    text_at('got/top/exchange/Text')['text'] = stock
    item = oracle.general_shop_items()[3]
    if valid:
        assert oracle.guild_shop_quote(item, 'gun', 1200, added)[0].count == 1
    else:
        with pytest.raises(SemanticGateClosed):
            oracle.guild_shop_quote(item, 'gun', 1200, added)
    assert not b.taps


@pytest.mark.parametrize('case', ['verified', 'stock_only', 'balance_only', 'gems', 'stale', 'changed'])
def test_guild_receipt_needs_both_stock_and_balance_and_no_other_deduction(case):
    b, oracle = guild()
    item = oracle.general_shop_items()[3]
    if case != 'balance_only':
        b.ui['texts'][19]['text'] = 'Limit:4/5'
    if case != 'stock_only':
        b.ui['texts'][3]['text'] = '1140'
    if case == 'changed':
        b.ui['texts'][16]['text'] = 'T3 Gear Part'
    for key in ('gold', 'gem'):
        value = '120' if case == 'gems' and key == 'gem' else '123'
        b.ui['texts'].append(make_text(value, ROOT + 'buttonList/top/resources/' + key + '/Text'))
        b.ui['text_count'] += 1
    assert oracle.guild_shop_settled(item, 1200, (123, 123), 10 if case == 'stale' else 9) == (case == 'verified')
    assert not b.taps


@pytest.mark.parametrize('case', ['ok', 'name', 'sprite', 'count', 'time', 'hidden'])
def test_guild_reward_must_be_the_confirmed_part(case):
    _, store = guild()
    item = store.general_shop_items()[3]
    root = ROOT + 'AwardInfoUI(Clone)/items/'
    cell = root + 'items_scroll/content/item_tpl(Clone)/bg/'
    b = FakeBackend([make_button('close', root + 'close', raycast_top=case != 'hidden'),
                     make_button('bg', cell[:-1], raycast_top=None)])
    b.ui = make_ui([
        make_text('T4 General Part' if case == 'name' else 'T4 Main Gun Part', cell + 'name_mask/name'),
        make_text('2' if case == 'count' else '1', cell + 'icon_bg/count'),
    ], images=[make_image(cell + 'icon_bg/icon', '17004' if case == 'sprite' else '17014')])
    reader = make_oracle(b)
    reader.fingerprint = replace(reader.fingerprint, package=EN)
    for part in (b.ui, b.buttons, b.snapshot):
        part['package'] = EN
    if case == 'ok':
        assert reader.guild_shop_reward(item, 'gun', 9) == 'T4 Main Gun Part'
    else:
        with pytest.raises(SemanticGateClosed):
            reader.guild_shop_reward(item, 'gun', 10 if case == 'time' else 9)
    assert not b.taps


@pytest.mark.parametrize('case', ['ok', 'price', 'counter', 'wrong_target', 'two_markers',
                                  'blocked', 'decrease', 'foreign', 'stale'])
def test_quantity_control_only_on_the_selected_card(case):
    b, oracle = selected_choice()
    item = oracle.general_shop_items()[3]
    selected = oracle.guild_shop_choice(item, 'gun', 1200)
    receipt = NS(semantic_id='shop/guild/choose', path=selected.target.path,
                 bounds=selected.target.bounds, generation=9)
    if case == 'ok':
        added = oracle.add_guild_shop_unit(item, 'gun', 1200, receipt)
        assert added.semantic_id == 'shop/guild/add' and len(b.taps) == 1
        return
    if case == 'price':
        next(t for t in b.ui['texts'] if t['path'].endswith('consume/Text') and
             t['path'].startswith(PANEL))['text'] = '60'
    if case == 'counter':
        b.ui['texts'][-1]['text'] = '1'
    if case == 'wrong_target':
        b.ui['images'][-3]['adb_bounds'] = dict(left=430, top=230, right=580, bottom=380)
    if case == 'two_markers':
        b.ui['images'].append(b.ui['images'][-3])
        b.ui['image_count'] += 1
    if case == 'blocked':
        b.ui['images'][-2]['raycast_top'] = False
    if case == 'decrease':
        b.ui['images'][-2]['sprite'] = 'minus'
    if case == 'foreign':
        receipt.semantic_id = 'shop/item/3/PlateT4'
    if case == 'stale':
        receipt.generation = 10
    with pytest.raises(SemanticGateClosed):
        oracle.add_guild_shop_unit(item, 'gun', 1200, receipt)
    assert not b.taps


@pytest.mark.parametrize('case', [
    'ok', 'old', 'wrong_choice', 'icon', 'wrong_stock', 'preselected', 'price', 'currency',
    'truncated', 'unknown_dialog', 'disabled', 'overlap', 'split', 'foreign_title', 'balance',
])
def test_english_guild_choice_joins_label_and_icon_to_unique_live_button(case):
    b, oracle = chooser()
    item = oracle.general_shop_items()[3]
    opened = NS(semantic_id='shop/item/3/PlateT4', generation=8)
    initial = replace(oracle.guild_shop_choice(item, 'gun', 1200), generation=9)
    def text_at(suffix):
        return next(x for x in b.ui['texts'] if x['path'].endswith(suffix))
    if case == 'ok':
        assert oracle._blocking_rules(oracle.read_state(), 'shop/home')
        receipt = oracle.choose_guild_shop_item(item, 'gun', 1200, opened, initial)
        assert receipt.semantic_id == 'shop/guild/choose' and len(b.taps) == 1
        assert receipt.point.x == 335
        return
    if case == 'old':
        opened.generation = 10
    if case == 'icon':
        next(x for x in b.ui['images'] if x['sprite'] == '17014')['sprite'] = '17024'
    if case == 'wrong_stock':
        text_at('/exchange/Text')['text'] = '<color=#92FC63FF>1</color>/5'
    if case == 'preselected':
        text_at('confirm/consume/Text')['text'] = '60'
    if case == 'price':
        item = replace(item, price=10)
    if case == 'currency':
        item = replace(item, cost='Gems')
    if case == 'truncated':
        text_at('name_bg/Text')['flags'] |= 0x10
    if case == 'unknown_dialog':
        b.buttons['buttons'].append(make_button('x', ROOT + 'Msgbox(Clone)/window/close'))
        b.buttons['button_count'] += 1
    if case == 'disabled':
        b.buttons['buttons'][-4]['interactable'] = False
    if case == 'overlap':
        b.buttons['buttons'][-3]['adb_bounds'] = b.buttons['buttons'][-4]['adb_bounds']
    if case == 'split':
        b.ui['generation'] += 1
    if case == 'foreign_title':
        text_at('got/top/title')['text'] = 'Exchange now?'
    with pytest.raises(SemanticGateClosed):
        oracle.choose_guild_shop_item(item, 'bad' if case == 'wrong_choice' else 'gun',
                                      1100 if case == 'balance' else 1200, opened, initial)
    assert not b.taps


@pytest.mark.parametrize('label,remaining', [
    ('Limit:5/5', 5), ('Limit: 0/5', 0), ('3/5', 3), ('Limit:6/5', None),
    ('Limit:1/0', None), ('Limit:5/5 more', None), ('可兑换次数1/5', None),
    ('Limit:2 2/25', None), ('Left:1/5', None),
])
def test_en_guild_stock(label, remaining):
    b, oracle = guild()
    b.ui['texts'][-1]['text'] = label
    if remaining is None:
        with pytest.raises(SemanticGateClosed, match='stock'):
            oracle._general_shop_items_once()
    else:
        item = oracle._general_shop_items_once()[-1]
        assert (item.remaining, item.total) == (remaining, 5)
    assert not b.taps


@pytest.mark.parametrize('label,canonical', [
    ('Core (Ltd.)', '核心限定'), ('Core (Mo.)', '核心月度'), ('Proto', '原型'), ('Medal', '勋章'),
])
def test_monthly_shop_tabs_and_limit(label, canonical):
    backend, oracle = guild()
    backend.ui['texts'][1]['text'] = 'Monthly'
    backend.ui['texts'][2]['text'] = label
    backend.ui['texts'][19]['text'] = 'Limit4/5'
    backend.ui['images'][6]['sprite'] = 'shuju'
    assert oracle.shop_selected_nav_label() == '月度商店'
    assert oracle.shop_selected_tab_label() == canonical
    assert oracle.general_shop_items()[3].remaining == 4
    backend.ui['images'][6]['sprite'] = 'res_guildicon'
    with pytest.raises(SemanticGateClosed, match='stock'):
        oracle._general_shop_items_once()


@pytest.mark.parametrize('case', [
    'ready', 'price', 'index', 'coin', 'old_stock', 'foreign', 'covered', 'split', 'truncated', 'sold',
])
def test_en_guild_offer_must_survive_fresh_input_frame(case):
    b, oracle = guild()
    item = oracle.general_shop_items()[3]
    assert (item.canonical_name, item.cost, item.price, item.remaining) == ('PlateT4', 'GuildCoins', 60, 5)
    if case == 'ready':
        receipt = oracle.click_shop_item(3, selected=item)
        assert receipt.semantic_id == 'shop/item/3/PlateT4'
        assert len(b.taps) == 1
        return
    if case == 'price':
        item = replace(item, price=30)
    elif case == 'index':
        item = replace(item, index=2)
    elif case == 'coin':
        item = replace(item, cost='Gems')
    elif case == 'old_stock':
        item = replace(item, remaining=4)
    elif case == 'foreign':
        b.buttons['buttons'].append(make_button('button', ROOT + 'Msgbox(Clone)/window/button'))
        b.buttons['button_count'] += 1
    elif case == 'covered':
        b.buttons['buttons'][5]['raycast_top'] = False
    elif case == 'split':
        b.ui['generation'] += 1
    elif case == 'truncated':
        b.ui['texts'][19]['flags'] |= 0x10
    elif case == 'sold':
        b.ui['texts'][19]['text'] = 'Limit:0/5'
    with pytest.raises(SemanticGateClosed):
        oracle.click_shop_item(3, selected=item)
    assert not b.taps


def test_refresh_rereads_mounting_shelf_after_exact_debit_without_resubmitting(tmp_path, monkeypatch):
    from types import SimpleNamespace as State
    from unittest.mock import Mock
    from alas_headless.adapter.semantic import guild_shop as handler
    from alas_headless import SemanticGateClosed
    pending = tmp_path / "refresh.pending"
    task = {}
    monkeypatch.setattr(handler, "_guild_task", lambda: (State(GuildShop_Refresh=True), pending, task))
    monkeypatch.setattr(handler.time, "sleep", lambda _: None)
    before, after = tuple(range(10)), tuple(range(1, 11))
    reader = Mock()
    reader.general_shop_items.side_effect = [
        before, SemanticGateClosed("general-shop item image is absent or ambiguous"), after]
    reader.shop_currency_balance.side_effect = [61592, 61542, 61542]
    reader._other_balances.return_value = (100, 200)
    reader._blocking_rules.return_value = ()
    reader._munitions_page_visible_from_states.return_value = True
    reader.guild_shop_offers_match.side_effect = lambda a, b: a == b
    reader.guild_refresh_quote.return_value = State(generation=1738, resources=(100, 200),
                                                     balance=61592, offers=before)
    reader.read_state.return_value = State(generation=1737, buttons=[
        State(active_in_hierarchy=True, path="UI/Msgbox(Clone)/question")])
    reader._coherent_image_input_states.side_effect = [
        (State(generation=t), State(generation=t, skipped_count=0, snapshot={"text_truncated": False}))
        for t in (1726, 1756, 1759)]
    def submit(*args):
        pending.write_text("pending")
        return State(generation=1741)
    sender = Mock(side_effect=submit)
    monkeypatch.setattr(handler, "_submit", sender)
    adapter = Mock()
    adapter._fresh_input_oracle.return_value = reader
    adapter._record_direct_action.return_value = State(generation=1727)
    assert handler.refresh_guild_shop(adapter).generation == 1741
    sender.assert_called_once()
    assert task["guild_shop_refreshes"][0]["after_generation"] == 1759
    assert not pending.exists()
