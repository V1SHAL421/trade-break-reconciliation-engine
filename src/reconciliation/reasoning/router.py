"""
Confidence-based routing.

Three bands:
  HIGH confidence (>= AUTO_RESOLVE)  + auto_resolvable=True  → AUTO_RESOLVE
  LOW confidence  (< HUMAN_REQUIRED) or requires_human_review → HUMAN_REVIEW
  MID confidence                                              → HUMAN_REVIEW (default safe)

Design: when in doubt, route to humans. The system is never allowed to silently
auto-resolve a break it is uncertain about.
"""

from enum import StrEnum

from ..config import get_settings
from ..models.reasoning import AgentDecision


class RouteAction(StrEnum):
    AUTO_RESOLVE = "auto_resolve"
    HUMAN_REVIEW = "human_review"


class ConfidenceRouter:
    def route(self, decision: AgentDecision) -> RouteAction:
        settings = get_settings()
        conf = float(decision.confidence)

        if (
            conf >= settings.confidence_auto_resolve
            and decision.auto_resolvable
            and not decision.requires_human_review
        ):
            return RouteAction.AUTO_RESOLVE

        return RouteAction.HUMAN_REVIEW
