"""旧 API（``investment_calculator``）基线回归 —— 0.4 节已完成 7 项的向后兼容（清单 1/2/3/4/5/6/9）。

基线（浮点容差 1e-6）：
- 初始投入 305,000（加盟费 80,000 + 押金 30,000 + 装修 60,000 + 设备 100,000 + 首批物料 15,000 + 其他 20,000）
- 月营收 81,000 / 月成本 63,850 / 月净利 17,150 / 利润率 0.2117283951
- 静态回本 17.7842565598 个月；月 ROI 0.0562295082 / 年化 0.6747540984
- 保本日客流 101.1396011396 → 向上取整 102；月保本营收 54,615.3846；固定成本 35,500
- 三情景月净利 29,624 / 17,150 / 5,324；回本 10.2957061842 / 17.7842565598 / 57.2877535687
- 预算 300,000 时超支 5,000
"""
from __future__ import annotations

import pytest

from investment_calculator import (
    InvestmentParameters,
    assess_budget,
    calculate_break_even,
    calculate_initial_investment,
    calculate_investment,
    calculate_monthly_performance,
    calculate_payback_period,
    calculate_roi,
    calculate_scenarios,
    calculate_sensitivity,
    to_cost_params,
    validate_parameters,
)
from ria.calc import compute, make_legacy_params
from ria.contracts import CostParams, RiaValidationError

TOL = 1e-6


def legacy_params(**overrides) -> InvestmentParameters:
    """main.py 里的旧默认示例参数（0.4 节基线）。"""
    values = dict(
        brand_name="Example Milk Tea Brand",
        store_area=40,
        employees=4,
        franchise_fee=80000,
        monthly_rent=10000,
        deposit_months=3,
        decoration_cost_per_sqm=1500,
        equipment_cost=100000,
        initial_material_cost=15000,
        other_initial_cost=20000,
        average_salary=5000,
        daily_customers=150,
        average_order_value=18,
        material_cost_ratio=0.35,
        monthly_utilities=2500,
        monthly_other_cost=3000,
    )
    values.update(overrides)
    return InvestmentParameters(**values)


# ---------------------------------------------------------------------------
# 初始投入 / 月 P&L
# ---------------------------------------------------------------------------


def test_initial_investment_matches_baseline():
    result = calculate_initial_investment(legacy_params())

    assert set(result) == {
        "franchise_fee",
        "rent_deposit",
        "decoration_cost",
        "equipment_cost",
        "initial_material_cost",
        "other_initial_cost",
        "total_initial_investment",
    }
    assert result["franchise_fee"] == pytest.approx(80000, abs=TOL)
    assert result["rent_deposit"] == pytest.approx(30000, abs=TOL)
    assert result["decoration_cost"] == pytest.approx(60000, abs=TOL)
    assert result["equipment_cost"] == pytest.approx(100000, abs=TOL)
    assert result["initial_material_cost"] == pytest.approx(15000, abs=TOL)
    assert result["other_initial_cost"] == pytest.approx(20000, abs=TOL)
    assert result["total_initial_investment"] == pytest.approx(305000, abs=TOL)


def test_monthly_performance_matches_baseline():
    result = calculate_monthly_performance(legacy_params())

    assert set(result) == {
        "monthly_revenue",
        "rent_cost",
        "labor_cost",
        "material_cost",
        "utilities_cost",
        "other_operating_cost",
        "total_monthly_cost",
        "monthly_profit",
        "profit_margin",
    }
    assert result["monthly_revenue"] == pytest.approx(81000, abs=TOL)
    assert result["rent_cost"] == pytest.approx(10000, abs=TOL)
    assert result["labor_cost"] == pytest.approx(20000, abs=TOL)
    assert result["material_cost"] == pytest.approx(28350, abs=TOL)
    assert result["utilities_cost"] == pytest.approx(2500, abs=TOL)
    assert result["other_operating_cost"] == pytest.approx(3000, abs=TOL)
    assert result["total_monthly_cost"] == pytest.approx(63850, abs=TOL)
    assert result["monthly_profit"] == pytest.approx(17150, abs=TOL)
    assert result["profit_margin"] == pytest.approx(0.2117283951, abs=TOL)


def test_monthly_performance_overrides_daily_customers_and_material_ratio():
    params = legacy_params()

    lower = calculate_monthly_performance(params, daily_customers=120)
    assert lower["monthly_revenue"] == pytest.approx(64800, abs=TOL)
    assert lower["material_cost"] == pytest.approx(64800 * 0.35, abs=TOL)
    assert lower["monthly_profit"] == pytest.approx(64800 - (35500 + 64800 * 0.35), abs=TOL)

    richer = calculate_monthly_performance(params, material_cost_ratio=0.30)
    assert richer["material_cost"] == pytest.approx(81000 * 0.30, abs=TOL)
    assert richer["monthly_profit"] == pytest.approx(81000 - (35500 + 81000 * 0.30), abs=TOL)


# ---------------------------------------------------------------------------
# 回本 / ROI
# ---------------------------------------------------------------------------


def test_payback_and_roi_match_baseline():
    params = legacy_params()
    investment = calculate_investment(params)

    assert investment["brand_name"] == params.brand_name
    assert investment["payback_months"] == pytest.approx(17.7842565598, abs=TOL)
    assert investment["initial_investment"]["total_initial_investment"] == pytest.approx(305000, abs=TOL)
    assert investment["monthly_performance"]["monthly_profit"] == pytest.approx(17150, abs=TOL)

    roi = calculate_roi(
        investment["initial_investment"]["total_initial_investment"],
        investment["monthly_performance"]["monthly_profit"],
    )
    assert roi["monthly_roi"] == pytest.approx(0.0562295082, abs=TOL)
    assert roi["annual_roi"] == pytest.approx(0.6747540984, abs=TOL)


def test_payback_period_is_none_when_profit_not_positive():
    assert calculate_payback_period(305000, 0) is None
    assert calculate_payback_period(305000, -100) is None
    assert calculate_payback_period(305000, 17150) == pytest.approx(17.7842565598, abs=TOL)


def test_roi_is_none_without_initial_investment():
    assert calculate_roi(0, 17150) is None


# ---------------------------------------------------------------------------
# 盈亏平衡 / 预算
# ---------------------------------------------------------------------------


def test_break_even_matches_baseline():
    result = calculate_break_even(legacy_params())

    assert result["break_even_daily_customers"] == pytest.approx(101.1396011396, abs=TOL)
    assert result["break_even_daily_customers_rounded"] == 102
    assert result["break_even_monthly_revenue"] == pytest.approx(54615.3846153846, abs=TOL)
    assert result["fixed_monthly_costs"] == pytest.approx(35500, abs=TOL)
    assert "message" not in result


def test_break_even_returns_none_with_message_when_no_contribution_margin():
    result = calculate_break_even(legacy_params(material_cost_ratio=1.0))

    assert result["break_even_daily_customers"] is None
    assert result["break_even_monthly_revenue"] is None
    assert result["fixed_monthly_costs"] == pytest.approx(35500, abs=TOL)
    assert "无法计算盈亏平衡点" in result["message"]


def test_budget_over_baseline():
    result = assess_budget(305000, 300000)

    assert result["budget"] == pytest.approx(300000, abs=TOL)
    assert result["status"] == "Over Budget"
    assert result["remaining_budget"] == 0
    assert result["exceeded_amount"] == pytest.approx(5000, abs=TOL)


def test_budget_within():
    result = assess_budget(305000, 400000)

    assert result["status"] == "Within Budget"
    assert result["remaining_budget"] == pytest.approx(95000, abs=TOL)
    assert result["exceeded_amount"] == 0


def test_budget_rejects_negative_amount():
    with pytest.raises(RiaValidationError, match="预算不能为负数"):
        assess_budget(305000, -1)


# ---------------------------------------------------------------------------
# 三情景
# ---------------------------------------------------------------------------


def test_scenarios_match_baseline():
    scenarios = calculate_scenarios(legacy_params())

    assert list(scenarios) == ["Optimistic", "Neutral", "Pessimistic"]
    expected = {
        "Optimistic": (180, 97200, 29624, 10.2957061842),
        "Neutral": (150, 81000, 17150, 17.7842565598),
        "Pessimistic": (120, 64800, 5324, 57.2877535687),
    }
    for name, (customers, revenue, profit, payback) in expected.items():
        data = scenarios[name]
        assert data["daily_customers"] == pytest.approx(customers, abs=TOL)
        assert data["monthly_revenue"] == pytest.approx(revenue, abs=TOL)
        assert data["monthly_profit"] == pytest.approx(profit, abs=TOL)
        assert data["payback_months"] == pytest.approx(payback, abs=TOL)
        assert set(data) == {
            "daily_customers",
            "monthly_revenue",
            "rent_cost",
            "labor_cost",
            "material_cost",
            "utilities_cost",
            "other_operating_cost",
            "total_monthly_cost",
            "monthly_profit",
            "profit_margin",
            "payback_months",
        }
    assert scenarios["Optimistic"]["material_cost"] == pytest.approx(97200 * 0.33, abs=TOL)
    assert scenarios["Pessimistic"]["material_cost"] == pytest.approx(64800 * 0.37, abs=TOL)


# ---------------------------------------------------------------------------
# 校验与敏感性
# ---------------------------------------------------------------------------


def test_validate_parameters_accepts_baseline_and_returns_true():
    assert validate_parameters(legacy_params()) is True


def test_validate_parameters_rejects_zero_area_and_zero_aov_with_chinese_message():
    with pytest.raises(ValueError) as area_error:
        validate_parameters(legacy_params(store_area=0))
    assert "面积必须大于 0" in str(area_error.value)
    assert isinstance(area_error.value, RiaValidationError)

    with pytest.raises(RiaValidationError, match="客单价必须大于 0"):
        validate_parameters(legacy_params(average_order_value=0))


def test_sensitivity_default_levels_are_adaptive_around_base():
    default_levels = calculate_sensitivity(legacy_params())
    assert [item["daily_customers"] for item in default_levels] == pytest.approx(
        [90, 120, 150, 180, 210], abs=TOL
    )
    assert default_levels[0]["monthly_profit"] == pytest.approx(-3910, abs=TOL)
    assert default_levels[0]["payback_months"] is None
    assert default_levels[2]["monthly_profit"] == pytest.approx(17150, abs=TOL)
    assert default_levels[4]["monthly_profit"] == pytest.approx(38210, abs=TOL)

    # 基准 500 人/日时档位随之上移，不再写死 80~200
    busy = calculate_sensitivity(legacy_params(daily_customers=500))
    assert [item["daily_customers"] for item in busy] == pytest.approx(
        [300, 400, 500, 600, 700], abs=TOL
    )
    assert all(item["daily_customers"] > 200 for item in busy[1:])


def test_sensitivity_explicit_levels_are_respected():
    results = calculate_sensitivity(legacy_params(), customer_levels=[100, 200])
    assert [item["daily_customers"] for item in results] == [100, 200]
    assert results[0]["monthly_revenue"] == pytest.approx(54000, abs=TOL)


# ---------------------------------------------------------------------------
# 旧 API ↔ 新引擎一致性
# ---------------------------------------------------------------------------


def test_engine_on_legacy_params_reproduces_legacy_results():
    params = legacy_params()
    result = compute(to_cost_params(params), level="base")

    investment = calculate_investment(params)
    monthly = investment["monthly_performance"]
    break_even = calculate_break_even(params)
    scenarios = calculate_scenarios(params)

    assert result.total_initial_investment == pytest.approx(
        investment["initial_investment"]["total_initial_investment"], abs=TOL
    )
    assert result.monthly_revenue == pytest.approx(monthly["monthly_revenue"], abs=TOL)
    assert result.monthly_total_cost == pytest.approx(monthly["total_monthly_cost"], abs=TOL)
    assert result.monthly_net_profit == pytest.approx(monthly["monthly_profit"], abs=TOL)
    assert result.profit_margin == pytest.approx(monthly["profit_margin"], abs=TOL)
    assert result.payback_months == pytest.approx(investment["payback_months"], abs=TOL)
    assert result.break_even_daily_customers == pytest.approx(
        break_even["break_even_daily_customers"], abs=TOL
    )
    assert result.break_even_daily_customers_rounded == 102
    assert result.break_even_monthly_revenue == pytest.approx(
        break_even["break_even_monthly_revenue"], abs=TOL
    )
    assert result.fixed_monthly_costs == pytest.approx(35500, abs=TOL)
    assert result.monthly_roi == pytest.approx(0.0562295082, abs=TOL)
    assert result.annual_roi == pytest.approx(0.6747540984, abs=TOL)
    for key, legacy_name in (("optimistic", "Optimistic"), ("neutral", "Neutral"), ("pessimistic", "Pessimistic")):
        scenario = result.scenarios[key]
        assert scenario.monthly_net_profit == pytest.approx(scenarios[legacy_name]["monthly_profit"], abs=TOL)
        assert scenario.payback_months == pytest.approx(scenarios[legacy_name]["payback_months"], abs=TOL)


def test_make_legacy_params_matches_full_engine_baseline():
    result = compute(make_legacy_params())

    assert result.total_initial_investment == pytest.approx(305000, abs=TOL)
    assert result.monthly_revenue == pytest.approx(81000, abs=TOL)
    assert result.monthly_total_cost == pytest.approx(63850, abs=TOL)
    assert result.monthly_net_profit == pytest.approx(17150, abs=TOL)
    assert result.payback_months == pytest.approx(17.7842565598, abs=TOL)
    assert result.cumulative_payback_month == pytest.approx(17.7842565598, abs=TOL)
    assert result.budget == pytest.approx(300000, abs=TOL)
    assert result.budget_status == "over"
    assert result.budget_exceeded == pytest.approx(5000, abs=TOL)
    assert result.ramp == []
    assert result.warnings == []


def test_to_cost_params_keeps_legacy_fields_and_zeroes_new_items():
    cp = to_cost_params(legacy_params())

    assert isinstance(cp, CostParams)
    assert cp.store_area == 40
    assert cp.daily_customers == 150
    assert cp.material_cost_ratio == 0.35
    assert cp.transfer_fee == 0
    assert cp.tax_rate == 0
    assert cp.ramp_months == 0
    assert cp.depreciation_months == 0
    assert cp.operating_days_per_month == 30
    # 已是 CostParams 时原样返回
    assert to_cost_params(cp) is cp
