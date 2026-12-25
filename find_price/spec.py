"""规格解析：从商品名/标题中提取容量、数量，并判断同规格与大规格。"""

from __future__ import annotations

import re
from dataclasses import dataclass

_SIZE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(ml|毫升|g|克)\s*(?:[*×xX]\s*(\d+)|(\d+)\s*(?:支|瓶|盒|个|件))?",
    re.IGNORECASE,
)

SAMPLE_WORDS = (
    "小样",
    "试用",
    "中样",
    "赠品",
    "旅行装",
    "体验装",
    "派样",
    "便携装",
    "尝鲜盒",
)


@dataclass(frozen=True)
class Spec:
    size: float
    unit: str
    count: int = 1

    @property
    def total(self) -> float:
        return self.size * self.count

    def label(self) -> str:
        base = f"{self.size:g}{self.unit}"
        return f"{base}×{self.count}" if self.count > 1 else base


def _normalize_unit(unit: str) -> str:
    return "ml" if unit.lower() in ("ml", "毫升") else "g"


def parse_specs(text: str) -> list[Spec]:
    specs: list[Spec] = []
    for match in _SIZE_RE.finditer(text or ""):
        size = float(match.group(1))
        if size <= 0:
            continue
        count = int(match.group(3) or match.group(4) or 1)
        specs.append(Spec(size, _normalize_unit(match.group(2)), count))
    return specs


def parse_query_spec(text: str) -> Spec | None:
    specs = parse_specs(text)
    return specs[0] if specs else None


def find_same_spec(title_specs: list[Spec], query: Spec) -> Spec | None:
    for spec in title_specs:
        if spec.unit != query.unit:
            continue
        if abs(spec.total - query.total) < 1e-6:
            return spec
    return None


def is_sample_title(title: str) -> bool:
    return any(word in title for word in SAMPLE_WORDS)


def pick_same_spec(items: list[dict], query: Spec) -> tuple[dict, Spec] | None:
    candidates: list[tuple[dict, Spec]] = []
    for item in items:
        spec = find_same_spec(parse_specs(item["title"]), query)
        if spec:
            candidates.append((item, spec))
    if not candidates:
        return None
    return min(candidates, key=lambda pair: pair[0]["price"])


def pick_full_size(items: list[dict], query: Spec) -> tuple[dict, Spec] | None:
    """选择同单位下最大的单件规格，优先非小样、含“正装”、单一规格标题。"""
    candidates: list[tuple[dict, Spec, bool, int, bool]] = []
    for item in items:
        title = item["title"]
        specs = [spec for spec in parse_specs(title) if spec.unit == query.unit]
        if not specs:
            continue
        for spec in specs:
            candidates.append(
                (
                    item,
                    spec,
                    is_sample_title(title),
                    len(specs),
                    "正装" in title,
                )
            )
    if not candidates:
        return None

    single_spec = [candidate for candidate in candidates if candidate[3] == 1]
    if single_spec:
        item, spec, _, _, _ = min(
            single_spec,
            key=lambda pair: (
                pair[2],  # 非小样优先
                -pair[1].size,  # 单规格标题里取最大规格
                not pair[4],  # 含“正装”优先
                pair[0]["price"],
            ),
        )
    else:
        # 标题同时列了多个规格时，页面价格通常对应最小规格
        item, spec, _, _, _ = min(
            candidates,
            key=lambda pair: (
                pair[2],  # 非小样优先
                pair[1].size,  # 多规格标题取最小规格
                not pair[4],
                pair[0]["price"],
            ),
        )
    return item, spec