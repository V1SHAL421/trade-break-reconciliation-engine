"""
Base class for all workflow steps.

Each step:
  - Receives the shared WorkflowContext (mutable bag of state)
  - Performs its work
  - Updates context in-place
  - Raises StepError on unrecoverable failure

Steps are intentionally thin — all business logic lives in the domain services
(MatchingEngine, BreakDetector, ReasoningAgent, etc.).
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ...models.break_ import TradeBreak
from ...models.hitl import HITLReview
from ...models.match import MatchResult
from ...models.reasoning import ReasoningResponse
from ...models.trade import CanonicalTrade


class StepError(Exception):
    """Raised by a step when it cannot complete and the workflow should halt."""


@dataclass
class WorkflowContext:
    """
    Mutable shared state passed through all workflow steps.

    Populated incrementally — early steps set fields that later steps consume.
    """

    run_id: str
    source_a: str
    source_b: str
    file_a: Any = None   # Path | str | bytes
    file_b: Any = None   # Path | str | bytes

    # Populated by IngestStep
    trades_a: list[CanonicalTrade] = field(default_factory=list)
    trades_b: list[CanonicalTrade] = field(default_factory=list)
    ingestion_report_a: Any = None
    ingestion_report_b: Any = None

    # Populated by MatchStep
    match_results: list[MatchResult] = field(default_factory=list)
    unmatched_b: list[CanonicalTrade] = field(default_factory=list)

    # Populated by DetectBreaksStep
    breaks: list[TradeBreak] = field(default_factory=list)

    # Populated by ReasonStep
    reasoning_responses: list[ReasoningResponse] = field(default_factory=list)
    reasoning_failures: list[tuple[str, str]] = field(default_factory=list)

    # Populated by RouteStep
    auto_resolved_breaks: list[TradeBreak] = field(default_factory=list)
    human_review_items: list[HITLReview] = field(default_factory=list)


class BaseStep(ABC):
    """Abstract base for all workflow steps."""

    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    async def run(self, ctx: WorkflowContext) -> None:
        """Execute the step. Mutates ctx. Raises StepError on failure."""
