"""参数校验与业务提示（清单 8：面积 / 客单价 > 0、非负整数、食材率 (0,1]、比率合理范围、
预算 ≥ 0、区间 low ≤ base ≤ high）。

约定：
- 所有错误一律抛 ``ria.contracts.RiaValidationError``，消息为**中文**可读文本；
- 不阻断的业务提示由 ``param_warnings`` 返回，最终并入 ``CalcResult.warnings``；
- ``validate_params`` 可被 UI 直接调用（合法时返回规范化后的 ``CostParams``）。
"""
from __future__ import annotations

from dataclasses import fields
from typing import Any, Mapping

from ria.contracts import COST_PARAM_LABELS, CostParams, RiaValidationError

#: 区间输入 / 结果档位（与 ``ria.contracts.RangeValue`` 一致）。
LEVELS: tuple[str, ...] = ("low", "base", "high")

#: ``revenue_inputs`` 必须提供的区间字段（monthly_revenue 可缺省，缺省时按日客流 × 客单价推算）。
REQUIRED_REVENUE_KEYS: tuple[str, ...] = ("daily_customers", "average_order_value")

_INT_FIELDS: tuple[str, ...] = ("employees", "deposit_months", "ramp_months", "depreciation_months")

_AMOUNT_FIELDS: tuple[str, ...] = (
    "franchise_fee",
    "monthly_rent",
    "decoration_cost_per_sqm",
    "equipment_cost",
    "initial_material_cost",
    "other_initial_cost",
    "transfer_fee",
    "franchise_deposit",
    "design_fee",
    "training_fee",
    "license_fee",
    "opening_marketing_cost",
    "software_system_cost",
    "working_capital",
    "average_salary",
    "monthly_utilities",
    "monthly_other_cost",
    "monthly_marketing",
    "monthly_maintenance",
    "monthly_packaging",
    "monthly_insurance",
    "monthly_manager_cost",
)

_RATE_FIELDS: tuple[str, ...] = ("tax_rate", "platform_commission_rate", "franchise_royalty_rate")

_NUMERIC_FIELDS: frozenset[str] = frozenset(_INT_FIELDS) | frozenset(_AMOUNT_FIELDS) | frozenset(
    _RATE_FIELDS
) | frozenset(
    {
        "store_area",
        "daily_customers",
        "average_order_value",
        "material_cost_ratio",
        "operating_days_per_month",
        "ramp_start_ratio",
        "budget",
        "optimistic_traffic_multiplier",
        "optimistic_material_delta",
        "pessimistic_traffic_multiplier",
        "pessimistic_material_delta",
    }
)

#: 业务提示阈值（超过只提示、不阻断）。
MATERIAL_WARN_THRESHOLD = 0.50
RATE_WARN_THRESHOLD = 0.30
DAYS_WARN_THRESHOLD = 20.0


#: 错误/提示消息里使用的中文名（不带单位括号，读起来更自然）；未收录的回落 COST_PARAM_LABELS。
_MESSAGE_LABELS: dict[str, str] = {
    "store_area": "面积",
    "employees": "员工数",
    "deposit_months": "押金月数",
    "ramp_months": "爬坡期月数",
    "depreciation_months": "折旧摊销年限",
    "operating_days_per_month": "营业天数",
    "ramp_start_ratio": "爬坡首月系数",
    "ramp_curve": "爬坡系数序列",
    "daily_customers": "日客流",
    "average_order_value": "客单价",
    "monthly_revenue": "月营收",
    "material_cost_ratio": "食材成本率",
    "tax_rate": "税费及附加率",
    "platform_commission_rate": "平台佣金率",
    "franchise_royalty_rate": "品牌权益金率",
    "monthly_rent": "月租金",
    "average_salary": "人均月薪",
    "monthly_utilities": "水电燃气",
    "monthly_other_cost": "其他月度费用",
    "monthly_marketing": "营销推广",
    "monthly_maintenance": "维修保养",
    "monthly_packaging": "包装耗材",
    "monthly_insurance": "保险",
    "monthly_manager_cost": "店长/托管费",
    "franchise_fee": "加盟费",
    "decoration_cost_per_sqm": "装修单价",
    "equipment_cost": "设备购置",
    "initial_material_cost": "首批物料",
    "other_initial_cost": "其他一次性投入",
    "transfer_fee": "转让费",
    "franchise_deposit": "加盟保证金/履约金",
    "design_fee": "设计费",
    "training_fee": "培训费",
    "license_fee": "办证费",
    "opening_marketing_cost": "开业营销",
    "software_system_cost": "软件系统",
    "working_capital": "流动资金",
    "budget": "预算",
    "optimistic_traffic_multiplier": "乐观客流系数",
    "optimistic_material_delta": "乐观食材率变动",
    "pessimistic_traffic_multiplier": "悲观客流系数",
    "pessimistic_material_delta": "悲观食材率变动",
}


def _label(name: str) -> str:
    return _MESSAGE_LABELS.get(name) or COST_PARAM_LABELS.get(name) or name


# ---------------------------------------------------------------------------
# 参数规范化（CostParams | Mapping → CostParams）
# ---------------------------------------------------------------------------


def coerce_params(params: CostParams | Mapping[str, Any]) -> tuple[CostParams, list[str]]:
    """把 ``CostParams`` / 同名字典规范化为 ``CostParams``，返回 (参数, 提示列表)。

    同名字典里整数字段与数值字段先做原始值检查（``CostParams.from_dict`` 会静默丢弃非法值，
    这里要给出中文报错），未知键忽略并提示。
    """
    if isinstance(params, CostParams):
        return params, []
    if not isinstance(params, Mapping):
        raise RiaValidationError(
            "测算参数必须是 CostParams 或同名字典（Mapping），"
            f"收到 {type(params).__name__}"
        )

    warnings: list[str] = []
    known = {f.name for f in fields(CostParams)}
    unknown = sorted(str(k) for k in params if str(k) not in known)
    if unknown:
        warnings.append(f"已忽略未知参数键：{', '.join(unknown)}")

    for name in _INT_FIELDS:
        raw = params.get(name)
        if raw is not None:
            _require_whole_number(name, raw)
    for name in sorted(_NUMERIC_FIELDS):
        raw = params.get(name)
        if raw is not None:
            _require_number(name, raw)

    try:
        coerced = CostParams.from_dict(params)
    except RiaValidationError:
        raise
    except Exception as exc:  # pragma: no cover - 防御分支
        raise RiaValidationError(f"测算参数字典格式非法：{exc}") from exc
    return coerced, warnings


def _require_number(name: str, raw: Any) -> None:
    if isinstance(raw, bool):
        return  # bool 可转 float，交由业务校验处理
    try:
        float(raw)
    except (TypeError, ValueError):
        raise RiaValidationError(f"{_label(name)} 的值不是数值：{raw!r}") from None


def _require_whole_number(name: str, raw: Any) -> None:
    label = _label(name)
    if isinstance(raw, bool):
        raise RiaValidationError(f"{label}必须为非负整数（当前 {raw!r}）")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise RiaValidationError(f"{label}必须为非负整数（当前 {raw!r}）") from None
    if not value.is_integer() or value < 0:
        raise RiaValidationError(f"{label}必须为非负整数（当前 {raw!r}）")


# ---------------------------------------------------------------------------
# 参数校验（错误 → RiaValidationError）
# ---------------------------------------------------------------------------


def validate_params(
    params: CostParams | Mapping[str, Any],
    *,
    allow_zero_order_value: bool = False,
) -> CostParams:
    """校验测算参数；非法输入抛 ``RiaValidationError``（中文），合法时返回规范化后的 CostParams。

    UI 可直接调用本函数做提交前校验。

    ``allow_zero_order_value=True`` 时允许 ``average_order_value == 0``（负值仍拒绝）：
    客单价/客流由位置营收 ``revenue_inputs`` 提供时（见 ``compute``），参数里的标量
    客单价可以为 0；调用方需先用 ``revenue_inputs_order_value_is_valid()`` 确认
    ``revenue_inputs`` 真的提供了一档均 > 0 的客单价区间。
    """
    coerced, _ = coerce_params(params)
    _validate_cost_params(coerced, allow_zero_order_value=allow_zero_order_value)
    return coerced


def _validate_cost_params(cp: CostParams, *, allow_zero_order_value: bool = False) -> None:
    if float(cp.store_area) <= 0:
        raise RiaValidationError(
            f"面积必须大于 0（当前 {cp.store_area}）；请填写门店实际面积（㎡）"
        )

    employees = cp.employees
    if (
        isinstance(employees, bool)
        or float(employees) != int(employees)
        or int(employees) < 0
    ):
        raise RiaValidationError(f"{_label('employees')}必须为非负整数（当前 {employees!r}）")

    order_value = float(cp.average_order_value)
    if order_value < 0 or (order_value == 0 and not allow_zero_order_value):
        raise RiaValidationError(
            f"客单价必须大于 0（当前 {cp.average_order_value}）；"
            "客单价为 0 会把月营收算成 0，无法估算回本与保本客流"
        )
    if float(cp.daily_customers) < 0:
        raise RiaValidationError(f"日客流不能为负数（当前 {cp.daily_customers}）")

    material = float(cp.material_cost_ratio)
    if not (0 < material <= 1):
        raise RiaValidationError(
            f"食材成本率必须在 (0, 1] 区间内（当前 {cp.material_cost_ratio}）；"
            "0 表示没有食材成本、1 表示没有毛利空间"
        )

    for name in _RATE_FIELDS:
        value = float(getattr(cp, name))
        if not (0 <= value < 1):
            raise RiaValidationError(
                f"{_label(name)}必须在 [0, 1) 区间内（当前 {value}）；请填写占营收的比例（如 0.05 表示 5%）"
            )

    variable_rate = material + float(cp.tax_rate) + float(cp.platform_commission_rate) + float(
        cp.franchise_royalty_rate
    )
    if variable_rate > 1:
        raise RiaValidationError(
            "食材率与税费/佣金/权益金的合计变动成本率必须不超过 1"
            f"（当前 {variable_rate:.4f}），否则每卖一份都在亏钱"
        )

    for name in _AMOUNT_FIELDS:
        value = float(getattr(cp, name))
        if value < 0:
            raise RiaValidationError(f"{_label(name)}不能为负数（当前 {value}）")

    for name in ("deposit_months", "ramp_months", "depreciation_months"):
        value = getattr(cp, name)
        if isinstance(value, bool) or float(value) != int(value) or int(value) < 0:
            raise RiaValidationError(f"{_label(name)}必须为非负整数（当前 {value!r}）")

    days = float(cp.operating_days_per_month)
    if not (0 < days <= 31):
        raise RiaValidationError(f"营业天数必须大于 0 且不超过 31 天/月（当前 {days}）")

    start_ratio = float(cp.ramp_start_ratio)
    if not (0 < start_ratio <= 1):
        raise RiaValidationError(f"爬坡首月系数必须在 (0, 1] 区间内（当前 {start_ratio}）")
    for index, value in enumerate(cp.ramp_curve, start=1):
        if not (0 < float(value) <= 1):
            raise RiaValidationError(
                f"爬坡系数必须在 (0, 1] 区间内（第 {index} 项为 {value}）；系数表示当月营收相对稳态的比例"
            )

    for name in ("optimistic_traffic_multiplier", "pessimistic_traffic_multiplier"):
        value = float(getattr(cp, name))
        if value <= 0:
            raise RiaValidationError(f"{_label(name)}必须大于 0（当前 {value}）")
    for name in ("optimistic_material_delta", "pessimistic_material_delta"):
        value = float(getattr(cp, name))
        if not (-1 <= value <= 1):
            raise RiaValidationError(f"{_label(name)}必须在 [-1, 1] 区间内（当前 {value}）")

    if cp.budget is not None and float(cp.budget) < 0:
        raise RiaValidationError(f"预算不能为负数（当前 {cp.budget}）")


# ---------------------------------------------------------------------------
# 区间校验（revenue_inputs）
# ---------------------------------------------------------------------------


def revenue_inputs_order_value_is_valid(revenue_inputs: Any) -> bool:
    """``revenue_inputs`` 是否提供了三档均 > 0 且 low ≤ base ≤ high 的客单价区间。

    仅用于决定是否放行 ``params.average_order_value == 0``（D3 修复）：逐项探针、**不抛错**；
    真正的校验仍由 ``validate_revenue_inputs`` 负责。
    """
    if not isinstance(revenue_inputs, Mapping):
        return False
    raw = revenue_inputs.get("average_order_value")
    if not isinstance(raw, Mapping):
        return False
    values: list[float] = []
    for level in LEVELS:
        raw_value = raw.get(level)
        if raw_value is None or isinstance(raw_value, bool):
            return False
        try:
            values.append(float(raw_value))
        except (TypeError, ValueError):
            return False
    if any(value <= 0 for value in values):
        return False
    low, base, high = values
    tolerance = 1e-9 * max(1.0, abs(low), abs(base), abs(high))
    return low - tolerance <= base <= high + tolerance


def validate_revenue_inputs(
    revenue_inputs: Mapping[str, Any],
) -> dict[str, dict[str, float]]:
    """校验 ``revenue_inputs``（``RevenueEstimate.to_financial_inputs()`` 形状）并返回规范化区间。

    返回 ``{key: {"low": .., "base": .., "high": ..}}``；非法输入抛中文 ``RiaValidationError``。
    """
    if not isinstance(revenue_inputs, Mapping):
        raise RiaValidationError(
            "revenue_inputs 必须是字典："
            '{"daily_customers": {low,base,high}, "average_order_value": {...}, "monthly_revenue": {...}}'
        )
    known = ("daily_customers", "average_order_value", "monthly_revenue")
    out: dict[str, dict[str, float]] = {}
    for key in known:
        raw = revenue_inputs.get(key)
        if raw is None:
            if key in REQUIRED_REVENUE_KEYS:
                raise RiaValidationError(
                    f"revenue_inputs 缺少区间字段：{key}（需含 low/base/high）"
                )
            continue
        out[key] = _validate_range(key, raw)
    return out


def _validate_range(key: str, raw: Any) -> dict[str, float]:
    label = _label(key)
    if not isinstance(raw, Mapping):
        raise RiaValidationError(
            f"{label}区间必须是含 low/base/high 的字典（收到 {type(raw).__name__}）"
        )
    missing = [level for level in LEVELS if raw.get(level) is None]
    if missing:
        raise RiaValidationError(
            f"{label}区间缺少档位：{'、'.join(missing)}（需含 low/base/high）"
        )
    values: dict[str, float] = {}
    for level in LEVELS:
        raw_value = raw[level]
        if isinstance(raw_value, bool):
            raise RiaValidationError(f"{label}区间的 {level} 档不是数值：{raw_value!r}")
        try:
            values[level] = float(raw_value)
        except (TypeError, ValueError):
            raise RiaValidationError(
                f"{label}区间的 {level} 档不是数值：{raw_value!r}"
            ) from None
    low, base, high = values["low"], values["base"], values["high"]
    tolerance = 1e-9 * max(1.0, abs(low), abs(base), abs(high))
    if not (low - tolerance <= base <= high + tolerance):
        raise RiaValidationError(
            f"区间非法：{label}必须满足 low ≤ base ≤ high"
            f"（收到 low={low}、base={base}、high={high}）"
        )
    for level in LEVELS:
        if values[level] < 0:
            raise RiaValidationError(f"{label}区间的 {level} 档不能为负数：{values[level]}")
    if key == "average_order_value":
        for level in LEVELS:
            if values[level] <= 0:
                raise RiaValidationError(
                    f"客单价必须大于 0（revenue_inputs.average_order_value.{level}={values[level]}）"
                )
    return values


# ---------------------------------------------------------------------------
# 业务提示（不阻断）
# ---------------------------------------------------------------------------


def param_warnings(params: CostParams | Mapping[str, Any]) -> list[str]:
    """对参数生成不阻断的中文业务提示（前提：参数已通过 ``validate_params``）。"""
    cp, warnings_from_coercion = coerce_params(params)
    warnings: list[str] = list(warnings_from_coercion)

    material = float(cp.material_cost_ratio)
    if material == 1:
        warnings.append("食材成本率为 100%：没有毛利空间，任何营收都无法覆盖固定成本")
    elif material > MATERIAL_WARN_THRESHOLD:
        warnings.append(f"食材成本率偏高（{material:.0%}），请核实食材成本与定价")

    for name in _RATE_FIELDS:
        value = float(getattr(cp, name))
        if value > RATE_WARN_THRESHOLD:
            warnings.append(f"{_label(name)}偏高（{value:.0%}），请核实合同与平台费率")

    if float(cp.operating_days_per_month) < DAYS_WARN_THRESHOLD:
        warnings.append(
            f"营业天数偏少（{float(cp.operating_days_per_month):g} 天/月），请确认是否含固定休店日"
        )
    return warnings


__all__ = [
    "LEVELS",
    "REQUIRED_REVENUE_KEYS",
    "coerce_params",
    "validate_params",
    "revenue_inputs_order_value_is_valid",
    "validate_revenue_inputs",
    "param_warnings",
]
