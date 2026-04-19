"""Unit tests for the trade normalizer."""

import pytest
from decimal import Decimal

from reconciliation.ingestion.normalizer import TradeNormalizer
from reconciliation.models.trade import TradeSource, TradeSide


@pytest.fixture
def normalizer() -> TradeNormalizer:
    return TradeNormalizer()


def test_valid_trade_normalizes(normalizer):
    mapped = {
        "trade_id": "TRD-001",
        "instrument": "aapl",
        "side": "BUY",
        "quantity": "1000",
        "price": "182.50",
        "currency": "usd",
        "trade_date": "2026-04-15 09:31:00",
        "settlement_date": "2026-04-17",
        "counterparty": "GS-PRIME",
    }
    result = normalizer.normalize(mapped, TradeSource.INTERNAL, "run-1")
    assert result.success
    assert result.trade is not None
    assert result.trade.instrument == "AAPL"         # uppercased
    assert result.trade.currency == "USD"            # uppercased
    assert result.trade.quantity == Decimal("1000")
    assert result.trade.price == Decimal("182.50")
    assert result.trade.side == TradeSide.BUY


def test_internal_id_is_deterministic(normalizer):
    mapped = {
        "trade_id": "TRD-001",
        "instrument": "AAPL",
        "side": "BUY",
        "quantity": "1000",
        "price": "182.50",
        "currency": "USD",
        "trade_date": "2026-04-15",
    }
    r1 = normalizer.normalize(mapped, TradeSource.INTERNAL, "run-1")
    r2 = normalizer.normalize(mapped, TradeSource.INTERNAL, "run-2")
    # Same source + trade_id → same internal_id regardless of run
    assert r1.trade.internal_id == r2.trade.internal_id  # type: ignore[union-attr]


def test_missing_required_field(normalizer):
    mapped = {
        "instrument": "AAPL",
        "side": "BUY",
        "quantity": "1000",
        "price": "182.50",
        "currency": "USD",
        "trade_date": "2026-04-15",
        # trade_id missing
    }
    result = normalizer.normalize(mapped, TradeSource.INTERNAL, "run-1")
    assert not result.success
    assert any("trade_id" in e for e in result.errors)


def test_invalid_decimal_field(normalizer):
    mapped = {
        "trade_id": "TRD-001",
        "instrument": "AAPL",
        "side": "BUY",
        "quantity": "not-a-number",
        "price": "182.50",
        "currency": "USD",
        "trade_date": "2026-04-15",
    }
    result = normalizer.normalize(mapped, TradeSource.INTERNAL, "run-1")
    assert not result.success
    assert any("quantity" in e for e in result.errors)


def test_multiple_datetime_formats(normalizer):
    formats = [
        "2026-04-15T09:31:00Z",
        "2026-04-15T09:31:00",
        "2026-04-15 09:31:00",
        "2026-04-15",
        "15/04/2026",
    ]
    for fmt in formats:
        mapped = {
            "trade_id": "TRD-001",
            "instrument": "AAPL",
            "side": "BUY",
            "quantity": "100",
            "price": "100",
            "currency": "USD",
            "trade_date": fmt,
        }
        result = normalizer.normalize(mapped, TradeSource.INTERNAL, "run-1")
        assert result.success, f"failed for format: {fmt!r} errors={result.errors}"


def test_invalid_side_value(normalizer):
    mapped = {
        "trade_id": "TRD-001",
        "instrument": "AAPL",
        "side": "LONG_SHORT",
        "quantity": "100",
        "price": "100",
        "currency": "USD",
        "trade_date": "2026-04-15",
    }
    result = normalizer.normalize(mapped, TradeSource.INTERNAL, "run-1")
    assert not result.success


def test_source_differentiation_in_internal_id(normalizer):
    mapped = {
        "trade_id": "TRD-001",
        "instrument": "AAPL",
        "side": "BUY",
        "quantity": "100",
        "price": "100",
        "currency": "USD",
        "trade_date": "2026-04-15",
    }
    r_internal = normalizer.normalize(mapped, TradeSource.INTERNAL, "run-1")
    r_broker = normalizer.normalize(mapped, TradeSource.BROKER, "run-1")
    # Same trade_id from different sources → different internal_ids
    assert r_internal.trade.internal_id != r_broker.trade.internal_id  # type: ignore[union-attr]
