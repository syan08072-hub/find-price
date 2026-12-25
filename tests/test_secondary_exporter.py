from pathlib import Path

from openpyxl import load_workbook

from find_price.config import AppConfig
from find_price.secondary.exporter import export_secondary_excel, export_secondary_json
from find_price.secondary.inputs import parse_secondary_keyword
from find_price.secondary.pipeline import run_secondary_batch
from find_price.secondary.stats import replay_band
from find_price.service import BatchOptions
from find_price.taobao_client import MockClient

FIXTURE = Path(__file__).parent / "fixtures" / "secondary_material.json"


def make_items():
    config = AppConfig(
        app_key="test-key",
        app_secret="test-secret",
        adzone_id="test-zone",
        qps_delay=0,
        max_pages=1,
    )
    parsed = parse_secondary_keyword("修丽可 色修精华 30ml")
    return run_secondary_batch(
        queries=parsed.queries,
        skus=parsed.skus,
        config=config,
        options=BatchOptions(mode="secondary", max_pages=1, qps_delay=0),
        client_factory=lambda _config: MockClient(FIXTURE),
    )


def test_secondary_excel_has_all_sheets(tmp_path):
    items = make_items()
    path = export_secondary_excel(items, tmp_path / "secondary.xlsx")
    workbook = load_workbook(path)

    assert workbook.sheetnames == [
        "价格带",
        "入池明细",
        "低价锚点",
        "剔除明细",
        "未确认池",
        "店铺分布",
        "运行摘要",
        "失败",
    ]
    assert workbook["价格带"]["A1"].value == "序号"
    assert workbook["价格带"]["G1"].value == "价格带"
    band_headers = [cell.value for cell in workbook["价格带"][1]]
    assert "主流价" in band_headers
    assert "主流价方式" in band_headers
    assert "主流簇样本" in band_headers
    assert "多峰" in band_headers
    assert "低价带下限" in band_headers
    assert "低价带可信度" in band_headers
    detail_headers = [cell.value for cell in workbook["入池明细"][1]]
    assert "低价锚点" in detail_headers
    assert "低价锚点原因" in detail_headers
    assert workbook["入池明细"].max_row == 9  # 表头 + 8 条入池
    assert workbook["低价锚点"].max_row >= 2
    assert workbook["未确认池"].max_row == 3  # 表头 + 2 条
    assert workbook["剔除明细"].max_row == 9  # 表头 + 8 条
    assert workbook["失败"].max_row == 1  # 只有表头


def test_secondary_json_snapshot(tmp_path):
    items = make_items()
    path = export_secondary_json(items, tmp_path / "secondary.json")
    text = path.read_text(encoding="utf-8")
    assert "修丽可" in text
    assert "店铺类型" in text
    assert "价格带" in text


def test_replay_band_matches_export():
    items = make_items()
    item = items[0]
    replayed = replay_band(item.to_dict())
    assert replayed["样本状态"] == item.result["样本状态"]
    assert replayed["价格带"] == item.result["价格带"]
    assert replayed["主流价"] == item.result["主流价"]
    assert replayed["主流价方式"] == item.result["主流价方式"]
    assert replayed["多峰"] == item.result["多峰"]
    assert replayed["主带P25"] == item.result["主带P25"]
    assert replayed["主带P75"] == item.result["主带P75"]
