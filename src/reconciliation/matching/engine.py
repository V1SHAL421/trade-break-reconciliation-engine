"""
Deterministic matching engine.

Algorithm:
  1. Build an instrument-keyed index on trades_b to narrow comparisons (O(n) instead of O(n²))
  2. For each trade in trades_a, score all candidates from trades_b with the same instrument
  3. Classify the result as MATCHED / PARTIAL / UNMATCHED based on configurable thresholds
  4. Track which trades_b were consumed to detect missing-from-source-a trades

CRITICAL: No ML, no LLM, no probabilistic logic. Every scoring decision is deterministic
         and reproducible given the same config and inputs.
"""

import logging
from decimal import Decimal

from ..models.match import MatchCandidate, MatchResult, MatchStatus
from ..models.trade import CanonicalTrade
from .rules import MatchingConfig

logger = logging.getLogger(__name__)


class MatchingEngine:
    def __init__(self, config: MatchingConfig) -> None:
        self._cfg = config

    def match(
        self,
        trades_a: list[CanonicalTrade],
        trades_b: list[CanonicalTrade],
        workflow_run_id: str,
    ) -> tuple[list[MatchResult], list[CanonicalTrade]]:
        """
        Match trades_a against trades_b.

        Returns:
            results          - MatchResult for every trade in trades_a
            unmatched_b      - Trades from trades_b that were not consumed by any match
                               (represents missing trades from source A's perspective)
        """
        # Build instrument → [trades_b] index
        index_b: dict[str, list[CanonicalTrade]] = {}
        for t in trades_b:
            index_b.setdefault(t.instrument, []).append(t)

        # Track which trades_b are consumed by a MATCHED result
        consumed_b: set[str] = set()
        results: list[MatchResult] = []

        for trade_a in trades_a:
            candidates_b = index_b.get(trade_a.instrument, [])

            scored = [self._score_pair(trade_a, t_b) for t_b in candidates_b]
            scored.sort(key=lambda c: c.score, reverse=True)

            best = scored[0] if scored else None

            if best is None or best.score < self._cfg.partial_threshold:
                status = MatchStatus.UNMATCHED
                best = None
            elif best.score >= self._cfg.matched_threshold:
                status = MatchStatus.MATCHED
                consumed_b.add(best.trade_id_b)
            else:
                status = MatchStatus.PARTIAL
                # Partial matches don't consume the trade_b — both sides will surface
                # as breaks for investigation.

            results.append(
                MatchResult(
                    trade_id=trade_a.internal_id,
                    status=status,
                    best_candidate=best,
                    all_candidates=scored[:5],  # top-5 kept for audit trail
                    workflow_run_id=workflow_run_id,
                )
            )

        # Trades in B that were never consumed = missing from source A
        unmatched_b = [t for t in trades_b if t.internal_id not in consumed_b]

        logger.info(
            "matching complete workflow=%s a=%d b=%d matched=%d partial=%d"
            " unmatched_a=%d unmatched_b=%d",
            workflow_run_id,
            len(trades_a),
            len(trades_b),
            sum(1 for r in results if r.status == MatchStatus.MATCHED),
            sum(1 for r in results if r.status == MatchStatus.PARTIAL),
            sum(1 for r in results if r.status == MatchStatus.UNMATCHED),
            len(unmatched_b),
        )

        return results, unmatched_b

    def _score_pair(self, a: CanonicalTrade, b: CanonicalTrade) -> MatchCandidate:
        """
        Deterministic weighted scoring.

        Each rule contributes its full weight (if matched) or 0 (if not).
        No partial credit within a rule — this keeps the score table auditable.
        """
        cfg = self._cfg
        matched_fields: list[str] = []
        mismatched_fields: list[str] = []
        score = Decimal("0")

        # Rule 1: trade_id exact match
        if a.trade_id == b.trade_id:
            score += cfg.weight_trade_id
            matched_fields.append("trade_id")
        else:
            mismatched_fields.append("trade_id")

        # Rule 2: instrument — already blocked by index, so always matches here.
        # Record it explicitly for audit completeness.
        score += cfg.weight_instrument
        matched_fields.append("instrument")

        # Rule 3: side
        if a.side == b.side:
            score += cfg.weight_side
            matched_fields.append("side")
        else:
            mismatched_fields.append("side")

        # Rule 4: timestamp within tolerance
        time_delta_sec = abs((a.trade_date - b.trade_date).total_seconds())
        within_time = time_delta_sec <= cfg.timestamp_tolerance_seconds
        if within_time:
            score += cfg.weight_timestamp
            matched_fields.append("trade_date")
        else:
            mismatched_fields.append("trade_date")

        # Rule 5: price within tolerance (% deviation)
        price_delta_pct = (
            abs(a.price - b.price) / max(a.price, Decimal("0.0001")) * 100
        )
        within_price = price_delta_pct <= cfg.price_tolerance_pct
        if within_price:
            score += cfg.weight_price
            matched_fields.append("price")
        else:
            mismatched_fields.append("price")

        # Rule 6: quantity within tolerance (% deviation)
        qty_delta_pct = (
            abs(a.quantity - b.quantity) / max(a.quantity, Decimal("0.0001")) * 100
        )
        within_qty = qty_delta_pct <= cfg.qty_tolerance_pct
        if within_qty:
            score += cfg.weight_quantity
            matched_fields.append("quantity")
        else:
            mismatched_fields.append("quantity")

        return MatchCandidate(
            trade_id_a=a.internal_id,
            trade_id_b=b.internal_id,
            score=score,
            matched_fields=matched_fields,
            mismatched_fields=mismatched_fields,
            within_time_tolerance=within_time,
            within_price_tolerance=within_price,
            within_qty_tolerance=within_qty,
        )
