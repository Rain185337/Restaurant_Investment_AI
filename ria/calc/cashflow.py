"""P1-1 淡旺季 + 爬坡期逐月现金流时间轴（纯函数、纯标准库、确定性）。

对应 ``docs/plans/P1_DECISION_UPGRADE_PLAN.md`` §3.1：

- 输入：``CalcResult``（稳态月营收/月总成本/固定月成本/爬坡系数/初始投入）与
  12 个月季节系数（``config/category_profiles.yaml::seasonality_curve``，均值 = 1.0）；
- 第 m 个经营月对应的自然月：``cal_month = ((opening_month - 1 + m - 1) % 12) + 1``；
  当月营收系数 = ``ramp_m × season[cal_month - 1]``；
- 逐月：营收 = 稳态月营收 × 当月系数；变动成本率 =（月总成本 − 固定月成本）÷ 月营收；
  净现金流 = 营收 × (1 − 变动成本率) − 固定月成本；
- 输出：
  - ``monthly_series``（前 ``horizon_months`` 个月的营收/净现金流/累计经营现金流/累计现金流）；
  - ``seasonal_payback_month``（含爬坡 + 淡旺季的累计回本月份，按当月内线性插值；
    最长按 ``PAYBACK_HORIZON_MONTHS`` = 600 个月模拟）；
  - ``peak_operating_deficit``（开业后经营现金流最大累计负缺口 = 除初始投入外最惨月份还要额外垫付的钱）；
  - ``trough_month`` / ``trough_calendar_month``（现金流谷底发生在开业第几月 / 对应自然月）；
  - ``working_capital_breached``（``peak_operating_deficit > working_capital`` →
    供风险层触发 ``SEASONAL_CASH_CRUNCH``）。
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Optional, Sequence

from ria.contracts import CalcResult, CostParams, RiaValidationError, SourceRef

__all__ = [
    "PAYBACK_HORIZON_MONTHS",
    "validate_seasonality_curve",
    "simulate_cashflow_timeline",
]

PAYBACK_HORIZON_MONTHS = 600
DEFAULT_HORIZON_MONTHS = 36
_DEFAULT_OPENING_MONTH = 1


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


def validate_seasonality_curve(
    curve: Any, *, label: str = "季节系数", require_mean_one: bool = True
) -> list[float]:
    """校验 12 个月季节系数（长度 12、均为有限正数、算术均值 = 1.0 ± 1e-4）。"""
    if not isinstance(curve, (list, tuple)) or len(curve) != 12:
        raise RiaValidationError(f"{label}需为长度 12 的列表（1~12 月）")
    parsed: list[float] = []
    for raw in curve:
        num = _as_float(raw)
        if num is None or num <= 0:
            raise RiaValidationError(f"{label}需为有限正数：{raw!r} 非法")
        parsed.append(float(num))
    if require_mean_one:
        mean = sum(parsed) / 12.0
        if abs(mean - 1.0) > 1e-4:
            raise RiaValidationError(
                f"{label}的 12 个月算术均值需为 1.0（当前 {mean:.6f}，误差需 < 1e-4）"
            )
    return parsed


def _resolve_params(params: Optional[CostParams | Mapping[str, Any]], calc: CalcResult) -> Optional[CostParams]:
    if isinstance(params, CostParams):
        return params
    if isinstance(params, Mapping) and params:
        return CostParams.from_dict(params)
    if isinstance(calc.params_snapshot, Mapping) and calc.params_snapshot:
        return CostParams.from_dict(calc.params_snapshot)
    return None


def simulate_cashflow_timeline(
    calc: CalcResult,
    params: Optional[CostParams | Mapping[str, Any]] = None,
    *,
    seasonality_curve: Optional[Sequence[float]] = None,
    opening_month: Optional[int] = None,
    horizon_months: int = DEFAULT_HORIZON_MONTHS,
    working_capital: Optional[float] = None,
    category_key: Optional[str] = None,
) -> dict[str, Any]:
    """淡旺季 + 爬坡期逐月现金流模拟（不修改入参；确定性纯函数）。

    - ``seasonality_curve`` 未显式提供时：尝试读取 ``params.extras["seasonality"]["curve"]``，
      再尝试按 ``category_key`` 从 ``config/category_profiles.yaml`` 取；都没有则按全 1.0（无季节波动）。
    - ``opening_month`` 未显式提供时：尝试读取 ``params.extras["seasonality"]["opening_month"]``，默认 1。
    - ``working_capital`` 未显式提供时：取 ``params.working_capital``（缺失按 0）。
    - 计算口径与 ``ria.calc.engine`` 保持一致：``variable_rate = (月总成本 − 固定月成本) ÷ 月营收``。
    """
    if not isinstance(calc, CalcResult):
        raise RiaValidationError("calc 需为 CalcResult")
    horizon = max(1, int(horizon_months or DEFAULT_HORIZON_MONTHS))
    param_obj = _resolve_params(params, calc)
    extras = dict(getattr(param_obj, "extras", None) or {}) if param_obj is not None else {}
    season_cfg = extras.get("seasonality") if isinstance(extras.get("seasonality"), Mapping) else {}

    curve_source = "explicit"
    curve: Optional[list[float]] = None
    if seasonality_curve is not None:
        curve = validate_seasonality_curve(seasonality_curve)
    elif isinstance(season_cfg.get("curve"), (list, tuple)):
        curve = validate_seasonality_curve(season_cfg.get("curve"), label="seasonality.curve")
        curve_source = "params.extras.seasonality.curve"
    else:
        key = category_key
        if not key and isinstance(extras.get("category_key"), str):
            key = extras.get("category_key")
        if key:
            from ria.revenue.channels import resolve_category_key, resolve_category_p1_config

            key_norm = resolve_category_key(key)
            profile_curve = resolve_category_p1_config(key_norm).get("seasonality_curve")
            if isinstance(profile_curve, (list, tuple)) and len(profile_curve) == 12:
                curve = validate_seasonality_curve(list(profile_curve), label="品类季节系数")
                curve_source = f"config/category_profiles.yaml::{key_norm}.seasonality_curve"
            else:
                curve = [1.0] * 12
                curve_source = "default(no_seasonality)"
        else:
            curve = [1.0] * 12
            curve_source = "default(no_seasonality)"

    open_raw: Any = opening_month if opening_month is not None else season_cfg.get("opening_month", _DEFAULT_OPENING_MONTH)
    open_num = _as_float(open_raw)
    if open_num is None or int(open_num) != open_num or not (1 <= int(open_num) <= 12):
        raise RiaValidationError(
            f"开业月份 opening_month 需为 1~12 的整数（收到 {open_raw!r}）"
        )
    opening = int(open_num)

    wc: Optional[float] = None
    if working_capital is not None:
        wc = _as_float(working_capital)
        if wc is None or wc < 0:
            raise RiaValidationError("working_capital 需为非负数")
    elif param_obj is not None:
        wc = float(param_obj.working_capital or 0.0)
    else:
        wc = 0.0
    wc = float(wc or 0.0)

    steady_revenue = float(calc.monthly_revenue or 0.0)
    fixed = float(calc.fixed_monthly_costs or 0.0)
    total_cost = float(calc.monthly_total_cost or 0.0)
    initial = float(calc.total_initial_investment or 0.0)
    if steady_revenue > 0:
        variable_rate = (total_cost - fixed) / steady_revenue
        variable_rate = max(0.0, min(1.0, variable_rate))
    else:
        variable_rate = 0.0
    ramp = [float(x) for x in (calc.ramp or [])]

    series: list[dict[str, Any]] = []
    cumulative_operating = 0.0
    min_operating = 0.0
    trough_index: Optional[int] = None
    trough_calendar: Optional[int] = None
    payback_month: Optional[float] = None

    for month in range(1, PAYBACK_HORIZON_MONTHS + 1):
        cal_month = ((opening - 1 + month - 1) % 12) + 1
        ramp_factor = ramp[month - 1] if month <= len(ramp) else 1.0
        season_factor = float(curve[cal_month - 1]) if curve else 1.0
        revenue = steady_revenue * ramp_factor * season_factor
        net_cashflow = revenue * (1.0 - variable_rate) - fixed
        prev_cum_op = cumulative_operating
        cumulative_operating += net_cashflow
        cumulative_total = -initial + cumulative_operating
        if month <= horizon and cumulative_operating < min_operating - 1e-9:
            min_operating = cumulative_operating
            trough_index = month
            trough_calendar = cal_month
        if payback_month is None and cumulative_total >= 0 and net_cashflow > 0:
            prev_total = -initial + prev_cum_op
            payback_month = (month - 1) + (-prev_total) / net_cashflow
        if month <= horizon:
            series.append(
                {
                    "month_index": month,
                    "calendar_month": cal_month,
                    "ramp_factor": round(ramp_factor, 4),
                    "season_factor": round(season_factor, 4),
                    "revenue": round(revenue, 2),
                    "net_cashflow": round(net_cashflow, 2),
                    "cumulative_operating": round(cumulative_operating, 2),
                    "cumulative_cashflow": round(cumulative_total, 2),
                    "payback_hit": bool(
                        payback_month is not None
                        and (
                            (payback_month == 0.0 and month == 1)
                            or (month - 1 < payback_month <= month)
                        )
                    ),
                }
            )
        if month > horizon and payback_month is not None:
            # 回本月份已确定且序列已收集完毕，可提前结束（但需保证最少跑完 horizon）
            if month > 12 or month >= max(len(ramp), 1):
                break

    peak_deficit = max(0.0, -min_operating)
    breached = bool(peak_deficit > wc + 1e-9)
    source = SourceRef.assumption(
        "淡旺季 + 爬坡期逐月现金流口径：月营收 = 稳态月营收 × ramp_m × season[cal_month]；"
        "净现金流 = 营收 × (1 − 变动成本率) − 固定月成本（变动成本率与确定性测算一致）",
        note=f"季节系数来源：{curve_source}；开业月份：{opening} 月",
    )
    if payback_month is None:
        payback_note = (
            f"按当前季节系数与爬坡假设，累计净现金流在 {PAYBACK_HORIZON_MONTHS} 个月内未转正（不可回本或回本超过上限）"
        )
    else:
        payback_note = (
            f"含爬坡 + 淡旺季的累计回本约第 {payback_month:.2f} 个经营月（开业月份 {opening} 月，"
            f"季节系数来源：{curve_source}）"
        )
    return {
        "opening_month": opening,
        "horizon_months": horizon,
        "seasonality_curve": [round(x, 4) for x in curve],
        "seasonality_source": curve_source,
        "ramp": ramp,
        "variable_cost_rate": round(variable_rate, 6),
        "steady_monthly_revenue": round(steady_revenue, 2),
        "fixed_monthly_costs": round(fixed, 2),
        "total_initial_investment": round(initial, 2),
        "monthly_series": series,
        "seasonal_payback_month": round(payback_month, 4) if payback_month is not None else None,
        "payback_note": payback_note,
        "peak_operating_deficit": round(peak_deficit, 2),
        "trough_month": trough_index,
        "trough_calendar_month": trough_calendar,
        "working_capital": round(wc, 2),
        "working_capital_breached": breached,
        "note": (
            f"淡旺季 + 爬坡现金流时间轴：{payback_note}；"
            f"开业后最大累计经营现金缺口（除初始投入外需额外垫付）{peak_deficit:,.2f} 元"
            + (
                f"（超过流动资金 {wc:,.2f} 元，存在季节性现金击穿风险）"
                if breached
                else f"（在流动资金 {wc:,.2f} 元可覆盖范围内）"
            )
            + "。"
        ),
        "source": source,
    }
