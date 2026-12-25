from io import BytesIO

import pytest
from openpyxl import Workbook

from find_price.inputs import (
    InputError,
    parse_input_path,
    parse_pasted_text,
    parse_uploaded_file,
    read_keywords,
)


def xlsx_bytes(rows, extra_sheet=None):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "商品"
    for row in rows:
        sheet.append(row)
    if extra_sheet:
        other = workbook.create_sheet("其他")
        for row in extra_sheet:
            other.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_paste_tsv_composes_brand_product_spec_and_dedupes():
    text = (
        "品牌\t产品\t规格\n"
        "兰蔻\t菁纯眼霜\t5ml*5\n"
        "兰蔻\t菁纯眼霜\t5ml*5\n"
        "雅诗兰黛\t智妍胶原霜\t75ml\n"
    )
    parsed = parse_pasted_text(text)
    assert parsed.queries == ["兰蔻 菁纯眼霜 5ml*5", "雅诗兰黛 智妍胶原霜 75ml"]
    assert parsed.brands == ["兰蔻", "雅诗兰黛"]
    assert parsed.duplicate_count == 1
    assert parsed.raw_count == 3


def test_paste_name_column_takes_precedence():
    text = "商品名称\t品牌\n兰蔻小黑瓶100ml\t兰蔻\n雅诗兰黛小棕瓶50ml\t雅诗兰黛\n"
    parsed = parse_pasted_text(text)
    assert parsed.queries == ["兰蔻小黑瓶100ml", "雅诗兰黛小棕瓶50ml"]
    assert parsed.brands == ["兰蔻", "雅诗兰黛"]


def test_paste_single_column_keeps_order():
    parsed = parse_pasted_text("商品B\n商品A\n商品C\n")
    assert parsed.queries == ["商品B", "商品A", "商品C"]


def test_paste_comma_csv_with_header():
    parsed = parse_pasted_text("品牌,产品,规格\n兰蔻,菁纯眼霜,5ml\n")
    assert parsed.queries == ["兰蔻 菁纯眼霜 5ml"]


def test_paste_without_header_three_columns():
    parsed = parse_pasted_text("兰蔻\t菁纯眼霜\t5ml*5\n")
    assert parsed.queries == ["兰蔻 菁纯眼霜 5ml*5"]
    assert parsed.brands == ["兰蔻"]


def test_paste_without_header_collects_brand_for_official_filter():
    parsed = parse_pasted_text("欧莱雅\tVC面膜\t1片\n欧莱雅\t玻色因安瓶面膜\t1片\n")
    assert parsed.queries == ["欧莱雅 VC面膜 1片", "欧莱雅 玻色因安瓶面膜 1片"]
    assert parsed.brands == ["欧莱雅"]


def test_paste_skips_too_long_query():
    long_name = "长" * 201
    parsed = parse_pasted_text(f"兰蔻\t菁纯眼霜\t5ml\n{long_name}\n")
    assert parsed.queries == ["兰蔻 菁纯眼霜 5ml"]
    assert parsed.skipped_count == 1
    assert any("超长" in warning for warning in parsed.warnings)


def test_paste_rejects_too_many_queries():
    text = "\n".join(f"商品{i}" for i in range(501))
    with pytest.raises(InputError, match="500"):
        parse_pasted_text(text)


def test_paste_rejects_empty():
    with pytest.raises(InputError):
        parse_pasted_text("   \n\n")


def test_parse_xlsx_with_header():
    data = xlsx_bytes(
        [
            ["品牌", "产品", "规格"],
            ["兰蔻", "菁纯眼霜", "5ml*5"],
            ["雅诗兰黛", "智妍胶原霜", "75ml"],
        ]
    )
    parsed = parse_uploaded_file(data, "清单.xlsx")
    assert parsed.queries == ["兰蔻 菁纯眼霜 5ml*5", "雅诗兰黛 智妍胶原霜 75ml"]


def test_parse_xlsx_sheet_and_column():
    data = xlsx_bytes(
        [["商品名称"], ["商品A"]],
        extra_sheet=[["商品名称"], ["商品B"], ["商品C"]],
    )
    parsed = parse_uploaded_file(data, "清单.xlsx", sheet="其他")
    assert parsed.queries == ["商品B", "商品C"]

    parsed = parse_uploaded_file(data, "清单.xlsx", column="商品名称")
    assert parsed.queries == ["商品A"]


def test_parse_unknown_column_raises():
    data = xlsx_bytes([["名称"], ["商品A"]])
    with pytest.raises(InputError, match="找不到列"):
        parse_uploaded_file(data, "清单.xlsx", column="不存在")


def test_parse_gbk_csv():
    data = "品牌,产品,规格\n兰蔻,菁纯眼霜,5ml\n".encode("gbk")
    parsed = parse_uploaded_file(data, "清单.csv")
    assert parsed.queries == ["兰蔻 菁纯眼霜 5ml"]


def test_rejects_xls_and_fake_xlsx():
    with pytest.raises(InputError, match=".xls"):
        parse_uploaded_file(b"anything", "旧表.xls")
    with pytest.raises(InputError, match="zip"):
        parse_uploaded_file(b"not a zip", "假表.xlsx")


def test_rejects_oversized_file():
    with pytest.raises(InputError, match="5 MiB"):
        parse_uploaded_file(b"0" * (5 * 1024 * 1024 + 1), "大.csv")


def test_read_keywords_reads_path(tmp_path):
    path = tmp_path / "清单.csv"
    path.write_text("商品名称\n商品A\n商品B\n", encoding="utf-8-sig")
    assert read_keywords(path) == ["商品A", "商品B"]
    assert parse_input_path(path).queries == ["商品A", "商品B"]