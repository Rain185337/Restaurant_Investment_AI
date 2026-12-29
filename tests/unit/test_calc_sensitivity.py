"""多因素敏感性自适应档位与龙卷风数据（清单 7）。

要点：档位围绕基准自适应（不再写死 80~200 人）；覆盖日客流/客单价/月租金/食材率/初始投入；
龙卷风按 swing 降序，swing = |高档目标 − 低档目标|，缺失按约定处理并说明。
"""
from __future__ import annotations

import pytest

from ria.calc import compute
from ria.contracts import CostParams, SensitivityPoint, TornadoItem
from tests.fixtures.samples import sample_cost_params

TOL = 1e-6

REQUIRED_FACTORS = (
    "daily_customers",
    "average_order_value",
    "monthly_rent",
    "material_cost_ratio",
    "initial_investment",
)


def params(**overrides) -> CostParams:
    return CostParams(**{**sample_cost_params().to_dict(), **overrides})


def points_for(result, factor: str) -> list[SensitivityPoint]:
    return [point for point in result.sensitivity if point.factor == factor]


# ---------------------------------------------------------------------------
# 敏感性档位
# ---------------------------------------------------------------------------


def test_sensitivity_covers_required_factors_with_base_marked():
    result = compute(params())

    factors = {point.factor for point in result.sensitivity}
    assert set(REQUIRED_FACTORS) <= factors
    for factor in REQUIRED_FACTORS:
        rows = points_for(result, factor)
        assert len(rows) == 5, factor
        assert sum(1 for row in rows if row.is_base) == 1, factor
        assert all(row.factor_label for row in rows)
        assert all(isinstance(row, SensitivityPoint) for row in rows)


def test_sensitivity_levels_follow_base_value():
    # 基准 150 人/日 → 档位 90~210
    default = points_for(compute(params()), "daily_customers")
    assert [row.value for row in default] == pytest.approx([90, 120, 150, 180, 210], abs=TOL)

    # 基准 500 人/日 → 档位随之上移 300~700，不再写死 80~200
    busy = points_for(compute(params(daily_customers=500)), "daily_customers")
    assert [row.value for row in busy] == pytest.approx([300, 400, 500, 600, 700], abs=TOL)
    assert all(row.value >= 300 for row in busy)
    assert busy[2].is_base is True

    # 客单价、月租金、初始投入同样按倍率自适应
    aov_rows = points_for(compute(params(average_order_value=30)), "average_order_value")
    assert [row.value for row in aov_rows] == pytest.approx([24, 27, 30, 33, 36], abs=TOL)
    rent_rows = points_for(compute(params(monthly_rent=20000)), "monthly_rent")
    assert [row.value for row in rent_rows] == pytest.approx(
        [12000, 16000, 20000, 24000, 28000], abs=TOL
    )
    initial_rows = points_for(compute(params()), "initial_investment")
    assert [row.value for row in initial_rows] == pytest.approx(
        [183000, 244000, 305000, 366000, 427000], abs=TOL
    )


def test_material_cost_ratio_levels_are_percentage_point_offsets():
    rows = points_for(compute(params()), "material_cost_ratio")

    assert [row.value for row in rows] == pytest.approx([0.29, 0.32, 0.35, 0.38, 0.41], abs=TOL)
    assert rows[2].is_base is True
    # 食材率越高，保本日客流越高、净利越低
    assert rows[0].break_even_daily_customers < rows[2].break_even_daily_customers
    assert rows[4].break_even_daily_customers > rows[2].break_even_daily_customers
    assert rows[0].monthly_net_profit > rows[2].monthly_net_profit > rows[4].monthly_net_profit


def test_material_cost_ratio_levels_are_clamped_to_valid_range():
    rows = points_for(compute(params(material_cost_ratio=0.02)), "material_cost_ratio")

    assert all(0.0 <= row.value <= 1.0 for row in rows)
    assert rows[0].value == 0.0  # 0.02 - 0.06 截断到 0


def test_base_sensitivity_point_equals_headline_result():
    result = compute(params())
    base_rows = [point for point in result.sensitivity if point.is_base]

    assert base_rows
    for point in base_rows:
        assert point.monthly_revenue == pytest.approx(result.monthly_revenue, abs=TOL)
        assert point.monthly_net_profit == pytest.approx(result.monthly_net_profit, abs=TOL)
        assert point.payback_months == pytest.approx(result.payback_months, abs=TOL)
        assert point.break_even_daily_customers == pytest.approx(
            result.break_even_daily_customers, abs=TOL
        )


def test_daily_customers_sensitivity_matches_legacy_curve():
    rows = points_for(compute(params()), "daily_customers")

    assert rows[0].monthly_revenue == pytest.approx(48600, abs=TOL)
    assert rows[0].monthly_net_profit == pytest.approx(-3910, abs=TOL)
    assert rows[0].payback_months is None
    assert rows[1].monthly_net_profit == pytest.approx(6620, abs=TOL)
    assert rows[1].payback_months == pytest.approx(46.0725075529, abs=TOL)
    assert rows[2].monthly_net_profit == pytest.approx(17150, abs=TOL)
    assert rows[3].monthly_net_profit == pytest.approx(27680, abs=TOL)
    assert rows[4].monthly_net_profit == pytest.approx(38210, abs=TOL)
    # 保本客流与日客流假设无关（固定成本/客单价/食材率不变）
    assert {round(row.break_even_daily_customers, 6) for row in rows} == {
        round(101.1396011396, 6)
    }


def test_order_value_sensitivity_changes_break_even():
    rows = points_for(compute(params()), "average_order_value")

    assert rows[0].monthly_revenue == pytest.approx(150 * 14.4 * 30, abs=TOL)
    assert rows[0].break_even_daily_customers == pytest.approx(
        35500 / (30 * 14.4 * 0.65), abs=TOL
    )
    assert rows[4].break_even_daily_customers == pytest.approx(
        35500 / (30 * 21.6 * 0.65), abs=TOL
    )


def test_rent_sensitivity_only_moves_profit_and_break_even():
    rows = points_for(compute(params()), "monthly_rent")

    assert [row.monthly_revenue for row in rows] == pytest.approx([81000] * 5, abs=TOL)
    assert rows[0].monthly_net_profit == pytest.approx(17150 + 4000, abs=TOL)
    assert rows[4].monthly_net_profit == pytest.approx(17150 - 4000, abs=TOL)
    assert rows[0].break_even_daily_customers == pytest.approx(
        31500 / (30 * 18 * 0.65), abs=TOL
    )


def test_initial_investment_factor_keeps_profit_and_scales_payback():
    result = compute(params())
    rows = points_for(result, "initial_investment")

    for row in rows:
        assert row.monthly_net_profit == pytest.approx(result.monthly_net_profit, abs=TOL)
        assert row.payback_months == pytest.approx(row.value / result.monthly_net_profit, abs=TOL)
        assert row.break_even_daily_customers == pytest.approx(
            result.break_even_daily_customers, abs=TOL
        )
    assert any("初始投入类因子" in row.note for row in rows if not row.is_base)


# ---------------------------------------------------------------------------
# 龙卷风
# ---------------------------------------------------------------------------


def test_tornado_is_sorted_by_swing_descending():
    result = compute(params())
    tornado = result.tornado

    assert len(tornado) == len(REQUIRED_FACTORS)
    swings = [item.swing for item in tornado]
    assert swings == sorted(swings, reverse=True)
    assert [item.factor for item in tornado] == [
        "daily_customers",
        "average_order_value",
        "material_cost_ratio",
        "monthly_rent",
        "initial_investment",
    ]
    for item in tornado:
        assert isinstance(item, TornadoItem)
        assert item.factor_label
        assert item.swing == pytest.approx(abs(item.high_target - item.low_target), abs=TOL)
        assert item.swing >= 0
        assert item.target_metric in (
            "monthly_net_profit",
            "payback_months",
            "break_even_daily_customers",
        )


def test_tornado_matches_fixture_swings_on_baseline():
    by_factor = {item.factor: item for item in compute(params()).tornado}

    assert by_factor["daily_customers"].swing == pytest.approx(21060, abs=TOL)
    assert by_factor["average_order_value"].swing == pytest.approx(10530, abs=TOL)
    assert by_factor["material_cost_ratio"].swing == pytest.approx(4860, abs=TOL)
    assert by_factor["monthly_rent"].swing == pytest.approx(4000, abs=TOL)


def test_tornado_items_carry_low_high_values_profits_and_break_even():
    by_factor = {item.factor: item for item in compute(params()).tornado}

    customers = by_factor["daily_customers"]
    assert customers.low_value == pytest.approx(120, abs=TOL)
    assert customers.high_value == pytest.approx(180, abs=TOL)
    assert customers.base_value == pytest.approx(150, abs=TOL)
    assert customers.low_profit == pytest.approx(6620, abs=TOL)
    assert customers.high_profit == pytest.approx(27680, abs=TOL)
    assert customers.base_target == pytest.approx(17150, abs=TOL)
    assert customers.low_target == pytest.approx(6620, abs=TOL)
    assert customers.high_target == pytest.approx(27680, abs=TOL)
    assert customers.low_break_even_daily_customers == pytest.approx(101.1396011396, abs=TOL)

    material = by_factor["material_cost_ratio"]
    assert material.low_value == pytest.approx(0.32, abs=TOL)
    assert material.high_value == pytest.approx(0.38, abs=TOL)
    assert material.low_break_even_daily_customers == pytest.approx(
        35500 / (30 * 18 * 0.68), abs=TOL
    )
    assert material.high_break_even_daily_customers == pytest.approx(
        35500 / (30 * 18 * 0.62), abs=TOL
    )


def test_tornado_initial_investment_targets_payback_months_with_note():
    by_factor = {item.factor: item for item in compute(params()).tornado}

    item = by_factor["initial_investment"]
    assert item.target_metric == "payback_months"
    assert item.low_value == pytest.approx(244000, abs=TOL)
    assert item.high_value == pytest.approx(366000, abs=TOL)
    assert item.low_target == pytest.approx(244000 / 17150, abs=TOL)
    assert item.high_target == pytest.approx(366000 / 17150, abs=TOL)
    assert item.swing == pytest.approx(abs(item.high_target - item.low_target), abs=TOL)
    assert "只影响回本" in item.note


def test_tornado_scales_with_higher_base_customers():
    tornado = compute(params(daily_customers=500)).tornado
    top = tornado[0]

    assert top.factor == "daily_customers"
    assert top.low_value == pytest.approx(400, abs=TOL)
    assert top.high_value == pytest.approx(600, abs=TOL)
    # 400 人/日：营收 216,000，成本 35,500 + 75,600 → 净利 104,900
    assert top.low_profit == pytest.approx(104900, abs=TOL)
    # 600 人/日：营收 324,000，成本 35,500 + 113,400 → 净利 175,100
    assert top.high_profit == pytest.approx(175100, abs=TOL)
    assert top.swing == pytest.approx(70200, abs=TOL)
    assert [item.swing for item in tornado] == sorted(
        [item.swing for item in tornado], reverse=True
    )


def test_tornado_missing_target_falls_back_to_zero_swing_with_note():
    # 亏本时回本指标不可计算 → 初始投入因子 swing 按 0 处理并排在末尾
    result = compute(params(daily_customers=50))
    tornado = result.tornado

    for item in tornado:
        assert item.swing is not None
        assert item.swing >= 0
    assert [item.swing for item in tornado] == sorted(
        [item.swing for item in tornado], reverse=True
    )
    initial = next(item for item in tornado if item.factor == "initial_investment")
    assert initial.low_target is None and initial.high_target is None
    assert initial.swing == 0.0
    assert tornado[-1].factor == "initial_investment"
    assert "swing 按 0 处理" in initial.note


def test_sensitivity_and_tornado_survive_zero_customers():
    result = compute(params(daily_customers=0))

    rows = points_for(result, "daily_customers")
    assert [row.value for row in rows] == [0.0] * 5
    assert all(row.monthly_revenue == 0.0 for row in rows)
    assert all(row.payback_months is None for row in rows)
    assert len(result.tornado) == len(REQUIRED_FACTORS)
    assert all(item.swing >= 0 for item in result.tornado)
    # 0 客流时营收恒为 0，客单价不改变净利（swing = 0），但保本日客流仍随客单价变化
    aov_item = next(item for item in result.tornado if item.factor == "average_order_value")
    assert aov_item.swing == 0.0
    assert aov_item.low_break_even_daily_customers != aov_item.high_break_even_daily_customers
