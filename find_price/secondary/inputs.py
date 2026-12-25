"""二级市场输入解析：品牌 / 产品 / 规格，独立于旧输入解析。"""

from __future__ import annotations

from pathlib import Path

from ..inputs import (
    MAX_COLUMNS,
    MAX_QUERIES,
    MAX_QUERY_CHARS,
    MAX_ROWS,
    MAX_UPLOAD_BYTES,
    InputError,
    ParsedInput,
    _csv_rows,
    _decode_csv,
    _norm,
    _xlsx_rows,
)
from .spec_extract import build_sku_spec

_NAME_HEADERS = {"商品名称", "商品名", "名称", "name", "keyword", "title", "query", "品名"}
_PRODUCT_HEADERS = {"产品", "产品名", "商品", "商品名", "品名"}
_BRAND_HEADERS = {"品牌", "brand"}
_SPEC_HEADERS = {"规格", "规格型号", "容量", "净含量", "size", "spec", "specification", "型号"}


def _lower_set(words: set[str]) -> set[str]:
    return {word.lower() for word in words}


def _header_map(row: list[str]) -> dict[str, int]:
    mapping: dict[str, int] = {}
    for index, cell in enumerate(row):
        key = _norm(cell).lower()
        if not key:
            continue
        if key in _lower_set(_BRAND_HEADERS):
            mapping["brand"] = index
        elif key in _lower_set(_SPEC_HEADERS):
            mapping["spec"] = index
        elif key in _lower_set(_NAME_HEADERS):
            mapping["name"] = index
        elif key in _lower_set(_PRODUCT_HEADERS):
            mapping["product"] = index
    return mapping


def _cell(row: list[str], index: int | None) -> str:
    if index is None or index >= len(row):
        return ""
    return _norm(row[index])


def _compose(brand: str, product: str, spec: str) -> str:
    brand = _norm(brand)
    product = _norm(product)
    spec = _norm(spec)
    parts: list[str] = []
    if brand and brand.lower() not in product.lower():
        parts.append(brand)
    if product and product.lower() not in spec.lower():
        parts.append(product)
    if spec:
        parts.append(spec)
    return _norm(" ".join(parts))


def _parse_table(
    rows: list[list[str]],
    column: str | None,
    source_name: str,
    *,
    file_input: bool = False,
    brand_hints: list[str] | tuple[str, ...] | None = None,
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
    if not has_header and file_input:
        warnings.append("未识别到表头，已按列顺序解析")

    queries: list[str] = []
    skus: list = []
    brands: list[str] = []
    seen: set[str] = set()
    raw_count = 0
    duplicate_count = 0
    skipped_count = 0

    for row in data_rows[:MAX_ROWS]:
        if not any(row):
            continue
        raw_count += 1

        brand = product = spec = ""
        if column_index is not None:
            raw = _cell(row, column_index)
            brand = _cell(row, header_map.get("brand"))
        elif "name" in header_map:
            raw = _cell(row, header_map["name"])
            brand = _cell(row, header_map.get("brand"))
            product = _cell(row, header_map.get("product"))
            spec = _cell(row, header_map.get("spec"))
        elif any(key in header_map for key in ("brand", "product", "spec")):
            brand = _cell(row, header_map.get("brand"))
            product = _cell(row, header_map.get("product"))
            spec = _cell(row, header_map.get("spec"))
            raw = _compose(brand, product, spec)
        elif len(row) == 1:
            raw = row[0]
        elif len(row) == 2:
            product, spec = row[0], row[1]
            raw = _compose("", product, spec)
        else:
            brand, product, spec = row[0], row[1], row[2]
            raw = _compose(brand, product, spec)

        if not raw:
            skipped_count += 1
            continue
        if len(raw) > MAX_QUERY_CHARS:
            skipped_count += 1
            continue

        sku = build_sku_spec(
            len(skus),
            raw_query=raw,
            brand=brand,
            product=product,
            spec=spec,
            brand_hints=brand_hints,
        )
        display_query = sku.raw_query or raw
        key = display_query.lower()
        if key in seen:
            duplicate_count += 1
            continue
        seen.add(key)

        if sku.brand and sku.brand not in brands:
            brands.append(sku.brand)
        skus.append(sku)
        queries.append(display_query)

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
        skus=skus,
    )


def parse_secondary_text(
    text: str, brand_hints: list[str] | tuple[str, ...] | None = None
) -> ParsedInput:
    text = (text or "").lstrip("﻿")
    text = text.replace("^", "\n")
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

    return _parse_table(rows, None, "粘贴文本", brand_hints=brand_hints)


def parse_secondary_uploaded_file(
    data: bytes,
    filename: str,
    sheet: str | int | None = None,
    column: str | None = None,
    brand_hints: list[str] | tuple[str, ...] | None = None,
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
    return _parse_table(
        rows,
        column,
        filename or "上传文件",
        file_input=True,
        brand_hints=brand_hints,
    )


def parse_secondary_path(
    path: str | Path,
    sheet: str | int | None = None,
    column: str | None = None,
    brand_hints: list[str] | tuple[str, ...] | None = None,
) -> ParsedInput:
    source = Path(path)
    if not source.exists():
        raise FileNotFoundError(f"输入文件不存在: {source}")
    return parse_secondary_uploaded_file(
        source.read_bytes(), source.name, sheet, column, brand_hints
    )


def parse_secondary_keyword(
    keyword: str, brand_hints: list[str] | tuple[str, ...] | None = None
) -> ParsedInput:
    text = (keyword or "").strip()
    if not text:
        raise InputError("商品名称不能为空")
    sku = build_sku_spec(0, raw_query=text, brand_hints=brand_hints)
    return ParsedInput(
        queries=[sku.raw_query or text],
        brands=[sku.brand] if sku.brand else [],
        raw_count=1,
        source_name="命令行关键词",
        skus=[sku],
    )
