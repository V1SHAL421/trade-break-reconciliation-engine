from enum import Enum
from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, Field


class ReviewAction(str, Enum):
    APPROVE = "approve"      # accept agent's suggested fix as-is
    REJECT = "reject"        # reject agent suggestion; escalate for investigation
    OVERRIDE = "override"    # human provides their own resolution value
    DEFER = "defer"          # needs more investigation; leave OPEN


class HITLReview(BaseModel):
    review_id: str
    break_id: str
    workflow_run_id: str
    agent_decision: dict[str, Any]
    assigned_to: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    status: str = "PENDING"   # PENDING | COMPLETED | EXPIRED


class HITLDecision(BaseModel):
    review_id: str
    action: ReviewAction
    reviewer_id: str
    override_value: Optional[str] = None
    notes: Optional[str] = None
    decided_at: datetime = Field(default_factory=datetime.utcnow)
