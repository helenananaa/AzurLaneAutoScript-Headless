"""Bind the original scheduler's GuildShop choice to a single shop task."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import json
from pathlib import Path
import time

from ...alas_guild_shop_config_contract import GUILD_SHOP_SECONDARY_CHOICES
from ...oracle.en_inventory import EN
from ...oracle.errors import SemanticGateClosed
from ...oracle.guild_shop import CN, guild_choice_field, guild_fixed_offer
from ..errors import ExpiredFrameError
from .contracts import AlasSemanticActionDeferred
from .shop_journal import same_journal, submit_purchase


_active_shop = ContextVar('alas_guild_shop', default=None)


@contextmanager
def guild_shop_scope(config, directory, task_record):
    token = _active_shop.set((config, directory, task_record))
    try:
        yield
    finally:
        _active_shop.reset(token)


@dataclass(frozen=True)
class GuildPurchase:
    choice: str | None
    pending: Path
    task: dict


def _guild_task():
    from ..task_lifecycle import current_semantic_task

    scope = _active_shop.get()
    if scope is None or current_semantic_task() != 'shop_once':
        raise AlasSemanticActionDeferred('舰队商店缺少原版任务上下文，未兑换')
    config, directory, task = scope
    pending = directory / 'guild-shop.pending.json'
    if pending.exists():
        raise AlasSemanticActionDeferred('上次舰队商店扣费未核实，请先检查库存和舰队币')
    return config, pending, task


def pending_guild_item():
    """Share the receipt with the chooser and refresh for ordinary fixed items."""
    _, pending, task = _guild_task()
    return GuildPurchase(None, pending, task)


def exchange_guild_item(adapter, purchase, item, balance, opened, *, opening=None):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        time.sleep(.2)
        reader = adapter._fresh_input_oracle()
        state = reader.read_state()
        if state.generation > opened.generation and any(
                b.active_in_hierarchy and '/Msgbox(Clone)/' in b.path for b in state.buttons):
            break
    else:
        raise SemanticGateClosed('Guild fixed exchange did not open')
    if opening is not None:
        if opening.receipt is not opened:
            raise SemanticGateClosed('Guild exchange did not originate from this input')
        # Buttons precede the end of the entry animation. No submission
        # takes place until the current dialog passes two separate reads.
        time.sleep(.25)
        reader = adapter._fresh_input_oracle()
    quote = reader.guild_fixed_quote(item, balance, opening)
    if quote.generation <= opened.generation or opened.semantic_id != f'shop/item/{item.index}/{item.canonical_name}':
        raise SemanticGateClosed('Guild item did not open from the selected offer')
    attempt = dict(item=item.canonical_name, index=item.index, choice=None, generation=opened.generation,
                   stock=item.remaining, unit_price=item.price, currency=item.cost, verified=False,
                   quantity=1, total=item.price, balance_before=balance, quote_generation=quote.generation,
                   confirmation_kind=quote.kind)
    purchase.task.setdefault('guild_shop_selections', []).append(attempt)
    receipt = _submit(adapter, purchase.pending, attempt, lambda current: current.confirm_guild_fixed(
        item, balance, quote, opening))
    return _settle(adapter, purchase, item, balance, receipt, quote.resources, attempt, 1)


def native_guild_choice(oracle, item):
    if item.cost != 'GuildCoins' or oracle.fingerprint.package not in (CN, EN):
        return None
    package = oracle.fingerprint.package
    if guild_fixed_offer(item, package):
        return None
    if package == CN and not item.canonical_name.startswith(('PlateT', 'BookT', 'RetrofitT', 'BoxT', 'PR')):
        # Keep the ordinary single-item CN exchange on its own handler.
        return None
    config, pending, task = _guild_task()
    # Match the same field as ShopClerk.shop_get_choice. Never infer a
    # variant from the filter, position or a default option.
    field = guild_choice_field(item, package)
    if not field:
        raise AlasSemanticActionDeferred(f'舰队商店尚未核实 {item.display_name} 的兑换界面，未购买')
    choice = getattr(config, 'GuildShop_' + field, None)
    if choice not in GUILD_SHOP_SECONDARY_CHOICES.get(field, ()):
        raise AlasSemanticActionDeferred(f'舰队商店缺少 ALAS 设置 {field}，未兑换')
    return GuildPurchase(choice, pending, task)


def select_guild_choice(adapter, purchase, item, balance, opened, order=None):
    deadline = time.monotonic() + 5
    while True:
        reader = adapter._fresh_input_oracle()
        state = reader.read_state()
        if state.generation > opened.generation and any(
                b.active_in_hierarchy and '/GuildShopPurchaseMsgUI(Clone)/' in b.path
                for b in state.buttons):
            break
        if time.monotonic() >= deadline:
            raise SemanticGateClosed('Guild shop selection did not open')
        time.sleep(.15)
    # The panel's Buttons mount before their child icons finish the entry
    # animation. Require two complete, advancing observations of one target.
    time.sleep(.35)
    initial = adapter._fresh_input_oracle().guild_shop_choice(item, purchase.choice, balance)
    if initial.cost or initial.generation <= opened.generation:
        raise SemanticGateClosed('Guild shop chooser is stale or already selected')
    cart = _GuildCart(adapter, purchase, item, balance, opened, initial)
    if order is not None:
        order(cart)
        if cart.receipt is None:
            raise SemanticGateClosed('ALAS did not confirm the selected guild item')
        return cart.receipt
    # A bounded validation call still requests exactly one unit.
    cart.select()
    cart.add()
    return cart.confirm(1)


class _GuildCart:
    """One live chooser. Never replay a selection, increment or confirmation."""

    def __init__(self, adapter, purchase, item, balance, opened, initial):
        self.adapter = adapter
        self.purchase = purchase
        self.item = item
        self.balance = balance
        self.opened = opened
        self.initial = self.frame = initial
        self.last = self.receipt = None
        self.attempt = None
        self.quote = None

    def select(self):
        if self.attempt is not None:
            raise SemanticGateClosed('Guild item was already selected')
        time.sleep(.15)
        self.last = self.adapter._fresh_input_oracle().choose_guild_shop_item(
            self.item, self.purchase.choice, self.balance, self.opened, self.initial)
        self.adapter._record_direct_action('shop_once', self.last)
        self.attempt = dict(
            item=self.item.canonical_name, choice=self.purchase.choice, stock=self.item.remaining,
            unit_price=self.item.price, currency=self.item.cost, generation=self.last.generation,
            increments=[], verified=False)
        self.purchase.task.setdefault('guild_shop_selections', []).append(self.attempt)
        self._observe(0)

    def _observe(self, expected):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            time.sleep(.15)
            reader = self.adapter._fresh_input_oracle()
            modal = reader.guild_shop_choice(self.item, self.purchase.choice, self.balance)
            if modal.generation <= max(self.last.generation, self.frame.generation):
                continue
            if not reader._same_guild_controls(self.initial, modal):
                raise SemanticGateClosed('Guild chooser identity changed')
            if modal.count == self.frame.count and modal.cost == self.frame.cost and modal.count != expected:
                continue  # observe a delayed update, never repeat the preceding input
            if (modal.count != expected or modal.cost != self.item.price * expected
                    or modal.cost_icon != 'res3' or modal.cost > self.balance):
                raise SemanticGateClosed('Guild chooser count or price changed unexpectedly')
            if expected:
                quote = reader.guild_shop_quote(
                    self.item, self.purchase.choice, self.balance, self.last, expected)
                if self.quote is not None and quote[1] != self.quote[1]:
                    raise SemanticGateClosed('Other balances changed during guild selection')
                self.quote = quote
            self.frame = modal
            return
        raise SemanticGateClosed('Guild shop selection did not advance')

    def add(self):
        count = self.frame.count
        if (count is None or self.receipt is not None or count >= self.item.remaining
                or (count + 1) * self.item.price > self.balance):
            raise SemanticGateClosed('Guild increment is unavailable')
        time.sleep(.15)
        reader = self.adapter._fresh_input_oracle()
        if count:
            self.last = reader.increment_guild_shop_item(
                self.item, self.purchase.choice, self.balance, self.last, self.frame)
        else:
            self.last = reader.add_guild_shop_unit(
                self.item, self.purchase.choice, self.balance, self.last)
        self.adapter._record_direct_action('shop_once', self.last)
        self._observe(count + 1)
        self.attempt['increments'].append(dict(
            generation=self.last.generation, after_generation=self.frame.generation,
            count=self.frame.count, cost=self.frame.cost))

    def confirm(self, quantity):
        if (self.receipt is not None or not self.quote or type(quantity) is not int
                or self.frame.count != quantity or len(self.attempt['increments']) != quantity):
            raise SemanticGateClosed('No matching guild quantity to confirm')
        self.receipt = _exchange(self.adapter, self.purchase, self.item, self.balance,
                                 self.last, self.quote, self.attempt, quantity)
        return self.receipt


def _submit(adapter, pending, attempt, confirm):
    return submit_purchase(adapter, pending, attempt, lambda reader, _: confirm(reader), command='shop_once',
                           conflict='舰队商店存在尚未核实的扣费，未重复提交')


def _confirm_cart(adapter, reader, purchase, item, balance, added, quote, quantity, attempt):
    """Keep one ALAS order and one debit reservation across a refused preflight."""
    before = adapter.oracle.input_dispatch_count
    state = reader.read_state()
    try:
        return reader.confirm_guild_shop_unit(item, purchase.choice, balance, added, quote, quantity)
    except ExpiredFrameError as exc:
        # The final PID/foreground check can outlive an otherwise valid frame.
        # Only that exact non-dispatch permits one new complete observation.
        # Never repeat a selection, increment, backend input or ledger dispatch.
        previous = quote[0]
        stamp = state.snapshot.get('snapshot_monotonic_ns')
        if (type(exc) is not ExpiredFrameError or getattr(exc, 'input_outcome_uncertain', False)
                or type(before) is not int or adapter.oracle.input_dispatch_count != before
                or exc.generation != state.generation or state.generation <= previous.generation
                or not reader.fingerprint.expected_pid or type(stamp) is not int or stamp <= 0
                or not all(type(b.raw.get('instance_id')) is int and b.raw['instance_id']
                           for b in (previous.target, previous.confirm))):
            raise
        journal = json.dumps(attempt).encode('utf-8')
        attempt['expired_preflight_generation'] = state.generation
        fresh = adapter._fresh_input_oracle()
        current = fresh.read_state()
        now = current.snapshot.get('snapshot_monotonic_ns')
        if (fresh is reader or fresh.fingerprint != reader.fingerprint
                or current.snapshot.get('pid') != state.snapshot.get('pid')
                or current.snapshot.get('pid') != reader.fingerprint.expected_pid
                or current.scene_handle != state.scene_handle or current.generation <= state.generation
                or type(now) is not int or now <= stamp
                or adapter.oracle.input_dispatch_count != before or not same_journal(purchase.pending, journal)):
            raise SemanticGateClosed('Guild cart changed after input lease expired') from exc
        attempt['rechecked_generation'] = current.generation
        # confirm_guild_shop_unit re-establishes the original item, price,
        # stock, selection, total, resources, controls and blockers from scratch.
        return fresh.confirm_guild_shop_unit(item, purchase.choice, balance, added, quote, quantity)


def _exchange(adapter, purchase, item, balance, added, quote, attempt, quantity):
    # The displayed stock during editing is not a purchase receipt.
    attempt.update(index=item.index, balance_before=balance, quantity=quantity, total=quantity * item.price,
                   quote_generation=quote[0].generation)
    receipt = _submit(adapter, purchase.pending, attempt, lambda reader: _confirm_cart(
        adapter, reader, purchase, item, balance, added, quote, quantity, attempt))
    return _settle(adapter, purchase, item, balance, receipt, quote[1], attempt, quantity)


def _settle(adapter, purchase, item, balance, receipt, resources, attempt, quantity):
    deadline = time.monotonic() + 20
    latest = receipt.generation
    closed = False
    while time.monotonic() < deadline:
        time.sleep(.25)
        reader = adapter._fresh_input_oracle()
        current = reader.read_state()
        if current.generation <= latest:
            continue
        if not closed and reader.award_info_page_visible():
            attempt['reward'] = reader.guild_shop_reward(item, purchase.choice, receipt.generation, quantity)
            latest = adapter._record_direct_action('shop_once', reader.click('reward/award-info/close')).generation
            closed = True
            continue
        if closed and reader.guild_shop_settled(item, balance, resources, latest, quantity):
            attempt.update(verified=True, after_generation=current.generation, stock_after=item.remaining - quantity,
                           balance_after=balance - quantity * item.price)
            purchase.pending.unlink()
            return receipt
    raise AlasSemanticActionDeferred('未核实兑换奖励、舰队币、其他货币余额及实际库存变化，已保留回执，未重复提交')


def refresh_guild_shop(adapter):
    from ...oracle.guild_shop import ROOT

    config, pending, task = _guild_task()
    if getattr(config, 'GuildShop_Refresh', None) is not True:
        raise AlasSemanticActionDeferred('当前原版 ALAS 设置未启用舰队商店刷新，未提交')
    reader = adapter._fresh_input_oracle()
    before_items = reader.general_shop_items()
    balance = reader.shop_currency_balance('GuildCoins')
    state, ui = reader._coherent_image_input_states()
    if (balance < 50 or state.generation != ui.generation or ui.skipped_count
            or ui.snapshot.get('text_truncated') is not False
            or reader._blocking_rules(state, 'shop/refresh/open')):
        raise AlasSemanticActionDeferred('舰队商店刷新入口或余额不可用，未提交')
    resources = reader._other_balances(ui, ROOT)
    opened = adapter._record_direct_action('shop_once', reader.click_shop_refresh())
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        time.sleep(.25)
        reader = adapter._fresh_input_oracle()
        state = reader.read_state()
        if (state.generation <= opened.generation or not any(
                b.active_in_hierarchy and '/Msgbox(Clone)/' in b.path for b in state.buttons)):
            continue
        quote = reader.guild_refresh_quote()
        if (quote.balance != balance or quote.resources != resources
                or not reader.guild_shop_offers_match(quote.offers, before_items)):
            raise SemanticGateClosed('Guild shop changed before refresh')
        break
    else:
        raise SemanticGateClosed('Guild shop refresh prompt did not appear')
    attempt = dict(action='refresh', currency='GuildCoins', unit_price=50, balance_before=balance,
                   quote_generation=quote.generation, verified=False)
    task.setdefault('guild_shop_refreshes', []).append(attempt)
    receipt = _submit(adapter, pending, attempt, lambda current: current.confirm_guild_refresh(quote))
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        time.sleep(.3)
        reader = adapter._fresh_input_oracle()
        state, ui = reader._coherent_image_input_states()
        if (state.generation <= receipt.generation or state.generation != ui.generation
                or ui.skipped_count or ui.snapshot.get('text_truncated') is not False
                or reader._blocking_rules(state, 'shop/home')
                or not reader._munitions_page_visible_from_states(state, ui)):
            continue
        if (reader.shop_currency_balance('GuildCoins') != balance - 50
                or reader._other_balances(ui, ROOT) != resources):
            continue
        try:
            offers = reader.general_shop_items()
        except SemanticGateClosed as exc:
            # Currency can settle while the replacement shelf is mounting.
            # Only retry the read. Keep the pending debit on every exit until
            # all balances and the complete ten-card shelf are proven.
            if str(exc) not in ("general-shop item image is absent or ambiguous",
                                "general-shop item text is absent or ambiguous"):
                raise
            continue
        if len(offers) == 10 and not reader.guild_shop_offers_match(offers, before_items):
            attempt.update(verified=True, balance_after=balance - 50, after_generation=state.generation)
            pending.unlink()
            return receipt
    raise AlasSemanticActionDeferred('舰队商店刷新后余额或货架未核实，已保留回执，未重复提交')
