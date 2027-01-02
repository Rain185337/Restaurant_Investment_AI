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
from ria.revenue import channels as channels_mod
from ria.revenue import field_audit as field_audit_mod
from ria.revenue import fit as fit_mod
from ria.revenue.benchmarks import (
    ANCHOR_OVERRIDE_KEYS,
    CATEGORY_ALIASES,
    CATEGORY_BENCHMARKS,
    DEFAULT_CATEGORY_KEY,
    DEFAULT_MODEL_CONFIG,
    MODEL_VERSION,
    NON_NUMERIC_OVERRIDE_KEYS,
    OVERRIDABLE_CONFIG_KEYS,
)

_CALIBRATION_REFERENCE = "reference_store"
_CALIBRATION_FIELD = "field_audit"
_CALIBRATION_BENCHMARK = "category_benchmark"
_CALIBRATION_PEER = "peer_relative"
_CALIBRATION_DISTRICT = "district_relative"
_CALIBRATION_UNCALIBRATED = "uncalibrated"

_CIRCLE_WKT_RE = re.compile(
    r"^CIRCLE\s*\(\s*(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*\)$",
    re.IGNORECASE,
)
_BRAND_PLACEHOLDERS = {
    "待定", "未定", "还没定", "没想好", "暂未确定", "待确认", "暂无", "无", "未知",
    "-", "—", "tbd", "n/a", "none", "na",
}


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
                or key in NON_NUMERIC_OVERRIDE_KEYS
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
        if key == "peer_index_densities":
            raw = value
            if isinstance(raw, Mapping):
                raw = raw.get("densities") or raw.get("values") or []
            config[key] = list(raw) if isinstance(raw, (list, tuple)) else raw
            continue
        if key == "peer_month":
            if value is not None and str(value).strip():
                config[key] = str(value).strip()
            continue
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
        if isinstance(value, bool):
            config[key] = 1.0 if value else 0.0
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


def _compute_scope_area_km2(snapshot: SiteSnapshot) -> Optional[float]:
    """统计范围面积（km²）：显式覆盖 → CIRCLE WKT → 多边形 WKT → radius_m；纯 AOI 无面积元数据返回 None。"""
    site = snapshot.site
    extra_area = _to_float((snapshot.extra or {}).get("scope_area_km2")) if isinstance(snapshot.extra, Mapping) else None
    if extra_area is not None and extra_area > 0:
        return float(extra_area)
    site_extra = site.extra if isinstance(getattr(site, "extra", None), Mapping) else {}
    site_area = _to_float(site_extra.get("scope_area_km2"))
    if site_area is not None and site_area > 0:
        return float(site_area)

    wkt = str(getattr(site, "wkt", "") or "").strip()
    circle = _CIRCLE_WKT_RE.match(wkt)
    if circle is not None:
        radius_m = float(circle.group(3))
        if radius_m > 0:
            return math.pi * (radius_m / 1000.0) ** 2
    if wkt.upper().startswith("POLYGON"):
        area = _polygon_wkt_area_km2(wkt)
        if area is not None and area > 0:
            return area
    radius_m = _to_float(getattr(site, "radius_m", None))
    if radius_m is not None and radius_m > 0:
        return math.pi * (float(radius_m) / 1000.0) ** 2
    return None


def _polygon_wkt_area_km2(wkt: str) -> Optional[float]:
    """POLYGON((lon lat, ...)) 面积（km²）：经纬度等距投影 + 鞋带公式近似。"""
    match = re.search(r"POLYGON\s*\(\((.*?)\)\)", wkt, re.IGNORECASE | re.DOTALL)
    if not match:
        return None
    coords = re.findall(r"(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)", match.group(1))
    points: list[tuple[float, float]] = []
    for lon_s, lat_s in coords:
        points.append((float(lon_s), float(lat_s)))
    if len(points) >= 2 and points[0] == points[-1]:
        points = points[:-1]
    if len(points) < 3:
        return None
    mean_lat = sum(lat for _, lat in points) / len(points)
    cos_lat = max(0.0, math.cos(math.radians(mean_lat)))
    km_per_lon = 111.32 * cos_lat
    km_per_lat = 110.57
    xy = [(lon * km_per_lon, lat * km_per_lat) for lon, lat in points]
    area = 0.0
    for i in range(len(xy)):
        x1, y1 = xy[i]
        x2, y2 = xy[(i + 1) % len(xy)]
        area += x1 * y2 - x2 * y1
    return abs(area) / 2.0


def _compute_site_density(snapshot: SiteSnapshot, site_index: Optional[float]) -> dict[str, Any]:
    """把客流指数换算为中心密度（指数/km²）；无面积元数据时退回原始指数并标注口径。"""
    area = _compute_scope_area_km2(snapshot)
    if site_index is None or site_index <= 0:
        return {
            "area_km2": area,
            "density": None,
            "basis": "per_km2" if area else "raw_index",
            "missing_area": area is None,
            "warning": "",
        }
    if area is not None and area > 0:
        return {
            "area_km2": round(float(area), 4),
            "density": round(float(site_index) / float(area), 4),
            "basis": "per_km2",
            "missing_area": False,
            "warning": "",
        }
    return {
        "area_km2": None,
        "density": round(float(site_index), 4),
        "basis": "raw_index",
        "missing_area": True,
        "warning": "统计范围面积缺失（纯 AOI 且无 radius/wkt/面积元数据），按原始指数比较，口径可能存在尺度差异",
    }


def _peer_calibration(
    snapshot: SiteSnapshot,
    site_index: Optional[float],
    density_info: Mapping[str, Any],
    config: Mapping[str, Any],
) -> dict[str, Any]:
    """多候选点同口径相对校准（peer_relative）：几何均值密度作为基准锚点，保守弹性 + 夹紧。"""
    raw_peers = config.get("peer_index_densities")
    if raw_peers is None:
        return {"ok": False, "reason": "not_configured", "warning": ""}
    if isinstance(raw_peers, Mapping):
        raw_peers = raw_peers.get("densities") or raw_peers.get("values") or []
    if not isinstance(raw_peers, (list, tuple)):
        return {"ok": False, "reason": "invalid", "warning": "多候选点相对校准参数 peer_index_densities 格式非法，已忽略。"}
    peers: list[tuple[float, Optional[str]]] = []
    for item in raw_peers:
        if isinstance(item, Mapping):
            num = _to_float(item.get("density", item.get("index_density", item.get("value"))))
            month = item.get("month")
        else:
            num = _to_float(item)
            month = None
        if num is not None and num > 0:
            peers.append((float(num), str(month).strip() if month else None))
    if len(peers) < 2:
        return {"ok": False, "reason": "too_few_peers", "warning": "多候选点相对校准需要至少 2 个有效对照点，已回退。"}
    site_month = snapshot.month or getattr(snapshot.site, "month", None)
    peer_month = config.get("peer_month")
    if site_month and peer_month and str(peer_month) != str(site_month):
        return {"ok": False, "reason": "month_mismatch", "warning": "多候选点相对校准未生效：对照点统计月份与候选点不一致。"}
    if site_month:
        same = [p for p, m in peers if m is None or str(m) == str(site_month)]
        if len(same) >= 2:
            peers = [(p, str(site_month)) for p in same]
        else:
            return {"ok": False, "reason": "month_mismatch", "warning": "多候选点相对校准未生效：同月份有效对照点不足 2 个。"}
    density = _to_float(density_info.get("density"))
    if site_index is None or site_index <= 0 or density is None or density <= 0:
        return {"ok": False, "reason": "no_site_density", "warning": ""}
    peer_geo = math.exp(sum(math.log(p) for p, _ in peers) / len(peers))
    beta = max(0.0, _cfg_num(config, "peer_heat_elasticity", 0.45))
    rmin = _cfg_num(config, "peer_heat_ratio_min", 0.25)
    rmax = _cfg_num(config, "peer_heat_ratio_max", 4.0)
    hmin = _cfg_num(config, "peer_heat_min", 0.55)
    hmax = _cfg_num(config, "peer_heat_max", 1.85)
    unc = max(0.0, _cfg_num(config, "peer_heat_uncertainty", 0.18))
    raw_ratio = float(density) / peer_geo
    ratio_clamped = _clamp(raw_ratio, rmin, rmax)
    heat_base = _clamp(ratio_clamped ** beta, hmin, hmax)
    heat_lo = _clamp(heat_base * (1.0 - unc), hmin, hmax)
    heat_hi = _clamp(heat_base * (1.0 + unc), hmin, hmax)
    return {
        "ok": True,
        "reason": "",
        "warning": "",
        "peer_count": len(peers),
        "peer_geo_density": peer_geo,
        "site_density": float(density),
        "density_basis": density_info.get("basis"),
        "raw_ratio": raw_ratio,
        "ratio_clamped": ratio_clamped,
        "ratio_min": rmin,
        "ratio_max": rmax,
        "beta": beta,
        "uncertainty": unc,
        "heat_lo": heat_lo,
        "heat_base": heat_base,
        "heat_hi": heat_hi,
        "min": hmin,
        "max": hmax,
    }


def _district_calibration(
    snapshot: SiteSnapshot,
    site_index: Optional[float],
    density_info: Mapping[str, Any],
    config: Mapping[str, Any],
) -> dict[str, Any]:
    """同行政区/同城基准校准（district_relative）：读取 snapshot.extra['district_baseline']。"""
    extra = snapshot.extra if isinstance(snapshot.extra, Mapping) else {}
    raw = extra.get("district_baseline")
    if not isinstance(raw, Mapping) or not raw:
        return {"ok": False, "reason": "not_configured", "warning": ""}
    site_month = snapshot.month or getattr(snapshot.site, "month", None)
    db_month = raw.get("month")
    if db_month and site_month and str(db_month) != str(site_month):
        return {"ok": False, "reason": "month_mismatch", "warning": "同行政区基准校准未生效：基准统计月份与候选点不一致。"}
    site_basis = density_info.get("basis")
    site_val = _to_float(density_info.get("density"))
    baseline_value: Optional[float] = None
    baseline_basis: Optional[str] = None
    density_raw = _to_float(raw.get("index_density"))
    if density_raw is not None and density_raw > 0:
        baseline_value, baseline_basis = float(density_raw), "per_km2"
    else:
        idx_raw = _to_float(raw.get("index"))
        if idx_raw is not None and idx_raw > 0:
            area = _to_float(raw.get("scope_area_km2"))
            if area is not None and area > 0:
                baseline_value, baseline_basis = float(idx_raw) / area, "per_km2"
            else:
                baseline_value, baseline_basis = float(idx_raw), "raw_index"
                site_val = float(site_index) if site_index is not None and site_index > 0 else None
    if baseline_value is None or baseline_value <= 0 or site_val is None or site_val <= 0:
        return {"ok": False, "reason": "invalid_baseline", "warning": "同行政区基准校准未生效：district_baseline 数值无效。"}
    if baseline_basis != site_basis:
        return {"ok": False, "reason": "scope_mismatch", "warning": "同行政区基准校准未生效：基准与候选点指数口径不一致。"}
    beta = max(0.0, _cfg_num(config, "district_heat_elasticity", 0.45))
    rmin = _cfg_num(config, "district_heat_ratio_min", 0.25)
    rmax = _cfg_num(config, "district_heat_ratio_max", 4.0)
    hmin = _cfg_num(config, "district_heat_min", 0.55)
    hmax = _cfg_num(config, "district_heat_max", 1.85)
    unc = max(0.0, _cfg_num(config, "district_heat_uncertainty", 0.18))
    raw_ratio = float(site_val) / float(baseline_value)
    ratio_clamped = _clamp(raw_ratio, rmin, rmax)
    heat_base = _clamp(ratio_clamped ** beta, hmin, hmax)
    heat_lo = _clamp(heat_base * (1.0 - unc), hmin, hmax)
    heat_hi = _clamp(heat_base * (1.0 + unc), hmin, hmax)
    source_obj = raw.get("source")
    if isinstance(source_obj, SourceRef):
        source = source_obj
    elif isinstance(source_obj, Mapping):
        try:
            source = SourceRef.from_dict(source_obj)
        except Exception:
            source = None
    else:
        source = None
    return {
        "ok": True,
        "warning": "",
        "baseline_value": float(baseline_value),
        "baseline_basis": baseline_basis,
        "baseline_month": str(db_month) if db_month else None,
        "adcode": raw.get("adcode"),
        "site_value": float(site_val),
        "raw_ratio": raw_ratio,
        "ratio_clamped": ratio_clamped,
        "beta": beta,
        "uncertainty": unc,
        "heat_lo": heat_lo,
        "heat_base": heat_base,
        "heat_hi": heat_hi,
        "min": hmin,
        "max": hmax,
        "source": source,
    }


def _normalize_brand_text(text: Any) -> str:
    return re.sub(r"[\s\-—_·.,，、（）()【】\[\]]+", "", str(text or "").strip().lower())


def _compute_self_cannibalization(
    snapshot: SiteSnapshot,
    profile: UserProfile,
    params: CostParams,
    config: Mapping[str, Any],
) -> dict[str, Any]:
    """同品牌近距蚕食检测（扫描 competition.items 的品牌/名称与距离）。"""
    r500 = _cfg_num(config, "self_cannibalization_radius_m", 500.0)
    r1000 = _cfg_num(config, "self_cannibalization_outer_radius_m", 1000.0)
    brand = str(profile.brand or params.brand_name or "").strip()
    norm_brand = _normalize_brand_text(brand)
    result: dict[str, Any] = {
        "brand": brand or None,
        "status": "checked",
        "count_500": 0,
        "count_1000": 0,
        "matches": [],
        "radius_500_m": r500,
        "radius_1000_m": r1000,
    }
    if not norm_brand or norm_brand in _BRAND_PLACEHOLDERS:
        result["status"] = "no_brand"
        return result
    if len(norm_brand) < 2:
        result["status"] = "brand_too_short"
        return result
    comp = snapshot.competition if isinstance(snapshot.competition, Mapping) else {}
    items = comp.get("items")
    if not isinstance(items, (list, tuple)) or not items:
        result["status"] = "no_items"
        return result
    comp_radius = _to_float(comp.get("radius_m"))
    matches: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        brand_n = _normalize_brand_text(item.get("brand"))
        name_n = _normalize_brand_text(item.get("name"))
        matched = bool(brand_n and (brand_n == norm_brand or norm_brand in brand_n)) or bool(
            name_n and norm_brand in name_n
        )
        if not matched:
            continue
        matches.append(
            {
                "name": item.get("name"),
                "brand": item.get("brand"),
                "distance_m": _to_float(item.get("distance_m")),
            }
        )
    c500 = sum(1 for m in matches if m["distance_m"] is not None and m["distance_m"] <= r500)
    c1000 = 0
    for m in matches:
        d = m["distance_m"]
        if d is not None and d <= r1000:
            c1000 += 1
        elif d is None and comp_radius is not None and comp_radius <= r1000:
            c1000 += 1
    result.update({"count_500": c500, "count_1000": c1000, "matches": matches})
    return result


def _resolve_fit_category_key(bench: Mapping[str, Any], category_raw: Any) -> str:
    key = str(bench.get("key") or "").strip()
    if key and key != "custom":
        return key
    norm = _normalize_category_text(category_raw)
    if norm in CATEGORY_ALIASES:
        return CATEGORY_ALIASES[norm]
    return DEFAULT_CATEGORY_KEY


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
    *,
    demand_support_base: float = 1.0,
) -> dict[str, Any]:
    """竞争修正（P0-3）：供需分母（demand_support）+ 有效竞争负荷 + 四档集聚状态。

    - demand_support = clamp(relative_heat_base ** gamma, demand_min, demand_max)
    - effective_load = raw_load / demand_support
    - base = clamp(1 / (1 + elasticity * max(0, effective_load - 1)), floor, 1.0)

    性质：relative_heat=1.0 时与原公式逐位一致；固定客流时竞争增强 → 系数严格单调不增。
    """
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
            "demand_support": None,
            "effective_load": None,
            "agglomeration_stage": None,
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

    # ---- P0-3 供需分母：高客流商圈的竞争负荷更轻；相对热度=1.0 时与原公式等价 ----
    gamma = max(0.0, _cfg_num(config, "competition_demand_gamma", 0.60))
    demand_min = _cfg_num(config, "competition_demand_min", 0.60)
    demand_max = _cfg_num(config, "competition_demand_max", 2.50)
    heat_base = _to_float(demand_support_base)
    if heat_base is None or heat_base <= 0:
        heat_base = 1.0
    demand_support = _clamp(heat_base ** gamma, demand_min, demand_max) if gamma > 0 else 1.0
    if demand_support <= 0:
        demand_support = 1.0
    effective_load = load / demand_support

    excess = max(0.0, effective_load - 1.0)
    base = 1.0 / (1.0 + elasticity * excess)
    base = _clamp(base, floor, 1.0)
    low = max(floor, base * (1.0 - band))
    high = min(1.0, base * (1.0 + band))

    # ---- 四档集聚状态 ----
    sparse_below = _cfg_num(config, "agglomeration_sparse_density_below", 2.0)
    healthy_max = _cfg_num(config, "agglomeration_healthy_load_max", 1.5)
    crowded_max = _cfg_num(config, "agglomeration_crowded_load_max", 3.0)
    if density is not None and density < sparse_below:
        stage = "sparse_unproven"
        stage_label = "供给稀少（需求尚未被市场充分验证）"
    elif effective_load <= healthy_max:
        stage = "healthy_cluster"
        stage_label = "良性集聚（客流分母充沛）"
    elif effective_load <= crowded_max:
        stage = "crowded"
        stage_label = "竞争拥挤（需差异化或强品牌）"
    else:
        stage = "oversaturated"
        stage_label = "过密内卷（店均分母被击穿）"

    note = (
        f"竞争修正系数 {base:.3f}：{basis}；仅当竞争高于参考密度时温和下调"
        f"（弹性 {elasticity}，下限 {floor:.2f}），竞争越强系数不会升高；"
        f"供需分母 demand_support={demand_support:.3f}（相对热度 {heat_base:.3f}^{gamma:.2f}）、"
        f"有效竞争负荷 effective_load={effective_load:.3f}、集聚阶段={stage}（{stage_label}）；"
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
        "demand_support": demand_support,
        "effective_load": effective_load,
        "agglomeration_stage": stage,
        "agglomeration_label": stage_label,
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


def _compute_consumption_profile(
    snapshot: SiteSnapshot, config: Mapping[str, Any]
) -> dict[str, Any]:
    """餐饮消费画像解析（P0-2）：

    - 分支 1（兼容既有）：``high / low`` 标签形态 → 原 ``(high - low) / total`` 倾斜度；
    - 分支 2（新增）：价格区间桶形态（``0-49`` / ``100-199`` / ``500-`` / ``≤30`` / ``≥200``）→
      期望餐饮消费、低/高消费占比等效倾斜度（上限沿用 ±max_adjustment）。
    优先 ``dining_consumption_level``，其次 ``consumption_level``。
    """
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
        if total > 0:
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
            if has_high or has_low:
                return {
                    "profile_key": key,
                    "tilt": (high - low) / total,
                    "basis": "high_low_labels",
                    "price_bucket": None,
                }
        if fit_mod.is_price_bucket_mapping(raw):
            bucket_profile = fit_mod.compute_price_bucket_profile(
                raw,
                low_threshold=_cfg_num(config, "price_tier_low_max", 50.0),
                high_threshold=_cfg_num(config, "price_tier_high_min", 100.0),
                open_upper_factor=_cfg_num(config, "price_tier_open_upper_factor", 1.25),
                open_lower_factor=_cfg_num(config, "price_tier_open_lower_factor", 0.50),
                p80_share=_cfg_num(config, "price_tier_p80_share", 0.80),
            )
            if bucket_profile is not None:
                return {
                    "profile_key": key,
                    "tilt": float(bucket_profile["tilt"]),
                    "basis": "price_buckets",
                    "price_bucket": bucket_profile,
                }
    return {"profile_key": None, "tilt": None, "basis": None, "price_bucket": None}


def _consumption_tilt(snapshot: SiteSnapshot) -> tuple[Optional[str], Optional[float]]:
    """从餐饮消费水平/消费水平分布提取倾斜度（兼容旧内部调用）。"""
    info = _compute_consumption_profile(snapshot, {})
    return info["profile_key"], info["tilt"]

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

    profile_info = _compute_consumption_profile(snapshot, config)
    profile_key = profile_info["profile_key"]
    tilt = profile_info["tilt"]
    strength = _cfg_num(config, "aov_consumption_strength", 0.30)
    max_adj = max(0.0, min(abs(_cfg_num(config, "aov_max_adjustment", 0.18)), 0.50))
    profile_source = _find_source(
        snapshot, ("常驻", "客群", "画像"), "消费水平画像来源（按模型假设）"
    )

    if tilt is not None:
        factor = _clamp(1.0 + strength * tilt, 1.0 - max_adj, 1.0 + max_adj)
        bucket_profile = profile_info.get("price_bucket")
        if profile_info.get("basis") == "price_buckets" and isinstance(bucket_profile, Mapping):
            tilt_desc = (
                f"{profile_key} 价格区间桶（期望餐饮消费 {bucket_profile['expected_dining_spend']:.1f} 元；"
                f"低消费≤{bucket_profile['low_threshold']:.0f}元占比 {bucket_profile['low_consumption_share']:.0%}、"
                f"高消费≥{bucket_profile['high_threshold']:.0f}元占比 {bucket_profile['high_consumption_share']:.0%}）"
                f"等效倾斜度 {tilt:+.3f}"
            )
        else:
            tilt_desc = f"{profile_key} 的 high-low 倾斜度 {tilt:+.3f}"
        adj_note = (
            f"消费水平画像修正系数 {factor:.3f}（{tilt_desc}；"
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
    bucket_prof = profile_info.get("price_bucket")
    if profile_info.get("basis") == "price_buckets" and isinstance(bucket_prof, Mapping):
        assumptions.append(
            Assumption(
                text=(
                    f"餐饮消费价格区间桶解析（{profile_key}）：商圈餐饮加权期望消费约 "
                    f"{bucket_prof['expected_dining_spend']:.1f} 元（低消费≤{bucket_prof['low_threshold']:.0f} 元占比 "
                    f"{bucket_prof['low_consumption_share']:.0%}，高消费≥{bucket_prof['high_threshold']:.0f} 元占比 "
                    f"{bucket_prof['high_consumption_share']:.0%}）；分布为相对画像、非实时，用于客单价有限调整与价格带错配诊断。"
                ),
                source=profile_source,
                field="dining_consumption_level",
                value=bucket_prof["expected_dining_spend"],
                unit="元",
                note=f"p80_upper_bound={bucket_prof['p80_upper_bound']}",
            )
        )
    return {
        "range": rv,
        "anchor_kind": anchor_kind,
        "anchor_source": anchor_source,
        "anchor_base": anchor_ba,
        "profile_key": profile_key,
        "profile_basis": profile_info.get("basis"),
        "price_bucket_profile": bucket_prof,
        "tilt": tilt,
        "factor": factor,
        "assumptions": assumptions,
        "warnings": warnings,
    }


# ===========================================================================
# 日客流
# ===========================================================================


def _resolve_calibration(
    *,
    snapshot: SiteSnapshot,
    ref: Optional[ReferenceStore],
    bench: Mapping[str, Any],
    anchor: Optional[float],
    anchor_origin: Optional[str],
    site_index: Optional[float],
    simple_index: Optional[float],
    density_info: Mapping[str, Any],
    config: Mapping[str, Any],
    field_info: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """校准优先级阶梯（P0-1）：

    reference_store > category_benchmark（显式锚点/opt-in 配置锚点）>
    peer_relative（多候选点同口径相对校准）> district_relative（同行政区/同城基准）>
    uncalibrated（默认单点兜底：相对热度=1.0 + 完整未校准警告）。

    返回基础日客流区间（未乘竞争/可达/客群修正）、relative_heat、calibration、说明、假设与警告。
    """
    warnings: list[str] = []
    assumptions: list[Assumption] = []
    bench_lo, bench_ba, bench_hi = bench["daily_customers"]
    ref_band = max(0.0, _cfg_num(config, "reference_uncertainty_band", 0.15))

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

    # ---- 1) 参考店校准（最高优先级；保持既有口径与文案）----
    if ref_ready and ref is not None:
        ref_daily = float(ref.daily_customers)  # type: ignore[arg-type]
        ref_index = float(ref.traffic_index)  # type: ignore[arg-type]
        assert site_index is not None
        ref_site_index = (
            float(simple_index)
            if simple_index is not None and simple_index > 0
            else float(site_index)
        )
        per_index = ref_daily / ref_index
        ratio = ref_site_index / ref_index
        raw_base = ref_site_index * per_index
        ref_source = _reference_source(ref)
        relative_heat = _make_range(
            ratio * (1.0 - ref_band),
            ratio,
            ratio * (1.0 + ref_band),
            unit="系数",
            source=ref_source,
            note="候选点日均指数 ÷ 参考店指数（含参考店 ±不确定性）",
            digits=4,
        )
        calibration_note = (
            f"参考店校准：参考店日客流 {ref_daily:.2f} 人 ÷ 参考店指数 {ref_index:.2f} = "
            f"{per_index:.4f} 人/指数单位；候选点日均客流指数 {ref_site_index:.2f}"
            f"（相对参考店 {ratio:.3f}）→ 未修正日客流 {raw_base:.2f} 人；再乘竞争修正、可达修正"
            f"（区间含参考店 ±{ref_band:.0%}）。"
        )
        assumptions.append(
            Assumption(
                text=calibration_note,
                source=ref_source,
                field="daily_customers",
                value=round(raw_base, 2),
                unit="人/日",
                note=(
                    f"参考店：{ref.store_name or '未命名参考店'}；"
                    "参考店指数需与候选点日均客流指数同口径（daily_traffic 各日型均值 / uv_index）"
                ),
            )
        )
        return {
            "calibration": _CALIBRATION_REFERENCE,
            "calibration_note": calibration_note,
            "base_low": raw_base * (1.0 - ref_band),
            "base_ba": raw_base,
            "base_high": raw_base * (1.0 + ref_band),
            "base_note": (
                f"参考店校准：参考店日客流 {ref_daily:.2f} 人、指数 {ref_index:.2f} → "
                f"{per_index:.4f} 人/指数单位；候选点日均客流指数 {ref_site_index:.2f}"
                f"（相对 {ratio:.3f}）"
            ),
            "relative_heat": relative_heat,
            "capture_rate": None,
            "capture_index": ref_site_index,
            "capture_note": "隐含每单位指数对应进店客流 = 日客流区间 ÷ 候选点日均指数",
            "source": ref_source,
            "assumptions": assumptions,
            "warnings": warnings,
            "extra": {
                "reference_site_index": round(ref_site_index, 2),
                "reference_per_index": round(per_index, 6),
                "reference_ratio": round(ratio, 6),
                "reference_uncorrected_daily_customers": round(raw_base, 2),
                "reference_uncertainty_band": ref_band,
            },
        }

    # ---- 1.5) 实地踩点计数校准（field_audit，P1-3 新增；优先级仅低于参考店）----
    if isinstance(field_info, Mapping) and field_info.get("daily_range") is not None:
        fr = field_info["daily_range"]
        mode = str(field_info.get("mode") or "field_audit")
        fr_source = fr.source or SourceRef.user("实地踩点实测数据")
        relative_heat = _make_range(
            1.0,
            1.0,
            1.0,
            unit="系数",
            source=fr_source,
            note=(
                "实地踩点计数校准（field_audit）：直接采用实地实测口径，相对热度按 1.0；"
                "不再重复乘竞争/可达修正"
            ),
            digits=4,
        )
        calibration_note = (
            f"实地踩点校准（field_audit，{mode}）：{fr.note}；"
            "日客流区间直接采用实地口径（不再乘竞争/可达修正，不再触发未校准警告）。"
        )
        assumptions.append(
            Assumption(
                text=calibration_note,
                source=fr_source,
                field="daily_customers",
                value=round(float(fr.base), 2),
                unit="人/日",
                note=(
                    "实地踩点校准 field_audit（优先级：reference_store > field_audit > "
                    "category_benchmark > peer_relative > district_relative > uncalibrated）"
                ),
            )
        )
        return {
            "calibration": _CALIBRATION_FIELD,
            "calibration_note": calibration_note,
            "base_low": float(fr.low),
            "base_ba": float(fr.base),
            "base_high": float(fr.high),
            "base_note": f"实地踩点校准（{mode}）：{fr.note}",
            "relative_heat": relative_heat,
            "capture_rate": None,
            "capture_index": site_index,
            "capture_note": "实地踩点校准下不计算隐含捕获率（直接采用实测日客流）",
            "source": fr_source,
            "assumptions": assumptions,
            "warnings": warnings,
            "extra": {
                "field_audit_mode": mode,
                "field_audit_daily_meta": field_info.get("daily_meta") or {},
                "anchor_index": None,
                "anchor_origin": None,
            },
        }

    # ---- 2) 品类基准 × 相对热度（显式锚点 / opt-in 配置锚点）----
    if anchor is not None and anchor > 0 and site_index is not None:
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
        formula_source = SourceRef.assumption(
            f"品类基准 × 相对热度 × 竞争修正 × 可达修正（基准：{bench['label']}）",
            is_mock=bool(snapshot.is_mock),
            note="模型公式假设；各因子来源见 assumptions / sources",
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
        calibration_note = (
            f"品类基准 × 相对热度：{bench['label']} 基准日客流 {bench_lo:.0f}/{bench_ba:.0f}/"
            f"{bench_hi:.0f} 人/日 × 相对热度（站点综合指数 {site_index:.2f} ÷ 基准指数 "
            f"{anchor:.2f}，弹性 {elasticity} → {heat_base:.3f}，±{heat_unc:.0%}），"
            "再乘竞争修正与可达修正。"
        )
        assumptions.append(
            Assumption(
                text=calibration_note,
                source=formula_source,
                field="daily_customers",
                value=round(bench_ba * heat_base, 2),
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
        return {
            "calibration": _CALIBRATION_BENCHMARK,
            "calibration_note": calibration_note,
            "base_low": bench_lo * heat_lo,
            "base_ba": bench_ba * heat_base,
            "base_high": bench_hi * heat_hi,
            "base_note": (
                f"品类基准 {bench_lo:.0f}/{bench_ba:.0f}/{bench_hi:.0f} 人/日 × 相对热度 "
                f"{heat_lo:.3f}/{heat_base:.3f}/{heat_hi:.3f}"
            ),
            "relative_heat": relative_heat,
            "capture_rate": None,
            "capture_index": site_index,
            "capture_note": "隐含每单位指数对应进店客流 = 日客流区间 ÷ 候选点综合指数（未校准到具体参考店）",
            "source": formula_source,
            "assumptions": assumptions,
            "warnings": warnings,
            "extra": {
                "anchor_index": anchor,
                "anchor_origin": anchor_origin,
                "anchor_ratio_raw": round(raw_ratio, 6),
                "anchor_ratio_clamped": round(ratio_clamped, 6),
                "heat_elasticity": elasticity,
                "heat_uncertainty": heat_unc,
            },
        }

    # ---- 3) 多候选点相对校准（peer_relative，P0-1 新增）----
    peer_info = _peer_calibration(snapshot, site_index, density_info, config)
    if peer_info.get("reason") not in (None, "", "not_configured"):
        warnings.append(str(peer_info.get("warning") or ""))
    if peer_info.get("ok"):
        if density_info.get("basis") == "raw_index":
            warnings.append(str(density_info.get("warning") or ""))
        heat_lo = float(peer_info["heat_lo"])
        heat_base = float(peer_info["heat_base"])
        heat_hi = float(peer_info["heat_hi"])
        beta = float(peer_info["beta"])
        unc = float(peer_info["uncertainty"])
        pool = min(float(peer_info["min"]), float(peer_info["max"]))
        cap = max(float(peer_info["min"]), float(peer_info["max"]))
        heat_source = SourceRef.benchmark(
            label=(
                f"同行相对热度假设：(候选点密度 ÷ 对照集合密度几何均值)^{beta}，"
                f"夹紧 [{pool:.2f}, {cap:.2f}]，区间 ±{unc:.0%}"
            ),
            note=(
                f"对照点 {peer_info['peer_count']} 个，几何均值密度 {peer_info['peer_geo_density']:.2f}"
                f"（{peer_info['density_basis']}）；相对热度为半校准结果（较参考店校准不确定性更高）"
            ),
            is_mock=bool(snapshot.is_mock),
        )
        formula_source = SourceRef.assumption(
            f"品类基准 × 相对热度（多候选点相对校准）× 竞争修正 × 可达修正（基准：{bench['label']}）",
            is_mock=bool(snapshot.is_mock),
            note="多点横向对比排序适用；单点绝对客流仍需参考店或实地计数核实",
        )
        relative_heat = _make_range(
            heat_lo,
            heat_base,
            heat_hi,
            unit="系数",
            source=heat_source,
            note=(
                f"候选点密度 {peer_info['site_density']:.2f} ÷ 对照集合几何均值 "
                f"{peer_info['peer_geo_density']:.2f} = {peer_info['raw_ratio']:.3f}"
                f"（比例夹紧 [{peer_info['ratio_min']:.2f}, {peer_info['ratio_max']:.2f}] 后取 ^{beta}，"
                f"热度夹紧 [{pool:.2f}, {cap:.2f}]）"
            ),
            digits=4,
        )
        calibration_note = (
            f"多候选点相对热度校准：候选点密度 {peer_info['site_density']:.2f} ÷ 对照集合"
            f"（{peer_info['peer_count']} 点）几何均值 {peer_info['peer_geo_density']:.2f} = "
            f"{peer_info['raw_ratio']:.3f}，弹性 {beta} → 相对热度 {heat_base:.3f}"
            f"（夹紧 [{peer_info['min']:.2f}, {peer_info['max']:.2f}]，±{unc:.0%}）；品类基准 "
            f"{bench_lo:.0f}/{bench_ba:.0f}/{bench_hi:.0f} 人/日 × 相对热度，再乘竞争/可达修正。"
        )
        assumptions.append(
            Assumption(
                text=calibration_note,
                source=formula_source,
                field="daily_customers",
                value=round(bench_ba * heat_base, 2),
                unit="人/日",
                note="多候选点相对校准（peer_relative）：未绑定真实参考店，适用于点位横向对比排序",
            )
        )
        assumptions.append(
            Assumption(
                text=(
                    f"相对热度（同行相对）：候选点密度 {peer_info['site_density']:.2f} ÷ 对照集合几何均值 "
                    f"{peer_info['peer_geo_density']:.2f} = {peer_info['raw_ratio']:.3f}，"
                    f"保守弹性 {beta} → {heat_base:.3f}（区间 ±{unc:.0%}，夹紧 [{peer_info['min']:.2f}, {peer_info['max']:.2f}]）。"
                ),
                source=heat_source,
                field="relative_heat",
                value=relative_heat.base,
                unit="系数",
            )
        )
        warnings.append(
            "当前为多候选点相对热度校准（peer_relative，未绑定真实参考店）：适用于点位横向对比排序，"
            "单点绝对客流仍需参考店或实地计数核实。"
        )
        return {
            "calibration": _CALIBRATION_PEER,
            "calibration_note": calibration_note,
            "base_low": bench_lo * heat_lo,
            "base_ba": bench_ba * heat_base,
            "base_high": bench_hi * heat_hi,
            "base_note": (
                f"品类基准 {bench_lo:.0f}/{bench_ba:.0f}/{bench_hi:.0f} 人/日 × 相对热度（同行相对）"
                f"{heat_lo:.3f}/{heat_base:.3f}/{heat_hi:.3f}"
            ),
            "relative_heat": relative_heat,
            "capture_rate": None,
            "source": formula_source,
            "assumptions": assumptions,
            "warnings": warnings,
            "extra": {
                "peer_count": peer_info["peer_count"],
                "peer_geo_density": round(float(peer_info["peer_geo_density"]), 4),
                "peer_site_density": round(float(peer_info["site_density"]), 4),
                "peer_density_basis": peer_info["density_basis"],
                "peer_raw_ratio": round(float(peer_info["raw_ratio"]), 6),
                "peer_ratio_clamped": round(float(peer_info["ratio_clamped"]), 6),
                "peer_heat_elasticity": beta,
                "peer_heat_uncertainty": unc,
                "peer_heat_min": float(peer_info["min"]),
                "peer_heat_max": float(peer_info["max"]),
                "anchor_index": None,
                "anchor_origin": None,
            },
        }

    # ---- 4) 同行政区/同城基准校准（district_relative，P0-1 新增）----
    district_info = _district_calibration(snapshot, site_index, density_info, config)
    district_warning = str(district_info.get("warning") or "")
    if district_warning:
        warnings.append(district_warning)
    if district_info.get("ok"):
        heat_lo = float(district_info["heat_lo"])
        heat_base = float(district_info["heat_base"])
        heat_hi = float(district_info["heat_hi"])
        beta = float(district_info["beta"])
        unc = float(district_info["uncertainty"])
        pool = min(float(district_info["min"]), float(district_info["max"]))
        cap = max(float(district_info["min"]), float(district_info["max"]))
        d_source = district_info.get("source")
        if not isinstance(d_source, SourceRef):
            d_source = SourceRef.benchmark(
                "同行政区基准（district_baseline）",
                is_mock=bool(snapshot.is_mock),
                note="行政区/同城月级客流基准；半校准口径",
            )
        heat_source = SourceRef.benchmark(
            label=(
                f"同行政区相对热度假设：(候选点 ÷ 同行政区基准)^{beta}，"
                f"夹紧 [{pool:.2f}, {cap:.2f}]，区间 ±{unc:.0%}"
            ),
            note=(
                f"基准值 {district_info['baseline_value']:.2f}（{district_info['baseline_basis']}）；"
                f"行政区基准校准为半校准结果（未绑定真实参考店）"
            ),
            is_mock=bool(snapshot.is_mock),
        )
        formula_source = SourceRef.assumption(
            f"品类基准 × 相对热度（同行政区基准校准）× 竞争修正 × 可达修正（基准：{bench['label']}）",
            is_mock=bool(snapshot.is_mock),
            note="同行政区基准校准（district_relative）；单点绝对客流仍需参考店或实地计数核实",
        )
        relative_heat = _make_range(
            heat_lo,
            heat_base,
            heat_hi,
            unit="系数",
            source=heat_source,
            note=(
                f"候选点 {district_info['site_value']:.2f} ÷ 同行政区基准 "
                f"{district_info['baseline_value']:.2f} = {district_info['raw_ratio']:.3f}"
                f"（弹性 {beta}，夹紧 [{pool:.2f}, {cap:.2f}]，±{unc:.0%}）"
            ),
            digits=4,
        )
        calibration_note = (
            f"同行政区基准相对热度校准：候选点 {district_info['site_value']:.2f} ÷ 同行政区基准 "
            f"{district_info['baseline_value']:.2f} = {district_info['raw_ratio']:.3f}，弹性 {beta} → "
            f"相对热度 {heat_base:.3f}（夹紧 [{district_info['min']:.2f}, {district_info['max']:.2f}]，±{unc:.0%}）；"
            f"品类基准 {bench_lo:.0f}/{bench_ba:.0f}/{bench_hi:.0f} 人/日 × 相对热度，再乘竞争/可达修正。"
        )
        assumptions.append(
            Assumption(
                text=calibration_note,
                source=formula_source,
                field="daily_customers",
                value=round(bench_ba * heat_base, 2),
                unit="人/日",
                note="同行政区基准校准（district_relative，半校准）",
            )
        )
        assumptions.append(
            Assumption(
                text=(
                    f"相对热度（同行政区基准）：候选点 {district_info['site_value']:.2f} ÷ 基准 "
                    f"{district_info['baseline_value']:.2f} = {district_info['raw_ratio']:.3f}，"
                    f"保守弹性 {beta} → {heat_base:.3f}（区间 ±{unc:.0%}）。"
                ),
                source=heat_source,
                field="relative_heat",
                value=relative_heat.base,
                unit="系数",
            )
        )
        warnings.append(
            "当前为同行政区/同城基准校准（district_relative，半校准，未绑定真实参考店）："
            "适用于量级参考与横向比较；单点绝对客流仍需参考店或实地计数核实。"
        )
        return {
            "calibration": _CALIBRATION_DISTRICT,
            "calibration_note": calibration_note,
            "base_low": bench_lo * heat_lo,
            "base_ba": bench_ba * heat_base,
            "base_high": bench_hi * heat_hi,
            "base_note": (
                f"品类基准 {bench_lo:.0f}/{bench_ba:.0f}/{bench_hi:.0f} 人/日 × 相对热度（同行政区基准）"
                f"{heat_lo:.3f}/{heat_base:.3f}/{heat_hi:.3f}"
            ),
            "relative_heat": relative_heat,
            "capture_rate": None,
            "source": formula_source,
            "assumptions": assumptions,
            "warnings": warnings,
            "extra": {
                "district_baseline_value": round(float(district_info["baseline_value"]), 4),
                "district_baseline_basis": district_info["baseline_basis"],
                "district_site_value": round(float(district_info["site_value"]), 4),
                "district_raw_ratio": round(float(district_info["raw_ratio"]), 6),
                "district_heat_elasticity": beta,
                "district_heat_uncertainty": unc,
                "district_heat_min": float(district_info["min"]),
                "district_heat_max": float(district_info["max"]),
                "anchor_index": None,
                "anchor_origin": None,
            },
        }

    # ---- 5) 未校准（默认单点兜底：D1 防呆底线，必须保持）----
    reasons: list[str] = []
    if ref is not None and not ref_ready:
        reasons.append("参考店数据不足")
    if site_index is None:
        reasons.append("候选点位缺少有效客流指数")
    if anchor is None:
        reasons.append("缺少同口径基准（参考店 / 同城均值 / 显式锚点）")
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
    calibration_note = (
        f"未校准：{'；'.join(reasons)}。相对热度按 1.0 处理，日客流由品类基准 "
        f"{bench_lo:.0f}/{bench_ba:.0f}/{bench_hi:.0f} 人/日 × 竞争修正 × "
        f"可达修正得到，区间不确定性较高；请提供同口径基准："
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
            value=round(bench_ba, 2),
            unit="人/日",
            note="未校准警告必须展示给用户",
        )
    )
    return {
        "calibration": _CALIBRATION_UNCALIBRATED,
        "calibration_note": calibration_note,
        "base_low": bench_lo,
        "base_ba": bench_ba,
        "base_high": bench_hi,
        "base_note": f"品类基准 {bench_lo:.0f}/{bench_ba:.0f}/{bench_hi:.0f} 人/日 × 相对热度 1.0",
        "relative_heat": relative_heat,
        "capture_rate": None,
        "source": uncal_source,
        "assumptions": assumptions,
        "warnings": warnings,
        "extra": {"uncalibrated_reasons": reasons},
    }


def _finalize_daily_customers(
    cal: Mapping[str, Any],
    comp_rv: RangeValue,
    reach_rv: RangeValue,
    *,
    audience_fit: Optional[Mapping[str, Any]] = None,
    apply_audience: bool = False,
    skip_adjustments: bool = False,
) -> tuple[RangeValue, Optional[RangeValue], float, bool]:
    """把基础日客流区间 × 竞争修正 × 可达修正（× 可选客群匹配系数）合成最终日客流区间，
    并按最终日客流区间同步计算隐含捕获率 ``capture_rate``（确保与日客流口径一致）。

    ``skip_adjustments=True``（实地踩点校准 field_audit）：实测日客流已含现场竞争/可达影响，
    不再重复乘竞争/可达修正（避免二次扣减），仅保留可选的客群匹配温和修正。
    """
    if skip_adjustments:
        comp_lo = comp_ba = comp_hi = 1.0
        reach_lo = reach_ba = reach_hi = 1.0
    else:
        comp_lo, comp_ba, comp_hi = comp_rv.low, comp_rv.base, comp_rv.high
        reach_lo, reach_ba, reach_hi = reach_rv.low, reach_rv.base, reach_rv.high
    aud_factor = 1.0
    aud_applied = False
    if (
        apply_audience
        and isinstance(audience_fit, Mapping)
        and audience_fit.get("status") == "ok"
        and _to_float(audience_fit.get("factor")) is not None
    ):
        aud_factor = float(audience_fit["factor"])  # type: ignore[arg-type]
        aud_applied = True
    low = float(cal["base_low"]) * comp_lo * reach_lo * aud_factor
    base = float(cal["base_ba"]) * comp_ba * reach_ba * aud_factor
    high = float(cal["base_high"]) * comp_hi * reach_hi * aud_factor
    if skip_adjustments:
        note = f"{cal['base_note']} × 竞争/可达修正按 1.000 处理（实地踩点实测口径）"
    else:
        note = (
            f"{cal['base_note']} × 竞争修正 {comp_lo:.3f}/{comp_ba:.3f}/{comp_hi:.3f} × 可达修正 "
            f"{reach_lo:.3f}/{reach_ba:.3f}/{reach_hi:.3f}"
        )
    if aud_applied:
        note += f" × 客群匹配修正 {aud_factor:.3f}"
    rv = _make_range(
        low,
        base,
        high,
        unit="人/日",
        source=cal.get("source"),
        note=note,
        digits=2,
    )
    capture_rate: Optional[RangeValue] = cal.get("capture_rate")
    cap_index = _to_float(cal.get("capture_index"))
    if cap_index is not None and cap_index > 0:
        capture_rate = _make_range(
            low / cap_index,
            base / cap_index,
            high / cap_index,
            unit="人/指数单位",
            source=cal.get("source"),
            note=str(cal.get("capture_note") or "隐含每单位指数对应进店客流 = 日客流区间 ÷ 候选点客流指数"),
            digits=4,
        )
    return rv, capture_rate, aud_factor, aud_applied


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

    # ---- P1：提前解析品类键 / 渠道覆盖 / 实地踩点回填（field_audit 优先级仅低于参考店）----
    category_key = _resolve_fit_category_key(bench, category_raw)
    par_extras = par.extras if isinstance(par.extras, Mapping) else {}
    channel_model_extras = par_extras.get("channel_model") if isinstance(par_extras.get("channel_model"), Mapping) else None
    channel_cfg_norm = channels_mod.normalize_channel_model_overrides(
        channel_model_extras, store_type=store_type, category_key=category_key
    )
    snap_fa = snap.extra.get("field_audit") if isinstance(snap.extra, Mapping) else None
    par_fa = par_extras.get("field_audit")
    field_raw = field_audit_mod.merge_field_audit_raw(snap_fa, par_fa)
    field_info = field_audit_mod.evaluate_field_audit(
        field_raw,
        category_key=category_key,
        delivery_share=float(channel_cfg_norm.get("delivery_share") or 0.0),
    )
    if field_info.get("provided"):
        warnings.extend(field_info.get("warnings") or [])

    density_info = _compute_site_density(snap, site_index)
    cal_info = _resolve_calibration(
        snapshot=snap,
        ref=ref,
        bench=bench,
        anchor=anchor,
        anchor_origin=anchor_origin,
        site_index=site_index,
        simple_index=index_info["simple_index"],
        density_info=density_info,
        config=config,
        field_info=field_info,
    )
    warnings.extend(cal_info["warnings"])

    comp_info = _compute_competition(
        snap,
        config,
        competition_source,
        demand_support_base=cal_info["relative_heat"].base,
    )
    comp_rv: RangeValue = comp_info["range"]
    warnings.extend(comp_info["warnings"])

    reach_info = _compute_reach(snap, store_type, config, reach_source)
    reach_rv: RangeValue = reach_info["range"]
    warnings.extend(reach_info["warnings"])

    # ---- P0-2：客群-品类匹配 / 时段对齐 / 餐饮价格带诊断 ----
    profile_cfg = fit_mod.resolve_category_profile(category_key)
    audience_fit = fit_mod.evaluate_audience_fit(
        snap,
        category_key,
        profile_cfg,
        weights={
            "age": _cfg_num(config, "audience_age_weight", 0.45),
            "preference": _cfg_num(config, "audience_preference_weight", 0.35),
            "tgi": _cfg_num(config, "audience_tgi_weight", 0.20),
        },
        tgi_floor=_cfg_num(config, "audience_tgi_floor", 0.50),
        tgi_ceiling=_cfg_num(config, "audience_tgi_ceiling", 1.50),
        factor_min=_cfg_num(config, "audience_factor_min", 0.90),
        factor_max=_cfg_num(config, "audience_factor_max", 1.10),
    )
    time_slot_fit = fit_mod.evaluate_time_slot_fit(
        snap,
        category_key,
        profile_cfg,
        min_sampled_hours=int(_cfg_num(config, "time_slot_min_sampled_hours", 4.0)),
        min_coverage=_cfg_num(config, "time_slot_min_coverage", 0.30),
        medium_below=_cfg_num(config, "time_slot_mismatch_medium_below", 0.75),
        high_below=_cfg_num(config, "time_slot_mismatch_high_below", 0.55),
    )
    apply_audience = _to_bool(config.get("enable_audience_adjustment"))
    daily_rv, capture_rate_rv, aud_factor, aud_applied = _finalize_daily_customers(
        cal_info,
        comp_rv,
        reach_rv,
        audience_fit=audience_fit,
        apply_audience=apply_audience,
        skip_adjustments=(cal_info.get("calibration") == _CALIBRATION_FIELD),
    )
    # P1-3：未提供实地客流计数但回填了微观曝光评分时，可按配置温和修正日客流（默认开启，[0.75, 1.15]）
    if field_info.get("exposure_will_apply"):
        exp_factor = float(field_info.get("exposure_factor") or 1.0)
        daily_rv = _make_range(
            daily_rv.low * exp_factor,
            daily_rv.base * exp_factor,
            daily_rv.high * exp_factor,
            unit="人/日",
            source=daily_rv.source,
            note=f"{daily_rv.note or ''} × 微观曝光温和修正 {exp_factor:.3f}".strip(" ×"),
            digits=2,
        )
        if capture_rate_rv is not None:
            cap_index = _to_float(cal_info.get("capture_index"))
            if cap_index is not None and cap_index > 0:
                capture_rate_rv = _make_range(
                    daily_rv.low / cap_index,
                    daily_rv.base / cap_index,
                    daily_rv.high / cap_index,
                    unit="人/指数单位",
                    source=cal_info.get("source"),
                    note=str(
                        cal_info.get("capture_note")
                        or "隐含每单位指数对应进店客流 = 日客流区间 ÷ 候选点客流指数"
                    ),
                    digits=4,
                )
    audience_fit = {**audience_fit, "applied": bool(aud_applied), "applied_factor": aud_factor}
    daily_info = {
        "range": daily_rv,
        "relative_heat": cal_info["relative_heat"],
        "capture_rate": capture_rate_rv,
        "calibration": cal_info["calibration"],
        "calibration_note": cal_info["calibration_note"],
        "assumptions": cal_info["assumptions"],
        "warnings": [],
        "extra": cal_info["extra"],
    }

    # ---- P1-1：门店产能上限诊断（默认只读诊断；cap_at_capacity=True 时才封顶日客流）----
    # 双渠道开启时，实际日总单量 = daily_rv × ((1 - share) + share × bike_reach_factor)；
    # 按实际日总单量检查并封顶，确保 cap_at_capacity=True 下 total_daily_orders 严格 ≤ Q_max。
    orders_multiplier = 1.0
    if channel_cfg_norm.get("enabled"):
        bike_for_cap = channels_mod.compute_bike_reach_factor(
            snap,
            reference_km2=channel_cfg_norm["bike_area_reference_km2"],
            minutes=channel_cfg_norm["bike_minutes"],
        )
        share_cap = float(channel_cfg_norm.get("delivery_share") or 0.0)
        orders_multiplier = (1.0 - share_cap) + share_cap * float(bike_for_cap["factor"])
        if orders_multiplier <= 0:
            orders_multiplier = 1.0
    if abs(orders_multiplier - 1.0) > 1e-9:
        effective_orders_rv = _make_range(
            daily_rv.low * orders_multiplier,
            daily_rv.base * orders_multiplier,
            daily_rv.high * orders_multiplier,
            unit="单/日",
            source=daily_rv.source,
            note=daily_rv.note or "",
            digits=2,
        )
    else:
        effective_orders_rv = daily_rv

    capacity_overrides = par_extras.get("capacity") if isinstance(par_extras.get("capacity"), Mapping) else None
    capacity_limit = channels_mod.compute_capacity_limit(
        par.store_area,
        par.employees,
        category_key=category_key,
        overrides=capacity_overrides,
    )
    capacity_info = channels_mod.evaluate_capacity(
        effective_orders_rv,
        capacity_limit,
        cap_at_capacity=bool(channel_cfg_norm.get("cap_at_capacity")),
        source=daily_rv.source,
    )
    warnings.extend(capacity_info["warnings"])
    if bool(channel_cfg_norm.get("cap_at_capacity")) and capacity_info.get("available"):
        qmax = float(capacity_info["max_daily_orders"])
        if abs(orders_multiplier - 1.0) > 1e-9:
            # 截断后确保 evaluate_channels 输出的 total_daily_orders = daily_rv × orders_multiplier ≤ Q_max
            demand_cap = qmax / orders_multiplier
            raw_low = min(float(daily_rv.low), demand_cap)
            raw_base = min(float(daily_rv.base), demand_cap)
            raw_high = min(float(daily_rv.high), demand_cap)
            # 向下按两位小数取整，避免浮点四舍五入后乘 orders_multiplier 略超 Q_max
            cap_low = math.floor(raw_low * 100.0 + 1e-9) / 100.0
            cap_base = math.floor(raw_base * 100.0 + 1e-9) / 100.0
            cap_high = math.floor(raw_high * 100.0 + 1e-9) / 100.0
            capped_flag = any(
                float(v) > demand_cap + 1e-9
                for v in (daily_rv.low, daily_rv.base, daily_rv.high)
            )
            suffix = (
                f"；受门店面积/人力产能上限封顶（总单量 Q_max={qmax:,.2f} 单/日）"
                if capped_flag
                else ""
            )
            daily_rv = RangeValue(
                cap_low,
                cap_base,
                cap_high,
                unit=daily_rv.unit or "人/日",
                source=daily_rv.source,
                note=(daily_rv.note or "") + suffix,
            )
            capacity_info["capped_daily_range"] = {
                "low": round(cap_low * orders_multiplier, 2),
                "base": round(cap_base * orders_multiplier, 2),
                "high": round(cap_high * orders_multiplier, 2),
            }
        else:
            daily_rv = channels_mod.cap_daily_range(
                daily_rv, qmax, source=daily_rv.source, note=daily_rv.note
            )
            capacity_info["capped_daily_range"] = {
                "low": daily_rv.low,
                "base": daily_rv.base,
                "high": daily_rv.high,
            }
        daily_info["range"] = daily_rv
        if capture_rate_rv is not None:
            cap_index = _to_float(cal_info.get("capture_index"))
            if cap_index is not None and cap_index > 0:
                capture_rate_rv = _make_range(
                    daily_rv.low / cap_index,
                    daily_rv.base / cap_index,
                    daily_rv.high / cap_index,
                    unit="人/指数单位",
                    source=cal_info.get("source"),
                    note=str(cal_info.get("capture_note") or "隐含每单位指数对应进店客流 = 日客流区间 ÷ 候选点客流指数"),
                    digits=4,
                )
                daily_info["capture_rate"] = capture_rate_rv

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

    # 价格带错配诊断（桶型餐饮消费画像 + 客单价锚点）
    price_bucket_profile = aov_info.get("price_bucket_profile")
    anchor_aov_base = float(aov_info.get("anchor_base", aov_rv.base))
    if isinstance(price_bucket_profile, Mapping):
        price_tier_fit = fit_mod.evaluate_price_tier_fit(
            price_bucket_profile,
            anchor_aov_base,
            mismatch_ratio=_cfg_num(config, "price_tier_mismatch_ratio", 1.60),
        )
        price_tier_fit["profile_key"] = aov_info.get("profile_key")
        price_tier_fit["basis"] = "price_buckets"
    else:
        price_tier_fit = {
            "mismatch": False,
            "expected_dining_spend": None,
            "anchor_aov": round(anchor_aov_base, 2),
            "ratio_anchor_to_expected": None,
            "p80_upper_bound": None,
            "low_consumption_share": None,
            "high_consumption_share": None,
            "reasons": [],
            "profile_key": aov_info.get("profile_key"),
            "basis": aov_info.get("profile_basis"),
        }
    cannibal_info = _compute_self_cannibalization(snap, prof, par, config)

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
    # ---- P1-1：双渠道（堂食 + 外卖）营收拆分（未开启 channel_model.enabled 时与 P0 完全一致）----
    channel_info = channels_mod.evaluate_channels(
        snapshot=snap,
        category_key=category_key,
        store_type=store_type,
        days=days,
        daily_range=daily_rv,
        aov_range=aov_rv,
        channel_model=channel_model_extras,
    )
    if channel_info["enabled"]:
        monthly_rv = _make_range(
            channel_info["monthly_revenue_levels"]["low"],
            channel_info["monthly_revenue_levels"]["base"],
            channel_info["monthly_revenue_levels"]["high"],
            unit="元/月",
            source=SourceRef.assumption(
                "双渠道月营收 = 堂食单量 × 客单价 × 营业天数 + 外卖单量 × 客单价 × 外卖客单价系数 × 营业天数",
                is_mock=bool(snap.is_mock),
                note=(
                    f"营业天数 {days:g} 天/月；外卖订单占比 {channel_info['delivery_share']:.0%}、"
                    f"外卖客单价系数 {channel_info['delivery_aov_multiplier']:.2f}、"
                    f"骑行可达修正 {channel_info['bike_reach_factor']:.3f}"
                ),
            ),
            note=(
                f"双渠道月营收区间 = 堂食（{1 - channel_info['delivery_share']:.0%}）× 客单价 + 外卖"
                f"（{channel_info['delivery_share']:.0%} × 骑行修正 {channel_info['bike_reach_factor']:.3f}）"
                f"× 客单价 × {channel_info['delivery_aov_multiplier']:.2f}；为估算区间，不是保证值"
            ),
            digits=2,
        )
        warnings.extend(channel_info["warnings"])
    else:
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
    if field_info.get("provided"):
        assumptions.extend(field_info.get("assumptions") or [])
    assumptions.extend(aov_info["assumptions"])

    if audience_fit.get("status") == "ok":
        assumptions.append(
            Assumption(
                text=(
                    f"客群-品类匹配度（{audience_fit.get('label') or category_key}）：得分 "
                    f"{audience_fit.get('score')}（年龄 {audience_fit['components'].get('age')}、"
                    f"偏好 {audience_fit['components'].get('preference')}、TGI {audience_fit['components'].get('tgi')}），"
                    f"建议温和系数 {audience_fit.get('factor')}；"
                    + (
                        f"已按系数 {aud_factor:.3f} 计入日客流。"
                        if aud_applied
                        else "默认仅诊断提示（未乘入日客流；可在 params.extras['revenue_model']['enable_audience_adjustment']=True 时启用温和修正）。"
                    )
                ),
                source=SourceRef.assumption(
                    "客群-品类匹配度模型假设（config/category_profiles.yaml）",
                    is_mock=bool(snap.is_mock),
                ),
                field="audience_fit",
                value=audience_fit.get("score"),
                unit="得分",
                note=f"applied={aud_applied}；applied_factor={aud_factor}",
            )
        )
    if time_slot_fit.get("status") == "ok":
        assumptions.append(
            Assumption(
                text=(
                    f"时段-业态对齐（{time_slot_fit.get('label') or category_key}）：主营时段指数均值 ÷ "
                    f"全部采样均值 = {time_slot_fit.get('alignment_ratio')}（主营时段覆盖率 "
                    f"{float(time_slot_fit.get('coverage') or 0):.0%}；{time_slot_fit.get('note')}）。"
                ),
                source=SourceRef.assumption(
                    "时段-业态对齐模型假设（config/category_profiles.yaml）",
                    is_mock=bool(snap.is_mock),
                ),
                field="time_slot_fit",
                value=time_slot_fit.get("alignment_ratio"),
                unit="系数",
            )
        )
    elif time_slot_fit.get("status") == "insufficient_hours":
        assumptions.append(
            Assumption(
                text=str(time_slot_fit.get("note") or "小时客流采样不足，未判断时段-业态对齐。"),
                source=SourceRef.assumption(
                    "时段-业态对齐模型假设（config/category_profiles.yaml）",
                    is_mock=bool(snap.is_mock),
                ),
                field="time_slot_fit",
                value=None,
                note="insufficient_hours：不误报时段错配",
            )
        )
    if isinstance(price_bucket_profile, Mapping):
        assumptions.append(
            Assumption(
                text=(
                    f"价格带匹配诊断：门店客单价锚点 {price_tier_fit.get('anchor_aov')} 元 vs 商圈餐饮期望消费 "
                    f"{price_bucket_profile.get('expected_dining_spend')} 元（80% 累积上限约 "
                    f"{price_bucket_profile.get('p80_upper_bound')} 元）；"
                    + ("存在价格带错配嫌疑。" if price_tier_fit.get("mismatch") else "未见明显价格带错配。")
                ),
                source=SourceRef.assumption(
                    "价格带错配诊断模型假设（dining_consumption_level 价格区间桶）",
                    is_mock=bool(snap.is_mock),
                ),
                field="price_tier_fit",
                value=price_bucket_profile.get("expected_dining_spend"),
                unit="元",
            )
        )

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
            text=str(capacity_info.get("note") or "门店产能上限未计算"),
            source=SourceRef.assumption(
                "门店产能上限模型假设（config/category_profiles.yaml::capacity）",
                is_mock=bool(snap.is_mock),
            ),
            field="capacity",
            value=capacity_info.get("max_daily_orders"),
            unit="单/日",
            note=(
                f"exceeded={capacity_info.get('exceeded')}；"
                f"cap_at_capacity={channel_cfg_norm.get('cap_at_capacity')}；"
                f"利用率（中位）={capacity_info.get('utilization_ratio')}"
            ),
        )
    )
    if channel_info["enabled"]:
        assumptions.append(
            Assumption(
                text=str(channel_info.get("note") or "双渠道拆分（堂食 + 外卖）"),
                source=SourceRef.assumption(
                    "双渠道渠道参数（config/category_profiles.yaml::channel_defaults；可由 params.extras['channel_model'] 覆盖）",
                    is_mock=bool(snap.is_mock),
                ),
                field="channels",
                value=channel_info.get("delivery_revenue_share"),
                unit="元/月占比",
                note=(
                    f"外卖月营收 {channel_info.get('monthly_delivery_revenue')} 元/月；"
                    f"外卖月单量 {channel_info.get('monthly_delivery_orders')} 单/月；"
                    f"外卖佣金率 {channel_info.get('delivery_commission_rate')}；"
                    f"单均包材 {channel_info.get('packaging_cost_per_order')} 元/单"
                ),
            )
        )
    assumptions.append(
        Assumption(
            text=(
                (
                    f"双渠道月营收 = 堂食单量 × 客单价 × 营业天数 + 外卖单量 × 客单价 × 外卖客单价系数 × 营业天数"
                    f"（{days:g} 天/月）；输出低/中/高区间，不是保证值。"
                    if channel_info["enabled"]
                    else f"月营收 = 日客流 × 客单价 × 营业天数（{days:g} 天/月，"
                    "取自 params.operating_days_per_month 或默认 30 天）；输出低/中/高区间，不是保证值。"
                )
            ),
            source=SourceRef.assumption(
                (
                    "双渠道月营收公式假设（堂食 + 外卖）"
                    if channel_info["enabled"]
                    else "月营收公式假设：月营收 = 日客流 × 客单价 × 营业天数"
                ),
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
            "peer_relative: relative_heat = clamp(clamp(density / geomean(peer_densities), 0.25, 4.0) ^ 0.45, 0.55, 1.85); "
            "district_relative: relative_heat = clamp(clamp(site / district_baseline, 0.25, 4.0) ^ 0.45, 0.55, 1.85); "
            "competition_adj uses demand_support = clamp(relative_heat ^ 0.60, 0.60, 2.50), "
            "effective_load = raw_load / demand_support; "
            "monthly_revenue = daily_customers × average_order_value × operating_days; "
            "field_audit: daily = field_observed × (visibility_capture × micro_exposure_factor) × entry_conversion "
            "(no competition/reach re-application); "
            "channels: monthly_revenue = daily × days × ((1 - delivery_share) × AOV + delivery_share × bike_reach_factor × AOV × delivery_aov_multiplier)"
        ),
        "adjustments": {
            "competition_base": comp_rv.base,
            "reach_base": reach_rv.base,
            "relative_heat_base": daily_info["relative_heat"].base,
            "audience_factor_applied": aud_applied,
            "audience_factor": aud_factor,
        },
        "scope_area_km2": density_info.get("area_km2"),
        "site_index_density": density_info.get("density"),
        "density_basis": density_info.get("basis"),
        "audience_fit": audience_fit,
        "time_slot_fit": time_slot_fit,
        "price_tier_fit": price_tier_fit,
        "competition_analysis": {
            "raw_load": (
                round(float(comp_info["load"]), 4)
                if comp_info.get("load") is not None
                else None
            ),
            "demand_support": (
                round(float(comp_info["demand_support"]), 4)
                if comp_info.get("demand_support") is not None
                else None
            ),
            "effective_load": (
                round(float(comp_info["effective_load"]), 4)
                if comp_info.get("effective_load") is not None
                else None
            ),
            "agglomeration_stage": comp_info.get("agglomeration_stage"),
            "agglomeration_label": comp_info.get("agglomeration_label"),
            "density_per_km2": comp_info.get("density"),
        },
        "self_cannibalization": cannibal_info,
        "capacity": capacity_info,
        "is_mock": bool(snap.is_mock) or bool(getattr(snap.site, "is_mock", False)),
    }
    if channel_info["enabled"]:
        extra["channels"] = channel_info
    extra.update(daily_info.get("extra") or {})
    if field_info.get("provided"):
        extra["field_audit"] = field_audit_mod.to_extra(field_info)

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


def estimate_batch(
    snapshots: Sequence[SiteSnapshot | Mapping[str, Any]],
    profile: UserProfile | Mapping[str, Any] | None,
    params: Optional[CostParams | Mapping[str, Any]] = None,
    reference_store: Optional[ReferenceStore | Mapping[str, Any]] = None,
) -> list[RevenueEstimate]:
    """批量估算（P0-1）：同口径多候选点相对校准（``peer_relative``）。

    - 先对每个快照计算综合指数与统计范围面积密度（``site_index ÷ scope_area_km2``）；
    - 对每个快照，把同批次中**同月份、同密度口径（per_km2 或 raw_index）且密度有效**的
      全部候选点（含自身）作为对照集合；仅当有效对照点 ≥ 2 时，通过
      ``params.extras["revenue_model"]["peer_index_densities"]`` 交给 ``estimate()``；
    - 参考店校准 / 显式锚点优先级仍高于 ``peer_relative``；对照不足或单点批次保持
      ``estimate()`` 原有行为（可能为 ``district_relative`` 或 ``uncalibrated``）；
    - 不修改调用方传入的 ``params`` / ``profile``；返回与输入快照顺序一致的估算列表。
    """
    snap_objs = [_as_snapshot(s) for s in (snapshots or [])]
    if not snap_objs:
        return []
    prof = _as_profile(profile)
    base_params = _as_params(params)
    provided_ref = _as_reference_store(reference_store)

    infos: list[dict[str, Any]] = []
    for snap in snap_objs:
        overrides = _extract_overrides(prof, base_params, snap)
        config = _build_config(overrides)
        index_info = _compute_site_index(snap, config)
        density_info = _compute_site_density(snap, index_info["site_index"])
        month = snap.month or getattr(snap.site, "month", None)
        infos.append(
            {
                "snapshot": snap,
                "density": density_info.get("density"),
                "basis": density_info.get("basis"),
                "month": str(month) if month else None,
                "has_index": index_info.get("site_index") is not None,
            }
        )

    results: list[RevenueEstimate] = []
    for info in infos:
        par_copy = copy.deepcopy(base_params)
        par_copy.extras = dict(par_copy.extras or {})
        if info["density"] is not None and float(info["density"]) > 0 and info["has_index"]:
            month_key = info["month"] or "unknown"
            peer_values: list[float] = []
            for other in infos:
                if other["density"] is None or float(other["density"]) <= 0:
                    continue
                if not other["has_index"]:
                    continue
                if other["basis"] != info["basis"]:
                    continue
                other_month = other["month"] or "unknown"
                if other_month != month_key:
                    continue
                peer_values.append(float(other["density"]))
            if len(peer_values) >= 2:
                nested = dict(par_copy.extras.get("revenue_model") or {})
                nested["peer_index_densities"] = peer_values
                if info["month"]:
                    nested["peer_month"] = info["month"]
                par_copy.extras["revenue_model"] = nested
        results.append(estimate(info["snapshot"], prof, par_copy, provided_ref))
    return results
