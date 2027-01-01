"""P0-2 位置特征激活：餐饮价格带解析、客群-品类匹配度、时段-业态对齐（纯函数，确定性）。

对应 ``docs/plans/P0_DECISION_UPGRADE_PLAN.md`` 第 3.2 节（AC-4 / AC-5）：

- **餐饮消费价格区间桶解析**：云睿真实返回的 ``dining_consumption_level`` 是价格区间桶
  （如 ``0-49`` / ``50-99`` / ``100-199`` / ``500-`` / ``≤30`` / ``≥200``）。本模块解析桶中值、
  计算商圈餐饮加权期望客单价 ``expected_dining_spend``、低/高消费占比与等效倾斜度，
  并给出与门店客单价锚点的错配诊断（价格带错配 → 供 ``ria.report.risks`` 触发 ``PRICE_TIER_MISMATCH``）。
- **客群-品类匹配度**：综合目标年龄占比（权重 0.45）、餐饮偏好命中占比（0.35）、目标年龄段 TGI（0.20）；
  缺失子维度自动按可用维度重归一化；全部缺失时返回 ``score=None`` / ``factor=1.0``。
  输出 ``audience_fit_score ∈ [0,1]`` 与温和系数 ``factor ∈ [factor_min, factor_max]``（默认 [0.90, 1.10]）。
- **时段-业态对齐**：比较主营时段客流指数与全天采样均值；小时采样不足（<4 小时或主营时段覆盖率 <0.30）
  时返回 ``status="insufficient_hours"`` 与核实提示，**绝不误报** ``TIME_SLOT_MISMATCH``。

配置来源：``config/category_profiles.yaml``（品类画像与主营时段）；所有阈值/权重可由
``ria/revenue/benchmarks.py`` 的模型配置覆盖，本模块不硬编码业务阈值（仅提供缺省参数）。
所有输出都是诊断用模型假设，不把指数换算成人数、不构成承诺。
"""
from __future__ import annotations

import math
import os
import re
from pathlib import Path
from typing import Any, Mapping, Optional

import yaml

from ria.contracts import SiteSnapshot, snapshot_demographic

__all__ = [
    "PROFILE_CONFIG_PATH",
    "load_category_profiles_config",
    "resolve_category_profile",
    "evaluate_audience_fit",
    "evaluate_time_slot_fit",
    "is_price_bucket_mapping",
    "parse_price_buckets",
    "compute_price_bucket_profile",
    "evaluate_price_tier_fit",
]

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
PROFILE_CONFIG_PATH = _PROJECT_ROOT / "config" / "category_profiles.yaml"

_PROFILES_CACHE: dict[str, tuple[int, dict[str, Any]]] = {}

#: 缺省品类画像（YAML 不可用时的兜底；与 config/category_profiles.yaml 的 generic 一致）。
_FALLBACK_PROFILE: dict[str, Any] = {
    "label": "通用餐饮",
    "target_age_buckets": ["19-24", "25-29", "30-34", "35-39", "40-44"],
    "target_age_benchmark_share": 0.55,
    "preference_keys": ["快餐"],
    "preference_benchmark_share": 0.12,
    "primary_hours": [11, 12, 13, 14, 17, 18, 19, 20],
    "crowd_bias": "balanced",
}

_DEFAULT_WEIGHTS = {"age": 0.45, "preference": 0.35, "tgi": 0.20}

_BUCKET_RANGE_RE = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*(?:-|~|—|–|至|到)\s*(\d+(?:\.\d+)?)\s*元?\s*$"
)
_BUCKET_OPEN_UPPER_RE = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*(?:\+|元)?\s*(?:以上|起|及以上)?\s*$"
)
_BUCKET_OPEN_UPPER_DASH_RE = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*元?\s*[-~—–]\s*$"
)
_BUCKET_GE_RE = re.compile(r"^\s*(?:≥|>=|大于等于)\s*(\d+(?:\.\d+)?)\s*元?\s*$")
_BUCKET_LE_RE = re.compile(r"^\s*(?:≤|<=|小于等于)\s*(\d+(?:\.\d+)?)\s*元?\s*$")
_BUCKET_UNDER_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*元?\s*(?:以下|以内)\s*$")
_BUCKET_ABOVE_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*元?\s*(?:以上)\s*$")

_LEGACY_LABELS = {
    "high", "高", "高消费",
    "low", "低", "低消费",
    "mid", "mid_high", "mid_low", "中", "中高", "中低",
}


# ---------------------------------------------------------------------------
# 配置加载
# ---------------------------------------------------------------------------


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


def load_category_profiles_config(path: Optional[Path | str] = None) -> dict[str, Any]:
    """加载 ``config/category_profiles.yaml``（按 mtime 缓存；可用环境变量覆盖路径）。"""
    env_path = (os.getenv("RIA_CATEGORY_PROFILES_PATH") or "").strip()
    resolved = Path(path) if path is not None else (Path(env_path) if env_path else PROFILE_CONFIG_PATH)
    key = str(resolved)
    try:
        mtime = resolved.stat().st_mtime_ns
    except OSError:
        return {"version": 0, "categories": {"generic": dict(_FALLBACK_PROFILE)}}
    cached = _PROFILES_CACHE.get(key)
    if cached is not None and cached[0] == mtime:
        return cached[1]
    try:
        data = yaml.safe_load(resolved.read_text(encoding="utf-8")) or {}
    except Exception:
        data = {}
    if not isinstance(data, Mapping):
        data = {}
    categories = data.get("categories")
    if not isinstance(categories, Mapping) or not categories:
        categories = {"generic": dict(_FALLBACK_PROFILE)}
    config = {"version": data.get("version", 0), "categories": dict(categories)}
    _PROFILES_CACHE[key] = (mtime, config)
    return config


def resolve_category_profile(
    category_key: Optional[str], config: Optional[Mapping[str, Any]] = None
) -> dict[str, Any]:
    """按品类键取画像配置；未命中回落 ``generic``（缺省值兜底）。"""
    cfg = config if isinstance(config, Mapping) else load_category_profiles_config()
    categories = cfg.get("categories") if isinstance(cfg.get("categories"), Mapping) else {}
    key = str(category_key or "").strip()
    raw = categories.get(key)
    if not isinstance(raw, Mapping):
        raw = categories.get("generic") or _FALLBACK_PROFILE
    merged = dict(_FALLBACK_PROFILE)
    merged.update({k: v for k, v in raw.items() if v is not None})
    return merged


# ---------------------------------------------------------------------------
# 客群-品类匹配度
# ---------------------------------------------------------------------------


def _normalize_share_dict(raw: Any) -> dict[str, float]:
    out: dict[str, float] = {}
    if not isinstance(raw, Mapping):
        return out
    for label, value in raw.items():
        num = _as_float(value)
        if num is None or num < 0:
            continue
        out[str(label).strip()] = out.get(str(label).strip(), 0.0) + num
    return out


def _norm_text(text: Any) -> str:
    return re.sub(r"\s+", "", str(text or "").strip().lower())


def _preference_hit_share(
    preferences: Mapping[str, float], preference_keys: list[str]
) -> tuple[float, list[str]]:
    keys = [_norm_text(k) for k in preference_keys if str(k).strip()]
    total = sum(v for v in preferences.values() if v > 0)
    if total <= 0 or not keys:
        return 0.0, []
    hit_total = 0.0
    hits: list[str] = []
    for label, value in preferences.items():
        if value <= 0:
            continue
        norm_label = _norm_text(label)
        if not norm_label:
            continue
        matched = any(k and (k in norm_label or norm_label in k) for k in keys)
        if matched:
            hit_total += value
            hits.append(label)
    return hit_total / total, hits


def _tgi_component(
    tgi: Mapping[str, float], target_age_buckets: list[str], floor: float, ceiling: float
) -> tuple[Optional[float], Optional[float], list[str]]:
    if not tgi:
        return None, None, []
    buckets = [_norm_text(b) for b in target_age_buckets if str(b).strip()]
    values: list[float] = []
    matched_keys: list[str] = []
    for key, value in tgi.items():
        num = _as_float(value)
        if num is None or num <= 0:
            continue
        norm_key = _norm_text(key)
        # 支持 "age:19-24" / "19-24" / "年龄_19-24" 等键形态：包含目标年龄段即可
        if any(b and b in norm_key for b in buckets):
            values.append(num)
            matched_keys.append(str(key))
    if not values:
        return None, None, []
    avg = sum(values) / len(values)
    span = ceiling - floor
    comp = 0.0 if span <= 0 else max(0.0, min(1.0, (avg - floor) / span))
    return comp, avg, matched_keys


def evaluate_audience_fit(
    snapshot: SiteSnapshot,
    category_key: Optional[str],
    profile_cfg: Optional[Mapping[str, Any]] = None,
    *,
    weights: Optional[Mapping[str, float]] = None,
    tgi_floor: float = 0.50,
    tgi_ceiling: float = 1.50,
    factor_min: float = 0.90,
    factor_max: float = 1.10,
) -> dict[str, Any]:
    """客群-品类匹配度评分：返回 ``score ∈ [0,1]`` 与温和系数 ``factor ∈ [factor_min, factor_max]``。

    - 年龄得分 = clamp(目标年龄段实际占比 ÷ 基准占比, 0, 1)
    - 偏好得分 = clamp(命中偏好占比 ÷ 基准占比, 0, 1)
    - TGI 得分 = clamp((目标年龄段平均 TGI − floor) ÷ (ceiling − floor), 0, 1)
    - 缺失子维度按可用维度重归一化权重；全部缺失 → ``score=None`` / ``factor=1.0`` / ``status="insufficient_data"``。
    """
    cfg = dict(profile_cfg) if isinstance(profile_cfg, Mapping) else resolve_category_profile(category_key)
    raw_weights = dict(_DEFAULT_WEIGHTS)
    if isinstance(weights, Mapping):
        for k in raw_weights:
            num = _as_float(weights.get(k))
            if num is not None and num >= 0:
                raw_weights[k] = num

    target_buckets = [str(b).strip() for b in (cfg.get("target_age_buckets") or []) if str(b).strip()]
    age_benchmark = max(_as_float(cfg.get("target_age_benchmark_share")) or 0.0, 1e-9)
    pref_benchmark = max(_as_float(cfg.get("preference_benchmark_share")) or 0.0, 1e-9)
    preference_keys = [str(k) for k in (cfg.get("preference_keys") or [])]

    # ---- 年龄维度 ----
    age_dist = _normalize_share_dict(snapshot_demographic(snapshot, "age_distribution"))
    age_total = sum(age_dist.values())
    age_component: Optional[float] = None
    target_age_share: Optional[float] = None
    if age_dist and age_total > 0 and target_buckets:
        target_age_share = sum(
            value for label, value in age_dist.items() if label.strip() in target_buckets
        ) / age_total
        age_component = max(0.0, min(1.0, target_age_share / age_benchmark))

    # ---- 餐饮偏好维度 ----
    preferences = _normalize_share_dict(snapshot_demographic(snapshot, "dining_preference"))
    pref_component: Optional[float] = None
    pref_hit_share: Optional[float] = None
    pref_hits: list[str] = []
    if preferences and sum(preferences.values()) > 0 and preference_keys:
        pref_hit_share, pref_hits = _preference_hit_share(preferences, preference_keys)
        pref_component = max(0.0, min(1.0, pref_hit_share / pref_benchmark))

    # ---- TGI 维度 ----
    tgi = _normalize_share_dict(snapshot_demographic(snapshot, "tgi"))
    tgi_component: Optional[float] = None
    tgi_avg: Optional[float] = None
    tgi_keys: list[str] = []
    if tgi and target_buckets:
        tgi_component, tgi_avg, tgi_keys = _tgi_component(tgi, target_buckets, tgi_floor, tgi_ceiling)

    components: dict[str, Optional[float]] = {
        "age": age_component,
        "preference": pref_component,
        "tgi": tgi_component,
    }
    available = [k for k, v in components.items() if v is not None]
    base = {
        "category_key": category_key,
        "label": cfg.get("label", ""),
        "components": {k: (round(v, 4) if v is not None else None) for k, v in components.items()},
        "detail": {
            "target_age_buckets": target_buckets,
            "target_age_share": (round(target_age_share, 4) if target_age_share is not None else None),
            "target_age_benchmark_share": round(age_benchmark, 4),
            "preference_keys": preference_keys,
            "preference_hit_share": (round(pref_hit_share, 4) if pref_hit_share is not None else None),
            "preference_hit_labels": pref_hits,
            "preference_benchmark_share": round(pref_benchmark, 4),
            "tgi_avg": (round(tgi_avg, 4) if tgi_avg is not None else None),
            "tgi_matched_keys": tgi_keys,
            "tgi_floor": tgi_floor,
            "tgi_ceiling": tgi_ceiling,
        },
    }
    if not available:
        base.update(
            {
                "status": "insufficient_data",
                "score": None,
                "factor": 1.0,
                "weights_used": {},
                "note": "缺少可用客群画像（年龄分布 / 餐饮偏好 / TGI 均缺失），客群匹配度不做诊断与调整。",
            }
        )
        return base

    weight_sum = sum(raw_weights.get(k, 0.0) for k in available)
    if weight_sum <= 0:
        weights_used = {k: 1.0 / len(available) for k in available}
    else:
        weights_used = {k: raw_weights.get(k, 0.0) / weight_sum for k in available}
    score = sum(components[k] * weights_used[k] for k in available)  # type: ignore[operator]
    score = max(0.0, min(1.0, float(score)))
    lo = float(factor_min)
    hi = float(factor_max)
    factor = lo + (hi - lo) * score if hi >= lo else 1.0
    factor = max(min(lo, hi), min(max(lo, hi), factor))
    base.update(
        {
            "status": "ok",
            "score": round(score, 4),
            "factor": round(factor, 4),
            "weights_used": {k: round(v, 4) for k, v in weights_used.items()},
            "note": (
                "客群-品类匹配度：目标年龄占比、餐饮偏好命中、目标年龄段 TGI 加权得分"
                f"（可用维度：{', '.join(available)}；权重按可用维度重归一化）"
            ),
        }
    )
    return base


# ---------------------------------------------------------------------------
# 时段-业态对齐
# ---------------------------------------------------------------------------


def _parse_hour_key(key: Any) -> Optional[int]:
    if isinstance(key, bool):
        return None
    if isinstance(key, (int, float)):
        return int(key) if float(key).is_integer() and 0 <= int(key) <= 23 else None
    match = re.match(r"^\s*(\d{1,2})", str(key))
    if not match:
        return None
    hour = int(match.group(1))
    return hour if 0 <= hour <= 23 else None


def evaluate_time_slot_fit(
    snapshot: SiteSnapshot,
    category_key: Optional[str],
    profile_cfg: Optional[Mapping[str, Any]] = None,
    *,
    min_sampled_hours: int = 4,
    min_coverage: float = 0.30,
    medium_below: float = 0.75,
    high_below: float = 0.55,
) -> dict[str, Any]:
    """时段-业态对齐检测。

    - 覆盖率 ``coverage = |采样小时 ∩ 主营时段| ÷ |主营时段|``；
    - 防误判守卫：采样小时 < ``min_sampled_hours`` 或 ``coverage < min_coverage`` →
      ``status="insufficient_hours"``（不判定错配，只给核实提示）；
    - 覆盖充分时 ``alignment_ratio = 主营时段指数均值 ÷ 全部采样小时指数均值``：
      ``< medium_below`` → medium；``< high_below`` → high（由 risks 层映射风险码）。
    """
    cfg = dict(profile_cfg) if isinstance(profile_cfg, Mapping) else resolve_category_profile(category_key)
    primary_hours = sorted(
        {
            h
            for h in (_parse_hour_key(x) for x in (cfg.get("primary_hours") or []))
            if h is not None
        }
    )
    parsed: dict[int, float] = {}
    for key, value in (snapshot.hourly_traffic or {}).items():
        hour = _parse_hour_key(key)
        num = _as_float(value)
        if hour is None or num is None or num < 0:
            continue
        parsed[hour] = parsed.get(hour, 0.0) + num

    sampled = sorted(parsed)
    base = {
        "category_key": category_key,
        "label": cfg.get("label", ""),
        "primary_hours": primary_hours,
        "sampled_hours": sampled,
        "sampled_count": len(sampled),
    }
    if not primary_hours or not sampled:
        base.update(
            {
                "status": "insufficient_hours",
                "coverage": 0.0,
                "alignment_ratio": None,
                "mismatch_level": "none",
                "note": "缺少小时级客流或主营时段配置，无法判断时段-业态对齐；建议补充时段采样后核实。",
            }
        )
        return base

    intersect = [h for h in sampled if h in set(primary_hours)]
    coverage = len(intersect) / len(primary_hours)
    base["coverage"] = round(coverage, 4)
    if len(sampled) < int(min_sampled_hours) or coverage < float(min_coverage):
        base.update(
            {
                "status": "insufficient_hours",
                "alignment_ratio": None,
                "mismatch_level": "none",
                "note": (
                    f"小时客流采样不足（采样 {len(sampled)} 小时、主营时段覆盖率 {coverage:.0%}），"
                    "无法判断时段-业态是否错配；建议在早/午/晚代表时段补充采样后核实。"
                ),
            }
        )
        return base

    mean_all = sum(parsed.values()) / len(parsed)
    mean_primary = sum(parsed[h] for h in intersect) / len(intersect)
    if mean_all <= 0:
        alignment = 0.0
    else:
        alignment = mean_primary / mean_all
    if alignment < float(high_below):
        level = "high"
    elif alignment < float(medium_below):
        level = "medium"
    else:
        level = "none"
    base.update(
        {
            "status": "ok",
            "alignment_ratio": round(alignment, 4),
            "mismatch_level": level,
            "mean_primary_index": round(mean_primary, 2),
            "mean_all_index": round(mean_all, 2),
            "note": (
                f"主营时段指数均值 {mean_primary:.1f} ÷ 全部采样均值 {mean_all:.1f} = {alignment:.3f}"
                f"（主营时段覆盖率 {coverage:.0%}；指数为相对指数，不是人数、非实时）"
            ),
        }
    )
    return base


# ---------------------------------------------------------------------------
# 餐饮消费价格区间桶（dining_consumption_level 真实返回形态）
# ---------------------------------------------------------------------------


def _parse_bucket_label(label: Any) -> Optional[dict[str, Any]]:
    """解析价格区间桶标签 → {lower, upper, mid, open_upper, open_lower}；无法解析返回 None。"""
    text = str(label or "").strip()
    if not text:
        return None
    norm = text.replace("元", "").strip() if not re.search(r"(以上|以下|以内|起)", text) else text
    match = _BUCKET_RANGE_RE.match(text) or _BUCKET_RANGE_RE.match(norm)
    if match:
        lo, hi = float(match.group(1)), float(match.group(2))
        if hi < lo:
            lo, hi = hi, lo
        return {"lower": lo, "upper": hi, "mid": (lo + hi) / 2.0, "open_upper": False, "open_lower": False}
    match = _BUCKET_GE_RE.match(text) or _BUCKET_ABOVE_RE.match(text)
    if match:
        lo = float(match.group(1))
        return {"lower": lo, "upper": None, "mid": lo * 1.25, "open_upper": True, "open_lower": False}
    match = _BUCKET_LE_RE.match(text) or _BUCKET_UNDER_RE.match(text)
    if match:
        hi = float(match.group(1))
        return {"lower": 0.0, "upper": hi, "mid": hi * 0.5, "open_upper": False, "open_lower": True}
    match = _BUCKET_OPEN_UPPER_DASH_RE.match(text) or _BUCKET_OPEN_UPPER_RE.match(text)
    if match:
        lo = float(match.group(1))
        return {"lower": lo, "upper": None, "mid": lo * 1.25, "open_upper": True, "open_lower": False}
    return None


def is_price_bucket_mapping(raw: Any) -> bool:
    """判断分布映射是否为「价格区间桶」形态（而非 high/mid/low 标签形态）。"""
    if not isinstance(raw, Mapping) or not raw:
        return False
    labels = {str(k).strip().lower() for k in raw.keys()}
    if labels & _LEGACY_LABELS:
        # 含 high/low 等标签时按既有 high-low 口径处理（兼容历史夹具与用例）
        return False
    return any(_parse_bucket_label(k) is not None for k in raw.keys())


def parse_price_buckets(
    raw: Mapping[str, Any], *, open_upper_factor: float = 1.25, open_lower_factor: float = 0.5
) -> list[dict[str, Any]]:
    """解析价格区间桶并返回带归一化占比与桶中值的列表（按桶中值升序）。"""
    buckets: list[dict[str, Any]] = []
    if not isinstance(raw, Mapping):
        return buckets
    for label, value in raw.items():
        num = _as_float(value)
        if num is None or num < 0:
            continue
        parsed = _parse_bucket_label(label)
        if parsed is None:
            continue
        mid = parsed["mid"]
        if parsed["open_upper"]:
            mid = parsed["lower"] * open_upper_factor
        elif parsed["open_lower"]:
            mid = (parsed["upper"] if parsed["upper"] is not None else 0.0) * open_lower_factor
        buckets.append(
            {
                "label": str(label).strip(),
                "share_raw": num,
                "lower": parsed["lower"],
                "upper": parsed["upper"],
                "mid": float(mid),
                "open_upper": bool(parsed["open_upper"]),
                "open_lower": bool(parsed["open_lower"]),
            }
        )
    total = sum(b["share_raw"] for b in buckets)
    if total > 0:
        for b in buckets:
            b["share"] = b["share_raw"] / total
    else:
        for b in buckets:
            b["share"] = 0.0
    buckets.sort(key=lambda b: (b["mid"], b["label"]))
    return buckets


def compute_price_bucket_profile(
    raw: Mapping[str, Any],
    *,
    low_threshold: float = 50.0,
    high_threshold: float = 100.0,
    open_upper_factor: float = 1.25,
    open_lower_factor: float = 0.5,
    p80_share: float = 0.80,
) -> Optional[dict[str, Any]]:
    """计算价格桶画像：期望餐饮消费、低/高消费占比、等效 tilt、80% 累积上限。"""
    buckets = parse_price_buckets(
        raw, open_upper_factor=open_upper_factor, open_lower_factor=open_lower_factor
    )
    total_share = sum(b["share"] for b in buckets)
    if not buckets or total_share <= 0:
        return None
    expected = sum(b["share"] * b["mid"] for b in buckets)
    low_share = sum(b["share"] for b in buckets if b["mid"] <= float(low_threshold))
    high_share = sum(b["share"] for b in buckets if b["mid"] >= float(high_threshold))
    tilt = max(-1.0, min(1.0, high_share - low_share))
    # 80% 累积上限：按桶中值升序累加，取累计首次达到 80% 的桶上限（开放桶取桶中值）
    cumulative = 0.0
    p80_upper: Optional[float] = None
    for b in buckets:
        cumulative += b["share"]
        if cumulative >= float(p80_share) - 1e-12:
            p80_upper = b["upper"] if b["upper"] is not None else b["mid"]
            break
    if p80_upper is None:
        last = buckets[-1]
        p80_upper = last["upper"] if last["upper"] is not None else last["mid"]
    return {
        "expected_dining_spend": round(expected, 2),
        "low_consumption_share": round(low_share, 4),
        "high_consumption_share": round(high_share, 4),
        "tilt": round(tilt, 4),
        "p80_upper_bound": round(float(p80_upper), 2),
        "low_threshold": low_threshold,
        "high_threshold": high_threshold,
        "buckets": [
            {
                "label": b["label"],
                "share": round(b["share"], 4),
                "mid": round(b["mid"], 2),
                "lower": b["lower"],
                "upper": b["upper"],
            }
            for b in buckets
        ],
    }


def evaluate_price_tier_fit(
    bucket_profile: Mapping[str, Any],
    anchor_aov: float,
    *,
    mismatch_ratio: float = 1.60,
) -> dict[str, Any]:
    """价格带错配诊断：锚点客单价显著高于商圈餐饮消费期望/80% 累积上限时标记 mismatch。"""
    expected = _as_float(bucket_profile.get("expected_dining_spend"))
    p80 = _as_float(bucket_profile.get("p80_upper_bound"))
    anchor = float(anchor_aov)
    reasons: list[str] = []
    ratio = None
    if expected is not None and expected > 0:
        ratio = anchor / expected
        if ratio > mismatch_ratio:
            reasons.append(
                f"门店客单价锚点 {anchor:.1f} 元 > 商圈餐饮期望消费 {expected:.1f} 元 × {mismatch_ratio:.1f}"
            )
    if p80 is not None and anchor > p80:
        reasons.append(
            f"门店客单价锚点 {anchor:.1f} 元 > 商圈 80% 消费累积上限 {p80:.1f} 元"
        )
    return {
        "mismatch": bool(reasons),
        "expected_dining_spend": expected,
        "anchor_aov": round(anchor, 2),
        "ratio_anchor_to_expected": round(ratio, 3) if ratio is not None else None,
        "p80_upper_bound": p80,
        "low_consumption_share": bucket_profile.get("low_consumption_share"),
        "high_consumption_share": bucket_profile.get("high_consumption_share"),
        "reasons": reasons,
    }
