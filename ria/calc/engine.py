"""T1 计算引擎：投入 / 月 P&L / 静态与累计回本 / ROI / 保本 / 三情景 / 自适应多因素敏感性与龙卷风。

服务入口（签名冻结，见 docs/notes/T0.md）::

    compute(params, profile=None, *, revenue_inputs=None, level="base") -> CalcResult

口径（完整说明见 docs/notes/T1.md）：

- 月营收 = 日客流 × 客单价 × 营业天数（``operating_days_per_month``，默认 30）
- 固定月度成本 = 租金 + 人工（员工数 × 人均月薪）+ 水电 + 其他月度 + 营销推广 + 维修保养
  + 包装耗材 + 保险 + 店长/托管费 + 折旧摊销
- 比例型变动成本率 = 食材率 + 税费及附加率 + 平台佣金率 + 品牌权益金率
- 月总成本 = 固定成本 + 月营收 × 变动成本率；月净利 = 月营收 − 月总成本
- 静态回本 ``payback_months`` = 初始投入 ÷ 稳态月净利（月净利 ≤ 0 → None + 中文说明）
- 累计回本 ``cumulative_payback_month`` = 累计净现金流转正的月份（按当月内线性插值；
  启用爬坡期时计入爬坡月的低营收，未启用时与静态回本一致）
- 保本日客流 = 固定成本 ÷ [营业天数 × 客单价 × (1 − 变动成本率)]，向上取整为整数人数
- 初始投入 = 加盟费 + 租金押金（月租 × 押金月数）+ 装修（面积 × 装修单价）+ 设备 + 首批物料
  + 其他一次性 + 扩展一次性项（转让费/加盟保证金/设计费/培训费/办证费/开业营销/软件系统/流动资金）
- 折旧摊销：``depreciation_months > 0`` 时 = 可折旧资产合计 ÷ 月份数；默认关闭（0/不计）
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Any, Mapping, Optional, Sequence

from ria.contracts import (
    CalcResult,
    CostItem,
    CostParams,
    RangeValue,
    RiaValidationError,
    ScenarioResult,
    SensitivityPoint,
    SourceRef,
    TornadoItem,
    UserProfile,
)
from ria.calc.defaults import default_depreciable_asset_keys
from ria.calc.validation import (
    LEVELS,
    coerce_params,
    param_warnings,
    revenue_inputs_order_value_is_valid,
    validate_params,
    validate_revenue_inputs,
)

#: 累计回本的模拟上限（月）；超过即视为「按当前假设无法回本」。
PAYBACK_HORIZON_MONTHS = 600

#: 三情景中文标签（键固定 optimistic / neutral / pessimistic）。
SCENARIO_LABELS: dict[str, str] = {
    "optimistic": "乐观",
    "neutral": "中性",
    "pessimistic": "悲观",
}

#: 参数来源（用户逐项填写）。
USER_PARAMS_LABEL = "用户输入：一次性投入与月度经营参数"
#: 参数来源（表单底值来自示例默认值，`params.extras["defaults_used"]` 为真时使用，见 docs/notes/T1.md 第 11 节）。
DEFAULTS_USED_SOURCE_LABEL = "参数表单值（初始为示例默认值，需按实际核实）"
DEFAULTS_USED_SOURCE_NOTE = (
    "参数值是表单初始底值（示例默认值 / 示例基线），不是用户逐项填写的实际数字；"
    "请按品牌方合同与当地行情核实后再决策"
)

#: 旧 API 的一次性投入明细（始终输出，顺序与旧 API 一致）。
_LEGACY_INITIAL_KEYS: tuple[str, ...] = (
    "franchise_fee",
    "rent_deposit",
    "decoration_cost",
    "equipment_cost",
    "initial_material_cost",
    "other_initial_cost",
)

#: 扩展一次性投入（值为 0 时不输出明细行，保证旧 API 基线明细不变）。
_EXTENDED_INITIAL_KEYS: tuple[str, ...] = (
    "transfer_fee",
    "franchise_deposit",
    "design_fee",
    "training_fee",
    "license_fee",
    "opening_marketing_cost",
    "software_system_cost",
    "working_capital",
)

_INITIAL_LABELS: dict[str, str] = {
    "franchise_fee": "加盟费",
    "rent_deposit": "租金押金",
    "decoration_cost": "装修工程",
    "equipment_cost": "设备购置",
    "initial_material_cost": "首批物料",
    "other_initial_cost": "其他一次性",
    "transfer_fee": "转让费",
    "franchise_deposit": "加盟保证金/履约金",
    "design_fee": "设计费",
    "training_fee": "培训费",
    "license_fee": "办证费",
    "opening_marketing_cost": "开业营销",
    "software_system_cost": "软件系统",
    "working_capital": "流动资金",
}

_INITIAL_ORDER: tuple[str, ...] = _LEGACY_INITIAL_KEYS + _EXTENDED_INITIAL_KEYS

#: 月度固定成本项 → CostParams 字段（labor / depreciation 为派生项，单独处理）。
_MONTHLY_FIXED_FIELDS: dict[str, str] = {
    "rent": "monthly_rent",
    "utilities": "monthly_utilities",
    "other_monthly": "monthly_other_cost",
    "monthly_marketing": "monthly_marketing",
    "monthly_maintenance": "monthly_maintenance",
    "monthly_packaging": "monthly_packaging",
    "monthly_insurance": "monthly_insurance",
    "monthly_manager_cost": "monthly_manager_cost",
}

#: 比例型变动成本项 → CostParams 字段。
_MONTHLY_RATIO_FIELDS: dict[str, str] = {
    "material": "material_cost_ratio",
    "tax": "tax_rate",
    "platform_commission": "platform_commission_rate",
    "franchise_royalty": "franchise_royalty_rate",
}

_MONTHLY_LABELS: dict[str, str] = {
    "rent": "月租金",
    "labor": "人工成本",
    "material": "食材成本",
    "utilities": "水电燃气",
    "other_monthly": "其他月度费用",
    "monthly_marketing": "营销推广",
    "monthly_maintenance": "维修保养",
    "monthly_packaging": "包装耗材",
    "monthly_insurance": "保险",
    "monthly_manager_cost": "店长/托管费",
    "tax": "税费及附加",
    "platform_commission": "平台佣金",
    "franchise_royalty": "品牌权益金",
    "depreciation": "折旧摊销",
}

#: 月度成本明细输出顺序：旧 API 的 5 项在前（其余为 0 时不输出）。
_MONTHLY_OUTPUT_ORDER: tuple[str, ...] = (
    "rent",
    "labor",
    "material",
    "utilities",
    "other_monthly",
    "monthly_marketing",
    "monthly_maintenance",
    "monthly_packaging",
    "monthly_insurance",
    "monthly_manager_cost",
    "tax",
    "platform_commission",
    "franchise_royalty",
    "depreciation",
)
_LEGACY_MONTHLY_KEYS: frozenset[str] = frozenset(
    {"rent", "labor", "material", "utilities", "other_monthly"}
)


# ---------------------------------------------------------------------------
# 敏感性 / 龙卷风因子定义（档位围绕基准自适应，不再写死 80~200 人）
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _FactorSpec:
    """单个敏感性因子的档位规则。

    ``mode``：``multiply`` → 档位为基准 × level；``offset`` → 档位为基准 + level（绝对偏移）。
    ``low`` / ``high`` 为龙卷风图低/高档（含义与 ``levels`` 相同）。
    """

    key: str
    label: str
    mode: str
    levels: tuple[float, ...]
    low: float
    high: float
    target_metric: str
    note: str


_FACTOR_SPECS: tuple[_FactorSpec, ...] = (
    _FactorSpec(
        key="daily_customers",
        label="日客流",
        mode="multiply",
        levels=(0.6, 0.8, 1.0, 1.2, 1.4),
        low=0.8,
        high=1.2,
        target_metric="monthly_net_profit",
        note="档位 = 基准 ×0.6~1.4（龙卷风取 ±20%）",
    ),
    _FactorSpec(
        key="average_order_value",
        label="客单价",
        mode="multiply",
        levels=(0.8, 0.9, 1.0, 1.1, 1.2),
        low=0.9,
        high=1.1,
        target_metric="monthly_net_profit",
        note="档位 = 基准 ×0.8~1.2（龙卷风取 ±10%）",
    ),
    _FactorSpec(
        key="monthly_rent",
        label="月租金",
        mode="multiply",
        levels=(0.6, 0.8, 1.0, 1.2, 1.4),
        low=0.8,
        high=1.2,
        target_metric="monthly_net_profit",
        note="档位 = 基准 ×0.6~1.4（龙卷风取 ±20%）",
    ),
    _FactorSpec(
        key="material_cost_ratio",
        label="食材成本率",
        mode="offset",
        levels=(-0.06, -0.03, 0.0, 0.03, 0.06),
        low=-0.03,
        high=0.03,
        target_metric="monthly_net_profit",
        note="档位 = 基准 ±6 个百分点（龙卷风取 ±3 个百分点）",
    ),
    _FactorSpec(
        key="initial_investment",
        label="初始投入",
        mode="multiply",
        levels=(0.6, 0.8, 1.0, 1.2, 1.4),
        low=0.8,
        high=1.2,
        target_metric="payback_months",
        note="一次性投入合计整体缩放，稳态月净利不变、只影响回本；龙卷风取 ±20%",
    ),
)


# ---------------------------------------------------------------------------
# 内部计算结构
# ---------------------------------------------------------------------------


@dataclass
class _State:
    """一次测算的稳态输入（情景/敏感性由它派生变体，避免重复读参数）。"""

    daily_customers: float
    average_order_value: float
    days: float
    monthly_revenue: float
    initial_total: float
    fixed_total: float
    rent: float
    material_rate: float
    other_variable_rate: float  # 税费 + 平台佣金 + 品牌权益金（双渠道下含单均外卖包材率）
    effective_aov: Optional[float] = None  # 双渠道有营收区间时 = 堂食客单价 × 渠道加权系数

    @property
    def variable_rate(self) -> float:
        return self.material_rate + self.other_variable_rate

    @property
    def break_even_aov(self) -> float:
        return self.effective_aov if self.effective_aov is not None else self.average_order_value


@dataclass
class _Outcome:
    """某一组假设下的稳态月结果与回本指标。"""

    daily_customers: float
    monthly_revenue: float
    total_cost: float
    net_profit: float
    profit_margin: float
    payback_months: Optional[float]
    cumulative_payback_month: Optional[float]
    break_even_daily_customers: Optional[float]
    break_even_daily_customers_rounded: Optional[int]
    break_even_monthly_revenue: Optional[float]


# ---------------------------------------------------------------------------
# 单项计算（纯函数）
# ---------------------------------------------------------------------------


def _initial_amounts(cp: CostParams) -> dict[str, float]:
    """一次性投入明细金额（含派生的租金押金 / 装修工程）。"""
    amounts: dict[str, float] = {
        "franchise_fee": float(cp.franchise_fee),
        "rent_deposit": float(cp.monthly_rent) * int(cp.deposit_months),
        "decoration_cost": float(cp.store_area) * float(cp.decoration_cost_per_sqm),
        "equipment_cost": float(cp.equipment_cost),
        "initial_material_cost": float(cp.initial_material_cost),
        "other_initial_cost": float(cp.other_initial_cost),
        "transfer_fee": float(cp.transfer_fee),
        "franchise_deposit": float(cp.franchise_deposit),
        "design_fee": float(cp.design_fee),
        "training_fee": float(cp.training_fee),
        "license_fee": float(cp.license_fee),
        "opening_marketing_cost": float(cp.opening_marketing_cost),
        "software_system_cost": float(cp.software_system_cost),
        "working_capital": float(cp.working_capital),
    }
    return {key: amounts[key] for key in _INITIAL_ORDER}


def _fixed_costs(cp: CostParams, depreciation: float) -> dict[str, float]:
    """月度固定成本明细（人工与折旧摊销为派生项）。"""
    return {
        "rent": float(cp.monthly_rent),
        "labor": int(cp.employees) * float(cp.average_salary),
        "utilities": float(cp.monthly_utilities),
        "other_monthly": float(cp.monthly_other_cost),
        "monthly_marketing": float(cp.monthly_marketing),
        "monthly_maintenance": float(cp.monthly_maintenance),
        "monthly_packaging": float(cp.monthly_packaging),
        "monthly_insurance": float(cp.monthly_insurance),
        "monthly_manager_cost": float(cp.monthly_manager_cost),
        "depreciation": depreciation,
    }


def _resolve_asset_keys(
    cp: CostParams, initial_amounts: Mapping[str, float]
) -> tuple[list[str], list[str]]:
    """可折旧资产项（``depreciation_months=0`` 时不启用），返回 (有效项, 提示)。"""
    if int(cp.depreciation_months) <= 0:
        return [], []
    keys = [str(k) for k in cp.depreciable_asset_keys] or default_depreciable_asset_keys()
    valid = [key for key in keys if key in initial_amounts]
    unknown = [key for key in keys if key not in initial_amounts]
    warnings: list[str] = []
    if unknown:
        warnings.append(
            "折旧资产项不在一次性投入明细中，已忽略：" + "、".join(unknown)
        )
    return valid, warnings


def _resolve_ramp(cp: CostParams) -> tuple[list[float], list[str]]:
    """爬坡期月度营收系数序列（空列表表示未启用爬坡）。

    - ``ramp_months <= 0`` → 不启用（即使给了 ``ramp_curve`` 也忽略并提示）；
    - 给了 ``ramp_curve`` → 以序列为准（长度与 ``ramp_months`` 不一致时提示）；
    - 未给 ``ramp_curve`` → 从 ``ramp_start_ratio`` 线性爬坡到 1.0。
    """
    warnings: list[str] = []
    months = int(cp.ramp_months)
    if months <= 0:
        if cp.ramp_curve:
            warnings.append(
                "已提供爬坡系数序列（ramp_curve）但 ramp_months=0，爬坡期未启用"
            )
        return [], warnings
    if cp.ramp_curve:
        curve = [float(x) for x in cp.ramp_curve]
        if len(curve) != months:
            warnings.append(
                f"爬坡系数序列长度（{len(curve)}）与 ramp_months（{months}）不一致，以 ramp_curve 为准"
            )
        return curve, warnings
    start = float(cp.ramp_start_ratio)
    if months == 1:
        return [start], warnings
    curve = [start + (1.0 - start) * index / (months - 1) for index in range(months)]
    curve[-1] = 1.0
    return curve, warnings


def _static_payback(initial_total: float, monthly_net_profit: float) -> Optional[float]:
    """静态回本 = 初始投入 ÷ 稳态月净利；月净利 ≤ 0 时无法回本（None）。"""
    if monthly_net_profit <= 0:
        return None
    return initial_total / monthly_net_profit


def _cumulative_payback(
    state: _State, ramp: Sequence[float], steady_profit: float
) -> Optional[float]:
    """累计净现金流转正的月份（按当月内线性插值）。

    未启用爬坡期时与静态回本完全一致；启用时逐月按 ``ramp`` 系数缩放月营收
    （成本结构不变：固定成本照付、变动成本随营收同比例变化），爬坡期结束后按稳态计。
    """
    if not ramp:
        return _static_payback(state.initial_total, steady_profit)
    if state.initial_total <= 0:
        return 0.0
    if steady_profit <= 0:
        # 稳态净现金流不为正，爬坡期营收更低，永远无法转正
        return None
    contribution = 1.0 - state.variable_rate
    cumulative = -state.initial_total
    ramp_length = len(ramp)
    for month in range(1, PAYBACK_HORIZON_MONTHS + 1):
        # 爬坡月按 ramp 系数缩放营收，其后按稳态（系数 1.0）
        ratio = float(ramp[month - 1]) if month <= ramp_length else 1.0
        cash_flow = state.monthly_revenue * ratio * contribution - state.fixed_total
        previous = cumulative
        cumulative += cash_flow
        if cumulative >= 0 and cash_flow > 0:
            return (month - 1) + (-previous) / cash_flow
    return None


def _break_even(
    fixed_total: float, variable_rate: float, average_order_value: float, days: float
) -> tuple[Optional[float], Optional[int], Optional[float]]:
    """保本日客流 / 向上取整人数 / 月保本营收（贡献毛利法，完整固定成本与变动成本口径）。"""
    contribution_rate = 1.0 - variable_rate
    if contribution_rate <= 0 or average_order_value <= 0 or days <= 0:
        return None, None, None
    break_even_daily = fixed_total / (days * average_order_value * contribution_rate)
    break_even_monthly = fixed_total / contribution_rate
    rounded = int(math.ceil(break_even_daily)) if break_even_daily > 0 else 0
    return break_even_daily, rounded, break_even_monthly


def _evaluate(state: _State, ramp: Sequence[float]) -> _Outcome:
    """按给定稳态输入算月 P&L、保本与回本。"""
    variable_rate = state.variable_rate
    total_cost = state.fixed_total + state.monthly_revenue * variable_rate
    net_profit = state.monthly_revenue - total_cost
    margin = net_profit / state.monthly_revenue if state.monthly_revenue > 0 else 0.0
    break_even_daily, break_even_rounded, break_even_monthly = _break_even(
        state.fixed_total, variable_rate, state.break_even_aov, state.days
    )
    return _Outcome(
        daily_customers=state.daily_customers,
        monthly_revenue=state.monthly_revenue,
        total_cost=total_cost,
        net_profit=net_profit,
        profit_margin=margin,
        payback_months=_static_payback(state.initial_total, net_profit),
        cumulative_payback_month=_cumulative_payback(state, ramp, net_profit),
        break_even_daily_customers=break_even_daily,
        break_even_daily_customers_rounded=break_even_rounded,
        break_even_monthly_revenue=break_even_monthly,
    )


# ---------------------------------------------------------------------------
# 明细行
# ---------------------------------------------------------------------------


def _defaults_used(cp: CostParams) -> bool:
    """``params.extras["defaults_used"]`` 为真 → 参数底值是示例默认值（不是用户逐项填写）。"""
    extras = cp.extras if isinstance(cp.extras, Mapping) else {}
    return bool(extras.get("defaults_used"))


def _item_source(cp: CostParams, *, label: str, formula: Optional[str] = None) -> SourceRef:
    """明细行的来源标注。

    - ``extras["defaults_used"]`` 为真：参数底值为示例默认值 → ``SourceRef.assumption``
      （label 含「示例默认值」「需按实际核实」），避免把默认值误标成「用户输入」；
    - 否则：有 ``formula`` 的派生项 → ``SourceRef.assumption(口径)``，其余 → ``SourceRef.user``。
    """
    if _defaults_used(cp):
        return SourceRef.assumption(
            DEFAULTS_USED_SOURCE_LABEL,
            note=f"{label}：{DEFAULTS_USED_SOURCE_NOTE}",
        )
    if formula:
        return SourceRef.assumption(formula)
    return SourceRef.user(f"用户输入：{label}")


def _build_initial_items(cp: CostParams, amounts: Mapping[str, float]) -> list[CostItem]:
    """一次性投入明细：旧 API 的 6 项始终输出，扩展项仅在有金额时输出。"""
    items: list[CostItem] = []
    for key in _INITIAL_ORDER:
        amount = amounts[key]
        if key in _EXTENDED_INITIAL_KEYS and amount == 0:
            continue
        label = _INITIAL_LABELS[key]
        if key == "rent_deposit":
            note = f"{int(cp.deposit_months)} 个月 × {float(cp.monthly_rent):,.2f} 元/月"
            source = _item_source(cp, label=label, formula="口径：租金押金 = 月租金 × 押金月数")
        elif key == "decoration_cost":
            note = f"{float(cp.store_area):g}㎡ × {float(cp.decoration_cost_per_sqm):,.2f} 元/㎡"
            source = _item_source(cp, label=label, formula="口径：装修工程 = 面积 × 装修单价")
        else:
            note = ""
            source = _item_source(cp, label=label)
        items.append(
            CostItem(
                key=key,
                label=label,
                amount=amount,
                category="initial",
                group="一次性投入",
                source=source,
                note=note,
            )
        )
    return items


def _channel_cost_context(
    cp: CostParams, monthly_revenue: float, average_order_value: float
) -> Optional[dict[str, float]]:
    """P1-1 双渠道成本联动上下文（未开启 ``extras["channel_model"]`` 时返回 None，旧路径 0 变化）。

    开启时（``channel_model.enabled`` 为真）：
      - 平台佣金 = 外卖营收 × 外卖佣金率（**仅对外卖营收计提，不乘堂食营收**）；
      - 包材耗材 = 固定月包材 + 外卖月单量 × 单均包材费；
      - 外卖营收占比由外卖订单占比 share、外卖客单价系数 mult、骑行可达修正 bike 共同决定：
        ``delivery_revenue_share = share·bike·mult ÷ ((1−share) + share·bike·mult)``；
        等价地，外卖单量 = 总单量 × share × bike，其中总单量 = 月营收 ÷（客单价 × 上式分母）。
    """
    extras = cp.extras if isinstance(cp.extras, Mapping) else {}
    raw = extras.get("channel_model")
    if not isinstance(raw, Mapping):
        return None
    enabled_raw = raw.get("enabled")
    if isinstance(enabled_raw, str):
        enabled = enabled_raw.strip().lower() in ("1", "true", "yes", "on", "y", "是", "开启")
    else:
        enabled = bool(enabled_raw)
    if not enabled:
        return None

    def _num(key: str, default: float) -> float:
        val = raw.get(key)
        if isinstance(val, bool) or val is None:
            return default
        try:
            num = float(val)
        except (TypeError, ValueError):
            return default
        return num if math.isfinite(num) else default

    share = min(1.0, max(0.0, _num("delivery_share", 0.0)))
    mult = max(0.05, _num("delivery_aov_multiplier", 1.0))
    bike = max(0.05, _num("bike_reach_factor", 1.0))
    commission_rate = min(
        1.0, max(0.0, _num("delivery_commission_rate", float(cp.platform_commission_rate)))
    )
    packaging_per_order = max(0.0, _num("packaging_cost_per_order", 0.0))
    denom = (1.0 - share) + share * bike * mult
    delivery_revenue_share = (share * bike * mult / denom) if denom > 0 else 0.0
    revenue = float(monthly_revenue or 0.0)
    delivery_revenue = revenue * delivery_revenue_share
    total_orders = (
        revenue / (float(average_order_value) * denom)
        if average_order_value > 0 and denom > 0
        else 0.0
    )
    delivery_orders = total_orders * share * bike
    commission = delivery_revenue * commission_rate
    packaging_extra = delivery_orders * packaging_per_order
    effective_commission_rate = (
        commission / revenue
        if revenue > 0
        else delivery_revenue_share * commission_rate
    )
    effective_packaging_rate = (
        packaging_extra / revenue
        if revenue > 0
        else (
            (share * bike * packaging_per_order) / (float(average_order_value) * denom)
            if average_order_value > 0 and denom > 0
            else 0.0
        )
    )
    return {
        "delivery_share": share,
        "delivery_aov_multiplier": mult,
        "bike_reach_factor": bike,
        "revenue_per_demand": denom,
        "delivery_commission_rate": commission_rate,
        "packaging_cost_per_order": packaging_per_order,
        "delivery_revenue": delivery_revenue,
        "delivery_revenue_share": delivery_revenue_share,
        "delivery_orders": delivery_orders,
        "commission": commission,
        "packaging_extra": packaging_extra,
        "effective_commission_rate": effective_commission_rate,
        "effective_packaging_rate": effective_packaging_rate,
    }


def _build_monthly_items(
    cp: CostParams,
    state: _State,
    depreciation: float,
    asset_base: float,
    *,
    channel_ctx: Optional[Mapping[str, float]] = None,
    fixed_costs: Optional[Mapping[str, float]] = None,
) -> list[CostItem]:
    """月度成本明细：旧 API 的 5 项始终输出，扩展/比例/折旧项仅在有金额时输出。

    ``channel_ctx`` 非空（P1-1 双渠道开启）时：平台佣金只按外卖营收计提、包材含外卖单量 × 单均包材费。
    """
    items: list[CostItem] = []
    for key in _MONTHLY_OUTPUT_ORDER:
        label = _MONTHLY_LABELS[key]
        if key == "labor":
            amount = int(cp.employees) * float(cp.average_salary)
            note = f"{int(cp.employees)} 人 × {float(cp.average_salary):,.2f} 元/月"
            source = _item_source(cp, label=label, formula="口径：人工成本 = 员工数 × 人均月薪")
        elif key == "material":
            amount = state.monthly_revenue * state.material_rate
            note = f"月营收 × {state.material_rate:.2%}"
            source = _item_source(cp, label=label, formula="口径：食材成本 = 月营收 × 食材成本率")
        elif key == "depreciation":
            amount = depreciation
            note = (
                f"可折旧资产 {asset_base:,.2f} 元 ÷ {int(cp.depreciation_months)} 个月"
                if int(cp.depreciation_months) > 0
                else "未启用折旧摊销（depreciation_months=0）"
            )
            source = _item_source(
                cp, label=label, formula="口径：折旧摊销 = 可折旧资产合计 ÷ 折旧摊销月数"
            )
        elif key in _MONTHLY_RATIO_FIELDS:
            rate = float(getattr(cp, _MONTHLY_RATIO_FIELDS[key]))
            if key == "platform_commission" and channel_ctx is not None:
                amount = channel_ctx["commission"]
                note = (
                    f"外卖营收 {channel_ctx['delivery_revenue']:,.2f} 元 × 外卖佣金率 "
                    f"{channel_ctx['delivery_commission_rate']:.2%}（仅外卖渠道计提，堂食不计）"
                )
                source = _item_source(
                    cp,
                    label=label,
                    formula="口径：平台佣金 = 外卖营收 × 外卖佣金率（仅外卖渠道计提）",
                )
            else:
                amount = state.monthly_revenue * rate
                note = f"月营收 × {rate:.2%}"
                source = _item_source(
                    cp, label=label, formula=f"口径：{label} = 月营收 × {rate:.2%}"
                )
        else:
            amount = float(getattr(cp, _MONTHLY_FIXED_FIELDS[key]))
            note = ""
            source = _item_source(cp, label=label)
            if key == "monthly_packaging" and channel_ctx is not None:
                amount = float(cp.monthly_packaging) + channel_ctx["packaging_extra"]
                note = (
                    f"固定包材 {float(cp.monthly_packaging):,.2f} 元 + 外卖 "
                    f"{channel_ctx['delivery_orders']:,.0f} 单/月 × "
                    f"{channel_ctx['packaging_cost_per_order']:.2f} 元/单（外卖包材随单量变动）"
                )
                source = _item_source(
                    cp, label=label, formula="口径：包材耗材 = 固定包材 + 外卖单量 × 单均包材"
                )
        if key not in _LEGACY_MONTHLY_KEYS and amount == 0:
            continue
        items.append(
            CostItem(
                key=key,
                label=label,
                amount=amount,
                category="monthly",
                group="月度经营",
                source=source,
                note=note,
                is_recurring=True,
            )
        )
    return items


# ---------------------------------------------------------------------------
# 三情景
# ---------------------------------------------------------------------------


def _scenario_note(label: str, multiplier: float, delta: float, material: float) -> str:
    parts = [f"日客流 ×{multiplier:g}"]
    if delta:
        parts.append(f"食材率 {delta * 100:+g} 个百分点（实际 {material:.2%}）")
    else:
        parts.append(f"食材率 {material:.2%}（不变）")
    return f"{label}情景：" + "，".join(parts)


def _scenarios(cp: CostParams, state: _State, ramp: Sequence[float]) -> dict[str, ScenarioResult]:
    """三情景（乐观 / 中性 / 悲观）：客流系数 × 食材率偏移，其余假设与基准一致。"""
    specs: tuple[tuple[str, float, float], ...] = (
        ("optimistic", float(cp.optimistic_traffic_multiplier), float(cp.optimistic_material_delta)),
        ("neutral", 1.0, 0.0),
        ("pessimistic", float(cp.pessimistic_traffic_multiplier), float(cp.pessimistic_material_delta)),
    )
    results: dict[str, ScenarioResult] = {}
    for name, multiplier, delta in specs:
        label = SCENARIO_LABELS[name]
        material = min(1.0, max(0.0, state.material_rate + delta))
        variant = replace(
            _variant_state(state, "daily_customers", state.daily_customers * multiplier),
            material_rate=material,
        )
        outcome = _evaluate(variant, ramp)
        results[name] = ScenarioResult(
            name=name,
            label=label,
            daily_customers=variant.daily_customers,
            monthly_revenue=outcome.monthly_revenue,
            monthly_total_cost=outcome.total_cost,
            monthly_net_profit=outcome.net_profit,
            payback_months=outcome.payback_months,
            cumulative_payback_month=outcome.cumulative_payback_month,
            break_even_daily_customers=outcome.break_even_daily_customers,
            assumptions={"traffic_multiplier": multiplier, "material_delta": delta},
            note=_scenario_note(label, multiplier, delta, material),
        )
    return results


# ---------------------------------------------------------------------------
# 敏感性 / 龙卷风
# ---------------------------------------------------------------------------


def _factor_base_value(state: _State, key: str) -> float:
    if key == "daily_customers":
        return state.daily_customers
    if key == "average_order_value":
        return state.average_order_value
    if key == "monthly_rent":
        return state.rent
    if key == "material_cost_ratio":
        return state.material_rate
    if key == "initial_investment":
        return state.initial_total
    raise RiaValidationError(f"未知敏感性因子：{key}")


def _factor_value(state: _State, spec: _FactorSpec, level: float) -> float:
    """档位 → 因子绝对取值（multiply 为倍率，offset 为绝对偏移，食材率截断到 [0, 1]）。"""
    base = _factor_base_value(state, spec.key)
    if spec.mode == "multiply":
        return base * level
    return min(1.0, max(0.0, base + level))


def _is_base_level(spec: _FactorSpec, level: float) -> bool:
    return level == (1.0 if spec.mode == "multiply" else 0.0)


def _level_note(spec: _FactorSpec, level: float) -> str:
    if _is_base_level(spec, level):
        return "基准"
    if spec.mode == "multiply":
        return f"基准 ×{level:g}"
    return f"基准 {level * 100:+g} 个百分点"


def _variant_state(state: _State, key: str, value: float) -> _State:
    """把单个因子设为 ``value`` 后派生新的稳态输入（营收随客流/客单价同比例变化）。"""
    if key == "daily_customers":
        multiplier = value / state.daily_customers if state.daily_customers > 0 else 0.0
        return replace(
            state,
            daily_customers=value,
            monthly_revenue=state.monthly_revenue * multiplier,
        )
    if key == "average_order_value":
        multiplier = (
            value / state.average_order_value if state.average_order_value > 0 else 0.0
        )
        new_eff_aov = (
            state.effective_aov * multiplier if state.effective_aov is not None else None
        )
        return replace(
            state,
            average_order_value=value,
            effective_aov=new_eff_aov,
            monthly_revenue=state.monthly_revenue * multiplier,
        )
    if key == "monthly_rent":
        return replace(state, rent=value, fixed_total=state.fixed_total - state.rent + value)
    if key == "material_cost_ratio":
        return replace(state, material_rate=value)
    if key == "initial_investment":
        return replace(state, initial_total=value)
    raise RiaValidationError(f"未知敏感性因子：{key}")


def _target_value(metric: str, outcome: _Outcome) -> Optional[float]:
    if metric == "monthly_net_profit":
        return outcome.net_profit
    if metric == "payback_months":
        return outcome.payback_months
    if metric == "break_even_daily_customers":
        return outcome.break_even_daily_customers
    raise RiaValidationError(f"未知龙卷风目标指标：{metric}")


def _swing(low: Optional[float], high: Optional[float]) -> tuple[float, bool]:
    """摆幅 = |高档目标 − 低档目标|。目标指标缺失（不可回本）时按 0.0 处理并标记。"""
    if low is None or high is None:
        return 0.0, True
    return abs(high - low), False


def _sensitivity_and_tornado(
    state: _State, ramp: Sequence[float], base_outcome: _Outcome
) -> tuple[list[SensitivityPoint], list[TornadoItem]]:
    """多因素敏感性明细 + 按 swing 降序的龙卷风数据。"""
    points: list[SensitivityPoint] = []
    tornado: list[TornadoItem] = []

    for spec in _FACTOR_SPECS:
        base_value = _factor_base_value(state, spec.key)
        for level in spec.levels:
            value = _factor_value(state, spec, level)
            outcome = _evaluate(_variant_state(state, spec.key, value), ramp)
            note = _level_note(spec, level)
            if spec.key == "initial_investment" and not _is_base_level(spec, level):
                note = f"{note}；初始投入类因子只缩放一次性投入，稳态净利不变"
            points.append(
                SensitivityPoint(
                    factor=spec.key,
                    factor_label=spec.label,
                    value=value,
                    monthly_revenue=outcome.monthly_revenue,
                    monthly_net_profit=outcome.net_profit,
                    payback_months=outcome.payback_months,
                    break_even_daily_customers=outcome.break_even_daily_customers,
                    is_base=_is_base_level(spec, level),
                    note=note,
                )
            )

        low_value = _factor_value(state, spec, spec.low)
        high_value = _factor_value(state, spec, spec.high)
        low_outcome = _evaluate(_variant_state(state, spec.key, low_value), ramp)
        high_outcome = _evaluate(_variant_state(state, spec.key, high_value), ramp)
        low_target = _target_value(spec.target_metric, low_outcome)
        high_target = _target_value(spec.target_metric, high_outcome)
        swing, missing = _swing(low_target, high_target)
        note = spec.note
        if missing:
            note = (
                f"{note}；低/高档目标指标缺失（净利为负、不可回本），"
                "swing 按 0 处理并排在末尾"
            )
        tornado.append(
            TornadoItem(
                factor=spec.key,
                factor_label=spec.label,
                low_value=low_value,
                high_value=high_value,
                base_value=base_value,
                target_metric=spec.target_metric,
                low_target=low_target,
                high_target=high_target,
                base_target=_target_value(spec.target_metric, base_outcome),
                low_profit=low_outcome.net_profit,
                high_profit=high_outcome.net_profit,
                low_break_even_daily_customers=low_outcome.break_even_daily_customers,
                high_break_even_daily_customers=high_outcome.break_even_daily_customers,
                swing=swing,
                note=note,
            )
        )

    # 按 swing 降序（稳定排序：相同 swing 保持因子定义顺序；swing=0 的缺失项自然排末尾）
    tornado.sort(key=lambda item: item.swing if item.swing is not None else -1.0, reverse=True)
    return points, tornado


# ---------------------------------------------------------------------------
# 提示与说明
# ---------------------------------------------------------------------------


def _outcome_warnings(outcome: _Outcome) -> list[str]:
    warnings: list[str] = []
    if outcome.monthly_revenue <= 0:
        warnings.append("日客流为 0：月营收为 0，没有正向现金流，无法回本")
    elif outcome.net_profit <= 0:
        warnings.append(
            f"稳态月净利为负（{outcome.net_profit:,.2f} 元/月），无法回本："
            "需提升客流/客单价或压降固定成本后才可回本"
        )
    if outcome.break_even_daily_customers is None:
        warnings.append("变动成本率合计 ≥ 100%，无法计算盈亏平衡点：每卖一份都在亏钱")
    if outcome.payback_months is not None and outcome.payback_months > 36:
        warnings.append(
            f"静态回本约 {outcome.payback_months:.1f} 个月（超过 36 个月），回本周期偏长，请谨慎评估"
        )
    return warnings


def _payback_note(outcome: _Outcome, ramp: Sequence[float]) -> str:
    if outcome.payback_months is None:
        if outcome.monthly_revenue <= 0:
            return (
                "月营收为 0（日客流为 0）：没有正向现金流，无法回本；"
                "请先确认客流/客单价假设"
            )
        return (
            f"稳态月净利为负（{outcome.net_profit:,.2f} 元/月），按当前假设永远无法回本："
            "月营收需高于保本营收，或压降固定成本后才可回本"
        )
    note = "静态回本 = 初始投入 ÷ 稳态月净利（未计爬坡期与时间价值）"
    if ramp:
        if outcome.cumulative_payback_month is None:
            note += "；爬坡期启用，但按当前爬坡与稳态现金流累计未能转正，无法给出累计回本月份"
        else:
            low, high = min(ramp), max(ramp)
            note += (
                f"；累计回本已计入前 {len(ramp)} 个月爬坡期"
                f"（营收系数 {low:g}~{high:g}），以 cumulative_payback_month 为准"
            )
    return note


def _make_range(
    values: Mapping[str, float],
    *,
    unit: str,
    note: str,
    source: SourceRef,
    label: str,
    warnings: list[str],
) -> Optional[RangeValue]:
    """构造区间值；低/中/高档位非单调时跳过并提示（避免抛错中断整个测算）。"""
    low, base, high = values["low"], values["base"], values["high"]
    tolerance = 1e-9 * max(1.0, abs(low), abs(base), abs(high))
    if not (low - tolerance <= base <= high + tolerance):
        warnings.append(
            f"{label}的低/中/高档位非单调（变动成本率偏高或区间输入不自洽），已跳过该区间输出"
        )
        return None
    return RangeValue(low=low, base=base, high=high, unit=unit, source=source, note=note)


# ---------------------------------------------------------------------------
# 服务入口
# ---------------------------------------------------------------------------


def compute(
    params: CostParams | Mapping[str, Any],
    profile: Optional[UserProfile] = None,
    *,
    revenue_inputs: Optional[Mapping[str, Any]] = None,
    level: str = "base",
) -> CalcResult:
    """计算投资测算结果。

    参数
    ----
    params: ``CostParams`` 或同名字典（旧 ``InvestmentParameters`` 由兼容壳转换）。
    profile: 可选 ``UserProfile``；只在 ``params.budget`` 为空时用 ``profile.budget`` 兜底，
        不改变任何确定性财务口径。
    revenue_inputs: ``RevenueEstimate.to_financial_inputs()`` 形状的区间输入；提供时用
        所选档位计算标量指标，并填充 ``CalcResult.*_range``。当它提供了三档均 > 0 的
        ``average_order_value`` 时，允许 ``params.average_order_value == 0``（客单价/客流
        由位置营收模型给出）；``daily_customers == 0`` 一直允许。
    level: ``low`` / ``base`` / ``high``，选择 ``revenue_inputs`` 的哪一档作为标量基准。

    异常
    ----
    ``ria.contracts.RiaValidationError``（中文消息）——参数/区间/档位非法时抛出。
    """
    if level not in LEVELS:
        raise RiaValidationError(f"档位不合法：{level!r}，可选 low/base/high")

    coerced, coercion_warnings = coerce_params(params)
    # D3：客单价/客流由位置营收 revenue_inputs 提供时，params 里的标量可以为 0（负值仍拒绝）。
    # 这里先探针（不抛错），真正的区间校验仍在 validate_params 之后执行。
    allow_zero_order_value = revenue_inputs_order_value_is_valid(revenue_inputs)
    cp = validate_params(coerced, allow_zero_order_value=allow_zero_order_value)
    warnings: list[str] = list(coercion_warnings) + param_warnings(cp)

    ranges: Optional[dict[str, dict[str, float]]] = None
    if revenue_inputs is not None:
        ranges = validate_revenue_inputs(revenue_inputs)

    days = float(cp.operating_days_per_month)
    effective_aov: Optional[float] = None
    if ranges is not None:
        average_order_value = ranges["average_order_value"][level]
        if "monthly_revenue" in ranges:
            monthly_revenue = ranges["monthly_revenue"][level]
        else:
            monthly_revenue = ranges["daily_customers"][level] * average_order_value * days
        daily_customers = (
            monthly_revenue / (average_order_value * days)
            if average_order_value * days > 0
            else 0.0
        )
    else:
        daily_customers = float(cp.daily_customers)
        average_order_value = float(cp.average_order_value)
        monthly_revenue = daily_customers * average_order_value * days

    initial_amounts = _initial_amounts(cp)
    initial_total = float(sum(initial_amounts.values()))

    asset_keys, asset_warnings = _resolve_asset_keys(cp, initial_amounts)
    warnings += asset_warnings
    asset_base = float(sum(initial_amounts[key] for key in asset_keys))
    depreciation = (
        asset_base / float(cp.depreciation_months) if int(cp.depreciation_months) > 0 else 0.0
    )
    if int(cp.depreciation_months) > 0 and depreciation == 0:
        warnings.append("已设置折旧摊销年限，但可折旧资产合计为 0，折旧摊销按 0 计")

    fixed_costs = _fixed_costs(cp, depreciation)
    # P1-1：双渠道成本联动（未开启 channel_model 时 channel_ctx=None，旧路径 0 变化）
    # 外卖单均包材费属于随单量线性变动的成本，计入变动成本率而非固定月成本，
    # 保证三情景、保本点、淡旺季现金流、蒙特卡洛与逆向保本口径完全自洽。
    channel_ctx = _channel_cost_context(cp, monthly_revenue, average_order_value)
    if channel_ctx is not None and ranges is not None and "monthly_revenue" in ranges:
        # 双渠道下 monthly_revenue = daily_customers × aov × days × revenue_per_demand，
        # 保留与 RevenueEstimate.daily_customers 同一口径的日客流，并以等效客单价算保本点。
        daily_customers = ranges["daily_customers"][level]
        effective_aov = (
            monthly_revenue / (daily_customers * days)
            if daily_customers > 0 and days > 0
            else average_order_value * channel_ctx["revenue_per_demand"]
        )
    fixed_total = float(sum(fixed_costs.values()))

    ramp, ramp_warnings = _resolve_ramp(cp)
    warnings += ramp_warnings

    commission_component = (
        float(channel_ctx["effective_commission_rate"])
        if channel_ctx is not None
        else float(cp.platform_commission_rate)
    )
    packaging_component = (
        float(channel_ctx["effective_packaging_rate"]) if channel_ctx is not None else 0.0
    )
    state = _State(
        daily_customers=daily_customers,
        average_order_value=average_order_value,
        effective_aov=effective_aov,
        days=days,
        monthly_revenue=monthly_revenue,
        initial_total=initial_total,
        fixed_total=fixed_total,
        rent=float(cp.monthly_rent),
        material_rate=float(cp.material_cost_ratio),
        other_variable_rate=float(cp.tax_rate)
        + commission_component
        + packaging_component
        + float(cp.franchise_royalty_rate),
    )
    outcome = _evaluate(state, ramp)
    warnings += _outcome_warnings(outcome)

    monthly_roi = outcome.net_profit / initial_total if initial_total > 0 else None
    annual_roi = monthly_roi * 12 if monthly_roi is not None else None

    # ---- 区间结果（revenue_inputs 提供时）----
    monthly_revenue_range: Optional[RangeValue] = None
    monthly_net_profit_range: Optional[RangeValue] = None
    payback_months_range: Optional[RangeValue] = None
    if ranges is not None:
        range_source = SourceRef.assumption("营收区间来自位置驱动的营收预估（low/base/high 三档）")
        revenue_by_level: dict[str, float] = {}
        profit_by_level: dict[str, float] = {}
        payback_by_level: dict[str, Optional[float]] = {}
        for lv in LEVELS:
            aov_lv = ranges["average_order_value"][lv]
            if "monthly_revenue" in ranges:
                rev_lv = ranges["monthly_revenue"][lv]
            else:
                rev_lv = ranges["daily_customers"][lv] * aov_lv * days
            revenue_by_level[lv] = rev_lv
            profit_by_level[lv] = rev_lv * (1.0 - state.variable_rate) - fixed_total
            payback_by_level[lv] = _static_payback(initial_total, profit_by_level[lv])
        monthly_revenue_range = _make_range(
            revenue_by_level,
            unit="元/月",
            note="来自营收预估的 low/base/high 三档",
            source=range_source,
            label="月营收区间",
            warnings=warnings,
        )
        monthly_net_profit_range = _make_range(
            profit_by_level,
            unit="元/月",
            note="按 low/base/high 三档营收与同一成本结构推算",
            source=range_source,
            label="月净利区间",
            warnings=warnings,
        )
        if all(value is not None for value in payback_by_level.values()):
            # 回本区间按「最乐观→最悲观」排列：low 对应高营收档（最快），high 对应低营收档（最慢）
            payback_months_range = _make_range(
                {
                    "low": float(payback_by_level["high"]),
                    "base": float(payback_by_level["base"]),
                    "high": float(payback_by_level["low"]),
                },
                unit="月",
                note="low = 高营收档回本（最快），high = 低营收档回本（最慢）",
                source=range_source,
                label="回本区间",
                warnings=warnings,
            )
        else:
            warnings.append(
                "低/中/高某一档营收下月净利为负、无法回本，未输出回本区间（payback_months_range 为 None）"
            )

    # ---- 三情景 / 敏感性 / 龙卷风 ----
    scenarios = _scenarios(cp, state, ramp)
    sensitivity, tornado = _sensitivity_and_tornado(state, ramp, outcome)

    # ---- 预算评估（params.budget 优先，其次 profile.budget）----
    budget: Optional[float] = cp.budget
    if budget is None and profile is not None and profile.budget is not None:
        if float(profile.budget) < 0:
            raise RiaValidationError(f"预算不能为负数（profile.budget={profile.budget}）")
        budget = float(profile.budget)
    budget_status: Optional[str] = None
    budget_remaining: Optional[float] = None
    budget_exceeded: Optional[float] = None
    if budget is not None:
        budget = float(budget)
        difference = budget - initial_total
        if difference >= 0:
            budget_status, budget_remaining, budget_exceeded = "within", difference, 0.0
        else:
            budget_status, budget_remaining, budget_exceeded = "over", 0.0, abs(difference)

    # ---- 来源汇总 ----
    # 参数来源：extras["defaults_used"] 为真时是「示例默认值」而非用户逐项填写（见 docs/notes/T1.md 第 11 节）
    if _defaults_used(cp):
        params_source = SourceRef.assumption(
            DEFAULTS_USED_SOURCE_LABEL,
            note=f"一次性投入与月度经营参数：{DEFAULTS_USED_SOURCE_NOTE}",
        )
    else:
        params_source = SourceRef.user(USER_PARAMS_LABEL)
    sources: list[SourceRef] = [
        params_source,
        SourceRef.assumption(
            "三情景假设：日客流 ×"
            f"{float(cp.optimistic_traffic_multiplier):g}/1/×{float(cp.pessimistic_traffic_multiplier):g}，"
            f"食材率 {float(cp.optimistic_material_delta):+.2f}/{float(cp.pessimistic_material_delta):+.2f}（占营收比例）"
        ),
        SourceRef.assumption(
            "敏感性假设：各因子围绕基准自适应分档（日客流/月租金/初始投入 ×0.6~1.4、"
            "客单价 ×0.8~1.2、食材率 ±6 个百分点）"
        ),
    ]
    if ranges is not None:
        sources.append(SourceRef.assumption("营收区间来自位置驱动的营收预估（low/base/high 三档）"))
    if depreciation > 0:
        sources.append(
            SourceRef.assumption(
                f"折旧摊销口径：可折旧资产 {asset_base:,.2f} 元 ÷ {int(cp.depreciation_months)} 个月"
            )
        )
    if ramp:
        sources.append(
            SourceRef.assumption(
                "爬坡期口径：前 "
                f"{len(ramp)} 个月营收系数 {[round(r, 4) for r in ramp]}，其后按稳态计"
            )
        )
    if channel_ctx is not None:
        sources.append(
            SourceRef.assumption(
                "双渠道成本口径：平台佣金 = 外卖营收 × 外卖佣金率（仅外卖渠道计提）；"
                "包材耗材 = 固定包材 + 外卖单量 × 单均包材费",
                note=(
                    f"外卖营收占比 {channel_ctx['delivery_revenue_share']:.1%}、"
                    f"外卖月单量 {channel_ctx['delivery_orders']:,.0f} 单、"
                    f"外卖佣金率 {channel_ctx['delivery_commission_rate']:.1%}、"
                    f"单均包材 {channel_ctx['packaging_cost_per_order']:.2f} 元/单"
                ),
            )
        )

    snapshot_params = replace(
        cp, daily_customers=daily_customers, average_order_value=average_order_value
    )

    return CalcResult(
        total_initial_investment=initial_total,
        monthly_revenue=outcome.monthly_revenue,
        monthly_total_cost=outcome.total_cost,
        monthly_net_profit=outcome.net_profit,
        profit_margin=outcome.profit_margin,
        payback_months=outcome.payback_months,
        payback_note=_payback_note(outcome, ramp),
        cumulative_payback_month=outcome.cumulative_payback_month,
        monthly_roi=monthly_roi,
        annual_roi=annual_roi,
        break_even_daily_customers=outcome.break_even_daily_customers,
        break_even_daily_customers_rounded=outcome.break_even_daily_customers_rounded,
        break_even_monthly_revenue=outcome.break_even_monthly_revenue,
        fixed_monthly_costs=fixed_total,
        initial_investment_items=_build_initial_items(cp, initial_amounts),
        monthly_cost_items=_build_monthly_items(
            cp,
            state,
            depreciation,
            asset_base,
            channel_ctx=channel_ctx,
            fixed_costs=fixed_costs,
        ),
        monthly_revenue_range=monthly_revenue_range,
        monthly_net_profit_range=monthly_net_profit_range,
        payback_months_range=payback_months_range,
        scenarios=scenarios,
        sensitivity=sensitivity,
        tornado=tornado,
        budget=budget,
        budget_status=budget_status,
        budget_remaining=budget_remaining,
        budget_exceeded=budget_exceeded,
        params_snapshot=snapshot_params.to_dict(),
        ramp=list(ramp),
        warnings=warnings,
        sources=sources,
    )


__all__ = [
    "compute",
    "PAYBACK_HORIZON_MONTHS",
    "SCENARIO_LABELS",
    "USER_PARAMS_LABEL",
    "DEFAULTS_USED_SOURCE_LABEL",
    "DEFAULTS_USED_SOURCE_NOTE",
]
