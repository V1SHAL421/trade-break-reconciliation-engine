from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class ReviewAction(StrEnum):
    APPROVE = "approve"      # accept agent's suggested fix as-is
    REJECT = "reject"        # reject agent suggestion; escalate for investigation
    OVERRIDE = "override"    # human provides their own resolution value
    DEFER = "defer"          # needs more investigation; leave OPEN


class HITLReview(BaseModel):
    review_id: str
    break_id: str
    workflow_run_id: str
    agent_decision: dict[str, Any]
    assigned_to: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    status: str = "PENDING"   # PENDING | COMPLETED | EXPIRED


class HITLDecision(BaseModel):
    review_id: str
    action: ReviewAction
    reviewer_id: str
    override_value: str | None = None
    notes: str | None = None
    decided_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
