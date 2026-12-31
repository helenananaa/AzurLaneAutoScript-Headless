"""Preserve the installed ALAS GuildShop loop and native quantity calculation."""

from contextlib import contextmanager
from functools import wraps
from types import FunctionType

from ..oracle.errors import SemanticGateClosed
from ..oracle.guild_shop import guild_choice_field
from .semantic.contracts import AlasSemanticActionDeferred


def _check(ok, reason):
    if not ok:
        raise SemanticGateClosed('Guild shop: ' + reason)


class _Order:
    """Typed device and stock counter for ShopClerk.shop_buy_select_execute.

    The native counter returns (left, selected, total). ALAS chooses the
    variant and quantity. Every real increment has its own before/after proof.
    """

    def __init__(self, shop, item, cart, assets):
        self.shop = shop
        self.item = item
        self.cart = cart
        self.assets = assets
        self._currency = shop._currency
        self.device = self
        self.image = cart.frame
        self.target = None
        self.quantity = None

    def shop_get_select(self, item):
        if item.group == 'pr':
            # ALAS normally probes SHOP_SELECT_PR sprites to get this
            # suffix. The full typed parent title identifies the series.
            field = guild_choice_field(self.cart.item, self.cart.adapter.oracle.fingerprint.package)
            _check(field in ('PR1', 'PR2', 'PR3'), 'unrecognized blueprint series')
            setting = getattr(self.shop.config, 'GuildShop_' + field, None)
        else:
            setting = self.shop.shop_get_choice(item)
        _check(item is self.item and self.target is None
               and self._currency == self.cart.balance and setting == self.cart.purchase.choice,
               'ALAS choice or currency changed')
        self.target = self.cart.initial.target
        return self.target

    def ocr(self, image):
        _check(image is self.image is self.cart.frame, 'stale stock observation')
        stock = self.cart.item.remaining
        count = image.count or 0
        return stock - count, count, stock

    def screenshot(self):
        # select() and add() have already captured an advancing typed frame.
        _check(self.image is not self.cart.frame, 'no new cart observation')
        self.image = self.cart.frame

    def appear(self, button, **_):
        _check(button is self.assets['SELECT_MINUS'] or button is self.assets['SELECT_PLUS'],
               'unknown quantity control')
        _check(self.image is self.cart.frame and self.image.count == 0
               and self.image.add is not None, 'quantity controls not ready')
        return True

    def ui_ensure_index(self, index, **kwargs):
        _check(self.quantity is None and type(index) is int and 0 < index <= self.cart.item.remaining
               and index * self.item.price <= self._currency
               and kwargs['next_button'] is self.assets['SELECT_PLUS']
               and kwargs['prev_button'] is self.assets['SELECT_MINUS'], 'invalid ALAS request')
        self.quantity = index
        # Use the installed UI helper including its out-of-stock callback.
        return type(self.shop).ui_ensure_index(self, index, **kwargs)

    def multi_click(self, button, n, **_):
        _check(button is self.assets['SELECT_PLUS'] and type(n) is int
               and n == self.quantity and self.image.count == 0
               and self.image is self.cart.frame, 'unexpected adjustment or retry')
        for _ in range(n):
            self.cart.add()

    def click(self, button):
        if button is self.target and self.target is not None:
            self.cart.select()
        elif button is self.assets['SHOP_BUY_CONFIRM_SELECT'] and self.image is self.cart.frame:
            self.cart.confirm(self.quantity)
        else:
            raise SemanticGateClosed('Guild shop: unexpected action or stale confirmation')


class _NativeClerk:
    """Use ShopClerk's regular loop instead of the legacy one-submit shortcut.

    Reads, filters, accounting and the stop condition stay with the installed
    clerk. Only the final shop_buy_execute port speaks to the semantic session.
    """

    # No second semantic adapter here. The ALAS hook would otherwise return
    # immediately after the first item even if there was no refresh scheduled.
    device = None

    def __init__(self, shop, session, select):
        self.shop = shop
        self.session = session
        self.select = select
        self.shop_get_items = shop.shop_get_items
        self.shop_currency = shop.shop_currency
        self.shop_get_item_to_buy = shop.shop_get_item_to_buy

    @property
    def _currency(self):
        return self.shop._currency

    def shop_buy_execute(self, item):
        if item.cost != 'GuildCoins' or self.session.action_ledger.remaining('shop.purchase') is not None:
            raise AlasSemanticActionDeferred('舰队商店货币或任务上下文不匹配，未兑换')

        result = None

        def order(cart):
            nonlocal result
            # Bind the typed counter only for this invocation, without
            # mutating the installed module, global assets or any other shop.
            port = _Order(self.shop, item, cart, self.select.__globals__)
            select = FunctionType(self.select.__code__,
                                  dict(port.assets, OCR_SHOP_SELECT_STOCK=port),
                                  self.select.__name__, self.select.__defaults__, self.select.__closure__)
            _check(select(port, item) is True, 'ALAS selection did not complete')
            result = cart

        self.session.purchase_shop_item_once(
            item.semantic_shop_index, item.name, item.cost, item.price, guild_order=order)
        # The adapter returns only after verifying reward, stock and balances.
        name = result.attempt['reward'] if result is not None else item.name
        quantity = result.attempt['quantity'] if result is not None else 1
        self.select.__globals__['logger'].info(
            f'舰队商店已核实兑换 {name} × {quantity}，共消耗 {quantity * item.price} 舰队币')


@contextmanager
def installed_guild_clerk(guild, session):
    """Adapt only the known legacy shortcut, for one native ShopOnce task."""
    buy = guild.shop_buy
    select = guild.shop_buy_select_execute
    names = set(getattr(getattr(buy, '__code__', None), 'co_names', ()))
    if 'purchase_shop_item_once' not in names:
        yield
        return
    required = {'OCR_SHOP_SELECT_STOCK', 'SHOP_BUY_CONFIRM_SELECT', 'SELECT_MINUS', 'SELECT_PLUS',
                'ui_ensure_index', 'shop_get_select'}
    if (not {'shop_get_items', 'shop_currency', 'shop_get_item_to_buy', 'shop_buy_execute'} <= names
            or not required <= set(getattr(getattr(select, '__code__', None), 'co_names', ()))):
        raise AlasSemanticActionDeferred('当前 ALAS 舰队商店的选购接口已变化，未兑换')
    previous = vars(guild).get('shop_buy')

    @wraps(buy)
    def native(shop):
        if session is None or getattr(shop.device, 'semantic_adapter', None) is not session:
            return buy(shop)
        return buy(_NativeClerk(shop, session, select))

    guild.shop_buy = native
    try:
        yield
    finally:
        if vars(guild).get('shop_buy') is native:
            if previous is None:
                del guild.shop_buy
            else:
                guild.shop_buy = previous
