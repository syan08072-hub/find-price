"""价格口径：优先促销价 zk_final_price，券满足门槛再减券。"""

from __future__ import annotations

from typing import Any

from .schema import PriceQuote


def to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def resolve_price(raw: dict, settings: dict) -> PriceQuote:
    floor = float(settings.get("price_floor", 1.0))
    ceiling = float(settings.get("price_ceiling", 100000.0))

    zk = to_float(raw.get("zk_final_price"))
    final_promotion = to_float(raw.get("final_promotion_price"))
    reserve = to_float(raw.get("reserve_price"))
    coupon_amount = to_float(raw.get("coupon_amount"))
    coupon_threshold = to_float(raw.get("coupon_start_fee"))
    coupon_present = coupon_amount is not None

    price: float | None = None
    source = "invalid"
    if zk is not None:
        if (
            coupon_amount is not None
            and coupon_threshold is not None
            and zk >= coupon_threshold
            and zk - coupon_amount > 0
        ):
            price = zk - coupon_amount
            source = "zk_coupon"
        else:
            price = zk
            source = "zk_final"
    elif final_promotion is not None:
        price = final_promotion
        source = "final_promotion"
    elif reserve is not None:
        price = reserve
        source = "reserve"

    if price is not None:
        price = round(price, 2)
        if price <= floor or price >= ceiling or price == 9999:
            price = None
            source = "invalid"

    return PriceQuote(
        price=price,
        source=source,
        reserve_price=reserve,
        zk_final_price=zk,
        final_promotion_price=final_promotion,
        coupon_amount=coupon_amount,
        coupon_threshold=coupon_threshold,
        coupon_present=coupon_present,
    )
