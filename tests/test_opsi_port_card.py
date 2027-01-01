"""Typed port-scrolling contract. No game or Android device is used."""
from contextlib import nullcontext
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from alas_headless.oracle.errors import SemanticInputBlocked
from alas_headless.oracle.opsi_port_card import PortCardUnavailable, SHOP, VIEW, reveal
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_ui,
)
from tests.test_original_scheduler_strategy_copy import module


def catalog(generation=10, *, offset=0, drift=None):
    page = SHOP + "frame/content/right/page/"
    buttons = []
    texts = [make_text("特别兑换凭证", page + "title/res/icon/name"),
             make_text("1799" if drift == "balance" else "1800", page + "title/res/Text")]
    for name in ("NY", "利维浦", "圣彼得伯格", "直布罗特"):
        texts.append(make_text(name, SHOP + "frame/content/left/port_tpl(Clone)/Text"))
    bar = dict(left=1176, right=1180, top=210, bottom=720)
    y = 210 + offset / 2
    images = [
        dict(make_image(VIEW + "Scrollbar", "sroll_bg", bar), raycast_target=True),
        dict(make_image(VIEW + "Scrollbar/Sliding Area/Handle", "scroll",
                        dict(bar, top=y, bottom=y + 260)), raycast_target=True,
             raycast_top=False if drift == "covered" else None),
    ]
    if drift == "duplicate":
        images.append(dict(images[-1]))
    card = VIEW + "content/group(Clone)/container/item_tpl(Clone)"
    for index in range(4):
        top = 223 + 266 * index - offset
        box = dict(left=840, right=966, top=top, bottom=top + 161)
        buttons.append(dict(make_button("item_tpl(Clone)", card, 840, top, bounds=box, raycast_top=None),
                            instance_id=index + (30 if drift == "remount" else 10)))
        for suffix, value in (
            ("name_mask/name", "装备研发物资.."),
            ("IconTpl/icon_bg/count", "1"),
            ("consume/contain/Text", "2" if drift == "price" else "1"),
            ("count_contain/count", "9/10" if drift == "stock" else "10/10"),
        ):
            texts.append(make_text(value, card + "/" + suffix, box))
        images.append(make_image(card + "/consume/contain/icon",
                                 "Wdashijiehuobi" if drift == "currency" else "Wdashijiezhaungbeibi", box))
        images.append(make_image(card + "/IconTpl/icon_bg/icon", "Wsucaixiang3", box))
    if drift == "mask":
        buttons.append(make_button("mask", card + "/mask", 903, 340, bounds=buttons[2]["adb_bounds"]))
    if drift == "storage":
        buttons.append(make_button("inventory_button",
            "LevelCamera/Canvas/LevelOrigin/top/adapt/right_stage/btn_list/dock/inventory_button",
            raycast_top=None))
    b = FakeBackend(buttons)
    b.ui = make_ui(texts, images=images, generation=generation)
    b.buttons["generation"] = b.snapshot["generation"] = generation
    reader = make_oracle(b)
    return b, reader


def test_store_blocks_the_reparented_inventory_button():
    b, reader = catalog(drift="storage")
    with pytest.raises(SemanticInputBlocked, match="港口商店"):
        reader.click("os/map/storage")
    assert not b.taps and not b.swipes


@pytest.mark.parametrize("change", [
    "ok", "visible", "covered", "duplicate", "remount", "stock", "price", "currency",
    "balance", "mask", "unchanged", "same-frame", "still-moving", "foreign-input",
])
def test_reveal_uses_only_the_scrollbar_then_revalidates_the_quote(change):
    b, r = catalog(drift=change if change in ("covered", "duplicate") else None)
    index = 0 if change == "visible" else 2
    item = r.operation_siren_shop_items()[index]
    history, later = [], []

    def refresh(delay):
        generation = 10 if change == "same-frame" else 12 + len(later)
        offset = 0 if change == "unchanged" else 498 if change == "still-moving" and later else 500
        backend, reader = catalog(generation, offset=offset, drift=change)
        later.append(backend)
        reader._mark_input_dispatched()
        if change == "foreign-input":
            reader._mark_input_dispatched()
        return reader

    if change in ("ok", "visible"):
        target = reveal(r, item, 1800, refresh, history)
        assert not b.taps and all(not v.taps for v in later)
        receipt = target.click_operation_siren_shop_item(index, "DevelopmentMaterialT3", 1)
        assert receipt.generation == (10 if change == "visible" else 13)
        assert len((later[-1] if later else b).taps) == 1
        assert bool(history) == (change == "ok")
        if history:
            assert history[0]["verified"]
    else:
        with pytest.raises(PortCardUnavailable):
            reveal(r, item, 1800, refresh, history)
        assert not b.taps and all(not v.taps for v in later)
        assert not history or not history[0]["verified"]
    assert len(b.swipes) == int(change not in ("visible", "covered", "duplicate"))


@pytest.mark.parametrize("error", [PortCardUnavailable("os/shop/card", 19, ("covered",)), TimeoutError()])
def test_port_journal_only_releases_proven_pre_selection_refusal(tmp_path, monkeypatch, error):
    monkeypatch.setattr("alas_headless.adapter.task_lifecycle.current_semantic_task", lambda: "opsi_shop")
    session = NS(action_ledger=NS(native_task=nullcontext),
                 purchase_operation_siren_shop_item_once=Mock(side_effect=error))
    record = dict(command="opsi_shop")
    with module.native_task(session, record, tmp_path), pytest.raises(type(error)):
        session.purchase_operation_siren_shop_item_once(2, "DevelopmentMaterialT3", 1)
    refused = isinstance(error, PortCardUnavailable)
    assert (tmp_path / "opsi_shop.pending.json").exists() is not refused
    assert bool(record["opsi_purchases"][0].get("not_submitted")) is refused
