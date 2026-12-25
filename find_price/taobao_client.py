"""淘宝开放平台 TOP 网关客户端：签名、调用、重试、错误提示。"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

import requests

RETRYABLE_CODES = {"7", "15", "22", "26"}

ERROR_HINTS = {
    "isv.invalid-signature": "签名错误，请检查 app_secret 是否正确",
    "isv.permission-api-package": "应用未获得该接口权限，请到开放平台申请 taobao.tbk.dg.material.optional",
    "isv.missing-parameter": "缺少接口必要参数，请检查 adzone_id 等配置",
    "isv.invalid-timestamp": "时间戳无效，请检查本机时间是否准确",
    "isv.business-limit": "调用超过限流配额，请稍后重试或增大 qps_delay",
    "isv.user-not-exist": "推广位或用户不存在，请检查 adzone_id",
    "isp.service-unavailable": "淘宝服务暂不可用，请稍后重试",
}


class TaobaoError(Exception):
    """淘宝接口返回错误或网络失败。"""

    def __init__(self, code: Any, msg: str = "", sub_code: str = "", sub_msg: str = ""):
        self.code = code
        self.msg = msg
        self.sub_code = sub_code
        self.sub_msg = sub_msg
        hint = ERROR_HINTS.get(sub_code, "")
        parts = [f"code={code}"]
        if sub_code:
            parts.append(f"{sub_code}: {sub_msg or msg}")
        elif msg:
            parts.append(msg)
        if hint:
            parts.append(f"提示：{hint}")
        super().__init__(" | ".join(parts))


def _retryable(code: Any, sub_code: str) -> bool:
    if str(code) in RETRYABLE_CODES:
        return True
    sc = sub_code or ""
    return sc.startswith("isv.business-limit") or "too-many-request" in sc or sc.startswith("isv.rate")


class TaobaoClient:
    """应用级鉴权的淘宝开放平台调用客户端（淘宝客接口无需 session）。"""

    def __init__(
        self,
        app_key: str,
        app_secret: str,
        gateway: str = "https://eco.taobao.com/router/rest",
        timeout: int = 15,
        max_retries: int = 3,
        retry_backoff: float = 1.0,
    ):
        self.app_key = app_key
        self.app_secret = app_secret
        self.gateway = gateway
        self.timeout = timeout
        self.max_retries = max_retries
        self.retry_backoff = retry_backoff
        self._session = requests.Session()

    def sign(self, params: dict[str, Any]) -> str:
        """TOP MD5 签名：secret + 排序后的 k+v 串 + secret，再取大写 MD5。"""
        filtered = {
            k: v for k, v in params.items() if k != "sign" and v is not None and v != ""
        }
        raw = self.app_secret + "".join(
            f"{k}{filtered[k]}" for k in sorted(filtered)
        ) + self.app_secret
        return hashlib.md5(raw.encode("utf-8")).hexdigest().upper()

    def _common_params(self, method: str) -> dict[str, str]:
        return {
            "method": method,
            "app_key": self.app_key,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "format": "json",
            "v": "2.0",
            "sign_method": "md5",
        }

    def call(self, method: str, **biz_params: Any) -> dict:
        params = self._common_params(method)
        for key, value in biz_params.items():
            if value is None:
                continue
            if isinstance(value, bool):
                params[key] = "true" if value else "false"
            else:
                params[key] = str(value)
        params["sign"] = self.sign(params)

        last_error: TaobaoError | None = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = self._session.get(self.gateway, params=params, timeout=self.timeout)
                resp.raise_for_status()
                data = resp.json()
            except (requests.RequestException, ValueError) as exc:
                last_error = TaobaoError("network", str(exc))
                if attempt < self.max_retries:
                    time.sleep(self.retry_backoff * (2**attempt))
                    continue
                raise last_error from exc

            if isinstance(data, dict) and "error_response" in data:
                err = data["error_response"] or {}
                code = err.get("code")
                sub_code = str(err.get("sub_code") or "")
                error = TaobaoError(code, str(err.get("msg") or ""), sub_code, str(err.get("sub_msg") or ""))
                if _retryable(code, sub_code) and attempt < self.max_retries:
                    last_error = error
                    time.sleep(self.retry_backoff * (2**attempt))
                    continue
                raise error
            return data

        raise last_error or TaobaoError("unknown", "请求失败")


class MockClient:
    """离线模式：返回本地样例响应，便于无凭据时跑通全流程与测试。"""

    def __init__(self, fixture_path: str | Path = "tests/fixtures/material_optional.json"):
        self.fixture_path = Path(fixture_path)
        if not self.fixture_path.exists():
            raise FileNotFoundError(f"Mock 样例文件不存在: {self.fixture_path}")
        with self.fixture_path.open("r", encoding="utf-8") as f:
            self._fixture = json.load(f)

    def call(self, method: str, **biz_params: Any) -> dict:  # noqa: ARG002
        return self._fixture