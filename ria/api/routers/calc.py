"""/api/v1/calc：场景模板、双渠道默认参考、测算评估（P0/P1/P2）与多点位批量筛选。

本模块**只编排** ``ria.ui.flows`` / ``ria.calc``，不在 API 层重写任何财务公式，
也不直连 SQLite 或外网。``POST /calc/evaluate`` 严格复刻 ``views_calc.py`` 的计算链路：
- R4 双口径：计算用不带 calc 的 ``flows.apply_rules``；展示/记录用带 calc 的
  ``flows.apply_rules_with_calc``（与报告一致）；
- P0/P1/P2 开关（双渠道 / 淡旺季 / 合同生命周期 / 蒙特卡洛）默认关闭，
  未开启时保持 P0 基线数字逐位一致。
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

from fastapi import APIRouter

from ria.api.schemas import (
    ApplyTemplateRequest,
    ChannelDefaultsRequest,
    EvaluateRequest,
    ScreenRequest,
    api_plain,
)
from ria.calc import compute
from ria.contracts import (
    CostParams,
    ReferenceStore,
    RiaValidationError,
    SiteSnapshot,
    SiteSpec,
    UserProfile,
)
from ria.ui import flows

router = APIRouter(tags=["calc"])

_TEMPLATE_DETAIL_LABELS = {
    "location_scope": "位置范围",
    "business_hours": "营业时段",
    "traffic_pattern": "客流规律",
    "competition": "竞争",
    "delivery": "外卖",
    "customer_profile": "客群",
}
_TEMPLATE_DETAIL_SUB_LABELS = {
    "label": "类型",
    "level": "等级",
    "open": "开门",
    "close": "关门",
    "peak_periods": "高峰时段",
    "note": "说明",
}


def _template_summary_rows(detail: Any) -> list[list[str]]:
    """把场景模板详情转为要点表行（与 views_calc._template_summary_rows 同口径）。"""
    if not isinstance(detail, Mapping):
        return []
    rows: list[list[str]] = []
    if detail.get("description"):
        rows.append(["说明", str(detail.get("description"))])
    for key, cn in _TEMPLATE_DETAIL_LABELS.items():
        block = detail.get(key)
        if isinstance(block, Mapping):
            parts: list[str] = []
            for sub, sub_cn in _TEMPLATE_DETAIL_SUB_LABELS.items():
                value = block.get(sub)
                if value:
                    if isinstance(value, (list, tuple)):
                        value = "、".join(str(x) for x in value)
                    parts.append(f"{sub_cn}：{value}")
            rows.append([cn, "；".join(parts) or "—"])
        elif block:
            rows.append([cn, str(block)])
    return rows


def _resolve_template_store_type(template_key: Any) -> str:
    """把模板 key（store_type 或中文标签）解析为 store_type；未知返回空串。"""
    key = str(template_key or "").strip()
    if not key:
        return ""
    for item in flows.list_templates():
        store_type = str(item.get("store_type") or "")
        label = str(item.get("label") or "")
        if key in (store_type, label):
            return store_type
    return ""


def _parse_optional_cost_params(raw: Any) -> Optional[CostParams]:
    if not raw:
        return None
    if isinstance(raw, CostParams):
        return raw
    return CostParams.from_dict(raw)


@router.get("/calc/templates")
def calc_templates() -> dict[str, Any]:
    """场景模板清单（商场店 / 社区店）。"""
    templates: list[dict[str, Any]] = []
    for item in flows.list_templates():
        store_type = str(item.get("store_type") or "")
        label = str(item.get("label") or store_type)
        templates.append(
            {
                "key": store_type or label,
                "label": label,
                "description": str(item.get("description") or ""),
                "store_type": store_type,
                "summary_rows": _template_summary_rows(item),
            }
        )
    return {"templates": templates}


@router.post("/calc/apply-template")
def calc_apply_template(req: ApplyTemplateRequest) -> dict[str, Any]:
    """套用场景模板参数（可继续编辑）；沿用当前已有的日客流/客单价。"""
    store_type = _resolve_template_store_type(req.template_key)
    if not store_type:
        raise RiaValidationError(f"未知的场景模板：{req.template_key!r}")
    profile = UserProfile.from_dict(req.profile) if req.profile else UserProfile()
    params, assumptions, template = flows.apply_template_params(store_type, profile)
    previous = _parse_optional_cost_params(req.base_params)
    if previous is not None:
        if float(params.daily_customers or 0.0) <= 0 and float(previous.daily_customers or 0.0) > 0:
            params.daily_customers = float(previous.daily_customers)
        if (
            float(params.average_order_value or 0.0) <= 0
            and float(previous.average_order_value or 0.0) > 0
        ):
            params.average_order_value = float(previous.average_order_value)
    label = str(template.get("label") or store_type)
    return api_plain(
        {
            "params": params,
            "template_label": label,
            "detail": template,
            "assumptions": assumptions,
            "summary_rows": _template_summary_rows(template),
        }
    )


@router.post("/calc/channel-defaults")
def calc_channel_defaults(req: ChannelDefaultsRequest) -> dict[str, Any]:
    """品类双渠道 / 产能默认参考（仅预填，不改动参数）。"""
    profile = UserProfile.from_dict(req.profile) if req.profile else UserProfile()
    store_type = req.store_type or getattr(profile, "store_type", None) or None
    defaults = flows.channel_defaults_for(profile, store_type)
    return api_plain({"defaults": defaults})


@router.post("/calc/evaluate")
def calc_evaluate(req: EvaluateRequest) -> dict[str, Any]:
    """完整测算评估：位置营收 → 校验 → R4 双口径规则 → 计算 → P0/P1/P2 诊断。"""
    profile = UserProfile.from_dict(req.profile) if req.profile else UserProfile()
    params = CostParams.from_dict(req.params) if req.params else CostParams()
    snapshot: Optional[SiteSnapshot] = (
        SiteSnapshot.from_dict(req.snapshot) if req.snapshot else None
    )
    reference_store: Optional[ReferenceStore] = (
        ReferenceStore.from_dict(req.reference_store) if req.reference_store else None
    )

    # 1) 成本参数来源标记 + 可选扩展（全部复用 flows 的复制式写入，不改入参）
    params.extras = {
        **dict(params.extras or {}),
        "defaults_used": not bool(req.defaults_confirmed),
    }
    params = flows.apply_franchise_claim(params, req.franchise_claim)
    params = flows.apply_channel_model(params, req.channel_model)
    params = flows.apply_seasonality(params, req.seasonality)
    params = flows.apply_contracts(params, req.lease_contract, req.franchise_contract)
    if req.field_audit:
        params = flows.apply_field_audit_to_params(params, req.field_audit)
        snapshot = flows.apply_field_audit_to_snapshot(snapshot, req.field_audit)

    # 2) 位置驱动营收（失败不静默吞错：结构化告警，后续仍按手工参数测算）
    warnings: list[str] = []
    est = None
    peer_pairs: list[tuple[Any, Any]] = []
    if isinstance(snapshot, SiteSnapshot):
        try:
            if req.use_peer:
                est, peer_pairs = flows.peer_batch_estimates(
                    snapshot, profile, params, reference_store
                )
                if est is None:
                    est = flows.estimate_revenue(snapshot, profile, params, reference_store)
            else:
                est = flows.estimate_revenue(snapshot, profile, params, reference_store)
        except RiaValidationError as exc:
            est = None
            peer_pairs = []
            warnings.append(f"营收预估失败：{exc}")
        except Exception as exc:  # 展示级兜底：保留确定性测算主流程
            est = None
            peer_pairs = []
            warnings.append(f"营收预估失败：{exc}")

    # 3) P1-1：把 estimate 解析出的双渠道参数同步给计算引擎（佣金/包材口径一致）
    if est is not None:
        params = flows.sync_channel_model(params, est)

    # 4) 参数校验（非法 → 422 中文报错）
    revenue_inputs = est.to_financial_inputs() if est is not None else None
    validated, error = flows.validate_cost_params(params, revenue_inputs=revenue_inputs)
    if error is not None:
        raise RiaValidationError(f"参数校验失败：{error}")
    params = validated if validated is not None else params
    params.extras = {
        **dict(params.extras or {}),
        "defaults_used": not bool(req.defaults_confirmed),
    }
    hints = flows.param_hints(params)

    # 5) R4 双口径：计算用不带 calc 的规则；展示/记录用带 calc 的规则（与报告一致）
    compute_outcome = flows.apply_rules(profile, params)
    effective_params = compute_outcome.params
    calc = compute(
        effective_params,
        profile,
        revenue_inputs=revenue_inputs,
        level="base",
    )
    display_outcome = flows.apply_rules_with_calc(profile, params, calc)

    # 6) P1/P2 衍生诊断（各自失败仅结构化为局部告警，不影响确定性测算）
    monte_carlo: Optional[dict[str, Any]] = None
    if req.include_monte_carlo:
        try:
            monte_carlo = flows.monte_carlo_for(profile, effective_params, calc, est)
        except Exception as exc:
            warnings.append(f"蒙特卡洛模拟失败（不影响确定性测算）：{exc}")

    lifecycle: Optional[dict[str, Any]] = None
    if req.include_lifecycle:
        try:
            lifecycle = flows.lifecycle_for(effective_params, calc, est, profile)
        except Exception as exc:
            warnings.append(f"租约/加盟合同生命周期模拟失败（不影响确定性测算）：{exc}")

    decision_support: Optional[dict[str, Any]] = None
    try:
        decision_support = flows.decision_support_for(
            profile,
            calc,
            est,
            snapshot if isinstance(snapshot, SiteSnapshot) else None,
            effective_params,
            unconfirmed_fields=list(req.pending_fields or []),
            monte_carlo=monte_carlo,
            lifecycle=(
                lifecycle
                if isinstance(lifecycle, dict) and lifecycle.get("enabled")
                else None
            ),
        )
    except Exception as exc:
        warnings.append(f"决策门禁/逆向底线计算失败（不影响确定性测算）：{exc}")

    cashflow_timeline: Optional[dict[str, Any]] = None
    extras = effective_params.extras if isinstance(effective_params.extras, Mapping) else {}
    season_cfg = extras.get("seasonality")
    if req.include_cashflow and isinstance(season_cfg, Mapping) and season_cfg.get("enabled"):
        try:
            cashflow_timeline = flows.cashflow_timeline_for(
                effective_params, calc, est, profile=profile
            )
        except Exception as exc:
            warnings.append(f"淡旺季现金流模拟失败（不影响确定性测算）：{exc}")

    peer_payload = [
        {
            "site": snap.site,
            "snapshot": snap,
            "revenue": pair_est,
            "calibration": pair_est.calibration,
        }
        for snap, pair_est in peer_pairs
    ]
    return api_plain(
        {
            "effective_params": effective_params,
            "revenue": est,
            "peer_pairs": peer_payload,
            "profile_rules": display_outcome,
            "calc": calc,
            "decision_support": decision_support,
            "monte_carlo": monte_carlo,
            "cashflow_timeline": cashflow_timeline,
            "lifecycle": lifecycle,
            "hints": hints,
            "warnings": warnings,
            "validation_error": None,
        }
    )


@router.post("/calc/screen")
def calc_screen(req: ScreenRequest) -> dict[str, Any]:
    """P2-1 多候选点位一键批量筛选（2–10 个；优先复用缓存快照，不重复调用）。

    实地踩点（``field_audit``）只属于当前点位：仅应用到 ``sites[0]`` 的快照，
    基础参数中的 ``field_audit`` 一律剥离，避免 A 点踩点数据污染 B/C 点。
    """
    profile = UserProfile.from_dict(req.profile) if req.profile else UserProfile()
    base_params = CostParams.from_dict(req.params) if req.params else CostParams()
    month = str(req.month or "").strip() or flows.default_month()
    mode = str(req.mode or "").strip().lower() or flows.default_provider_mode()
    reference_store: Optional[ReferenceStore] = (
        ReferenceStore.from_dict(req.reference_store) if req.reference_store else None
    )

    cache: dict[str, SiteSnapshot] = {}
    for key, raw in dict(req.snapshot_cache or {}).items():
        try:
            cache[str(key)] = (
                raw if isinstance(raw, SiteSnapshot) else SiteSnapshot.from_dict(raw)
            )
        except Exception as exc:
            raise RiaValidationError(f"缓存快照 {key} 无法解析：{exc}") from exc
    allow_mock_fetch = mode == "mock" or any(s.is_mock for s in cache.values())

    warnings: list[str] = []
    candidates: list[tuple[SiteSnapshot, CostParams]] = []
    for idx, raw_site in enumerate(req.sites or []):
        try:
            site = raw_site if isinstance(raw_site, SiteSpec) else SiteSpec.from_dict(raw_site)
        except Exception as exc:
            raise RiaValidationError(f"第 {idx + 1} 个候选点位无法解析：{exc}") from exc
        snap = cache.get(site.id)
        if snap is None:
            if not allow_mock_fetch:
                raise RiaValidationError(
                    f"候选点「{site.name or site.id}」尚无缓存快照：真实 MCP 模式下请先在"
                    "「点位与位置数据」查询并缓存，避免批量筛选重复消耗调用积分"
                )
            try:
                snap = flows.fetch_location_snapshot("mock", site, month)
            except Exception as exc:
                raise RiaValidationError(
                    f"获取示例快照失败（{site.name or site.id}）：{exc}"
                ) from exc
            cache[site.id] = snap
        if idx == 0 and req.field_audit:
            snap = flows.apply_field_audit_to_snapshot(snap, req.field_audit)
        par = flows.apply_field_audit_to_params(base_params, None)
        if site.type:
            par.store_type = site.type
        candidates.append((snap, par))

    result = flows.screen_sites(candidates, profile, reference_store=reference_store)
    return api_plain(
        {
            "ranking": result.get("site_ranking"),
            "evaluated_count": int(result.get("count") or len(candidates)),
            "warnings": warnings,
        }
    )


__all__ = ["router"]
