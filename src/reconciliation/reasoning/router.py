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

_settings = get_settings()
CONFIDENCE_AUTO_RESOLVE = _settings.confidence_auto_resolve
CONFIDENCE_HUMAN_REQUIRED = _settings.confidence_human_required


class RouteAction(StrEnum):
    AUTO_RESOLVE = "auto_resolve"
    HUMAN_REVIEW = "human_review"


class ConfidenceRouter:
    def route(self, decision: AgentDecision) -> RouteAction:
        conf = float(decision.confidence)

        if (
            conf >= CONFIDENCE_AUTO_RESOLVE
            and decision.auto_resolvable
            and not decision.requires_human_review
        ):
            return RouteAction.AUTO_RESOLVE

        return RouteAction.HUMAN_REVIEW
