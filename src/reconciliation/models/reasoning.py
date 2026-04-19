from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


class SuggestedFix(BaseModel):
    action: str                  # ACCEPT_INTERNAL | ACCEPT_EXTERNAL | INVESTIGATE | CANCEL
    target_field: str | None = None
    corrected_value: str | None = None
    rationale: str


class AgentDecision(BaseModel):
    """
    Structured output from the LLM — enforced via JSON schema.
    No free text ever reaches this model.
    """
    break_id: str
    explanation: str             # 1–2 sentence root cause explanation
    root_cause_category: str     # one of the enumerated categories (see prompt_builder)
    confidence: Decimal          # 0.0 to 1.0
    suggested_fixes: list[SuggestedFix]
    requires_human_review: bool
    auto_resolvable: bool
    model_version: str
    reasoning_timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ReasoningRequest(BaseModel):
    break_id: str
    break_type: str
    field_name: str | None = None
    value_a: str | None = None
    value_b: str | None = None
    delta: Decimal | None = None
    delta_pct: Decimal | None = None
    context: dict[str, Any] = Field(default_factory=dict)
    workflow_run_id: str


class ReasoningResponse(BaseModel):
    request: ReasoningRequest
    decision: AgentDecision
    raw_anthropic_response_id: str
    input_tokens: int
    output_tokens: int
