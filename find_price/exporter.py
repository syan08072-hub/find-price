"""结果导出：Excel 多 sheet 或 CSV（只依赖 openpyxl / 标准库）。"""

from __future__ import annotations

import csv
from pathlib import Path

from openpyxl import Workbook
from openpyxl.utils import get_column_letter

DETAIL_COLUMNS = [
    "查询词",
    "检索词",
    "价格排名",
    "商品标题",
    "原价(元)",
    "出价店铺",
    "销量",
    "商品ID",
    "商品链接",
    "匹配度",
]
SUMMARY_COLUMNS = [
    "查询词",
    "检索词",
    "匹配数",
    "最低原价",
    "中位原价",
    "平均原价",
    "最低价商品",
    "最低价店铺",
    "最低价链接",
    "抓取时间",
]
FAILED_COLUMNS = ["查询词", "失败原因"]

RESULT_COLUMNS = [
    "查询词",
    "检索词",
    "店铺层级",
    "结果类型",
    "店铺",
    "规格",
    "同规格价格(元)",
    "正装规格",
    "正装大规格单价(元)",
    "换算小规格总价(元)",
    "折算单支价(元)",
    "商品标题",
    "商品链接",
    "备注",
]


def _display_width(text: str) -> int:
    return sum(2 if ord(ch) > 127 else 1 for ch in text)


def _cell_value(row: dict, column: str):
    value = row.get(column)
    return "" if value is None else value


def _fill_sheet(worksheet, columns: list[str], rows: list[dict], max_width: int = 80) -> None:
    worksheet.append(columns)
    for row in rows:
        worksheet.append([_cell_value(row, column) for column in columns])
    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = worksheet.dimensions
    for index, column in enumerate(columns, 1):
        width = max(
            [_display_width(column)]
            + [_display_width(str(_cell_value(row, column))) for row in rows]
        )
        worksheet.column_dimensions[get_column_letter(index)].width = min(max(10, width + 2), max_width)


def export_excel(detail: list[dict], summary: list[dict], failed: list[dict], path: str | Path) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)

    workbook = Workbook()
    detail_sheet = workbook.active
    detail_sheet.title = "明细"
    _fill_sheet(detail_sheet, DETAIL_COLUMNS, detail)

    _fill_sheet(workbook.create_sheet("汇总"), SUMMARY_COLUMNS, summary)
    if failed:
        _fill_sheet(workbook.create_sheet("失败"), FAILED_COLUMNS, failed)

    workbook.save(output)
    return output


def export_report(results: list[dict], failed: list[dict], path: str | Path) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)

    workbook = Workbook()
    result_sheet = workbook.active
    result_sheet.title = "结果"
    _fill_sheet(result_sheet, RESULT_COLUMNS, results)
    if failed:
        _fill_sheet(workbook.create_sheet("失败"), FAILED_COLUMNS, failed)

    workbook.save(output)
    return output


def _write_csv_file(path: Path, columns: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: _cell_value(row, column) for column in columns})


def export_report_csv(results: list[dict], failed: list[dict], path: str | Path) -> list[Path]:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.suffix.lower() == ".csv":
        result_path = output
    else:
        result_path = output.with_name(output.name + "_结果.csv")

    _write_csv_file(result_path, RESULT_COLUMNS, results)
    paths = [result_path]
    if failed:
        failed_path = result_path.with_name(result_path.stem + "_失败.csv")
        _write_csv_file(failed_path, FAILED_COLUMNS, failed)
        paths.append(failed_path)
    return paths


def export_csv(detail: list[dict], summary: list[dict], failed: list[dict], path: str | Path) -> list[Path]:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    base = output.with_suffix("") if output.suffix.lower() == ".csv" else output
    paths: list[Path] = []

    detail_path = base.with_name(base.name + "_明细.csv")
    _write_csv_file(detail_path, DETAIL_COLUMNS, detail)
    paths.append(detail_path)

    summary_path = base.with_name(base.name + "_汇总.csv")
    _write_csv_file(summary_path, SUMMARY_COLUMNS, summary)
    paths.append(summary_path)

    if failed:
        failed_path = base.with_name(base.name + "_失败.csv")
        _write_csv_file(failed_path, FAILED_COLUMNS, failed)
        paths.append(failed_path)
    return paths