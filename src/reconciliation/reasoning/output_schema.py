"""
Pydantic schema that mirrors the JSON structure we demand from the LLM.
Used for validation after parsing the model's text response.
"""

from typing import Optional
from pydantic import BaseModel, field_validator


class SuggestedFixSchema(BaseModel):
    action: str
    target_field: Optional[str] = None
    corrected_value: Optional[str] = None
    rationale: str

    @field_validator("action")
    @classmethod
    def validate_action(cls, v: str) -> str:
        allowed = {"ACCEPT_INTERNAL", "ACCEPT_EXTERNAL", "INVESTIGATE", "CANCEL", "ESCALATE"}
        if v not in allowed:
            raise ValueError(f"action must be one of {allowed}, got {v!r}")
        return v


class AgentDecisionSchema(BaseModel):
    """
    Enforced JSON schema — Claude MUST produce this structure.
    Validated before the response is trusted.
    """

    break_id: str
    explanation: str
    root_cause_category: str
    confidence: float
    suggested_fixes: list[SuggestedFixSchema]
    requires_human_review: bool
    auto_resolvable: bool

    @field_validator("confidence")
    @classmethod
    def confidence_range(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError(f"confidence must be in [0.0, 1.0], got {v}")
        return v

    @field_validator("root_cause_category")
    @classmethod
    def validate_category(cls, v: str) -> str:
        allowed = {
            "ROUNDING_DIFFERENCE", "TIMING_LAG", "DATA_ENTRY_ERROR", "FX_CONVERSION",
            "CORPORATE_ACTION", "SETTLEMENT_NETTING", "ACCRUAL_DIFFERENCE",
            "SYSTEM_LATENCY", "UNKNOWN",
        }
        if v not in allowed:
            raise ValueError(f"root_cause_category must be one of {allowed}, got {v!r}")
        return v
