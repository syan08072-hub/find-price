"""主流价：店铺代表价的一店一票、±5% 滑动窗口众数。"""

from __future__ import annotations

import math
import statistics
from bisect import bisect_right
from decimal import ROUND_HALF_UP, Decimal

from .quantiles import percentile

_DEFAULTS = {
    "mainstream_method": "window_mode",
    "mainstream_window_ratio": 0.05,
    "mainstream_min_cluster_shops": 2,
    "mainstream_min_coverage": 0.15,
    "mainstream_second_peak_ratio": 0.70,
    "mainstream_nice_sig_digits": 2,
    "mainstream_nice_max_error": 0.05,
    "mainstream_tiebreak_listing_cap": 3,
    "min_shops": 4,
    "min_listings": 5,
    "high_confidence_shops": 8,
    "high_confidence_listings": 8,
}


def nice_price(
    value: float | None,
    *,
    sig_digits: int = 2,
    max_error: float = 0.05,
) -> float | None:
    """按有效数字取一个“好报价”；取整误差超过 max_error 时保留原值。"""
    if value is None:
        return None
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        return round(number, 2)

    digits = max(1, int(sig_digits))
    exponent = math.floor(math.log10(number)) - (digits - 1)
    step = Decimal(str(10**exponent))
    scaled = Decimal(str(number)) / step
    rounded = scaled.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    candidate = round(float(rounded * step), 2)

    if candidate <= 0:
        return round(number, 2)
    if max_error is not None and abs(candidate - number) / number > float(max_error):
        return round(number, 2)
    return candidate


def blank_mainstream(note: str = "") -> dict:
    return {
        "主流价": None,
        "主流价原始": None,
        "主流价方式": "无数据",
        "主流价口径": "",
        "主流簇样本": "",
        "主流簇店铺数": 0,
        "主流簇listing数": 0,
        "主流价覆盖率": None,
        "主流价可信度": "",
        "多峰": "",
        "次主流价": None,
        "主流价提示": note,
    }


def _fallback(
    reps: list[dict],
    message: str,
    *,
    scope: str,
) -> dict:
    # 未出带时用低价位段的 P50，而不是更容易被低估的 P25。
    p50 = percentile([rep["price"] for rep in reps], 50)
    raw = round(p50, 2) if p50 is not None else None
    return {
        "主流价": raw,
        "主流价原始": raw,
        "主流价方式": "低价位 P50 回退",
        "主流价口径": scope,
        "主流簇样本": "",
        "主流簇店铺数": 0,
        "主流簇listing数": 0,
        "主流价覆盖率": None,
        "主流价可信度": "低",
        "多峰": "否" if raw is not None else "",
        "次主流价": None,
        "主流价提示": message,
    }


def _shop_reps(items: list[dict]) -> list[dict]:
    shop_prices: dict[str, list[float]] = {}
    for item in items:
        price = item.get("price")
        if price is None:
            continue
        try:
            number = float(price)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(number):
            continue
        shop_prices.setdefault(str(item.get("shop") or ""), []).append(number)

    reps = [
        {
            "shop": shop,
            "price": statistics.median(prices),
            "listings": len(prices),
        }
        for shop, prices in shop_prices.items()
    ]
    reps.sort(key=lambda rep: (rep["price"], rep["shop"]))
    return reps


def _make_cluster(members: list[dict], listing_cap: int) -> dict:
    prices = [member["price"] for member in members]
    median_price = statistics.median(prices)
    low, high = min(prices), max(prices)
    return {
        "members": members,
        "shops": tuple(sorted(member["shop"] for member in members)),
        "shop_count": len(members),
        "listing_count": sum(member["listings"] for member in members),
        "listing_evidence": sum(
            min(member["listings"], listing_cap) for member in members
        ),
        "median": median_price,
        "low": low,
        "high": high,
        "span_rel": (high - low) / median_price if median_price else 0.0,
        "coverage": 0.0,
    }


def _clusters(reps: list[dict], window_ratio: float, listing_cap: int) -> list[dict]:
    if not reps:
        return []
    ratio = max(0.001, min(float(window_ratio), 0.5))
    rho = (1 + ratio) / (1 - ratio)
    prices = [rep["price"] for rep in reps]
    seen: set[tuple[str, ...]] = set()
    clusters: list[dict] = []
    for index, price in enumerate(prices):
        end = bisect_right(prices, price * rho + 1e-9)
        members = reps[index:end]
        key = tuple(sorted(member["shop"] for member in members))
        if key in seen:
            continue
        seen.add(key)
        clusters.append(_make_cluster(members, listing_cap))
    return clusters


def _rank_key(cluster: dict, overall_p50: float | None) -> tuple:
    distance = (
        abs(cluster["median"] - overall_p50)
        if overall_p50 is not None
        else 0.0
    )
    return (
        -cluster["shop_count"],
        distance,
        -cluster["listing_evidence"],
        cluster["span_rel"],
        -cluster["median"],
        cluster["shops"],
    )


def compute_mainstream(
    items: list[dict],
    settings: dict | None = None,
    *,
    scope: str = "",
) -> dict:
    """计算主流价。

    items 为锚点样本（低价带开启时）或全量入池样本；只读取 price/shop。
    """
    options = dict(_DEFAULTS)
    options.update(settings or {})
    method = str(options.get("mainstream_method") or "window_mode").lower()

    if method == "median":
        prices = [
            float(item["price"])
            for item in items
            if item.get("price") is not None
        ]
        if not prices:
            return blank_mainstream("没有可用的主流价样本")
        raw = round(statistics.median(prices), 2)
        return {
            "主流价": raw,
            "主流价原始": raw,
            "主流价方式": "中位数（旧口径）",
            "主流价口径": scope,
            "主流簇样本": "",
            "主流簇店铺数": 0,
            "主流簇listing数": 0,
            "主流价覆盖率": None,
            "主流价可信度": "",
            "多峰": "",
            "次主流价": None,
            "主流价提示": "",
        }

    reps = _shop_reps(items)
    if not reps:
        return blank_mainstream("没有可用的主流价样本")

    total_shops = len(reps)
    total_listings = sum(rep["listings"] for rep in reps)
    min_shops = int(options.get("min_shops", 4))
    min_listings = int(options.get("min_listings", 5))
    if total_shops < min_shops or total_listings < min_listings:
        return _fallback(
            reps,
            f"主流价样本不足（{total_shops} 家 / {total_listings} 条），"
            "用低价位 P50 回退",
            scope=scope,
        )

    listing_cap = max(1, int(options.get("mainstream_tiebreak_listing_cap", 3)))
    clusters = _clusters(
        reps,
        float(options.get("mainstream_window_ratio", 0.05)),
        listing_cap,
    )
    if not clusters:
        return _fallback(reps, "没有形成价格簇，用低价位 P50 回退", scope=scope)

    overall_p50 = percentile([rep["price"] for rep in reps], 50)
    ordered = sorted(clusters, key=lambda cluster: _rank_key(cluster, overall_p50))
    main = ordered[0]
    main["coverage"] = main["shop_count"] / total_shops

    min_cluster_shops = max(2, int(options.get("mainstream_min_cluster_shops", 2)))
    if main["shop_count"] < min_cluster_shops:
        return _fallback(
            reps,
            f"最密窗口仅 {main['shop_count']} 家店，未形成众数，"
            "用低价位 P50 回退",
            scope=scope,
        )

    min_coverage = float(options.get("mainstream_min_coverage", 0.15))
    if main["coverage"] < min_coverage:
        return _fallback(
            reps,
            f"主簇仅覆盖 {main['coverage']:.0%} 的店铺，价格分散，"
            "用低价位 P50 回退",
            scope=scope,
        )

    sig_digits = int(options.get("mainstream_nice_sig_digits", 2))
    max_error = float(options.get("mainstream_nice_max_error", 0.05))
    main_price = nice_price(
        main["median"], sig_digits=sig_digits, max_error=max_error
    )
    raw = round(main["median"], 2)
    if main_price is None:
        main_price = raw

    main_shops = set(main["shops"])
    second = None
    for cluster in ordered[1:]:
        if set(cluster["shops"]) & main_shops:
            continue
        if cluster["shop_count"] < 2:
            continue
        second = cluster
        break

    second_price = None
    second_ratio = 0.0
    multipeak = False
    if second is not None:
        second_price = nice_price(
            second["median"], sig_digits=sig_digits, max_error=max_error
        )
        if second_price is None:
            second_price = round(second["median"], 2)
        second_ratio = second["shop_count"] / main["shop_count"]
        multipeak = second_ratio >= float(
            options.get("mainstream_second_peak_ratio", 0.70)
        )

    hint = ""
    if multipeak and second_price is not None:
        hint = (
            f"存在次主簇 {second_price:.2f} 元"
            f"（{second['shop_count']} 家，为主簇的 {second_ratio:.0%}），"
            "价格可能分层，建议结合规格复核"
        )

    high_shops = int(options.get("high_confidence_shops", 8))
    high_listings = int(options.get("high_confidence_listings", 8))
    confidence = "低"
    if (
        main["shop_count"] >= high_shops
        and main["listing_count"] >= high_listings
        and main["coverage"] >= 0.5
    ):
        confidence = "高"
    elif main["shop_count"] >= 3 and main["listing_count"] >= 3:
        confidence = "中"
    if multipeak and confidence == "高":
        confidence = "中"

    return {
        "主流价": main_price,
        "主流价原始": raw,
        "主流价方式": "窗口众数",
        "主流价口径": scope,
        "主流簇样本": (
            f"{main['shop_count']}/{total_shops} 家 · "
            f"{main['listing_count']} 条"
        ),
        "主流簇店铺数": main["shop_count"],
        "主流簇listing数": main["listing_count"],
        "主流价覆盖率": round(main["coverage"], 4),
        "主流价可信度": confidence,
        "多峰": "是" if multipeak else "否",
        "次主流价": second_price,
        "主流价提示": hint,
    }
