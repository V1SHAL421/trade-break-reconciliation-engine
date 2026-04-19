"""Unit tests for break detection."""

import pytest
from decimal import Decimal
from datetime import datetime

from reconciliation.break_detection.detector import BreakDetector
from reconciliation.models.break_ import BreakSeverity, BreakType
from reconciliation.models.match import MatchCandidate, MatchResult, MatchStatus
from reconciliation.models.trade import CanonicalTrade, TradeSource, TradeSide


def _trade(
    trade_id: str,
    source: TradeSource,
    instrument: str = "AAPL",
    price: str = "182.50",
    quantity: str = "1000",
    side: TradeSide = TradeSide.BUY,
) -> CanonicalTrade:
    import hashlib
    iid = hashlib.sha256(f"{source.value}:{trade_id}".encode()).hexdigest()[:32]
    return CanonicalTrade(
        trade_id=trade_id,
        internal_id=iid,
        source=source,
        instrument=instrument,
        side=side,
        quantity=Decimal(quantity),
        price=Decimal(price),
        currency="USD",
        trade_date=datetime(2026, 4, 15, 9, 31),
    )


@pytest.fixture
def detector() -> BreakDetector:
    return BreakDetector()


def test_price_mismatch_detected(detector):
    a = _trade("T1", TradeSource.INTERNAL, price="182.50")
    b = _trade("T1", TradeSource.BROKER, price="190.00")   # large delta

    candidate = MatchCandidate(
        trade_id_a=a.internal_id,
        trade_id_b=b.internal_id,
        score=Decimal("0.75"),
        matched_fields=["trade_id", "instrument", "side", "trade_date", "quantity"],
        mismatched_fields=["price"],
        within_time_tolerance=True,
        within_price_tolerance=False,
        within_qty_tolerance=True,
    )
    result = MatchResult(
        trade_id=a.internal_id,
        status=MatchStatus.PARTIAL,
        best_candidate=candidate,
        workflow_run_id="run-1",
    )

    breaks = detector.detect(
        results=[result],
        trades_a=[a],
        trades_b=[b],
        unmatched_b=[],
        source_a="internal",
        source_b="broker",
        workflow_run_id="run-1",
    )

    assert len(breaks) == 1
    brk = breaks[0]
    assert brk.break_type == BreakType.PRICE_MISMATCH
    assert brk.delta is not None and brk.delta > 0


def test_missing_trade_from_source_b(detector):
    a = _trade("T1", TradeSource.INTERNAL)

    result = MatchResult(
        trade_id=a.internal_id,
        status=MatchStatus.UNMATCHED,
        workflow_run_id="run-1",
    )

    breaks = detector.detect(
        results=[result],
        trades_a=[a],
        trades_b=[],
        unmatched_b=[],
        source_a="internal",
        source_b="broker",
        workflow_run_id="run-1",
    )

    assert len(breaks) == 1
    assert breaks[0].break_type == BreakType.MISSING_TRADE
    assert breaks[0].severity == BreakSeverity.CRITICAL


def test_missing_trade_from_source_a(detector):
    b = _trade("T1", TradeSource.BROKER)

    breaks = detector.detect(
        results=[],
        trades_a=[],
        trades_b=[b],
        unmatched_b=[b],
        source_a="internal",
        source_b="broker",
        workflow_run_id="run-1",
    )

    assert len(breaks) == 1
    assert breaks[0].break_type == BreakType.MISSING_TRADE
    assert breaks[0].external_trade_id == b.internal_id


def test_critical_price_severity():
    detector = BreakDetector()
    # 1.5% delta → CRITICAL
    severity = detector._price_severity(Decimal("1.5"))
    assert severity == BreakSeverity.CRITICAL


def test_low_price_severity():
    detector = BreakDetector()
    # 0.005% delta → LOW
    severity = detector._price_severity(Decimal("0.005"))
    assert severity == BreakSeverity.LOW


def test_no_breaks_for_matched_trades(detector):
    a = _trade("T1", TradeSource.INTERNAL)
    b = _trade("T1", TradeSource.BROKER)

    candidate = MatchCandidate(
        trade_id_a=a.internal_id,
        trade_id_b=b.internal_id,
        score=Decimal("1.0"),
        matched_fields=["trade_id", "instrument", "side", "trade_date", "price", "quantity"],
        mismatched_fields=[],
        within_time_tolerance=True,
        within_price_tolerance=True,
        within_qty_tolerance=True,
    )
    result = MatchResult(
        trade_id=a.internal_id,
        status=MatchStatus.MATCHED,
        best_candidate=candidate,
        workflow_run_id="run-1",
    )

    breaks = detector.detect(
        results=[result],
        trades_a=[a],
        trades_b=[b],
        unmatched_b=[],
        source_a="internal",
        source_b="broker",
        workflow_run_id="run-1",
    )
    assert len(breaks) == 0


def test_fixture_breaks(detector, internal_trades, broker_trades, matching_engine):
    """Integration: fixture files should produce expected break types."""
    from reconciliation.models.break_ import BreakType

    results, unmatched_b = matching_engine.match(internal_trades, broker_trades, "run-detect")
    breaks = detector.detect(
        results=results,
        trades_a=internal_trades,
        trades_b=broker_trades,
        unmatched_b=unmatched_b,
        source_a="internal",
        source_b="broker",
        workflow_run_id="run-detect",
    )
    break_types = {b.break_type for b in breaks}
    assert BreakType.PRICE_MISMATCH in break_types
    assert BreakType.QUANTITY_MISMATCH in break_types
    assert BreakType.MISSING_TRADE in break_types
