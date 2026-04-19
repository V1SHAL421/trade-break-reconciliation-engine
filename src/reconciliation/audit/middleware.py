"""
FastAPI middleware that emits an API_REQUEST audit event for every request.
Captures: method, path, actor (from X-Reviewer-ID header), status code, duration.
"""

import time
from collections.abc import Callable
from typing import Any

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from ..models.audit import AuditEventType
from .logger import AuditLogger


class RequestAuditMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, audit_logger: AuditLogger) -> None:
        super().__init__(app)
        self._audit = audit_logger

    async def dispatch(self, request: Request, call_next: Callable[..., Any]) -> Response:
        start = time.monotonic()
        actor = request.headers.get("X-Reviewer-ID", "anonymous")

        response: Response = await call_next(request)

        duration_ms = int((time.monotonic() - start) * 1000)
        await self._audit.log(
            AuditEventType.API_REQUEST,
            actor=actor,
            payload={
                "method": request.method,
                "path": request.url.path,
                "query": str(request.url.query),
                "status_code": response.status_code,
            },
            duration_ms=duration_ms,
        )
        return response
