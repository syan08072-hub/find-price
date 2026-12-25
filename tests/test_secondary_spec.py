import pytest

from find_price.secondary.spec_extract import (
    build_sku_spec,
    extract_sizes,
    size_text,
)


def test_single_volume_and_weight_units():
    assert size_text(extract_sizes("30ml")[0]) == "30ml"
    assert size_text(extract_sizes("1L")[0]) == "1000ml"
    assert size_text(extract_sizes("1.5kg")[0]) == "1500g"
    assert size_text(extract_sizes("1oz")[0]) == "29.5735ml"


def test_pack_and_piece_specs():
    five = extract_sizes("5ml*5")[0]
    assert five.value == 5 and five.pack_count == 5

    box = extract_sizes("7ml*5片/盒")[0]
    assert box.value == 7
    assert box.piece_count == 5
    assert box.pack_unit == "盒"

    can = extract_sizes("70片*2罐")[0]
    assert can.is_piece_channel is True
    assert can.piece_count == 70
    assert can.pack_count == 2
    assert can.pack_unit == "罐"

    tube = extract_sizes("50ml/支*2")[0]
    assert tube.value == 50
    assert tube.pack_count == 2
    assert tube.pack_unit == "支"


def test_multi_spec_returns_multiple():
    assert len(extract_sizes("50ml+35ml")) == 2
    assert len(extract_sizes("50ml/90ml")) == 2


def test_build_sku_spec_ok():
    spec = build_sku_spec(0, raw_query="修丽可 色修精华 30ml")
    assert spec.status == "OK"
    assert spec.brand == "修丽可"
    assert spec.product == "色修精华"
    assert size_text(spec.sizes[0]) == "30ml"


@pytest.mark.parametrize(
    "query",
    ["50ml+35ml", "50ml/90ml"],
)
def test_build_sku_spec_invalid(query):
    spec = build_sku_spec(0, raw_query=query)
    assert spec.status == "INVALID"
    assert spec.notes


def test_set_input_is_allowed_without_size_lock():
    spec = build_sku_spec(
        0,
        raw_query="赫莲娜绿宝瓶三件套带洁面 新版（28年5月效期）",
        brand_hints=["赫莲娜"],
    )
    assert spec.status == "OK"
    assert spec.form == "set"
    assert spec.sizes == ()
    assert spec.brand == "赫莲娜"
    assert "套装" in spec.notes[0]
    assert "新版" not in spec.search_query
    assert "效期" not in spec.search_query


def test_customs_and_stock_notes_are_removed_from_search():
    spec = build_sku_spec(
        0,
        raw_query="^赫莲娜黑绷带50ml活颜修护夜霜（国柜）（28年3月效期）",
        brand_hints=["赫莲娜"],
    )
    assert spec.status == "OK"
    assert spec.brand == "赫莲娜"
    assert "国柜" not in spec.search_query
    assert "效期" not in spec.search_query
    assert spec.raw_query.startswith("赫莲娜")


def test_no_spec_input_is_allowed():
    spec = build_sku_spec(0, raw_query="修丽可 色修精华")
    assert spec.status == "OK"
    assert spec.brand == "修丽可"
    assert spec.product == "色修精华"
    assert spec.sizes == ()


def test_no_brand_input_is_allowed():
    spec = build_sku_spec(0, raw_query="色修精华 30ml")
    assert spec.status == "OK"
    assert spec.brand == ""
    assert spec.product == "色修精华"
    assert len(spec.sizes) == 1


def test_symbol_prefix_before_brand_is_removed():
    spec = build_sku_spec(
        0,
        raw_query="【韩国直邮】修丽可色修精华30ml",
        brand_hints=["修丽可"],
    )
    assert spec.status == "OK"
    assert spec.brand == "修丽可"
    assert spec.product == "色修精华"
    assert spec.raw_query == "修丽可色修精华30ml"
    assert size_text(spec.sizes[0]) == "30ml"


def test_symbol_prefix_before_english_brand_is_removed():
    spec = build_sku_spec(
        0,
        raw_query="*OLAY超红瓶面霜50g",
        brand_hints=["OLAY"],
    )
    assert spec.status == "OK"
    assert spec.brand.upper() == "OLAY"
    assert spec.product == "超红瓶面霜"


def test_text_prefix_before_brand_is_removed():
    spec = build_sku_spec(
        0,
        raw_query="韩国直邮 修丽可 色修精华 30ml",
        brand_hints=["修丽可"],
    )
    assert spec.status == "OK"
    assert spec.brand == "修丽可"
    assert spec.raw_query == "修丽可 色修精华 30ml"


def test_brand_only_is_invalid():
    spec = build_sku_spec(0, raw_query="修丽可")
    assert spec.status == "INVALID"
    assert any("产品" in note for note in spec.notes)


def test_missing_brand_is_invalid():
    spec = build_sku_spec(0, raw_query="30ml")
    assert spec.status == "INVALID"
    assert any("品牌" in note for note in spec.notes)
