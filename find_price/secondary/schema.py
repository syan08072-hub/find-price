"""二级市场链路的内部数据结构。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class SizeSpec:
    """一个可比较的规格。

    value/unit 表示主规格（如 30ml、50g、70片）；
    piece_count 表示内件数（如 7ml*5片 的 5）；
    pack_count/pack_unit 表示外层包装（如 2罐、3盒）。
    """

    value: float
    unit: str
    piece_count: int = 1
    pack_count: int = 1
    pack_unit: str = ""
    is_piece_channel: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class SkuSpec:
    row_index: int
    brand: str
    product: str
    brand_aliases: tuple[str, ...] = ()
    sizes: tuple[SizeSpec, ...] = ()
    form: str = ""
    generation: str = ""
    version: str = ""
    color_scent: tuple[str, ...] = ()
    raw_query: str = ""
    search_query: str = ""
    status: str = "OK"
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["sizes"] = [size.to_dict() for size in self.sizes]
        return payload


@dataclass
class PriceQuote:
    price: float | None
    source: str
    reserve_price: float | None = None
    zk_final_price: float | None = None
    final_promotion_price: float | None = None
    coupon_amount: float | None = None
    coupon_threshold: float | None = None
    coupon_present: bool = False


@dataclass
class DimensionVerdict:
    name: str
    status: str  # PASS / FAIL / UNCONFIRMED / NOT_APPLICABLE
    expected: str = ""
    observed: str = ""
    reason: str = ""


@dataclass
class GateResult:
    verdict: str  # PASS / UNCONFIRMED / REJECT
    dimensions: list[DimensionVerdict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def dimension_text(self) -> str:
        parts: list[str] = []
        labels = {
            "品牌": "brand",
            "型号/产品": "model",
            "净含量": "size",
            "件数": "piece",
            "包装数": "pack",
            "形态": "form",
            "代数": "generation",
            "版本": "version",
            "颜色/香型": "color",
            "色号": "shade",
        }
        for item in self.dimensions:
            label = labels.get(item.name, item.name)
            parts.append(f"{label}:{item.status}")
        return " ".join(parts)

    def failed_dimensions(self) -> list[str]:
        return [item.name for item in self.dimensions if item.status == "FAIL"]

    def unknown_dimensions(self) -> list[str]:
        return [item.name for item in self.dimensions if item.status == "UNCONFIRMED"]


DEFAULT_SECONDARY_SETTINGS: dict = {
    "min_listings": 5,
    "min_shops": 4,
    "high_confidence_listings": 8,
    "high_confidence_shops": 8,
    "max_band_ratio": 1.35,
    "warn_band_ratio": 1.5,
    "max_shop_share": 0.6,
    "loose_price_tolerance": 0.1,
    "iqr_k": 1.5,
    # 低价带：下限=店铺代表价 P10；上限=clamp(P10×1.2, P25, P50)
    "low_band_enabled": True,
    "low_band_lower_percentile": 10.0,
    "low_band_upper_ratio": 1.2,
    "low_band_cap_percentile": 50.0,
    "low_band_require_brand": True,
    "low_band_exclude_reserve": True,
    "low_band_title_reject": [
        "适用于", "适配", "配件", "肩带", "包带", "表带",
        "替换头", "空盒", "包装盒",
    ],
    "low_band_sample_words": [
        "小样", "中样", "试用", "体验装", "旅行装", "分装",
    ],
    # 主流价：店铺代表价 ±5% 滑动窗口众数；样本不足回退店铺代表价 P50
    "mainstream_method": "window_mode",
    "mainstream_window_ratio": 0.05,
    "mainstream_min_cluster_shops": 2,
    "mainstream_min_coverage": 0.15,
    "mainstream_second_peak_ratio": 0.70,
    "mainstream_nice_sig_digits": 2,
    "mainstream_nice_max_error": 0.05,
    "mainstream_tiebreak_listing_cap": 3,
    # 规格倒挂：大规格主流价低于小规格超过该比例时，标记数据异常并隐藏价格带
    "size_price_tolerance": 0.05,
    "max_variants": 4,
    "max_pages": 3,
    "workers": 4,
    # 普通二级市场是否临时允许小样/试用装标题（会与正装混合）
    "allow_sample": False,
    "price_floor": 1.0,
    "price_ceiling": 100000.0,
    "shop_exclude_platform": [
        "旗舰", "官方", "自营", "天猫", "猫超", "京东", "苏宁", "唯品",
        "山姆", "沃尔玛", "考拉", "得物", "闲鱼", "转转", "拍拍", "爱回收",
        "中免",
    ],
    "shop_exclude_auth": ["专营", "专卖", "授权", "经销", "品牌直营"],
    "shop_exclude_b2b": ["批发", "供应链", "工厂店", "经营部", "贸易公司", "进出口"],
    "title_reject": [
        "二手", "闲置", "翻新", "临期", "过期", "空瓶", "空盒", "分装", "拆卖",
        "散装", "定金", "预售", "百亿补贴",
    ],
    "title_noise": [
        "包邮", "正品", "现货", "官方", "授权", "自播", "专享", "顺手买",
        "买赠", "有效期",
    ],
}
