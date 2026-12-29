"""ria.calc — 确定性投资测算引擎（T1 负责）。

对外入口：

- ``compute(params, profile=None, *, revenue_inputs=None, level="base") -> CalcResult``（冻结签名）
- ``validate_params(params, *, allow_zero_order_value=False) -> CostParams``
  （UI 可调用的中文校验入口，非法抛 RiaValidationError）
- ``param_warnings(params) -> list[str]``（不阻断的业务提示）
- ``param_defaults(store_type=None) -> dict``（读 ``config/cost_defaults.yaml``）
- ``make_legacy_params() -> CostParams``（旧 API 基线默认参数）
"""
from __future__ import annotations

from ria.calc.defaults import (
    CONFIG_PATH,
    cost_item_source,
    cost_item_spec,
    make_legacy_params,
    param_defaults,
)
from ria.calc.engine import PAYBACK_HORIZON_MONTHS, SCENARIO_LABELS, compute
from ria.calc.validation import (
    LEVELS,
    coerce_params,
    param_warnings,
    revenue_inputs_order_value_is_valid,
    validate_params,
    validate_revenue_inputs,
)

__all__ = [
    "compute",
    "validate_params",
    "validate_revenue_inputs",
    "revenue_inputs_order_value_is_valid",
    "param_warnings",
    "coerce_params",
    "param_defaults",
    "cost_item_spec",
    "cost_item_source",
    "make_legacy_params",
    "LEVELS",
    "PAYBACK_HORIZON_MONTHS",
    "SCENARIO_LABELS",
    "CONFIG_PATH",
]
