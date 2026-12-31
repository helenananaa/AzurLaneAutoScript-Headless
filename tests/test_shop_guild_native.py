"""The installed ALAS loop, stock calculation and typed Guild purchase port."""
import ast
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.guild_clerk import installed_guild_clerk
from alas_headless.adapter.semantic import guild_shop as port
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from alas_headless.adapter.task_lifecycle import _current_task
from alas_headless.oracle.en_inventory import EN
from tests.alas_test_source import patched_alas_root
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_ui,
)
from tests.test_shop_cn_guild import advance, localized, text_at
from tests.test_shop_en_guild import ROOT, chooser, guild, quoting, selected_choice


def native_type():
    methods = []
    for source, cls, names in (
        ('shop/clerk', 'ShopClerk', {'shop_buy', 'shop_get_choice', 'shop_buy_select_execute'}),
        ('ui/ui', 'UI', {'ui_ensure_index'}),
    ):
        path = patched_alas_root() / f'module/{source}.py'
        tree = ast.parse(path.read_text(encoding='utf-8-sig'))
        body = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == cls)
        methods.extend(x for x in body.body if isinstance(x, ast.FunctionDef) and x.name in names)
    timer = Mock()
    timer.return_value.reached.return_value = True
    timer.return_value.start.return_value.reached.return_value = False
    scope = dict(SELECT_MINUS=object(), SELECT_PLUS=object(), SHOP_BUY_CONFIRM_SELECT=object(),
                 OCR_SHOP_SELECT_STOCK=object(), Ocr=type('ImageReader', (), {}), Timer=timer, logger=Mock())
    exec(compile(ast.Module(body=methods, type_ignores=[]), '<installed-guild>', 'exec'), scope)
    base = type('ShopClerk', (), {fn.name: scope[fn.name] for fn in methods})
    return type('GuildShop_250814', (base,), {})


class Plan:
    """Offline input target for the native quantity and filter tests."""

    def __init__(self, stock, balance, choice='gun'):
        self.item = NS(remaining=stock)
        self.balance = balance
        self.purchase = NS(choice=choice)
        self.initial = self.frame = NS(target=object(), count=None)
        self.events = []

    def select(self):
        self.events.append('select')
        self.frame = NS(count=0, add=object())

    def add(self):
        self.events.append('+')
        self.frame = NS(count=self.frame.count + 1, add=object())

    def confirm(self, n):
        assert n == self.frame.count
        self.events.append(n)
        self.attempt = dict(reward='主炮部件T4', quantity=n)


def with_cart(balance, cart, items, allowed=None):
    guild_type = native_type()
    shop = guild_type()
    session = NS(action_ledger=NS(remaining=lambda _: allowed))
    shop.device = NS(semantic_adapter=session)
    shop.config = NS(GuildShop_PLATE_T4='gun')
    shop.shop_get_items = Mock(side_effect=items)
    shop.shop_currency = Mock(side_effect=lambda: setattr(shop, '_currency', balance))
    shop.shop_get_item_to_buy = Mock(side_effect=lambda rows: rows[0] if rows else None)
    session.purchase_shop_item_once = Mock(side_effect=lambda *args, guild_order: guild_order(cart))
    return guild_type, shop, session


PLATE = NS(name='PlateT4', semantic_shop_index=3, cost='GuildCoins', price=60, group='plate', tier='t4')


@pytest.mark.parametrize('stock,balance,want', [(5, 1200, 5), (4, 1200, 4), (5, 175, 2), (5, 60, 1)])
def test_installed_clerk_owns_quantity_and_rereads_before_refresh(stock, balance, want):
    cart = Plan(stock, balance)
    cls, shop, session = with_cart(balance, cart, [[PLATE], []])
    original = cls.shop_buy_select_execute.__globals__['OCR_SHOP_SELECT_STOCK']
    with installed_guild_clerk(cls, session):
        assert shop.shop_buy() is True
        assert cart.events == ['select'] + ['+'] * want + [want]
        assert shop.shop_get_items.call_count == shop.shop_currency.call_count == 2
        assert shop.shop_get_item_to_buy.call_count == 2
        assert session.purchase_shop_item_once.call_count == 1
        cls.shop_buy_select_execute.__globals__['logger'].info.assert_any_call(
            f'舰队商店已核实兑换 主炮部件T4 × {want}，共消耗 {60 * want} 舰队币')
    assert 'shop_buy' not in vars(cls)
    assert cls.shop_buy_select_execute.__globals__['OCR_SHOP_SELECT_STOCK'] is original


def test_installed_clerk_reads_each_new_offer_and_balance():
    carts = [Plan(5, 420), Plan(4, 120)]
    cls, shop, session = with_cart(420, None, [[PLATE], [PLATE], []])
    balances = iter((420, 120, 0))
    shop.shop_currency.side_effect = lambda: setattr(shop, '_currency', next(balances))
    choices = iter(carts)
    session.purchase_shop_item_once.side_effect = lambda *args, guild_order: guild_order(next(choices))
    with installed_guild_clerk(cls, session):
        assert shop.shop_buy() is False  # ALAS stops before refresh when funds reach zero
    assert [cart.events[-1] for cart in carts] == [5, 2]
    assert shop.shop_get_items.call_count == 3
    assert shop.shop_get_item_to_buy.call_count == 2


@pytest.mark.parametrize('failure', ['currency', 'choice', 'balance', 'bounded', 'lost', 'stock'])
def test_installed_clerk_cannot_inherit_a_different_order_or_retry(failure):
    cart = Plan(5, 1200)
    item = NS(**vars(PLATE))
    if failure == 'currency':
        item.cost = 'Gems'
    elif failure == 'choice':
        cart.purchase.choice = 'antiair'
    elif failure == 'balance':
        cart.balance += 1
    elif failure == 'lost':
        cart.add = Mock(side_effect=SemanticGateClosed('unknown'))
    elif failure == 'stock':
        cart.item.remaining = 1
        cart.select = lambda: None  # no fresh frame = no input retry
    cls, shop, session = with_cart(1200, cart, [[item]], 1 if failure == 'bounded' else None)
    with pytest.raises((SemanticGateClosed, AlasSemanticActionDeferred)), installed_guild_clerk(cls, session):
        shop.shop_buy()
    assert shop.shop_get_items.call_count == 1 and 'shop_buy' not in vars(cls)
    assert not cart.events or cart.events == ['select']
    if failure == 'lost':
        cart.add.assert_called_once_with()


def batch(n, cn=False):
    b, o, _, added, _ = quoting()
    if cn:
        localized((b, o))
    item = o.general_shop_items()[3]
    text_at(b, '/cnt/Text')['text'] = str(n)
    text_at(b, '/confirm/consume/Text')['text'] = str(n * item.price)
    color = '92FC63FF' if n < 5 else 'FF0000FF'
    text_at(b, 'got/top/exchange/Text')['text'] = f'<color=#{color}>{5 - n}</color>/5'
    return b, o, item, added


@pytest.mark.parametrize('cn', [True, False])
@pytest.mark.parametrize('n', [1, 2, 3, 4, 5])
def test_batch_quote_matches_exact_stock_and_cost(n, cn):
    b, o, item, added = batch(n, cn)
    quote = o.guild_shop_quote(item, 'gun', 1200, added, n)
    advance(b)
    assert o.confirm_guild_shop_unit(item, 'gun', 1200, added, quote, n).semantic_id == 'shop/guild/confirm'
    assert len(b.taps) == 1


@pytest.mark.parametrize('case', ['count', 'total', 'wrong', 'stock', 'mixed', 'gems', 'bool', 'first',
                                  'stale', 'price', 'no-money', 'foreign', 'target'])
def test_no_batch_confirm_after_cart_or_resources_change(case):
    b, o, item, added = batch(3, cn=True)
    quote = o.guild_shop_quote(item, 'gun', 1200, added, 3)
    advance(b)
    n, balance = 3, 1200
    if case == 'count':
        text_at(b, '/cnt/Text')['text'] = '4'
    elif case == 'total':
        text_at(b, '/confirm/consume/Text')['text'] = '60'
    elif case == 'wrong':
        n = 2
    elif case == 'stock':
        text_at(b, 'got/top/exchange/Text')['text'] = '<color=#92FC63FF>2</color>/4'
    elif case == 'mixed':
        b.ui['generation'] += 1
    elif case == 'gems':
        text_at(b, '/gem/Text')['text'] = '120'
    elif case == 'bool':
        n = True
    elif case == 'first':
        quote = (replace(quote[0], count=1), quote[1])
    elif case == 'stale':
        added.generation = 12
    elif case == 'price':
        item = replace(item, price=120)
    elif case == 'no-money':
        balance = 160
        text_at(b, '/resList/res(Clone)/Text')['text'] = str(balance)
    elif case == 'foreign':
        b.foreground = 'another/.Activity'
    elif case == 'target':
        b.buttons['buttons'][-4]['instance_id'] = 23
    with pytest.raises(SemanticGateClosed):
        o.confirm_guild_shop_unit(item, 'gun', balance, added, quote, n)
    assert not b.taps


def award(cn, n):
    root = ROOT + 'AwardInfoUI(Clone)/items/'
    cell = root + 'items_scroll/content/item_tpl(Clone)/bg/'
    b = FakeBackend([make_button('close', root + 'close'),
                     make_button('bg', cell[:-1], raycast_top=None)])
    b.ui = make_ui([make_text('T4 Main Gun Part', cell + 'name_mask/name'),
                    make_text(str(n), cell + 'icon_bg/count')],
                   images=[make_image(cell + 'icon_bg/icon', '17014')])
    o = make_oracle(b)
    o.fingerprint = replace(o.fingerprint, package=EN)
    for p in (b.ui, b.buttons, b.snapshot):
        p['package'] = EN
    return localized((b, o)) if cn else (b, o)


def settled(cn, n, case=''):
    b, o = localized(guild()) if cn else guild()
    text_at(b, '/resList/res(Clone)/Text')['text'] = str(1200 - n * 60 + int(case == 'balance'))
    text_at(b, '/content/3/count_contain/label')['text'] = (
        ('可兑换次数 ' if cn else 'Limit:') + f"{5 - n + int(case == 'stock')}/5")
    for key in ('gold', 'gem'):
        value = '122' if case == key else '123'
        b.ui['texts'].append(make_text(value, ROOT + 'buttonList/top/resources/' + key + '/Text'))
        b.ui['text_count'] += 1
    return b, o


@pytest.mark.parametrize('cn', [True, False])
@pytest.mark.parametrize('case', ['', 'stock', 'balance', 'gold', 'gem', 'reward', 'stale', 'truncated'])
def test_multiple_units_require_the_full_reward_and_both_deltas(cn, case):
    _, _, item, _ = batch(5, cn)
    b, o = settled(cn, 5, case)
    if case == 'truncated':
        b.ui['image_truncated'] = True
        with pytest.raises(SemanticGateClosed, match='incomplete'):
            o.guild_shop_settled(item, 1200, (123, 123), 9, 5)
        assert not b.taps
        return
    assert o.guild_shop_settled(item, 1200, (123, 123), 10 if case == 'stale' else 9, 5) == (
        case in ('', 'reward'))
    rb, reward = award(cn, 4 if case == 'reward' else 5)
    if case == 'reward':
        with pytest.raises(SemanticGateClosed):
            reward.guild_shop_reward(item, 'gun', 9, 5)
    else:
        assert reward.guild_shop_reward(item, 'gun', 9, 5) == ('主炮部件T4' if cn else 'T4 Main Gun Part')
    assert not b.taps and not rb.taps


@pytest.mark.parametrize('case', ['ok', 'changed', 'gems', 'stale', 'full', 'zero'])
def test_increment_rechecks_the_preceding_quote(case):
    n = 5 if case == 'full' else 2
    b, o, item, added = batch(n)
    before = o.guild_shop_quote(item, 'gun', 1200, added, n)[0]
    if case != 'stale':
        advance(b)
    if case == 'changed':
        text_at(b, '/confirm/consume/Text')['text'] = '180'
    elif case == 'gems':
        text_at(b, '/resList/res(Clone)/Text')['text'] = '1201'
    elif case == 'zero':
        before = replace(before, count=0)
    if case != 'ok':
        with pytest.raises(SemanticGateClosed):
            o.increment_guild_shop_item(item, 'gun', 1200, added, before)
        assert not b.taps
        return
    receipt = o.increment_guild_shop_item(item, 'gun', 1200, added, before)
    assert receipt.semantic_id == 'shop/guild/add' and len(b.taps) == 1


@pytest.mark.parametrize('cn', [True, False])
@pytest.mark.parametrize('failure', ['', 'over', 'reward', 'transport', 'no-award', 'changed-price', 'no-update'])
def test_native_order_end_to_end(tmp_path, monkeypatch, cn, failure):
    """Run both real clerk methods and all oracle inputs with isolated observers."""
    monkeypatch.setattr(port, 'time', NS(sleep=lambda _: None, monotonic=iter(range(1000)).__next__))
    stages = []
    def frame(parts):
        b, o = parts[:2]
        for p in (b.ui, b.buttons, b.snapshot):
            p['generation'] = len(stages) + 10
        stages.append((b, o))
        return o

    def chooser_frame():
        return frame(localized(chooser()) if cn else chooser())

    chooser_frame()
    initial = chooser_frame()
    item = initial.general_shop_items()[3]
    chooser_frame()
    frame(localized(selected_choice()) if cn else selected_choice())
    frame(localized(selected_choice()) if cn else selected_choice())
    for n in range(1, 6):
        first = batch(n, cn)
        if n == 2 and failure == 'changed-price':
            text_at(first[0], 'confirm/consume/Text')['text'] = '121'
        if n == 2 and failure == 'over':
            first = batch(3, cn)
        if n == 2 and failure == 'no-update':
            for _ in range(4):
                frame(batch(1, cn))
        frame(first)
        frame(batch(n, cn))
    if failure != 'no-award':
        frame(award(cn, 4 if failure == 'reward' else 5))
    for _ in range(22):
        frame(settled(cn, 5))
    queue = iter(stages)
    pending = tmp_path / 'guild-shop.pending.json'
    def dispatch(capability, action):
        assert capability == 'shop.purchase' and pending.exists()
        receipt = action()
        adapter.oracle.input_dispatch_count += 1
        if failure == 'transport':
            raise ConnectionError('after dispatch')
        return receipt
    inputs = []
    def collect(command, receipt):
        assert command == 'shop_once'
        inputs.append(receipt.semantic_id)
        return receipt
    adapter = NS(_fresh_input_oracle=lambda: next(queue)[1], oracle=NS(input_dispatch_count=0),
                 _dispatch_mutation=dispatch, _record_direct_action=collect)
    task = {}
    purchase = port.GuildPurchase('gun', pending, task)
    opened = NS(generation=9, semantic_id='shop/item/3/PlateT4')
    cls, shop, session = with_cart(1200, None, [[PLATE], []])
    def execute(*args, guild_order):
        return port.select_guild_choice(adapter, purchase, item, 1200, opened, guild_order)
    session.purchase_shop_item_once.side_effect = execute
    with installed_guild_clerk(cls, session):
        if failure:
            with pytest.raises((SemanticGateClosed, AlasSemanticActionDeferred, ConnectionError)):
                shop.shop_buy()
        else:
            assert shop.shop_buy()
    attempt, = task['guild_shop_selections']
    assert attempt['verified'] == (not failure)
    assert pending.exists() == (failure in ('transport', 'reward', 'no-award'))
    assert adapter.oracle.input_dispatch_count == (failure not in ('over', 'changed-price', 'no-update'))
    taps = sum(len(b.taps) for b, _ in stages)
    if failure:
        assert taps == (7 if pending.exists() else 3)
        if pending.exists():
            token = _current_task.set('shop_once')
            try:
                with port.guild_shop_scope(NS(GuildShop_PLATE_T4='gun'), tmp_path, {}):
                    with pytest.raises(AlasSemanticActionDeferred, match='扣费'):
                        port.native_guild_choice(initial, item)
            finally:
                _current_task.reset(token)
        return
    assert taps == len(inputs) == 8
    assert inputs == (['shop/guild/choose'] + ['shop/guild/add'] * 5
                      + ['shop/guild/confirm', 'reward/award-info/close'])
    assert [row['cost'] for row in attempt['increments']] == [60, 120, 180, 240, 300]
    assert (attempt['quantity'], attempt['balance_after'], attempt['stock_after']) == (5, 900, 0)
    assert attempt['reward'] == ('主炮部件T4' if cn else 'T4 Main Gun Part')


def fixed_dialog(cn=True):
    b, o = localized(guild()) if cn else guild()
    name = '满汉全席' if cn else 'Full Course'
    text_at(b, '/content/3/name_mask/name')['text'] = name
    text_at(b, '/content/3/consume/contain/Text')['text'] = '40'
    icon = next(i for i in b.ui['images'] if i['path'].endswith('/content/3/itemBg/item/icon_bg/icon'))
    icon['sprite'] = 'manhanquanxi'
    text_at(b, '/content/3/count_contain/label')['text'] = '可兑换次数 1/1' if cn else 'Limit:1/1'
    resource = ROOT + 'ShopSupplyShopUI(Clone)/bg/resList/res(Clone)/icon'
    b.ui['images'].append(make_image(resource, 'guildIcon'))
    for key in ('gold', 'gem'):
        b.ui['texts'].append(make_text('123', ROOT + 'buttonList/top/resources/' + key + '/Text'))
    root = ROOT + 'Msgbox(Clone)/window/'
    panel = root + 'single_item_panel/'
    for i, label in enumerate(('兑换', '取消') if cn else ('Exchange', 'Cancel'), 1):
        path = root + f'button_container/custom_button_{i}(Clone)'
        b.buttons['buttons'].append(make_button(f'custom_button_{i}(Clone)', path, 440 + 170 * i, 515))
        b.ui['texts'].append(make_text(label, path + '/pic'))
    b.ui['texts'].extend([make_text(name, panel + 'display_panel/name_container/name/Text'),
                           make_text('1', panel + 'left/IconTpl/icon_bg/count')])
    b.ui['images'].append(make_image(panel + 'left/IconTpl/icon_bg/icon', 'manhanquanxi'))
    b.ui['image_count'] = len(b.ui['images'])
    b.ui['text_count'] = len(b.ui['texts'])
    b.buttons['button_count'] = len(b.buttons['buttons'])
    return b, o, o.general_shop_items()[3]


@pytest.mark.parametrize('case', ['ok', 'wrong-label', 'stock', 'balance', 'changed', 'stale', 'covered',
                                  'foreign', 'duplicated', 'price', 'units', 'tab', 'currency'])
@pytest.mark.parametrize('cn', [True, False])
def test_fixed_guild_order_requires_the_same_price_and_dialog(case, cn):
    b, o, item = fixed_dialog(cn)
    quote = o.guild_fixed_quote(item, 1200)
    if not cn:
        with pytest.raises(SemanticGateClosed):
            o.click_shop_purchase_confirm(item.display_name, 1, selected=item)
        assert not b.taps
    if case != 'stale':
        advance(b)
    if case == 'wrong-label':
        b.ui['texts'][-4]['text'] = '购买'
    elif case == 'stock':
        text_at(b, '/content/3/count_contain/label')['text'] = '可兑换次数 4/5'
    elif case == 'balance':
        text_at(b, '/resList/res(Clone)/Text')['text'] = '1190'
    elif case == 'changed':
        text_at(b, '/gem/Text')['text'] = '125'
    elif case == 'covered':
        b.buttons['buttons'][-2]['raycast_top'] = False
    elif case == 'foreign':
        b.foreground = 'other/.Activity'
    elif case == 'duplicated':
        text_at(b, '/content/2/name_mask/name')['text'] = item.display_name
        b.ui['images'][5]['sprite'] = 'manhanquanxi'
    elif case == 'price':
        text_at(b, '/content/3/consume/contain/Text')['text'] = '80'
    elif case == 'units':
        b.ui['texts'][-1]['text'] = '2'
    elif case == 'tab':
        text_at(b, '/selected/Label')['text'] = '军火'
    elif case == 'currency':
        b.ui['images'][-2]['sprite'] = 'gem'
    if case == 'ok':
        assert o.confirm_guild_fixed(item, 1200, quote).semantic_id == 'shop/purchase/confirm'
        assert len(b.taps) == 1
        return
    with pytest.raises(SemanticGateClosed):
        o.confirm_guild_fixed(item, 1200, quote)
    assert not b.taps


# Each series has the same parent icon. The client may display CN name codes.
SERIES = [
    ('PR1', '蓝图・一期', [
        ('neptune', '海王星', 'Neptune', 42001), ('monarch', '君主', 'Monarch', 42002),
        ('ibuki', '峦', 'Ibuki', 42003), ('izumo', '侌', 'Izumo', 42004),
        ('roon', '艾伯塔', 'Roon', 42005), ('saintlouis', '路易九世', 'Saint Louis', 42006),
    ]),
    ('PR2', '蓝图・二期', [
        ('seattle', '西雅图', 'Seattle', 42011), ('georgia', '佐治亚', 'Georgia', 42012),
        ('kitakaze', '苝', 'Kitakaze', 42013), ('gascogne', '加斯科涅', 'Gascogne', 42016),
    ]),
    ('PR3', '蓝图・三期', [
        ('cheshire', '柴郡', 'Cheshire', 42021), ('mainz', '米兹', 'Mainz', 42023),
        ('odin', '沃登', 'Odin', 42024), ('champagne', '香槟', 'Champagne', 42025),
    ]),
]


def blueprint(cn, series, label, options):
    def title(key, name, en):
        if cn:
            return '蓝图：' + name
        return ('Blueprint – ' if key == 'cheshire' else 'Blueprint - ') + en
    b, o = chooser([(title(k, name, en), str(sprite)) for k, name, en, sprite in reversed(options)])
    if cn:
        localized((b, o))
    text_at(b, '/content/3/name_mask/name')['text'] = label if cn else 'Blueprint - Series ' + series[-1]
    text_at(b, '/content/3/consume/contain/Text')['text'] = '50'
    text_at(b, '/content/3/count_contain/label')['text'] = '可兑换次数 1/1' if cn else 'Limit:1/1'
    text_at(b, 'got/top/exchange/Text')['text'] = '<color=#92FC63FF>1</color>/1'
    next(i for i in b.ui['images'] if i['path'].endswith('/content/3/itemBg/item/icon_bg/icon'))['sprite'] = '52001'
    return b, o, o.general_shop_items()[3]


@pytest.mark.parametrize('cn', [True, False])
@pytest.mark.parametrize('series,label,options', SERIES)
def test_blueprint_by_native_setting_not_by_order(cn, series, label, options, tmp_path):
    b, o, item = blueprint(cn, series, label, options)
    assert item.canonical_name == 'PR'
    token = _current_task.set('shop_once')
    try:
        for i, (name, *_unused) in enumerate(reversed(options)):
            with port.guild_shop_scope(NS(**{'GuildShop_' + series: name}), tmp_path, {}):
                assert port.native_guild_choice(o, item).choice == name
                modal = o.guild_shop_choice(item, name, 1200)
                assert modal.target.point.x == 160 + 175 * i
        with port.guild_shop_scope(NS(GuildShop_PR4='anchorage'), tmp_path, {}):
            with pytest.raises(AlasSemanticActionDeferred):
                port.native_guild_choice(o, item)
        next(i for i in b.ui['images'] if i['path'].endswith('/item/bg/icon_bg/icon'))['sprite'] = '42099'
        with pytest.raises(SemanticGateClosed):
            o.guild_shop_choice(item, options[0][0], 1200)
    finally:
        _current_task.reset(token)
    assert not b.taps


@pytest.mark.parametrize('cn', [True, False])
@pytest.mark.parametrize('series,label,options', SERIES)
def test_native_pr_order_never_probes_pr_images(cn, series, label, options):
    b, o, card = blueprint(cn, series, label, options)
    item = NS(name='PR', semantic_shop_index=3, cost='GuildCoins', price=50, group='pr', tier=None)
    cart = Plan(1, 1200, options[0][0])
    cart.item = card
    cart.adapter = NS(oracle=o)
    cls, shop, session = with_cart(1200, cart, [[item], []])
    setattr(shop.config, 'GuildShop_' + series, options[0][0])
    shop.shop_get_choice = Mock(side_effect=AssertionError('image-based PR selection'))
    with installed_guild_clerk(cls, session):
        assert shop.shop_buy() is True
    assert cart.events == ['select', '+', 1]
    assert not b.taps


@pytest.mark.parametrize('cn', [True, False])
@pytest.mark.parametrize('name,english,icon,amount,expected', [
    ('喵箱R型', 'Rare Cat Box', '20011', 1, 'CatT1'),
    ('喵箱SR型', 'Elite Cat Box', '20012', 1, 'CatT2'),
    ('喵箱SSR型', 'Super Rare Cat Box', '20013', 1, 'CatT3'),
    ('心智单元', 'Cognitive Chips', '15008', 50, 'Chip'),
    ('皇家料理', 'Royal Gourmet', 'huangjialiaoli', 1, 'FoodT5'),
    ('满汉全席', 'Full Course', 'manhanquanxi', 1, 'FoodT6'),
])
def test_fixed_offers_require_icon_currency_and_bundle(cn, name, english, icon, amount, expected):
    from alas_headless.oracle.guild_shop import guild_fixed_offer
    b, o, item = fixed_dialog(cn)
    text_at(b, '/content/3/name_mask/name')['text'] = name if cn else english
    text_at(b, '/content/3/itemBg/item/icon_bg/count')['text'] = str(amount)
    b.ui['images'][7]['sprite'] = icon
    item = o.general_shop_items()[3]
    assert item.canonical_name == expected and guild_fixed_offer(item, o.fingerprint.package)
    for mutation in (dict(amount=amount+1), dict(icon_sprite='52001'), dict(cost='Gems'), dict(total=2),
                     dict(remaining=0), dict(price=0), dict(display_name=english if cn else name)):
        assert not guild_fixed_offer(replace(item, **mutation), o.fingerprint.package)
    assert not b.taps


@pytest.mark.parametrize('cn', [True, False])
@pytest.mark.parametrize('case', ['ok', 'changed', 'missing_reward', 'wrong_reward', 'insufficient_stock'])
def test_native_fixed_order_confirms_once_and_keeps_uncertain_debits(tmp_path, monkeypatch, cn, case):
    monkeypatch.setattr(port, 'time', NS(sleep=lambda _: None, monotonic=iter(range(100)).__next__))
    first, reader, item = fixed_dialog(cn)
    second, check, _ = fixed_dialog(cn)
    advance(second)
    if case == 'changed':
        text_at(second, '/gem/Text')['text'] = '120'
    rb, reward = award(cn, 1)
    if case != 'wrong_reward':
        text_at(rb, '/name_mask/name')['text'] = item.display_name
        rb.ui['images'][0]['sprite'] = item.icon_sprite
    for _ in range(2):
        advance(rb)
    sb, after = settled(cn, 1)
    text_at(sb, '/resList/res(Clone)/Text')['text'] = '1160'
    text_at(sb, '/content/3/name_mask/name')['text'] = item.display_name
    text_at(sb, '/content/3/consume/contain/Text')['text'] = '40'
    remaining = int(case == 'insufficient_stock')
    text_at(sb, '/content/3/count_contain/label')['text'] = (
        ('可兑换次数 ' if cn else 'Limit:') + f'{remaining}/1')
    sb.ui['images'][7]['sprite'] = item.icon_sprite
    for _ in range(3):
        advance(sb)
    observers = iter([reader, check] + ([reward] if case != 'missing_reward' else []) + [after] * 30)
    recorded = []
    def collect(cmd, receipt):
        assert cmd == 'shop_once'
        recorded.append(receipt.semantic_id)
        return receipt
    pending = tmp_path / 'guild-shop.pending.json'
    adapter = NS(oracle=NS(input_dispatch_count=0),
                 _fresh_input_oracle=lambda: next(observers), _record_direct_action=collect,
                 _dispatch_mutation=lambda _, action: action())
    purchase = port.GuildPurchase(None, pending, {})
    opened = NS(semantic_id='shop/item/3/FoodT6', generation=9)
    if case == 'ok':
        assert port.exchange_guild_item(adapter, purchase, item, 1200, opened).semantic_id == 'shop/purchase/confirm'
        assert recorded == ['shop/purchase/confirm', 'reward/award-info/close']
    else:
        with pytest.raises((SemanticGateClosed, AlasSemanticActionDeferred)):
            port.exchange_guild_item(adapter, purchase, item, 1200, opened)
    assert not first.taps and not sb.taps
    assert len(second.taps) == (case != 'changed')
    assert pending.exists() == (case not in ('changed', 'ok'))
