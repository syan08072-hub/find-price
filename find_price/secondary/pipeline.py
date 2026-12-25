"""二级市场单 SKU 编排。"""

from __future__ import annotations

import statistics
import threading
import time
from collections import Counter
from datetime import datetime
from math import ceil

from ..config import AppConfig
from ..service import BatchOptions, ItemResult, default_client_factory
from .collector import SecondarySearcher
from .gate import _is_small_size, gate_item
from .mainstream import blank_mainstream
from .pricing import resolve_price
from .schema import DEFAULT_SECONDARY_SETTINGS, SkuSpec
from .shops import classify_shop
from .spec_extract import COMMON_BRANDS, build_sku_spec, normalize_text, size_text
from .stats import compute_band, low_anchor_reason


def secondary_settings(config: AppConfig, options: BatchOptions | None = None) -> dict:
    settings = dict(DEFAULT_SECONDARY_SETTINGS)
    custom = getattr(config, "secondary", None) or {}
    if isinstance(custom, dict):
        settings.update(custom)
    if options is not None:
        if options.max_pages and options.max_pages > 0:
            settings["max_pages"] = options.max_pages
        if options.qps_delay is not None:
            settings["qps_delay"] = options.qps_delay
        if options.workers and options.workers > 0:
            settings["workers"] = options.workers
        if options.max_variants and options.max_variants > 0:
            settings["max_variants"] = options.max_variants
    return settings


def _blank_band(status: str, note: str) -> dict:
    return {
        "样本状态": status,
        "样本口径": "",
        "价格校验": "",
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
        "低价锚点允许小样": False,
        **blank_mainstream(note),
        "备注": note,
    }


def _row_common(item: dict, spec: SkuSpec, shop_info: dict, quote, gate) -> dict:
    return {
        "查询词": spec.raw_query,
        "商品ID": item.get("num_iid", ""),
        "商品标题": item.get("title", ""),
        "店铺": item.get("shop", ""),
        "店铺类型": shop_info["label"],
        "价格(元)": quote.price,
        "价格口径": quote.source if quote.price is not None else "",
        "划线价": quote.reserve_price,
        "券金额": quote.coupon_amount,
        "券门槛": quote.coupon_threshold,
        "销量": item.get("sales", 0),
        "各维判定": gate.dimension_text() if gate is not None else "",
        "命中检索词": " / ".join(item.get("hit_variants") or []),
        "商品链接": item.get("item_url", ""),
        "低价锚点": "",
        "低价锚点原因": "",
    }


def _shop_stats(raw_items: list[dict], accepted: list[dict], settings: dict) -> list[dict]:
    stats: dict[str, dict] = {}
    for item in raw_items:
        shop = str(item.get("shop") or "")
        shop_info = classify_shop(shop, settings)
        entry = stats.setdefault(
            shop,
            {
                "店铺": shop,
                "店铺类型": shop_info["label"],
                "排除阶段": shop_info["stage"],
                "命中词": shop_info["hit"],
                "商品数": 0,
                "价格": [],
                "是否进带": "否",
            },
        )
        entry["商品数"] += 1

    for item in accepted:
        shop = str(item.get("shop") or "")
        entry = stats.get(shop)
        if entry is not None:
            entry["价格"].append(float(item["price"]))
            entry["是否进带"] = "是"

    rows: list[dict] = []
    for entry in stats.values():
        prices = entry.pop("价格")
        entry["价格中位"] = round(sorted(prices)[len(prices) // 2], 2) if prices else None
        entry["最低"] = round(min(prices), 2) if prices else None
        entry["最高"] = round(max(prices), 2) if prices else None
        rows.append(entry)
    rows.sort(key=lambda row: (row["店铺类型"] != "二级市场", row["店铺"]))
    return rows


def _loose_product_candidate(gate) -> bool:
    """只有“型号/产品”一维未确认，且命中的产品词较多时，才允许价格带内宽松入池。"""
    unknown = [item for item in gate.dimensions if item.status == "UNCONFIRMED"]
    if not unknown or any(item.name != "型号/产品" for item in unknown):
        return False
    dimension = next(item for item in gate.dimensions if item.name == "型号/产品")
    hits = len(dimension.observed.split()) if dimension.observed else 0
    expected = len(dimension.expected.split()) if dimension.expected else 0
    if hits < 2:
        return False
    return expected == 0 or hits >= ceil(expected * 0.5)


def _item_main_price(item: ItemResult) -> float | None:
    result = item.result or {}
    price = result.get("主流价")
    if isinstance(price, (int, float)) and float(price) > 0:
        return float(price)
    prices = [
        float(row["价格(元)"])
        for row in (item.detail or [])
        if row.get("分组") in ("入池", "入池（宽松）")
        and isinstance(row.get("价格(元)"), (int, float))
    ]
    return statistics.median(prices) if prices else None


def _mark_size_inversion(
    item: ItemResult,
    smaller: SkuSpec,
    larger: SkuSpec,
    smaller_price: float,
    larger_price: float,
) -> None:
    result = item.result or {}
    small_text = size_text(smaller.sizes[0])
    large_text = size_text(larger.sizes[0])
    message = (
        f"规格倒挂：{large_text} 主流价 {larger_price:.2f} "
        f"< {small_text} {smaller_price:.2f}"
    )
    result["价格校验"] = message
    result["样本状态"] = "数据异常"
    result["价格带"] = ""
    result["低价带下限"] = None
    result["低价带上限"] = None
    result["主流价"] = None
    result["主流价原始"] = None
    result["主流价方式"] = "数据异常"
    result["低价带状态"] = "数据异常"
    result["低价带可信度"] = "低"
    result["可信度"] = "低"
    existing = result.get("备注") or ""
    result["备注"] = "；".join(
        part
        for part in (
            existing,
            message + "，疑似价格对应小规格/SKU，已隐藏价格带",
        )
        if part
    )
    item.result = result


def _apply_size_price_checks(
    items: list[ItemResult],
    skus: list,
    settings: dict,
) -> None:
    """同一品牌/产品/版本下，大规格主流价不应低于小规格；倒挂时隐藏大规格价格带。"""
    tolerance = float(settings.get("size_price_tolerance", 0.05))
    groups: dict[tuple, list[tuple[float, str, float, ItemResult, SkuSpec]]] = {}
    for index, item in enumerate(items):
        if item.status != "done" or item.kind != "secondary":
            continue
        spec = skus[index] if index < len(skus) else None
        if not isinstance(spec, SkuSpec):
            spec = build_sku_spec(index, raw_query=item.query)
        if spec.status != "OK" or spec.form == "set" or len(spec.sizes) != 1:
            continue
        size = spec.sizes[0]
        if size.unit not in ("ml", "g") or size.value <= 0:
            continue
        price = _item_main_price(item)
        if price is None:
            continue
        key = (
            normalize_text(spec.brand),
            normalize_text(spec.product),
            spec.form,
            spec.version,
            spec.generation,
            tuple(normalize_text(value) for value in spec.color_scent),
        )
        groups.setdefault(key, []).append(
            (size.value, size.unit, price, item, spec)
        )

    for entries in groups.values():
        if len(entries) < 2:
            continue
        entries.sort(key=lambda entry: entry[0])
        for smaller, larger in zip(entries, entries[1:]):
            small_value, small_unit, small_price, _, small_spec = smaller
            large_value, large_unit, large_price, large_item, large_spec = larger
            if small_unit != large_unit:
                continue
            if large_value <= small_value * 1.05:
                continue
            if large_price < small_price * (1 - tolerance):
                _mark_size_inversion(
                    large_item,
                    small_spec,
                    large_spec,
                    small_price,
                    large_price,
                )


def run_secondary_batch(
    *,
    queries: list[str],
    skus: list,
    config: AppConfig,
    options: BatchOptions,
    client_factory=None,
    progress=None,
    cancel_event: threading.Event | None = None,
) -> list[ItemResult]:
    settings = secondary_settings(config, options)
    factory = client_factory or default_client_factory
    client = factory(config)
    searcher = SecondarySearcher(
        client,
        adzone_id=config.adzone_id,
        method=config.method,
        page_size=config.page_size,
        qps_delay=float(settings.get("qps_delay", config.qps_delay)),
        max_pages=int(settings.get("max_pages", 3)),
        workers=int(settings.get("workers", 1)),
        client_factory=lambda: factory(config),
    )

    items: list[ItemResult] = []
    total = len(queries)
    processed = 0

    for index, query in enumerate(queries):
        item_result = ItemResult(index=index, query=query, kind="secondary")
        items.append(item_result)

        if cancel_event is not None and cancel_event.is_set():
            for pending in items[index:]:
                if pending.status == "pending":
                    pending.status = "cancelled"
            break

        started = time.time()
        spec = skus[index] if index < len(skus) else build_sku_spec(index, raw_query=query)
        if not isinstance(spec, SkuSpec):
            spec = build_sku_spec(index, raw_query=query)

        if spec.status != "OK":
            item_result.status = "failed"
            item_result.error = "；".join(spec.notes) or "规格无法锁定"
            processed += 1
            if progress is not None:
                progress(item_result, processed, total)
            continue

        query_text = spec.product or spec.raw_query
        sample_scope = options.mode == "secondary_sample" or bool(
            options.allow_sample
        ) or bool(settings.get("allow_sample", False))
        allow_sample = sample_scope or (
            bool(spec.sizes) and _is_small_size(spec.sizes[0], query_text)
        )

        try:
            raw_items, recall = searcher.search_all(
                spec,
                settings,
                max_pages=int(settings.get("max_pages", 3)),
            )
            recall_errors = recall.get("errors") or []
            if not raw_items and recall_errors:
                item_result.status = "failed"
                item_result.error = "；".join(
                    str(error.get("error") or "") for error in recall_errors
                )[:500] or "采集失败"
                item_result.meta = {
                    "elapsed_seconds": round(time.time() - started, 1),
                    "variants": recall.get("variants", []),
                    "variant_count": recall.get("variant_count", 0),
                    "api_calls": recall.get("api_calls", 0),
                    "recall_errors": recall_errors,
                }
                processed += 1
                if progress is not None:
                    progress(item_result, processed, total)
                continue

            accepted: list[dict] = []
            unknown: list[dict] = []
            unknown_candidates: list[dict] = []
            rejected: list[dict] = []
            accepted_rows: list[dict] = []
            unknown_rows: list[dict] = []
            rejected_rows: list[dict] = []
            price_sources: Counter = Counter()
            shop_types: Counter = Counter()

            known_brands = list(COMMON_BRANDS)
            for brand in options.brand_keywords or config.brand_keywords or []:
                if brand and brand not in known_brands:
                    known_brands.append(brand)
            if spec.brand and spec.brand not in known_brands:
                known_brands.append(spec.brand)

            for raw in raw_items:
                shop = str(raw.get("shop") or "")
                shop_info = classify_shop(shop, settings)
                shop_types[shop_info["label"]] += 1

                quote = resolve_price(raw, settings)
                gate = None

                if shop_info["code"] != "SECONDARY":
                    row = _row_common(raw, spec, shop_info, quote, gate)
                    row.update(
                        {
                            "分组": "剔除",
                            "剔除阶段": "店铺",
                            "剔除原因": f"{shop_info['stage']}：{shop_info['hit']}",
                            "闸门结论": "",
                            "原因": f"{shop_info['stage']}：{shop_info['hit']}",
                        }
                    )
                    rejected.append(row)
                    rejected_rows.append(row)
                    continue

                if quote.price is None:
                    row = _row_common(raw, spec, shop_info, quote, gate)
                    row.update(
                        {
                            "分组": "剔除",
                            "剔除阶段": "价格",
                            "剔除原因": "价格无效或为 9999/低于下限/高于上限",
                            "闸门结论": "",
                            "原因": "价格无效",
                        }
                    )
                    rejected.append(row)
                    rejected_rows.append(row)
                    continue

                gate = gate_item(
                    spec,
                    str(raw.get("title") or ""),
                    known_brands=known_brands,
                    title_reject=list(settings.get("title_reject") or []),
                    allow_sample=sample_scope,
                )
                row = _row_common(raw, spec, shop_info, quote, gate)
                row.update(
                    {
                        "价格来源": quote.source,
                        "商品链接": raw.get("item_url", ""),
                    }
                )

                if gate.verdict == "PASS":
                    accepted_item = {
                        **raw,
                        "price": quote.price,
                        "price_source": quote.source,
                        "reserve_price": quote.reserve_price,
                    }
                    accepted.append(accepted_item)
                    price_sources[quote.source] += 1
                    anchor_ok, anchor_reason = low_anchor_reason(
                        {
                            "title": raw.get("title", ""),
                            "price_source": quote.source,
                        },
                        brand=spec.brand,
                        aliases=spec.brand_aliases,
                        allow_sample=allow_sample,
                        settings=settings,
                    )
                    row.update(
                        {
                            "分组": "入池",
                            "闸门结论": "PASS",
                            "原因": "",
                            "低价锚点": "是" if anchor_ok else "否",
                            "低价锚点原因": anchor_reason,
                        }
                    )
                    accepted_rows.append(row)
                elif gate.verdict == "UNCONFIRMED":
                    row.update(
                        {
                            "分组": "未确认",
                            "闸门结论": "UNCONFIRMED",
                            "原因": "；".join(gate.notes),
                        }
                    )
                    unknown.append(row)
                    unknown_rows.append(row)
                    unknown_candidates.append(
                        {
                            "raw": raw,
                            "quote": quote,
                            "gate": gate,
                            "shop_info": shop_info,
                            "row": row,
                        }
                    )
                else:
                    row.update(
                        {
                            "分组": "剔除",
                            "剔除阶段": "闸门",
                            "剔除原因": "；".join(gate.notes),
                            "闸门结论": "REJECT",
                            "原因": "；".join(gate.notes),
                        }
                    )
                    rejected.append(row)
                    rejected_rows.append(row)

            band = compute_band(
                accepted,
                settings,
                brand=spec.brand,
                aliases=spec.brand_aliases,
                allow_sample=allow_sample,
            )
            loose_count = 0
            tolerance = float(settings.get("loose_price_tolerance", 0.1))
            strict_prices = [
                float(item["price"]) for item in accepted if item.get("price") is not None
            ]
            anchor_low = anchor_high = None
            anchor_label = ""
            if (
                band.get("样本状态") == "已出带"
                and band.get("主带P25") is not None
                and band.get("主带P75") is not None
            ):
                anchor_low = float(band["主带P25"]) * (1 - tolerance)
                anchor_high = float(band["主带P75"]) * (1 + tolerance)
                anchor_label = "初带"
            elif len(strict_prices) >= 2:
                anchor_median = statistics.median(strict_prices)
                anchor_low = anchor_median * (1 - max(tolerance, 0.15))
                anchor_high = anchor_median * (1 + max(tolerance, 0.15))
                anchor_label = "参考价"
            if anchor_low is not None and anchor_high is not None and unknown_candidates:
                remaining: list[dict] = []
                for candidate in unknown_candidates:
                    price = candidate["quote"].price
                    if (
                        price is not None
                        and anchor_low <= float(price) <= anchor_high
                        and _loose_product_candidate(candidate["gate"])
                    ):
                        accepted.append(
                            {
                                **candidate["raw"],
                                "price": candidate["quote"].price,
                                "price_source": candidate["quote"].source,
                                "reserve_price": candidate["quote"].reserve_price,
                            }
                        )
                        price_sources[candidate["quote"].source] += 1
                        row = candidate["row"]
                        anchor_ok, anchor_reason = low_anchor_reason(
                            {
                                "title": candidate["raw"].get("title", ""),
                                "price_source": candidate["quote"].source,
                            },
                            brand=spec.brand,
                            aliases=spec.brand_aliases,
                            allow_sample=allow_sample,
                            settings=settings,
                        )
                        row.update(
                            {
                                "分组": "入池（宽松）",
                                "闸门结论": "PASS（宽松）",
                                "原因": f"产品词部分命中，价格在{anchor_label}附近",
                                "低价锚点": "是" if anchor_ok else "否",
                                "低价锚点原因": anchor_reason,
                            }
                        )
                        accepted_rows.append(row)
                        loose_count += 1
                    else:
                        remaining.append(candidate)
                if loose_count:
                    unknown_rows = [candidate["row"] for candidate in remaining]
                    unknown = unknown_rows
                    band = compute_band(
                accepted,
                settings,
                brand=spec.brand,
                aliases=spec.brand_aliases,
                allow_sample=allow_sample,
            )

            band.update(
                {
                    "查询词": spec.raw_query,
                    "品牌": spec.brand,
                    "产品": spec.product,
                    "规格": size_text(spec.sizes[0]) if spec.sizes else "未指定",
                    "宽松入池": loose_count,
                }
            )
            match_notes: list[str] = []
            if options.mode == "secondary_sample":
                band["样本口径"] = "小样"
                match_notes.append(
                    "小样口径：小样/试用装标题不剔除；规格仍严格匹配"
                )
            elif sample_scope:
                band["样本口径"] = "含小样"
                match_notes.append("已允许小样/试用装，价格带可能混合")
            else:
                band["样本口径"] = "正装"
            if not spec.brand:
                match_notes.append("未识别品牌，按产品名匹配")
            if spec.form == "set":
                match_notes.append("套装/组合，按套装名匹配，不锁定单一规格")
            elif not spec.sizes:
                match_notes.append("未提供规格，按品牌+产品匹配；价格为商品级最低 SKU 价")
            if loose_count:
                match_notes.append(
                    f"含 {loose_count} 条宽松入池（产品词部分命中，价格在{anchor_label} ±{max(tolerance, 0.15):.0%} 内）"
                )
            if match_notes:
                existing_note = band.get("备注") or ""
                band["备注"] = "；".join(
                    match_notes + ([existing_note] if existing_note else [])
                )
            band.setdefault("价格校验", "")
            item_result.result = band
            item_result.status = "done"
            item_result.detail = accepted_rows + unknown_rows + rejected_rows
            item_result.rejected = rejected_rows
            item_result.unknown = unknown_rows
            item_result.shop_stats = _shop_stats(raw_items, accepted, settings)
            item_result.summary = {
                "入池": len(accepted),
                "严格入池": len(accepted) - loose_count,
                "宽松入池": loose_count,
                "PASS": len(accepted) - loose_count,
                "UNCONFIRMED": len(unknown_rows),
                "REJECT": len(rejected),
                "低价锚点入池": sum(
                    1 for row in accepted_rows if row.get("低价锚点") == "是"
                ),
                "店铺类型": dict(shop_types),
                "价格口径": dict(price_sources),
                "原始条数": len(raw_items),
                "检索档数": recall.get("variant_count", 0),
                "API调用数": recall.get("api_calls", 0),
            }
            item_result.meta = {
                "elapsed_seconds": round(time.time() - started, 1),
                "variants": recall.get("variants", []),
                "variant_count": recall.get("variant_count", 0),
                "api_calls": recall.get("api_calls", 0),
                "recall_errors": recall.get("errors", []),
                "captured_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
        except Exception as exc:  # 单条失败不中断整批
            item_result.status = "failed"
            item_result.error = f"{type(exc).__name__}: {exc}"

        processed += 1
        if progress is not None:
            progress(item_result, processed, total)

    _apply_size_price_checks(items, skus, settings)
    return items
