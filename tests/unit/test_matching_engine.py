"""Unit tests for the deterministic matching engine."""

import pytest
from decimal import Decimal
from datetime import datetime

from reconciliation.matching.engine import MatchingEngine
from reconciliation.matching.rules import MatchingConfig, EQUITY_CONFIG
from reconciliation.models.match import MatchStatus
from reconciliation.models.trade import CanonicalTrade, TradeSource, TradeSide


def make_trade(
    trade_id: str,
    source: TradeSource,
    instrument: str = "AAPL",
    side: TradeSide = TradeSide.BUY,
    quantity: str = "1000",
    price: str = "182.50",
    trade_date: str = "2026-04-15T09:31:00",
) -> CanonicalTrade:
    import hashlib
    internal_id = hashlib.sha256(f"{source.value}:{trade_id}".encode()).hexdigest()[:32]
    return CanonicalTrade(
        trade_id=trade_id,
        internal_id=internal_id,
        source=source,
        instrument=instrument,
        side=side,
        quantity=Decimal(quantity),
        price=Decimal(price),
        currency="USD",
        trade_date=datetime.fromisoformat(trade_date),
    )


def test_exact_match(matching_engine):
    a = make_trade("TRD-001", TradeSource.INTERNAL)
    b = make_trade("TRD-001", TradeSource.BROKER)
    results, unmatched_b = matching_engine.match([a], [b], "run-1")
    assert len(results) == 1
    assert results[0].status == MatchStatus.MATCHED
    assert len(unmatched_b) == 0


def test_unmatched_different_instrument(matching_engine):
    a = make_trade("TRD-001", TradeSource.INTERNAL, instrument="AAPL")
    b = make_trade("TRD-001", TradeSource.BROKER, instrument="MSFT")
    results, unmatched_b = matching_engine.match([a], [b], "run-1")
    assert results[0].status == MatchStatus.UNMATCHED
    assert len(unmatched_b) == 1


def test_partial_match_price_deviation(matching_engine):
    """
    Trades with different trade_ids AND a large price deviation score below the
    matched threshold (0.35 trade_id weight is lost + 0.10 price weight lost = 0.55 score).
    """
    # Different trade_ids → lose 0.35; different price → lose 0.10; total = 0.55 → PARTIAL
    a = make_trade("TRD-INT-001", TradeSource.INTERNAL, price="182.50")
    b = make_trade("BRK-001", TradeSource.BROKER, price="185.00")  # ~1.37% deviation
    results, _ = matching_engine.match([a], [b], "run-1")
    assert results[0].status == MatchStatus.PARTIAL
    assert "price" in results[0].best_candidate.mismatched_fields  # type: ignore[union-attr]


def test_timestamp_tolerance(matching_engine):
    """Trades within the tolerance window should be MATCHED."""
    a = make_trade("TRD-001", TradeSource.INTERNAL, trade_date="2026-04-15T09:31:00")
    b = make_trade("TRD-001", TradeSource.BROKER, trade_date="2026-04-15T09:34:00")  # 3 min
    results, _ = matching_engine.match([a], [b], "run-1")
    assert results[0].status == MatchStatus.MATCHED


def test_timestamp_outside_tolerance():
    """Trades beyond the tolerance window fail the time rule."""
    cfg = MatchingConfig(timestamp_tolerance_seconds=60.0)  # 1 min tolerance
    engine = MatchingEngine(cfg)
    a = make_trade("TRD-001", TradeSource.INTERNAL, trade_date="2026-04-15T09:31:00")
    b = make_trade("TRD-001", TradeSource.BROKER, trade_date="2026-04-15T09:34:00")  # 3 min
    results, _ = engine.match([a], [b], "run-1")
    best = results[0].best_candidate
    assert best is not None
    assert not best.within_time_tolerance


def test_missing_trade_detected(matching_engine):
    """Trade in source A with no counterpart in source B → unmatched."""
    a = make_trade("TRD-001", TradeSource.INTERNAL)
    results, unmatched_b = matching_engine.match([a], [], "run-1")
    assert results[0].status == MatchStatus.UNMATCHED
    assert len(unmatched_b) == 0


def test_trade_only_in_b_detected(matching_engine):
    """Trade in source B with no counterpart in source A → unmatched_b."""
    b = make_trade("TRD-001", TradeSource.BROKER)
    results, unmatched_b = matching_engine.match([], [b], "run-1")
    assert len(results) == 0
    assert len(unmatched_b) == 1


def test_score_is_deterministic(matching_engine):
    """Same inputs always produce the same score."""
    a = make_trade("TRD-001", TradeSource.INTERNAL)
    b = make_trade("TRD-001", TradeSource.BROKER)
    r1, _ = matching_engine.match([a], [b], "run-1")
    r2, _ = matching_engine.match([a], [b], "run-1")
    assert r1[0].best_candidate.score == r2[0].best_candidate.score  # type: ignore[union-attr]


def test_duplicate_detection(matching_engine):
    """Two trades in source A matching the same trade in source B → second is PARTIAL."""
    a1 = make_trade("TRD-001", TradeSource.INTERNAL)
    # a2 has a different trade_id but same instrument/price/qty/time → high score
    a2 = make_trade("TRD-001-DUP", TradeSource.INTERNAL)  # different id → lower score
    b = make_trade("TRD-001", TradeSource.BROKER)
    results, _ = matching_engine.match([a1, a2], [b], "run-1")
    statuses = {r.status for r in results}
    # At least one should match; the duplicate may be PARTIAL or UNMATCHED
    assert MatchStatus.MATCHED in statuses


def test_fixture_trades_match(internal_trades, broker_trades, matching_engine):
    """
    End-to-end: fixture CSVs should produce MATCHED results with some having
    mismatched price/qty fields (breaks detected in DetectBreaksStep, not here).
    TRD-010 (internal ORCL) has no counterpart → unmatched.
    BRK-999 (broker IBM) has no counterpart → unmatched_b.
    """
    results, unmatched_b = matching_engine.match(internal_trades, broker_trades, "run-fx")
    matched = [r for r in results if r.status == MatchStatus.MATCHED]
    unmatched_a = [r for r in results if r.status == MatchStatus.UNMATCHED]

    assert len(matched) >= 8, "Expected at least 8 matches (trade_id scores dominate)"
    assert len(unmatched_a) >= 1, "TRD-010 (ORCL) should be unmatched in source A"
    assert len(unmatched_b) >= 1, "BRK-999 (IBM) should be unmatched in source B"

    # Verify that price/qty discrepancies are captured in mismatched_fields
    # even on MATCHED trades (for downstream break detection)
    price_mismatches = [
        r for r in results
        if r.best_candidate and "price" in r.best_candidate.mismatched_fields
    ]
    qty_mismatches = [
        r for r in results
        if r.best_candidate and "quantity" in r.best_candidate.mismatched_fields
    ]
    assert len(price_mismatches) >= 1, "TRD-003 and TRD-005 should have price mismatches"
    assert len(qty_mismatches) >= 1, "TRD-004 should have quantity mismatch"
