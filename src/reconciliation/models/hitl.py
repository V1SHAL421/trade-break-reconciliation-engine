from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from .break_ import BreakSeverity, BreakType


class ReviewAction(StrEnum):
    APPROVE = "approve"      # accept agent's suggested fix as-is
    REJECT = "reject"        # reject agent suggestion; escalate for investigation
    OVERRIDE = "override"    # human provides their own resolution value
    DEFER = "defer"          # needs more investigation; leave OPEN


class HITLReview(BaseModel):
    review_id: str
    break_id: str
    workflow_run_id: str
    # Typed break metadata — stored explicitly so the decide endpoint
    # doesn't have to fish through the freeform agent_decision dict.
    break_type: BreakType
    severity: BreakSeverity
    source_a: str
    source_b: str
    # Full agent decision payload for display/audit — untyped by design
    # since it may be a real AgentDecision dump or a "reasoning_skipped" stub.
    agent_decision: dict[str, Any]
    assigned_to: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    status: str = "PENDING"   # PENDING | COMPLETED | EXPIRED


class HITLDecision(BaseModel):
    review_id: str
    action: ReviewAction
    reviewer_id: str
    override_value: str | None = None
    notes: str | None = None
    decided_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
