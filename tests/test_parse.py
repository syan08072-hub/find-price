from find_price.search import extract_items


NESTED_RESPONSE = {
    "tbk_dg_material_optional_response": {
        "result_list": {
            "map_data": [
                {
                    "num_iid": "200001",
                    "title": "小米 充电宝 20000mAh 22.5W",
                    "reserve_price": "129.00",
                    "shop_title": "小米官方旗舰店",
                    "volume": "3200",
                }
            ]
        },
        "total_results": 1,
    },
    "request_id": "nested",
}


def test_extract_items_from_upgrade_response():
    with open("tests/fixtures/material_optional.json", encoding="utf-8") as f:
        import json

        data = json.load(f)
    items = extract_items(data)
    assert len(items) == 3  # 无价格的条目被跳过
    assert items[0]["num_iid"] == "enc001"
    assert items[0]["price"] == 5999.0  # 取原价 reserve_price，不取折后价
    assert items[0]["item_url"] == "https://s.click.taobao.com/t?e=mock1"


def test_extract_items_from_nested_response():
    items = extract_items(NESTED_RESPONSE)
    assert len(items) == 1
    assert items[0]["title"].startswith("小米")
    assert items[0]["price"] == 129.0
    assert items[0]["item_url"] == "https://item.taobao.com/item.htm?id=200001"


def test_extract_items_handles_empty_payload():
    assert extract_items({}) == []
    assert extract_items({"result_list": {"map_data": []}}) == []
    assert extract_items({"result_list": {"map_data": "bad"}}) == []