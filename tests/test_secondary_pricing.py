from find_price.secondary.pricing import resolve_price
from find_price.secondary.schema import DEFAULT_SECONDARY_SETTINGS


def test_zk_final_price_is_primary():
    quote = resolve_price(
        {"reserve_price": "300", "zk_final_price": "210"},
        DEFAULT_SECONDARY_SETTINGS,
    )
    assert quote.price == 210
    assert quote.source == "zk_final"


def test_coupon_applies_when_threshold_reached():
    quote = resolve_price(
        {
            "reserve_price": "300",
            "zk_final_price": "230",
            "coupon_amount": "10",
            "coupon_start_fee": "200",
        },
        DEFAULT_SECONDARY_SETTINGS,
    )
    assert quote.price == 220
    assert quote.source == "zk_coupon"


def test_coupon_ignored_below_threshold():
    quote = resolve_price(
        {
            "zk_final_price": "190",
            "coupon_amount": "10",
            "coupon_start_fee": "200",
        },
        DEFAULT_SECONDARY_SETTINGS,
    )
    assert quote.price == 190
    assert quote.source == "zk_final"


def test_fallback_to_final_promotion_and_reserve():
    promotion = resolve_price(
        {"final_promotion_price": "188"}, DEFAULT_SECONDARY_SETTINGS
    )
    assert promotion.price == 188
    assert promotion.source == "final_promotion"

    reserve = resolve_price({"reserve_price": "199"}, DEFAULT_SECONDARY_SETTINGS)
    assert reserve.price == 199
    assert reserve.source == "reserve"


def test_invalid_prices_are_dropped():
    for raw in (
        {"zk_final_price": "9999"},
        {"zk_final_price": "0"},
        {"zk_final_price": "-1"},
        {"zk_final_price": "100001"},
        {},
    ):
        quote = resolve_price(raw, DEFAULT_SECONDARY_SETTINGS)
        assert quote.price is None
        assert quote.source == "invalid"
