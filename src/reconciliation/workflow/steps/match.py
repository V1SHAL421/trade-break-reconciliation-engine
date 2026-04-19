"""
Step 2 — Run the deterministic matching engine against both trade lists.
"""

import logging

from ...matching.engine import MatchingEngine
from ...matching.rules import EQUITY_CONFIG
from .base import BaseStep, StepError, WorkflowContext

logger = logging.getLogger(__name__)


class MatchStep(BaseStep):
    name = "match"

    def __init__(self, engine: MatchingEngine | None = None) -> None:
        # Default to equity config; callers can inject a custom engine.
        self._engine = engine or MatchingEngine(EQUITY_CONFIG)

    async def run(self, ctx: WorkflowContext) -> None:
        if not ctx.trades_a or not ctx.trades_b:
            raise StepError("Cannot match: one or both trade lists are empty after ingestion.")

        results, unmatched_b = self._engine.match(ctx.trades_a, ctx.trades_b, ctx.run_id)

        ctx.match_results = results
        ctx.unmatched_b = unmatched_b

        matched = sum(1 for r in results if r.status.value == "matched")
        partial = sum(1 for r in results if r.status.value == "partial")
        unmatched_a = sum(1 for r in results if r.status.value == "unmatched")

        logger.info(
            "match run=%s matched=%d partial=%d unmatched_a=%d unmatched_b=%d",
            ctx.run_id,
            matched,
            partial,
            unmatched_a,
            len(unmatched_b),
        )
