"""P2-3 投后实绩四维偏差归因、经验贝叶斯自校准与真实参考店回流（纯函数，确定性）。

对应 ``docs/plans/P2_DECISION_UPGRADE_PLAN.md`` §3.3：

1. **四维利润偏差精确归因** :func:`attribute_profit_variance`
   - 预测稳态量 ``(Q0, P0, d0, R0, v0, F0, Π0)`` 来自 ``CalcResult`` / ``RevenueEstimate``；
     实绩量 ``(Q1, P1, d1, R1, v1, F1, Π1)`` 来自用户回填的月度实绩。
   - 分解（严格闭合，恒等式残差 < 0.01 元）：
     ``ΔΠ_Q = (Q1·d1 − Q0·d0)·P0·(1 − v0)``；
     ``ΔΠ_P = Q1·d1·(P1 − P0)·(1 − v0)``；
     ``ΔΠ_v = −R1·(v1 − v0)``；
     ``ΔΠ_F = −(F1 − F0)``；
     ``ΔΠ_struct = (R1 − Q1·P1·d1)·(1 − v0)``（双渠道/满减/营收口径差额）；
     ``ΔΠ_consistency``（实绩净利与 R1−C1 差异、预测 Π0 与恒等式差异的闭合调整项）。
   - 同步输出 ``revenue_mape`` / ``customers_mape``、``bias_direction``
     （over_predicted / under_predicted / aligned）、``within_predicted_interval`` 与中文诊断。

2. **经验贝叶斯自校准** :func:`compute_empirical_calibration`
   - 对同品类实绩比值取中位数 ``θ̂``，按样本量向 1.0 收缩：
     ``θ_cal = n/(n+k)·θ̂ + k/(n+k)·1.0``，并夹紧到 ``[clamp_min, clamp_max]``
     （配置 ``config/contract_rules.yaml::calibration_feedback``，默认 k=6、夹紧 [0.60, 1.50]）；
   - **默认不自动生效**：输出建议校准包（带 ``SourceRef.user``），``applied=False``、
     ``effective_factor=1.0``；必须由调用方传 ``confirmed=True`` 且样本数达到门槛（默认 ≥3）
     才返回 ``applied=True`` 与 ``effective_factor``；绝不静默改写 YAML/全局配置。

3. **实绩转真实参考店** :func:`actual_to_reference_store`
   - 取已开门店版本近 m 个稳态月实绩均值 + 原 ``SiteSnapshot`` 日均客流指数，
     生成标准 ``ReferenceStore``（可最高优先级传入 ``estimate()`` 走 ``reference_store`` 校准）；
     需由用户显式确认后用于下一家新候选点。
"""
from __future__ import annotations

import math
from pathlib import Path
from statistics import median
from typing import Any, Mapping, Optional, Sequence

from ria.contracts import (
    CalcResult,
    CostParams,
    PlanVersion,
    ReferenceStore,
    RevenueEstimate,
    RiaValidationError,
    SiteSnapshot,
    SourceRef,
    UserProfile,
    snapshot_traffic_index,
)

__all__ = [
    "DEFAULT_FEEDBACK_CONFIG",
    "load_feedback_config",
    "attribute_profit_variance",
    "compute_empirical_calibration",
    "actual_to_reference_store",
]

_CONTRACT_RULES_PATH = Path(__file__).resolve().parents[2] / "config" / "contract_rules.yaml"

DEFAULT_FEEDBACK_CONFIG: dict[str, Any] = {
    "shrinkage_k": 6.0,
    "clamp_min": 0.60,
    "clamp_max": 1.50,
    "min_records_for_suggestion": 3,
    "aligned_tolerance": 0.05,
    "actuals_window_months": 3,
}

_FACTOR_LABELS = {
    "customers": "客流与营业天数",
    "aov": "客单价",
    "variable_cost_rate": "变动成本率",
    "fixed_cost": "固定成本",
}


def load_feedback_config(
    config: Optional[Mapping[str, Any]] = None, path: Optional[Path | str] = None
) -> dict[str, Any]:
    """读取 ``calibration_feedback`` 配置（支持直接传配置段/完整 YAML）。"""
    merged = dict(DEFAULT_FEEDBACK_CONFIG)
    raw_section: Mapping[str, Any] = {}
    if isinstance(config, Mapping):
        if isinstance(config.get("calibration_feedback"), Mapping):
            raw_section = config["calibration_feedback"]
        elif any(key in config for key in DEFAULT_FEEDBACK_CONFIG):
            raw_section = config
    if not raw_section:
        try:
            import yaml

            resolved = Path(path) if path is not None else _CONTRACT_RULES_PATH
            if resolved.exists():
                loaded = yaml.safe_load(resolved.read_text(encoding="utf-8"))
                if isinstance(loaded, Mapping) and isinstance(
                    loaded.get("calibration_feedback"), Mapping
                ):
                    raw_section = loaded["calibration_feedback"]
        except Exception:
            raw_section = {}
    for key in DEFAULT_FEEDBACK_CONFIG:
        if key in raw_section:
            num = _as_float(raw_section.get(key))
            if num is not None:
                merged[key] = num
    return merged


def _as_float(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _clamp(value: float, low: float, high: float) -> float:
    if low > high:
        low, high = high, low
    return max(low, min(high, value))


def _as_calc(value: Any) -> CalcResult:
    if isinstance(value, CalcResult):
        return value
    if isinstance(value, Mapping) and value:
        try:
            return CalcResult.from_dict(value)
        except Exception as exc:
            raise RiaValidationError(f"预测测算结果无法解析：{exc}") from exc
    raise RiaValidationError("归因需要有效的预测测算结果（predicted_calc 不能为空）")


def _as_revenue(value: Any) -> Optional[RevenueEstimate]:
    if isinstance(value, RevenueEstimate):
        return value
    if isinstance(value, Mapping) and value:
        try:
            return RevenueEstimate.from_dict(value)
        except Exception:
            return None
    return None


def _actual_float(actual: Mapping[str, Any], key: str, *, required: bool = True, min_value: Optional[float] = None) -> Optional[float]:
    raw = actual.get(key)
    if raw is None:
        if required:
            raise RiaValidationError(f"实绩缺少必填字段：{key}")
        return None
    num = _as_float(raw)
    if num is None:
        raise RiaValidationError(f"实绩字段 {key} 需为有限数字，收到：{raw!r}")
    if min_value is not None and num < min_value:
        raise RiaValidationError(f"实绩字段 {key} 需 ≥ {min_value:g}，收到：{num:g}")
    return num


def attribute_profit_variance(
    predicted_calc: Any,
    predicted_revenue: Any,
    actual: Mapping[str, Any],
    *,
    config: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """预测 vs 实绩四维利润偏差分解（恒等式严格闭合，残差 < 0.01 元）。"""
    if not isinstance(actual, Mapping):
        raise RiaValidationError("实绩数据需为映射（字典）")
    cfg = load_feedback_config(config)
    calc = _as_calc(predicted_calc)
    rev = _as_revenue(predicted_revenue)
    snap = calc.params_snapshot if isinstance(calc.params_snapshot, Mapping) else {}

    # ---- 实绩输入校验 ----
    q1 = float(_actual_float(actual, "actual_daily_customers", min_value=0.0))
    p1 = float(_actual_float(actual, "actual_aov", min_value=0.0))
    r1 = float(_actual_float(actual, "actual_monthly_revenue", min_value=0.0))
    c1 = float(_actual_float(actual, "actual_monthly_total_cost", min_value=0.0))
    pi1 = float(_actual_float(actual, "actual_monthly_net_profit"))
    d1_raw = actual.get("operating_days", 30.0)
    d1 = _as_float(d1_raw if d1_raw is not None else 30.0)
    if d1 is None or d1 <= 0:
        raise RiaValidationError(f"operating_days 需为正数，收到：{d1_raw!r}")
    f1_raw = _actual_float(actual, "actual_fixed_cost", required=False, min_value=0.0)
    material_cost = _actual_float(actual, "actual_material_cost", required=False, min_value=0.0)
    delivery_share = _actual_float(actual, "actual_delivery_share", required=False, min_value=0.0)
    if delivery_share is not None and delivery_share > 1.0:
        raise RiaValidationError("actual_delivery_share 需在 0~1 之间（如 0.35 表示 35%）")

    # ---- 预测口径 ----
    r0 = float(calc.monthly_revenue or 0.0)
    c0 = float(calc.monthly_total_cost or 0.0)
    f0 = float(calc.fixed_monthly_costs or 0.0)
    pi0 = float(calc.monthly_net_profit or 0.0)
    d0_raw = snap.get("operating_days_per_month", 30.0)
    d0 = _as_float(d0_raw)
    if d0 is None or d0 <= 0:
        d0 = 30.0
    if rev is not None:
        q0 = float(rev.daily_customers.base)
        p0 = float(rev.average_order_value.base)
    else:
        q0 = _as_float(snap.get("daily_customers")) or 0.0
        p0 = _as_float(snap.get("average_order_value")) or 0.0
    if r0 > 0 and (q0 <= 0 or p0 <= 0):
        if p0 > 0 and d0 > 0:
            q0 = r0 / (p0 * d0)
        elif q0 > 0 and d0 > 0:
            p0 = r0 / (q0 * d0)
    if r0 <= 0 and q0 > 0 and p0 > 0:
        r0 = q0 * p0 * d0
    if r0 > 0:
        v0 = max(0.0, min(1.0, (c0 - f0) / r0))
    else:
        v0 = 0.0
    if c0 <= 0 and r0 > 0:
        # 预测成本缺失时按参数比例兜底（使恒等式仍有意义）
        v0 = min(
            1.0,
            max(
                0.0,
                (_as_float(snap.get("material_cost_ratio")) or 0.0)
                + (_as_float(snap.get("tax_rate")) or 0.0)
                + (_as_float(snap.get("platform_commission_rate")) or 0.0)
                + (_as_float(snap.get("franchise_royalty_rate")) or 0.0),
            ),
        )
    pi0_identity = r0 * (1.0 - v0) - f0

    # ---- 实绩口径 ----
    # 若未单独提供实际固定成本，按「固定成本维持预测值」假设，全部成本差异归入变动成本率；
    # 这样既稳健又不静默编造拆分。用户可回填 actual_fixed_cost 启用精确四维拆分。
    f1 = f0 if f1_raw is None else float(f1_raw)
    if r1 > 0:
        v1 = (c1 - f1) / r1
    else:
        v1 = 0.0

    # ---- 四维 + 结构 + 闭合项 ----
    delta_customers = (q1 * d1 - q0 * d0) * p0 * (1.0 - v0)
    delta_aov = (q1 * d1) * (p1 - p0) * (1.0 - v0)
    delta_variable_cost_rate = -r1 * (v1 - v0)
    delta_fixed_cost = -(f1 - f0)
    # 营收结构项 = 实绩非(Q×P×d)差额 − 预测基线非(Q×P×d)差额（双渠道下实绩==预测时结构项精确为 0）
    delta_revenue_structure = ((r1 - q1 * p1 * d1) - (r0 - q0 * p0 * d0)) * (1.0 - v0)
    base_sum = (
        delta_customers
        + delta_aov
        + delta_variable_cost_rate
        + delta_fixed_cost
        + delta_revenue_structure
    )
    target_diff = pi1 - pi0
    delta_consistency = target_diff - base_sum
    delta_total = base_sum + delta_consistency
    identity_residual = delta_total - target_diff
    if abs(identity_residual) <= 1e-6:
        identity_residual = 0.0

    # ---- 诊断指标 ----
    revenue_mape = abs(r1 - r0) / abs(r0) if r0 > 0 else None
    customers_mape = abs(q1 - q0) / abs(q0) if q0 > 0 else None
    profit_mape = abs(pi1 - pi0) / abs(pi0) if pi0 != 0 else None

    tol = float(cfg.get("aligned_tolerance", 0.05) or 0.05)
    threshold = tol * abs(pi0) if pi0 != 0 else 1e-6
    if abs(target_diff) <= threshold + 1e-9:
        bias_direction = "aligned"
    elif target_diff < 0:
        bias_direction = "over_predicted"  # 模型高估（实绩低于预测）
    else:
        bias_direction = "under_predicted"  # 模型低估（实绩高于预测）

    interval_low: Optional[float] = None
    interval_high: Optional[float] = None
    if rev is not None:
        interval_low = float(rev.monthly_revenue.low)
        interval_high = float(rev.monthly_revenue.high)
    elif calc.monthly_revenue_range is not None:
        interval_low = float(calc.monthly_revenue_range.low)
        interval_high = float(calc.monthly_revenue_range.high)
    else:
        interval_low = r0
        interval_high = r0
    within_interval = bool(
        interval_low - 1e-6 <= r1 <= interval_high + 1e-6
    )

    main_components = {
        "customers": delta_customers,
        "aov": delta_aov,
        "variable_cost_rate": delta_variable_cost_rate,
        "fixed_cost": delta_fixed_cost,
    }
    abs_total = sum(abs(v) for v in main_components.values())
    dominant_key = max(main_components, key=lambda k: abs(main_components[k]))
    dominant_value = main_components[dominant_key]
    dominant_share = abs(dominant_value) / abs_total if abs_total > 1e-9 else 0.0

    if abs(target_diff) < 1e-6 and abs_total < 1e-6:
        diagnosis = "实绩与预测基本一致，四维偏差均接近 0。"
    else:
        direction = "低于" if dominant_value < 0 else "高于"
        extra_note = ""
        if dominant_key == "variable_cost_rate":
            extra_note = "（变动成本率上升会压缩利润）" if delta_variable_cost_rate < 0 else "（变动成本率下降释放利润）"
        elif dominant_key == "fixed_cost":
            extra_note = "（固定成本超支）" if delta_fixed_cost < 0 else "（固定成本节省）"
        diagnosis = (
            f"利润偏差 {target_diff:+,.2f} 元（预测 {pi0:,.2f} → 实绩 {pi1:,.2f}）："
            f"主因在{_FACTOR_LABELS[dominant_key]}（贡献 {dominant_value:+,.2f} 元，"
            f"占四项贡献幅度之和 {dominant_share:.0%}，实绩{direction}预测）{extra_note}。"
        )
        if abs(delta_revenue_structure) > 1.0:
            diagnosis += f" 另有营收结构差额贡献 {delta_revenue_structure:+,.2f} 元（计入口径结构项）。"

    return {
        "identity_residual": round(identity_residual, 8),
        "closed": abs(identity_residual) < 0.01,
        "predicted_profit": round(pi0, 2),
        "actual_profit": round(pi1, 2),
        "profit_error": round(target_diff, 2),
        "actual_cost_profit": round(r1 - c1, 2),
        "delta_customers": round(delta_customers, 4),
        "delta_aov": round(delta_aov, 4),
        "delta_variable_cost_rate": round(delta_variable_cost_rate, 4),
        "delta_fixed_cost": round(delta_fixed_cost, 4),
        "delta_revenue_structure": round(delta_revenue_structure, 4),
        "delta_consistency": round(delta_consistency, 4),
        "delta_total": round(delta_total, 4),
        "components": {
            "customers": round(delta_customers, 4),
            "aov": round(delta_aov, 4),
            "variable_cost_rate": round(delta_variable_cost_rate, 4),
            "fixed_cost": round(delta_fixed_cost, 4),
            "revenue_structure": round(delta_revenue_structure, 4),
            "consistency": round(delta_consistency, 4),
        },
        "dominant_factor": dominant_key,
        "dominant_factor_label": _FACTOR_LABELS[dominant_key],
        "dominant_contribution": round(dominant_value, 4),
        "dominant_share": round(dominant_share, 4),
        "revenue_mape": round(revenue_mape, 6) if revenue_mape is not None else None,
        "customers_mape": round(customers_mape, 6) if customers_mape is not None else None,
        "profit_mape": round(profit_mape, 6) if profit_mape is not None else None,
        "bias_direction": bias_direction,
        "within_predicted_interval": within_interval,
        "predicted_revenue_interval": {
            "low": round(float(interval_low), 2),
            "high": round(float(interval_high), 2),
        },
        "predicted": {
            "daily_customers": round(q0, 4),
            "average_order_value": round(p0, 4),
            "operating_days": round(d0, 4),
            "monthly_revenue": round(r0, 2),
            "monthly_total_cost": round(c0, 2),
            "fixed_cost": round(f0, 2),
            "variable_cost_rate": round(v0, 6),
            "monthly_net_profit": round(pi0, 2),
        },
        "actual": {
            "daily_customers": round(q1, 4),
            "average_order_value": round(p1, 4),
            "operating_days": round(d1, 4),
            "monthly_revenue": round(r1, 2),
            "monthly_total_cost": round(c1, 2),
            "fixed_cost": round(f1, 2),
            "fixed_cost_provided": f1_raw is not None,
            "variable_cost_rate": round(v1, 6),
            "monthly_net_profit": round(pi1, 2),
            "material_cost": None if material_cost is None else round(material_cost, 2),
            "delivery_share": None if delivery_share is None else round(delivery_share, 4),
        },
        "diagnosis": diagnosis,
        "note": (
            "四维利润偏差按客流与营业天数 / 客单价 / 变动成本率 / 固定成本分解，"
            "营收双渠道或满减差额计入结构项，口径差异计入闭合项，恒等式残差应接近 0；"
            "实绩由用户回填，需核实小票/POS/账单后再用于决策。"
        ),
    }


def _extract_ratio(record: Any) -> Optional[float]:
    """从多种输入形态提取 actual / predicted 营收比值（非正数/非法返回 None）。"""
    if isinstance(record, bool) or record is None:
        return None
    if isinstance(record, (int, float)):
        ratio = _as_float(record)
        return ratio if ratio is not None and ratio > 0 else None
    if isinstance(record, (tuple, list)) and len(record) == 2:
        pred, act = _as_float(record[0]), _as_float(record[1])
        if pred is not None and act is not None and pred > 0 and act > 0:
            return act / pred
        return None
    if not isinstance(record, Mapping):
        return None
    direct = _as_float(
        record.get("ratio")
        if record.get("ratio") is not None
        else record.get("actual_to_predicted_ratio")
    )
    if direct is not None:
        return direct if direct > 0 else None

    def _nested_num(container: Any, *keys: str) -> Optional[float]:
        if isinstance(container, Mapping):
            for key in keys:
                val = _as_float(container.get(key))
                if val is not None:
                    return val
        elif isinstance(container, (int, float)) and not isinstance(container, bool):
            return _as_float(container)
        return None

    pred = _nested_num(
        record,
        "predicted_monthly_revenue",
        "predicted_revenue",
        "predicted",
    )
    if pred is None:
        predicted_obj = record.get("predicted")
        if isinstance(predicted_obj, Mapping):
            pred = _nested_num(
                predicted_obj,
                "monthly_revenue",
                "revenue",
                "monthly_revenue_base",
            )
    act = _nested_num(
        record,
        "actual_monthly_revenue",
        "actual_revenue",
        "actual",
    )
    if act is None:
        actual_obj = record.get("actual")
        if isinstance(actual_obj, Mapping):
            act = _nested_num(
                actual_obj,
                "monthly_revenue",
                "revenue",
            )
    if pred is None or act is None or pred <= 0 or act <= 0:
        return None
    return act / pred


def compute_empirical_calibration(
    records: Sequence[Any],
    *,
    category_key: str = "generic",
    config: Optional[Mapping[str, Any]] = None,
    confirmed: bool = False,
) -> dict[str, Any]:
    """同品类实绩经验贝叶斯收缩校准建议（默认不自动生效；需显式 confirmed=True）。"""
    cfg = load_feedback_config(config)
    k = float(cfg.get("shrinkage_k", 6.0))
    clamp_min = float(cfg.get("clamp_min", 0.60))
    clamp_max = float(cfg.get("clamp_max", 1.50))
    min_records = int(cfg.get("min_records_for_suggestion", 3))
    if k < 0:
        k = 0.0

    ratios: list[float] = []
    skipped = 0
    if records is not None:
        if isinstance(records, (str, bytes, Mapping)):
            records_iter: Sequence[Any] = [records]
        else:
            try:
                records_iter = list(records)
            except TypeError:
                records_iter = [records]
        for rec in records_iter:
            ratio = _extract_ratio(rec)
            if ratio is None:
                skipped += 1
            else:
                ratios.append(ratio)
    n = len(ratios)
    source = SourceRef.user(
        "投后实绩经验贝叶斯校准（经用户确认生效）",
        note="建议系数来自用户回填的历史实绩与模型预测比值，未经用户显式确认不会生效",
    )
    if n == 0:
        return {
            "category_key": str(category_key or "generic"),
            "n": 0,
            "skipped": skipped,
            "ratios": [],
            "median_ratio": None,
            "mean_ratio": None,
            "std_ratio": None,
            "raw_theta": None,
            "shrinkage_k": k,
            "suggested_factor": 1.0,
            "effective_factor": 1.0,
            "clamp_min": clamp_min,
            "clamp_max": clamp_max,
            "clamped": False,
            "sufficient_for_suggestion": False,
            "suggestion_available": False,
            "requires_user_confirmation": True,
            "confirmed": bool(confirmed),
            "applied": False,
            "persisted": False,
            "source": source,
            "note": "没有可用的实绩/预测比值记录，建议系数保持 1.0（未生效）。",
        }

    theta_raw = float(median(ratios))
    mean = sum(ratios) / n
    variance = sum((x - mean) ** 2 for x in ratios) / n
    std = math.sqrt(variance)
    if n + k > 0:
        shrunk = (n / (n + k)) * theta_raw + (k / (n + k)) * 1.0
    else:
        shrunk = 1.0
    suggested = _clamp(shrunk, clamp_min, clamp_max)
    clamped = abs(suggested - shrunk) > 1e-9
    sufficient = n >= min_records
    applied = bool(confirmed and sufficient)
    effective = suggested if applied else 1.0
    if n == 1:
        shrinkage_text = f"单样本向 1.0 收缩（n={n}, k={k:g}，权重 {n / (n + k):.1%}）"
    else:
        shrinkage_text = f"经验贝叶斯收缩（n={n}, k={k:g}，样本权重 {n / (n + k):.1%}）"
    note_parts = [
        f"实测/预测比值中位数 {theta_raw:.4f}（均值 {mean:.4f}，标准差 {std:.4f}）",
        f"{shrinkage_text} → 建议系数 {suggested:.4f}",
        f"安全夹紧范围 [{clamp_min:.2f}, {clamp_max:.2f}]"
        + ("（已触发夹紧）" if clamped else ""),
    ]
    if not sufficient:
        note_parts.append(
            f"当前仅 {n} 条记录（< {min_records} 条门槛），仅作提示、不展示全局建议按钮"
        )
    if applied:
        note_parts.append("已按用户显式确认生效（仅本次调用返回，不改写全局 YAML 配置）")
    else:
        note_parts.append("未经用户显式确认不自动生效（effective_factor=1.0）")
    return {
        "category_key": str(category_key or "generic"),
        "n": n,
        "skipped": skipped,
        "ratios": [round(x, 6) for x in ratios],
        "median_ratio": round(theta_raw, 6),
        "mean_ratio": round(mean, 6),
        "std_ratio": round(std, 6),
        "raw_theta": round(theta_raw, 6),
        "shrinkage_k": k,
        "sample_weight": round(n / (n + k), 6) if n + k > 0 else 0.0,
        "suggested_factor": round(suggested, 6),
        "effective_factor": round(effective, 6),
        "clamp_min": clamp_min,
        "clamp_max": clamp_max,
        "clamped": clamped,
        "sufficient_for_suggestion": sufficient,
        "suggestion_available": sufficient,
        "requires_user_confirmation": True,
        "confirmed": bool(confirmed),
        "applied": applied,
        "persisted": False,
        "source": source,
        "note": "；".join(note_parts) + "。",
    }


def _as_version(value: Any) -> PlanVersion:
    if isinstance(value, PlanVersion):
        return value
    if isinstance(value, Mapping) and value:
        try:
            return PlanVersion.from_dict(value)
        except Exception as exc:
            raise RiaValidationError(f"版本信息无法解析：{exc}") from exc
    raise RiaValidationError("actual_to_reference_store 需要有效的 PlanVersion 或版本字典")


def actual_to_reference_store(
    version: Any,
    actuals: Sequence[Mapping[str, Any]],
    *,
    months: Optional[int] = None,
    config: Optional[Mapping[str, Any]] = None,
) -> ReferenceStore:
    """把已开业门店版本近 m 个稳态月实绩 + 原快照指数打包为标准 ``ReferenceStore``。"""
    cfg = load_feedback_config(config)
    version_obj = _as_version(version)
    if isinstance(actuals, Mapping):
        actual_list = [actuals]
    elif actuals is None:
        actual_list = []
    else:
        try:
            actual_list = [a for a in actuals if isinstance(a, Mapping)]
        except TypeError:
            actual_list = []
    if not actual_list:
        raise RiaValidationError("生成参考店至少需要 1 条月度实绩记录")
    snapshot = version_obj.snapshot
    if not isinstance(snapshot, SiteSnapshot):
        raise RiaValidationError("生成参考店需要版本包含点位快照（snapshot）")
    traffic_index = snapshot_traffic_index(snapshot)
    if traffic_index is None or traffic_index <= 0:
        raise RiaValidationError("原点位快照缺少有效日均客流指数，无法按同口径生成参考店")
    window = months if months is not None else int(cfg.get("actuals_window_months", 3) or 3)
    if window <= 0:
        raise RiaValidationError("取实绩窗口月数 months 需为正整数")

    def _month_key(row: Mapping[str, Any]) -> str:
        return str(row.get("month") or "")

    ordered = sorted(actual_list, key=_month_key)
    selected = ordered[-int(window):]
    q_values: list[float] = []
    aov_values: list[float] = []
    revenue_values: list[float] = []
    for idx, row in enumerate(selected):
        q = _as_float(row.get("actual_daily_customers"))
        aov = _as_float(row.get("actual_aov"))
        rev = _as_float(row.get("actual_monthly_revenue"))
        if q is None or aov is None or rev is None:
            raise RiaValidationError(
                f"第 {idx + 1} 条实绩缺少 actual_daily_customers / actual_aov / actual_monthly_revenue"
            )
        if q < 0 or aov < 0 or rev < 0:
            raise RiaValidationError(f"第 {idx + 1} 条实绩的客流/客单价/营收不能为负数")
        q_values.append(q)
        aov_values.append(aov)
        revenue_values.append(rev)
    n = len(selected)
    avg_daily = sum(q_values) / n
    avg_aov = sum(aov_values) / n
    avg_revenue = sum(revenue_values) / n
    if avg_daily <= 0:
        raise RiaValidationError("实绩日客流均值需 > 0，才能生成参考店校准")

    monthly_rent: Optional[float] = None
    if version_obj.params is not None:
        rent_val = _as_float(version_obj.params.monthly_rent)
        if rent_val is not None and rent_val > 0:
            monthly_rent = rent_val
    if monthly_rent is None and version_obj.calc is not None:
        rent_item = version_obj.calc.monthly_item("rent")
        if rent_item is not None and rent_item.amount > 0:
            monthly_rent = float(rent_item.amount)

    site = snapshot.site
    name_base = str(site.name or version_obj.label or "已开业门店").strip()
    latest_month = str(selected[-1].get("month") or version_obj.snapshot.month or "")
    months_text = "、".join(str(r.get("month") or "—") for r in selected)
    city = str(site.city or "")
    if not city and version_obj.profile is not None and version_obj.profile.city:
        city = str(version_obj.profile.city)
    source = SourceRef.user(
        "投后实绩回流（用户录入月度实绩，经确认转为参考店）",
        note=f"取近 {n} 个稳态月（{months_text}）均值；指数取自原快照日均指数，同口径用于新候选点",
    )
    note = (
        f"由 {n} 条月度实绩均值生成：日客流 {avg_daily:.2f} 人/日、客单价 {avg_aov:.2f} 元、"
        f"月营收 {avg_revenue:,.2f} 元；客流指数取原快照 {float(traffic_index):.2f}（相同统计口径）；"
        "需用户核实并在新店评估中显式选用。"
    )
    return ReferenceStore(
        daily_customers=round(avg_daily, 4),
        traffic_index=float(traffic_index),
        average_order_value=round(avg_aov, 4),
        monthly_revenue=round(avg_revenue, 2),
        monthly_rent=monthly_rent,
        store_name=f"{name_base}（投后实绩参考店）",
        city=city,
        month=latest_month or None,
        source=source,
        note=note,
    )
