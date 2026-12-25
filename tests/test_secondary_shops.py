from find_price.secondary.schema import DEFAULT_SECONDARY_SETTINGS
from find_price.secondary.shops import classify_shop


def test_excluded_platform_and_auth_and_b2b():
    for shop in (
        "修丽可官方旗舰店",
        "天猫超市",
        "海外旗舰店",
        "格律诗化妆品专营店",
        "某品牌专卖店",
        "某批发供应链",
        "闲鱼二手",
        "得物",
    ):
        result = classify_shop(shop, DEFAULT_SECONDARY_SETTINGS)
        assert result["label"] == "排除", shop


def test_duty_free_and_counter_shops_are_allowed():
    for shop in ("日上免税行", "某专柜代购", "国内专柜现货", "中免日上"):
        result = classify_shop(shop, DEFAULT_SECONDARY_SETTINGS)
        # 中免仍按平台自营排除；日上/专柜放开
        if "中免" in shop:
            assert result["label"] == "排除"
        else:
            assert result["label"] == "二级市场", shop


def test_daigou_and_personal_shops_are_merged():
    for shop in (
        "小羽美妆",
        "夏日的橘子汽水",
        "诚佳优品",
        "婉月欧尼韩国代购",
        "安欣海外购",
        "Yummy雅米全球GO",
        "某海外直邮店",
    ):
        result = classify_shop(shop, DEFAULT_SECONDARY_SETTINGS)
        assert result["label"] == "二级市场", shop


def test_empty_shop_is_excluded():
    result = classify_shop("", DEFAULT_SECONDARY_SETTINGS)
    assert result["label"] == "排除"
    assert result["stage"] == "空店名"


def test_no_sub_category_in_output():
    allowed = {"二级市场", "排除"}
    assert classify_shop("小羽美妆", DEFAULT_SECONDARY_SETTINGS)["label"] in allowed
    assert classify_shop("修丽可官方旗舰店", DEFAULT_SECONDARY_SETTINGS)["label"] in allowed
