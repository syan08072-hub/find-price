from find_price.analysis import (
    TIER,
    TYPE_CONVERT,
    TYPE_NONE,
    TYPE_PRICE_ONLY,
    TYPE_SAME,
    build_result,
    is_brand_flagship,
    is_flagship,
)

FLAGSHIP = ["旗舰店"]


def item(title: str, price: float, shop: str) -> dict:
    return {
        "title": title,
        "price": price,
        "shop": shop,
        "item_url": "https://item.taobao.com/item.htm?id=1",
        "num_iid": "1",
        "sales": 0,
        "click_url": "",
        "match": 100.0,
    }


def test_is_flagship_only_matches_shop_name():
    assert is_flagship("Lancome兰蔻官方旗舰店", FLAGSHIP)
    assert is_flagship("屈臣氏官方旗舰店", FLAGSHIP)
    assert not is_flagship("某专柜小样代购", FLAGSHIP)


def test_brand_flagship_infers_brand_from_query():
    assert is_brand_flagship("OLAY官方旗舰店", [], "OLAY 超红瓶精华乳 60ml")
    assert is_brand_flagship(
        "AromeManpo馥郁满铺旗舰店", [], "馥郁满铺 晚香玉光感发酵精华油 10ml"
    )
    assert not is_brand_flagship("屈臣氏官方旗舰店", [], "兰蔻菁纯眼霜5ml")


def test_brand_only_matches_official_shop_without_brand_list():
    items = [item("OLAY超红瓶精华乳60ml", 99, "OLAY官方旗舰店")]
    result = build_result(
        "OLAY 超红瓶精华乳 60ml",
        "OLAY 超红瓶精华乳 60ml",
        items,
        FLAGSHIP,
        [],
        brand_only=True,
    )
    assert result["结果类型"] == TYPE_SAME
    assert result["店铺"] == "OLAY官方旗舰店"


def test_flagship_same_spec_ignores_cheaper_non_flagship():
    items = [
        item("兰蔻菁纯眼霜5ml*5 小样", 199, "Lancome兰蔻官方旗舰店"),
        item("兰蔻菁纯眼霜5ml*5 小样", 88, "某小样店"),
    ]
    result = build_result("兰蔻菁纯眼霜5ml*5", "兰蔻菁纯眼霜5ml*5", items, FLAGSHIP)
    assert result["店铺层级"] == TIER
    assert result["结果类型"] == TYPE_SAME
    assert result["同规格价格(元)"] == 199
    assert result["店铺"] == "Lancome兰蔻官方旗舰店"


def test_flagship_converts_from_full_size():
    items = [item("兰蔻菁纯眼霜20ml 正装", 400, "Lancome兰蔻官方旗舰店")]
    result = build_result("兰蔻菁纯眼霜5ml*5", "兰蔻菁纯眼霜5ml*5", items, FLAGSHIP)
    assert result["结果类型"] == TYPE_CONVERT
    assert result["正装规格"] == "20ml"
    assert result["正装大规格单价(元)"] == 400
    assert result["换算小规格总价(元)"] == 500  # 400 / 20 * 25
    assert result["折算单支价(元)"] == 100  # 400 / 20 * 5


def test_non_flagship_items_are_not_used_even_with_same_spec():
    items = [
        item("兰蔻菁纯眼霜5ml*5 小样", 120, "某小样店"),
        item("兰蔻菁纯眼霜20ml 正装", 400, "Lancome兰蔻官方旗舰店"),
    ]
    result = build_result("兰蔻菁纯眼霜5ml*5", "兰蔻菁纯眼霜5ml*5", items, FLAGSHIP)
    assert result["结果类型"] == TYPE_CONVERT
    assert result["店铺"] == "Lancome兰蔻官方旗舰店"


def test_no_flagship_returns_not_found():
    items = [item("兰蔻菁纯眼霜5ml*5 小样", 88, "某小样店")]
    result = build_result("兰蔻菁纯眼霜5ml*5", "兰蔻菁纯眼霜5ml*5", items, FLAGSHIP)
    assert result["结果类型"] == TYPE_NONE
    assert "旗舰店" in result["备注"]


def test_prefers_brand_flagship_within_flagship():
    items = [
        item("兰蔻菁纯眼霜5ml", 50, "某海外旗舰店"),
        item("兰蔻菁纯眼霜20ml 正装", 400, "Lancome兰蔻官方旗舰店"),
    ]
    result = build_result(
        "兰蔻菁纯眼霜5ml*5",
        "兰蔻菁纯眼霜",
        items,
        FLAGSHIP,
        ["兰蔻", "lancome"],
    )
    assert result["结果类型"] == TYPE_CONVERT
    assert result["店铺"] == "Lancome兰蔻官方旗舰店"
    assert result["换算小规格总价(元)"] == 500


def test_too_small_size_falls_back_to_same_product_price():
    items = [item("兰蔻菁纯眼霜5ml", 136, "drmmall旗舰店")]
    result = build_result(
        "兰蔻菁纯眼霜20ml*2",
        "兰蔻菁纯眼霜",
        items,
        FLAGSHIP,
        ["兰蔻", "lancome"],
    )
    assert result["结果类型"] == TYPE_PRICE_ONLY
    assert result["同规格价格(元)"] == 136
    assert "未做外推" in result["备注"]
    assert "5ml" in result["备注"]


def test_drops_suspiciously_low_flagship_price():
    items = [
        item("兰蔻大粉水400ml", 15.8, "几方田地旗舰店"),
        item("兰蔻大粉水400ml 正装", 300, "drmmall旗舰店"),
        item("兰蔻大粉水125ml", 222, "屈臣氏官方旗舰店"),
    ]
    result = build_result(
        "兰蔻大粉水125ml*4",
        "兰蔻大粉水",
        items,
        FLAGSHIP,
        ["兰蔻", "lancome"],
    )
    assert result["结果类型"] == TYPE_CONVERT
    assert result["店铺"] == "drmmall旗舰店"
    assert result["正装规格"] == "400ml"
    assert result["换算小规格总价(元)"] == 375  # 300 / 400 * 500


def test_brand_only_ignores_other_flagship():
    items = [
        item("雅诗兰黛智妍胶原霜75ml", 800, "屈臣氏官方旗舰店"),
        item("雅诗兰黛智妍胶原霜75ml", 900, "Estee Lauder雅诗兰黛官方旗舰店"),
    ]
    result = build_result(
        "雅诗兰黛智妍胶原霜75ml",
        "雅诗兰黛智妍胶原霜75ml",
        items,
        FLAGSHIP,
        ["雅诗兰黛", "estee"],
        brand_only=True,
    )
    assert result["结果类型"] == TYPE_SAME
    assert result["店铺"] == "Estee Lauder雅诗兰黛官方旗舰店"
    assert result["同规格价格(元)"] == 900


def test_brand_only_price_fallback_uses_brand_shop():
    items = [
        item("雅诗兰黛智妍胶原霜 75ml", 629, "麦德龙官方海外旗舰店"),
        item("雅诗兰黛智妍胶原霜", 900, "Estee Lauder雅诗兰黛官方旗舰店"),
    ]
    result = build_result(
        "雅诗兰黛智妍胶原霜75ml",
        "雅诗兰黛智妍胶原霜",
        items,
        FLAGSHIP,
        ["雅诗兰黛", "estee"],
        brand_only=True,
    )
    assert result["结果类型"] == TYPE_PRICE_ONLY
    assert result["店铺"] == "Estee Lauder雅诗兰黛官方旗舰店"
    assert result["同规格价格(元)"] == 900


def test_refill_falls_back_to_full_size_price():
    items = [item("雅诗兰黛智妍胶原霜75ml", 700, "Estee Lauder雅诗兰黛官方旗舰店")]
    result = build_result(
        "雅诗兰黛智妍胶原霜替换芯75ml",
        "雅诗兰黛智妍胶原霜替换芯75ml",
        items,
        FLAGSHIP,
        ["雅诗兰黛", "estee"],
        brand_only=True,
    )
    assert result["结果类型"] == TYPE_PRICE_ONLY
    assert result["同规格价格(元)"] == 700
    assert "正装" in result["备注"]


def test_refill_matches_refill():
    items = [item("雅诗兰黛智妍胶原霜替换装75ml", 600, "Estee Lauder雅诗兰黛官方旗舰店")]
    result = build_result(
        "雅诗兰黛智妍胶原霜替换芯75ml",
        "雅诗兰黛智妍胶原霜替换芯75ml",
        items,
        FLAGSHIP,
        ["雅诗兰黛", "estee"],
        brand_only=True,
    )
    assert result["结果类型"] == TYPE_SAME
    assert result["同规格价格(元)"] == 600


def test_multi_spec_title_uses_smallest_size():
    items = [item("兰蔻菁纯眼霜5ml/20ml", 136, "drmmall旗舰店")]
    result = build_result("兰蔻菁纯眼霜5ml*5", "兰蔻菁纯眼霜5ml*5", items, FLAGSHIP)
    assert result["结果类型"] == TYPE_CONVERT
    assert result["正装规格"] == "5ml"
    assert result["换算小规格总价(元)"] == 680  # 136 / 5 * 25
    assert "多个规格" in result["备注"]


def test_query_without_size_returns_price_only():
    items = [item("兰蔻菁纯眼霜 中样", 99, "Lancome兰蔻官方旗舰店")]
    result = build_result("兰蔻菁纯眼霜", "兰蔻菁纯眼霜", items, FLAGSHIP)
    assert result["结果类型"] == TYPE_PRICE_ONLY
    assert result["同规格价格(元)"] == 99


def test_empty_items_returns_not_found():
    result = build_result("兰蔻菁纯眼霜5ml*5", "兰蔻菁纯眼霜5ml*5", [], FLAGSHIP)
    assert result["结果类型"] == TYPE_NONE


def test_brand_only_keeps_low_official_price():
    items = [
        item("兰蔻大粉水125ml", 15.8, "Lancome兰蔻官方旗舰店"),
        item("兰蔻大粉水400ml", 300, "Lancome兰蔻官方旗舰店"),
        item("兰蔻大粉水50ml", 222, "Lancome兰蔻官方旗舰店"),
    ]
    result = build_result(
        "兰蔻大粉水",
        "兰蔻大粉水",
        items,
        FLAGSHIP,
        ["兰蔻", "lancome"],
        brand_only=True,
    )
    assert result["结果类型"] == TYPE_PRICE_ONLY
    assert result["同规格价格(元)"] == 15.8


def test_no_reference_fallback_for_non_flagship():
    items = [item("兰蔻菁纯眼霜10ml", 88, "某小样店")]
    result = build_result(
        "兰蔻菁纯眼霜10ml",
        "兰蔻菁纯眼霜10ml",
        items,
        FLAGSHIP,
        ["兰蔻", "lancome"],
        brand_only=True,
    )
    assert result["结果类型"] == TYPE_NONE
    assert result["店铺层级"] == ""