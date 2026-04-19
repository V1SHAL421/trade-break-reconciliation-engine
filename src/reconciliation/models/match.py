from enum import Enum
from decimal import Decimal
from typing import Optional
from pydantic import BaseModel


class MatchStatus(str, Enum):
    MATCHED = "matched"
    PARTIAL = "partial"       # matched on key fields but discrepancies on others
    UNMATCHED = "unmatched"   # no viable candidate found


class MatchCandidate(BaseModel):
    """A scored pairing between two trades — fully deterministic."""
    trade_id_a: str
    trade_id_b: str
    score: Decimal            # 0.0 to 1.0, rule-weighted
    matched_fields: list[str]
    mismatched_fields: list[str]
    within_time_tolerance: bool
    within_price_tolerance: bool
    within_qty_tolerance: bool


class MatchResult(BaseModel):
    trade_id: str
    status: MatchStatus
    best_candidate: Optional[MatchCandidate] = None
    all_candidates: list[MatchCandidate] = []
    workflow_run_id: str
