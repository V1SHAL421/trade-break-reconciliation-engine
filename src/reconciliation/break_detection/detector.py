"""
Break detector — converts MatchResults into typed TradeBreak instances.

Runs after the matching engine. For each PARTIAL match, it inspects the
mismatched_fields to produce specific break records. For UNMATCHED trades,
it creates MISSING_TRADE breaks. Duplicates are detected by checking for
multiple MATCHED results pointing at the same trade_b.

Every break gets a severity based on the magnitude of the discrepancy.
"""

import logging
import uuid
from collections import Counter
from decimal import Decimal

from ..models.break_ import BreakSeverity, BreakType, TradeBreak
from ..models.match import MatchResult, MatchStatus
from ..models.trade import CanonicalTrade

logger = logging.getLogger(__name__)

# Thresholds for severity classification
_PRICE_CRITICAL_PCT = Decimal("1.0")    # > 1% price delta
_PRICE_HIGH_PCT = Decimal("0.10")       # > 0.10%
_PRICE_MEDIUM_PCT = Decimal("0.01")     # > 0.01%

_QTY_CRITICAL_PCT = Decimal("5.0")
_QTY_HIGH_PCT = Decimal("1.0")
_QTY_MEDIUM_PCT = Decimal("0.1")


class BreakDetector:
    def detect(
        self,
        results: list[MatchResult],
        trades_a: list[CanonicalTrade],
        trades_b: list[CanonicalTrade],
        unmatched_b: list[CanonicalTrade],
        source_a: str,
        source_b: str,
        workflow_run_id: str,
    ) -> list[TradeBreak]:
        # Build lookup maps for fast access
        map_a: dict[str, CanonicalTrade] = {t.internal_id: t for t in trades_a}
        map_b: dict[str, CanonicalTrade] = {t.internal_id: t for t in trades_b}

        breaks: list[TradeBreak] = []

        # --- 1. Detect duplicates: multiple results pointing at same trade_b ---
        matched_b_ids = [
            r.best_candidate.trade_id_b
            for r in results
            if r.status == MatchStatus.MATCHED and r.best_candidate
        ]
        duplicate_b_ids = {bid for bid, count in Counter(matched_b_ids).items() if count > 1}
        for dup_id in duplicate_b_ids:
            breaks.append(
                TradeBreak(
                    break_id=str(uuid.uuid4()),
                    break_type=BreakType.DUPLICATE_TRADE,
                    severity=BreakSeverity.HIGH,
                    external_trade_id=dup_id,
                    source_a=source_a,
                    source_b=source_b,
                    workflow_run_id=workflow_run_id,
                )
            )

        # --- 2. MATCHED and PARTIAL results with mismatched fields → specific field breaks ---
        # A MATCHED result can still have mismatched fields when the trade_id match score
        # is strong enough to exceed the matched_threshold despite a price or qty deviation.
        # Both MATCHED and PARTIAL results are inspected for field-level breaks.
        for result in results:
            if result.status not in (MatchStatus.MATCHED, MatchStatus.PARTIAL):
                continue
            if not result.best_candidate or not result.best_candidate.mismatched_fields:
                continue
            trade_a = map_a.get(result.trade_id)
            trade_b = map_b.get(result.best_candidate.trade_id_b)
            if not trade_a or not trade_b:
                continue

            for field_name in result.best_candidate.mismatched_fields:
                brk = self._make_field_break(
                    field_name, trade_a, trade_b, source_a, source_b, workflow_run_id
                )
                if brk:
                    breaks.append(brk)

        # --- 3. UNMATCHED trades_a → MISSING_TRADE breaks ---
        for result in results:
            if result.status == MatchStatus.UNMATCHED:
                trade_a = map_a.get(result.trade_id)
                if not trade_a:
                    continue
                breaks.append(
                    TradeBreak(
                        break_id=str(uuid.uuid4()),
                        break_type=BreakType.MISSING_TRADE,
                        severity=BreakSeverity.CRITICAL,
                        internal_trade_id=trade_a.internal_id,
                        source_a=source_a,
                        source_b=source_b,
                        field_name=None,
                        value_a=f"trade_id={trade_a.trade_id} instrument={trade_a.instrument}",
                        value_b=None,
                        workflow_run_id=workflow_run_id,
                    )
                )

        # --- 4. Unmatched trades_b → MISSING_TRADE breaks (from b's perspective) ---
        for trade_b in unmatched_b:
            breaks.append(
                TradeBreak(
                    break_id=str(uuid.uuid4()),
                    break_type=BreakType.MISSING_TRADE,
                    severity=BreakSeverity.CRITICAL,
                    external_trade_id=trade_b.internal_id,
                    source_a=source_a,
                    source_b=source_b,
                    field_name=None,
                    value_a=None,
                    value_b=f"trade_id={trade_b.trade_id} instrument={trade_b.instrument}",
                    workflow_run_id=workflow_run_id,
                )
            )

        logger.info(
            "break_detection workflow=%s breaks=%d", workflow_run_id, len(breaks)
        )
        return breaks

    def _make_field_break(
        self,
        field_name: str,
        a: CanonicalTrade,
        b: CanonicalTrade,
        source_a: str,
        source_b: str,
        workflow_run_id: str,
    ) -> TradeBreak | None:
        """Produce a typed break for a specific mismatched field."""
        shared = dict(
            internal_trade_id=a.internal_id,
            external_trade_id=b.internal_id,
            source_a=source_a,
            source_b=source_b,
            field_name=field_name,
            workflow_run_id=workflow_run_id,
        )

        if field_name == "price":
            delta = abs(a.price - b.price)
            delta_pct = delta / max(a.price, Decimal("0.0001")) * 100
            return TradeBreak(
                break_id=str(uuid.uuid4()),
                break_type=BreakType.PRICE_MISMATCH,
                severity=self._price_severity(delta_pct),
                value_a=str(a.price),
                value_b=str(b.price),
                delta=delta,
                delta_pct=delta_pct,
                **shared,  # type: ignore[arg-type]
            )

        if field_name == "quantity":
            delta = abs(a.quantity - b.quantity)
            delta_pct = delta / max(a.quantity, Decimal("0.0001")) * 100
            return TradeBreak(
                break_id=str(uuid.uuid4()),
                break_type=BreakType.QUANTITY_MISMATCH,
                severity=self._qty_severity(delta_pct),
                value_a=str(a.quantity),
                value_b=str(b.quantity),
                delta=delta,
                delta_pct=delta_pct,
                **shared,  # type: ignore[arg-type]
            )

        if field_name == "side":
            return TradeBreak(
                break_id=str(uuid.uuid4()),
                break_type=BreakType.SIDE_MISMATCH,
                severity=BreakSeverity.CRITICAL,
                value_a=a.side.value,
                value_b=b.side.value,
                **shared,  # type: ignore[arg-type]
            )

        if field_name == "trade_date":
            delta_sec = abs((a.trade_date - b.trade_date).total_seconds())
            return TradeBreak(
                break_id=str(uuid.uuid4()),
                break_type=BreakType.SETTLEMENT_DATE_MISMATCH,
                severity=BreakSeverity.MEDIUM,
                value_a=a.trade_date.isoformat(),
                value_b=b.trade_date.isoformat(),
                delta=Decimal(str(delta_sec)),
                **shared,  # type: ignore[arg-type]
            )

        # Unknown field mismatch — surface as LOW severity for investigation
        return TradeBreak(
            break_id=str(uuid.uuid4()),
            break_type=BreakType.INSTRUMENT_MISMATCH,
            severity=BreakSeverity.LOW,
            value_a=str(getattr(a, field_name, "N/A")),
            value_b=str(getattr(b, field_name, "N/A")),
            **shared,  # type: ignore[arg-type]
        )

    @staticmethod
    def _price_severity(delta_pct: Decimal) -> BreakSeverity:
        if delta_pct > _PRICE_CRITICAL_PCT:
            return BreakSeverity.CRITICAL
        if delta_pct > _PRICE_HIGH_PCT:
            return BreakSeverity.HIGH
        if delta_pct > _PRICE_MEDIUM_PCT:
            return BreakSeverity.MEDIUM
        return BreakSeverity.LOW

    @staticmethod
    def _qty_severity(delta_pct: Decimal) -> BreakSeverity:
        if delta_pct > _QTY_CRITICAL_PCT:
            return BreakSeverity.CRITICAL
        if delta_pct > _QTY_HIGH_PCT:
            return BreakSeverity.HIGH
        if delta_pct > _QTY_MEDIUM_PCT:
            return BreakSeverity.MEDIUM
        return BreakSeverity.LOW
