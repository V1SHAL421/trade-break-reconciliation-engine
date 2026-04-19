"""
Append-only audit logger. Every significant system action produces an AuditEvent.
The DB layer is injected — in tests, pass a list-backed sink; in production, pass
a PostgreSQL-backed sink.

Design: no buffering, no batching. Each event is a synchronous (or async) INSERT.
Audit correctness is prioritised over throughput.
"""

import uuid
import time
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Optional

from ..models.audit import AuditEvent, AuditEventType
from ..models.reasoning import ReasoningRequest, ReasoningResponse

logger = logging.getLogger(__name__)


class AuditSink:
    """Abstract sink — override for PostgreSQL, in-memory, or structured-log backends."""

    async def write(self, event: AuditEvent) -> None:
        raise NotImplementedError


class InMemoryAuditSink(AuditSink):
    """Used in tests and standalone CLI runs."""

    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    async def write(self, event: AuditEvent) -> None:
        self.events.append(event)

    def query(
        self,
        event_type: Optional[AuditEventType] = None,
        workflow_run_id: Optional[str] = None,
        entity_id: Optional[str] = None,
    ) -> list[AuditEvent]:
        results = self.events
        if event_type:
            results = [e for e in results if e.event_type == event_type]
        if workflow_run_id:
            results = [e for e in results if e.workflow_run_id == workflow_run_id]
        if entity_id:
            results = [e for e in results if e.entity_id == entity_id]
        return results


class LoggingAuditSink(AuditSink):
    """Writes structured JSON to a Python logger — useful for log aggregation pipelines."""

    async def write(self, event: AuditEvent) -> None:
        logger.info(
            "audit_event",
            extra={
                "event_id": event.event_id,
                "event_type": event.event_type,
                "workflow_run_id": event.workflow_run_id,
                "entity_type": event.entity_type,
                "entity_id": event.entity_id,
                "actor": event.actor,
                "model_version": event.model_version,
                "duration_ms": event.duration_ms,
                "payload": event.payload,
                "timestamp": event.timestamp.isoformat(),
            },
        )


class CompositeAuditSink(AuditSink):
    """Fan-out to multiple sinks — e.g. DB + structured log."""

    def __init__(self, *sinks: AuditSink) -> None:
        self._sinks = sinks

    async def write(self, event: AuditEvent) -> None:
        for sink in self._sinks:
            await sink.write(event)


class AuditLogger:
    """
    Central audit logger. Inject into every service.

    All events are written synchronously within the calling coroutine — no fire-and-forget.
    If the sink raises, the exception propagates. Audit failures are NEVER silently swallowed.
    """

    def __init__(self, sink: AuditSink) -> None:
        self._sink = sink

    async def log(
        self,
        event_type: AuditEventType,
        *,
        workflow_run_id: Optional[str] = None,
        entity_type: Optional[str] = None,
        entity_id: Optional[str] = None,
        actor: str = "system",
        payload: Optional[dict[str, Any]] = None,
        model_version: Optional[str] = None,
        duration_ms: Optional[int] = None,
    ) -> AuditEvent:
        event = AuditEvent(
            event_id=str(uuid.uuid4()),
            event_type=event_type,
            workflow_run_id=workflow_run_id,
            entity_type=entity_type,
            entity_id=entity_id,
            actor=actor,
            payload=payload or {},
            model_version=model_version,
            timestamp=datetime.now(timezone.utc),
            duration_ms=duration_ms,
        )
        await self._sink.write(event)
        return event

    @asynccontextmanager
    async def timed_step(
        self,
        event_type: AuditEventType,
        *,
        workflow_run_id: Optional[str] = None,
        entity_type: Optional[str] = None,
        entity_id: Optional[str] = None,
        actor: str = "system",
        payload: Optional[dict[str, Any]] = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """
        Context manager that logs a step with automatic duration tracking.

        Usage:
            async with audit.timed_step(AuditEventType.WORKFLOW_STEP_STARTED, ...) as ctx:
                ctx["result"] = await do_work()
            # on exit, logs COMPLETED with duration_ms
        """
        ctx: dict[str, Any] = {}
        start = time.monotonic()
        try:
            yield ctx
        finally:
            duration_ms = int((time.monotonic() - start) * 1000)
            merged_payload = {**(payload or {}), **ctx}
            await self.log(
                event_type,
                workflow_run_id=workflow_run_id,
                entity_type=entity_type,
                entity_id=entity_id,
                actor=actor,
                payload=merged_payload,
                duration_ms=duration_ms,
            )

    async def log_reasoning_requested(self, request: ReasoningRequest) -> None:
        await self.log(
            AuditEventType.REASONING_REQUESTED,
            workflow_run_id=request.workflow_run_id,
            entity_type="break",
            entity_id=request.break_id,
            actor="system",
            payload={
                "break_type": request.break_type,
                "field_name": request.field_name,
                "value_a": request.value_a,
                "value_b": request.value_b,
                "delta": str(request.delta) if request.delta is not None else None,
                "delta_pct": str(request.delta_pct) if request.delta_pct is not None else None,
            },
        )

    async def log_reasoning_completed(self, response: ReasoningResponse) -> None:
        await self.log(
            AuditEventType.REASONING_COMPLETED,
            workflow_run_id=response.request.workflow_run_id,
            entity_type="break",
            entity_id=response.request.break_id,
            actor=f"agent:{response.decision.model_version}",
            model_version=response.decision.model_version,
            payload={
                "break_id": response.decision.break_id,
                "confidence": str(response.decision.confidence),
                "root_cause_category": response.decision.root_cause_category,
                "requires_human_review": response.decision.requires_human_review,
                "auto_resolvable": response.decision.auto_resolvable,
                "input_tokens": response.input_tokens,
                "output_tokens": response.output_tokens,
                "anthropic_response_id": response.raw_anthropic_response_id,
            },
        )
