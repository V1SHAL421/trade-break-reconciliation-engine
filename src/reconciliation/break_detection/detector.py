"""
Break detector — converts MatchResults into typed TradeBreak instances.

Runs after the matching engine. For each PARTIAL match, it inspects the
mismatched_fields to produce specific break records. For UNMATCHED trades,
it creates MISSING_TRADE breaks. Duplicates are detected by checking for
multiple MATCHED results pointing at the same trade_b.

Every break gets a severity based on the magnitude of the discrepancy.
Adding support for a new field type: register a factory in
classifiers/field_breaks.py — no changes needed here.
"""

import logging
import uuid
from collections import Counter

from ..models.break_ import BreakSeverity, BreakType, TradeBreak
from ..models.match import MatchResult, MatchStatus
from ..models.trade import CanonicalTrade
from .classifiers.field_breaks import FIELD_BREAK_REGISTRY, _generic_break

logger = logging.getLogger(__name__)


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
        map_a: dict[str, CanonicalTrade] = {t.internal_id: t for t in trades_a}
        map_b: dict[str, CanonicalTrade] = {t.internal_id: t for t in trades_b}

        breaks: list[TradeBreak] = []

        # --- 1. Duplicates: multiple results pointing at the same trade_b ---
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

        # --- 2. MATCHED/PARTIAL results with mismatched fields → field-level breaks ---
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
                breaks.append(
                    self._make_field_break(
                        field_name, trade_a, trade_b, source_a, source_b, workflow_run_id
                    )
                )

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

    @staticmethod
    def _make_field_break(
        field_name: str,
        a: CanonicalTrade,
        b: CanonicalTrade,
        source_a: str,
        source_b: str,
        workflow_run_id: str,
    ) -> TradeBreak:
        """
        Dispatch to the registered factory for this field, or fall back to generic.

        To add a new field type, register a factory in
        classifiers/field_breaks.FIELD_BREAK_REGISTRY — no changes here.
        """
        shared = dict(
            internal_trade_id=a.internal_id,
            external_trade_id=b.internal_id,
            source_a=source_a,
            source_b=source_b,
            field_name=field_name,
            workflow_run_id=workflow_run_id,
        )
        factory = FIELD_BREAK_REGISTRY.get(field_name, _generic_break)
        return factory(a, b, shared)
