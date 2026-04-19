"""
FastAPI dependency injection.

All services are constructed once at startup and shared across requests.
The container is a simple module-level singleton — no DI framework needed
at this scale.
"""

import os

from functools import lru_cache
from typing import Annotated

from fastapi import Depends

from ..audit.logger import AuditLogger, LoggingAuditSink
from ..hitl.service import HITLService, InMemoryHITLStore
from ..reasoning.agent import ReasoningAgent
from ..workflow.engine import WorkflowEngine
from ..workflow.state_store import InMemoryStateStore, WorkflowStateStore
from ..workflow.steps.detect_breaks import DetectBreaksStep
from ..workflow.steps.ingest import IngestStep
from ..workflow.steps.match import MatchStep
from ..workflow.steps.reason import ReasonStep
from ..workflow.steps.route import RouteStep

MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))  # 10 MB default


@lru_cache(maxsize=1)
def get_audit_logger() -> AuditLogger:
    return AuditLogger(LoggingAuditSink())


@lru_cache(maxsize=1)
def get_state_store() -> WorkflowStateStore:
    return InMemoryStateStore()


@lru_cache(maxsize=1)
def get_hitl_store() -> InMemoryHITLStore:
    return InMemoryHITLStore()


@lru_cache(maxsize=1)
def get_hitl_service() -> HITLService:
    return HITLService(get_hitl_store(), get_audit_logger())


@lru_cache(maxsize=1)
def get_reasoning_agent() -> ReasoningAgent:
    return ReasoningAgent(get_audit_logger())


@lru_cache(maxsize=1)
def get_workflow_engine() -> WorkflowEngine:
    audit = get_audit_logger()
    agent = get_reasoning_agent()
    hitl = get_hitl_service()
    return WorkflowEngine(
        state_store=get_state_store(),
        audit_logger=audit,
        hitl_service=hitl,
        ingest_step=IngestStep(),
        match_step=MatchStep(),
        detect_step=DetectBreaksStep(),
        reason_step=ReasonStep(agent),
        route_step=RouteStep(hitl_service=hitl),
    )


# Annotated dependency aliases for use in route handlers
AuditLoggerDep = Annotated[AuditLogger, Depends(get_audit_logger)]
WorkflowEngineDep = Annotated[WorkflowEngine, Depends(get_workflow_engine)]
HITLServiceDep = Annotated[HITLService, Depends(get_hitl_service)]
