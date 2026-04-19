from enum import Enum
from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, Field


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    RETRYING = "retrying"
    SKIPPED = "skipped"


class WorkflowStep(BaseModel):
    step_name: str
    status: StepStatus = StepStatus.PENDING
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    attempt_count: int = 0
    max_attempts: int = 3
    error_message: Optional[str] = None
    output_summary: Optional[dict[str, Any]] = None


class WorkflowRun(BaseModel):
    run_id: str
    triggered_by: str             # "scheduled" | "api" | "manual"
    source_a: str
    source_b: str
    status: str = "PENDING"
    steps: list[WorkflowStep] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None
    idempotency_key: str          # hash(source_a, source_b, date_range) — prevents re-runs
    trade_count_a: int = 0
    trade_count_b: int = 0
    matched_count: int = 0
    break_count: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)
