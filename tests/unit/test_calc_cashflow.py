"""P1-1 淡旺季 + 爬坡现金流时间轴单测（P1-AC-3）。

覆盖：
- 全部品类 12 个月季节系数均值 = 1.0（误差 < 1e-4）；
- 奶茶店冬季（11 月）开业叠加 3 个月爬坡的 peak_operating_deficit 严格大于春末（4 月）开业；
- 缺口大于 working_capital 时 working_capital_breached=True（供 risks 触发 SEASONAL_CASH_CRUNCH）；
- 逐月口径与引擎一致、回本月份、谷底月份、参数校验与异常边界。
"""
from __future__ import annotations

import copy

import pytest

from ria.calc import compute
from ria.calc.cashflow import (
    PAYBACK_HORIZON_MONTHS,
    simulate_cashflow_timeline,
    validate_seasonality_curve,
)
from ria.calc.defaults import make_legacy_params
from ria.contracts import CalcResult, CostParams, RiaValidationError, UserProfile
from ria.revenue import channels
from ria.revenue.fit import load_category_profiles_config

MILK_TEA_CURVE = [0.72, 0.78, 0.90, 1.02, 1.15, 1.24, 1.28, 1.25, 1.08, 0.96, 0.84, 0.78]


def _profitable_params() -> CostParams:
    """稳态月净利为正的基线参数（legacy 基线月净利 17150；启用 3 个月爬坡）。"""
    params = copy.deepcopy(make_legacy_params())
    params.ramp_months = 3
    params.ramp_start_ratio = 0.5
    return params


def test_ac3_all_category_seasonality_means_equal_one():
    cfg = load_category_profiles_config()
    categories = cfg["categories"]
    assert set(categories) == {"milk_tea", "coffee", "fast_food", "hotpot", "breakfast", "bakery", "generic"}
    for key, block in categories.items():
        curve = block["seasonality_curve"]
        assert len(curve) == 12, key
        assert all(float(x) > 0 for x in curve), key
        assert abs(sum(float(x) for x in curve) / 12.0 - 1.0) < 1e-4, key
    # 解析后的曲线均值同样守恒
    for key in categories:
        resolved = channels.resolve_category_p1_config(key)["seasonality_curve"]
        assert len(resolved) == 12 and abs(sum(resolved) / 12.0 - 1.0) < 1e-4


def test_ac3_winter_opening_has_larger_peak_deficit_than_spring():
    params = _profitable_params()
    calc = compute(params)
    assert calc.monthly_net_profit > 0
    winter = simulate_cashflow_timeline(calc, params, opening_month=11, category_key="milk_tea")
    spring = simulate_cashflow_timeline(calc, params, opening_month=4, category_key="milk_tea")
    assert winter["peak_operating_deficit"] > spring["peak_operating_deficit"] > 0
    # 冬季开业前 3 个月季节系数为 11/12/1 月（低季）
    assert winter["monthly_series"][0]["calendar_month"] == 11
    assert winter["monthly_series"][0]["season_factor"] == pytest.approx(0.84)
    assert winter["monthly_series"][1]["calendar_month"] == 12
    assert winter["trough_month"] is not None and winter["trough_month"] <= 3
    # 春末开业首月 4 月（旺季前）缺口更小
    assert spring["monthly_series"][0]["calendar_month"] == 4
    assert spring["monthly_series"][0]["season_factor"] == pytest.approx(1.02)


def test_ac3_working_capital_breached_flag_threshold():
    params = _profitable_params()
    calc = compute(params)
    winter = simulate_cashflow_timeline(calc, params, opening_month=11, category_key="milk_tea")
    deficit = winter["peak_operating_deficit"]
    # 流动资金为 0 → 缺口 > 0 → 击穿
    assert winter["working_capital"] == 0.0
    assert winter["working_capital_breached"] is True
    # 流动资金恰好覆盖缺口（+1 元）→ 不击穿
    enough = simulate_cashflow_timeline(
        calc, params, opening_month=11, category_key="milk_tea", working_capital=deficit + 1.0
    )
    assert enough["working_capital_breached"] is False
    # 略低于缺口 → 击穿
    short = simulate_cashflow_timeline(
        calc, params, opening_month=11, category_key="milk_tea", working_capital=deficit - 1.0
    )
    assert short["working_capital_breached"] is True
    # 显式参数 working_capital 优先于 params.working_capital
    params_wc = copy.deepcopy(params)
    params_wc.working_capital = deficit + 100.0
    auto = simulate_cashflow_timeline(calc, params_wc, opening_month=11, category_key="milk_tea")
    assert auto["working_capital"] == pytest.approx(deficit + 100.0)
    assert auto["working_capital_breached"] is False


def test_timeline_series_calendar_month_mapping_and_structure():
    params = _profitable_params()
    calc = compute(params)
    tl = simulate_cashflow_timeline(
        calc, params, seasonality_curve=MILK_TEA_CURVE, opening_month=11, horizon_months=6
    )
    assert tl["horizon_months"] == 6
    assert len(tl["monthly_series"]) == 6
    assert [row["calendar_month"] for row in tl["monthly_series"]] == [11, 12, 1, 2, 3, 4]
    assert tl["opening_month"] == 11
    # 逐月口径：首月 ramp 0.5 × season 0.84
    first = tl["monthly_series"][0]
    assert first["ramp_factor"] == pytest.approx(0.5)
    assert first["season_factor"] == pytest.approx(0.84)
    expected_rev = calc.monthly_revenue * 0.5 * 0.84
    assert first["revenue"] == pytest.approx(expected_rev, abs=0.02)
    variable_rate = (calc.monthly_total_cost - calc.fixed_monthly_costs) / calc.monthly_revenue
    expected_cash = expected_rev * (1 - variable_rate) - calc.fixed_monthly_costs
    assert first["net_cashflow"] == pytest.approx(expected_cash, abs=0.02)
    assert first["cumulative_operating"] == pytest.approx(expected_cash, abs=0.02)
    assert first["cumulative_cashflow"] == pytest.approx(expected_cash - calc.total_initial_investment, abs=0.02)
    assert tl["seasonality_source"] == "explicit"
    assert "季节系数" in (tl["source"].label or "") or "淡旺季" in (tl["source"].label or "")


def test_seasonal_payback_matches_manual_simulation():
    params = _profitable_params()
    calc = compute(params)
    tl = simulate_cashflow_timeline(
        calc, params, seasonality_curve=MILK_TEA_CURVE, opening_month=4, horizon_months=12
    )
    pb = tl["seasonal_payback_month"]
    assert pb is not None and pb > 0
    # 手工复算：累计现金流在第 ceil(pb) 月转正
    m = int(pb)
    row = tl["monthly_series"][m - 1] if m <= 12 else None
    if row is not None:
        assert row["cumulative_cashflow"] >= -1e-6
        if m > 1:
            prev = tl["monthly_series"][m - 2]
            assert prev["cumulative_cashflow"] < 0
    assert "累计回本" in tl["payback_note"]


def test_seasonal_payback_none_when_loss_making():
    params = copy.deepcopy(make_legacy_params())
    params.monthly_rent = 200000.0  # 巨额租金使稳态净利为负
    calc = compute(params)
    assert calc.monthly_net_profit < 0
    tl = simulate_cashflow_timeline(
        calc, params, seasonality_curve=MILK_TEA_CURVE, opening_month=1, horizon_months=6
    )
    assert tl["seasonal_payback_month"] is None
    assert "未转正" in tl["payback_note"] or "不可回本" in tl["payback_note"]
    assert tl["peak_operating_deficit"] > 0
    assert len(tl["monthly_series"]) == 6
    assert tl["trough_month"] == 6


def test_timeline_seasonality_from_params_and_category_fallback():
    params = _profitable_params()
    calc = compute(params)
    # params.extras.seasonality 覆盖曲线与开业月
    params2 = copy.deepcopy(params)
    params2.extras = {
        "seasonality": {
            "enabled": True,
            "opening_month": 7,
            "curve": [1.0] * 12,
        }
    }
    tl = simulate_cashflow_timeline(calc, params2, horizon_months=3)
    assert tl["opening_month"] == 7
    assert tl["seasonality_source"] == "params.extras.seasonality.curve"
    assert tl["monthly_series"][0]["season_factor"] == pytest.approx(1.0)
    # 未给曲线/未给 category_key → 全 1.0 无季节波动
    tl_flat = simulate_cashflow_timeline(calc, params, horizon_months=12)
    assert tl_flat["seasonality_source"] == "default(no_seasonality)"
    assert all(row["season_factor"] == 1.0 for row in tl_flat["monthly_series"])
    # tail 季节曲线也可由 category_key 提供
    tl_cat = simulate_cashflow_timeline(calc, params, category_key="火锅", horizon_months=12)
    assert tl_cat["seasonality_source"].endswith("hotpot.seasonality_curve")
    assert tl_cat["monthly_series"][0]["season_factor"] == pytest.approx(1.28)


def test_timeline_without_ramp_is_flat_amplitude_when_no_seasonality():
    params = copy.deepcopy(make_legacy_params())
    calc = compute(params)
    tl = simulate_cashflow_timeline(calc, params, opening_month=1, horizon_months=3)
    profits = [row["net_cashflow"] for row in tl["monthly_series"]]
    assert all(p == pytest.approx(calc.monthly_net_profit, abs=0.02) for p in profits)


def test_timeline_validation_errors():
    params = make_legacy_params()
    calc = compute(params)
    with pytest.raises(RiaValidationError):
        validate_seasonality_curve([1.0] * 11)
    with pytest.raises(RiaValidationError):
        validate_seasonality_curve([1.0] * 11 + [-1.0])
    with pytest.raises(RiaValidationError):
        validate_seasonality_curve([1.1] * 12)  # 均值 != 1
    assert validate_seasonality_curve([2.0] * 12, require_mean_one=False) == [2.0] * 12
    with pytest.raises(RiaValidationError):
        simulate_cashflow_timeline(calc, params, opening_month=0)
    with pytest.raises(RiaValidationError):
        simulate_cashflow_timeline(calc, params, opening_month=13)
    with pytest.raises(RiaValidationError):
        simulate_cashflow_timeline(calc, params, opening_month="二月")
    with pytest.raises(RiaValidationError):
        simulate_cashflow_timeline(calc, params, working_capital=-1.0)
    with pytest.raises(RiaValidationError):
        simulate_cashflow_timeline(calc, params, seasonality_curve=[0.5] * 12)
    with pytest.raises(RiaValidationError):
        simulate_cashflow_timeline("not-calc", params)  # type: ignore[arg-type]


def test_timeline_zero_revenue_and_short_horizon():
    params = make_legacy_params()
    params.daily_customers = 0.0
    calc = compute(params)
    tl = simulate_cashflow_timeline(calc, params, opening_month=3, horizon_months=2)
    assert len(tl["monthly_series"]) == 2
    assert tl["variable_cost_rate"] == 0.0
    assert tl["seasonal_payback_month"] is None
    assert tl["peak_operating_deficit"] > 0
    assert tl["working_capital_breached"] is True


def test_timeline_params_from_snapshot_and_parsing():
    params = _profitable_params()
    calc = compute(params)
    # 不传 params：从 calc.params_snapshot 恢复 working_capital 与 extras
    snap_params = copy.deepcopy(params)
    snap_params.working_capital = 100000.0
    snap_params.extras = {"seasonality": {"opening_month": 5, "curve": [1.0] * 12}}
    calc2 = compute(snap_params)
    calc_no_snapshot = copy.deepcopy(calc2)
    calc_no_snapshot.params_snapshot = {}
    tl = simulate_cashflow_timeline(calc_no_snapshot)
    assert tl["opening_month"] == 1
    assert tl["working_capital"] == 0.0
    tl2 = simulate_cashflow_timeline(calc2, snap_params)
    assert tl2["opening_month"] == 5
    assert tl2["working_capital"] == pytest.approx(100000.0)
    assert PAYBACK_HORIZON_MONTHS == 600
