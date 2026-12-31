import pytest

from alas_headless import SemanticGateClosed
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_ui,
)


ROOT = 'OverlayCamera/Overlay/UIMain/WorldShopUI(Clone)/'
CARD = ROOT + 'adapt/middle/content/world_shop/content/item_tpl/'
BOUNDS = {'left': 300, 'top': 300, 'right': 450, 'bottom': 450}
INNER = {'left': 330, 'top': 330, 'right': 360, 'bottom': 360}


def catalog_backend(*, card=True, icon='tebiezuozhan'):
    buttons = [make_button('back_button', ROOT + 'adapt/top/title/back_button',
                           raycast_top=None)]
    texts = [
        make_text('100', ROOT + 'adapt/middle/content/res/number'),
        make_text('3', ROOT + 'adapt/middle/content/resetTimer/number'),
    ]
    images = [make_image(ROOT + 'adapt/middle/content/res/icon',
                         'Wdashijiezhanbeiwuzi')]
    if card:
        buttons.append(make_button('item_tpl', CARD[:-1], bounds=BOUNDS))
        texts.extend([
            make_text('高效作战指令书', CARD + 'name_mask/name', INNER),
            make_text('1', CARD + 'icon_bg/count', INNER),
            make_text('30/30', CARD + 'count_contain/count', INNER),
            make_text('100', CARD + 'consume/contain/Text', INNER),
        ])
        images.extend([
            make_image(CARD + 'icon_bg/icon', icon, INNER),
            make_image(CARD + 'consume/contain/icon',
                       'Wdashijiezhanbeiwuzi', INNER),
        ])
    backend = FakeBackend(buttons)
    backend.ui = make_ui(texts, images=images)
    return backend


@pytest.mark.parametrize('case', ['settled', 'never', 'duplicate', 'truncated'])
def test_only_missing_voucher_icons_can_wait_for_another_publication(monkeypatch, case):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from alas_headless.adapter.semantic.session_opsi import SessionOpsiPorts

    b = catalog_backend()
    oracle = make_oracle(b)
    icon = b.ui['images'][1]
    if case == 'duplicate':
        b.ui['images'].append(dict(icon))
    elif case == 'truncated':
        icon['flags'] |= 0x10
    else:
        b.ui['images'].pop(1)
    b.ui['image_count'] = len(b.ui['images'])

    def publish():
        if case == 'settled':
            b.ui['images'].append(icon)
            b.ui['image_count'] += 1
        for part in (b.snapshot, b.buttons, b.ui):
            part['generation'] += 1

    monkeypatch.setattr('alas_headless.adapter.semantic.session_opsi.time.sleep', lambda _: None)
    session = SimpleNamespace(open=lambda: SimpleNamespace(oracle=oracle),
                              refresh_frame=Mock(side_effect=publish))
    if case == 'settled':
        items = SessionOpsiPorts.operation_siren_voucher_items(session)
        assert items[0].canonical_name == 'HECombatPlan'
    else:
        with pytest.raises(SemanticGateClosed):
            SessionOpsiPorts.operation_siren_voucher_items(session)
    assert session.refresh_frame.call_count == {'settled': 1, 'never': 4}.get(case, 0)
    assert not b.taps and not b.swipes


def test_voucher_catalog_accepts_structurally_complete_variable_count():
    backend = catalog_backend()
    items = make_oracle(backend).operation_siren_voucher_items()
    assert len(items) == 1
    assert (items[0].canonical_name, items[0].price, items[0].remaining) == (
        'HECombatPlan', 100, 30,
    )
    assert backend.taps == []


@pytest.mark.parametrize("change", ["none", "covered", "stale", "duplicate", "no motion", "price",
                                    "stock", "currency", "moved", "mismatch", "truncated", "sku"])
def test_cn_sample_scroll_proves_exact_quote_on_both_frames(change):
    from dataclasses import replace
    from alas_headless.oracle.contracts import Bounds

    backend = catalog_backend(icon="Wyangben2")
    oracle = make_oracle(backend)
    items, state, ui = oracle._voucher_catalog_frame()
    item = replace(items[0], bounds=Bounds(300, 820, 450, 970), display_name="强力效能样本..",
                   price=50, amount=1, remaining=6, total=6)
    path = ROOT + "adapt/middle/content/world_shop/Scrollbar"
    track = replace(ui.images[0], path=path, sprite="Background", raycast_target=True,
                    raycast_top=None, bounds=Bounds(900, 180, 910, 680))
    handle = replace(track, path=path + "/Sliding Area/Handle", sprite="slider",
                     bounds=Bounds(900, 180, 910, 380), raycast_top=False if change == "covered" else None)

    def view(target, slider):
        controls = tuple(replace(b, bounds=target.bounds) if b.name == "item_tpl" else b
                         for b in state.buttons)
        images = (track, slider, slider) if change == "duplicate" else (track, slider)
        return (replace(state, generation=target.generation, buttons=controls),
                replace(ui, generation=target.generation, images=images))

    after = replace(item, bounds=Bounds(300, 300, 450, 450),
                    generation=item.generation + int(change != "stale"))
    after = replace(after, **{
        "price": dict(price=51), "stock": dict(remaining=5), "currency": dict(currency="Oil"),
        "moved": dict(index=3), "sku": dict(icon_sprite="Wyangben4"),
    }.get(change, {}))
    slider = handle if change == "no motion" else replace(handle, bounds=Bounds(900, 480, 910, 680))
    oracle._voucher_catalog_frame = lambda: ((after,), *view(after, slider))
    first, initial = view(item, handle)
    if change == "mismatch":
        initial = replace(initial, generation=first.generation + 1)
    if change == "truncated":
        initial = replace(initial, image_truncated=True)
    if change == "none":
        assert oracle._cn_tuning_card(item, first, initial, after_scroll=lambda: oracle)[0] == after
        assert len(backend.swipes) == 1
        assert oracle._cn_tuning_card(after, *view(after, slider))[0] == after
        assert len(backend.swipes) == 1
    else:
        with pytest.raises(SemanticGateClosed):
            oracle._cn_tuning_card(item, first, initial, after_scroll=lambda: oracle)
        assert len(backend.swipes) == int(change not in ("covered", "duplicate", "mismatch", "truncated"))
    assert not backend.taps


def test_archive_ten_has_a_distinct_identity_and_requires_the_archive_label():
    b = catalog_backend(icon='Wdanganluopan10')
    with pytest.raises(SemanticGateClosed):
        make_oracle(b).operation_siren_voucher_items()
    b.ui['texts'][2]['text'] = '档案坐标记录..'
    item, = make_oracle(b).operation_siren_voucher_items()
    assert item.canonical_name == 'LoggerArchiveT10'
    assert not b.taps


@pytest.mark.parametrize("case", ["ok", "duplicate", "missing", "amount", "stock", "price", "old",
                                  "icon", "title", "reverse", "balance", "other", "truncated"])
def test_cn_tuning_confirmation_must_reconcile_the_modal_and_its_original_catalog(case):
    from dataclasses import replace
    backend = catalog_backend(icon="Wyangben2")
    backend.ui["texts"][2]["text"] = "强力效能样本.."
    backend.ui["texts"][4]["text"] = "6/6"
    backend.ui["texts"][5]["text"] = "50"
    before, = make_oracle(backend).operation_siren_voucher_items()
    parent = "LevelCamera/Canvas/LevelOrigin/WorldShopUI(Clone)/"
    modal = "OverlayCamera/Overlay/UIMain/ShopsUIMsgbox(Clone)/"
    texts, images = backend.ui["texts"], backend.ui["images"]
    controls = backend.buttons["buttons"]
    for obj in texts + images + controls:
        obj["path"] = obj["path"].replace(ROOT, parent)
    if case == "price":
        texts[5]["text"] = "100"
    if case == "stock":
        texts[4]["text"] = "5/6"
    controls.extend([make_button(key, modal + "actions/" + key, raycast_top=None)
                     for key in ("confirm_button", "cancel_button")])
    if case == "duplicate":
        controls.append(dict(controls[-2]))
    title = "强力效能样本-攻击"
    texts.extend([make_text(label, modal + path) for path, label in [
        ("count/number_panel/value", "2" if case == "amount" else "1"),
        ("item/panel_bg/display_panel/name_container/name/Text", title),
        ("item/panel_bg/left/IconTpl/icon_bg/count", "1"),
        ("got/panel_bg/list/item/icon_bg/count", "1"),
        ("got/panel_bg/list/item/name", "强力效能样本-耐久" if case == "title" else title),
    ]])
    images.extend([make_image(modal + "item/panel_bg/left/IconTpl/icon_bg/icon", "Wyangben2"),
                   make_image(modal + "got/panel_bg/list/item/icon_bg/icon",
                              "Wyangben4" if case == "icon" else "Wyangben2")])
    if case == "reverse":
        for rows in [texts, images, controls]:
            rows.reverse()
    backend = FakeBackend(controls)
    backend.snapshot["generation"] = backend.buttons["generation"] = 11
    backend.ui = make_ui(texts, images=images, generation=11)
    if case == "truncated":
        backend.ui["text_truncated"] = True
    offer = None if case == "missing" else before
    if case == "other":
        offer = replace(before, canonical_name="TuningSurvivalT2")
    if case == "old":
        offer = replace(before, generation=11)
    oracle = make_oracle(backend)
    def confirm():
        return oracle.click_operation_siren_voucher_purchase_confirm(
            before.display_name, before.icon_sprite, 1, tuning_offer=offer,
            tuning_balance=150 if case == "balance" else 100)
    if case in ("ok", "reverse"):
        assert confirm().semantic_id == "os/voucher/purchase/confirm"
        assert len(backend.taps) == 1
    else:
        with pytest.raises(SemanticGateClosed):
            confirm()
        assert not backend.taps


@pytest.mark.parametrize('card,icon', [(False, 'tebiezuozhan'), (True, 'unknown'),
                                      (True, 'Wdanganluopan11'), (True, 'Wdanganluopan010')])
def test_voucher_catalog_rejects_absent_or_unknown_cards(card, icon):
    backend = catalog_backend(card=card, icon=icon)
    with pytest.raises(SemanticGateClosed):
        make_oracle(backend).operation_siren_voucher_items()
    assert backend.taps == []
