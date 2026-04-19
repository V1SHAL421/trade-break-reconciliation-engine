"""
Converts raw (mapped) key-value pairs into CanonicalTrade instances.

Handles:
- Type coercion (str → Decimal, str → datetime)
- Multiple datetime formats across sources
- Missing required fields with explicit error accumulation
- Deterministic internal_id generation (idempotent hash)
"""

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

from ..models.trade import CanonicalTrade, TradeSource, TradeSide

logger = logging.getLogger(__name__)

# Ordered from most specific to least — first parse wins
_DATETIME_FORMATS = [
    "%Y-%m-%dT%H:%M:%S.%fZ",
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y",
    "%m/%d/%Y",
]


@dataclass
class NormalizationResult:
    trade: Optional[CanonicalTrade] = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def success(self) -> bool:
        return self.trade is not None


class TradeNormalizer:
    """
    Converts a mapped dict (output of FieldMapper) to a CanonicalTrade.

    Errors are accumulated into NormalizationResult.errors — no exceptions are raised.
    The caller decides what to do with failed normalizations (log, skip, alert).
    """

    def normalize(
        self,
        mapped: dict[str, str],
        source: TradeSource,
        workflow_run_id: str,
        source_file: Optional[str] = None,
    ) -> NormalizationResult:
        result = NormalizationResult()
        errors: list[str] = []
        warnings: list[str] = []

        # --- Required fields ---
        trade_id = self._require_str(mapped, "trade_id", errors)
        instrument = self._require_str(mapped, "instrument", errors)
        side_raw = self._require_str(mapped, "side", errors)
        quantity = self._parse_decimal(mapped.get("quantity"), "quantity", errors)
        price = self._parse_decimal(mapped.get("price"), "price", errors)
        currency = self._require_str(mapped, "currency", errors)
        trade_date = self._parse_datetime(mapped.get("trade_date"), "trade_date", errors)

        if errors:
            result.errors = errors
            return result

        # --- Side validation ---
        try:
            side = TradeSide(side_raw)
        except ValueError:
            errors.append(f"invalid side value: {side_raw!r}")
            result.errors = errors
            return result

        # --- Optional fields ---
        settlement_date = self._parse_datetime(
            mapped.get("settlement_date"), "settlement_date", warnings, required=False
        )

        # --- Compute deterministic internal_id ---
        internal_id = self._compute_internal_id(source.value, trade_id)

        try:
            trade = CanonicalTrade(
                trade_id=trade_id,
                internal_id=internal_id,
                source=source,
                instrument=instrument,
                side=side,
                quantity=quantity,  # type: ignore[arg-type]
                price=price,  # type: ignore[arg-type]
                currency=currency,
                trade_date=trade_date,  # type: ignore[arg-type]
                settlement_date=settlement_date,
                counterparty=mapped.get("counterparty"),
                trader_id=mapped.get("trader_id"),
                venue=mapped.get("venue"),
                raw_payload=dict(mapped),
                workflow_run_id=workflow_run_id,
            )
        except Exception as exc:
            errors.append(f"pydantic validation failed: {exc}")
            result.errors = errors
            return result

        result.trade = trade
        result.warnings = warnings
        return result

    def _require_str(self, d: dict[str, str], key: str, errors: list[str]) -> str:
        val = d.get(key, "").strip()
        if not val:
            errors.append(f"required field missing or empty: {key!r}")
        return val

    def _parse_decimal(
        self,
        raw: Optional[str],
        field_name: str,
        errors: list[str],
    ) -> Optional[Decimal]:
        if not raw:
            errors.append(f"required numeric field missing: {field_name!r}")
            return None
        cleaned = raw.strip().replace(",", "")
        try:
            return Decimal(cleaned)
        except InvalidOperation:
            errors.append(f"cannot parse {field_name!r} as decimal: {raw!r}")
            return None

    def _parse_datetime(
        self,
        raw: Optional[str],
        field_name: str,
        sink: list[str],
        required: bool = True,
    ) -> Optional[datetime]:
        if not raw:
            if required:
                sink.append(f"required datetime field missing: {field_name!r}")
            return None
        raw = raw.strip()
        for fmt in _DATETIME_FORMATS:
            try:
                return datetime.strptime(raw, fmt)
            except ValueError:
                continue
        msg = f"cannot parse {field_name!r} datetime: {raw!r}"
        if required:
            sink.append(msg)
        else:
            sink.append(f"warning: {msg}")
        return None

    @staticmethod
    def _compute_internal_id(source: str, trade_id: str) -> str:
        """
        Deterministic, collision-resistant internal ID.
        Same (source, trade_id) always produces the same internal_id.
        This is the idempotency key for trade deduplication.
        """
        payload = f"{source}:{trade_id}".encode()
        return hashlib.sha256(payload).hexdigest()[:32]
