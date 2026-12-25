"""关键词搜索：调用淘宝客物料搜索接口，翻页并去重。"""

from __future__ import annotations

import re
import time
from typing import Any

from .item_ids import stable_item_id
from .taobao_client import MockClient, TaobaoClient, TaobaoError

DEFAULT_METHOD = "taobao.tbk.dg.material.optional.upgrade"

_RESPONSE_KEYS = (
    "tbk_dg_material_optional_upgrade_response",
    "tbk_dg_material_optional_response",
)

# 接口对带数量、版本词、容量后缀的长查询经常直接返回“无结果”，需要逐级简化
_QUANTITY_SUFFIX_RE = re.compile(r"\s*[*×xX]\s*\d+\s*(?:pcs|件|支|瓶|个|盒)?\s*$")
_QUALIFIER_RE = re.compile(r"(国产版|升级版|全新版|新版|国产|升级|全新)")
_SIZE_RE = re.compile(r"\s*\d+(?:\.\d+)?\s*(?:ml|g|kg|克|毫升|oz)(?![a-zA-Z])", re.IGNORECASE)
_PACKAGE_RE = re.compile(
    r"\s*\d+(?:\.\d+)?\s*(?:片|支|对|袋|包|粒|颗|条)\s*(?:装)?\s*(?:/\s*(?:盒|袋|包|支))?\s*$"
)
_LOOSE_UNIT_RE = re.compile(r"\s*/\s*(?:盒|袋|包|支)\s*$")


def build_query_variants(keyword: str) -> list[str]:
    """按“原词 → 去数量 → 去版本词 → 去容量”的顺序生成检索词。"""
    base = keyword.replace("＊", "*").strip()
    without_quantity = _QUANTITY_SUFFIX_RE.sub("", base).strip()
    without_qualifier = _QUALIFIER_RE.sub("", without_quantity).strip()
    without_size = _SIZE_RE.sub("", without_qualifier).strip()
    without_package = _LOOSE_UNIT_RE.sub("", _PACKAGE_RE.sub("", without_size)).strip()

    variants: list[str] = []
    for candidate in (
        base,
        without_quantity,
        without_qualifier,
        without_size,
        without_package,
    ):
        if candidate and candidate not in variants:
            variants.append(candidate)
    return variants


def _is_no_result(exc: TaobaoError) -> bool:
    return str(exc.code) == "15" and str(exc.sub_code) == "50001"


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _to_int(value: Any) -> int:
    try:
        return int(float(str(value).replace(",", "").strip()))
    except (TypeError, ValueError):
        return 0


def _absolute_url(url: str) -> str:
    url = (url or "").strip()
    if url.startswith("//"):
        return "https:" + url
    return url


def _parse_upgrade_item(raw: dict) -> dict | None:
    """taobao.tbk.dg.material.optional.upgrade 的嵌套结构。"""
    basic = raw.get("item_basic_info") or {}
    promotion = raw.get("price_promotion_info") or {}
    publish = raw.get("publish_info") or {}

    item_id = stable_item_id(
        raw,
        basic,
        price=promotion.get("zk_final_price") or promotion.get("reserve_price"),
        title=str(basic.get("title") or ""),
    )
    title = str(basic.get("title") or "").strip()
    price = _to_float(promotion.get("reserve_price"))
    if not item_id or not title or price is None:
        return None

    link = _absolute_url(publish.get("click_url") or publish.get("coupon_share_url"))
    if not link:
        link = _absolute_url(raw.get("item_url") or "")
    return {
        "num_iid": str(item_id),
        "title": title,
        "price": price,
        "shop": str(basic.get("shop_title") or "").strip(),
        "sales": _to_int(basic.get("volume")),
        "item_url": link,
        "click_url": _absolute_url(publish.get("click_url")),
    }


def _parse_legacy_item(raw: dict) -> dict | None:
    """旧版平铺结构（兼容保留）。"""
    num_iid = raw.get("num_iid") or raw.get("item_id") or raw.get("auction_id")
    title = str(raw.get("title") or raw.get("item_title") or "").strip()
    price = _to_float(raw.get("reserve_price") or raw.get("price"))
    if not num_iid or not title or price is None:
        return None

    item_url = _absolute_url(raw.get("item_url") or "")
    if not item_url:
        item_url = f"https://item.taobao.com/item.htm?id={num_iid}"
    return {
        "num_iid": str(num_iid),
        "title": title,
        "price": price,
        "shop": str(raw.get("shop_title") or raw.get("nick") or "").strip(),
        "sales": _to_int(raw.get("volume")),
        "item_url": item_url,
        "click_url": _absolute_url(raw.get("click_url")),
    }


def extract_items(data: dict) -> list[dict]:
    """兼容升级版嵌套结构、simplify 扁平结构与旧版结构。"""
    payload: Any = data
    for key in _RESPONSE_KEYS:
        if key in data:
            payload = data[key]
            break

    result_list = payload.get("result_list") if isinstance(payload, dict) else None
    if isinstance(result_list, list):
        raw_items = result_list
    elif isinstance(result_list, dict):
        raw_items = result_list.get("map_data") or []
    else:
        raw_items = []
    if not isinstance(raw_items, list):
        return []

    items: list[dict] = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        parsed = _parse_upgrade_item(raw) if "item_basic_info" in raw else _parse_legacy_item(raw)
        if parsed:
            items.append(parsed)
    return items


class TaobaoSearcher:
    def __init__(self, client: TaobaoClient | MockClient, adzone_id: str, page_size: int = 100,
                 max_pages: int = 2, qps_delay: float = 0.6, method: str = DEFAULT_METHOD):
        self.client = client
        self.adzone_id = adzone_id
        self.page_size = page_size
        self.max_pages = max_pages
        self.qps_delay = qps_delay
        self.method = method
        self.last_query = ""

    def _search_once(self, keyword: str, max_pages: int | None = None) -> list[dict]:
        pages = max_pages if max_pages and max_pages > 0 else self.max_pages
        collected: dict[str, dict] = {}
        for page_no in range(1, pages + 1):
            data = self.client.call(
                self.method,
                q=keyword,
                adzone_id=self.adzone_id,
                page_size=self.page_size,
                page_no=page_no,
            )
            page_items = extract_items(data)
            for item in page_items:
                collected.setdefault(item["num_iid"], item)
            if len(page_items) < self.page_size:
                break
            if page_no < pages:
                time.sleep(self.qps_delay)

        # 同一标题 + 同价的重复铺货只保留一条
        deduped: dict[tuple[str, float], dict] = {}
        for item in collected.values():
            deduped.setdefault((item["title"], item["price"]), item)
        return list(deduped.values())

    def search_query(self, keyword: str, max_pages: int | None = None) -> list[dict]:
        """按指定检索词搜索；无结果时返回空列表而不是抛错。"""
        try:
            return self._search_once(keyword, max_pages=max_pages)
        except TaobaoError as exc:
            if _is_no_result(exc):
                return []
            raise

    def search(self, keyword: str) -> list[dict]:
        """依次尝试简化后的检索词，返回首个有结果的查询结果。"""
        items, _ = self.search_matched(keyword, lambda _query, raw: raw)
        return items

    def search_matched(self, keyword: str, select_fn) -> tuple[list[dict], list[dict]]:
        """逐级简化检索词，返回首个能通过 select_fn 过滤的结果。

        select_fn(query, raw_items) 返回过滤后的匹配列表；为空则继续尝试下一档检索词。
        """
        for candidate in build_query_variants(keyword):
            try:
                items = self._search_once(candidate)
            except TaobaoError as exc:
                if _is_no_result(exc):
                    continue
                raise
            if not items:
                continue
            matched = select_fn(candidate, items)
            if matched:
                self.last_query = candidate
                return items, matched
        self.last_query = keyword
        return [], []