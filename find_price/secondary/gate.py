"""规格硬闸门：任一维 FAIL 即剔除；任一相关维 UNCONFIRMED 即不进价格带。"""

from __future__ import annotations

import re

from .schema import DimensionVerdict, GateResult, SkuSpec, SizeSpec
from .spec_extract import (
    CORE_SERIES,
    extract_shade,
    extract_shades,
    extract_sizes,
    has_lip_category,
    has_shade_category,
    normalize_text,
    parse_color_scent,
    parse_form,
    parse_generation,
    parse_pack_form,
    parse_version,
    product_tokens,
    shade_equal,
    strip_size_expression,
    token_hits,
)

_CATEGORY_WORDS = (
    "面霜", "洁面", "洗面奶", "眼霜", "精华", "爽肤水", "化妆水", "水乳",
    "乳液", "面膜", "防晒", "卸妆", "鼻贴", "棉片", "精油", "眼膜", "唇膏",
    "粉底", "气垫", "香水", "洗发水", "护发素", "沐浴露", "身体乳", "喷雾",
    "口红", "唇釉", "唇彩", "唇泥", "唇笔", "染唇液", "润唇膏", "唇蜜",
    "润唇霜", "护唇霜", "唇膜", "粉底液", "遮瑕", "隔离",
)
# 同义品类归并：避免“洗面奶”与“洁面膏”这类同物异名被误判为品类冲突。
_CATEGORY_GROUPS = {
    "洁面": ("洁面", "洗面奶", "洁面膏", "洁面乳", "洗颜"),
    "面霜": ("面霜", "乳霜"),
    "眼霜": ("眼霜",),
    "眼膜": ("眼膜",),
    "精华": ("精华", "精萃", "精华露", "精华液", "安瓶"),
    "水": ("爽肤水", "化妆水", "精华水", "柔肤水", "保湿水", "新肌水"),
    "乳液": ("乳液", "润肤乳"),
    "水乳": ("水乳",),
    "面膜": ("面膜", "睡眠面膜", "涂抹面膜"),
    "防晒": ("防晒", "防晒乳", "防晒霜", "防晒喷雾"),
    "卸妆": ("卸妆", "卸妆油", "卸妆水", "卸妆膏"),
    "唇部": (
        "唇膏", "口红", "唇釉", "唇彩", "唇泥", "唇笔", "染唇液", "润唇膏", "唇蜜",
        "润唇霜", "护唇霜", "唇膜",
    ),
    "粉底": ("粉底", "粉底液", "粉底霜", "粉膏"),
    "气垫": ("气垫",),
    "遮瑕": ("遮瑕",),
    "隔离": ("隔离", "妆前", "妆前乳", "妆前霜"),
    "香水": ("香水", "香氛"),
    "洗发": ("洗发水", "洗发露", "护发素", "发膜"),
    "沐浴": ("沐浴露", "身体乳", "身体霜"),
    "鼻贴": ("鼻贴",),
    "棉片": ("棉片", "棉柔巾"),
    "喷雾": ("喷雾",),
    "精油": ("精油",),
    "手部": ("护手霜", "手霜", "护手", "护手膜", "手膜"),
}
_CATEGORY_FAMILY_WORDS = sorted(
    ((word, family) for family, words in _CATEGORY_GROUPS.items() for word in words),
    key=lambda item: len(item[0]),
    reverse=True,
)
_RESIDUAL_RE = re.compile(
    r"(?<![a-z])(pro|max|plus|ultra)(?![a-z])|联名|限定|限量|浓度"
)
_PACK_FALLBACK_RE = re.compile(r"(\d+)\s*([" + "瓶罐盒袋包支" + r"])")
# 香水同香型的身体护理衍生品：不能当作香水本身。
_FRAGRANCE_DERIVED_WORDS = (
    "护手霜", "手霜", "护手膜", "身体乳", "身体霜", "润体乳",
    "沐浴露", "沐浴乳", "沐浴油", "洗发水", "洗发露", "护发素",
    "发膜", "香皂", "洗手液",
)


def _dim(name: str, status: str, expected: str = "", observed: str = "", reason: str = "") -> DimensionVerdict:
    return DimensionVerdict(
        name=name,
        status=status,
        expected=expected,
        observed=observed,
        reason=reason,
    )


def _categories(text: str) -> set[str]:
    value = normalize_text(text)
    hits: set[str] = set()
    for word, family in _CATEGORY_FAMILY_WORDS:
        pattern = r"(?<!洁)面霜" if word == "面霜" else re.escape(word)
        if re.search(pattern, value):
            hits.add(family)
    return hits


def _brand_verdict(spec: SkuSpec, title: str, known_brands: list[str]) -> DimensionVerdict:
    if not spec.brand:
        return _dim("品牌", "NOT_APPLICABLE")
    aliases = [normalize_text(spec.brand)]
    aliases.extend(normalize_text(alias) for alias in spec.brand_aliases)
    aliases = list(dict.fromkeys(alias for alias in aliases if alias))
    title_norm = normalize_text(title)

    if any(alias in title_norm for alias in aliases):
        return _dim("品牌", "PASS", spec.brand, spec.brand)

    for brand in known_brands:
        brand_norm = normalize_text(brand)
        if not brand_norm or brand_norm in aliases:
            continue
        if brand_norm in title_norm:
            return _dim(
                "品牌",
                "FAIL",
                spec.brand,
                brand,
                f"标题出现其他品牌：{brand}",
            )
    # 查询有品牌时，标题不写品牌不能算通过；交给低价锚点和宽松入池处理。
    return _dim(
        "品牌",
        "UNCONFIRMED",
        spec.brand,
        "",
        "标题未写查询品牌，不能确认品牌",
    )


def _fragrance_derived_verdict(query_text: str, title: str) -> DimensionVerdict | None:
    """香水/香氛查询不能匹配同香型的护手霜、身体乳、沐浴露等衍生品。"""
    if "香水" not in _categories(query_text):
        return None
    title_norm = normalize_text(title)
    derived = [word for word in _FRAGRANCE_DERIVED_WORDS if word in title_norm]
    if not derived:
        return None
    # 礼盒/套装/赠品里带衍生品是正常的，交给形态维判未确认。
    if parse_form(title) == "set" or any(
        word in title_norm for word in ("送", "赠", "礼盒", "套装", "组合")
    ):
        return None
    return _dim(
        "型号/产品",
        "FAIL",
        query_text,
        "、".join(derived),
        "标题是香氛衍生品（护手霜/身体乳等），不是香水",
    )


def _product_verdict(spec: SkuSpec, title: str) -> DimensionVerdict:
    query_text = spec.product or spec.raw_query
    query_categories = _categories(query_text)
    title_categories = _categories(title)
    if query_categories and title_categories and not (query_categories & title_categories):
        return _dim(
            "型号/产品",
            "FAIL",
            "、".join(sorted(query_categories)),
            "、".join(sorted(title_categories)),
            "标题品类与查询冲突",
        )

    fragrance_derived = _fragrance_derived_verdict(query_text, title)
    if fragrance_derived is not None:
        return fragrance_derived

    # 唇膏/口红类：商品名 + 色号即可，具体色号由“色号”维校验。
    if has_lip_category(query_text):
        return _dim(
            "型号/产品",
            "PASS",
            query_text,
            "唇膏/口红类商品",
            "唇膏/口红类，按商品名 + 色号校验",
        )

    # 粉底/气垫/粉饼等也以色号区分，但仍要求商品系列名在标题中出现，
    # 避免同品牌不同线、同色号的商品混入。
    if has_shade_category(query_text):
        tokens = product_tokens(spec.product, spec.brand)
        candidates = list(tokens)
        for token in tokens:
            split = re.match(r"^([^\d]+)(\d.*)$", token)
            if split and len(split.group(1)) >= 2:
                candidates.append(split.group(1))
        hits = token_hits(candidates, title) if candidates else []
        if hits:
            return _dim(
                "型号/产品",
                "PASS",
                " ".join(candidates),
                " ".join(hits),
                "色号类商品，商品名命中",
            )
        query_norm = normalize_text(query_text)
        title_norm = normalize_text(title)
        series_hits = [
            series for series in CORE_SERIES
            if series in query_norm and series in title_norm
        ]
        if series_hits:
            return _dim(
                "型号/产品",
                "PASS",
                query_text,
                "、".join(series_hits),
                "色号类商品，核心系列命中",
            )
        if not tokens:
            return _dim(
                "型号/产品",
                "PASS",
                query_text,
                "色号类商品",
                "仅按品牌 + 色号匹配",
            )
        return _dim(
            "型号/产品",
            "UNCONFIRMED",
            " ".join(tokens),
            "",
            "色号类商品，但标题未命中商品名",
        )

    tokens = product_tokens(spec.product, spec.brand)
    if not tokens:
        return _dim("型号/产品", "NOT_APPLICABLE")

    hits = token_hits(tokens, title)
    if not hits:
        return _dim(
            "型号/产品",
            "UNCONFIRMED",
            " ".join(tokens),
            "",
            "标题缺少查询的核心产品词",
        )

    title_norm = normalize_text(title)

    query_residual = set(_RESIDUAL_RE.findall(normalize_text(query_text)))
    title_residual = set(_RESIDUAL_RE.findall(title_norm))
    extra_residual = title_residual - query_residual
    if extra_residual:
        return _dim(
            "型号/产品",
            "UNCONFIRMED",
            " ".join(tokens),
            "、".join(sorted(extra_residual)),
            "标题含查询以外的版本/限定 token",
        )

    if len(hits) < len(tokens):
        if spec.form == "set" and hits:
            longest = max(tokens, key=len)
            set_hits = [
                hit for hit in hits if "套" in hit or "礼盒" in hit or "小美盒" in hit
            ]
            if parse_form(title) == "set" or set_hits or longest in hits:
                return _dim(
                    "型号/产品",
                    "PASS",
                    " ".join(tokens),
                    " ".join(hits),
                    "套装名命中部分产品词",
                )
        longest = max(tokens, key=len)
        core_hits = [
            hit for hit in hits if any(series in hit for series in CORE_SERIES)
        ]
        if spec.form != "set" and core_hits:
            return _dim(
                "型号/产品",
                "PASS",
                " ".join(tokens),
                " ".join(core_hits),
                "核心系列词命中",
            )
        if longest in hits and len(longest) >= 4:
            return _dim(
                "型号/产品",
                "PASS",
                " ".join(tokens),
                " ".join(hits),
                "核心产品词命中",
            )
        if hits and query_categories and title_categories and (
            query_categories & title_categories
        ):
            specific_hits = [hit for hit in hits if hit not in _CATEGORY_WORDS]
            if specific_hits:
                return _dim(
                    "型号/产品",
                    "PASS",
                    " ".join(tokens),
                    " ".join(hits),
                    "同品类且产品词部分命中，品牌/规格另行校验",
                )
        return _dim(
            "型号/产品",
            "UNCONFIRMED",
            " ".join(tokens),
            " ".join(hits),
            "标题只命中部分产品词",
        )
    return _dim("型号/产品", "PASS", " ".join(tokens), " ".join(hits))


def _size_match(expected: SizeSpec, observed: SizeSpec) -> bool:
    if expected.is_piece_channel:
        if observed.piece_count == expected.piece_count:
            return True
        return (
            not observed.is_piece_channel
            and observed.unit == expected.unit
            and abs(observed.value - expected.value) <= 0.011
        )
    if observed.is_piece_channel:
        return False
    return (
        observed.unit == expected.unit
        and abs(observed.value - expected.value) <= 0.011
    )


def _size_verdicts(spec: SkuSpec, title: str) -> list[DimensionVerdict]:
    if spec.form == "set":
        return [
            _dim("净含量", "NOT_APPLICABLE"),
            _dim("件数", "NOT_APPLICABLE"),
            _dim("包装数", "NOT_APPLICABLE"),
        ]
    expected = spec.sizes[0] if spec.sizes else None
    if expected is None:
        # 输入没有规格：不要求标题规格等于某个值，但标题列出多个规格时仍无法确认价格对应哪个 SKU。
        observed_sizes = extract_sizes(title)
        if len(observed_sizes) > 1:
            observed_text = "、".join(
                f"{size.value:g}{size.unit}" for size in observed_sizes
            )
            return [
                _dim(
                    "净含量",
                    "UNCONFIRMED",
                    "未指定",
                    observed_text,
                    "标题含多个规格，商品级最低 SKU 价无法确认对应规格",
                ),
                _dim("件数", "UNCONFIRMED"),
                _dim("包装数", "UNCONFIRMED"),
            ]
        return [
            _dim("净含量", "NOT_APPLICABLE"),
            _dim("件数", "NOT_APPLICABLE"),
            _dim("包装数", "NOT_APPLICABLE"),
        ]

    observed_sizes = extract_sizes(title)
    expected_text = f"{expected.value:g}{expected.unit}"
    if not observed_sizes:
        return [
            _dim("净含量", "UNCONFIRMED", expected_text, "", "标题未写规格"),
            _dim("件数", "UNCONFIRMED" if expected.piece_count > 1 else "NOT_APPLICABLE"),
            _dim("包装数", "UNCONFIRMED" if expected.pack_count > 1 else "NOT_APPLICABLE"),
        ]

    multi_note = ""
    if len(observed_sizes) > 1:
        exact = [size for size in observed_sizes if _size_match(expected, size)]
        family = [size for size in observed_sizes if size.unit == expected.unit]
        is_smallest = bool(family) and expected.value <= min(
            size.value for size in family
        ) + 0.011
        if exact and is_smallest:
            observed = exact[0]
            observed_text = f"{observed.value:g}{observed.unit}"
            multi_note = "标题含多个规格，查询为最小规格，商品级最低 SKU 价可对应"
        else:
            observed_text = "、".join(
                f"{size.value:g}{size.unit}" for size in observed_sizes
            )
            return [
                _dim(
                    "净含量",
                    "UNCONFIRMED",
                    expected_text,
                    observed_text,
                    "标题含多个规格，商品级最低 SKU 价无法确认目标规格",
                ),
                _dim("件数", "UNCONFIRMED"),
                _dim("包装数", "UNCONFIRMED"),
            ]
    else:
        observed = observed_sizes[0]
        observed_text = f"{observed.value:g}{observed.unit}"
        if not _size_match(expected, observed):
            return [
                _dim("净含量", "FAIL", expected_text, observed_text, "标题规格与查询不一致"),
                _dim("件数", "FAIL" if expected.piece_count > 1 else "NOT_APPLICABLE"),
                _dim("包装数", "FAIL" if expected.pack_count > 1 else "NOT_APPLICABLE"),
            ]

    net = _dim("净含量", "PASS", expected_text, observed_text, multi_note)

    if expected.is_piece_channel or expected.piece_count <= 1:
        piece = _dim("件数", "NOT_APPLICABLE")
    elif observed.piece_count > 1:
        if observed.piece_count == expected.piece_count:
            piece = _dim(
                "件数",
                "PASS",
                str(expected.piece_count),
                str(observed.piece_count),
            )
        else:
            piece = _dim(
                "件数",
                "FAIL",
                str(expected.piece_count),
                str(observed.piece_count),
                "标题件数与查询不一致",
            )
    else:
        piece = _dim(
            "件数",
            "UNCONFIRMED",
            str(expected.piece_count),
            "",
            "查询有件数，标题未写",
        )

    if expected.pack_count <= 1:
        if observed.pack_count > 1:
            pack = _dim(
                "包装数",
                "FAIL",
                "1",
                str(observed.pack_count),
                "标题包装数多于查询",
            )
        elif (
            expected.pack_unit
            and observed.pack_unit
            and observed.pack_unit != expected.pack_unit
        ):
            pack = _dim(
                "包装数",
                "FAIL",
                f"1{expected.pack_unit}",
                f"1{observed.pack_unit}",
                "标题包装单位与查询不一致",
            )
        elif expected.pack_unit:
            pack = _dim(
                "包装数",
                "PASS",
                f"1{expected.pack_unit}",
                f"1{observed.pack_unit or expected.pack_unit}",
            )
        else:
            pack = _dim("包装数", "NOT_APPLICABLE")
    elif observed.pack_count > 1:
        if observed.pack_count == expected.pack_count and (
            not expected.pack_unit
            or not observed.pack_unit
            or observed.pack_unit == expected.pack_unit
        ):
            pack = _dim(
                "包装数",
                "PASS",
                f"{expected.pack_count}{expected.pack_unit}",
                f"{observed.pack_count}{observed.pack_unit}",
            )
        else:
            pack = _dim(
                "包装数",
                "FAIL",
                f"{expected.pack_count}{expected.pack_unit}",
                f"{observed.pack_count}{observed.pack_unit}",
                "标题包装数与查询不一致",
            )
    else:
        # 标题规格片段没写包装数时，允许在标题其他位置找"N罐/N盒"。
        match = _PACK_FALLBACK_RE.search(normalize_text(title))
        if match and int(match.group(1)) == expected.pack_count:
            pack = _dim(
                "包装数",
                "PASS",
                f"{expected.pack_count}{expected.pack_unit}",
                match.group(0).strip(),
            )
        elif match:
            pack = _dim(
                "包装数",
                "FAIL",
                f"{expected.pack_count}{expected.pack_unit}",
                match.group(0).strip(),
                "标题包装数与查询不一致",
            )
        else:
            pack = _dim(
                "包装数",
                "UNCONFIRMED",
                f"{expected.pack_count}{expected.pack_unit}",
                "",
                "查询有包装数，标题未写",
            )

    return [net, piece, pack]


def _is_powder_query(text: str) -> bool:
    value = normalize_text(text)
    return any(word in value for word in ("e大饼", "蜜粉", "蜜粉饼", "粉饼", "散粉"))


# 各品类正装规格下限：查询规格不超过该值时，本身就属于小样/试用装规格。
# 单位 + 上限；同一查询命中多个品类时取最宽松上限，规格是否对上仍由净含量维裁决。
_SMALL_SIZE_LIMITS: dict[str, tuple[tuple[str, ...], float]] = {
    "唇部": (("g", "ml"), 2.0),
    "气垫": (("g",), 7.0),
    "遮瑕": (("g", "ml"), 3.0),
    "粉底": (("g", "ml"), 10.0),
    "隔离": (("g", "ml"), 20.0),
    "香水": (("ml",), 10.0),
    "水": (("ml",), 50.0),
    "水乳": (("ml",), 50.0),
    "洁面": (("g", "ml"), 50.0),
    "卸妆": (("g", "ml"), 50.0),
    "精华": (("g", "ml"), 15.0),
    "眼霜": (("g", "ml"), 10.0),
    "眼膜": (("g", "ml"), 15.0),
    "面霜": (("g", "ml"), 20.0),
    "防晒": (("g", "ml"), 20.0),
    "乳液": (("g", "ml"), 50.0),
    "面膜": (("g", "ml"), 50.0),
    "喷雾": (("ml",), 50.0),
    "洗发": (("g", "ml"), 50.0),
    "沐浴": (("g", "ml"), 50.0),
    "鼻贴": (("g", "ml"), 15.0),
    "棉片": (("g", "ml"), 50.0),
    "精油": (("ml",), 10.0),
    "手部": (("g", "ml"), 50.0),
}


def _small_size_rule(query_text: str) -> tuple[tuple[str, ...], float] | None:
    """品类对应的“小样/试用装”规格上限；返回 (可用单位, 上限)，None 表示不按规格推断。"""
    if _is_powder_query(query_text):
        return ("g",), 6.0
    value = normalize_text(query_text)
    categories = _categories(query_text)
    # 产品名以“水”结尾的（粉水/神仙水/流金水等）按水类处理；“香水”除外。
    if (
        "香水" not in categories
        and strip_size_expression(value).endswith("水")
    ):
        categories.add("水")
    rules = [
        _SMALL_SIZE_LIMITS[name]
        for name in categories
        if name in _SMALL_SIZE_LIMITS
    ]
    if not rules:
        return None
    units = tuple(dict.fromkeys(unit for rule in rules for unit in rule[0]))
    # 命中多个品类时取最宽松的上限，避免把“精华水”这类小规格误判为正装。
    limit = max(rule[1] for rule in rules)
    return units, limit


def _is_small_size(size: SizeSpec, query_text: str) -> bool:
    rule = _small_size_rule(query_text)
    if rule is None:
        return False
    units, limit = rule
    return size.unit in units and size.value <= limit + 0.011


def _small_sample_size(spec: SkuSpec, title: str) -> bool:
    """查询未写规格时，标题只有小规格且该品类有正装下限，按小样/试用装处理。"""
    if spec.sizes:
        return False
    title_norm = normalize_text(title)
    if "正装" in title_norm:
        return False
    sizes = extract_sizes(title)
    if not sizes:
        return False
    query_text = spec.product or spec.raw_query
    return all(_is_small_size(size, query_text) for size in sizes)


# 明确的“小样”字样；粉饼的“便携装”单独处理，不算小样词。
_EXPLICIT_SAMPLE_WORDS = (
    "小样", "中样", "试用", "体验装", "旅行装", "派样", "样品",
)


def _form_verdict(
    spec: SkuSpec, title: str, *, allow_sample: bool = False
) -> DimensionVerdict:
    query_form = spec.form or "full"
    title_form = parse_form(title)
    query_text = spec.product or spec.raw_query
    title_norm = normalize_text(title)
    # 粉饼的“便携装”是正常规格，不是小样；标题里另有小样/试用等字样时仍按小样处理。
    if (
        title_form == "sample"
        and "便携装" in title_norm
        and _is_powder_query(query_text)
        and not any(word in title_norm for word in _EXPLICIT_SAMPLE_WORDS)
    ):
        title_form = ""

    # 小样口径：小样/试用装标题不剔除；规格维仍会严格校验。
    if allow_sample and title_form == "sample" and query_form != "refill":
        return _dim(
            "形态",
            "PASS",
            "小样/试用装",
            title_form,
            "小样口径，放开小样/试用装标题",
        )

    if query_form == "set":
        if title_form == "set":
            return _dim("形态", "PASS", "套装/组合", "套装/组合")
        if title_form in ("sample", "refill"):
            return _dim("形态", "FAIL", "套装/组合", title_form, "标题形态冲突")
        # 套装名可能不写“套装”二字，交给产品词判断是否同一套装。
        return _dim(
            "形态",
            "PASS",
            "套装/组合",
            title_form or "",
            "标题未写套装，按套装名相似度匹配",
        )

    # 没有明确净含量：一律按正装处理，不放开小样/试用装。
    # 查询里写了“便携装/小样”但没写具体容量时，同样按正装处理。
    if not spec.sizes:
        if title_form in ("sample", "refill"):
            return _dim(
                "形态",
                "FAIL",
                "正装",
                title_form,
                "未提供净含量，按正装处理，不放开小样/试用装",
            )
        if _small_sample_size(spec, title):
            return _dim(
                "形态",
                "FAIL",
                "正装",
                "小规格",
                "未提供净含量，按正装处理，标题只有小规格",
            )
        if title_form == "set":
            query_shade = extract_shade(query_text)
            if (
                has_lip_category(query_text)
                and query_shade
                and any(
                    shade_equal(query_shade, shade)
                    for shade in extract_shades(title)
                )
            ):
                return _dim(
                    "形态",
                    "PASS",
                    "正装",
                    "唇膏礼盒",
                    "唇膏/口红礼盒，标题已含查询色号",
                )
            return _dim(
                "形态",
                "UNCONFIRMED",
                "正装",
                "套装/组合",
                "标题是套装/组合，无法确认目标规格",
            )
        return _dim(
            "形态",
            "PASS",
            "正装",
            title_form or "正装",
            "未提供净含量，按正装处理",
        )

    # 有明确规格：规格匹配优先，小样/试用装按查询规格判断。
    if query_form == "refill":
        if title_form == "refill":
            return _dim("形态", "PASS", "替换装", "替换装")
        if title_form in ("sample", "set", "full"):
            return _dim("形态", "FAIL", "替换装", title_form, "标题形态冲突")
        return _dim("形态", "UNCONFIRMED", "替换装", title_form, "标题未写形态")

    if query_form == "sample":
        if title_form == "sample":
            return _dim("形态", "PASS", "小样", "小样")
        if title_form in ("refill", "set"):
            return _dim("形态", "FAIL", "小样", title_form, "标题形态冲突")
        size_probe = spec.sizes or tuple(extract_sizes(title))
        if (
            not title_form
            and size_probe
            and all(_is_small_size(size, query_text) for size in size_probe)
        ):
            return _dim(
                "形态",
                "PASS",
                "小样",
                "小规格",
                "查询为小样，标题按小规格识别为试用装",
            )
        return _dim("形态", "UNCONFIRMED", "小样", title_form, "标题未写形态")

    # 正装查询且已给出净含量：小规格查询可放开小样；大规格查询仍拦截。
    expected = spec.sizes[0]
    if _is_small_size(expected, query_text):
        if title_form == "refill":
            return _dim(
                "形态", "FAIL", "小样/试用装", title_form, "标题是替换装，不是查询的小规格"
            )
        if title_form == "set":
            return _dim(
                "形态",
                "UNCONFIRMED",
                "小样/试用装",
                "套装/组合",
                "标题是套装/组合，无法确认目标规格",
            )
        return _dim(
            "形态",
            "PASS",
            "小样/试用装",
            title_form or "小样/试用装",
            "查询为小规格，按小样/试用装形态匹配",
        )
    if title_form in ("sample", "refill"):
        return _dim("形态", "FAIL", "正装", title_form, "标题是小样/替换装")
    if title_form == "set":
        query_shade = extract_shade(query_text)
        if (
            has_lip_category(query_text)
            and query_shade
            and any(shade_equal(query_shade, shade) for shade in extract_shades(title))
        ):
            return _dim(
                "形态",
                "PASS",
                "正装",
                "唇膏礼盒",
                "唇膏/口红礼盒，标题已含查询色号",
            )
        return _dim(
            "形态",
            "UNCONFIRMED",
            "正装",
            "套装/组合",
            "标题是套装/组合，无法确认目标规格",
        )
    return _dim("形态", "PASS", "正装", title_form or "正装")


def _pack_verdict(spec: SkuSpec, title: str) -> DimensionVerdict:
    query_text = spec.product or spec.raw_query
    query_pack = parse_pack_form(query_text)
    if not query_pack:
        return _dim("包装形态", "NOT_APPLICABLE")
    title_pack = parse_pack_form(title)
    if title_pack:
        if query_pack == title_pack:
            return _dim("包装形态", "PASS", query_pack, title_pack)
        if set(query_pack.split("|")) & set(title_pack.split("|")):
            return _dim(
                "包装形态",
                "UNCONFIRMED",
                query_pack,
                title_pack,
                "标题同时含家庭装/便携装，无法确认目标规格",
            )
        return _dim(
            "包装形态",
            "FAIL",
            query_pack,
            title_pack,
            "家庭装/便携装不一致",
        )
    # 标题未写家庭/便携时，E大饼可用 27g / 8.8g 反推。
    if "e大饼" in normalize_text(query_text):
        sizes = extract_sizes(title)
        if len(sizes) == 1 and sizes[0].unit == "g":
            value = sizes[0].value
            if "family" in query_pack and value >= 20:
                return _dim(
                    "包装形态",
                    "PASS",
                    "家庭装",
                    f"{value:g}g",
                    "按 27g 规格识别为家庭装",
                )
            if "portable" in query_pack and value <= 15:
                return _dim(
                    "包装形态",
                    "PASS",
                    "便携装",
                    f"{value:g}g",
                    "按 8.8g 规格识别为便携装",
                )
            if "family" in query_pack and value <= 15:
                return _dim(
                    "包装形态",
                    "FAIL",
                    "家庭装",
                    f"{value:g}g",
                    "8.8g 属于便携装，不是家庭装",
                )
            if "portable" in query_pack and value >= 20:
                return _dim(
                    "包装形态",
                    "FAIL",
                    "便携装",
                    f"{value:g}g",
                    "27g 属于家庭装，不是便携装",
                )
    return _dim(
        "包装形态",
        "UNCONFIRMED",
        query_pack,
        "",
        "标题未写家庭装/便携装",
    )


def _shade_verdict(spec: SkuSpec, title: str) -> DimensionVerdict:
    query_text = spec.product or spec.raw_query
    if not has_shade_category(query_text):
        return _dim("色号", "NOT_APPLICABLE")
    query_shade = extract_shade(query_text)
    if not query_shade:
        return _dim("色号", "NOT_APPLICABLE")
    title_shades = extract_shades(title)
    if any(shade_equal(query_shade, shade) for shade in title_shades):
        return _dim("色号", "PASS", query_shade, "、".join(title_shades))
    if title_shades:
        return _dim(
            "色号",
            "FAIL",
            query_shade,
            "、".join(title_shades),
            "标题色号与查询不一致",
        )
    # 粉饼/口红等标题常省略色号，按商品名匹配放开；小样由形态/规格维拦截。
    return _dim(
        "色号",
        "PASS",
        query_shade,
        "",
        "标题未写色号，按商品名匹配",
    )


def _generation_verdict(spec: SkuSpec, title: str) -> DimensionVerdict:
    query_value = spec.generation
    title_value = parse_generation(title)
    if not query_value:
        # 用户没有指定代数时，不因标题写了“第二代/第五代”而排除。
        return _dim("代数", "NOT_APPLICABLE", "", title_value)
    if title_value:
        if query_value == title_value:
            return _dim("代数", "PASS", query_value, title_value)
        return _dim("代数", "FAIL", query_value, title_value, "代数不一致")
    return _dim("代数", "UNCONFIRMED", query_value, "", "标题未写代数")


def _version_verdict(spec: SkuSpec, title: str) -> DimensionVerdict:
    query_values = set(filter(None, spec.version.split("|")))
    title_values = set(filter(None, parse_version(title).split("|")))
    if not query_values:
        return _dim("版本", "NOT_APPLICABLE", "", "|".join(sorted(title_values)))
    if title_values:
        if query_values & title_values:
            return _dim(
                "版本",
                "PASS",
                "|".join(sorted(query_values)),
                "|".join(sorted(title_values)),
            )
        return _dim(
            "版本",
            "FAIL",
            "|".join(sorted(query_values)),
            "|".join(sorted(title_values)),
            "版本不一致",
        )
    return _dim(
        "版本",
        "UNCONFIRMED",
        "|".join(sorted(query_values)),
        "",
        "标题未写版本",
    )


def _color_verdict(spec: SkuSpec, title: str) -> DimensionVerdict:
    query_values = set(spec.color_scent)
    title_values = set(parse_color_scent(title))
    if not query_values:
        return _dim("颜色/香型", "NOT_APPLICABLE", "", "|".join(sorted(title_values)))
    if title_values:
        if query_values & title_values:
            return _dim("颜色/香型", "PASS", "|".join(sorted(query_values)), "|".join(sorted(title_values)))
        return _dim(
            "颜色/香型",
            "FAIL",
            "|".join(sorted(query_values)),
            "|".join(sorted(title_values)),
            "颜色/香型不一致",
        )
    return _dim(
        "颜色/香型",
        "UNCONFIRMED",
        "|".join(sorted(query_values)),
        "",
        "标题未写颜色/香型",
    )


def gate_item(
    spec: SkuSpec,
    title: str,
    *,
    known_brands: list[str],
    title_reject: list[str],
    allow_sample: bool = False,
) -> GateResult:
    title_norm = normalize_text(title)
    reject_hits = [word for word in title_reject if normalize_text(word) in title_norm]
    if reject_hits:
        dimension = _dim(
            "标题硬排除",
            "FAIL",
            "",
            "、".join(reject_hits),
            "标题含二手/临期/空瓶/分装等排除词",
        )
        return GateResult(verdict="REJECT", dimensions=[dimension], notes=[dimension.reason])

    dimensions = [
        _brand_verdict(spec, title, known_brands),
        _product_verdict(spec, title),
        *_size_verdicts(spec, title),
        _form_verdict(spec, title, allow_sample=allow_sample),
        _pack_verdict(spec, title),
        _shade_verdict(spec, title),
        _generation_verdict(spec, title),
        _version_verdict(spec, title),
        _color_verdict(spec, title),
    ]

    fails = [item for item in dimensions if item.status == "FAIL"]
    unknowns = [item for item in dimensions if item.status == "UNCONFIRMED"]
    if fails:
        verdict = "REJECT"
    elif unknowns:
        verdict = "UNCONFIRMED"
    else:
        verdict = "PASS"

    notes = [item.reason for item in fails + unknowns if item.reason]
    return GateResult(verdict=verdict, dimensions=dimensions, notes=notes)
