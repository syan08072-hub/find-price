from find_price.item_ids import stable_item_id
from find_price.secondary.collector import parse_secondary_item


def test_numeric_item_id_is_kept():
    assert stable_item_id({"item_id": "123456789"}) == "123456789"
    assert stable_item_id({"num_iid": "987654321", "item_id": "token"}) == "987654321"


def test_encrypted_item_id_uses_stable_suffix():
    first = "KqRAe26bS3toVqrrm5vsmoMIJtW-woe8rGdyHMeeNoQz3sdz"
    second = "be6ODVVhgtoRp55YAxhyZvIQt6-woe8rGdyHMeeNoQz3sdz"
    assert stable_item_id({"item_id": first}) == "woe8rGdyHMeeNoQz3sdz"
    assert stable_item_id({"item_id": first}) == stable_item_id({"item_id": second})


def test_short_fixture_item_id_is_kept():
    assert stable_item_id({"item_id": "sec001"}) == "sec001"


def test_secondary_parser_uses_stable_item_id():
    raw = {
        "item_id": "abc123-woe8rGdyHMeeNoQz3sdz",
        "item_basic_info": {"title": "测试商品", "shop_title": "测试店"},
        "price_promotion_info": {"zk_final_price": "100"},
        "publish_info": {"click_url": "//s.click.taobao.com/t?e=1"},
    }
    item = parse_secondary_item(raw)
    assert item is not None
    assert item["num_iid"] == "woe8rGdyHMeeNoQz3sdz"
    assert item["raw_item_id"] == "abc123-woe8rGdyHMeeNoQz3sdz"