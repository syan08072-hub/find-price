"""价格带统计：低价带为主；主流价用店铺代表价窗口众数；P25/P50/P75 仅作锚点诊断。"""

from __future__ import annotations

import statistics
from collections import Counter

from .mainstream import blank_mainstream, compute_mainstream
from .quantiles import percentile
from .schema import DEFAULT_SECONDARY_SETTINGS
from .spec_extract import brand_aliases as build_brand_aliases
from .spec_extract import normalize_text

_DEFAULT_LOW_ANCHOR_REJECT = (
    "适用于", "适配", "配件", "肩带", "包带", "表带",
    "替换头", "空盒", "包装盒",
)
_DEFAULT_LOW_SAMPLE_WORDS = (
    "小样", "中样", "试用", "体验装", "旅行装", "分装",
)


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def low_anchor_reason(
    item: dict,
    *,
    brand: str = "",
    aliases: tuple[str, ...] | list[str] = (),
    allow_sample: bool = False,
    settings: dict | None = None,
) -> tuple[bool, str]:
    """判断一条 listing 能否作为低价锚点；返回 (是否通过, 原因)。"""
    options = settings or {}
    source = str(item.get("price_source") or "")
    if options.get("low_band_exclude_reserve", True) and source == "reserve":
        return False, "划线价不作为低价锚点"

    title = str(item.get("title") or "")
    title_norm = normalize_text(title)
    reject_words = options.get("low_band_title_reject") or _DEFAULT_LOW_ANCHOR_REJECT
    for word in reject_words:
        word_norm = normalize_text(word)
        if word_norm and word_norm in title_norm:
            return False, f"标题含配件/适配词：{word}"

    if brand and options.get("low_band_require_brand", True):
        candidates = [alias for alias in (aliases or (brand,)) if alias]
        if not any(normalize_text(alias) in title_norm for alias in candidates):
            return False, "标题未含查询品牌"

    if not allow_sample:
        sample_words = options.get("low_band_sample_words") or _DEFAULT_LOW_SAMPLE_WORDS
        for word in sample_words:
            word_norm = normalize_text(word)
            if word_norm and word_norm in title_norm:
                return False, f"标题是小样/试用装：{word}"

    return True, ""


def _blank_band(note: str, status: str, allow_sample: bool) -> dict:
    return {
        "样本状态": status,
        "样本口径": "",
        "价格带": "",
        "主带P25": None,
        "主带P50": None,
        "主带P75": None,
        "观察带P10": None,
        "观察带P90": None,
        "最低": None,
        "最高": None,
        "合格listing数": 0,
        "合格店铺数": 0,
        "单店最大占比": None,
        "带宽比": None,
        "相对带宽": None,
        "收敛": "",
        "可信度": "",
        "不收敛原因": "",
        "主价格口径": "",
        "划线价中位": None,
        "剔除极值数": 0,
        "低价带下限": None,
        "低价带上限": None,
        "低价带P5": None,
        "低价带P10": None,
        "低价带P25": None,
        "低价带P50": None,
        "最低可信价": None,
        "低价带样本": "0 条 / 0 家",
        "低价锚点listing数": 0,
        "低价锚点店铺数": 0,
        "低价锚点单店最大占比": None,
        "低价带可信度": "",
        "低价带状态": status,
        "低价带提示": note,
        "低价锚点允许小样": bool(allow_sample),
        **blank_mainstream(note),
        "备注": note,
    }


def compute_band(
    items: list[dict],
    settings: dict,
    *,
    brand: str = "",
    aliases: tuple[str, ...] | list[str] = (),
    allow_sample: bool = False,
) -> dict:
    """items 为入池样本，必须含 price / shop / price_source；title 可选。"""
    options = dict(settings or {})
    valid = [item for item in items if item.get("price") is not None]
    if not valid:
        return _blank_band(
            "没有通过规格闸门且价格有效的样本", "无数据", allow_sample
        )

    prices = [float(item["price"]) for item in valid]
    median_all = statistics.median(prices)
    k = float(options.get("iqr_k", 1.5))
    q1 = percentile(prices, 25) or 0.0
    q3 = percentile(prices, 75) or 0.0
    iqr = q3 - q1
    low_fence = q1 - k * iqr
    high_fence = q3 + k * iqr

    outlier_count = 0
    for item in valid:
        price = float(item["price"])
        extreme_low = len(valid) >= 5 and price < median_all / 5
        outlier = price < low_fence or price > high_fence or extreme_low
        item["outlier"] = bool(outlier)
        item["outlier_reason"] = (
            "extreme_low" if extreme_low else ("iqr" if outlier else "")
        )
        if outlier:
            outlier_count += 1

    included = [item for item in valid if not item.get("outlier")]
    if not included:
        included = valid
        outlier_count = 0

    all_included_prices = [float(item["price"]) for item in included]
    all_shop_prices: dict[str, list[float]] = {}
    for item in included:
        all_shop_prices.setdefault(str(item.get("shop") or ""), []).append(
            float(item["price"])
        )
    all_shop_reps = sorted(
        statistics.median(values) for values in all_shop_prices.values()
    )

    min_listings = int(options.get("min_listings", 5))
    min_shops = int(options.get("min_shops", 4))
    high_listings = int(options.get("high_confidence_listings", 8))
    high_shops = int(options.get("high_confidence_shops", 8))
    max_ratio = float(options.get("max_band_ratio", 1.35))
    warn_ratio = float(options.get("warn_band_ratio", 1.5))
    max_shop_share = float(options.get("max_shop_share", 0.6))
    use_low = bool(options.get("low_band_enabled", True))

    # 低价锚点：在去极值后的入池样本上再做一次保守校验。
    anchor_items: list[dict] = []
    anchor_seen: set[tuple] = set()
    for item in included:
        ok, _reason = low_anchor_reason(
            item,
            brand=brand,
            aliases=aliases,
            allow_sample=allow_sample,
            settings=options,
        )
        if not ok:
            continue
        key = (
            str(item.get("shop") or ""),
            normalize_text(item.get("title") or ""),
            round(float(item["price"]), 2),
        )
        if key in anchor_seen:
            continue
        anchor_seen.add(key)
        anchor_items.append(item)

    anchor_shop_prices: dict[str, list[float]] = {}
    for item in anchor_items:
        anchor_shop_prices.setdefault(str(item.get("shop") or ""), []).append(
            float(item["price"])
        )
    anchor_reps = sorted(
        statistics.median(values) for values in anchor_shop_prices.values()
    )
    anchor_listing_count = len(anchor_items)
    anchor_shop_count = len(anchor_reps)
    anchor_counts = Counter(str(item.get("shop") or "") for item in anchor_items)
    anchor_max_share = (
        max(anchor_counts.values()) / anchor_listing_count
        if anchor_listing_count
        else None
    )

    # 低价带开启时，主展示和诊断都基于锚点样本；关闭时退回全量入池。
    sample_items = anchor_items if use_low else included
    sample_prices = [float(item["price"]) for item in sample_items]
    if not sample_prices:
        sample_prices = all_included_prices
    sample_shop_prices: dict[str, list[float]] = {}
    for item in sample_items:
        sample_shop_prices.setdefault(str(item.get("shop") or ""), []).append(
            float(item["price"])
        )
    sample_shop_reps = sorted(
        statistics.median(values) for values in sample_shop_prices.values()
    )
    if not sample_shop_reps:
        sample_shop_reps = all_shop_reps

    mainstream_items = sample_items if sample_items else included
    mainstream_scope = "低价锚点" if (use_low and anchor_items) else "全量入池"
    mainstream = compute_mainstream(
        mainstream_items,
        options,
        scope=mainstream_scope,
    )

    listing_count = len(anchor_items) if use_low else len(included)
    shop_count = len(anchor_reps) if use_low else len(all_shop_reps)
    median_price = percentile(sample_prices, 50)
    observation_low = percentile(prices, 10)
    observation_high = percentile(prices, 90)
    minimum = min(prices)
    maximum = max(prices)
    sources = Counter(
        str(item.get("price_source") or "")
        for item in (sample_items or included)
    )
    main_source = sources.most_common(1)[0][0] if sources else ""
    reserve_values = [
        float(item["reserve_price"])
        for item in (sample_items or included)
        if item.get("reserve_price") is not None
    ]

    all_shop_counts = Counter(str(item.get("shop") or "") for item in included)
    max_share = (
        max(all_shop_counts.values()) / len(included) if included else None
    )

    # P25/P50/P75 是锚点（低价带开启时）或全量（关闭时）的诊断。
    p25_all = percentile(sample_shop_reps, 25)
    p50_all = percentile(sample_shop_reps, 50)
    p75_all = percentile(sample_shop_reps, 75)
    diagnostics_ok = shop_count >= min_shops and listing_count >= min_listings
    diag_p25 = p25_all if diagnostics_ok else None
    diag_p50 = p50_all if diagnostics_ok else _round(median_price)
    diag_p75 = p75_all if diagnostics_ok else None

    lower_p = float(options.get("low_band_lower_percentile", 10))
    upper_ratio = float(options.get("low_band_upper_ratio", 1.2))
    cap_p = float(options.get("low_band_cap_percentile", 50))
    low_p5 = percentile(anchor_reps, 5)
    low_p10 = percentile(anchor_reps, lower_p)
    low_p25 = percentile(anchor_reps, 25)
    low_p50 = percentile(anchor_reps, cap_p)
    min_trust = min(anchor_reps) if anchor_reps else None
    low_upper = None
    if low_p10 is not None and low_p25 is not None and low_p50 is not None:
        low_upper = min(max(low_p10 * upper_ratio, low_p25), low_p50)
        if low_upper < low_p10:
            low_upper = low_p10

    low_status = "样本不足"
    low_reason = ""
    convergence = ""
    confidence = "低"
    ratio = None
    rel = None
    band_text = ""

    if not use_low:
        old_ratio = (p75_all / p25_all) if p25_all and p75_all else None
        old_rel = ((p75_all - p25_all) / p50_all) if p50_all else None
        if old_ratio is not None and old_ratio > warn_ratio:
            low_status, convergence = "不收敛", "否"
            low_reason = (
                f"P75/P25={old_ratio:.2f}，超过 {warn_ratio:g}，不建议给单一价格带"
            )
        elif old_ratio is not None and old_ratio <= max_ratio and (
            old_rel is None or old_rel <= 0.30
        ):
            low_status, convergence = "已出带", "是"
        elif old_ratio is not None:
            low_status, convergence = "已出带", "偏宽"
            low_reason = f"P75/P25={old_ratio:.2f}，带宽偏宽"
        else:
            low_status = "已出带"
        ratio, rel = old_ratio, old_rel
        band_text = (
            f"{p25_all:.2f}–{p75_all:.2f}"
            if low_status == "已出带"
            and p25_all is not None
            and p75_all is not None
            else ""
        )
        if low_status == "不收敛":
            confidence = "低"
        elif (
            shop_count >= high_shops
            and listing_count >= high_listings
            and old_ratio is not None
            and old_ratio <= max_ratio
            and (max_share is None or max_share <= max_shop_share)
        ):
            confidence = "高"
        elif (
            shop_count >= min_shops
            and listing_count >= min_listings
            and old_ratio is not None
            and old_ratio <= warn_ratio
        ):
            confidence = "中"
        else:
            confidence = "低"
    elif (
        low_p10 is None
        or low_upper is None
        or anchor_shop_count < min_shops
        or anchor_listing_count < min_listings
    ):
        low_status = "样本不足"
        low_reason = (
            f"低价锚点 {anchor_listing_count} 条 / {anchor_shop_count} 家；"
            f"低于店铺≥{min_shops}、listing≥{min_listings}，不出正式低价带"
        )
        convergence = ""
    else:
        ratio = low_upper / low_p10 if low_p10 else None
        rel = (low_upper - low_p10) / low_p10 if low_p10 else None
        if ratio is not None and ratio > warn_ratio:
            low_status, convergence = "不收敛", "否"
            low_reason = (
                f"低价带上限/下限={ratio:.2f}，超过 {warn_ratio:g}，低尾离散过大"
            )
        elif ratio is not None and ratio <= max_ratio:
            low_status, convergence = "已出带", "是"
        else:
            low_status, convergence = "已出带", "偏宽"
            low_reason = f"低价带上限/下限={ratio:.2f}，带宽偏宽"
        if low_status == "已出带":
            band_text = f"{low_p10:.2f}–{low_upper:.2f}"

        if (
            anchor_shop_count >= high_shops
            and anchor_listing_count >= high_listings
            and ratio is not None
            and ratio <= max_ratio
            and (anchor_max_share is None or anchor_max_share <= max_shop_share)
        ):
            confidence = "高"
        elif (
            anchor_shop_count >= min_shops
            and anchor_listing_count >= min_listings
            and ratio is not None
            and ratio <= warn_ratio
        ):
            confidence = "中"
        else:
            confidence = "低"

    # 样本不足时不再空着：围绕主流价给一个 ±10% 的参考带。
    reference_low = None
    reference_high = None
    main_price = mainstream.get("主流价")
    if (
        low_status == "样本不足"
        and isinstance(main_price, (int, float))
        and float(main_price) > 0
    ):
        reference_low = float(main_price) * 0.95
        reference_high = float(main_price) * 1.05
        band_text = f"{reference_low:.2f}–{reference_high:.2f}"
        fallback_note = "样本不足，按主流价 ±5% 给出参考带"
        low_reason = "；".join(part for part in (low_reason, fallback_note) if part)

    notes: list[str] = []
    if low_reason:
        notes.append(low_reason)
    if (
        use_low
        and anchor_max_share is not None
        and anchor_max_share > max_shop_share
        and low_status == "已出带"
    ):
        notes.append(f"低价锚点单店占比 {anchor_max_share:.0%}，样本集中")
    if outlier_count:
        notes.append(f"IQR 剔除 {outlier_count} 条极值（记录保留在明细）")
    if low_status == "不收敛":
        notes.append("请按规格/店铺复核，或拆分后再查")
    mainstream_hint = str(mainstream.get("主流价提示") or "")
    if mainstream_hint:
        notes.append(mainstream_hint)

    low_hint = low_reason
    if (
        use_low
        and anchor_max_share is not None
        and anchor_max_share > max_shop_share
        and low_status == "已出带"
    ):
        share_note = f"低价锚点单店占比 {anchor_max_share:.0%}，样本集中"
        low_hint = "；".join(part for part in (low_hint, share_note) if part)
    if not use_low:
        low_status_display = "已关闭"
        low_hint = "低价带已关闭，使用 P25–P75"
    else:
        low_status_display = low_status

    return {
        "样本状态": low_status,
        "价格带": band_text,
        **mainstream,
        "主带P25": _round(diag_p25),
        "主带P50": _round(diag_p50),
        "主带P75": _round(diag_p75),
        "观察带P10": _round(observation_low),
        "观察带P90": _round(observation_high),
        "最低": _round(minimum),
        "最高": _round(maximum),
        "合格listing数": listing_count,
        "合格店铺数": shop_count,
        "单店最大占比": round(max_share, 4) if max_share is not None else None,
        "带宽比": round(ratio, 3) if ratio is not None else None,
        "相对带宽": round(rel, 3) if rel is not None else None,
        "收敛": convergence,
        "可信度": confidence,
        "不收敛原因": low_reason,
        "主价格口径": main_source,
        "划线价中位": (
            _round(statistics.median(reserve_values)) if reserve_values else None
        ),
        "剔除极值数": outlier_count,
        "低价带下限": _round(
            reference_low if reference_low is not None else (low_p10 if use_low else None)
        ),
        "低价带上限": _round(
            reference_high if reference_high is not None else (low_upper if use_low else None)
        ),
        "低价带P5": _round(low_p5) if use_low else None,
        "低价带P10": _round(low_p10) if use_low else None,
        "低价带P25": _round(low_p25) if use_low else None,
        "低价带P50": _round(low_p50) if use_low else None,
        "最低可信价": _round(min_trust) if use_low else None,
        "低价带样本": (
            f"{anchor_listing_count} 条 / {anchor_shop_count} 家"
            if use_low
            else "已关闭"
        ),
        "低价锚点listing数": anchor_listing_count if use_low else 0,
        "低价锚点店铺数": anchor_shop_count if use_low else 0,
        "低价锚点单店最大占比": (
            round(anchor_max_share, 4)
            if use_low and anchor_max_share is not None
            else None
        ),
        "低价带可信度": (
            confidence if use_low and low_status == "已出带" else ("" if not use_low else "低")
        ),
        "低价带状态": low_status_display,
        "低价带提示": low_hint,
        "低价锚点允许小样": bool(allow_sample),
        "备注": "；".join(notes),
    }


def replay_band(item_snapshot: dict, settings: dict | None = None) -> dict:
    """从网页/JSON item 快照离线重算价格带。"""
    options = dict(DEFAULT_SECONDARY_SETTINGS)
    options.update(settings or {})
    result = item_snapshot.get("result") or {}
    brand = str(result.get("品牌") or "")
    accepted = []
    for row in item_snapshot.get("detail") or []:
        if row.get("分组") not in ("入池", "入池（宽松）"):
            continue
        price = row.get("价格(元)")
        if price is None:
            continue
        accepted.append(
            {
                "price": float(price),
                "shop": row.get("店铺") or "",
                "price_source": row.get("价格口径") or "",
                "reserve_price": row.get("划线价"),
                "title": row.get("商品标题") or "",
            }
        )
    band = compute_band(
        accepted,
        options,
        brand=brand,
        aliases=build_brand_aliases(brand) if brand else (),
        allow_sample=bool(result.get("低价锚点允许小样", False)),
    )
    band.update(
        {
            "查询词": item_snapshot.get("query", ""),
            "样本口径": result.get("样本口径", ""),
            "品牌": brand,
            "产品": result.get("产品", ""),
            "规格": result.get("规格", ""),
        }
    )
    return band