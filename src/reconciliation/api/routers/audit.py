"""
GET /audit — query audit events (in-memory only; production would query PostgreSQL).
"""

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from ..dependencies import AuditLoggerDep
from ...audit.logger import InMemoryAuditSink
from ...models.audit import AuditEvent, AuditEventType

router = APIRouter(prefix="/audit", tags=["audit"])


class AuditListResponse(BaseModel):
    events: list[AuditEvent]
    total: int


@router.get(
    "",
    response_model=AuditListResponse,
    summary="Query audit events",
)
async def list_audit_events(
    audit: AuditLoggerDep,
    event_type: AuditEventType | None = None,
    workflow_run_id: str | None = None,
    entity_id: str | None = None,
) -> AuditListResponse:
    # Only works when the sink is InMemoryAuditSink
    sink = getattr(audit, "_sink", None)
    if not isinstance(sink, InMemoryAuditSink):
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="Audit query is only available with the in-memory sink.",
        )
    events = sink.query(
        event_type=event_type,
        workflow_run_id=workflow_run_id,
        entity_id=entity_id,
    )
    return AuditListResponse(events=events, total=len(events))
