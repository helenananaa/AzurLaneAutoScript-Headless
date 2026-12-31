"""Run the patched ALAS selectors and checkout call sites without a device."""
import re
from functools import reduce
from types import MethodType, SimpleNamespace
from typing import List, Union
from unittest.mock import Mock, call

import pytest

from alas_headless import (
    SemanticGateClosed, validate_alas_opsi_shop_custom_filter,
    validate_alas_opsi_shop_filter, validate_alas_opsi_shop_preset,
    validate_alas_opsi_voucher_filter,
)
from alas_headless.alas_opsi_task_config_replay import (
    _assignment, _class, _compile, _compile_class, _function, _method,
)
from alas_headless.adapter.opsi_port_items import SemanticPortItem, installed_port_shop, port_items
from alas_headless.oracle.contracts import Bounds, OperationSirenShopItemState
from alas_headless.oracle.opsi_shop import OpsiShopOracle
from tests.alas_test_source import patched_alas_root


def native_filter(path):
    env = dict(re=re, reduce=reduce, logger=Mock())
    ctor = _compile_class(_class(patched_alas_root() / 'module/base/filter.py', 'Filter'), env)
    regex = _assignment(path, 'FILTER_REGEX', env)
    return dict(env, FILTER_REGEX=regex, FILTER=ctor(regex, _assignment(path, 'FILTER_ATTR', env)))


def port_shop(records, *, preset='max_benefit_meta', custom='', balance=25):
    root = patched_alas_root() / 'module/os_shop'
    selector = root / 'selector.py'
    port = root / 'port_shop.py'
    env = native_filter(selector)
    env.update(
        SemanticPortItem=SemanticPortItem, port_items=port_items, List=List, Union=Union, Item=object,
        OS_SHOP=_assignment(root / 'preset.py', 'OS_SHOP', {}),
        validate_alas_opsi_shop_filter=validate_alas_opsi_shop_filter,
        validate_alas_opsi_shop_preset=validate_alas_opsi_shop_preset,
        validate_alas_opsi_shop_custom_filter=validate_alas_opsi_shop_custom_filter,
    )
    shop = SimpleNamespace(
        operation_siren_shop_items=lambda: records,
        operation_siren_shop_currency=lambda: balance,
        shop_purchase_allowed=lambda: True,
        purchase_operation_siren_shop_item_once=Mock(),
    )
    host = SimpleNamespace(
        device=SimpleNamespace(semantic_adapter=shop), is_cl1_enabled=False,
        config=SimpleNamespace(OpsiShop_PresetFilter=preset, OpsiShop_CustomFilter=custom, cross_set=Mock()),
    )
    for name in ('pretreatment', 'check_cl1_purple_coins', 'check_item_count', 'items_filter_in_os_shop'):
        setattr(host, name, MethodType(_compile(_method(selector, 'Selector', name), env), host))
    # The installed copy can still have the older item projection. Run the
    # very same native-task wrapper as the scheduler. Never execute a legacy
    # constructor or create an image even when a new variant is encountered.
    reader = type('PortShop', (), {'scan_all': _compile(_method(port, 'PortShop', 'scan_all'), env)})
    if any(getattr(node, 'name', '') == '_semantic_unified_os_shop' for node in _class(port, 'PortShop').body):
        reader._semantic_unified_os_shop = _compile(_method(port, 'PortShop', '_semantic_unified_os_shop'), env)

    def scan():
        with installed_port_shop(reader, shop):
            assert 'zeros' not in reader.scan_all.__code__.co_names
            return reader.scan_all(host)

    host.scan_all = scan
    buy = _method(root / 'shop.py', 'OSShop', 'handle_port_supply_buy')
    return host, shop, MethodType(_compile(buy, env), host)


def offer(index, label, icon, amount, price, remaining, *, en):
    name = OpsiShopOracle._canonical_operation_siren_shop_name(label, icon, en=en)
    return OperationSirenShopItemState(
        generation=100, index=index, display_name=label, canonical_name=name,
        amount=amount, remaining=remaining, total=5, price=price, currency='SpecialExchangeTicket',
        icon_sprite=icon, bounds=Bounds(1, 1, 2, 2),
    )


@pytest.mark.parametrize('en', [False, True])
@pytest.mark.parametrize('preset', ['max_benefit_meta', 'max_benefit', 'no_meta', 'all', 'custom'])
def test_native_port_selector_keeps_offer_identity_and_price_without_image(en, preset):
    t3 = 'Wsucaixiang1' if en else 'Wsucaixiang3'
    records = (
        offer(1, 'T2 Developm..' if en else '开发材料', 'Wsucaixiang2', 1, 5, 3, en=en),
        offer(3, 'T3 Developm..' if en else '开发材料', t3, 1, 20, 0, en=en),
        offer(4, 'T3 Developm..' if en else '开发材料', t3, 1, 20, 2, en=en),
        offer(7, 'T2 Developm..' if en else '开发材料', 'Wsucaixiang2', 1, 5, 1, en=en),
    )
    custom = 'DevelopmentMaterialT2 > DevelopmentMaterialT3' if preset == 'custom' else ''
    host, boundary, buy = port_shop(records, preset=preset, custom=custom)
    rows = host.scan_all()
    assert [row.semantic_index for row in rows] == [v.index for v in records]
    assert not any(hasattr(row, 'image') or hasattr(row, 'button') for row in rows)
    assert buy() is True
    # Only 25 tickets. The T2-first custom order leaves too little for T3.
    order = ([call(1, 'DevelopmentMaterialT2', 5), call(7, 'DevelopmentMaterialT2', 5)]
             if custom else [call(4, 'DevelopmentMaterialT3', 20), call(1, 'DevelopmentMaterialT2', 5)])
    assert boundary.purchase_operation_siren_shop_item_once.call_args_list == order


def test_installed_port_legacy_projection_is_task_local_and_requires_the_same_session():
    class Legacy:
        def _semantic_unified_os_shop(self):
            raise AssertionError('legacy reader should be replaced for this task')

        def scan_all(self):
            # Match the earlier scan protocol. No image or device is available.
            synthetic = self._semantic_unified_os_shop()
            return synthetic.zeros, synthetic.Item, synthetic.Button

    records = (offer(8, 'T3 Developm..', 'Wsucaixiang1', 1, 20, 4, en=True),)
    host, session, buy = port_shop(records)
    before = Legacy.scan_all
    with pytest.raises(SemanticGateClosed, match='session changed'):
        with installed_port_shop(Legacy, session):
            host.scan_all = MethodType(Legacy.scan_all, host)
            assert buy() is True
            session.purchase_operation_siren_shop_item_once.assert_called_once_with(8, 'DevelopmentMaterialT3', 20)
            host.device.semantic_adapter = object()
            host.scan_all()
    assert Legacy.scan_all is before


def test_new_and_unrelated_shop_readers_are_left_unchanged():
    class Current:
        def _semantic_unified_os_shop(self):
            return ()

        def scan_all(self):
            return port_items(self._semantic_unified_os_shop())

    before = Current.scan_all
    with installed_port_shop(Current, object()):
        assert Current.scan_all is before
        assert Current().scan_all() == []


@pytest.mark.parametrize('records', [None, ()])
def test_unavailable_or_empty_port_never_falls_back_to_image_scanning(records):
    _, boundary, buy = port_shop(records)
    if records is None:
        with pytest.raises(SemanticGateClosed):
            buy()
    else:
        assert buy() is False
    boundary.purchase_operation_siren_shop_item_once.assert_not_called()


@pytest.mark.parametrize('en', [False, True])
def test_native_voucher_filter_selects_only_an_affordable_available_item(en):
    root = patched_alas_root() / 'module'
    path = root / 'shop/shop_voucher.py'
    redirect = root / 'config/redirect_utils/shop_filter.py'
    env = native_filter(root / 'shop/base.py')
    env['FILTER_REGEX_VOUCHER'] = _assignment(redirect, 'FILTER_REGEX_VOUCHER', env)
    env['voucher_redirect'] = _compile(_function(redirect, 'voucher_redirect'), env)
    env['validate_alas_opsi_voucher_filter'] = validate_alas_opsi_voucher_filter
    getter = _method(path, 'VoucherShop', 'shop_filter')
    getter.decorator_list = []
    config = SimpleNamespace(OpsiVoucher_Filter='LoggerAbyssal > LoggerObscure > Book > Coin > Fragment')
    host = SimpleNamespace(config=config)
    host.shop_filter = _compile(getter, env)(host)
    choose = _compile(_method(path, 'VoucherShop', '_semantic_voucher_item_to_buy'), env)

    def row(sprite, price, count=1):
        name = OpsiShopOracle._canonical_operation_siren_voucher_name(sprite, en=en)
        return SimpleNamespace(canonical_name=name, currency='Voucher', price=price,
                               sold_out=count == 0, remaining=count)

    records = [row('21000', 20), row('gold', 50), row('16004', 80), row('Wluopanputong6', 100),
               row('Wsairenluopanputong6', 100, 0), row('Wsairenluopanputong5', 120)]
    for balance, index in ((120, 5), (100, 3), (80, 2), (50, 1), (20, 0)):
        assert choose(host, records, balance) is records[index]
    assert choose(host, records, 19) is None
    assert choose(host, [], 120) is None
