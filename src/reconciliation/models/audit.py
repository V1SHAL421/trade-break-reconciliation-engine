from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class AuditEventType(StrEnum):
    TRADE_INGESTED = "trade_ingested"
    TRADE_NORMALIZED = "trade_normalized"
    NORMALIZATION_FAILED = "normalization_failed"
    MATCH_RESULT = "match_result"
    BREAK_DETECTED = "break_detected"
    REASONING_REQUESTED = "reasoning_requested"
    REASONING_COMPLETED = "reasoning_completed"
    REASONING_FAILED = "reasoning_failed"
    HITL_CREATED = "hitl_created"
    HITL_DECIDED = "hitl_decided"
    WORKFLOW_STARTED = "workflow_started"
    WORKFLOW_STEP_STARTED = "workflow_step_started"
    WORKFLOW_STEP_COMPLETED = "workflow_step_completed"
    WORKFLOW_STEP_FAILED = "workflow_step_failed"
    WORKFLOW_COMPLETED = "workflow_completed"
    WORKFLOW_FAILED = "workflow_failed"
    AUTO_RESOLVED = "auto_resolved"
    API_REQUEST = "api_request"


class AuditEvent(BaseModel):
    event_id: str
    event_type: AuditEventType
    workflow_run_id: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    actor: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    model_version: str | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    duration_ms: int | None = None
