import threading
import time
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import load_workbook

from find_price.config import AppConfig
from find_price.inputs import ParsedInput
from find_price.jobs import JobError, JobNotFound, JobStore
from find_price.service import BatchOptions
from find_price.taobao_client import MockClient

FIXTURE = Path(__file__).parent / "fixtures" / "material_optional.json"


def make_config():
    return AppConfig(app_key="k", app_secret="s", adzone_id="z", qps_delay=0, max_pages=1)


def parsed(*queries):
    return ParsedInput(queries=list(queries), raw_count=len(queries), source_name="测试")


def wait_for(predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError("等待超时")


def test_job_completes_and_exports_price_list_only():
    store = JobStore(make_config(), lambda _config: MockClient(FIXTURE))
    try:
        job = store.create_job(parsed("iPhone 16 128GB", "iPhone 16 Pro 256GB"), BatchOptions(mode="any_flagship"))
        snapshot = wait_for(lambda: store.snapshot(job.id) if store.snapshot(job.id)["status"] == "done" else None)
        assert snapshot["total"] == 2
        assert snapshot["processed"] == 2

        first = store.results(job.id, after=0, limit=10)
        assert first["next_after"] == 2
        assert [item["query"] for item in first["items"]] == [
            "iPhone 16 128GB",
            "iPhone 16 Pro 256GB",
        ]
        assert first["items"][0]["result"]["结果类型"] == "同规格"

        empty = store.results(job.id, after=2, limit=10)
        assert empty["items"] == []

        filename, data = store.export(job.id)
        assert filename.endswith(".xlsx")
        workbook = load_workbook(BytesIO(data))
        assert "结果" in workbook.sheetnames
        assert "商品清单" not in workbook.sheetnames
        assert all("商品清单" not in name for name in workbook.sheetnames)
    finally:
        store.close()


def test_export_before_finish_is_rejected():
    gate = threading.Event()

    class BlockingClient(MockClient):
        def call(self, method, **params):
            gate.wait(5)
            return super().call(method, **params)

    store = JobStore(make_config(), lambda _config: BlockingClient(FIXTURE))
    try:
        job = store.create_job(parsed("iPhone 16 128GB"), BatchOptions(mode="any_flagship"))
        wait_for(lambda: store.snapshot(job.id)["status"] == "running")
        with pytest.raises(JobError, match="尚未结束"):
            store.export(job.id)
        gate.set()
        wait_for(lambda: store.snapshot(job.id)["status"] == "done")
    finally:
        gate.set()
        store.close()


def test_cancel_running_job_keeps_finished_part():
    gate = threading.Event()

    class BlockingClient(MockClient):
        def call(self, method, **params):
            gate.wait(5)
            return super().call(method, **params)

    store = JobStore(make_config(), lambda _config: BlockingClient(FIXTURE))
    try:
        job = store.create_job(
            parsed("iPhone 16 128GB", "iPhone 16 Pro 256GB"),
            BatchOptions(mode="any_flagship"),
        )
        wait_for(lambda: store.snapshot(job.id)["status"] == "running")
        store.cancel(job.id)
        gate.set()
        snapshot = wait_for(
            lambda: store.snapshot(job.id) if store.snapshot(job.id)["status"] == "cancelled" else None
        )
        assert snapshot["items"][0]["status"] == "done"
        assert snapshot["items"][1]["status"] == "cancelled"
        filename, data = store.export(job.id)
        assert filename.endswith(".xlsx")
        assert data
    finally:
        gate.set()
        store.close()


def test_brand_column_enables_brand_official_mode():
    store = JobStore(make_config(), lambda _config: MockClient(FIXTURE))
    try:
        job = store.create_job(
            ParsedInput(
                queries=["Apple iPhone 16 128GB"],
                brands=["Apple"],
                raw_count=1,
                source_name="测试",
            ),
            BatchOptions(mode="brand_official"),
        )
        snapshot = wait_for(
            lambda: store.snapshot(job.id) if store.snapshot(job.id)["status"] == "done" else None
        )
        assert snapshot["status"] == "done"
        result = store.results(job.id, after=0)["items"][0]["result"]
        assert result["结果类型"] == "同规格"
        assert result["店铺"] == "Apple官方旗舰店"
    finally:
        store.close()


def test_unknown_job_raises():
    store = JobStore(make_config(), lambda _config: MockClient(FIXTURE))
    try:
        with pytest.raises(JobNotFound):
            store.snapshot("doesnotexist")
        with pytest.raises(JobNotFound):
            store.cancel("doesnotexist")
    finally:
        store.close()