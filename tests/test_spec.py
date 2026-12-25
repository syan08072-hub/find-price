from find_price.spec import (
    is_sample_title,
    parse_query_spec,
    parse_specs,
    pick_full_size,
    pick_same_spec,
)


def item(title: str, price: float) -> dict:
    return {"title": title, "price": price, "shop": "测试店", "item_url": "x"}


def test_parse_query_spec_with_count():
    spec = parse_query_spec("兰蔻全新菁纯眼霜5ml*5")
    assert spec is not None
    assert spec.size == 5
    assert spec.unit == "ml"
    assert spec.count == 5
    assert spec.total == 25
    assert spec.label() == "5ml×5"


def test_parse_specs_handles_multiple_and_units():
    specs = parse_specs("兰蔻 5ml*2 / 20ml 50ML")
    sizes = [(spec.size, spec.count) for spec in specs]
    assert sizes == [(5.0, 2), (20.0, 1), (50.0, 1)]


def test_same_spec_uses_total_quantity():
    query = parse_query_spec("兰蔻菁纯眼霜5ml*5")
    assert pick_same_spec([item("兰蔻菁纯眼霜5ml*5 小样", 200)], query)[0]["price"] == 200
    assert pick_same_spec([item("兰蔻菁纯眼霜25ml", 300)], query)[0]["price"] == 300
    assert pick_same_spec([item("兰蔻菁纯眼霜20ml", 400)], query) is None


def test_pick_full_size_prefers_non_sample_and_largest():
    query = parse_query_spec("兰蔻菁纯眼霜5ml*5")
    items = [
        item("兰蔻菁纯眼霜5ml*10 小样", 500),
        item("兰蔻菁纯眼霜20ml 正装", 400),
        item("兰蔻菁纯眼霜15ml", 350),
    ]
    picked = pick_full_size(items, query)
    assert picked is not None
    _, spec = picked
    assert spec.size == 20
    assert not is_sample_title(picked[0]["title"])