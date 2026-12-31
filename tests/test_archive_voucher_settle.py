"""The File Logger purchase may publish balance and inventory in different frames."""

from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from alas_headless.adapter.en_restart import COMPONENT, PACKAGE
from alas_headless.instances import device
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_ui,
)
from tests.test_original_scheduler_strategy_copy import module
from tests.test_semantic_oracle_opsi_voucher_catalog import CARD, INNER, catalog_backend


def reader(b, generation, en):
    for value in (b.snapshot, b.buttons, b.ui):
        value['generation'] = generation
        if en:
            value['package'] = PACKAGE
    oracle = make_oracle(b)
    if en:
        b.foreground = COMPONENT
        oracle.fingerprint = replace(oracle.fingerprint, package=PACKAGE, component=COMPONENT)
    return b, oracle


def catalog(generation, balance=8844, stock=0, *, en=True, price=800):
    b = catalog_backend(icon='Wdanganluopan2')
    b.buttons['buttons'][0].update(instance_id=-63)
    b.buttons['buttons'].append(make_button('world', 'stage/WorldResPanel(Clone)/world'))
    b.buttons['button_count'] += 1
    texts = b.ui['texts']
    texts[0]['text'] = str(balance)
    texts[2]['text'] = 'Classified ..' if en else '档案坐标记录..'
    texts[4]['text'] = f'{stock}/1'
    texts[5]['text'] = str(price)
    if stock == 0:
        texts.append(make_text('Sold out' if en else '已售罄', CARD + 'mask/tag/sellout_tag', INNER))
        b.ui['text_count'] += 1
    return reader(b, generation, en)


def modal(generation, *, en=True):
    path = 'OverlayCamera/Overlay/UIMain/ShopsUISinglebox(Clone)/window'
    b = FakeBackend([make_button('confirm_btn', path + '/actions/confirm_btn', x=786, y=513, raycast_top=None),
                     make_button('cancel_btn', path + '/actions/cancel_btn', x=494, y=513, raycast_top=None)])
    b.ui = make_ui([make_text('Classified ..' if en else '档案坐标记录仪2',
                              path + '/item/display_panel/name_container/name/Text'),
                    make_text('1', path + '/item/left/IconTpl/icon_bg/count')],
                   images=[make_image(path + '/item/left/IconTpl/icon_bg/icon', 'Wdanganluopan2')])
    return reader(b, generation, en)


@pytest.mark.parametrize('en', [True, False])
@pytest.mark.parametrize('case', ['balance-first', 'stock-first', 'both', 'wrong-price', 'wrong-balance',
                                  'stale', 'no-change', 'wrong-icon', 'wrong-owner', 'covered', 'regress'])
def test_never_replays_payment_when_only_one_half_of_a_debit_is_published(monkeypatch, en, case):
    monkeypatch.setattr('alas_headless.adapter.semantic.opsi_shop.time.sleep', lambda _: None)
    _, original = catalog(11, 9644, 1, en=en)
    b, confirm = modal(13, en=en)
    first = catalog(14, 9644 if case == 'stock-first' else 8844, int(case == 'balance-first'), en=en)
    settled = catalog(15, en=en)
    terminal = catalog(16, en=en)
    frames = [first, settled, terminal]
    if case == 'wrong-price':
        frames[0] = catalog(14, en=en, price=799)
    elif case == 'wrong-balance':
        frames[0] = catalog(14, 8044, en=en)
    elif case == 'wrong-owner':
        first[0].buttons['buttons'][0]['instance_id'] = 399
    elif case == 'no-change':
        frames = [catalog(14, 9644, 1, en=en)] * 32
    elif case == 'stale':
        frames = [catalog(13, en=en)] * 32
    elif case == 'regress':
        frames = [first, catalog(13, en=en)]
    elif case == 'covered':
        frames = [(b, confirm)] * 32
    elif case == 'wrong-icon':
        b.ui['images'][0]['sprite'] = 'Wdanganluopan3'
    frames = [original, confirm] + [r for _, r in frames]
    original.click_operation_siren_voucher_item = Mock(return_value=NS(semantic_id='os/voucher/item', generation=12))
    original.operation_siren_voucher_purchase_dialog_quantity = Mock(side_effect=[1, None])
    original.award_info_page_visible = lambda: False
    adapter = AlasSemanticAdapter(original, lambda: None, shop_purchase_budget=1)
    adapter._fresh_input_oracle = iter(frames).__next__
    evidence, records = {}, []
    adapter._direct_action_sink = lambda command, action: records.append((command, action.semantic_id))
    def exchange():
        return adapter.purchase_operation_siren_voucher_item_once(0, 'LoggerArchiveT2', 800, evidence=evidence)
    if case in ('balance-first', 'stock-first', 'both'):
        assert exchange().capability_id == 'shop.purchase'
        assert evidence['before']['balance'] == 9644
        assert evidence['last_observed']['balance'] == 8844 and evidence['last_observed']['sold_out']
        assert evidence['verified_generations'] == ([14, 15] if case == 'both' else [15, 16])
        assert records == [('opsi_archive', 'os/voucher/item'), ('opsi_archive', 'os/voucher/purchase/confirm')]
    else:
        with pytest.raises(SemanticGateClosed):
            exchange()
        assert 'verified_generations' not in evidence
    assert b.taps == ([] if case == 'wrong-icon' else [(786, 513)])
    original.click_operation_siren_voucher_item.assert_called_once()


@pytest.mark.parametrize('changed', [False, True])
def test_inherited_voucher_requires_identical_stock_and_balance_and_will_only_restart(monkeypatch, changed):
    first, second = catalog(10), catalog(11, 8044 if changed else 8844)
    b, o = first
    runtime = NS(package=PACKAGE, component=b.foreground)
    handle = NS(pid=b.snapshot['pid'], foreground_component=b.foreground_component)
    session = NS(runtime_handle=handle, open=lambda: NS(oracle=o))
    pairs = iter((first, second))
    def current():
        _, r = next(pairs)
        return r, r.read_state(), r.read_ui_state()
    bridge = NS(pid=handle.pid, verify_environment=Mock(), frame=current)
    profile = NS(bridge=bridge, native_schedule=True, server='Washington', verified_pid=None)
    monkeypatch.setattr(device, 'current_pid', lambda _: handle.pid)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    if changed:
        with pytest.raises(RuntimeError, match='库存或余额'):
            module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
    else:
        result = module.verify_running_client(runtime, session, handle.pid, en_profile=profile)
        assert result['mode'] == 'restart' and result['inherited'] == 'opsi-vouchers'
    assert not first[0].taps and not second[0].taps
