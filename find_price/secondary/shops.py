"""店铺归类：只保留一个接受口径「二级市场」，其余全部排除。"""

from __future__ import annotations

from .spec_extract import normalize_text

SECONDARY = "SECONDARY"
EXCLUDED_PLATFORM = "EXCLUDED_PLATFORM"
EXCLUDED_AUTH = "EXCLUDED_AUTH"
EXCLUDED_B2B = "EXCLUDED_B2B"
EMPTY = "EMPTY"

STAGE_LABELS = {
    EXCLUDED_PLATFORM: "平台/官方/旗舰",
    EXCLUDED_AUTH: "专营/专卖/专柜/授权",
    EXCLUDED_B2B: "批发/供应链",
    EMPTY: "空店名",
}


def classify_shop(shop: str, settings: dict) -> dict:
    name = normalize_text(shop)
    if not name:
        return {
            "code": EMPTY,
            "label": "排除",
            "stage": STAGE_LABELS[EMPTY],
            "hit": "",
        }

    for key, code in (
        ("shop_exclude_platform", EXCLUDED_PLATFORM),
        ("shop_exclude_auth", EXCLUDED_AUTH),
        ("shop_exclude_b2b", EXCLUDED_B2B),
    ):
        for word in settings.get(key) or []:
            word_norm = normalize_text(word)
            if word_norm and word_norm in name:
                return {
                    "code": code,
                    "label": "排除",
                    "stage": STAGE_LABELS[code],
                    "hit": str(word),
                }

    return {
        "code": SECONDARY,
        "label": "二级市场",
        "stage": "",
        "hit": "",
    }
