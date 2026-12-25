"""输入解析：粘贴文本 / xlsx / csv，组合品牌+产品+规格，保序去重。"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from openpyxl import load_workbook

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_ROWS = 3000
MAX_QUERIES = 500
MAX_QUERY_CHARS = 200
MAX_COLUMNS = 30

_NAME_HEADERS = {"商品名称", "商品名", "名称", "name", "keyword", "title", "query", "品名"}
_PRODUCT_HEADERS = {"产品", "产品名", "商品", "商品名", "品名"}
_BRAND_HEADERS = {"品牌", "brand"}
_SPEC_HEADERS = {"规格", "规格型号", "容量", "净含量", "size", "spec", "specification", "型号"}


class InputError(ValueError):
    """输入文件或粘贴内容不合法。"""


@dataclass
class ParsedInput:
    queries: list[str]
    brands: list[str] = field(default_factory=list)
    raw_count: int = 0
    duplicate_count: int = 0
    skipped_count: int = 0
    warnings: list[str] = field(default_factory=list)
    source_name: str = ""
    skus: list = field(default_factory=list)  # 仅二级市场模式填充，旧模式保持为空


def _norm(value) -> str:
    text = "" if value is None else str(value)
    text = re.sub(r"[\x00-\x1f\x7f]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _lower_set(words: set[str]) -> set[str]:
    return {word.lower() for word in words}


def _header_map(row: list[str]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for index, cell in enumerate(row):
        key = _norm(cell).lower()
        if not key:
            continue
        if key in _lower_set(_NAME_HEADERS):
            mapping["name"] = index
        elif key in _lower_set(_BRAND_HEADERS):
            mapping["brand"] = index
        elif key in _lower_set(_SPEC_HEADERS):
            mapping["spec"] = index
        elif key in _lower_set(_PRODUCT_HEADERS):
            mapping["product"] = index
    return mapping


def _compose(brand: str, product: str, spec: str) -> str:
    brand = _norm(brand)
    product = _norm(product)
    spec = _norm(spec)
    if brand and brand.lower() not in product.lower() and brand.lower() not in spec.lower():
        product = f"{brand} {product}".strip()
    if spec and spec.lower() not in product.lower():
        product = f"{product} {spec}".strip()
    return _norm(product)


def _cell(row: list[str], index: int | None) -> str:
    if index is None or index >= len(row):
        return ""
    return _norm(row[index])


def _parse_table(
    rows: list[list[str]],
    column: str | None,
    source_name: str,
    *,
    file_input: bool = False,
) -> ParsedInput:
    rows = [[_norm(cell) for cell in row[:MAX_COLUMNS]] for row in rows]
    rows = [row for row in rows if any(row)]
    if not rows:
        raise InputError("输入内容没有数据行")

    header_map = _header_map(rows[0])
    has_header = bool(header_map)
    data_rows = rows[1:] if has_header else rows

    column_index: int | None = None
    if column:
        target = _norm(column).lower()
        for index, cell in enumerate(rows[0]):
            if _norm(cell).lower() == target:
                column_index = index
                has_header = True
                data_rows = rows[1:]
                break
        if column_index is None:
            headers = [cell for cell in rows[0] if cell]
            raise InputError(
                f"找不到列 “{column}”，现有列: {', '.join(headers) or '（空表头）'}"
            )

    warnings: list[str] = []

    def _compose_from_row(row: list[str]) -> str:
        if column_index is not None:
            return _cell(row, column_index)
        if "name" in header_map:
            return _cell(row, header_map["name"])
        if "brand" in header_map or "product" in header_map or "spec" in header_map:
            return _compose(
                _cell(row, header_map.get("brand")),
                _cell(row, header_map.get("product")),
                _cell(row, header_map.get("spec")),
            )
        if len(row) == 1:
            return row[0]
        if len(row) == 2:
            return _compose("", row[0], row[1])
        return _compose(row[0], row[1], row[2])

    if not has_header and file_input:
        warnings.append("未识别到表头，已按列顺序解析")
    if has_header and column_index is None and "name" not in header_map and not any(
        key in header_map for key in ("brand", "product", "spec")
    ):
        warnings.append("未识别到商品/品牌/产品列，已按第一列作为商品名")

    queries: list[str] = []
    brands: list[str] = []
    seen: set[str] = set()
    raw_count = 0
    duplicate_count = 0
    skipped_count = 0

    for row in data_rows[:MAX_ROWS]:
        if not any(row):
            continue
        raw_count += 1
        query = _compose_from_row(row)
        if not query:
            skipped_count += 1
            continue
        if len(query) > MAX_QUERY_CHARS:
            skipped_count += 1
            continue
        if header_map and "brand" in header_map:
            brand_value = _cell(row, header_map["brand"])
        elif not has_header and column_index is None and len(row) >= 3:
            # 无表头的三列约定为「品牌 / 产品 / 规格」，品牌列同样要参与官方店判断
            brand_value = _cell(row, 0)
        else:
            brand_value = ""
        if brand_value and brand_value not in brands:
            brands.append(brand_value)
        if query in seen:
            duplicate_count += 1
            continue
        seen.add(query)
        queries.append(query)

    if len(data_rows) > MAX_ROWS:
        warnings.append(f"超过 {MAX_ROWS} 行，仅处理前 {MAX_ROWS} 行")

    if not queries:
        raise InputError("没有解析到有效的商品名称")
    if len(queries) > MAX_QUERIES:
        raise InputError(
            f"去重后共 {len(queries)} 个商品，超过单次 {MAX_QUERIES} 条上限，请分批查询"
        )
    if skipped_count:
        warnings.append(f"有 {skipped_count} 条因超长或为空被跳过")

    return ParsedInput(
        queries=queries,
        brands=brands,
        raw_count=raw_count,
        duplicate_count=duplicate_count,
        skipped_count=skipped_count,
        warnings=warnings,
        source_name=source_name,
    )


def _csv_rows(text: str, delimiter: str | None = None) -> list[list[str]]:
    if delimiter is None:
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",\t;")
            delimiter = dialect.delimiter
        except csv.Error:
            delimiter = ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    return [[_norm(cell) for cell in row] for row in reader]


def parse_pasted_text(text: str) -> ParsedInput:
    text = (text or "").lstrip("﻿")
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise InputError("没有检测到商品内容")

    if any("\t" in line for line in lines):
        rows = _csv_rows(text, "\t")
    else:
        comma_counts = [line.count(",") for line in lines]
        positive = [count for count in comma_counts if count > 0]
        use_comma = (
            len(positive) >= 2
            and positive[0] >= 1
            and max(positive) == min(positive)
        )
        rows = _csv_rows(text, ",") if use_comma else [[line] for line in lines]

    return _parse_table(rows, None, "粘贴文本")


def _decode_csv(data: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise InputError("CSV 编码无法识别，请另存为 UTF-8 或 GBK")


def _xlsx_rows(data: bytes, sheet: str | int | None) -> list[list[str]]:
    if not data.startswith(b"PK\x03\x04"):
        raise InputError("文件不是有效的 .xlsx（缺少 zip 头）")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            total_size = sum(info.file_size for info in archive.infolist())
            if total_size > 50 * 1024 * 1024:
                raise InputError("xlsx 解压后过大，请精简后重试")
    except zipfile.BadZipFile as exc:
        raise InputError("文件不是有效的 .xlsx") from exc

    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise InputError("无法读取 xlsx 文件") from exc

    try:
        if isinstance(sheet, str) and sheet.isdigit():
            sheet = int(sheet)
        if isinstance(sheet, str):
            if sheet not in workbook.sheetnames:
                raise InputError(
                    f"找不到工作表 “{sheet}”，现有: {', '.join(workbook.sheetnames)}"
                )
            worksheet = workbook[sheet]
        else:
            worksheet = workbook.worksheets[sheet or 0]
        rows = [
            [_norm(value) for value in row[:MAX_COLUMNS]]
            for row in worksheet.iter_rows(values_only=True)
        ]
    finally:
        workbook.close()
    return rows


def parse_uploaded_file(
    data: bytes,
    filename: str,
    sheet: str | int | None = None,
    column: str | None = None,
) -> ParsedInput:
    if len(data) > MAX_UPLOAD_BYTES:
        raise InputError("文件超过 5 MiB，请分批上传")
    suffix = Path(filename or "").suffix.lower()
    if suffix == ".csv":
        rows = _csv_rows(_decode_csv(data))
    elif suffix in (".xlsx", ".xlsm"):
        rows = _xlsx_rows(data, sheet)
    elif suffix == ".xls":
        raise InputError("暂不支持旧版 .xls，请另存为 .xlsx 后重试")
    else:
        raise InputError("仅支持 .xlsx / .xlsm / .csv 文件")
    return _parse_table(rows, column, filename or "上传文件", file_input=True)


def parse_input_path(
    path: str | Path,
    sheet: str | int | None = None,
    column: str | None = None,
) -> ParsedInput:
    source = Path(path)
    if not source.exists():
        raise FileNotFoundError(f"输入文件不存在: {source}")
    return parse_uploaded_file(source.read_bytes(), source.name, sheet, column)


def read_keywords(
    path: str | Path,
    sheet: str | int | None = None,
    column: str | None = None,
) -> list[str]:
    """CLI 兼容入口。"""
    return parse_input_path(path, sheet, column).queries