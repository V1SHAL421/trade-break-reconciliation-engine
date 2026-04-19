"""
Step 1 — Ingest both source files into CanonicalTrade lists.

Fails fast if either source produces zero successful trades (likely a bad file).
Partial failures (some rows bad) are logged and surfaced in the report but do
not abort the workflow — the engine continues with the successfully parsed rows.
"""

import logging

from ...ingestion.csv_ingestor import CsvIngestor
from ...models.trade import TradeSource
from .base import BaseStep, StepError, WorkflowContext

logger = logging.getLogger(__name__)

# If fewer than this fraction of rows parse successfully, abort.
_MIN_SUCCESS_RATE = 0.5


class IngestStep(BaseStep):
    name = "ingest"

    def __init__(self) -> None:
        self._ingestor = CsvIngestor()

    async def run(self, ctx: WorkflowContext) -> None:
        try:
            source_a = TradeSource(ctx.source_a)
            source_b = TradeSource(ctx.source_b)
        except ValueError as exc:
            raise StepError(f"Unknown trade source: {exc}") from exc

        report_a = self._ingestor.ingest(source_a, ctx.file_a, ctx.run_id)
        report_b = self._ingestor.ingest(source_b, ctx.file_b, ctx.run_id)

        ctx.ingestion_report_a = report_a
        ctx.ingestion_report_b = report_b
        ctx.trades_a = report_a.trades
        ctx.trades_b = report_b.trades

        logger.info(
            "ingest run=%s source_a=%s ok=%d failed=%d source_b=%s ok=%d failed=%d",
            ctx.run_id,
            ctx.source_a,
            report_a.successful,
            report_a.failed,
            ctx.source_b,
            report_b.successful,
            report_b.failed,
        )

        # Abort if either source is completely empty
        if report_a.successful == 0:
            raise StepError(
                f"Source A ({ctx.source_a}) produced zero valid trades. "
                f"Errors: {report_a.row_errors[:3]}"
            )
        if report_b.successful == 0:
            raise StepError(
                f"Source B ({ctx.source_b}) produced zero valid trades. "
                f"Errors: {report_b.row_errors[:3]}"
            )

        # Warn on high failure rate but continue
        for label, report in (("A", report_a), ("B", report_b)):
            if report.success_rate < _MIN_SUCCESS_RATE:
                logger.warning(
                    "source %s has low success rate=%.1f%% — check field mappings",
                    label,
                    report.success_rate * 100,
                )
