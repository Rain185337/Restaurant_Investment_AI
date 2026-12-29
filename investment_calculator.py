"""旧版测算 API —— 薄兼容层（全部委托 ``ria.calc.engine.compute``）。

保留原有函数名、``InvestmentParameters`` 字段与返回键；默认参数下的结果与 0.4 节基线逐项一致：

    初始投入 305,000 / 月营收 81,000 / 月成本 63,850 / 月净利 17,150 /
    月 ROI 5.623% 年化 67.475% / 静态回本 17.7843 个月 / 保本日客流 101.1396（→102）/
    月保本营收 54,615.38 / 固定成本 35,500 / 三情景月净利 29,624·17,150·5,324 /
    预算 300,000 时超支 5,000

新代码请直接用 ``ria.calc.engine.compute``（完整成本项、爬坡期、区间输入、多因素敏感性与龙卷风）。
与旧版相比的行为变化（均为清单 7/8 的修复，已写入 docs/notes/T1.md）：
- 校验更严格（面积 / 客单价必须 > 0、食材率 (0,1]、员工数为非负整数），错误消息为中文
  ``RiaValidationError``（仍是 ``ValueError`` 子类，旧 ``except ValueError`` 照常捕获）；
- ``calculate_sensitivity`` 默认档位改为围绕基准客流自适应（基准 ×0.6~1.4），不再写死 80~200。
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Optional, Sequence

from ria.calc.engine import compute
from ria.calc.validation import validate_params
from ria.contracts import CostParams, RiaValidationError

__all__ = [
    "InvestmentParameters",
    "to_cost_params",
    "calculate_initial_investment",
    "calculate_monthly_performance",
    "calculate_payback_period",
    "calculate_investment",
    "calculate_scenarios",
    "validate_parameters",
    "calculate_break_even",
    "assess_budget",
    "calculate_sensitivity",
    "calculate_roi",
]

#: 旧 API 情景名（首字母大写）→ 新引擎情景键。
_LEGACY_SCENARIO_KEYS: dict[str, str] = {
    "optimistic": "Optimistic",
    "neutral": "Neutral",
    "pessimistic": "Pessimistic",
}

#: 旧 API 默认敏感性档位（围绕基准客流的倍率，不再写死 80~200 人）。
_LEGACY_SENSITIVITY_MULTIPLIERS: tuple[float, ...] = (0.6, 0.8, 1.0, 1.2, 1.4)


# ==========================================
# 1. Define investment parameters
# ==========================================


@dataclass
class InvestmentParameters:
    """旧版参数容器（字段与顺序保持不变；新代码请用 ``ria.contracts.CostParams``）。"""

    # Basic information
    brand_name: str
    store_area: float
    employees: int

    # Initial investment costs
    franchise_fee: float
    monthly_rent: float
    deposit_months: int
    decoration_cost_per_sqm: float
    equipment_cost: float
    initial_material_cost: float
    other_initial_cost: float

    # Monthly operating assumptions
    average_salary: float
    daily_customers: float
    average_order_value: float
    material_cost_ratio: float
    monthly_utilities: float
    monthly_other_cost: float


def to_cost_params(params: InvestmentParameters | CostParams) -> CostParams:
    """``InvestmentParameters`` → ``CostParams``（同名同义；新增成本项默认 0、爬坡/折旧关闭）。"""
    if isinstance(params, CostParams):
        return params
    return CostParams(
        brand_name=params.brand_name,
        store_area=params.store_area,
        employees=params.employees,
        franchise_fee=params.franchise_fee,
        monthly_rent=params.monthly_rent,
        deposit_months=params.deposit_months,
        decoration_cost_per_sqm=params.decoration_cost_per_sqm,
        equipment_cost=params.equipment_cost,
        initial_material_cost=params.initial_material_cost,
        other_initial_cost=params.other_initial_cost,
        average_salary=params.average_salary,
        daily_customers=params.daily_customers,
        average_order_value=params.average_order_value,
        material_cost_ratio=params.material_cost_ratio,
        monthly_utilities=params.monthly_utilities,
        monthly_other_cost=params.monthly_other_cost,
    )


def _item_amount(result, key: str) -> float:
    item = result.initial_item(key)
    return float(item.amount) if item is not None else 0.0


def _monthly_item_amount(result, key: str) -> float:
    item = result.monthly_item(key)
    return float(item.amount) if item is not None else 0.0


def _initial_dict(result) -> dict[str, float]:
    return {
        "franchise_fee": _item_amount(result, "franchise_fee"),
        "rent_deposit": _item_amount(result, "rent_deposit"),
        "decoration_cost": _item_amount(result, "decoration_cost"),
        "equipment_cost": _item_amount(result, "equipment_cost"),
        "initial_material_cost": _item_amount(result, "initial_material_cost"),
        "other_initial_cost": _item_amount(result, "other_initial_cost"),
        "total_initial_investment": result.total_initial_investment,
    }


def _monthly_dict(cp: CostParams, result) -> dict[str, float]:
    return {
        "monthly_revenue": result.monthly_revenue,
        "rent_cost": float(cp.monthly_rent),
        "labor_cost": int(cp.employees) * float(cp.average_salary),
        "material_cost": _monthly_item_amount(result, "material"),
        "utilities_cost": float(cp.monthly_utilities),
        "other_operating_cost": float(cp.monthly_other_cost),
        "total_monthly_cost": result.monthly_total_cost,
        "monthly_profit": result.monthly_net_profit,
        "profit_margin": result.profit_margin,
    }


# ==========================================
# 2. Calculate initial investment
# ==========================================


def calculate_initial_investment(params):
    """一次性投入明细与合计（旧返回键）。"""
    result = compute(to_cost_params(params))
    return _initial_dict(result)


# ==========================================
# 3. Calculate monthly revenue and costs
# ==========================================


def calculate_monthly_performance(
    params,
    daily_customers: Optional[float] = None,
    material_cost_ratio: Optional[float] = None,
):
    """月度营收 / 成本 / 净利（旧返回键）；可临时覆盖日客流与食材率。"""
    cp = to_cost_params(params)
    if daily_customers is not None:
        cp = replace(cp, daily_customers=float(daily_customers))
    if material_cost_ratio is not None:
        cp = replace(cp, material_cost_ratio=float(material_cost_ratio))
    result = compute(cp)
    return _monthly_dict(cp, result)


# ==========================================
# 4. Calculate payback period
# ==========================================


def calculate_payback_period(initial_investment, monthly_profit):
    """静态回本 = 初始投入 ÷ 月净利；月净利 ≤ 0 返回 None（旧口径）。"""
    if monthly_profit <= 0:
        return None
    return initial_investment / monthly_profit


# ==========================================
# 5. Complete investment calculation
# ==========================================


def calculate_investment(params):
    """完整测算（旧返回键）：品牌名 / 初始投入 / 月度经营 / 静态回本。"""
    cp = to_cost_params(params)
    result = compute(cp)
    return {
        "brand_name": cp.brand_name,
        "initial_investment": _initial_dict(result),
        "monthly_performance": _monthly_dict(cp, result),
        "payback_months": result.payback_months,
    }


# ==========================================
# 6. Scenario analysis
# ==========================================


def calculate_scenarios(params):
    """三情景（旧返回键，情景名为 Optimistic / Neutral / Pessimistic）。"""
    cp = to_cost_params(params)
    result = compute(cp)
    scenarios: dict[str, dict[str, Any]] = {}
    for key, legacy_name in _LEGACY_SCENARIO_KEYS.items():
        scenario = result.scenarios[key]
        material_ratio = min(
            1.0,
            max(0.0, float(cp.material_cost_ratio) + float(scenario.assumptions["material_delta"])),
        )
        profit_margin = (
            scenario.monthly_net_profit / scenario.monthly_revenue
            if scenario.monthly_revenue > 0
            else 0.0
        )
        scenarios[legacy_name] = {
            "daily_customers": scenario.daily_customers,
            "monthly_revenue": scenario.monthly_revenue,
            "rent_cost": float(cp.monthly_rent),
            "labor_cost": int(cp.employees) * float(cp.average_salary),
            "material_cost": scenario.monthly_revenue * material_ratio,
            "utilities_cost": float(cp.monthly_utilities),
            "other_operating_cost": float(cp.monthly_other_cost),
            "total_monthly_cost": scenario.monthly_total_cost,
            "monthly_profit": scenario.monthly_net_profit,
            "profit_margin": profit_margin,
            "payback_months": scenario.payback_months,
        }
    return scenarios


# ==========================================
# 7. Validate input parameters
# ==========================================


def validate_parameters(params):
    """校验参数（旧入口）：合法返回 True；非法抛 ``RiaValidationError``（中文，``ValueError`` 子类）。"""
    validate_params(to_cost_params(params))
    return True


# ==========================================
# 8. Break-even Analysis
# ==========================================


def calculate_break_even(params):
    """盈亏平衡（旧返回键，贡献毛利法，完整固定成本口径）。"""
    result = compute(to_cost_params(params))
    if result.break_even_daily_customers is None:
        return {
            "break_even_daily_customers": None,
            "break_even_monthly_revenue": None,
            "fixed_monthly_costs": result.fixed_monthly_costs,
            "message": "无法计算盈亏平衡点：变动成本率合计 ≥ 100% 或客单价为 0",
        }
    return {
        "break_even_daily_customers": result.break_even_daily_customers,
        "break_even_daily_customers_rounded": result.break_even_daily_customers_rounded,
        "break_even_monthly_revenue": result.break_even_monthly_revenue,
        "fixed_monthly_costs": result.fixed_monthly_costs,
    }


# ==========================================
# 9. Budget Assessment
# ==========================================


def assess_budget(initial_investment, budget):
    """预算评估（保留旧英文状态文案 ``Within Budget`` / ``Over Budget``）；预算为负抛中文错误。"""
    if budget is None:
        raise RiaValidationError("预算不能为空；请填写总预算（元）")
    budget = float(budget)
    if budget < 0:
        raise RiaValidationError(f"预算不能为负数（当前 {budget}）")
    investment = float(initial_investment)
    difference = budget - investment
    if difference >= 0:
        status = "Within Budget"
        remaining_budget: float = difference
        exceeded_amount: float = 0
    else:
        status = "Over Budget"
        remaining_budget = 0
        exceeded_amount = abs(difference)
    return {
        "budget": budget,
        "initial_investment": investment,
        "status": status,
        "remaining_budget": remaining_budget,
        "exceeded_amount": exceeded_amount,
    }


# ==========================================
# 10. Sensitivity Analysis
# ==========================================


def calculate_sensitivity(params, customer_levels: Optional[Sequence[float]] = None):
    """日客流敏感性（旧返回键）。

    ``customer_levels=None`` 时档位围绕基准客流自适应（基准 ×0.6~1.4），
    不再写死 80~200 人——这是清单 7 的修复点；显式传入档位时按传入值计算。
    """
    cp = to_cost_params(params)
    if customer_levels is None:
        base = float(cp.daily_customers)
        levels = [base * multiplier for multiplier in _LEGACY_SENSITIVITY_MULTIPLIERS]
    else:
        levels = [float(level) for level in customer_levels]

    results = []
    for customers in levels:
        result = compute(replace(cp, daily_customers=customers))
        results.append(
            {
                "daily_customers": customers,
                "monthly_revenue": result.monthly_revenue,
                "monthly_profit": result.monthly_net_profit,
                "payback_months": result.payback_months,
            }
        )
    return results


# ==========================================
# 11. Return on Investment (ROI)
# ==========================================


def calculate_roi(initial_investment, monthly_profit):
    """月 ROI 与年化 ROI（旧口径：= 月净利 ÷ 初始投入，年化 ×12）。"""
    if initial_investment <= 0:
        return None
    monthly_roi = monthly_profit / initial_investment
    annual_roi = monthly_roi * 12
    return {"monthly_roi": monthly_roi, "annual_roi": annual_roi}
