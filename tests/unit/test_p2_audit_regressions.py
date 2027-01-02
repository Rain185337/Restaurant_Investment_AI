"""P2 复核缺陷回归测试集（覆盖 8 个实质性 Bug + 5 个细节口径修正）。

对应 P2 复核整改清单：
1. 长租期（84/120/360 个月，盈利与亏损）下 `_solve_irr_monthly` 不下溢，返回精确年化 IRR；
2. 报告 `_build_lifecycle_section` 在不可回本时完整渲染「N 个月内不可回本 / —」（不再截断为 `/ —`）；
3. 未启用或显式关闭 `seasonality` 时，生命周期模拟不静默套用品类 12 个月季节曲线；
4. `ranking.score_candidate` 在蒙特卡洛 `payback_overall_p50=None` 时不回退幸存者 `payback_p50`/静态回本；
5. `rent_free_covers_property=True` 对超免租期装修月正常收物业费、对免租顺延经营月减免物业费；
6. 租约与加盟同时启用时年度续约费累加、各自强制翻新周期与成本独立触发不错配；
7. `ria.calc` 顶层导出 P2-2 生命周期接口；
8. 双渠道下实绩==预测时 `attribute_profit_variance` 结构项与闭合项均为 0；
9. `FRANCHISE_CONTRACT_TRAP` 回落读取 `CostParams.franchise_deposit`；
10. `_ranking_from_comparison` 使用 `config` 权重且将不可回本/亏损列判为 `red_blocked`（不入帕累托前沿）；
11. 零初始投入（`payback=0.0`）时 `score_candidate` 的 `payback_speed` 为 100.0 分；
12. `actuals_review` 表格 note 经 `soften_absolute_wording` 软化，无禁用词残留。
"""
from __future__ import annotations

import copy

import pytest

from ria.calc import (
    CONTRACT_RULES_PATH,
    DEFAULT_CONTRACT_RULES,
    compute,
    load_contract_rules_config,
    make_legacy_params,
    normalize_franchise_contract,
    normalize_lease_contract,
    simulate_lifecycle_cashflow,
)
from ria.contracts import PlanVersion, UserProfile
from ria.location import MockLocationProvider
from ria.plans.compare import build_comparison
from ria.report.builder import build_report
from ria.report.ranking import score_candidate
from ria.report.risks import evaluate_risks
from ria.revenue import estimate
from ria.revenue.calibration_feedback import attribute_profit_variance
from ria.ui import flows


def _manual_npv(cashflows, monthly_rate):
    return sum(cf / ((1.0 + monthly_rate) ** idx) for idx, cf in enumerate(cashflows))


# ---------------------------------------------------------------------------
# Bug 1：长租期（>= 78 个月）IRR 不溢出且代回精度满足 < 1e-4 * I0
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("term", [84, 120, 360])
def test_long_lease_irr_solves_accurately_without_underflow(term):
    prof = UserProfile(category="奶茶", store_type="community", budget=300000)
    params = copy.deepcopy(make_legacy_params())
    params.extras = {"lease_contract": {"enabled": True, "lease_term_months": term}}
    calc = compute(params, prof)
    lc = simulate_lifecycle_cashflow(calc, params)
    assert lc["irr_annual"] is not None
    assert lc["irr_annual"] > 0.0
    irr_m = (1.0 + lc["irr_annual"]) ** (1.0 / 12.0) - 1.0
    residual = _manual_npv(lc["cashflows"], irr_m)
    assert abs(residual) < 1e-4 * calc.total_initial_investment


def test_long_lease_negative_irr_solves_accurately():
    # 120 个月低盈利（累计流入 < 初始投入但为正）→ 负 IRR 也应求解出实根，不因 -0.9999 下溢返回 None
    prof = UserProfile(category="奶茶", store_type="community", budget=300000)
    params = copy.deepcopy(make_legacy_params())
    params.monthly_rent = float(params.monthly_rent) + 15500.0  # 月净利 ~1650，120 月总流入 ~198k < 初始 ~350k
    params.extras = {
        "lease_contract": {
            "enabled": True,
            "lease_term_months": 120,
            "deposit_refundable_at_end": False,
        }
    }
    calc = compute(params, prof)
    assert calc.monthly_net_profit > 0
    lc = simulate_lifecycle_cashflow(calc, params)
    assert lc["irr_annual"] is not None
    assert lc["irr_annual"] < 0.0
    irr_m = (1.0 + lc["irr_annual"]) ** (1.0 / 12.0) - 1.0
    assert abs(_manual_npv(lc["cashflows"], irr_m)) < 1e-4 * calc.total_initial_investment


# ---------------------------------------------------------------------------
# Bug 2：报告生命周期表不可回本时不因运算符优先级截断文案
# ---------------------------------------------------------------------------


def test_report_lifecycle_table_renders_full_unrecoverable_text():
    prof = UserProfile(category="奶茶", store_type="community", budget=300000)
    params = copy.deepcopy(make_legacy_params())
    params.monthly_rent = 45000.0
    params.extras = {"lease_contract": {"enabled": True, "lease_term_months": 36}}
    calc = compute(params, prof)
    report = build_report({"profile": prof, "params": params, "calc": calc}, calc)
    row = next(line for line in report.markdown.splitlines() if "生命周期真实回本 / 租期覆盖比" in line)
    assert "36 个月内不可回本 / —" in row


# ---------------------------------------------------------------------------
# Bug 3：未启用或显式关闭 seasonality 时，生命周期不静默启用淡旺季曲线
# ---------------------------------------------------------------------------


def test_lifecycle_respects_seasonality_off_and_explicit_disabled():
    prof = UserProfile(category="奶茶", store_type="community", budget=300000)

    # 1) 未配置 seasonality
    p_none = copy.deepcopy(make_legacy_params())
    p_none.extras = {"lease_contract": {"enabled": True, "lease_term_months": 36}}
    c_none = compute(p_none, prof)
    rep_none = build_report({"profile": prof, "params": p_none, "calc": c_none}, c_none)
    assert rep_none.meta["lifecycle_cashflow"]["seasonality_source"] == "default(no_seasonality)"
    assert all(x == 1.0 for x in rep_none.meta["lifecycle_cashflow"]["seasonality_curve"])
    lc_ui_none = flows.lifecycle_for(p_none, c_none, None, prof)
    assert lc_ui_none["seasonality_source"] == "default(no_seasonality)"

    # 2) 显式 seasonality.enabled=False（即使附带 opening_month）
    p_off = copy.deepcopy(make_legacy_params())
    p_off.extras = {
        "seasonality": {"enabled": False, "opening_month": 11},
        "lease_contract": {"enabled": True, "lease_term_months": 36},
    }
    c_off = compute(p_off, prof)
    lc_direct = simulate_lifecycle_cashflow(c_off, p_off, category_key="milk_tea")
    assert lc_direct["seasonality_source"] == "default(no_seasonality)"
    rep_off = build_report({"profile": prof, "params": p_off, "calc": c_off}, c_off)
    assert rep_off.meta["lifecycle_cashflow"]["seasonality_source"] == "default(no_seasonality)"

    # 3) 显式 seasonality.enabled=True → 使用 milk_tea 季节曲线
    p_on = copy.deepcopy(make_legacy_params())
    p_on.extras = {
        "seasonality": {"enabled": True, "opening_month": 11},
        "lease_contract": {"enabled": True, "lease_term_months": 36},
    }
    c_on = compute(p_on, prof)
    rep_on = build_report({"profile": prof, "params": p_on, "calc": c_on}, c_on)
    assert rep_on.meta["lifecycle_cashflow"]["seasonality_source"].endswith("milk_tea.seasonality_curve")


# ---------------------------------------------------------------------------
# Bug 4 & Detail 4：ranking.score_candidate 不回退幸存者 payback_p50；0 投入得 100 分
# ---------------------------------------------------------------------------


def test_ranking_does_not_resurrect_conditional_payback_when_overall_is_none():
    prof = UserProfile(category="奶茶", store_type="community", budget=300000, risk_preference="balanced")
    params = copy.deepcopy(make_legacy_params())
    params.monthly_rent = 36000.0  # >90% 不可回本
    calc = compute(params, prof)
    mc = flows.monte_carlo_for(prof, params, calc)
    assert mc["unrecoverable_prob"] > 0.50
    assert mc["payback_overall_p50"] is None
    assert mc["payback_p50"] is not None  # 条件子样本仍有有限值

    scored = score_candidate(label="高危店", profile=prof, params=params, calc=calc, monte_carlo=mc)
    assert scored["payback_overall_p50"] is None
    assert scored["dimensions"]["payback_speed"] == 0.0


def test_ranking_zero_initial_investment_gets_full_payback_speed_score():
    prof = UserProfile(category="奶茶", store_type="community", risk_preference="balanced")
    params = copy.deepcopy(make_legacy_params())
    params.deposit_months = 0
    params.franchise_fee = 0.0
    params.decoration_cost_per_sqm = 0.0
    params.equipment_cost = 0.0
    params.initial_material_cost = 0.0
    params.other_initial_cost = 0.0
    calc = compute(params, prof)
    assert calc.payback_months == 0.0
    scored = score_candidate(label="零投入", profile=prof, params=params, calc=calc)
    assert scored["dimensions"]["payback_speed"] == 100.0


# ---------------------------------------------------------------------------
# Bug 5：rent_free_covers_property=True 精确按免租期减免物业费
# ---------------------------------------------------------------------------


def test_rent_free_covers_property_exact_pre_open_and_spillover():
    prof = UserProfile(category="奶茶", store_type="community")

    # 装修 3 月 > 免租 1 月 → 仅 1 月免物业费，超出免租期的 2 个月收 4,000 元物业费
    p1 = copy.deepcopy(make_legacy_params())
    p1.extras = {
        "lease_contract": {
            "enabled": True,
            "lease_term_months": 12,
            "pre_open_decoration_months": 3.0,
            "rent_free_months": 1.0,
            "property_fee_per_month": 2000.0,
            "rent_free_covers_property": True,
        }
    }
    lc1 = simulate_lifecycle_cashflow(compute(p1, prof), p1)
    assert lc1["pre_open_property_burn"] == pytest.approx(4000.0, abs=0.01)

    # 装修 1 月 < 免租 3.5 月（顺延 2.5 个经营月）→ 经营第 1/2 月免物业费，第 3 月收 50%（1,000），第 4 月全额（2,000）
    p2 = copy.deepcopy(make_legacy_params())
    p2.extras = {
        "lease_contract": {
            "enabled": True,
            "lease_term_months": 12,
            "pre_open_decoration_months": 1.0,
            "rent_free_months": 3.5,
            "property_fee_per_month": 2000.0,
            "rent_free_covers_property": True,
        }
    }
    lc2 = simulate_lifecycle_cashflow(compute(p2, prof), p2)
    assert lc2["pre_open_property_burn"] == pytest.approx(0.0, abs=0.01)
    rows = lc2["monthly_series"]
    assert rows[0]["property_fee"] == pytest.approx(0.0, abs=0.01)
    assert rows[1]["property_fee"] == pytest.approx(0.0, abs=0.01)
    assert rows[2]["property_fee"] == pytest.approx(1000.0, abs=0.01)
    assert rows[3]["property_fee"] == pytest.approx(2000.0, abs=0.01)


# ---------------------------------------------------------------------------
# Bug 7：租约与加盟双合同续约费累加 + 独立翻新周期不错配
# ---------------------------------------------------------------------------


def test_lease_and_franchise_renewal_sum_and_independent_renovations():
    prof = UserProfile(category="奶茶", store_type="community")
    params = copy.deepcopy(make_legacy_params())
    params.extras = {
        "lease_contract": {
            "enabled": True,
            "lease_term_months": 36,
            "annual_renewal_fee": 5000.0,
            "mandatory_renovation_cycle_months": 24,
            "renovation_cost": 0.0,
        },
        "franchise_contract": {
            "enabled": True,
            "authorization_months": 36,
            "annual_renewal_fee": 10000.0,
            "mandatory_renovation_cycle_months": 36,
            "renovation_cost": 60000.0,
        },
    }
    lc = simulate_lifecycle_cashflow(compute(params, prof), params)
    assert lc["total_annual_renewal_fee"] == pytest.approx(15000.0 * 3, abs=0.01)
    assert lc["monthly_series"][23]["renovation_cost"] == pytest.approx(0.0, abs=0.01)
    assert lc["monthly_series"][35]["renovation_cost"] == pytest.approx(60000.0, abs=0.01)


# ---------------------------------------------------------------------------
# Bug 8：ria.calc 顶层导出完整性
# ---------------------------------------------------------------------------


def test_ria_calc_exports_lifecycle_symbols():
    assert callable(simulate_lifecycle_cashflow)
    assert callable(normalize_lease_contract)
    assert callable(normalize_franchise_contract)
    assert callable(load_contract_rules_config)
    assert CONTRACT_RULES_PATH.name == "contract_rules.yaml"
    assert isinstance(DEFAULT_CONTRACT_RULES, dict)


# ---------------------------------------------------------------------------
# Detail 1 / 2 / 3：双渠道归因闭合、加盟押金回落、对比推导红线拦截
# ---------------------------------------------------------------------------


def test_dual_channel_exact_actual_has_zero_structure_and_consistency_variance():
    prov = MockLocationProvider()
    snap = prov.fetch_snapshot(prov.resolve_sites("社区")[0], "202609")
    prof = UserProfile(category="奶茶", store_type="community", budget=300000)
    params = copy.deepcopy(make_legacy_params())
    params.daily_customers = 0.0
    params.average_order_value = 0.0
    params.extras = {
        "channel_model": {
            "enabled": True,
            "delivery_share": 0.40,
            "delivery_aov_multiplier": 1.15,
            "delivery_commission_rate": 0.20,
            "packaging_cost_per_order": 1.5,
        }
    }
    ref = flows.make_reference_store(150.0, snap.daily_traffic["workday"], 25.0)
    est = estimate(snap, prof, params, reference_store=ref)
    synced = flows.sync_channel_model(params, est)
    calc = compute(synced, prof, revenue_inputs=est.to_financial_inputs())
    actual = {
        "operating_days": 30.0,
        "actual_daily_customers": est.daily_customers.base,
        "actual_aov": est.average_order_value.base,
        "actual_monthly_revenue": calc.monthly_revenue,
        "actual_monthly_total_cost": calc.monthly_total_cost,
        "actual_fixed_cost": calc.fixed_monthly_costs,
        "actual_monthly_net_profit": calc.monthly_net_profit,
    }
    attr = attribute_profit_variance(calc, est, actual)
    assert attr["profit_error"] == pytest.approx(0.0, abs=1e-6)
    assert attr["delta_revenue_structure"] == pytest.approx(0.0, abs=1e-4)
    assert attr["delta_consistency"] == pytest.approx(0.0, abs=1e-4)


def test_franchise_trap_falls_back_to_params_franchise_deposit():
    prof = UserProfile(category="奶茶", store_type="community", budget=300000)
    params = copy.deepcopy(make_legacy_params())
    params.franchise_deposit = 80000.0  # > 2 个月租金 30,000
    params.extras = {
        "franchise_contract": {
            "enabled": True,
            "authorization_months": 60,
            "protection_radius_m": 1000,
            "deposit_non_refundable": True,
        }
    }
    calc = compute(params, prof)
    risks = evaluate_risks(prof, calc, params=params)
    assert "FRANCHISE_CONTRACT_TRAP" in [r.code for r in risks]


def test_comparison_derived_ranking_marks_unrecoverable_red_blocked_out_of_pareto():
    prov = MockLocationProvider()
    sites = prov.resolve_sites("")
    prof = UserProfile(category="奶茶", store_type="mall", budget=300000, risk_preference="balanced")

    p_good = copy.deepcopy(make_legacy_params())
    c_good = compute(p_good, prof)

    # 亏钱且初始投入更低（200k < 305k）：若未标红线会错误进入帕累托前沿
    p_bad = copy.deepcopy(make_legacy_params())
    p_bad.franchise_fee = 0.0
    p_bad.equipment_cost = 10000.0
    p_bad.monthly_rent = 45000.0
    c_bad = compute(p_bad, prof)
    assert c_bad.total_initial_investment < c_good.total_initial_investment
    assert c_bad.payback_months is None

    v1 = PlanVersion(version_id="v1", plan_id="p1", version_no=1, label="好店", profile=prof, site=sites[0], params=p_good, calc=c_good)
    v2 = PlanVersion(version_id="v2", plan_id="p1", version_no=2, label="低投入亏钱店", profile=prof, site=sites[1], params=p_bad, calc=c_bad)
    cmp_res = build_comparison([(v1, "方案"), (v2, "方案")])
    report = build_report(v1, c_good, comparisons=cmp_res)
    rk = report.meta["site_ranking"]
    by_id = {row["candidate_id"]: row for row in rk["ranking"]}
    assert by_id["v2"]["gate_status"] == "red_blocked"
    assert by_id["v2"]["is_pareto_optimal"] is False
    assert by_id["v1"]["rank"] < by_id["v2"]["rank"]


def test_irr_and_npv_numerical_edge_cases():
    import math
    from ria.calc.lifecycle import _npv, _solve_irr_monthly

    # 高正折现率远期安全截断不溢出
    val = _npv([-100.0] + [1.0] * 1000, 10.0)
    assert math.isfinite(val)
    assert val == pytest.approx(-100.0 + 1.0 / 10.0, abs=1e-6)
    # 极端长序列负折现率下溢返回 NaN，不抛异常
    assert math.isnan(_npv([-1e200] + [0.0] * 999 + [1.0], -0.6))
    # 零 IRR、网格精确根、反号现金流、无实根、极端下溢无实根
    assert _solve_irr_monthly([-100.0, 50.0, 50.0]) == pytest.approx(0.0, abs=1e-9)
    assert _solve_irr_monthly([-100.0, 200.0]) == pytest.approx(1.0, abs=1e-9)
    assert _solve_irr_monthly([100.0, -110.0]) == pytest.approx(0.1, abs=1e-9)
    assert _solve_irr_monthly([-100.0, 300.0, -250.0]) is None
    assert _solve_irr_monthly([-1e200] + [0.0] * 999 + [1e-200]) is None


def test_actuals_review_table_note_softens_forbidden_words():
    prof = UserProfile(category="奶茶", store_type="community", budget=300000)
    params = copy.deepcopy(make_legacy_params())
    calc = compute(params, prof)
    v = PlanVersion(
        version_id="v1",
        plan_id="p1",
        version_no=1,
        label="复盘测试",
        profile=prof,
        params=params,
        calc=calc,
        extra={
            "actuals_review": {
                "has_actuals": True,
                "count": 1,
                "latest_month": "2026-10",
                "attributions": [
                    {
                        "month": "2026-10",
                        "predicted_revenue": 81000.0,
                        "actual_revenue": 82000.0,
                        "predicted_profit": 17150.0,
                        "actual_profit": 18000.0,
                        "profit_error": 850.0,
                        "revenue_mape": 0.012,
                        "delta_traffic": 500.0,
                        "delta_aov": 200.0,
                        "delta_variable_cost": 150.0,
                        "delta_fixed_cost": 0.0,
                        "primary_driver": "客流与营业天数",
                        "note": "绝对稳赚不赔，肯定赚且保证回本",
                    }
                ],
                "empirical_calibration": {
                    "enabled": False,
                    "sample_count": 1,
                    "min_samples": 3,
                    "applied": False,
                    "effective_factor": 1.0,
                    "suggested_factor": 1.0,
                    "note": "样本不足",
                },
            }
        },
    )
    report = build_report(v, calc)
    for forbidden in ("稳赚", "肯定赚", "绝对", "保证回本"):
        assert forbidden not in report.markdown
