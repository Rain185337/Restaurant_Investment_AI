"""P1-3 线下实地踩点回填与微观校准闭环（纯函数、确定性、可序列化）。

对应 ``docs/plans/P1_DECISION_UPGRADE_PLAN.md`` §3.3：

- 输入：``snapshot.extra["field_audit"]`` 或 ``params.extras["field_audit"]``（params 优先级更高），
  结构可包含：
  - ``property_checks``：物业硬件检查项（布尔或 pass / fail_blocking / fail_remediable / unknown）；
  - ``micro_exposure``：4 项 1~5 分制微观曝光/动线评分；
  - 客流计数（二选一，或显式 ``mode`` 指定）：
    - 过路客流漏斗法 ``daily_effective_footfall``（日均有效过路客流）或
      ``peak_hourly`` / ``footfall_per_hour`` + 有效营业小时折算；
    - 同商圈竞品对标法 ``competitor_daily_orders``（＋可选 ``relative_factor`` / ``relative_factor_level``）；
- 输出：
  - ``property``（一票否决项：``blocked`` / ``violations`` / ``key_risks`` / ``warnings``）；
  - ``micro_exposure``（加权得分 1~5 → 修正系数 [0.75, 1.15]，3.0 分 = 1.00，未填 = 1.00）；
  - ``daily_range``（``RangeValue``；仅当提供了有效客流计数时）；
  - ``assumptions`` / ``warnings`` / ``sources`` / 汇总字段与 ``to_extra()`` 可序列化摘要。

配置来源：``config/field_audit_rules.yaml``（可用 ``RIA_FIELD_AUDIT_RULES_PATH`` 重定向）。
所有规则与转化率均为示例假设（非官方统计、非实时），不构成承诺。
"""
from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any, Mapping, Optional

import yaml

from ria.contracts import Assumption, RangeValue, SourceRef

__all__ = [
    "RULES_PATH",
    "load_field_audit_rules_config",
    "evaluate_property_checks",
    "evaluate_micro_exposure",
    "resolve_funnel_rates",
    "evaluate_field_audit",
    "merge_field_audit_raw",
    "to_extra",
]

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
RULES_PATH = _PROJECT_ROOT / "config" / "field_audit_rules.yaml"
_RULES_CACHE: dict[str, tuple[int, dict[str, Any]]] = {}

_DEFAULT_RULES: dict[str, Any] = {
    "version": 0,
    "property_checks": {
        "fire_safety": {"label": "正规消防与产权清晰", "required_for": "all", "blocking": True},
        "exhaust_and_env": {
            "label": "独立排烟与环保合规",
            "required_for": ["fast_food", "hotpot"],
            "blocking": True,
        },
        "power_capacity": {"label": "电力负荷达标或增容可控", "required_for": "all", "blocking": True},
        "water_drainage": {"label": "上下水/排污达标", "required_for": "all", "blocking": True},
        "rider_access": {"label": "骑手临停与取餐动线通畅", "required_for": "delivery", "blocking": False},
    },
    "rider_key_risk_delivery_share": 0.30,
    "status_keywords": {
        "pass": ["pass", "ok", "true", "yes", "通过", "合格", "是", "有"],
        "fail_blocking": [
            "fail_blocking", "blocking", "fail", "false", "no", "不可整改", "硬伤", "不合格", "否", "无",
        ],
        "fail_remediable": ["fail_remediable", "remediable", "可整改", "可修复", "需整改"],
        "unknown": ["unknown", "待核实", "未核实", "未检查", ""],
    },
    "micro_exposure": {
        "score_min": 1.0,
        "score_max": 5.0,
        "neutral_score": 3.0,
        "neutral_factor": 1.0,
        "factor_min": 0.75,
        "factor_max": 1.15,
        "apply_when_no_field_daily": True,
        "weights": {
            "visibility_cone": 0.35,
            "main_flow_side": 0.30,
            "storefront_width_access": 0.20,
            "sun_shade_side": 0.15,
        },
        "items": {
            "visibility_cone": {"label": "视线锥体"},
            "main_flow_side": {"label": "人流主动线顺路侧"},
            "storefront_width_access": {"label": "面宽与无阶梯障碍"},
            "sun_shade_side": {"label": "阳面/舒适侧"},
        },
    },
    "funnel_rates": {
        "peak_to_daily_effective_hours": 8.0,
        "categories": {
            "generic": {
                "visibility_capture_rate": {"low": 0.05, "base": 0.08, "high": 0.12},
                "entry_conversion_rate": {"low": 0.12, "base": 0.18, "high": 0.25},
            }
        },
    },
    "competitor_ticket": {
        "relative_factor": {"low": 0.70, "base": 0.85, "high": 1.00},
        "default_level": "base",
        "uncertainty_band": 0.10,
        "note": "竞品小票/出杯计数需同口径折算（示例假设）",
    },
}

_DEFAULT_FUNNEL_GENERIC = {
    "visibility_capture_rate": {"low": 0.05, "base": 0.08, "high": 0.12},
    "entry_conversion_rate": {"low": 0.12, "base": 0.18, "high": 0.25},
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


def load_field_audit_rules_config(path: Optional[Path | str] = None) -> dict[str, Any]:
    """加载 ``config/field_audit_rules.yaml``（按 mtime 缓存；可用环境变量重定向）。"""
    env_path = (os.getenv("RIA_FIELD_AUDIT_RULES_PATH") or "").strip()
    resolved = Path(path) if path is not None else (Path(env_path) if env_path else RULES_PATH)
    key = str(resolved)
    try:
        mtime = resolved.stat().st_mtime_ns
    except OSError:
        return _DEFAULT_RULES
    cached = _RULES_CACHE.get(key)
    if cached is not None and cached[0] == mtime:
        return cached[1]
    try:
        data = yaml.safe_load(resolved.read_text(encoding="utf-8")) or {}
    except Exception:
        data = {}
    if not isinstance(data, Mapping):
        data = {}
    _RULES_CACHE[key] = (mtime, dict(data))  # type: ignore[assignment]
    return _RULES_CACHE[key][1]


def merge_field_audit_raw(*sources: Any) -> Optional[dict[str, Any]]:
    """合并多处 field_audit 原始配置（后出现者覆盖先出现者；忽略非映射）。"""
    merged: dict[str, Any] = {}
    found = False
    for src in sources:
        if not isinstance(src, Mapping):
            continue
        found = True
        merged.update({str(k): v for k, v in src.items()})
    return merged if found else None


def _match_status(value: Any, status_keywords: Mapping[str, Any]) -> str:
    """把回填值归一为 pass / fail_blocking / fail_remediable / unknown。"""
    if isinstance(value, bool):
        return "pass" if value else "fail_blocking"
    if value is None:
        return "unknown"
    if isinstance(value, (int, float)):
        return "pass" if float(value) != 0.0 else "fail_blocking"
    text = str(value).strip().lower()
    if text in ("1", "1.0"):
        return "pass"
    if text in ("0", "0.0"):
        return "fail_blocking"
    for status in ("pass", "fail_blocking", "fail_remediable", "unknown"):
        words = status_keywords.get(status) or []
        for word in words:
            w = str(word).strip().lower()
            if w and text == w:
                return status
    # 宽容匹配：按固定顺序包含判断
    if any(word in text for word in ("不可整改", "硬伤", "blocking")):
        return "fail_blocking"
    if any(word in text for word in ("可整改", "remediable")):
        return "fail_remediable"
    if any(word in text for word in ("通过", "合格", "pass", "ok")):
        return "pass"
    return "unknown"


def evaluate_property_checks(
    raw_checks: Any,
    *,
    category_key: str = "generic",
    delivery_share: float = 0.0,
    rules: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """物业硬件核查：必检项 ``fail_blocking``（不可整改）→ ``blocked=True``（一票否决）。

    - ``required_for`` 为 ``"all"`` / 品类列表 / ``"delivery"``（外卖占比 ≥ 阈值时适用）；
    - ``blocking=False`` 的项（如骑手动线）失败时进入 ``key_risks`` 与 warnings，不触发一票否决；
    - 未回填的必检项不阻塞，但在已回填任何物业项时给出「未核实」提示。
    """
    cfg = rules if isinstance(rules, Mapping) else load_field_audit_rules_config()
    specs = cfg.get("property_checks")
    specs = specs if isinstance(specs, Mapping) else {}
    keywords = cfg.get("status_keywords") if isinstance(cfg.get("status_keywords"), Mapping) else {}
    rider_threshold = _as_float(cfg.get("rider_key_risk_delivery_share"))
    if rider_threshold is None:
        rider_threshold = 0.30
    raw_map = raw_checks if isinstance(raw_checks, Mapping) else {}
    provided = bool(raw_map)

    checks: dict[str, dict[str, Any]] = {}
    violations: list[dict[str, Any]] = []
    remediable: list[dict[str, Any]] = []
    key_risks: list[dict[str, Any]] = []
    warnings: list[str] = []
    missing_required: list[str] = []

    for key, spec in specs.items():
        if not isinstance(spec, Mapping):
            continue
        label = str(spec.get("label") or key)
        required_for = spec.get("required_for", "all")
        blocking = bool(spec.get("blocking", True))
        if required_for == "all":
            applicable, required = True, True
        elif required_for == "delivery":
            applicable = float(delivery_share) >= float(rider_threshold)
            required = applicable
        elif isinstance(required_for, (list, tuple)):
            applicable = str(category_key) in {str(x) for x in required_for}
            required = applicable
        else:
            applicable, required = False, False

        present = key in raw_map
        raw_value = raw_map.get(key)
        status = _match_status(raw_value, keywords) if present else "unknown"
        entry = {
            "key": key,
            "label": label,
            "status": status,
            "value": raw_value if isinstance(raw_value, (bool, int, float, str)) or raw_value is None else str(raw_value),
            "applicable": applicable,
            "required": required,
            "blocking": blocking,
            "note": str(spec.get("note") or ""),
            "provided": present,
        }
        checks[key] = entry
        if not present:
            if provided and required:
                missing_required.append(label)
            continue
        if status == "pass" or status == "unknown":
            continue
        if not applicable:
            if status == "fail_blocking":
                warnings.append(
                    f"物业项「{label}」标记为不可整改硬伤，但当前品类/外卖占比下非必检项（仅提示）。"
                )
            continue
        if status == "fail_remediable":
            remediable.append({"key": key, "label": label, "note": entry["note"]})
            warnings.append(f"物业项「{label}」存在可整改问题（需在签约前完成整改并复核）。")
            continue
        # fail_blocking + applicable
        if blocking:
            violations.append({"key": key, "label": label, "note": entry["note"]})
        else:
            key_risks.append({"key": key, "label": label, "note": entry["note"]})
            warnings.append(
                f"关键风险：物业项「{label}」不达标（外卖占比 {float(delivery_share):.0%} ≥ "
                f"{float(rider_threshold):.0%} 时影响出单效率，建议整改或换铺）。"
            )

    if provided and missing_required:
        warnings.append("物业必检项尚未核实：" + "、".join(missing_required))

    blocked = bool(violations)
    if blocked:
        warnings.append(
            "物业硬件一票否决：存在不可整改的物业/消防/排烟/电力/上下水硬伤，"
            "需先整改或更换点位（触发 PROPERTY_COMPLIANCE_BLOCK）。"
        )
    return {
        "provided": provided,
        "checks": checks,
        "violations": violations,
        "blocking_count": len(violations),
        "blocked": blocked,
        "remediable": remediable,
        "key_risks": key_risks,
        "missing_required": missing_required,
        "warnings": warnings,
        "source": SourceRef.user("实地踩点物业硬件核查（用户回填）"),
    }


def _factor_from_score(score: float, cfg: Mapping[str, Any]) -> float:
    s_min = _as_float(cfg.get("score_min")) or 1.0
    s_max = _as_float(cfg.get("score_max")) or 5.0
    s_mid = _as_float(cfg.get("neutral_score")) or 3.0
    f_min = _as_float(cfg.get("factor_min"))
    f_max = _as_float(cfg.get("factor_max"))
    f_mid = _as_float(cfg.get("neutral_factor")) or 1.0
    f_min = 0.75 if f_min is None else f_min
    f_max = 1.15 if f_max is None else f_max
    score = max(s_min, min(s_max, float(score)))
    if s_mid <= s_min:
        factor = f_mid
    elif score <= s_mid:
        factor = f_min + (score - s_min) / (s_mid - s_min) * (f_mid - f_min)
    else:
        factor = f_mid + (score - s_mid) / (s_max - s_mid) * (f_max - f_mid)
    return max(min(f_min, f_max), min(max(f_min, f_max), factor))


def evaluate_micro_exposure(
    raw_scores: Any, *, rules: Optional[Mapping[str, Any]] = None
) -> dict[str, Any]:
    """微观曝光/动线 4 项 1~5 分评分 → 加权得分与修正系数（未填返回 1.00）。"""
    cfg = rules if isinstance(rules, Mapping) else load_field_audit_rules_config()
    micro = cfg.get("micro_exposure") if isinstance(cfg.get("micro_exposure"), Mapping) else {}
    weights_raw = micro.get("weights") if isinstance(micro.get("weights"), Mapping) else {}
    items_cfg = micro.get("items") if isinstance(micro.get("items"), Mapping) else {}
    s_min = _as_float(micro.get("score_min")) or 1.0
    s_max = _as_float(micro.get("score_max")) or 5.0

    raw_map = raw_scores if isinstance(raw_scores, Mapping) else {}
    components: dict[str, float] = {}
    weights_used: dict[str, float] = {}
    labels: dict[str, str] = {}
    missing: list[str] = []
    for key in weights_raw:
        key_str = str(key)
        item_cfg = items_cfg.get(key_str) if isinstance(items_cfg.get(key_str), Mapping) else {}
        labels[key_str] = str(item_cfg.get("label") or key_str)
        val = _as_float(raw_map.get(key_str))
        if val is None:
            missing.append(key_str)
            continue
        val = max(s_min, min(s_max, float(val)))
        weight = _as_float(weights_raw.get(key))
        if weight is None or weight < 0:
            weight = 0.0
        components[key_str] = round(val, 2)
        weights_used[key_str] = round(float(weight), 4)
    if not components:
        return {
            "provided": False,
            "score": None,
            "factor": 1.0,
            "neutral": True,
            "components": {},
            "weights_used": {},
            "labels": labels,
            "missing": missing,
            "note": "未填写微观曝光评分，微观曝光系数按 1.00（不调整）。",
            "warnings": [],
            "source": None,
        }
    total_w = sum(v for v in weights_used.values() if v > 0)
    if total_w <= 0:
        # 权重缺失时等权
        weights_used = {k: round(1.0 / len(components), 4) for k in components}
        total_w = sum(weights_used.values())
    score = sum(weights_used[k] * components[k] for k in components) / total_w
    factor = _factor_from_score(score, micro)
    warnings: list[str] = []
    if missing:
        warnings.append(
            "微观曝光评分仅填写部分维度（"
            + "、".join(labels.get(k, k) for k in missing)
            + "），已按已填维度重归一化权重。"
        )
    note = (
        f"微观曝光加权得分 {score:.2f}（{s_min:g}~{s_max:g} 分制，中性 3.00 → 1.00）→ "
        f"微观曝光修正系数 {factor:.3f}（范围 [{float(_as_float(micro.get('factor_min')) or 0.75):.2f}, "
        f"{float(_as_float(micro.get('factor_max')) or 1.15):.2f}]）"
    )
    return {
        "provided": True,
        "score": round(score, 3),
        "factor": round(factor, 4),
        "neutral": abs(factor - 1.0) < 1e-9,
        "components": components,
        "weights_used": weights_used,
        "labels": labels,
        "missing": missing,
        "note": note,
        "warnings": warnings,
        "source": SourceRef.assumption(
            "微观曝光评分映射模型假设（config/field_audit_rules.yaml::micro_exposure）",
            note="4 项 1~5 分制加权均分线性映射到 [0.75, 1.15]（3.0 分 = 1.00）",
        ),
    }


def _triplet(raw: Any, fallback: Mapping[str, float]) -> tuple[float, float, float]:
    if isinstance(raw, Mapping):
        low = _as_float(raw.get("low"))
        base = _as_float(raw.get("base"))
        high = _as_float(raw.get("high"))
        if low is not None and base is not None and high is not None:
            vals = sorted([max(0.0, low), max(0.0, base), max(0.0, high)])
            return vals[0], vals[1], vals[2]
    fb = sorted([float(fallback.get("low", 0.0)), float(fallback.get("base", 0.0)), float(fallback.get("high", 0.0))])
    return fb[0], fb[1], fb[2]


def resolve_funnel_rates(
    category_key: str, rules: Optional[Mapping[str, Any]] = None
) -> dict[str, Any]:
    """取品类的昭示捕捉率 / 进店转化率区间（缺失回落 generic）。"""
    cfg = rules if isinstance(rules, Mapping) else load_field_audit_rules_config()
    funnel = cfg.get("funnel_rates") if isinstance(cfg.get("funnel_rates"), Mapping) else {}
    cats = funnel.get("categories") if isinstance(funnel.get("categories"), Mapping) else {}
    picked = cats.get(str(category_key)) if isinstance(cats.get(str(category_key)), Mapping) else None
    if picked is None:
        picked = cats.get("generic") if isinstance(cats.get("generic"), Mapping) else {}
    vis = _triplet(
        picked.get("visibility_capture_rate"),
        _DEFAULT_FUNNEL_GENERIC["visibility_capture_rate"],
    )
    conv = _triplet(
        picked.get("entry_conversion_rate"), _DEFAULT_FUNNEL_GENERIC["entry_conversion_rate"]
    )
    hours = _as_float(funnel.get("peak_to_daily_effective_hours"))
    return {
        "visibility_capture_rate": {"low": vis[0], "base": vis[1], "high": vis[2]},
        "entry_conversion_rate": {"low": conv[0], "base": conv[1], "high": conv[2]},
        "peak_to_daily_effective_hours": hours if hours and hours > 0 else 8.0,
    }


def _collect_peak_hourly(raw: Any) -> list[float]:
    values: list[float] = []
    if isinstance(raw, Mapping):
        iterable = raw.values()
    elif isinstance(raw, (list, tuple)):
        iterable = raw
    else:
        return values
    for item in iterable:
        num = _as_float(item)
        if num is not None and num > 0:
            values.append(float(num))
    return values


def evaluate_field_audit(
    raw: Any,
    *,
    category_key: str = "generic",
    delivery_share: float = 0.0,
    apply_micro_exposure_default: Optional[bool] = None,
    rules: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """评估实地踩点回填（物业 + 微观曝光 + 客流计数），返回日客流区间与全部诊断。

    ``daily_range`` 仅当提供了有效的过路客流漏斗或竞品小票计数时非空；物业/曝光诊断独立输出。
    """
    cfg = rules if isinstance(rules, Mapping) else load_field_audit_rules_config()
    raw_map = raw if isinstance(raw, Mapping) else {}
    provided = bool(raw_map)

    property_info = evaluate_property_checks(
        raw_map.get("property_checks"),
        category_key=category_key,
        delivery_share=delivery_share,
        rules=cfg,
    )
    micro_cfg = cfg.get("micro_exposure") if isinstance(cfg.get("micro_exposure"), Mapping) else {}
    micro_info = evaluate_micro_exposure(raw_map.get("micro_exposure"), rules=cfg)
    exposure_factor = float(micro_info["factor"]) if micro_info.get("provided") else 1.0

    funnel = resolve_funnel_rates(category_key, cfg)
    vis = funnel["visibility_capture_rate"]
    conv = funnel["entry_conversion_rate"]
    hours_default = float(funnel["peak_to_daily_effective_hours"])

    warnings: list[str] = []
    warnings.extend(property_info.get("warnings") or [])
    warnings.extend(micro_info.get("warnings") or [])
    assumptions: list[Assumption] = []
    sources: list[SourceRef] = []

    # ---- 物业 ----
    if property_info.get("provided"):
        if property_info.get("blocked"):
            prop_text = (
                "实地踩点物业硬件：存在不可整改硬伤（一票否决）—"
                + "、".join(v["label"] for v in property_info["violations"])
            )
        elif property_info.get("remediable") or property_info.get("key_risks"):
            prop_text = (
                "实地踩点物业硬件：未触发一票否决；需关注 —"
                + "、".join(
                    [v["label"] for v in property_info.get("remediable") or []]
                    + [v["label"] for v in property_info.get("key_risks") or []]
                )
            )
        else:
            prop_text = "实地踩点物业硬件：已填必检项未发现不可整改硬伤。"
        assumptions.append(
            Assumption(
                text=prop_text,
                source=property_info["source"],
                field="field_audit_property",
                value={"blocked": bool(property_info.get("blocked")), "blocking_count": int(property_info.get("blocking_count") or 0)},
                note="物业/消防/排烟/电力/上下水硬伤按一票否决处理（PROPERTY_COMPLIANCE_BLOCK）",
            )
        )
        sources.append(property_info["source"])
    if micro_info.get("provided"):
        assumptions.append(
            Assumption(
                text=str(micro_info["note"]),
                source=micro_info["source"],
                field="field_audit_micro_exposure",
                value=micro_info["score"],
                unit="得分",
                note=f"factor={micro_info['factor']}",
            )
        )
        if micro_info.get("source") is not None:
            sources.append(micro_info["source"])

    # ---- 有效过路客流 ----
    footfall: Optional[float] = None
    footfall_basis = ""
    direct = _as_float(raw_map.get("daily_effective_footfall"))
    if direct is not None and direct > 0:
        footfall = float(direct)
        footfall_basis = "daily_effective_footfall"
    else:
        peaks = _collect_peak_hourly(raw_map.get("peak_hourly") or raw_map.get("peak_hourly_counts"))
        if peaks:
            hours = _as_float(raw_map.get("effective_hours"))
            if hours is None or hours <= 0:
                hours = _as_float(raw_map.get("peak_to_daily_effective_hours"))
            if hours is None or hours <= 0:
                hours = hours_default
            footfall = (sum(peaks) / len(peaks)) * float(hours)
            footfall_basis = f"peak_hourly×{float(hours):g}h"
        else:
            per_hour = _as_float(raw_map.get("footfall_per_hour"))
            if per_hour is not None and per_hour > 0:
                hours = _as_float(raw_map.get("effective_hours"))
                if hours is None or hours <= 0:
                    hours = hours_default
                footfall = float(per_hour) * float(hours)
                footfall_basis = f"footfall_per_hour×{float(hours):g}h"

    # ---- 竞品小票 ----
    comp_cfg = cfg.get("competitor_ticket") if isinstance(cfg.get("competitor_ticket"), Mapping) else {}
    peer_orders = _as_float(raw_map.get("competitor_daily_orders"))
    if peer_orders is not None and peer_orders <= 0:
        peer_orders = None
    rel_factor = 1.0
    rel_note = ""
    if peer_orders is not None:
        rel_raw = raw_map.get("relative_factor")
        if isinstance(rel_raw, str) and rel_raw.strip().lower() in ("low", "base", "high"):
            level_table = comp_cfg.get("relative_factor") if isinstance(comp_cfg.get("relative_factor"), Mapping) else {}
            rel_num = _as_float(level_table.get(rel_raw.strip().lower()))
            rel_factor = rel_num if rel_num is not None and rel_num > 0 else 0.85
            rel_note = f"level={rel_raw.strip().lower()}"
        else:
            rel_num = _as_float(rel_raw)
            if rel_num is not None and rel_num > 0:
                rel_factor = float(rel_num)
                rel_note = "explicit"
            else:
                level = str(raw_map.get("relative_factor_level") or comp_cfg.get("default_level") or "base")
                level_table = comp_cfg.get("relative_factor") if isinstance(comp_cfg.get("relative_factor"), Mapping) else {}
                rel_num = _as_float(level_table.get(level))
                if rel_num is None:
                    rel_num = _as_float(level_table.get("base"))
                rel_factor = float(rel_num) if rel_num is not None and rel_num > 0 else 0.85
                rel_note = f"default_level={level}"

    requested_mode = str(raw_map.get("mode") or "").strip().lower()
    has_footfall = footfall is not None and footfall > 0
    has_competitor = peer_orders is not None and peer_orders > 0
    if requested_mode in ("footfall_funnel", "competitor_ticket"):
        mode = requested_mode if (requested_mode == "footfall_funnel" and has_footfall) or (
            requested_mode == "competitor_ticket" and has_competitor
        ) else ("footfall_funnel" if has_footfall else ("competitor_ticket" if has_competitor else "none"))
    else:
        if has_footfall and has_competitor:
            mode = "footfall_funnel"
            warnings.append("同时提供了过路客流与竞品小票数据，默认采用过路客流漏斗法（可设 mode='competitor_ticket' 切换）。")
        elif has_footfall:
            mode = "footfall_funnel"
        elif has_competitor:
            mode = "competitor_ticket"
        else:
            mode = "none"
    if mode == "none" and (property_info.get("provided") or micro_info.get("provided")):
        mode = "property_only"

    daily_range: Optional[RangeValue] = None
    daily_meta: dict[str, Any] = {}
    if mode == "footfall_funnel" and has_footfall:
        assert footfall is not None
        low = footfall * vis["low"] * exposure_factor * conv["low"]
        base = footfall * vis["base"] * exposure_factor * conv["base"]
        high = footfall * vis["high"] * exposure_factor * conv["high"]
        vals = sorted([max(0.0, low), max(0.0, base), max(0.0, high)])
        low, base, high = vals
        user_source = SourceRef.user(
            "实地踩点实测数据：日均有效过路客流",
            note=f"口径：{footfall_basis}；过路客流 {footfall:.2f} 人/日；样本为实地计数（非指数）",
        )
        funnel_source = SourceRef.benchmark(
            f"品类客流漏斗转化率假设（{category_key}，示例假设）",
            note=(
                f"昭示捕捉率 {vis['low']:.0%}/{vis['base']:.0%}/{vis['high']:.0%}、"
                f"进店转化率 {conv['low']:.0%}/{conv['base']:.0%}/{conv['high']:.0%}"
                "（config/field_audit_rules.yaml::funnel_rates）"
            ),
        )
        daily_range = RangeValue(
            round(low, 2),
            round(base, 2),
            round(high, 2),
            unit="人/日",
            source=user_source,
            note=(
                f"实地踩点漏斗：日均有效过路客流 {footfall:.2f} × 昭示捕捉率 {vis['low']:.0%}/"
                f"{vis['base']:.0%}/{vis['high']:.0%} × 微观曝光修正 {exposure_factor:.3f} × "
                f"进店转化率 {conv['low']:.0%}/{conv['base']:.0%}/{conv['high']:.0%}"
            ),
        )
        daily_meta = {
            "mode": "footfall_funnel",
            "effective_footfall": round(footfall, 2),
            "footfall_basis": footfall_basis,
            "visibility_capture_rate": vis,
            "entry_conversion_rate": conv,
            "exposure_factor": exposure_factor,
            "formula": "Q_field = 日均有效过路客流 × (昭示捕捉率 × micro_exposure_factor) × 进店转化率",
        }
        assumptions.append(
            Assumption(
                text=(
                    "实地踩点客流漏斗校准：Q_field = 日均有效过路客流 "
                    f"{footfall:.2f} ×（昭示捕捉率 {vis['base']:.0%} × 微观曝光系数 {exposure_factor:.3f}）"
                    f"× 进店转化率 {conv['base']:.0%} = {base:.2f} 人/日（区间 {low:.2f}~{high:.2f}）。"
                ),
                source=user_source,
                field="field_audit_daily_customers",
                value=round(base, 2),
                unit="人/日",
                note="实地计数校准（field_audit）：直接采用实测漏斗口径，不触发未校准警告",
            )
        )
        sources.extend([user_source, funnel_source])
    elif mode == "competitor_ticket" and has_competitor:
        assert peer_orders is not None
        band = _as_float(comp_cfg.get("uncertainty_band"))
        if band is None or band < 0:
            band = 0.10
        band = min(0.5, band)
        base_raw = float(peer_orders) * rel_factor * exposure_factor
        base = max(0.0, base_raw)
        low = max(0.0, base * (1.0 - band))
        high = base * (1.0 + band)
        user_source = SourceRef.user(
            "实地踩点实测数据：同商圈竞品门店日单量（小票/出杯计数）",
            note=(
                f"竞品日单量 {float(peer_orders):.2f} 单；相对折算系数 {rel_factor:.2f}（{rel_note}）；"
                "建议取工作日/周末均值并避开节假日峰值"
            ),
        )
        benchmark_source = SourceRef.benchmark(
            "竞品对标折算系数假设（示例，避免照抄成熟老店峰值）",
            note=str(comp_cfg.get("note") or "config/field_audit_rules.yaml::competitor_ticket"),
        )
        daily_range = RangeValue(
            round(low, 2),
            round(base, 2),
            round(high, 2),
            unit="人/日",
            source=user_source,
            note=(
                f"实地踩点竞品对标：竞品日单量 {float(peer_orders):.2f} × 折算系数 {rel_factor:.2f} × "
                f"微观曝光修正 {exposure_factor:.3f}（区间 ±{band:.0%}）"
            ),
        )
        daily_meta = {
            "mode": "competitor_ticket",
            "competitor_daily_orders": round(float(peer_orders), 2),
            "relative_factor": round(rel_factor, 4),
            "relative_factor_note": rel_note,
            "exposure_factor": exposure_factor,
            "uncertainty_band": band,
            "formula": "Q_field = 竞品日单量 × 相对折算系数 × micro_exposure_factor",
        }
        assumptions.append(
            Assumption(
                text=(
                    "实地踩点竞品对标校准：Q_field = 竞品日单量 "
                    f"{float(peer_orders):.2f} × 相对折算系数 {rel_factor:.2f} × 微观曝光系数 "
                    f"{exposure_factor:.3f} = {base:.2f} 人/日（区间 {low:.2f}~{high:.2f}）。"
                ),
                source=user_source,
                field="field_audit_daily_customers",
                value=round(base, 2),
                unit="人/日",
                note="竞品小票/出杯计数反推（field_audit）；需同口径折算，不直接照抄老店峰值",
            )
        )
        sources.extend([user_source, benchmark_source])
        warnings.append(
            "竞品对标法为单点反推（已按相对折算系数打折），仍需结合过路客流漏斗交叉验证。"
        )
    else:
        if requested_mode in ("footfall_funnel", "competitor_ticket") and not (has_footfall or has_competitor):
            warnings.append("已指定实地校准模式但未提供有效客流计数，本次不进行日客流实地校准。")

    # ---- 微观曝光系数是否乘入日客流（无实地计数时的可选温和修正）----
    if apply_micro_exposure_default is None:
        apply_default = _as_bool(micro_cfg.get("apply_when_no_field_daily"))
        if "apply_micro_exposure" in raw_map:
            apply_default = _as_bool(raw_map.get("apply_micro_exposure"))
        apply_exposure = bool(apply_default)
    else:
        apply_exposure = bool(apply_micro_exposure_default)
    exposure_will_apply = bool(
        micro_info.get("provided")
        and daily_range is None
        and apply_exposure
        and abs(exposure_factor - 1.0) > 1e-9
    )
    if exposure_will_apply:
        warnings.append(
            f"未提供实地客流计数，仅按微观曝光评分温和修正日客流系数 {exposure_factor:.3f}（范围 [0.75, 1.15]）。"
        )

    dedup_warnings = list(dict.fromkeys(warnings))
    summary = {
        "provided": provided,
        "mode": mode,
        "daily_range": None
        if daily_range is None
        else {"low": daily_range.low, "base": daily_range.base, "high": daily_range.high, "unit": daily_range.unit},
        "daily_meta": daily_meta,
        "property": {
            "provided": bool(property_info.get("provided")),
            "blocked": bool(property_info.get("blocked")),
            "blocking_count": int(property_info.get("blocking_count") or 0),
            "violations": [
                {"key": v["key"], "label": v["label"]} for v in property_info.get("violations") or []
            ],
            "remediable": [
                {"key": v["key"], "label": v["label"]} for v in property_info.get("remediable") or []
            ],
            "key_risks": [
                {"key": v["key"], "label": v["label"]} for v in property_info.get("key_risks") or []
            ],
            "missing_required": list(property_info.get("missing_required") or []),
            "checks": {
                key: {
                    "label": item["label"],
                    "status": item["status"],
                    "applicable": item["applicable"],
                    "required": item["required"],
                }
                for key, item in (property_info.get("checks") or {}).items()
            },
        },
        "micro_exposure": {
            "provided": bool(micro_info.get("provided")),
            "score": micro_info.get("score"),
            "factor": micro_info.get("factor", 1.0),
            "components": micro_info.get("components") or {},
            "missing": micro_info.get("missing") or [],
            "note": micro_info.get("note"),
        },
        "exposure_factor": round(exposure_factor, 4),
        "apply_micro_exposure": bool(apply_exposure),
        "exposure_will_apply": bool(exposure_will_apply),
        "funnel_rates": funnel,
        "category_key": category_key,
        "warnings": dedup_warnings,
        "sources": sources,
    }
    return {
        **summary,
        "property_info": property_info,
        "micro_info": micro_info,
        "daily_range": daily_range,
        "assumptions": assumptions,
        "warnings": dedup_warnings,
    }


def to_extra(result: Mapping[str, Any]) -> dict[str, Any]:
    """把 ``evaluate_field_audit`` 结果转成可 JSON 序列化的 ``extra`` 摘要（剔除对象）。"""
    keys = (
        "provided",
        "mode",
        "daily_range",
        "daily_meta",
        "property",
        "micro_exposure",
        "exposure_factor",
        "apply_micro_exposure",
        "exposure_will_apply",
        "funnel_rates",
        "category_key",
        "warnings",
    )
    out: dict[str, Any] = {}
    for key in keys:
        value = result.get(key)
        if key == "daily_range" and isinstance(value, RangeValue):
            value = {"low": value.low, "base": value.base, "high": value.high, "unit": value.unit}
        out[key] = value
    return out
