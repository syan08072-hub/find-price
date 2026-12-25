from pathlib import Path

from find_price.config import AppConfig
from find_price.secondary.inputs import parse_secondary_keyword
from find_price.secondary.pipeline import _loose_product_candidate, run_secondary_batch
from find_price.secondary.schema import DimensionVerdict, GateResult
from find_price.service import BatchOptions
from find_price.taobao_client import MockClient, TaobaoError

FIXTURE = Path(__file__).parent / "fixtures" / "secondary_material.json"
LOOSE_FIXTURE = Path(__file__).parent / "fixtures" / "secondary_loose.json"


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


def test_secondary_pipeline_builds_band_and_audit():
    item = make_items()[0]
    assert item.status == "done"
    assert item.kind == "secondary"
    assert item.result["样本状态"] == "已出带"
    assert item.result["合格listing数"] == 8
    assert item.result["合格店铺数"] == 6
    assert item.result["价格带"]

    assert item.summary["入池"] == 8
    assert item.summary["UNCONFIRMED"] == 2
    assert item.summary["REJECT"] == 8
    assert set(item.summary["店铺类型"]) == {"二级市场", "排除"}

    groups = {}
    for row in item.detail:
        groups[row["分组"]] = groups.get(row["分组"], 0) + 1
    assert groups == {"入池": 8, "未确认": 2, "剔除": 8}

    assert all(
        row["店铺类型"] in ("二级市场", "排除") for row in item.detail
    )
    assert all(
        row["店铺类型"] in ("二级市场", "排除") for row in item.shop_stats
    )


def test_secondary_pipeline_allows_missing_spec_input():
    config = AppConfig(
        app_key="test-key",
        app_secret="test-secret",
        adzone_id="test-zone",
        qps_delay=0,
        max_pages=1,
    )
    from find_price.secondary.spec_extract import build_sku_spec

    spec = build_sku_spec(0, raw_query="修丽可 色修精华")
    items = run_secondary_batch(
        queries=["修丽可 色修精华"],
        skus=[spec],
        config=config,
        options=BatchOptions(mode="secondary", max_pages=1, qps_delay=0),
        client_factory=lambda _config: MockClient(FIXTURE),
    )
    assert items[0].status == "done"
    assert items[0].result["规格"] == "未指定"
    assert items[0].summary["入池"] >= 1
    assert "未提供规格" in items[0].result["备注"]


def test_secondary_pipeline_marks_recall_failure():
    class FailingClient(MockClient):
        def call(self, method, **params):
            raise TaobaoError("network", "boom")

    config = AppConfig(
        app_key="test-key",
        app_secret="test-secret",
        adzone_id="test-zone",
        qps_delay=0,
        max_pages=1,
    )
    parsed = parse_secondary_keyword("修丽可 色修精华 30ml")
    items = run_secondary_batch(
        queries=parsed.queries,
        skus=parsed.skus,
        config=config,
        options=BatchOptions(mode="secondary", max_pages=1, qps_delay=0),
        client_factory=lambda _config: FailingClient(FIXTURE),
    )
    assert items[0].status == "failed"
    assert "boom" in items[0].error


def test_partial_product_match_passes_strictly():
    config = AppConfig(
        app_key="test-key",
        app_secret="test-secret",
        adzone_id="test-zone",
        qps_delay=0,
        max_pages=1,
    )
    parsed = parse_secondary_keyword("OLAY 超红瓶面霜 紧致 保湿 50ml")
    items = run_secondary_batch(
        queries=parsed.queries,
        skus=parsed.skus,
        config=config,
        options=BatchOptions(mode="secondary", max_pages=1, qps_delay=0),
        client_factory=lambda _config: MockClient(LOOSE_FIXTURE),
    )
    item = items[0]
    assert item.status == "done"
    # 品牌、规格一致且同品类时，部分产品词命中现在直接 PASS，不再依赖宽松入池
    assert item.summary["入池"] == 4
    assert item.summary["宽松入池"] == 0
    assert all(
        row["闸门结论"] == "PASS"
        for row in item.detail
        if row.get("分组") == "入池"
    )


def test_loose_product_candidate_still_requires_partial_hits():
    gate = GateResult(
        verdict="UNCONFIRMED",
        dimensions=[
            DimensionVerdict("品牌", "PASS"),
            DimensionVerdict(
                "型号/产品",
                "UNCONFIRMED",
                "超红瓶面霜 紧致 保湿",
                "紧致 保湿",
            ),
            DimensionVerdict("净含量", "PASS"),
        ],
    )
    assert _loose_product_candidate(gate)
    gate_only_brand = GateResult(
        verdict="UNCONFIRMED",
        dimensions=[
            DimensionVerdict("品牌", "PASS"),
            DimensionVerdict("型号/产品", "UNCONFIRMED", "超红瓶面霜 紧致", ""),
            DimensionVerdict("净含量", "PASS"),
        ],
    )
    assert not _loose_product_candidate(gate_only_brand)
