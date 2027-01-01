"""Shop for the typed ALAS boundary."""

from __future__ import annotations

import time
from ...semantic_oracle import ActionReceipt, ObserverTransportError, SemanticGateClosed
from ...oracle.errors import SemanticInputBlocked
from .guild_shop import (
    exchange_guild_item, native_guild_choice, pending_guild_item, refresh_guild_shop, select_guild_choice,
)
from .shop_journal import ordinary_purchase
from ...oracle.en_inventory import EN
from ...oracle.guild_shop import AmbiguousGuildOffer, CN, guild_fixed_offer


class ShopAdapterPorts:
    """Shop ports on the shared adapter context."""

    def purchase_shop_item_once(
        self,
        index: int,
        expected_name: str,
        expected_cost: str,
        expected_price: int,
        *,
        guild_order=None,
    ) -> ActionReceipt:
        self._require_action_grant("shop.purchase")
        items = self.oracle.general_shop_items()
        matches = tuple(item for item in items if item.index == index)
        if len(matches) != 1:
            raise SemanticGateClosed("selected shop item is absent")
        item = matches[0]
        if (
            item.canonical_name != expected_name
            or item.cost != expected_cost
            or item.price != expected_price
        ):
            raise SemanticGateClosed("selected shop item identity changed")
        if item.canonical_name == "DefaultItem":
            raise SemanticGateClosed("unknown shop item cannot be purchased")
        if item.remaining is not None and item.remaining <= 0:
            raise SemanticGateClosed("selected shop item is sold out")
        # The single-item popup omits the currency. Do not open it if two
        # visually identical cards could charge different balances or prices.
        if any(c.index != item.index and c.display_name == item.display_name
               and c.icon_sprite == item.icon_sprite and c.amount == item.amount
               and (c.cost, c.price) != (item.cost, item.price) for c in items):
            raise SemanticInputBlocked(f"shop/item/{index}", item.generation,
                                       ("同款商品有多种价格或币种，兑换弹窗无法核实扣费，未购买",))
        if guild_order is not None and (
            item.cost != 'GuildCoins' or self._action_ledger.remaining('shop.purchase') is not None
            or not self._native_guild_shop_active() or not callable(guild_order)
        ):
            raise SemanticGateClosed('Native guild order requires the active ShopOnce task')
        purchase = native_guild_choice(self.oracle, item)
        if guild_order is not None and not item.remaining:
            from .contracts import AlasSemanticActionDeferred
            raise AlasSemanticActionDeferred('舰队商店缺少可核实的库存，未兑换')
        if guild_order is not None and purchase is None and not guild_fixed_offer(
            item, self.oracle.fingerprint.package
        ):
            from .contracts import AlasSemanticActionDeferred
            raise AlasSemanticActionDeferred('舰队商店单件商品、数量或库存无法核实，未兑换')
        fixed = pending_guild_item() if guild_order is not None and purchase is None else None
        if not purchase and not fixed and getattr(getattr(self.oracle, 'fingerprint', None), 'package', None) == EN:
            # ShopsUIMsgbox has a separate proof for Operation Siren. It
            # cannot authorise a regular English shop purchase. Leave the
            # shop navigable instead of opening a dialog we cannot settle.
            from .contracts import AlasSemanticActionDeferred
            raise AlasSemanticActionDeferred(
                f'美服商店无法核实 {item.display_name} 的 {item.cost} 兑换确认页，保留原筛选条件，未购买')
        order = None if purchase or fixed else ordinary_purchase(item)
        before_balance = self.oracle.shop_currency_balance(item.cost)
        if before_balance < item.price:
            raise SemanticGateClosed("shop currency is insufficient")
        opening = None
        try:
            reader = self._fresh_input_oracle()
            if order:
                order.prepare(reader, before_balance)
            if fixed:
                try:
                    opening = reader.open_guild_fixed(item, before_balance)
                except AmbiguousGuildOffer as exc:
                    # This exception is raised only before opening the card.
                    # Never turn a pending or uncertain debit into a deferral.
                    if fixed.pending.exists():
                        raise
                    from .contracts import AlasSemanticActionDeferred
                    raise AlasSemanticActionDeferred(
                        f'舰队商店有多格同名同图标的 {item.display_name}，无法唯一核实确认框，未购买') from exc
                opened = opening.receipt
            else:
                opened = reader.click_shop_item(index, selected=item)
            if purchase or fixed:
                self._record_direct_action('shop_once', opened)
            elif order:
                order.opened(self, opened)
        except ObserverTransportError:
            if purchase or fixed or order or self.oracle.shop_purchase_dialog_quantity(
                    item.display_name, selected=item) != 1:
                raise
        if purchase:
            return select_guild_choice(self, purchase, item, before_balance, opened, guild_order)
        if fixed:
            return exchange_guild_item(self, fixed, item, before_balance, opened, opening=opening)
        deadline = time.monotonic() + 5.0
        while True:
            try:
                quantity = self.oracle.shop_purchase_dialog_quantity(
                    item.display_name, selected=item
                )
            except SemanticGateClosed as exc:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.2)
                continue
            if quantity is not None:
                break
            if time.monotonic() >= deadline:
                raise SemanticGateClosed("shop purchase dialog did not open")
            time.sleep(0.2)
        if quantity != 1:
            raise SemanticGateClosed("shop purchase did not default to one item")
        receipt = order.submit(self) if order else self._dispatch_mutation(
            "shop.purchase",
            lambda: self._fresh_input_oracle().click_shop_purchase_confirm(item.display_name, 1, selected=item),
        )
        deadline = time.monotonic() + 30.0
        closed = False
        while time.monotonic() < deadline:
            time.sleep(.25)
            reader = self._fresh_input_oracle()
            if reader.shop_purchase_dialog_quantity(item.display_name, selected=item) is None:
                if reader.award_info_page_visible():
                    if not closed:
                        if order:
                            order.check_result_owner(reader)
                            if reader.read_state().generation <= receipt.generation:
                                continue
                            order.attempt['reward'] = reader.shop_bundle_reward(
                                item, receipt.generation, item.display_name, item.icon_sprite, 1)
                        close = reader.click_exercise_award_info_close()
                        closed = True
                        if order:
                            order.attempt['reward_close_generation'] = close.generation
                            self._record_direct_action(order.command, close)
                    continue
                try:
                    after_items = reader.general_shop_items()
                    after_balance = reader.shop_currency_balance(item.cost)
                except SemanticGateClosed:
                    if time.monotonic() >= deadline:
                        raise
                    continue
                after = next(
                    (candidate for candidate in after_items if candidate.index == index),
                    None,
                )
                if (
                    after is None
                    or after.canonical_name != item.canonical_name
                    or after.cost != item.cost
                    or after.price != item.price
                    or after_balance != before_balance - item.price
                ):
                    raise SemanticGateClosed("shop purchase postcondition changed")
                if item.remaining is not None and (
                    after.remaining != item.remaining - 1
                    or after.total != item.total
                ):
                    raise SemanticGateClosed("shop item stock did not decrease by one")
                if order:
                    order.settle(reader, after, after_balance)
                return receipt
        raise SemanticGateClosed("shop purchase confirmation did not settle")

    @staticmethod
    def _native_guild_shop_active():
        from ..task_lifecycle import current_semantic_task
        return current_semantic_task() == 'shop_once'

    def refresh_shop_once(self) -> ActionReceipt:
        """Spend one bounded grant on the exact current GuildShop refresh."""

        self._require_action_grant("shop.purchase")
        if self.oracle.shop_selected_nav_label() != "补给商店":
            raise SemanticGateClosed("shop refresh navigation changed")
        if self.oracle.shop_selected_tab_label() != "舰队":
            raise SemanticGateClosed("only GuildShop refresh is qualified")
        package = getattr(getattr(self.oracle, 'fingerprint', None), 'package', None)
        if package == EN or (package == CN and self._native_guild_shop_active()):
            return refresh_guild_shop(self)
        before_items = self.oracle.general_shop_items()
        before_balance = self.oracle.shop_currency_balance("GuildCoins")
        if not self.oracle.shop_refresh_available():
            raise SemanticGateClosed("GuildShop refresh is unavailable")
        self.oracle.click_shop_refresh()
        deadline = time.monotonic() + 5.0
        while True:
            try:
                prompt = self.oracle.shop_refresh_prompt()
            except SemanticGateClosed:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.2)
                continue
            if prompt is not None:
                break
            if time.monotonic() >= deadline:
                raise SemanticGateClosed("shop refresh prompt did not open")
            time.sleep(0.2)
        currency, price = prompt
        if currency != "GuildCoins" or price != 50:
            raise SemanticGateClosed("GuildShop refresh cost changed")
        if before_balance < price:
            raise SemanticGateClosed("GuildShop currency is insufficient")
        receipt = self._dispatch_mutation(
            "shop.purchase",
            lambda: self.oracle.click_shop_refresh_confirm(currency, price),
        )
        deadline = time.monotonic() + 30.0
        before_signature = tuple(
            (
                item.display_name,
                item.canonical_name,
                item.amount,
                item.cost,
                item.price,
                item.remaining,
                item.total,
            )
            for item in before_items
        )
        while True:
            try:
                prompt = self.oracle.shop_refresh_prompt()
            except SemanticGateClosed:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.25)
                continue
            if prompt is None:
                try:
                    after_items = self.oracle.general_shop_items()
                    after_balance = self.oracle.shop_currency_balance("GuildCoins")
                    refresh_available = self.oracle.shop_refresh_available()
                except SemanticGateClosed:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.25)
                    continue
                after_signature = tuple(
                    (
                        item.display_name,
                        item.canonical_name,
                        item.amount,
                        item.cost,
                        item.price,
                        item.remaining,
                        item.total,
                    )
                    for item in after_items
                )
                if after_balance != before_balance - price:
                    raise SemanticGateClosed("shop refresh balance did not decrease")
                if after_signature == before_signature and refresh_available:
                    raise SemanticGateClosed("shop refresh inventory did not change")
                return receipt
            if time.monotonic() >= deadline:
                raise SemanticGateClosed("shop refresh confirmation did not settle")
            time.sleep(0.25)
