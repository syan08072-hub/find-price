from find_price.secondary.mainstream import compute_mainstream, nice_price


def make_items(prices, shops=None):
    shops = shops or [f"店{index}" for index in range(len(prices))]
    return [
        {"price": price, "shop": shops[index], "title": f"商品{index}"}
        for index, price in enumerate(prices)
    ]


def test_nice_price_tiers_and_half_up():
    assert nice_price(9.9) == 9.9
    assert nice_price(45) == 45
    assert nice_price(115) == 120
    assert nice_price(175) == 180
    assert nice_price(227.25) == 230
    assert nice_price(1050) == 1100
    assert nice_price(2364.5) == 2400
    assert nice_price(12345) == 12000
    assert nice_price(None) is None


def test_shop_level_window_mode():
    result = compute_mainstream(
        make_items([210, 220, 240, 250, 260, 300]),
        {"min_shops": 4, "min_listings": 5},
    )
    assert result["主流价"] == 250
    assert result["主流价原始"] == 250
    assert result["主流价方式"] == "窗口众数"
    assert result["主流簇店铺数"] == 3
    assert result["主流簇listing数"] == 3
    assert result["主流价覆盖率"] == 0.5


def test_same_shop_listings_do_not_dominate():
    prices = [100, 100, 100, 100, 100, 200, 300, 400, 500]
    shops = ["大店"] * 5 + ["b", "c", "d", "e"]
    result = compute_mainstream(
        make_items(prices, shops),
        {"min_shops": 4, "min_listings": 5},
    )
    # 大店只算一票，5 家店代表价 [100,200,300,400,500]
    assert result["主流价"] == 300
    assert result["主流价方式"] == "低价位 P50 回退"
    assert "P50" in result["主流价提示"]


def test_single_shop_cluster_falls_back_to_low_p50():
    prices = [100, 100, 200, 300, 400]
    shops = ["a", "a", "b", "c", "d"]
    result = compute_mainstream(
        make_items(prices, shops),
        {"min_shops": 4, "min_listings": 5},
    )
    # 每家店都在自己的 5% 窗口里，P50([100,200,300,400]) = 250
    assert result["主流价"] == 250
    assert result["主流价方式"] == "低价位 P50 回退"
    assert "1 家店" in result["主流价提示"]


def test_multipeak_reports_second_cluster():
    result = compute_mainstream(
        make_items([100, 102, 104, 200, 202, 204]),
        {"min_shops": 4, "min_listings": 5},
    )
    assert result["主流价"] == 200
    assert result["主流价方式"] == "窗口众数"
    assert result["多峰"] == "是"
    assert result["次主流价"] == 100
    assert "次主簇" in result["主流价提示"]
    assert result["主流价可信度"] != "高"


def test_result_is_deterministic():
    prices = [100, 102, 104, 200, 202, 204]
    first = compute_mainstream(
        make_items(prices), {"min_shops": 4, "min_listings": 5}
    )
    second = compute_mainstream(
        make_items(list(reversed(prices))), {"min_shops": 4, "min_listings": 5}
    )
    assert first["主流价"] == second["主流价"]
    assert first["主流价方式"] == second["主流价方式"]
    assert first["多峰"] == second["多峰"]


def test_median_method_keeps_old_scope():
    result = compute_mainstream(
        make_items([100, 110, 120]),
        {"min_shops": 4, "min_listings": 5, "mainstream_method": "median"},
    )
    assert result["主流价"] == 110
    assert result["主流价方式"] == "中位数（旧口径）"
