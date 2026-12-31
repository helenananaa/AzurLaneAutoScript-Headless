"""Native shop accounting, independent of ALAS selection and purchase limits."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import json
from pathlib import Path
import time

from ...oracle.contracts import GeneralShopItemState
from ...oracle.errors import SemanticGateClosed
from .contracts import AlasSemanticActionDeferred

_shop = ContextVar('alas_ordinary_shop', default=None)
_UNSETTLED = '上次商店扣费未核实，请先检查商品和余额，未重复提交'


@contextmanager
def shop_receipts(directory, task):
    token = _shop.set((directory, task))
    try:
        yield
    finally:
        _shop.reset(token)


def same_journal(pending, journal):
    try:
        return pending.read_bytes() == journal
    except OSError:
        return False


def submit_purchase(adapter, pending, attempt, confirm, *, command, conflict):
    """Create the receipt before crossing the input boundary. Never resubmit here."""
    pending.parent.mkdir(parents=True, exist_ok=True)
    journal = json.dumps(attempt).encode('utf-8')
    try:
        with pending.open('xb') as handle:
            handle.write(journal)
    except FileExistsError:
        raise AlasSemanticActionDeferred(conflict) from None
    before = adapter.oracle.input_dispatch_count
    try:
        time.sleep(.15)
        receipt = adapter._dispatch_mutation('shop.purchase', lambda: confirm(adapter._fresh_input_oracle(), journal))
    except Exception as exc:
        if (adapter.oracle.input_dispatch_count == before and not getattr(exc, 'input_outcome_uncertain', False)
                and same_journal(pending, journal)):
            pending.unlink(missing_ok=True)
        raise
    attempt.update(confirm_generation=receipt.generation, capability=receipt.capability_id)
    return adapter._record_direct_action(command, receipt)


def ordinary_purchase(item):
    """Only a native task owns a durable journal. A fixture has no profile directory."""
    from ..task_lifecycle import current_semantic_task

    scope = _shop.get()
    if scope is None:
        return None
    directory, task = scope
    command = current_semantic_task()
    if command not in ('shop_once', 'shop_frequent') or task.get('command') != command:
        raise SemanticGateClosed('shop purchase does not belong to the running task')
    pending = directory / (command + '.pending.json')
    if pending.exists():
        raise AlasSemanticActionDeferred(_UNSETTLED)
    return OrdinaryPurchase(command, pending, task, item)


@dataclass
class OrdinaryPurchase:
    command: str
    pending: Path
    task: dict
    item: GeneralShopItemState
    opening: tuple | None = None
    journal: bytes | None = None
    attempt: dict | None = None

    def _balances(self, reader):
        cost = self.item.cost
        keys = ('Coins', 'Gems') if cost in ('Coins', 'Gems') else (cost,)
        return {key: reader.shop_currency_balance(key) for key in keys}

    def prepare(self, reader, balance):
        item = self.item
        self.opening = reader.ordinary_shop_opening(item)
        before = self._balances(reader)
        if before[item.cost] != balance or balance < item.price or item.price <= 0 or item.amount <= 0:
            raise SemanticGateClosed('shop balance or offer changed before opening')
        self.attempt = dict(item=item.canonical_name, display_name=item.display_name, index=item.index,
                            generation=item.generation, currency=item.cost, unit_price=item.price,
                            quantity=1, amount=item.amount, total=item.price, stock=item.remaining,
                            balance_before=balance, balances_before=before, verified=False)
        self.task.setdefault('shop_purchases', []).append(self.attempt)

    def opened(self, adapter, receipt):
        if (receipt.semantic_id != f'shop/item/{self.item.index}/{self.item.canonical_name}'
                or receipt.generation != self.opening[1] or adapter.oracle.input_dispatch_count != self.opening[2] + 1):
            raise SemanticGateClosed('shop receipt refers to a different item')
        self.attempt['open_generation'] = receipt.generation
        adapter._record_direct_action(self.command, receipt)

    def submit(self, adapter):
        item = self.item

        def confirm(reader, journal):
            self.journal = journal
            current = reader.ordinary_shop_quote(item, self.opening)
            if current != self.attempt['balances_before']:
                raise SemanticGateClosed('shop balances changed before confirmation')
            if not same_journal(self.pending, self.journal):
                raise SemanticGateClosed('shop reservation changed before confirmation')
            return reader.click_shop_purchase_confirm(item.display_name, 1, selected=item)

        try:
            return submit_purchase(adapter, self.pending, self.attempt, confirm, command=self.command,
                                   conflict=_UNSETTLED)
        finally:
            # A dispatch can be accepted even when no receipt made it back.
            self.attempt['pending'] = self.pending.exists()

    def check_result_owner(self, reader):
        state = reader.read_state()
        (pid, scene, _), _, inputs = self.opening
        closed = 'reward_close_generation' in self.attempt
        if (state.snapshot.get('pid') != pid or state.scene_handle != scene
                or reader.input_dispatch_count != inputs + 2 + int(closed)
                or not same_journal(self.pending, self.journal)):
            raise SemanticGateClosed('shop result no longer belongs to this exchange')

    def settle(self, reader, after, balance):
        self.check_result_owner(reader)
        item = self.item
        latest = self.attempt.get('reward_close_generation', self.attempt['confirm_generation'])
        if (after.generation <= latest or reader.read_state().generation != after.generation
                or (after.display_name, after.icon_sprite, after.amount) !=
                (item.display_name, item.icon_sprite, item.amount)):
            raise SemanticGateClosed('shop result is stale or belongs to another bundle')
        observed = self._balances(reader)
        expected = dict(self.attempt['balances_before'])
        expected[item.cost] -= item.price
        if observed != expected or observed[item.cost] != balance or not same_journal(self.pending, self.journal):
            raise SemanticGateClosed('shop debit or pending receipt changed')
        self.pending.unlink()
        self.attempt.update(verified=True, pending=False, after_generation=after.generation,
                            stock_after=after.remaining, balance_after=balance, balances_after=observed)
