"""P1-1 双渠道（堂食 + 外卖）与门店产能上限模型（纯函数，确定性，无第三方依赖）。

对应 ``docs/plans/P1_DECISION_UPGRADE_PLAN.md`` §3.1：

- **渠道默认配置**（``channel_defaults``）：外卖订单占比（按店型）、外卖客单价系数、
  外卖平台有效扣点（仅作用于外卖营收）、单均外卖包材费、骑行可达参考面积；
- **产能上限**（``capacity``）：``Q_max = min(面积 × max_orders_per_sqm_day,
  员工数 × max_orders_per_employee_day)``（面积或员工为 0 时仅取有效项）；
  默认**只做诊断**（``cap_at_capacity=False``），显式开启才把日客流档位截断到 ``Q_max``；
- **骑行可达圈**：读取 ``snapshot.reach.bike``（10 分钟，``snapshot_reach_area_km2``），
  按 ``clamp((bike_area / ref)^0.20, 0.85, 1.15)`` 调节外卖需求；缺失时返回 1.0 + 警告；
- **双渠道营收拆分**（``evaluate_channels``）：
  ``dine_in_orders = q × (1 − share)``；``delivery_orders = q × share × bike_factor``；
  月营收 = 堂食单量 × 客单价 × 天数 + 外卖单量 × (客单价 × delivery_aov_multiplier) × 天数。

配置来源：``config/category_profiles.yaml``（各品类的 ``channel_defaults`` / ``capacity`` /
``seasonality_curve``）；可由 ``params.extras["channel_model"]`` 覆盖
（``enabled`` / ``delivery_share`` / ``delivery_aov_multiplier`` / ``delivery_commission_rate`` /
``packaging_cost_per_order`` / ``cap_at_capacity`` / ``bike_minutes`` 等）。
所有数值均为示例假设（非官方统计、非实时），不构成承诺。
"""
from __future__ import annotations

import math
from typing import Any, Mapping, Optional

from ria.contracts import RangeValue, RiaValidationError, SiteSnapshot, snapshot_reach_area_km2
from ria.revenue.benchmarks import CATEGORY_ALIASES, DEFAULT_CATEGORY_KEY

__all__ = [
    "DEFAULT_CHANNEL_DEFAULTS",
    "DEFAULT_CAPACITY_CONFIG",
    "DEFAULT_SEASONALITY_CURVE",
    "resolve_category_key",
    "resolve_category_p1_config",
    "resolve_delivery_share",
    "normalize_channel_model_overrides",
    "compute_capacity_limit",
    "evaluate_capacity",
    "cap_daily_range",
    "compute_bike_reach_factor",
    "evaluate_channels",
    "channel_calc_payload",
]

DEFAULT_CHANNEL_DEFAULTS: dict[str, Any] = {
    "default_delivery_share": {"mall": 0.25, "community": 0.35, "street": 0.33, "default": 0.30},
    "delivery_aov_multiplier": 1.10,
    "delivery_commission_rate_default": 0.19,
    "packaging_cost_per_order": 1.80,
    "bike_area_reference_km2": 5.0,
}

DEFAULT_CAPACITY_CONFIG: dict[str, Any] = {
    "max_orders_per_sqm_day": 8.0,
    "max_orders_per_employee_day": 90.0,
}

DEFAULT_SEASONALITY_CURVE: list[float] = [1.0] * 12

#: 骑行可达修正默认系数（与 DEFAULT_MODEL_CONFIG 保持同口径）
BIKE_REACH_ELASTICITY = 0.20
BIKE_REACH_MIN = 0.85
BIKE_REACH_MAX = 1.15
BIKE_DEFAULT_MINUTES = 10.0
DEFAULT_CHANNEL_ROUND_DIGITS = 2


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


def _clamp(value: float, low: float, high: float) -> float:
    if low > high:
        low, high = high, low
    return max(low, min(high, value))


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) != 0.0
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on", "y", "是", "开启")
    return False


def _profile_sources(category_key: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """从 ``fit.resolve_category_profile`` 取该品类的 P1 配置（缺失字段用模块兜底）。"""
    from ria.revenue.fit import resolve_category_profile

    profile = resolve_category_profile(category_key)
    raw_channel = profile.get("channel_defaults")
    raw_capacity = profile.get("capacity")
    channel = dict(DEFAULT_CHANNEL_DEFAULTS)
    if isinstance(raw_channel, Mapping):
        for key, value in raw_channel.items():
            if value is not None:
                channel[str(key)] = value
    capacity = dict(DEFAULT_CAPACITY_CONFIG)
    if isinstance(raw_capacity, Mapping):
        for key, value in raw_capacity.items():
            if value is not None:
                capacity[str(key)] = value
    return channel, capacity


def resolve_category_key(category_raw: Any) -> str:
    """把中文/英文品类名归一为 ``config/category_profiles.yaml`` 的品类键。"""
    text = str(category_raw or "").strip()
    if not text:
        return DEFAULT_CATEGORY_KEY
    alias = CATEGORY_ALIASES.get(text) or CATEGORY_ALIASES.get(text.lower())
    if alias:
        return alias
    return DEFAULT_CATEGORY_KEY


def resolve_category_p1_config(
    category_key: Optional[str],
) -> dict[str, dict[str, Any]]:
    """返回该品类的 ``channel_defaults`` / ``capacity`` / ``seasonality_curve``（含兜底）。"""
    key = resolve_category_key(category_key)
    channel, capacity = _profile_sources(key)
    from ria.revenue.fit import resolve_category_profile

    profile = resolve_category_profile(key)
    curve_raw = profile.get("seasonality_curve")
    curve: Optional[list[float]] = None
    if isinstance(curve_raw, (list, tuple)) and len(curve_raw) == 12:
        parsed = [_as_float(v) for v in curve_raw]
        if all(v is not None and float(v) > 0 for v in parsed):
            curve = [float(v) for v in parsed]  # type: ignore[arg-type]
    if curve is None:
        curve = list(DEFAULT_SEASONALITY_CURVE)
    return {
        "category_key": key,  # type: ignore[dict-item]
        "channel_defaults": channel,
        "capacity": capacity,
        "seasonality_curve": curve,
    }


def resolve_delivery_share(
    defaults: Mapping[str, Any], store_type: Optional[str], override: Any = None
) -> tuple[float, str]:
    """外卖订单占比：显式 override 优先，其次按店型取品类默认，最后 default。"""
    num = _as_float(override)
    if num is not None:
        return _clamp(num, 0.0, 1.0), "override"
    raw = defaults.get("default_delivery_share")
    if isinstance(raw, Mapping):
        store_key = str(store_type or "").strip().lower()
        if store_key and store_key in raw:
            fallback = _as_float(raw.get(store_key))
            if fallback is not None:
                return _clamp(fallback, 0.0, 1.0), f"category_default:{store_key}"
        if "default" in raw:
            fallback = _as_float(raw.get("default"))
            if fallback is not None:
                return _clamp(fallback, 0.0, 1.0), "category_default:default"
    fallback = _as_float(raw)
    if fallback is not None:
        return _clamp(fallback, 0.0, 1.0), "category_default"
    base = _as_float(DEFAULT_CHANNEL_DEFAULTS.get("default_delivery_share", {}).get("default"))  # type: ignore[union-attr]
    return (base if base is not None else 0.30), "module_default"


def normalize_channel_model_overrides(
    raw: Any, *, store_type: Optional[str], category_key: Optional[str]
) -> dict[str, Any]:
    """把 ``params.extras["channel_model"]`` 规范化为统一字段（不修改入参）。"""
    p1 = resolve_category_p1_config(category_key)
    defaults = p1["channel_defaults"]
    cfg = raw if isinstance(raw, Mapping) else {}
    enabled = _as_bool(cfg.get("enabled"))
    share, share_source = resolve_delivery_share(defaults, store_type, cfg.get("delivery_share"))
    aov_mult = _as_float(cfg.get("delivery_aov_multiplier"))
    if aov_mult is None:
        aov_mult = _as_float(defaults.get("delivery_aov_multiplier")) or 1.0
    aov_mult = max(0.1, aov_mult)
    commission = _as_float(cfg.get("delivery_commission_rate"))
    if commission is None:
        commission = _as_float(defaults.get("delivery_commission_rate_default"))
    commission = _clamp(commission if commission is not None else 0.0, 0.0, 1.0)
    packaging = _as_float(cfg.get("packaging_cost_per_order"))
    if packaging is None:
        packaging = _as_float(defaults.get("packaging_cost_per_order")) or 0.0
    packaging = max(0.0, packaging)
    ref_km2 = _as_float(cfg.get("bike_area_reference_km2"))
    if ref_km2 is None:
        ref_km2 = _as_float(defaults.get("bike_area_reference_km2")) or 5.0
    ref_km2 = ref_km2 if ref_km2 > 0 else 5.0
    bike_minutes = _as_float(cfg.get("bike_minutes"))
    if bike_minutes is None or bike_minutes <= 0:
        bike_minutes = BIKE_DEFAULT_MINUTES
    return {
        "enabled": enabled,
        "delivery_share": round(share, 6),
        "delivery_share_source": share_source,
        "delivery_aov_multiplier": round(aov_mult, 6),
        "delivery_commission_rate": round(commission, 6),
        "packaging_cost_per_order": round(packaging, 4),
        "bike_area_reference_km2": round(ref_km2, 4),
        "bike_minutes": round(bike_minutes, 2),
        "cap_at_capacity": _as_bool(cfg.get("cap_at_capacity")),
    }


def compute_capacity_limit(
    store_area: Any,
    employees: Any,
    *,
    category_key: Optional[str] = None,
    overrides: Optional[Mapping[str, Any]] = None,
    capacity_cfg: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """门店日产能上限 ``Q_max = min(面积 × c_sqm, 员工 × c_emp)``（仅有效项参与）。"""
    p1 = resolve_category_p1_config(category_key)
    cfg = dict(p1["capacity"])
    if isinstance(capacity_cfg, Mapping):
        for key in ("max_orders_per_sqm_day", "max_orders_per_employee_day"):
            num = _as_float(capacity_cfg.get(key))
            if num is not None and num > 0:
                cfg[key] = num
    if isinstance(overrides, Mapping):
        for key in ("max_orders_per_sqm_day", "max_orders_per_employee_day"):
            num = _as_float(overrides.get(key))
            if num is not None and num > 0:
                cfg[key] = num
    c_sqm = _as_float(cfg.get("max_orders_per_sqm_day")) or 0.0
    c_emp = _as_float(cfg.get("max_orders_per_employee_day")) or 0.0
    area = _as_float(store_area) or 0.0
    emp = _as_float(employees) or 0.0
    area_capacity = area * c_sqm if area > 0 and c_sqm > 0 else None
    employee_capacity = emp * c_emp if emp > 0 and c_emp > 0 else None
    candidates = [v for v in (area_capacity, employee_capacity) if v is not None and v > 0]
    qmax = min(candidates) if candidates else None
    limiting = None
    if qmax is not None:
        if area_capacity is not None and abs(qmax - area_capacity) < 1e-9:
            limiting = "area"
        if employee_capacity is not None and abs(qmax - employee_capacity) < 1e-9:
            limiting = "area_and_employee" if limiting == "area" else "employee"
    return {
        "category_key": p1["category_key"],
        "store_area": round(area, 2),
        "employees": round(emp, 2),
        "max_orders_per_sqm_day": c_sqm,
        "max_orders_per_employee_day": c_emp,
        "area_capacity": round(area_capacity, 2) if area_capacity is not None else None,
        "employee_capacity": round(employee_capacity, 2) if employee_capacity is not None else None,
        "max_daily_orders": round(qmax, 2) if qmax is not None else None,
        "limiting_factor": limiting,
    }


def cap_daily_range(
    daily_range: RangeValue, max_daily_orders: float, *, source: Any = None, note: str = ""
) -> RangeValue:
    """把日客流低/中/高三档截断到 ``Q_max``（保持低 ≤ 中 ≤ 高）。"""
    cap = max(0.0, float(max_daily_orders))
    low = min(float(daily_range.low), cap)
    base = min(float(daily_range.base), cap)
    high = min(float(daily_range.high), cap)
    capped = any(float(v) > cap for v in (daily_range.low, daily_range.base, daily_range.high))
    suffix = f"；受门店面积/人力产能上限封顶（Q_max={cap:,.2f} 单/日）" if capped else ""
    return RangeValue(
        round(low, 2),
        round(base, 2),
        round(high, 2),
        unit=daily_range.unit or "人/日",
        source=source if source is not None else daily_range.source,
        note=(note or daily_range.note or "") + suffix,
    )


def evaluate_capacity(
    daily_range: RangeValue,
    capacity_limit: Mapping[str, Any],
    *,
    cap_at_capacity: bool = False,
    source: Any = None,
) -> dict[str, Any]:
    """产能健康度诊断（可选封顶）：``exceeded`` ∈ none / high_only / base。"""
    qmax = _as_float(capacity_limit.get("max_daily_orders"))
    base_q = float(daily_range.base)
    high_q = float(daily_range.high)
    low_q = float(daily_range.low)
    warnings: list[str] = []
    info: dict[str, Any] = {
        **dict(capacity_limit),
        "available": qmax is not None and qmax > 0,
        "cap_at_capacity": bool(cap_at_capacity),
        "max_daily_orders": round(qmax, 2) if qmax else None,
        "daily_customers_low": round(low_q, 2),
        "daily_customers_base": round(base_q, 2),
        "daily_customers_high": round(high_q, 2),
        "utilization_ratio": round(base_q / qmax, 4) if qmax else None,
        "utilization_ratio_high": round(high_q / qmax, 4) if qmax else None,
        "exceeded": "none",
        "exceeded_level": None,
        "capped": False,
        "capped_daily_range": None,
        "warnings": warnings,
    }
    if not qmax or qmax <= 0:
        info["note"] = "门店面积/员工数或产能参数不足，未计算产能上限（需补充面积或员工数）。"
        return info
    if base_q > qmax:
        info["exceeded"] = "base"
        info["exceeded_level"] = "high"
        warnings.append(
            f"预估中位日客流 {base_q:,.2f} 超过门店产能上限 Q_max={qmax:,.2f} 单/日"
            f"（利用率 {base_q / qmax:.0%}）：按当前面积/人力无法承接该客流，需扩大面积/增员或下调客流假设。"
        )
    elif high_q > qmax:
        info["exceeded"] = "high_only"
        info["exceeded_level"] = "medium"
        warnings.append(
            f"预估高档日客流 {high_q:,.2f} 超过门店产能上限 Q_max={qmax:,.2f} 单/日"
            f"（中位利用率 {base_q / qmax:.0%}）：高峰时段可能排队流失，需评估增员/动线优化。"
        )
    limiting = capacity_limit.get("limiting_factor")
    limiting_label = {"area": "面积", "employee": "员工数", "area_and_employee": "面积与员工数"}.get(
        str(limiting), "面积/员工"
    )
    info["note"] = (
        f"日产能上限 Q_max={qmax:,.2f} 单/日（限制因素：{limiting_label}；面积产能 "
        f"{capacity_limit.get('area_capacity')}、员工产能 {capacity_limit.get('employee_capacity')}）"
    )
    if cap_at_capacity:
        capped_range = cap_daily_range(daily_range, qmax, source=source)
        info["capped"] = True
        info["capped_daily_range"] = {
            "low": capped_range.low,
            "base": capped_range.base,
            "high": capped_range.high,
        }
        if info["exceeded"] != "none":
            warnings.append(
                f"已按「产能上限封顶」把日客流低/中/高档位截断至 Q_max={qmax:,.2f} 单/日"
                "（cap_at_capacity=True）；受门店面积/人力产能上限封顶。"
            )
    return info


def compute_bike_reach_factor(
    snapshot: Optional[SiteSnapshot],
    *,
    reference_km2: float = 5.0,
    minutes: float = 10.0,
    elasticity: float = BIKE_REACH_ELASTICITY,
    factor_min: float = BIKE_REACH_MIN,
    factor_max: float = BIKE_REACH_MAX,
) -> dict[str, Any]:
    """骑行可达圈 → 外卖需求修正系数 ``clamp((bike_area / ref)^0.20, 0.85, 1.15)``。"""
    area: Optional[float] = None
    if isinstance(snapshot, SiteSnapshot):
        area = snapshot_reach_area_km2(snapshot, mode="bike", minutes=minutes)
    warning = ""
    if area is None or area <= 0:
        return {
            "bike_area_km2": None,
            "reference_km2": round(float(reference_km2), 4),
            "factor": 1.0,
            "available": False,
            "warning": (
                "缺少骑行可达圈数据（reach.bike），外卖需求可达修正按 1.0 处理；"
                "可在位置快照 reach.bike 或 RIA_LOCATION_REACH_MODES 中补齐。"
            ),
        }
    ref = float(reference_km2) if reference_km2 and reference_km2 > 0 else 5.0
    raw = (float(area) / ref) ** max(0.0, float(elasticity))
    factor = _clamp(raw, factor_min, factor_max)
    if abs(raw - factor) > 1e-9:
        warning = (
            f"骑行可达面积 {float(area):.3f} km² 相对参考 {ref:.2f} km² 的修正已夹紧到 "
            f"[{factor_min:.2f}, {factor_max:.2f}]（未夹紧值 {raw:.3f}）。"
        )
    return {
        "bike_area_km2": round(float(area), 4),
        "reference_km2": round(ref, 4),
        "raw_factor": round(raw, 4),
        "factor": round(factor, 4),
        "available": True,
        "warning": warning,
    }


def evaluate_channels(
    *,
    snapshot: Optional[SiteSnapshot],
    category_key: Optional[str],
    store_type: Optional[str],
    days: float,
    daily_range: RangeValue,
    aov_range: RangeValue,
    channel_model: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """双渠道营收拆分（堂食 + 外卖）与共享配置（每次 ``estimate()`` 都调用）。

    未开启（``channel_model.enabled`` 非真）时返回 ``enabled=False`` 与默认参考值，
    不改变既有营收口径；开启时返回低/中/高三档渠道拆分与新月营收档位。
    """
    cfg = normalize_channel_model_overrides(
        channel_model, store_type=store_type, category_key=category_key
    )
    bike = compute_bike_reach_factor(
        snapshot,
        reference_km2=cfg["bike_area_reference_km2"],
        minutes=cfg["bike_minutes"],
    )
    warnings: list[str] = []
    if cfg["enabled"] and bike.get("warning"):
        warnings.append(str(bike["warning"]))
    share = float(cfg["delivery_share"])
    dine_in_share = 1.0 - share
    mult = float(cfg["delivery_aov_multiplier"])
    bike_factor = float(bike["factor"])
    # 单位客流（1 单堂食等效需求）产生的月营收：堂食 + 外卖（含骑行可达修正与外卖客单价系数）
    revenue_per_demand = dine_in_share * 1.0 + share * bike_factor * mult
    levels: dict[str, dict[str, float]] = {}
    rev_levels: dict[str, float] = {}
    for level in ("low", "base", "high"):
        q = float(getattr(daily_range, level))
        aov = float(getattr(aov_range, level))
        dine_in_orders = q * dine_in_share
        delivery_orders = q * share * bike_factor
        dine_in_revenue = dine_in_orders * aov * float(days)
        delivery_revenue = delivery_orders * (aov * mult) * float(days)
        total_revenue = dine_in_revenue + delivery_revenue
        total_orders = dine_in_orders + delivery_orders
        levels[level] = {
            "daily_customers": round(q, 4),
            "dine_in_daily_orders": round(dine_in_orders, 4),
            "delivery_daily_orders": round(delivery_orders, 4),
            "total_daily_orders": round(total_orders, 4),
            "dine_in_monthly_revenue": round(dine_in_revenue, 2),
            "delivery_monthly_revenue": round(delivery_revenue, 2),
            "monthly_revenue": round(total_revenue, 2),
            "delivery_revenue_share": round(
                delivery_revenue / total_revenue, 6) if total_revenue > 0 else 0.0,
        }
        rev_levels[level] = total_revenue
    base_level = levels["base"]
    base_daily = float(daily_range.base)
    delivery_share_base = (
        base_level["delivery_monthly_revenue"] / base_level["monthly_revenue"]
        if base_level["monthly_revenue"] > 0
        else 0.0
    )
    return {
        "enabled": bool(cfg["enabled"]),
        "category_key": resolve_category_key(category_key),
        "delivery_share": round(share, 6),
        "delivery_share_source": cfg["delivery_share_source"],
        "dine_in_share": round(dine_in_share, 6),
        "delivery_aov_multiplier": round(mult, 6),
        "delivery_commission_rate": cfg["delivery_commission_rate"],
        "packaging_cost_per_order": cfg["packaging_cost_per_order"],
        "bike_minutes": cfg["bike_minutes"],
        "bike_area_reference_km2": cfg["bike_area_reference_km2"],
        "bike_area_km2": bike["bike_area_km2"],
        "bike_reach_factor": round(bike_factor, 4),
        "bike_reach_available": bool(bike["available"]),
        "cap_at_capacity": bool(cfg["cap_at_capacity"]),
        "revenue_per_demand": round(revenue_per_demand, 6),
        "delivery_aov_multiplier_applied": round(mult * bike_factor, 6),
        "levels": levels,
        "monthly_revenue_levels": {
            k: round(v, 2) for k, v in rev_levels.items()
        },
        "dine_in_daily_orders": base_level["dine_in_daily_orders"],
        "delivery_daily_orders": base_level["delivery_daily_orders"],
        "total_daily_orders": base_level["total_daily_orders"],
        "monthly_delivery_orders": round(
            base_level["delivery_daily_orders"] * float(days), 2
        ),
        "monthly_delivery_revenue": base_level["delivery_monthly_revenue"],
        "delivery_revenue_share": round(delivery_share_base, 6),
        "base_daily_customers": round(base_daily, 4),
        "days": float(days),
        "warnings": warnings,
        "note": (
            "双渠道拆分（示例假设）：外卖订单占比 "
            f"{share:.0%}（{cfg['delivery_share_source']}）、外卖客单价系数 {mult:.2f}、"
            f"骑行可达修正 {bike_factor:.3f}（骑行 {cfg['bike_minutes']:.0f} 分钟面积 "
            f"{bike['bike_area_km2'] if bike['bike_area_km2'] is not None else '缺失'} km² ÷ 参考 "
            f"{cfg['bike_area_reference_km2']:.1f} km²）；平台佣金仅按外卖营收计提（费率 "
            f"{cfg['delivery_commission_rate']:.1%}），包材按外卖单量 × "
            f"{cfg['packaging_cost_per_order']:.2f} 元/单 计。"
            if cfg["enabled"]
            else "双渠道未开启（channel_model.enabled=False）：仅保留品类默认参考值，不改变营收口径。"
        ),
    }


def channel_calc_payload(channels_info: Mapping[str, Any]) -> dict[str, Any]:
    """把已解析的渠道信息转成 ``CostParams.extras["channel_model"]`` 可消费字段（供 calc 引擎）。"""
    return {
        "enabled": bool(channels_info.get("enabled")),
        "delivery_share": float(channels_info.get("delivery_share") or 0.0),
        "delivery_aov_multiplier": float(channels_info.get("delivery_aov_multiplier") or 1.0),
        "bike_reach_factor": float(channels_info.get("bike_reach_factor") or 1.0),
        "delivery_commission_rate": float(channels_info.get("delivery_commission_rate") or 0.0),
        "packaging_cost_per_order": float(channels_info.get("packaging_cost_per_order") or 0.0),
        "cap_at_capacity": bool(channels_info.get("cap_at_capacity")),
        "delivery_revenue_share": float(channels_info.get("delivery_revenue_share") or 0.0),
        "monthly_delivery_revenue": float(channels_info.get("monthly_delivery_revenue") or 0.0),
        "monthly_delivery_orders": float(channels_info.get("monthly_delivery_orders") or 0.0),
    }
