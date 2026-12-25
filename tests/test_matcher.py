from find_price.matcher import select_items


def make_item(iid: str, title: str, price: float) -> dict:
    return {
        "num_iid": iid,
        "title": title,
        "price": price,
        "shop": "测试店",
        "sales": 10,
        "item_url": f"https://item.taobao.com/item.htm?id={iid}",
        "click_url": "",
    }


def test_filters_unrelated_titles_and_sorts_by_price():
    items = [
        make_item("1", "Apple iPhone 16 128GB 手机", 5999),
        make_item("2", "iPhone 16 手机壳 透明", 19.9),
        make_item("3", "完全无关的商品 洗衣液", 30),
        make_item("4", "Apple iPhone 16 Pro 256GB", 7999),
    ]
    matched = select_items("iPhone 16 手机", items, threshold=60)
    ids = [item["num_iid"] for item in matched]
    assert "3" not in ids
    assert ids == ["1", "4"]  # 手机壳属于配件，被排除
    assert matched[0]["price"] <= matched[-1]["price"]


def test_accessory_query_keeps_accessories():
    items = [
        make_item("1", "iPhone 16 手机壳 透明防摔", 19.9),
        make_item("2", "iPhone 16 手机 128GB", 5999),
    ]
    matched = select_items("手机壳", items, threshold=60)
    ids = [item["num_iid"] for item in matched]
    assert ids == ["1"]


def test_filters_english_and_chinese_accessories():
    items = [
        make_item("1", "Tempered Glass For iPhone 16 Screen Protector", 9.9),
        make_item("2", "GaN USB Charger 65W Type C", 129),
        make_item("3", "iPhone 16 后膜 背膜 保护贴纸", 8.8),
        make_item("4", "Apple iPhone 16 128GB", 5999),
    ]
    matched = select_items("iPhone 16", items, threshold=60)
    assert [item["num_iid"] for item in matched] == ["4"]


def test_removes_price_outliers_when_enough_samples():
    items = [
        make_item("1", "测试商品 数据线", 100),
        make_item("2", "测试商品 数据线", 105),
        make_item("3", "测试商品 数据线", 98),
        make_item("4", "测试商品 数据线", 102),
        make_item("5", "测试商品 数据线", 9999),
    ]
    matched = select_items("测试商品 数据线", items, threshold=60, remove_outliers=True)
    assert all(item["price"] < 1000 for item in matched)
    assert len(matched) == 4


def test_filters_pump_and_nozzle_accessories():
    items = [
        make_item("1", "适用于Olay玉兰油爽肤水泵头 超红瓶50ml小样压嘴", 6.98),
        make_item("2", "OLAY玉兰油超红瓶精华水50ml 正装爽肤水", 25),
    ]
    matched = select_items("OLAY 超红瓶水 50ml", items, threshold=60)
    assert [item["num_iid"] for item in matched] == ["2"]


def test_empty_when_nothing_relevant():
    items = [make_item("1", "洗衣液 5kg 家庭装", 39.9)]
    assert select_items("iPhone 16", items, threshold=60) == []