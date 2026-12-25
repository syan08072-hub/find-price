"""站外二级市场（淘宝代购 + 个人/昵称 C 店）价格带。

本包是独立链路，不修改既有旗舰店/全部店铺口径。
"""

from .schema import (
    DEFAULT_SECONDARY_SETTINGS,
    DimensionVerdict,
    GateResult,
    PriceQuote,
    SkuSpec,
    SizeSpec,
)

__all__ = [
    "DEFAULT_SECONDARY_SETTINGS",
    "DimensionVerdict",
    "GateResult",
    "PriceQuote",
    "SkuSpec",
    "SizeSpec",
]
