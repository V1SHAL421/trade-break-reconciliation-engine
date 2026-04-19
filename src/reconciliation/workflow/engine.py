"""
WorkflowEngine — orchestrates the five-step reconciliation pipeline.

Pipeline:
  1. ingest      — parse both CSV files into CanonicalTrade lists
  2. match       — deterministic scoring against all trade pairs
  3. detect_breaks — convert match results into typed TradeBreak records
  4. reason      — LLM agent explains each break (with retry on transient errors)
  5. route       — confidence-based routing to AUTO_RESOLVE or HUMAN_REVIEW

Design:
- Each step is wrapped in an audit timed_step context manager.
- Step failures update the WorkflowRun step record and re-raise as WorkflowError.
- The engine is idempotent: if a run_id already exists and is COMPLETED, it returns
  the existing result without re-running.
- Retry logic: transient step failures (up to max_attempts) are retried with
  exponential back-off. Permanent failures (StepError) abort immediately.
"""

import asyncio
import hashlib
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from ..audit.logger import AuditLogger
from ..hitl.service import HITLService
from ..models.audit import AuditEventType
from ..models.workflow import StepStatus, WorkflowRun, WorkflowStatus, WorkflowStep
from .state_store import WorkflowStateStore
from .steps.base import BaseStep, StepError, WorkflowContext
from .steps.detect_breaks import DetectBreaksStep
from .steps.ingest import IngestStep
from .steps.match import MatchStep
from .steps.reason import ReasonStep
from .steps.route import RouteStep

logger = logging.getLogger(__name__)

_RETRY_BASE_DELAY = 2.0   # seconds
_RETRY_MAX_DELAY = 30.0


class WorkflowError(Exception):
    """Raised when the workflow cannot complete."""


class WorkflowEngine:
    def __init__(
        self,
        state_store: WorkflowStateStore,
        audit_logger: AuditLogger,
        hitl_service: HITLService,
        ingest_step: IngestStep | None = None,
        match_step: MatchStep | None = None,
        detect_step: DetectBreaksStep | None = None,
        reason_step: ReasonStep | None = None,
        route_step: RouteStep | None = None,
    ) -> None:
        self._store = state_store
        self._audit = audit_logger

        # Steps are injected for testability; defaults are production-ready.
        self._steps: list[BaseStep] = [
            ingest_step or IngestStep(),
            match_step or MatchStep(),
            detect_step or DetectBreaksStep(),
            # reason_step MUST be injected — it requires a ReasoningAgent with API key.
            # If not provided, the step is skipped and all breaks go to HUMAN_REVIEW.
            route_step or RouteStep(hitl_service=hitl_service),
        ]
        if reason_step is not None:
            # Insert reason step before route step (index 3)
            self._steps.insert(3, reason_step)

    async def list_runs(self, limit: int = 50, offset: int = 0) -> list[WorkflowRun]:
        return await self._store.list_runs(limit=limit, offset=offset)

    async def get_run(self, run_id: str) -> WorkflowRun | None:
        return await self._store.get(run_id)

    async def run(
        self,
        source_a: str,
        source_b: str,
        file_a: Any,
        file_b: Any,
        triggered_by: str = "api",
        metadata: dict[str, Any] | None = None,
    ) -> WorkflowRun:
        """
        Execute the full reconciliation pipeline.

        Returns the completed WorkflowRun. Raises WorkflowError on unrecoverable failure.
        """
        idempotency_key = self._make_idempotency_key(source_a, source_b, file_a, file_b)

        # Idempotency check — don't re-run a completed workflow
        existing = await self._store.get_by_idempotency_key(idempotency_key)
        if existing and existing.status == WorkflowStatus.COMPLETED:
            logger.info(
                "workflow already completed run_id=%s idempotency_key=%s",
                existing.run_id,
                idempotency_key,
            )
            return existing

        run_id = str(uuid.uuid4())
        run = WorkflowRun(
            run_id=run_id,
            triggered_by=triggered_by,
            source_a=source_a,
            source_b=source_b,
            status=WorkflowStatus.RUNNING,
            steps=[
                WorkflowStep(step_name=step.name)
                for step in self._steps
            ],
            idempotency_key=idempotency_key,
            metadata=metadata or {},
        )
        await self._store.save(run)

        await self._audit.log(
            AuditEventType.WORKFLOW_STARTED,
            workflow_run_id=run_id,
            actor=triggered_by,
            payload={"source_a": source_a, "source_b": source_b},
        )

        ctx = WorkflowContext(
            run_id=run_id,
            source_a=source_a,
            source_b=source_b,
            file_a=file_a,
            file_b=file_b,
        )

        try:
            for step in self._steps:
                await self._run_step(step, ctx, run)
        except WorkflowError as exc:
            run.status = WorkflowStatus.FAILED
            run.completed_at = datetime.now(UTC)
            await self._store.save(run)
            await self._audit.log(
                AuditEventType.WORKFLOW_FAILED,
                workflow_run_id=run_id,
                payload={"error": str(exc)},
            )
            raise

        # Populate summary counts
        if ctx.ingestion_report_a:
            run.trade_count_a = ctx.ingestion_report_a.successful
        if ctx.ingestion_report_b:
            run.trade_count_b = ctx.ingestion_report_b.successful
        run.matched_count = sum(1 for r in ctx.match_results if r.status.value == "matched")
        run.break_count = len(ctx.breaks)

        run.status = WorkflowStatus.COMPLETED
        run.completed_at = datetime.now(UTC)
        await self._store.save(run)

        await self._audit.log(
            AuditEventType.WORKFLOW_COMPLETED,
            workflow_run_id=run_id,
            payload={
                "trade_count_a": run.trade_count_a,
                "trade_count_b": run.trade_count_b,
                "matched_count": run.matched_count,
                "break_count": run.break_count,
                "auto_resolved": len(ctx.auto_resolved_breaks),
                "human_review": len(ctx.human_review_items),
            },
        )

        logger.info(
            "workflow completed run_id=%s breaks=%d auto_resolved=%d human_review=%d",
            run_id,
            run.break_count,
            len(ctx.auto_resolved_breaks),
            len(ctx.human_review_items),
        )
        return run

    async def _run_step(
        self,
        step: BaseStep,
        ctx: WorkflowContext,
        run: WorkflowRun,
    ) -> None:
        """
        Execute a single step with retry logic and audit logging.

        StepError (permanent failure) → abort immediately.
        Other exceptions → retry up to max_attempts with exponential back-off.
        """
        step_record = self._get_step_record(run, step.name)
        step_record.status = StepStatus.RUNNING
        step_record.started_at = datetime.now(UTC)
        await self._store.save(run)

        await self._audit.log(
            AuditEventType.WORKFLOW_STEP_STARTED,
            workflow_run_id=ctx.run_id,
            payload={"step": step.name},
        )

        last_exc: Exception | None = None

        while step_record.attempt_count < step_record.max_attempts:
            step_record.attempt_count += 1
            if step_record.attempt_count > 1:
                step_record.status = StepStatus.RETRYING
                await self._store.save(run)

            try:
                await step.run(ctx)
                await self._finalise_step(
                    step_record, run, ctx.run_id, StepStatus.COMPLETED,
                    AuditEventType.WORKFLOW_STEP_COMPLETED,
                    {"step": step.name, "attempt": step_record.attempt_count},
                )
                return

            except StepError as exc:
                await self._finalise_step(
                    step_record, run, ctx.run_id, StepStatus.FAILED,
                    AuditEventType.WORKFLOW_STEP_FAILED,
                    {"step": step.name, "error": str(exc), "permanent": True},
                    error_message=str(exc),
                )
                raise WorkflowError(f"Step '{step.name}' failed permanently: {exc}") from exc

            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "step %s attempt %d/%d failed: %s",
                    step.name,
                    step_record.attempt_count,
                    step_record.max_attempts,
                    exc,
                )
                if step_record.attempt_count < step_record.max_attempts:
                    delay = min(
                        _RETRY_BASE_DELAY * (2 ** (step_record.attempt_count - 1)),
                        _RETRY_MAX_DELAY,
                    )
                    await asyncio.sleep(delay)

        await self._finalise_step(
            step_record, run, ctx.run_id, StepStatus.FAILED,
            AuditEventType.WORKFLOW_STEP_FAILED,
            {"step": step.name, "error": str(last_exc), "attempts": step_record.attempt_count},
            error_message=str(last_exc),
        )
        raise WorkflowError(
            f"Step '{step.name}' failed after {step_record.attempt_count} attempts: {last_exc}"
        ) from last_exc

    async def _finalise_step(
        self,
        step_record: WorkflowStep,
        run: WorkflowRun,
        run_id: str,
        status: StepStatus,
        event_type: AuditEventType,
        payload: dict[str, Any],
        error_message: str | None = None,
    ) -> None:
        """Stamp completed_at, persist state, and emit the audit event — in one place."""
        step_record.status = status
        step_record.completed_at = datetime.now(UTC)
        if error_message is not None:
            step_record.error_message = error_message
        await self._store.save(run)
        await self._audit.log(event_type, workflow_run_id=run_id, payload=payload)

    @staticmethod
    def _get_step_record(run: WorkflowRun, step_name: str) -> WorkflowStep:
        for step in run.steps:
            if step.step_name == step_name:
                return step
        # Step not pre-registered (e.g. reason step injected at runtime)
        new_step = WorkflowStep(step_name=step_name)
        run.steps.append(new_step)
        return new_step

    @staticmethod
    def _make_idempotency_key(
        source_a: str, source_b: str, file_a: Any, file_b: Any
    ) -> str:
        """
        Deterministic key based on source names and file content hashes.
        Prevents re-running the same reconciliation twice.
        """
        def _hash(content: Any) -> str:
            if isinstance(content, bytes):
                return hashlib.sha256(content).hexdigest()[:16]
            if isinstance(content, str):
                return hashlib.sha256(content.encode()).hexdigest()[:16]
            # Path or other — use string representation
            return hashlib.sha256(str(content).encode()).hexdigest()[:16]

        return f"{source_a}:{source_b}:{_hash(file_a)}:{_hash(file_b)}"
