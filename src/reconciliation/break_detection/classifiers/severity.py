"""
Threshold-based severity classification.

Both price and quantity severity follow the same pattern: a sorted list of
(threshold, severity) pairs, evaluated from highest to lowest. The first
threshold the delta exceeds determines the severity.

Using a closure over a threshold table instead of two near-identical if-chains
means adding a new field type requires only a new table, not a new function.
"""

from decimal import Decimal

from ...models.break_ import BreakSeverity

# Each entry is (threshold, severity). Must be sorted descending by threshold.
_SeverityTable = tuple[tuple[Decimal, BreakSeverity], ...]

_PRICE_THRESHOLDS: _SeverityTable = (
    (Decimal("1.0"),  BreakSeverity.CRITICAL),  # > 1%
    (Decimal("0.10"), BreakSeverity.HIGH),       # > 0.10%
    (Decimal("0.01"), BreakSeverity.MEDIUM),     # > 0.01%
)

_QTY_THRESHOLDS: _SeverityTable = (
    (Decimal("5.0"), BreakSeverity.CRITICAL),   # > 5%
    (Decimal("1.0"), BreakSeverity.HIGH),        # > 1%
    (Decimal("0.1"), BreakSeverity.MEDIUM),      # > 0.1%
)


def classify_by_thresholds(
    delta_pct: Decimal,
    table: _SeverityTable,
) -> BreakSeverity:
    """
    Return the first severity whose threshold the delta_pct exceeds.
    Falls back to LOW if none match.
    """
    for threshold, severity in table:
        if delta_pct > threshold:
            return severity
    return BreakSeverity.LOW


# Pre-bound classifiers — import these directly rather than passing the table each time.
def price_severity(delta_pct: Decimal) -> BreakSeverity:
    return classify_by_thresholds(delta_pct, _PRICE_THRESHOLDS)


def qty_severity(delta_pct: Decimal) -> BreakSeverity:
    return classify_by_thresholds(delta_pct, _QTY_THRESHOLDS)
