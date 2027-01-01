"""Typed controls for the Guild shop's secondary item chooser."""

from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import permutations
import re

from .contracts import ActionReceipt, ButtonState, ImageState, Point
from .en_inventory import EN
from .errors import SemanticGateClosed

ROOT = 'OverlayCamera/Overlay/UIMain/'
PANEL = ROOT + 'GuildShopPurchaseMsgUI(Clone)/'
LIST = PANEL + 'got/bottom/scroll/list/'
# The base page is reparented to UIOrigin while the chooser owns Overlay.
UNDERLAY = 'UICamera/Canvas/UIOrigin/'
SHOP = UNDERLAY + 'ShopSupplyShopUI(Clone)/'
RESOURCE = SHOP + 'bg/resList/res(Clone)/'
REFRESH_TEXT = ('Would you like to spend Guild Tokens <color=#92fc63>50</color>'
                '<icon name=guildicon w=0.7 h=0.7/> to refresh the shop lineup?')


class AmbiguousGuildOffer(SemanticGateClosed):
    """The offer is still on the shelf, but no unique confirmation can be bound."""


def _require(ok, detail):
    if not ok:
        raise SemanticGateClosed('Guild shop ' + detail)


def _center(bounds):
    return Point((bounds.left + bounds.right) / 2, (bounds.top + bounds.bottom) / 2)


def _one(values, path, owner=None):
    # Unity clones share paths. The semantic label's centre and the entire
    # icon must belong to the same, unique Button. Never pick the nearest.
    matches = [v for v in values if v.path == path and v.active_in_hierarchy
               and (owner is None or v.bounds and owner.bounds.contains(_center(v.bounds)))]
    _require(len(matches) == 1 and matches[0].bounds and matches[0].active_and_enabled
             and not getattr(matches[0], 'truncated', False), 'control or label is incomplete: ' + path)
    return matches[0]


def _choice_labels(ui, cards, icons):
    """Join clipped scrolling titles to their own cards, independent of enumeration order."""
    paths = {card.path + '/name_bg' for card in cards}
    masks = [v for v in ui.images if v.active_in_hierarchy and v.path in paths]
    text_paths = {path + '/Text' for path in paths}
    labels = [t for t in ui.texts if t.active_in_hierarchy and t.path in text_paths]
    _require(len(labels) == len(cards) and all(t.active_and_enabled and not t.truncated and t.bounds
                                              for t in labels), 'choice titles are incomplete')
    if not masks:
        # Older projections only expose the Text, with its centre inside
        # the owning Button. Do not infer scroll offsets without name_bg.
        result = tuple(_one(labels, card.path + '/name_bg/Text', card) for card in cards)
        _require(len(set(map(id, result))) == len(cards), 'choice titles share one control')
        return result
    _require(len(masks) == len(cards), 'choice name panels are incomplete')
    candidates = []
    for card, icon in zip(cards, icons):
        mask = _one(masks, card.path + '/name_bg', card)
        area = mask.bounds
        _require(mask.sprite == 'name_bg' and card.bounds.contains(Point(area.left, area.top))
                 and card.bounds.contains(Point(area.right, area.bottom))
                 and icon.bounds.bottom <= area.top and area.left <= icon.bounds.left
                 and area.right >= icon.bounds.right, 'choice name panel does not own its icon')
        # The long EN Text slides within a fixed name_bg. Its vertical
        # span matches that panel and its horizontal span must cover the
        # entire icon width. A long title can cover two adjacent icons.
        candidates.append({i for i, title in enumerate(labels)
                           if title.path == mask.path + '/Text'
                           and (title.bounds.top, title.bounds.bottom) == (area.top, area.bottom)
                           and title.bounds.left <= icon.bounds.left and title.bounds.right >= icon.bounds.right})
    # There are at most six catalogue options. Require exactly one bijection
    # before reading names or comparing to the configured choice.
    orders = (p for p in permutations(range(len(labels)))
              if all(index in options for index, options in zip(p, candidates)))
    order = next(orders, None)
    _require(order is not None and next(orders, None) is None, 'choice title ownership is ambiguous')
    return tuple(labels[i] for i in order)


# guild_store products. Each parent and option has an icon prefix and
# localized names. The four Tech Packs share sprites, so match the complete
# name within the same Button as the icon, even if the order changes.
CN = 'com.bilibili.azurlane'
_PRODUCTS = {
    'Plate': ('5401', '强化部件', 'Gear Part', {
        'general': ('1700', '通用部件', 'General Part'),
        'gun': ('1701', '主炮部件', 'Main Gun Part'),
        'torpedo': ('1702', '鱼雷部件', 'Torpedo Part'),
        'antiair': ('1703', '防空炮部件', 'Anti-Air Gun Part'),
        'plane': ('1704', '舰载机部件', 'Aircraft Part'),
    }),
    'Book': ('5400', '舰艇教材', 'Skill Book', {
        'red': ('1600', '舰艇攻击教材', 'Offensive Skill Book'),
        'blue': ('1601', '舰艇防御教材', 'Defensive Skill Book'),
        'yellow': ('1602', '舰艇辅助教材', 'Support Skill Book'),
    }),
    'Retrofit': ('5403', '改造图纸', 'Retrofit Blueprint', {
        'dd': ('1800', '驱逐改造图纸', 'Destroyer Retrofit Blueprint'),
        'cl': ('1801', '巡洋改造图纸', 'Cruiser Retrofit Blueprint'),
        'bb': ('1802', '战列改造图纸', 'Battleship Retrofit Blueprint'),
        'cv': ('1803', '航母改造图纸', 'Carrier Retrofit Blueprint'),
    }),
    'Box': ('3000', '科技箱', 'Tech Pack', {
        'eagle': ('3000', '克洛希德科技箱', 'Eagle Tech Pack'),
        'royal': ('3000', '威斯克科技箱', 'Royal Tech Pack'),
        'sakura': ('3000', '藏王重工科技箱', 'Sakura Tech Pack'),
        'ironblood': ('3000', '伯鲁克科技箱', 'Iron Blood Tech Pack'),
    }),
}
_LABELS = {
    CN: ('补给商店', '舰队', '请选择想要兑换的商品：', '可兑换上限', '确 定', '消耗'),
    EN: ('Supply', 'Guild', 'Select an item to exchange for：', 'Stock', 'Confirm', 'Cost'),
}


def _localized(package, tier, prefix, chinese, english):
    _require(package in _LABELS, 'unrecognized client')
    label = f'{chinese}T{tier}' if package == CN else f'T{tier} {english}'
    return label, prefix + tier


# guild_store 1..6 and 301..303. Resolve by both names and sprites.
# Prices and availability come exclusively from the visible live offer.
_FIXED = {
    'Chip': ('15008', '心智单元', 'Cognitive Chips', 50),
    'CatT1': ('20011', '喵箱R型', 'Rare Cat Box', 1),
    'CatT2': ('20012', '喵箱SR型', 'Elite Cat Box', 1),
    'CatT3': ('20013', '喵箱SSR型', 'Super Rare Cat Box', 1),
    'FoodT5': ('huangjialiaoli', '皇家料理', 'Royal Gourmet', 1),
    'FoodT6': ('manhanquanxi', '满汉全席', 'Full Course', 1),
}
_BLUEPRINTS = {
    'PR1': ('蓝图・一期', 'Blueprint - Series 1', {
        'neptune': ('42001', '海王星', 'Neptune'),
        'monarch': ('42002', '君主', 'Monarch'),
        'ibuki': ('42003', '伊吹', 'Ibuki'),
        'izumo': ('42004', '出云', 'Izumo'),
        'roon': ('42005', '罗恩', 'Roon'),
        'saintlouis': ('42006', '路易九世', 'Saint Louis'),
    }),
    'PR2': ('蓝图・二期', 'Blueprint - Series 2', {
        'seattle': ('42011', '西雅图', 'Seattle'),
        'georgia': ('42012', '佐治亚', 'Georgia'),
        'kitakaze': ('42013', '北风', 'Kitakaze'),
        'gascogne': ('42016', '加斯科涅', 'Gascogne'),
    }),
    'PR3': ('蓝图・三期', 'Blueprint - Series 3', {
        'cheshire': ('42021', '柴郡', 'Cheshire'),
        'mainz': ('42023', '美因茨', 'Mainz'),
        'odin': ('42024', '奥丁', 'Odin'),
        'champagne': ('42025', '香槟', 'Champagne'),
    }),
}
_CN_NAMES = {
    '峦': '伊吹', '侌': '出云', '艾伯塔': '罗恩', '苝': '北风', '米兹': '美因茨', '沃登': '奥丁',
}


def _option_title(label, item, package):
    if package == CN and item.canonical_name == 'PR' and label.startswith('蓝图：'):
        name = label[len('蓝图：'):]
        return '蓝图：' + _CN_NAMES.get(name, name)
    return label


def guild_item_name(name, sprite, package):
    if package not in _LABELS:
        return None
    for key, (icon, cn, en, _) in _FIXED.items():
        if icon == sprite and name == (cn if package == CN else en):
            return key
    if sprite == '52001' and any(name == (cn if package == CN else en)
                                 for cn, en, _ in _BLUEPRINTS.values()):
        return 'PR'
    return None


def guild_fixed_offer(item, package):
    name = guild_item_name(item.display_name, item.icon_sprite, package)
    return (item.cost == 'GuildCoins' and name in _FIXED and name == item.canonical_name
            and item.amount == _FIXED[name][3] and item.remaining == item.total == 1
            and item.price > 0)


def guild_choice_field(item, package=EN):
    if (item.canonical_name == 'PR' and item.icon_sprite == '52001'
            and package in _LABELS and item.cost == 'GuildCoins'):
        return next((key for key, (cn, en, _) in _BLUEPRINTS.items()
                     if item.display_name == (cn if package == CN else en)), None)
    match = re.fullmatch(r'([A-Za-z]+)T([1-4])', item.canonical_name)
    if match and match[1] in _PRODUCTS and package in _LABELS:
        family, tier = match.groups()
        if (item.display_name, item.icon_sprite) == _localized(package, tier, *_PRODUCTS[family][:3]):
            return f'{family.upper()}_T{tier}'
    return None


def _choice_catalogue(item, package):
    field = guild_choice_field(item, package)
    _require(field is not None, 'choice product changed')
    if field in _BLUEPRINTS:
        result = {}
        for key, (icon, cn, en) in _BLUEPRINTS[field][2].items():
            # The English Cheshire label has an en dash in item_data_statistics.
            title = 'Blueprint – Cheshire' if key == 'cheshire' else 'Blueprint - ' + en
            result[key] = ('蓝图：' + cn if package == CN else title, icon)
        return result
    family, tier = item.canonical_name.rsplit('T', 1)
    return {key: _localized(package, tier, *variant) for key, variant in _PRODUCTS[family][3].items()}


@dataclass(frozen=True)
class GuildChoice:
    generation: int
    target: ButtonState
    confirm: ButtonState
    cost: int
    cost_icon: str
    count: int | None
    add: ImageState | None


@dataclass(frozen=True)
class GuildRefresh:
    generation: int
    confirm: ButtonState
    balance: int
    resources: tuple[int, int]
    offers: tuple


@dataclass(frozen=True)
class GuildFixedOpening:
    """Short-lived evidence for the exact card that produced a Guild-only prompt."""

    receipt: ActionReceipt
    pid: int
    package: str
    scene: int
    stamp: int
    inputs: int
    card_id: int
    offers: tuple
    balance: int
    resources: tuple[int, int]


@dataclass(frozen=True)
class GuildFixedQuote:
    generation: int
    stamp: int | None
    resources: tuple[int, int]
    confirm: ButtonState
    kind: str


# guild_shop_exchange_tip is intentionally different from a refresh, a
# general item purchase, and a choose-one GuildShopPurchaseMsgUI.
_EXCHANGE_TEXT = {
    EN: 'Would you like to exchange for this item?',
    CN: '确认兑换该商品',
}


class GuildShopOracle:
    def guild_shop_choice(self, item, choice, balance):
        state, ui = self._coherent_image_input_states()
        package = self.fingerprint.package
        _require(package in _LABELS and state.generation == ui.generation and not ui.skipped_count
                 and not ui.image_truncated and ui.snapshot.get('text_truncated') is False
                 and ui.snapshot.get('toggle_truncated') is False
                 and self._munitions_page_visible_from_states(state, ui)
                 and not self._blocking_rules(state, 'shop/guild/choose'), 'chooser frame is incomplete or covered')
        nav, tab, title, limit, confirm_text, price_label = _LABELS[package]
        _require(item.cost == 'GuildCoins' and item.price > 0 and item.amount == 1
                 and item.remaining and 0 < item.remaining <= item.total and balance >= item.price,
                 'offer, stock or funds are invalid')
        current = self._general_shop_cards(state, ui)
        _require(self._same_shop_offer(current[item.index], item), 'offer changed during selection')
        _require(_one(ui.texts, UNDERLAY + 'buttonList/shop1List/supplyShop/shop2List/supplyShop/selected/name').text == nav
                 and _one(ui.texts, SHOP + 'toggleGroup/Toggle(Clone)/selected/Label').text == tab
                 and _one(ui.images, RESOURCE + 'icon').sprite == 'guildIcon'
                 and _one(ui.texts, RESOURCE + 'Text').text == str(balance), 'balance or tab changed')
        _require(_one(ui.texts, PANEL + 'got/top/title').text == title
                 and _one(ui.texts, PANEL + 'got/top/exchange/label').text == limit,
                 'unexpected stock panel')
        # The unconfirmed selector subtracts the proposed quantity from
        # Stock. Both numerator and denominator start at the *remaining*
        # quantity, even when the card says Limit:4/5. The underlying offer
        # must retain its original stock and price.
        stock = _one(ui.texts, PANEL + 'got/top/exchange/Text').text
        catalogue = _choice_catalogue(item, package)
        cards = [b for b in state.buttons if b.path in (LIST + 'tpl', LIST + 'tpl(Clone)')
                 and b.active_in_hierarchy]
        _require(choice in catalogue and len(cards) == len(catalogue), 'secondary choice is unavailable')
        icons = []
        for button in cards:
            _require(button.bounds and button.active_and_enabled and button.interactable
                     and button.raycast_top is not False and button.point and button.bounds.contains(button.point)
                     and sum(bool(c.bounds and c.bounds.contains(button.point)) for c in cards) == 1,
                     'secondary button is covered or ambiguous')
            path = button.path + '/item/bg/icon_bg/'
            icon = _one(ui.images, path + 'icon', button)
            count = _one(ui.texts, path + 'count', button)
            _require(count.text == '1' and button.bounds.contains(Point(icon.bounds.left, icon.bounds.top))
                     and button.bounds.contains(Point(icon.bounds.right, icon.bounds.bottom)),
                     'secondary icon or item amount changed')
            icons.append(icon)
        observed = {}
        for button, icon, label in zip(cards, icons, _choice_labels(ui, cards, icons)):
            observed[_option_title(label.text, item, package), icon.sprite] = button
        _require(set(observed) == set(catalogue.values()), 'choices do not match the item')
        confirm = _one(state.buttons, PANEL + 'confirm')
        cost = _one(ui.texts, PANEL + 'confirm/consume/Text').text
        cost_icon = _one(ui.images, PANEL + 'confirm/consume/icon').sprite
        _require(_one(ui.texts, PANEL + 'confirm/Text').text == confirm_text
                 and _one(ui.texts, PANEL + 'confirm/consume/label').text == price_label
                 and _one(ui.images, PANEL + 'confirm').sprite == 'btn_big_yellow'
                 and re.fullmatch(r'0|[1-9][0-9]*', cost), 'cost is malformed')
        target = observed[catalogue[choice]]
        markers = [i for i in ui.images if i.active_in_hierarchy and i.path.startswith(LIST)
                   and i.path.endswith('/selected')]
        counters = [t for t in ui.texts if t.active_in_hierarchy and t.path.startswith(LIST)
                    and t.path.endswith('/cnt/Text')]
        count = add = None
        if markers or counters:
            _require(len(markers) == len(counters) == 1, 'multiple or incomplete selections')
            marker = _one(ui.images, target.path + '/selected', target)
            value = _one(ui.texts, target.path + '/cnt/Text', target)
            _require(marker.sprite == 'selected' and re.fullmatch(r'0|[1-9][0-9]*', value.text),
                     'selection marker or amount changed')
            count = int(value.text)
            add = _one(ui.images, target.path + '/cnt/add', target)
            minus = _one(ui.images, target.path + '/cnt/minus', target)
            _require(add.sprite == 'add' and minus.sprite == 'minus'
                     and add.raycast_target and add.raycast_top is not False
                     and add.bounds.left > minus.bounds.right and count <= item.remaining,
                     'amount controls or quantity are invalid')
        # The client may change the foreground color at zero. The tagged
        # numerator and denominator must still exactly reconcile the cart.
        left = item.remaining - (count or 0)
        color = '92FC63FF' if left else '[0-9A-Fa-f]{8}'
        _require(re.fullmatch(f'<color=#{color}>{left}</color>/{item.remaining}', stock),
                 'stock does not match the proposed amount')
        return GuildChoice(state.generation, target, confirm, int(cost), cost_icon, count, add)

    def _guild_shop_input(self, button, generation, semantic_id):
        point = button.point
        _require(button.active_in_hierarchy and button.active_and_enabled and button.interactable
                 and button.raycast_top is not False and point and button.bounds and button.bounds.contains(point)
                 and 0 <= round(point.x) < self.fingerprint.width and 0 <= round(point.y) < self.fingerprint.height
                 and self._foreground_component() == self.fingerprint.component, 'control is unavailable')
        self._tap(round(point.x), round(point.y))
        return ActionReceipt(semantic_id, generation, point, button.bounds, button.path)

    def choose_guild_shop_item(self, item, choice, balance, opened, initial):
        modal = self.guild_shop_choice(item, choice, balance)
        _require(modal.generation > initial.generation > opened.generation
                 and modal.cost == initial.cost == 0 and modal.cost_icon == initial.cost_icon == 'res3'
                 and initial.count is None and modal.count is None
                 and initial.target.bounds == modal.target.bounds and initial.target.path == modal.target.path
                 and initial.target.raw.get('instance_id') == modal.target.raw.get('instance_id')
                 and opened.semantic_id == f'shop/item/{item.index}/{item.canonical_name}',
                 'chooser is not a fresh, empty selection')
        return self._guild_shop_input(modal.target, modal.generation, 'shop/guild/choose')

    def add_guild_shop_unit(self, item, choice, balance, selected):
        modal = self.guild_shop_choice(item, choice, balance)
        state = self.read_state()
        _require(state.generation == modal.generation > selected.generation
                 and selected.semantic_id == 'shop/guild/choose'
                 and modal.target.path == selected.path and modal.target.bounds == selected.bounds
                 and modal.count == 0 and modal.cost == 0 and modal.cost_icon == 'res3'
                 and modal.add is not None, 'selection or initial cost changed')
        return self._click_exact_image(state, modal.add, 'shop/guild/add')

    def increment_guild_shop_item(self, item, choice, balance, added, previous):
        """One more unit on the same selected item, before any debit."""
        count = previous.count
        _require(type(count) is int and 0 < count < item.remaining
                 and item.price * (count + 1) <= balance and previous.cost == count * item.price
                 and previous.cost_icon == 'res3', 'quantity exceeds the offer or balance')
        modal, _ = self.guild_shop_quote(item, choice, balance, added, count)
        _require(modal.generation > previous.generation > added.generation
                 and self._same_guild_controls(previous, modal), 'quantity controls changed')
        return self._click_exact_image(self.read_state(), modal.add, 'shop/guild/add')

    @staticmethod
    def _same_guild_controls(before, after):
        return all(a.path == b.path and a.bounds == b.bounds
                   and a.raw.get('instance_id') == b.raw.get('instance_id')
                   for a, b in ((before.target, after.target), (before.confirm, after.confirm)))

    @staticmethod
    def _other_balances(ui, root):
        values = tuple(_one(ui.texts, root + 'buttonList/top/resources/' + key + '/Text').text
                       for key in ('gem', 'gold'))
        _require(all(re.fullmatch('[0-9]+', v) for v in values), 'resource amount is malformed')
        return tuple(map(int, values))

    def guild_shop_quote(self, item, choice, balance, added, quantity=1):
        """Prove the dedicated Guild-only modal and the underlying quote together."""
        modal = self.guild_shop_choice(item, choice, balance)
        state, ui = self.read_state(), self.read_ui_state()
        _require(state.generation == ui.generation == modal.generation > added.generation
                 and type(quantity) is int and 0 < quantity <= item.remaining
                 and added.semantic_id == 'shop/guild/add' and modal.count == quantity
                 and modal.add and modal.add.path == added.path and modal.add.bounds == added.bounds
                 and modal.cost_icon == 'res3' and modal.cost == quantity * item.price <= balance
                 and all(c.cost == 'GuildCoins' for c in self._general_shop_cards(state, ui)),
                 'quote changed before confirmation')
        # res3 is also displayed at zero. It is a UI landmark, not a currency
        # ID. Currency is proven by the Guild-only owner, resource and cards.
        _require(not self._blocking_rules(state, 'shop/guild/confirm')
                 and all(b.path == PANEL[:-1] or b.path in (PANEL + 'confirm', PANEL + 'got',
                                                           LIST + 'tpl', LIST + 'tpl(Clone)')
                         for b in state.buttons if b.active_in_hierarchy and b.path.startswith(ROOT)),
                 'other controls cover confirmation')
        confirm = _one(ui.images, PANEL + 'confirm')
        _require(confirm.bounds == modal.confirm.bounds and confirm.raycast_target
                 and confirm.raycast_top is not False and modal.confirm.interactable
                 and modal.confirm.raycast_top is not False, 'confirmation is covered')
        return modal, self._other_balances(ui, UNDERLAY)

    def confirm_guild_shop_unit(self, item, choice, balance, added, previous, quantity=1):
        modal, resources = self.guild_shop_quote(item, choice, balance, added, quantity)
        before, old_resources = previous
        _require(modal.generation > before.generation and resources == old_resources
                 and before.count == quantity and before.cost == modal.cost
                 and before.cost_icon == modal.cost_icon and self._same_guild_controls(before, modal),
                 'quote is stale or controls changed')
        return self._guild_shop_input(modal.confirm, modal.generation, 'shop/guild/confirm')

    def _fixed_shelf(self, state, ui, root, balance):
        package = self.fingerprint.package
        shop = root + 'ShopSupplyShopUI(Clone)/'
        resource = shop + 'bg/resList/res(Clone)/'
        _require(package in _LABELS and state.generation == ui.generation
                 and not ui.skipped_count and not ui.image_truncated
                 and ui.snapshot.get('toggle_truncated') is False and ui.snapshot.get('text_truncated') is False
                 and self._munitions_page_visible_from_states(state, ui)
                 and _one(ui.texts, root + 'buttonList/shop1List/supplyShop/shop2List/supplyShop/selected/name').text
                 == _LABELS[package][0]
                 and _one(ui.texts, shop + 'toggleGroup/Toggle(Clone)/selected/Label').text == _LABELS[package][1]
                 and _one(ui.images, resource + 'icon').sprite == 'guildIcon'
                 and _one(ui.texts, resource + 'Text').text == str(balance), 'fixed exchange owner changed')
        cards = self._general_shop_cards(state, ui)
        _require(len(cards) == 10 and all(c.cost == 'GuildCoins' for c in cards), 'mixed Guild shelf')
        return cards, self._other_balances(ui, root)

    def open_guild_fixed(self, item, balance):
        """Capture the offer and its Unity identity before opening the one-unit dialog."""
        state, ui = self._coherent_image_input_states()
        package = self.fingerprint.package
        stamp = state.snapshot.get('snapshot_monotonic_ns')
        _require(guild_fixed_offer(item, package) and balance >= item.price
                 and type(item.index) is int and 0 <= item.index < 10
                 and self.fingerprint.expected_pid and state.snapshot.get('pid') == self.fingerprint.expected_pid
                 and type(stamp) is int and stamp > 0
                 and not any(v.active_in_hierarchy and '/Msgbox(Clone)/' in v.path for v in state.buttons)
                 and not self._blocking_rules(state, 'shop/item/' + str(item.index)),
                 'fixed offer needs a clear current shop')
        cards, resources = self._fixed_shelf(state, ui, ROOT, balance)
        _require(self._same_shop_offer(cards[item.index], item), 'fixed offer changed')
        if sum(c.icon_sprite == item.icon_sprite and c.display_name == item.display_name for c in cards) > 1:
            raise AmbiguousGuildOffer('Guild shop fixed offer is not unique')
        path = ROOT + 'ShopSupplyShopUI(Clone)/scroll/content/' + str(item.index)
        button = _one(state.buttons, path)
        card_id = button.raw.get('instance_id')
        _require(type(card_id) is int and card_id and button.bounds == item.bounds, 'fixed card changed')
        inputs = self.input_dispatch_count
        receipt = self.click_shop_item(item.index, selected=item)
        _require(receipt.generation == state.generation and receipt.path == path
                 and receipt.point == button.point and receipt.bounds == button.bounds
                 and self.input_dispatch_count == inputs + 1, 'fixed card opening changed')
        return GuildFixedOpening(receipt, self.fingerprint.expected_pid, package, state.scene_handle,
                                 stamp, inputs + 1, card_id, cards, balance, resources)

    def _fixed_exchange_prompt(self, state, ui):
        """Recognize only the Guild exchange wording and its two exact choices."""
        root = ROOT + 'Msgbox(Clone)/window/'
        package = self.fingerprint.package
        _require(package in _EXCHANGE_TEXT and state.generation == ui.generation
                 and _one(ui.texts, root + 'msg_panel/content').text == _EXCHANGE_TEXT[package]
                 and _one(ui.texts, root + 'top/bg/infomation/title').text == ('信息' if package == CN else 'Info'),
                 'unrecognized Guild exchange message')
        labels = ('兑换', '取消') if package == CN else ('Exchange', 'Cancel')
        paths = [root + f'button_container/custom_button_{i}(Clone)' for i in (1, 2)]
        controls = []
        for path, label, sprite in zip(paths, labels, ('btn_big_blue', 'btn_big_grey')):
            control = _one(state.buttons, path)
            icon = _one(ui.images, path)
            _require(control.actionable and control.raw.get('instance_id')
                     and ''.join(_one(ui.texts, path + '/pic').text.split()) == label
                     and icon.sprite == sprite and icon.bounds == control.bounds
                     and icon.raycast_target and icon.raycast_top is not False,
                     'Guild exchange buttons changed')
            controls.append(control)
        confirm, cancel = controls
        allowed = {*paths, root + 'msg_panel/content', root + 'top/btnBack', ROOT + 'Msgbox(Clone)/bg'}
        _require(not confirm.bounds.contains(cancel.point) and not cancel.bounds.contains(confirm.point)
                 and all(b.path in allowed for b in state.buttons if b.active_in_hierarchy and b.path.startswith(ROOT))
                 and all(not b.actionable or (b.path in allowed and
                         (b is confirm or not b.bounds.contains(confirm.point))) for b in state.buttons)
                 and all(t.path in {paths[0] + '/pic', paths[1] + '/pic', root + 'msg_panel/content',
                                    root + 'top/bg/infomation/title'}
                         for t in ui.texts if t.active_in_hierarchy and t.path.startswith(root))
                 and all(r.path_fragment == '/Msgbox(Clone)/'
                         for r in self._blocking_rules(state, 'shop/purchase/confirm')),
                 'fixed Guild exchange is obstructed')
        return confirm

    def inherited_guild_exchange_visible(self, state, ui):
        """Classify an orphan for native restart only. This does not select any item."""
        path = ROOT + 'Msgbox(Clone)/window/msg_panel/content'
        if not any(t.path == path and t.active_in_hierarchy and t.text == _EXCHANGE_TEXT.get(self.fingerprint.package)
                   for t in ui.texts):
            return False
        self._fixed_exchange_prompt(state, ui)
        balance = _one(ui.texts, RESOURCE + 'Text').text
        _require(re.fullmatch('[0-9]+', balance), 'missing Guild balance')
        cards, _ = self._fixed_shelf(state, ui, UNDERLAY, int(balance))
        return any(guild_fixed_offer(c, self.fingerprint.package) for c in cards)

    def _match_fixed_opening(self, state, root, cards, resources, item, balance, opening):
        stamp = state.snapshot.get('snapshot_monotonic_ns')
        _require(isinstance(opening, GuildFixedOpening), 'no matching card opening for this prompt')
        receipt = opening.receipt
        path = 'ShopSupplyShopUI(Clone)/scroll/content/' + str(item.index)
        card = _one(state.buttons, root + path)
        _require(state.snapshot.get('pid') == self.fingerprint.expected_pid == opening.pid
                 and self.fingerprint.package == opening.package and state.scene_handle == opening.scene
                 and self.input_dispatch_count == opening.inputs and resources == opening.resources
                 and type(stamp) is int and 0 < stamp - opening.stamp <= 5_000_000_000
                 and state.generation > receipt.generation
                 and receipt.semantic_id == f'shop/item/{item.index}/{item.canonical_name}'
                 and receipt.path == ROOT + path and card.raw.get('instance_id') == opening.card_id
                 and card.bounds == receipt.bounds == item.bounds and card.point == receipt.point
                 and self.guild_shop_offers_match(cards, opening.offers)
                 and self._same_shop_offer(cards[item.index], item) and balance == opening.balance,
                 'fixed item, issuing input, stock, balance or price changed')

    def guild_fixed_quote(self, item, balance, opening=None):
        """A detailed single-item dialog or a fresh, directly linked Guild exchange."""
        state, ui = self._coherent_image_input_states()
        package = self.fingerprint.package
        _require(guild_fixed_offer(item, package) and balance >= item.price > 0
                 and guild_choice_field(item, package) is None, 'fixed offer is not proven')
        roots = [root for root in (ROOT, UNDERLAY) if any(
            t.active_in_hierarchy and t.path == root + 'ShopSupplyShopUI(Clone)/bg/resList/res(Clone)/Text'
            for t in ui.texts)]
        _require(len(roots) == 1, 'fixed exchange has no unique owner')
        root = roots[0]
        cards, resources = self._fixed_shelf(state, ui, root, balance)
        button = self._single_exchange(state, ui, item, guild=True)
        if button is None or opening is not None:
            self._match_fixed_opening(state, root, cards, resources, item, balance, opening)
        kind = 'single_item_panel'
        if button is None:
            _require(root == UNDERLAY, 'unproven Guild exchange owner')
            button = self._fixed_exchange_prompt(state, ui)
            kind = 'guild_shop_exchange_tip'
        return GuildFixedQuote(state.generation, state.snapshot.get('snapshot_monotonic_ns'), resources,
                               button, kind)

    def confirm_guild_fixed(self, item, balance, previous, opening=None):
        quote = self.guild_fixed_quote(item, balance, opening)
        button, target = quote.confirm, previous.confirm
        _require(quote.generation > previous.generation and quote.kind == previous.kind
                 and (opening is None or type(previous.stamp) is int and quote.stamp > previous.stamp)
                 and quote.resources == previous.resources
                 and button.bounds == target.bounds and button.point == target.point
                 and button.path == target.path and button.raw.get('instance_id') == target.raw.get('instance_id'),
                 'fixed exchange changed before confirmation')
        return self._guild_shop_input(button, quote.generation, 'shop/purchase/confirm')

    def guild_shop_settled(self, item, balance, resources, generation, quantity=1):
        state, ui = self._coherent_image_input_states()
        if (type(quantity) is not int or not 0 < quantity <= item.remaining
                or state.generation <= generation or state.generation != ui.generation or ui.skipped_count
                or ui.image_truncated or ui.snapshot.get('toggle_truncated') is not False
                or ui.snapshot.get('text_truncated') is not False or self._blocking_rules(state, 'shop/home')
                or not self._munitions_page_visible_from_states(state, ui)):
            return False
        after = self._general_shop_cards(state, ui)[item.index]
        return (self._same_shop_offer(after, replace(item, remaining=item.remaining - quantity))
                and self.shop_currency_balance('GuildCoins') == balance - quantity * item.price
                and self._other_balances(ui, ROOT) == resources)

    def guild_shop_reward(self, item, choice, generation, quantity=1):
        if choice is None:
            _require(guild_fixed_offer(item, self.fingerprint.package) and quantity == 1,
                     'unexpected fixed reward')
            title, icon = item.display_name, item.icon_sprite
        else:
            title, icon = _choice_catalogue(item, self.fingerprint.package)[choice]
        _require(type(quantity) is int and 0 < quantity <= item.remaining, 'unexpected reward quantity')
        return self.shop_bundle_reward(item, generation, title, icon, quantity)

    def shop_bundle_reward(self, item, generation, title, icon, quantity):
        state, ui = self._coherent_image_input_states()
        panel = ROOT + 'AwardInfoUI(Clone)/items/items_scroll/content/'
        reward = panel + 'item_tpl(Clone)/bg/'
        _require(state.generation == ui.generation > generation and not ui.skipped_count
                 and not ui.image_truncated and ui.snapshot.get('toggle_truncated') is False
                 and ui.snapshot.get('text_truncated') is False and self.award_info_page_visible()
                 and self.enabled('reward/award-info/close')
                 and _option_title(_one(ui.texts, reward + 'name_mask/name').text.strip(),
                                   item, self.fingerprint.package) == title
                 and _one(ui.texts, reward + 'icon_bg/count').text == str(quantity * item.amount)
                 and _one(ui.images, reward + 'icon_bg/icon').sprite == icon
                 and sum(i.active_in_hierarchy and i.path.startswith(panel)
                         and i.path.endswith('/icon_bg/icon') for i in ui.images) == 1,
                 'reward does not match the confirmed item')
        return title

    def en_guild_refresh_quote(self):
        _require(self.fingerprint.package == EN, 'incorrect EN refresh client')
        return self.guild_refresh_quote()

    def guild_refresh_quote(self):
        """A 50-token refresh is distinct from both exchanges and ordinary Msgboxes."""
        state, ui = self._coherent_image_input_states()
        root = ROOT + 'Msgbox(Clone)/window/'
        package = self.fingerprint.package
        _require(package in _LABELS and state.generation == ui.generation
                 and not ui.skipped_count and not ui.image_truncated
                 and ui.snapshot.get('text_truncated') is False and ui.snapshot.get('toggle_truncated') is False
                 and self._munitions_page_visible_from_states(state, ui)
                 and self.shop_selected_nav_label() == '补给商店'
                 and self.shop_selected_tab_label() == '舰队'
                 and self.shop_refresh_available(), 'incorrect refresh owner')
        if package == CN:
            # The original CN reader verifies both button labels, price text
            # and currency. Use this immutable frame again for every proof.
            _require(self.shop_refresh_prompt() == ('GuildCoins', 50), 'CN refresh currency or price changed')
        else:
            _require(_one(ui.texts, root + 'msg_panel/content').text == REFRESH_TEXT,
                     'EN refresh currency or price changed')
        _require(_one(ui.texts, root + 'top/bg/infomation/title').text == ('信息' if package == CN else 'Info')
                 and _one(ui.images, RESOURCE + 'icon').sprite == 'guildIcon',
                 'refresh price, currency or message changed')
        balance = _one(ui.texts, RESOURCE + 'Text').text
        _require(re.fullmatch('[0-9]+', balance) and int(balance) >= 50, 'refresh balance is unavailable')
        paths = [root + f'button_container/custom_button_{i}(Clone)' for i in (1, 2)]
        confirm, cancel = [_one(state.buttons, path) for path in paths]
        _require(confirm.actionable and cancel.actionable
                 and (package == CN or (_one(ui.texts, paths[0] + '/pic').text == 'Confirm'
                                        and _one(ui.texts, paths[1] + '/pic').text == 'Cancel'))
                 and not confirm.bounds.contains(cancel.point) and not cancel.bounds.contains(confirm.point),
                 'refresh controls are ambiguous')
        allowed = {*paths, root + 'msg_panel/content', root + 'top/btnBack', ROOT + 'Msgbox(Clone)/bg'}
        _require(all(b.path in allowed for b in state.buttons
                     if b.active_in_hierarchy and b.path.startswith(ROOT))
                 and all(r.path_fragment == '/Msgbox(Clone)/'
                         for r in self._blocking_rules(state, 'shop/refresh/confirm')),
                 'refresh is obstructed')
        cards = self._general_shop_cards(state, ui)
        _require(all(c.cost == 'GuildCoins' for c in cards), 'refresh is not in Guild')
        return GuildRefresh(state.generation, confirm, int(balance), self._other_balances(ui, UNDERLAY), cards)

    def confirm_en_guild_refresh(self, previous):
        _require(self.fingerprint.package == EN, 'incorrect EN refresh client')
        return self.confirm_guild_refresh(previous)

    def confirm_guild_refresh(self, previous):
        quote = self.guild_refresh_quote()
        _require(quote.generation > previous.generation and quote.balance == previous.balance
                 and quote.resources == previous.resources
                 and quote.confirm.bounds == previous.confirm.bounds
                 and quote.confirm.raw.get('instance_id') == previous.confirm.raw.get('instance_id')
                 and self.guild_shop_offers_match(quote.offers, previous.offers), 'refresh quote changed')
        return self._guild_shop_input(quote.confirm, quote.generation, 'shop/refresh/confirm')

    def guild_shop_offers_match(self, current, previous):
        return len(current) == len(previous) == 10 and all(
            self._same_shop_offer(a, b) for a, b in zip(current, previous))
