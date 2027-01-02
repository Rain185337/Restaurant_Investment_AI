"""P1-2 纯标准库确定性蒙特卡洛模拟（不引入 numpy/scipy，固定种子 100% 可复现）。

对应 ``docs/plans/P1_DECISION_UPGRADE_PLAN.md`` §3.2：

- 随机变量（默认值全部配置在 ``config/profile_rules.yaml::monte_carlo``）：
  - 日客流 Q：``triangular(low, high, mode=base)``（来自 ``RevenueEstimate.daily_customers``；
    无营收预估时按参数基准 × [0.75, 1.0, 1.25]）；
  - 客单价 P：``triangular(low, high, mode=base)``（来自 ``average_order_value``；无则基准 × [0.90, 1.0, 1.10]）；
  - 食材成本率：``triangular(base − 0.03, base + 0.04, mode=base)``（截断 [0.05, 0.90]），
    与客流负向微耦合（低客流期损耗率上浮，默认最多 +0.02）；
  - 初始投入超支系数 κ：``triangular(1.00, 1.18, mode=1.05)``（可关闭为 1.0）；
  - 外卖占比（双渠道启用时）：围绕基准 ±8pp 的三角扰动（夹紧 [0, 1]）；
- 单次试验复用与 ``ria.calc.engine`` 一致的 P&L/固定成本/变动成本率/爬坡/可选淡旺季口径；
- 输出（JSON 可序列化，供 ``ReportData.meta["monte_carlo"]`` 与 UI 分布图）：
  - ``profit_p10/p50/p90``、``monthly_loss_prob``；
  - 首年（12 个月含爬坡/可选淡旺季）``first_year_profit_p10/p50/p90``、``first_year_loss_prob``；
  - 回本周期分位 ``payback_p10/p50/p90``、``unrecoverable_prob``、``payback_within_threshold_prob``；
  - 现金流安全垫 ``cash_crunch_prob``（首年最大经营现金缺口 > 流动资金的概率）；
  - ``histogram`` / ``histograms``（分箱直方图数据，UI 不写统计计算）。
- 固定种子（默认 20270102）下同输入逐位复现；2,000 次模拟目标耗时 < 80ms（上限 150ms）。
- 口径提示：模拟概率基于所设输入分布假设，不代表真实发生概率，不构成投资建议。
"""
from __future__ import annotations

import math
import random
from typing import Any, Mapping, Optional, Sequence

from ria.contracts import (
    Assumption,
    CalcResult,
    CostParams,
    RiaValidationError,
    SourceRef,
    UserProfile,
)

__all__ = [
    "DEFAULT_MONTE_CARLO_CONFIG",
    "run_monte_carlo",
    "sample_quantile",
]

DEFAULT_MONTE_CARLO_CONFIG: dict[str, Any] = {
    "enabled_default": True,
    "n_trials": 2000,
    "seed": 20270102,
    "n_trials_min": 500,
    "n_trials_max": 10000,
    "payback_horizon_months": 600,
    "threshold_months_default": 36,
    "variables": {
        "daily_customers": {"low_factor": 0.75, "high_factor": 1.25},
        "average_order_value": {"low_factor": 0.90, "high_factor": 1.10},
        "material_cost_ratio": {
            "low_delta": -0.03,
            "high_delta": 0.04,
            "clamp_low": 0.05,
            "clamp_high": 0.90,
            "low_traffic_material_delta": 0.02,
        },
        "initial_investment": {
            "enabled": True,
            "low_factor": 1.00,
            "high_factor": 1.18,
            "mode_factor": 1.05,
        },
        "delivery_share": {"min_delta": 0.08, "max_delta": 0.08},
    },
    "histograms": {"bins": 10},
}


def _as_float(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        num = float(value)
    elif isinstance(value, str):
        try:
            num = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return num if math.isfinite(num) else None


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) != 0.0
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on", "y", "是", "开启")
    return False


def _cfg_num(value: Any, default: float) -> float:
    num = _as_float(value)
    return default if num is None else num


def _deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in base.items():
        if isinstance(value, Mapping):
            out[key] = _deep_merge(value, override.get(key) if isinstance(override.get(key), Mapping) else {})
        else:
            out[key] = value
    for key, value in override.items():
        if key in out and isinstance(out[key], Mapping) and isinstance(value, Mapping):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _resolve_config(config: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    if config is None:
        try:
            from ria.report.config import load_profile_rules_config

            config = load_profile_rules_config()
        except Exception:
            config = {}
    raw = config.get("monte_carlo") if isinstance(config, Mapping) else None
    merged = _deep_merge(DEFAULT_MONTE_CARLO_CONFIG, raw if isinstance(raw, Mapping) else {})
    return merged


def _percentile(sorted_values: Sequence[float], q: float) -> Optional[float]:
    """线性插值分位数（输入需已升序；空列表返回 None）。"""
    n = len(sorted_values)
    if n == 0:
        return None
    if n == 1:
        return float(sorted_values[0])
    q_clamped = max(0.0, min(1.0, float(q)))
    pos = q_clamped * (n - 1)
    lower = int(math.floor(pos))
    upper = min(n - 1, lower + 1)
    frac = pos - lower
    lo_val = float(sorted_values[lower])
    hi_val = float(sorted_values[upper])
    if frac == 0.0 or lower == upper:
        return lo_val
    if not math.isfinite(lo_val) or not math.isfinite(hi_val):
        return float("inf")
    return lo_val * (1.0 - frac) + hi_val * frac


def sample_quantile(values: Sequence[float], q: float) -> Optional[float]:
    """对外辅助：对任意样本列表求分位数（不修改入参）。"""
    if not values:
        return None
    return _percentile(sorted(float(v) for v in values), q)


def _histogram(values: Sequence[float], bins: int = 10) -> list[dict[str, Any]]:
    """生成直方图分箱数据（bin_start/bin_end/count/ratio）。"""
    n = len(values)
    if n == 0:
        return []
    bins = max(1, int(bins))
    lo = min(values)
    hi = max(values)
    if abs(hi - lo) < 1e-9:
        width = max(1.0, abs(lo) * 0.05)
        lo -= width / 2.0
        hi += width / 2.0
    width = (hi - lo) / bins
    counts = [0] * bins
    for v in values:
        idx = int((v - lo) / width) if width > 0 else 0
        if idx >= bins:
            idx = bins - 1
        if idx < 0:
            idx = 0
        counts[idx] += 1
    out: list[dict[str, Any]] = []
    for i, count in enumerate(counts):
        start = lo + i * width
        end = start + width
        out.append(
            {
                "bin_start": round(start, 2),
                "bin_end": round(end, 2),
                "count": int(count),
                "ratio": round(count / n, 4),
            }
        )
    return out


def _resolve_params(
    params: Optional[CostParams | Mapping[str, Any]], calc: CalcResult
) -> CostParams:
    if isinstance(params, CostParams):
        return params
    if isinstance(params, Mapping) and params:
        return CostParams.from_dict(params)
    if isinstance(calc.params_snapshot, Mapping) and calc.params_snapshot:
        return CostParams.from_dict(calc.params_snapshot)
    return CostParams()


def _resolve_threshold(
    profile: Optional[UserProfile], config: Mapping[str, Any]
) -> float:
    pref = getattr(profile, "risk_preference", None) if profile is not None else None
    try:
        from ria.report.config import payback_threshold_months

        return float(payback_threshold_months(pref, config))
    except Exception:
        table = cfg_threshold_table(config)
        if pref and pref in table:
            return float(table[pref])
        return float(table.get("default", 36.0))


def cfg_threshold_table(config: Mapping[str, Any]) -> dict[str, Any]:
    """从配置读取回本阈值表（缺失时回落默认 36 月）。"""
    try:
        risks = config.get("risks") if isinstance(config, Mapping) else None
        table = risks.get("payback_threshold_months") if isinstance(risks, Mapping) else None
        if isinstance(table, Mapping) and table:
            return dict(table)
    except Exception:
        pass
    return {"default": 36.0}


def _seasonality_for_mc(
    params: CostParams,
    config: Mapping[str, Any],
    *,
    seasonality_curve: Optional[Sequence[float]],
    opening_month: Optional[int],
    category_key: Optional[str],
) -> tuple[Optional[list[float]], int]:
    extras = params.extras if isinstance(params.extras, Mapping) else {}
    season_cfg = extras.get("seasonality") if isinstance(extras.get("seasonality"), Mapping) else {}
    raw_enabled = season_cfg.get("enabled") if season_cfg else None
    if seasonality_curve is not None or opening_month is not None:
        enabled = True
    elif raw_enabled is not None:
        enabled = _as_bool(raw_enabled)
    else:
        enabled = bool(season_cfg) and ("opening_month" in season_cfg or "curve" in season_cfg)
    if seasonality_curve is not None:
        curve = [float(x) for x in seasonality_curve]
        if len(curve) == 12 and all(x > 0 for x in curve):
            enabled = True
        else:
            curve = None
            enabled = False
    elif not enabled:
        curve = None
    elif isinstance(season_cfg.get("curve"), (list, tuple)) and len(season_cfg["curve"]) == 12:
        curve = [float(x) for x in season_cfg["curve"]]
    else:
        curve = None
        try:
            from ria.revenue.channels import resolve_category_p1_config, resolve_category_key

            key = resolve_category_key(category_key)
            curve = list(resolve_category_p1_config(key)["seasonality_curve"])
        except Exception:
            curve = None
    open_raw = opening_month if opening_month is not None else season_cfg.get("opening_month", 1)
    try:
        open_num = int(open_raw)
        if open_num != float(open_raw) or not (1 <= open_num <= 12):
            open_num = 1
    except (TypeError, ValueError):
        open_num = 1
    return (curve if enabled else None), open_num


def _seasonal_payback_trial(
    initial_s: float,
    contribution: float,
    fixed: float,
    profit: float,
    ramp: Sequence[float],
    curve: Sequence[float],
    opening: int,
    horizon: int,
) -> Optional[float]:
    """含爬坡 + 12 个月季节系数的精确线性插值回本月（O(1) 跨年跳步 + 末年逐月）。"""
    if initial_s <= 0:
        return 0.0
    cum_cf = -initial_s
    ramp_len = len(ramp)
    # 1) 逐月跑完爬坡期
    for month in range(1, min(ramp_len, horizon) + 1):
        cal_month = ((opening - 1 + month - 1) % 12) + 1
        cash = contribution * ramp[month - 1] * float(curve[cal_month - 1]) - fixed
        prev = cum_cf
        cum_cf += cash
        if cum_cf >= 0 and cash > 0:
            return (month - 1) + (-prev) / cash
    if ramp_len >= horizon:
        return None
    # 2) 爬坡结束后以 12 个月为周期：先算下一周期 12 个月净现金流与周期内最大峰值
    start_month = ramp_len + 1
    cycle_cfs: list[float] = []
    acc = 0.0
    max_gain = 0.0
    for offset in range(12):
        cal_month = ((opening - 1 + (start_month - 1 + offset)) % 12) + 1
        cf = contribution * float(curve[cal_month - 1]) - fixed
        cycle_cfs.append(cf)
        acc += cf
        if acc > max_gain:
            max_gain = acc
    annual_cf = acc
    if annual_cf <= 0:
        # 周期净现金流非正：仅检查第一个稳态周期内旺季是否足以触及回本线
        for offset, cash in enumerate(cycle_cfs):
            month = start_month + offset
            if month > horizon:
                return None
            prev = cum_cf
            cum_cf += cash
            if cum_cf >= 0 and cash > 0:
                return (month - 1) + (-prev) / cash
        return None
    # 3) O(1) 跳过必定未触及回本线的完整年度
    gap = -cum_cf - max_gain
    skip_years = int(gap // annual_cf) if gap > 0 else 0
    if skip_years > 0:
        cum_cf += skip_years * annual_cf
        start_month += skip_years * 12
    if start_month > horizon:
        return None
    # 4) 在最多 2 个完整周期（24 个月）内逐月精确求解
    for step in range(24):
        month = start_month + step
        if month > horizon:
            return None
        cash = cycle_cfs[step % 12]
        prev = cum_cf
        cum_cf += cash
        if cum_cf >= 0 and cash > 0:
            return (month - 1) + (-prev) / cash
    return None


def run_monte_carlo(
    calc: CalcResult | Mapping[str, Any],
    revenue: Any = None,
    params: Optional[CostParams | Mapping[str, Any]] = None,
    profile: Optional[UserProfile] = None,
    *,
    n_trials: Optional[int] = None,
    seed: Optional[int] = None,
    config: Optional[Mapping[str, Any]] = None,
    seasonality_curve: Optional[Sequence[float]] = None,
    opening_month: Optional[int] = None,
    category_key: Optional[str] = None,
) -> dict[str, Any]:
    """确定性蒙特卡洛压力测试（纯标准库；同输入同 seed 逐位复现）。"""
    if isinstance(calc, Mapping):
        calc = CalcResult.from_dict(calc)
    if not isinstance(calc, CalcResult):
        raise RiaValidationError("calc 需为 CalcResult 或映射")
    if config is None:
        try:
            from ria.report.config import load_profile_rules_config

            config = load_profile_rules_config()
        except Exception:
            config = {}
    cfg = _resolve_config(config)
    param_obj = _resolve_params(params, calc)
    extras = param_obj.extras if isinstance(param_obj.extras, Mapping) else {}
    mc_extras = extras.get("monte_carlo") if isinstance(extras.get("monte_carlo"), Mapping) else {}

    n_min = int(_as_float(cfg.get("n_trials_min")) or 500)
    n_max = int(_as_float(cfg.get("n_trials_max")) or 10000)
    trials_raw = (
        n_trials
        if n_trials is not None
        else (
            _as_float(mc_extras.get("n_trials"))
            if _as_float(mc_extras.get("n_trials")) is not None
            else (_as_float(cfg.get("n_trials")) or 2000)
        )
    )
    trials = int(trials_raw)
    if trials < n_min or trials > n_max:
        raise RiaValidationError(f"模拟次数 n_trials 需在 {n_min}~{n_max} 之间（当前 {trials}）")
    seed_raw = (
        seed
        if seed is not None
        else (
            _as_float(mc_extras.get("seed"))
            if _as_float(mc_extras.get("seed")) is not None
            else (_as_float(cfg.get("seed")) or 20270102)
        )
    )
    seed_value = int(seed_raw)

    days = float(param_obj.operating_days_per_month or 0.0)
    if days <= 0:
        days = 30.0
    fixed = float(calc.fixed_monthly_costs or 0.0)
    initial = float(calc.total_initial_investment or 0.0)
    monthly_revenue = float(calc.monthly_revenue or 0.0)
    monthly_total_cost = float(calc.monthly_total_cost or 0.0)

    # ---- 基础分布 ----
    q_mode: float
    q_low: float
    q_high: float
    p_mode: float
    p_low: float
    p_high: float
    if revenue is not None and hasattr(revenue, "daily_customers") and hasattr(revenue, "average_order_value"):
        dc = revenue.daily_customers
        ao = revenue.average_order_value
        q_low, q_mode, q_high = float(dc.low), float(dc.base), float(dc.high)
        p_low, p_mode, p_high = float(ao.low), float(ao.base), float(ao.high)
    else:
        q_mode = float(param_obj.daily_customers or 0.0)
        p_mode = float(param_obj.average_order_value or 0.0)
        q_vars = (cfg.get("variables") or {}).get("daily_customers") or {}
        p_vars = (cfg.get("variables") or {}).get("average_order_value") or {}
        qf_lo = _as_float(q_vars.get("low_factor")) or 0.75
        qf_hi = _as_float(q_vars.get("high_factor")) or 1.25
        pf_lo = _as_float(p_vars.get("low_factor")) or 0.90
        pf_hi = _as_float(p_vars.get("high_factor")) or 1.10
        q_low, q_high = q_mode * qf_lo, q_mode * qf_hi
        p_low, p_high = p_mode * pf_lo, p_mode * pf_hi
    # 防御：使 low <= mode <= high 且非负
    q_low, q_mode, q_high = sorted([max(0.0, q_low), max(0.0, q_mode), max(0.0, q_high)])
    p_low, p_mode, p_high = sorted([max(0.0, p_low), max(0.0, p_mode), max(0.0, p_high)])
    if q_mode <= 0 and q_high <= 0:
        q_low = q_mode = q_high = 0.0
    if p_mode <= 0 and p_high <= 0:
        p_low = p_mode = p_high = 0.0

    # ---- 成本结构与双渠道 ----
    vars_cfg = cfg.get("variables") or {}
    mat_cfg = vars_cfg.get("material_cost_ratio") or {}
    clamp_low = _as_float(mat_cfg.get("clamp_low")) or 0.05
    clamp_high = _as_float(mat_cfg.get("clamp_high")) or 0.90
    raw_material_base = float(param_obj.material_cost_ratio or 0.0)
    material_base = max(clamp_low, min(clamp_high, raw_material_base))
    mat_low = max(clamp_low, min(clamp_high, material_base + _cfg_num(mat_cfg.get("low_delta"), -0.03)))
    mat_high = max(clamp_low, min(clamp_high, material_base + _cfg_num(mat_cfg.get("high_delta"), 0.04)))
    mat_low, material_base, mat_high = sorted([mat_low, material_base, mat_high])
    low_traffic_mat_delta = max(0.0, _cfg_num(mat_cfg.get("low_traffic_material_delta"), 0.02))

    channel_cfg = extras.get("channel_model") if isinstance(extras.get("channel_model"), Mapping) else None
    channel_enabled = bool(channel_cfg and _as_bool(channel_cfg.get("enabled")))
    share_base = 0.0
    share_min = share_max = 0.0
    mult = 1.0
    bike = 1.0
    comm_rate = 0.0
    pkg_per_order = 0.0
    r_base = 1.0
    if channel_enabled:
        assert isinstance(channel_cfg, Mapping)
        share_base = max(0.0, min(1.0, _as_float(channel_cfg.get("delivery_share")) or 0.0))
        mult = max(0.05, _as_float(channel_cfg.get("delivery_aov_multiplier")) or 1.0)
        bike = max(0.05, _as_float(channel_cfg.get("bike_reach_factor")) or 1.0)
        comm_rate = max(
            0.0,
            min(
                1.0,
                _as_float(channel_cfg.get("delivery_commission_rate"))
                if _as_float(channel_cfg.get("delivery_commission_rate")) is not None
                else float(param_obj.platform_commission_rate or 0.0),
            ),
        )
        pkg_per_order = max(0.0, _as_float(channel_cfg.get("packaging_cost_per_order")) or 0.0)
        s_cfg = vars_cfg.get("delivery_share") or {}
        s_lo = _cfg_num(s_cfg.get("min_delta"), 0.08)
        s_hi = _cfg_num(s_cfg.get("max_delta"), 0.08)
        share_min = max(0.0, share_base - s_lo)
        share_max = min(1.0, share_base + s_hi)
        denom0 = (1.0 - share_base) + share_base * bike * mult
        r_base = denom0 if denom0 > 0 else 1.0
    # 基准月营收缩放（使基准样本与 CalcResult 口径一致；无渠道时通常为 1）
    base_unit_rev = q_mode * p_mode * days * (r_base if channel_enabled else 1.0)
    revenue_scale = (monthly_revenue / base_unit_rev) if base_unit_rev > 0 else 0.0

    if monthly_revenue > 0:
        var_base = max(0.0, min(1.0, (monthly_total_cost - fixed) / monthly_revenue))
        if channel_enabled:
            denom0 = (1.0 - share_base) + share_base * bike * mult
            comm_eff0 = (share_base * bike * mult / denom0 if denom0 > 0 else 0.0) * comm_rate
            pkg_eff0 = (
                (share_base * bike * pkg_per_order) / (p_mode * denom0)
                if p_mode > 0 and denom0 > 0
                else 0.0
            )
        else:
            comm_eff0 = 0.0
            pkg_eff0 = 0.0
        other_rate = max(0.0, var_base - raw_material_base - comm_eff0 - pkg_eff0)
    else:
        other_rate = max(
            0.0,
            float(param_obj.tax_rate or 0.0)
            + float(param_obj.franchise_royalty_rate or 0.0)
            + (0.0 if channel_enabled else float(param_obj.platform_commission_rate or 0.0)),
        )

    # ---- 初始投入超支 ----
    ov_cfg = vars_cfg.get("initial_investment") or {}
    overrun_enabled = _as_bool(ov_cfg.get("enabled", True))
    if "initial_overrun" in mc_extras:
        overrun_enabled = _as_bool(mc_extras.get("initial_overrun"))
    ov_low = max(1.0, _cfg_num(ov_cfg.get("low_factor"), 1.0))
    ov_high = max(ov_low, _cfg_num(ov_cfg.get("high_factor"), 1.18))
    ov_mode = max(ov_low, min(ov_high, _cfg_num(ov_cfg.get("mode_factor"), 1.05)))

    # ---- 首年月份系数（爬坡 × 可选淡旺季）----
    ramp = [float(x) for x in (calc.ramp or [])]
    curve, opening = _seasonality_for_mc(
        param_obj,
        cfg,
        seasonality_curve=seasonality_curve,
        opening_month=opening_month,
        category_key=category_key,
    )
    month_factors: list[float] = []
    for m in range(1, 13):
        ramp_f = ramp[m - 1] if m <= len(ramp) else 1.0
        season_f = 1.0
        if curve is not None:
            cal_month = ((opening - 1 + m - 1) % 12) + 1
            season_f = float(curve[cal_month - 1])
        month_factors.append(ramp_f * season_f)
    prefix_factors: list[float] = []
    acc = 0.0
    for factor in month_factors:
        acc += factor
        prefix_factors.append(acc)
    sum_factors = prefix_factors[-1] if prefix_factors else 0.0

    horizon = int(_as_float(cfg.get("payback_horizon_months")) or 600)
    working_capital = float(param_obj.working_capital or 0.0)
    threshold = _resolve_threshold(profile, config if isinstance(config, Mapping) else {})

    rng = random.Random(seed_value)
    steady_profits: list[float] = []
    first_year_profits: list[float] = []
    paybacks: list[Optional[float]] = []
    valid_paybacks: list[float] = []
    monthly_losses = 0
    first_year_losses = 0
    cash_crunch = 0
    unrecoverable = 0
    within_threshold = 0

    for _ in range(trials):
        q = rng.triangular(q_low, q_high, q_mode) if q_high > q_low else q_mode
        p = rng.triangular(p_low, p_high, p_mode) if p_high > p_low else p_mode
        mat = rng.triangular(mat_low, mat_high, material_base) if mat_high > mat_low else material_base
        if q_mode > 0 and q < q_mode:
            mat = min(clamp_high, mat + low_traffic_mat_delta * (1.0 - q / q_mode))
        kappa = (
            rng.triangular(ov_low, ov_high, ov_mode) if (overrun_enabled and ov_high > ov_low) else 1.0
        )
        if channel_enabled:
            share = (
                rng.triangular(share_min, share_max, share_base)
                if share_max > share_min
                else share_base
            )
            share = max(0.0, min(1.0, share))
            denom = (1.0 - share) + share * bike * mult
            r_factor = denom if denom > 0 else 1.0
            comm_eff = (share * bike * mult / denom if denom > 0 else 0.0) * comm_rate
            pkg_eff = (
                (share * bike * pkg_per_order) / (p * denom)
                if p > 0 and denom > 0
                else 0.0
            )
            variable_rate = max(0.0, min(1.0, mat + other_rate + comm_eff + pkg_eff))
        else:
            r_factor = 1.0
            variable_rate = max(0.0, min(1.0, mat + other_rate))

        revenue = q * p * days * r_factor * revenue_scale
        contribution = revenue * (1.0 - variable_rate)
        profit = contribution - fixed
        initial_s = initial * kappa

        steady_profits.append(profit)
        if profit < 0:
            monthly_losses += 1

        # 首年（12 个月）累计经营利润与最大累计经营现金缺口（不含初始投入）
        first_year_profit = contribution * sum_factors - fixed * 12.0
        first_year_profits.append(first_year_profit)
        if first_year_profit < 0:
            first_year_losses += 1
        peak_deficit = 0.0
        for idx in range(12):
            cum = contribution * prefix_factors[idx] - fixed * (idx + 1)
            if cum < -peak_deficit:
                peak_deficit = -cum
        if peak_deficit > working_capital + 1e-9:
            cash_crunch += 1

        # 回本周期（启用淡旺季时与 simulate_cashflow_timeline 保持同一季节+爬坡口径）
        if initial_s <= 0:
            payback: Optional[float] = 0.0
        elif curve is not None:
            payback = _seasonal_payback_trial(
                initial_s, contribution, fixed, profit, ramp, curve, opening, horizon
            )
        elif profit <= 0:
            payback = None
        elif ramp:
            cum_cf = -initial_s
            payback = None
            for idx, ramp_f in enumerate(ramp, start=1):
                cash = contribution * ramp_f - fixed
                prev = cum_cf
                cum_cf += cash
                if cum_cf >= 0 and cash > 0:
                    payback = (idx - 1) + (-prev) / cash
                    break
            if payback is None:
                remaining = -cum_cf
                if remaining <= 0:
                    payback = float(len(ramp))
                else:
                    payback = len(ramp) + remaining / profit
        else:
            payback = initial_s / profit
        if payback is not None and (payback > horizon or not math.isfinite(payback)):
            payback = None
        paybacks.append(payback)
        if payback is None:
            unrecoverable += 1
        else:
            valid_paybacks.append(payback)
            if payback <= threshold + 1e-9:
                within_threshold += 1

    sorted_steady = sorted(steady_profits)
    sorted_fy = sorted(first_year_profits)
    sorted_pb = sorted(valid_paybacks)
    # 总体无条件回本分位（把不可回本样本记作 +∞，避免高不可回本率下的幸存者偏差）
    overall_pb_sorted = sorted_pb + [float("inf")] * unrecoverable
    bins = int(_as_float((cfg.get("histograms") or {}).get("bins")) or 10)

    def _pct(values: Sequence[float], qv: float) -> Optional[float]:
        val = _percentile(values, qv)
        if val is None or not math.isfinite(val):
            return None
        return round(val, 2)

    hist_steady = _histogram(steady_profits, bins)
    hist_fy = _histogram(first_year_profits, bins)
    hist_pb = _histogram(valid_paybacks, bins) if valid_paybacks else []

    assumptions = [
        Assumption(
            text=(
                f"蒙特卡洛概率模拟：{trials} 次抽样、固定随机种子 {seed_value}；日客流与客单价按三角分布"
                f"（日客流 {q_low:.2f}/{q_mode:.2f}/{q_high:.2f}；客单价 {p_low:.2f}/{p_mode:.2f}/{p_high:.2f}），"
                f"食材成本率 {mat_low:.2%}/{material_base:.2%}/{mat_high:.2%}（低客流损耗微升最多 +"
                f"{low_traffic_mat_delta:.2%}），初始投入超支系数 "
                f"{ov_low:.2f}/{ov_mode:.2f}/{ov_high:.2f}"
                + ("（已启用初始投入超支抽样）" if overrun_enabled else "（初始投入超支抽样已关闭）")
                + (f"，外卖占比 ±{share_max - share_base:.0%}" if channel_enabled else "")
                + "。"
            ),
            source=SourceRef.assumption(
                "蒙特卡洛模拟分布假设（config/profile_rules.yaml::monte_carlo）",
                note="纯标准库确定性模拟（random.Random(seed)）；模拟概率基于输入假设，不代表真实发生概率",
            ),
            field="monte_carlo",
            value=trials,
            unit="次",
            note=f"seed={seed_value}",
        )
    ]

    return {
        "n_trials": trials,
        "seed": seed_value,
        "enabled": True,
        "threshold_months": threshold,
        "working_capital": round(working_capital, 2),
        "payback_horizon_months": horizon,
        "seasonality_enabled": curve is not None,
        "opening_month": opening,
        # 稳态月净利分布
        "profit_p10": _pct(sorted_steady, 0.10),
        "profit_p50": _pct(sorted_steady, 0.50),
        "profit_p90": _pct(sorted_steady, 0.90),
        "profit_mean": round(sum(steady_profits) / trials, 2),
        "monthly_loss_prob": round(monthly_losses / trials, 4),
        # 首年（12 个月含爬坡/可选淡旺季）
        "first_year_profit_p10": _pct(sorted_fy, 0.10),
        "first_year_profit_p50": _pct(sorted_fy, 0.50),
        "first_year_profit_p90": _pct(sorted_fy, 0.90),
        "first_year_loss_prob": round(first_year_losses / trials, 4),
        # 回本周期（payback_p* 为可回本子样本条件分位；payback_overall_p* 为全样本无条件分位，避免幸存者偏差）
        "payback_p10": _pct(sorted_pb, 0.10),
        "payback_p50": _pct(sorted_pb, 0.50),
        "payback_p90": _pct(sorted_pb, 0.90),
        "payback_overall_p50": _pct(overall_pb_sorted, 0.50),
        "payback_overall_p90": _pct(overall_pb_sorted, 0.90),
        "recoverable_count": len(valid_paybacks),
        "recoverable_prob": round(len(valid_paybacks) / trials, 4),
        "unrecoverable_prob": round(unrecoverable / trials, 4),
        "payback_within_threshold_prob": round(within_threshold / trials, 4),
        # 现金安全垫
        "cash_crunch_prob": round(cash_crunch / trials, 4),
        # 直方图（UI 只渲染，不做统计计算）
        "histogram": hist_steady,
        "histograms": {
            "steady_profit": hist_steady,
            "first_year_profit": hist_fy,
            "payback": hist_pb,
        },
        "assumptions": assumptions,
        "note": (
            "模拟概率基于所设输入分布假设，不是真实发生概率，也不构成投资建议；"
            f"首年亏损概率 {first_year_losses / trials:.1%}、流动资金击穿概率 "
            f"{cash_crunch / trials:.1%}、全样本回本中位 "
            + (
                f"{_pct(overall_pb_sorted, 0.50)} 个月"
                if _pct(overall_pb_sorted, 0.50) is not None
                else f"不可回本（不可回本概率 {unrecoverable / trials:.1%}）"
            )
            + "。"
        ),
    }
