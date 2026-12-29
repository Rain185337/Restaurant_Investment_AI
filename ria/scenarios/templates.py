"""T3 场景模板（商场店 / 社区店）：读取 config/scenarios.yaml 并生成 PlanDraft 骨架。

冻结入口::

    from ria.scenarios import list_templates, get_template, build_plan_draft
    list_templates() -> list[dict]
    get_template(store_type) -> dict
    build_plan_draft(store_type, profile=None) -> PlanDraft

约定：
- 模板全部默认值来自 ``config/scenarios.yaml``，逐项带 ``SourceRef``（模型假设，可编辑）；
  不存在无来源的硬编码金额。YAML 中任何缺失来源/区间非法都会抛 ``RiaValidationError``。
- ``get_template`` 返回**纯 JSON 结构**（source 为 dict），调用方修改不会污染内部配置。
- ``build_plan_draft`` 只生成 ``PlanDraft`` 骨架（profile/slots/sites/params/assumptions），
  不落库、不调用位置层、不调用计算引擎；模板占位点位 ``SiteSpec`` 明确标记为占位。
"""
from __future__ import annotations

import copy
import functools
from pathlib import Path
from typing import Any, Mapping, Optional

import yaml

from ria.contracts import (
    SLOT_FIELDS,
    Assumption,
    CostParams,
    PlanDraft,
    RiaValidationError,
    SiteSpec,
    Slot,
    SourceRef,
    UserProfile,
    now_iso,
)

_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "scenarios.yaml"

#: 模板必须提供的数值区间字段（均为可编辑默认值，逐项带来源）。
RANGE_FIELDS: tuple[str, ...] = (
    "area_sqm",
    "monthly_rent",
    "average_salary",
    "employees",
    "deposit_months",
    "decoration_cost_per_sqm",
    "franchise_fee",
    "equipment_cost",
    "initial_material_cost",
    "other_initial_cost",
    "monthly_utilities",
    "monthly_other_cost",
    "material_cost_ratio",
    "operating_days_per_month",
)

#: 模板必须提供的结构化段落。
SECTION_FIELDS: tuple[str, ...] = (
    "location_scope",
    "business_hours",
    "traffic_pattern",
    "competition",
    "delivery",
    "customer_profile",
)

#: CostParams 中由模板默认值填充的字段 → 模板区间字段名。
_COST_PARAM_BINDINGS: dict[str, str] = {
    "store_area": "area_sqm",
    "employees": "employees",
    "franchise_fee": "franchise_fee",
    "monthly_rent": "monthly_rent",
    "deposit_months": "deposit_months",
    "decoration_cost_per_sqm": "decoration_cost_per_sqm",
    "equipment_cost": "equipment_cost",
    "initial_material_cost": "initial_material_cost",
    "other_initial_cost": "other_initial_cost",
    "average_salary": "average_salary",
    "material_cost_ratio": "material_cost_ratio",
    "monthly_utilities": "monthly_utilities",
    "monthly_other_cost": "monthly_other_cost",
    "operating_days_per_month": "operating_days_per_month",
}

_PLACEHOLDER_SOURCE_ID = "template_site_placeholder"


# ===========================================================================
# 配置读取与校验
# ===========================================================================


def _serialize(value: Any) -> Any:
    """把内部结构（含 SourceRef / Assumption）转成纯 JSON 结构。"""
    if isinstance(value, SourceRef):
        return value.to_dict()
    if isinstance(value, Assumption):
        return value.to_dict()
    if isinstance(value, Mapping):
        return {str(k): _serialize(v) for k, v in value.items() if not str(k).startswith("_")}
    if isinstance(value, (list, tuple)):
        return [_serialize(v) for v in value]
    return value


def _resolve_sources(node: Any, sources: Mapping[str, SourceRef], context: str) -> Any:
    if isinstance(node, Mapping):
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key == "source":
                if isinstance(value, str):
                    src = sources.get(value)
                    if src is None:
                        raise RiaValidationError(
                            f"{context} 引用了未定义的来源：{value!r}"
                        )
                    out[key] = src
                elif isinstance(value, SourceRef):
                    out[key] = value
                elif isinstance(value, Mapping):
                    out[key] = SourceRef.from_dict(value)
                elif value is None:
                    out[key] = None
                else:
                    raise RiaValidationError(f"{context} 的 source 字段格式非法：{value!r}")
            else:
                out[key] = _resolve_sources(value, sources, f"{context}.{key}")
        return out
    if isinstance(node, list):
        return [_resolve_sources(v, sources, context) for v in node]
    return node


def _validate_range(item: Any, field: str, store_type: str) -> tuple[float, float, float]:
    if not isinstance(item, Mapping):
        raise RiaValidationError(f"场景模板「{store_type}」字段 {field} 缺少区间定义（low/base/high）")
    nums: list[float] = []
    for key in ("low", "base", "high"):
        raw = item.get(key)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise RiaValidationError(
                f"场景模板「{store_type}」字段 {field} 的 {key} 必须是数值，收到 {raw!r}"
            )
        num = float(raw)
        if num < 0:
            raise RiaValidationError(
                f"场景模板「{store_type}」字段 {field} 的 {key} 不能为负：{num}"
            )
        nums.append(num)
    lo, ba, hi = nums
    if not (lo <= ba <= hi):
        raise RiaValidationError(
            f"场景模板「{store_type}」字段 {field} 区间非法：必须满足 low ≤ base ≤ high，"
            f"收到 low={lo}、base={ba}、high={hi}"
        )
    source = item.get("source")
    if not isinstance(source, SourceRef):
        raise RiaValidationError(
            f"场景模板「{store_type}」字段 {field} 缺少来源（source）：金额/区间不得无来源硬编码"
        )
    return lo, ba, hi


def _validate_nested_ranges(node: Any, store_type: str, path: str) -> None:
    if isinstance(node, Mapping):
        if {"low", "base", "high"} <= set(node.keys()):
            _validate_range(node, path, store_type)
            return
        for key, value in node.items():
            _validate_nested_ranges(value, store_type, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            _validate_nested_ranges(value, store_type, f"{path}[{index}]")


def _collect_source_refs(node: Any, out: list[SourceRef]) -> None:
    if isinstance(node, SourceRef):
        out.append(node)
    elif isinstance(node, Assumption):
        if isinstance(node.source, SourceRef):
            out.append(node.source)
    elif isinstance(node, Mapping):
        for value in node.values():
            if isinstance(value, str) and str(value).startswith("_"):
                continue
            _collect_source_refs(value, out)
    elif isinstance(node, (list, tuple)):
        for value in node:
            _collect_source_refs(value, out)


def _source_key(source: SourceRef) -> tuple[Any, ...]:
    return (
        source.kind,
        source.label,
        source.url or "",
        source.month or "",
        source.tool or "",
        bool(source.is_mock),
        source.note or "",
    )


def _unique_sources(sources: list[SourceRef]) -> list[SourceRef]:
    out: list[SourceRef] = []
    seen: set[tuple[Any, ...]] = set()
    for source in sources:
        key = _source_key(source)
        if key in seen:
            continue
        seen.add(key)
        out.append(source)
    return out


def _build_assumptions(
    store_type: str, tpl: Mapping[str, Any], placeholder_source: SourceRef
) -> list[Assumption]:
    assumptions: list[Assumption] = []
    for field in RANGE_FIELDS:
        item = tpl[field]
        label = str(item.get("label") or field)
        unit = str(item.get("unit") or "")
        lo, ba, hi = float(item["low"]), float(item["base"]), float(item["high"])
        assumptions.append(
            Assumption(
                text=(
                    f"{label}（{field}）：低 {lo:g} / 中 {ba:g} / 高 {hi:g} {unit}；"
                    f"模板默认取中值 {ba:g} {unit}（模型假设，可编辑，使用前请核实）。"
                ),
                source=item["source"],
                field=field,
                value=ba,
                unit=unit,
                note=str(item.get("note") or ""),
            )
        )

    scope = tpl["location_scope"]
    radius = scope.get("radius_m")
    if isinstance(radius, Mapping):
        radius_text = (
            f"；围栏半径 {float(radius['low']):g}–{float(radius['high']):g} "
            f"{radius.get('unit', '')}（默认 {float(radius['base']):g} {radius.get('unit', '')}）"
        )
        radius_value: Any = float(radius["base"])
        radius_unit = str(radius.get("unit") or "")
    else:
        radius_text = ""
        radius_value = None
        radius_unit = ""
    assumptions.append(
        Assumption(
            text=(
                f"位置统计范围：{scope.get('label', '')}（{scope.get('type')}）"
                f"{radius_text}；{scope.get('note', '')}"
            ),
            source=scope["source"],
            field="location_scope",
            value={"type": scope.get("type"), "radius_m": radius_value},
            unit=radius_unit,
            note=str(scope.get("note") or ""),
        )
    )

    hours = tpl["business_hours"]
    peaks = "、".join(str(p) for p in (hours.get("peak_periods") or []))
    assumptions.append(
        Assumption(
            text=(
                f"营业时段假设：{hours.get('open')}–{hours.get('close')}，高峰时段 {peaks}；"
                f"{hours.get('note', '')}"
            ),
            source=hours["source"],
            field="business_hours",
            value={
                "open": hours.get("open"),
                "close": hours.get("close"),
                "peak_periods": list(hours.get("peak_periods") or []),
            },
            note=str(hours.get("note") or ""),
        )
    )

    traffic = tpl["traffic_pattern"]
    assumptions.append(
        Assumption(
            text=f"客流节奏假设：{traffic.get('label', '')}；{traffic.get('note', '')}",
            source=traffic["source"],
            field="traffic_pattern",
            value={
                "label": traffic.get("label"),
                "weekend_peak": traffic.get("weekend_peak"),
            },
            note=str(traffic.get("note") or ""),
        )
    )

    competition = tpl["competition"]
    density = competition.get("typical_density_per_km2")
    if isinstance(density, Mapping):
        density_text = (
            f"{float(density['low']):g}/{float(density['base']):g}/{float(density['high']):g} "
            f"{density.get('unit', '')}"
        )
        density_value: Any = float(density["base"])
        density_unit = str(density.get("unit") or "")
    else:
        density_text = "未配置"
        density_value = None
        density_unit = ""
    assumptions.append(
        Assumption(
            text=(
                f"典型竞争强度：{competition.get('level', '')}；典型密度 {density_text}；"
                f"{competition.get('note', '')}"
            ),
            source=competition["source"],
            field="competition",
            value={"level": competition.get("level"), "density_base": density_value},
            unit=density_unit,
            note=str(competition.get("note") or ""),
        )
    )

    delivery = tpl["delivery"]
    share = delivery.get("delivery_share")
    if isinstance(share, Mapping):
        assumptions.append(
            Assumption(
                text=(
                    f"外卖/可达假设：{delivery.get('label', '')}；外卖订单占比 "
                    f"{float(share['low']):g}/{float(share['base']):g}/{float(share['high']):g}；"
                    f"{delivery.get('note', '')}"
                ),
                source=delivery["source"],
                field="delivery",
                value=float(share["base"]),
                unit="占比",
                note=str(delivery.get("note") or ""),
            )
        )

    customer_profile = tpl["customer_profile"]
    assumptions.append(
        Assumption(
            text=f"客群假设：{customer_profile.get('label', '')}；{customer_profile.get('note', '')}",
            source=customer_profile["source"],
            field="customer_profile",
            value=customer_profile.get("label"),
            note=str(customer_profile.get("note") or ""),
        )
    )

    assumptions.append(
        Assumption(
            text=(
                f"场景模板「{tpl.get('label', store_type)}」生成的候选点位为占位点位"
                "（未调用位置服务）；真实候选点需由位置层解析后替换。"
            ),
            source=placeholder_source,
            field="sites",
            value=None,
            unit="",
            note="不落库、不调用位置/计算",
        )
    )
    return assumptions


@functools.lru_cache(maxsize=8)
def _load_internal_cached(path_str: str, mtime_ns: int) -> dict[str, Any]:
    path = Path(path_str)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise RiaValidationError(f"场景模板配置解析失败：{exc}") from exc
    except OSError as exc:
        raise RiaValidationError(f"场景模板配置读取失败：{exc}") from exc
    if not isinstance(raw, Mapping):
        raise RiaValidationError("场景模板配置格式非法：顶层必须是映射")

    raw_sources = raw.get("source_refs")
    if not isinstance(raw_sources, Mapping) or not raw_sources:
        raise RiaValidationError("场景模板配置缺少 source_refs（来源定义）")
    sources_map: dict[str, SourceRef] = {}
    for source_id, source_raw in raw_sources.items():
        if not isinstance(source_raw, Mapping):
            raise RiaValidationError(f"场景模板来源 {source_id!r} 格式非法，应为映射")
        sources_map[str(source_id)] = SourceRef.from_dict(source_raw)

    placeholder_source = sources_map.get(_PLACEHOLDER_SOURCE_ID)
    if placeholder_source is None:
        raise RiaValidationError(
            f"场景模板配置缺少占位点位来源：source_refs.{_PLACEHOLDER_SOURCE_ID}"
        )

    raw_templates = raw.get("templates")
    if not isinstance(raw_templates, Mapping) or not raw_templates:
        raise RiaValidationError("场景模板配置缺少 templates")

    templates: dict[str, dict[str, Any]] = {}
    for store_type, raw_tpl in raw_templates.items():
        store_type = str(store_type)
        if not isinstance(raw_tpl, Mapping):
            raise RiaValidationError(f"场景模板「{store_type}」格式非法，应为映射")
        tpl = _resolve_sources(raw_tpl, sources_map, f"场景模板「{store_type}」")
        if not isinstance(tpl, dict):
            raise RiaValidationError(f"场景模板「{store_type}」格式非法")
        tpl["store_type"] = store_type
        for field in RANGE_FIELDS:
            if field not in tpl:
                raise RiaValidationError(f"场景模板「{store_type}」缺少字段：{field}")
            _validate_range(tpl[field], field, store_type)
        for section in SECTION_FIELDS:
            if section not in tpl or not isinstance(tpl[section], Mapping):
                raise RiaValidationError(f"场景模板「{store_type}」缺少段落：{section}")
            _validate_nested_ranges(tpl[section], store_type, f"{store_type}.{section}")
            if not isinstance(tpl[section].get("source"), SourceRef):
                raise RiaValidationError(
                    f"场景模板「{store_type}」段落 {section} 缺少来源（source）"
                )
        scope = tpl["location_scope"]
        if scope.get("type") not in ("aoi", "circle"):
            raise RiaValidationError(
                f"场景模板「{store_type}」location_scope.type 非法：{scope.get('type')!r}"
            )
        if scope.get("type") == "circle" and not isinstance(scope.get("radius_m"), Mapping):
            raise RiaValidationError(
                f"场景模板「{store_type}」为圆形围栏，必须提供 radius_m 区间（含来源）"
            )
        tpl["_placeholder_source"] = placeholder_source
        tpl["assumptions"] = _build_assumptions(store_type, tpl, placeholder_source)
        refs: list[SourceRef] = []
        _collect_source_refs(tpl, refs)
        tpl["sources"] = _unique_sources(refs)
        templates[store_type] = tpl

    for required in ("mall", "community"):
        if required not in templates:
            raise RiaValidationError(f"场景模板配置至少需要 {required} 模板")

    return {
        "version": raw.get("version"),
        "updated_at": raw.get("updated_at"),
        "templates": templates,
    }


def _load_internal_config() -> dict[str, Any]:
    try:
        stat = _CONFIG_PATH.stat()
    except OSError as exc:
        raise RiaValidationError(
            f"场景模板配置文件不存在或不可读：{_CONFIG_PATH}"
        ) from exc
    return _load_internal_cached(str(_CONFIG_PATH), stat.st_mtime_ns)


def _template_or_raise(store_type: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    cfg = _load_internal_config()
    templates = cfg["templates"]
    if not isinstance(store_type, str) or store_type not in templates:
        raise RiaValidationError(
            f"不支持的店型：{store_type!r}；可选模板：{', '.join(sorted(templates))}"
        )
    return cfg, copy.deepcopy(templates[store_type])


# ===========================================================================
# 冻结入口
# ===========================================================================


def list_templates() -> list[dict[str, Any]]:
    """列出全部场景模板摘要（mall / community），返回纯 JSON 结构。"""
    cfg = _load_internal_config()
    summaries: list[dict[str, Any]] = []
    for store_type, tpl in cfg["templates"].items():
        summaries.append(
            _serialize(
                {
                    "store_type": store_type,
                    "label": tpl.get("label") or store_type,
                    "description": tpl.get("description", ""),
                    "tags": list(tpl.get("tags") or []),
                    "editable": bool(tpl.get("editable", True)),
                    "location_scope": tpl["location_scope"],
                    "business_hours": tpl["business_hours"],
                    "traffic_pattern": tpl["traffic_pattern"],
                    "competition": tpl["competition"],
                    "delivery": tpl["delivery"],
                    "customer_profile": tpl["customer_profile"],
                    "area_sqm": tpl["area_sqm"],
                    "monthly_rent": tpl["monthly_rent"],
                    "average_salary": tpl["average_salary"],
                    "sources": tpl.get("sources", []),
                }
            )
        )
    return summaries


def get_template(store_type: str) -> dict[str, Any]:
    """取单个场景模板（字段齐全、逐项带来源，返回可编辑/可 JSON 序列化的副本）。"""
    _, tpl = _template_or_raise(store_type)
    return _serialize(tpl)


def build_plan_draft(
    store_type: str, profile: Optional[UserProfile] = None
) -> PlanDraft:
    """生成场景模板对应的 PlanDraft 骨架（不落库、不调用位置/计算）。"""
    cfg, tpl = _template_or_raise(store_type)
    if profile is None:
        base = UserProfile().to_dict()
    elif isinstance(profile, UserProfile):
        base = profile.to_dict()
    elif isinstance(profile, Mapping):
        base = UserProfile.from_dict(profile).to_dict()
    else:
        raise RiaValidationError("profile 必须是 UserProfile、Mapping 或 None")

    original = UserProfile.from_dict(copy.deepcopy(base))
    profile_copy = UserProfile.from_dict(copy.deepcopy(base))

    def _base(field: str) -> float:
        return float(tpl[field]["base"])

    defaults_applied: list[str] = []
    if profile_copy.store_type is None:
        profile_copy.store_type = store_type
        defaults_applied.append("store_type")
    if profile_copy.area_sqm is None:
        profile_copy.area_sqm = _base("area_sqm")
        defaults_applied.append("area_sqm")
    if profile_copy.monthly_rent is None:
        profile_copy.monthly_rent = _base("monthly_rent")
        defaults_applied.append("monthly_rent")
    if profile_copy.average_salary is None:
        profile_copy.average_salary = _base("average_salary")
        defaults_applied.append("average_salary")
    if profile_copy.franchise_fee is None:
        profile_copy.franchise_fee = _base("franchise_fee")
        defaults_applied.append("franchise_fee")

    # ---- slots（全部规范槽位；模板默认值标 ai_inferred_unconfirmed，用户值标 user_provided）----
    slots: dict[str, Slot] = {}
    timestamp = now_iso()
    label_text = str(tpl.get("label") or store_type)
    for field_id, field_label in SLOT_FIELDS.items():
        value = getattr(profile_copy, field_id, None)
        if value is None:
            slots[field_id] = Slot(
                field_id=field_id,
                label=field_label,
                value=None,
                source=None,
                status="missing",
                updated_at=timestamp,
                note="",
            )
            continue
        from_profile = getattr(original, field_id, None) is not None
        if from_profile:
            source = SourceRef.user(
                f"用户画像输入：{field_label}",
                note="来自传入的 UserProfile；确认前请核对",
            )
            status = "user_provided"
            note = "画像输入值，待用户确认"
        else:
            source = SourceRef.assumption(
                f"场景模板默认值：{label_text} {field_label}",
                note=f"来自 config/scenarios.yaml（{label_text}模板，可编辑，需核实）",
            )
            status = "ai_inferred_unconfirmed"
            note = "模板默认值，可编辑"
        slots[field_id] = Slot(
            field_id=field_id,
            label=field_label,
            value=value,
            source=source,
            status=status,
            updated_at=timestamp,
            note=note,
        )

    # ---- params（与模板区间/用户画像一致）----
    def _cost_value(field: str) -> float:
        mapping = _COST_PARAM_BINDINGS[field]
        return float(tpl[mapping]["base"])

    params = CostParams(
        brand_name=str(profile_copy.brand or ""),
        store_type=store_type,
        store_area=float(profile_copy.area_sqm if profile_copy.area_sqm is not None else _cost_value("store_area")),
        employees=int(round(_cost_value("employees"))),
        franchise_fee=float(
            profile_copy.franchise_fee
            if profile_copy.franchise_fee is not None
            else _cost_value("franchise_fee")
        ),
        monthly_rent=float(
            profile_copy.monthly_rent
            if profile_copy.monthly_rent is not None
            else _cost_value("monthly_rent")
        ),
        deposit_months=int(round(_cost_value("deposit_months"))),
        decoration_cost_per_sqm=_cost_value("decoration_cost_per_sqm"),
        equipment_cost=_cost_value("equipment_cost"),
        initial_material_cost=_cost_value("initial_material_cost"),
        other_initial_cost=_cost_value("other_initial_cost"),
        average_salary=float(
            profile_copy.average_salary
            if profile_copy.average_salary is not None
            else _cost_value("average_salary")
        ),
        material_cost_ratio=_cost_value("material_cost_ratio"),
        monthly_utilities=_cost_value("monthly_utilities"),
        monthly_other_cost=_cost_value("monthly_other_cost"),
        operating_days_per_month=_cost_value("operating_days_per_month"),
        budget=profile_copy.budget,
    )

    # ---- 模板占位点位（不是真实点位，不调用位置服务）----
    scope = tpl["location_scope"]
    radius = scope.get("radius_m")
    radius_m = float(radius["base"]) if isinstance(radius, Mapping) else None
    placeholder_source = tpl["_placeholder_source"]
    if isinstance(placeholder_source, SourceRef):
        placeholder_source = SourceRef.from_dict(placeholder_source.to_dict())
    else:  # pragma: no cover - 配置校验已保证
        placeholder_source = SourceRef.assumption(
            "场景模板占位点位（未调用位置服务）", is_mock=True
        )
    placeholder_site = SiteSpec(
        id=f"template-{store_type}-site",
        name=f"{label_text}候选点位（模板占位，待位置解析）",
        type=store_type,
        address="",
        radius_m=radius_m,
        is_mock=True,
        source=placeholder_source,
        extra={"placeholder": True, "template_store_type": store_type},
    )

    assumptions = [
        Assumption.from_dict(a.to_dict()) for a in tpl.get("assumptions", [])
    ]

    brand_prefix = " · ".join(
        part for part in (profile_copy.brand, profile_copy.category) if part
    )
    draft_name = (
        f"{brand_prefix} · {label_text}方案（模板草稿）"
        if brand_prefix
        else f"{label_text}方案（模板草稿）"
    )

    return PlanDraft(
        plan_id=None,
        name=draft_name,
        profile=profile_copy,
        slots=slots,
        sites=[placeholder_site],
        selected_site=placeholder_site,
        snapshot=None,
        params=params,
        revenue=None,
        calc=None,
        assumptions=assumptions,
        confirmations=[],
        version_id=None,
        created_at=timestamp,
        updated_at=timestamp,
        notes=(
            f"由场景模板「{label_text}」生成的草稿骨架（未落库、未调用位置/计算服务）；"
            "模板默认值均为可编辑的模型假设，候选点位为占位点位，请核实后确认。"
        ),
        extra={
            "template_store_type": store_type,
            "template_label": label_text,
            "template_version": cfg.get("version"),
            "template_updated_at": cfg.get("updated_at"),
            "template_placeholder_site": True,
            "defaults_applied": defaults_applied,
            "not_persisted": True,
            "no_location_or_calc_called": True,
        },
    )
