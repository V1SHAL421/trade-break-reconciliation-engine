"""
GET  /reviews          — list pending HITL reviews
GET  /reviews/{id}     — get a specific review
POST /reviews/{id}/decide — submit a reviewer decision
"""

import logging

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, field_validator

from ...hitl.service import HITLServiceError
from ...models.break_ import TradeBreak
from ...models.hitl import HITLDecision, HITLReview, ReviewAction
from ..dependencies import HITLServiceDep

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/reviews", tags=["hitl"])


class ReviewListResponse(BaseModel):
    reviews: list[HITLReview]
    total: int


class DecisionRequest(BaseModel):
    action: ReviewAction
    reviewer_id: str
    override_value: str | None = None
    notes: str | None = None

    @field_validator("reviewer_id")
    @classmethod
    def validate_reviewer_id(cls, v: str) -> str:
        v = v.strip()
        if not v or len(v) > 128:
            raise ValueError("reviewer_id must be between 1 and 128 characters")
        # Strip characters that could pollute structured logs
        return v.replace("\n", "").replace("\r", "")


class DecisionResponse(BaseModel):
    review: HITLReview
    updated_break_status: str


@router.get(
    "",
    response_model=ReviewListResponse,
    summary="List pending HITL reviews",
)
async def list_pending_reviews(
    service: HITLServiceDep,
    limit: int = 50,
    offset: int = 0,
) -> ReviewListResponse:
    reviews = await service.list_pending(limit=limit, offset=offset)
    return ReviewListResponse(reviews=reviews, total=len(reviews))


@router.get(
    "/{review_id}",
    response_model=HITLReview,
    summary="Get a specific review",
)
async def get_review(review_id: str, service: HITLServiceDep) -> HITLReview:
    review = await service.get_review(review_id)
    if review is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Review {review_id!r} not found.",
        )
    return review


@router.post(
    "/{review_id}/decide",
    response_model=DecisionResponse,
    summary="Submit a reviewer decision",
)
async def submit_decision(
    review_id: str,
    body: DecisionRequest,
    service: HITLServiceDep,
) -> DecisionResponse:
    review = await service.get_review(review_id)
    if review is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Review {review_id!r} not found.",
        )

    decision = HITLDecision(
        review_id=review_id,
        action=body.action,
        reviewer_id=body.reviewer_id,
        override_value=body.override_value,
        notes=body.notes,
    )

    # Reconstruct a minimal TradeBreak from the stored agent_decision fields.
    # RouteStep always writes break_type, severity, source_a, source_b into
    # agent_decision for breaks that had no LLM response, and AgentDecision
    # model_dump includes them when present.
    ad = review.agent_decision
    stub_break = TradeBreak(
        break_id=review.break_id,
        break_type=ad.get("break_type", "price_mismatch"),
        severity=ad.get("severity", "medium"),
        source_a=ad.get("source_a", ""),
        source_b=ad.get("source_b", ""),
        workflow_run_id=review.workflow_run_id,
    )

    try:
        updated_break = await service.submit_decision(decision, stub_break)
    except HITLServiceError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    updated_review = await service.get_review(review_id)
    return DecisionResponse(
        review=updated_review,  # type: ignore[arg-type]
        updated_break_status=updated_break.status.value,
    )
