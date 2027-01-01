"""23 项验收矩阵（可自动化部分）：逐项对应一个或多个 `test_itemNN_*` 用例。

覆盖清单项：7、8、10、11、12、13、14、15、16、17、18、19、20、21、22、23、24、29。
其余项见：
- 25（文档一致性）→ `tests/acceptance/test_acceptance_docs.py`
- 26（依赖与可复现启动）→ `tests/acceptance/test_acceptance_docs.py`
- 27（自动化测试与验收报告）→ `tests/acceptance/test_acceptance_docs.py`
- 28（中文界面与中文报告）→ `tests/acceptance/test_acceptance_ui.py`
- 30（凭证与密钥安全）→ `tests/acceptance/test_acceptance_security.py`
- 基线 7 项（1/2/3/4/5/6/9）→ `tests/acceptance/test_baseline_regression.py`
"""
from __future__ import annotations

import copy
import math
import re
import subprocess
import sys
from pathlib import Path

import pytest

from ria.agent.dialogue import (
    confirm_fields,
    handle_message,
    new_state,
    next_question,
    suggest_defaults,
)
from ria.agent.extract import extract_message
from ria.calc import compute, make_legacy_params
from ria.contracts import (
    CostParams,
    RiaUnavailableError,
    RiaValidationError,
    SiteSnapshot,
    UserProfile,
)
from ria.location import (
    LocationProvider,
    code_summary,
    get_provider,
    resolve_codes,
    site_geometry,
    validate_month,
    validate_radius_km,
    validate_wkt,
)
from ria.plans.service import PlanService
from ria.report.advice import DISCLAIMER, FORBIDDEN_ABSOLUTE_WORDS
from ria.report.builder import build_report
from ria.report.risks import evaluate_risks
from ria.report.rules import apply_profile_rules
from ria.revenue import estimate
from ria.revenue.benchmarks import CATEGORY_BENCHMARKS
from ria.scenarios import build_plan_draft, get_template, list_templates
from tests.acceptance.helpers import DEMO_SENTENCE, chain, profile_for, snapshot_with

ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# 7. 参数敏感性分析（自适应档位 + 龙卷风排序）
# ---------------------------------------------------------------------------


def test_item07_sensitivity_adaptive_tiers_and_tornado():
    calc150 = compute(make_legacy_params())
    by_factor = {}
    for point in calc150.sensitivity:
        by_factor.setdefault(point.factor, []).append(point)
    assert set(by_factor) >= {
        "daily_customers",
        "average_order_value",
        "monthly_rent",
        "material_cost_ratio",
        "initial_investment",
    }
    daily150 = sorted(by_factor["daily_customers"], key=lambda p: p.value)
    assert [round(p.value, 4) for p in daily150] == [90.0, 120.0, 150.0, 180.0, 210.0]
    assert sum(1 for p in daily150 if p.is_base) == 1
    base_point = next(p for p in daily150 if p.is_base)
    assert base_point.value == pytest.approx(150.0)
    assert base_point.monthly_net_profit == pytest.approx(17150, abs=1e-6)

    # 基准 500 人/日 → 档位整体上移（自适应而非写死 80–200）
    data = make_legacy_params().to_dict()
    data["daily_customers"] = 500.0
    calc500 = compute(data)
    daily500 = sorted(
        (p for p in calc500.sensitivity if p.factor == "daily_customers"), key=lambda p: p.value
    )
    assert [p.value for p in daily500] == [300.0, 400.0, 500.0, 600.0, 700.0]

    # 龙卷风：按 swing 降序，覆盖 5 因子，标注目标指标
    swings = [item.swing for item in calc150.tornado]
    assert len(calc150.tornado) == 5
    assert swings == sorted(swings, reverse=True)
    assert {item.factor for item in calc150.tornado} == set(by_factor)
    assert any(item.target_metric == "payback_months" for item in calc150.tornado)
    assert sum(1 for item in calc150.tornado if item.target_metric == "monthly_net_profit") >= 4


# ---------------------------------------------------------------------------
# 8. 参数校验与边界（中文错误）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "keyword"),
    [
        ({"store_area": 0}, "面积必须大于 0"),
        ({"average_order_value": 0}, "客单价必须大于 0"),
        ({"employees": 3.5}, "非负整数"),
        ({"material_cost_ratio": 0}, "食材成本率"),
        ({"tax_rate": 1.0}, "税费及附加率"),
        ({"platform_commission_rate": 1.0}, "平台佣金率"),
        ({"monthly_rent": -1}, "不能为负数"),
        ({"budget": -100}, "预算不能为负数"),
        ({"operating_days_per_month": 32}, "营业天数"),
        ({"deposit_months": 1.5}, "非负整数"),
        ({"daily_customers": -5}, "日客流不能为负数"),
    ],
)
def test_item08_validation_rejects_invalid_params_with_chinese_messages(overrides, keyword):
    data = make_legacy_params().to_dict()
    data.update(overrides)
    with pytest.raises(RiaValidationError) as exc_info:
        compute(data)
    message = str(exc_info.value)
    assert keyword in message, f"中文错误缺少关键字：{message}"
    assert re.search(r"[\u4e00-\u9fff]", message)


def test_item08_validation_rejects_bad_level_and_range_with_chinese_messages():
    with pytest.raises(RiaValidationError) as exc_info:
        compute(make_legacy_params(), level="middle")
    assert "档位不合法" in str(exc_info.value)

    bad_inputs = {
        "daily_customers": {"low": 200.0, "base": 150.0, "high": 180.0},
        "average_order_value": {"low": 16.0, "base": 18.0, "high": 20.0},
        "monthly_revenue": {"low": 57600.0, "base": 81000.0, "high": 108000.0},
    }
    with pytest.raises(RiaValidationError) as range_exc:
        compute(make_legacy_params(), revenue_inputs=bad_inputs)
    assert "区间非法" in str(range_exc.value)
    assert "日客流" in str(range_exc.value)


# ---------------------------------------------------------------------------
# 10. 自然语言收集 8 类信息（12+ 条中文语句）
# ---------------------------------------------------------------------------

UTTERANCES = [
    ("我想在成都春熙路开一家奶茶店，预算25万，面积40平",
     {"city": "成都", "business_district": "春熙路", "category": "奶茶", "budget": 250000.0, "area_sqm": 40.0}),
    ("打算在商场开店，加盟蜜雪冰城，预算 30 万，50 平米",
     {"store_type": "mall", "brand": "蜜雪冰城", "budget": 300000.0, "area_sqm": 50.0}),
    ("预算25万左右，想在社区开个咖啡店",
     {"budget": 250000.0, "store_type": "community", "category": "咖啡"}),
    ("店型是街边店，面积 60 平方米，预算 20 万元",
     {"store_type": "street", "area_sqm": 60.0, "budget": 200000.0}),
    ("我是第一次开店，打算自己看店，风险偏好保守",
     {"experience": "first_time", "involvement": "full_time", "risk_preference": "conservative"}),
    ("之前开过3年火锅店，这次想托管经营，风险偏好激进",
     {"experience": "experienced", "involvement": "managed", "risk_preference": "aggressive", "category": "火锅"}),
    ("在重庆观音桥开火锅店，面积80平，预算50万，家人看店，稳健",
     {"city": "重庆", "business_district": "观音桥", "category": "火锅", "area_sqm": 80.0,
      "budget": 500000.0, "involvement": "part_time", "risk_preference": "conservative"}),
    ("月租金1万2，加盟费8万，人均工资5000",
     {"monthly_rent": 12000.0, "franchise_fee": 80000.0, "average_salary": 5000.0}),
    ("还没想好品牌", {"brand": "待定"}),
    ("候选点位是春熙路店、太古里店", {"candidate_sites": ["春熙路店", "太古里店"]}),
    ("预算25到30万，面积40平", {"budget": 250000.0, "area_sqm": 40.0}),
    ("在杭州湖滨商圈开烘焙店，预算40万，兼职",
     {"city": "杭州", "business_district": "湖滨", "category": "烘焙", "budget": 400000.0, "involvement": "part_time"}),
    ("开了3年奶茶店", {"experience": "experienced", "category": "奶茶"}),
    ("人均月薪 4500 元，招 4 个人", {"average_salary": 4500.0}),
]


@pytest.mark.parametrize(("text", "expected"), UTTERANCES)
def test_item10_chinese_utterances_extract_fields(text, expected):
    extraction = extract_message(text)
    for field_id, value in expected.items():
        assert extraction.explicit.get(field_id) == value, (
            f"{text!r} → {field_id}: {extraction.explicit.get(field_id)!r} != {value!r}"
        )


def test_item10_demo_sentence_collects_eight_categories_through_dialogue():
    state = new_state()
    handle_message(state, DEMO_SENTENCE)
    values = state.slot_values()
    assert values["city"] == "成都"
    assert values["business_district"] == "春熙路"
    assert values["category"] == "奶茶"
    assert values["store_type"] == "community"  # 规则推断（待确认）
    assert values["area_sqm"] == 40.0
    assert values["budget"] == 300000.0
    assert values["experience"] == "first_time"
    assert values["involvement"] == "full_time"
    assert values["risk_preference"] == "conservative"
    # 8 类信息（城市/商圈/品类/店型/面积/预算/经验/在店/风险）至少 8 项落入槽位
    assert sum(1 for key in values if values[key] not in (None, "", [])) >= 8


# ---------------------------------------------------------------------------
# 11. 多轮澄清 / 补全 / 默认建议
# ---------------------------------------------------------------------------


def test_item11_multi_turn_clarification_defaults_and_confirmation():
    state = new_state()
    first = next_question(state)
    assert first["field_id"] == "budget"
    assert "default" in first and first["default"] == 300000.0
    assert "预算" in first["question"]

    answers = ["预算 30 万", "成都", "春熙路", "奶茶", "40 平", "还没想好品牌", "首次开店", "全职", "保守"]
    asked = []
    for text in answers:
        question = next_question(state)
        assert question is not None, f"在回答 {text!r} 前不应结束追问"
        asked.append(question["field_id"])
        turn = handle_message(state, text)
        assert turn.reply and isinstance(turn.reply, str)
    assert len(asked) == len(set(asked)), "不应重复追问已填写字段"
    assert asked == [
        "budget", "city", "business_district", "category", "area_sqm",
        "brand", "experience", "involvement", "risk_preference",
    ]

    # 剩余推断项（店型）进入确认式问句（AI 建议，待确认）
    confirm_q = next_question(state)
    assert confirm_q["field_id"] == "store_type"
    assert confirm_q.get("confirm") is True
    assert confirm_q["default"] == "community"
    assert "待确认" in confirm_q["question"]
    assert "store_type" in state.pending_confirmations()
    assert "store_type" not in state.confirmed_payload()["fields"]

    handle_message(state, "确认")
    assert next_question(state) is None
    assert state.confirmed_payload()["fields"]["store_type"] == "community"

    # 默认建议：带来源、仍是待确认；确认后才进入 confirmed_payload
    state2 = new_state()
    for text in ["预算 30 万", "成都", "春熙路", "奶茶", "40 平", "还没想好品牌"]:
        handle_message(state2, text)
    suggest_defaults(state2)
    pending = state2.pending_confirmations()
    assert {"experience", "involvement", "risk_preference"} <= set(pending)
    for field_id in ("experience", "involvement", "risk_preference"):
        slot = state2.slots[field_id]
        assert slot.status == "ai_inferred_unconfirmed"
        assert slot.source is not None
        assert "默认建议" in slot.source.label
        assert field_id not in state2.confirmed_payload()["fields"]
    confirm_fields(state2, state2.pending_confirmations())
    payload = state2.confirmed_payload()
    assert payload["fields"]["experience"] == "first_time"
    assert payload["fields"]["involvement"] == "full_time"
    assert payload["fields"]["risk_preference"] == "balanced"
    assert state2.pending_confirmations() == []


# ---------------------------------------------------------------------------
# 12. AI 解读 / 通俗建议（条件式表述、最该核实项、免责声明、无保证词）
# ---------------------------------------------------------------------------


def test_item12_report_plain_language_advice_and_disclaimer(mock_data):
    profile, snapshot, params, est, outcome, calc = chain("community", mock_data)
    report = build_report(None, calc, revenue=est)
    markdown = report.markdown

    # 条件式/概率式表述（而非拍板式保证）
    assert "若月租金" in markdown or "若日客流" in markdown
    assert "可能" in markdown
    assert "由你" in markdown or "自行决定" in markdown or "决策" in markdown

    # 最值得先核实的三件事 + 免责声明
    assert "最值得先核实的三件事" in markdown
    assert len(report.verification_checklist) >= 3
    assert "不构成投资建议" in report.disclaimer and "不构成投资建议" in markdown
    assert DISCLAIMER.splitlines()[0][:20] in report.disclaimer

    # 全文无绝对化措辞
    haystack = "\n".join(
        [markdown, report.summary, report.disclaimer]
        + [item.message + item.suggestion + item.evidence for item in report.risks]
        + [rule.reason for rule in report.applied_rules]
    )
    for word in FORBIDDEN_ABSOLUTE_WORDS:
        assert word not in haystack, f"报告出现绝对化措辞：{word}"


def test_item12_report_with_comparison_has_no_forbidden_words(
    sample_version, sample_calc, sample_revenue, sample_comparison
):
    """D6 回归（已修复）：报告含方案对比时，对比表单元格（含 key_risks）也做禁用词软化。"""
    comparison = copy.deepcopy(sample_comparison)
    risk_row = next(row for row in comparison.rows if row.key == "key_risks")
    risk_row.values = [["稳赚不赔，保证收益"], ["必然盈利，绝对可靠"]]
    report = build_report(
        sample_version, sample_calc, revenue=sample_revenue, comparisons=comparison
    )
    assert report.section("comparison") is not None
    for word in FORBIDDEN_ABSOLUTE_WORDS:
        assert word not in report.markdown, f"报告含对比时出现绝对化措辞：{word}"
    # 对比表单元格仍保留信息，只是改为中性措辞
    assert "承诺收益" in report.markdown
    assert "通常盈利" in report.markdown
    assert "完全可靠" in report.markdown


# ---------------------------------------------------------------------------
# 13. 按画像调整参数与报告
# ---------------------------------------------------------------------------


def test_item13_profile_rules_adjust_params_and_report(mock_data):
    base_params = make_legacy_params()

    def apply(**profile_kw):
        values = dict(
            budget=300000.0,
            experience="first_time",
            involvement="full_time",
            risk_preference="conservative",
        )
        values.update(profile_kw)
        return apply_profile_rules(UserProfile(**values), base_params)

    newbie, veteran = apply(), apply(experience="experienced")
    assert newbie.params.ramp_months == 3
    assert veteran.params.ramp_months == 0
    assert newbie.params.ramp_start_ratio == pytest.approx(0.5)
    assert any(rule.rule == "first_time_ramp_months" for rule in newbie.rules)
    assert any(rule.rule == "experienced_streamlined" for rule in veteran.rules)

    full_time, part_time, managed = (
        apply(involvement="full_time"),
        apply(involvement="part_time"),
        apply(involvement="managed"),
    )
    assert full_time.params.monthly_manager_cost == 0.0
    assert part_time.params.monthly_manager_cost == pytest.approx(3600.0)
    assert managed.params.monthly_manager_cost == pytest.approx(6000.0)

    conservative, balanced, aggressive = (
        apply(risk_preference="conservative"),
        apply(risk_preference="balanced"),
        apply(risk_preference="aggressive"),
    )
    assert conservative.params.pessimistic_traffic_multiplier == pytest.approx(0.75)
    assert conservative.params.pessimistic_material_delta == pytest.approx(0.03)
    assert balanced.params.pessimistic_traffic_multiplier == pytest.approx(0.8)
    assert aggressive.params.pessimistic_traffic_multiplier == pytest.approx(0.8)
    assert any(rule.rule == "conservative_pessimistic_traffic" for rule in conservative.rules)
    assert any(rule.rule == "aggressive_pessimistic_display" for rule in aggressive.rules)

    all_outcomes = (newbie, veteran, full_time, part_time, managed, conservative, balanced, aggressive)
    all_rules = [rule for outcome in all_outcomes for rule in outcome.rules]
    assert all_rules
    for rule in all_rules:
        assert rule.label and rule.reason
        assert rule.source is not None
        assert rule.severity in {"info", "low", "medium", "high"}

    # R4：带 calc 的规则（界面规则表/报告）含 budget_over；不带 calc 时不产生
    calc_for_rules = compute(base_params)
    over_profile = UserProfile(
        budget=100000.0,
        experience="first_time",
        involvement="full_time",
        risk_preference="conservative",
    )
    over_outcome = apply_profile_rules(over_profile, base_params, calc=calc_for_rules)
    assert any(rule.rule == "budget_over" for rule in over_outcome.rules)
    budget_rule = next(rule for rule in over_outcome.rules if rule.rule == "budget_over")
    assert budget_rule.severity in {"medium", "high"}
    assert "预算" in (budget_rule.label + budget_rule.reason)
    within_profile = UserProfile(
        budget=400000.0,
        experience="first_time",
        involvement="full_time",
        risk_preference="conservative",
    )
    within_outcome = apply_profile_rules(within_profile, base_params, calc=calc_for_rules)
    assert not any(rule.rule == "budget_over" for rule in within_outcome.rules)

    # 报告体现画像规则（applied_rules 与 profile_adaptation 章节）；展示用规则带 calc
    profile, snapshot, _, est, outcome, calc = chain("community", mock_data)
    title_report = build_report(None, calc, revenue=est)
    assert title_report.section("profile_adaptation") is not None
    rule_names = {rule.rule for rule in outcome.rules}
    md = title_report.markdown
    assert any(rule.rule in md or rule.label in md for rule in outcome.rules)
    assert rule_names and title_report.applied_rules
    over_report = build_report(None, calc, revenue=est)
    # 报告侧规则与界面一致：带 calc 的规则集（此处预算 300,000 接近初始投入 214,500 → 不超支）
    assert not any(rule.rule == "budget_over" for rule in over_report.applied_rules)


# ---------------------------------------------------------------------------
# 14. 多方案对比
# ---------------------------------------------------------------------------


def test_item14_multi_plan_comparison(tmp_path):
    from tests.fixtures.samples import (
        sample_calc_result,
        sample_calc_result_community,
        sample_cost_params,
        sample_cost_params_community,
        sample_revenue_estimate,
        sample_snapshot_community,
        sample_snapshot_mall,
        sample_user_profile,
    )

    svc = PlanService(db_path=tmp_path / "compare.db")
    plan_mall = svc.create_plan("商场店方案A", category="奶茶", brand="示例品牌")
    plan_community = svc.create_plan("社区店方案B", category="奶茶", brand="示例品牌")
    mall_profile = sample_user_profile()
    mall_snapshot = sample_snapshot_mall()
    community_snapshot = sample_snapshot_community()
    v_mall = svc.save_version(
        plan_mall,
        label="商场店 v1",
        profile=mall_profile,
        site=mall_snapshot.site,
        snapshot=mall_snapshot,
        params=sample_cost_params(),
        revenue=sample_revenue_estimate(),
        calc=sample_calc_result(),
        confirmed=True,
    )
    v_community = svc.save_version(
        plan_community,
        label="社区店 v1",
        profile=mall_profile,
        site=community_snapshot.site,
        snapshot=community_snapshot,
        params=sample_cost_params_community(),
        revenue=sample_revenue_estimate(),
        calc=sample_calc_result_community(),
        confirmed=True,
    )

    result = svc.compare([v_mall.version_id, v_community.version_id])
    assert len(result.columns) == 2
    assert [column.version_id for column in result.columns] == [
        v_mall.version_id,
        v_community.version_id,
    ]
    assert result.baseline_index == 0
    expected_keys = [
        "initial_investment",
        "monthly_revenue_range",
        "monthly_net_profit_range",
        "payback_months",
        "break_even_daily_customers",
        "key_risks",
    ]
    assert [row.key for row in result.rows] == expected_keys
    for row in result.rows:
        assert row.kind in {"number", "range", "text", "list"}
        assert len(row.values) == 2
        if row.kind in {"number", "range"}:
            assert len(row.delta_vs_baseline) == 2
        else:
            assert row.delta_vs_baseline == []
    initial_row = result.get_row("initial_investment")
    assert initial_row.values[0] != initial_row.values[1]
    assert initial_row.delta_vs_baseline[0] == 0.0
    assert initial_row.delta_vs_baseline[1] == pytest.approx(
        initial_row.values[1] - initial_row.values[0], abs=1e-6
    )
    assert result.highlights and len(result.highlights) >= 2
    assert result.warnings and "不构成投资建议" in result.warnings[-1]

    # 显式基准列（社区店为基准）
    result_b = svc.compare([v_mall.version_id, v_community.version_id], baseline=v_community.version_id)
    assert result_b.baseline_index == 1
    initial_b = result_b.get_row("initial_investment")
    assert initial_b.delta_vs_baseline[1] == 0.0

    # 对比至少 2 个版本；缺失版本中文错误
    with pytest.raises(RiaValidationError):
        svc.compare([v_mall.version_id])
    with pytest.raises(Exception):
        svc.compare([v_mall.version_id, "missing-version"])


# ---------------------------------------------------------------------------
# 15. 保存 / 版本 / 回退 / 确认后应用
# ---------------------------------------------------------------------------


def test_item15_save_version_rollback_and_confirmed_apply(tmp_path):
    from tests.fixtures.samples import (
        sample_calc_result,
        sample_calc_result_community,
        sample_cost_params,
        sample_cost_params_community,
        sample_revenue_estimate,
        sample_snapshot_community,
        sample_snapshot_mall,
        sample_user_profile,
    )
    from ria.contracts import Assumption, Confirmation, SourceRef

    db_path = tmp_path / "plans.db"
    svc = PlanService(db_path=db_path)
    plan_id = svc.create_plan("版本管理方案", category="奶茶")
    assert svc.get_plan(plan_id)["name"] == "版本管理方案"

    confs = [Confirmation(version_id="", field_id="store_type", action="confirm", note="确认店型")]
    v1 = svc.save_version(
        plan_id,
        label="初始版本",
        profile=sample_user_profile(),
        site=sample_snapshot_mall().site,
        snapshot=sample_snapshot_mall(),
        params=sample_cost_params(),
        assumptions=[Assumption(text="示例假设", source=SourceRef.assumption("验收假设"))],
        revenue=sample_revenue_estimate(),
        calc=sample_calc_result(),
        confirmed=True,
        confirmations=confs,
        notes="v1",
    )
    v2 = svc.save_version(
        plan_id,
        label="社区店版本",
        profile=sample_user_profile(),
        site=sample_snapshot_community().site,
        snapshot=sample_snapshot_community(),
        params=sample_cost_params_community(),
        calc=sample_calc_result_community(),
        notes="v2 草稿",
    )
    assert v1.version_no == 1 and v1.status == "confirmed"
    assert v2.version_no == 2 and v2.status == "draft"

    # 未确认应用被中文拒绝，且无副作用
    with pytest.raises(RiaValidationError) as exc_info:
        svc.apply_version(v2.version_id)
    assert "尚未确认" in str(exc_info.value) and "请先确认版本后再应用" in str(exc_info.value)
    assert svc.get_version(v2.version_id).status == "draft"

    # 确认 → 应用，写审计
    confirmed = svc.confirm_version(v2.version_id)
    assert confirmed.status == "confirmed"
    applied = svc.apply_version(v2.version_id)
    assert applied.status == "applied" and applied.applied_at
    actions = [item.action for item in svc.list_confirmations(v2.version_id)]
    assert "confirm" in actions and "apply" in actions

    # 回退 = 复制旧版本成新版本（历史保留、不改写）
    rolled = svc.rollback(plan_id, v1.version_id, reason="回退到初始版本", confirmed=True)
    assert rolled.version_no == 3
    assert rolled.parent_version_id == v1.version_id
    assert rolled.status == "confirmed"
    assert rolled.calc.to_dict() == v1.calc.to_dict()
    assert "回退" in rolled.label
    assert svc.get_version(v1.version_id).status == "confirmed"
    assert svc.get_version(v2.version_id).status == "applied"
    assert [v.version_no for v in svc.list_versions(plan_id)] == [1, 2, 3]

    # 重新打开数据库（新实例）仍可读回：持久化 & 审计只追加
    reopened = PlanService(db_path=db_path)
    versions = reopened.list_versions(plan_id)
    assert [v.version_no for v in versions] == [1, 2, 3]
    assert reopened.get_version(rolled.version_id).parent_version_id == v1.version_id
    reopened_audits = reopened.list_confirmations(v2.version_id)
    assert [item.action for item in reopened_audits][-1] == "apply"


# ---------------------------------------------------------------------------
# 16. 云睿 MCP 接入（mock / 真实开关）
# ---------------------------------------------------------------------------


def test_item16_mcp_mock_and_real_switch(monkeypatch, tmp_path):
    mock_provider = get_provider("mock", use_cache=False)
    assert isinstance(mock_provider, LocationProvider)
    assert mock_provider.is_mock is True
    assert mock_provider.name == "mock"

    monkeypatch.setenv("LOCATION_PROVIDER", "mock")
    assert get_provider(use_cache=False).is_mock is True

    # 未知模式 → 中文错误
    with pytest.raises(RiaValidationError):
        get_provider("bogus")

    # 真实 MCP 在 RIA_REAL_MCP=0 时被硬关闭（绝不联网）
    monkeypatch.setenv("RIA_REAL_MCP", "0")
    mcp_provider = get_provider("mcp", use_cache=False)
    assert mcp_provider.is_mock is False
    with pytest.raises(RiaUnavailableError) as exc_info:
        mcp_provider.resolve_sites("成都春熙路", city="成都")
    message = str(exc_info.value)
    assert "关闭" in message and "mock" in message

    # 探测脚本门禁：未显式设置 RIA_REAL_MCP=1 时拒绝联网（子进程，无任何请求）
    import os

    env = {key: value for key, value in os.environ.items() if key != "RIA_REAL_MCP"}
    env["LOCATION_PROVIDER"] = "mock"
    result = subprocess.run(
        [sys.executable, "-m", "ria.location.mcp_probe"],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode != 0
    output = result.stdout + result.stderr
    assert "拒绝联网" in output and "RIA_REAL_MCP=1" in output


# ---------------------------------------------------------------------------
# 17. 地址解析、AOI/围栏、候选点、分类代码
# ---------------------------------------------------------------------------


def test_item17_address_resolution_candidates_and_codes(mock_data):
    provider = mock_data["provider"]
    # 关键词/店型打分：商场 vs 社区候选点排序
    mall_sites = provider.resolve_sites("成都商场", city="成都")
    community_sites = provider.resolve_sites("成都社区", city="成都")
    assert mall_sites[0].type == "mall"
    assert community_sites[0].type == "community"
    assert len(mall_sites) >= 2 and len(community_sites) >= 2
    for site in mall_sites + community_sites:
        assert site.is_mock is True
        assert site.source is not None and site.source.is_mock is True

    geometry = site_geometry(mall_sites[0])
    assert geometry["kind"] in {"circle", "polygon", "aoi", "point"}
    assert geometry.get("longitude") is not None and geometry.get("latitude") is not None

    # 中文品类 → 分类代码（050300 经真实只读探测实测）
    assert resolve_codes("奶茶,咖啡") == ["050700", "050500"]
    code_info = code_summary("050300")
    assert code_info["verified"] is True
    assert code_info["name"] == "快餐厅"
    assert code_summary("050700")["verified"] is False

    # 参数前置校验（中文错误）
    with pytest.raises(RiaValidationError) as month_exc:
        validate_month("2026-09")
    assert "YYYYMM" in str(month_exc.value)
    with pytest.raises(RiaValidationError) as radius_exc:
        validate_radius_km(0.05)
    assert "半径超出合法范围" in str(radius_exc.value)
    with pytest.raises(RiaValidationError) as wkt_exc:
        validate_wkt("CIRCLE(104.0 30.6, 6000)")  # 面积超 80 km² 上限
    assert "面积" in str(wkt_exc.value)
    assert validate_wkt("CIRCLE(104.0817 30.6570, 1000)") == pytest.approx(3.14159265, rel=1e-6)


# ---------------------------------------------------------------------------
# 18. 客群画像展示并进入模型（消费水平 → 客单价有限调整）
# ---------------------------------------------------------------------------


def test_item18_demographics_feed_revenue_model(mock_data):
    snapshot = mock_data["snapshots"]["mall"]
    profile = profile_for("mall")
    params = build_plan_draft("mall", profile).params
    assert {"consumption_level", "dining_consumption_level", "age_distribution", "tgi"} <= set(
        snapshot.demographics
    )

    # P0-2：真实返回的 dining_consumption_level 为价格区间桶，优先于 consumption_level 生效
    bucket_est = estimate(snapshot, profile, params)
    assert bucket_est.extra["consumption_profile_key"] == "dining_consumption_level"
    assert bucket_est.extra["consumption_tilt"] is not None
    price_fit = bucket_est.extra["price_tier_fit"]
    assert price_fit["expected_dining_spend"] is not None

    def with_consumption(high: float, low: float) -> SiteSnapshot:
        def mutate(data):
            # 移除价格区间桶画像，验证 high/low 标签分支（兼容既有口径）
            data["demographics"].pop("dining_consumption_level", None)
            data["demographics"]["consumption_level"] = {
                "high": high, "mid_high": 0.0, "mid": max(0.0, 1.0 - high - low),
                "mid_low": 0.0, "low": low,
            }
        return snapshot_with(snapshot, mutate)

    high_est = estimate(with_consumption(0.9, 0.01), profile, params)
    low_est = estimate(with_consumption(0.01, 0.9), profile, params)
    assert high_est.average_order_value.base > low_est.average_order_value.base
    assert high_est.extra["consumption_adjustment_factor"] == pytest.approx(1.18, abs=0.01)
    assert low_est.extra["consumption_adjustment_factor"] == pytest.approx(0.82, abs=0.01)
    assert high_est.extra["consumption_profile_key"] == "consumption_level"
    assumptions = "\n".join(a.text for a in high_est.assumptions)
    assert "消费水平画像修正" in assumptions or "消费水平" in assumptions


# ---------------------------------------------------------------------------
# 19. 日型 / 时段客流规律
# ---------------------------------------------------------------------------


def test_item19_day_type_and_hourly_traffic_feed_model(mock_data):
    snapshot = mock_data["snapshots"]["mall"]
    profile = profile_for("mall")
    params = build_plan_draft("mall", profile).params
    assert set(snapshot.daily_traffic) >= {"workday", "weekend", "holiday"}
    assert snapshot.hourly_traffic
    for hour in snapshot.hourly_traffic:
        assert hour.isdigit() and 0 <= int(hour) <= 23

    def with_daily(workday: float, weekend: float, holiday: float) -> SiteSnapshot:
        def mutate(data):
            data["daily_traffic"] = {
                "workday": workday, "weekend": weekend, "holiday": holiday,
            }
        return snapshot_with(snapshot, mutate)

    workday_heavy = estimate(with_daily(1_400_000.0, 100_000.0, 100_000.0), profile, params)
    weekend_heavy = estimate(with_daily(100_000.0, 1_400_000.0, 1_500_000.0), profile, params)
    # 默认日型权重 工作日 70% / 周末 25% / 节假日 5% → 工作日权重更高导致综合指数不同
    assert workday_heavy.extra["site_index"] > weekend_heavy.extra["site_index"]
    assert workday_heavy.extra["day_type_weights_used"]["workday"] == pytest.approx(0.70)

    base_est = estimate(snapshot, profile, params)
    assert base_est.extra["hourly_peak_hours"] == [17, 18, 19]
    assert base_est.extra["peak_hour_share"] > 0
    assumptions = "\n".join(a.text for a in base_est.assumptions)
    assert "日型客流指数" in assumptions and "营业日历权重" in assumptions
    assert "高峰时段识别" in assumptions


# ---------------------------------------------------------------------------
# 20. 竞争供给分析（竞争越强，修正单调不增）
# ---------------------------------------------------------------------------


def test_item20_competition_adjustment_monotonic(mock_data):
    snapshot = mock_data["snapshots"]["mall"]
    profile = profile_for("mall")
    params = build_plan_draft("mall", profile).params
    competition = snapshot.competition
    assert {"count", "density_per_km2", "radius_m", "items_truncated"} <= set(competition)

    def with_count(count: int) -> SiteSnapshot:
        def mutate(data):
            data["competition"]["count"] = count
            data["competition"]["density_per_km2"] = count / 3.141592653589793
        return snapshot_with(snapshot, mutate)

    low_comp = estimate(with_count(10), profile, params)
    high_comp = estimate(with_count(60), profile, params)
    assert low_comp.competition_adjustment.base == pytest.approx(1.0)
    assert high_comp.competition_adjustment.base < low_comp.competition_adjustment.base
    assert high_comp.competition_adjustment.base >= 0.70
    assert high_comp.daily_customers.base < low_comp.daily_customers.base
    notes = "\n".join(a.text for a in high_comp.assumptions)
    assert "竞争修正系数" in notes
    assert "点位数量可能包含同一商场分区" in notes


# ---------------------------------------------------------------------------
# 21. 可达性分析（覆盖越大修正越高；社区店权重高于商场店）
# ---------------------------------------------------------------------------


def test_item21_reach_adjustment_monotonic_and_store_weights(mock_data):
    snapshot = mock_data["snapshots"]["community"]
    mall_profile = profile_for("mall")
    community_profile = profile_for("community")
    params_mall = build_plan_draft("mall", mall_profile).params
    params_community = build_plan_draft("community", community_profile).params
    assert "walk" in snapshot.reach

    def with_walk_area(area: float) -> SiteSnapshot:
        def mutate(data):
            data["reach"] = {
                "walk": {"15": area},
                "summary": {"walk_area_km2": area, "walk_minutes": 15},
            }
        return snapshot_with(snapshot, mutate)

    big = with_walk_area(5.0)
    small = with_walk_area(0.2)
    big_community = estimate(big, community_profile, params_community)
    small_community = estimate(small, community_profile, params_community)
    big_mall = estimate(big, mall_profile, params_mall)

    assert big_community.reach_adjustment.base > small_community.reach_adjustment.base
    assert big_community.reach_adjustment.base == pytest.approx(1.10, abs=0.01)
    assert big_mall.reach_adjustment.base == pytest.approx(1.05, abs=0.01)
    assert big_community.reach_adjustment.base > big_mall.reach_adjustment.base
    notes = "\n".join(a.text for a in big_community.assumptions)
    assert "可达修正系数" in notes and "步行 15 分钟可达面积" in notes


# ---------------------------------------------------------------------------
# 22. 位置驱动营收区间 / 保本 / 回本（两站点差异 + 未校准警告）
# ---------------------------------------------------------------------------


def test_item22_location_driven_revenue_ranges_breakeven_payback(mock_data):
    profile_m, snapshot_m, _, est_m, _, calc_m = chain("mall", mock_data)
    profile_c, snapshot_c, _, est_c, _, calc_c = chain("community", mock_data)

    for est, calc in ((est_m, calc_m), (est_c, calc_c)):
        assert est.calibration == "uncalibrated"
        assert any("未校准" in w for w in est.warnings)
        for rv in (est.daily_customers, est.average_order_value, est.monthly_revenue):
            assert rv.low <= rv.base <= rv.high and rv.source is not None
        assert calc.monthly_revenue_range is not None
        assert calc.monthly_net_profit_range is not None
        assert calc.monthly_revenue == pytest.approx(est.monthly_revenue.base, abs=0.02)
        assert calc.break_even_daily_customers is not None
        assert calc.break_even_daily_customers_rounded == math.ceil(
            calc.break_even_daily_customers - 1e-9
        )
        assert calc.break_even_monthly_revenue is not None

    # 两站点同口径下营收区间与成本/回本不同（位置侧差异进入模型）
    assert est_m.daily_customers.base != pytest.approx(est_c.daily_customers.base, abs=0.01)
    assert est_m.monthly_revenue.base != pytest.approx(est_c.monthly_revenue.base, abs=1.0)
    assert calc_m.total_initial_investment != calc_c.total_initial_investment

    # 社区店模板：正回本路径；商场店模板：净利为负 → payback=None + 中文说明
    assert calc_c.payback_months is not None and calc_c.payback_months > 0
    assert calc_c.cumulative_payback_month is not None
    assert calc_c.cumulative_payback_month > calc_c.payback_months  # 新手爬坡期
    assert calc_m.payback_months is None
    assert calc_m.payback_note and "回本" in calc_m.payback_note
    assert calc_m.monthly_net_profit < 0 and calc_m.warnings


# ---------------------------------------------------------------------------
# 23. 来源 / 口径 / 假设贯穿位置 → 模型 → 计算 → 报告
# ---------------------------------------------------------------------------


def test_item23_source_traceability_across_pipeline(mock_data):
    profile, snapshot, params, est, outcome, calc = chain("community", mock_data)

    # 位置侧（mock）每条来源 is_mock=True，并带指数口径警告
    assert snapshot.sources and all(src.is_mock for src in snapshot.sources)
    snapshot_warnings = "\n".join(snapshot.warnings)
    assert "示例数据（mock）" in snapshot_warnings
    assert "不是人数" in snapshot_warnings and "非实时" in snapshot_warnings

    # 模型侧：区间 + 假设都挂来源
    for rv in (est.daily_customers, est.average_order_value, est.monthly_revenue):
        assert rv.source is not None
    assert est.sources and est.assumptions
    assert all(assumption.source is not None for assumption in est.assumptions)
    assert any(src.is_mock for src in est.sources)

    # 计算侧：每条成本明细 + 汇总来源
    assert calc.initial_investment_items and calc.monthly_cost_items
    for item in calc.initial_investment_items + calc.monthly_cost_items:
        assert item.source is not None, f"成本项缺少来源：{item.key}"
        assert item.label
    assert calc.sources and all(src.kind in {"user", "public", "mcp", "benchmark", "assumption"} for src in calc.sources)

    # 报告侧：每项关键指标有来源编号；来源附录含 mock 标识与口径说明
    report = build_report(None, calc, revenue=est)
    assert report.key_metrics
    for metric in report.key_metrics:
        assert metric.get("source"), f"关键指标缺少来源：{metric}"
    assert report.sources and all(isinstance(src.is_mock, bool) for src in report.sources)
    assert any(src.is_mock for src in report.sources)
    assert report.assumptions and all(a.source is not None for a in report.assumptions)
    assert re.search(r"\[S\d+\]", report.markdown)
    assert "指数不是人数" in report.markdown
    assert "非实时" in report.markdown
    assert "示例数据" in report.markdown


# ---------------------------------------------------------------------------
# 24. 商场店 / 社区店两场景模板与演示链路
# ---------------------------------------------------------------------------


def test_item24_two_scene_templates_and_chains(mock_data):
    templates = list_templates()
    assert len(templates) == 2
    assert {item["store_type"] for item in templates} == {"mall", "community"}
    labels = {item["store_type"]: item["label"] for item in templates}
    assert labels["mall"] == "商场店" and labels["community"] == "社区店"

    mall_tpl = get_template("mall")
    community_tpl = get_template("community")
    for tpl in (mall_tpl, community_tpl):
        assert tpl["editable"] is True
        assert tpl["location_scope"] and tpl["business_hours"] and tpl["traffic_pattern"]
        assert tpl["competition"] and tpl["delivery"] and tpl["customer_profile"]
        assert tpl["sources"] and tpl["assumptions"]
        for section_name in ("area_sqm", "monthly_rent", "average_salary", "employees", "material_cost_ratio"):
            block = tpl[section_name]
            assert block["source"] and block["note"]
            assert block["low"] <= block["base"] <= block["high"]
    assert mall_tpl["monthly_rent"]["base"] > community_tpl["monthly_rent"]["base"]
    assert mall_tpl["area_sqm"]["base"] >= community_tpl["area_sqm"]["base"]
    assert mall_tpl["competition"].get("note")

    for store_type in ("mall", "community"):
        profile = profile_for(store_type)
        draft = build_plan_draft(store_type, profile)
        assert draft.params.store_type == store_type
        assert draft.params.daily_customers == 0.0 and draft.params.average_order_value == 0.0
        assert draft.assumptions and all(a.source is not None for a in draft.assumptions)
        assert draft.sites and draft.sites[0].is_mock is True
        assert draft.snapshot is None and draft.revenue is None and draft.calc is None

        _, snapshot, _, est, _, calc = chain(store_type, mock_data)
        assert snapshot.is_mock is True
        assert est.monthly_revenue.base > 0
        assert calc.total_initial_investment > 0
        assert calc.monthly_revenue_range is not None
        if store_type == "community":
            assert calc.monthly_net_profit > 0 and calc.payback_months is not None

    # 两场景在成本结构与回本上可区分
    _, _, _, _, _, calc_mall = chain("mall", mock_data)
    _, _, _, _, _, calc_comm = chain("community", mock_data)
    assert calc_mall.total_initial_investment > calc_comm.total_initial_investment
    assert calc_mall.monthly_net_profit < calc_comm.monthly_net_profit


# ---------------------------------------------------------------------------
# 29. 风险提示 / 免责 / 确认机制
# ---------------------------------------------------------------------------


def test_item29_risk_rules_disclaimer_and_confirmation_gate(mock_data):
    profile, snapshot, params, est, outcome, calc = chain("community", mock_data)

    risks = evaluate_risks(
        profile, calc, revenue=est, snapshot=snapshot, params=outcome.params, unconfirmed_fields=[]
    )
    codes = {item.code for item in risks}
    assert {
        "PESSIMISTIC_NEGATIVE_PROFIT",
        "PAYBACK_EXCEEDS_THRESHOLD",
        "COMPETITION_HIGH",
        "LOCATION_UNCALIBRATED",
        "MOCK_DATA",
    } <= codes
    order = {"high": 0, "medium": 1, "low": 2}
    assert [order[item.severity] for item in risks] == sorted(order[item.severity] for item in risks)
    for item in risks:
        assert item.severity in {"high", "medium", "low"}
        assert item.evidence and item.message and item.suggestion
        assert re.search(r"[\u4e00-\u9fff]", item.message)

    # 未确认字段 → UNCONFIRMED_FIELDS 风险（中文标签）
    with_unconfirmed = evaluate_risks(
        profile, calc, revenue=est, snapshot=snapshot, params=outcome.params,
        unconfirmed_fields=["store_type"],
    )
    unconfirmed = next(item for item in with_unconfirmed if item.code == "UNCONFIRMED_FIELDS")
    assert "店型" in unconfirmed.evidence

    # 确认门禁：待确认字段不进入 confirmed_payload，确认后才进入并写审计
    state = new_state()
    handle_message(state, DEMO_SENTENCE)
    assert "store_type" in state.pending_confirmations()
    payload_before = state.confirmed_payload()
    assert "store_type" not in payload_before["fields"]
    confirm_fields(state, ["store_type"])
    payload_after = state.confirmed_payload()
    assert payload_after["fields"]["store_type"] == "community"
    assert any(
        c.field_id == "store_type" and c.action in {"confirm", "edit"}
        for c in payload_after["confirmations"]
    )

    # 新增第 16 类风险：成本参数为示例默认值未核对（extras["defaults_used"]=True）
    params_defaults = CostParams.from_dict(outcome.params.to_dict())
    params_defaults.extras = {**dict(params_defaults.extras or {}), "defaults_used": True}
    assert "COST_DEFAULTS_USED" not in {item.code for item in risks}
    risks_defaults = evaluate_risks(
        profile, calc, revenue=est, snapshot=snapshot, params=params_defaults,
        unconfirmed_fields=[],
    )
    defaults_risk = next(
        (item for item in risks_defaults if item.code == "COST_DEFAULTS_USED"), None
    )
    assert defaults_risk is not None, "defaults_used=True 应触发 COST_DEFAULTS_USED 风险"
    assert defaults_risk.severity in {"high", "medium", "low"}
    assert "示例默认值" in defaults_risk.evidence
    assert "未逐项确认" in defaults_risk.title or "示例默认值" in defaults_risk.title
    assert defaults_risk.suggestion and defaults_risk.message
    for item in risks_defaults:
        assert item.severity in {"high", "medium", "low"}

    # 来源联动（T1 R3）：defaults_used=True 时成本参数来源标为示例默认值（assumption），非「用户输入」
    calc_defaults = compute(
        params_defaults, profile, revenue_inputs=est.to_financial_inputs()
    )
    assert calc_defaults.params_snapshot["extras"]["defaults_used"] is True
    for item in calc_defaults.initial_investment_items + calc_defaults.monthly_cost_items:
        assert item.source is not None and item.source.kind == "assumption"
        assert "示例默认值" in item.source.label and "需按实际核实" in item.source.label
    assert not any(src.kind == "user" for src in calc_defaults.sources)
    report_defaults = build_report(None, calc_defaults, revenue=est)
    assert report_defaults.meta.get("defaults_used") is True
    assert "COST_DEFAULTS_USED" in [item.code for item in report_defaults.risks]
    assert "COST_DEFAULTS_USED" in report_defaults.markdown
    assert "示例默认值" in report_defaults.markdown

    # 未确认版本不可应用（中文拒绝）；免责声明固定含「不构成投资建议」
    assert "不构成投资建议" in DISCLAIMER
    assert "模型局限" in DISCLAIMER
    report = build_report(None, calc, revenue=est)
    assert "不构成投资建议" in report.markdown and "免责声明" in report.markdown
    assert report.disclaimer
