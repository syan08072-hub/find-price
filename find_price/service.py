"""批量查询编排：CLI 与 Web 共用，不含 tqdm/HTTP。"""

from __future__ import annotations

import statistics
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Literal

from .analysis import build_result
from .config import AppConfig
from .matcher import select_items
from .search import TaobaoSearcher, build_query_variants
from .taobao_client import MockClient, TaobaoClient, TaobaoError

Mode = Literal[
    "brand_official",
    "any_flagship",
    "all_shops",
    "secondary",
    "secondary_sample",
]

MODE_LABELS = {
    "brand_official": "品牌官方旗舰店",
    "any_flagship": "旗舰店（优先品牌官方）",
    "all_shops": "全部店铺",
    "secondary": "站外二级市场",
    "secondary_sample": "二级市场·小样",
}


def merge_brand_keywords(base: list[str], extra: list[str]) -> list[str]:
    """合并品牌词并去重；输入清单里的品牌列会自动参与官方旗舰店判断。"""
    merged: list[str] = []
    seen: set[str] = set()
    for word in list(base) + list(extra):
        cleaned = str(word).strip()
        key = cleaned.lower()
        if cleaned and key not in seen:
            seen.add(key)
            merged.append(cleaned)
    return merged


@dataclass
class BatchOptions:
    mode: Mode = "brand_official"
    top_n: int | None = None
    max_pages: int | None = None
    qps_delay: float | None = None
    workers: int | None = None
    max_variants: int | None = None
    allow_sample: bool | None = None
    relevance_threshold: float | None = None
    brand_keywords: list[str] | None = None


@dataclass
class ItemResult:
    index: int
    query: str
    status: Literal["pending", "done", "failed", "cancelled"] = "pending"
    kind: Literal["flagship", "all_shops", "secondary"] | None = None
    result: dict | None = None
    detail: list[dict] | None = field(default=None)
    summary: dict | None = None
    error: str | None = None
    rejected: list[dict] | None = field(default=None)
    unknown: list[dict] | None = field(default=None)
    shop_stats: list[dict] | None = field(default=None)
    meta: dict | None = None

    def to_dict(self) -> dict:
        payload = {"index": self.index, "query": self.query, "status": self.status}
        if self.kind:
            payload["kind"] = self.kind
        if self.error:
            payload["error"] = self.error
        if self.result is not None:
            payload["result"] = self.result
        if self.detail is not None:
            payload["detail"] = self.detail
        if self.summary is not None:
            payload["summary"] = self.summary
        if self.rejected is not None:
            payload["rejected"] = self.rejected
        if self.unknown is not None:
            payload["unknown"] = self.unknown
        if self.shop_stats is not None:
            payload["shop_stats"] = self.shop_stats
        if self.meta is not None:
            payload["meta"] = self.meta
        return payload


ProgressFn = Callable[[ItemResult, int, int], None]
ClientFactory = Callable[[AppConfig], object]


def default_client_factory(config: AppConfig) -> TaobaoClient:
    return TaobaoClient(
        app_key=config.app_key,
        app_secret=config.app_secret,
        gateway=config.gateway,
        timeout=config.timeout,
        max_retries=config.max_retries,
    )


def _detail_rows(keyword: str, search_term: str, matched: list[dict], top_n: int) -> list[dict]:
    rows: list[dict] = []
    for rank, item in enumerate(matched[:top_n], 1):
        rows.append(
            {
                "查询词": keyword,
                "检索词": search_term,
                "价格排名": rank,
                "商品标题": item["title"],
                "原价(元)": round(item["price"], 2),
                "出价店铺": item["shop"],
                "销量": item["sales"],
                "商品ID": item["num_iid"],
                "商品链接": item["item_url"],
                "匹配度": item["match"],
            }
        )
    return rows


def _summary_row(keyword: str, search_term: str, matched: list[dict], now: str) -> dict:
    if not matched:
        return {
            "查询词": keyword,
            "检索词": search_term,
            "匹配数": 0,
            "最低原价": None,
            "中位原价": None,
            "平均原价": None,
            "最低价商品": "",
            "最低价店铺": "",
            "最低价链接": "",
            "抓取时间": now,
        }
    prices = [item["price"] for item in matched]
    return {
        "查询词": keyword,
        "检索词": search_term,
        "匹配数": len(matched),
        "最低原价": round(min(prices), 2),
        "中位原价": round(statistics.median(prices), 2),
        "平均原价": round(statistics.mean(prices), 2),
        "最低价商品": matched[0]["title"],
        "最低价店铺": matched[0]["shop"],
        "最低价链接": matched[0]["item_url"],
        "抓取时间": now,
    }


def make_searcher(
    config: AppConfig,
    options: BatchOptions,
    client: TaobaoClient | MockClient,
) -> TaobaoSearcher:
    return TaobaoSearcher(
        client=client,
        adzone_id=config.adzone_id,
        page_size=config.page_size,
        max_pages=options.max_pages if options.max_pages and options.max_pages > 0 else config.max_pages,
        qps_delay=options.qps_delay if options.qps_delay is not None else config.qps_delay,
        method=config.method,
    )


def _select(query: str, items: list[dict], threshold: float) -> list[dict]:
    return select_items(query, items, threshold=threshold, remove_outliers=False)


def run_batch(
    *,
    queries: list[str],
    config: AppConfig,
    options: BatchOptions,
    client_factory: ClientFactory | None = None,
    progress: ProgressFn | None = None,
    cancel_event: threading.Event | None = None,
    skus: list | None = None,
) -> list[ItemResult]:
    """按输入顺序处理全部商品；单条失败不影响整批。"""
    if options.mode not in MODE_LABELS:
        raise ValueError(f"未知的查询口径: {options.mode}")
    if options.mode in ("secondary", "secondary_sample"):
        from .secondary.pipeline import run_secondary_batch

        return run_secondary_batch(
            queries=queries,
            skus=skus or [],
            config=config,
            options=options,
            client_factory=client_factory,
            progress=progress,
            cancel_event=cancel_event,
        )

    factory = client_factory or default_client_factory
    client = factory(config)
    searcher = make_searcher(config, options, client)
    threshold = (
        options.relevance_threshold
        if options.relevance_threshold is not None
        else config.relevance_threshold
    )
    brand_keywords = options.brand_keywords or config.brand_keywords
    top_n = options.top_n if options.top_n and options.top_n > 0 else config.top_n
    captured_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    items = [ItemResult(index=index, query=query) for index, query in enumerate(queries)]
    processed = 0
    total = len(items)

    for item in items:
        if cancel_event is not None and cancel_event.is_set():
            for pending in items[item.index:]:
                if pending.status == "pending":
                    pending.status = "cancelled"
            break

        search_keyword = config.aliases.get(item.query, item.query)
        searcher.last_query = ""
        try:
            if options.mode == "all_shops":
                _raw, matched = searcher.search_matched(
                    search_keyword,
                    lambda query, raw: _select(query, raw, threshold),
                )
                search_term = searcher.last_query or search_keyword
                item.detail = _detail_rows(item.query, search_term, matched, top_n)
                item.summary = _summary_row(item.query, search_term, matched, captured_at)
                item.kind = "all_shops"
            else:
                raw_items, matched = searcher.search_matched(
                    search_keyword,
                    lambda query, raw: _select(query, raw, threshold),
                )
                search_term = searcher.last_query or search_keyword

                # 去掉规格再搜一次，补齐旗舰店的正装大规格
                base_query = build_query_variants(search_keyword)[-1]
                if base_query and base_query != search_term:
                    extra_items = searcher.search_query(base_query, max_pages=1)
                    if extra_items:
                        merged = {entry["num_iid"]: entry for entry in raw_items}
                        for entry in extra_items:
                            merged.setdefault(entry["num_iid"], entry)
                        raw_items = list(merged.values())
                        matched = _select(base_query, raw_items, threshold)
                        search_term = base_query

                item.result = build_result(
                    item.query,
                    search_term,
                    matched,
                    config.flagship_keywords,
                    brand_keywords,
                    brand_only=(options.mode == "brand_official"),
                )
                item.kind = "flagship"
            item.status = "done"
        except TaobaoError as exc:
            item.status = "failed"
            item.error = str(exc)
        except Exception as exc:  # 单条解析/计算异常也不能中断整批
            item.status = "failed"
            item.error = f"{type(exc).__name__}: {exc}"

        processed += 1
        if progress is not None:
            progress(item, processed, total)

    return items


def flagship_rows(items: list[ItemResult]) -> tuple[list[dict], list[dict]]:
    results = [
        item.result
        for item in items
        if item.status == "done" and item.kind == "flagship" and item.result is not None
    ]
    failed = [
        {"查询词": item.query, "失败原因": item.error or "未知错误"}
        for item in items
        if item.status == "failed"
    ]
    return results, failed


def all_shops_rows(
    items: list[ItemResult],
) -> tuple[list[dict], list[dict], list[dict]]:
    detail: list[dict] = []
    summary: list[dict] = []
    for item in items:
        if item.status == "done" and item.kind == "all_shops":
            if item.detail:
                detail.extend(item.detail)
            if item.summary is not None:
                summary.append(item.summary)
    failed = [
        {"查询词": item.query, "失败原因": item.error or "未知错误"}
        for item in items
        if item.status == "failed"
    ]
    return detail, summary, failed