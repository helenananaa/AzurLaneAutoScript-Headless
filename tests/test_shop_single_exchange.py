"""Single-bundle dialogs rely on the selected card for cost, not just the popup."""
from dataclasses import replace
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.oracle.errors import SemanticInputBlocked
from alas_headless.oracle.contracts import GeneralShopItemState, Bounds
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_text, make_image, make_ui, make_oracle,
)


def test_same_book_for_coins_and_gems_is_deferred_before_opening_any_dialog():
    item = GeneralShopItemState(9, 6, '舰艇攻击教材T3', 'BookRedT3', 1, 'Coins', 2400, '16003',
                                Bounds(1, 1, 20, 20))
    oracle = make_oracle(FakeBackend([]))
    oracle.general_shop_items = lambda: (item, replace(item, index=3, cost='Gems', price=80))
    oracle.click_shop_item = Mock()
    adapter = AlasSemanticAdapter(oracle, package_gate=lambda: None, shop_purchase_budget=1)
    with pytest.raises(SemanticInputBlocked, match='未购买'):
        adapter.purchase_shop_item_once(6, 'BookRedT3', 'Coins', 2400)
    oracle.click_shop_item.assert_not_called()


@pytest.mark.parametrize('case', ['valid', 'gem', 'price', 'duplicate', 'moved', 'count', 'sprite',
                                  'other', 'wrong_label', 'covered', 'mixed', 'not_shop', 'stale'])
def test_single_exchange_revalidates_payment_on_confirm(case):
    root = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/'
    left = root + 'single_item_panel/'
    icon = left + 'left/IconTpl/icon_bg/'
    confirm = root + 'button_container/custom_button_1(Clone)'
    cancel = root + 'button_container/custom_button_2(Clone)'
    name = '舰艇攻击教材T3'
    backend = FakeBackend([
        make_button('custom_button_1(Clone)', confirm, 790, 515),
        make_button('custom_button_2(Clone)', cancel, 490, 515),
    ])
    backend.ui = make_ui([
        make_text('兑 换', confirm + '/pic'),
        make_text('取 消', cancel + '/pic'),
        make_text(name, left + 'display_panel/name_container/name/Text'),
        make_text('1', icon + 'count'),
    ], images=[make_image(icon + 'icon', '16003')])
    oracle = make_oracle(backend)
    oracle._munitions_page_visible_from_states = lambda *_: case != 'not_shop'
    item = GeneralShopItemState(9, 8, name, 'BookRedT3', 1, 'Coins', 2160, '16003', Bounds(1, 1, 20, 20))
    cards = [item]
    oracle._general_shop_cards = lambda *_: cards
    if case == 'valid':
        assert oracle.shop_purchase_dialog_quantity(name, selected=item) == 1
        receipt = oracle.click_shop_purchase_confirm(name, 1, selected=item)
        assert receipt.path == confirm and backend.taps == [(790, 515)]
        return
    if case == 'gem':
        cards[0] = replace(item, cost='Gems')
    elif case == 'price':
        cards[0] = replace(item, price=2200)
    elif case == 'duplicate':
        cards.append(replace(item, index=2))
    elif case == 'moved':
        cards[0] = replace(item, index=0)
    elif case == 'count':
        backend.ui['texts'][3]['text'] = '2'
    elif case == 'sprite':
        backend.ui['images'][0]['sprite'] = '16023'
    elif case == 'other':
        backend.foreground = 'other/.Activity'
    elif case == 'wrong_label':
        backend.ui['texts'][0]['text'] = '购买'
    elif case == 'covered':
        backend.buttons['buttons'][0]['raycast_top'] = False
    elif case == 'mixed':
        backend.ui['generation'] += 1
    elif case == 'stale':
        backend.snapshot['age_ms'] = 20001
    with pytest.raises(SemanticGateClosed):
        oracle.click_shop_purchase_confirm(name, 1, selected=item)
    assert not backend.taps
