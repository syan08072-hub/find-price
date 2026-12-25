from pathlib import Path

from openpyxl import Workbook

from find_price.cli import read_keywords


def test_read_keywords_from_csv(tmp_path: Path):
    path = tmp_path / "清单.csv"
    path.write_text("商品名称,备注\niPhone 16,a\niPhone 16,重复\n小米充电宝,\n", encoding="utf-8-sig")
    assert read_keywords(path) == ["iPhone 16", "小米充电宝"]


def test_read_keywords_from_excel_with_custom_column(tmp_path: Path):
    path = tmp_path / "清单.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["编号", "产品名"])
    sheet.append([1, "AirPods Pro"])
    sheet.append([2, "Apple Watch"])
    workbook.save(path)
    assert read_keywords(path, column="产品名") == ["AirPods Pro", "Apple Watch"]


def test_read_keywords_rejects_xls(tmp_path: Path):
    path = tmp_path / "清单.xls"
    path.write_text("dummy", encoding="utf-8")
    try:
        read_keywords(path)
    except ValueError as exc:
        assert ".xls" in str(exc)
    else:
        raise AssertionError("应当拒绝 .xls 文件")