"""Weekly supplies are identified by the entire localized name and the card's own price."""
from dataclasses import replace

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_oracle, make_text, make_toggle, make_ui,
)


SHOP = 'OverlayCamera/Overlay/UIMain/buttonList/'
GIFT = 'UICamera/Canvas/UIMain/NewShopUI(Clone)/viewContainer/ChargeGiftShopUI(Clone)/'
CARD = GIFT + 'lScrollRect/content/'
CN, EN = '每周免费礼包', 'Weekly Free Supplies Pack '


def weekly(names, *, en=False):
    buttons = [make_button('homeBtn', SHOP + 'top/homeBtn'), make_button('closeBtn', SHOP + 'top/closeBtn')]
    texts = [make_text('Shop' if en else '商店', SHOP + 'top/title/Text'),
             make_text('All' if en else '全部', GIFT + 'toggleGroup/Toggle/selected/Label')]
    for i, (name, price) in enumerate(names):
        root = CARD + str(i)
        button = make_button(str(i), root, x=300 + 240 * i, y=380, raycast_top=None)
        buttons.append(button)
        for value, suffix in ((name, 'item_name_mask/item_name'), (price, 'Price/Text')):
            texts.append(make_text(value, root + '/real_tpl/' + suffix, bounds=button['adb_bounds']))
    backend = FakeBackend(buttons)
    backend.ui = make_ui(texts, toggles=[
        make_toggle(SHOP + 'shop1List/giftPackShop/shop1Tg', checked=True, raycast_top=None)])
    oracle = make_oracle(backend)
    if en:
        pkg = 'com.YoStarEN.AzurLane'
        backend.foreground = pkg + '/com.manjuu.azurlane.MainActivity'
        oracle.fingerprint = replace(oracle.fingerprint, package=pkg, component=backend.foreground)
        for p in backend.ui, backend.snapshot, backend.buttons:
            p['package'] = pkg
    return backend, oracle


@pytest.mark.parametrize('en, name, price', [
    (False, CN, '0'), (False, CN, '免费'), (True, EN, 'Free'), (True, EN.strip(), '0'),
])
def test_weekly_card_only_opens_once_between_daily_and_paid_cards(en, name, price):
    backend, oracle = weekly([('Daily Free Pack (Day 1)', '0'), (name, price), ('Premium', '980')], en=en)
    adapter = AlasSemanticAdapter(oracle, package_gate=lambda: None)
    adapter.begin_supply_pack()
    assert adapter.appear('FREE_SUPPLY_PACK')
    assert adapter.click('FREE_SUPPLY_PACK').path == CARD + '1'
    with pytest.raises(AlasSemanticActionDeferred, match='未重复提交'):
        adapter.click('FREE_SUPPLY_PACK')
    with pytest.raises(SemanticGateClosed, match='confirmation'):
        adapter.click('BUY_CONFIRM')
    assert backend.taps == [(540, 380)]


@pytest.mark.parametrize('en, name, price', [
    (True, 'Daily Free Pack (Day 1)', 'Free'), (True, 'Weekly Free Supply Pack', '0'),
    (True, 'Weekly Free Supplies Pack (Bonus)', '0'), (True, CN, '0'), (True, EN, '免费'),
    (True, EN, '100'), (True, EN, '0.00'), (False, '免费礼包', '免费'),
    (False, '每周补给', '0'), (False, '每周免费礼包（付费）', '0'), (False, CN, '10'),
    (False, CN, 'Free'), (False, '周常礼包', '0'), (False, EN, '免费'),
])
def test_weekly_card_rejects_other_offers_and_unsupported_quotes(en, name, price):
    backend, oracle = weekly([(name, price)], en=en)
    assert not oracle.free_weekly_supply_pack_available()
    with pytest.raises(SemanticGateClosed):
        oracle.click_free_weekly_supply_pack()
    assert not backend.taps


@pytest.mark.parametrize('case', ['changed', 'duplicate', 'duplicated-price', 'split', 'truncated',
                                  'missing-price', 'wrong-parent', 'covered', 'overlap', 'inactive'])
def test_weekly_card_rechecks_the_entire_offer_at_input(case):
    backend, oracle = weekly([(EN, '0'), ('Limited Build Supplies', '880')], en=True)
    assert oracle.free_weekly_supply_pack_available()
    texts = backend.ui['texts']
    card = backend.buttons['buttons'][2]
    if case == 'changed':
        texts[3]['text'] = '980'
    elif case == 'duplicate':
        texts[4]['text'] = EN
    elif case == 'duplicated-price':
        texts.append(dict(texts[3], text='880'))
    elif case == 'split':
        backend.ui['generation'] += 1
    elif case == 'truncated':
        backend.ui['text_truncated'] = True
    elif case == 'missing-price':
        texts.pop(3)
    elif case == 'wrong-parent':
        card['path'] = 'other/' + card['path']
    elif case == 'covered':
        card['raycast_top'] = False
    elif case == 'overlap':
        backend.buttons['buttons'][3]['adb_bounds'] = card['adb_bounds']
    elif case == 'inactive':
        card['interactable'] = False
    backend.ui['text_count'] = len(texts)
    with pytest.raises(SemanticGateClosed):
        oracle.click_free_weekly_supply_pack()
    assert not backend.taps
