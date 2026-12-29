"""基线 7 项回归（清单 1 / 2 / 3 / 4 / 5 / 6 / 9）。

基线口径由 `tests/unit/test_calc_legacy.py`（T1 建立、T9 维护）逐项固化，本文件把 7 项
用验收视角再固化一遍，防止后续改动在无人知晓时改变旧 API 默认结果。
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
)
from ria.calc import compute, make_legacy_params
from ria.contracts import CostParams, RiaValidationError

TOL = 1e-6
LEGACY_VALUES = dict(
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


def _legacy() -> InvestmentParameters:
    return InvestmentParameters(**LEGACY_VALUES)


def test_baseline_item01_initial_investment_breakdown():
    result = calculate_initial_investment(_legacy())
    expected = {
        "franchise_fee": 80000,
        "rent_deposit": 30000,
        "decoration_cost": 60000,
        "equipment_cost": 100000,
        "initial_material_cost": 15000,
        "other_initial_cost": 20000,
    }
    for key, value in expected.items():
        assert result[key] == pytest.approx(value, abs=TOL)
    assert result["total_initial_investment"] == pytest.approx(305000, abs=TOL)

    calc = compute(make_legacy_params())
    items = {item.key: item.amount for item in calc.initial_investment_items}
    assert calc.total_initial_investment == pytest.approx(305000, abs=TOL)
    assert items["franchise_fee"] == pytest.approx(80000, abs=TOL)
    assert sum(items.values()) == pytest.approx(305000, abs=TOL)


def test_baseline_item02_monthly_revenue_cost_profit():
    monthly = calculate_monthly_performance(_legacy())
    assert monthly["monthly_revenue"] == pytest.approx(81000, abs=TOL)
    assert monthly["total_monthly_cost"] == pytest.approx(63850, abs=TOL)
    assert monthly["monthly_profit"] == pytest.approx(17150, abs=TOL)
    assert monthly["profit_margin"] == pytest.approx(0.2117283951, abs=TOL)
    assert monthly["rent_cost"] == pytest.approx(10000, abs=TOL)
    assert monthly["labor_cost"] == pytest.approx(20000, abs=TOL)
    assert monthly["material_cost"] == pytest.approx(28350, abs=TOL)

    calc = compute(make_legacy_params())
    assert calc.monthly_revenue == pytest.approx(81000, abs=TOL)
    assert calc.monthly_total_cost == pytest.approx(63850, abs=TOL)
    assert calc.monthly_net_profit == pytest.approx(17150, abs=TOL)
    assert calc.fixed_monthly_costs == pytest.approx(35500, abs=TOL)


def test_baseline_item03_payback_and_roi():
    calc = compute(make_legacy_params())
    assert calc.payback_months == pytest.approx(17.7842565598, abs=1e-6)
    assert calc.cumulative_payback_month == pytest.approx(17.7842565598, abs=1e-6)
    assert calc.monthly_roi == pytest.approx(0.0562295082, abs=TOL)
    assert calc.annual_roi == pytest.approx(0.6747540984, abs=TOL)

    initial = calculate_initial_investment(_legacy())["total_initial_investment"]
    profit = calculate_monthly_performance(_legacy())["monthly_profit"]
    assert calculate_payback_period(initial, profit) == pytest.approx(17.7842565598, abs=1e-6)
    roi = calculate_roi(initial, profit)
    assert roi["monthly_roi"] == pytest.approx(0.0562295082, abs=TOL)
    assert roi["annual_roi"] == pytest.approx(0.6747540984, abs=TOL)


def test_baseline_item04_break_even():
    be = calculate_break_even(_legacy())
    assert be["break_even_daily_customers"] == pytest.approx(101.1396011396, abs=1e-6)
    assert be["break_even_daily_customers_rounded"] == 102
    assert be["break_even_monthly_revenue"] == pytest.approx(54615.3846153846, abs=1e-6)
    assert be["fixed_monthly_costs"] == pytest.approx(35500, abs=TOL)

    calc = compute(make_legacy_params())
    assert calc.break_even_daily_customers == pytest.approx(101.1396011396, abs=1e-6)
    assert calc.break_even_daily_customers_rounded == 102
    assert calc.break_even_monthly_revenue == pytest.approx(54615.3846153846, abs=1e-6)


def test_baseline_item05_budget_assessment():
    result = assess_budget(305000, 300000)
    assert result["status"] == "Over Budget"
    assert result["exceeded_amount"] == pytest.approx(5000, abs=TOL)
    assert result["remaining_budget"] == 0

    within = assess_budget(305000, 400000)
    assert within["status"] == "Within Budget"
    assert within["remaining_budget"] == pytest.approx(95000, abs=TOL)
    assert within["exceeded_amount"] == 0

    calc = compute(make_legacy_params())  # make_legacy_params 的预算 = 300,000
    assert calc.budget == 300000
    assert calc.budget_status == "over"
    assert calc.budget_exceeded == pytest.approx(5000, abs=TOL)


def test_baseline_item06_three_scenarios():
    scenarios = calculate_scenarios(_legacy())
    assert set(scenarios) == {"Optimistic", "Neutral", "Pessimistic"}
    assert scenarios["Optimistic"]["monthly_profit"] == pytest.approx(29624, abs=TOL)
    assert scenarios["Neutral"]["monthly_profit"] == pytest.approx(17150, abs=TOL)
    assert scenarios["Pessimistic"]["monthly_profit"] == pytest.approx(5324, abs=TOL)
    assert scenarios["Optimistic"]["payback_months"] == pytest.approx(10.2957061842, abs=TOL)
    assert scenarios["Neutral"]["payback_months"] == pytest.approx(17.7842565598, abs=TOL)
    assert scenarios["Pessimistic"]["payback_months"] == pytest.approx(57.2877535687, abs=TOL)

    calc = compute(make_legacy_params())
    assert set(calc.scenarios) == {"optimistic", "neutral", "pessimistic"}
    assert calc.scenarios["optimistic"].label == "乐观"
    assert calc.scenarios["neutral"].label == "中性"
    assert calc.scenarios["pessimistic"].label == "悲观"
    assert calc.scenarios["optimistic"].monthly_net_profit == pytest.approx(29624, abs=TOL)
    assert calc.scenarios["neutral"].monthly_net_profit == pytest.approx(17150, abs=TOL)
    assert calc.scenarios["pessimistic"].monthly_net_profit == pytest.approx(5324, abs=TOL)


def test_baseline_item09_param_change_recomputes_stable_results():
    base = make_legacy_params()
    base_calc = compute(base)
    assert base_calc.monthly_revenue == pytest.approx(81000, abs=TOL)

    # 1) 日客流 150 → 120：月营收 64,800，净利 6,620
    data = base.to_dict()
    data["daily_customers"] = 120
    lower = compute(data)
    assert lower.monthly_revenue == pytest.approx(64800, abs=TOL)
    assert lower.monthly_net_profit == pytest.approx(6620, abs=TOL)

    # 2) 食材率 0.35 → 0.30：月净利 17,150 + 4,050 = 21,200
    data = base.to_dict()
    data["material_cost_ratio"] = 0.30
    richer = compute(data)
    assert richer.monthly_net_profit == pytest.approx(21200, abs=TOL)

    # 3) 月租金 10,000 → 8,000：月净利 +2,000
    data = base.to_dict()
    data["monthly_rent"] = 8000
    cheaper = compute(data)
    assert cheaper.monthly_net_profit == pytest.approx(19150, abs=TOL)
    assert cheaper.total_initial_investment == pytest.approx(299000, abs=TOL)

    # 原参数再次计算不受影响（纯函数、无隐式状态）
    assert compute(base).to_dict() == base_calc.to_dict()

    # 非法修改被中文拒绝（参数校验与重算的边界）
    data = base.to_dict()
    data["store_area"] = 0
    with pytest.raises(RiaValidationError) as exc_info:
        compute(CostParams.from_dict(data))
    assert "面积必须大于 0" in str(exc_info.value)


def test_baseline_legacy_unit_test_file_is_maintained():
    from pathlib import Path

    legacy_test = Path(__file__).resolve().parents[1] / "unit" / "test_calc_legacy.py"
    assert legacy_test.exists()
    text = legacy_test.read_text(encoding="utf-8")
    for token in ("305000", "81000", "17150", "17.7842565598", "101.1396011396", "54615.3846153846"):
        assert token in text, f"tests/unit/test_calc_legacy.py 缺少基线数值 {token}"
