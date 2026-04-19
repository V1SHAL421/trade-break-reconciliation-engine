from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class TradeSource(StrEnum):
    INTERNAL = "internal"      # Hedge fund's OMS
    BROKER = "broker"          # Broker confirm
    EXCHANGE = "exchange"      # Exchange feed
    CUSTODIAN = "custodian"    # Custodian record


class TradeSide(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class RawTrade(BaseModel):
    """Unvalidated trade exactly as received from source. All fields Optional."""
    source: TradeSource
    raw_payload: dict[str, Any]
    ingested_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    source_file: str | None = None


class CanonicalTrade(BaseModel):
    """Trade normalized into the system's canonical schema."""
    trade_id: str                        # source-provided identifier
    internal_id: str                     # our assigned deterministic hash(source+trade_id)
    source: TradeSource
    instrument: str                      # ISIN or ticker, normalized uppercase
    side: TradeSide
    quantity: Decimal
    price: Decimal
    currency: str                        # ISO 4217
    trade_date: datetime
    settlement_date: datetime | None = None
    counterparty: str | None = None
    trader_id: str | None = None
    venue: str | None = None
    status: str = "NEW"
    raw_payload: dict[str, Any] = Field(default_factory=dict)
    ingested_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    workflow_run_id: str | None = None

    @field_validator("instrument")
    @classmethod
    def normalize_instrument(cls, v: str) -> str:
        return v.strip().upper()

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, v: str) -> str:
        return v.strip().upper()

    @field_validator("quantity", "price")
    @classmethod
    def must_be_positive(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("quantity and price must be positive")
        return v
