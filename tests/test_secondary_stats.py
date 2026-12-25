from find_price.secondary.schema import DEFAULT_SECONDARY_SETTINGS
from find_price.secondary.stats import compute_band, low_anchor_reason


def make_items(prices, shops=None, titles=None):
    shops = shops or [f"店{i}" for i in range(len(prices))]
    titles = titles or ["" for _ in prices]
    return [
        {
            "price": price,
            "shop": shops[index],
            "title": titles[index],
            "price_source": "zk_final",
            "reserve_price": price + 50,
        }
        for index, price in enumerate(prices)
    ]


def test_no_data():
    band = compute_band([], DEFAULT_SECONDARY_SETTINGS)
    assert band["样本状态"] == "无数据"
    assert band["价格带"] == ""
    assert band["低价带状态"] == "无数据"
    assert band["主流价"] is None
    assert band["主流价方式"] == "无数据"


def test_sample_insufficient():
    band = compute_band(make_items([100, 110, 120]), DEFAULT_SECONDARY_SETTINGS)
    assert band["样本状态"] == "样本不足"
    # 样本不足时围绕低价位 P50 给 ±5% 参考带
    assert band["价格带"] == "104.50–115.50"
    assert band["低价带下限"] == 104.5
    assert band["低价带上限"] == 115.5
    assert "±5%" in band["低价带提示"]
    assert band["主带P25"] is None
    # 店铺代表价 [100,110,120] 的 P50 = 110
    assert band["主流价"] == 110
    assert band["主流价方式"] == "低价位 P50 回退"
    assert band["低价带样本"] == "3 条 / 3 家"


def test_shop_level_band():
    band = compute_band(
        make_items([210, 220, 240, 250, 260, 300]),
        DEFAULT_SECONDARY_SETTINGS,
    )
    assert band["样本状态"] == "已出带"
    assert band["合格listing数"] == 6
    assert band["合格店铺数"] == 6
    assert band["主带P25"] == 225
    assert band["主带P50"] == 245
    assert band["主带P75"] == 257.5
    # 低价带：P10=215，1.2×P10=258，P25=225，P50=245 → U=245
    assert band["低价带下限"] == 215
    assert band["低价带上限"] == 245
    assert band["价格带"] == "215.00–245.00"
    assert band["低价带样本"] == "6 条 / 6 家"
    assert band["收敛"] == "是"
    assert band["低价带下限"] <= band["主带P25"] <= band["低价带上限"] <= band["主带P50"]
    # 主流价：±5% 窗口主簇 240/250/260，中位价 250
    assert band["主流价"] == 250
    assert band["主流价方式"] == "窗口众数"
    assert band["主流簇店铺数"] == 3


def test_same_shop_listings_do_not_dominate():
    prices = [100, 100, 100, 100, 100, 200, 300, 400, 500]
    shops = ["大店", "大店", "大店", "大店", "大店", "b", "c", "d", "e"]
    band = compute_band(make_items(prices, shops), DEFAULT_SECONDARY_SETTINGS)
    # 大店 5 条 listing 只算 1 票（中位价 100）
    assert band["合格店铺数"] == 5
    assert band["单店最大占比"] == 0.5556
    assert band["主带P50"] == 300
    # 低价锚点去重后：大店 1 条 + b/c/d/e 各 1 条
    assert band["低价锚点listing数"] == 5
    assert band["低价带下限"] == 140
    assert band["低价带上限"] == 200
    # 所有窗口都只有 1 家店，回退店铺代表价 P25 = 200
    assert band["主流价"] == 300
    assert band["主流价方式"] == "低价位 P50 回退"


def test_non_converged_low_band_has_no_single_band():
    # P10≈180，P25=300，U=P25，U/L≈1.67 > 1.5
    prices = [100, 300, 400, 450, 500]
    band = compute_band(make_items(prices), DEFAULT_SECONDARY_SETTINGS)
    assert band["样本状态"] == "不收敛"
    assert band["价格带"] == ""
    assert band["带宽比"] > 1.5


def test_outliers_are_marked_not_deleted():
    items = make_items([100, 105, 110, 115, 120, 1000])
    band = compute_band(items, DEFAULT_SECONDARY_SETTINGS)
    assert band["剔除极值数"] == 1
    assert any(item.get("outlier") for item in items)
    assert len(items) == 6


def test_low_anchor_rejects_accessory_title():
    ok, reason = low_anchor_reason(
        {"title": "适用于 Gucci 肩带 包带", "price_source": "zk_final"},
        brand="古驰",
        aliases=("古驰", "gucci"),
    )
    assert not ok
    assert "配件" in reason or "适配" in reason


def test_low_anchor_rejects_other_brand_title():
    ok, reason = low_anchor_reason(
        {"title": "大宝 隆力奇 75ml 乳液", "price_source": "zk_final"},
        brand="赫莲娜",
        aliases=("赫莲娜", "hr"),
    )
    assert not ok
    assert "品牌" in reason


def test_low_anchor_rejects_reserve_price():
    ok, reason = low_anchor_reason(
        {"title": "赫莲娜 黑绷带 50ml", "price_source": "reserve"},
        brand="赫莲娜",
        aliases=("赫莲娜", "hr"),
    )
    assert not ok
    assert "划线价" in reason


def test_low_anchor_sample_rule():
    item = {"title": "赫莲娜 黑绷带 5ml 小样", "price_source": "zk_final"}
    ok, reason = low_anchor_reason(
        item, brand="赫莲娜", aliases=("赫莲娜",), allow_sample=False
    )
    assert not ok
    assert "小样" in reason
    ok, _ = low_anchor_reason(
        item, brand="赫莲娜", aliases=("赫莲娜",), allow_sample=True
    )
    assert ok


def test_low_anchor_requires_brand_in_title():
    band = compute_band(
        make_items(
            [100, 110, 120, 130, 140, 150],
            titles=[
                "赫莲娜 黑绷带 5ml",
                "无品牌标题 5ml",
                "赫莲娜 黑绷带 5ml",
                "赫莲娜 黑绷带 5ml",
                "赫莲娜 黑绷带 5ml",
                "赫莲娜 黑绷带 5ml",
            ],
        ),
        DEFAULT_SECONDARY_SETTINGS,
        brand="赫莲娜",
        aliases=("赫莲娜", "hr"),
        allow_sample=True,
    )
    assert band["低价锚点listing数"] == 5
    assert band["低价锚点店铺数"] == 5