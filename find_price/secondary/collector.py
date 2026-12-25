"""多档召回并集采集：每一档都必须保留规格 token。"""

from __future__ import annotations

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from ..item_ids import stable_item_id
from ..taobao_client import TaobaoClient, TaobaoError
from .schema import SkuSpec
from .spec_extract import (
    CORE_SERIES,
    clean_search_query,
    has_expected_size,
    product_tokens,
    size_text,
    strip_size_expression,
)

_RESPONSE_KEYS = (
    "tbk_dg_material_optional_upgrade_response",
    "tbk_dg_material_optional_response",
)

_PROMO_NOISE = (
    "自播专享", "自播", "专享", "包邮", "正品", "现货", "官方", "授权",
    "顺手买", "买赠", "有效期", "特价", "促销", "折扣",
)


def _is_no_result(exc: TaobaoError) -> bool:
    return str(exc.code) == "15" and str(exc.sub_code) == "50001"


def _to_int(value: Any) -> int:
    try:
        return int(float(str(value).replace(",", "").strip()))
    except (TypeError, ValueError):
        return 0


def _absolute_url(url: str) -> str:
    value = (url or "").strip()
    if value.startswith("//"):
        return "https:" + value
    return value


def _unwrap(data: dict) -> Any:
    payload: Any = data
    for key in _RESPONSE_KEYS:
        if isinstance(data, dict) and key in data:
            payload = data[key]
            break
    return payload


def _raw_items(data: dict) -> list[dict]:
    payload = _unwrap(data)
    result_list = payload.get("result_list") if isinstance(payload, dict) else None
    if isinstance(result_list, list):
        items = result_list
    elif isinstance(result_list, dict):
        items = result_list.get("map_data") or []
    else:
        items = []
    return [item for item in items if isinstance(item, dict)]


def parse_secondary_item(raw: dict) -> dict | None:
    basic = raw.get("item_basic_info") or {}
    promotion = raw.get("price_promotion_info") or {}
    publish = raw.get("publish_info") or {}

    title = str(basic.get("title") or raw.get("title") or raw.get("item_title") or "").strip()
    raw_item_id = str(raw.get("item_id") or basic.get("item_id") or "")
    item_id = stable_item_id(
        raw,
        basic,
        price=promotion.get("zk_final_price") or promotion.get("reserve_price"),
        title=title,
    )
    if not item_id or not title:
        return None

    link = _absolute_url(publish.get("click_url") or publish.get("coupon_share_url"))
    if not link:
        link = _absolute_url(raw.get("item_url") or "")
    if not link:
        link = f"https://item.taobao.com/item.htm?id={raw_item_id or item_id}"

    return {
        "num_iid": str(item_id),
        "raw_item_id": raw_item_id,
        "title": title,
        "shop": str(
            basic.get("shop_title")
            or basic.get("nick")
            or raw.get("shop_title")
            or raw.get("nick")
            or ""
        ).strip(),
        "sales": _to_int(basic.get("volume") or raw.get("volume")),
        "item_url": link,
        "click_url": _absolute_url(publish.get("click_url")),
        "reserve_price": promotion.get("reserve_price") or raw.get("reserve_price"),
        "zk_final_price": promotion.get("zk_final_price") or raw.get("zk_final_price"),
        "final_promotion_price": promotion.get("final_promotion_price")
        or raw.get("final_promotion_price"),
        "coupon_amount": promotion.get("coupon_amount") or raw.get("coupon_amount"),
        "coupon_start_fee": promotion.get("coupon_start_fee")
        or raw.get("coupon_start_fee"),
        "coupon_present": bool(
            promotion.get("coupon_amount") or raw.get("coupon_amount")
        ),
    }


def parse_secondary_items(data: dict) -> list[dict]:
    parsed: list[dict] = []
    for raw in _raw_items(data):
        item = parse_secondary_item(raw)
        if item is not None:
            parsed.append(item)
    return parsed


def _core_query(brand: str, core: str, expected) -> str:
    query = f"{brand} {core}".strip() if brand else core
    if expected is not None:
        query = f"{query} {size_text(expected)}".strip()
    return query


def build_secondary_variants(spec: SkuSpec, settings: dict) -> list[str]:
    expected = spec.sizes[0] if spec.sizes else None

    base = (spec.search_query or spec.raw_query).strip()
    candidates: list[str] = [base]

    noise_words = list(_PROMO_NOISE) + list(settings.get("title_noise") or [])
    cleaned = base
    for word in noise_words:
        if word:
            cleaned = re.sub(re.escape(word), " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    candidates.append(cleaned)

    # 系列词召回：查询描述再长，也用“品牌 + 系列 + 规格”召回一轮。
    haystack = " ".join(
        [spec.product or "", spec.raw_query or "", spec.search_query or ""]
    ).lower()
    series_used = 0
    for series in CORE_SERIES:
        if series_used >= 2:
            break
        if series.lower() in haystack:
            candidates.append(_core_query(spec.brand, series, expected))
            series_used += 1

    # 产品词召回：优先核心词，并去掉词中的色号/代数数字（色号由闸门单独校验）。
    token_used = 0
    for token in product_tokens(spec.product, spec.brand):
        if token_used >= 2:
            break
        if re.fullmatch(r"[a-z]{1,3}", token):
            continue
        cores = [token]
        split = re.match(r"^([^\d]+)(\d.*)$", token)
        if split and len(split.group(1)) >= 2:
            cores.append(split.group(1))
        for core in cores:
            if token_used >= 2:
                break
            candidates.append(_core_query(spec.brand, core, expected))
            token_used += 1

    for alias in spec.brand_aliases:
        alias = str(alias).strip()
        if (
            alias
            and alias.lower() != spec.brand.lower()
            and alias.lower() not in base.lower()
        ):
            replaced = re.sub(
                re.escape(spec.brand), alias, base, count=1, flags=re.IGNORECASE
            )
            candidates.append(re.sub(r"\s+", " ", replaced).strip())

    if spec.brand:
        without_brand = re.sub(
            re.escape(spec.brand), " ", base, count=1, flags=re.IGNORECASE
        )
        candidates.append(re.sub(r"\s+", " ", without_brand).strip())

    if expected is None:
        # 无规格约束时，再去掉 3.1g/125ml 等数字，通常能召回更多 C 店。
        candidates.append(strip_size_expression(base))

    variants: list[str] = []
    for candidate in candidates:
        candidate = clean_search_query(candidate) or candidate
        if not candidate or candidate in variants:
            continue
        # 有明确规格时，任何一档只要丢了规格 token 就跳过，避免回到模糊匹配。
        if expected is not None and not has_expected_size(candidate, expected):
            continue
        variants.append(candidate)
    if not variants:
        variants = [base]
    limit = int(settings.get("max_variants", 4) or 4)
    return variants[: max(1, limit)]


class _RateLimiter:
    """全局限速：多个线程共享，保证相邻请求的开始时间至少间隔 delay 秒。"""

    def __init__(self, delay: float) -> None:
        self.delay = max(0.0, float(delay or 0))
        self._lock = threading.Lock()
        self._next_start = 0.0

    def wait(self) -> None:
        if self.delay <= 0:
            return
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next_start)
            self._next_start = start + self.delay
        sleep_for = start - time.monotonic()
        if sleep_for > 0:
            time.sleep(sleep_for)


class SecondarySearcher:
    def __init__(
        self,
        client: TaobaoClient,
        adzone_id: str,
        *,
        method: str,
        page_size: int = 100,
        qps_delay: float = 0.6,
        max_pages: int = 3,
        workers: int = 1,
        client_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.client = client
        self.adzone_id = adzone_id
        self.method = method
        self.page_size = page_size
        self.qps_delay = qps_delay
        self.max_pages = max_pages
        self.workers = max(1, int(workers or 1))
        self.client_factory = client_factory
        if self.workers > 1 and self.client_factory is None:
            # 单例 requests.Session 不是线程安全的；没有工厂时退回串行。
            self.workers = 1
        self._local = threading.local()
        self._local.client = client
        self._calls_lock = threading.Lock()
        self._limiter = _RateLimiter(qps_delay)
        self.api_calls = 0

    def _thread_client(self):
        if self.client_factory is None:
            return self.client
        client = getattr(self._local, "client", None)
        if client is None:
            client = self.client_factory()
            self._local.client = client
        return client

    def _search_once(self, keyword: str, pages: int) -> list[dict]:
        collected: dict[str, dict] = {}
        client = self._thread_client()
        for page_no in range(1, pages + 1):
            self._limiter.wait()
            data = client.call(
                self.method,
                q=keyword,
                adzone_id=self.adzone_id,
                page_size=self.page_size,
                page_no=page_no,
            )
            with self._calls_lock:
                self.api_calls += 1
            page_items = parse_secondary_items(data)
            for item in page_items:
                collected.setdefault(item["num_iid"], item)
            if len(page_items) < self.page_size:
                break
        return list(collected.values())

    def _search_variant(
        self, variant: str, pages: int
    ) -> tuple[str, list[dict], str | None]:
        try:
            return variant, self._search_once(variant, pages), None
        except TaobaoError as exc:
            if _is_no_result(exc):
                return variant, [], None
            return variant, [], str(exc)

    def search_all(
        self, spec: SkuSpec, settings: dict, max_pages: int | None = None
    ) -> tuple[list[dict], dict]:
        pages = max_pages if max_pages and max_pages > 0 else self.max_pages
        variants = build_secondary_variants(spec, settings)
        merged: dict[str, dict] = {}
        errors: list[dict] = []

        if self.workers <= 1 or len(variants) <= 1:
            results = [self._search_variant(variant, pages) for variant in variants]
        else:
            with ThreadPoolExecutor(
                max_workers=min(self.workers, len(variants)),
                thread_name_prefix="secondary-search",
            ) as pool:
                futures = [
                    pool.submit(self._search_variant, variant, pages)
                    for variant in variants
                ]
                # 保持 variants 顺序，便于 hit_variants 和错误信息稳定。
                results = [future.result() for future in futures]

        for variant, items, error in results:
            if error:
                errors.append({"variant": variant, "error": error})
                continue
            for item in items:
                existing = merged.get(item["num_iid"])
                if existing is None:
                    item["hit_variants"] = [variant]
                    merged[item["num_iid"]] = item
                elif variant not in existing["hit_variants"]:
                    existing["hit_variants"].append(variant)

        return list(merged.values()), {
            "variants": variants,
            "variant_count": len(variants),
            "api_calls": self.api_calls,
            "errors": errors,
        }
