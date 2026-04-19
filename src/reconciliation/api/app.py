"""
FastAPI application factory.

Usage:
    from reconciliation.api.app import create_app
    app = create_app()

Or via uvicorn:
    uvicorn reconciliation.api.app:app --reload
"""

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ..audit.logger import AuditLogger, LoggingAuditSink
from ..audit.middleware import RequestAuditMiddleware
from .routers import audit_router, hitl_router, workflows_router

_ALLOWED_ORIGINS = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]


def create_app() -> FastAPI:
    app = FastAPI(
        title="Trade Break Reconciliation Engine",
        description=(
            "Production-grade trade reconciliation with LLM-powered break analysis "
            "and human-in-the-loop review."
        ),
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=_ALLOWED_ORIGINS or ["*"],  # restrict via ALLOWED_ORIGINS in production
        allow_methods=["*"],
        allow_headers=["*"],
    )

    audit_logger = AuditLogger(LoggingAuditSink())
    app.add_middleware(RequestAuditMiddleware, audit_logger=audit_logger)

    app.include_router(workflows_router, prefix="/api/v1")
    app.include_router(hitl_router, prefix="/api/v1")
    app.include_router(audit_router, prefix="/api/v1")

    @app.get("/health", tags=["ops"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
