"""T3 位置 → 经营假设模型（指数 → 客流/客单价/营收区间）。

冻结入口::

    from ria.revenue import estimate
    est = estimate(snapshot, profile, params=None, reference_store=None) -> RevenueEstimate

设计原则（对应并行开发计划 T3 任务卡与 docs/notes/T3.md）：
1. **指数不是人数**：所有输出都是 ``RangeValue(low, base, high)``，且明确说明指数仅用于
   相对热度/校准，不直接换算人数。
2. **校准优先级**：参考店校准（同品牌/同品类参考店日客流 + 指数）→ 显式锚点 × 品类基准
   相对热度（站点指数 ÷ 显式锚点）→ 未校准（相对热度=1 且必须给出警告）。
   品类内置配置锚点**默认不生效**，仅当显式 opt-in（``use_category_anchor=True``）时才启用，
   避免用示例小尺度锚点隐式校准真实 MCP 量级指数。
3. **日型/时段**：``daily_traffic`` 按营业日历权重加权成综合指数（进入模型）；
   ``hourly_traffic`` 识别高峰时段并写进假设/extra（不直接换算人数）。
4. **竞争/可达修正**：同类点位密度 → 温和下调（竞争增强不抬高营收）；
   步行 15 分钟可达面积 → 温和修正（社区店权重更高）。
5. **客单价**：品类基准区间 × 消费水平画像有限调整（上限 ±18%，配置化）；
   参考店/用户输入的客单价可作为锚点。
6. **可追溯**：每个区间带 ``SourceRef``；``assumptions`` 每条带 ``SourceRef``；
   缺少数据/未校准/示例数据（mock）都会进入 ``warnings``。

配置覆盖：``params.extras["revenue_model"]``（或直接放在 ``extras`` / ``profile.extra`` /
``snapshot.extra`` 顶层的同名键；优先级 params > profile > snapshot），如
``anchor_traffic_index``、``use_category_anchor``、``day_type_weights``、
``category_benchmark`` 等。
"""
from __future__ import annotations

import copy
import math
import re
from typing import Any, Mapping, Optional, Sequence

from ria.contracts import (
    Assumption,
    CostParams,
    RangeValue,
    ReferenceStore,
    RevenueEstimate,
    RiaValidationError,
    SiteSnapshot,
    SourceRef,
    UserProfile,
    snapshot_competition_count,
    snapshot_competition_density,
    snapshot_day_traffic,
    snapshot_demographic,
    snapshot_traffic_index,
    snapshot_walk_area_km2,
)
from ria.revenue.benchmarks import (
    ANCHOR_OVERRIDE_KEYS,
    CATEGORY_ALIASES,
    CATEGORY_BENCHMARKS,
    DEFAULT_CATEGORY_KEY,
    DEFAULT_MODEL_CONFIG,
    MODEL_VERSION,
    OVERRIDABLE_CONFIG_KEYS,
)

_CALIBRATION_REFERENCE = "reference_store"
_CALIBRATION_BENCHMARK = "category_benchmark"
_CALIBRATION_UNCALIBRATED = "uncalibrated"


# ===========================================================================
# 输入归一化
# ===========================================================================


def _as_snapshot(value: Any) -> SiteSnapshot:
    if isinstance(value, SiteSnapshot):
        return value
    if isinstance(value, Mapping):
        return SiteSnapshot.from_dict(value)
    raise RiaValidationError("snapshot 必须是 SiteSnapshot 或 Mapping，不能为空或其他类型")


def _as_profile(value: Any) -> UserProfile:
    if value is None:
        return UserProfile()
    if isinstance(value, UserProfile):
        return value
    if isinstance(value, Mapping):
        return UserProfile.from_dict(value)
    raise RiaValidationError("profile 必须是 UserProfile、Mapping 或 None")


def _as_params(value: Any) -> CostParams:
    if value is None:
        return CostParams()
    if isinstance(value, CostParams):
        return value
    if isinstance(value, Mapping):
        return CostParams.from_dict(value)
    raise RiaValidationError("params 必须是 CostParams、Mapping 或 None")


def _as_reference_store(value: Any) -> Optional[ReferenceStore]:
    if value is None:
        return None
    if isinstance(value, ReferenceStore):
        return value
    if isinstance(value, Mapping):
        return ReferenceStore.from_dict(value)
    raise RiaValidationError("reference_store 必须是 ReferenceStore、Mapping 或 None")


def _to_float(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    num: Optional[float] = None
    if isinstance(value, (int, float)):
        num = float(value)
    elif isinstance(value, str):
        try:
            num = float(value.strip())
        except ValueError:
            return None
    if num is None or not math.isfinite(num):
        return None
    return num


def _to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) != 0.0
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on", "y", "是", "开启")
    return False


def _clamp(value: float, low: float, high: float) -> float:
    if low > high:
        low, high = high, low
    return max(low, min(high, value))


def _cfg_num(config: Mapping[str, Any], key: str, default: float) -> float:
    value = _to_float(config.get(key))
    return default if value is None else value


def _make_range(
    low: float,
    base: float,
    high: float,
    *,
    unit: str = "",
    source: Optional[SourceRef] = None,
    note: str = "",
    digits: int = 2,
    minimum: float = 0.0,
) -> RangeValue:
    """构造有序 RangeValue：四舍五入后强制 low ≤ base ≤ high（并对数值取下限）。"""
    vals = [round(max(minimum, float(v)), digits) for v in (low, base, high)]
    lo, ba, hi = vals
    if lo > ba:
        lo = ba
    if hi < ba:
        hi = ba
    return RangeValue(lo, ba, hi, unit=unit, source=source, note=note)


# ===========================================================================
# 覆盖配置与品类基准
# ===========================================================================


def _extract_overrides(
    profile: UserProfile, params: CostParams, snapshot: SiteSnapshot
) -> dict[str, Any]:
    """合并 snapshot.extra / profile.extra / params.extras 里的营收模型覆盖。

    优先级：params.extras > profile.extra > snapshot.extra（后者先写入、前者覆盖）。
    """
    merged: dict[str, Any] = {}

    def _merge(container: Any) -> None:
        if not isinstance(container, Mapping):
            return
        nested = container.get("revenue_model")
        if isinstance(nested, Mapping):
            for key, value in nested.items():
                merged[str(key)] = value
        for key, value in container.items():
            if (
                key in OVERRIDABLE_CONFIG_KEYS
                or key in ANCHOR_OVERRIDE_KEYS
                or key in ("category_benchmark", "category", "use_category_anchor")
            ):
                merged[str(key)] = value

    snapshot_extra = getattr(snapshot, "extra", None)
    _merge(snapshot_extra)
    _merge(profile.extra)
    _merge(params.extras)
    return merged


def _build_config(overrides: Mapping[str, Any]) -> dict[str, Any]:
    config = copy.deepcopy(DEFAULT_MODEL_CONFIG)
    for key, value in overrides.items():
        if key not in OVERRIDABLE_CONFIG_KEYS:
            continue
        if key in ("day_type_weights", "reach_store_type_weights"):
            if isinstance(value, Mapping):
                base_map = dict(config.get(key) or {})
                for sub_key, sub_value in value.items():
                    num = _to_float(sub_value)
                    if num is not None and num >= 0:
                        base_map[str(sub_key)] = num
                config[key] = base_map
            continue
        num = _to_float(value)
        if num is not None:
            config[key] = num
    return config


def _range_tuple(value: Any, label: str) -> tuple[float, float, float]:
    if not isinstance(value, Mapping):
        raise RiaValidationError(
            f"{label} 区间缺失或格式非法：需为 Mapping 且包含 low/base/high"
        )
    nums: list[float] = []
    for key in ("low", "base", "high"):
        num = _to_float(value.get(key))
        if num is None:
            raise RiaValidationError(f"{label} 区间缺少数值字段：{key}")
        if num < 0:
            raise RiaValidationError(f"{label} 区间不能为负：{key}={num}")
        nums.append(num)
    lo, ba, hi = nums
    if not (lo <= ba <= hi):
        raise RiaValidationError(
            f"{label} 区间非法：必须满足 low ≤ base ≤ high，收到 low={lo}、base={ba}、high={hi}"
        )
    return (lo, ba, hi)


def _normalize_benchmark_entry(
    raw: Mapping[str, Any],
    *,
    key: str,
    label: str,
    is_override: bool,
    is_fallback: bool = False,
    fallback_reason: str = "",
) -> dict[str, Any]:
    daily = _range_tuple(raw.get("daily_customers"), f"品类基准「{label}」daily_customers")
    aov = _range_tuple(raw.get("average_order_value"), f"品类基准「{label}」average_order_value")
    anchor_raw = raw.get("anchor_traffic_index")
    anchor: Optional[float] = None
    if anchor_raw is not None:
        anchor_num = _to_float(anchor_raw)
        if anchor_num is not None and anchor_num > 0:
            anchor = anchor_num
    return {
        "key": key,
        "label": str(raw.get("label") or label),
        "daily_customers": daily,
        "average_order_value": aov,
        "anchor_traffic_index": anchor,
        "note": str(raw.get("note") or ""),
        "is_override": is_override,
        "is_fallback": is_fallback,
        "fallback_reason": fallback_reason,
    }


def _normalize_category_text(text: Any) -> str:
    return re.sub(r"\s+", "", str(text or "").strip().lower())


def _resolve_category(
    category_raw: Any, overrides: Mapping[str, Any]
) -> dict[str, Any]:
    override_raw = overrides.get("category_benchmark")
    if isinstance(override_raw, Mapping):
        return _normalize_benchmark_entry(
            override_raw,
            key="custom",
            label=str(override_raw.get("label") or category_raw or "自定义品类"),
            is_override=True,
        )

    generic_raw = CATEGORY_BENCHMARKS[DEFAULT_CATEGORY_KEY]
    if category_raw is None or not str(category_raw).strip():
        return _normalize_benchmark_entry(
            generic_raw,
            key=DEFAULT_CATEGORY_KEY,
            label=str(generic_raw["label"]),
            is_override=False,
            is_fallback=True,
            fallback_reason="未提供品类",
        )

    norm = _normalize_category_text(category_raw)
    matched_key = CATEGORY_ALIASES.get(norm)
    if matched_key is None:
        for token in re.split(r"[/、,，|]+", norm):
            token = token.strip()
            if token and token in CATEGORY_ALIASES:
                matched_key = CATEGORY_ALIASES[token]
                break
    if matched_key is None:
        for alias in sorted(CATEGORY_ALIASES, key=len, reverse=True):
            if alias and alias in norm:
                matched_key = CATEGORY_ALIASES[alias]
                break

    if matched_key is not None and matched_key in CATEGORY_BENCHMARKS:
        raw = CATEGORY_BENCHMARKS[matched_key]
        return _normalize_benchmark_entry(
            raw,
            key=matched_key,
            label=str(raw["label"]),
            is_override=False,
        )

    return _normalize_benchmark_entry(
        generic_raw,
        key=DEFAULT_CATEGORY_KEY,
        label=str(generic_raw["label"]),
        is_override=False,
        is_fallback=True,
        fallback_reason=f"未识别品类「{category_raw}」",
    )


def _benchmark_source(bench: Mapping[str, Any]) -> SourceRef:
    if bench["is_override"]:
        return SourceRef.user(
            label="自定义品类基准（params.extras['category_benchmark'] 覆盖）",
            note=str(bench.get("note") or "由上层参数覆盖的品类基准；请确认其依据"),
        )
    label = f"品类基准（示例配置）：{bench['label']}"
    note = str(bench.get("note") or "配置化示例基准，非官方统计")
    if bench.get("is_fallback"):
        note = f"{bench.get('fallback_reason')}；{note}"
    return SourceRef.benchmark(label=label, note=note)


def _resolve_anchor(
    overrides: Mapping[str, Any],
    bench: Mapping[str, Any],
    warnings: list[str],
) -> tuple[Optional[float], Optional[str]]:
    """锚点优先级：显式锚点（snapshot/profile/params）> 自定义基准自带锚点 >
    opt-in 品类配置锚点（use_category_anchor=True）> 无（→ uncalibrated）。

    品类内置配置锚点默认不生效，避免用示例小尺度锚点隐式校准真实 MCP 量级指数。
    """
    for key in ANCHOR_OVERRIDE_KEYS:
        if key not in overrides or overrides.get(key) is None:
            continue
        value = _to_float(overrides.get(key))
        if value is not None and value > 0:
            return float(value), "override"
        warnings.append(
            f"基准指数参数 {key}={overrides.get(key)!r} 无效（需为正数），已忽略。"
        )

    # 用户/上层显式覆盖了品类基准（category_benchmark 映射）且其中带锚点 → 视为显式锚点
    if bench.get("is_override"):
        anchor = bench.get("anchor_traffic_index")
        if anchor is not None and anchor > 0:
            return float(anchor), "override"

    # 仅显式 opt-in 时才使用内置品类配置锚点（示例小尺度锚点默认不生效）
    if _to_bool(overrides.get("use_category_anchor")):
        anchor = bench.get("anchor_traffic_index")
        if anchor is not None and anchor > 0:
            return float(anchor), "config_opt_in"
        warnings.append(
            "已开启 use_category_anchor=True，但当前品类基准没有可用配置锚点，仍按未校准处理。"
        )
    return None, None


# ===========================================================================
# 快照读取辅助（全部经由 ria.contracts 的容错访问器）
# ===========================================================================


def _snapshot_sources(snapshot: SiteSnapshot) -> list[SourceRef]:
    return [s for s in (snapshot.sources or []) if isinstance(s, SourceRef)]


def _find_source(
    snapshot: SiteSnapshot, keywords: Sequence[str], fallback_label: str
) -> SourceRef:
    for src in _snapshot_sources(snapshot):
        haystack = f"{src.tool or ''} {src.label or ''} {src.note or ''} {src.params or ''}"
        if any(keyword in haystack for keyword in keywords):
            return src
    return SourceRef.assumption(
        fallback_label,
        is_mock=bool(snapshot.is_mock),
        note="快照 sources 中未匹配到对应工具来源，按模型假设标注",
    )


def _reference_source(ref: ReferenceStore) -> SourceRef:
    if isinstance(ref.source, SourceRef):
        return ref.source
    return SourceRef.user(
        label="参考店数据（用户提供）",
        note=ref.note or "同品牌/同品类参考店日客流与客流指数，用于校准",
    )


def _resolve_store_type(
    profile: UserProfile, params: CostParams, snapshot: SiteSnapshot
) -> str:
    for value in (
        profile.store_type,
        params.store_type,
        getattr(snapshot.site, "type", None),
    ):
        if value is not None and str(value).strip():
            return str(value).strip()
    return "community"


def _compute_site_index(snapshot: SiteSnapshot, config: Mapping[str, Any]) -> dict[str, Any]:
    day_values: dict[str, float] = {}
    for day_type in ("workday", "weekend", "holiday"):
        value = snapshot_day_traffic(snapshot, day_type)
        if value is not None and math.isfinite(float(value)) and float(value) >= 0:
            day_values[day_type] = float(value)

    if day_values:
        raw_weights = config.get("day_type_weights")
        weights: dict[str, float] = {}
        for day_type in day_values:
            w = _to_float(raw_weights.get(day_type)) if isinstance(raw_weights, Mapping) else None
            weights[day_type] = w if (w is not None and w >= 0) else 0.0
        total = sum(weights.values())
        if total <= 0:
            weights = {day_type: 1.0 for day_type in day_values}
            total = float(len(day_values))
        weights_used = {day_type: weights[day_type] / total for day_type in day_values}
        weighted = sum(day_values[d] * weights_used[d] for d in day_values)
        simple = sum(day_values.values()) / len(day_values)
        source_kind = "daily_traffic"
    else:
        simple_raw = snapshot_traffic_index(snapshot)
        simple = (
            float(simple_raw)
            if simple_raw is not None
            and math.isfinite(float(simple_raw))
            and float(simple_raw) > 0
            else None
        )
        weighted = simple
        weights_used = {}
        source_kind = "uv_index" if simple is not None else "missing"

    if weighted is not None and weighted <= 0:
        weighted = None
    return {
        "site_index": weighted,
        "simple_index": simple,
        "day_values": day_values,
        "weights_used": weights_used,
        "source_kind": source_kind,
    }


def _parse_hour_key(key: Any) -> Optional[int]:
    if isinstance(key, bool):
        return None
    if isinstance(key, (int, float)):
        if float(key).is_integer() and 0 <= int(key) <= 23:
            return int(key)
        return None
    match = re.match(r"^\s*(\d{1,2})", str(key))
    if not match:
        return None
    hour = int(match.group(1))
    return hour if 0 <= hour <= 23 else None


def _compute_peak_hours(
    snapshot: SiteSnapshot, config: Mapping[str, Any]
) -> tuple[Optional[list[int]], Optional[float]]:
    parsed: dict[int, float] = {}
    for key, value in (snapshot.hourly_traffic or {}).items():
        hour = _parse_hour_key(key)
        num = _to_float(value)
        if hour is None or num is None or num < 0:
            continue
        parsed[hour] = parsed.get(hour, 0.0) + num
    if not parsed:
        return None, None
    max_value = max(parsed.values())
    if max_value <= 0:
        return None, None
    ratio = max(0.0, min(1.0, _cfg_num(config, "peak_hour_threshold_ratio", 0.80)))
    threshold = max_value * ratio
    peak_hours = sorted(h for h, v in parsed.items() if v >= threshold)
    total = sum(parsed.values())
    peak_share = (
        sum(v for h, v in parsed.items() if h in peak_hours) / total if total > 0 else None
    )
    return peak_hours, peak_share


# ===========================================================================
# 竞争 / 可达 / 消费画像修正
# ===========================================================================


def _compute_competition(
    snapshot: SiteSnapshot,
    config: Mapping[str, Any],
    competition_source: SourceRef,
) -> dict[str, Any]:
    count = snapshot_competition_count(snapshot)
    density_raw = snapshot_competition_density(snapshot)
    density = (
        float(density_raw)
        if density_raw is not None
        and math.isfinite(float(density_raw))
        and float(density_raw) >= 0
        else None
    )
    competition = snapshot.competition if isinstance(snapshot.competition, Mapping) else {}
    radius = _to_float(competition.get("radius_m"))

    if count is None and density is None:
        note = "缺少竞争数据（点位数量与密度均不可用），竞争修正按 1.0（未修正）。"
        return {
            "range": RangeValue(1.0, 1.0, 1.0, "系数", source=competition_source, note=note),
            "count": None,
            "density": None,
            "radius": radius,
            "load": None,
            "missing": True,
            "note": note,
            "warnings": ["缺少竞争数据（同类点位数量/密度），竞争修正按 1.0 处理。"],
        }

    ref_density = max(_cfg_num(config, "competition_reference_density_per_km2", 6.0), 1e-6)
    ref_count = max(_cfg_num(config, "competition_reference_count", 20.0), 1e-6)
    elasticity = max(0.0, _cfg_num(config, "competition_elasticity", 0.12))
    floor = _clamp(_cfg_num(config, "competition_floor", 0.70), 0.0, 1.0)
    band = max(0.0, _cfg_num(config, "competition_band", 0.08))

    if density is not None:
        load = max(float(density), 0.0) / ref_density
        basis = f"同类点位密度 {float(density):.2f} 个/km²（参考密度 {ref_density:.2f} 个/km²）"
        if count is not None:
            basis += f"，数量 {count} 个"
    else:
        load = max(float(count), 0.0) / ref_count
        basis = f"同类点位数量 {count} 个（参考数量 {ref_count:.0f} 个；缺少 radius/density，按数量近似）"
    if radius is not None and radius > 0:
        basis += f"，统计半径 {radius:.0f}m"

    excess = max(0.0, load - 1.0)
    base = 1.0 / (1.0 + elasticity * excess)
    base = _clamp(base, floor, 1.0)
    low = max(floor, base * (1.0 - band))
    high = min(1.0, base * (1.0 + band))
    note = (
        f"竞争修正系数 {base:.3f}：{basis}；仅当竞争高于参考密度时温和下调"
        f"（弹性 {elasticity}，下限 {floor:.2f}），竞争越强系数不会升高；"
        "点位数量可能包含同一商场分区，不代表独立门店数。"
    )
    rv = RangeValue(
        round(low, 4),
        round(base, 4),
        round(max(high, base), 4),
        unit="系数",
        source=competition_source,
        note=note,
    )
    return {
        "range": rv,
        "count": count,
        "density": float(density) if density is not None else None,
        "radius": radius,
        "load": load,
        "missing": False,
        "note": note,
        "warnings": [],
    }


def _compute_reach(
    snapshot: SiteSnapshot,
    store_type: str,
    config: Mapping[str, Any],
    reach_source: SourceRef,
) -> dict[str, Any]:
    area_raw = snapshot_walk_area_km2(snapshot, 15)
    area = (
        float(area_raw)
        if area_raw is not None
        and math.isfinite(float(area_raw))
        and float(area_raw) > 0
        else None
    )
    ref_area = max(_cfg_num(config, "walk_area_reference_km2", 1.5), 1e-6)
    elasticity = max(0.0, _cfg_num(config, "reach_elasticity", 0.20))
    reach_min = _cfg_num(config, "reach_min", 0.85)
    reach_max = _cfg_num(config, "reach_max", 1.10)
    band = max(0.0, _cfg_num(config, "reach_band", 0.05))

    weights_cfg = config.get("reach_store_type_weights")
    weight = 1.0
    if isinstance(weights_cfg, Mapping):
        w = _to_float(weights_cfg.get(store_type))
        if w is not None and w >= 0:
            weight = w

    if area is None:
        note = "缺少步行 15 分钟可达圈面积，可达修正按 1.0（未修正）。"
        return {
            "range": RangeValue(1.0, 1.0, 1.0, "系数", source=reach_source, note=note),
            "area": None,
            "raw": None,
            "weight": weight,
            "missing": True,
            "note": note,
            "warnings": ["缺少步行可达圈面积（reach.walk），可达修正按 1.0 处理。"],
        }

    raw = (float(area) / ref_area) ** elasticity
    raw = _clamp(raw, reach_min, reach_max)
    base = 1.0 + weight * (raw - 1.0)
    low = max(0.0, base * (1.0 - band))
    high = base * (1.0 + band)
    note = (
        f"可达修正系数 {base:.3f}：步行 15 分钟可达面积 {float(area):.2f} km²"
        f"（参考面积 {ref_area:.2f} km²，弹性 {elasticity}，{store_type} 店型权重 {weight}）；"
        "覆盖越大可达性越好；社区店权重更高，商场店权重较低。"
    )
    rv = RangeValue(
        round(low, 4),
        round(base, 4),
        round(max(high, base), 4),
        unit="系数",
        source=reach_source,
        note=note,
    )
    return {
        "range": rv,
        "area": float(area),
        "raw": raw,
        "weight": weight,
        "missing": False,
        "note": note,
        "warnings": [],
    }


def _consumption_tilt(snapshot: SiteSnapshot) -> tuple[Optional[str], Optional[float]]:
    """从餐饮消费水平/消费水平分布提取 high-low 倾斜度（范围约 [-1, 1]）。"""
    for key in ("dining_consumption_level", "consumption_level"):
        raw = snapshot_demographic(snapshot, key)
        if not isinstance(raw, Mapping) or not raw:
            continue
        shares: dict[str, float] = {}
        total = 0.0
        for label, value in raw.items():
            num = _to_float(value)
            if num is None or num < 0:
                continue
            total += num
            shares[str(label).strip().lower()] = num
        if total <= 0:
            continue
        high = 0.0
        low = 0.0
        has_high = False
        has_low = False
        for label, value in shares.items():
            if label in ("high", "高", "高消费"):
                high += value
                has_high = True
            elif label in ("low", "低", "低消费"):
                low += value
                has_low = True
        if not (has_high or has_low):
            continue
        return key, (high - low) / total
    return None, None


# ===========================================================================
# 客单价
# ===========================================================================


def _compute_aov(
    snapshot: SiteSnapshot,
    params: CostParams,
    ref: Optional[ReferenceStore],
    bench: Mapping[str, Any],
    bench_source: SourceRef,
    config: Mapping[str, Any],
) -> dict[str, Any]:
    bench_lo, bench_ba, bench_hi = bench["average_order_value"]
    warnings: list[str] = []

    if (
        ref is not None
        and _to_float(ref.average_order_value) is not None
        and float(ref.average_order_value) > 0
    ):
        anchor = float(ref.average_order_value)
        band = max(0.0, _cfg_num(config, "aov_reference_band", 0.10))
        anchor_lo, anchor_ba, anchor_hi = anchor * (1 - band), anchor, anchor * (1 + band)
        anchor_kind = _CALIBRATION_REFERENCE
        anchor_source = _reference_source(ref)
        anchor_note = f"参考店客单价锚点 {anchor:.2f} 元/人（±{band:.0%}）"
    elif (
        _to_float(params.average_order_value) is not None
        and float(params.average_order_value) > 0
    ):
        anchor = float(params.average_order_value)
        band = max(0.0, _cfg_num(config, "aov_user_band", 0.10))
        anchor_lo, anchor_ba, anchor_hi = anchor * (1 - band), anchor, anchor * (1 + band)
        anchor_kind = "user"
        anchor_source = SourceRef.user(
            label="用户输入：客单价（params.average_order_value）",
            note="来自 CostParams 的客单价，作为客单价锚点",
        )
        anchor_note = f"用户输入客单价锚点 {anchor:.2f} 元/人（±{band:.0%}）"
    else:
        anchor_lo, anchor_ba, anchor_hi = bench_lo, bench_ba, bench_hi
        anchor_kind = _CALIBRATION_BENCHMARK
        anchor_source = bench_source
        anchor_note = (
            f"品类基准客单价 {bench_lo:.2f}/{bench_ba:.2f}/{bench_hi:.2f} 元/人"
        )

    profile_key, tilt = _consumption_tilt(snapshot)
    strength = _cfg_num(config, "aov_consumption_strength", 0.30)
    max_adj = max(0.0, min(abs(_cfg_num(config, "aov_max_adjustment", 0.18)), 0.50))
    profile_source = _find_source(
        snapshot, ("常驻", "客群", "画像"), "消费水平画像来源（按模型假设）"
    )

    if tilt is not None:
        factor = _clamp(1.0 + strength * tilt, 1.0 - max_adj, 1.0 + max_adj)
        adj_note = (
            f"消费水平画像修正系数 {factor:.3f}（{profile_key} 的 high-low 倾斜度 {tilt:+.3f}；"
            f"强度 {strength}，上限 ±{max_adj:.0%}）"
        )
        adj_source = profile_source
    else:
        factor = 1.0
        adj_note = (
            "缺少消费水平画像（dining_consumption_level / consumption_level），"
            "修正系数按 1.0（未做消费画像调整）"
        )
        adj_source = SourceRef.assumption(
            "缺少消费水平画像，客单价未做消费画像调整",
            is_mock=bool(snapshot.is_mock),
        )
        warnings.append(
            "缺少消费水平画像（dining_consumption_level / consumption_level），"
            "客单价未做消费画像修正。"
        )

    low = anchor_lo * factor
    base = anchor_ba * factor
    high = anchor_hi * factor
    rv = _make_range(
        low,
        base,
        high,
        unit="元/人",
        source=anchor_source,
        note=f"{anchor_note} × {adj_note}",
        digits=2,
    )
    assumptions = [
        Assumption(
            text=(
                f"客单价 = 锚点区间 × 消费水平画像修正：{anchor_note}；{adj_note}。"
                f"客单价只做有限调整（上限 ±{max_adj:.0%}），不随画像无限放大。"
            ),
            source=adj_source,
            field="average_order_value",
            value=rv.base,
            unit="元/人",
            note=f"anchor_kind={anchor_kind}；区间来源见 RangeValue.source",
        ),
        Assumption(
            text=f"客单价锚点：{anchor_note}",
            source=anchor_source,
            field="average_order_value_anchor",
            value=round(anchor_ba, 2),
            unit="元/人",
        ),
    ]
    return {
        "range": rv,
        "anchor_kind": anchor_kind,
        "anchor_source": anchor_source,
        "profile_key": profile_key,
        "tilt": tilt,
        "factor": factor,
        "assumptions": assumptions,
        "warnings": warnings,
    }


# ===========================================================================
# 日客流
# ===========================================================================


def _compute_daily_customers(
    *,
    snapshot: SiteSnapshot,
    ref: Optional[ReferenceStore],
    bench: Mapping[str, Any],
    anchor: Optional[float],
    anchor_origin: Optional[str],
    site_index: Optional[float],
    simple_index: Optional[float],
    config: Mapping[str, Any],
    comp_rv: RangeValue,
    reach_rv: RangeValue,
) -> dict[str, Any]:
    warnings: list[str] = []
    assumptions: list[Assumption] = []
    comp_lo, comp_ba, comp_hi = comp_rv.low, comp_rv.base, comp_rv.high
    reach_lo, reach_ba, reach_hi = reach_rv.low, reach_rv.base, reach_rv.high
    ref_band = max(0.0, _cfg_num(config, "reference_uncertainty_band", 0.15))
    bench_lo, bench_ba, bench_hi = bench["daily_customers"]
    calibration = _CALIBRATION_UNCALIBRATED
    calibration_note = ""
    relative_heat: RangeValue
    capture_rate: Optional[RangeValue]
    daily_rv: RangeValue
    extra: dict[str, Any] = {}

    ref_issues: list[str] = []
    ref_ready = False
    if ref is not None:
        ref_daily = _to_float(ref.daily_customers)
        ref_index = _to_float(ref.traffic_index)
        if ref_daily is None or ref_daily <= 0:
            ref_issues.append("参考店缺少有效日客流（daily_customers 需 > 0）")
        if ref_index is None or ref_index <= 0:
            ref_issues.append("参考店缺少有效客流指数（traffic_index 需 > 0）")
        if site_index is None:
            ref_issues.append("候选点位缺少有效客流指数")
        ref_ready = not ref_issues

    if ref is not None and not ref_ready:
        if anchor is not None and site_index is not None:
            warnings.append(
                f"参考店校准失败：{'；'.join(ref_issues)}；已回退到品类基准 × 相对热度方式。"
            )
        else:
            warnings.append(
                f"参考店校准失败：{'；'.join(ref_issues)}；且无可用基准指数，按未校准处理。"
            )

    if ref_ready and ref is not None:
        ref_daily = float(ref.daily_customers)  # type: ignore[arg-type]
        ref_index = float(ref.traffic_index)  # type: ignore[arg-type]
        assert site_index is not None
        # 参考店指数对应「日均指数」（daily_traffic 各日型均值 / uv_index），
        # 与 ria.contracts.snapshot_traffic_index 同口径；不使用营业日历加权，
        # 避免与参考店实际经营日历重复计算。
        ref_site_index = (
            float(simple_index)
            if simple_index is not None and simple_index > 0
            else float(site_index)
        )
        per_index = ref_daily / ref_index
        ratio = ref_site_index / ref_index
        raw_base = ref_site_index * per_index
        raw_low = raw_base * (1.0 - ref_band) * comp_lo * reach_lo
        raw_ba = raw_base * comp_ba * reach_ba
        raw_high = raw_base * (1.0 + ref_band) * comp_hi * reach_hi
        ref_source = _reference_source(ref)
        daily_rv = _make_range(
            raw_low,
            raw_ba,
            raw_high,
            unit="人/日",
            source=ref_source,
            note=(
                f"参考店校准：参考店日客流 {ref_daily:.2f} 人、指数 {ref_index:.2f} → "
                f"{per_index:.4f} 人/指数单位；候选点日均客流指数 {ref_site_index:.2f}"
                f"（相对 {ratio:.3f}），再乘竞争修正与可达修正；区间含参考店 ±{ref_band:.0%}"
            ),
            digits=2,
        )
        relative_heat = _make_range(
            ratio * (1.0 - ref_band),
            ratio,
            ratio * (1.0 + ref_band),
            unit="系数",
            source=ref_source,
            note="候选点日均指数 ÷ 参考店指数（含参考店 ±不确定性）",
            digits=4,
        )
        capture_rate = _make_range(
            raw_low / ref_site_index,
            raw_ba / ref_site_index,
            raw_high / ref_site_index,
            unit="人/指数单位",
            source=ref_source,
            note="隐含每单位指数对应进店客流 = 日客流区间 ÷ 候选点日均指数",
            digits=4,
        )
        calibration = _CALIBRATION_REFERENCE
        calibration_note = (
            f"参考店校准：参考店日客流 {ref_daily:.2f} 人 ÷ 参考店指数 {ref_index:.2f} = "
            f"{per_index:.4f} 人/指数单位；候选点日均客流指数 {ref_site_index:.2f}"
            f"（相对参考店 {ratio:.3f}）→ 未修正日客流 {raw_base:.2f} 人；再乘竞争修正 "
            f"{comp_ba:.3f} × 可达修正 {reach_ba:.3f}；区间含参考店 ±{ref_band:.0%} 与竞争/可达区间。"
        )
        assumptions.append(
            Assumption(
                text=calibration_note,
                source=ref_source,
                field="daily_customers",
                value=daily_rv.base,
                unit="人/日",
                note=(
                    f"参考店：{ref.store_name or '未命名参考店'}；"
                    "参考店指数需与候选点日均客流指数同口径（daily_traffic 各日型均值 / uv_index）"
                ),
            )
        )
        extra = {
            "reference_site_index": round(ref_site_index, 2),
            "reference_per_index": round(per_index, 6),
            "reference_ratio": round(ratio, 6),
            "reference_uncorrected_daily_customers": round(raw_base, 2),
            "reference_uncertainty_band": ref_band,
        }

    elif anchor is not None and anchor > 0 and site_index is not None:
        elasticity = _cfg_num(config, "heat_elasticity", 0.80)
        ratio_min = _cfg_num(config, "heat_ratio_min", 0.20)
        ratio_max = _cfg_num(config, "heat_ratio_max", 5.00)
        raw_ratio = site_index / anchor
        ratio_clamped = _clamp(raw_ratio, ratio_min, ratio_max)
        heat_base = ratio_clamped ** max(elasticity, 0.0)
        heat_unc = max(0.0, _cfg_num(config, "heat_uncertainty", 0.15))
        heat_lo = max(0.0, heat_base * (1.0 - heat_unc))
        heat_hi = heat_base * (1.0 + heat_unc)
        if anchor_origin == _CALIBRATION_BENCHMARK:
            origin_note = "品类配置锚点（显式 opt-in：use_category_anchor=True；示例假设）"
        else:
            origin_note = "显式锚点（假设与候选点指数同口径）"
        heat_source = SourceRef.benchmark(
            label=(
                f"相对热度假设：(站点综合指数 ÷ 基准指数)^{elasticity}，区间 ±{heat_unc:.0%}"
            ),
            note=(
                f"基准指数 {anchor:.2f}（来源：{origin_note}）；"
                "不同统计范围（AOI/围栏）指数尺度需同口径"
            ),
            is_mock=bool(snapshot.is_mock),
        )
        raw_low = bench_lo * heat_lo * comp_lo * reach_lo
        raw_ba = bench_ba * heat_base * comp_ba * reach_ba
        raw_high = bench_hi * heat_hi * comp_hi * reach_hi
        formula_source = SourceRef.assumption(
            f"品类基准 × 相对热度 × 竞争修正 × 可达修正（基准：{bench['label']}）",
            is_mock=bool(snapshot.is_mock),
            note="模型公式假设；各因子来源见 assumptions / sources",
        )
        daily_rv = _make_range(
            raw_low,
            raw_ba,
            raw_high,
            unit="人/日",
            source=formula_source,
            note=(
                f"品类基准 {bench_lo:.0f}/{bench_ba:.0f}/{bench_hi:.0f} 人/日 × 相对热度 "
                f"{heat_lo:.3f}/{heat_base:.3f}/{heat_hi:.3f} × 竞争修正 "
                f"{comp_lo:.3f}/{comp_ba:.3f}/{comp_hi:.3f} × 可达修正 "
                f"{reach_lo:.3f}/{reach_ba:.3f}/{reach_hi:.3f}"
            ),
            digits=2,
        )
        relative_heat = _make_range(
            heat_lo,
            heat_base,
            heat_hi,
            unit="系数",
            source=heat_source,
            note=(
                f"(候选点综合指数 {site_index:.2f} ÷ 基准指数 {anchor:.2f} = {raw_ratio:.3f})"
                f"^{elasticity} 并设 ±{heat_unc:.0%} 区间"
            ),
            digits=4,
        )
        capture_rate = _make_range(
            raw_low / site_index,
            raw_ba / site_index,
            raw_high / site_index,
            unit="人/指数单位",
            source=formula_source,
            note="隐含每单位指数对应进店客流 = 日客流区间 ÷ 候选点综合指数（未校准到具体参考店）",
            digits=4,
        )
        calibration = _CALIBRATION_BENCHMARK
        calibration_note = (
            f"品类基准 × 相对热度：{bench['label']} 基准日客流 {bench_lo:.0f}/{bench_ba:.0f}/"
            f"{bench_hi:.0f} 人/日 × 相对热度（站点综合指数 {site_index:.2f} ÷ 基准指数 "
            f"{anchor:.2f}，弹性 {elasticity} → {heat_base:.3f}，±{heat_unc:.0%}）× 竞争修正 "
            f"{comp_ba:.3f} × 可达修正 {reach_ba:.3f}。"
        )
        assumptions.append(
            Assumption(
                text=calibration_note,
                source=formula_source,
                field="daily_customers",
                value=daily_rv.base,
                unit="人/日",
                note="日客流 ≈ 品类基准日客流区间 × 相对热度因子 × 竞争修正 × 可达修正",
            )
        )
        assumptions.append(
            Assumption(
                text=(
                    f"相对热度：站点综合指数 {site_index:.2f} ÷ 基准指数 {anchor:.2f} = "
                    f"{raw_ratio:.3f}，取弹性 {elasticity} 后为 {heat_base:.3f}"
                    f"（±{heat_unc:.0%}）；基准指数来源：{anchor_origin}。"
                ),
                source=heat_source,
                field="relative_heat",
                value=relative_heat.base,
                unit="系数",
            )
        )
        extra = {
            "anchor_index": anchor,
            "anchor_origin": anchor_origin,
            "anchor_ratio_raw": round(raw_ratio, 6),
            "anchor_ratio_clamped": round(ratio_clamped, 6),
            "heat_elasticity": elasticity,
            "heat_uncertainty": heat_unc,
        }

    else:
        reasons: list[str] = []
        if ref is not None and not ref_ready:
            reasons.append("参考店数据不足")
        if site_index is None:
            reasons.append("候选点位缺少有效客流指数")
        if anchor is None:
            reasons.append(
                "缺少同口径基准（参考店 / 同城均值 / 显式锚点）"
            )
        if not reasons:
            reasons.append("缺少可用校准基准")
        uncal_source = SourceRef.assumption(
            "未校准：无同口径基准（参考店 / 同城均值 / 显式锚点），相对热度因子按 1.0",
            is_mock=bool(snapshot.is_mock),
            note="日客流仅由品类基准区间 × 竞争修正 × 可达修正得到",
        )
        relative_heat = _make_range(
            1.0,
            1.0,
            1.0,
            unit="系数",
            source=uncal_source,
            note="未校准：无可用基准指数，相对热度因子固定为 1.0",
            digits=4,
        )
        raw_low = bench_lo * comp_lo * reach_lo
        raw_ba = bench_ba * comp_ba * reach_ba
        raw_high = bench_hi * comp_hi * reach_hi
        daily_rv = _make_range(
            raw_low,
            raw_ba,
            raw_high,
            unit="人/日",
            source=uncal_source,
            note=(
                f"未校准：品类基准 {bench_lo:.0f}/{bench_ba:.0f}/{bench_hi:.0f} 人/日 × "
                f"相对热度 1.0 × 竞争修正 {comp_lo:.3f}/{comp_ba:.3f}/{comp_hi:.3f} × "
                f"可达修正 {reach_lo:.3f}/{reach_ba:.3f}/{reach_hi:.3f}"
            ),
            digits=2,
        )
        capture_rate = None
        calibration = _CALIBRATION_UNCALIBRATED
        calibration_note = (
            f"未校准：{'；'.join(reasons)}。相对热度按 1.0 处理，日客流由品类基准 "
            f"{bench_lo:.0f}/{bench_ba:.0f}/{bench_hi:.0f} 人/日 × 竞争修正 {comp_ba:.3f} × "
            f"可达修正 {reach_ba:.3f} 得到，区间不确定性较高；请提供同口径基准："
            "参考店（日客流+指数）/ 同城均值 / 显式锚点以校准。"
        )
        warnings.append(
            f"未校准：{'；'.join(reasons)}；相对热度按 1.0 处理，日客流仅由品类基准与竞争/可达修正得到。"
            "请提供同口径基准：参考店（日客流+指数）/ 同城均值 / 显式锚点"
            "（如 params.extras['revenue_model']['anchor_traffic_index']）以校准；"
            "品类内置锚点为示例小尺度，默认不生效。"
        )
        assumptions.append(
            Assumption(
                text=calibration_note,
                source=uncal_source,
                field="daily_customers",
                value=daily_rv.base,
                unit="人/日",
                note="未校准警告必须展示给用户",
            )
        )
        extra = {"uncalibrated_reasons": reasons}

    return {
        "range": daily_rv,
        "relative_heat": relative_heat,
        "capture_rate": capture_rate,
        "calibration": calibration,
        "calibration_note": calibration_note,
        "assumptions": assumptions,
        "warnings": warnings,
        "extra": extra,
    }


# ===========================================================================
# SourceRef 汇总
# ===========================================================================


def _source_key(source: SourceRef) -> tuple[Any, ...]:
    params = source.params if isinstance(source.params, Mapping) else {}
    params_key = tuple(sorted((str(k), str(v)) for k, v in params.items()))
    return (
        source.kind,
        source.label,
        source.url or "",
        source.month or "",
        source.tool or "",
        bool(source.is_mock),
        params_key,
        source.note or "",
    )


def _collect_sources(sources: Sequence[Optional[SourceRef]]) -> list[SourceRef]:
    out: list[SourceRef] = []
    seen: set[tuple[Any, ...]] = set()
    for source in sources:
        if not isinstance(source, SourceRef):
            continue
        key = _source_key(source)
        if key in seen:
            continue
        seen.add(key)
        out.append(source)
    return out


def _append_unique(target: list[str], messages: Sequence[str]) -> None:
    for message in messages:
        if not message:
            continue
        text = str(message)
        if text not in target:
            target.append(text)


# ===========================================================================
# 冻结入口
# ===========================================================================


def estimate(
    snapshot: SiteSnapshot,
    profile: UserProfile,
    params: Optional[CostParams | Mapping[str, Any]] = None,
    reference_store: Optional[ReferenceStore | Mapping[str, Any]] = None,
) -> RevenueEstimate:
    """把点位快照映射为可解释的营收区间（全部为 RangeValue，指数不直接当人数）。

    参数：
      - snapshot: SiteSnapshot（或可转成 SiteSnapshot 的 Mapping）
      - profile: UserProfile（或 Mapping / None）
      - params: CostParams / Mapping / None；读取 operating_days_per_month、store_type、
        average_order_value 锚点 与 extras["revenue_model"] 覆盖
      - reference_store: 参考店（ReferenceStore / Mapping / None）；优先级高于 profile.reference_store

    输出：RevenueEstimate（daily_customers / average_order_value / monthly_revenue 区间、
    capture_rate、competition_adjustment、reach_adjustment、relative_heat、calibration、
    calibration_note、assumptions、sources、warnings、site_id/site_name/month/is_mock）。
    """
    snap = _as_snapshot(snapshot)
    prof = _as_profile(profile)
    par = _as_params(params)
    provided_ref = _as_reference_store(reference_store)
    profile_ref = prof.reference_store
    if profile_ref is not None and not isinstance(profile_ref, ReferenceStore):
        profile_ref = _as_reference_store(profile_ref)
    ref = provided_ref if provided_ref is not None else profile_ref

    overrides = _extract_overrides(prof, par, snap)
    config = _build_config(overrides)
    store_type = _resolve_store_type(prof, par, snap)
    category_raw = prof.category if prof.category is not None else overrides.get("category")

    warnings: list[str] = []
    bench = _resolve_category(category_raw, overrides)
    bench_source = _benchmark_source(bench)
    if bench["is_fallback"]:
        warnings.append(
            f"未识别品类：{bench['fallback_reason']}，已采用通用餐饮基准（示例配置）；"
            "可在 profile.category 或 params.extras['category_benchmark'] 中指定/覆盖。"
        )

    anchor, anchor_origin = _resolve_anchor(overrides, bench, warnings)
    if anchor_origin == "config_opt_in":
        warnings.append(
            "相对热度使用品类配置锚点（显式 opt-in：use_category_anchor=True；示例假设）；"
            "不同统计范围（商圈 AOI / 自定义围栏）的指数尺度可能不可直接比较，"
            "正式使用请替换为同口径参考店指数或同城均值。"
        )

    index_info = _compute_site_index(snap, config)
    site_index: Optional[float] = index_info["site_index"]
    if site_index is None:
        warnings.append(
            "缺少客流指数（daily_traffic 与 uv_index 均为空或非正），无法按指数校准客流。"
        )
    elif index_info["source_kind"] == "uv_index":
        warnings.append(
            "缺少日型客流（daily_traffic），综合指数回落到 uv_index（到访/常驻指数），"
            "与日客流指数的口径可能不同。"
        )

    peak_hours, peak_share = _compute_peak_hours(snap, config)

    traffic_source = _find_source(
        snap, ("天级", "客流"), "客流指数来源（快照 sources 未匹配到，按模型假设）"
    )
    hourly_source = _find_source(
        snap, ("小时级", "时段"), "小时级客流来源（快照 sources 未匹配到，按模型假设）"
    )
    competition_source = _find_source(
        snap, ("点位", "竞争"), "竞争数据来源（快照 sources 未匹配到，按模型假设）"
    )
    reach_source = _find_source(
        snap, ("可达", "步行"), "步行可达圈来源（快照 sources 未匹配到，按模型假设）"
    )

    comp_info = _compute_competition(snap, config, competition_source)
    comp_rv: RangeValue = comp_info["range"]
    warnings.extend(comp_info["warnings"])

    reach_info = _compute_reach(snap, store_type, config, reach_source)
    reach_rv: RangeValue = reach_info["range"]
    warnings.extend(reach_info["warnings"])

    daily_info = _compute_daily_customers(
        snapshot=snap,
        ref=ref,
        bench=bench,
        anchor=anchor,
        anchor_origin=anchor_origin,
        site_index=site_index,
        simple_index=index_info["simple_index"],
        config=config,
        comp_rv=comp_rv,
        reach_rv=reach_rv,
    )
    daily_rv: RangeValue = daily_info["range"]
    warnings.extend(daily_info["warnings"])

    aov_info = _compute_aov(
        snapshot=snap,
        params=par,
        ref=ref,
        bench=bench,
        bench_source=bench_source,
        config=config,
    )
    aov_rv: RangeValue = aov_info["range"]
    warnings.extend(aov_info["warnings"])

    days_default = _cfg_num(config, "operating_days_default", 30.0)
    days = _to_float(par.operating_days_per_month)
    if days is None or days <= 0:
        if days is not None and days <= 0:
            warnings.append(
                f"营业天数 operating_days_per_month={par.operating_days_per_month!r} 非正，"
                f"已按默认 {days_default:g} 天/月计算。"
            )
        days = days_default if days_default > 0 else 30.0
    days = float(days)
    monthly_rv = _make_range(
        daily_rv.low * aov_rv.low * days,
        daily_rv.base * aov_rv.base * days,
        daily_rv.high * aov_rv.high * days,
        unit="元/月",
        source=SourceRef.assumption(
            "月营收 = 日客流 × 客单价 × 营业天数",
            is_mock=bool(snap.is_mock),
            note=f"营业天数 {days:g} 天/月（取自 params.operating_days_per_month 或默认 30）",
        ),
        note=(
            f"月营收区间 = 日客流区间 × 客单价区间 × {days:g} 天；"
            "为估算区间，不是保证值"
        ),
        digits=2,
    )

    # ---- 假设清单（每条必须带 SourceRef）----
    assumptions: list[Assumption] = []

    if site_index is not None:
        index_text = (
            f"站点综合日客流指数 {site_index:.2f} 为相对指数（不是人数、非实时），"
            f"按日型营业日历权重加权得到（口径：{index_info['source_kind']}）；"
            "仅用于相对热度/校准，不直接换算人数。"
        )
    else:
        index_text = (
            "缺少有效客流指数（daily_traffic 与 uv_index 均不可用），"
            "日客流仅由品类基准区间与竞争/可达修正得到，属于未校准估算。"
        )
    assumptions.append(
        Assumption(
            text=index_text,
            source=traffic_source,
            field="site_index",
            value=(
                {"unit": "指数", "value": round(site_index, 2)}
                if site_index is not None
                else None
            ),
            unit="指数",
            note="指数不是人数、非实时",
        )
    )

    day_values: dict[str, float] = index_info["day_values"]
    if day_values:
        weights_used: dict[str, float] = index_info["weights_used"]
        day_parts = []
        weight_parts = []
        for day_type in ("workday", "weekend", "holiday"):
            if day_type in day_values:
                day_parts.append(f"{day_type}={day_values[day_type]:.1f}")
                weight_parts.append(f"{day_type}={weights_used.get(day_type, 0.0):.0%}")
        assumptions.append(
            Assumption(
                text=(
                    "日型客流指数（月均天级）："
                    + "、".join(day_parts)
                    + "；营业日历权重："
                    + "、".join(weight_parts)
                    + "（按可用日型归一化；权重可按 params.extras['day_type_weights'] 调整）。"
                ),
                source=traffic_source,
                field="daily_traffic",
                value={k: round(v, 2) for k, v in day_values.items()},
                unit="指数",
                note="日型权重进入综合指数与相对热度；指数不代表人数",
            )
        )
    else:
        assumptions.append(
            Assumption(
                text="未提供日型客流（daily_traffic），无法按工作日/周末/节假日加权；综合指数回落到 uv_index 或缺失。",
                source=traffic_source,
                field="daily_traffic",
                value=None,
                unit="指数",
            )
        )

    if peak_hours:
        hourly_text = (
            "高峰时段识别："
            + "、".join(f"{hour}点" for hour in peak_hours)
            + f"（小时指数 ≥ 峰值 {_cfg_num(config, 'peak_hour_threshold_ratio', 0.80):.0%}）；"
            + (
                f"高峰小时指数占全天小时指数合计 {peak_share:.0%}；"
                if peak_share is not None
                else ""
            )
            + "用于营业时段与排班假设，不直接换算人数、非实时。"
        )
        assumptions.append(
            Assumption(
                text=hourly_text,
                source=hourly_source,
                field="hourly_traffic",
                value=peak_hours,
                unit="点",
                note=f"peak_share={round(peak_share, 4) if peak_share is not None else None}",
            )
        )
    else:
        assumptions.append(
            Assumption(
                text="未提供小时级客流（hourly_traffic），未识别高峰时段；营业时段沿用场景模板/用户假设。",
                source=hourly_source,
                field="hourly_traffic",
                value=None,
                unit="点",
            )
        )

    assumptions.append(
        Assumption(
            text=(
                f"品类基准（示例配置）：{bench['label']} 日客流 "
                f"{bench['daily_customers'][0]:.0f}/{bench['daily_customers'][1]:.0f}/"
                f"{bench['daily_customers'][2]:.0f} 人/日；客单价 "
                f"{bench['average_order_value'][0]:.0f}/{bench['average_order_value'][1]:.0f}/"
                f"{bench['average_order_value'][2]:.0f} 元/人。"
                "基准可被参考店数据、用户输入或 params.extras['category_benchmark'] 覆盖。"
            ),
            source=bench_source,
            field="category_benchmark",
            value={
                "daily_customers": {
                    "low": bench["daily_customers"][0],
                    "base": bench["daily_customers"][1],
                    "high": bench["daily_customers"][2],
                },
                "average_order_value": {
                    "low": bench["average_order_value"][0],
                    "base": bench["average_order_value"][1],
                    "high": bench["average_order_value"][2],
                },
            },
            unit="人/日；元/人",
            note=bench.get("note") or "",
        )
    )

    assumptions.extend(daily_info["assumptions"])
    assumptions.extend(aov_info["assumptions"])

    assumptions.append(
        Assumption(
            text=comp_info["note"],
            source=comp_rv.source or competition_source,
            field="competition_adjustment",
            value=comp_rv.base,
            unit="系数",
            note="竞争增强不抬高营收（系数单调不增）",
        )
    )
    assumptions.append(
        Assumption(
            text=reach_info["note"],
            source=reach_rv.source or reach_source,
            field="reach_adjustment",
            value=reach_rv.base,
            unit="系数",
            note="步行可达面积用于社区店覆盖修正",
        )
    )
    assumptions.append(
        Assumption(
            text=(
                f"月营收 = 日客流 × 客单价 × 营业天数（{days:g} 天/月，"
                "取自 params.operating_days_per_month 或默认 30 天）；输出低/中/高区间，不是保证值。"
            ),
            source=SourceRef.assumption(
                "月营收公式假设：月营收 = 日客流 × 客单价 × 营业天数",
                is_mock=bool(snap.is_mock),
            ),
            field="monthly_revenue",
            value=monthly_rv.base,
            unit="元/月",
        )
    )

    # ---- 来源汇总（快照来源 + 区间/假设来源，去重）----
    source_pool: list[Optional[SourceRef]] = []
    source_pool.extend(_snapshot_sources(snap))
    source_pool.append(bench_source)
    for rv in (
        daily_rv,
        aov_rv,
        monthly_rv,
        daily_info["relative_heat"],
        comp_rv,
        reach_rv,
        daily_info.get("capture_rate"),
    ):
        if isinstance(rv, RangeValue):
            source_pool.append(rv.source)
    for assumption in assumptions:
        source_pool.append(assumption.source)
    if ref is not None and daily_info["calibration"] == _CALIBRATION_REFERENCE:
        source_pool.append(_reference_source(ref))
    sources = _collect_sources(source_pool)

    # ---- warnings（mock、指数口径、未校准、缺失数据）----
    final_warnings: list[str] = []
    if bool(snap.is_mock) or bool(getattr(snap.site, "is_mock", False)):
        _append_unique(
            final_warnings,
            [
                "示例数据（mock）：本估算基于示例点位快照（非真实 MCP 数据），"
                "仅用于离线演示与测试，不可作为真实投资依据。"
            ],
        )
    _append_unique(
        final_warnings,
        [
            "口径提示：位置客流指数为相对指数，不是人数、非实时；"
            "日客流、客单价、月营收均为估算区间，不是保证值。"
        ],
    )
    _append_unique(final_warnings, [str(w) for w in (snap.warnings or [])])
    _append_unique(final_warnings, warnings)

    extra: dict[str, Any] = {
        "model_version": MODEL_VERSION,
        "store_type": store_type,
        "category": category_raw,
        "category_key": bench["key"],
        "category_label": bench["label"],
        "category_fallback": bool(bench["is_fallback"]),
        "category_override": bool(bench["is_override"]),
        "anchor_index": anchor,
        "anchor_origin": anchor_origin,
        "site_index": round(site_index, 2) if site_index is not None else None,
        "site_index_source_kind": index_info["source_kind"],
        "simple_daily_index": (
            round(index_info["simple_index"], 2)
            if index_info["simple_index"] is not None
            else None
        ),
        "day_type_values": {
            k: round(v, 2) for k, v in index_info["day_values"].items()
        },
        "day_type_weights_used": {
            k: round(v, 4) for k, v in index_info["weights_used"].items()
        },
        "hourly_peak_hours": peak_hours,
        "peak_hour_share": round(peak_share, 4) if peak_share is not None else None,
        "competition_count": comp_info["count"],
        "competition_density_per_km2": comp_info["density"],
        "competition_radius_m": comp_info["radius"],
        "competition_load": (
            round(comp_info["load"], 4) if comp_info["load"] is not None else None
        ),
        "walk_area_km2": reach_info["area"],
        "reach_store_type_weight": reach_info["weight"],
        "operating_days_per_month": days,
        "consumption_profile_key": aov_info["profile_key"],
        "consumption_tilt": (
            round(aov_info["tilt"], 4) if aov_info["tilt"] is not None else None
        ),
        "consumption_adjustment_factor": round(aov_info["factor"], 4),
        "aov_anchor_kind": aov_info["anchor_kind"],
        "calibration": daily_info["calibration"],
        "formula": (
            "reference_store: daily = ref.daily_customers × (daily_mean_index / ref.traffic_index) "
            "× competition_adj × reach_adj; "
            "category_benchmark: daily = benchmark_range × relative_heat "
            "(day-type weighted index / explicit anchor) ^ elasticity × competition_adj × reach_adj; "
            "monthly_revenue = daily_customers × average_order_value × operating_days"
        ),
        "adjustments": {
            "competition_base": comp_rv.base,
            "reach_base": reach_rv.base,
            "relative_heat_base": daily_info["relative_heat"].base,
        },
        "is_mock": bool(snap.is_mock) or bool(getattr(snap.site, "is_mock", False)),
    }
    extra.update(daily_info.get("extra") or {})

    site = snap.site
    site_id = str(site.id) if getattr(site, "id", None) else None
    site_name = str(site.name) if getattr(site, "name", None) else None
    month = snap.month or getattr(site, "month", None)

    return RevenueEstimate(
        daily_customers=daily_rv,
        average_order_value=aov_rv,
        monthly_revenue=monthly_rv,
        capture_rate=daily_info.get("capture_rate"),
        competition_adjustment=comp_rv,
        reach_adjustment=reach_rv,
        relative_heat=daily_info["relative_heat"],
        calibration=daily_info["calibration"],
        calibration_note=daily_info["calibration_note"],
        assumptions=assumptions,
        sources=sources,
        warnings=final_warnings,
        site_id=site_id,
        site_name=site_name,
        month=month,
        is_mock=bool(snap.is_mock) or bool(getattr(site, "is_mock", False)),
        extra=extra,
    )
