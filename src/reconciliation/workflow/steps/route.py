"""
Step 5 — Route each break to AUTO_RESOLVE or HUMAN_REVIEW.

Logic:
- Breaks with a successful reasoning response are routed by ConfidenceRouter.
- Breaks that failed reasoning (agent error) always go to HUMAN_REVIEW.
- Breaks that were skipped by ReasonStep (below LLM cap) go to HUMAN_REVIEW.
- AUTO_RESOLVE: update break status to AUTO_RESOLVED.
- HUMAN_REVIEW: create and persist a HITLReview record via HITLService.
"""

import logging
import uuid
from typing import TYPE_CHECKING

from ...models.break_ import BreakStatus, TradeBreak
from ...models.hitl import HITLReview
from ...reasoning.router import ConfidenceRouter, RouteAction
from .base import BaseStep, WorkflowContext

if TYPE_CHECKING:
    from ...hitl.service import HITLService

logger = logging.getLogger(__name__)


class RouteStep(BaseStep):
    name = "route"

    def __init__(
        self,
        hitl_service: "HITLService",
        router: ConfidenceRouter | None = None,
    ) -> None:
        self._hitl = hitl_service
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
                decision = response.decision  # type: ignore[union-attr]
                brk.resolution_notes = (
                    f"Auto-resolved by agent. "
                    f"Confidence={decision.confidence:.2f}. "
                    f"Category={decision.root_cause_category}. "
                    f"Fix="
                    f"{decision.suggested_fixes[0].action if decision.suggested_fixes else 'N/A'}"
                )
                auto_resolved.append(brk)
                logger.info(
                    "auto_resolved break_id=%s confidence=%s",
                    brk.break_id,
                    decision.confidence,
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
                            "break_type": brk.break_type.value,
                            "severity": brk.severity.value,
                            "source_a": brk.source_a,
                            "source_b": brk.source_b,
                            "note": (
                                "reasoning_failed"
                                if brk.break_id in failed_ids
                                else "reasoning_skipped"
                            ),
                        }
                    ),
                )
                # Persist immediately — reviews must survive beyond this context object
                await self._hitl.create_review(review)
                human_reviews.append(review)

        ctx.auto_resolved_breaks = auto_resolved
        ctx.human_review_items = human_reviews

        logger.info(
            "route run=%s auto_resolved=%d human_review=%d",
            ctx.run_id,
            len(auto_resolved),
            len(human_reviews),
        )
