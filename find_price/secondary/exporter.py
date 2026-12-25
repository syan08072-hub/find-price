"""二级市场导出：价格带 + 审计明细多 sheet。"""

from __future__ import annotations

import json
from pathlib import Path

from openpyxl import Workbook

from ..exporter import _fill_sheet
from ..service import ItemResult

BAND_COLUMNS = [
    "序号",
    "查询词",
    "品牌",
    "产品",
    "规格",
    "样本状态",
    "价格带",
    "样本口径",
    "价格校验",
    "主流价",
    "主流价方式",
    "主流簇样本",
    "多峰",
    "锚点样本",
    "可信度",
    "备注",
    "主带P25",
    "主带P50",
    "主带P75",
    "观察带P10",
    "观察带P90",
    "最低",
    "最高",
    "单店最大占比",
    "带宽比",
    "相对带宽",
    "收敛",
    "不收敛原因",
    "主价格口径",
    "划线价中位",
    "宽松入池",
    "抓取时间",
    "低价带下限",
    "低价带上限",
    "低价带P5",
    "低价带P10",
    "低价带P25",
    "低价带P50",
    "最低可信价",
    "低价带样本",
    "低价锚点listing数",
    "低价锚点店铺数",
    "低价锚点单店最大占比",
    "低价带可信度",
    "低价带状态",
    "低价带提示",
]

DETAIL_COLUMNS = [
    "分组",
    "查询词",
    "商品ID",
    "商品标题",
    "店铺",
    "店铺类型",
    "价格(元)",
    "价格口径",
    "划线价",
    "券金额",
    "券门槛",
    "销量",
    "各维判定",
    "闸门结论",
    "剔除阶段",
    "剔除原因",
    "命中检索词",
    "商品链接",
    "低价锚点",
    "低价锚点原因",
]

LOW_ANCHOR_COLUMNS = [
    "查询词",
    "商品标题",
    "店铺",
    "价格(元)",
    "价格口径",
    "低价锚点",
    "低价锚点原因",
    "商品链接",
]

REJECT_COLUMNS = [
    "查询词",
    "商品ID",
    "商品标题",
    "店铺",
    "店铺类型",
    "价格(元)",
    "剔除阶段",
    "剔除原因",
    "失败维度",
    "商品链接",
]

UNKNOWN_COLUMNS = [
    "查询词",
    "商品ID",
    "商品标题",
    "店铺",
    "店铺类型",
    "价格(元)",
    "价格口径",
    "未确认维度",
    "建议",
    "商品链接",
]

SHOP_COLUMNS = [
    "查询词",
    "店铺",
    "店铺类型",
    "排除阶段",
    "命中词",
    "商品数",
    "价格中位",
    "最低",
    "最高",
    "是否进带",
]

SUMMARY_COLUMNS = [
    "查询词",
    "样本状态",
    "检索档数",
    "API调用数",
    "原始条数",
    "入池",
    "未确认",
    "剔除",
    "店铺类型",
    "价格口径",
    "耗时(秒)",
]

FAILED_COLUMNS = ["查询词", "失败阶段", "失败原因", "操作建议"]


def _band_row(item: ItemResult) -> dict:
    result = item.result or {}
    listings = result.get("低价锚点listing数", 0)
    shops = result.get("低价锚点店铺数", 0)
    return {
        "序号": item.index + 1,
        "查询词": item.query,
        "品牌": result.get("品牌", ""),
        "产品": result.get("产品", ""),
        "规格": result.get("规格", ""),
        "样本状态": result.get("样本状态", "失败" if item.status == "failed" else ""),
        "价格带": result.get("价格带", ""),
        "样本口径": result.get("样本口径", ""),
        "价格校验": result.get("价格校验", ""),
        "主流价": result.get("主流价"),
        "主流价方式": result.get("主流价方式", ""),
        "主流簇样本": result.get("主流簇样本", ""),
        "多峰": result.get("多峰", ""),
        "锚点样本": f"{listings} 条 / {shops} 家",
        "可信度": result.get("可信度", ""),
        "备注": result.get("备注", "") or item.error or "",
        "主带P25": result.get("主带P25"),
        "主带P50": result.get("主带P50"),
        "主带P75": result.get("主带P75"),
        "观察带P10": result.get("观察带P10"),
        "观察带P90": result.get("观察带P90"),
        "最低": result.get("最低"),
        "最高": result.get("最高"),
        "单店最大占比": result.get("单店最大占比"),
        "带宽比": result.get("带宽比"),
        "相对带宽": result.get("相对带宽"),
        "收敛": result.get("收敛", ""),
        "不收敛原因": result.get("不收敛原因", ""),
        "主价格口径": result.get("主价格口径", ""),
        "划线价中位": result.get("划线价中位"),
        "宽松入池": result.get("宽松入池", 0),
        "抓取时间": (item.meta or {}).get("captured_at", ""),
        "低价带下限": result.get("低价带下限"),
        "低价带上限": result.get("低价带上限"),
        "低价带P5": result.get("低价带P5"),
        "低价带P10": result.get("低价带P10"),
        "低价带P25": result.get("低价带P25"),
        "低价带P50": result.get("低价带P50"),
        "最低可信价": result.get("最低可信价"),
        "低价带样本": result.get("低价带样本", ""),
        "低价锚点listing数": result.get("低价锚点listing数", 0),
        "低价锚点店铺数": result.get("低价锚点店铺数", 0),
        "低价锚点单店最大占比": result.get("低价锚点单店最大占比"),
        "低价带可信度": result.get("低价带可信度", ""),
        "低价带状态": result.get("低价带状态", ""),
        "低价带提示": result.get("低价带提示", ""),
    }


def secondary_rows(items: list[ItemResult]) -> list[dict]:
    return [_band_row(item) for item in items if item.kind == "secondary"]


def _reject_row(row: dict) -> dict:
    return {
        "查询词": row.get("查询词", ""),
        "商品ID": row.get("商品ID", ""),
        "商品标题": row.get("商品标题", ""),
        "店铺": row.get("店铺", ""),
        "店铺类型": row.get("店铺类型", ""),
        "价格(元)": row.get("价格(元)"),
        "剔除阶段": row.get("剔除阶段", ""),
        "剔除原因": row.get("剔除原因", ""),
        "失败维度": row.get("各维判定", ""),
        "商品链接": row.get("商品链接", ""),
    }


def _unknown_row(row: dict) -> dict:
    return {
        "查询词": row.get("查询词", ""),
        "商品ID": row.get("商品ID", ""),
        "商品标题": row.get("商品标题", ""),
        "店铺": row.get("店铺", ""),
        "店铺类型": row.get("店铺类型", ""),
        "价格(元)": row.get("价格(元)"),
        "价格口径": row.get("价格口径", ""),
        "未确认维度": row.get("各维判定", ""),
        "建议": "打开链接核对标题/规格",
        "商品链接": row.get("商品链接", ""),
    }


def _summary_row(item: ItemResult) -> dict:
    summary = item.summary or {}
    return {
        "查询词": item.query,
        "样本状态": (item.result or {}).get("样本状态", ""),
        "检索档数": summary.get("检索档数", 0),
        "API调用数": summary.get("API调用数", 0),
        "原始条数": summary.get("原始条数", 0),
        "入池": summary.get("入池", 0),
        "未确认": summary.get("UNCONFIRMED", 0),
        "剔除": summary.get("REJECT", 0),
        "店铺类型": json.dumps(summary.get("店铺类型", {}), ensure_ascii=False),
        "价格口径": json.dumps(summary.get("价格口径", {}), ensure_ascii=False),
        "耗时(秒)": (item.meta or {}).get("elapsed_seconds", ""),
    }


def export_secondary_excel(items: list[ItemResult], path: str | Path) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)

    band_rows = secondary_rows(items)
    detail_rows: list[dict] = []
    low_anchor_rows: list[dict] = []
    reject_rows: list[dict] = []
    unknown_rows: list[dict] = []
    shop_rows: list[dict] = []
    summary_rows: list[dict] = []
    failed_rows: list[dict] = []

    for item in items:
        if item.status == "failed":
            failed_rows.append(
                {
                    "查询词": item.query,
                    "失败阶段": "输入" if item.result is None else "采集/内部",
                    "失败原因": item.error or "未知错误",
                    "操作建议": "检查商品名称、规格写法后重试",
                }
            )
            continue
        if item.status != "done":
            continue
        detail_rows.extend(item.detail or [])
        for row in item.detail or []:
            if (
                row.get("分组") in ("入池", "入池（宽松）")
                and row.get("低价锚点") == "是"
            ):
                low_anchor_rows.append(
                    {
                        "查询词": row.get("查询词", ""),
                        "商品标题": row.get("商品标题", ""),
                        "店铺": row.get("店铺", ""),
                        "价格(元)": row.get("价格(元)"),
                        "价格口径": row.get("价格口径", ""),
                        "低价锚点": row.get("低价锚点", ""),
                        "低价锚点原因": row.get("低价锚点原因", ""),
                        "商品链接": row.get("商品链接", ""),
                    }
                )
        reject_rows.extend(_reject_row(row) for row in (item.rejected or []))
        unknown_rows.extend(_unknown_row(row) for row in (item.unknown or []))
        for row in item.shop_stats or []:
            shop_rows.append({"查询词": item.query, **row})
        summary_rows.append(_summary_row(item))

    workbook = Workbook()
    band_sheet = workbook.active
    band_sheet.title = "价格带"
    _fill_sheet(band_sheet, BAND_COLUMNS, band_rows)

    _fill_sheet(
        workbook.create_sheet("入池明细"),
        DETAIL_COLUMNS,
        [row for row in detail_rows if row.get("分组") in ("入池", "入池（宽松）")],
    )
    _fill_sheet(
        workbook.create_sheet("低价锚点"),
        LOW_ANCHOR_COLUMNS,
        low_anchor_rows,
    )
    _fill_sheet(workbook.create_sheet("剔除明细"), REJECT_COLUMNS, reject_rows)
    _fill_sheet(workbook.create_sheet("未确认池"), UNKNOWN_COLUMNS, unknown_rows)
    _fill_sheet(workbook.create_sheet("店铺分布"), SHOP_COLUMNS, shop_rows)
    _fill_sheet(workbook.create_sheet("运行摘要"), SUMMARY_COLUMNS, summary_rows)
    _fill_sheet(workbook.create_sheet("失败"), FAILED_COLUMNS, failed_rows)

    workbook.save(output)
    return output


def export_secondary_json(items: list[ItemResult], path: str | Path) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = [item.to_dict() for item in items]
    output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return output
