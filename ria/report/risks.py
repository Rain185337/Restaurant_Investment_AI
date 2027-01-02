"""T6 风险规则库：对测算结果 / 营收预估 / 位置快照 / 参数做确定性风险检查。

每条 ``RiskItem`` 含 code / title / severity(high|medium|low) / evidence / message / suggestion。
- 阈值全部来自 ``config/profile_rules.yaml``（risks 段），代码不硬编码阈值；
- 不访问网络、不修改入参；入参兼容契约对象与同名字典；
- 返回结果按严重级排序（high → medium → low），同级保持规则顺序。
"""
from __future__ import annotations

import math
from typing import Any, Iterable, Mapping, Optional

from ria.contracts import (
    SLOT_FIELDS,
    CalcResult,
    CostParams,
    RevenueEstimate,
    RiskItem,
    SiteSnapshot,
    SourceRef,
    UserProfile,
    snapshot_competition_count,
    snapshot_competition_density,
    snapshot_traffic_index,
)
from ria.report.advice import soften_absolute_wording
from ria.report.config import config_value, load_profile_rules_config, normalize_profile
from ria.report.reverse_stress import evaluate_franchise_claim, franchise_claim_from_params

__all__ = ["evaluate_risks", "classify_risk_tiers", "defaults_used_flag", "RISK_CODES"]

_SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}

#: 全部 30 类风险码（P2 后：P0 的 21 类 + P1 新增 5 类 +
#: LEASE_SHORTER_THAN_PAYBACK / RENT_ESCALATION_SQUEEZE /
#: PRE_OPEN_CASH_BURN_HIGH / FRANCHISE_CONTRACT_TRAP）。
RISK_CODES: tuple[str, ...] = (
    "PESSIMISTIC_NEGATIVE_PROFIT",
    "BUDGET_OVER",
    "PAYBACK_UNRECOVERABLE",
    "PAYBACK_EXCEEDS_THRESHOLD",
    "BREAK_EVEN_ABOVE_MEDIAN",
    "BREAK_EVEN_ABOVE_PESSIMISTIC",
    "NEGATIVE_MONTHLY_CASHFLOW",
    "WORKING_CAPITAL_LOW",
    "RENT_RATIO_HIGH",
    "COST_ITEM_MISSING",
    "COMPETITION_HIGH",
    "SNAPSHOT_MISSING",
    "LOCATION_UNCALIBRATED",
    "MOCK_DATA",
    "COST_DEFAULTS_USED",
    "UNCONFIRMED_FIELDS",
    "PRICE_TIER_MISMATCH",
    "AUDIENCE_MISMATCH",
    "TIME_SLOT_MISMATCH",
    "SELF_CANNIBALIZATION",
    "CLAIM_OVER_OPTIMISTIC",
    # ---- P1 新增 5 类 ----
    "CAPACITY_EXCEEDED",
    "SEASONAL_CASH_CRUNCH",
    "PROPERTY_COMPLIANCE_BLOCK",
    "HIGH_LOSS_PROBABILITY",
    "CASH_CRUNCH_PROB_HIGH",
    # ---- P2 新增 4 类合同生命周期风险 ----
    "LEASE_SHORTER_THAN_PAYBACK",
    "RENT_ESCALATION_SQUEEZE",
    "PRE_OPEN_CASH_BURN_HIGH",
    "FRANCHISE_CONTRACT_TRAP",
)

_GATE_ORDER: tuple[str, ...] = ("hard_kill", "negotiable", "verify_required")
_GATE_STATUS = {
    "hard_kill": "red_blocked",
    "negotiable": "amber_negotiate",
    "verify_required": "blue_verify_first",
}
_GATE_LABELS = {
    "red_blocked": "🔴 红线拦截",
    "amber_negotiate": "🟡 可谈判优化",
    "blue_verify_first": "🔵 前置核实",
    "green_conditional": "🟢 条件式通过",
}


def _money(value: Optional[float]) -> str:
    if value is None:
        return "—"
    return f"{float(value):,.0f}"


def _as_calc(value: Any) -> CalcResult:
    if isinstance(value, CalcResult):
        return value
    if isinstance(value, Mapping):
        return CalcResult.from_dict(value)
    if value is None:
        return CalcResult()
    raise TypeError(f"calc 需为 CalcResult 或映射，收到 {type(value).__name__}")


def _as_revenue(value: Any) -> Optional[RevenueEstimate]:
    if value is None:
        return None
    if isinstance(value, RevenueEstimate):
        return value
    if isinstance(value, Mapping) and value:
        return RevenueEstimate.from_dict(value)
    return None


def _as_snapshot(value: Any) -> Optional[SiteSnapshot]:
    if value is None:
        return None
    if isinstance(value, SiteSnapshot):
        return value
    if isinstance(value, Mapping) and value:
        return SiteSnapshot.from_dict(value)
    return None


def _as_params(value: Any, calc: CalcResult) -> CostParams:
    if isinstance(value, CostParams):
        return value
    if isinstance(value, Mapping) and value:
        return CostParams.from_dict(value)
    if isinstance(calc.params_snapshot, Mapping) and calc.params_snapshot:
        return CostParams.from_dict(calc.params_snapshot)
    return CostParams()


def _severity(config: Mapping[str, Any], key: str) -> str:
    return str(config_value(config, "risks", "severities", key))


def defaults_used_flag(
    params: Optional[CostParams | Mapping[str, Any]],
    calc: Optional[CalcResult | Mapping[str, Any]] = None,
) -> bool:
    """成本/经营参数是否来自表单示例默认值（``extras["defaults_used"]`` 为真）。

    优先看 ``params.extras``；``params`` 未携带该标记时回落 ``calc.params_snapshot["extras"]``。
    """
    extras: Any = None
    if isinstance(params, CostParams):
        extras = params.extras
    elif isinstance(params, Mapping):
        raw = params.get("extras")
        extras = raw if isinstance(raw, Mapping) else None
    if isinstance(extras, Mapping) and bool(extras.get("defaults_used")):
        return True

    snapshot = calc.params_snapshot if isinstance(calc, CalcResult) else None
    if snapshot is None and isinstance(calc, Mapping):
        snapshot = calc.get("params_snapshot")
    if isinstance(snapshot, Mapping):
        snap_extras = snapshot.get("extras")
        if isinstance(snap_extras, Mapping) and bool(snap_extras.get("defaults_used")):
            return True
    return False


# ---------------------------------------------------------------------------
# 各风险规则
# ---------------------------------------------------------------------------


def _risk_pessimistic_negative_profit(
    calc: CalcResult, config: Mapping[str, Any]
) -> list[RiskItem]:
    scenario = calc.get_scenario("pessimistic")
    if scenario is None or scenario.monthly_net_profit >= 0:
        return []
    multiplier = scenario.assumptions.get("traffic_multiplier")
    delta = scenario.assumptions.get("material_delta")
    assumption_text = ""
    if multiplier is not None:
        assumption_text += f"客流系数 ×{multiplier}"
    if delta is not None:
        delta_val = float(delta)
        assumption_text += ("、" if assumption_text else "") + f"食材率 {delta_val * 100:+.0f} 个百分点"
    return [
        RiskItem(
            code="PESSIMISTIC_NEGATIVE_PROFIT",
            title="悲观情景月净利为负",
            severity=_severity(config, "pessimistic_negative_profit"),
            evidence=(
                f"悲观情景（{assumption_text or '客流走弱且食材成本上升'}）："
                f"月营收 {_money(scenario.monthly_revenue)} 元、月总成本 {_money(scenario.monthly_total_cost)} 元、"
                f"月净利 {_money(scenario.monthly_net_profit)} 元"
            ),
            message="在悲观情景下门店每月亏损，若实际经营接近该情景，将持续消耗现金。",
            suggestion="先用工作日/周末实测客流验证悲观客流是否成立，并确认租金、人工是否有下调空间。",
            value=scenario.monthly_net_profit,
        )
    ]


def _risk_budget_over(
    calc: CalcResult, profile: UserProfile, params: CostParams, config: Mapping[str, Any]
) -> list[RiskItem]:
    budget = calc.budget
    if budget is None:
        budget = profile.budget if profile.budget is not None else params.budget
    if budget is None or float(budget) <= 0:
        return []
    budget = float(budget)
    total = float(calc.total_initial_investment or 0.0)
    if calc.budget_status != "over" and total <= budget:
        return []
    exceeded = calc.budget_exceeded
    if exceeded is None or float(exceeded) <= 0:
        exceeded = max(0.0, total - budget)
    exceeded = float(exceeded)
    ratio = exceeded / budget
    high_ratio = float(config_value(config, "risks", "budget_over_high_ratio"))
    severity = "high" if ratio >= high_ratio else _severity(config, "budget_over")
    return [
        RiskItem(
            code="BUDGET_OVER",
            title="初始投入超出预算",
            severity=severity,
            evidence=(
                f"初始投入 {_money(total)} 元 > 总预算 {_money(budget)} 元，"
                f"超支 {_money(exceeded)} 元（{ratio * 100:.1f}%）"
            ),
            message=f"按当前参数，初始投入超出预算 {_money(exceeded)} 元，需要额外筹资或压缩投入项。",
            suggestion=(
                "先按降本方向调整再测算：缩小面积、换店型（如社区店/街边店）、压装修单价、谈租金与押金；"
                "同时确认是否已预留流动资金。"
            ),
            value=exceeded,
        )
    ]


def _risk_payback(
    calc: CalcResult, profile: UserProfile, config: Mapping[str, Any]
) -> list[RiskItem]:
    risk_preference = profile.risk_preference
    table = config_value(config, "risks", "payback_threshold_months")
    threshold = float(
        table[risk_preference] if risk_preference in table else table["default"]
    )
    severity_table = config_value(config, "risks", "payback_exceeded_severity")
    severity = str(
        severity_table[risk_preference]
        if risk_preference in severity_table
        else severity_table["default"]
    )
    label_table = {"conservative": "保守", "balanced": "均衡", "aggressive": "进取"}
    pref_label = label_table.get(risk_preference or "", "默认")

    payback = calc.payback_months
    cumulative = calc.cumulative_payback_month
    worst = max([v for v in (payback, cumulative) if v is not None], default=None)

    if payback is None or worst is None:
        reason = soften_absolute_wording(calc.payback_note or "静态回本为空")
        return [
            RiskItem(
                code="PAYBACK_UNRECOVERABLE",
                title="按当前参数无法回本",
                severity=_severity(config, "payback_unrecoverable"),
                evidence=(
                    f"稳态月净利 {_money(calc.monthly_net_profit)} 元，静态回本 payback_months=None；{reason}"
                ),
                message="按当前参数，稳态月净利无法在合理期限内收回初始投入，静态口径下不可回本。",
                suggestion="优先核实收入端（日客流、客单价）与固定成本（租金、人工），或降低投入规模后重新测算。",
                value=None,
            )
        ]
    if worst > threshold:
        cumulative_text = f"{cumulative:,.1f} 个月" if cumulative is not None else "不可回本"
        return [
            RiskItem(
                code="PAYBACK_EXCEEDS_THRESHOLD",
                title="回本周期超过风险阈值",
                severity=severity,
                evidence=(
                    f"静态回本 {payback:,.1f} 个月、累计现金流回正 {cumulative_text}，"
                    f"超过你（{pref_label}）的回本风险阈值 {threshold:.0f} 个月"
                ),
                message=(
                    f"回本周期高于你设定的 {threshold:.0f} 个月阈值，资金占用时间偏长，"
                    "若客流或成本出现不利变化，回本还会进一步拉长。"
                ),
                suggestion="用实测客流复核收入假设，并尝试谈降租金/装修单价或缩小面积，观察回本能否回到阈值内。",
                value=worst,
            )
        ]
    return []


def _risk_break_even(
    calc: CalcResult, revenue: Optional[RevenueEstimate], config: Mapping[str, Any]
) -> list[RiskItem]:
    break_even = calc.break_even_daily_customers
    if break_even is None:
        return []
    median: Optional[float] = None
    pessimistic: Optional[float] = None
    if revenue is not None:
        median = revenue.daily_customers.base
        pessimistic = revenue.daily_customers.low
    else:
        neutral = calc.get_scenario("neutral")
        pess = calc.get_scenario("pessimistic")
        if neutral is not None:
            median = neutral.daily_customers
        if pess is not None:
            pessimistic = pess.daily_customers
    rounded = calc.break_even_daily_customers_rounded
    rounded_text = f"（约 {rounded} 人/日）" if rounded is not None else ""

    if median is not None and break_even > median:
        return [
            RiskItem(
                code="BREAK_EVEN_ABOVE_MEDIAN",
                title="保本客流高于预估中位客流",
                severity=_severity(config, "break_even_above_median"),
                evidence=(
                    f"保本日客流 {break_even:,.1f} 人/日{rounded_text} > 预估中位日客流 {median:,.1f} 人/日"
                ),
                message="按当前成本结构，需要达到的日客流高于预估中位水平，盈利安全边际不足。",
                suggestion="核实日客流预估的校准依据（参考店/品类基准），并确认租金与人工能否压缩。",
                value=break_even,
            )
        ]
    if pessimistic is not None and break_even > pessimistic:
        median_text = f"（中位预估 {median:,.1f} 人/日）" if median is not None else ""
        return [
            RiskItem(
                code="BREAK_EVEN_ABOVE_PESSIMISTIC",
                title="保本客流高于预估悲观客流",
                severity=_severity(config, "break_even_above_pessimistic"),
                evidence=(
                    f"保本日客流 {break_even:,.1f} 人/日{rounded_text} > 预估悲观日客流 "
                    f"{pessimistic:,.1f} 人/日{median_text}"
                ),
                message="若实际客流接近悲观预估，门店将达不到保本客流而出现亏损。",
                suggestion="用分时段实测客流验证悲观客流假设，并准备淡季的成本压缩方案。",
                value=break_even,
            )
        ]
    return []


def _risk_cashflow(
    calc: CalcResult, params: CostParams, config: Mapping[str, Any]
) -> list[RiskItem]:
    risks: list[RiskItem] = []
    if calc.monthly_net_profit < 0:
        gap = -float(calc.monthly_net_profit)
        risks.append(
            RiskItem(
                code="NEGATIVE_MONTHLY_CASHFLOW",
                title="稳态月现金流缺口",
                severity=_severity(config, "negative_monthly_cashflow"),
                evidence=f"稳态月净利 {_money(calc.monthly_net_profit)} 元 < 0，月现金缺口约 {_money(gap)} 元",
                message="按当前参数，稳态下每月现金净流出，需要持续补充资金才能维持经营。",
                suggestion="先压降固定成本（租金、人工、店长/托管费）或提高客单价，再复核是否仍存在缺口。",
                value=calc.monthly_net_profit,
            )
        )

    months = float(config_value(config, "risks", "working_capital_months"))
    fixed = float(calc.fixed_monthly_costs or 0.0)
    need = fixed * months
    working_capital = float(params.working_capital or 0.0)
    if need > 0 and working_capital < need:
        risks.append(
            RiskItem(
                code="WORKING_CAPITAL_LOW",
                title="流动资金可能不足",
                severity=_severity(config, "working_capital_low"),
                evidence=(
                    f"流动资金 {_money(working_capital)} 元 < 建议 {_money(need)} 元"
                    f"（固定月成本 {_money(fixed)} 元 × {months:.0f} 个月）"
                ),
                message="流动资金低于建议的安全垫，若爬坡或淡季持续数月，可能面临现金周转压力。",
                suggestion=(
                    f"在预算中单独预留不少于 {months:.0f} 个月固定成本的流动资金，并确认押金与转让费的支付节奏。"
                ),
                value=working_capital,
            )
        )
    return risks


def _risk_rent_ratio(
    calc: CalcResult, params: CostParams, config: Mapping[str, Any]
) -> list[RiskItem]:
    rent = float(params.monthly_rent or 0.0)
    if rent <= 0:
        rent_item = calc.monthly_item("rent")
        if rent_item is not None and rent_item.amount > 0:
            rent = float(rent_item.amount)
    revenue = float(calc.monthly_revenue or 0.0)
    if rent <= 0 or revenue <= 0:
        return []
    ratio = rent / revenue
    medium_line = float(config_value(config, "risks", "rent_ratio", "medium"))
    high_line = float(config_value(config, "risks", "rent_ratio", "high"))
    if ratio < medium_line:
        return []
    severity = "high" if ratio >= high_line else _severity(config, "rent_ratio")
    return [
        RiskItem(
            code="RENT_RATIO_HIGH",
            title="租金占营收比例偏高",
            severity=severity,
            evidence=(
                f"月租金 {_money(rent)} 元 ÷ 月营收 {_money(revenue)} 元 = {ratio * 100:.1f}%"
                f"（警戒线：中 {medium_line * 100:.0f}%、高 {high_line * 100:.0f}%）"
            ),
            message="租金占营收比例偏高，会显著压缩净利并削弱抗风险能力。",
            suggestion="与房东谈租金、免租期与递增条款，或考虑面积更小/租金更低的备选点位，再用租售比复核。",
            value=round(ratio, 4),
        )
    ]


def _risk_cost_items(params: CostParams, config: Mapping[str, Any]) -> list[RiskItem]:
    severity = _severity(config, "cost_item_missing")
    risks: list[RiskItem] = []
    if float(params.monthly_rent or 0.0) <= 0:
        risks.append(
            RiskItem(
                code="COST_ITEM_MISSING",
                title="成本项缺失：月租金",
                severity=severity,
                evidence="参数 monthly_rent = 0 元/月，未计入租金（含物业费）",
                message="租金是餐饮门店最主要的固定成本之一，缺失会高估净利、低估初始投入（押金）。",
                suggestion="补充当地同类点位的实际租金报价（含物业费）后重新测算。",
                value="monthly_rent",
            )
        )
    if int(params.employees or 0) <= 0 or float(params.average_salary or 0.0) <= 0:
        risks.append(
            RiskItem(
                code="COST_ITEM_MISSING",
                title="成本项缺失：人工成本",
                severity=severity,
                evidence=(
                    f"参数 employees = {int(params.employees or 0)} 人、"
                    f"average_salary = {_money(params.average_salary)} 元/月，人工成本未计入或为 0"
                ),
                message="人工成本缺失会明显低估月度成本，尤其在需要请人代管或托管经营时。",
                suggestion="按排班确认员工人数与人均月薪（含社保），兼职/托管情况还要计入店长或管理成本。",
                value="labor",
            )
        )
    return risks


def _risk_competition(
    snapshot: Optional[SiteSnapshot],
    config: Mapping[str, Any],
    revenue: Optional[RevenueEstimate] = None,
) -> list[RiskItem]:
    if snapshot is None:
        return []
    density = snapshot_competition_density(snapshot)
    count = snapshot_competition_count(snapshot)
    if density is None and count is None:
        return []
    density_medium = float(config_value(config, "risks", "competition", "density_medium_per_km2"))
    density_high = float(config_value(config, "risks", "competition", "density_high_per_km2"))
    count_medium = float(config_value(config, "risks", "competition", "count_medium"))
    count_high = float(config_value(config, "risks", "competition", "count_high"))
    triggered = (density is not None and density >= density_medium) or (
        count is not None and count >= count_medium
    )
    if not triggered:
        return []
    is_high = (density is not None and density >= density_high) or (
        count is not None and count >= count_high
    )
    severity = "high" if is_high else _severity(config, "competition")
    radius = (snapshot.competition or {}).get("radius_m")
    radius_text = f"统计半径 {float(radius):,.0f} 米内" if radius is not None else "同商圈内"
    evidence_parts = [f"{radius_text}同类点位 {count if count is not None else '—'} 家"]
    if density is not None:
        evidence_parts.append(
            f"密度 {density:.2f} 家/km²（警戒线：中 {density_medium:g}、高 {density_high:g} 家/km²）"
        )
    if count is not None:
        evidence_parts.append(f"数量警戒线：中 {count_medium:g}、高 {count_high:g} 家")
    # P0-3：补充供需分母（有效竞争负荷）与集聚阶段证据
    comp_analysis = None
    if revenue is not None and isinstance(revenue.extra, Mapping):
        comp_analysis = revenue.extra.get("competition_analysis")
    if isinstance(comp_analysis, Mapping):
        eff = comp_analysis.get("effective_load")
        ds = comp_analysis.get("demand_support")
        stage = comp_analysis.get("agglomeration_stage")
        stage_label = comp_analysis.get("agglomeration_label")
        if eff is not None and ds is not None:
            evidence_parts.append(
                f"供需分母 demand_support={float(ds):.3f}、有效竞争负荷 {float(eff):.3f}"
            )
        if stage:
            evidence_parts.append(f"集聚阶段={stage}（{stage_label or ''}）")
    return [
        RiskItem(
            code="COMPETITION_HIGH",
            title="同类竞争密度偏高",
            severity=severity,
            evidence="；".join(evidence_parts),
            message="同商圈同类门店密度较高，客流分流与价格竞争可能压缩营收与毛利。",
            suggestion="同一时段实地数同类门店的数量、排队与出杯/翻台速度，核实竞争强度并复核客单价假设。",
            value=density if density is not None else count,
        )
    ]


def _risk_price_tier(
    revenue: Optional[RevenueEstimate], config: Mapping[str, Any]
) -> list[RiskItem]:
    """P0-2/AC-4：门店客单价锚点显著高于商圈餐饮消费水平 → PRICE_TIER_MISMATCH。"""
    if revenue is None or not isinstance(revenue.extra, Mapping):
        return []
    fit = revenue.extra.get("price_tier_fit")
    if not isinstance(fit, Mapping) or not fit.get("mismatch"):
        return []
    reasons = [str(r) for r in (fit.get("reasons") or []) if r]
    expected = fit.get("expected_dining_spend")
    p80 = fit.get("p80_upper_bound")
    anchor = fit.get("anchor_aov")
    evidence_parts = [
        f"门店客单价锚点 {anchor} 元 vs 商圈餐饮加权期望消费 {expected} 元"
        + (f"（80% 消费累积上限约 {p80} 元）" if p80 is not None else ""),
        f"低消费占比 {float(fit.get('low_consumption_share') or 0):.0%}",
    ]
    evidence_parts.extend(reasons)
    return [
        RiskItem(
            code="PRICE_TIER_MISMATCH",
            title="客单价与商圈消费价格带错配",
            severity=_severity(config, "price_tier_mismatch"),
            evidence="；".join(evidence_parts),
            message=(
                "门店客单价锚点明显高于该商圈餐饮消费价格带，按此客单价估算的营收与回本可能偏乐观。"
            ),
            suggestion=(
                "按实际菜单定价与周边同类门店实收客单价核实；必要时调整产品/价格带，"
                "或更换与目标客群消费水平更匹配的商圈与店型。"
            ),
            value=fit.get("ratio_anchor_to_expected"),
        )
    ]


def _risk_audience(
    revenue: Optional[RevenueEstimate], config: Mapping[str, Any]
) -> list[RiskItem]:
    """P0-2/AC-5①：商圈客群与品类目标客群匹配度过低 → AUDIENCE_MISMATCH。"""
    if revenue is None or not isinstance(revenue.extra, Mapping):
        return []
    fit = revenue.extra.get("audience_fit")
    if not isinstance(fit, Mapping) or fit.get("status") != "ok":
        return []
    score = fit.get("score")
    if score is None:
        return []
    try:
        medium_below = float(config_value(config, "risks", "audience", "medium_below"))
        high_below = float(config_value(config, "risks", "audience", "high_below"))
    except Exception:
        medium_below, high_below = 0.45, 0.30
    score_f = float(score)
    if score_f >= medium_below:
        return []
    severity = "high" if score_f < high_below else "medium"
    components = fit.get("components") or {}
    detail = fit.get("detail") or {}
    evidence = (
        f"客群-品类匹配得分 {score_f:.2f}（警戒线：中 {medium_below:.2f}、高 {high_below:.2f}）；"
        f"年龄得分 {components.get('age')}、偏好得分 {components.get('preference')}、TGI 得分 {components.get('tgi')}；"
        f"目标年龄段实际占比 {detail.get('target_age_share')}（基准 {detail.get('target_age_benchmark_share')}）、"
        f"偏好命中占比 {detail.get('preference_hit_share')}（基准 {detail.get('preference_benchmark_share')}）"
    )
    return [
        RiskItem(
            code="AUDIENCE_MISMATCH",
            title="商圈客群与品类目标客群不匹配",
            severity=severity,
            evidence=evidence,
            message=(
                "该点位周边客群结构与所选品类的目标客群匹配度偏低，"
                "实际客流转化为进店顾客的比例可能低于品类基准假设。"
            ),
            suggestion=(
                "按年龄结构、餐饮偏好与 TGI 复核目标客群假设；考虑调整品类/产品定位，"
                "或更换客群结构更匹配的候选点位后再测算。"
            ),
            value=round(score_f, 4),
        )
    ]


def _risk_time_slot(
    revenue: Optional[RevenueEstimate], config: Mapping[str, Any]
) -> list[RiskItem]:
    """P0-2/AC-5②③：主营时段与客流高峰错配 → TIME_SLOT_MISMATCH（采样不足时不误报）。"""
    if revenue is None or not isinstance(revenue.extra, Mapping):
        return []
    fit = revenue.extra.get("time_slot_fit")
    if not isinstance(fit, Mapping) or fit.get("status") != "ok":
        # 防误判守卫：insufficient_hours / 缺失 → 绝不报 TIME_SLOT_MISMATCH
        return []
    ratio = fit.get("alignment_ratio")
    if ratio is None:
        return []
    try:
        medium_below = float(config_value(config, "risks", "time_slot", "medium_below"))
        high_below = float(config_value(config, "risks", "time_slot", "high_below"))
    except Exception:
        medium_below, high_below = 0.75, 0.55
    ratio_f = float(ratio)
    if ratio_f >= medium_below:
        return []
    severity = "high" if ratio_f < high_below else "medium"
    evidence = (
        f"主营时段指数均值 ÷ 全部采样均值 = {ratio_f:.3f}"
        f"（警戒线：中 {medium_below:.2f}、高 {high_below:.2f}）；"
        f"主营时段覆盖率 {float(fit.get('coverage') or 0):.0%}；"
        f"采样小时 {fit.get('sampled_hours')}，主营时段 {fit.get('primary_hours')}；"
        "指数为相对指数、非实时、不是人数"
    )
    return [
        RiskItem(
            code="TIME_SLOT_MISMATCH",
            title="主营时段与客流高峰错配",
            severity=severity,
            evidence=evidence,
            message=(
                "该业态主营时段的客流指数明显低于全天采样均值，"
                "按时段经营可能错过真实高峰或营业时段与客流错位。"
            ),
            suggestion=(
                "核实早/午/晚各时段实地客流与周边业态营业时间；考虑调整营业时段、产品结构，"
                "或更换与主营时段更匹配的点位。"
            ),
            value=round(ratio_f, 4),
        )
    ]


def _risk_self_cannibalization(
    revenue: Optional[RevenueEstimate],
    snapshot: Optional[SiteSnapshot],
    profile: UserProfile,
    params: CostParams,
    config: Mapping[str, Any],
) -> list[RiskItem]:
    """P0-3：同品牌近距门店蚕食预警（500m 内 ≥1 家 → high；1000m 内 ≥2 家 → medium）。"""
    info: Any = None
    if revenue is not None and isinstance(revenue.extra, Mapping):
        info = revenue.extra.get("self_cannibalization")
    if not isinstance(info, Mapping) and snapshot is not None:
        try:
            from ria.revenue.model import _compute_self_cannibalization

            info = _compute_self_cannibalization(snapshot, profile, params, {})
        except Exception:
            info = None
    if not isinstance(info, Mapping) or info.get("status") != "checked":
        return []
    count_500 = int(info.get("count_500") or 0)
    count_1000 = int(info.get("count_1000") or 0)
    try:
        outer_min = int(config_value(config, "risks", "self_cannibalization", "outer_min_count"))
    except Exception:
        outer_min = 2
    if count_500 >= 1:
        severity = "high"
    elif count_500 == 0 and count_1000 >= outer_min:
        severity = "medium"
    else:
        return []
    matches = [m for m in (info.get("matches") or []) if isinstance(m, Mapping)]
    match_text = "、".join(
        f"{m.get('name') or m.get('brand') or '同品牌门店'}"
        + (f"（约 {float(m['distance_m']):.0f} 米）" if m.get("distance_m") is not None else "")
        for m in matches[:5]
    )
    evidence = (
        f"品牌「{info.get('brand')}」：500 米内同品牌门店 {count_500} 家、"
        f"1000 米内 {count_1000} 家" + (f"；匹配门店：{match_text}" if match_text else "")
    )
    return [
        RiskItem(
            code="SELF_CANNIBALIZATION",
            title="同品牌近距门店蚕食风险",
            severity=severity,
            evidence=evidence,
            message=(
                "候选点位附近已存在同品牌门店，可能分流现有客源并与既有加盟商产生区域冲突，"
                "实际进店客流与单店营收可能低于模型假设。"
            ),
            suggestion=(
                "核实加盟合同中的区域保护半径条款与品牌在周边的已开门店/规划门店；"
                "评估分流影响并取得品牌方书面确认后再签约。"
            ),
            value={"count_500": count_500, "count_1000": count_1000},
        )
    ]


def _risk_franchise_claim(
    calc: CalcResult,
    revenue: Optional[RevenueEstimate],
    params: CostParams,
    config: Mapping[str, Any],
) -> list[RiskItem]:
    """P0-4/AC-8：品牌方招商宣称口径明显高于模型区间 → CLAIM_OVER_OPTIMISTIC。"""
    claim = franchise_claim_from_params(params)
    if not claim:
        return []
    result = evaluate_franchise_claim(claim, calc, revenue, params, config=config)
    if not result.get("provided") or not result.get("over_optimistic"):
        return []
    parts: list[str] = []
    if result.get("claimed_monthly_revenue") is not None:
        parts.append(
            f"宣称月营收 {_money(result['claimed_monthly_revenue'])} 元（模型中位 "
            f"{_money(result.get('model_monthly_revenue_base'))} 元，约 {result.get('ratio_vs_base')} 倍；"
            f"模型高档 {_money(result.get('model_monthly_revenue_high'))} 元，约 {result.get('ratio_vs_high')} 倍）"
        )
    if result.get("implied_sales_per_sqm") is not None:
        parts.append(f"隐含月坪效约 {float(result['implied_sales_per_sqm']):,.0f} 元/㎡")
    if result.get("claimed_payback_months") is not None:
        parts.append(
            f"宣称回本 {result['claimed_payback_months']} 个月 vs 模型乐观情景回本 "
            f"{result.get('optimistic_payback_months')} 个月"
        )
    reasons = [str(r) for r in (result.get("reasons") or []) if r]
    evidence = "；".join(parts + reasons)
    return [
        RiskItem(
            code="CLAIM_OVER_OPTIMISTIC",
            title="品牌方招商宣称口径明显偏乐观",
            severity=_severity(config, "claim_over_optimistic"),
            evidence=evidence,
            message=(
                "品牌方招商材料中的营收或回本口径明显高于本模型估算区间，"
                "直接按招商口径决策可能高估收益、低估回本周期。"
            ),
            suggestion=str(result.get("due_diligence") or "要求品牌方提供普通门店真实流水后再决策。"),
            value=result.get("ratio_vs_high") or result.get("claimed_monthly_revenue"),
            source=SourceRef.user(
                "品牌方招商宣称口径（用户提供/招商材料转录）",
                note=soften_absolute_wording(result.get("source_note") or ""),
            ),
        )
    ]


def _risk_property_compliance(
    revenue: Optional[RevenueEstimate],
    snapshot: Optional[SiteSnapshot],
    params: CostParams,
    profile: UserProfile,
    config: Mapping[str, Any],
) -> list[RiskItem]:
    """P1-3/AC-5：实地踩点存在不可整改物业/消防/排烟/电力/上下水硬伤 → 一票否决（high → 红线拦截）。"""
    info: Any = None
    if revenue is not None and isinstance(revenue.extra, Mapping):
        fa = revenue.extra.get("field_audit")
        if isinstance(fa, Mapping):
            prop = fa.get("property")
            if isinstance(prop, Mapping) and prop.get("provided"):
                info = prop
    if info is None:
        raw: Any = None
        if isinstance(params.extras, Mapping):
            raw = params.extras.get("field_audit")
        if snapshot is not None and isinstance(snapshot.extra, Mapping):
            other = snapshot.extra.get("field_audit")
            if other is not None:
                try:
                    from ria.revenue.field_audit import merge_field_audit_raw

                    raw = merge_field_audit_raw(other, raw)
                except Exception:
                    raw = raw if raw is not None else other
        if raw is None:
            return []
        try:
            from ria.revenue import channels as channels_mod
            from ria.revenue.field_audit import evaluate_field_audit

            category_key = None
            if revenue is not None and isinstance(revenue.extra, Mapping):
                category_key = revenue.extra.get("category_key")
            if not category_key:
                category_key = channels_mod.resolve_category_key(getattr(profile, "category", None))
            channel_raw = None
            if isinstance(params.extras, Mapping) and isinstance(params.extras.get("channel_model"), Mapping):
                channel_raw = params.extras.get("channel_model")
            store_type = getattr(profile, "store_type", None) or getattr(params, "store_type", None)
            ch_cfg = channels_mod.normalize_channel_model_overrides(
                channel_raw, store_type=store_type, category_key=category_key
            )
            evaluated = evaluate_field_audit(
                raw,
                category_key=category_key,
                delivery_share=float(ch_cfg.get("delivery_share") or 0.0),
            )
            info = evaluated.get("property")
        except Exception:
            return []
    if not isinstance(info, Mapping) or not info.get("blocked"):
        return []
    violations = [v for v in (info.get("violations") or []) if isinstance(v, Mapping)]
    labels = "、".join(str(v.get("label") or v.get("key") or "必检项") for v in violations) or "必检项"
    return [
        RiskItem(
            code="PROPERTY_COMPLIANCE_BLOCK",
            title="物业硬件存在不可整改硬伤（一票否决）",
            severity=_severity(config, "property_compliance_block"),
            evidence=(
                f"实地踩点物业必检项标记为不可整改：{labels}"
                f"（共 {int(info.get('blocking_count') or len(violations))} 项，适用品类/外卖占比下必检）"
            ),
            message=(
                "存在不可整改的物业/消防/排烟/电力/上下水硬伤，按一票否决处理，"
                "不因租金低或营收高而绕过；在该硬伤消除前不建议推进签约。"
            ),
            suggestion=(
                "先向物业/品牌工程确认能否整改并取得书面确认（含报价与工期），"
                "或更换满足硬性条件的点位后重新测算；同时核实骑手取餐动线等关键风险。"
            ),
            value=int(info.get("blocking_count") or len(violations)),
            source=SourceRef.user("实地踩点物业硬件核查（用户回填）"),
        )
    ]


def _risk_capacity(
    revenue: Optional[RevenueEstimate], config: Mapping[str, Any]
) -> list[RiskItem]:
    """P1-1/AC-2：预估日客流超过门店面积/人力产能上限 Q_max → CAPACITY_EXCEEDED。"""
    if revenue is None or not isinstance(revenue.extra, Mapping):
        return []
    cap = revenue.extra.get("capacity")
    if not isinstance(cap, Mapping):
        return []
    exceeded = cap.get("exceeded")
    if exceeded not in ("base", "high_only"):
        return []
    try:
        cfg_cap = config_value(config, "risks", "capacity")
        base_sev = str(cfg_cap.get("base_exceeded_severity", "high"))
        high_only_sev = str(cfg_cap.get("high_only_severity", "medium"))
    except Exception:
        base_sev, high_only_sev = "high", "medium"
    severity = base_sev if exceeded == "base" else high_only_sev
    qmax = cap.get("max_daily_orders")
    base_q = cap.get("daily_customers_base")
    high_q = cap.get("daily_customers_high")
    util = cap.get("utilization_ratio")
    limiting = {"area": "面积", "employee": "员工数", "area_and_employee": "面积与员工数"}.get(
        str(cap.get("limiting_factor") or ""), "面积/员工"
    )
    capped = bool(cap.get("capped"))
    evidence = (
        f"预估中位日客流 {float(base_q or 0.0):,.2f}、高档 {float(high_q or 0.0):,.2f} 单/日 vs "
        f"产能上限 Q_max={float(qmax or 0.0):,.2f} 单/日（限制因素：{limiting}；"
        f"中位利用率 {float(util or 0.0):.0%}）"
        + ("；已按产能上限封顶（cap_at_capacity=True）" if capped else "")
    )
    return [
        RiskItem(
            code="CAPACITY_EXCEEDED",
            title="预估日客流超过门店产能上限",
            severity=severity,
            evidence=evidence,
            message=(
                "按当前面积/员工配置，预估客流（中位或高档）超过门店可承接的日产能上限，"
                "可能导致高峰期排队流失、出品/服务下降，实际营收与回本可能低于模型假设。"
            ),
            suggestion=(
                "核对面积与排班是否足以承接该客流（增加员工/优化动线/预点单），"
                "或缩小面积/调整店型/下调客流假设后重新测算；必要时开启产能封顶再评估。"
            ),
            value=round(float(util or 0.0), 4),
        )
    ]


def _is_seasonality_enabled(season_cfg: Any) -> bool:
    """判断 seasonality 配置是否启用：显式 ``enabled`` 优先，未填时有 opening_month/curve 视为启用。"""
    if not isinstance(season_cfg, Mapping) or not season_cfg:
        return False
    raw_enabled = season_cfg.get("enabled")
    if raw_enabled is not None:
        if isinstance(raw_enabled, bool):
            return raw_enabled
        if isinstance(raw_enabled, (int, float)):
            return float(raw_enabled) != 0.0
        if isinstance(raw_enabled, str):
            return raw_enabled.strip().lower() in ("1", "true", "yes", "on", "y", "是", "开启")
        return bool(raw_enabled)
    return "opening_month" in season_cfg or "curve" in season_cfg


def _risk_seasonal_cashflow(
    calc: CalcResult,
    revenue: Optional[RevenueEstimate],
    params: CostParams,
    profile: UserProfile,
    config: Mapping[str, Any],
) -> list[RiskItem]:
    """P1-1/AC-3：淡旺季 + 爬坡期最大累计经营现金缺口超过流动资金 → SEASONAL_CASH_CRUNCH。"""
    extras = params.extras if isinstance(params.extras, Mapping) else {}
    season_cfg = extras.get("seasonality")
    if not _is_seasonality_enabled(season_cfg):
        return []
    try:
        from ria.calc.cashflow import simulate_cashflow_timeline
        from ria.revenue import channels as channels_mod

        category_key = None
        if revenue is not None and isinstance(revenue.extra, Mapping):
            category_key = revenue.extra.get("category_key")
        if not category_key:
            category_key = channels_mod.resolve_category_key(getattr(profile, "category", None))
        try:
            ratio_cfg = config_value(config, "risks", "seasonality", "trough_deficit_ratio")
        except Exception:
            ratio_cfg = 1.0
        timeline = simulate_cashflow_timeline(
            calc, params, category_key=category_key, opening_month=season_cfg.get("opening_month")
        )
    except Exception:
        return []
    deficit = float(timeline.get("peak_operating_deficit") or 0.0)
    wc = float(timeline.get("working_capital") or 0.0)
    try:
        threshold_ratio = float(ratio_cfg)
    except (TypeError, ValueError):
        threshold_ratio = 1.0
    if deficit <= 0 or deficit <= wc * threshold_ratio + 1e-9:
        return []
    payback = timeline.get("seasonal_payback_month")
    payback_text = f"{float(payback):.2f} 个月" if payback is not None else "600 个月内不可回本"
    trough_month = timeline.get("trough_month")
    trough_cal = timeline.get("trough_calendar_month")
    evidence = (
        f"淡旺季+爬坡逐月现金流（开业月份 {timeline.get('opening_month')} 月，季节系数来源 "
        f"{timeline.get('seasonality_source')}）：最大累计经营现金缺口 "
        f"{deficit:,.2f} 元 > 流动资金 {wc:,.2f} 元；谷底在第 {trough_month} 个经营月"
        f"（{trough_cal} 月）；含淡旺季累计回本 {payback_text}"
    )
    return [
        RiskItem(
            code="SEASONAL_CASH_CRUNCH",
            title="淡季叠加爬坡期现金缺口超过流动资金",
            severity=_severity(config, "seasonal_cash_crunch"),
            evidence=evidence,
            message=(
                "按 12 个月季节系数与爬坡期逐月模拟，开业后累计经营现金流的谷底缺口超过现有流动资金，"
                "淡季叠加爬坡可能出现现金周转压力，需要额外补垫资金。"
            ),
            suggestion=(
                f"预留不低于 {deficit:,.0f} 元的流动资金（或在开业前落实备用资金），"
                "并考虑把开业时点避开淡季、谈免租期/缓交租金、淡季压缩排班与营销投放后再测算。"
            ),
            value=deficit,
            source=SourceRef.assumption(
                "淡旺季+爬坡逐月现金流模拟（config/category_profiles.yaml::seasonality_curve，均值 = 1.0）",
                note="按与确定性测算一致的变动成本率与固定月成本逐月推算，不构成承诺",
            ),
        )
    ]


def _risk_monte_carlo(
    calc: CalcResult,
    revenue: Optional[RevenueEstimate],
    params: CostParams,
    profile: UserProfile,
    config: Mapping[str, Any],
    monte_carlo: Optional[Mapping[str, Any]] = None,
) -> list[RiskItem]:
    """P1-2/AC-4：蒙特卡洛首年亏损概率 / 现金击穿概率达阈值 → 2 类概率风险。"""
    try:
        mc_cfg = config_value(config, "monte_carlo")
    except Exception:
        mc_cfg = {}
    params_mc = params.extras.get("monte_carlo") if isinstance(params.extras, Mapping) else None
    result: Optional[Mapping[str, Any]] = None
    if monte_carlo is not None:
        # 调用方显式传入结果（builder/UI）或显式传空映射禁用；未传（None）才按配置自动运行
        if isinstance(monte_carlo, Mapping) and "n_trials" in monte_carlo:
            result = monte_carlo
        else:
            return []
    else:
        # 低层风险函数不隐式跑模拟（保持既有单测/旧演示口径逐项不变）；
        # 报告生成（builder）与界面测算页会默认计算并显式传入结果；
        # 若调用方希望仅调用 evaluate_risks 时也自动计算，可在 params.extras["monte_carlo"]["enabled"]=True。
        explicit_enabled = isinstance(params_mc, Mapping) and bool(params_mc.get("enabled"))
        if not explicit_enabled:
            return []
        try:
            from ria.calc.montecarlo import run_monte_carlo
            from ria.revenue import channels as channels_mod

            category_key = None
            if revenue is not None and isinstance(revenue.extra, Mapping):
                category_key = revenue.extra.get("category_key")
            if not category_key and getattr(profile, "category", None):
                category_key = channels_mod.resolve_category_key(getattr(profile, "category", None))
            result = run_monte_carlo(
                calc,
                revenue,
                params,
                profile,
                config=config,
                category_key=category_key,
            )
        except Exception:
            return []
    if not isinstance(result, Mapping):
        return []

    def _threshold(key: str, default: float) -> float:
        from ria.report.config import config_value as _cv

        try:
            return float(_cv(config, "risks", "monte_carlo", key))
        except Exception:
            return default

    loss_medium = _threshold("loss_prob_medium", 0.25)
    loss_high = _threshold("loss_prob_high", 0.40)
    cash_medium = _threshold("cash_crunch_prob_medium", 0.30)
    cash_high = _threshold("cash_crunch_prob_high", 0.50)
    n_trials = int(result.get("n_trials") or 0)
    seed = result.get("seed")
    disclaimer_source = SourceRef.assumption(
        "蒙特卡洛模拟（config/profile_rules.yaml::monte_carlo，纯标准库确定性种子）",
        note="模拟概率基于输入假设分布，不代表真实发生概率，不构成投资建议",
    )
    risks: list[RiskItem] = []
    loss_prob = result.get("first_year_loss_prob")
    if isinstance(loss_prob, (int, float)) and not isinstance(loss_prob, bool) and float(loss_prob) >= loss_medium - 1e-12:
        prob = float(loss_prob)
        severity = "high" if prob >= loss_high - 1e-12 else _severity(config, "high_loss_probability")
        if severity not in ("high", "medium", "low"):
            severity = "medium"
        risks.append(
            RiskItem(
                code="HIGH_LOSS_PROBABILITY",
                title="首年经营亏损概率偏高（蒙特卡洛模拟）",
                severity=severity,
                evidence=(
                    f"{n_trials} 次模拟（seed={seed}）：首年累计经营亏损概率 {prob:.1%}"
                    f"（警戒线：中 {loss_medium:.0%}、高 {loss_high:.0%}）；首年累计经营利润 P10/P50/P90 = "
                    f"{result.get('first_year_profit_p10')} / {result.get('first_year_profit_p50')} / "
                    f"{result.get('first_year_profit_p90')} 元；稳态月净利 P10/P50/P90 = "
                    f"{result.get('profit_p10')} / {result.get('profit_p50')} / {result.get('profit_p90')} 元/月"
                ),
                message=(
                    "在客流、客单价、食材成本率、初始投入超支等多因素联合波动下，首年累计经营亏损的概率偏高，"
                    "实际结果可能比单点确定性测算更差。"
                ),
                suggestion=(
                    "优先核实并锁定客流/客单价假设与固定成本（谈租金、缩面积、压装修），"
                    "并按模拟结果预留现金缓冲；模拟概率基于假设分布，需以实地数据复核。"
                ),
                value=round(prob, 4),
                source=disclaimer_source,
            )
        )
    cash_prob = result.get("cash_crunch_prob")
    if isinstance(cash_prob, (int, float)) and not isinstance(cash_prob, bool) and float(cash_prob) >= cash_medium - 1e-12:
        prob = float(cash_prob)
        severity = "high" if prob >= cash_high - 1e-12 else _severity(config, "cash_crunch_prob_high")
        if severity not in ("high", "medium", "low"):
            severity = "medium"
        risks.append(
            RiskItem(
                code="CASH_CRUNCH_PROB_HIGH",
                title="首年流动资金被击穿概率偏高（蒙特卡洛模拟）",
                severity=severity,
                evidence=(
                    f"{n_trials} 次模拟（seed={seed}）：首年最大累计经营现金缺口超过流动资金"
                    f"（{result.get('working_capital')} 元）的概率 {prob:.1%}"
                    f"（警戒线：中 {cash_medium:.0%}、高 {cash_high:.0%}）"
                ),
                message=(
                    "多因素联合波动下，首年经营现金流谷底击穿现有流动资金的概率偏高，"
                    "若淡季或爬坡不及预期，可能出现资金周转压力。"
                ),
                suggestion=(
                    "提高流动资金预留（至少覆盖模拟的现金缺口高位），并考虑分批投入、谈免租期、"
                    "压缩淡季排班与延迟非必要开支。"
                ),
                value=round(prob, 4),
                source=disclaimer_source,
            )
        )
    return risks


def _resolve_lifecycle_info(
    calc: CalcResult,
    revenue: Optional[RevenueEstimate],
    params: CostParams,
    profile: UserProfile,
    lifecycle: Optional[Mapping[str, Any]],
) -> Optional[Mapping[str, Any]]:
    """解析 P2-2 生命周期结果：显式传入优先；否则仅在 params.extras 提供合同时计算。"""
    if isinstance(lifecycle, Mapping):
        return lifecycle if lifecycle.get("enabled") else None
    extras = params.extras if isinstance(params.extras, Mapping) else {}
    lease_raw = extras.get("lease_contract")
    franchise_raw = extras.get("franchise_contract")
    if not isinstance(lease_raw, Mapping) and not isinstance(franchise_raw, Mapping):
        return None
    if not (lease_raw or franchise_raw):
        return None
    try:
        from ria.calc.lifecycle import simulate_lifecycle_cashflow
        from ria.revenue import channels as channels_mod

        category_key = None
        if _is_seasonality_enabled(extras.get("seasonality")):
            if revenue is not None and isinstance(revenue.extra, Mapping):
                category_key = revenue.extra.get("category_key")
            if not category_key:
                category_key = channels_mod.resolve_category_key(getattr(profile, "category", None))
        result = simulate_lifecycle_cashflow(calc, params, category_key=category_key)
        return result if result.get("enabled") else None
    except Exception:
        return None


def _risk_contract_lifecycle(
    calc: CalcResult,
    revenue: Optional[RevenueEstimate],
    params: CostParams,
    profile: UserProfile,
    config: Mapping[str, Any],
    lifecycle: Optional[Mapping[str, Any]] = None,
) -> list[RiskItem]:
    """P2-2：租约与加盟合同 4 类风险码（租期/租金挤压/开业前空烧/加盟合同陷阱）。"""
    info = _resolve_lifecycle_info(calc, revenue, params, profile, lifecycle)
    if not info or not info.get("enabled"):
        return []
    try:
        from ria.calc.lifecycle import load_contract_rules_config

        rules = load_contract_rules_config()
    except Exception:
        rules = {}
    lease_rules = rules.get("lease_risks") if isinstance(rules.get("lease_risks"), Mapping) else {}
    franchise_rules = (
        rules.get("franchise_risks") if isinstance(rules.get("franchise_risks"), Mapping) else {}
    )

    def _rule_num(section: Mapping[str, Any], key: str, default: float) -> float:
        try:
            num = section.get(key)
            return float(num) if num is not None else default
        except (TypeError, ValueError):
            return default

    lease_active = bool(info.get("lease_active"))
    franchise_active = bool(info.get("franchise_active"))
    risks: list[RiskItem] = []
    contract_source = SourceRef.assumption(
        "租约与加盟合同条款核验（config/contract_rules.yaml，示例假设）",
        note="合同风险基于用户回填条款与模型逐月现金流推算，需按真实合同文本与账单核实",
    )

    # 1) LEASE_SHORTER_THAN_PAYBACK
    if lease_active:
        term = int(info.get("lease_term_months") or 0)
        payback = info.get("lifecycle_payback_month")
        ratio = info.get("lease_coverage_ratio")
        within = bool(info.get("payback_within_lease"))
        post = float(info.get("post_payback_profit_months") or 0.0)
        min_post = _rule_num(lease_rules, "min_post_payback_profit_months", 6.0)
        payback_text = f"{float(payback):.2f} 个月" if payback is not None else "上限期内不可回本"
        ratio_text = f"{float(ratio):.2f}" if ratio is not None else "—"
        if payback is None or not within or (ratio is not None and float(ratio) < 1.0 - 1e-9):
            severity = _severity(config, "lease_shorter_than_payback")
            if severity != "high":
                severity = "high"
            risks.append(
                RiskItem(
                    code="LEASE_SHORTER_THAN_PAYBACK",
                    title="租期短于生命周期真实回本期",
                    severity=severity,
                    evidence=(
                        f"租约 {term} 个月 vs 生命周期真实回本 {payback_text}；"
                        f"租期覆盖比 lease_coverage_ratio={ratio_text}（<1.0 表示租期内无法回本）；"
                        f"回本后剩余租期 {post:.2f} 个月（门槛 {min_post:.0f} 个月）"
                    ),
                    message=(
                        "按租约递增、免租期、抽成取高、续约费/翻新与淡旺季逐月模拟，"
                        "累计现金流转正在租期结束后才出现（或上限期内不可回本），"
                        "租期内可能无法收回初始投入，续约不确定性高。"
                    ),
                    suggestion=(
                        "争取更长租期或续租优先权/租金上限条款，并谈免租期、递增率、押金与装修投入，"
                        "或降低初始投入/更换点位后重新测算；租期覆盖比至少达到 1.0 且留出盈利窗口。"
                    ),
                    value=ratio if ratio is not None else payback,
                    source=contract_source,
                )
            )
        elif post < min_post - 1e-9:
            risks.append(
                RiskItem(
                    code="LEASE_SHORTER_THAN_PAYBACK",
                    title="回本后租期内剩余盈利窗口不足",
                    severity="medium",
                    evidence=(
                        f"租约 {term} 个月，生命周期真实回本 {payback_text}，"
                        f"回本后剩余租期仅 {post:.2f} 个月（< {min_post:.0f} 个月门槛）；"
                        f"租期覆盖比 {ratio_text}"
                    ),
                    message=(
                        "虽然在租期内名义回本，但回本后到租期结束之间可落袋盈利的窗口偏短，"
                        "一旦装修超支、爬坡变慢或租金上调，可能侵蚀回本成果。"
                    ),
                    suggestion=(
                        "争取延长租期或降租/免租，把回本后的剩余盈利窗口拉长到 6 个月以上；"
                        "同时核实续租条件、提成比例与装修折旧。"
                    ),
                    value=round(post, 2),
                    source=contract_source,
                )
            )

    # 2) RENT_ESCALATION_SQUEEZE
    if lease_active:
        rent_inc = float(info.get("rent_escalation_total_pct") or 0.0)
        margin_drop = float(info.get("profit_margin_drop") or 0.0)
        final_margin = info.get("final_year_profit_margin")
        final_monthly = float(info.get("final_year_monthly_net_profit") or 0.0)
        pct_months = int(info.get("percentage_rent_months") or 0)
        pct_topup = float(info.get("total_percentage_rent_topup") or 0.0)
        esc_thresh = _rule_num(lease_rules, "escalation_rent_increase_medium", 0.15)
        drop_thresh = _rule_num(lease_rules, "margin_drop_medium_pp", 0.05)
        negative = final_monthly < -1e-9 or (
            isinstance(final_margin, (int, float)) and float(final_margin) < 0
        )
        squeezed = (
            rent_inc >= esc_thresh - 1e-12
            or margin_drop >= drop_thresh - 1e-12
            or pct_months > 0
        )
        if negative or squeezed:
            severity = "high" if negative else "medium"
            risks.append(
                RiskItem(
                    code="RENT_ESCALATION_SQUEEZE",
                    title="租金递增/抽成取高挤压后期净利",
                    severity=severity,
                    evidence=(
                        f"末年固定租金较首年上涨 {rent_inc:.1%}（警戒线 {esc_thresh:.0%}）；"
                        f"末年净利率较首年下降 {margin_drop * 100:.2f} 个百分点"
                        f"（警戒线 {drop_thresh * 100:.0f}pp）；末年稳态月净利 "
                        f"{final_monthly:,.2f} 元/月"
                        + (
                            f"；商场保底与抽成取高触发 {pct_months} 个月（抽成补差合计 {pct_topup:,.2f} 元）"
                            if pct_months > 0
                            else ""
                        )
                    ),
                    message=(
                        "租金按年递增或商场保底与营业额抽成取高，使租约后半段净利率被明显压缩"
                        + ("并转为亏损" if negative else "")
                        + "，实际落袋利润可能低于稳态测算。"
                    ),
                    suggestion=(
                        "把年递增率谈到更低或设租金上限，核对抽成基数（是否含外卖/折扣/税费）与保底条款，"
                        "争取免租期或阶梯租金；按末年口径重新评估回本与安全垫。"
                    ),
                    value=round(rent_inc if squeezed else final_monthly, 4),
                    source=contract_source,
                )
            )

    # 3) PRE_OPEN_CASH_BURN_HIGH
    if lease_active:
        burn = float(info.get("pre_open_cash_burn") or 0.0)
        if burn > 0:
            wc = float(info.get("working_capital") or 0.0)
            peak_def = float(info.get("peak_operating_deficit") or 0.0)
            gap = burn + peak_def
            breach = gap > wc + 1e-9
            ratio = (burn / wc) if wc > 0 else float("inf")
            ratio_thresh = _rule_num(lease_rules, "pre_open_burn_wc_ratio_medium", 0.30)
            trigger_high = bool(lease_rules.get("pre_open_total_gap_breach_high", True))
            if breach or ratio >= ratio_thresh - 1e-12:
                severity = "high" if (breach and trigger_high) else "medium"
                ratio_text = f"{ratio:.0%}" if math.isfinite(ratio) else "∞（无流动资金）"
                evidence = (
                    f"开业前空烧（装修期超免租期租金 + 独立物业费）{burn:,.2f} 元，"
                    f"占流动资金 {wc:,.2f} 元的 {ratio_text}（警戒线 {ratio_thresh:.0%}）；"
                    f"叠加经营期谷底缺口 {peak_def:,.2f} 元后总缺口 {gap:,.2f} 元，"
                    + ("已击穿流动资金" if breach else "未击穿流动资金")
                )
                risks.append(
                    RiskItem(
                        code="PRE_OPEN_CASH_BURN_HIGH",
                        title="开业前免租差额空烧现金偏高",
                        severity=severity,
                        evidence=evidence,
                        message=(
                            "装修筹备期超过免租期，开业前即需净支出租金与物业费；"
                            + (
                                "叠加经营期谷底缺口后将击穿现有流动资金，开业初期可能面临资金链压力。"
                                if breach
                                else "空烧金额占流动资金比例偏高，会压缩开业后的现金缓冲。"
                            )
                        ),
                        suggestion=(
                            "把装修期与免租期对齐（争取装修期免租或延长免租期）、谈租金递延/押金分期，"
                            "并预留覆盖空烧 + 经营谷底缺口的流动资金后再签约。"
                        ),
                        value=round(gap if breach else burn, 2),
                        source=contract_source,
                    )
                )

    # 4) FRANCHISE_CONTRACT_TRAP
    if franchise_active:
        fr = info.get("franchise_contract") if isinstance(info.get("franchise_contract"), Mapping) else {}
        term = int(info.get("lease_term_months") or 0)
        payback = info.get("lifecycle_payback_month")
        auth = int(fr.get("authorization_months") or 0)
        radius = float(fr.get("protection_radius_m") or 0.0)
        min_radius = _rule_num(franchise_rules, "min_protection_radius_m", 500.0)
        markup = float(fr.get("supply_chain_markup_pp") or 0.0)
        markup_warn = _rule_num(franchise_rules, "supply_chain_markup_warn_pp", 0.04)
        renov_cost = float(fr.get("renovation_cost") or 0.0)
        renov_months = _rule_num(franchise_rules, "renovation_cost_profit_months_warn", 4.0)
        deposit_non_refund = bool(fr.get("deposit_non_refundable"))
        deposit = float(fr.get("franchise_deposit") or 0.0)
        if deposit <= 0:
            deposit = float(params.franchise_deposit or 0.0)
        deposit_months_warn = _rule_num(
            franchise_rules, "non_refundable_deposit_months_warn", 2.0
        )
        monthly_net = float(calc.monthly_net_profit or 0.0)
        monthly_rent = float(info.get("monthly_rent") or 0.0)
        issues: list[str] = []
        hard_reasons: list[str] = []
        if payback is None or float(payback) > auth + 1e-9:
            payback_text = f"{float(payback):.2f} 个月" if payback is not None else "上限期内不可回本"
            issues.append(f"加盟授权期 {auth} 个月短于生命周期回本 {payback_text}")
            hard_reasons.append("authorization_shorter_than_payback")
        if radius < min_radius - 1e-9:
            if radius <= 0:
                issues.append(f"未约定区域保护（要求 >= {min_radius:.0f}m）")
            else:
                issues.append(f"区域保护半径 {radius:.0f}m < {min_radius:.0f}m")
        if markup >= markup_warn - 1e-12:
            issues.append(f"强制供应链加价 {markup * 100:.1f} 个百分点（警戒 {markup_warn * 100:.0f}pp）")
        if renov_cost > 0:
            if monthly_net > 0:
                if renov_cost > renov_months * monthly_net + 1e-9:
                    issues.append(
                        f"强制翻新成本 {renov_cost:,.0f} 元 > {renov_months:.0f} 个月稳态净利 "
                        f"{renov_months * monthly_net:,.0f} 元"
                    )
            else:
                issues.append(f"强制翻新成本 {renov_cost:,.0f} 元（当前稳态净利不为正）")
        if deposit_non_refund:
            if deposit > 0 and (
                (monthly_rent > 0 and deposit >= deposit_months_warn * monthly_rent - 1e-9)
                or (monthly_rent <= 0)
            ):
                issues.append(
                    f"不可退还品牌押金 {deposit:,.0f} 元 >= {deposit_months_warn:.0f} 个月租金"
                )
        if issues:
            multi_high = int(
                franchise_rules.get("multi_hard_issue_count_high", 2) or 2
            )
            high = bool(hard_reasons) or len(issues) >= multi_high
            severity = "high" if high else "medium"
            risks.append(
                RiskItem(
                    code="FRANCHISE_CONTRACT_TRAP",
                    title="加盟合同存在多重不利条款",
                    severity=severity,
                    evidence="；".join(issues),
                    message=(
                        "加盟合同中存在授权期/区域保护/供应链溢价/强制翻新/不可退还押金等不利条款"
                        + ("，且已构成授权短于回本期或多重硬伤" if high else "")
                        + "，可能抬高成本、压缩利润或限制退出。"
                    ),
                    suggestion=(
                        "逐条核对加盟合同：争取授权期覆盖回本期+续期优先权、明确区域保护半径、"
                        "锁定供货价格与加价上限、确认翻新周期/成本与押金退还条件；"
                        "把不利条款纳入谈判清单并取得书面补充协议后再签约。"
                    ),
                    value=len(issues),
                    source=contract_source,
                )
            )

    return risks


def _risk_location(
    snapshot: Optional[SiteSnapshot],
    revenue: Optional[RevenueEstimate],
    calc: CalcResult,
    config: Mapping[str, Any],
) -> list[RiskItem]:
    risks: list[RiskItem] = []

    has_traffic = snapshot is not None and (
        bool(snapshot.daily_traffic) or snapshot_traffic_index(snapshot) is not None
    )
    if snapshot is None:
        risks.append(
            RiskItem(
                code="SNAPSHOT_MISSING",
                title="缺少位置数据快照",
                severity=_severity(config, "snapshot_missing"),
                evidence="未提供 SiteSnapshot（snapshot=None），位置依据为空",
                message="缺少位置数据快照，营收预估无法与客流/竞争/可达圈数据交叉验证。",
                suggestion="调用位置数据层获取点位快照（mock 模式或真实 MCP），再重新估算营收并检查一致性。",
                value=None,
            )
        )
    elif not has_traffic:
        risks.append(
            RiskItem(
                code="SNAPSHOT_MISSING",
                title="位置数据缺少客流指数",
                severity=_severity(config, "snapshot_missing"),
                evidence="SiteSnapshot 缺少 daily_traffic 与 uv_index，无法读取客流指数",
                message="点位快照缺少客流指数，位置依据不完整，无法判断该点位的人气水平。",
                suggestion="重新获取点位快照（确认统计月份与围栏/AOI 参数），补齐日型客流指数后再测算。",
                value=None,
            )
        )

    if revenue is not None and revenue.calibration == "uncalibrated":
        note = soften_absolute_wording(revenue.calibration_note or "未提供参考店校准或品类基准")
        risks.append(
            RiskItem(
                code="LOCATION_UNCALIBRATED",
                title="营收预估未校准",
                severity=_severity(config, "location_uncalibrated"),
                evidence=f"RevenueEstimate.calibration=uncalibrated；{note}",
                message="营收预估未校准：缺少参考店或品类基准校验，日客流区间的不确定性较大。",
                suggestion="补充同品牌/同品类参考店数据（日客流、客流指数、客单价），或改用品类基准重新校准。",
                value="uncalibrated",
            )
        )

    mock_flags: list[str] = []
    if snapshot is not None and (snapshot.is_mock or snapshot.site.is_mock):
        mock_flags.append("SiteSnapshot.is_mock=True")
    if snapshot is not None and any(s.is_mock for s in snapshot.sources):
        mock_flags.append("SiteSnapshot.sources 含 is_mock=True")
    if revenue is not None and revenue.is_mock:
        mock_flags.append("RevenueEstimate.is_mock=True")
    if revenue is not None and any(s.is_mock for s in revenue.sources):
        mock_flags.append("RevenueEstimate.sources 含 is_mock=True")
    if any(s.is_mock for s in calc.sources):
        mock_flags.append("CalcResult.sources 含 is_mock=True")
    if mock_flags:
        risks.append(
            RiskItem(
                code="MOCK_DATA",
                title="位置/营收数据为示例数据（mock）",
                severity=_severity(config, "mock_data"),
                evidence="；".join(dict.fromkeys(mock_flags)),
                message="当前位置与营收数据为示例数据（mock），不是真实 MCP 返回；指数为相对指数、非实时、不是人数。",
                suggestion="配置云睿 MCP 凭证并切换 LOCATION_PROVIDER=mcp 后重新取数与测算；或实地计数核实客流。",
                value=True,
            )
        )
    return risks


def _risk_cost_defaults_used(
    calc: CalcResult, params: CostParams, config: Mapping[str, Any]
) -> list[RiskItem]:
    """R3：参数底值来自表单示例默认值（``extras["defaults_used"]``）时提示核实。"""
    if not defaults_used_flag(params, calc):
        return []
    return [
        RiskItem(
            code="COST_DEFAULTS_USED",
            title="成本参数为示例默认值、未逐项确认",
            severity=_severity(config, "cost_defaults_used"),
            evidence=(
                "CostParams.extras.defaults_used=True：一次性投入与月度经营参数初始为示例默认值，"
                "未按实际情况逐项确认；CalcResult 参数来源已标为「参数表单值（初始为示例默认值，需按实际核实）」"
            ),
            message=(
                "当前成本与经营参数是表单初始的示例默认值，不是按你的实际加盟合同、租金与装修报价填写，"
                "测算结论可能偏离实际，不建议直接作为签约依据。"
            ),
            suggestion=(
                "按实际加盟合同、租金/押金报价、装修与设备报价、当地人工行情逐项核实，"
                "并在测算页确认参数（确认后重新测算）再看回本与风险。"
            ),
            value=True,
            source=SourceRef.assumption(
                "参数表单值（初始为示例默认值，需按实际核实）",
                note="CostParams.extras.defaults_used=True（R3）",
            ),
        )
    ]


def _risk_unconfirmed_fields(
    unconfirmed_fields: Optional[Iterable[Any]], config: Mapping[str, Any]
) -> list[RiskItem]:
    fields: list[str] = []
    for raw in unconfirmed_fields or []:
        if isinstance(raw, Mapping):
            raw = raw.get("field_id") or raw.get("field") or raw.get("name") or ""
        text = str(raw or "").strip()
        if text and text not in fields:
            fields.append(text)
    if not fields:
        return []
    labeled = "、".join(f"{f}（{SLOT_FIELDS.get(f, f)}）" for f in fields)
    return [
        RiskItem(
            code="UNCONFIRMED_FIELDS",
            title="存在 AI 推断但未确认的字段",
            severity=_severity(config, "unconfirmed_fields"),
            evidence=f"待确认字段：{labeled}",
            message="以下字段由 AI 推断但尚未经你确认，直接用于测算可能偏离你的实际情况。",
            suggestion="在对话/参数页逐项确认或修改这些字段后再生成最终版本（确认后重新测算）。",
            value=list(fields),
        )
    ]


# ---------------------------------------------------------------------------
# P0-4 三层决策门禁分类
# ---------------------------------------------------------------------------


def classify_risk_tiers(
    risks: Iterable[RiskItem], config: Optional[Mapping[str, Any]] = None
) -> dict[str, Any]:
    """把风险项分流到三层门禁：hard_kill（红线拦截）/ negotiable（可谈判优化）/ verify_required（前置核实）。

    映射规则来自 ``config/profile_rules.yaml::risk_tiers``（覆盖全部 30 类风险码）；
    返回门禁状态（red_blocked / amber_negotiate / blue_verify_first / green_conditional）与各层明细。
    """
    cfg = config if config is not None else load_profile_rules_config()
    tiers_cfg = config_value(cfg, "risk_tiers")
    buckets: dict[str, list[RiskItem]] = {t: [] for t in _GATE_ORDER}
    unmapped: list[RiskItem] = []
    for risk in risks or []:
        placed = False
        for tier in _GATE_ORDER:
            spec = tiers_cfg.get(tier) or {}
            codes = list(spec.get("codes") or [])
            sev_codes = spec.get("severity_codes") or {}
            if risk.code in codes or (
                risk.code in sev_codes and risk.severity == sev_codes[risk.code]
            ):
                buckets[tier].append(risk)
                placed = True
                break
        if not placed:
            unmapped.append(risk)
    status = "green_conditional"
    for tier in _GATE_ORDER:
        if buckets[tier]:
            status = _GATE_STATUS[tier]
            break
    gate_messages = tiers_cfg.get("gate_status") or {}

    def _brief(item: RiskItem) -> dict[str, Any]:
        return {"code": item.code, "title": item.title, "severity": item.severity}

    return {
        "gate_status": status,
        "gate_label": _GATE_LABELS.get(status, status),
        "gate_text": str(gate_messages.get(status, "")),
        "counts": {
            **{t: len(buckets[t]) for t in _GATE_ORDER},
            "unmapped": len(unmapped),
        },
        "hard_kill": [_brief(r) for r in buckets["hard_kill"]],
        "negotiable": [_brief(r) for r in buckets["negotiable"]],
        "verify_required": [_brief(r) for r in buckets["verify_required"]],
        "unmapped": [_brief(r) for r in unmapped],
        "tier_labels": {
            t: str((tiers_cfg.get(t) or {}).get("label", t)) for t in _GATE_ORDER
        },
    }


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------


def evaluate_risks(
    profile: UserProfile | Mapping[str, Any] | None,
    calc: CalcResult | Mapping[str, Any],
    revenue: Optional[RevenueEstimate | Mapping[str, Any]] = None,
    snapshot: Optional[SiteSnapshot | Mapping[str, Any]] = None,
    params: Optional[CostParams | Mapping[str, Any]] = None,
    *,
    unconfirmed_fields: Optional[list[str]] = None,
    monte_carlo: Optional[Mapping[str, Any]] = None,
    lifecycle: Optional[Mapping[str, Any]] = None,
) -> list[RiskItem]:
    """按风险规则库评估风险，返回 ``RiskItem`` 列表（code/severity/evidence/message/suggestion）。

    - ``params`` 为空时回落 ``calc.params_snapshot``；
    - ``unconfirmed_fields`` 为 AI 推断但未确认的字段 id 列表（可含中文标签）；
    - 返回值按严重级降序（high → medium → low）。
    """
    prof = normalize_profile(profile)
    calc_obj = _as_calc(calc)
    revenue_obj = _as_revenue(revenue)
    snapshot_obj = _as_snapshot(snapshot)
    params_obj = _as_params(params, calc_obj)
    config = load_profile_rules_config()

    risks: list[RiskItem] = []
    risks.extend(_risk_pessimistic_negative_profit(calc_obj, config))
    risks.extend(_risk_budget_over(calc_obj, prof, params_obj, config))
    risks.extend(_risk_payback(calc_obj, prof, config))
    risks.extend(_risk_break_even(calc_obj, revenue_obj, config))
    risks.extend(_risk_cashflow(calc_obj, params_obj, config))
    risks.extend(_risk_rent_ratio(calc_obj, params_obj, config))
    risks.extend(_risk_cost_items(params_obj, config))
    risks.extend(_risk_cost_defaults_used(calc_obj, params_obj, config))
    risks.extend(_risk_competition(snapshot_obj, config, revenue_obj))
    risks.extend(_risk_location(snapshot_obj, revenue_obj, calc_obj, config))
    risks.extend(_risk_price_tier(revenue_obj, config))
    risks.extend(_risk_audience(revenue_obj, config))
    risks.extend(_risk_time_slot(revenue_obj, config))
    risks.extend(
        _risk_self_cannibalization(revenue_obj, snapshot_obj, prof, params_obj, config)
    )
    risks.extend(_risk_franchise_claim(calc_obj, revenue_obj, params_obj, config))
    # ---- P1 新增 5 类：物业红线 / 产能上限 / 淡旺季现金缺口 / 蒙特卡洛概率风险 ----
    risks.extend(_risk_property_compliance(revenue_obj, snapshot_obj, params_obj, prof, config))
    risks.extend(_risk_capacity(revenue_obj, config))
    risks.extend(_risk_seasonal_cashflow(calc_obj, revenue_obj, params_obj, prof, config))
    risks.extend(_risk_monte_carlo(calc_obj, revenue_obj, params_obj, prof, config, monte_carlo))
    risks.extend(_risk_contract_lifecycle(calc_obj, revenue_obj, params_obj, prof, config, lifecycle))
    risks.extend(_risk_unconfirmed_fields(unconfirmed_fields, config))

    risks.sort(key=lambda r: _SEVERITY_ORDER.get(r.severity, len(_SEVERITY_ORDER)))
    return risks
