"""T6 画像规则：按用户画像（预算/经验/在店程度/风险偏好）调整建议参数并给出解释。

设计口径：
- 配置化：所有阈值/数值来自 ``config/profile_rules.yaml``；
- 确定性：同一画像 + 同一参数 → 同样的规则列表与 before/after（顺序固定：预算→经验→在店程度→风险偏好）；
- 带解释：每条 ``AppliedRule`` 记录 rule/label/field/before/after/reason/severity/source；
- 只调整参数（供 T1 重新计算），本模块不重新计算任何财务数字，也不修改入参。
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

from ria.contracts import (
    AppliedRule,
    CalcResult,
    CostParams,
    ProfileRuleOutcome,
    RiaError,
    SourceRef,
    UserProfile,
)
from ria.report.config import config_value, load_profile_rules_config, normalize_profile

__all__ = ["apply_profile_rules", "RULES_SOURCE_LABEL"]

#: 画像规则来源标签（每条 AppliedRule.source.label）
RULES_SOURCE_LABEL = "画像规则配置 config/profile_rules.yaml"


def _rule_source(config_key: str) -> SourceRef:
    """规则来源：模型假设（来自配置文件的某个配置项）。"""
    return SourceRef.assumption(RULES_SOURCE_LABEL, note=f"配置项：{config_key}")


def _as_new_params(params: CostParams | Mapping[str, Any] | None) -> CostParams:
    """把 CostParams / 映射 / None 转成新的 CostParams 副本（不修改入参）。"""
    if isinstance(params, CostParams):
        return CostParams.from_dict(params.to_dict())
    if isinstance(params, Mapping):
        return CostParams.from_dict(params)
    if params is None:
        return CostParams()
    raise RiaError(f"无法识别的参数类型：{type(params).__name__}（需为 CostParams 或映射）")


def _money(value: float) -> str:
    return f"{float(value):,.0f}"


def _apply_budget_rules(
    profile: UserProfile,
    params: CostParams,
    config: Mapping[str, Any],
    calc: Optional[CalcResult],
    rules: list[AppliedRule],
    warnings: list[str],
) -> None:
    budget = profile.budget if profile.budget is not None else params.budget
    if budget is None or float(budget) <= 0:
        return
    budget = float(budget)

    # 1) 预算同步到测算参数（供 T1 计算预算状态）
    before_budget = params.budget
    if before_budget is None or float(before_budget) != budget:
        params.budget = budget
        rules.append(
            AppliedRule(
                rule="budget_sync",
                label="预算同步到测算参数",
                field="budget",
                before=before_budget,
                after=budget,
                reason=f"用户画像总预算 {_money(budget)} 元同步为测算预算，用于预算超支评估。",
                severity="info",
                source=_rule_source("rules.budget"),
            )
        )

    # 2) 超预算预警 + 降本方向（需要 CalcResult 才有初始投入；否则由 risks.BUDGET_OVER 评估）
    directions = [str(d) for d in config_value(config, "rules", "budget", "over_budget_directions")]
    if calc is not None and calc.total_initial_investment > budget:
        exceeded = calc.total_initial_investment - budget
        ratio = exceeded / budget
        high_ratio = float(config_value(config, "risks", "budget_over_high_ratio"))
        base_severity = str(config_value(config, "risks", "severities", "budget_over"))
        severity = "high" if ratio >= high_ratio else base_severity
        direction_text = "；".join(directions)
        rules.append(
            AppliedRule(
                rule="budget_over",
                label="超预算预警",
                field="total_initial_investment",
                before=calc.total_initial_investment,
                after=budget,
                reason=(
                    f"初始投入 {_money(calc.total_initial_investment)} 元超出总预算 {_money(budget)} 元"
                    f"（超支 {_money(exceeded)} 元，{ratio:.0%}）。可考虑的降本方向：{direction_text}。"
                ),
                severity=severity,
                source=_rule_source("rules.budget.over_budget_directions"),
            )
        )
        warnings.append(
            f"预算预警：初始投入超出总预算 {_money(exceeded)} 元（{ratio:.0%}），"
            f"建议按以下方向降本后再测算：{direction_text}。"
        )

    # 3) 现金流保留提醒（建议预留预算的一定比例作为现金储备）
    reserve_ratio = float(config_value(config, "rules", "budget", "cash_reserve_ratio"))
    reserve = budget * reserve_ratio
    working_capital = float(params.working_capital or 0.0)
    if working_capital < reserve:
        text = (
            f"现金储备 {_money(reserve)} 元（预算的 {reserve_ratio:.0%}）"
            f"高于当前流动资金 {_money(working_capital)} 元"
        )
        rules.append(
            AppliedRule(
                rule="cash_reserve_reminder",
                label="现金流保留提醒",
                field="working_capital",
                before=working_capital,
                after=working_capital,
                reason=(
                    f"建议至少保留预算 {reserve_ratio:.0%}（{_money(reserve)} 元）作为现金储备，"
                    f"用于覆盖爬坡期与淡季缺口；本次未自动改动流动资金，请自行决定是否补足。"
                ),
                severity="medium",
                source=_rule_source("rules.budget.cash_reserve_ratio"),
            )
        )
        warnings.append(
            f"现金流保留提醒：{text}；建议预留约 {_money(reserve)} 元现金再启动开店。"
        )


def _apply_experience_rules(
    profile: UserProfile,
    params: CostParams,
    config: Mapping[str, Any],
    rules: list[AppliedRule],
    warnings: list[str],
) -> None:
    experience = profile.experience
    experience_cfg = config_value(config, "rules", "experience")
    if experience == "first_time":
        cfg = config_value(experience_cfg, "first_time")
        severity = str(config_value(cfg, "severity"))

        ramp_target = int(config_value(cfg, "ramp_months"))
        before_ramp = int(params.ramp_months or 0)
        after_ramp = max(before_ramp, ramp_target)
        params.ramp_months = after_ramp
        rules.append(
            AppliedRule(
                rule="first_time_ramp_months",
                label="首次开店：延长爬坡期",
                field="ramp_months",
                before=before_ramp,
                after=after_ramp,
                reason=(
                    f"首次开店缺少经营经验，建议按不少于 {ramp_target} 个月的爬坡期估算，"
                    "避免把开业首月就当成稳态月。"
                ),
                severity=severity,
                source=_rule_source("rules.experience.first_time.ramp_months"),
            )
        )

        ratio_target = float(config_value(cfg, "ramp_start_ratio"))
        before_ratio = float(params.ramp_start_ratio)
        after_ratio = min(before_ratio, ratio_target) if before_ratio > 0 else ratio_target
        params.ramp_start_ratio = after_ratio
        rules.append(
            AppliedRule(
                rule="first_time_ramp_start_ratio",
                label="首次开店：下调爬坡首月系数",
                field="ramp_start_ratio",
                before=before_ratio,
                after=after_ratio,
                reason=(
                    f"首次开店首月达成率通常偏低，建议爬坡首月系数不超过 {ratio_target}。"
                ),
                severity=severity,
                source=_rule_source("rules.experience.first_time.ramp_start_ratio"),
            )
        )

        advisory = float(config_value(cfg, "capture_rate_advisory_ratio"))
        rules.append(
            AppliedRule(
                rule="first_time_capture_advisory",
                label="首次开店：捕获率保守提示",
                field="capture_rate",
                before=None,
                after=advisory,
                reason=(
                    f"首次开店建议把位置指数→客流的捕获率按 {advisory} 的系数保守化看待；"
                    "本条仅作提示，不改变本次财务数字，如需生效请调整日客流/营收参数后重算。"
                ),
                severity=severity,
                source=_rule_source("rules.experience.first_time.capture_rate_advisory_ratio"),
            )
        )

        for text in config_value(cfg, "warnings"):
            warnings.append(str(text))
    elif experience == "experienced":
        severity = str(config_value(experience_cfg, "experienced", "severity"))
        rules.append(
            AppliedRule(
                rule="experienced_streamlined",
                label="有开店经验：精简解释",
                field="",
                before=None,
                after=None,
                reason=(
                    "有开店经验：沿用现有参数，不追加保守假设；报告精简解释文字，但保留完整明细与风险清单。"
                ),
                severity=severity,
                source=_rule_source("rules.experience.experienced"),
            )
        )
    elif experience is not None:
        warnings.append(
            f"未识别的经营经验取值：{experience!r}（可选 first_time / experienced），已跳过经验规则。"
        )


def _apply_involvement_rules(
    profile: UserProfile,
    params: CostParams,
    config: Mapping[str, Any],
    rules: list[AppliedRule],
    warnings: list[str],
) -> None:
    involvement = profile.involvement
    involvement_cfg = config_value(config, "rules", "involvement")
    if involvement == "full_time":
        cfg = config_value(involvement_cfg, "full_time")
        target = float(config_value(cfg, "monthly_manager_cost_target"))
        before = float(params.monthly_manager_cost or 0.0)
        params.monthly_manager_cost = target
        rules.append(
            AppliedRule(
                rule="full_time_no_manager_cost",
                label="全职在店：不计店长成本",
                field="monthly_manager_cost",
                before=before,
                after=target,
                reason=(
                    "本人全职在店，店长/管理工作由本人承担，店长成本按 0 计；"
                    "若参数中已填列店长成本，则归零处理。"
                ),
                severity=str(config_value(cfg, "severity")),
                source=_rule_source("rules.involvement.full_time.monthly_manager_cost_target"),
            )
        )
        if before > 0:
            warnings.append(
                f"全职在店：已把店长/管理成本从 {_money(before)} 元/月调整为 0 元/月（由本人承担）。"
            )
    elif involvement in ("part_time", "managed"):
        cfg = config_value(involvement_cfg, involvement)
        salary = float(config_value(cfg, "manager_monthly_salary"))
        ratio = float(config_value(cfg, "manager_cost_ratio"))
        target = round(salary * ratio, 2)
        before = float(params.monthly_manager_cost or 0.0)
        after = max(before, target)
        params.monthly_manager_cost = after
        label = (
            "兼职在店：计入管理成本"
            if involvement == "part_time"
            else "托管经营：计入店长/托管成本"
        )
        rules.append(
            AppliedRule(
                rule=f"{involvement}_manager_cost",
                label=label,
                field="monthly_manager_cost",
                before=before,
                after=after,
                reason=(
                    f"{'兼职在店需要请人代管' if involvement == 'part_time' else '托管经营需支付店长/托管费用'}："
                    f"按店长月薪参考 {_money(salary)} 元 × {ratio:.0%} 计管理成本 {_money(target)} 元/月；"
                    "若你已填列更高的实际成本，则沿用你填列的值。"
                ),
                severity=str(config_value(cfg, "severity")),
                source=_rule_source(f"rules.involvement.{involvement}"),
            )
        )
    elif involvement is not None:
        warnings.append(
            f"未识别的在店程度取值：{involvement!r}（可选 full_time / part_time / managed），已跳过在店程度规则。"
        )


def _apply_risk_preference_rules(
    profile: UserProfile,
    params: CostParams,
    config: Mapping[str, Any],
    rules: list[AppliedRule],
    warnings: list[str],
) -> None:
    risk_preference = profile.risk_preference
    risk_cfg = config_value(config, "rules", "risk_preference")
    if risk_preference == "conservative":
        cfg = config_value(risk_cfg, "conservative")
        severity = str(config_value(cfg, "severity"))

        before_traffic = float(params.pessimistic_traffic_multiplier)
        after_traffic = float(config_value(cfg, "pessimistic_traffic_multiplier"))
        params.pessimistic_traffic_multiplier = after_traffic
        rules.append(
            AppliedRule(
                rule="conservative_pessimistic_traffic",
                label="保守风险偏好：悲观情景客流更保守",
                field="pessimistic_traffic_multiplier",
                before=before_traffic,
                after=after_traffic,
                reason=(
                    f"保守风险偏好：悲观情景客流系数取 {after_traffic}，结论以悲观情景为锚。"
                ),
                severity=severity,
                source=_rule_source(
                    "rules.risk_preference.conservative.pessimistic_traffic_multiplier"
                ),
            )
        )

        before_material = float(params.pessimistic_material_delta)
        after_material = float(config_value(cfg, "pessimistic_material_delta"))
        params.pessimistic_material_delta = after_material
        rules.append(
            AppliedRule(
                rule="conservative_pessimistic_material",
                label="保守风险偏好：悲观情景食材率上浮更多",
                field="pessimistic_material_delta",
                before=before_material,
                after=after_material,
                reason=(
                    f"保守风险偏好：悲观情景食材成本率上浮 {after_material * 100:.0f} 个百分点（基准情景基础上）。"
                ),
                severity=severity,
                source=_rule_source(
                    "rules.risk_preference.conservative.pessimistic_material_delta"
                ),
            )
        )

        threshold = float(config_value(config, "risks", "payback_threshold_months", "conservative"))
        threshold_balanced = float(
            config_value(config, "risks", "payback_threshold_months", "balanced")
        )
        rules.append(
            AppliedRule(
                rule="conservative_payback_threshold",
                label="保守风险偏好：更严格的回本阈值",
                field="payback_threshold_months",
                before=threshold_balanced,
                after=threshold,
                reason=(
                    f"保守风险偏好：回本超过 {threshold:.0f} 个月即视为高风险阈值"
                    f"（均衡为 {threshold_balanced:.0f} 个月）；报告结论锚定悲观情景。"
                ),
                severity=severity,
                source=_rule_source("risks.payback_threshold_months.conservative"),
            )
        )

        for text in config_value(cfg, "warnings"):
            warnings.append(str(text))
    elif risk_preference in ("balanced", "aggressive"):
        cfg = config_value(risk_cfg, risk_preference)
        threshold = float(config_value(config, "risks", "payback_threshold_months", risk_preference))
        display = bool(config_value(cfg, "display_pessimistic"))
        label = (
            "均衡风险偏好：仍展示悲观情景"
            if risk_preference == "balanced"
            else "进取风险偏好：仍展示悲观情景"
        )
        rules.append(
            AppliedRule(
                rule=f"{risk_preference}_pessimistic_display",
                label=label,
                field="pessimistic_scenario_display",
                before=None,
                after=display,
                reason=(
                    f"无论风险偏好如何，报告都会展示悲观情景与最坏现金需求，避免只看乐观结果；"
                    f"回本风险阈值按 {threshold:.0f} 个月判断。"
                ),
                severity=str(config_value(cfg, "severity")),
                source=_rule_source(f"rules.risk_preference.{risk_preference}"),
            )
        )
    elif risk_preference is not None:
        warnings.append(
            f"未识别的风险偏好取值：{risk_preference!r}（可选 conservative / balanced / aggressive），已跳过风险偏好规则。"
        )


def apply_profile_rules(
    profile: UserProfile | Mapping[str, Any] | None,
    params: CostParams | Mapping[str, Any] | None,
    *,
    calc: Optional[CalcResult | Mapping[str, Any]] = None,
) -> ProfileRuleOutcome:
    """按画像调整参数（预算/经验/在店程度/风险偏好），返回调整后参数 + AppliedRule 列表。

    - 规则确定性、配置化（config/profile_rules.yaml）、带解释，不访问网络；
    - 不重新计算财务数字：``calc`` 仅用于读取初始投入以触发「超预算预警」；
    - 不修改入参 ``profile`` / ``params``；``params`` 兼容 CostParams 与同名字典。
    """
    prof = normalize_profile(profile)
    new_params = _as_new_params(params)
    calc_obj: Optional[CalcResult] = None
    if isinstance(calc, CalcResult):
        calc_obj = calc
    elif isinstance(calc, Mapping):
        calc_obj = CalcResult.from_dict(calc)
    config = load_profile_rules_config()

    rules: list[AppliedRule] = []
    warnings: list[str] = []

    _apply_budget_rules(prof, new_params, config, calc_obj, rules, warnings)
    _apply_experience_rules(prof, new_params, config, rules, warnings)
    _apply_involvement_rules(prof, new_params, config, rules, warnings)
    _apply_risk_preference_rules(prof, new_params, config, rules, warnings)

    return ProfileRuleOutcome(params=new_params, rules=rules, warnings=warnings)
