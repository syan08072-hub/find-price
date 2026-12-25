from find_price.search import TaobaoSearcher, build_query_variants
from find_price.taobao_client import TaobaoError


def test_variants_strip_quantity_qualifier_and_size():
    variants = build_query_variants("兰蔻第二代极光水国产版50ml*4")
    assert variants[0] == "兰蔻第二代极光水国产版50ml*4"
    assert "兰蔻第二代极光水国产版50ml" in variants
    assert "兰蔻第二代极光水50ml" in variants
    assert variants[-1] == "兰蔻第二代极光水"


def test_variants_keep_plain_keyword():
    assert build_query_variants("AirPods Pro") == ["AirPods Pro"]


def test_variants_strip_package_and_count_suffix():
    assert build_query_variants("珀莱雅 源力面膜2.0 5片/盒")[-1] == "珀莱雅 源力面膜2.0"
    assert build_query_variants("珀莱雅 红宝石次抛 30支/盒")[-1] == "珀莱雅 红宝石次抛"
    assert build_query_variants("珀莱雅 源力特修水光次抛 1.5ml/支")[-1] == (
        "珀莱雅 源力特修水光次抛"
    )
    assert build_query_variants("馥郁满铺 晚香玉光感发酵乳霜眼膜 1对")[-1] == (
        "馥郁满铺 晚香玉光感发酵乳霜眼膜"
    )


class FakeClient:
    def __init__(self, fail_substring: str):
        self.fail_substring = fail_substring
        self.queries: list[str] = []

    def call(self, method: str, **kwargs):
        query = kwargs["q"]
        self.queries.append(query)
        if self.fail_substring in query:
            raise TaobaoError(15, "无结果", "50001")
        return {
            "result_list": {
                "map_data": [
                    {
                        "item_id": "x1",
                        "item_basic_info": {
                            "title": query + " 测试商品",
                            "shop_title": "测试店",
                            "volume": 1,
                        },
                        "price_promotion_info": {"reserve_price": "99.00"},
                        "publish_info": {"click_url": "//s.click.taobao.com/x"},
                    }
                ]
            }
        }


def test_search_falls_back_when_api_returns_no_result():
    client = FakeClient(fail_substring="*4")
    searcher = TaobaoSearcher(client, "adzone", page_size=100, max_pages=1, qps_delay=0, method="m")
    items = searcher.search("兰蔻眼霜5ml*4")
    assert items and items[0]["price"] == 99.0
    assert searcher.last_query == "兰蔻眼霜5ml"
    assert client.queries == ["兰蔻眼霜5ml*4", "兰蔻眼霜5ml"]


def test_search_returns_empty_when_all_variants_have_no_result():
    client = FakeClient(fail_substring="zzz")
    # 所有变体都含 zzz，都会返回无结果
    searcher = TaobaoSearcher(client, "adzone", page_size=100, max_pages=1, qps_delay=0, method="m")
    assert searcher.search("zzz商品*2") == []
    assert searcher.last_query == "zzz商品*2"


def test_search_matched_continues_when_first_variant_is_filtered_out():
    from find_price.matcher import select_items

    class Client:
        def call(self, method: str, **kwargs):
            query = kwargs["q"]
            title = "完全无关的洗衣液" if "*3" in query else query + " 正品洁面乳"
            return {
                "result_list": {
                    "map_data": [
                        {
                            "item_id": "x1",
                            "item_basic_info": {"title": title, "shop_title": "测试店", "volume": 1},
                            "price_promotion_info": {"reserve_price": "99.00"},
                            "publish_info": {"click_url": "//s.click.taobao.com/x"},
                        }
                    ]
                }
            }

    searcher = TaobaoSearcher(Client(), "adzone", page_size=100, max_pages=1, qps_delay=0, method="m")
    raw_items, matched = searcher.search_matched(
        "兰蔻洁面乳50ml*3",
        lambda query, items: select_items(query, items, threshold=60),
    )
    assert matched and matched[0]["price"] == 99.0
    assert searcher.last_query == "兰蔻洁面乳50ml"