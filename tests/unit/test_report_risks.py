"""T6 风险规则库单测（tests/unit/test_report_risks.py）。

覆盖风险码：悲观情景月净利 < 0、预算超支、回本超阈值/不可回本、保本 > 中位/悲观客流、
竞争密度高、位置数据缺失/未校准/mock、租金占比高、现金流缺口/流动资金不足、
成本项缺失、AI 推断字段未确认；并校验每条风险都有 suggestion / evidence / 合法严重级。
"""
from __future__ import annotations

from ria.contracts import RiskItem, RevenueEstimate, SiteSnapshot, UserProfile
from ria.report.risks import evaluate_risks
from tests.fixtures.samples import (
    sample_calc_result,
    sample_cost_params,
    sample_revenue_estimate,
    sample_snapshot_community,
    sample_snapshot_mall,
    sample_user_profile,
)


def _profile(**overrides) -> UserProfile:
    data = sample_user_profile().to_dict()
    data.update(overrides)
    return UserProfile.from_dict(data)


def _codes(risks: list[RiskItem]) -> set[str]:
    return {r.code for r in risks}


def _non_mock_snapshot() -> SiteSnapshot:
    data = sample_snapshot_mall().to_dict()
    data["is_mock"] = False
    data["site"]["is_mock"] = False
    if data["site"].get("source"):
        data["site"]["source"]["is_mock"] = False
    for source in data["sources"]:
        source["is_mock"] = False
    return SiteSnapshot.from_dict(data)


def _non_mock_revenue() -> RevenueEstimate:
    data = sample_revenue_estimate().to_dict()
    data["is_mock"] = False
    for source in data["sources"]:
        source["is_mock"] = False
    return RevenueEstimate.from_dict(data)


# ---------------------------------------------------------------------------
# 样例基线：哪些风险应/不应触发
# ---------------------------------------------------------------------------


def test_sample_data_triggers_expected_risks():
    risks = evaluate_risks(
        sample_user_profile(),
        sample_calc_result(),
        sample_revenue_estimate(),
        sample_snapshot_mall(),
        sample_cost_params(),
    )
    codes = _codes(risks)
    assert {"BUDGET_OVER", "MOCK_DATA", "WORKING_CAPITAL_LOW", "COMPETITION_HIGH"} <= codes
    assert "PESSIMISTIC_NEGATIVE_PROFIT" not in codes
    assert "RENT_RATIO_HIGH" not in codes
    assert "LOCATION_UNCALIBRATED" not in codes
    assert "PAYBACK_EXCEEDS_THRESHOLD" not in codes  # 17.8 < 保守阈值 24
    assert "BREAK_EVEN_ABOVE_MEDIAN" not in codes
    assert "COST_ITEM_MISSING" not in codes
    assert "SNAPSHOT_MISSING" not in codes


def test_community_snapshot_has_no_competition_risk():
    mall = evaluate_risks(
        sample_user_profile(), sample_calc_result(), snapshot=sample_snapshot_mall()
    )
    community = evaluate_risks(
        sample_user_profile(), sample_calc_result(), snapshot=sample_snapshot_community()
    )
    assert "COMPETITION_HIGH" in _codes(mall)
    assert "COMPETITION_HIGH" not in _codes(community)


# ---------------------------------------------------------------------------
# 悲观情景 / 现金缺口 / 回本
# ---------------------------------------------------------------------------


def test_pessimistic_negative_profit():
    calc = sample_calc_result()
    calc.scenarios["pessimistic"].monthly_net_profit = -1200.0
    risks = evaluate_risks(sample_user_profile(), calc, sample_revenue_estimate())
    item = next(r for r in risks if r.code == "PESSIMISTIC_NEGATIVE_PROFIT")
    assert item.severity == "high"
    assert "-1,200" in item.evidence
    assert item.suggestion


def test_negative_monthly_cashflow():
    calc = sample_calc_result()
    calc.monthly_net_profit = -3000.0
    risks = evaluate_risks(sample_user_profile(), calc)
    item = next(r for r in risks if r.code == "NEGATIVE_MONTHLY_CASHFLOW")
    assert item.severity == "high"
    assert "3,000" in item.evidence
    assert item.suggestion


def test_payback_exceeds_threshold_depends_on_risk_preference():
    calc = sample_calc_result()
    calc.payback_months = 30.0
    calc.cumulative_payback_month = 30.0

    conservative = evaluate_risks(_profile(risk_preference="conservative"), calc)
    item = next(r for r in conservative if r.code == "PAYBACK_EXCEEDS_THRESHOLD")
    assert item.severity == "high"
    assert "24" in item.evidence  # 保守阈值 24 个月

    balanced = evaluate_risks(_profile(risk_preference="balanced"), calc)
    assert "PAYBACK_EXCEEDS_THRESHOLD" not in _codes(balanced)  # 均衡阈值 36 个月

    calc.payback_months = 50.0
    calc.cumulative_payback_month = 50.0
    aggressive = evaluate_risks(_profile(risk_preference="aggressive"), calc)
    agg_item = next(r for r in aggressive if r.code == "PAYBACK_EXCEEDS_THRESHOLD")
    assert "48" in agg_item.evidence


def test_payback_unrecoverable_when_no_payback():
    calc = sample_calc_result()
    calc.monthly_net_profit = -500.0
    calc.payback_months = None
    calc.cumulative_payback_month = None
    calc.payback_note = "稳态月净利为负，静态口径下不可回本"
    risks = evaluate_risks(sample_user_profile(), calc)
    codes = _codes(risks)
    assert "PAYBACK_UNRECOVERABLE" in codes
    assert "NEGATIVE_MONTHLY_CASHFLOW" in codes
    item = next(r for r in risks if r.code == "PAYBACK_UNRECOVERABLE")
    assert item.severity == "high"
    assert item.suggestion


# ---------------------------------------------------------------------------
# 保本客流 / 租金占比 / 成本项
# ---------------------------------------------------------------------------


def test_break_even_above_median_customers():
    calc = sample_calc_result()
    calc.break_even_daily_customers = 160.0
    risks = evaluate_risks(sample_user_profile(), calc, sample_revenue_estimate())
    item = next(r for r in risks if r.code == "BREAK_EVEN_ABOVE_MEDIAN")
    assert item.severity == "high"
    assert "160.0" in item.evidence and "150.0" in item.evidence
    assert "BREAK_EVEN_ABOVE_PESSIMISTIC" not in _codes(risks)


def test_break_even_above_pessimistic_customers_only():
    calc = sample_calc_result()
    calc.break_even_daily_customers = 130.0  # 悲观 120 < 130 ≤ 中位 150
    risks = evaluate_risks(sample_user_profile(), calc, sample_revenue_estimate())
    codes = _codes(risks)
    assert "BREAK_EVEN_ABOVE_PESSIMISTIC" in codes
    assert "BREAK_EVEN_ABOVE_MEDIAN" not in codes
    item = next(r for r in risks if r.code == "BREAK_EVEN_ABOVE_PESSIMISTIC")
    assert item.severity == "medium"
    assert "120.0" in item.evidence


def test_rent_ratio_high_severity_levels():
    params = sample_cost_params()
    params.monthly_rent = 20000.0  # 20,000 / 81,000 = 24.7% → 高
    high_calc = sample_calc_result()
    risks = evaluate_risks(sample_user_profile(), high_calc, params=params)
    high_item = next(r for r in risks if r.code == "RENT_RATIO_HIGH")
    assert high_item.severity == "high"
    assert "24.7%" in high_item.evidence

    params.monthly_rent = 13000.0  # 16.0% → 中
    medium = evaluate_risks(sample_user_profile(), sample_calc_result(), params=params)
    medium_item = next(r for r in medium if r.code == "RENT_RATIO_HIGH")
    assert medium_item.severity == "medium"


def test_cost_item_missing_rent_and_labor():
    params = sample_cost_params()
    params.monthly_rent = 0.0
    params.employees = 0
    risks = evaluate_risks(sample_user_profile(), sample_calc_result(), params=params)
    missing = [r for r in risks if r.code == "COST_ITEM_MISSING"]
    assert {r.value for r in missing} == {"monthly_rent", "labor"}
    for item in missing:
        assert item.suggestion
        assert item.severity == "medium"


# ---------------------------------------------------------------------------
# 位置数据：缺失 / 未校准 / mock
# ---------------------------------------------------------------------------


def test_snapshot_missing_when_none_or_without_traffic():
    risks = evaluate_risks(sample_user_profile(), sample_calc_result(), snapshot=None)
    assert "SNAPSHOT_MISSING" in _codes(risks)

    empty = sample_snapshot_mall()
    empty.daily_traffic = {}
    empty.demographics.pop("uv_index", None)
    empty.visitor_profile.pop("uv_index", None)
    risks_empty = evaluate_risks(sample_user_profile(), sample_calc_result(), snapshot=empty)
    assert "SNAPSHOT_MISSING" in _codes(risks_empty)


def test_uncalibrated_revenue():
    revenue = sample_revenue_estimate()
    revenue.calibration = "uncalibrated"
    revenue.calibration_note = "缺少参考店与品类基准"
    risks = evaluate_risks(sample_user_profile(), sample_calc_result(), revenue)
    item = next(r for r in risks if r.code == "LOCATION_UNCALIBRATED")
    assert item.severity == "medium"
    assert "uncalibrated" in item.evidence
    assert item.suggestion


def test_mock_data_flag_and_clean_data():
    mock_risks = evaluate_risks(
        sample_user_profile(),
        sample_calc_result(),
        sample_revenue_estimate(),
        sample_snapshot_mall(),
    )
    assert "MOCK_DATA" in _codes(mock_risks)

    clean_risks = evaluate_risks(
        sample_user_profile(),
        sample_calc_result(),
        _non_mock_revenue(),
        _non_mock_snapshot(),
    )
    assert "MOCK_DATA" not in _codes(clean_risks)


def test_unconfirmed_fields_risk():
    risks = evaluate_risks(
        sample_user_profile(),
        sample_calc_result(),
        unconfirmed_fields=["budget", "area_sqm"],
    )
    item = next(r for r in risks if r.code == "UNCONFIRMED_FIELDS")
    assert item.severity == "medium"
    assert "预算（元）" in item.evidence and "面积（㎡）" in item.evidence
    assert item.value == ["budget", "area_sqm"]
    assert item.suggestion


def test_working_capital_low_only_when_insufficient():
    params = sample_cost_params()
    low = evaluate_risks(sample_user_profile(), sample_calc_result(), params=params)
    assert "WORKING_CAPITAL_LOW" in _codes(low)

    params.working_capital = 200000.0  # > 35,500 × 3
    enough = evaluate_risks(sample_user_profile(), sample_calc_result(), params=params)
    assert "WORKING_CAPITAL_LOW" not in _codes(enough)


# ---------------------------------------------------------------------------
# 通用属性：字段完整 / 严重级合法 / 排序 / 入参兼容 / JSON 往返
# ---------------------------------------------------------------------------


def test_every_risk_has_complete_fields_and_valid_severity():
    calc_unrecoverable = sample_calc_result()
    calc_unrecoverable.payback_months = None
    calc_unrecoverable.cumulative_payback_month = None
    calc_unrecoverable.monthly_net_profit = -800.0
    calc_unrecoverable.scenarios["pessimistic"].monthly_net_profit = -900.0

    bad_params = sample_cost_params()
    bad_params.monthly_rent = 0.0

    payloads = [
        evaluate_risks(
            sample_user_profile(),
            sample_calc_result(),
            sample_revenue_estimate(),
            sample_snapshot_mall(),
            sample_cost_params(),
        ),
        evaluate_risks(sample_user_profile(), calc_unrecoverable, snapshot=None),
        evaluate_risks(
            sample_user_profile(),
            sample_calc_result(),
            params=bad_params,
            unconfirmed_fields=["budget"],
        ),
        evaluate_risks(
            sample_user_profile(),
            sample_calc_result(),
            sample_revenue_estimate(),
            sample_snapshot_community(),
        ),
    ]
    seen_codes: set[str] = set()
    for risks in payloads:
        for item in risks:
            seen_codes.add(item.code)
            assert item.code
            assert item.title
            assert item.evidence
            assert item.message
            assert item.suggestion
            assert item.severity in ("high", "medium", "low")
    # 构造场景合计应覆盖全部关键风险码
    assert {
        "PESSIMISTIC_NEGATIVE_PROFIT",
        "BUDGET_OVER",
        "PAYBACK_UNRECOVERABLE",
        "NEGATIVE_MONTHLY_CASHFLOW",
        "WORKING_CAPITAL_LOW",
        "MOCK_DATA",
        "COST_ITEM_MISSING",
        "UNCONFIRMED_FIELDS",
    } <= seen_codes


def test_risks_sorted_by_severity():
    risks = evaluate_risks(
        sample_user_profile(),
        sample_calc_result(),
        sample_revenue_estimate(),
        sample_snapshot_mall(),
        sample_cost_params(),
    )
    order = {"high": 0, "medium": 1, "low": 2}
    ranks = [order[r.severity] for r in risks]
    assert ranks == sorted(ranks)
    assert ranks[0] == 0  # 至少一条 high（竞争密度）


def test_accepts_mapping_inputs_and_params_fallback():
    risks = evaluate_risks(
        sample_user_profile().to_dict(),
        sample_calc_result().to_dict(),
        sample_revenue_estimate().to_dict(),
        sample_snapshot_mall().to_dict(),
    )
    codes = _codes(risks)
    assert "BUDGET_OVER" in codes and "MOCK_DATA" in codes
    # params 未传时回落 calc.params_snapshot（样本有租金 10,000 与 4 名员工 → 不报成本缺失）
    assert "COST_ITEM_MISSING" not in codes


def test_risk_item_json_roundtrip():
    risks = evaluate_risks(
        sample_user_profile(),
        sample_calc_result(),
        sample_revenue_estimate(),
        sample_snapshot_mall(),
    )
    assert risks
    for item in risks:
        assert RiskItem.from_dict(item.to_dict()).to_dict() == item.to_dict()


def test_evaluate_risks_is_deterministic():
    first = evaluate_risks(
        sample_user_profile(),
        sample_calc_result(),
        sample_revenue_estimate(),
        sample_snapshot_mall(),
    )
    second = evaluate_risks(
        sample_user_profile(),
        sample_calc_result(),
        sample_revenue_estimate(),
        sample_snapshot_mall(),
    )
    assert [r.to_dict() for r in first] == [r.to_dict() for r in second]


# ---------------------------------------------------------------------------
# R3：成本参数为表单示例默认值（extras["defaults_used"]）
# ---------------------------------------------------------------------------


def test_cost_defaults_used_risk_present_with_details():
    params = sample_cost_params()
    params.extras = {"defaults_used": True}
    risks = evaluate_risks(sample_user_profile(), sample_calc_result(), params=params)
    item = next(r for r in risks if r.code == "COST_DEFAULTS_USED")
    assert item.severity == "medium"
    assert item.title
    assert "示例默认值" in item.evidence and "未" in item.evidence
    assert "示例默认值" in item.message
    assert "核实" in item.suggestion and "确认" in item.suggestion
    assert item.source is not None and "示例默认值" in item.source.label
    assert item.value is True


def test_cost_defaults_used_absent_when_flag_missing_or_false():
    missing = evaluate_risks(
        sample_user_profile(), sample_calc_result(), params=sample_cost_params()
    )
    assert "COST_DEFAULTS_USED" not in _codes(missing)

    params = sample_cost_params()
    params.extras = {"defaults_used": False}
    explicit_false = evaluate_risks(sample_user_profile(), sample_calc_result(), params=params)
    assert "COST_DEFAULTS_USED" not in _codes(explicit_false)


def test_cost_defaults_used_reads_calc_snapshot_when_params_lack_flag():
    calc = sample_calc_result()
    calc.params_snapshot["extras"] = {"defaults_used": True}
    risks = evaluate_risks(sample_user_profile(), calc, params=sample_cost_params())
    assert "COST_DEFAULTS_USED" in _codes(risks)

    risks_from_mapping = evaluate_risks(
        sample_user_profile(),
        {**sample_calc_result().to_dict(), "params_snapshot": {**sample_calc_result().params_snapshot, "extras": {"defaults_used": True}}},
    )
    assert "COST_DEFAULTS_USED" in _codes(risks_from_mapping)


def test_cost_defaults_used_risk_has_no_forbidden_words():
    from ria.report.advice import FORBIDDEN_ABSOLUTE_WORDS

    params = sample_cost_params()
    params.extras = {"defaults_used": True}
    risks = evaluate_risks(sample_user_profile(), sample_calc_result(), params=params)
    item = next(r for r in risks if r.code == "COST_DEFAULTS_USED")
    text = item.title + item.evidence + item.message + item.suggestion
    assert [w for w in FORBIDDEN_ABSOLUTE_WORDS if w in text] == []
