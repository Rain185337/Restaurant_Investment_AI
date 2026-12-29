"""T4 规则抽取器单测（无 LLM、无网络）：中文数字/单位、12+ 条代表性语句、纠正句、确认/拒绝。

覆盖 并行开发计划.md 第 3 节 T4「规则抽取器」验收：
无 LLM key 时，完整句 / 缺项句 / 纠正句 / 确认回复 / 风险偏好/在店程度/店型面积表达
的抽取与归一全部通过。
"""
from __future__ import annotations

import pytest

from ria.agent.extract import extract_message
from ria.agent.fields import (
    parse_amount_text,
    parse_number,
)


# ---------------------------------------------------------------------------
# 中文数字 / 单位
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("25", 25.0),
        ("二十五", 25.0),
        ("十", 10.0),
        ("十五", 15.0),
        ("两万", 20000.0),
        ("一万五", 15000.0),      # 口语省略 = 1.5 万
        ("两万五", 25000.0),
        ("三千五", 3500.0),
        ("二十五万", 250000.0),
        ("二十五万", 250000.0),
        ("一百二十", 120.0),
        ("1.5", 1.5),
        ("abc", None),
        ("", None),
    ],
)
def test_parse_number(text, expected):
    assert parse_number(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("25万", 250000.0),
        ("25 万元", 250000.0),
        ("30万左右", 300000.0),
        ("1万2", 12000.0),         # 「1万2」= 12000
        ("1万2千", 12000.0),
        ("8000", 8000.0),
        ("8000元", 8000.0),
        ("5000块钱", 5000.0),
        ("两万五", 25000.0),
        ("一万五千", 15000.0),
        ("3千", 3000.0),
        ("不知道", None),
    ],
)
def test_parse_amount_text(text, expected):
    assert parse_amount_text(text) == expected


# ---------------------------------------------------------------------------
# 12+ 条代表性中文语句
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "explicit", "inferred"),
    [
        # 1. 完整句：城市/商圈/品类/预算/面积 + 推断店型
        (
            "我想在成都春熙路开一家奶茶店，预算25万，面积40平",
            {"city": "成都", "business_district": "春熙路", "category": "奶茶",
             "budget": 250000.0, "area_sqm": 40.0},
            {"store_type": "community"},
        ),
        # 2. 明确商场店 + 品牌 + 由品牌推断品类
        (
            "打算在商场开店，加盟蜜雪冰城，预算 30 万，50 平米",
            {"store_type": "mall", "brand": "蜜雪冰城", "budget": 300000.0, "area_sqm": 50.0},
            {"category": "奶茶"},
        ),
        # 3. 缺项句（没给面积/品牌/经验）
        (
            "预算25万左右，想在社区开个咖啡店",
            {"budget": 250000.0, "store_type": "community", "category": "咖啡"},
            {},
        ),
        # 4. 街边店 + 面积 + 预算（空格与「平方米」）
        (
            "店型是街边店，面积 60 平方米，预算 20 万元",
            {"store_type": "street", "area_sqm": 60.0, "budget": 200000.0},
            {},
        ),
        # 5. 经验 / 在店程度 / 风险偏好
        (
            "我是第一次开店，打算自己看店，风险偏好保守",
            {"experience": "first_time", "involvement": "full_time",
             "risk_preference": "conservative"},
            {},
        ),
        # 6. 老手 + 托管 + 激进 + 火锅推断商场店
        (
            "之前开过3年火锅店，这次想托管经营，风险偏好激进",
            {"experience": "experienced", "involvement": "managed",
             "risk_preference": "aggressive", "category": "火锅"},
            {"store_type": "mall"},
        ),
        # 7. 城市/商圈/面积/预算/家人看店(兼职)/稳健(保守)
        (
            "在重庆观音桥开火锅店，面积80平，预算50万，家人看店，稳健",
            {"city": "重庆", "business_district": "观音桥", "category": "火锅",
             "area_sqm": 80.0, "budget": 500000.0, "involvement": "part_time",
             "risk_preference": "conservative"},
            {"store_type": "mall"},
        ),
        # 8. 成本线索：月租金/加盟费/人均工资（含「1万2」简写）
        (
            "月租金1万2，加盟费8万，人均工资5000",
            {"monthly_rent": 12000.0, "franchise_fee": 80000.0, "average_salary": 5000.0},
            {},
        ),
        # 9. 品牌未定
        ("还没想好品牌", {"brand": "待定"}, {}),
        # 10. 自营（明确不加盟）
        ("我预算25万，不做加盟自己开店", {"budget": 250000.0, "brand": "自营"}, {}),
        # 11. 候选点位列表（不把点位名误当商圈）
        (
            "候选点位是春熙路店、太古里店",
            {"candidate_sites": ["春熙路店", "太古里店"]},
            {},
        ),
        # 12. 参考店（句内） + 我的月租金（另一句）
        (
            "参考店日客流150人，客单价18元，月租金8000。我的月租金1万",
            {
                "reference_store": {"daily_customers": 150.0, "average_order_value": 18.0,
                                    "monthly_rent": 8000.0},
                "monthly_rent": 10000.0,
            },
            {},
        ),
        # 13. 杭州湖滨 + 烘焙 + 兼职
        (
            "在杭州湖滨商圈开烘焙店，预算40万，兼职",
            {"city": "杭州", "business_district": "湖滨", "category": "烘焙",
             "budget": 400000.0, "involvement": "part_time"},
            {"store_type": "community"},
        ),
        # 14. 预算区间取先提到的下限；面积照常
        (
            "预算25到30万，面积40平",
            {"budget": 250000.0, "area_sqm": 40.0},
            {},
        ),
        # 15. 经验表达「开了3年」
        (
            "开了3年奶茶店",
            {"experience": "experienced", "category": "奶茶"},
            {"store_type": "community"},
        ),
        # 16. 人均月薪 + 招聘人数（人数不应被当成预算/面积）
        (
            "人均月薪 4500 元，招 4 个人",
            {"average_salary": 4500.0},
            {},
        ),
        # 17. 科技园商圈 + 老手 + 全职 + 稳健
        (
            "在深圳南山科技园开快餐店，预算40万，面积50平，做过5年餐饮，全职，稳健",
            {"city": "深圳", "business_district": "南山科技园", "category": "快餐",
             "budget": 400000.0, "area_sqm": 50.0, "experience": "experienced",
             "involvement": "full_time", "risk_preference": "conservative"},
            {"store_type": "community"},
        ),
        # 18. 只有缺项陈述，不应乱抽
        ("我还没想好面积", {}, {}),
    ],
)
def test_extract_representative_sentences(text, explicit, inferred):
    ex = extract_message(text)
    for fid, expected in explicit.items():
        assert ex.explicit.get(fid) == expected, f"{text!r} → {fid}: {ex.explicit.get(fid)!r} != {expected!r}"
    for fid, expected in inferred.items():
        assert ex.inferred.get(fid) == expected, f"{text!r} 推断 {fid}: {ex.inferred.get(fid)!r} != {expected!r}"
        assert fid not in ex.explicit, f"{text!r} 不应把推断值写进 explicit"
    assert not ex.corrections


def test_extracted_enums_use_contract_constants():
    """店型/经验/在店程度/风险偏好必须落在 contracts 枚举常量内。"""
    ex = extract_message("第一次开店，兼职，激进，社区店，面积30平")
    assert ex.explicit["store_type"] == "community"
    assert ex.explicit["experience"] == "first_time"
    assert ex.explicit["involvement"] == "part_time"
    assert ex.explicit["risk_preference"] == "aggressive"
    assert ex.explicit["area_sqm"] == 30.0


def test_store_type_and_category_from_brand_inference_is_not_explicit():
    ex = extract_message("想加盟瑞幸咖啡，预算50万")
    assert ex.explicit["brand"] == "瑞幸咖啡"
    assert ex.explicit["category"] == "咖啡"      # 品牌名里含「咖啡」，属明确提及
    assert "store_type" in ex.inferred and ex.inferred["store_type"] == "community"
    assert "store_type" not in ex.explicit


# ---------------------------------------------------------------------------
# 纠正句
# ---------------------------------------------------------------------------


def test_correction_with_existing_value():
    ex = extract_message("不是30万，是25万", existing_values={"budget": 300000.0})
    assert ex.corrections == {"budget": 250000.0}
    assert ex.explicit == {}


def test_correction_with_keyword():
    ex = extract_message("预算不是30万，是25万")
    assert ex.corrections == {"budget": 250000.0}


def test_correction_with_expected_field():
    ex = extract_message("不是30万，是25万", expected_field="budget")
    assert ex.corrections == {"budget": 250000.0}


def test_correction_update_verb():
    assert extract_message("预算改成28万").corrections == {"budget": 280000.0}
    assert extract_message("面积改成55平").corrections == {"area_sqm": 55.0}
    assert extract_message("加盟费调整为6万").corrections == {"franchise_fee": 60000.0}


def test_correction_enum():
    assert extract_message("店型不是商场店，是社区店").corrections == {"store_type": "community"}
    assert extract_message("不要商场店，要社区店").corrections == {"store_type": "community"}
    assert extract_message("不是首次开店，是有经验").corrections == {"experience": "experienced"}


def test_correction_area():
    assert extract_message("不是40平，是50平").corrections == {"area_sqm": 50.0}


def test_correction_does_not_leave_old_value_behind():
    ex = extract_message("预算不是30万，是25万")
    assert "budget" not in ex.explicit
    assert ex.corrections["budget"] == 250000.0


# ---------------------------------------------------------------------------
# 确认 / 拒绝 / 默认
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["确认", "对", "没问题", "好的", "可以", "是的", "确认一下", "对的，谢谢"])
def test_confirm_replies(text):
    ex = extract_message(text)
    assert ex.confirm is True
    assert ex.reject is False
    assert not ex.has_values


@pytest.mark.parametrize("text", ["不对", "不行", "取消", "算了", "拒绝", "不要", "重新填", "不对，重来"])
def test_reject_replies(text):
    ex = extract_message(text)
    assert ex.reject is True
    assert ex.confirm is False


@pytest.mark.parametrize("text", ["确认店型", "店型确认", "店型是对的"])
def test_confirm_with_named_field(text):
    ex = extract_message(text)
    assert ex.confirm is True
    assert ex.confirm_targets == ["store_type"]


def test_confirm_with_new_values_targets_all_pending():
    """「确认，预算25万」带新内容 → 不把字段名当确认目标（确认全部待确认项）。"""
    ex = extract_message("确认，预算25万")
    assert ex.confirm is True
    assert ex.confirm_targets == []
    assert ex.explicit["budget"] == 250000.0


@pytest.mark.parametrize("text", ["默认", "用默认", "按默认", "就按默认", "都可以"])
def test_use_default_replies(text):
    ex = extract_message(text)
    assert ex.use_default is True
    assert not ex.confirm and not ex.reject


def test_correction_sentence_is_not_treated_as_reject():
    ex = extract_message("不是30万，是25万", existing_values={"budget": 300000.0})
    assert ex.reject is False
    assert ex.confirm is False


# ---------------------------------------------------------------------------
# 短回答按「上一轮追问字段」归一
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected_field", "value"),
    [
        ("25万", "budget", 250000.0),
        ("8000", "monthly_rent", 8000.0),
        ("40", "area_sqm", 40.0),
        ("商场店", "store_type", "mall"),
        ("有经验", "experience", "experienced"),
        ("托管", "involvement", "managed"),
        ("保守", "risk_preference", "conservative"),
        ("春熙路", "business_district", "春熙路"),
        ("成都", "city", "成都"),
        ("奶茶", "category", "奶茶"),
        ("二叔茶铺", "brand", "二叔茶铺"),
    ],
)
def test_short_answer_uses_expected_field(text, expected_field, value):
    ex = extract_message(text, expected_field=expected_field)
    assert ex.explicit.get(expected_field) == value


def test_short_answer_negative_brand():
    ex = extract_message("还没想好", expected_field="brand")
    assert ex.explicit == {"brand": "待定"}


def test_short_answer_confirm_is_not_coerced_to_value():
    """「确认」不是某个字段的取值，不能被当成期望字段的短回答。"""
    ex = extract_message("确认", expected_field="city")
    assert ex.confirm is True
    assert ex.explicit == {}


# ---------------------------------------------------------------------------
# D2 修复回归：赛题演示原句 / 风险偏好自然表达与否定式 / 家人看店
# ---------------------------------------------------------------------------

DEMO_SENTENCE = (
    "我想在成都春熙路开一家 40㎡ 的奶茶加盟店，预算 30 万，第一次开店，"
    "我自己看店，不想冒太大风险"
)


def test_demo_sentence_full_extraction():
    """赛题演示脚本原句：8 类信息全部抽出，店型为待确认推断，不误抽品牌。"""
    ex = extract_message(DEMO_SENTENCE)
    assert ex.explicit["city"] == "成都"
    assert ex.explicit["business_district"] == "春熙路"
    assert ex.explicit["category"] == "奶茶"
    assert ex.explicit["area_sqm"] == 40.0
    assert ex.explicit["budget"] == 300000.0
    assert ex.explicit["experience"] == "first_time"
    assert ex.explicit["involvement"] == "full_time"
    assert ex.explicit["risk_preference"] == "conservative"
    assert ex.inferred.get("store_type") == "community"
    assert "store_type" not in ex.explicit
    assert "brand" not in ex.explicit       # 「奶茶加盟店」不是品牌
    assert ex.confirm is False and ex.reject is False
    assert not ex.corrections


@pytest.mark.parametrize(
    "phrase",
    [
        "不想冒太大风险", "不想冒风险", "不想太大风险", "不敢冒太大风险", "不愿冒风险",
        "怕风险", "担心风险", "风险小一点", "风险低一点", "低风险", "稳妥一点", "稳一点",
        "求稳", "我比较保守", "保守一点", "稳健",
    ],
)
def test_risk_conservative_phrases(phrase):
    assert extract_message(phrase).explicit["risk_preference"] == "conservative"


@pytest.mark.parametrize(
    "phrase",
    [
        "愿意冒点险", "能接受风险", "可以承受一定风险", "想激进一点", "激进一点",
        "追求高回报", "高风险高收益", "想搏一把", "进取一点",
    ],
)
def test_risk_aggressive_phrases(phrase):
    assert extract_message(phrase).explicit["risk_preference"] == "aggressive"


@pytest.mark.parametrize(
    ("phrase", "forbidden"),
    [
        ("不想激进", "aggressive"),
        ("别太激进", "aggressive"),
        ("不要太激进", "aggressive"),
        ("不想冒太大风险", "aggressive"),
        ("不想保守", "conservative"),
        ("不想稳健", "conservative"),
        ("别太保守", "conservative"),
    ],
)
def test_risk_negation_not_misjudged(phrase, forbidden):
    ex = extract_message(phrase)
    assert ex.explicit.get("risk_preference") != forbidden
    assert ex.explicit.get("risk_preference") in ("conservative", "balanced", "aggressive")
    assert ex.confirm is False and ex.reject is False


def test_risk_negation_orientation_and_positive_priority():
    assert extract_message("不想激进").explicit["risk_preference"] == "conservative"
    assert extract_message("不想保守").explicit["risk_preference"] == "balanced"
    # 否定与明确正向同时出现：正向表达优先
    ex = extract_message("不想保守，想激进一点")
    assert ex.explicit["risk_preference"] == "aggressive"


@pytest.mark.parametrize(
    "phrase",
    [
        "家人帮我看店", "家人看店", "家人帮忙看店", "老婆看店", "太太看店", "父母看店",
        "家人帮忙盯店", "家人帮我守店", "我兼职管店", "下班后看店", "周末看店",
    ],
)
def test_involvement_part_time_phrases(phrase):
    assert extract_message(phrase).explicit["involvement"] == "part_time"


@pytest.mark.parametrize(
    "phrase",
    ["我自己看店", "自己看店", "全职看店", "本人看店", "自己经营", "辞职开店"],
)
def test_involvement_full_time_phrases(phrase):
    assert extract_message(phrase).explicit["involvement"] == "full_time"


@pytest.mark.parametrize(
    "phrase",
    ["托管经营", "交给托管", "请人管理", "纯投资不管店", "不参与经营"],
)
def test_involvement_managed_phrases(phrase):
    assert extract_message(phrase).explicit["involvement"] == "managed"


def test_new_phrases_do_not_trigger_confirm_or_reject():
    """新增自然表达不得被误判为确认/拒绝/纠正。"""
    for phrase in ["不想冒太大风险", "家人帮我看店", "不想激进", "不想保守", "风险小一点"]:
        ex = extract_message(phrase)
        assert ex.confirm is False and ex.reject is False and not ex.corrections

    # 同一句里既有新增表达又有确认 / 纠正，仍各自正确识别
    ex_confirm = extract_message("家人帮我看店，确认")
    assert ex_confirm.explicit["involvement"] == "part_time"
    assert ex_confirm.confirm is True
    assert ex_confirm.reject is False

    ex_fix = extract_message("风险不是保守，是激进")
    assert ex_fix.corrections == {"risk_preference": "aggressive"}
    assert ex_fix.confirm is False and ex_fix.reject is False
