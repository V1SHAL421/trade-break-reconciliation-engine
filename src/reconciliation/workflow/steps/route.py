"""
Step 5 — Route each break to AUTO_RESOLVE or HUMAN_REVIEW.

Logic:
- Breaks with a successful reasoning response are routed by ConfidenceRouter.
- Breaks that failed reasoning (agent error) always go to HUMAN_REVIEW.
- Breaks that were skipped by ReasonStep (below LLM cap) go to HUMAN_REVIEW.
- AUTO_RESOLVE: update break status to AUTO_RESOLVED.
- HUMAN_REVIEW: create a HITLReview record.
"""

import logging
import uuid

from ...models.break_ import BreakStatus, TradeBreak
from ...models.hitl import HITLReview
from ...reasoning.router import ConfidenceRouter, RouteAction
from .base import BaseStep, WorkflowContext

logger = logging.getLogger(__name__)


class RouteStep(BaseStep):
    name = "route"

    def __init__(self, router: ConfidenceRouter | None = None) -> None:
        self._router = router or ConfidenceRouter()

    async def run(self, ctx: WorkflowContext) -> None:
        # Build a lookup: break_id → reasoning response
        response_map = {r.decision.break_id: r for r in ctx.reasoning_responses}
        failed_ids = {break_id for break_id, _ in ctx.reasoning_failures}

        auto_resolved: list[TradeBreak] = []
        human_reviews: list[HITLReview] = []

        for brk in ctx.breaks:
            response = response_map.get(brk.break_id)

            if response is not None:
                action = self._router.route(response.decision)
            else:
                # No reasoning response → always send to humans
                action = RouteAction.HUMAN_REVIEW

            if action == RouteAction.AUTO_RESOLVE:
                brk.status = BreakStatus.AUTO_RESOLVED
                brk.resolution_notes = (
                    f"Auto-resolved by agent. "
                    f"Confidence={response.decision.confidence:.2f}. "  # type: ignore[union-attr]
                    f"Category={response.decision.root_cause_category}. "
                    f"Fix={response.decision.suggested_fixes[0].action if response.decision.suggested_fixes else 'N/A'}"  # type: ignore[union-attr]
                )
                auto_resolved.append(brk)
                logger.info(
                    "auto_resolved break_id=%s confidence=%s",
                    brk.break_id,
                    response.decision.confidence,  # type: ignore[union-attr]
                )
            else:
                brk.status = BreakStatus.PENDING_REVIEW
                review = HITLReview(
                    review_id=str(uuid.uuid4()),
                    break_id=brk.break_id,
                    workflow_run_id=ctx.run_id,
                    agent_decision=(
                        response.decision.model_dump(mode="json")
                        if response is not None
                        else {
                            "break_id": brk.break_id,
                            "note": (
                                "reasoning_failed"
                                if brk.break_id in failed_ids
                                else "reasoning_skipped"
                            ),
                        }
                    ),
                )
                human_reviews.append(review)

        ctx.auto_resolved_breaks = auto_resolved
        ctx.human_review_items = human_reviews

        logger.info(
            "route run=%s auto_resolved=%d human_review=%d",
            ctx.run_id,
            len(auto_resolved),
            len(human_reviews),
        )
