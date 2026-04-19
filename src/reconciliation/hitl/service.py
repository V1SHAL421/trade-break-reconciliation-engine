"""
Human-in-the-Loop (HITL) service.

Responsibilities:
- Store HITLReview records created by the RouteStep
- Accept HITLDecision submissions from reviewers
- Update the corresponding TradeBreak status
- Emit audit events for every state transition

Design:
- The store is injected — InMemoryHITLStore for tests, PostgresHITLStore for production.
- All state transitions are validated: a review can only be decided once.
- The service never modifies trade data directly — it records the human decision
  and leaves downstream systems to apply the correction.
"""

import logging
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Optional

from ..audit.logger import AuditLogger
from ..models.audit import AuditEventType
from ..models.break_ import BreakStatus, TradeBreak
from ..models.hitl import HITLDecision, HITLReview, ReviewAction

logger = logging.getLogger(__name__)


class HITLStore(ABC):
    @abstractmethod
    async def save_review(self, review: HITLReview) -> None: ...

    @abstractmethod
    async def get_review(self, review_id: str) -> Optional[HITLReview]: ...

    @abstractmethod
    async def list_pending(self, limit: int = 50, offset: int = 0) -> list[HITLReview]: ...

    @abstractmethod
    async def list_by_workflow(self, workflow_run_id: str) -> list[HITLReview]: ...


class InMemoryHITLStore(HITLStore):
    def __init__(self) -> None:
        self._reviews: dict[str, HITLReview] = {}

    async def save_review(self, review: HITLReview) -> None:
        self._reviews[review.review_id] = review

    async def get_review(self, review_id: str) -> Optional[HITLReview]:
        return self._reviews.get(review_id)

    async def list_pending(self, limit: int = 50, offset: int = 0) -> list[HITLReview]:
        pending = [r for r in self._reviews.values() if r.status == "PENDING"]
        pending.sort(key=lambda r: r.created_at)
        return pending[offset : offset + limit]

    async def list_by_workflow(self, workflow_run_id: str) -> list[HITLReview]:
        return [
            r for r in self._reviews.values()
            if r.workflow_run_id == workflow_run_id
        ]


class HITLServiceError(Exception):
    """Raised when a HITL operation cannot be completed."""


class HITLService:
    def __init__(self, store: HITLStore, audit_logger: AuditLogger) -> None:
        self._store = store
        self._audit = audit_logger

    async def create_review(self, review: HITLReview) -> HITLReview:
        """Persist a new review record. Called by the RouteStep."""
        await self._store.save_review(review)
        await self._audit.log(
            AuditEventType.HITL_CREATED,
            workflow_run_id=review.workflow_run_id,
            entity_type="review",
            entity_id=review.review_id,
            payload={
                "break_id": review.break_id,
                "assigned_to": review.assigned_to,
            },
        )
        logger.info(
            "hitl_review_created review_id=%s break_id=%s",
            review.review_id,
            review.break_id,
        )
        return review

    async def submit_decision(
        self,
        decision: HITLDecision,
        break_: TradeBreak,
    ) -> TradeBreak:
        """
        Record a reviewer's decision and update the break status.

        Raises HITLServiceError if the review does not exist or is already decided.
        """
        review = await self._store.get_review(decision.review_id)
        if review is None:
            raise HITLServiceError(f"Review {decision.review_id!r} not found.")
        if review.status == "COMPLETED":
            raise HITLServiceError(
                f"Review {decision.review_id!r} is already completed."
            )

        # Update review record
        review.status = "COMPLETED"
        await self._store.save_review(review)

        # Update break status based on action
        break_.status = self._action_to_break_status(decision.action)
        if decision.notes:
            break_.resolution_notes = decision.notes
        elif decision.override_value:
            break_.resolution_notes = (
                f"Override by {decision.reviewer_id}: {decision.override_value}"
            )

        await self._audit.log(
            AuditEventType.HITL_DECIDED,
            workflow_run_id=review.workflow_run_id,
            entity_type="review",
            entity_id=decision.review_id,
            actor=decision.reviewer_id,
            payload={
                "break_id": break_.break_id,
                "action": decision.action.value,
                "override_value": decision.override_value,
                "notes": decision.notes,
            },
        )

        logger.info(
            "hitl_decision review_id=%s break_id=%s action=%s reviewer=%s",
            decision.review_id,
            break_.break_id,
            decision.action.value,
            decision.reviewer_id,
        )
        return break_

    async def list_pending(self, limit: int = 50, offset: int = 0) -> list[HITLReview]:
        return await self._store.list_pending(limit=limit, offset=offset)

    async def get_review(self, review_id: str) -> Optional[HITLReview]:
        return await self._store.get_review(review_id)

    @staticmethod
    def _action_to_break_status(action: ReviewAction) -> BreakStatus:
        return {
            ReviewAction.APPROVE: BreakStatus.RESOLVED,
            ReviewAction.REJECT: BreakStatus.REJECTED,
            ReviewAction.OVERRIDE: BreakStatus.OVERRIDDEN,
            ReviewAction.DEFER: BreakStatus.OPEN,
        }[action]
