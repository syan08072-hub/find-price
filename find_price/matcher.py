"""标题相关性匹配、异常价格剔除与排序（仅用标准库，避免额外依赖）。"""

from __future__ import annotations

import re
import statistics
from difflib import SequenceMatcher

# 标题出现这些词而查询词没有时，视为配件/耗材而非目标商品
ACCESSORY_KEYWORDS = (
    "手机壳",
    "保护壳",
    "保护套",
    "透明壳",
    "硅胶壳",
    "壳套",
    "后膜",
    "背膜",
    "钢化膜",
    "贴膜",
    "保护膜",
    "贴纸",
    "保护贴",
    "镜头膜",
    "收纳包",
    "收纳盒",
    "收纳袋",
    "保护包",
    "防摔包",
    "数据线",
    "充电线",
    "充电器",
    "充电头",
    "转接头",
    "转换器",
    "耳机套",
    "耳塞",
    "耳帽",
    "硅胶套",
    "清洁笔",
    "清洁套装",
    "清洁刷",
    "补配",
    "单只",
    "配件",
    "挂绳",
    "支架",
    "保护盖",
    "防尘",
    "防丢绳",
    "泵头",
    "压嘴",
    "喷头",
    "按压头",
    "替换泵",
    "素材",
    "模板",
    "样机",
    "贴图",
    "psd",
    "维修",
    "镜片",
    "镜面",
    "镜头",
    "屏幕",
    "总成",
    "电源线",
    "排线",
    "电池",
    "主板",
    "后盖",
    "摄像头",
    "听筒",
    "扬声器",
    "卡托",
    "卡槽",
    "case",
    "cover",
    "tempered",
    "glass",
    "charger",
    "cable",
    "strap",
    "sleeve",
    "pouch",
    "cleaner",
    "protector",
    "eartips",
)


def _contains(text: str, word: str) -> bool:
    if word.isascii():
        return re.search(rf"\b{re.escape(word)}s?\b", text) is not None
    return word in text


def _is_accessory_mismatch(keyword: str, title: str) -> bool:
    keyword_lower = keyword.lower()
    title_lower = title.lower()
    return any(
        _contains(title_lower, word) and not _contains(keyword_lower, word)
        for word in ACCESSORY_KEYWORDS
    )


def _bigrams(text: str) -> set[str]:
    cleaned = text.lower().strip()
    return {cleaned[i : i + 2] for i in range(len(cleaned) - 1)}


def title_score(keyword: str, title: str) -> float:
    """关键词字符二元组被标题覆盖的比例，与整体序列相似度取较大值（0-100）。"""
    keyword_bigrams = _bigrams(keyword)
    title_bigrams = _bigrams(title)
    if keyword_bigrams:
        containment = 100.0 * len(keyword_bigrams & title_bigrams) / len(keyword_bigrams)
    else:
        containment = 0.0
    ratio = 100.0 * SequenceMatcher(None, keyword.lower(), title.lower()).ratio()
    return max(containment, ratio)


def select_items(
    keyword: str,
    items: list[dict],
    threshold: float = 60.0,
    remove_outliers: bool = True,
) -> list[dict]:
    """过滤无关标题、剔除异常价，按原价升序返回全部匹配项。"""
    matched: list[dict] = []
    for item in items:
        title = item.get("title") or ""
        if not title or _is_accessory_mismatch(keyword, title):
            continue
        score = title_score(keyword, title)
        if score < threshold:
            continue
        enriched = dict(item)
        enriched["match"] = round(score, 1)
        matched.append(enriched)

    if remove_outliers and len(matched) >= 5:
        median = statistics.median(x["price"] for x in matched)
        if median > 0:
            matched = [
                x for x in matched if median / 5 <= x["price"] <= median * 3
            ]

    matched.sort(key=lambda x: (x["price"], -x["match"]))
    return matched