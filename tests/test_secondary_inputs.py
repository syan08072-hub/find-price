from pathlib import Path

from find_price.secondary.inputs import parse_secondary_path, parse_secondary_text

FIXTURE = Path(__file__).parent / "fixtures" / "secondary_input.csv"


def test_csv_input_keeps_invalid_rows():
    parsed = parse_secondary_path(FIXTURE)
    assert parsed.queries == [
        "修丽可 色修精华 30ml",
        "修丽可 色修精华 15ml",
        "修丽可 色修精华",
        "修丽可 色修精华 50ml+35ml",
    ]
    assert [sku.status for sku in parsed.skus] == ["OK", "OK", "OK", "INVALID"]
    assert parsed.skus[3].notes


def test_pasted_brand_product_spec_columns():
    parsed = parse_secondary_text(
        "品牌\t产品\t规格\n修丽可\t色修精华\t30ml\n"
    )
    assert len(parsed.queries) == 1
    assert parsed.skus[0].brand == "修丽可"
    assert parsed.skus[0].product == "色修精华"
    assert parsed.skus[0].status == "OK"
