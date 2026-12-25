"""本地 HTTP 服务：标准库实现，只绑定 127.0.0.1。

默认使用 config.yaml 中的淘宝凭据；也支持用户在页面填写自己的 App Key / App Secret，
凭据只随任务保存在内存中，不写入配置文件，也不会出现在任何响应里。
"""

from __future__ import annotations

import base64
import json
import re
import sys
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlsplit

from .config import AppConfig
from .inputs import (
    MAX_QUERY_CHARS,
    MAX_QUERIES,
    MAX_UPLOAD_BYTES,
    InputError,
    parse_pasted_text,
    parse_uploaded_file,
)
from .jobs import JobError, JobNotFound, JobStore
from .secondary.inputs import parse_secondary_text, parse_secondary_uploaded_file
from .service import BatchOptions, MODE_LABELS

MAX_BODY_BYTES = 8 * 1024 * 1024
MAX_TEXT_BYTES = 1 * 1024 * 1024
SECONDARY_MODES = {"secondary", "secondary_sample"}
STATIC_DIR = Path(__file__).resolve().parent / "web" / "static"
STATIC_FILES = {
    "app.js": ("application/javascript; charset=utf-8", "app.js"),
    "style.css": ("text/css; charset=utf-8", "style.css"),
}
SAFE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; style-src 'self'; "
        "script-src 'self'; connect-src 'self'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'"
    ),
}


class WebError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def _int_option(value, name: str, minimum: int, maximum: int) -> int | None:
    if value in (None, ""):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise WebError(400, f"{name} 必须是整数") from exc
    if not minimum <= number <= maximum:
        raise WebError(400, f"{name} 需在 {minimum}-{maximum} 之间")
    return number


def _float_option(value, name: str, minimum: float, maximum: float) -> float | None:
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise WebError(400, f"{name} 必须是数字") from exc
    if not minimum <= number <= maximum:
        raise WebError(400, f"{name} 需在 {minimum}-{maximum} 之间")
    return number


_BRAND_SPLIT = re.compile(r"[,，;；\s]+")


def _brand_keywords(value) -> list[str] | None:
    if value in (None, ""):
        return None
    if isinstance(value, str):
        items = _BRAND_SPLIT.split(value)
    elif isinstance(value, list):
        items = [str(item) for item in value]
    else:
        raise WebError(400, "品牌词格式不正确")
    cleaned: list[str] = []
    for item in items:
        word = item.strip()
        if not word:
            continue
        if len(word) > 30:
            raise WebError(400, "单个品牌词不能超过 30 个字符")
        if word.lower() not in {existing.lower() for existing in cleaned}:
            cleaned.append(word)
    if len(cleaned) > 20:
        raise WebError(400, "品牌词最多 20 个")
    return cleaned or None


def _custom_api_config(config: AppConfig, credentials) -> AppConfig | None:
    """校验页面提交的自定义淘宝客凭据，返回覆盖后的配置；未填写返回 None。"""
    if credentials in (None, "", {}):
        return None
    if not isinstance(credentials, dict):
        raise WebError(400, "API 凭据格式不正确")
    values: dict[str, str] = {}
    for field, label, limit in (
        ("app_key", "App Key", 100),
        ("app_secret", "App Secret", 200),
        ("adzone_id", "推广位 ID", 64),
    ):
        raw = credentials.get(field)
        if raw in (None, ""):
            values[field] = ""
            continue
        if not isinstance(raw, str):
            raise WebError(400, f"{label} 格式不正确")
        cleaned = raw.strip()
        if len(cleaned) > limit:
            raise WebError(400, f"{label} 过长")
        if any(ch.isspace() for ch in cleaned):
            raise WebError(400, f"{label} 不能包含空白字符")
        values[field] = cleaned
    app_key = values["app_key"]
    app_secret = values["app_secret"]
    if not app_key and not app_secret and not values["adzone_id"]:
        return None
    if not app_key or not app_secret:
        raise WebError(400, "使用自定义 API 时需同时填写 App Key 和 App Secret")
    adzone_id = values["adzone_id"] or config.adzone_id
    return replace(
        config,
        app_key=app_key,
        app_secret=app_secret,
        adzone_id=adzone_id,
    )


def _decode_source(source, mode: str | None = None, brand_hints=None) -> tuple:
    if not isinstance(source, dict):
        raise WebError(400, "缺少输入内容")
    kind = source.get("type")
    if kind == "text":
        text = source.get("text")
        if not isinstance(text, str) or not text.strip():
            raise WebError(400, "粘贴内容为空")
        if len(text.encode("utf-8")) > MAX_TEXT_BYTES:
            raise WebError(400, "粘贴内容超过 1 MiB，请改用文件上传")
        try:
            if mode in SECONDARY_MODES:
                return parse_secondary_text(text, brand_hints), "粘贴文本"
            return parse_pasted_text(text), "粘贴文本"
        except InputError as exc:
            raise WebError(400, str(exc)) from exc
    if kind == "file":
        filename = source.get("filename") or ""
        data = source.get("data")
        if not isinstance(data, str) or not data:
            raise WebError(400, "上传文件内容为空")
        if "," in data and data.startswith("data:"):
            data = data.split(",", 1)[1]
        try:
            raw = base64.b64decode(data, validate=True)
        except (ValueError, TypeError) as exc:
            raise WebError(400, "上传文件编码无效") from exc
        if len(raw) > MAX_UPLOAD_BYTES:
            raise WebError(400, "文件超过 5 MiB，请分批上传")
        sheet = source.get("sheet") or None
        column = source.get("column") or None
        if sheet is not None and not isinstance(sheet, (str, int)):
            raise WebError(400, "工作表参数不正确")
        if column is not None and not isinstance(column, str):
            raise WebError(400, "列名参数不正确")
        try:
            if mode in SECONDARY_MODES:
                return (
                    parse_secondary_uploaded_file(
                        raw, str(filename), sheet, column, brand_hints
                    ),
                    str(filename) or "上传文件",
                )
            return (
                parse_uploaded_file(raw, str(filename), sheet, column),
                str(filename) or "上传文件",
            )
        except InputError as exc:
            raise WebError(400, str(exc)) from exc
    raise WebError(400, "输入类型必须是 text 或 file")


class PriceRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "PriceFinder/1.0"

    @property
    def store(self) -> JobStore:
        return self.server.store  # type: ignore[attr-defined]

    @property
    def config_payload(self) -> dict:
        return self.server.config_payload  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args) -> None:
        # 默认日志可能带查询串；只记录方法/路径，不记录请求体或凭据。
        print(f"[web] {self.command} {self.path.split('?', 1)[0]}", file=sys.stderr)

    # ---------- 响应 ----------

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        *,
        filename: str | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if self.close_connection:
            self.send_header("Connection", "close")
        for key, value in SAFE_HEADERS.items():
            self.send_header(key, value)
        if filename:
            encoded = quote(filename)
            self.send_header(
                "Content-Disposition",
                f"attachment; filename=\"price-list.xlsx\"; filename*=UTF-8''{encoded}",
            )
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: Any) -> None:
        self._send_bytes(
            status, _json_bytes(payload), "application/json; charset=utf-8"
        )

    def _send_error(self, status: int, message: str) -> None:
        self._send_json(status, {"error": message})

    # ---------- 校验 ----------

    def _check_host(self) -> None:
        host = (self.headers.get("Host") or "").strip().lower()
        allowed = self.server.allowed_hosts  # type: ignore[attr-defined]
        if not host or host not in allowed:
            raise WebError(403, "非法 Host")

    def _check_origin(self) -> None:
        origin = (self.headers.get("Origin") or "").strip()
        fetch_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if fetch_site and fetch_site not in ("same-origin", "none"):
            raise WebError(403, "跨站请求被拒绝")
        if origin:
            allowed = self.server.allowed_origins  # type: ignore[attr-defined]
            if origin.lower() not in allowed:
                raise WebError(403, "跨站请求被拒绝")

    def _read_json(self) -> dict:
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            raise WebError(415, "请求必须是 application/json")
        if self.headers.get("Transfer-Encoding"):
            raise WebError(400, "不支持分块请求")
        length_header = self.headers.get("Content-Length")
        if length_header is None:
            raise WebError(411, "缺少 Content-Length")
        try:
            length = int(length_header)
        except ValueError as exc:
            raise WebError(400, "Content-Length 无效") from exc
        if length <= 0:
            raise WebError(400, "请求体为空")
        if length > MAX_BODY_BYTES:
            raise WebError(413, "请求体过大")
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise WebError(400, "请求 JSON 格式错误") from exc
        if not isinstance(payload, dict):
            raise WebError(400, "请求 JSON 必须是对象")
        return payload

    def _discard_body(self) -> None:
        """取消等无需请求体的接口也要读完，避免污染 keep-alive 连接。"""
        length_header = self.headers.get("Content-Length")
        if not length_header:
            return
        try:
            length = int(length_header)
        except ValueError as exc:
            raise WebError(400, "Content-Length 无效") from exc
        if length > MAX_BODY_BYTES:
            raise WebError(413, "请求体过大")
        if length > 0:
            self.rfile.read(length)

    # ---------- 路由 ----------

    def do_GET(self) -> None:
        try:
            self._check_host()
            parsed = urlsplit(self.path)
            path = unquote(parsed.path)
            if path in ("/", "/index.html"):
                self._serve_index()
            elif path.startswith("/static/"):
                self._serve_static(path[len("/static/") :])
            elif path == "/api/health":
                self._send_json(200, {"ok": True})
            elif path == "/api/config":
                self._send_json(200, self.config_payload)
            elif path.startswith("/api/jobs/"):
                self._handle_job_get(path, parse_qs(parsed.query))
            elif path == "/favicon.ico":
                self._send_bytes(204, b"", "image/x-icon")
            else:
                self._send_error(404, "页面不存在")
        except WebError as exc:
            self._send_error(exc.status, exc.message)
        except JobNotFound as exc:
            self._send_error(404, str(exc))
        except JobError as exc:
            self._send_error(409, str(exc))
        except BrokenPipeError:
            pass
        except Exception as exc:  # 不把堆栈细节返回给页面
            self._send_error(500, f"服务内部错误: {type(exc).__name__}")

    def do_POST(self) -> None:
        try:
            self._check_host()
            self._check_origin()
            path = unquote(urlsplit(self.path).path)
            if path == "/api/jobs":
                self._handle_create()
                return
            if path.startswith("/api/jobs/") and path.endswith("/cancel"):
                job_id = path[len("/api/jobs/") : -len("/cancel")].strip("/")
                self._discard_body()
                result = self.store.cancel(job_id)
                self._send_json(200, result)
                return
            raise WebError(404, "接口不存在")
        except WebError as exc:
            self.close_connection = True
            self._send_error(exc.status, exc.message)
        except JobNotFound as exc:
            self.close_connection = True
            self._send_error(404, str(exc))
        except JobError as exc:
            self.close_connection = True
            self._send_error(409, str(exc))
        except BrokenPipeError:
            pass
        except Exception as exc:
            self.close_connection = True
            self._send_error(500, f"服务内部错误: {type(exc).__name__}")

    def _serve_index(self) -> None:
        html = STATIC_DIR / "index.html"
        if not html.exists():
            self._send_error(500, "前端文件缺失")
            return
        self._send_bytes(200, html.read_bytes(), "text/html; charset=utf-8")

    def _serve_static(self, name: str) -> None:
        if name not in STATIC_FILES:
            self._send_error(404, "资源不存在")
            return
        content_type, real_name = STATIC_FILES[name]
        target = STATIC_DIR / real_name
        if not target.exists():
            self._send_error(404, "资源不存在")
            return
        self._send_bytes(200, target.read_bytes(), content_type)

    def _handle_job_get(self, path: str, query: dict) -> None:
        parts = [part for part in path.split("/") if part]
        if len(parts) < 3 or parts[0] != "api" or parts[1] != "jobs":
            raise WebError(404, "接口不存在")
        job_id = parts[2]
        if len(parts) == 3:
            self._send_json(200, self.store.snapshot(job_id))
            return
        if len(parts) == 4 and parts[3] == "results":
            after = _int_option((query.get("after") or ["0"])[0], "after", 0, 100000) or 0
            limit = _int_option((query.get("limit") or ["200"])[0], "limit", 1, 500) or 200
            self._send_json(200, self.store.results(job_id, after, limit))
            return
        if len(parts) == 4 and parts[3] == "export":
            filename, data = self.store.export(job_id)
            self._send_bytes(
                200,
                data,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                filename=filename,
            )
            return
        raise WebError(404, "接口不存在")

    def _handle_create(self) -> None:
        payload = self._read_json()
        mode = payload.get("mode") or "brand_official"
        if mode not in MODE_LABELS:
            raise WebError(400, "未知的查询口径")

        parsed, source_name = _decode_source(
            payload.get("source"), mode, self.store.config.brand_keywords
        )
        if source_name and not parsed.source_name:
            parsed.source_name = source_name

        advanced = payload.get("options") or {}
        if not isinstance(advanced, dict):
            raise WebError(400, "options 必须是对象")
        max_pages = _int_option(advanced.get("max_pages"), "翻页数", 1, 5)
        config = getattr(self.store, "config", None)
        if (
            mode in SECONDARY_MODES
            and config is not None
            and max_pages
            == int((config.secondary or {}).get("max_pages", 3))
        ):
            # 网页默认值与旧模式共用；二级市场未改参数时使用自己的默认翻页数。
            max_pages = None
        options = BatchOptions(
            mode=mode,
            top_n=_int_option(advanced.get("top_n"), "保留条数", 1, 50),
            max_pages=max_pages,
            qps_delay=_float_option(advanced.get("qps_delay"), "请求间隔", 0, 5),
            workers=_int_option(advanced.get("workers"), "并发数", 1, 8),
            max_variants=_int_option(
                advanced.get("max_variants"), "检索档数", 1, 6
            ),
            allow_sample=bool(advanced.get("allow_sample")),
            relevance_threshold=_float_option(
                advanced.get("relevance_threshold"), "匹配阈值", 0, 100
            ),
            brand_keywords=_brand_keywords(advanced.get("brand_keywords")),
        )
        config_override = _custom_api_config(self.store.config, payload.get("credentials"))
        job = self.store.create_job(parsed, options, config_override=config_override)
        self._send_json(202, job.status_payload())


class PriceHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    # 允许快速重启（避免 TIME_WAIT 占用）；重复启动由 web_main 的端口预检查拦截。
    allow_reuse_address = True

    def __init__(self, address, store: JobStore, config_payload: dict) -> None:
        super().__init__(address, PriceRequestHandler)
        self.store = store
        self.config_payload = config_payload
        port = self.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
        if port == 80:
            hosts |= {"127.0.0.1", "localhost", "[::1]"}
        self.allowed_hosts = hosts
        self.allowed_origins = {
            f"http://127.0.0.1:{port}",
            f"http://localhost:{port}",
            f"http://[::1]:{port}",
        }


def build_config_payload(config: AppConfig, mock: bool) -> dict:
    return {
        "modes": [
            {"id": mode, "label": label} for mode, label in MODE_LABELS.items()
        ],
        "default_mode": "brand_official",
        "defaults": {
            "top_n": config.top_n,
            "max_pages": config.max_pages,
            "qps_delay": config.qps_delay,
            "relevance_threshold": config.relevance_threshold,
            "brand_keywords": list(config.brand_keywords),
        },
        "secondary_defaults": {
            "max_pages": int((config.secondary or {}).get("max_pages", 3)),
            "max_variants": int((config.secondary or {}).get("max_variants", 4)),
            "workers": int((config.secondary or {}).get("workers", 4)),
            "min_listings": int((config.secondary or {}).get("min_listings", 5)),
            "min_shops": int((config.secondary or {}).get("min_shops", 4)),
            "allow_sample": bool(
                (config.secondary or {}).get("allow_sample", False)
            ),
        },
        "limits": {
            "max_queries": MAX_QUERIES,
            "max_upload_bytes": MAX_UPLOAD_BYTES,
            "max_query_chars": MAX_QUERY_CHARS,
        },
        "mock": mock,
    }


def create_server(
    config: AppConfig,
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    client_factory=None,
    mock: bool = False,
) -> PriceHTTPServer:
    store = JobStore(config, client_factory)
    payload = build_config_payload(config, mock)
    server = PriceHTTPServer((host, port), store, payload)
    return server