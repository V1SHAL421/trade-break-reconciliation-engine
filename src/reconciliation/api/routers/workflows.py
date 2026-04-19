"""
POST /workflows          — trigger a new reconciliation run
GET  /workflows          — list recent runs
GET  /workflows/{run_id} — get a specific run
"""

import logging
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel

from ...models.workflow import WorkflowRun
from ...workflow.engine import WorkflowError
from ..dependencies import SettingsDep, WorkflowEngineDep

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/workflows", tags=["workflows"])


class WorkflowListResponse(BaseModel):
    runs: list[WorkflowRun]
    total: int


@router.post(
    "",
    response_model=WorkflowRun,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Trigger a reconciliation run",
)
async def trigger_workflow(
    engine: WorkflowEngineDep,
    settings: SettingsDep,
    source_a: Annotated[str, Form(description="Trade source identifier for file A")],
    source_b: Annotated[str, Form(description="Trade source identifier for file B")],
    file_a: Annotated[UploadFile, File(description="CSV file for source A")],
    file_b: Annotated[UploadFile, File(description="CSV file for source B")],
    triggered_by: Annotated[str, Form()] = "api",
) -> WorkflowRun:
    content_a = await file_a.read()
    content_b = await file_b.read()

    if len(content_a) > settings.max_upload_bytes or len(content_b) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds maximum allowed size of "
            f"{settings.max_upload_bytes // (1024 * 1024)} MB.",
        )

    try:
        run = await engine.run(
            source_a=source_a,
            source_b=source_b,
            file_a=content_a,
            file_b=content_b,
            triggered_by=triggered_by,
        )
    except WorkflowError as exc:
        logger.error("workflow failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    return run


@router.get(
    "",
    response_model=WorkflowListResponse,
    summary="List recent workflow runs",
)
async def list_workflows(
    engine: WorkflowEngineDep,
    limit: int = 50,
    offset: int = 0,
) -> WorkflowListResponse:
    runs = await engine.list_runs(limit=limit, offset=offset)
    return WorkflowListResponse(runs=runs, total=len(runs))


@router.get(
    "/{run_id}",
    response_model=WorkflowRun,
    summary="Get a workflow run by ID",
)
async def get_workflow(run_id: str, engine: WorkflowEngineDep) -> WorkflowRun:
    run = await engine.get_run(run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workflow run {run_id!r} not found.",
        )
    return run
