"""查询侧与标题侧的规格/形态/代际/版本解析。"""

from __future__ import annotations

import re
import unicodedata

from .schema import SkuSpec, SizeSpec

_PIECE_UNITS = "片粒颗袋包对支瓶罐盒条"
_PACK_UNITS = "瓶罐盒袋包支"
_VOLUME_UNITS = "毫升|ml|千克|kg|克|g|升|l|oz"

_VOLUME_RE = re.compile(
    r"(?<![\d.])(\d+(?:\.\d+)?)\s*(" + _VOLUME_UNITS + r")",
    re.IGNORECASE,
)
# 淘宝标题常用“30/60/100ml”“150/250ml”这种省略单位的写法；
# 价格通常对应最小规格，必须先展开成多个规格再进闸门。
_SIZE_SHORTHAND_RE = re.compile(
    r"(?<![\d.*])((?:\d+(?:\.\d+)?\s*(?:" + _VOLUME_UNITS + r")?\s*/\s*)+"
    r"\d+(?:\.\d+)?\s*(?:" + _VOLUME_UNITS + r"))(?![\d.])",
    re.IGNORECASE,
)
_PIECE_RE = re.compile(
    r"(?<![\d.])(\d+)\s*([" + _PIECE_UNITS + r"])(?:\s*\*\s*(\d+)\s*([" + _PACK_UNITS + r"]?))?"
)
_PAREN_PIECE_RE = re.compile(
    r"\s*\(\s*(\d+)\s*([" + _PIECE_UNITS + r"])\s*\)"
)
_SLASH_PACK_RE = re.compile(
    r"\s*/\s*([" + _PIECE_UNITS + r"])\s*(?:\*\s*(\d+))?"
)
_STAR_RE = re.compile(r"\s*\*\s*(\d+)\s*([" + _PIECE_UNITS + r"]?)")

_SAMPLE_WORDS = ("小样", "中样", "试用", "体验装", "旅行装", "便携装", "派样", "样品")
_PACK_FAMILY_WORDS = ("家庭装", "家庭版", "家庭")
_PACK_PORTABLE_WORDS = ("便携装", "便携版", "便携")
_REFILL_WORDS = ("替换芯", "替换装", "替芯", "替换")
_SET_WORDS = (
    "套装", "礼盒", "小美盒", "组合装", "套盒", "加赠", "三件套", "两件套",
    "四件套", "五件套", "件套", "套组",
)
_FULL_WORDS = ("正装",)

_GENERATION_RE = re.compile(r"第?([0-9]+|[一二三四五六七八九十]+)代")
_VERSION_WORDS = (
    "轻润", "滋润", "清爽", "丰润", "油皮", "干皮", "敏感肌", "中性肌",
    "混合肌",
)
_COLOR_WORDS = (
    "黑色", "白色", "红色", "粉色", "金色", "银色", "蓝色", "绿色", "紫色",
    "橙色", "棕色", "灰色", "透明",
)
_SCENT_WORDS = (
    "玫瑰", "樱花", "柑橘", "柚子", "绿茶", "薰衣草", "薄荷", "香草",
    "蜜桃", "柠檬", "椰子", "无香",
)
_LIP_WORDS = (
    "口红", "唇膏", "唇釉", "唇彩", "唇泥", "唇笔", "染唇液", "润唇膏", "唇蜜",
)
_SHADE_CATEGORY_WORDS = _LIP_WORDS + (
    "粉底液", "粉底", "气垫", "遮瑕", "蜜粉", "蜜粉饼", "粉饼", "散粉", "定妆",
    "e大饼",
)

_BRAND_ALIASES = {
    "olay": ("玉兰油",),
    "玉兰油": ("olay",),
    "修丽可": ("skin ceuticals", "skinceuticals", "杜克"),
    "兰蔻": ("lancome",),
    "lancome": ("兰蔻",),
    "雅诗兰黛": ("estee lauder", "estee", "lauder"),
    "estee lauder": ("雅诗兰黛", "estee", "lauder"),
    "isntree": ("isntree",),
    "珀莱雅": ("proya",),
    "proya": ("珀莱雅",),
    "欧莱雅": ("loreal", "l'oreal"),
    "loreal": ("欧莱雅",),
    "赫莲娜": ("hr",),
    "hr": ("赫莲娜",),
    "碧欧泉": ("biotherm",),
    "biotherm": ("碧欧泉",),
    "cpb": ("肌肤之钥", "cle de peau"),
    "肌肤之钥": ("cpb", "cle de peau"),
    "古驰": ("gucci",),
    "gucci": ("古驰",),
    "馥蕾诗": ("fresh",),
    "fresh": ("馥蕾诗",),
    "奥尔滨": ("albion", "elegance"),
    "albion": ("奥尔滨",),
    "elegance": ("奥尔滨", "albion"),
    "迪奥": ("dior",),
    "dior": ("迪奥",),
    "海蓝之谜": ("la mer", "lamer"),
    "la mer": ("海蓝之谜", "lamer"),
    "lamer": ("海蓝之谜", "la mer"),
    "阿玛尼": ("giorgio armani", "armani"),
    "armani": ("阿玛尼",),
}

_CHINESE_NUMBERS = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}

_TRADITIONAL_MAP = str.maketrans(
    {
        "帶": "带", "蓮": "莲", "繃": "绷", "綠": "绿", "寶": "宝", "蘭": "兰",
        "華": "华", "詩": "诗", "絲": "丝", "霧": "雾", "絨": "绒", "澤": "泽",
        "潤": "润", "護": "护", "膚": "肤", "潔": "洁", "淨": "净", "濃": "浓",
        "縮": "缩", "緊": "紧", "顏": "颜", "煥": "焕", "採": "采", "購": "购",
        "專": "专", "營": "营", "賣": "卖", "貨": "货", "價": "价", "質": "质",
        "麗": "丽", "輕": "轻", "髮": "发", "妝": "妆", "禦": "御", "齡": "龄",
        "艷": "艳", "纖": "纤", "維": "维", "細": "细", "紋": "纹", "彈": "弹",
        "濕": "湿", "養": "养", "貝": "贝", "殼": "壳", "膠": "胶", "愛": "爱",
        "瑪": "玛", "緻": "致", "瑩": "莹", "瀅": "滢", "飽": "饱", "滿": "满",
        "點": "点", "個": "个", "號": "号", "裝": "装", "運": "运", "遞": "递",
        "順": "顺", "豐": "丰", "倫": "伦", "爾": "尔", "歐": "欧", "亞": "亚",
        "際": "际", "國": "国", "內": "内", "為": "为", "無": "无", "與": "与",
        "這": "这", "說": "说", "試": "试", "選": "选", "鬆": "松", "體": "体",
        "鏽": "锈", "銹": "锈", "鏡": "镜", "閃": "闪", "頁": "页", "錢": "钱",
        "銀": "银", "鋼": "钢", "鐵": "铁", "開": "开", "關": "关", "門": "门",
        "問": "问", "間": "间", "聞": "闻", "陳": "陈", "陽": "阳", "陰": "阴",
        "雙": "双", "雞": "鸡", "鴨": "鸭", "鳥": "鸟", "魚": "鱼", "鮮": "鲜",
        "黃": "黄", "黴": "霉",
    }
)


def to_simplified(text) -> str:
    return str(text or "").translate(_TRADITIONAL_MAP)


def normalize_text(text) -> str:
    value = "" if text is None else str(text)
    value = unicodedata.normalize("NFKC", value)
    value = to_simplified(value).lower()
    value = value.replace("＊", "*").replace("×", "*").replace("✕", "*")
    value = re.sub(r"(?<=\d)\s*[xX]\s*(?=\d)", "*", value)
    value = re.sub(r"[\x00-\x1f\x7f]", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _to_float(raw: str) -> float:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.0


def _normalize_volume(value: float, unit: str) -> tuple[float, str]:
    unit = unit.lower()
    if unit in ("l", "升"):
        return value * 1000.0, "ml"
    if unit in ("kg", "千克"):
        return value * 1000.0, "g"
    if unit == "oz":
        return value * 29.5735, "ml"
    if unit == "毫升":
        return value, "ml"
    if unit == "克":
        return value, "g"
    return value, unit


def _parse_tail(tail: str) -> tuple[int, int, str]:
    """解析主规格后面的 (70片) / *5片/盒 / /支*2 / *3 等。"""
    piece_count = 1
    pack_count = 1
    pack_unit = ""
    rest = tail

    match = _PAREN_PIECE_RE.match(rest)
    if match:
        piece_count = int(match.group(1))
        rest = rest[match.end():]

    match = _SLASH_PACK_RE.match(rest)
    if match:
        pack_unit = match.group(1)
        pack_count = int(match.group(2)) if match.group(2) else 1
        rest = rest[match.end():]

    match = _STAR_RE.match(rest)
    if match:
        count = int(match.group(1))
        unit = match.group(2) or ""
        if unit and unit in _PIECE_UNITS:
            piece_count = count
        else:
            pack_count = count
            pack_unit = unit or pack_unit
        rest = rest[match.end():]

    trailing = _SLASH_PACK_RE.match(rest)
    if trailing and not pack_unit:
        pack_unit = trailing.group(1)
        pack_count = int(trailing.group(2)) if trailing.group(2) else 1

    return piece_count, pack_count, pack_unit


def _expand_size_shorthand(text: str) -> str:
    """把 30/60/100ml 展开成 30ml 60ml 100ml，保住被省略的较小规格。"""
    def replace(match: re.Match) -> str:
        chunk = match.group(0)
        parts = [part.strip() for part in re.split(r"\s*/\s*", chunk) if part.strip()]
        if len(parts) < 2:
            return chunk
        trailing = re.search(r"(" + _VOLUME_UNITS + r")\s*$", parts[-1], re.I)
        if not trailing:
            return chunk
        fallback_unit = trailing.group(1)
        expanded: list[str] = []
        for part in parts:
            number = re.match(r"(\d+(?:\.\d+)?)", part)
            if not number:
                return chunk
            own_unit = re.search(r"(" + _VOLUME_UNITS + r")\s*$", part, re.I)
            unit = own_unit.group(1) if own_unit else fallback_unit
            expanded.append(f"{number.group(1)}{unit}")
        return " ".join(expanded)

    return _SIZE_SHORTHAND_RE.sub(replace, text)


def extract_sizes(text) -> list[SizeSpec]:
    """从文本中抽取规格；返回去重后的列表。多规格会返回多项。"""
    normalized = _expand_size_shorthand(normalize_text(text))
    if not normalized:
        return []

    sizes: list[SizeSpec] = []
    for match in _VOLUME_RE.finditer(normalized):
        value = _to_float(match.group(1))
        value, unit = _normalize_volume(value, match.group(2))
        if value <= 0:
            continue
        piece_count, pack_count, pack_unit = _parse_tail(normalized[match.end(): match.end() + 24])
        sizes.append(
            SizeSpec(
                value=round(value, 4),
                unit=unit,
                piece_count=piece_count,
                pack_count=pack_count,
                pack_unit=pack_unit,
            )
        )

    if not sizes:
        for match in _PIECE_RE.finditer(normalized):
            count = int(match.group(1))
            unit = match.group(2)
            if count <= 0:
                continue
            pack_count = int(match.group(3)) if match.group(3) else 1
            pack_unit = match.group(4) or ""
            # 70片/盒 这类没有 *N 的写法
            tail = normalized[match.end(): match.end() + 12]
            trailing = _SLASH_PACK_RE.match(tail)
            if trailing and not pack_unit:
                pack_unit = trailing.group(1)
                pack_count = int(trailing.group(2)) if trailing.group(2) else 1
            sizes.append(
                SizeSpec(
                    value=count,
                    unit=unit,
                    piece_count=count,
                    pack_count=pack_count,
                    pack_unit=pack_unit,
                    is_piece_channel=True,
                )
            )

    deduped: list[SizeSpec] = []
    seen: set[tuple] = set()
    for size in sizes:
        key = (
            size.value,
            size.unit,
            size.piece_count,
            size.pack_count,
            size.pack_unit,
            size.is_piece_channel,
        )
        if key not in seen:
            seen.add(key)
            deduped.append(size)
    return deduped


def primary_size(text) -> SizeSpec | None:
    sizes = extract_sizes(text)
    return sizes[0] if len(sizes) == 1 else None


def sizes_equal(expected: SizeSpec, observed: SizeSpec) -> bool:
    """严格相等：用于查询侧规格 token 是否仍保留在召回变体中。"""
    if expected.is_piece_channel:
        if observed.piece_count != expected.piece_count:
            return False
    else:
        if observed.is_piece_channel:
            return False
        if expected.unit != observed.unit:
            return False
        if abs(expected.value - observed.value) > 0.011:
            return False
        if expected.piece_count > 1 and observed.piece_count != expected.piece_count:
            return False
    if expected.pack_count > 1 and observed.pack_count != expected.pack_count:
        return False
    if expected.pack_unit and observed.pack_unit and expected.pack_unit != observed.pack_unit:
        return False
    return True


def has_expected_size(text, expected: SizeSpec) -> bool:
    return any(sizes_equal(expected, observed) for observed in extract_sizes(text))


def size_text(size: SizeSpec | None) -> str:
    if size is None:
        return ""
    if size.is_piece_channel:
        text = f"{int(size.value)}{size.unit}"
    else:
        value = f"{size.value:g}"
        text = f"{value}{size.unit}"
        if size.piece_count > 1:
            text += f"*{size.piece_count}片"
    if size.pack_count > 1:
        text += f"*{size.pack_count}{size.pack_unit}"
    elif size.pack_unit:
        text += f"/{size.pack_unit}"
    return text


def parse_form(text) -> str:
    value = normalize_text(text)
    if any(word in value for word in _SET_WORDS):
        return "set"
    if any(word in value for word in _SAMPLE_WORDS):
        return "sample"
    if any(word in value for word in _REFILL_WORDS):
        return "refill"
    if any(word in value for word in _FULL_WORDS):
        return "full"
    return ""


def parse_pack_form(text) -> str:
    """家庭装 / 便携装：粉饼等商品的规格形态，不等于小样。"""
    value = normalize_text(text)
    forms: list[str] = []
    if any(word in value for word in _PACK_FAMILY_WORDS):
        forms.append("family")
    if any(word in value for word in _PACK_PORTABLE_WORDS):
        forms.append("portable")
    return "|".join(forms)


def parse_generation(text) -> str:
    value = normalize_text(text)
    match = _GENERATION_RE.search(value)
    if not match:
        if "新版" in value:
            return "new"
        if "老版" in value:
            return "old"
        return ""
    raw = match.group(1)
    if raw.isdigit():
        return str(int(raw))
    if raw in _CHINESE_NUMBERS:
        return str(_CHINESE_NUMBERS[raw])
    return raw


def parse_version(text) -> str:
    value = normalize_text(text)
    hits = [word for word in _VERSION_WORDS if word in value]
    return "|".join(hits)


def parse_color_scent(text) -> tuple[str, ...]:
    value = normalize_text(text)
    hits = [word for word in _COLOR_WORDS + _SCENT_WORDS if word in value]
    return tuple(dict.fromkeys(hits))


_SHADE_HASH_RE = re.compile(r"(?<![\d.])(\d{2,4})\s*#")
_SHADE_HAO_RE = re.compile(r"(?<![\d.])(\d{1,3})\s*号")
_SHADE_NUM_RE = re.compile(r"(?<![\d.])(\d{2,4})(?![\d.])")


def has_shade_category(text) -> bool:
    value = normalize_text(text)
    return any(word in value for word in _SHADE_CATEGORY_WORDS)


def has_lip_category(text) -> bool:
    value = normalize_text(text)
    return any(word in value for word in _LIP_WORDS)


def extract_shades(text) -> list[str]:
    """抽取唇膏/口红/粉底等色号；排除 3.1g、125ml、28年 这类数字。"""
    value = strip_size_expression(text)
    shades: list[str] = []
    for match in _SHADE_HASH_RE.finditer(value):
        shades.append(match.group(1))
    for match in _SHADE_HAO_RE.finditer(value):
        shades.append(match.group(1))
    for match in _SHADE_NUM_RE.finditer(value):
        tail = value[match.end(): match.end() + 1]
        if tail in ("年", "月", "折", "倍"):
            continue
        shades.append(match.group(1))
    normalized: list[str] = []
    for shade in shades:
        key = str(int(shade)) if shade.isdigit() else shade
        if key not in normalized:
            normalized.append(key)
    return normalized


def extract_shade(text) -> str | None:
    shades = extract_shades(text)
    return shades[0] if shades else None


def shade_equal(left: str, right: str) -> bool:
    if left.isdigit() and right.isdigit():
        return int(left) == int(right)
    return normalize_text(left) == normalize_text(right)


def brand_aliases(brand: str) -> tuple[str, ...]:
    key = normalize_text(brand)
    aliases = [brand]
    aliases.extend(_BRAND_ALIASES.get(key, ()))
    return tuple(dict.fromkeys(alias for alias in aliases if alias))


COMMON_BRANDS = (
    "修丽可", "olay", "玉兰油", "兰蔻", "lancome", "雅诗兰黛", "estee lauder",
    "estee", "lauder", "isntree", "珀莱雅", "proya", "欧莱雅", "loreal",
    "科颜氏", "kiehl's", "资生堂", "shiseido", "sk-ii", "sk2", "海蓝之谜",
    "la mer", "lamer", "赫莲娜", "hr", "娇韵诗", "clarins", "倩碧", "clinique", "黛珂",
    "雪花秀", "sulwhasoo", "whoo", "雅顿", "elizabeth arden", "理肤泉",
    "la roche-posay", "薇诺娜", "winona", "可复美", "敷尔佳", "逐本",
    "花西子", "完美日记", "橘朵", "3ce", "mac", "迪奥", "dior", "香奈儿",
    "chanel", "圣罗兰", "ysl", "阿玛尼", "armani", "纪梵希", "givenchy",
    "娇兰", "guerlain", "植村秀", "shu uemura", "芭比波朗", "bobbi brown",
    "奥尔滨", "albion", "elegance", "古驰", "gucci", "馥蕾诗", "fresh",
    "碧欧泉", "biotherm", "cpb", "肌肤之钥", "cle de peau",
)

# 高频系列/产品词：查询里常带一长串描述，用系列词做更宽的召回和产品判定。
CORE_SERIES = (
    "黑绷带", "白绷带", "绿宝瓶", "新肌水", "小露珠", "红茶水", "红茶黑罐",
    "色修", "小银伞", "红管", "大师", "权利", "水动力",
    "御尊", "e大饼", "黑奢", "长管隔离", "御龄", "纯净沁润", "悦活强韧",
    "至美琉光", "红茶酵母", "植萃舒缓", "臻彩焕亮", "无瑕持妆", "持色",
    "润养紧致", "魅惑润唇膏", "变色",
)

_PROMO_PREFIXES = tuple(
    sorted(
        {
            "官方", "正品", "现货", "代购", "直邮", "海外", "海外购", "全球购",
            "海外直邮", "韩国直邮", "日本直邮", "美国直邮", "香港直邮",
            "保税直邮", "韩国代购", "日本代购", "美国代购", "香港代购",
            "官方旗舰店", "海外旗舰店", "旗舰店", "专营店", "专卖店", "专柜",
            "国内专柜", "国柜版", "国柜", "一般贸易", "新款", "新版", "新包装",
            "旗舰", "专营", "专卖", "授权", "自营", "特价", "促销", "新品",
            "爆款", "热卖", "包邮", "免税", "品牌", "brand",
        },
        key=len,
        reverse=True,
    )
)
_SEARCH_NOISE_WORDS = (
    "国内专柜", "国柜版", "国柜", "一般贸易", "只能代发", "店家不囤货",
    "暂缺都上", "暂缺", "效期", "全新", "新款", "新版", "新包装", "专柜",
    "正品", "现货", "包邮", "代购", "直邮",
)
_PRODUCT_NOISE = (
    "官方旗舰店", "海外旗舰店", "旗舰店", "专营店", "专卖店", "专柜",
    "国内专柜", "国柜版", "国柜", "一般贸易", "只能代发", "店家不囤货",
    "暂缺都上", "暂缺", "效期", "全新", "新款", "新版", "新包装",
    "授权", "代购", "直邮", "海外", "全球购", "正品", "现货", "包邮",
    "自营", "特价", "促销", "新品", "爆款", "热卖", "免税", "官方",
)

_BRACKET_PREFIX_RE = re.compile(
    r"^\s*(?:【[^】]*】|\[[^\]]*\]|\([^)]*\)|（[^）]*）|\{[^}]*\}|"
    r"「[^」]*」|『[^』]*』|《[^》]*》|〈[^〉]*〉)\s*"
)
_LEADING_SYMBOLS_RE = re.compile(r"^[\W_]+", re.UNICODE)


def clean_query_prefix(text) -> str:
    """去掉品牌前的括号、符号、促销词，如「【韩国直邮】*OLAY...」。"""
    value = to_simplified(text)
    value = re.sub(r"\s+", " ", value).strip()
    for _ in range(8):
        before = value
        value = _BRACKET_PREFIX_RE.sub("", value)
        value = _LEADING_SYMBOLS_RE.sub("", value)
        value = re.sub(r"^\s*(?:品牌|brand)\s*[:：]?\s*", "", value, flags=re.IGNORECASE)
        for word in _PROMO_PREFIXES:
            value = re.sub(
                rf"^{re.escape(word)}\s*[:：\-—·|/]*\s*",
                "",
                value,
                flags=re.IGNORECASE,
            )
        value = re.sub(r"\s+", " ", value).strip()
        if value == before:
            break
    return value.strip(" \t-_—·|/\\")


def clean_brand(brand) -> str:
    value = clean_query_prefix(brand)
    for word in _PRODUCT_NOISE:
        value = re.sub(re.escape(word), " ", value, flags=re.IGNORECASE)
    value = re.sub(r"[\s\-—_·|/\\]+", " ", value).strip()
    return value


def clean_product_text(product) -> str:
    value = clean_query_prefix(product)
    for word in _PRODUCT_NOISE:
        value = re.sub(re.escape(word), " ", value, flags=re.IGNORECASE)
    value = re.sub(r"[\s\-—_·|/\\]+", " ", value).strip()
    return value


def _remove_search_noise(value: str) -> str:
    for word in _SEARCH_NOISE_WORDS:
        value = re.sub(re.escape(word), " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\d{2,4}\s*年(?:\s*\d{1,2}\s*月)?\s*(?:有效期|效期)", " ", value)
    value = re.sub(r"\d{2,4}\s*年\s*\d{1,2}\s*月", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def clean_search_query(text) -> str:
    """生成真正用于检索的词：去掉国柜/效期/代发说明等干扰，保留产品信息。"""
    value = to_simplified(clean_query_prefix(text))

    def _annotation(match: re.Match) -> str:
        inner = match.group(1)
        compact = re.sub(r"[\s\W_]+", "", normalize_text(inner))
        if not compact:
            return ""
        if re.fullmatch(
            r"(?:国柜|国内专柜|专柜|一般贸易|正品|现货|新款|新版|新包装|"
            r"国柜版|.*效期.*|.*代发.*|.*不囤货.*|.*暂缺.*)",
            compact,
        ):
            return ""
        cleaned = _remove_search_noise(inner)
        return f"（{cleaned}）" if cleaned else ""

    value = re.sub(r"[（(]([^）)]*)[）)]", _annotation, value)
    value = _remove_search_noise(value)
    value = re.sub(r"[（(]\s*[）)]", " ", value)
    value = re.sub(r"\s+", " ", value).strip(" \t-_—·|/\\")
    return value


def compact_text(text) -> str:
    return re.sub(r"[\s\W_]+", "", normalize_text(text))


def _lcs_length(left: str, right: str) -> int:
    if not left or not right:
        return 0
    previous = [0] * (len(right) + 1)
    for char in left:
        current = [0]
        for index, other in enumerate(right, start=1):
            if char == other:
                current.append(previous[index - 1] + 1)
            else:
                current.append(max(current[index - 1], previous[index]))
        previous = current
    return previous[-1]


def fuzzy_contains(needle, text, threshold: float = 0.72) -> bool:
    """产品词允许标题插入少量修饰词（高光/黑茶/新版等），但不允许换核心词。"""
    needle_compact = compact_text(needle)
    text_compact = compact_text(text)
    if not needle_compact or not text_compact:
        return False
    if needle_compact in text_compact:
        return True
    if len(needle_compact) < 4:
        return False
    return _lcs_length(needle_compact, text_compact) / len(needle_compact) >= threshold


def token_hits(tokens: list[str], title: str, threshold: float = 0.72) -> list[str]:
    title_canonical = _canonical_product_text(title)
    hits: list[str] = []
    for token in tokens:
        if fuzzy_contains(token, title_canonical, threshold) and token not in hits:
            hits.append(token)
    return hits


def match_brand_prefix(text: str, brand_hints: tuple[str, ...] | list[str] | None) -> str:
    hints = [hint for hint in (brand_hints or ()) if str(hint).strip()]
    hints.extend(COMMON_BRANDS)
    unique = sorted({str(hint).strip() for hint in hints}, key=len, reverse=True)
    value = str(text or "")
    for hint in unique:
        if len(hint) < 2:
            continue
        match = re.match(re.escape(hint), value, flags=re.IGNORECASE)
        if not match:
            continue
        tail = value[match.end(): match.end() + 1]
        if hint[-1].isascii() and hint[-1].isalpha() and tail.isascii() and tail.isalpha():
            continue
        return match.group(0)
    return ""


def strip_size_expression(text) -> str:
    """去掉规格片段，便于提取产品词。"""
    value = _expand_size_shorthand(normalize_text(text))
    value = _VOLUME_RE.sub(" ", value)
    value = _PIECE_RE.sub(" ", value)
    value = re.sub(r"(?<![\d号#])\s*[*+/]\s*\d+\s*", " ", value)
    return re.sub(r"\s+", " ", value).strip()


_TOKEN_SYNONYMS = (
    ("洗面奶", "洁面"),
    ("洁面膏", "洁面"),
    ("洁面乳", "洁面"),
    ("洁面泡沫", "洁面"),
    ("洗面膏", "洁面"),
    ("洗颜", "洁面"),
    ("精华露", "精华"),
    ("精华液", "精华"),
    ("精萃露", "精华"),
    ("精萃", "精华"),
    ("粉底液", "粉底"),
    ("防晒乳", "防晒"),
    ("防晒霜", "防晒"),
    ("润唇膏", "润唇"),
    ("润唇霜", "润唇"),
    ("护唇霜", "润唇"),
    ("唇膜", "润唇"),
    ("唇蜜", "润唇"),
)
_TOKEN_NOISE_RE = re.compile(
    r"男士|女士|新净肤|细致|净肤|按压泵头|泵头|全新|新款|新版|老版|正装|"
    r"小样|中样|旅行装|体验装|便携装|便携|"
    r"(?<![a-z])(?:gr|px)(?![a-z])|\d+(?:\.\d+)?%|\d+\s*倍"
)


def _canonical_product_text(text) -> str:
    value = normalize_text(text)
    value = _TOKEN_NOISE_RE.sub(" ", value)
    for source, target in _TOKEN_SYNONYMS:
        value = value.replace(source, target)
    return re.sub(r"\s+", " ", value).strip()


def product_tokens(product: str, brand: str = "") -> list[str]:
    value = product
    if brand:
        value = re.sub(re.escape(normalize_text(brand)), " ", _canonical_product_text(value))
    value = strip_size_expression(value)
    value = re.sub(r"[^\w一-鿿]+", " ", value)
    raw_tokens = [token for token in value.split() if token]
    tokens: list[str] = []
    for token in raw_tokens:
        if len(token) >= 2 and not re.fullmatch(r"[a-z]{1,3}", token) and token not in tokens:
            tokens.append(token)
        # “绿宝瓶三件套带洁面”这类套装描述，拆出可独立匹配的部分；
        # 但“黑绷带”里的“带”是产品名，不能拆。
        for part in re.split(r"[含加赠送和与及+]|(?<=[套装盒])带", token):
            if (
                len(part) >= 2
                and not re.fullmatch(r"[a-z]{1,3}", part)
                and part not in tokens
            ):
                tokens.append(part)
            for suffix in (
                "三件套", "两件套", "四件套", "五件套", "件套", "套装",
                "套组", "礼盒", "小美盒",
            ):
                if part.endswith(suffix):
                    base = part[: -len(suffix)].strip("0123456789 ")
                    if len(base) >= 2 and base not in tokens:
                        tokens.append(base)
                    break
    return tokens


def build_sku_spec(
    row_index: int,
    *,
    raw_query: str,
    brand: str = "",
    product: str = "",
    spec: str = "",
    brand_hints: tuple[str, ...] | list[str] | None = None,
) -> SkuSpec:
    """把一行输入转换为 SkuSpec。

    - 有明确规格：规格进入硬闸门，严格匹配。
    - 没有规格：允许按品牌 + 产品检索，规格维度不参与裁决。
    - 套装/组合：允许检索，按套装名匹配，不锁定单一规格。
    - 品牌前的括号/符号/促销词、国柜/效期/代发说明自动去除。
    """
    display_query = clean_query_prefix(raw_query)
    search_query = clean_search_query(display_query) or display_query
    brand = clean_brand(brand)
    product = clean_product_text(product)
    spec = re.sub(r"\s+", " ", str(spec or "")).strip()

    note_list: list[str] = []
    form = parse_form(search_query)
    spec_provided = bool(spec)
    search_text = spec or search_query
    sizes = extract_sizes(search_text)
    if not sizes and spec:
        sizes = extract_sizes(product)

    if form == "set":
        # 套装本身包含多个单品，不把组合规格当错误，也不锁定单一规格。
        sizes = []
    elif (
        has_lip_category(product or search_query)
        and extract_shade(product or search_query)
    ):
        # 唇膏/口红以色号为 SKU，3.1g 这类净含量不作为硬门槛。
        sizes = []
    elif len(sizes) > 1:
        note_list.append("检测到多规格/套装，请拆成单规格行后再查")
        return SkuSpec(
            row_index=row_index,
            brand=brand,
            product=product,
            raw_query=display_query,
            search_query=search_query,
            status="INVALID",
            notes=tuple(note_list),
        )
    elif not sizes and spec_provided:
        note_list.append("规格无法解析：请写 30ml / 50g / 7ml*5片/盒；不支持无单位数字")
        return SkuSpec(
            row_index=row_index,
            brand=brand,
            product=product,
            raw_query=display_query,
            search_query=search_query,
            status="INVALID",
            notes=tuple(note_list),
        )

    if not brand:
        matched = match_brand_prefix(search_query, brand_hints)
        if matched:
            brand = matched
            if not product:
                product = search_query[len(matched):]
        elif not product:
            product = search_query

    if brand:
        for alias in brand_aliases(brand):
            product = re.sub(
                re.escape(alias), " ", product, count=1, flags=re.IGNORECASE
            )
    product = clean_product_text(strip_size_expression(product))

    if not brand:
        note_list.append("未识别品牌，按产品名匹配")
    if form == "set":
        note_list.append("套装/组合，按套装名匹配，不锁定单一规格")
    elif not sizes:
        note_list.append("未提供规格，按品牌+产品匹配；价格可能是该商品最低 SKU 价")
    if not brand and not product:
        note_list.append("缺少品牌或产品：请至少填写商品名称")
        return SkuSpec(
            row_index=row_index,
            brand="",
            product="",
            raw_query=display_query,
            search_query=search_query,
            status="INVALID",
            notes=tuple(note_list),
        )
    if brand and not product and not sizes and form != "set":
        note_list.append("缺少产品：请填写产品名（规格可以省略）")
        return SkuSpec(
            row_index=row_index,
            brand=brand,
            product="",
            raw_query=display_query,
            search_query=search_query,
            status="INVALID",
            notes=tuple(note_list),
        )

    return SkuSpec(
        row_index=row_index,
        brand=brand,
        product=product,
        brand_aliases=brand_aliases(brand),
        sizes=tuple(sizes),
        form=form or "full",
        generation=parse_generation(search_query),
        version=parse_version(search_query),
        color_scent=parse_color_scent(search_query),
        raw_query=display_query,
        search_query=search_query,
        status="OK",
        notes=tuple(note_list),
    )
