"""P0-4 逆向保本求解、现金存活月数与品牌方招商话术核验（纯确定性，不重算财务口径）。

对应 ``docs/plans/P0_DECISION_UPGRADE_PLAN.md`` 第 3.4 节（AC-7 / AC-8）：

1. **最大可承受月租金（闭式解析解，含押金联动）**
   记稳态月营收 :math:`R`、变动成本率 :math:`v`（食材 + 税费 + 平台佣金 + 品牌权益金）、
   月贡献毛利 :math:`M = R(1 - v)`、固定成本（不含租金）:math:`F_0`、初始投入（不含租金押金）
   :math:`I_0`、押金月数 :math:`d`、目标回本 :math:`T`；则

       payback(r) = (I_0 + d·r) / (M - F_0 - r) <= T
       ⇒  r_max = (T·(M - F_0) - I_0) / (T + d)

   若 :math:`r_{max} \\le 0` 或 :math:`M - F_0 \\le 0`，说明即使免租也无法在 :math:`T` 个月内回本，
   返回 ``None`` 与中文说明（不给出误导性数字）。
   口径与 ``ria.calc.engine.compute`` 逐项一致（固定成本取 ``CalcResult.fixed_monthly_costs``，
   变动成本率由 ``(monthly_total_cost - fixed_monthly_costs) / monthly_revenue`` 反推，
   因此对 ``revenue_inputs`` 档位与折旧/税费口径自动一致）；押金联动假设 ``rent_deposit``
   不计入折旧资产（默认折旧资产项不含 ``rent_deposit``）。

2. **目标回本所需最低日客流与客流安全边际**
   :math:`Q_{target} = (F_{total} + I_{total} / T) / (days · AOV · (1 - v))`；
   :math:`safety\\_margin = (Q_{base} - Q_{break\\_even}) / Q_{base}`（负值表示预估中位低于保本线）。

3. **低谷期现金存活月数（Cash Runway）**
   压力营收系数 :math:`\\alpha`（``config/profile_rules.yaml::reverse_stress.stress_revenue_ratio``，
   默认 0.60）：:math:`CF_{stress} = R · \\alpha · (1 - v) - F_{total}`；若为负，
   分别给出「仅流动资金」与「流动资金 + 预算缓冲」可支撑的月数。

4. **招商宣称口径核验（Franchise Claim Check）**
   读取 ``CostParams.extras["franchise_claim"]``（``daily_customers`` / ``monthly_revenue`` /
   ``payback_months`` / ``source_note``），与模型区间对比，给出偏离倍数、隐含坪效与是否过度乐观。

所有输出为确定性数值与中文说明；不含绝对化承诺词（由 builder 统一软化校验）。
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

from ria.contracts import (
    CalcResult,
    CostParams,
    RevenueEstimate,
    UserProfile,
)
from ria.report.config import (
    config_value,
    load_profile_rules_config,
    normalize_profile,
    payback_threshold_months,
)

__all__ = [
    "evaluate_reverse_stress",
    "max_affordable_rent",
    "required_daily_customers_for_target",
    "cash_runway_under_stress",
    "evaluate_franchise_claim",
    "franchise_claim_from_params",
]


def _fnum(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num or num in (float("inf"), float("-inf")):
        return None
    return num


def _as_calc(value: Any) -> CalcResult:
    if isinstance(value, CalcResult):
        return value
    if isinstance(value, Mapping):
        return CalcResult.from_dict(value)
    raise TypeError(f"calc 需为 CalcResult 或映射，收到 {type(value).__name__}")


def _as_params(value: Any, calc: CalcResult) -> CostParams:
    if isinstance(value, CostParams):
        return value
    if isinstance(value, Mapping) and value:
        return CostParams.from_dict(value)
    if isinstance(calc.params_snapshot, Mapping) and calc.params_snapshot:
        return CostParams.from_dict(calc.params_snapshot)
    return CostParams()


def _effective_rates(calc: CalcResult, params: CostParams) -> dict[str, float]:
    """从 CalcResult 提取与 compute() 完全一致的口径量（R / F / I / v / days / rent / deposit）。"""
    revenue = float(calc.monthly_revenue or 0.0)
    fixed_total = float(calc.fixed_monthly_costs or 0.0)
    initial_total = float(calc.total_initial_investment or 0.0)
    total_cost = float(calc.monthly_total_cost or 0.0)
    if revenue > 0:
        variable_rate = max(0.0, (total_cost - fixed_total) / revenue)
    else:
        variable_rate = (
            float(params.material_cost_ratio or 0.0)
            + float(params.tax_rate or 0.0)
            + float(params.platform_commission_rate or 0.0)
            + float(params.franchise_royalty_rate or 0.0)
        )
    variable_rate = min(max(variable_rate, 0.0), 1.0)
    days = _fnum((calc.params_snapshot or {}).get("operating_days_per_month"))
    if days is None or days <= 0:
        days = _fnum(params.operating_days_per_month)
    if days is None or days <= 0:
        days = 30.0
    rent_item = calc.monthly_item("rent")
    rent = float(rent_item.amount) if rent_item is not None else float(params.monthly_rent or 0.0)
    deposit_months = int(params.deposit_months or 0)
    return {
        "revenue": revenue,
        "fixed_total": fixed_total,
        "initial_total": initial_total,
        "variable_rate": variable_rate,
        "contribution_rate": 1.0 - variable_rate,
        "days": float(days),
        "rent": rent,
        "deposit_months": float(deposit_months),
    }


def max_affordable_rent(
    calc: CalcResult | Mapping[str, Any],
    params: Optional[CostParams | Mapping[str, Any]] = None,
    *,
    target_payback_months: Optional[float] = None,
    profile: Optional[UserProfile | Mapping[str, Any]] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """最大可承受月租金闭式解（含押金联动），返回中文说明与数值。"""
    cfg = config if config is not None else load_profile_rules_config()
    calc_obj = _as_calc(calc)
    params_obj = _as_params(params, calc_obj)
    prof = normalize_profile(profile)
    target = _fnum(target_payback_months)
    if target is None or target <= 0:
        target = payback_threshold_months(prof.risk_preference, cfg)
    rates = _effective_rates(calc_obj, params_obj)
    r_curr = rates["rent"]
    d = rates["deposit_months"]
    M = rates["revenue"] * rates["contribution_rate"]
    F_total = rates["fixed_total"]
    I_total = rates["initial_total"]
    F0 = F_total - r_curr
    I0 = I_total - d * r_curr

    note = ""
    r_max: Optional[float] = None
    if rates["revenue"] <= 0:
        note = "月营收为 0，无法求解可承受租金；请先补充有效营收/客流假设。"
    elif M - F0 <= 0:
        note = (
            "即使月租金为 0，月贡献毛利也不足以覆盖其余固定成本（人工/水电/折旧等），"
            f"无法在 {target:.0f} 个月内回本；需优先改善营收或压降非租金成本。"
        )
    elif target + d <= 0:
        note = "目标回本或押金月数参数非法，无法求解。"
    else:
        numerator = target * (M - F0) - I0
        if numerator <= 0:
            note = (
                "即使免租（月租金 0 元），也无法在目标回本 "
                f"{target:.0f} 个月内收回初始投入；需优先改善营收/客单价或压降装修、设备、人工等投入。"
            )
        else:
            r_max = numerator / (target + d)
            verb = "≤" if r_max <= r_curr else ">"
            note = (
                f"按目标回本 {target:.0f} 个月（含押金 {d:.0f} 个月联动）测算：最高可承受月租金约 "
                f"{r_max:,.2f} 元/月（当前租金 {r_curr:,.2f} 元/月，当前租金 {verb} 该上限）。"
            )
            if r_max <= r_curr:
                gap = r_curr - r_max
                pct = gap / r_curr if r_curr > 0 else 0.0
                note += f"需降租约 {gap:,.2f} 元/月（降幅约 {pct:.0%}）才能回到目标回本区间。"
            else:
                note += "当前租金在目标回本可承受范围内（仍需核实实际报价与递增条款）。"

    rent_gap = 0.0
    rent_cut_pct = 0.0
    headroom: Optional[float] = None
    if r_max is not None:
        headroom = r_max - r_curr
        if r_max < r_curr:
            rent_gap = r_curr - r_max
            rent_cut_pct = rent_gap / r_curr if r_curr > 0 else 0.0
    return {
        "target_payback_months": float(target),
        "max_affordable_rent": (round(r_max, 2) if r_max is not None else None),
        "current_rent": round(r_curr, 2),
        "rent_headroom": (round(headroom, 2) if headroom is not None else None),
        "rent_gap": round(max(0.0, rent_gap), 2),
        "rent_cut_pct": round(max(0.0, rent_cut_pct), 4),
        "feasible": r_max is not None and r_max >= r_curr,
        "note": note,
        "inputs": {
            "monthly_revenue": round(rates["revenue"], 2),
            "monthly_contribution_margin": round(M, 2),
            "variable_cost_rate": round(rates["variable_rate"], 6),
            "fixed_monthly_costs": round(F_total, 2),
            "fixed_costs_ex_rent": round(F0, 2),
            "initial_total": round(I_total, 2),
            "initial_ex_deposit": round(I0, 2),
            "deposit_months": d,
        },
    }


def required_daily_customers_for_target(
    calc: CalcResult | Mapping[str, Any],
    params: Optional[CostParams | Mapping[str, Any]] = None,
    *,
    target_payback_months: Optional[float] = None,
    profile: Optional[UserProfile | Mapping[str, Any]] = None,
    revenue: Optional[RevenueEstimate | Mapping[str, Any]] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """目标回本所需最低日客流与客流安全边际（闭式解）。"""
    cfg = config if config is not None else load_profile_rules_config()
    calc_obj = _as_calc(calc)
    params_obj = _as_params(params, calc_obj)
    prof = normalize_profile(profile)
    target = _fnum(target_payback_months)
    if target is None or target <= 0:
        target = payback_threshold_months(prof.risk_preference, cfg)
    rates = _effective_rates(calc_obj, params_obj)
    rev_obj: Optional[RevenueEstimate] = None
    if isinstance(revenue, RevenueEstimate):
        rev_obj = revenue
    elif isinstance(revenue, Mapping) and revenue:
        try:
            rev_obj = RevenueEstimate.from_dict(revenue)
        except Exception:
            rev_obj = None

    aov: Optional[float] = None
    q_current: Optional[float] = None
    if rev_obj is not None:
        aov = float(rev_obj.average_order_value.base)
        q_current = float(rev_obj.daily_customers.base)
    if aov is None or aov <= 0:
        aov = float(params_obj.average_order_value or 0.0) or None
    if q_current is None and rates["revenue"] > 0 and aov and aov > 0 and rates["days"] > 0:
        q_current = rates["revenue"] / (aov * rates["days"])

    # 双渠道（堂食 + 外卖）开启时，单位日客流对应的有效营收 = 堂食客单价 × 渠道加权系数
    # （即 monthly_revenue ÷ (daily_customers × days)），确保目标回本客流与安全边际同口径。
    effective_aov = aov
    if q_current is not None and q_current > 0 and rates["revenue"] > 0 and rates["days"] > 0:
        effective_aov = rates["revenue"] / (q_current * rates["days"])
    elif aov is not None and aov > 0 and rev_obj is not None:
        rev_channels = (rev_obj.extra or {}).get("channels") if isinstance(rev_obj.extra, Mapping) else None
        if isinstance(rev_channels, Mapping) and rev_channels.get("enabled"):
            rpd = _fnum(rev_channels.get("revenue_per_demand"))
            if rpd is not None and rpd > 0:
                effective_aov = aov * rpd

    denom = rates["days"] * (effective_aov or 0.0) * rates["contribution_rate"]
    q_target: Optional[float] = None
    if denom > 0 and target > 0:
        q_target = (rates["fixed_total"] + rates["initial_total"] / target) / denom
    q_be = _fnum(calc_obj.break_even_daily_customers)
    safety_margin = None
    if q_current is not None and q_current > 0 and q_be is not None:
        safety_margin = (q_current - q_be) / q_current
    return {
        "target_payback_months": float(target),
        "required_daily_customers": round(q_target, 2) if q_target is not None else None,
        "current_daily_customers": round(q_current, 2) if q_current is not None else None,
        "break_even_daily_customers": round(q_be, 2) if q_be is not None else None,
        "safety_margin_pct": round(safety_margin, 4) if safety_margin is not None else None,
        "average_order_value": round(aov, 2) if aov else None,
        "operating_days": rates["days"],
        "note": (
            "目标回本所需日客流 =（固定月成本 + 初始投入 ÷ 目标回本月数）÷（营业天数 × 客单价 ×（1 - 变动成本率））；"
            "客流安全边际 =（预估中位日客流 - 保本日客流）÷ 预估中位日客流（负值表示中位预估低于保本线）。"
        ),
    }


def cash_runway_under_stress(
    calc: CalcResult | Mapping[str, Any],
    params: Optional[CostParams | Mapping[str, Any]] = None,
    *,
    profile: Optional[UserProfile | Mapping[str, Any]] = None,
    config: Optional[Mapping[str, Any]] = None,
    stress_revenue_ratio: Optional[float] = None,
) -> dict[str, Any]:
    """低谷期（营收压力情景）月净现金流与现金存活月数。"""
    cfg = config if config is not None else load_profile_rules_config()
    calc_obj = _as_calc(calc)
    params_obj = _as_params(params, calc_obj)
    prof = normalize_profile(profile)
    alpha = _fnum(stress_revenue_ratio)
    if alpha is None:
        try:
            alpha = float(config_value(cfg, "reverse_stress", "stress_revenue_ratio"))
        except Exception:
            alpha = 0.60
    rates = _effective_rates(calc_obj, params_obj)
    cf_stress = rates["revenue"] * alpha * rates["contribution_rate"] - rates["fixed_total"]
    working_capital = float(params_obj.working_capital or 0.0)
    budget = _fnum(calc_obj.budget)
    if budget is None:
        budget = _fnum(prof.budget)
    remaining = _fnum(calc_obj.budget_remaining)
    if remaining is None:
        remaining = max(0.0, budget - rates["initial_total"]) if budget is not None else 0.0
    runway_wc: Optional[float] = None
    runway_budget: Optional[float] = None
    if cf_stress < 0:
        burn = -cf_stress
        runway_wc = working_capital / burn if burn > 0 else None
        runway_budget = (working_capital + remaining) / burn if burn > 0 else None
        note = (
            f"按营收压力情景（{alpha:.0%} 营收）测算：月净现金流约 {cf_stress:,.2f} 元/月；"
            "现金可支撑月数 =（流动资金 [+ 预算缓冲]）÷ 月现金缺口。"
        )
    else:
        note = (
            f"按营收压力情景（{alpha:.0%} 营收）测算：月净现金流约 {cf_stress:,.2f} 元/月 ≥ 0，"
            "该压力情景下无月度现金净流出；仍需预留流动资金应对更极端情况。"
        )
    return {
        "stress_revenue_ratio": float(alpha),
        "stress_monthly_net_cashflow": round(cf_stress, 2),
        "working_capital": round(working_capital, 2),
        "budget_remaining": round(float(remaining), 2),
        "working_capital_runway_months": round(runway_wc, 2) if runway_wc is not None else None,
        "budget_buffer_runway_months": round(runway_budget, 2) if runway_budget is not None else None,
        "note": note,
    }


def evaluate_reverse_stress(
    calc: CalcResult | Mapping[str, Any],
    params: Optional[CostParams | Mapping[str, Any]] = None,
    *,
    profile: Optional[UserProfile | Mapping[str, Any]] = None,
    revenue: Optional[RevenueEstimate | Mapping[str, Any]] = None,
    config: Optional[Mapping[str, Any]] = None,
    target_payback_months: Optional[float] = None,
) -> dict[str, Any]:
    """逆向保本与安全边际汇总（供报告与 UI 使用）。"""
    cfg = config if config is not None else load_profile_rules_config()
    rent = max_affordable_rent(
        calc,
        params,
        target_payback_months=target_payback_months,
        profile=profile,
        config=cfg,
    )
    customers = required_daily_customers_for_target(
        calc,
        params,
        target_payback_months=target_payback_months,
        profile=profile,
        revenue=revenue,
        config=cfg,
    )
    runway = cash_runway_under_stress(calc, params, profile=profile, config=cfg)
    return {
        "target_payback_months": rent["target_payback_months"],
        "rent": rent,
        "customers": customers,
        "cash_runway": runway,
        "max_affordable_rent": rent["max_affordable_rent"],
        "rent_gap": rent["rent_gap"],
        "rent_cut_pct": rent["rent_cut_pct"],
        "required_daily_customers": customers["required_daily_customers"],
        "safety_margin_pct": customers["safety_margin_pct"],
        "working_capital_runway_months": runway["working_capital_runway_months"],
        "budget_buffer_runway_months": runway["budget_buffer_runway_months"],
        "stress_monthly_net_cashflow": runway["stress_monthly_net_cashflow"],
    }


# ---------------------------------------------------------------------------
# 品牌方招商话术核验
# ---------------------------------------------------------------------------


def franchise_claim_from_params(params: Optional[CostParams | Mapping[str, Any]]) -> Optional[dict[str, Any]]:
    """从 ``params.extras["franchise_claim"]`` 读取招商宣称口径（缺失/非映射返回 None）。"""
    if isinstance(params, CostParams):
        extras: Any = params.extras
    elif isinstance(params, Mapping):
        extras = params.get("extras")
    else:
        extras = None
    if not isinstance(extras, Mapping):
        return None
    claim = extras.get("franchise_claim")
    return dict(claim) if isinstance(claim, Mapping) and claim else None


def evaluate_franchise_claim(
    claim: Optional[Mapping[str, Any]],
    calc: CalcResult | Mapping[str, Any],
    revenue: Optional[RevenueEstimate | Mapping[str, Any]] = None,
    params: Optional[CostParams | Mapping[str, Any]] = None,
    *,
    config: Optional[Mapping[str, Any]] = None,
    payback_ratio: Optional[float] = None,
) -> dict[str, Any]:
    """招商宣称口径核验：与模型区间对比（偏离倍数、隐含坪效、是否过度乐观）。"""
    cfg = config if config is not None else load_profile_rules_config()
    calc_obj = _as_calc(calc)
    params_obj = _as_params(params, calc_obj)
    rev_obj: Optional[RevenueEstimate] = None
    if isinstance(revenue, RevenueEstimate):
        rev_obj = revenue
    elif isinstance(revenue, Mapping) and revenue:
        try:
            rev_obj = RevenueEstimate.from_dict(revenue)
        except Exception:
            rev_obj = None
    if not isinstance(claim, Mapping) or not claim:
        return {"provided": False}

    claimed_daily = _fnum(claim.get("daily_customers"))
    claimed_monthly = _fnum(claim.get("monthly_revenue"))
    claimed_payback = _fnum(claim.get("payback_months"))
    source_note = str(claim.get("source_note") or "").strip()
    if claimed_monthly is None and claimed_daily is not None:
        if (
            rev_obj is not None
            and float(rev_obj.daily_customers.base or 0.0) > 0
            and float(rev_obj.monthly_revenue.base or 0.0) > 0
        ):
            claimed_monthly = claimed_daily * (
                float(rev_obj.monthly_revenue.base) / float(rev_obj.daily_customers.base)
            )
        else:
            aov = None
            if rev_obj is not None:
                aov = float(rev_obj.average_order_value.base)
            if aov is None or aov <= 0:
                aov = float(params_obj.average_order_value or 0.0) or None
            rates = _effective_rates(calc_obj, params_obj)
            if aov is not None and aov > 0:
                claimed_monthly = claimed_daily * aov * rates["days"]
    if claimed_monthly is None and claimed_payback is None and claimed_daily is None:
        return {"provided": False}

    ratio_base: Optional[float] = None
    ratio_high: Optional[float] = None
    if rev_obj is not None and claimed_monthly is not None and claimed_monthly > 0:
        base = float(rev_obj.monthly_revenue.base)
        high = float(rev_obj.monthly_revenue.high)
        if base > 0:
            ratio_base = claimed_monthly / base
        if high > 0:
            ratio_high = claimed_monthly / high

    implied_psm: Optional[float] = None
    area = float(params_obj.store_area or 0.0)
    if claimed_monthly is not None and area > 0:
        implied_psm = claimed_monthly / area

    optimistic = calc_obj.get_scenario("optimistic")
    optimistic_payback = (
        optimistic.payback_months if optimistic is not None else calc_obj.payback_months
    )
    ratio_threshold = _fnum(payback_ratio)
    if ratio_threshold is None:
        try:
            ratio_threshold = float(config_value(cfg, "franchise_claim", "payback_ratio"))
        except Exception:
            ratio_threshold = 0.85

    reasons: list[str] = []
    if (
        rev_obj is not None
        and claimed_monthly is not None
        and rev_obj.monthly_revenue.high > 0
        and claimed_monthly > float(rev_obj.monthly_revenue.high)
    ):
        reasons.append(
            f"宣称月营收 {claimed_monthly:,.0f} 元高于模型高档区间上限 "
            f"{float(rev_obj.monthly_revenue.high):,.0f} 元（约 {ratio_high:.2f} 倍）"
            if ratio_high is not None
            else f"宣称月营收 {claimed_monthly:,.0f} 元高于模型高档区间上限"
        )
    if claimed_payback is not None and claimed_payback > 0:
        if optimistic_payback is None and (
            optimistic is not None or float(calc_obj.monthly_revenue or 0.0) > 0
        ):
            reasons.append(
                f"宣称回本 {claimed_payback:,.1f} 个月，但模型在乐观情景下仍无法回本（稳态月净利不为正）"
            )
        elif (
            optimistic_payback is not None
            and claimed_payback < float(optimistic_payback) * float(ratio_threshold)
        ):
            reasons.append(
                f"宣称回本 {claimed_payback:,.1f} 个月快于模型乐观情景回本 "
                f"{float(optimistic_payback):,.1f} 个月的 {float(ratio_threshold):.0%}（即低于 "
                f"{float(optimistic_payback) * float(ratio_threshold):,.1f} 个月）"
            )

    return {
        "provided": True,
        "claimed_daily_customers": claimed_daily,
        "claimed_monthly_revenue": (round(claimed_monthly, 2) if claimed_monthly is not None else None),
        "claimed_payback_months": claimed_payback,
        "source_note": source_note,
        "ratio_vs_base": round(ratio_base, 3) if ratio_base is not None else None,
        "ratio_vs_high": round(ratio_high, 3) if ratio_high is not None else None,
        "implied_sales_per_sqm": round(implied_psm, 2) if implied_psm is not None else None,
        "model_monthly_revenue_base": (
            round(float(rev_obj.monthly_revenue.base), 2) if rev_obj is not None else None
        ),
        "model_monthly_revenue_high": (
            round(float(rev_obj.monthly_revenue.high), 2) if rev_obj is not None else None
        ),
        "optimistic_payback_months": (
            round(float(optimistic_payback), 2) if optimistic_payback is not None else None
        ),
        "over_optimistic": bool(reasons),
        "reasons": reasons,
        "due_diligence": (
            "要求品牌方提供 3 家普通（非标杆）门店近 6 个月真实 POS 流水与水电缴费单，"
            "并以本地实地客流、实际租金与装修报价自行重算后再决策。"
        ),
    }
