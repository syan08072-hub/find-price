"""只取旗舰店价格：同规格优先，没有同规格时按同款正装大规格折算。"""

from __future__ import annotations

import re
import statistics

from .spec import Spec, parse_query_spec, parse_specs, pick_full_size, pick_same_spec

TIER = "旗舰店"
PLACEHOLDER_PRICE = 9999
MIN_SIZE_RATIO = 0.5

TYPE_SAME = "同规格"
TYPE_CONVERT = "大规格换算"
TYPE_PRICE_ONLY = "仅价格"
TYPE_NONE = "未找到"


def is_flagship(shop: str, keywords: list[str]) -> bool:
    shop_name = shop or ""
    return any(keyword in shop_name for keyword in keywords)


_SHOP_SUFFIX_RE = re.compile(r"(?:官方)?(?:海外)?旗舰店$")
_SHOP_NOISE_WORDS = (
    "医疗器械",
    "化妆品",
    "个人护理",
    "洗护",
    "护肤",
    "彩妆",
    "美妆",
    "美发",
    "男士",
    "女士",
    "母婴",
    "海外",
    "国际",
    "官方",
    "自营",
    "贸易",
    "集团",
)
_BRAND_TOKEN_RE = re.compile(r"[A-Za-z]{2,}|[一-鿿]{2,}")


def _shop_brand_tokens(shop: str) -> list[str]:
    """从店铺名里提取品牌部分，用于不依赖品牌词表判断品牌官方店。"""
    name = _SHOP_SUFFIX_RE.sub("", shop or "").strip()
    for word in _SHOP_NOISE_WORDS:
        name = name.replace(word, "")
    return [token for token in _BRAND_TOKEN_RE.findall(name) if len(token) >= 2]


def _shop_brand_in_query(shop: str, query: str) -> bool:
    query_lower = (query or "").lower()
    return any(token.lower() in query_lower for token in _shop_brand_tokens(shop))


def is_brand_flagship(
    shop: str, brand_keywords: list[str], query: str | None = None
) -> bool:
    shop_lower = (shop or "").lower()
    if "旗舰店" not in shop_lower:
        return False
    if any(brand.lower() in shop_lower for brand in brand_keywords):
        return True
    # 没有品牌词表时，用店铺品牌名是否出现在查询词里来判断。
    # 这样单列粘贴「OLAY ...」「修丽可 ...」也能识别官方旗舰店。
    return bool(query) and _shop_brand_in_query(shop, query)


def _drop_low_price_outliers(items: list[dict]) -> list[dict]:
    """旗舰店内剔除明显低于中位数的可疑低价，保留官方高价。"""
    if len(items) < 3:
        return items
    median = statistics.median(item["price"] for item in items)
    if median <= 0:
        return items
    return [item for item in items if item["price"] >= median / 5]


def _form_matches(query: str, title: str) -> bool:
    """替换芯/替换装与正装不混用。"""
    return ("替换" in query) == ("替换" in title)


def _base_row(query: str, search_term: str) -> dict:
    return {
        "查询词": query,
        "检索词": search_term,
        "店铺层级": TIER,
        "结果类型": TYPE_NONE,
        "店铺": "",
        "规格": "",
        "同规格价格(元)": None,
        "正装规格": "",
        "正装大规格单价(元)": None,
        "换算小规格总价(元)": None,
        "折算单支价(元)": None,
        "商品标题": "",
        "商品链接": "",
        "备注": "",
    }


def _not_found_row(query: str, search_term: str, note: str) -> dict:
    row = _base_row(query, search_term)
    row["店铺层级"] = ""
    row["备注"] = note
    return row


def _multi_spec_note(title: str) -> str:
    return "（标题含多个规格，价格可能对应最小规格）" if len(parse_specs(title)) > 1 else ""


def _same_spec_row(query: str, search_term: str, item: dict, spec: Spec) -> dict:
    row = _base_row(query, search_term)
    row.update(
        {
            "结果类型": TYPE_SAME,
            "店铺": item["shop"],
            "规格": spec.label(),
            "同规格价格(元)": round(item["price"], 2),
            "商品标题": item["title"],
            "商品链接": item["item_url"],
            "备注": "旗舰店同规格" + _multi_spec_note(item["title"]),
        }
    )
    return row


def _convert_row(
    query: str,
    search_term: str,
    item: dict,
    full_spec: Spec,
    query_spec: Spec,
) -> dict:
    unit_price = item["price"] / full_spec.count
    total_equiv = unit_price * query_spec.total / full_spec.size
    single_equiv = unit_price * query_spec.size / full_spec.size
    row = _base_row(query, search_term)
    note = f"旗舰店无同规格，按正装 {full_spec.label()} 单价折算 {query_spec.label()}"
    if full_spec.size <= query_spec.size:
        note += "；旗舰店未找到更大规格，按现有最大规格外推"
    row.update(
        {
            "结果类型": TYPE_CONVERT,
            "店铺": item["shop"],
            "规格": query_spec.label(),
            "正装规格": full_spec.label(),
            "正装大规格单价(元)": round(unit_price, 2),
            "换算小规格总价(元)": round(total_equiv, 2),
            "折算单支价(元)": round(single_equiv, 2),
            "商品标题": item["title"],
            "商品链接": item["item_url"],
            "备注": note + _multi_spec_note(item["title"]),
        }
    )
    return row


def _price_only_row(query: str, search_term: str, item: dict, note: str) -> dict:
    row = _base_row(query, search_term)
    row.update(
        {
            "结果类型": TYPE_PRICE_ONLY,
            "店铺": item["shop"],
            "同规格价格(元)": round(item["price"], 2),
            "商品标题": item["title"],
            "商品链接": item["item_url"],
            "备注": note,
        }
    )
    return row


def build_result(
    query: str,
    search_term: str,
    items: list[dict],
    flagship_keywords: list[str],
    brand_keywords: list[str] | None = None,
    brand_only: bool = False,
) -> dict:
    """旗舰店优先：同规格 → 正装折算 → 同款旗舰店价格；没有旗舰店价格则未找到。"""
    if not items:
        return _not_found_row(query, search_term, "未搜索到相关商品")

    valid_items = [
        item
        for item in items
        if is_flagship(item["shop"], flagship_keywords)
        and 0 < item["price"] < PLACEHOLDER_PRICE
    ]
    brand_items = [
        item
        for item in valid_items
        if is_brand_flagship(item["shop"], brand_keywords or [], query)
    ]
    other_items = [
        item
        for item in valid_items
        if not is_brand_flagship(item["shop"], brand_keywords or [], query)
    ]
    other_usable = _drop_low_price_outliers(other_items)

    if brand_only:
        pools: list[list[dict]] = [brand_items] if brand_items else []
    else:
        pools = []
        if brand_items:
            pools.append(brand_items)
        if other_usable:
            pools.append(other_usable)

    query_spec = parse_query_spec(query) or parse_query_spec(search_term)

    if not pools:
        if brand_only and valid_items:
            note = "未找到品牌官方旗舰店商品"
        elif valid_items:
            note = "未找到旗舰店有效价格"
        elif any(
            is_flagship(item["shop"], flagship_keywords)
            and item["price"] >= PLACEHOLDER_PRICE
            for item in items
        ):
            note = "旗舰店只返回 9999 元占位价，未给出有效价格"
        else:
            note = "淘宝客搜索结果中没有旗舰店商品（只有非旗舰店）"
        return _not_found_row(query, search_term, note)

    primary = brand_items if brand_items else other_usable

    if query_spec is None:
        cheapest = min(primary, key=lambda item: item["price"])
        return _price_only_row(
            query, search_term, cheapest, "查询词未包含规格，仅给出旗舰店价格"
        )

    too_small: tuple[dict, Spec] | None = None
    for pool in pools:
        # 替换芯/正装不混用；找不到同形态时再退到同款价格。
        form_pool = [
            item for item in pool if _form_matches(query, item["title"])
        ]
        if not form_pool:
            continue

        same = pick_same_spec(form_pool, query_spec)
        if same:
            item, spec = same
            return _same_spec_row(query, search_term, item, spec)

        full = pick_full_size(form_pool, query_spec)
        if full:
            item, full_spec = full
            if full_spec.size < query_spec.size * MIN_SIZE_RATIO:
                if too_small is None:
                    too_small = (item, full_spec)
                continue
            return _convert_row(query, search_term, item, full_spec, query_spec)

    # 规格未知、无法折算或形态不一致时，直接给同款旗舰店价格，不再标记未找到。
    if too_small is not None:
        item, known_spec = too_small
        note = (
            f"旗舰店最大规格 {known_spec.label()} 小于查询规格 "
            f"{query_spec.label()}，未做外推，给出该商品旗舰店价格"
        )
    else:
        item = min(primary, key=lambda entry: entry["price"])
        known_spec = None
        note = "未找到同规格或可折算规格，给出同款旗舰店价格"
        if "替换" in query and "替换" not in item["title"]:
            note += "（该商品可能是正装，非替换装，请核对）"

    note += _multi_spec_note(item["title"])
    row = _price_only_row(query, search_term, item, note)
    row["规格"] = query_spec.label()
    if known_spec is not None:
        row["正装规格"] = known_spec.label()
    return row