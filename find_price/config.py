"""配置读取与校验。"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

DEFAULT_GATEWAY = "https://eco.taobao.com/router/rest"


@dataclass
class AppConfig:
    app_key: str
    app_secret: str
    adzone_id: str
    gateway: str = DEFAULT_GATEWAY
    method: str = "taobao.tbk.dg.material.optional.upgrade"
    page_size: int = 100
    max_pages: int = 2
    qps_delay: float = 0.6
    timeout: int = 15
    max_retries: int = 3
    relevance_threshold: float = 60.0
    top_n: int = 10
    remove_outliers: bool = True
    flagship_keywords: list[str] = field(default_factory=lambda: ["旗舰店"])
    brand_keywords: list[str] = field(
        default_factory=lambda: ["兰蔻", "lancome", "娇韵诗", "clarins"]
    )
    aliases: dict[str, str] = field(default_factory=dict)
    secondary: dict = field(default_factory=dict)


def load_config(path: str | Path = "config.yaml", require_credentials: bool = True) -> AppConfig:
    """读取 YAML 配置；环境变量优先级高于文件。"""
    config_path = Path(path)
    raw: dict = {}
    if config_path.exists():
        with config_path.open("r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    elif require_credentials:
        raise FileNotFoundError(
            f"未找到配置文件 {config_path}。请把 config.example.yaml 复制为 config.yaml 并填写凭据，"
            "或设置环境变量 TAOBAO_APP_KEY / TAOBAO_APP_SECRET / TAOBAO_ADZONE_ID。"
        )

    tb = raw.get("taobao") or {}
    sr = raw.get("search") or {}

    app_key = str(tb.get("app_key") or "")
    app_secret = str(tb.get("app_secret") or "")
    adzone_id = str(tb.get("adzone_id") or "")

    # 环境变量覆盖
    app_key = os.getenv("TAOBAO_APP_KEY", app_key).strip()
    app_secret = os.getenv("TAOBAO_APP_SECRET", app_secret).strip()
    adzone_id = os.getenv("TAOBAO_ADZONE_ID", adzone_id).strip()

    if require_credentials:
        missing = [
            name
            for name, value in (
                ("app_key", app_key),
                ("app_secret", app_secret),
                ("adzone_id", adzone_id),
            )
            if not value
        ]
        if missing:
            raise ValueError(
                "缺少配置项: " + ", ".join(missing) + "。请在 config.yaml 或环境变量中补全。"
            )

    return AppConfig(
        app_key=app_key,
        app_secret=app_secret,
        adzone_id=adzone_id,
        gateway=str(tb.get("gateway") or DEFAULT_GATEWAY),
        method=str(tb.get("method") or "taobao.tbk.dg.material.optional.upgrade"),
        page_size=int(tb.get("page_size", 100)),
        max_pages=int(tb.get("max_pages", 2)),
        qps_delay=float(tb.get("qps_delay", 0.6)),
        timeout=int(tb.get("timeout", 15)),
        max_retries=int(tb.get("max_retries", 3)),
        relevance_threshold=float(sr.get("relevance_threshold", 60)),
        top_n=int(sr.get("top_n", 10)),
        remove_outliers=bool(sr.get("remove_outliers", True)),
        flagship_keywords=[
            str(keyword) for keyword in (sr.get("flagship_keywords") or ["旗舰店"])
        ],
        brand_keywords=[
            str(keyword)
            for keyword in (
                sr.get("brand_keywords") or ["兰蔻", "lancome", "娇韵诗", "clarins"]
            )
        ],
        aliases={str(key): str(value) for key, value in (raw.get("aliases") or {}).items()},
        secondary=dict(raw.get("secondary") or {}),
    )