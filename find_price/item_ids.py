"""淘宝客返回的商品 ID 归一化。

部分返回结构里的 item_id 是每次请求都会变化的加密串，形如
``<random>-<stable-suffix>``；直接用它做去重会把同一个商品当成多条。
这里优先取稳定字段，否则取加密串中稳定的后缀。
"""

from __future__ import annotations


def stable_item_id(
    raw: dict,
    basic: dict | None = None,
    *,
    price=None,
    title: str = "",
) -> str:
    basic = basic or {}

    # 旧版/简化版结构里通常有真正的数字商品 ID。
    for source in (raw, basic):
        for key in ("num_iid", "auction_id"):
            value = source.get(key)
            if value not in (None, ""):
                return str(value)

    token = str(raw.get("item_id") or basic.get("item_id") or "").strip()
    if token.isdigit():
        return token
    if "-" in token:
        suffix = token.rsplit("-", 1)[-1].strip()
        if len(suffix) >= 8:
            return suffix
    if token:
        # 样例数据/旧接口的短 ID 原样保留。
        return token

    seller = basic.get("seller_id") or raw.get("seller_id") or ""
    title = title or basic.get("title") or raw.get("title") or ""
    if seller and title:
        return f"seller:{seller}:{title}:{price or ''}"
    return ""