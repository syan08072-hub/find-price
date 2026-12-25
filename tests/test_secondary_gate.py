from find_price.secondary.gate import gate_item
from find_price.secondary.spec_extract import build_sku_spec, extract_sizes

KNOWN_BRANDS = [
    "兰蔻", "lancome", "olay", "玉兰油", "isntree", "赫莲娜", "古驰", "阿玛尼",
    "迪奥", "海蓝之谜", "馥蕾诗", "碧欧泉", "cpb", "肌肤之钥", "elegance",
    "奥尔滨", "修丽可",
]
REJECT_WORDS = ["二手", "临期", "空瓶", "空盒", "分装", "定金", "预售"]


def run_gate(query: str, title: str, *, allow_sample: bool = False):
    spec = build_sku_spec(0, raw_query=query)
    assert spec.status == "OK"
    return gate_item(
        spec,
        title,
        known_brands=KNOWN_BRANDS,
        title_reject=REJECT_WORDS,
        allow_sample=allow_sample,
    )


def test_sample_size_mismatch_is_reject():
    result = run_gate(
        "OLAY 超红瓶面霜 50g 第五代 正装",
        "OLAY玉兰油第五代超红瓶面霜17g中小样 紧致保湿",
    )
    assert result.verdict == "REJECT"
    failed = result.failed_dimensions()
    assert "净含量" in failed
    assert "形态" in failed


def test_different_product_line_is_reject():
    result = run_gate(
        "OLAY 超红瓶面霜 50g",
        "OLAY玉兰油多效修护霜14g小样",
    )
    assert result.verdict == "REJECT"


def test_category_conflict_is_reject():
    result = run_gate(
        "OLAY 超红瓶面霜 50g",
        "Olay 玉兰油第五代超红瓶洁面霜 洗面奶",
    )
    assert result.verdict == "REJECT"
    assert "型号/产品" in result.failed_dimensions()


def test_exact_standard_product_passes():
    result = run_gate(
        "ISNTREE 玻尿酸爽肤水 300ml",
        "isntree超低分子玻尿酸爽肤水300ml/瓶",
    )
    assert result.verdict == "PASS"


def test_missing_size_is_unconfirmed():
    result = run_gate(
        "ISNTREE 艾草鼻贴 7ml*5片/盒",
        "【韩国直邮】isntree艾草鼻贴 清洁毛孔",
    )
    assert result.verdict == "UNCONFIRMED"
    assert "净含量" in result.unknown_dimensions()


def test_piece_channel_and_pack_count_pass():
    result = run_gate(
        "ISNTREE 海苔棉片 70片*2罐",
        "【自播专享-2罐】isntree海苔棉片200ml(70片)/罐",
    )
    assert result.verdict == "PASS"


def test_multi_spec_title_is_unconfirmed():
    result = run_gate(
        "OLAY 超红瓶水 50ml",
        "OLAY超红瓶水乳小美盒（50ml+35ml）",
    )
    assert result.verdict == "UNCONFIRMED"


def test_one_sided_version_is_unconfirmed():
    result = run_gate(
        "OLAY 超红瓶面霜 50g 轻润版",
        "专柜现货olay第五代超红瓶面霜滋润轻润",
    )
    assert result.verdict == "UNCONFIRMED"


def test_title_reject_word_wins():
    result = run_gate(
        "OLAY 超红瓶面霜 50g",
        "OLAY 超红瓶面霜 50g 临期特价",
    )
    assert result.verdict == "REJECT"
    assert result.dimensions[0].name == "标题硬排除"


def test_lip_shade_and_product_name_pass():
    result = run_gate("古驰口红505哑光", "古驰口红505 哑光丝绒")
    assert result.verdict == "PASS"


def test_lip_wrong_shade_is_reject():
    result = run_gate("古驰口红505哑光", "古驰口红208 哑光丝绒")
    assert result.verdict == "REJECT"
    assert "色号" in result.failed_dimensions()


def test_foundation_shade_match_pass():
    result = run_gate(
        "阿玛尼无瑕持妆粉底液2号 权利",
        "阿玛尼无瑕持妆粉底液2号 红标",
    )
    assert result.verdict == "PASS"


def test_multi_sku_title_query_smallest_pass():
    result = run_gate(
        "修丽可 色修精华 15ml",
        "修丽可 色修精华 15ml+30ml",
    )
    assert result.verdict == "PASS"


def test_multi_sku_title_query_not_smallest_unconfirmed():
    result = run_gate(
        "修丽可 色修精华 30ml",
        "修丽可 色修精华 15ml+30ml",
    )
    assert result.verdict == "UNCONFIRMED"


def test_shorthand_multi_size_large_query_unconfirmed():
    sizes = extract_sizes("海蓝之谜经典面霜30/60/100ml修护抗皱")
    assert [(size.value, size.unit) for size in sizes] == [
        (30.0, "ml"),
        (60.0, "ml"),
        (100.0, "ml"),
    ]
    result = run_gate(
        "海蓝之谜 经典面霜 100ml",
        "海蓝之谜经典面霜30/60/100ml修护抗皱",
    )
    assert result.verdict == "UNCONFIRMED"
    assert "净含量" in result.unknown_dimensions()


def test_shorthand_multi_size_smallest_query_pass():
    result = run_gate(
        "海蓝之谜 经典面霜 30ml",
        "海蓝之谜经典面霜30/60/100ml修护抗皱",
    )
    assert result.verdict == "PASS"


def test_brand_missing_is_unconfirmed():
    result = run_gate(
        "海蓝之谜 润唇霜（唇膜）9g",
        "薄荷玫瑰润唇霜9g 去死皮淡化唇纹口红打底保湿修护唇膜",
    )
    assert result.verdict == "UNCONFIRMED"
    assert "品牌" in result.unknown_dimensions()


def test_lip_care_synonym_and_brand_match_pass():
    result = run_gate(
        "海蓝之谜 润唇霜（唇膜）9g",
        "蓝象推荐 LA MER海蓝之谜腊梅修护唇膏唇蜜唇膜护唇霜润唇膏9g",
    )
    assert result.verdict == "PASS"


def test_lip_care_la_mer_alias_pass():
    result = run_gate(
        "海蓝之谜 润唇霜（唇膜）9g",
        "LAMER/海蓝之谜修护唇霜9g润唇膏",
    )
    assert result.verdict == "PASS"


def test_set_name_match_pass():
    result = run_gate(
        "赫莲娜绿宝瓶三件套带洁面 新版（28年5月效期）",
        "赫莲娜绿宝瓶套装",
    )
    assert result.verdict == "PASS"


def test_traditional_chinese_title_pass():
    result = run_gate(
        "赫莲娜黑绷带50ml活颜修护夜霜",
        "HR赫蓮娜黑繃帶面霜50ml活顏修護夜霜",
    )
    assert result.verdict == "PASS"


def test_fuzzy_inserted_word_product_pass():
    result = run_gate(
        "赫莲娜至美琉光恒采精萃露（小露珠200ml）",
        "赫莲娜至美琉光恒采高光精萃露200ml小露珠",
    )
    assert result.verdict == "PASS"


def test_core_series_alias_pass():
    result = run_gate(
        "赫莲娜悦活强韧青春精华露（绿宝瓶精华）100ml",
        "赫莲娜绿宝瓶精华100ml",
    )
    assert result.verdict == "PASS"


def test_powder_shade_mismatch_is_reject():
    result = run_gate(
        "elegance奥尔滨E大饼4号家庭",
        "奥尔滨定妆蜜粉饼elegance雅莉格丝e大饼便携 27g家庭装8号/1号",
    )
    assert result.verdict == "REJECT"
    assert "色号" in result.failed_dimensions()


def test_lip_gift_set_with_query_shade_pass():
    result = run_gate(
        "阿玛尼红管丝绒唇釉206#红管",
        "阿玛尼红管唇釉206礼盒装",
    )
    assert result.verdict == "PASS"


def test_cleanser_synonym_pass():
    result = run_gate(
        "CPB肌肤之钥洁面清爽125ml（国柜）",
        "CPB肌肤之钥洗面奶清爽泡沫洁面125ml",
    )
    assert result.verdict == "PASS"


def test_other_brand_is_reject():
    result = run_gate(
        "赫莲娜黑绷带50ml活颜修护夜霜",
        "海蓝之谜精华面霜50ml",
    )
    assert result.verdict == "REJECT"
    assert "品牌" in result.failed_dimensions()


def test_missing_shade_title_passes_for_full_size():
    result = run_gate("古驰口红505哑光", "Gucci古驰口红 3.5g")
    assert result.verdict == "PASS"


def test_missing_shade_title_with_small_size_is_reject():
    result = run_gate("古驰口红505哑光", "Gucci古驰口红 1.5g")
    assert result.verdict == "REJECT"
    assert "形态" in result.failed_dimensions()


def test_missing_shade_title_with_sample_word_is_reject():
    result = run_gate("古驰口红505哑光", "Gucci古驰口红505 1.5g小样")
    assert result.verdict == "REJECT"
    assert "形态" in result.failed_dimensions()


def test_powder_missing_shade_family_title_passes():
    result = run_gate(
        "elegance奥尔滨E大饼4号家庭",
        "Elegance雅莉格丝E大饼家庭装27g",
    )
    assert result.verdict == "PASS"


def test_powder_family_query_rejects_portable_title():
    result = run_gate(
        "elegance奥尔滨E大饼4号家庭",
        "Elegance雅莉格丝E大饼便携装8.8g",
    )
    assert result.verdict == "REJECT"
    assert "包装形态" in result.failed_dimensions()


def test_powder_portable_query_passes_portable_title():
    result = run_gate(
        "elegance奥尔滨E大饼1号 便携",
        "Elegance雅莉格丝E大饼便携装8.8g",
    )
    assert result.verdict == "PASS"


def test_foundation_small_size_is_reject_for_full_query():
    result = run_gate(
        "阿玛尼无瑕持妆粉底液3号 权利",
        "阿玛尼权利粉底液5ml",
    )
    assert result.verdict == "REJECT"
    assert "形态" in result.failed_dimensions()


def test_size_less_sample_query_is_treated_as_full():
    result = run_gate("古驰口红505 小样", "Gucci古驰口红505 1.5g小样")
    assert result.verdict == "REJECT"
    assert "形态" in result.failed_dimensions()


def test_small_perfume_spec_allows_sample_title():
    result = run_gate("迪奥 真我香水 1.5ml", "迪奥真我香水1.5ml小样")
    assert result.verdict == "PASS"


def test_small_perfume_spec_rejects_size_mismatch():
    result = run_gate("迪奥 真我香水 1.5ml", "迪奥真我香水5ml小样")
    assert result.verdict == "REJECT"
    assert "净含量" in result.failed_dimensions()


def test_full_perfume_spec_rejects_sample_title():
    result = run_gate("迪奥 真我香水 50ml", "迪奥真我香水1.5ml小样")
    assert result.verdict == "REJECT"


def test_sample_scope_no_spec_allows_sample_title():
    result = run_gate(
        "海蓝之谜 润唇霜（唇膜）",
        "海蓝之谜润唇霜5g小样",
        allow_sample=True,
    )
    assert result.verdict == "PASS"


def test_normal_scope_no_spec_rejects_sample_title():
    result = run_gate(
        "海蓝之谜 润唇霜（唇膜）",
        "海蓝之谜润唇霜5g小样",
    )
    assert result.verdict == "REJECT"
    assert "形态" in result.failed_dimensions()


def test_sample_scope_still_requires_matching_size():
    result = run_gate(
        "海蓝之谜 润唇霜 9g",
        "海蓝之谜润唇霜5g小样",
        allow_sample=True,
    )
    assert result.verdict == "REJECT"
    assert "净含量" in result.failed_dimensions()


def test_sample_scope_allows_matching_size_sample():
    result = run_gate(
        "海蓝之谜 润唇霜 9g",
        "海蓝之谜润唇霜9g小样",
        allow_sample=True,
    )
    assert result.verdict == "PASS"


def test_sample_scope_allows_matching_full_size_title():
    result = run_gate(
        "海蓝之谜 润唇霜 9g",
        "海蓝之谜润唇霜9g",
        allow_sample=True,
    )
    assert result.verdict == "PASS"


def test_no_spec_perfume_small_title_is_reject():
    result = run_gate("迪奥 真我香水", "迪奥真我香水1.5ml")
    assert result.verdict == "REJECT"
    assert "形态" in result.failed_dimensions()


def test_no_spec_perfume_full_size_passes():
    result = run_gate("迪奥 真我香水", "迪奥真我香水50ml")
    assert result.verdict == "PASS"


def test_small_toner_spec_allows_travel_title():
    result = run_gate("赫莲娜新肌水30ml", "HR赫莲娜新肌水30ml旅行装")
    assert result.verdict == "PASS"


def test_no_spec_toner_small_title_is_reject():
    result = run_gate("赫莲娜 新肌水", "赫莲娜新肌水30ml")
    assert result.verdict == "REJECT"
    assert "形态" in result.failed_dimensions()


def test_size_less_sample_query_rejects_small_title():
    result = run_gate("迪奥 真我香水 小样", "迪奥真我香水1.5ml")
    assert result.verdict == "REJECT"
    assert "形态" in result.failed_dimensions()


def test_no_spec_e_big_cake_sample_is_reject():
    result = run_gate(
        "elegance 奥尔滨 E大饼 便携装 1号",
        "e大饼小样elegance粉饼雅莉格丝蜜粉便携装定妆试用装自然养肤1g",
    )
    assert result.verdict == "REJECT"
    assert "形态" in result.failed_dimensions()


def test_no_spec_e_big_cake_empty_case_is_reject():
    result = run_gate(
        "elegance 奥尔滨 E大饼 便携装 1号",
        "e大饼小样elegance粉饼雅莉格丝蜜粉便携空盒正品试色试用装04/01",
    )
    assert result.verdict == "REJECT"
    assert result.dimensions[0].name == "标题硬排除"


def test_no_spec_portable_with_sample_word_is_reject():
    result = run_gate(
        "elegance奥尔滨E大饼1号 便携",
        "Elegance雅莉格丝E大饼便携装8.8g小样",
    )
    assert result.verdict == "REJECT"
    assert "形态" in result.failed_dimensions()


def test_no_spec_portable_full_size_still_passes():
    result = run_gate(
        "elegance 奥尔滨 E大饼 便携装 1号",
        "Elegance雅莉格丝E大饼便携装8.8g",
    )
    assert result.verdict == "PASS"


def test_water_product_name_recognized_for_sample_size():
    result = run_gate("兰蔻粉水", "兰蔻粉水30ml")
    assert result.verdict == "REJECT"
    assert "形态" in result.failed_dimensions()


def test_small_water_spec_allows_sample_title():
    result = run_gate("兰蔻粉水30ml", "兰蔻粉水30ml小样")
    assert result.verdict == "PASS"


def test_small_cleanser_spec_allows_sample_title():
    result = run_gate(
        "迪奥 睡莲洁面 5ml",
        "Dior/迪奥2025全新睡莲洁面小样5ml舒缓保湿绵密泡沫亲肤洗面奶",
    )
    assert result.verdict == "PASS"


def test_small_cleanser_spec_rejects_size_mismatch():
    result = run_gate("迪奥 睡莲洁面 5ml", "迪奥睡莲洁面小样20ml")
    assert result.verdict == "REJECT"
    assert "净含量" in result.failed_dimensions()


def test_full_cleanser_spec_rejects_sample_title():
    result = run_gate("迪奥 睡莲洁面 125ml", "迪奥睡莲洁面小样5ml")
    assert result.verdict == "REJECT"
    assert "形态" in result.failed_dimensions()


def test_small_serum_spec_allows_sample_title():
    result = run_gate("修丽可 色修精华 15ml", "修丽可色修精华15ml小样")
    assert result.verdict == "PASS"


def test_fragrance_query_rejects_hand_cream():
    result = run_gate("香奈儿 香水", "香奈儿五号香水护手霜")
    assert result.verdict == "REJECT"
    assert "型号/产品" in result.failed_dimensions()


def test_fragrance_query_rejects_body_lotion():
    result = run_gate("迪奥 香水", "迪奥真我香水身体乳")
    assert result.verdict == "REJECT"
    assert "型号/产品" in result.failed_dimensions()


def test_fragrance_query_allows_gift_set_with_hand_cream():
    result = run_gate("迪奥 香水", "迪奥真我香水+护手霜礼盒")
    assert result.verdict != "REJECT"


def test_hand_cream_query_rejects_fragrance_title():
    result = run_gate("迪奥 护手霜", "迪奥真我香氛")
    assert result.verdict == "REJECT"
    assert "型号/产品" in result.failed_dimensions()


def test_hand_cream_query_matches_hand_cream():
    result = run_gate("迪奥 护手霜 50ml", "迪奥真我香氛护手霜50ml")
    assert result.verdict == "PASS"


def test_marketing_word_quanxin_does_not_block_product_match():
    result = run_gate(
        "赫莲娜 全新黑绷带面霜 5ml",
        "HR/赫莲娜黑绷带面霜5ml 50px玻色因50% 晚霜紧致 顺丰包邮",
    )
    assert result.verdict == "PASS"


def test_marketing_word_quanxin_matches_sample_title():
    result = run_gate(
        "赫莲娜 全新黑绷带面霜 5ml",
        "新版 HR赫莲娜活颜至浓修护晚霜5ml 小样 50%玻色因黑绷带面霜专柜",
    )
    assert result.verdict == "PASS"
