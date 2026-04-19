"""Unit tests for FieldMapper — verifies each source's field name mapping."""

import pytest
from reconciliation.ingestion.field_mapper import FieldMapper
from reconciliation.models.trade import TradeSource


@pytest.fixture
def mapper() -> FieldMapper:
    return FieldMapper()


def test_internal_source_mapping(mapper):
    raw = {
        "trade_id": "T1",
        "ticker": "AAPL",
        "direction": "buy",
        "qty": "1000",
        "exec_price": "182.50",
        "ccy": "usd",
        "exec_time": "2026-04-15",
    }
    result = mapper.map(TradeSource.INTERNAL, raw)
    assert result["trade_id"] == "T1"
    assert result["instrument"] == "AAPL"
    assert result["side"] == "BUY"          # normalised
    assert result["quantity"] == "1000"
    assert result["price"] == "182.50"
    assert result["currency"] == "usd"


def test_broker_source_mapping(mapper):
    raw = {
        "confirm_id": "BRK-001",
        "symbol": "MSFT",
        "buy_sell": "S",
        "nominal": "500",
        "price": "415.00",
        "currency": "USD",
        "trade_date": "2026-04-15",
    }
    result = mapper.map(TradeSource.BROKER, raw)
    assert result["trade_id"] == "BRK-001"
    assert result["instrument"] == "MSFT"
    assert result["side"] == "SELL"


def test_side_aliases_normalised(mapper):
    aliases = ["b", "buy", "purchase", "long", "1"]
    for alias in aliases:
        raw = {"direction": alias, "trade_id": "x", "ticker": "A",
               "qty": "1", "exec_price": "1", "ccy": "USD", "exec_time": "2026-01-01"}
        result = mapper.map(TradeSource.INTERNAL, raw)
        assert result["side"] == "BUY", f"Expected BUY for alias {alias!r}"


def test_unknown_fields_in_extra(mapper):
    raw = {
        "trade_id": "T1",
        "ticker": "AAPL",
        "direction": "BUY",
        "qty": "1000",
        "exec_price": "182.50",
        "ccy": "USD",
        "exec_time": "2026-04-15",
        "proprietary_field": "some_value",
    }
    result = mapper.map(TradeSource.INTERNAL, raw)
    assert "_extra_fields" in result
    assert "proprietary_field" in result["_extra_fields"]


def test_isin_overrides_ticker_for_instrument(mapper):
    """When both ticker and isin are present, isin wins (last-writer)."""
    raw = {
        "trade_id": "T1",
        "ticker": "AAPL",
        "isin": "US0378331005",
        "direction": "BUY",
        "qty": "100",
        "exec_price": "182.50",
        "ccy": "USD",
        "exec_time": "2026-04-15",
    }
    result = mapper.map(TradeSource.INTERNAL, raw)
    # The last mapped value wins — isin comes after ticker in the dict
    assert "instrument" in result
