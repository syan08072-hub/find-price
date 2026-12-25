from find_price.secondary.inputs import parse_secondary_keyword
from find_price.secondary.pipeline import _apply_size_price_checks
from find_price.secondary.schema import DEFAULT_SECONDARY_SETTINGS
from find_price.service import ItemResult


def make_item(index, query, main_price):
    item = ItemResult(index=index, query=query, kind="secondary", status="done")
    item.result = {
        "主流价": main_price,
        "样本状态": "已出带",
        "价格带": "100.00–200.00",
        "低价带下限": 100.0,
        "低价带上限": 200.0,
        "主流价方式": "窗口众数",
        "低价带状态": "已出带",
        "低价带可信度": "中",
        "可信度": "中",
        "备注": "示例",
    }
    return item


def build(entries):
    items = []
    skus = []
    for index, (query, price) in enumerate(entries):
        parsed = parse_secondary_keyword(query)
        skus.append(parsed.skus[0])
        items.append(make_item(index, parsed.queries[0], price))
    return items, skus


def test_larger_size_cheaper_is_flagged():
    items, skus = build(
        [("香奈儿 五号香水 50ml", 500.0), ("香奈儿 五号香水 100ml", 300.0)]
    )
    _apply_size_price_checks(items, skus, DEFAULT_SECONDARY_SETTINGS)

    small, large = items
    assert small.result["样本状态"] == "已出带"
    assert small.result["价格带"] == "100.00–200.00"

    assert large.result["样本状态"] == "数据异常"
    assert large.result["价格带"] == ""
    assert large.result["主流价"] is None
    assert large.result["主流价方式"] == "数据异常"
    assert large.result["低价带状态"] == "数据异常"
    assert large.result["可信度"] == "低"
    assert "规格倒挂" in large.result["价格校验"]
    assert "100ml" in large.result["价格校验"]
    assert "50ml" in large.result["价格校验"]
    assert "已隐藏价格带" in large.result["备注"]


def test_normal_price_ladder_is_not_flagged():
    items, skus = build(
        [("香奈儿 五号香水 50ml", 500.0), ("香奈儿 五号香水 100ml", 900.0)]
    )
    _apply_size_price_checks(items, skus, DEFAULT_SECONDARY_SETTINGS)
    assert all(item.result["样本状态"] == "已出带" for item in items)


def test_within_tolerance_is_not_flagged():
    # 100ml 只便宜 3%，在 5% 容差内，视为同价位波动
    items, skus = build(
        [("香奈儿 五号香水 50ml", 500.0), ("香奈儿 五号香水 100ml", 485.0)]
    )
    _apply_size_price_checks(items, skus, DEFAULT_SECONDARY_SETTINGS)
    assert all(item.result["样本状态"] == "已出带" for item in items)


def test_different_products_are_not_compared():
    items, skus = build(
        [("香奈儿 五号香水 50ml", 500.0), ("香奈儿 蔚蓝男士香水 100ml", 300.0)]
    )
    _apply_size_price_checks(items, skus, DEFAULT_SECONDARY_SETTINGS)
    assert all(item.result["样本状态"] == "已出带" for item in items)
