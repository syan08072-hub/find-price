import http.client
import json
import threading
import time
import urllib.error
import urllib.request
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import load_workbook

from find_price.config import AppConfig
from find_price.taobao_client import MockClient
from find_price.web_server import create_server

FIXTURE = Path(__file__).parent / "fixtures" / "material_optional.json"
SECONDARY_FIXTURE = Path(__file__).parent / "fixtures" / "secondary_material.json"


@pytest.fixture(scope="module")
def server():
    config = AppConfig(app_key="test-key", app_secret="test-secret", adzone_id="test-zone")
    instance = create_server(
        config,
        host="127.0.0.1",
        port=0,
        client_factory=lambda _config: MockClient(FIXTURE),
        mock=True,
    )
    thread = threading.Thread(target=instance.serve_forever, daemon=True)
    thread.start()
    yield instance
    instance.shutdown()
    instance.server_close()
    instance.store.close()


def base_url(server):
    return f"http://127.0.0.1:{server.server_address[1]}"


def request(url, method="GET", body=None, headers=None):
    payload = None
    request_headers = dict(headers or {})
    if body is not None:
        payload = json.dumps(body).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=payload, method=method, headers=request_headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers)


def wait_finished(server, job_id, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, body, _headers = request(base_url(server) + f"/api/jobs/{job_id}")
        payload = json.loads(body)
        if payload["status"] in ("done", "cancelled", "failed"):
            return payload
        time.sleep(0.05)
    raise AssertionError("任务没有在预期时间内结束")


def test_health_config_and_index(server):
    url = base_url(server)
    status, body, headers = request(url + "/api/health")
    assert status == 200
    assert json.loads(body) == {"ok": True}

    status, body, _headers = request(url + "/api/config")
    config = json.loads(body)
    assert status == 200
    assert config["mock"] is True
    assert {mode["id"] for mode in config["modes"]} == {
        "brand_official",
        "any_flagship",
        "all_shops",
        "secondary",
        "secondary_sample",
    }
    text = body.decode("utf-8")
    assert "test-secret" not in text
    assert "test-key" not in text
    assert "test-zone" not in text

    status, body, headers = request(url + "/")
    assert status == 200
    assert "找价格" in body.decode("utf-8")
    assert headers.get("X-Content-Type-Options") == "nosniff"
    assert "default-src 'self'" in headers.get("Content-Security-Policy", "")

    status, _body, _headers = request(url + "/static/app.js")
    assert status == 200


def test_security_checks(server):
    url = base_url(server)

    status, _body, _headers = request(url + "/config.yaml")
    assert status == 404

    status, _body, _headers = request(url + "/static/%2e%2e/config.yaml")
    assert status == 404

    status, _body, _headers = request(
        url + "/api/jobs",
        method="POST",
        body={"mode": "all_shops", "source": {"type": "text", "text": "x"}},
        headers={"Origin": "http://evil.example"},
    )
    assert status == 403

    status, _body, _headers = request(
        url + "/api/jobs",
        method="POST",
        body={"mode": "all_shops", "source": {"type": "text", "text": "x"}},
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert status == 403

    connection = http.client.HTTPConnection(
        "127.0.0.1", server.server_address[1], timeout=5
    )
    connection.request("GET", "/api/health", headers={"Host": "evil.example"})
    response = connection.getresponse()
    assert response.status == 403
    response.read()
    connection.close()


def test_rejects_wrong_content_type(server):
    connection = http.client.HTTPConnection(
        "127.0.0.1", server.server_address[1], timeout=5
    )
    connection.request(
        "POST",
        "/api/jobs",
        body="{}",
        headers={"Content-Type": "text/plain"},
    )
    response = connection.getresponse()
    assert response.status == 415
    response.read()
    connection.close()


def test_create_flagship_job_and_download_price_list(server):
    url = base_url(server)
    status, body, _headers = request(
        url + "/api/jobs",
        method="POST",
        body={
            "mode": "any_flagship",
            "source": {"type": "text", "text": "iPhone 16 128GB\niPhone 16 128GB"},
            "options": {"top_n": 10, "max_pages": 1},
        },
    )
    assert status == 202
    created = json.loads(body)
    assert created["total"] == 1
    assert created["input"]["duplicate_count"] == 1

    snapshot = wait_finished(server, created["job_id"])
    assert snapshot["status"] == "done"
    assert snapshot["processed"] == 1

    status, body, _headers = request(
        url + f"/api/jobs/{created['job_id']}/results?after=0&limit=200"
    )
    results = json.loads(body)
    assert status == 200
    assert len(results["items"]) == 1
    assert results["items"][0]["result"]["结果类型"] == "同规格"
    assert results["next_after"] == 1

    status, body, _headers = request(
        url + f"/api/jobs/{created['job_id']}/results?after=1&limit=200"
    )
    assert json.loads(body)["items"] == []

    status, data, _headers = request(url + f"/api/jobs/{created['job_id']}/export")
    assert status == 200
    workbook = load_workbook(BytesIO(data))
    assert "结果" in workbook.sheetnames
    assert all("商品清单" not in name for name in workbook.sheetnames)


def test_create_all_shops_job_and_export(server):
    url = base_url(server)
    status, body, _headers = request(
        url + "/api/jobs",
        method="POST",
        body={
            "mode": "all_shops",
            "source": {"type": "text", "text": "iPhone 16 128GB"},
            "options": {"top_n": 3, "max_pages": 1},
        },
    )
    assert status == 202
    job_id = json.loads(body)["job_id"]
    wait_finished(server, job_id)

    status, body, _headers = request(url + f"/api/jobs/{job_id}/results?after=0")
    item = json.loads(body)["items"][0]
    assert item["kind"] == "all_shops"
    assert item["detail"]
    assert item["summary"]["最低原价"] is not None

    status, data, _headers = request(url + f"/api/jobs/{job_id}/export")
    workbook = load_workbook(BytesIO(data))
    assert "明细" in workbook.sheetnames
    assert "汇总" in workbook.sheetnames
    assert "商品清单" not in workbook.sheetnames


def test_create_secondary_job_and_export(server):
    url = base_url(server)
    secondary = create_server(
        AppConfig(
            app_key="test-key",
            app_secret="test-secret",
            adzone_id="test-zone",
            qps_delay=0,
            max_pages=1,
        ),
        host="127.0.0.1",
        port=0,
        client_factory=lambda _config: MockClient(SECONDARY_FIXTURE),
        mock=True,
    )
    thread = threading.Thread(target=secondary.serve_forever, daemon=True)
    thread.start()
    try:
        base = base_url(secondary)
        status, body, _headers = request(
            base + "/api/jobs",
            method="POST",
            body={
                "mode": "secondary",
                "source": {"type": "text", "text": "修丽可 色修精华 30ml"},
                "options": {"max_pages": 1},
            },
        )
        assert status == 202
        job_id = json.loads(body)["job_id"]
        snapshot = wait_finished(secondary, job_id)
        assert snapshot["status"] == "done"

        status, body, _headers = request(
            base + f"/api/jobs/{job_id}/results?after=0"
        )
        item = json.loads(body)["items"][0]
        assert item["kind"] == "secondary"
        assert item["result"]["样本状态"] == "已出带"
        assert item["result"]["合格listing数"] == 8
        assert item["summary"]["店铺类型"] == {"二级市场": 14, "排除": 4}

        status, data, _headers = request(base + f"/api/jobs/{job_id}/export")
        assert status == 200
        workbook = load_workbook(BytesIO(data))
        assert "价格带" in workbook.sheetnames
        assert "入池明细" in workbook.sheetnames
        assert "未确认池" in workbook.sheetnames
    finally:
        secondary.shutdown()
        secondary.server_close()
        secondary.store.close()


def test_invalid_input_and_unknown_job(server):
    url = base_url(server)
    status, body, _headers = request(
        url + "/api/jobs",
        method="POST",
        body={"mode": "any_flagship", "source": {"type": "text", "text": "   "}},
    )
    assert status == 400
    assert "error" in json.loads(body)

    status, _body, _headers = request(url + "/api/jobs/notfound")
    assert status == 404

    status, _body, _headers = request(
        url + "/api/jobs",
        method="POST",
        body={"mode": "bad", "source": {"type": "text", "text": "iPhone"}},
    )
    assert status == 400


def test_custom_api_credentials_used_only_for_that_job():
    seen = {}

    def factory(cfg):
        seen.update(
            app_key=cfg.app_key,
            app_secret=cfg.app_secret,
            adzone_id=cfg.adzone_id,
        )
        return MockClient(FIXTURE)

    config = AppConfig(
        app_key="default-key", app_secret="default-secret", adzone_id="default-zone"
    )
    instance = create_server(
        config, host="127.0.0.1", port=0, client_factory=factory, mock=True
    )
    thread = threading.Thread(target=instance.serve_forever, daemon=True)
    thread.start()
    try:
        url = base_url(instance)
        status, body, _headers = request(
            url + "/api/jobs",
            method="POST",
            body={
                "mode": "any_flagship",
                "source": {"type": "text", "text": "iPhone 16 128GB"},
                "options": {"max_pages": 1},
                "credentials": {
                    "app_key": "my-key",
                    "app_secret": "my-secret-xyz",
                    "adzone_id": "my-zone",
                },
            },
        )
        assert status == 202
        created = json.loads(body)
        assert created["api_source"] == "custom"
        assert b"my-secret-xyz" not in body
        snapshot = wait_finished(instance, created["job_id"])
        assert snapshot["status"] == "done"
        assert snapshot["api_source"] == "custom"
        assert seen == {
            "app_key": "my-key",
            "app_secret": "my-secret-xyz",
            "adzone_id": "my-zone",
        }

        status, body, _headers = request(url + f"/api/jobs/{created['job_id']}/results")
        assert b"my-secret-xyz" not in body
        assert b"my-key" not in body

        # 不填写凭据（或 adzone_id 留空）时回退默认配置；自定义 adzone 留空沿用默认。
        seen.clear()
        status, body, _headers = request(
            url + "/api/jobs",
            method="POST",
            body={
                "mode": "any_flagship",
                "source": {"type": "text", "text": "iPhone 16 128GB"},
                "options": {"max_pages": 1},
                "credentials": {"app_key": "my-key-2", "app_secret": "my-secret-2"},
            },
        )
        assert status == 202
        job_id = json.loads(body)["job_id"]
        wait_finished(instance, job_id)
        assert seen == {
            "app_key": "my-key-2",
            "app_secret": "my-secret-2",
            "adzone_id": "default-zone",
        }

        seen.clear()
        status, body, _headers = request(
            url + "/api/jobs",
            method="POST",
            body={
                "mode": "any_flagship",
                "source": {"type": "text", "text": "iPhone 16 128GB"},
                "options": {"max_pages": 1},
            },
        )
        assert status == 202
        payload = json.loads(body)
        assert payload["api_source"] == "default"
        wait_finished(instance, payload["job_id"])
        assert seen == {
            "app_key": "default-key",
            "app_secret": "default-secret",
            "adzone_id": "default-zone",
        }

        # 只填一半或格式不对时拒绝，不创建任务。
        for bad in (
            {"app_key": "only-key"},
            {"app_secret": "only-secret"},
            {"app_key": "key with space", "app_secret": "secret"},
            "oops",
        ):
            status, body, _headers = request(
                url + "/api/jobs",
                method="POST",
                body={
                    "mode": "any_flagship",
                    "source": {"type": "text", "text": "iPhone 16 128GB"},
                    "credentials": bad,
                },
            )
            assert status == 400
            assert "error" in json.loads(body)
    finally:
        instance.shutdown()
        instance.server_close()
        instance.store.close()


def test_cancel_finished_job_is_idempotent(server):
    url = base_url(server)
    status, body, _headers = request(
        url + "/api/jobs",
        method="POST",
        body={"mode": "any_flagship", "source": {"type": "text", "text": "iPhone 16 128GB"}},
    )
    job_id = json.loads(body)["job_id"]
    wait_finished(server, job_id)

    status, body, _headers = request(url + f"/api/jobs/{job_id}/cancel", method="POST", body={})
    assert status == 200
    assert json.loads(body)["status"] == "done"