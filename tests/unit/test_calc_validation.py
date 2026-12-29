"""参数校验与边界（清单 8）：面积 / 客单价 > 0、员工数非负整数、食材率 (0,1]、比率范围、
预算 ≥ 0、区间 low ≤ base ≤ high；所有错误均为中文 ``RiaValidationError``。
"""
from __future__ import annotations

import re

import pytest

from ria.calc import compute, param_warnings, validate_params, validate_revenue_inputs
from ria.calc.validation import coerce_params, revenue_inputs_order_value_is_valid
from ria.contracts import CostParams, RiaValidationError
from tests.fixtures.samples import sample_cost_params

CJK = re.compile(r"[\u4e00-\u9fff]")


def params(**overrides) -> CostParams:
    """基线 ``CostParams`` + 覆盖项（直接构造，保留非整数值以便校验测试）。"""
    return CostParams(**{**sample_cost_params().to_dict(), **overrides})


def assert_chinese_error(exc_info, expected: str) -> None:
    message = str(exc_info.value)
    assert expected in message, message
    assert CJK.search(message), f"错误消息必须含中文：{message!r}"
    assert isinstance(exc_info.value, RiaValidationError)
    assert isinstance(exc_info.value, ValueError)  # 旧 ``except ValueError`` 仍可捕获


# ---------------------------------------------------------------------------
# 面积 / 客单价 / 员工数 / 客流
# ---------------------------------------------------------------------------


def test_zero_area_is_rejected():
    with pytest.raises(RiaValidationError) as exc_info:
        compute(params(store_area=0))
    assert_chinese_error(exc_info, "面积必须大于 0")


def test_negative_area_is_rejected():
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(store_area=-10))
    assert_chinese_error(exc_info, "面积必须大于 0")


def test_zero_order_value_is_rejected():
    with pytest.raises(RiaValidationError) as exc_info:
        compute(params(average_order_value=0))
    assert_chinese_error(exc_info, "客单价必须大于 0")


def test_zero_order_value_is_rejected_by_validate_params_by_default():
    # 默认不放行：没有 revenue_inputs 的场景保持原校验
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(average_order_value=0))
    assert_chinese_error(exc_info, "客单价必须大于 0")


def test_validate_params_can_allow_zero_order_value_when_revenue_inputs_supply_it():
    # D3：由位置营收提供客单价时，params 的标量客单价可以为 0
    validated = validate_params(params(average_order_value=0), allow_zero_order_value=True)
    assert validated.average_order_value == 0.0
    # 负值在放行模式下也必须拒绝
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(average_order_value=-0.01), allow_zero_order_value=True)
    assert_chinese_error(exc_info, "客单价必须大于 0")


def test_revenue_inputs_order_value_probe():
    valid = {
        "daily_customers": {"low": 120, "base": 150, "high": 180},
        "average_order_value": {"low": 16, "base": 18, "high": 20},
    }
    assert revenue_inputs_order_value_is_valid(valid) is True
    # 缺失 / 非 Mapping / 缺档位 / 有档位 ≤ 0 / 序非法 / 非数值 → 不放行
    assert revenue_inputs_order_value_is_valid(None) is False
    assert revenue_inputs_order_value_is_valid([]) is False
    assert revenue_inputs_order_value_is_valid({"daily_customers": valid["daily_customers"]}) is False
    assert revenue_inputs_order_value_is_valid(
        {"average_order_value": {"low": 0.0, "base": 18, "high": 20}}
    ) is False
    assert revenue_inputs_order_value_is_valid(
        {"average_order_value": {"low": 16, "base": 18}}
    ) is False
    assert revenue_inputs_order_value_is_valid(
        {"average_order_value": {"low": 20, "base": 18, "high": 16}}
    ) is False
    assert revenue_inputs_order_value_is_valid(
        {"average_order_value": {"low": "便宜", "base": 18, "high": 20}}
    ) is False


def test_negative_order_value_is_rejected():
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(average_order_value=-5))
    assert_chinese_error(exc_info, "客单价必须大于 0")


def test_negative_daily_customers_is_rejected():
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(daily_customers=-1))
    assert_chinese_error(exc_info, "日客流不能为负数")


@pytest.mark.parametrize("employees", [-1, 2.5, 0.5])
def test_invalid_employee_count_is_rejected(employees):
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(employees=employees))
    assert_chinese_error(exc_info, "员工数必须为非负整数")


def test_float_employees_in_mapping_is_rejected_not_truncated():
    payload = {**params().to_dict(), "employees": 3.5}
    with pytest.raises(RiaValidationError) as exc_info:
        compute(payload)
    assert_chinese_error(exc_info, "员工数必须为非负整数")


def test_zero_employees_is_allowed():
    # 员工数非负：0 人合法（人工成本为 0）
    result = compute(params(employees=0))
    assert result.monthly_item("labor").amount == 0.0
    assert result.fixed_monthly_costs == pytest.approx(15500, abs=1e-6)


# ---------------------------------------------------------------------------
# 食材率 / 比率类字段
# ---------------------------------------------------------------------------


def test_material_cost_ratio_must_be_positive():
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(material_cost_ratio=0))
    assert_chinese_error(exc_info, "食材成本率必须在 (0, 1] 区间内")


def test_material_cost_ratio_above_one_is_rejected():
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(material_cost_ratio=1.2))
    assert_chinese_error(exc_info, "食材成本率必须在 (0, 1] 区间内")


def test_material_cost_ratio_one_is_allowed_but_warned():
    result = compute(params(material_cost_ratio=1.0))

    assert result.break_even_daily_customers is None
    assert any("没有毛利空间" in warning for warning in result.warnings)
    assert any("无法计算盈亏平衡点" in warning for warning in result.warnings)


def test_high_material_cost_ratio_gives_business_warning():
    warnings = param_warnings(params(material_cost_ratio=0.6))
    assert any("食材成本率偏高" in warning for warning in warnings)


@pytest.mark.parametrize(
    "field", ["tax_rate", "platform_commission_rate", "franchise_royalty_rate"]
)
def test_rate_fields_must_be_within_zero_and_one(field):
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(**{field: 1.0}))
    assert_chinese_error(exc_info, "必须在 [0, 1) 区间内")

    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(**{field: -0.1}))
    assert_chinese_error(exc_info, "必须在 [0, 1) 区间内")


def test_combined_variable_cost_rate_must_not_exceed_one():
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(
            params(
                material_cost_ratio=0.8,
                tax_rate=0.1,
                platform_commission_rate=0.1,
                franchise_royalty_rate=0.1,
            )
        )
    assert_chinese_error(exc_info, "合计变动成本率必须不超过 1")


def test_high_rate_fields_give_business_warning():
    warnings = param_warnings(params(tax_rate=0.4, platform_commission_rate=0.35))
    assert any("税费及附加率偏高" in warning for warning in warnings)
    assert any("平台佣金率偏高" in warning for warning in warnings)


# ---------------------------------------------------------------------------
# 金额 / 整数字段 / 天数 / 爬坡 / 情景 / 预算
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("field", ["franchise_fee", "monthly_rent", "monthly_marketing"])
def test_negative_amount_fields_are_rejected(field):
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(**{field: -1}))
    assert_chinese_error(exc_info, "不能为负数")


@pytest.mark.parametrize("field", ["deposit_months", "ramp_months", "depreciation_months"])
def test_integer_fields_must_be_non_negative_whole_numbers(field):
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(**{field: 1.5}))
    assert_chinese_error(exc_info, "必须为非负整数")

    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(**{field: -1}))
    assert_chinese_error(exc_info, "必须为非负整数")

    # 字典输入路径同样拦截小数（不能被 CostParams.from_dict 静默截断）
    with pytest.raises(RiaValidationError) as exc_info:
        compute({**params().to_dict(), field: 1.5})
    assert_chinese_error(exc_info, "必须为非负整数")


@pytest.mark.parametrize("days", [0, 32, -1])
def test_operating_days_must_be_within_one_month(days):
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(operating_days_per_month=days))
    assert_chinese_error(exc_info, "营业天数必须大于 0 且不超过 31 天/月")


def test_few_operating_days_gives_business_warning():
    warnings = param_warnings(params(operating_days_per_month=15))
    assert any("营业天数偏少" in warning for warning in warnings)


@pytest.mark.parametrize("ratio", [0, 1.5, -0.2])
def test_ramp_start_ratio_must_be_within_zero_and_one(ratio):
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(ramp_start_ratio=ratio))
    assert_chinese_error(exc_info, "爬坡首月系数必须在 (0, 1] 区间内")


@pytest.mark.parametrize("curve", [[0.5, 1.2], [0.0, 1.0], [-0.5]])
def test_ramp_curve_values_must_be_within_zero_and_one(curve):
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(ramp_months=len(curve), ramp_curve=curve))
    assert_chinese_error(exc_info, "爬坡系数必须在 (0, 1] 区间内")


@pytest.mark.parametrize(
    "field", ["optimistic_traffic_multiplier", "pessimistic_traffic_multiplier"]
)
def test_scenario_multipliers_must_be_positive(field):
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(**{field: 0}))
    assert_chinese_error(exc_info, "必须大于 0")


@pytest.mark.parametrize(
    "field", ["optimistic_material_delta", "pessimistic_material_delta"]
)
def test_scenario_material_deltas_must_be_within_range(field):
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(**{field: 2.0}))
    assert_chinese_error(exc_info, "必须在 [-1, 1] 区间内")


def test_negative_budget_is_rejected():
    with pytest.raises(RiaValidationError) as exc_info:
        validate_params(params(budget=-100))
    assert_chinese_error(exc_info, "预算不能为负数")


def test_zero_budget_is_allowed():
    assert validate_params(params(budget=0)).budget == 0


# ---------------------------------------------------------------------------
# params 类型与字典兼容
# ---------------------------------------------------------------------------


def test_params_must_be_cost_params_or_mapping():
    with pytest.raises(RiaValidationError) as exc_info:
        compute("not-a-params")
    assert_chinese_error(exc_info, "测算参数必须是 CostParams 或同名字典")


def test_validate_params_returns_cost_params_for_mapping():
    validated = validate_params(params().to_dict())
    assert isinstance(validated, CostParams)
    assert validated.store_area == 40.0


def test_non_numeric_value_in_mapping_is_rejected():
    payload = {**params().to_dict(), "monthly_rent": "很贵"}
    with pytest.raises(RiaValidationError) as exc_info:
        compute(payload)
    assert_chinese_error(exc_info, "不是数值")


def test_coerce_params_reports_unknown_keys():
    coerced, warnings = coerce_params({**params().to_dict(), "foo": 1, "bar": 2})
    assert isinstance(coerced, CostParams)
    assert any("foo" in warning and "bar" in warning for warning in warnings)


def test_minimal_valid_params_only_requires_area_and_order_value():
    # 只有面积与客单价 > 0、其余为 0 时也应可算（不抛错）
    result = compute({"store_area": 30, "average_order_value": 20})
    assert result.total_initial_investment == 0.0
    assert result.monthly_revenue == 0.0
    assert result.monthly_net_profit == 0.0
    assert result.payback_months is None
    assert result.monthly_roi is None


# ---------------------------------------------------------------------------
# revenue_inputs 区间校验
# ---------------------------------------------------------------------------


def test_revenue_inputs_low_base_high_must_be_ordered():
    with pytest.raises(RiaValidationError) as exc_info:
        validate_revenue_inputs(
            {
                "daily_customers": {"low": 200, "base": 150, "high": 180},
                "average_order_value": {"low": 16, "base": 18, "high": 20},
            }
        )
    assert_chinese_error(exc_info, "区间非法")
    assert "low ≤ base ≤ high" in str(exc_info.value)


def test_revenue_inputs_missing_level_is_rejected():
    with pytest.raises(RiaValidationError) as exc_info:
        validate_revenue_inputs(
            {
                "daily_customers": {"low": 120, "base": 150},
                "average_order_value": {"low": 16, "base": 18, "high": 20},
            }
        )
    assert_chinese_error(exc_info, "缺少档位")


def test_revenue_inputs_missing_required_key_is_rejected():
    with pytest.raises(RiaValidationError) as exc_info:
        validate_revenue_inputs({"daily_customers": {"low": 120, "base": 150, "high": 180}})
    assert_chinese_error(exc_info, "缺少区间字段：average_order_value")


def test_revenue_inputs_non_numeric_level_is_rejected():
    with pytest.raises(RiaValidationError) as exc_info:
        validate_revenue_inputs(
            {
                "daily_customers": {"low": "多", "base": 150, "high": 180},
                "average_order_value": {"low": 16, "base": 18, "high": 20},
            }
        )
    assert_chinese_error(exc_info, "不是数值")


def test_revenue_inputs_negative_level_is_rejected():
    with pytest.raises(RiaValidationError) as exc_info:
        validate_revenue_inputs(
            {
                "daily_customers": {"low": -1, "base": 150, "high": 180},
                "average_order_value": {"low": 16, "base": 18, "high": 20},
            }
        )
    assert_chinese_error(exc_info, "不能为负数")


def test_revenue_inputs_zero_order_value_level_is_rejected():
    with pytest.raises(RiaValidationError) as exc_info:
        validate_revenue_inputs(
            {
                "daily_customers": {"low": 120, "base": 150, "high": 180},
                "average_order_value": {"low": 0, "base": 18, "high": 20},
            }
        )
    assert_chinese_error(exc_info, "客单价必须大于 0")


def test_revenue_inputs_must_be_mapping():
    with pytest.raises(RiaValidationError) as exc_info:
        validate_revenue_inputs(["daily_customers"])
    assert_chinese_error(exc_info, "revenue_inputs 必须是字典")


def test_revenue_inputs_valid_shape_is_normalized():
    normalized = validate_revenue_inputs(
        {
            "daily_customers": {"low": "120", "base": 150, "high": 180.0},
            "average_order_value": {"low": 16, "base": 18, "high": 20},
        }
    )
    assert normalized["daily_customers"] == {"low": 120.0, "base": 150.0, "high": 180.0}
    assert set(normalized) == {"daily_customers", "average_order_value"}
