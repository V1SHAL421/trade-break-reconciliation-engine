"""
Maps heterogeneous field names from different source systems to the canonical schema.

Each source system uses different column naming conventions. Rather than building a generic
string-similarity mapper (which would be LLM territory), we maintain explicit mapping tables
per source. This is auditable, deterministic, and easy to extend.
"""

from ..models.trade import TradeSource

# fmt: off
_MAPPINGS: dict[str, dict[str, str]] = {
    TradeSource.INTERNAL: {
        "trade_id":        "trade_id",
        "ticker":          "instrument",
        "isin":            "instrument",
        "direction":       "side",
        "qty":             "quantity",
        "exec_price":      "price",
        "ccy":             "currency",
        "exec_time":       "trade_date",
        "settle_date":     "settlement_date",
        "counterparty":    "counterparty",
        "trader":          "trader_id",
        "venue":           "venue",
    },
    TradeSource.BROKER: {
        "confirm_id":      "trade_id",
        "symbol":          "instrument",
        "isin":            "instrument",
        "buy_sell":        "side",
        "nominal":         "quantity",
        "price":           "price",
        "currency":        "currency",
        "trade_date":      "trade_date",
        "value_date":      "settlement_date",
        "client":          "counterparty",
        "exec_venue":      "venue",
    },
    TradeSource.EXCHANGE: {
        "order_id":        "trade_id",
        "instrument_id":   "instrument",
        "side":            "side",
        "filled_qty":      "quantity",
        "fill_price":      "price",
        "ccy":             "currency",
        "fill_time":       "trade_date",
        "settlement":      "settlement_date",
        "member_id":       "trader_id",
    },
    TradeSource.CUSTODIAN: {
        "ref_id":          "trade_id",
        "security":        "instrument",
        "transaction_type":"side",
        "units":           "quantity",
        "unit_price":      "price",
        "currency_code":   "currency",
        "trade_dt":        "trade_date",
        "settle_dt":       "settlement_date",
        "account":         "counterparty",
    },
}
# fmt: on

# Side value normalisation across sources
_SIDE_ALIASES: dict[str, str] = {
    "b": "BUY", "buy": "BUY", "purchase": "BUY", "long": "BUY", "1": "BUY",
    "s": "SELL", "sell": "SELL", "sale": "SELL", "short": "SELL", "-1": "SELL",
}


class FieldMapper:
    """
    Maps raw key-value pairs from a given source to canonical field names.

    Returns a dict with canonical keys. Fields without a mapping are preserved
    in 'extra_fields' for debugging but do not participate in reconciliation.
    """

    def map(self, source: TradeSource, raw: dict[str, str]) -> dict[str, str]:
        mapping = _MAPPINGS.get(source, {})
        canonical: dict[str, str] = {}
        extra: dict[str, str] = {}

        for raw_key, raw_value in raw.items():
            normalised_key = raw_key.strip().lower().replace(" ", "_").replace("-", "_")
            canonical_key = mapping.get(normalised_key)
            if canonical_key:
                # Last-writer-wins for duplicate mappings (e.g. ticker vs isin both → instrument)
                canonical[canonical_key] = raw_value
            else:
                extra[normalised_key] = raw_value

        if extra:
            canonical["_extra_fields"] = str(extra)

        # Normalise side value
        if "side" in canonical:
            side_lower = canonical["side"].strip().lower()
            canonical["side"] = _SIDE_ALIASES.get(side_lower, canonical["side"].upper())

        return canonical
