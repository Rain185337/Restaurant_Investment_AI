"""P0-4 逆向保本闭式解 / 现金存活月数 / 招商宣称核验单测（AC-7）。"""
from __future__ import annotations

import copy

import pytest

from ria.calc.defaults import make_legacy_params
from ria.calc.engine import compute
from ria.contracts import CostParams, RevenueEstimate, UserProfile
from ria.report.reverse_stress import (
    cash_runway_under_stress,
    evaluate_franchise_claim,
    evaluate_reverse_stress,
    franchise_claim_from_params,
    max_affordable_rent,
    required_daily_customers_for_target,
)
from ria.report.risks import evaluate_risks
from tests.fixtures.samples import sample_revenue_estimate

LEGACY = make_legacy_params()
# 基线口径：R=81000, F=35500, I=305000, v=0.35 → M=52650, F0=25500, I0=275000, d=3
R, F, I = 81000.0, 35500.0, 305000.0
M, F0, I0, D = R * (1 - 0.35), F - 10000.0, I - 3 * 10000.0, 3.0


def _profile(pref: str = "conservative") -> UserProfile:
    return UserProfile(
        category="奶茶", store_type="mall", area_sqm=40.0, budget=350000.0,
        risk_preference=pref, involvement="full_time",
    )


def _legacy_calc():
    return compute(LEGACY)


# ---------------------------------------------------------------------------
# 最大可承受月租金（闭式解 + 押金联动 + 代回验证）
# ---------------------------------------------------------------------------


def test_max_affordable_rent_closed_form_and_resubstitution_matches_target():
    calc = _legacy_calc()
    out = max_affordable_rent(calc, LEGACY, target_payback_months=24.0, profile=_profile())
    expected = (24.0 * (M - F0) - I0) / (24.0 + D)
    assert out["max_affordable_rent"] == pytest.approx(expected, abs=0.01)
    assert out["target_payback_months"] == 24.0
    assert out["feasible"] is True  # 当前租金 10,000 < 13,948
    assert out["rent_gap"] == 0.0
    assert out["rent_cut_pct"] == 0.0
    assert "最高可承受月租金" in out["note"]
    assert out["inputs"]["fixed_costs_ex_rent"] == pytest.approx(F0)
    assert out["inputs"]["initial_ex_deposit"] == pytest.approx(I0)

    # AC-7：把 r_max 代回 compute() 重算，静态回本与目标 T 偏差 < 0.01 个月
    substituted = copy.deepcopy(LEGACY)
    substituted.monthly_rent = out["max_affordable_rent"]
    calc2 = compute(substituted)
    assert calc2.payback_months == pytest.approx(24.0, abs=0.01)

    # 目标回本 36 个月同样精确
    out36 = max_affordable_rent(calc, LEGACY, target_payback_months=36.0)
    expected36 = (36.0 * (M - F0) - I0) / (36.0 + D)
    assert out36["max_affordable_rent"] == pytest.approx(expected36, abs=0.01)
    sub36 = copy.deepcopy(LEGACY)
    sub36.monthly_rent = out36["max_affordable_rent"]
    assert compute(sub36).payback_months == pytest.approx(36.0, abs=0.01)


def test_max_affordable_rent_uses_profile_threshold_and_override():
    calc = _legacy_calc()
    cons = max_affordable_rent(calc, LEGACY, profile=_profile("conservative"))
    bal = max_affordable_rent(calc, LEGACY, profile=_profile("balanced"))
    agg = max_affordable_rent(calc, LEGACY, profile=_profile("aggressive"))
    assert cons["target_payback_months"] == 24.0
    assert bal["target_payback_months"] == 36.0
    assert agg["target_payback_months"] == 48.0
    assert cons["max_affordable_rent"] < bal["max_affordable_rent"] < agg["max_affordable_rent"]
    # 显式参数优先于画像
    explicit = max_affordable_rent(calc, LEGACY, profile=_profile("conservative"), target_payback_months=36.0)
    assert explicit["max_affordable_rent"] == pytest.approx(bal["max_affordable_rent"], abs=0.01)


def test_max_affordable_rent_zero_deposit_and_depreciation_consistency():
    # 押金 0 个月：r_max = (T·(M - F0) - I) / T
    p0 = copy.deepcopy(LEGACY)
    p0.deposit_months = 0
    calc0 = compute(p0)
    out = max_affordable_rent(calc0, p0, target_payback_months=24.0)
    f0 = F - 10000.0
    # 押金 0 个月 → 初始投入不含押金（305000 - 30000 = 275000）
    i0 = I - 3 * 10000.0
    expected = (24.0 * (M - f0) - i0) / 24.0
    assert out["max_affordable_rent"] == pytest.approx(expected, abs=0.02)
    sub = copy.deepcopy(p0)
    sub.monthly_rent = out["max_affordable_rent"]
    assert compute(sub).payback_months == pytest.approx(24.0, abs=0.01)

    # 启用折旧（默认可折旧资产不含租金押金）→ 代回仍与目标一致
    pd = copy.deepcopy(LEGACY)
    pd.depreciation_months = 36
    calcd = compute(pd)
    outd = max_affordable_rent(calcd, pd, target_payback_months=30.0)
    assert outd["max_affordable_rent"] is not None
    subd = copy.deepcopy(pd)
    subd.monthly_rent = outd["max_affordable_rent"]
    assert compute(subd).payback_months == pytest.approx(30.0, abs=0.01)


def test_max_affordable_rent_gap_and_cut_pct_when_rent_too_high():
    high_rent = copy.deepcopy(LEGACY)
    high_rent.monthly_rent = 22000.0
    calc_high = compute(high_rent)
    out = max_affordable_rent(calc_high, high_rent, target_payback_months=24.0)
    assert out["max_affordable_rent"] is not None
    assert out["feasible"] is False
    assert out["rent_gap"] == pytest.approx(22000.0 - out["max_affordable_rent"], abs=0.02)
    assert out["rent_cut_pct"] == pytest.approx(out["rent_gap"] / 22000.0, abs=1e-3)
    assert "需降租" in out["note"]
    # 降至上限后重算与目标一致
    sub = copy.deepcopy(high_rent)
    sub.monthly_rent = out["max_affordable_rent"]
    assert compute(sub).payback_months == pytest.approx(24.0, abs=0.01)


def test_max_affordable_rent_unrecoverable_returns_none_with_chinese_note():
    calc = _legacy_calc()
    # 目标 1 个月：即使免租也无法收回巨额初始投入
    out = max_affordable_rent(calc, LEGACY, target_payback_months=1.0)
    assert out["max_affordable_rent"] is None
    assert out["feasible"] is False
    assert "即使免租" in out["note"]
    assert "1 个月" in out["note"]

    # 贡献毛利盖不住非租金固定成本 → None + 明确说明
    bad = copy.deepcopy(LEGACY)
    bad.daily_customers = 20.0  # R=10800 → M=7020 < F0=25500
    bad.monthly_rent = 0.0
    calc_bad = compute(bad)
    out_bad = max_affordable_rent(calc_bad, bad, target_payback_months=36.0)
    assert out_bad["max_affordable_rent"] is None
    assert "即使月租金为 0" in out_bad["note"] or "无法" in out_bad["note"]


def test_max_affordable_rent_zero_revenue_returns_none():
    p = copy.deepcopy(LEGACY)
    p.daily_customers = 0.0
    p.average_order_value = 18.0
    calc = compute(p)
    out = max_affordable_rent(calc, p, target_payback_months=24.0)
    assert out["max_affordable_rent"] is None
    assert "月营收为 0" in out["note"]


# ---------------------------------------------------------------------------
# 目标回本所需日客流与客流安全边际
# ---------------------------------------------------------------------------


def test_required_daily_customers_and_safety_margin():
    calc = _legacy_calc()
    out = required_daily_customers_for_target(calc, LEGACY, target_payback_months=24.0)
    expected_q = (F + I / 24.0) / (30.0 * 18.0 * 0.65)
    assert out["required_daily_customers"] == pytest.approx(expected_q, abs=0.02)
    # 当前日客流 150（revenue 缺省时由 R/(AOV×天数) 反推）
    assert out["current_daily_customers"] == pytest.approx(150.0, abs=0.01)
    assert out["break_even_daily_customers"] == pytest.approx(101.1396, abs=0.01)
    expected_margin = (150.0 - 101.1396) / 150.0
    assert out["safety_margin_pct"] == pytest.approx(expected_margin, abs=1e-3)
    assert "安全边际" in out["note"]

    # 传入 RevenueEstimate 时按其低/中/高与基准客单价取值
    est = sample_revenue_estimate()
    out_r = required_daily_customers_for_target(calc, LEGACY, revenue=est, target_payback_months=24.0)
    assert out_r["current_daily_customers"] == pytest.approx(150.0, abs=0.01)
    assert out_r["average_order_value"] == pytest.approx(18.0, abs=0.01)

    # 中位预估低于保本 → 安全边际为负
    p_low = copy.deepcopy(LEGACY)
    p_low.daily_customers = 90.0
    calc_low = compute(p_low)
    out_low = required_daily_customers_for_target(calc_low, p_low, target_payback_months=24.0)
    assert out_low["safety_margin_pct"] < 0


# ---------------------------------------------------------------------------
# 现金存活月数（60% 营收压力）
# ---------------------------------------------------------------------------


def test_cash_runway_under_stress_numeric():
    p = copy.deepcopy(LEGACY)
    p.working_capital = 30000.0
    p.budget = 350000.0  # 初始投入 305000 + 流动资金 30000 = 335000 → 预算剩余 15000
    calc = compute(p)
    out = cash_runway_under_stress(calc, p, profile=_profile())
    expected_cf = R * 0.60 * 0.65 - F  # 48600*0.65 - 35500 = -3910
    assert out["stress_revenue_ratio"] == pytest.approx(0.60)
    assert out["stress_monthly_net_cashflow"] == pytest.approx(expected_cf, abs=0.02)
    assert out["working_capital"] == pytest.approx(30000.0)
    assert out["budget_remaining"] == pytest.approx(15000.0)
    assert out["working_capital_runway_months"] == pytest.approx(30000.0 / 3910.0, abs=0.02)
    assert out["budget_buffer_runway_months"] == pytest.approx(45000.0 / 3910.0, abs=0.02)
    assert "现金可支撑月数" in out["note"]


def test_cash_runway_positive_cashflow_note_and_explicit_ratio():
    p = copy.deepcopy(LEGACY)
    p.daily_customers = 300.0  # 高营收 → 压力情景下仍为正现金流
    p.working_capital = 10000.0
    calc = compute(p)
    out = cash_runway_under_stress(calc, p, profile=_profile())
    assert out["stress_monthly_net_cashflow"] > 0
    assert out["working_capital_runway_months"] is None
    assert out["budget_buffer_runway_months"] is None
    assert "无月度现金净流出" in out["note"]

    # 显式压力比例覆盖（0.50 → 更低营收）
    low = cash_runway_under_stress(_legacy_calc(), LEGACY, stress_revenue_ratio=0.50)
    assert low["stress_revenue_ratio"] == pytest.approx(0.50)
    assert low["stress_monthly_net_cashflow"] == pytest.approx(R * 0.5 * 0.65 - F, abs=0.02)


def test_reverse_stress_aggregate():
    calc = _legacy_calc()
    agg = evaluate_reverse_stress(calc, LEGACY, profile=_profile())
    for key in (
        "target_payback_months", "max_affordable_rent", "rent_gap", "rent_cut_pct",
        "required_daily_customers", "safety_margin_pct",
        "working_capital_runway_months", "budget_buffer_runway_months",
        "stress_monthly_net_cashflow",
    ):
        assert key in agg
    assert agg["target_payback_months"] == 24.0
    assert agg["max_affordable_rent"] == pytest.approx((24.0 * (M - F0) - I0) / (24.0 + D), abs=0.01)


# ---------------------------------------------------------------------------
# 招商话术核验（CLAIM_OVER_OPTIMISTIC）
# ---------------------------------------------------------------------------


def _claim_params(claim: dict | None) -> CostParams:
    p = copy.deepcopy(LEGACY)
    p.extras = {"franchise_claim": claim} if claim else {}
    return p


def test_franchise_claim_over_optimistic_detected_and_risks():
    est = sample_revenue_estimate()  # 月营收区间 57,600 / 81,000 / 108,000
    calc = compute(LEGACY)
    profile = _profile()
    claim = {
        "daily_customers": 400.0,
        "monthly_revenue": 200000.0,
        "payback_months": 6.0,
        "source_note": "招商会宣讲材料（示例）",
    }
    p = _claim_params(claim)
    assert franchise_claim_from_params(p) == claim
    result = evaluate_franchise_claim(claim, calc, est, p)
    assert result["provided"] is True
    assert result["over_optimistic"] is True
    assert result["claimed_monthly_revenue"] == pytest.approx(200000.0)
    assert result["ratio_vs_base"] == pytest.approx(200000.0 / 81000.0, abs=0.01)
    assert result["ratio_vs_high"] == pytest.approx(200000.0 / 108000.0, abs=0.01)
    assert result["implied_sales_per_sqm"] == pytest.approx(200000.0 / 40.0, abs=0.01)
    assert result["optimistic_payback_months"] == pytest.approx(10.2957, abs=0.01)
    assert len(result["reasons"]) >= 2
    assert "POS" in result["due_diligence"] and "水电" in result["due_diligence"]

    risks = evaluate_risks(profile, calc, revenue=est, snapshot=None, params=p)
    item = next((r for r in risks if r.code == "CLAIM_OVER_OPTIMISTIC"), None)
    assert item is not None
    assert item.severity == "medium"
    assert "宣称月营收" in item.evidence and "坪效" in item.evidence
    assert "POS" in item.suggestion


def test_franchise_claim_from_daily_only_and_not_triggered_when_reasonable():
    est = sample_revenue_estimate()
    calc = compute(LEGACY)
    profile = _profile()
    # 合理宣称（低于模型高档）：仅给日客流，按月营收=日客流×AOV×30 折算
    claim = {"daily_customers": 160.0, "payback_months": 20.0}
    result = evaluate_franchise_claim(claim, calc, est, LEGACY)
    assert result["provided"] is True
    assert result["claimed_monthly_revenue"] == pytest.approx(160.0 * 18.0 * 30.0, abs=0.5)
    assert result["over_optimistic"] is False
    assert result["reasons"] == []
    # 未触发 CLAIM_OVER_OPTIMISTIC 风险
    p = _claim_params(claim)
    risks = evaluate_risks(profile, calc, revenue=est, snapshot=None, params=p)
    assert "CLAIM_OVER_OPTIMISTIC" not in {r.code for r in risks}


def test_franchise_claim_payback_too_fast_triggers_over_optimistic():
    est = sample_revenue_estimate()
    calc = compute(LEGACY)
    # 回本宣称 5 个月 < 乐观回本 10.30 × 0.85 = 8.75 → 过度乐观
    result = evaluate_franchise_claim({"payback_months": 5.0}, calc, est, LEGACY)
    assert result["over_optimistic"] is True
    assert any("回本" in r for r in result["reasons"])


def test_franchise_claim_missing_or_empty_returns_not_provided():
    est = sample_revenue_estimate()
    calc = compute(LEGACY)
    assert evaluate_franchise_claim(None, calc, est, LEGACY) == {"provided": False}
    assert evaluate_franchise_claim({}, calc, est, LEGACY) == {"provided": False}
    assert franchise_claim_from_params(LEGACY) is None
    assert franchise_claim_from_params({"extras": {"franchise_claim": {"monthly_revenue": 1}}}) == {
        "monthly_revenue": 1
    }


# ---------------------------------------------------------------------------
# 边界与覆盖率补充
# ---------------------------------------------------------------------------


def test_reverse_stress_accepts_mapping_inputs_and_invalid_types():
    calc = _legacy_calc()
    calc_dict = calc.to_dict()
    out = max_affordable_rent(calc_dict, LEGACY.to_dict(), target_payback_months=24.0, profile=_profile())
    assert out["max_affordable_rent"] == pytest.approx(13948.15, abs=0.05)
    # 非法 calc 类型 → TypeError
    with pytest.raises(TypeError):
        evaluate_reverse_stress("bad-calc", LEGACY)
    # calc 为 Mapping（含 params_snapshot 兜底）
    agg = evaluate_reverse_stress(calc_dict, None, profile=_profile())
    assert agg["target_payback_months"] == 24.0
    # 从 calc.params_snapshot 反推参数（params=None）
    out2 = max_affordable_rent(calc, None, target_payback_months=24.0)
    assert out2["max_affordable_rent"] == pytest.approx(13948.15, abs=0.05)


def test_reverse_stress_nan_and_bad_target_fallbacks():
    calc = _legacy_calc()
    out = max_affordable_rent(calc, LEGACY, target_payback_months=float("nan"), profile=_profile())
    assert out["target_payback_months"] == 24.0
    out2 = max_affordable_rent(calc, LEGACY, target_payback_months="bad", profile=_profile())
    assert out2["target_payback_months"] == 24.0


def test_reverse_stress_empty_calc_and_zero_revenue_branches():
    # 空 CalcResult（无 params_snapshot、无营收）→ 走 CostParams() 兜底与中文提示
    from ria.contracts import CalcResult

    empty = CalcResult()
    out = max_affordable_rent(empty, None, target_payback_months=24.0)
    assert out["max_affordable_rent"] is None
    assert "月营收为 0" in out["note"]
    # 天数非法（0）→ 回落 30 天
    p = copy.deepcopy(LEGACY)
    p.operating_days_per_month = 0.0
    calc = CalcResult(
        params_snapshot={**p.to_dict(), "operating_days_per_month": 0.0},
        monthly_revenue=81000.0,
        fixed_monthly_costs=35500.0,
        total_initial_investment=305000.0,
        monthly_total_cost=63850.0,
        monthly_net_profit=17150.0,
    )
    q = required_daily_customers_for_target(calc, p, revenue={"bad": 1}, target_payback_months=24.0)
    assert q["operating_days"] == 30.0
    # 无 AOV / 无营收 → required / safety 均为 None 分支
    q_none = required_daily_customers_for_target(
        CalcResult(), CostParams(), target_payback_months=24.0
    )
    assert q_none["required_daily_customers"] is None
    assert q_none["safety_margin_pct"] is None


def test_cash_runway_config_fallback_and_profile_budget():
    calc = _legacy_calc()
    # 空 config（缺 reverse_stress 键）→ 回落 0.60
    out = cash_runway_under_stress(calc, LEGACY, config={}, profile=_profile())
    assert out["stress_revenue_ratio"] == pytest.approx(0.60)
    # calc 无预算、params 无预算 → 回落 profile.budget，并计算预算剩余缓冲
    p = copy.deepcopy(LEGACY)
    p.budget = None
    from ria.calc.engine import compute as _compute

    calc_nb = _compute(p)  # 无 budget → calc.budget None / budget_remaining None
    prof = _profile()
    prof.budget = 400000.0
    out2 = cash_runway_under_stress(calc_nb, p, profile=prof)
    assert out2["budget_remaining"] == pytest.approx(400000.0 - 305000.0, abs=0.5)
    assert out2["budget_buffer_runway_months"] is not None


def test_franchise_claim_edge_branches():
    est = sample_revenue_estimate()
    calc = _legacy_calc()
    # 非映射/空 extras → None
    assert franchise_claim_from_params("bad") is None
    assert franchise_claim_from_params(None) is None
    # 非法 revenue 映射 → 忽略区间对比但仍可做回本判断
    res = evaluate_franchise_claim({"daily_customers": 200.0}, calc, {"bad": 1}, LEGACY)
    assert res["provided"] is True
    assert res["ratio_vs_base"] is None
    # 只有非数值字段 → not provided
    assert evaluate_franchise_claim({"source_note": "x"}, calc, est, LEGACY) == {"provided": False}
    # 仅日客流且无 AOV 锚（params AOV=0 且无 revenue）→ 月营收不可折算
    p_zero = copy.deepcopy(LEGACY)
    p_zero.average_order_value = 0.0
    res_daily = evaluate_franchise_claim({"daily_customers": 200.0}, calc, None, p_zero)
    assert res_daily["provided"] is True
    assert res_daily["claimed_monthly_revenue"] is None
    # 区间中位/高档为 0 → 不计算比值
    from ria.contracts import RangeValue, RevenueEstimate

    zero_rev = RevenueEstimate(
        daily_customers=RangeValue(0, 0, 0, "人/日"),
        average_order_value=RangeValue(0, 0, 0, "元/人"),
        monthly_revenue=RangeValue(0, 0, 0, "元/月"),
    )
    res_zero = evaluate_franchise_claim({"monthly_revenue": 10000.0}, calc, zero_rev, LEGACY)
    assert res_zero["ratio_vs_base"] is None and res_zero["ratio_vs_high"] is None
    # 空 config（缺 franchise_claim 键）→ 默认比例 0.85
    res_cfg = evaluate_franchise_claim({"payback_months": 5.0}, calc, est, LEGACY, config={})
    assert res_cfg["over_optimistic"] is True


def test_franchise_claim_flags_payback_when_optimistic_scenario_unrecoverable():
    """回归：连乐观情景都无法回本时，仅填宣称回本月数也必须判定为 over_optimistic。"""
    p = copy.deepcopy(LEGACY)
    p.daily_customers = 30.0  # 乐观情景也亏损、payback_months is None
    from ria.calc.engine import compute as _compute

    calc = _compute(p)
    assert calc.get_scenario("optimistic").payback_months is None
    res = evaluate_franchise_claim({"payback_months": 8.0}, calc, None, p)
    assert res["provided"] is True
    assert res["over_optimistic"] is True
    assert any("乐观情景" in r and "无法回本" in r for r in res["reasons"])
