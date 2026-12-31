"""The CN Guild shop shares the controls and receipts, never the EN labels."""
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from alas_headless import SemanticGateClosed
from alas_headless.adapter.semantic import guild_shop as port
from alas_headless.adapter.semantic.contracts import AlasSemanticActionDeferred
from alas_headless.adapter.task_lifecycle import _current_task
from alas_headless.oracle.guild_shop import CN, PANEL, REFRESH_TEXT, guild_choice_field
from tests.semantic_support.observer_fixtures import (
    FakeBackend, make_button, make_image, make_oracle, make_text, make_ui,
)
from tests.test_shop_en_guild import ROOT, chooser, guild, quoting, refreshing


LABELS = {
    "Shop": "商店", "Supply": "补给商店", "Guild": "舰队",
    "Limit:1/1": "可兑换次数 1/1", "Limit:5/5": "可兑换次数 5/5",
    "T4 Gear Part": "强化部件T4", "Rare Ship": "R舰船",
    "T4 Main Gun Part": "主炮部件T4", "T4 Torpedo Part": "鱼雷部件T4",
    "T4 Anti-Air Gun Part": "防空炮部件T4", "T4 Aircraft Part": "舰载机部件T4",
    "T4 General Part": "通用部件T4",
    "Select an item to exchange for：": "请选择想要兑换的商品：",
    "Stock": "可兑换上限", "Cost": "消耗", "Confirm": "确 定", "Cancel": "取 消",
    "Info": "信息", "Resets in 42:27:15": "42:27:15后刷新",
    REFRESH_TEXT: "是否花费50<color=#92fc63>舰队币</color>刷新商品列表",
}


def localized(parts):
    backend, oracle = parts[:2]
    oracle.fingerprint = replace(oracle.fingerprint, package=CN)
    for projection in backend.ui, backend.buttons, backend.snapshot:
        projection["package"] = CN
    for row in backend.ui["texts"]:
        row["text"] = LABELS.get(row["text"], row["text"])
    return backend, oracle


def advance(backend):
    for p in backend.snapshot, backend.buttons, backend.ui:
        p["generation"] += 1


def text_at(backend, suffix):
    return next(t for t in backend.ui["texts"] if t["path"].endswith(suffix))


@pytest.mark.parametrize("choice", ["general", "gun", "torpedo", "antiair", "plane"])
def test_cn_guild_selection_is_the_native_setting_not_position(tmp_path, choice):
    b, o = localized(chooser())
    b.ui["texts"].reverse()
    b.buttons["buttons"].reverse()
    item = o.general_shop_items()[3]
    token = _current_task.set("shop_once")
    try:
        with port.guild_shop_scope(NS(GuildShop_PLATE_T4=choice), tmp_path, {}):
            selection = port.native_guild_choice(o, item)
            assert selection.choice == choice
            before = o.guild_shop_choice(item, choice, 1200)
            assert before.cost == 0 and before.count is None
            opened = NS(generation=9, semantic_id="shop/item/3/PlateT4")
            advance(b)
            result = o.choose_guild_shop_item(item, selection.choice, 1200, opened, before)
            assert result.semantic_id == "shop/guild/choose"
            assert len(b.taps) == 1
            assert result.point.x == 160 + 175 * ("general", "gun", "torpedo", "antiair", "plane").index(choice)
            assert not selection.pending.exists()
    finally:
        _current_task.reset(token)


@pytest.mark.parametrize("product,parent,sprite,choices", [
    ("BookT3", "舰艇教材T3", "54003", {
        "blue": ("舰艇防御教材T3", "16013"), "red": ("舰艇攻击教材T3", "16003"),
        "yellow": ("舰艇辅助教材T3", "16023"),
    }),
    ("RetrofitT2", "改造图纸T2", "54032", {
        "bb": ("战列改造图纸T2", "18022"), "cv": ("航母改造图纸T2", "18032"),
        "cl": ("巡洋改造图纸T2", "18012"), "dd": ("驱逐改造图纸T2", "18002"),
    }),
    ("BoxT4", "科技箱T4", "30004", {
        "sakura": ("藏王重工科技箱T4", "30004"), "royal": ("威斯克科技箱T4", "30004"),
        "eagle": ("克洛希德科技箱T4", "30004"), "ironblood": ("伯鲁克科技箱T4", "30004"),
    }),
])
def test_cn_sibling_labels_match_their_own_icons(product, parent, sprite, choices):
    b, o = localized(chooser(choices.values()))
    text_at(b, "content/3/name_mask/name")["text"] = parent
    next(i for i in b.ui["images"] if i["sprite"] == "54014")["sprite"] = sprite
    item = o.general_shop_items()[3]
    assert item.canonical_name == product
    for column, key in enumerate(choices):
        assert o.guild_shop_choice(item, key, 1200).target.point.x == 160 + 175 * column
    labels = [s for s in b.ui["texts"] if s["path"].endswith("/name_bg/Text")]
    labels[0]["text"] = labels[1]["text"]
    with pytest.raises(SemanticGateClosed):
        o.guild_shop_choice(item, key, 1200)
    assert not b.taps


def test_cn_guild_requires_owner_and_exact_parent_and_keeps_single_item_path(tmp_path):
    b, o = localized(chooser())
    item = o.general_shop_items()[3]
    assert guild_choice_field(item, CN) == "PLATE_T4"
    assert guild_choice_field(item, "other") is None
    with pytest.raises(AlasSemanticActionDeferred):
        port.native_guild_choice(o, item)
    token = _current_task.set("shop_once")
    try:
        with port.guild_shop_scope(NS(GuildShop_PLATE_T4="gun"), tmp_path, {}):
            for candidate in (replace(item, display_name="T4 Gear Part"), replace(item, icon_sprite="54012"),
                              replace(item, display_name="主炮部件T4")):
                with pytest.raises(AlasSemanticActionDeferred):
                    port.native_guild_choice(o, candidate)
            assert port.native_guild_choice(o, replace(item, canonical_name="FoodT6",
                                                        display_name="满汉全席", icon_sprite="manhanquanxi")) is None
            (tmp_path / "guild-shop.pending.json").write_text("{}")
            with pytest.raises(AlasSemanticActionDeferred):
                port.native_guild_choice(o, item)
    finally:
        _current_task.reset(token)
    assert not b.taps


@pytest.mark.parametrize("case", [
    "ok", "translated", "currency", "gems", "quantity", "price", "stock", "stale", "blocked",
    "label", "same_sprite", "other_item", "foreign_account", "panel", "truncated", "mixed",
])
def test_cn_final_guild_price_is_rechecked_before_confirmation(case):
    parts = quoting()
    b, o = localized(parts)
    item = o.general_shop_items()[3]
    added = parts[3]
    quote = o.guild_shop_quote(item, "gun", 1200, added)
    if case != "stale":
        advance(b)
    if case == "ok":
        assert o.confirm_guild_shop_unit(item, "gun", 1200, added, quote).semantic_id == "shop/guild/confirm"
        assert len(b.taps) == 1
        return
    if case == "translated":
        text_at(b, "confirm/Text")["text"] = "Confirm"
    if case == "currency":
        next(i for i in b.ui["images"] if i["sprite"] == "guildIcon")["sprite"] = "gem"
    if case == "gems":
        text_at(b, "/gem/Text")["text"] = "122"
    if case == "quantity":
        text_at(b, "/cnt/Text")["text"] = "2"
    if case == "price":
        text_at(b, "confirm/consume/Text")["text"] = "80"
    if case == "stock":
        text_at(b, "got/top/exchange/Text")["text"] = "<color=#92FC63FF>5</color>/5"
    if case == "blocked":
        next(btn for btn in b.buttons["buttons"] if btn["path"] == PANEL + "confirm")["raycast_top"] = False
    if case == "label":
        text_at(b, "confirm/consume/label")["text"] = "花费钻石"
    if case == "same_sprite":
        next(i for i in b.ui["images"] if i["sprite"] == "17014")["sprite"] = "17004"
    if case == "other_item":
        next(t for t in b.ui["texts"] if t["text"] == "主炮部件T4")["text"] = "通用部件T4"
    if case == "foreign_account":
        b.foreground = "other"
    if case == "panel":
        text_at(b, "got/top/title")["text"] = "请选择想要兑换的角色："
    if case == "truncated":
        b.ui["toggle_truncated"] = True
    if case == "mixed":
        text_at(b, "/selected/Label")["text"] = "Guild"
    with pytest.raises(SemanticGateClosed):
        o.confirm_guild_shop_unit(item, "gun", 1200, added, quote)
    assert not b.taps


@pytest.mark.parametrize("case", ["ok", "label", "sprite", "quantity", "stale"])
def test_cn_guild_reward_is_the_selected_variant(case):
    _, shop = localized(guild())
    item = shop.general_shop_items()[3]
    root = ROOT + "AwardInfoUI(Clone)/items/"
    cell = root + "items_scroll/content/item_tpl(Clone)/bg/"
    backend = FakeBackend([make_button("close", root + "close"),
                           make_button("bg", cell[:-1], raycast_top=None)])
    backend.ui = make_ui([
        make_text("通用部件T4" if case == "label" else "主炮部件T4", cell + "name_mask/name"),
        make_text("2" if case == "quantity" else "1", cell + "icon_bg/count"),
    ], images=[make_image(cell + "icon_bg/icon", "17004" if case == "sprite" else "17014")])
    oracle = make_oracle(backend)
    if case == "ok":
        assert oracle.guild_shop_reward(item, "gun", 9) == "主炮部件T4"
    else:
        with pytest.raises(SemanticGateClosed):
            oracle.guild_shop_reward(item, "gun", 10 if case == "stale" else 9)
    assert not backend.taps


@pytest.mark.parametrize("case", ["ok", "price", "gem", "disabled", "other", "control", "stale"])
def test_cn_refresh_requires_dedicated_fifty_token_quote(case):
    b, o = localized(refreshing())
    quote = o.guild_refresh_quote()
    if case != "stale":
        advance(b)
    if case == "ok":
        assert o.confirm_guild_refresh(quote).semantic_id == "shop/refresh/confirm"
        assert len(b.taps) == 1
        return
    if case in ("price", "gem"):
        content = text_at(b, "msg_panel/content")
        content["text"] = (content["text"].replace("50", "51") if case == "price"
                           else content["text"].replace("舰队币", "钻石"))
    if case == "disabled":
        text_at(b, "top/bg/infomation/title")["text"] = "Info"
    if case == "other":
        text_at(b, "resources/gold/Text")["text"] = "124"
    if case == "control":
        text_at(b, "custom_button_1(Clone)/pic")["text"] = "支付"
    with pytest.raises(SemanticGateClosed):
        o.confirm_guild_refresh(quote)
    assert not b.taps
