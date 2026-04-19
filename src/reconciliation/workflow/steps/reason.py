"""
Step 4 — Call the LLM reasoning agent for each detected break.

Design decisions:
- Breaks are processed sequentially (not concurrently) to respect Anthropic rate limits.
- A per-break failure is recorded in ctx.reasoning_failures but does NOT abort the step.
  The RouteStep will send any break without a reasoning response to HUMAN_REVIEW.
- CRITICAL / HIGH severity breaks are always sent to the agent.
  LOW severity breaks are sent only if the total break count is below MAX_BREAKS_FOR_LLM
  to avoid runaway API costs on large files.
"""

import logging
import os

from ...models.break_ import BreakSeverity, TradeBreak
from ...models.reasoning import ReasoningRequest
from ...reasoning.agent import ReasoningAgent, ReasoningAgentError
from .base import BaseStep, WorkflowContext

logger = logging.getLogger(__name__)

# Never send more than this many breaks to the LLM in a single run.
MAX_BREAKS_FOR_LLM = int(os.getenv("MAX_BREAKS_FOR_LLM", "50"))

# Severities that always get LLM analysis regardless of count.
_ALWAYS_REASON = {BreakSeverity.CRITICAL, BreakSeverity.HIGH}


class ReasonStep(BaseStep):
    name = "reason"

    def __init__(self, agent: ReasoningAgent) -> None:
        self._agent = agent

    async def run(self, ctx: WorkflowContext) -> None:
        breaks_to_reason = self._select_breaks(ctx.breaks)

        logger.info(
            "reason run=%s total_breaks=%d selected_for_llm=%d",
            ctx.run_id,
            len(ctx.breaks),
            len(breaks_to_reason),
        )

        responses = []
        failures = []

        for brk in breaks_to_reason:
            request = self._build_request(brk, ctx.run_id)
            try:
                response = await self._agent.explain_break(request)
                responses.append(response)
            except ReasoningAgentError as exc:
                logger.error(
                    "reasoning failed break_id=%s error=%s", brk.break_id, exc
                )
                failures.append((brk.break_id, str(exc)))

        ctx.reasoning_responses = responses
        ctx.reasoning_failures = failures

    def _select_breaks(self, breaks: list[TradeBreak]) -> list[TradeBreak]:
        """
        Prioritise CRITICAL/HIGH breaks; include lower severity up to the cap.
        """
        priority = [b for b in breaks if b.severity in _ALWAYS_REASON]
        others = [b for b in breaks if b.severity not in _ALWAYS_REASON]

        selected = priority[:]
        remaining_slots = MAX_BREAKS_FOR_LLM - len(selected)
        if remaining_slots > 0:
            selected.extend(others[:remaining_slots])

        return selected

    @staticmethod
    def _build_request(brk: TradeBreak, run_id: str) -> ReasoningRequest:
        return ReasoningRequest(
            break_id=brk.break_id,
            break_type=brk.break_type.value,
            field_name=brk.field_name,
            value_a=brk.value_a,
            value_b=brk.value_b,
            delta=brk.delta,
            delta_pct=brk.delta_pct,
            context={
                "source_a": brk.source_a,
                "source_b": brk.source_b,
                "severity": brk.severity.value,
                "internal_trade_id": brk.internal_trade_id or "",
                "external_trade_id": brk.external_trade_id or "",
            },
            workflow_run_id=run_id,
        )
