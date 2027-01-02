"""/api/v1/location/*：候选点位解析、位置快照（含结构化 display）与 P1-3 实地踩点预览。

全部业务编排走 ``ria.ui.flows`` / ``ria.ui.display`` / ``ria.location``（经 ``flows`` 间接调用）：
- 不直连 SQLite、不发真实外网请求（mock 模式离线；MCP 不可用由 ``RiaUnavailableError`` → 503）；
- 结构化 ``display`` 只做中文展示口径与分布整理，不含任何财务公式。
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

from fastapi import APIRouter

from ria.api import deps
from ria.api.schemas import (
    FieldAuditPreviewRequest,
    LocationResolveRequest,
    LocationSnapshotRequest,
)
from ria.contracts import (
    SOURCE_KIND_LABELS,
    STORE_TYPE_LABELS,
    CostParams,
    RiaValidationError,
    SiteSnapshot,
    SiteSpec,
    UserProfile,
    snapshot_day_traffic,
    snapshot_demographic,
    to_plain,
)
from ria.ui import display, flows

router = APIRouter(tags=["location"])

_MODES: tuple[str, ...] = ("mock", "mcp")
_REACH_MODES: tuple[str, ...] = ("walk", "bike", "drive")
_REACH_MODE_BY_LABEL: dict[str, str] = {
    display.reach_mode_label(mode): mode for mode in _REACH_MODES
}
_DAY_TYPES: tuple[str, ...] = ("workday", "weekend", "holiday")

#: 竞争供给口径提示（与旧点位页提示同口径）。
_COMPETITION_NOTE = (
    "点位数量可能包含同一商场分区，不等于独立门店数；竞争强弱仅作温和修正。"
    "点位明细由 poiDetail 控制（默认关闭以节省额度；底层最多 200 条，超出会截断）。"
)
_REACH_NOTE = "可达圈为覆盖面积估算（km²），非人数；不同出行方式分别展示。"

#: 实地踩点原始 ``mode`` 取值（"auto" / 其它值视为自动判断）。
_AUDIT_MODES: tuple[str, ...] = ("footfall_funnel", "competitor_ticket")


def _num(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _resolve_mode(raw: Optional[str]) -> str:
    mode = str(raw or "").strip().lower() or deps.get_provider_mode()
    if mode not in _MODES:
        raise RiaValidationError(f"未知的位置数据模式：{mode!r}（可选 mock / mcp）")
    return mode


def _site_from_dict(data: Any) -> SiteSpec:
    if not isinstance(data, Mapping):
        raise RiaValidationError("缺少点位定义：site 需为 SiteSpec 字典")
    site = SiteSpec.from_dict(data)
    if not site.id:
        raise RiaValidationError("点位定义缺少 id：请先选择候选点位或提供 SiteSpec.id")
    return site


# ---------------------------------------------------------------------------
# 结构化 display（供前端图表 / 表格直接渲染）
# ---------------------------------------------------------------------------


def _distribution_items(
    dist: Any, label_map: Optional[Mapping[str, str]] = None
) -> list[dict[str, Any]]:
    return _pairs_to_items(display.distribution_items(dist, label_map))


def _pairs_to_items(pairs: Any) -> list[dict[str, Any]]:
    return [{"name": name, "value": value} for name, value in pairs]


def _demographics_display(snapshot: SiteSnapshot) -> dict[str, Any]:
    demographics = snapshot.demographics or {}
    visitor = snapshot.visitor_profile or {}
    uv_home = snapshot_demographic(snapshot, "uv_index")
    stats_type_raw = snapshot_demographic(snapshot, "stats_type")
    stats_type = str(stats_type_raw or "")
    uv_visit = _num(visitor.get("uv_index"))
    metrics: list[dict[str, str]] = [
        {
            "label": "常驻客群规模指数（uv_index）",
            "value": f"{display.fmt_index(uv_home)}（相对指数，不是人数）",
        },
        {
            "label": "统计口径（stats_type）",
            "value": display.STATS_TYPE_LABELS.get(stats_type, stats_type or "—"),
        },
        {
            "label": "到访客流指数",
            "value": f"{display.fmt_index(uv_visit)}（相对指数，不是人数）",
        },
    ]
    for key, label in (("resident_ratio", "居住人口占比"), ("work_ratio", "工作人口占比")):
        val = snapshot_demographic(snapshot, key)
        if val is None:
            continue
        number = _num(val)
        metrics.append(
            {"label": label, "value": display.fmt_percent(number) if number is not None else str(val)}
        )
    return {
        "stats_type": stats_type or None,
        "stats_type_label": display.STATS_TYPE_LABELS.get(stats_type, stats_type or "—"),
        "uv_index_home": _num(uv_home),
        "uv_visitor": uv_visit,
        "metrics": metrics,
        "age": _distribution_items(display.age_distribution(snapshot, visitor=False)),
        "gender": _distribution_items(
            display.gender_distribution(snapshot, visitor=False), display.GENDER_LABELS
        ),
        "consumption": _distribution_items(
            demographics.get("consumption_level"), display.CONSUMPTION_LABELS
        ),
        "dining_consumption": _pairs_to_items(display.dining_consumption_items(snapshot)),
        "dining_preference": _pairs_to_items(display.dining_preference_items(snapshot)),
        "tgi": _pairs_to_items(display.tgi_items(snapshot)),
        "visit_age": _distribution_items(display.age_distribution(snapshot, visitor=True)),
        "visit_gender": _distribution_items(
            display.gender_distribution(snapshot, visitor=True), display.GENDER_LABELS
        ),
    }


def _daily_traffic_display(snapshot: SiteSnapshot) -> list[dict[str, Any]]:
    raw = snapshot.daily_traffic or {}
    out: list[dict[str, Any]] = []
    for day_type in _DAY_TYPES:
        value = snapshot_day_traffic(snapshot, day_type)
        if value is None and day_type not in raw:
            continue
        out.append(
            {
                "day_type": day_type,
                "label": display.day_type_label(day_type),
                "value": value,
            }
        )
    return out


def _competition_display(snapshot: SiteSnapshot) -> dict[str, Any]:
    comp = snapshot.competition or {}
    count = _num(comp.get("count"))
    density = _num(comp.get("density_per_km2"))
    radius_m = _num(comp.get("radius_m"))
    queried = _num(comp.get("queried_count"))
    rows = [
        {
            "label": "分类",
            "value": str(comp.get("category_name") or comp.get("category_code") or "—"),
        },
        {"label": "统计半径（米）", "value": f"{radius_m:,.0f}" if radius_m is not None else "—"},
        {"label": "同类点位数量", "value": str(comp.get("count")) if count is not None else "—"},
        {
            "label": "同类点位密度（个/km²）",
            "value": f"{density:,.2f}" if density is not None else "—",
        },
        {
            "label": "底层查询数量",
            "value": str(comp.get("queried_count")) if queried is not None else "—",
        },
        {
            "label": "明细是否截断",
            "value": "是（底层上限 200 条）" if comp.get("items_truncated") else "否",
        },
    ]
    return {
        "count": int(count) if count is not None else None,
        "density_per_km2": density,
        "radius_m": radius_m,
        "category_name": comp.get("category_name") or comp.get("category_code"),
        "note": _COMPETITION_NOTE,
        "rows": rows,
        "items": [dict(item) for item in (comp.get("items") or []) if isinstance(item, Mapping)],
        "items_truncated": bool(comp.get("items_truncated")),
    }


def _reach_display(snapshot: SiteSnapshot) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    for label, entries in display.reach_rows(snapshot):
        rows.append(
            {
                "mode": _REACH_MODE_BY_LABEL.get(label, label),
                "label": label,
                "entries": [
                    {"label": minutes, "value": area} for minutes, area in entries
                ],
            }
        )
    return {"rows": rows, "note": _REACH_NOTE}


def _sources_display(snapshot: SiteSnapshot) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for source in snapshot.sources or []:
        payload = source.to_dict()
        payload["kind_label"] = SOURCE_KIND_LABELS.get(source.kind, source.kind or "")
        payload["source_label"] = display.source_label(source)
        payload["month_text"] = display.source_month_text(source)
        out.append(payload)
    return out


def _snapshot_display(snapshot: SiteSnapshot) -> dict[str, Any]:
    site = snapshot.site
    return {
        "badge": display.mock_badge(snapshot.is_mock),
        "index_note": display.INDEX_NOTE,
        "month": snapshot.month or site.month or None,
        "site_summary": [
            {"label": label, "value": value} for label, value in display.site_summary_rows(site)
        ],
        "demographics": _demographics_display(snapshot),
        "daily_traffic": _daily_traffic_display(snapshot),
        "hourly_traffic": [
            {"hour": hour, "value": value}
            for hour, value in display.hourly_traffic_items(snapshot)
        ],
        "competition": _competition_display(snapshot),
        "reach": _reach_display(snapshot),
        "sources": _sources_display(snapshot),
    }


# ---------------------------------------------------------------------------
# 实地踩点（P1-3）归一化与预览
# ---------------------------------------------------------------------------


def _normalize_audit(raw: Mapping[str, Any]) -> dict[str, Any]:
    """把前端提交的原始实地踩点表单归一为 ``field_audit`` 原始字典（空内容返回空字典）。"""
    mode = str(raw.get("mode") or "").strip()
    normalized = flows.build_field_audit_raw(
        raw.get("property_checks") if isinstance(raw.get("property_checks"), Mapping) else None,
        raw.get("micro_exposure") if isinstance(raw.get("micro_exposure"), Mapping) else None,
        mode=mode if mode in _AUDIT_MODES else None,
        daily_effective_footfall=raw.get("daily_effective_footfall", 0.0),
        competitor_daily_orders=raw.get("competitor_daily_orders", 0.0),
        relative_factor_level=raw.get("relative_factor") or raw.get("relative_factor_level"),
    )
    return dict(normalized) if normalized else {}


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------


@router.get("/location/samples")
def location_samples() -> dict:
    """内置示例候选点（固定走 mock，离线示例数据）。"""
    return {"sites": [site.to_dict() for site in flows.load_sample_candidates()]}


@router.post("/location/resolve")
def resolve_location(payload: LocationResolveRequest) -> dict:
    """解析候选点位（mock 离线夹具 / 实时 MCP；MCP 不可用返回 503 中文切回提示）。"""
    mode = _resolve_mode(payload.mode)
    type_keyword = str(payload.type_keyword or "").strip()
    if not type_keyword and payload.store_type:
        raw_type = str(payload.store_type).strip()
        type_keyword = STORE_TYPE_LABELS.get(raw_type, raw_type)
    if type_keyword in ("不限", "未指定"):
        type_keyword = ""
    sites = flows.resolve_candidates(
        mode,
        str(payload.query or "").strip(),
        (payload.city or "").strip() or None,
        type_keyword,
    )
    return {
        "sites": [site.to_dict() for site in sites],
        "mode": mode,
        "mode_label": flows.mode_to_label(mode),
    }


@router.post("/location/snapshot")
def location_snapshot(payload: LocationSnapshotRequest) -> dict:
    """查询点位月级快照 + 结构化 display；可透传 ``field_audit`` 并返回踩点预览。"""
    mode = _resolve_mode(payload.mode)
    site = _site_from_dict(payload.site)
    month = str(payload.month or "").strip() or site.month or deps.get_default_month()
    snapshot = flows.fetch_location_snapshot(mode, site, month)

    raw_audit = payload.field_audit if isinstance(payload.field_audit, Mapping) else None
    audit = _normalize_audit(raw_audit) if raw_audit else {}
    preview: Optional[dict[str, Any]] = None
    if audit:
        audited = flows.apply_field_audit_to_snapshot(snapshot, audit)
        if audited is not None:
            snapshot = audited
        preview = flows.field_audit_preview(
            audit, UserProfile(), snapshot, store_type=snapshot.site.type
        )

    body: dict[str, Any] = {
        "snapshot": snapshot.to_dict(),
        "display": _snapshot_display(snapshot),
    }
    if preview is not None:
        body["field_audit_preview"] = to_plain(preview)
    return body


@router.post("/location/field-audit/preview")
def field_audit_preview(payload: FieldAuditPreviewRequest) -> dict:
    """实地踩点回填的实时预览（物业硬伤 ``blocked`` / 微观曝光系数 / 实地日客流区间）。"""
    raw_audit = payload.raw_audit if isinstance(payload.raw_audit, Mapping) else {}
    normalized = _normalize_audit(raw_audit)
    profile = UserProfile.from_dict(payload.profile) if payload.profile else UserProfile()
    snapshot_obj: Optional[SiteSnapshot] = None
    if payload.snapshot:
        snapshot_obj = SiteSnapshot.from_dict(payload.snapshot)
    params_obj: Optional[CostParams] = None
    if payload.params:
        params_obj = CostParams.from_dict(payload.params)

    store_type = (
        str(payload.store_type or "").strip()
        or (snapshot_obj.site.type if snapshot_obj is not None else "")
        or (profile.store_type or "")
    )
    audit_or_none = normalized or None
    snapshot_with_audit = (
        flows.apply_field_audit_to_snapshot(snapshot_obj, audit_or_none)
        if snapshot_obj is not None
        else None
    )
    params_with_audit = (
        flows.apply_field_audit_to_params(params_obj, audit_or_none)
        if params_obj is not None
        else None
    )
    preview = flows.field_audit_preview(
        audit_or_none,
        profile,
        snapshot_with_audit,
        store_type=store_type,
        params=params_with_audit,
    )
    body: dict[str, Any] = {
        "normalized_audit": to_plain(normalized),
        "preview": to_plain(preview),
    }
    if snapshot_with_audit is not None:
        body["snapshot_with_audit"] = snapshot_with_audit.to_dict()
    if params_with_audit is not None:
        body["params_with_audit"] = params_with_audit.to_dict()
    return body
