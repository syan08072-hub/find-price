import csv
from pathlib import Path

from openpyxl import load_workbook

from find_price.exporter import (
    DETAIL_COLUMNS,
    RESULT_COLUMNS,
    SUMMARY_COLUMNS,
    export_csv,
    export_excel,
    export_report,
    export_report_csv,
)


DETAIL = [
    {
        "查询词": "iPhone 16",
        "检索词": "iPhone 16",
        "价格排名": 1,
        "商品标题": "Apple iPhone 16",
        "原价(元)": 5999.0,
        "出价店铺": "Apple官方旗舰店",
        "销量": 100,
        "商品ID": "1",
        "商品链接": "https://item.taobao.com/item.htm?id=1",
        "匹配度": 100.0,
    }
]
SUMMARY = [
    {
        "查询词": "iPhone 16",
        "检索词": "iPhone 16",
        "匹配数": 1,
        "最低原价": 5999.0,
        "中位原价": 5999.0,
        "平均原价": 5999.0,
        "最低价商品": "Apple iPhone 16",
        "最低价店铺": "Apple官方旗舰店",
        "最低价链接": "https://item.taobao.com/item.htm?id=1",
        "抓取时间": "2026-11-16 12:00:00",
    }
]


def test_export_excel_writes_expected_sheets(tmp_path: Path):
    output = tmp_path / "结果.xlsx"
    path = export_excel(DETAIL, SUMMARY, [], output)
    assert path.exists()
    workbook = load_workbook(path)
    assert set(workbook.sheetnames) == {"明细", "汇总"}
    assert [cell.value for cell in workbook["明细"][1]] == DETAIL_COLUMNS
    assert [cell.value for cell in workbook["汇总"][1]] == SUMMARY_COLUMNS
    assert workbook["明细"]["E2"].value == 5999.0


def test_export_excel_includes_failed_sheet(tmp_path: Path):
    output = tmp_path / "结果.xlsx"
    path = export_excel(DETAIL, SUMMARY, [{"查询词": "bad", "失败原因": "限流"}], output)
    workbook = load_workbook(path)
    assert "失败" in workbook.sheetnames


def test_export_csv_writes_separate_files(tmp_path: Path):
    paths = export_csv(DETAIL, SUMMARY, [], tmp_path / "结果.csv")
    assert len(paths) == 2
    assert all(p.exists() for p in paths)
    assert paths[0].name == "结果_明细.csv"
    assert paths[1].name == "结果_汇总.csv"

    with paths[0].open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0] == DETAIL_COLUMNS
    assert rows[1][0] == "iPhone 16"


RESULT = {
    "查询词": "兰蔻菁纯眼霜5ml*5",
    "检索词": "兰蔻菁纯眼霜5ml*5",
    "店铺层级": "品牌官方旗舰店",
    "结果类型": "大规格换算",
    "店铺": "Lancome兰蔻官方旗舰店",
    "规格": "5ml×5",
    "同规格价格(元)": None,
    "正装规格": "20ml",
    "正装大规格单价(元)": 400.0,
    "换算小规格总价(元)": 500.0,
    "折算单支价(元)": 100.0,
    "商品标题": "兰蔻菁纯眼霜20ml 正装",
    "商品链接": "https://item.taobao.com/item.htm?id=1",
    "备注": "品牌官方旗舰店无同规格，按正装 20ml 单价折算 5ml×5",
}


def test_export_report_writes_result_sheet(tmp_path: Path):
    path = export_report([RESULT], [], tmp_path / "旗舰结果.xlsx")
    workbook = load_workbook(path)
    assert workbook.sheetnames == ["结果"]
    assert [cell.value for cell in workbook["结果"][1]] == RESULT_COLUMNS
    assert workbook["结果"]["J2"].value == 500.0


def test_export_report_csv(tmp_path: Path):
    paths = export_report_csv([RESULT], [], tmp_path / "旗舰结果.csv")
    assert len(paths) == 1
    with paths[0].open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0] == RESULT_COLUMNS
    assert rows[1][0] == "兰蔻菁纯眼霜5ml*5"