"""
Matching configuration — injected at engine construction time.

Tolerances differ per asset class:
- Equities: tight price tolerance, 5-min timestamp window
- FX spot: wider timestamp, tighter price
- Bonds: accrued interest affects price — wider price tolerance
"""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class MatchingConfig:
    timestamp_tolerance_seconds: float = 300.0    # 5 minutes
    price_tolerance_pct: Decimal = Decimal("0.01")   # 0.01%
    qty_tolerance_pct: Decimal = Decimal("0.001")    # 0.001%
    matched_threshold: Decimal = Decimal("0.85")
    partial_threshold: Decimal = Decimal("0.50")

    # Rule weights must sum to exactly 1.0
    weight_trade_id: Decimal = Decimal("0.35")
    weight_instrument: Decimal = Decimal("0.20")
    weight_side: Decimal = Decimal("0.10")
    weight_timestamp: Decimal = Decimal("0.15")
    weight_price: Decimal = Decimal("0.10")
    weight_quantity: Decimal = Decimal("0.10")

    def __post_init__(self) -> None:
        total = (
            self.weight_trade_id
            + self.weight_instrument
            + self.weight_side
            + self.weight_timestamp
            + self.weight_price
            + self.weight_quantity
        )
        if total != Decimal("1.00"):
            raise ValueError(f"Rule weights must sum to 1.0, got {total}")


EQUITY_CONFIG = MatchingConfig()

FX_CONFIG = MatchingConfig(
    timestamp_tolerance_seconds=60.0,    # FX is T+2, tighter time window
    price_tolerance_pct=Decimal("0.005"),
    qty_tolerance_pct=Decimal("0.001"),
)

BOND_CONFIG = MatchingConfig(
    timestamp_tolerance_seconds=600.0,
    price_tolerance_pct=Decimal("0.05"),  # accrued interest widens price delta
    qty_tolerance_pct=Decimal("0.001"),
)
