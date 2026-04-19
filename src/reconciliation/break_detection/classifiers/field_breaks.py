"""
Field-level break factory registry.

Each entry maps a canonical field name to a callable with signature:
    (trade_a, trade_b, shared_kwargs) -> TradeBreak

This replaces the if/elif chain in BreakDetector._make_field_break.
Adding support for a new field type means adding one entry to the registry —
no existing code is modified (Open/Closed Principle).

The "shared_kwargs" dict carries the fields common to every break
(internal_trade_id, external_trade_id, source_a, source_b, field_name,
workflow_run_id). Each factory only needs to supply the fields that differ.
"""

import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

from ...models.break_ import BreakSeverity, BreakType, TradeBreak
from ...models.trade import CanonicalTrade
from .severity import price_severity, qty_severity

# Type alias for a field break factory function.
FieldBreakFn = Callable[[CanonicalTrade, CanonicalTrade, dict[str, Any]], TradeBreak]


def _price_break(a: CanonicalTrade, b: CanonicalTrade, shared: dict[str, Any]) -> TradeBreak:
    delta = abs(a.price - b.price)
    delta_pct = delta / max(a.price, Decimal("0.0001")) * 100
    return TradeBreak(
        break_id=str(uuid.uuid4()),
        break_type=BreakType.PRICE_MISMATCH,
        severity=price_severity(delta_pct),
        value_a=str(a.price),
        value_b=str(b.price),
        delta=delta,
        delta_pct=delta_pct,
        **shared,
    )


def _quantity_break(a: CanonicalTrade, b: CanonicalTrade, shared: dict[str, Any]) -> TradeBreak:
    delta = abs(a.quantity - b.quantity)
    delta_pct = delta / max(a.quantity, Decimal("0.0001")) * 100
    return TradeBreak(
        break_id=str(uuid.uuid4()),
        break_type=BreakType.QUANTITY_MISMATCH,
        severity=qty_severity(delta_pct),
        value_a=str(a.quantity),
        value_b=str(b.quantity),
        delta=delta,
        delta_pct=delta_pct,
        **shared,
    )


def _side_break(a: CanonicalTrade, b: CanonicalTrade, shared: dict[str, Any]) -> TradeBreak:
    return TradeBreak(
        break_id=str(uuid.uuid4()),
        break_type=BreakType.SIDE_MISMATCH,
        severity=BreakSeverity.CRITICAL,
        value_a=a.side.value,
        value_b=b.side.value,
        **shared,
    )


def _trade_date_break(
    a: CanonicalTrade, b: CanonicalTrade, shared: dict[str, Any]
) -> TradeBreak:
    delta_sec = abs((a.trade_date - b.trade_date).total_seconds())
    return TradeBreak(
        break_id=str(uuid.uuid4()),
        break_type=BreakType.SETTLEMENT_DATE_MISMATCH,
        severity=BreakSeverity.MEDIUM,
        value_a=a.trade_date.isoformat(),
        value_b=b.trade_date.isoformat(),
        delta=Decimal(str(delta_sec)),
        **shared,
    )


def _generic_break(a: CanonicalTrade, b: CanonicalTrade, shared: dict[str, Any]) -> TradeBreak:
    """Fallback for any field not explicitly registered."""
    field = shared.get("field_name", "unknown")
    return TradeBreak(
        break_id=str(uuid.uuid4()),
        break_type=BreakType.INSTRUMENT_MISMATCH,
        severity=BreakSeverity.LOW,
        value_a=str(getattr(a, field, "N/A")),
        value_b=str(getattr(b, field, "N/A")),
        **shared,
    )


# Registry: field name → factory function.
# Looked up by BreakDetector._make_field_break; falls back to _generic_break.
FIELD_BREAK_REGISTRY: dict[str, FieldBreakFn] = {
    "price": _price_break,
    "quantity": _quantity_break,
    "side": _side_break,
    "trade_date": _trade_date_break,
}
