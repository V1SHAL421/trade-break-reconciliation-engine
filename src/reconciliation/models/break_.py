from enum import Enum
from decimal import Decimal
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


class BreakType(str, Enum):
    PRICE_MISMATCH = "price_mismatch"
    QUANTITY_MISMATCH = "quantity_mismatch"
    MISSING_TRADE = "missing_trade"          # present in one source, absent in other
    DUPLICATE_TRADE = "duplicate_trade"
    SIDE_MISMATCH = "side_mismatch"
    INSTRUMENT_MISMATCH = "instrument_mismatch"
    SETTLEMENT_DATE_MISMATCH = "settlement_date_mismatch"


class BreakSeverity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class BreakStatus(str, Enum):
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
    internal_trade_id: Optional[str] = None
    external_trade_id: Optional[str] = None
    source_a: str
    source_b: str
    field_name: Optional[str] = None
    value_a: Optional[str] = None
    value_b: Optional[str] = None
    delta: Optional[Decimal] = None
    delta_pct: Optional[Decimal] = None
    detected_at: datetime = Field(default_factory=datetime.utcnow)
    workflow_run_id: str
    status: BreakStatus = BreakStatus.OPEN
    resolution_notes: Optional[str] = None
