"""P1 复核缺陷回归测试集（覆盖全部 8 个实质性 Bug + 4 个细节口径修正）。

对应 P1 复核整改清单：
1. 双渠道外卖包材计入变动成本（不塞入 fixed_monthly_costs），三情景/现金流/逆向保本口径一致；
2. 双渠道下日客流与保本/逆向保本同口径（精确保本点 safety_margin=0，目标客流回代误差 < 0.01 月）；
3. 淡旺季时间轴 payback_hit 精确命中第 ceil(payback_month) 个经营月（含小数/整数/0 初始投入）；
4. 无 revenue 场景下 builder / risks / UI 辅助函数按 profile.category 对齐同一季节曲线；
5. seasonality={"enabled": False, "opening_month": 11} 严格关闭淡旺季风险、时间轴与蒙特卡洛季节系数；
6. 仅回填微观曝光评分（exposure_will_apply）时同步缩放 capture_rate；
7. 双渠道开启时产能检查与 cap_at_capacity 计入骑行可达修正，确保 total_daily_orders <= Q_max；
8. CachingLocationProvider.fetch_snapshot 缓存键区分 reach_modes（walk vs walk+bike）；
9. 蒙特卡洛全样本无条件回本分位（payback_overall_p50/p90）避免高不可回本率幸存者偏差；
10. params.extras["monte_carlo"] 支持 n_trials / seed 覆盖，且报告表格标题动态展示模拟次数；
11. 蒙特卡洛启用淡旺季时回本周期与 simulate_cashflow_timeline 逐月一致；
12. flows.field_audit_preview 读取 params.extras["channel_model"] 同步 rider_access 关键风险判断。
"""
from __future__ import annotations

import copy
import math

import pytest

from ria.calc import (
    compute,
    make_legacy_params,
    run_monte_carlo,
    simulate_cashflow_timeline,
)
from ria.calc.montecarlo import _seasonal_payback_trial
from ria.contracts import UserProfile
from ria.location import MockLocationProvider
from ria.location.cache import CachingLocationProvider, LocationStore
from ria.report.builder import build_report
from ria.report.reverse_stress import evaluate_reverse_stress
from ria.report.risks import evaluate_risks
from ria.revenue import estimate
from ria.ui import flows


def _mock_snapshot(query: str):
    provider = MockLocationProvider()
    sites = provider.resolve_sites(query)
    return provider.fetch_snapshot(sites[0], "202609")


# ---------------------------------------------------------------------------
# Bug 1：双渠道外卖包材变动化 + 逆向保本客流同口径
# ---------------------------------------------------------------------------


def test_dual_channel_packaging_is_variable_and_reverse_stress_consistent():
    snap = _mock_snapshot("社区")
    profile = UserProfile(
        category="奶茶", store_type="community", budget=300000.0, risk_preference="balanced"
    )
    params = copy.deepcopy(make_legacy_params())
    params.store_area = 40.0
    params.employees = 3
    params.daily_customers = 0.0
    params.average_order_value = 0.0
    params.monthly_packaging = 400.0
    params.extras = {
        "channel_model": {
            "enabled": True,
            "delivery_share": 0.40,
            "delivery_aov_multiplier": 1.10,
            "delivery_commission_rate": 0.20,
            "packaging_cost_per_order": 2.0,
        }
    }
    ref = flows.make_reference_store(150.0, snap.daily_traffic["workday"], 25.0)
    est = estimate(snap, profile, params, reference_store=ref)
    synced = flows.sync_channel_model(params, est)
    calc = compute(synced, profile, revenue_inputs=est.to_financial_inputs())

    # 1) 固定月成本仅含固定包材 400，不含随外卖单量变动的外卖包材费
    expected_fixed = (
        params.monthly_rent
        + params.employees * params.average_salary
        + params.monthly_utilities
        + params.monthly_other_cost
        + params.monthly_packaging
    )
    assert calc.fixed_monthly_costs == pytest.approx(expected_fixed, abs=1e-6)
    ch = est.extra["channels"]
    pkg_item = calc.monthly_item("monthly_packaging")
    assert pkg_item is not None
    assert pkg_item.amount == pytest.approx(
        400.0 + ch["monthly_delivery_orders"] * 2.0, rel=1e-4
    )
    assert calc.monthly_total_cost == pytest.approx(
        sum(item.amount for item in calc.monthly_cost_items), abs=1e-6
    )

    # 2) 悲观情景（客流 ×0.8，食材率 +2pp）：外卖包材随单量同比例缩减，不按 100% 稳态硬扣
    pess = calc.get_scenario("pessimistic")
    assert pess is not None
    base_var_rate = (calc.monthly_total_cost - calc.fixed_monthly_costs) / calc.monthly_revenue
    expected_pess_cost = calc.fixed_monthly_costs + pess.monthly_revenue * (base_var_rate + 0.02)
    assert pess.monthly_total_cost == pytest.approx(expected_pess_cost, abs=0.05)

    # 3) 双渠道下 params_snapshot["daily_customers"] 与 est.daily_customers.base 同口径
    assert calc.params_snapshot["daily_customers"] == pytest.approx(est.daily_customers.base, abs=1e-6)

    # 4) 精确保本点：安全边际必须等于 0.0（不因渠道系数出现虚负安全边际）
    params_be = copy.deepcopy(synced)
    params_be.monthly_rent = float(synced.monthly_rent) + float(calc.monthly_net_profit)
    calc_be = compute(params_be, profile, revenue_inputs=est.to_financial_inputs())
    assert calc_be.monthly_net_profit == pytest.approx(0.0, abs=1e-4)
    rs_be = evaluate_reverse_stress(calc_be, params_be, profile=profile, revenue=est)
    assert rs_be["safety_margin_pct"] == pytest.approx(0.0, abs=1e-4)

    # 5) 逆向目标回本所需日客流代回双渠道模型，回本周期误差 < 0.01 个月
    rs = evaluate_reverse_stress(calc, synced, profile=profile, revenue=est)
    req_q = rs["required_daily_customers"]
    target_m = rs["target_payback_months"]
    assert req_q is not None and req_q > 0
    ri_req = est.to_financial_inputs()
    scale = req_q / est.daily_customers.base
    for lv in ("low", "base", "high"):
        ri_req["daily_customers"][lv] = req_q
        ri_req["monthly_revenue"][lv] = est.monthly_revenue.base * scale
    calc_req = compute(synced, profile, revenue_inputs=ri_req)
    assert calc_req.payback_months is not None
    assert abs(calc_req.payback_months - target_m) < 0.01


# ---------------------------------------------------------------------------
# Bug 2：cashflow.py payback_hit 精确命中回本月份
# ---------------------------------------------------------------------------


def test_cashflow_payback_hit_marks_exact_payback_month():
    # 小数回本（~15.82 月 → 第 16 月命中）
    params = make_legacy_params()
    calc = compute(params)
    tl = simulate_cashflow_timeline(calc, params, opening_month=4, category_key="milk_tea")
    pb = tl["seasonal_payback_month"]
    assert pb is not None and pb % 1 != 0
    hits = [row["month_index"] for row in tl["monthly_series"] if row["payback_hit"]]
    assert hits == [math.ceil(pb)]

    # 整数回本（初始投入恰好为稳态月净利的整数倍 → 第 N 月命中且仅命中 1 次）
    p_exact = copy.deepcopy(make_legacy_params())
    p_exact.deposit_months = 0
    p_exact.franchise_fee = 0.0
    p_exact.decoration_cost_per_sqm = 0.0
    p_exact.equipment_cost = 0.0
    p_exact.initial_material_cost = 0.0
    c_base = compute(p_exact)
    p_exact.other_initial_cost = c_base.monthly_net_profit * 5.0
    c_exact = compute(p_exact)
    tl_exact = simulate_cashflow_timeline(c_exact, p_exact, opening_month=1, seasonality_curve=[1.0] * 12)
    assert tl_exact["seasonal_payback_month"] == pytest.approx(5.0, abs=1e-4)
    assert [row["month_index"] for row in tl_exact["monthly_series"] if row["payback_hit"]] == [5]


# ---------------------------------------------------------------------------
# Bug 4 & Bug 5：seasonality 显式关闭 & revenue=None 品类曲线对齐
# ---------------------------------------------------------------------------


def test_seasonality_explicit_disabled_respected_everywhere():
    profile = UserProfile(category="奶茶", store_type="community", risk_preference="balanced")
    params = copy.deepcopy(make_legacy_params())
    params.monthly_rent = 26000.0
    params.working_capital = 8000.0
    params.ramp_curve = [0.7, 0.85, 0.95]
    params.extras = {"seasonality": {"enabled": False, "opening_month": 11}}
    calc = compute(params, profile)

    risks = evaluate_risks(profile, calc, params=params)
    assert "SEASONAL_CASH_CRUNCH" not in [r.code for r in risks]

    report = build_report({"profile": profile, "params": params, "calc": calc}, calc)
    assert report.meta["cashflow_timeline"] is None
    assert "SEASONAL_CASH_CRUNCH" not in [r.code for r in report.risks]

    mc = run_monte_carlo(calc, None, params, profile, n_trials=500, category_key="milk_tea")
    assert mc["seasonality_enabled"] is False


def test_revenue_none_uses_profile_category_seasonality_consistently():
    profile = UserProfile(category="奶茶", store_type="community", risk_preference="balanced")
    params = copy.deepcopy(make_legacy_params())
    params.monthly_rent = 26000.0
    params.working_capital = 8000.0
    params.ramp_curve = [0.7, 0.85, 0.95]
    params.extras = {"seasonality": {"enabled": True, "opening_month": 11}}
    calc = compute(params, profile)

    report = build_report({"profile": profile, "params": params, "calc": calc}, calc, revenue=None)
    tl = report.meta["cashflow_timeline"]
    assert tl is not None
    assert tl["seasonality_source"].endswith("milk_tea.seasonality_curve")
    assert tl["working_capital_breached"] is True
    assert "SEASONAL_CASH_CRUNCH" in [r.code for r in report.risks]

    ui_tl = flows.cashflow_timeline_for(params, calc, None, profile=profile)
    assert ui_tl["seasonality_source"] == tl["seasonality_source"]
    assert ui_tl["peak_operating_deficit"] == pytest.approx(tl["peak_operating_deficit"], abs=1e-6)


# ---------------------------------------------------------------------------
# Bug 6：微观曝光修正同步更新 capture_rate
# ---------------------------------------------------------------------------


def test_micro_exposure_updates_capture_rate_proportionally():
    snap = _mock_snapshot("社区")
    profile = UserProfile(category="奶茶", store_type="community")
    ref = flows.make_reference_store(150.0, snap.daily_traffic["workday"], 25.0)
    est_base = estimate(snap, profile, make_legacy_params(), reference_store=ref)

    p_low_exp = copy.deepcopy(make_legacy_params())
    p_low_exp.extras = {
        "field_audit": {
            "micro_exposure": {
                "visibility_cone": 1,
                "main_flow_side": 1,
                "storefront_width_access": 1,
                "sun_shade_side": 1,
            }
        }
    }
    est_exp = estimate(snap, profile, p_low_exp, reference_store=ref)
    assert est_exp.daily_customers.base == pytest.approx(est_base.daily_customers.base * 0.75, abs=0.05)
    assert est_exp.capture_rate is not None and est_base.capture_rate is not None
    assert est_exp.capture_rate.base == pytest.approx(est_base.capture_rate.base * 0.75, abs=1e-4)


# ---------------------------------------------------------------------------
# Bug 7：双渠道骑行可达修正计入产能检查与封顶
# ---------------------------------------------------------------------------


def test_capacity_check_and_cap_respect_bike_reach_factor():
    snap = copy.deepcopy(_mock_snapshot("商场"))
    snap.reach["bike"] = {"10": 10.0}  # 相对 5 km² 参考 → bike_reach_factor ≈ 1.1487
    profile = UserProfile(category="奶茶", store_type="mall")

    # 1) cap_at_capacity=True 时，实际 total_daily_orders 必须严格 <= Q_max
    p_cap = copy.deepcopy(make_legacy_params())
    p_cap.store_area = 10.0
    p_cap.employees = 1  # Q_max = min(140, 120) = 120
    p_cap.extras = {
        "channel_model": {
            "enabled": True,
            "delivery_share": 0.50,
            "delivery_aov_multiplier": 1.10,
            "cap_at_capacity": True,
        }
    }
    ref_hi = flows.make_reference_store(200.0, snap.daily_traffic["workday"], 25.0)
    est_cap = estimate(snap, profile, p_cap, reference_store=ref_hi)
    assert est_cap.extra["channels"]["total_daily_orders"] <= 120.0 + 1e-6

    # 2) 原需求 <= Q_max 但叠加骑行加成后 total_daily_orders > Q_max → 必须触发 base 级超载
    p_near = copy.deepcopy(p_cap)
    p_near.extras["channel_model"]["cap_at_capacity"] = False
    ref_near = flows.make_reference_store(118.0, snap.daily_traffic["workday"], 25.0)
    est_near = estimate(snap, profile, p_near, reference_store=ref_near)
    assert est_near.daily_customers.base <= 120.0
    assert est_near.extra["channels"]["total_daily_orders"] > 120.0
    assert est_near.extra["capacity"]["exceeded"] == "base"


# ---------------------------------------------------------------------------
# Bug 8：位置缓存键区分 reach_modes，不返回缺失 bike 的旧缓存
# ---------------------------------------------------------------------------


def test_location_cache_separates_reach_modes(tmp_path, monkeypatch):
    store = LocationStore(path=tmp_path / "cache.json")
    inner = MockLocationProvider()
    provider = CachingLocationProvider(inner, store=store, cache_enabled=True)
    site = [s for s in provider.resolve_sites("成都春熙路") if s.type == "mall"][0]

    # 预先写入一条旧的仅含 walk 的缓存（模拟 P0 遗留缓存）
    old_snap = inner.fetch_snapshot(site, "202609")
    old_snap_dict = old_snap.to_dict()
    old_snap_dict["reach"].pop("bike", None)
    from ria.location.cache import site_cache_params

    store.set(provider.name, "fetch_snapshot", site_cache_params(site), "202609", old_snap_dict)
    store.save()

    # mock 模式默认需要 walk+bike，不应命中旧 walk-only 缓存
    fresh = provider.fetch_snapshot(site, "202609")
    assert "bike" in fresh.reach and fresh.reach["bike"]["10"] == pytest.approx(6.74)

    # 改变 RIA_LOCATION_REACH_MODES（加入 drive）应触发新缓存键并获取 drive
    monkeypatch.setenv("RIA_LOCATION_REACH_MODES", "walk,bike,drive")
    with_drive = provider.fetch_snapshot(site, "202609")
    assert "drive" in with_drive.reach


# ---------------------------------------------------------------------------
# Detail 1 / 2 / 3 / 4：蒙特卡洛幸存者偏差、动态标题/extras、季节回本一致、preview 读 params
# ---------------------------------------------------------------------------


def test_mc_overall_payback_unconditional_and_dynamic_title_and_extras():
    profile = UserProfile(category="奶茶", store_type="community", risk_preference="balanced")
    params = copy.deepcopy(make_legacy_params())
    params.monthly_rent = 36000.0  # 高租 → >90% 不可回本
    params.extras = {"monte_carlo": {"enabled": True, "n_trials": 600, "seed": 42}}
    calc = compute(params, profile)

    report = build_report({"profile": profile, "params": params, "calc": calc}, calc)
    mc = report.meta["monte_carlo"]
    assert mc["n_trials"] == 600 and mc["seed"] == 42
    assert mc["unrecoverable_prob"] > 0.50
    assert mc["payback_overall_p50"] is None
    assert mc["payback_overall_p90"] is None
    assert "概率压力测试（蒙特卡洛 600 次模拟）" in report.markdown
    assert "回本周期 P50 / P90（全样本，月）" in report.markdown
    assert "不可回本 / 不可回本" in report.markdown
    assert "仅可回本样本" in report.markdown


def test_mc_seasonal_payback_matches_cashflow_timeline():
    profile = UserProfile(category="奶茶", store_type="community", risk_preference="balanced")
    params = copy.deepcopy(make_legacy_params())
    params.ramp_months = 3
    params.ramp_start_ratio = 0.5
    params.extras = {"seasonality": {"enabled": True, "opening_month": 11}}
    calc = compute(params, profile)
    tl = simulate_cashflow_timeline(calc, params, opening_month=11, category_key="milk_tea")

    vr = (calc.monthly_total_cost - calc.fixed_monthly_costs) / calc.monthly_revenue
    contrib = calc.monthly_revenue * (1.0 - vr)
    pb = _seasonal_payback_trial(
        calc.total_initial_investment,
        contrib,
        calc.fixed_monthly_costs,
        calc.monthly_net_profit,
        calc.ramp,
        tl["seasonality_curve"],
        11,
        600,
    )
    assert pb is not None
    assert round(pb, 4) == pytest.approx(tl["seasonal_payback_month"], abs=1e-4)

    # 低食材率（低于 clamp_low=0.05）不导致负 other_rate
    p_low = copy.deepcopy(make_legacy_params())
    p_low.material_cost_ratio = 0.01
    c_low = compute(p_low, profile)
    mc_low = run_monte_carlo(c_low, None, p_low, profile, n_trials=500)
    assert mc_low["profit_p50"] > 0


def test_field_audit_preview_respects_params_channel_model():
    snap = _mock_snapshot("商场")
    profile = UserProfile(category="奶茶", store_type="mall")
    raw = flows.build_field_audit_raw({"rider_access": "fail_blocking"}, None)

    # 奶茶商场店默认外卖占比 25% < 30% → rider_access 不标关键风险
    prev_default = flows.field_audit_preview(raw, profile, snap, store_type="mall")
    assert prev_default is not None and prev_default["property"]["key_risks"] == []

    # params.extras["channel_model"] 提高外卖占比至 50% ≥ 30% → 预览标出 rider_access 关键风险
    params = copy.deepcopy(make_legacy_params())
    params.extras = {"channel_model": {"enabled": True, "delivery_share": 0.50}}
    prev_high = flows.field_audit_preview(raw, profile, snap, store_type="mall", params=params)
    assert prev_high is not None and len(prev_high["property"]["key_risks"]) == 1
    assert prev_high["property"]["key_risks"][0]["key"] == "rider_access"
