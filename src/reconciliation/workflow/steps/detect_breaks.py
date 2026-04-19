"""
Step 3 — Convert match results into typed TradeBreak records.
"""

import logging

from ...break_detection.detector import BreakDetector
from .base import BaseStep, WorkflowContext

logger = logging.getLogger(__name__)


class DetectBreaksStep(BaseStep):
    name = "detect_breaks"

    def __init__(self, detector: BreakDetector | None = None) -> None:
        self._detector = detector or BreakDetector()

    async def run(self, ctx: WorkflowContext) -> None:
        breaks = self._detector.detect(
            results=ctx.match_results,
            trades_a=ctx.trades_a,
            trades_b=ctx.trades_b,
            unmatched_b=ctx.unmatched_b,
            source_a=ctx.source_a,
            source_b=ctx.source_b,
            workflow_run_id=ctx.run_id,
        )

        ctx.breaks = breaks

        logger.info(
            "detect_breaks run=%s total_breaks=%d",
            ctx.run_id,
            len(breaks),
        )
