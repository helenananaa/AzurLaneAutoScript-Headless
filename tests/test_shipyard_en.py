"""EN shipyard localization never substitutes for the native selection or payment proof."""

from dataclasses import replace

import pytest

from alas_headless import AlasSemanticAdapter, SemanticGateClosed
from tests.semantic_support.observer_fixtures import make_button, make_image, make_oracle, make_text
from tests.test_shipyard_blueprint_use import finish, use_backend
from tests.test_shipyard_purchase import purchase_backend
from tests.test_shipyard_state import backend


PACKAGE = 'com.YoStarEN.AzurLane'
WINDOW = 'OverlayCamera/Overlay/UIMain/Msgbox(Clone)/window/'


def en_oracle(b, *, name='Harbin', dash='-'):
    o = make_oracle(b)
    b.foreground = PACKAGE + '/com.manjuu.azurlane.MainActivity'
    o.fingerprint = replace(o.fingerprint, package=PACKAGE, component=b.foreground)
    for data in (b.snapshot, b.buttons, b.ui):
        data['package'] = PACKAGE
    for t in b.ui['texts']:
        t['text'] = {'研究进行中...': 'Developing...', 'selected ship': name, '物资': 'Coins',
                     '蓝图：selected ship': f'Blueprint {dash} {name}'}.get(t['text'], t['text'])
        t['text'] = t['text'].replace('库存:', 'Inventory: ')
    return o


def add_en_prompt(b, amount='150'):
    b.snapshot['generation'] = b.ui['generation'] = b.buttons['generation'] = 11
    b.ui['texts'].append(make_text(f'Enhancing will cost {amount} Coins. Do you wish to continue? ',
                                   WINDOW + 'msg_panel/content'))
    for n, x, label, sprite in ((1, 790, 'Confirm', 'btn_big_blue'), (2, 490, 'Cancel', 'btn_big_grey')):
        name = f'custom_button_{n}(Clone)'
        path = WINDOW + 'button_container/' + name
        bounds = dict(left=x - 91, right=x + 91, top=481, bottom=549)
        b.buttons['buttons'].append(make_button(name, path, x, 515, bounds))
        b.ui['texts'].append(make_text(label, path + '/pic', bounds))
        b.ui['images'].append(dict(make_image(path, sprite, bounds), raycast_target=True))
    b.buttons['button_count'] = len(b.buttons['buttons'])
    b.ui['text_count'] = len(b.ui['texts'])
    b.ui['image_count'] = len(b.ui['images'])


def test_english_developing_label_still_requires_the_selected_card_marker():
    b = backend()
    o = en_oracle(b)
    assert o.shipyard_state(3).research_status == 'in-progress'
    next(i for i in b.ui['images'] if i['sprite'] == 'sel_dev')['active_in_hierarchy'] = False
    with pytest.raises(SemanticGateClosed):
        o.shipyard_state(3)
    assert not b.taps


@pytest.mark.parametrize('kind', ['purchase', 'blueprint'])
@pytest.mark.parametrize('mismatch', ['series', 'index', 'name', 'unconfirmed', 'none'])
def test_resource_use_is_bound_to_the_ship_chosen_by_alas(kind, mismatch):
    b = purchase_backend() if kind == 'purchase' else use_backend()
    oracle = en_oracle(b)
    a = AlasSemanticAdapter(oracle, package_gate=lambda: None, shop_purchase_budget=1)
    panel = (oracle.shipyard_purchase_state(3) if kind == 'purchase'
             else oracle.shipyard_blueprint_use_state(3)).panel
    a._shipyard_selected_series = panel.series + int(mismatch == 'series')
    a._shipyard_focus = None if mismatch == 'unconfirmed' else (
        a._shipyard_selected_series, 2 if mismatch == 'index' else 3,
        'Other' if mismatch == 'name' else panel.ship_name)

    def prepare():
        if kind == 'purchase':
            return a.begin_shipyard_purchase(3, 'PR', 2, 150)
        return a.begin_shipyard_blueprint_use(3, 1)

    if mismatch == 'none':
        assert prepare().panel == panel
    else:
        with pytest.raises(SemanticGateClosed, match='does not match the selected ship'):
            prepare()
    assert not b.taps
    a.reset_task_state()
    assert a._shipyard_selected_series is None and a._shipyard_focus is None
    assert a._shipyard_purchase_context is None and a._shipyard_blueprint_use_context is None


def test_ship_change_between_series_selection_and_navbar_cannot_select_a_different_ship():
    b = purchase_backend()
    oracle = en_oracle(b)
    a = AlasSemanticAdapter(oracle, package_gate=lambda: None)
    a._shipyard_selected_series = oracle.shipyard_series() + 1
    with pytest.raises(SemanticGateClosed, match='before ship selection'):
        a.shipyard_select_ship(2)
    assert not b.taps and a._shipyard_focus is None


@pytest.mark.parametrize('name,dash', [('Harbin', '-'), ('Cheshire', '–'), ('Ägir', '-')])
def test_english_stored_blueprints_bind_the_selected_name_and_reconcile_inventory(name, dash):
    b = use_backend()
    o = en_oracle(b, name=name, dash=dash)
    before = o.shipyard_blueprint_use_state(3)
    assert before.panel.ship_name == name
    o.click_shipyard_blueprint_use(before)
    finish(b)
    after = o.shipyard_blueprint_use_result(3)
    assert o.verify_shipyard_blueprint_use(before, after) is after
    assert len(b.taps) == 1


@pytest.mark.parametrize('caption', ['Blueprint - Another Ship', '蓝图：Harbin', 'Coins', 'Gems'])
def test_other_ship_or_currency_cannot_consume_blueprints(caption):
    b = use_backend()
    o = en_oracle(b)
    before = o.shipyard_blueprint_use_state(3)
    next(t for t in b.ui['texts'] if t['path'].endswith('/item_bg/name/Text'))['text'] = caption
    with pytest.raises(SemanticGateClosed):
        o.click_shipyard_blueprint_use(before)
    assert not b.taps


@pytest.mark.parametrize('amount', ['150', '<color=#ffed30>150</color>', '<color=#FFED30FF>150</color>'])
def test_coin_confirmation_uses_one_authorized_action_and_verifies_the_result(amount):
    b = purchase_backend(series=5)
    o = en_oracle(b)
    adapter = AlasSemanticAdapter(o, package_gate=lambda: None, shop_purchase_budget=1)
    adapter.begin_shipyard_purchase(3, 'PR', 2, 150)
    assert adapter.shipyard_purchase_submit()
    add_en_prompt(b, amount)
    assert adapter.shipyard_purchase_confirm('BP_BUY')
    assert not adapter.shipyard_purchase_confirm('BP_BUY')
    assert adapter._action_ledger.remaining('shop.purchase') == 0
    assert len(b.taps) == 2 and b.taps[-1] == (790, 515)
    b.snapshot['generation'] = b.buttons['generation'] = b.ui['generation'] = 12
    b.ui['shipyard_strengthen'].update(coins=1850, purchased=4, exp=12)
    assert adapter.shipyard_purchase_completed()


@pytest.mark.parametrize('change', ['price', 'currency', 'negated', 'markup', 'caption', 'inventory',
                                    'glyph', 'foreign', 'covered', 'duplicate', 'truncated', 'stale',
                                    'name', 'series', 'quantity', 'wrong-native-coins', 'unknown-native'])
def test_changed_english_prompt_or_quote_is_never_confirmed(change):
    b = purchase_backend(series=5)
    o = en_oracle(b)
    before = o.shipyard_purchase_state(3)
    add_en_prompt(b)
    texts = b.ui['texts']
    message = texts[-3]
    if change == 'price':
        message['text'] = message['text'].replace('150', '151')
    elif change == 'currency':
        message['text'] = message['text'].replace('Coins', 'Gems')
    elif change == 'negated':
        message['text'] = 'Do not continue. ' + message['text']
    elif change == 'markup':
        message['text'] = message['text'].replace('150', '15<invalid>0')
    elif change == 'caption':
        texts[-2]['text'] = 'Cancel'
    elif change == 'foreign':
        message['path'] = 'Other/' + message['path']
    elif change == 'glyph':
        b.ui['images'][-2]['sprite'] = 'btn_big_grey'
    elif change == 'covered':
        b.buttons['buttons'][-2]['raycast_top'] = False
    elif change == 'duplicate':
        b.buttons['buttons'].append(dict(b.buttons['buttons'][-2]))
        b.buttons['button_count'] += 1
    elif change == 'truncated':
        b.ui['image_truncated'] = True
    elif change == 'stale':
        b.snapshot['generation'] = b.buttons['generation'] = b.ui['generation'] = 10
    elif change in ('inventory', 'name', 'quantity'):
        suffix, new_text = {'inventory': ('/item_bg/kc', 'Gems: 2000'),
                            'name': ('/name/name_mask/Text', 'Another Ship'),
                            'quantity': ('/calc/base/count/Text', '3')}[change]
        next(t for t in texts if t['path'].endswith(suffix))['text'] = new_text
    elif change == 'series':
        b.ui['shipyard_strengthen']['series'] = 4
    elif change == 'wrong-native-coins':
        b.ui['shipyard_strengthen']['coins'] += 1
    else:
        del b.ui['shipyard_strengthen']
    with pytest.raises(SemanticGateClosed):
        o.click_shipyard_purchase_confirm(before)
    assert not b.taps
