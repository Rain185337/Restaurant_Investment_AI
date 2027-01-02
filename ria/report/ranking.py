"""P2-1 多候选点位批量评估、门禁优先排序与帕累托最优前沿（纯函数，确定性）。

对应 ``docs/plans/P2_DECISION_UPGRADE_PLAN.md`` §3.1：

- 配置：``config/profile_rules.yaml::site_ranking``（按风险偏好配置四维权重，强校验
  每个偏好下 4 项权重之和 = 1.0 ± 1e-6；内部构成权重与评分映射同样来自配置，缺失用内置默认）。
- 四维评分（0~100 分，全部只消费既有 CalcResult / RevenueEstimate / RiskItem / 门禁 /
  逆向底线 / 蒙特卡洛 / 生命周期结果，不重算财务公式）：
  1. ``payback_speed``（回本效率）：相对风险偏好阈值 T 的比率，``100 × clamp(T / payback, 0, 1)``；
     不可回本（None/≤0）得 0；优先使用蒙特卡洛 ``payback_overall_p50``，无则回落静态回本。
  2. ``downside_safety``（下行安全垫）：首年亏损安全度（1 − first_year_loss_prob）、
     现金击穿安全度（1 − cash_crunch_prob）、客流安全边际、悲观情景是否为正的加权。
  3. ``location_fit``（位置匹配度）：客群匹配、时段对齐、竞争集聚、校准可信度加权；
     餐饮价格带错配扣分。
  4. ``capital_efficiency``（资金与租金弹性）：预算内程度（超支扣分）、年化 ROI、
     租金安全余量 ``(r_max − r_curr) / r_curr`` 线性映射。
- 排序（门禁优先字典序）：
  ``第一排序键``：门禁层级 ``green_conditional (0) < blue_verify_first (1) <
  amber_negotiate (2) < red_blocked (3)``（任何红线拦截点位永远排在无红线点位之后）；
  ``第二排序键``：同门禁层内风险偏好加权综合分降序；
  ``同分决胜``：first_year_loss_prob 升序 → payback_overall_p50 升序 → candidate_id 字典序。
- 帕累托前沿：三维目标 ``initial_investment 越小越好``、``first_year_loss_prob 越小越好``、
  ``monthly_net_profit 越大越好``；仅无红线点位可入选，且只被其他无红线点位支配；
  返回 ``is_pareto_optimal`` 与 ``dominated_by``。
- 合规：结果仅为条件式优先级参考，不替用户拍板；固定附带免责声明，不出现绝对化承诺词。
"""
from __future__ import annotations

from typing import Any, Mapping, Optional, Sequence

from ria.contracts import (
    CalcResult,
    CostParams,
    RangeValue,
    RevenueEstimate,
    RiaValidationError,
    RiskItem,
    UserProfile,
)
from ria.report.advice import soften_absolute_wording
from ria.report.config import load_profile_rules_config

__all__ = [
    "DEFAULT_SITE_RANKING_CONFIG",
    "GATE_ORDER_PRIORITY",
    "PREFERENCE_DEFAULT_PAYBACK_MONTHS",
    "score_candidate",
    "rank_candidates",
]

GATE_ORDER_PRIORITY: dict[str, int] = {
    "green_conditional": 0,
    "blue_verify_first": 1,
    "amber_negotiate": 2,
    "red_blocked": 3,
}
_GATE_LABELS = {
    "green_conditional": "🟢 条件式通过",
    "blue_verify_first": "🔵 前置核实",
    "amber_negotiate": "🟡 可谈判优化",
    "red_blocked": "🔴 红线拦截",
}
PREFERENCE_DEFAULT_PAYBACK_MONTHS = {
    "conservative": 24.0,
    "balanced": 36.0,
    "aggressive": 48.0,
}
DIMENSION_KEYS: tuple[str, ...] = (
    "payback_speed",
    "downside_safety",
    "location_fit",
    "capital_efficiency",
)

DEFAULT_SITE_RANKING_CONFIG: dict[str, Any] = {
    "weights": {
        "conservative": {
            "payback_speed": 0.20,
            "downside_safety": 0.45,
            "location_fit": 0.15,
            "capital_efficiency": 0.20,
        },
        "balanced": {
            "payback_speed": 0.30,
            "downside_safety": 0.30,
            "location_fit": 0.20,
            "capital_efficiency": 0.20,
        },
        "aggressive": {
            "payback_speed": 0.35,
            "downside_safety": 0.20,
            "location_fit": 0.20,
            "capital_efficiency": 0.25,
        },
    },
    "downside_safety_components": {
        "loss_prob_safety": 0.35,
        "cash_crunch_safety": 0.30,
        "safety_margin": 0.20,
        "pessimistic_positive": 0.15,
    },
    "capital_efficiency_components": {
        "budget_fit": 0.30,
        "annual_roi": 0.30,
        "rent_margin": 0.40,
    },
    "location_fit_components": {
        "audience": 0.30,
        "time_slot": 0.25,
        "competition": 0.25,
        "calibration": 0.20,
    },
    "scoring": {
        "roi_full_score_annual": 0.50,
        "rent_margin_low": -0.20,
        "rent_margin_high": 0.30,
        "safety_margin_low": -0.20,
        "safety_margin_high": 0.20,
        "price_tier_mismatch_penalty": 0.20,
        "calibration_scores": {
            "reference_store": 1.00,
            "field_audit": 1.00,
            "category_benchmark": 0.90,
            "peer_relative": 0.75,
            "district_relative": 0.70,
            "uncalibrated": 0.50,
        },
        "agglomeration_scores": {
            "healthy_cluster": 0.90,
            "sparse_unproven": 0.65,
            "crowded": 0.55,
            "oversaturated": 0.25,
        },
    },
    "batch": {"min_candidates": 2, "max_candidates": 10},
    "pareto": {"objectives": ["initial_investment", "first_year_loss_prob", "monthly_net_profit"]},
}


def _deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in base.items():
        if isinstance(value, Mapping):
            sub = override.get(key) if isinstance(override.get(key), Mapping) else {}
            out[key] = _deep_merge(value, sub)
        else:
            out[key] = value
    for key, value in override.items():
        if key in out and isinstance(out[key], Mapping) and isinstance(value, Mapping):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _resolve_config(config: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    """读取 site_ranking 配置（支持传完整 profile_rules 或仅 site_ranking 段）。"""
    if config is None:
        try:
            full = load_profile_rules_config()
        except Exception:
            full = {}
    else:
        full = dict(config)
    if isinstance(full.get("site_ranking"), Mapping):
        section = full.get("site_ranking")
    elif "weights" in full:
        section = full
    else:
        section = {}
    return _deep_merge(DEFAULT_SITE_RANKING_CONFIG, section or {})


def _as_float(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if num == num and num not in (float("inf"), float("-inf")) else None


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _linear_score(value: Optional[float], low: float, high: float, default: float = 0.0) -> float:
    """把 [low, high] 线性映射到 [0,1]（value 为 None 用 default）。"""
    if value is None:
        return default
    if abs(high - low) < 1e-12:
        return 1.0 if value >= high else 0.0
    return _clamp01((float(value) - low) / (high - low))


def _validate_weight_map(weights: Mapping[str, Any], label: str) -> dict[str, float]:
    if not isinstance(weights, Mapping):
        raise RiaValidationError(f"site_ranking 权重配置不合法（{label} 不是映射）")
    parsed: dict[str, float] = {}
    for key in DIMENSION_KEYS:
        num = _as_float(weights.get(key))
        if num is None or num < 0:
            raise RiaValidationError(
                f"site_ranking 权重配置不合法（{label}.{key} 需为非负有限数）"
            )
        parsed[key] = float(num)
    total = sum(parsed.values())
    if abs(total - 1.0) > 1e-6:
        raise RiaValidationError(
            f"site_ranking 权重之和需为 1.0（{label} 当前合计 {total:.6f}，允许误差 1e-6）"
        )
    return parsed


def _normalize_profile(profile: Any) -> UserProfile:
    if isinstance(profile, UserProfile):
        return profile
    if isinstance(profile, Mapping):
        try:
            return UserProfile.from_dict(profile)
        except Exception:
            return UserProfile()
    return UserProfile()


def _normalize_calc(calc: Any) -> CalcResult:
    if isinstance(calc, CalcResult):
        return calc
    if isinstance(calc, Mapping) and calc:
        try:
            return CalcResult.from_dict(calc)
        except Exception as exc:
            raise RiaValidationError(f"候选点测算结果无法解析：{exc}") from exc
    raise RiaValidationError("score_candidate 需要有效的 CalcResult（calc 不能为空）")


def _normalize_params(params: Any, calc: CalcResult) -> CostParams:
    if isinstance(params, CostParams):
        return params
    if isinstance(params, Mapping) and params:
        try:
            return CostParams.from_dict(params)
        except Exception:
            pass
    snap = calc.params_snapshot
    if isinstance(snap, Mapping) and snap:
        try:
            return CostParams.from_dict(snap)
        except Exception:
            pass
    return CostParams()


def _normalize_revenue(revenue: Any) -> Optional[RevenueEstimate]:
    if isinstance(revenue, RevenueEstimate):
        return revenue
    if isinstance(revenue, Mapping) and revenue:
        try:
            return RevenueEstimate.from_dict(revenue)
        except Exception:
            return None
    return None


def _payback_target(profile: UserProfile, config: Mapping[str, Any]) -> float:
    pref = str(profile.risk_preference or "balanced").strip().lower()
    if not isinstance(config.get("risks"), Mapping):
        pass
    else:
        try:
            raw = config.get("risks", {}).get("payback_threshold_months", {})
            if isinstance(raw, Mapping):
                val = _as_float(raw.get(pref) or raw.get("default"))
                if val is not None and val > 0:
                    return val
        except Exception:
            pass
    return PREFERENCE_DEFAULT_PAYBACK_MONTHS.get(pref, 36.0)


def _resolve_reverse(
    reverse_stress: Any,
    calc: CalcResult,
    params: CostParams,
    profile: UserProfile,
    revenue: Optional[RevenueEstimate],
    config: Optional[Mapping[str, Any]],
) -> Optional[Mapping[str, Any]]:
    if isinstance(reverse_stress, Mapping):
        return reverse_stress if reverse_stress else None
    try:
        from ria.report.reverse_stress import evaluate_reverse_stress

        full_cfg = config if isinstance(config, Mapping) and "risk_tiers" in config else None
        return evaluate_reverse_stress(
            calc, params, profile=profile, revenue=revenue, config=full_cfg
        )
    except Exception:
        return None


def _resolve_gate(
    gate: Any,
    risks: Any,
    config: Optional[Mapping[str, Any]],
) -> tuple[str, Optional[Mapping[str, Any]]]:
    if isinstance(gate, Mapping) and gate.get("gate_status"):
        status = str(gate.get("gate_status"))
        return (status if status in GATE_ORDER_PRIORITY else "blue_verify_first"), gate
    if risks is not None:
        try:
            from ria.report.risks import classify_risk_tiers

            items: list[Any] = []
            for item in risks or []:
                if isinstance(item, RiskItem):
                    items.append(item)
                elif isinstance(item, Mapping):
                    try:
                        items.append(RiskItem.from_dict(item))
                    except Exception:
                        continue
            full_cfg = config if isinstance(config, Mapping) and "risk_tiers" in config else None
            classified = classify_risk_tiers(items, config=full_cfg)
            return str(classified.get("gate_status") or "green_conditional"), classified
        except Exception:
            pass
    return "green_conditional", None


def _risk_list(risks: Any) -> list[Any]:
    if not risks:
        return []
    out: list[Any] = []
    for item in risks:
        if isinstance(item, RiskItem):
            out.append(item)
        elif isinstance(item, Mapping):
            out.append(item)
    return out


def score_candidate(
    site: Any = None,
    label: str = "",
    profile: Any = None,
    params: Any = None,
    revenue: Any = None,
    calc: Any = None,
    risks: Any = None,
    gate: Any = None,
    reverse_stress: Any = None,
    monte_carlo: Any = None,
    lifecycle: Any = None,
    candidate_id: Optional[str] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """对单个候选点计算 0~100 综合分、四维细分分、扣分项与核心谈判筹码。"""
    full_cfg = config if isinstance(config, Mapping) else None
    ranking_cfg = _resolve_config(full_cfg)
    prof = _normalize_profile(profile)
    pref_raw = str(prof.risk_preference or "balanced").strip().lower()
    pref = pref_raw if pref_raw in ("conservative", "balanced", "aggressive") else "balanced"
    weights = _validate_weight_map(
        ranking_cfg["weights"].get(pref, DEFAULT_SITE_RANKING_CONFIG["weights"][pref]),
        pref,
    )
    calc_obj = _normalize_calc(calc)
    params_obj = _normalize_params(params, calc_obj)
    rev_obj = _normalize_revenue(revenue)
    rev_extra = rev_obj.extra if rev_obj is not None and isinstance(rev_obj.extra, Mapping) else {}
    mc = monte_carlo if isinstance(monte_carlo, Mapping) else None
    rev_info = _resolve_reverse(reverse_stress, calc_obj, params_obj, prof, rev_obj, full_cfg)
    gate_status, gate_info = _resolve_gate(gate, risks, full_cfg)
    risk_items = _risk_list(risks)

    site_name = ""
    if site is not None:
        if isinstance(site, Mapping):
            site_name = str(site.get("name") or "")
        else:
            site_name = str(getattr(site, "name", "") or "")
    if not site_name and rev_obj is not None:
        site_name = str(rev_obj.site_name or "")
    if not site_name:
        site_name = str(prof.business_district or "")
    label_text = str(label or site_name or candidate_id or "候选点位")
    cid = str(candidate_id or "").strip() or str(
        site.get("id") if isinstance(site, Mapping) else getattr(site, "id", "")
    ) or label_text

    initial_investment = float(calc_obj.total_initial_investment or 0.0)
    monthly_net_profit = float(calc_obj.monthly_net_profit or 0.0)
    annual_roi = calc_obj.annual_roi
    if annual_roi is None and calc_obj.monthly_roi is not None:
        annual_roi = float(calc_obj.monthly_roi) * 12.0
    annual_roi_val = _as_float(annual_roi)

    # ---- 指标取值（只读已有结果，不重算财务）----
    payback_value: Optional[float] = None
    loss_prob: float
    crunch_prob: float
    mc_available = bool(mc and mc.get("n_trials"))
    if mc_available:
        # 若蒙特卡洛明确给出全样本无条件分位键（含显式 None，表示 ≥50% 不可回本），
        # 严格采用该值，不回退到仅可回本子样本 payback_p50 或静态回本（防幸存者偏差）。
        if "payback_overall_p50" in mc:
            payback_value = _as_float(mc.get("payback_overall_p50"))
        else:
            payback_value = _as_float(mc.get("payback_p50"))
        lp = _as_float(mc.get("first_year_loss_prob"))
        cp = _as_float(mc.get("cash_crunch_prob"))
        loss_prob = _clamp01(lp if lp is not None else (0.0 if monthly_net_profit > 0 else 1.0))
        crunch_prob = _clamp01(
            cp
            if cp is not None
            else (0.0 if monthly_net_profit > 0 else 1.0)
        )
    else:
        payback_value = _as_float(calc_obj.payback_months)
        if payback_value is None:
            payback_value = _as_float(calc_obj.cumulative_payback_month)
        loss_prob = 0.0 if monthly_net_profit > 0 else 1.0
        stress_cf = None
        if isinstance(rev_info, Mapping):
            stress_cf = _as_float(rev_info.get("stress_monthly_net_cashflow"))
        if monthly_net_profit <= 0:
            crunch_prob = 1.0
        elif stress_cf is not None and stress_cf < 0:
            crunch_prob = 0.5
        else:
            crunch_prob = 0.0
    max_affordable_rent = (
        _as_float(rev_info.get("max_affordable_rent")) if isinstance(rev_info, Mapping) else None
    )
    safety_margin_pct = (
        _as_float(rev_info.get("safety_margin_pct")) if isinstance(rev_info, Mapping) else None
    )
    rent_item = calc_obj.monthly_item("rent")
    monthly_rent = (
        float(rent_item.amount)
        if rent_item is not None
        else float(params_obj.monthly_rent or 0.0)
    )
    rent_margin: Optional[float] = None
    if max_affordable_rent is not None and monthly_rent > 0:
        rent_margin = (max_affordable_rent - monthly_rent) / monthly_rent
    checklist_value = (
        float(rev_info.get("required_daily_customers"))
        if isinstance(rev_info, Mapping) and rev_info.get("required_daily_customers") is not None
        else None
    )
    current_daily = (
        float(rev_obj.daily_customers.base)
        if rev_obj is not None
        else float(params_obj.daily_customers or 0.0)
    )
    pessimistic = calc_obj.get_scenario("pessimistic")
    pess_profit = (
        float(pessimistic.monthly_net_profit)
        if pessimistic is not None
        else monthly_net_profit
    )

    scoring_cfg = ranking_cfg["scoring"]
    # ---- 1) 回本效率 ----
    target_months = _payback_target(prof, full_cfg or {})
    if payback_value is None or payback_value < 0:
        payback_score01 = 0.0
        payback_raw_note = "不可回本"
    elif payback_value == 0:
        payback_score01 = 1.0
        payback_raw_note = "无需初始投入（0 个月即时回本）"
    else:
        payback_score01 = _clamp01(target_months / float(payback_value))
        payback_raw_note = f"回本 {float(payback_value):.2f} 个月 vs 目标 {target_months:.0f} 个月"

    # ---- 2) 下行安全垫 ----
    safety_comps_cfg = ranking_cfg["downside_safety_components"]
    margin_low = float(scoring_cfg.get("safety_margin_low", -0.20))
    margin_high = float(scoring_cfg.get("safety_margin_high", 0.20))
    safety_components = {
        "loss_prob_safety": _clamp01(1.0 - loss_prob),
        "cash_crunch_safety": _clamp01(1.0 - crunch_prob),
        "safety_margin": _linear_score(safety_margin_pct, margin_low, margin_high, default=0.5),
        "pessimistic_positive": 1.0 if pess_profit > 0 else 0.0,
    }
    downside_score01 = sum(
        float(safety_comps_cfg.get(k, 0.0)) * v for k, v in safety_components.items()
    )

    # ---- 3) 位置匹配度 ----
    loc_comps_cfg = ranking_cfg["location_fit_components"]
    aud = rev_extra.get("audience_fit") if isinstance(rev_extra, Mapping) else None
    aud_score = _as_float(aud.get("score")) if isinstance(aud, Mapping) else None
    ts = rev_extra.get("time_slot_fit") if isinstance(rev_extra, Mapping) else None
    if isinstance(ts, Mapping) and ts.get("status") == "ok":
        ts_score = _as_float(ts.get("alignment_ratio"))
        if ts_score is None:
            ts_score = 0.7
        if str(ts.get("mismatch_level") or "") == "high":
            ts_score = min(float(ts_score), 0.40)
        elif str(ts.get("mismatch_level") or "") == "medium":
            ts_score = min(float(ts_score), 0.60)
    else:
        ts_score = 0.70 if isinstance(ts, Mapping) else None
    ca = rev_extra.get("competition_analysis") if isinstance(rev_extra, Mapping) else None
    calibr = str(rev_obj.calibration if rev_obj is not None else "uncalibrated")
    calib_scores = scoring_cfg.get("calibration_scores") or {}
    calib_score = _as_float(calib_scores.get(calibr))
    if calib_score is None:
        calib_score = 0.50
    aggl_scores = scoring_cfg.get("agglomeration_scores") or {}
    stage = str(ca.get("agglomeration_stage") or "") if isinstance(ca, Mapping) else ""
    comp_score = _as_float(aggl_scores.get(stage))
    if comp_score is None:
        comp_score = 0.60 if isinstance(ca, Mapping) else None
    loc_components = {
        "audience": _clamp01(aud_score if aud_score is not None else 0.70),
        "time_slot": _clamp01(ts_score if ts_score is not None else 0.70),
        "competition": _clamp01(comp_score if comp_score is not None else 0.60),
        "calibration": _clamp01(calib_score),
    }
    location_score01 = sum(
        float(loc_comps_cfg.get(k, 0.0)) * v for k, v in loc_components.items()
    )
    price_fit = rev_extra.get("price_tier_fit") if isinstance(rev_extra, Mapping) else None
    price_mismatch = bool(isinstance(price_fit, Mapping) and price_fit.get("mismatch"))
    if price_mismatch:
        penalty = _as_float(scoring_cfg.get("price_tier_mismatch_penalty")) or 0.20
        location_score01 = _clamp01(location_score01 - penalty)

    # ---- 4) 资金与租金弹性 ----
    cap_comps_cfg = ranking_cfg["capital_efficiency_components"]
    budget = _as_float(params_obj.budget)
    if budget is None:
        budget = _as_float(prof.budget)
    if budget is not None and budget > 0:
        over_ratio = max(0.0, (initial_investment - budget) / budget)
        budget_fit = _clamp01(1.0 - over_ratio)
    else:
        budget_fit = 0.70
    roi_full = _as_float(scoring_cfg.get("roi_full_score_annual")) or 0.50
    roi_score = (
        _clamp01(float(annual_roi_val) / roi_full)
        if annual_roi_val is not None and roi_full > 0
        else 0.0
    )
    rent_low = float(scoring_cfg.get("rent_margin_low", -0.20))
    rent_high = float(scoring_cfg.get("rent_margin_high", 0.30))
    rent_score = _linear_score(rent_margin, rent_low, rent_high, default=0.0)
    cap_components = {
        "budget_fit": budget_fit,
        "annual_roi": roi_score,
        "rent_margin": rent_score,
    }
    capital_score01 = sum(
        float(cap_comps_cfg.get(k, 0.0)) * v for k, v in cap_components.items()
    )

    dim_fractions = {
        "payback_speed": _clamp01(payback_score01),
        "downside_safety": _clamp01(downside_score01),
        "location_fit": _clamp01(location_score01),
        "capital_efficiency": _clamp01(capital_score01),
    }
    dimensions = {k: round(v * 100.0, 2) for k, v in dim_fractions.items()}
    contributions = {
        k: round(weights[k] * dimensions[k], 4) for k in DIMENSION_KEYS
    }
    total_score = round(sum(contributions.values()), 2)

    # ---- 扣分项与谈判筹码 ----
    deductions: list[str] = []
    if payback_value is None or payback_value < 0:
        deductions.append(f"回本效率：{payback_raw_note}，该项得 0 分")
    elif payback_score01 < 0.999:
        deductions.append(
            f"回本效率：{payback_raw_note}（得分 {dimensions['payback_speed']:.1f}/100）"
        )
    if loss_prob > 0.25:
        deductions.append(
            f"下行安全垫：蒙特卡洛首年亏损概率 {loss_prob:.1%}（目标 < 25%）"
        )
    if crunch_prob > 0.30:
        deductions.append(
            f"下行安全垫：首年流动资金击穿概率 {crunch_prob:.1%}（目标 < 30%）"
        )
    if safety_margin_pct is not None and safety_margin_pct < 0:
        deductions.append(f"下行安全垫：客流安全边际为负（{safety_margin_pct * 100:+.1f}%）")
    if pess_profit <= 0:
        deductions.append("下行安全垫：悲观情景月净利为负")
    if calib_score <= 0.50:
        deductions.append(f"位置匹配度：校准可信度低（{calibr or 'uncalibrated'}）")
    if price_mismatch:
        deductions.append("位置匹配度：餐饮价格带与客单价存在错配嫌疑（扣分）")
    if budget is not None and initial_investment > budget:
        deductions.append(
            f"资金弹性：初始投入超预算 {initial_investment - budget:,.0f} 元"
        )
    if annual_roi_val is not None and annual_roi_val < 0:
        deductions.append(f"资金弹性：年化 ROI 为负（{annual_roi_val * 100:.1f}%）")
    if rent_margin is not None and rent_margin < 0:
        deductions.append(f"资金弹性：当前月租金高于最高可承受月租金（缺口 {abs(rent_margin) * 100:.1f}%）")

    talking_points: list[str] = []
    if isinstance(rev_info, Mapping):
        gap = _as_float(rev_info.get("rent_gap"))
        cut_pct = _as_float(rev_info.get("rent_cut_pct"))
        if gap is not None and gap > 0:
            cut_text = f"，约 {cut_pct * 100:.0f}%" if cut_pct is not None else ""
            talking_points.append(
                f"租金谈判：月租金需下调约 {gap:,.0f} 元/月{cut_text}"
                + (
                    f"（最高可承受 {max_affordable_rent:,.0f} 元/月）"
                    if max_affordable_rent is not None
                    else ""
                )
            )
        elif max_affordable_rent is not None and monthly_rent > 0:
            headroom = max_affordable_rent - monthly_rent
            talking_points.append(
                f"租金安全余量：当前租金 {monthly_rent:,.0f} 元/月，最高可承受 "
                f"{max_affordable_rent:,.0f} 元/月（余量约 {headroom:,.0f} 元/月，"
                f"{headroom / monthly_rent * 100:.0f}%）"
            )
        req_cust = _as_float(rev_info.get("required_daily_customers"))
        if req_cust is not None and rev_obj is not None:
            if current_daily < req_cust:
                talking_points.append(
                    f"客流目标：目标回本需日客流 ≥ {req_cust:,.1f} 人/日，当前预估中位 "
                    f"{current_daily:,.1f} 人/日，缺口 {req_cust - current_daily:,.1f} 人/日（或降租/降投入）"
                )
        if stress_cf := _as_float(rev_info.get("stress_monthly_net_cashflow")):
            if stress_cf < 0:
                talking_points.append(
                    f"现金缓冲：压力情景月净现金流 {stress_cf:,.0f} 元，需预留流动资金/备用资金"
                )
    if loss_prob > 0.25:
        talking_points.append(
            f"概率风险：首年亏损概率约 {loss_prob:.1%}，需预留现金缓冲并复核成本与客流假设"
        )
    if calib_score < 0.90:
        talking_points.append(
            f"数据核实：当前校准方式为 {calibr or 'uncalibrated'}，建议补参考店/实地踩点后再排序确认"
        )

    # 生命周期契约信息（可选）
    lifecycle_info = lifecycle if isinstance(lifecycle, Mapping) and lifecycle.get("enabled") else None
    if lifecycle_info is not None:
        if lifecycle_info.get("lease_coverage_ratio") is not None:
            talking_points.append(
                f"租约谈判：租期覆盖比 {float(lifecycle_info.get('lease_coverage_ratio')):.2f}"
                f"（租期 {lifecycle_info.get('lease_term_months')} 个月）"
            )

    result: dict[str, Any] = {
        "candidate_id": cid,
        "label": label_text,
        "site_name": site_name,
        "risk_preference": pref,
        "gate_status": gate_status,
        "gate_label": _GATE_LABELS.get(gate_status, gate_status),
        "gate_priority": GATE_ORDER_PRIORITY.get(gate_status, 1),
        "is_red_blocked": gate_status == "red_blocked",
        "score": total_score,
        "dimensions": dimensions,
        "weights": weights,
        "dimension_contributions": contributions,
        "components": {
            "payback_score": round(payback_score01, 4),
            "downside_safety": {k: round(v, 4) for k, v in safety_components.items()},
            "location_fit": {k: round(v, 4) for k, v in loc_components.items()},
            "capital_efficiency": {k: round(v, 4) for k, v in cap_components.items()},
        },
        "deductions": deductions,
        "talking_points": talking_points,
        "initial_investment": round(initial_investment, 2),
        "monthly_net_profit": round(monthly_net_profit, 2),
        "payback_overall_p50": round(payback_value, 4) if payback_value is not None else None,
        "first_year_loss_prob": round(loss_prob, 6),
        "cash_crunch_prob": round(crunch_prob, 6),
        "safety_margin_pct": round(safety_margin_pct, 4) if safety_margin_pct is not None else None,
        "annual_roi": round(annual_roi_val, 6) if annual_roi_val is not None else None,
        "monthly_rent": round(monthly_rent, 2),
        "max_affordable_rent": (
            round(max_affordable_rent, 2) if max_affordable_rent is not None else None
        ),
        "rent_margin": round(rent_margin, 6) if rent_margin is not None else None,
        "calibration": calibr,
        "risk_codes": [
            str(r.code) if isinstance(r, RiskItem) else str(r.get("code") if isinstance(r, Mapping) else "")
            for r in risk_items
        ],
        "high_risk_count": sum(
            1
            for r in risk_items
            if (r.severity if isinstance(r, RiskItem) else str(r.get("severity") or "")) == "high"
        ),
        "monte_carlo_available": mc_available,
        "has_lifecycle": lifecycle_info is not None,
    }
    # 统一软化可能来自外部的文本
    result["deductions"] = [soften_absolute_wording(x) for x in result["deductions"]]
    result["talking_points"] = [soften_absolute_wording(x) for x in result["talking_points"]]
    result["label"] = soften_absolute_wording(result["label"])
    return result


def _dominates(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """a 是否在三维目标上严格支配 b（初始投入越少越好、亏损概率越低越好、月净利越高越好）。"""
    ai, bi = float(a.get("initial_investment") or 0.0), float(b.get("initial_investment") or 0.0)
    al, bl = (
        float(a.get("first_year_loss_prob") or 0.0),
        float(b.get("first_year_loss_prob") or 0.0),
    )
    ap, bp = (
        float(a.get("monthly_net_profit") or 0.0),
        float(b.get("monthly_net_profit") or 0.0),
    )
    tol = 1e-9
    not_worse = ai <= bi + tol and al <= bl + tol and ap >= bp - tol
    strictly_better = ai < bi - tol or al < bl - tol or ap > bp + tol
    return bool(not_worse and strictly_better)


def _metric_defaults_for_prescore(item: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(item)
    out.setdefault("candidate_id", str(item.get("candidate_id") or item.get("label") or "candidate"))
    out.setdefault("label", str(item.get("label") or out["candidate_id"]))
    out.setdefault("gate_status", "green_conditional")
    out.setdefault("gate_priority", GATE_ORDER_PRIORITY.get(str(out["gate_status"]), 1))
    out.setdefault("is_red_blocked", out["gate_status"] == "red_blocked")
    out.setdefault("score", 0.0)
    out.setdefault("dimensions", {})
    out.setdefault("initial_investment", 0.0)
    out.setdefault("monthly_net_profit", 0.0)
    out.setdefault("first_year_loss_prob", 0.0)
    out.setdefault("payback_overall_p50", None)
    return out


def rank_candidates(
    candidates: Sequence[Any],
    profile: Any = None,
    *,
    config: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """多候选点综合排序：门禁优先字典序 + 风险偏好加权分 + 帕累托有效前沿。"""
    full_cfg = config if isinstance(config, Mapping) else None
    ranking_cfg = _resolve_config(full_cfg)
    if candidates is None:
        candidates = []
    if isinstance(candidates, (str, bytes, Mapping)) or not isinstance(candidates, Sequence):
        raise RiaValidationError("candidates 需为候选点列表")
    prof = _normalize_profile(profile)
    pref_raw = str(prof.risk_preference or "balanced").strip().lower()
    pref = pref_raw if pref_raw in ("conservative", "balanced", "aggressive") else "balanced"
    weights = _validate_weight_map(
        ranking_cfg["weights"].get(pref, DEFAULT_SITE_RANKING_CONFIG["weights"][pref]),
        pref,
    )

    scored: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, raw in enumerate(candidates):
        if not isinstance(raw, Mapping):
            raise RiaValidationError(
                f"第 {idx + 1} 个候选点需为映射（包含 calc/revenue/risks 等字段）"
            )
        if "score" in raw and "dimensions" in raw and "gate_status" in raw:
            cand = _metric_defaults_for_prescore(raw)
        else:
            fields = {
                k: raw.get(k)
                for k in (
                    "site",
                    "label",
                    "profile",
                    "params",
                    "revenue",
                    "calc",
                    "risks",
                    "gate",
                    "reverse_stress",
                    "monte_carlo",
                    "lifecycle",
                    "candidate_id",
                )
                if k in raw
            }
            if fields.get("profile") is None and profile is not None:
                fields["profile"] = profile
            if fields.get("candidate_id") is None:
                fields["candidate_id"] = raw.get("candidate_id") or raw.get("label") or f"cand-{idx + 1}"
            cand = score_candidate(config=full_cfg, **fields)
        cid = str(cand.get("candidate_id") or "").strip()
        if not cid:
            raise RiaValidationError("候选点缺少 candidate_id")
        if cid in seen:
            raise RiaValidationError(f"候选点 candidate_id 重复：{cid}")
        seen.add(cid)
        gate_status = str(cand.get("gate_status") or "blue_verify_first")
        if gate_status not in GATE_ORDER_PRIORITY:
            gate_status = "blue_verify_first"
        cand["gate_status"] = gate_status
        cand["gate_priority"] = GATE_ORDER_PRIORITY[gate_status]
        cand["is_red_blocked"] = gate_status == "red_blocked"
        cand["score"] = round(float(cand.get("score") or 0.0), 2)
        scored.append(cand)

    # ---- 帕累托前沿（只考虑无红线点位；红线点位不进入前沿）----
    non_red = [c for c in scored if not c.get("is_red_blocked")]
    for cand in scored:
        dominated_by: list[str] = []
        if not cand.get("is_red_blocked"):
            for other in non_red:
                if other is cand or other.get("candidate_id") == cand.get("candidate_id"):
                    continue
                if _dominates(other, cand):
                    dominated_by.append(str(other.get("candidate_id")))
        else:
            # 红线点位仅记录来自无红线点位的支配者，便于解释；自身永不进入前沿
            for other in non_red:
                if _dominates(other, cand):
                    dominated_by.append(str(other.get("candidate_id")))
        dominated_by = sorted(set(dominated_by))
        cand["dominated_by"] = dominated_by
        cand["is_pareto_optimal"] = bool(
            not cand.get("is_red_blocked") and len(dominated_by) == 0
        )
        cand["pareto_optimal"] = cand["is_pareto_optimal"]

    # ---- 门禁优先字典序排序 ----
    def _sort_key(c: Mapping[str, Any]) -> tuple[Any, ...]:
        pb = c.get("payback_overall_p50")
        pb_key = float(pb) if isinstance(pb, (int, float)) and not isinstance(pb, bool) else float("inf")
        score = -float(c.get("score") or 0.0)
        loss = float(c.get("first_year_loss_prob") or 0.0)
        return (
            GATE_ORDER_PRIORITY.get(str(c.get("gate_status")), 3),
            score,
            loss,
            pb_key,
            str(c.get("candidate_id")),
        )

    ranked = sorted(scored, key=_sort_key)
    for idx, cand in enumerate(ranked, start=1):
        cand["rank"] = idx
    frontier = [c for c in ranked if c.get("is_pareto_optimal")]
    frontier_ids = [str(c.get("candidate_id")) for c in frontier]

    field_priority: list[dict[str, Any]] = []
    for cand in ranked:
        if cand.get("is_red_blocked"):
            continue
        calib = str(cand.get("calibration") or "")
        field_priority.append(
            {
                "priority": len(field_priority) + 1,
                "candidate_id": cand.get("candidate_id"),
                "label": cand.get("label"),
                "rank": cand.get("rank"),
                "gate_status": cand.get("gate_status"),
                "calibration": calib,
                "needs_field_audit": calib not in ("reference_store", "field_audit"),
                "reason": (
                    f"综合分 {float(cand.get('score') or 0):.1f} · {cand.get('gate_label')}"
                    + (" · 需补实地踩点/参考店核实" if calib not in ("reference_store", "field_audit") else " · 校准来源较可靠")
                ),
            }
        )

    counts: dict[str, int] = {status: 0 for status in GATE_ORDER_PRIORITY}
    for cand in ranked:
        counts[cand["gate_status"]] = counts.get(cand["gate_status"], 0) + 1
    counts["total"] = len(ranked)
    counts["pareto_optimal"] = len(frontier)
    counts["red_blocked"] = counts.get("red_blocked", 0)

    return {
        "risk_preference": pref,
        "weights": weights,
        "weights_validated": True,
        "gate_order": [
            "green_conditional",
            "blue_verify_first",
            "amber_negotiate",
            "red_blocked",
        ],
        "downside_safety_components": ranking_cfg["downside_safety_components"],
        "capital_efficiency_components": ranking_cfg["capital_efficiency_components"],
        "location_fit_components": ranking_cfg["location_fit_components"],
        "scoring": ranking_cfg["scoring"],
        "ranking": ranked,
        "candidates": ranked,
        "pareto_frontier": frontier_ids,
        "pareto_frontier_candidates": frontier,
        "field_audit_priority": field_priority,
        "negotiation_points": [
            {"candidate_id": c.get("candidate_id"), "label": c.get("label"), "talking_points": c.get("talking_points") or []}
            for c in ranked
            if c.get("talking_points")
        ],
        "counts": counts,
        "disclaimer": (
            "排序与帕累托前沿仅给条件式优先级与核实/谈判筹码参考，不构成投资建议，"
            "也不替用户作出决策；指数为相对指数（不是人数、非实时），请完成核实清单与实地踩点后再决策。"
        ),
        "note": (
            "排序规则：门禁优先字典序（红线拦截点位永远排在无红线点位之后），"
            "同门禁层按风险偏好加权综合分降序，同分按首年亏损概率、回本周期、candidate_id 稳定决胜。"
        ),
    }
