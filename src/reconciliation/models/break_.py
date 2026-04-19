from datetime import datetime, timezone
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, Field


class BreakType(StrEnum):
    PRICE_MISMATCH = "price_mismatch"
    QUANTITY_MISMATCH = "quantity_mismatch"
    MISSING_TRADE = "missing_trade"          # present in one source, absent in other
    DUPLICATE_TRADE = "duplicate_trade"
    SIDE_MISMATCH = "side_mismatch"
    INSTRUMENT_MISMATCH = "instrument_mismatch"
    SETTLEMENT_DATE_MISMATCH = "settlement_date_mismatch"


class BreakSeverity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class BreakStatus(StrEnum):
    OPEN = "OPEN"
    PENDING_REVIEW = "PENDING_REVIEW"
    AUTO_RESOLVED = "AUTO_RESOLVED"
    RESOLVED = "RESOLVED"
    OVERRIDDEN = "OVERRIDDEN"
    REJECTED = "REJECTED"


class TradeBreak(BaseModel):
    break_id: str
    break_type: BreakType
    severity: BreakSeverity
    internal_trade_id: str | None = None
    external_trade_id: str | None = None
    source_a: str
    source_b: str
    field_name: str | None = None
    value_a: str | None = None
    value_b: str | None = None
    delta: Decimal | None = None
    delta_pct: Decimal | None = None
    detected_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    workflow_run_id: str
    status: BreakStatus = BreakStatus.OPEN
    resolution_notes: str | None = None
