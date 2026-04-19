from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class StepStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    RETRYING = "retrying"
    SKIPPED = "skipped"


class WorkflowStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class WorkflowStep(BaseModel):
    step_name: str
    status: StepStatus = StepStatus.PENDING
    started_at: datetime | None = None
    completed_at: datetime | None = None
    attempt_count: int = 0
    max_attempts: int = 3
    error_message: str | None = None
    output_summary: dict[str, Any] | None = None


class WorkflowRun(BaseModel):
    run_id: str
    triggered_by: str             # "scheduled" | "api" | "manual"
    source_a: str
    source_b: str
    status: WorkflowStatus = WorkflowStatus.PENDING
    steps: list[WorkflowStep] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    completed_at: datetime | None = None
    idempotency_key: str          # hash(source_a, source_b, date_range) — prevents re-runs
    trade_count_a: int = 0
    trade_count_b: int = 0
    matched_count: int = 0
    break_count: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)
