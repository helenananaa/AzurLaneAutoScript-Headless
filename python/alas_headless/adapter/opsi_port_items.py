"""Present typed unified port offers to ALAS's native item selector."""

from contextlib import contextmanager
from dataclasses import dataclass

from ..oracle.errors import SemanticGateClosed


@dataclass(eq=False)
class SemanticPortItem:
    """ALAS adds group, sub_genre and tier during filter pretreatment."""

    name: str
    amount: int
    count: int
    total_count: int
    cost: str
    price: int
    semantic_index: int

    def __str__(self):
        return f'{self.name}_{self.amount}x{self.count}_{self.cost}_{self.price}'


def port_items(records):
    if records is None:
        raise SemanticGateClosed('Operation Siren port offers are unavailable')
    return [
        SemanticPortItem(
            name=record.canonical_name,
            amount=record.amount,
            count=record.remaining,
            total_count=record.total,
            cost=record.currency,
            price=record.price,
            semantic_index=record.index,
        )
        for record in records
    ]


@contextmanager
def installed_port_shop(port_shop, session):
    """Replace only the legacy image-based projection for this ALAS worker."""
    original = vars(port_shop).get('scan_all')
    code = getattr(original, '__code__', None)
    if (code is None or not callable(getattr(port_shop, '_semantic_unified_os_shop', None))
            or not {'_semantic_unified_os_shop', 'zeros', 'Item', 'Button'}.issubset(code.co_names)
            or 'synthetic' not in code.co_varnames):
        yield
        return

    def scan_all(shop):
        if getattr(shop.device, 'semantic_adapter', None) is not session or session is None:
            raise SemanticGateClosed('Operation Siren port session changed')
        return port_items(session.operation_siren_shop_items())

    port_shop.scan_all = scan_all
    try:
        yield
    finally:
        if vars(port_shop).get('scan_all') is scan_all:
            port_shop.scan_all = original
