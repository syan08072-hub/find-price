import threading
from pathlib import Path

import pytest

from find_price.config import AppConfig
from find_price.service import (
    BatchOptions,
    MODE_LABELS,
    all_shops_rows,
    flagship_rows,
    run_batch,
)
from find_price.taobao_client import MockClient, TaobaoError

FIXTURE = Path(__file__).parent / "fixtures" / "material_optional.json"


def make_config(**overrides):
    values = {
        "app_key": "test-key",
        "app_secret": "test-secret",
        "adzone_id": "test-zone",
        "qps_delay": 0,
        "max_pages": 1,
    }
    values.update(overrides)
    return AppConfig(**values)


def factory(_config):
    return MockClient(FIXTURE)


def test_run_batch_flagship_keeps_order_and_spec():
    items = run_batch(
        queries=["iPhone 16 128GB", "iPhone 16 Pro 256GB"],
        config=make_config(),
        options=BatchOptions(mode="any_flagship"),
        client_factory=factory,
    )
    assert [item.status for item in items] == ["done", "done"]
    assert [item.result["查询词"] for item in items] == [
        "iPhone 16 128GB",
        "iPhone 16 Pro 256GB",
    ]
    assert items[0].result["结果类型"] == "同规格"
    assert items[0].result["店铺"] == "Apple官方旗舰店"
    assert items[0].result["同规格价格(元)"] == 5999.0


def test_run_batch_brand_only_marks_other_flagship_not_found():
    items = run_batch(
        queries=["iPhone 16 128GB"],
        config=make_config(brand_keywords=["兰蔻"]),
        options=BatchOptions(mode="brand_official"),
        client_factory=factory,
    )
    assert items[0].status == "done"
    assert items[0].result["结果类型"] == "未找到"
    assert items[0].result["店铺层级"] == ""
    assert "品牌官方旗舰店" in items[0].result["备注"]


def test_run_batch_all_shops_builds_detail_and_summary():
    items = run_batch(
        queries=["iPhone 16 128GB"],
        config=make_config(),
        options=BatchOptions(mode="all_shops", top_n=3),
        client_factory=factory,
    )
    item = items[0]
    assert item.status == "done"
    assert item.kind == "all_shops"
    assert item.detail
    assert len(item.detail) <= 3
    assert item.summary["匹配数"] == len(item.detail)
    assert item.summary["最低原价"] is not None
    detail, summary, failed = all_shops_rows(items)
    assert len(summary) == 1
    assert failed == []
    assert detail[0]["查询词"] == "iPhone 16 128GB"


def test_run_batch_marks_single_failure_and_continues():
    class FailingClient(MockClient):
        def call(self, method, **params):
            if params.get("q") == "坏商品":
                raise TaobaoError("boom")
            return super().call(method, **params)

    items = run_batch(
        queries=["坏商品", "iPhone 16 128GB"],
        config=make_config(),
        options=BatchOptions(mode="any_flagship"),
        client_factory=lambda _config: FailingClient(FIXTURE),
    )
    assert items[0].status == "failed"
    assert "boom" in items[0].error
    assert items[1].status == "done"
    results, failed = flagship_rows(items)
    assert len(results) == 1
    assert failed == [{"查询词": "坏商品", "失败原因": items[0].error}]


def test_run_batch_cancellation_marks_remaining():
    cancel = threading.Event()

    def progress(_item, processed, _total):
        if processed == 1:
            cancel.set()

    items = run_batch(
        queries=["iPhone 16 128GB", "iPhone 16 Pro 256GB", "iPhone 16 手机壳"],
        config=make_config(),
        options=BatchOptions(mode="any_flagship"),
        client_factory=factory,
        progress=progress,
        cancel_event=cancel,
    )
    assert items[0].status == "done"
    assert [item.status for item in items[1:]] == ["cancelled", "cancelled"]


def test_run_batch_rejects_unknown_mode():
    with pytest.raises(ValueError, match="未知"):
        run_batch(
            queries=["iPhone"],
            config=make_config(),
            options=BatchOptions(mode="bad"),  # type: ignore[arg-type]
            client_factory=factory,
        )


def test_mode_labels_cover_all_modes():
    assert set(MODE_LABELS) == {
        "brand_official",
        "any_flagship",
        "all_shops",
        "secondary",
        "secondary_sample",
    }