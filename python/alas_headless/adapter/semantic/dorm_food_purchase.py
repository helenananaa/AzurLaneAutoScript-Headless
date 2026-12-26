"""Record a single typed food purchase and verify the post-purchase inventory."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
from datetime import datetime
from .contracts import AlasSemanticActionDeferred

AUTH_ENV = 'ALAS_SEMANTIC_DORM_FOOD_PURCHASE_AUTHORIZATION'


_commission = ContextVar("commission_food", default=None)


@contextmanager
def commission_food(directory, task_record):
    """Bind the purchase proof to ALAS Commission recovery."""
    token = _commission.set((directory / "commission-food.json", task_record))
    try:
        yield
    finally:
        _commission.reset(token)


def food_receipt():
    scope = _commission.get()
    return scope[0] if scope else os.environ.get(AUTH_ENV)


def _save(path, record):
    try:
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    except OSError as exc:
        raise AlasSemanticActionDeferred('Dorm food authorization receipt is not writable') from exc


def purchase_food_once(proposal, stock_before, operation, dispatch_count):
    value = food_receipt()
    if not value:
        raise AlasSemanticActionDeferred(
            'Dorm food purchase awaits explicit authorization: '
            f'{proposal.quantity} x {proposal.food_name}, total={proposal.total_cost}, '
            f'currency_sprite={proposal.currency_sprite}, item_sprite={proposal.item_sprite}')
    path = Path(value)
    scope = _commission.get()
    if scope:
        _, task = scope
        if (task["command"] != "commission"
                or (task.get("food_purchase") and not task["food_purchase"]["verified"])
                or (proposal.item_sprite, proposal.currency_sprite) != ("haijungali", "oil")
                or type(proposal.quantity) is not int or proposal.quantity <= 0
                or proposal.total_cost != 50 * proposal.quantity
                or type(stock_before) is not int or stock_before < 0):
            raise AlasSemanticActionDeferred("Commission recovery quote or inventory changed")
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            try:
                previous = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise AlasSemanticActionDeferred("Cannot verify previous Commission purchase") from exc
            if not isinstance(previous, dict) or previous.get("state") not in ("confirmed", "not-dispatched", "approved"):
                raise AlasSemanticActionDeferred("Previous Commission purchase has no inventory proof")
        task["food_purchase"] = {"quantity": proposal.quantity, "oil": proposal.total_cost, "verified": False}
        task.setdefault("food_transactions", []).append(task["food_purchase"])
        record = dict(quantity=proposal.quantity, food_name=proposal.food_name, item_sprite=proposal.item_sprite,
                      currency_sprite=proposal.currency_sprite)
    else:
        # A stand-alone qualification probe has no ALAS-selected purchase.
        try:
            record = json.loads(path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError) as exc:
            raise AlasSemanticActionDeferred('Dorm food authorization receipt is unavailable') from exc
        if (record.get('state') != 'approved' or record.get('quantity') != proposal.quantity
                or record.get('food_name') != proposal.food_name
                or record.get('currency_sprite') != proposal.currency_sprite
                or record.get('item_sprite') != proposal.item_sprite
                or not isinstance(record.get('max_total_cost'), int)
                or not 0 <= proposal.total_cost <= record['max_total_cost']):
            raise AlasSemanticActionDeferred('Dorm food quote is outside the unused one-purchase authorization')
    before = dispatch_count()
    record.update(state='reserved', reserved_at=datetime.now().astimezone().isoformat(),
                  stock_before=stock_before, input_generation=proposal.generation,
                  actual_total_cost=proposal.total_cost)
    _save(path, record)
    try:
        receipt = operation()
    except Exception as exc:
        record.update(state=('not-dispatched' if scope else 'approved') if dispatch_count() == before else 'input-uncertain',
                      error=dict(type=type(exc).__name__, message=str(exc)))
        _save(path, record)
        raise
    record.update(state='dispatched', input_generation=receipt.generation,
                  input_path=receipt.path, input_point=dict(x=receipt.point.x, y=receipt.point.y))
    _save(path, record)
    return receipt


def note_food_purchase_result(feed, generation):
    """Record original ALAS' observed Feed return; do not choose or retry work."""
    value = food_receipt()
    if not value:
        return
    path = Path(value)
    try:
        record = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return
    if record.get('state') != 'dispatched' or generation <= record['input_generation']:
        return
    items = [item for item in feed.items if item.item_id == 50004]
    if len(items) == 1 and items[0].count == record['stock_before'] + record['quantity']:
        record.update(state='confirmed', post_generation=generation, stock_after=items[0].count,
                      confirmed_at=datetime.now().astimezone().isoformat(),
                      postcondition='Original ALAS observes uncovered Feed with curry inventory increased by authorized quantity')
        _save(path, record)
        scope = _commission.get()
        if scope and "food_purchase" in scope[1]:
            scope[1]["food_purchase"]["verified"] = True
