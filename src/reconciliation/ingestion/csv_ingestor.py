"""
CSV ingestor — reads a CSV file and produces CanonicalTrade instances.

Handles:
- Encoding detection (UTF-8 BOM, Latin-1)
- Flexible delimiter detection
- Row-level error accumulation without aborting the whole file
"""

import csv
import io
import logging
from dataclasses import dataclass, field
from pathlib import Path

from ..models.trade import CanonicalTrade, TradeSource
from .field_mapper import FieldMapper
from .normalizer import NormalizationResult, TradeNormalizer

logger = logging.getLogger(__name__)


@dataclass
class IngestionReport:
    source: TradeSource
    source_file: str
    total_rows: int = 0
    successful: int = 0
    failed: int = 0
    trades: list[CanonicalTrade] = field(default_factory=list)
    row_errors: list[dict[str, object]] = field(default_factory=list)  # {row, errors}

    @property
    def success_rate(self) -> float:
        if self.total_rows == 0:
            return 0.0
        return self.successful / self.total_rows


class CsvIngestor:
    def __init__(self) -> None:
        self._mapper = FieldMapper()
        self._normalizer = TradeNormalizer()

    def ingest(
        self,
        source: TradeSource,
        content: str | bytes | Path,
        workflow_run_id: str,
    ) -> IngestionReport:
        """
        Parse CSV content and normalize each row.

        Accepts a file path, a str of CSV content, or raw bytes.
        Every row is attempted — errors accumulate in the report.
        """
        text = self._load_text(content)
        dialect = self._detect_dialect(text)
        reader = csv.DictReader(io.StringIO(text), dialect=dialect)

        source_name = str(content) if isinstance(content, Path) else f"{source.value}.csv"
        report = IngestionReport(source=source, source_file=source_name)

        for row_idx, row in enumerate(reader, start=2):  # row 1 = header
            report.total_rows += 1
            raw = {k: (v or "").strip() for k, v in row.items() if k}

            mapped = self._mapper.map(source, raw)
            norm: NormalizationResult = self._normalizer.normalize(
                mapped, source, workflow_run_id, source_file=source_name
            )

            if norm.success and norm.trade is not None:
                report.trades.append(norm.trade)
                report.successful += 1
                if norm.warnings:
                    logger.warning(
                        "row %d warnings source=%s: %s", row_idx, source, norm.warnings
                    )
            else:
                report.failed += 1
                report.row_errors.append({"row": row_idx, "errors": norm.errors, "raw": raw})
                logger.error(
                    "row %d failed source=%s errors=%s", row_idx, source, norm.errors
                )

        logger.info(
            "csv_ingest source=%s total=%d ok=%d failed=%d",
            source,
            report.total_rows,
            report.successful,
            report.failed,
        )
        return report

    def _load_text(self, content: str | bytes | Path) -> str:
        if isinstance(content, Path):
            raw_bytes = content.read_bytes()
            for enc in ("utf-8-sig", "utf-8", "latin-1"):
                try:
                    return raw_bytes.decode(enc)
                except UnicodeDecodeError:
                    continue
            raise ValueError(f"Cannot decode file {content} with known encodings")
        if isinstance(content, bytes):
            for enc in ("utf-8-sig", "utf-8", "latin-1"):
                try:
                    return content.decode(enc)
                except UnicodeDecodeError:
                    continue
            raise ValueError("Cannot decode bytes with known encodings")
        return content

    def _detect_dialect(self, text: str) -> csv.Dialect:
        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            return dialect  # type: ignore[return-value]
        except csv.Error:
            return csv.get_dialect("excel")  # type: ignore[return-value]
