"""新引擎 ``ria.calc.engine.compute`` —— 完整成本项、折旧、爬坡期、累计回本、区间输入、三情景、预算。

基线参数一律取 ``tests.fixtures.samples.sample_cost_params()``（与旧 API 默认示例等价）。
"""
from __future__ import annotations

import pytest

from ria.calc import compute, validate_params
from ria.contracts import (
    CalcResult,
    CostParams,
    RangeValue,
    RiaValidationError,
    UserProfile,
)
from tests.fixtures.samples import (
    sample_calc_result,
    sample_cost_params,
    sample_revenue_estimate,
    sample_user_profile,
)

TOL = 1e-6


def params(**overrides) -> CostParams:
    return CostParams.from_dict({**sample_cost_params().to_dict(), **overrides})


# ---------------------------------------------------------------------------
# 基线：与旧 API / T0 样例一致
# ---------------------------------------------------------------------------


def test_compute_baseline_matches_legacy_numbers_and_fixture():
    result = compute(params())
    fixture = sample_calc_result()

    assert isinstance(result, CalcResult)
    assert result.total_initial_investment == pytest.approx(305000, abs=TOL)
    assert result.monthly_revenue == pytest.approx(81000, abs=TOL)
    assert result.monthly_total_cost == pytest.approx(63850, abs=TOL)
    assert result.monthly_net_profit == pytest.approx(17150, abs=TOL)
    assert result.profit_margin == pytest.approx(0.2117283951, abs=TOL)
    assert result.payback_months == pytest.approx(17.7842565598, abs=TOL)
    assert result.cumulative_payback_month == pytest.approx(17.7842565598, abs=TOL)
    assert result.monthly_roi == pytest.approx(0.0562295082, abs=TOL)
    assert result.annual_roi == pytest.approx(0.6747540984, abs=TOL)
    assert result.break_even_daily_customers == pytest.approx(101.1396011396, abs=TOL)
    assert result.break_even_daily_customers_rounded == 102
    assert result.break_even_monthly_revenue == pytest.approx(54615.3846153846, abs=TOL)
    assert result.fixed_monthly_costs == pytest.approx(35500, abs=TOL)
    assert result.budget == pytest.approx(300000, abs=TOL)
    assert result.budget_status == "over"
    assert result.budget_remaining == 0.0
    assert result.budget_exceeded == pytest.approx(5000, abs=TOL)
    assert result.ramp == []
    assert result.warnings == []
    # 「静态回本」与「累计回本」在未启用爬坡期时相等
    assert result.payback_note == fixture.payback_note
    # 与 T0 样例逐项一致
    for field in (
        "total_initial_investment",
        "monthly_revenue",
        "monthly_total_cost",
        "monthly_net_profit",
        "profit_margin",
        "payback_months",
        "cumulative_payback_month",
        "monthly_roi",
        "annual_roi",
        "break_even_daily_customers",
        "break_even_monthly_revenue",
        "fixed_monthly_costs",
    ):
        assert getattr(result, field) == pytest.approx(getattr(fixture, field), abs=TOL), field
    # 三项区间未提供 revenue_inputs 时为 None
    assert result.monthly_revenue_range is None
    assert result.monthly_net_profit_range is None
    assert result.payback_months_range is None


def test_baseline_cost_items_keep_legacy_keys_labels_and_sources():
    result = compute(params())

    assert [item.key for item in result.initial_investment_items] == [
        "franchise_fee",
        "rent_deposit",
        "decoration_cost",
        "equipment_cost",
        "initial_material_cost",
        "other_initial_cost",
    ]
    assert [item.amount for item in result.initial_investment_items] == pytest.approx(
        [80000, 30000, 60000, 100000, 15000, 20000], abs=TOL
    )
    assert [item.key for item in result.monthly_cost_items] == [
        "rent",
        "labor",
        "material",
        "utilities",
        "other_monthly",
    ]
    assert [item.amount for item in result.monthly_cost_items] == pytest.approx(
        [10000, 20000, 28350, 2500, 3000], abs=TOL
    )
    for item in result.initial_investment_items + result.monthly_cost_items:
        assert item.label  # 中文标签
        assert item.source is not None
        assert item.category in ("initial", "monthly")
    assert result.initial_item("decoration_cost").note == "40㎡ × 1,500.00 元/㎡"
    assert result.monthly_item("labor").note == "4 人 × 5,000.00 元/月"
    assert result.monthly_item("material").note == "月营收 × 35.00%"
    assert result.monthly_item("material").is_recurring is True


def test_scenarios_have_english_keys_and_chinese_labels():
    result = compute(params())

    assert list(result.scenarios) == ["optimistic", "neutral", "pessimistic"]
    labels = {key: scenario.label for key, scenario in result.scenarios.items()}
    assert labels == {"optimistic": "乐观", "neutral": "中性", "pessimistic": "悲观"}
    expected = {
        "optimistic": (180.0, 29624.0, 10.2957061842, 98.1205085683),
        "neutral": (150.0, 17150.0, 17.7842565598, 101.1396011396),
        "pessimistic": (120.0, 5324.0, 57.2877535687, 104.3503821282),
    }
    for key, (customers, profit, payback, break_even) in expected.items():
        scenario = result.scenarios[key]
        assert scenario.name == key
        assert scenario.daily_customers == pytest.approx(customers, abs=TOL)
        assert scenario.monthly_net_profit == pytest.approx(profit, abs=TOL)
        assert scenario.payback_months == pytest.approx(payback, abs=TOL)
        assert scenario.cumulative_payback_month == pytest.approx(payback, abs=TOL)
        assert scenario.break_even_daily_customers == pytest.approx(break_even, abs=TOL)
        assert "情景" in scenario.note
    assert result.scenarios["optimistic"].assumptions == {
        "traffic_multiplier": 1.2,
        "material_delta": -0.02,
    }
    assert result.get_scenario("乐观") is result.scenarios["optimistic"]


# ---------------------------------------------------------------------------
# 新增成本项生效
# ---------------------------------------------------------------------------


def test_new_one_off_cost_items_add_to_total_initial_investment():
    result = compute(
        params(
            transfer_fee=20000,
            franchise_deposit=10000,
            design_fee=5000,
            training_fee=4000,
            license_fee=1000,
            opening_marketing_cost=8000,
            software_system_cost=6000,
            working_capital=30000,
        )
    )

    assert result.total_initial_investment == pytest.approx(389000, abs=TOL)
    keys = [item.key for item in result.initial_investment_items]
    assert keys[6:] == [
        "transfer_fee",
        "franchise_deposit",
        "design_fee",
        "training_fee",
        "license_fee",
        "opening_marketing_cost",
        "software_system_cost",
        "working_capital",
    ]
    assert result.initial_item("working_capital").label == "流动资金"
    assert result.initial_item("transfer_fee").amount == pytest.approx(20000, abs=TOL)
    # 投入变化只影响回本 / ROI，不影响稳态净利
    assert result.monthly_net_profit == pytest.approx(17150, abs=TOL)
    assert result.payback_months == pytest.approx(389000 / 17150, abs=TOL)
    assert result.budget_exceeded == pytest.approx(89000, abs=TOL)


def test_new_monthly_items_and_ratio_costs_enter_cost_and_break_even():
    result = compute(
        params(
            tax_rate=0.03,
            platform_commission_rate=0.05,
            franchise_royalty_rate=0.02,
            monthly_marketing=3000,
            monthly_maintenance=500,
            monthly_packaging=800,
            monthly_insurance=200,
            monthly_manager_cost=5000,
        )
    )

    # 固定 = 35500 + 3000 + 500 + 800 + 200 + 5000
    assert result.fixed_monthly_costs == pytest.approx(45000, abs=TOL)
    # 变动成本率 = 0.35 + 0.03 + 0.05 + 0.02 = 0.45
    assert result.monthly_total_cost - result.fixed_monthly_costs == pytest.approx(
        81000 * 0.45, abs=TOL
    )
    assert result.monthly_total_cost == pytest.approx(81450, abs=TOL)
    assert result.monthly_net_profit == pytest.approx(-450, abs=TOL)
    assert result.payback_months is None
    assert result.cumulative_payback_month is None
    assert result.break_even_daily_customers == pytest.approx(45000 / (30 * 18 * 0.55), abs=TOL)
    assert result.break_even_monthly_revenue == pytest.approx(45000 / 0.55, abs=TOL)

    items = {item.key: item for item in result.monthly_cost_items}
    assert items["monthly_marketing"].amount == pytest.approx(3000, abs=TOL)
    assert items["monthly_manager_cost"].amount == pytest.approx(5000, abs=TOL)
    assert items["tax"].amount == pytest.approx(81000 * 0.03, abs=TOL)
    assert items["platform_commission"].amount == pytest.approx(81000 * 0.05, abs=TOL)
    assert items["franchise_royalty"].amount == pytest.approx(81000 * 0.02, abs=TOL)
    assert items["platform_commission"].note == "月营收 × 5.00%"
    assert sum(item.amount for item in result.monthly_cost_items) == pytest.approx(
        result.monthly_total_cost, abs=TOL
    )
    assert any("无法回本" in warning for warning in result.warnings)


def test_zero_new_items_leave_break_even_and_items_untouched():
    result = compute(params(tax_rate=0.0, monthly_marketing=0.0, monthly_insurance=0.0))

    assert result.break_even_daily_customers == pytest.approx(101.1396011396, abs=TOL)
    assert len(result.monthly_cost_items) == 5
    assert result.monthly_total_cost == pytest.approx(63850, abs=TOL)


# ---------------------------------------------------------------------------
# 折旧摊销
# ---------------------------------------------------------------------------


def test_depreciation_uses_default_asset_keys_when_enabled():
    result = compute(params(depreciation_months=36))

    # 默认可折旧资产 = 装修 60,000 + 设备 100,000（软件系统为 0）
    expected_depreciation = 160000 / 36
    assert result.fixed_monthly_costs == pytest.approx(35500 + expected_depreciation, abs=TOL)
    depreciation_item = result.monthly_item("depreciation")
    assert depreciation_item is not None
    assert depreciation_item.amount == pytest.approx(expected_depreciation, abs=TOL)
    assert depreciation_item.category == "monthly"
    # 折旧摊入固定成本 → 净利下降、保本客流上升
    assert result.monthly_net_profit == pytest.approx(
        81000 - (35500 + expected_depreciation + 28350), abs=TOL
    )
    assert result.break_even_daily_customers == pytest.approx(
        (35500 + expected_depreciation) / (30 * 18 * 0.65), abs=TOL
    )
    assert any("折旧摊销" in source.label for source in result.sources)


def test_depreciation_respects_explicit_asset_keys():
    result = compute(params(depreciation_months=36, depreciable_asset_keys=["equipment_cost"]))

    assert result.fixed_monthly_costs == pytest.approx(35500 + 100000 / 36, abs=TOL)
    assert result.monthly_item("depreciation").amount == pytest.approx(100000 / 36, abs=TOL)


def test_depreciation_disabled_by_default():
    result = compute(params())

    assert result.fixed_monthly_costs == pytest.approx(35500, abs=TOL)
    assert result.monthly_item("depreciation") is None
    assert not any("折旧摊销" in source.label for source in result.sources)


def test_depreciation_unknown_asset_keys_warn_and_fall_back_to_zero():
    result = compute(params(depreciation_months=36, depreciable_asset_keys=["bogus"]))

    assert result.fixed_monthly_costs == pytest.approx(35500, abs=TOL)
    assert any("bogus" in warning for warning in result.warnings)
    assert any("折旧摊销按 0 计" in warning for warning in result.warnings)


# ---------------------------------------------------------------------------
# 爬坡期与累计回本
# ---------------------------------------------------------------------------


def test_ramp_period_generates_linear_curve_and_delays_cumulative_payback():
    result = compute(params(ramp_months=3))

    assert result.ramp == pytest.approx([0.6, 0.8, 1.0], abs=TOL)
    # 静态回本不受爬坡影响（稳态口径）
    assert result.payback_months == pytest.approx(17.7842565598, abs=TOL)
    # 累计回本计入前 3 个月的低营收 → 晚于静态回本
    assert result.cumulative_payback_month == pytest.approx(19.6262390671, abs=TOL)
    assert result.cumulative_payback_month > result.payback_months
    assert "爬坡期" in result.payback_note
    assert any("爬坡期" in source.label for source in result.sources)


def test_ramp_explicit_curve_takes_precedence():
    result = compute(params(ramp_months=3, ramp_curve=[0.5, 0.5, 1.0]))

    assert result.ramp == pytest.approx([0.5, 0.5, 1.0], abs=TOL)
    assert result.cumulative_payback_month == pytest.approx(20.8542274052, abs=TOL)
    assert result.payback_months == pytest.approx(17.7842565598, abs=TOL)


def test_ramp_curve_length_mismatch_warns_and_uses_curve():
    result = compute(params(ramp_months=5, ramp_curve=[0.5, 1.0]))

    assert result.ramp == pytest.approx([0.5, 1.0], abs=TOL)
    assert any("不一致" in warning for warning in result.warnings)


def test_ramp_disabled_when_ramp_months_is_zero_even_with_curve():
    result = compute(params(ramp_months=0, ramp_curve=[0.5, 0.6]))

    assert result.ramp == []
    assert result.cumulative_payback_month == pytest.approx(result.payback_months, abs=TOL)
    assert any("爬坡期未启用" in warning for warning in result.warnings)


def test_ramp_single_month_uses_start_ratio_as_whole_curve():
    result = compute(params(ramp_months=1))

    assert result.ramp == pytest.approx([0.6], abs=TOL)
    assert result.cumulative_payback_month is not None
    assert result.cumulative_payback_month > result.payback_months


def test_cumulative_payback_beyond_horizon_is_none_while_static_payback_remains():
    # 稳态净利极小（约 22 元/月）：静态回本有值但超过 600 个月模拟上限
    result = compute(params(daily_customers=101.2, ramp_months=3))

    assert result.monthly_net_profit > 0
    assert result.payback_months is not None and result.payback_months > 600
    assert result.cumulative_payback_month is None
    assert "无法给出累计回本月份" in result.payback_note
    assert any("回本周期偏长" in warning for warning in result.warnings)


def test_cumulative_payback_is_none_when_ramp_cannot_recover():
    result = compute(params(daily_customers=50, ramp_months=3))

    assert result.payback_months is None
    assert result.cumulative_payback_month is None
    assert result.payback_note


def test_ramp_with_unit_curve_keeps_cumulative_equal_to_static_payback():
    result = compute(params(ramp_months=2, ramp_curve=[1.0, 1.0]))

    assert result.cumulative_payback_month == pytest.approx(17.7842565598, abs=TOL)


def test_cumulative_payback_respects_operating_days_per_month():
    result = compute(params(operating_days_per_month=26))

    assert result.monthly_revenue == pytest.approx(150 * 18 * 26, abs=TOL)
    assert result.break_even_daily_customers == pytest.approx(
        35500 / (26 * 18 * 0.65), abs=TOL
    )
    assert result.monthly_cost_items[2].amount == pytest.approx(150 * 18 * 26 * 0.35, abs=TOL)


# ---------------------------------------------------------------------------
# 负利润 / 0 客流边界
# ---------------------------------------------------------------------------


def test_negative_profit_returns_none_payback_with_chinese_note_and_warnings():
    result = compute(params(daily_customers=50))

    assert result.monthly_revenue == pytest.approx(27000, abs=TOL)
    assert result.monthly_net_profit == pytest.approx(27000 - (35500 + 27000 * 0.35), abs=TOL)
    assert result.payback_months is None
    assert result.cumulative_payback_month is None
    assert result.payback_note and "永远无法回本" in result.payback_note
    assert "N/A" not in result.payback_note
    assert any("净利为负" in warning for warning in result.warnings)
    assert result.scenarios["pessimistic"].payback_months is None
    assert result.scenarios["pessimistic"].monthly_net_profit < 0


def test_zero_customers_gives_zero_revenue_and_explicit_warning():
    result = compute(params(daily_customers=0))

    assert result.monthly_revenue == 0.0
    assert result.monthly_net_profit == pytest.approx(-35500, abs=TOL)
    assert result.profit_margin == 0.0
    assert result.payback_months is None
    assert result.cumulative_payback_month is None
    assert result.monthly_roi is not None and result.monthly_roi < 0
    assert any("日客流为 0" in warning for warning in result.warnings)
    assert "日客流为 0" in result.payback_note
    # 保本点仍可计算（与客流无关）
    assert result.break_even_daily_customers == pytest.approx(101.1396011396, abs=TOL)


def test_long_payback_warns():
    result = compute(params(daily_customers=110))

    assert result.payback_months is not None and result.payback_months > 36
    assert any("回本周期偏长" in warning for warning in result.warnings)


# ---------------------------------------------------------------------------
# revenue_inputs 区间输入
# ---------------------------------------------------------------------------


def test_revenue_inputs_fill_ranges_and_use_selected_level():
    revenue_inputs = sample_revenue_estimate().to_financial_inputs()
    base = compute(params(), revenue_inputs=revenue_inputs)

    assert base.monthly_revenue == pytest.approx(81000, abs=TOL)
    assert base.monthly_net_profit == pytest.approx(17150, abs=TOL)
    assert base.payback_months == pytest.approx(17.7842565598, abs=TOL)

    assert isinstance(base.monthly_revenue_range, RangeValue)
    assert base.monthly_revenue_range.low == pytest.approx(57600, abs=TOL)
    assert base.monthly_revenue_range.base == pytest.approx(81000, abs=TOL)
    assert base.monthly_revenue_range.high == pytest.approx(108000, abs=TOL)
    assert base.monthly_revenue_range.unit == "元/月"

    assert base.monthly_net_profit_range.low == pytest.approx(1940, abs=TOL)
    assert base.monthly_net_profit_range.base == pytest.approx(17150, abs=TOL)
    assert base.monthly_net_profit_range.high == pytest.approx(34700, abs=TOL)

    assert base.payback_months_range.low == pytest.approx(8.7896253602, abs=TOL)
    assert base.payback_months_range.base == pytest.approx(17.7842565598, abs=TOL)
    assert base.payback_months_range.high == pytest.approx(157.2164948454, abs=TOL)
    for unit_range in (
        base.monthly_revenue_range,
        base.monthly_net_profit_range,
        base.payback_months_range,
    ):
        assert unit_range.low <= unit_range.base <= unit_range.high
        assert unit_range.source is not None

    low = compute(params(), revenue_inputs=revenue_inputs, level="low")
    assert low.monthly_revenue == pytest.approx(57600, abs=TOL)
    assert low.monthly_net_profit == pytest.approx(1940, abs=TOL)
    assert low.payback_months == pytest.approx(157.2164948454, abs=TOL)

    high = compute(params(), revenue_inputs=revenue_inputs, level="high")
    assert high.monthly_revenue == pytest.approx(108000, abs=TOL)
    assert high.monthly_net_profit == pytest.approx(34700, abs=TOL)
    assert high.payback_months == pytest.approx(8.7896253602, abs=TOL)


def test_revenue_inputs_overrides_params_customers_and_order_value():
    revenue_inputs = sample_revenue_estimate().to_financial_inputs()
    result = compute(params(daily_customers=999, average_order_value=99), revenue_inputs=revenue_inputs)

    assert result.monthly_revenue == pytest.approx(81000, abs=TOL)
    assert result.monthly_net_profit == pytest.approx(17150, abs=TOL)
    # params_snapshot 记录实际生效的有效客流 / 客单价，便于复算
    assert result.params_snapshot["daily_customers"] == pytest.approx(150, abs=TOL)
    assert result.params_snapshot["average_order_value"] == pytest.approx(18, abs=TOL)


def test_revenue_inputs_without_monthly_revenue_falls_back_to_customers_times_aov():
    revenue_inputs = {
        "daily_customers": {"low": 120, "base": 150, "high": 180},
        "average_order_value": {"low": 16, "base": 18, "high": 20},
    }
    result = compute(params(), revenue_inputs=revenue_inputs)

    assert result.monthly_revenue_range.low == pytest.approx(120 * 16 * 30, abs=TOL)
    assert result.monthly_revenue_range.base == pytest.approx(150 * 18 * 30, abs=TOL)
    assert result.monthly_revenue_range.high == pytest.approx(180 * 20 * 30, abs=TOL)


def test_revenue_inputs_negative_low_level_skips_payback_range_with_warning():
    revenue_inputs = {
        "daily_customers": {"low": 30, "base": 150, "high": 180},
        "average_order_value": {"low": 18, "base": 18, "high": 18},
        "monthly_revenue": {"low": 16200, "base": 81000, "high": 97200},
    }
    result = compute(params(), revenue_inputs=revenue_inputs)

    assert result.monthly_net_profit_range.low < 0
    assert result.payback_months_range is None
    assert any("未输出回本区间" in warning for warning in result.warnings)


def test_invalid_level_is_rejected():
    with pytest.raises(RiaValidationError, match="档位不合法"):
        compute(params(), level="middle")


def test_zero_order_value_and_zero_customers_params_accepted_with_revenue_inputs():
    """D3：T3 场景模板的 params 中客流/客单价为 0（由位置营收提供），不得报错。"""
    revenue_inputs = sample_revenue_estimate().to_financial_inputs()
    result = compute(params(daily_customers=0.0, average_order_value=0.0), revenue_inputs=revenue_inputs)

    assert result.monthly_revenue == pytest.approx(81000, abs=TOL)
    assert result.monthly_net_profit == pytest.approx(17150, abs=TOL)
    assert result.payback_months == pytest.approx(17.7842565598, abs=TOL)
    assert result.monthly_revenue_range.base == pytest.approx(81000, abs=TOL)
    assert result.monthly_net_profit_range.base == pytest.approx(17150, abs=TOL)
    # 生效值来自 revenue_inputs，params_snapshot 记的是实际用的客流/客单价
    assert result.params_snapshot["daily_customers"] == pytest.approx(150, abs=TOL)
    assert result.params_snapshot["average_order_value"] == pytest.approx(18, abs=TOL)


def test_zero_order_value_params_equals_prefilled_params_for_every_level():
    revenue_inputs = sample_revenue_estimate().to_financial_inputs()
    blank = params(daily_customers=0.0, average_order_value=0.0)
    prefilled = params(daily_customers=150.0, average_order_value=18.0)

    for level in ("low", "base", "high"):
        from_blank = compute(blank, revenue_inputs=revenue_inputs, level=level)
        from_prefilled = compute(prefilled, revenue_inputs=revenue_inputs, level=level)
        # 整体结果（含区间、情景、敏感性、龙卷风、params_snapshot）逐项一致
        assert from_blank.to_dict() == from_prefilled.to_dict(), level


def test_revenue_inputs_without_valid_order_value_cannot_rescue_zero_order_value_params():
    blank = params(daily_customers=0.0, average_order_value=0.0)

    # revenue_inputs 缺失 average_order_value
    with pytest.raises(RiaValidationError, match="客单价必须大于 0"):
        compute(
            blank,
            revenue_inputs={
                "daily_customers": {"low": 120, "base": 150, "high": 180},
                "monthly_revenue": {"low": 57600, "base": 81000, "high": 108000},
            },
        )

    # revenue_inputs 的客单价有档位 ≤ 0
    with pytest.raises(RiaValidationError, match="客单价必须大于 0"):
        compute(
            blank,
            revenue_inputs={
                "daily_customers": {"low": 120, "base": 150, "high": 180},
                "average_order_value": {"low": 0.0, "base": 18, "high": 20},
            },
        )

    # 客单价区间序非法 → 同样不放行，先报参数校验错误（保持原中文消息）
    with pytest.raises(RiaValidationError, match="客单价必须大于 0"):
        compute(
            blank,
            revenue_inputs={
                "daily_customers": {"low": 120, "base": 150, "high": 180},
                "average_order_value": {"low": 20, "base": 18, "high": 16},
            },
        )
    # 参数自带合法客单价时，错误落在 revenue_inputs 区间上
    with pytest.raises(RiaValidationError, match="区间非法"):
        compute(
            params(),
            revenue_inputs={
                "daily_customers": {"low": 120, "base": 150, "high": 180},
                "average_order_value": {"low": 20, "base": 18, "high": 16},
            },
        )


def test_negative_order_value_params_rejected_even_with_valid_revenue_inputs():
    revenue_inputs = sample_revenue_estimate().to_financial_inputs()

    with pytest.raises(RiaValidationError, match="客单价必须大于 0"):
        compute(params(daily_customers=0.0, average_order_value=-1.0), revenue_inputs=revenue_inputs)


# ---------------------------------------------------------------------------
# 字典输入 / 预算 / profile / 序列化
# ---------------------------------------------------------------------------


def test_dict_params_input_matches_cost_params_input():
    cp = params()
    from_dict = compute(cp.to_dict())
    from_obj = compute(cp)

    for field in (
        "total_initial_investment",
        "monthly_revenue",
        "monthly_total_cost",
        "monthly_net_profit",
        "payback_months",
        "break_even_daily_customers",
    ):
        assert getattr(from_dict, field) == pytest.approx(getattr(from_obj, field), abs=TOL)


def test_dict_params_partial_mapping_uses_defaults_for_missing_keys():
    result = compute(
        {
            "store_area": 40,
            "employees": 4,
            "monthly_rent": 10000,
            "deposit_months": 3,
            "decoration_cost_per_sqm": 1500,
            "average_salary": 5000,
            "daily_customers": 150,
            "average_order_value": 18,
        }
    )

    # 缺失字段取 CostParams 默认：食材率 0.35、营业天数 30、其余成本 0
    assert result.fixed_monthly_costs == pytest.approx(30000, abs=TOL)
    assert result.monthly_revenue == pytest.approx(81000, abs=TOL)
    assert result.monthly_net_profit == pytest.approx(81000 - (30000 + 28350), abs=TOL)


def test_unknown_dict_keys_are_ignored_with_warning():
    payload = {**params().to_dict(), "store_are": 999}
    result = compute(payload)

    assert result.total_initial_investment == pytest.approx(305000, abs=TOL)
    assert any("store_are" in warning for warning in result.warnings)


def test_budget_within_and_none():
    within = compute(params(budget=400000))
    assert within.budget_status == "within"
    assert within.budget_remaining == pytest.approx(95000, abs=TOL)
    assert within.budget_exceeded == 0.0

    no_budget = compute(params(budget=None))
    assert no_budget.budget is None
    assert no_budget.budget_status is None
    assert no_budget.budget_remaining is None
    assert no_budget.budget_exceeded is None


def test_profile_budget_is_used_only_as_fallback():
    profile: UserProfile = sample_user_profile()
    with_profile = compute(params(budget=None), profile)
    assert with_profile.budget == pytest.approx(300000, abs=TOL)
    assert with_profile.budget_status == "over"

    explicit = compute(params(budget=500000), profile)
    assert explicit.budget == pytest.approx(500000, abs=TOL)
    assert explicit.budget_status == "within"

    # profile 不改变任何确定性财务口径
    baseline = compute(params(budget=None))
    assert with_profile.monthly_net_profit == pytest.approx(baseline.monthly_net_profit, abs=TOL)
    assert with_profile.payback_months == pytest.approx(baseline.payback_months, abs=TOL)


def test_negative_profile_budget_is_rejected():
    profile = UserProfile(budget=-1)
    with pytest.raises(RiaValidationError, match="预算不能为负数"):
        compute(params(budget=None), profile)


def test_params_snapshot_and_result_serialization_round_trip():
    result = compute(params(), revenue_inputs=sample_revenue_estimate().to_financial_inputs())

    assert result.params_snapshot["store_area"] == 40.0
    assert result.params_snapshot["material_cost_ratio"] == 0.35
    restored = CalcResult.from_dict(result.to_dict())
    assert restored.monthly_net_profit == pytest.approx(result.monthly_net_profit, abs=TOL)
    assert restored.monthly_revenue_range.base == pytest.approx(81000, abs=TOL)
    assert restored.tornado[0].factor == result.tornado[0].factor
    assert set(restored.scenarios) == {"optimistic", "neutral", "pessimistic"}
    assert len(restored.initial_investment_items) == 6


def test_defaults_used_flag_marks_param_sources_as_sample_defaults():
    """R3：表单底值来自示例默认值时（extras.defaults_used），不得把参数标成「用户输入」。"""
    result = compute(params(extras={"defaults_used": True}))
    param_source = result.sources[0]

    assert param_source.kind == "assumption"
    assert "示例默认值" in param_source.label and "需按实际核实" in param_source.label
    assert "用户输入" not in param_source.label
    assert param_source.note
    # 整个来源清单里不应再出现用户输入来源
    assert all(source.kind != "user" for source in result.sources)
    assert all("用户输入" not in (source.label or "") for source in result.sources)

    items = result.initial_investment_items + result.monthly_cost_items
    assert items
    for item in items:
        assert item.source is not None
        assert item.source.kind == "assumption", item.key
        assert "示例默认值" in item.source.label, item.key
        assert "需按实际核实" in item.source.label, item.key
        assert "用户输入" not in item.source.label, item.key
    # 派生项公式仍在明细 note 里，信息不丢
    assert result.initial_item("decoration_cost").note == "40㎡ × 1,500.00 元/㎡"
    assert result.monthly_item("material").note == "月营收 × 35.00%"

    # 数值与 warnings 不受来源标注影响
    baseline = compute(params())
    for field in (
        "total_initial_investment",
        "monthly_revenue",
        "monthly_total_cost",
        "monthly_net_profit",
        "payback_months",
        "cumulative_payback_month",
        "break_even_daily_customers",
        "break_even_monthly_revenue",
        "fixed_monthly_costs",
    ):
        assert getattr(result, field) == pytest.approx(getattr(baseline, field), abs=TOL), field
    assert result.warnings == baseline.warnings == []


def test_defaults_used_flag_is_preserved_in_params_snapshot():
    result = compute(params(extras={"defaults_used": True}))

    assert result.params_snapshot["extras"]["defaults_used"] is True
    assert CalcResult.from_dict(result.to_dict()).params_snapshot["extras"]["defaults_used"] is True


def test_missing_or_false_defaults_used_keeps_user_sources():
    baseline = compute(params())
    explicit_false = compute(params(extras={"defaults_used": False}))
    other_extras = compute(params(extras={"note": "x"}))

    for result in (baseline, explicit_false, other_extras):
        assert result.sources[0].kind == "user"
        assert result.sources[0].label == "用户输入：一次性投入与月度经营参数"
        assert result.initial_item("franchise_fee").source.kind == "user"
        assert result.initial_item("franchise_fee").source.label == "用户输入：加盟费"
        assert result.monthly_item("rent").source.kind == "user"
        # 口径派生项保持原样的 assumption(口径) 来源
        assert result.initial_item("rent_deposit").source.kind == "assumption"
        assert result.initial_item("rent_deposit").source.label == "口径：租金押金 = 月租金 × 押金月数"
        assert result.monthly_item("labor").source.kind == "assumption"


def test_defaults_used_in_mapping_is_accepted_and_propagated():
    payload = {**params().to_dict(), "extras": {"defaults_used": True, "form_version": "v2"}}

    validated = validate_params(payload)
    assert validated.extras["defaults_used"] is True

    result = compute(payload)
    assert result.sources[0].kind == "assumption"
    assert "示例默认值" in result.sources[0].label
    assert result.params_snapshot["extras"] == {"defaults_used": True, "form_version": "v2"}
    assert result.monthly_net_profit == pytest.approx(17150, abs=TOL)
    # extras 不触发未知键提示
    assert not any("未知参数键" in warning for warning in result.warnings)


def test_sources_cover_user_input_scenarios_sensitivity_and_ranges():
    result = compute(
        params(ramp_months=2, depreciation_months=36),
        revenue_inputs=sample_revenue_estimate().to_financial_inputs(),
    )
    labels = [source.label for source in result.sources]

    assert any("用户输入" in label for label in labels)
    assert any("三情景" in label for label in labels)
    assert any("敏感性" in label for label in labels)
    assert any("营收区间" in label for label in labels)
    assert any("折旧摊销" in label for label in labels)
    assert any("爬坡期" in label for label in labels)
    assert all(source.kind in ("user", "assumption", "benchmark", "public", "mcp") for source in result.sources)
