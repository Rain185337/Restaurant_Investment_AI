"""/api/v1/plans 与 /api/v1/versions：方案版本库、对比、回退与 P2-3 投后实绩。

所有持久化均通过 ``flows.plan_service()``（``PlanService``）编排，不直接 ``sqlite3.connect``，
不重写任何财务公式。状态机约定：
- 未确认（draft）版本调用 ``apply`` → ``409 ConfirmationRequiredError`` 中文拦截；
- 同月实绩默认拒绝重复录入（``replace=False``）→ ``409 DuplicateRecordError``；
- 回退 = 复制旧版本生成新版本（``parent_version_id`` 指向来源），永不删除/改写历史。
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter

from ria.api import deps
from ria.api.errors import ConfirmationRequiredError, DuplicateRecordError
from ria.api.schemas import (
    CompareVersionsRequest,
    RecordActualRequest,
    RollbackRequest,
    SaveVersionRequest,
    api_plain,
)
from ria.contracts import (
    Assumption,
    CalcResult,
    CostParams,
    PlanVersion,
    RevenueEstimate,
    RiaNotFoundError,
    RiaValidationError,
    SiteSnapshot,
    SiteSpec,
    UserProfile,
)
from ria.plans.service import PlanService
from ria.ui import display, flows

router = APIRouter(tags=["plans"])


# ---------------------------------------------------------------------------
# 序列化辅助
# ---------------------------------------------------------------------------


def _version_summary(version: PlanVersion) -> dict[str, Any]:
    """版本摘要（列表/谱系用，不含完整快照与测算明细，避免响应体过重）。"""
    calc = version.calc
    site = version.site
    badge = display.defaults_badge(version.params, version.calc)
    if calc is not None:
        summary = (
            f"初始投入 {display.fmt_money(calc.total_initial_investment)} / "
            f"月净利 {display.fmt_money(calc.monthly_net_profit)} / "
            f"回本 {display.fmt_months(calc.payback_months)}"
        )
    else:
        summary = "缺少测算结果"
    if badge:
        summary = f"{summary} ｜ {badge}"
    return {
        "version_id": version.version_id,
        "plan_id": version.plan_id,
        "version_no": version.version_no,
        "label": version.label,
        "display_name": version.display_name,
        "parent_version_id": version.parent_version_id,
        "status": version.status,
        "status_label": display.version_status_label(version.status),
        "created_at": version.created_at,
        "applied_at": version.applied_at,
        "notes": version.notes,
        "site": site.to_dict() if site is not None else None,
        "site_name": site.name if site is not None else "",
        "defaults_used": display.defaults_used_flag(version.params, version.calc),
        "defaults_badge": badge,
        "summary": summary,
        "initial_investment": (
            calc.total_initial_investment if calc is not None else None
        ),
        "monthly_net_profit": calc.monthly_net_profit if calc is not None else None,
        "payback_months": calc.payback_months if calc is not None else None,
    }


def _require_version(svc: PlanService, version_id: str) -> PlanVersion:
    version = svc.get_version(version_id)
    if version is None:
        raise RiaNotFoundError(f"版本不存在：{version_id}")
    return version


def _actuals_and_review(
    svc: PlanService,
    version: PlanVersion,
    *,
    confirmed_empirical: bool = False,
) -> tuple[list[dict[str, Any]], Optional[dict[str, Any]]]:
    """读取版本实绩 + 复盘（无实绩时 review 为 None）。"""
    actuals = svc.list_actuals(version_id=version.version_id)
    if not actuals:
        return actuals, None
    review = flows.actuals_review_for(
        version, actuals, confirmed_empirical=confirmed_empirical
    )
    return actuals, review


# ---------------------------------------------------------------------------
# 方案 / 版本列表与详情
# ---------------------------------------------------------------------------


@router.get("/plans")
def list_plans() -> dict[str, Any]:
    """方案列表 + 全部已保存版本（按方案创建顺序、版本号升序）。"""
    svc = deps.get_plan_service()
    plans: list[dict[str, Any]] = []
    all_versions: list[dict[str, Any]] = []
    for plan in svc.list_plans():
        plan_id = str(plan.get("plan_id") or "")
        plan_name = str(plan.get("name") or "")
        summaries = (
            [_version_summary(v) for v in svc.list_versions(plan_id)]
            if plan_id
            else []
        )
        item = dict(plan)
        item["latest_version_summary"] = summaries[-1] if summaries else None
        plans.append(item)
        for summary in summaries:
            all_versions.append(
                {"plan_id": plan_id, "plan_name": plan_name, "version": summary}
            )
    return api_plain({"plans": plans, "all_versions": all_versions})


@router.get("/plans/{plan_id}/versions")
def list_plan_versions(plan_id: str) -> dict[str, Any]:
    """某方案的版本列表（方案不存在 → 404）。"""
    svc = deps.get_plan_service()
    plan = svc.get_plan(plan_id)
    if plan is None:
        raise RiaNotFoundError(f"方案不存在：{plan_id}")
    versions = [_version_summary(v) for v in svc.list_versions(plan_id)]
    return api_plain({"plan": plan, "versions": versions})


@router.get("/versions/{version_id}")
def get_version(version_id: str) -> dict[str, Any]:
    """版本详情 + 父子链 + 投后实绩与复盘（默认 confirmed_empirical=False）。"""
    svc = deps.get_plan_service()
    version = _require_version(svc, version_id)
    chain = [_version_summary(v) for v in flows.parent_chain(svc, version)]
    actuals, review = _actuals_and_review(svc, version, confirmed_empirical=False)
    return api_plain(
        {
            "version": version,
            "parent_chain": chain,
            "actuals": actuals,
            "actuals_review": review,
        }
    )


# ---------------------------------------------------------------------------
# 保存 / 确认 / 应用 / 回退 / 对比
# ---------------------------------------------------------------------------


@router.post("/versions")
def save_version(req: SaveVersionRequest) -> dict[str, Any]:
    """保存新版本（必要时自动创建方案）；支持 ``confirmed`` 立即确认。"""
    svc = deps.get_plan_service()
    profile = UserProfile.from_dict(req.profile) if req.profile else None
    params = CostParams.from_dict(req.params) if req.params else None
    site = SiteSpec.from_dict(req.site) if req.site else None
    candidate_sites = [
        s if isinstance(s, SiteSpec) else SiteSpec.from_dict(s)
        for s in (req.candidate_sites or [])
    ]
    snapshot = SiteSnapshot.from_dict(req.snapshot) if req.snapshot else None
    revenue = RevenueEstimate.from_dict(req.revenue) if req.revenue else None
    calc = CalcResult.from_dict(req.calc) if req.calc else None
    assumptions = [
        a if isinstance(a, Assumption) else Assumption.from_dict(a)
        for a in (req.assumptions or [])
    ]
    plan_id, version = flows.save_version_from_state(
        svc,
        plan_id=req.plan_id or None,
        plan_name=req.plan_name or "未命名开店方案",
        label=req.label or "",
        profile=profile,
        params=params,
        site=site,
        candidate_sites=candidate_sites,
        snapshot=snapshot,
        revenue=revenue,
        calc=calc,
        assumptions=assumptions,
        confirmations=list(req.confirmations or []),
        confirmed=bool(req.confirmed),
        pending_fields=list(req.pending_fields or []),
        notes="由 Web 前端保存",
        site_ranking=req.site_ranking,
        actuals_review=req.actuals_review,
    )
    return api_plain({"plan_id": plan_id, "version": version})


@router.post("/versions/{version_id}/confirm")
def confirm_version(version_id: str) -> dict[str, Any]:
    """确认版本（draft → confirmed，写入确认审计）。"""
    svc = deps.get_plan_service()
    version = flows.confirm_version(svc, version_id)
    return api_plain({"version": version})


@router.post("/versions/{version_id}/apply")
def apply_version(version_id: str) -> dict[str, Any]:
    """应用版本；未确认版本 → ``409 CONFIRMATION_REQUIRED`` 中文拒绝提示。"""
    svc = deps.get_plan_service()
    version = _require_version(svc, version_id)
    if version.status not in ("confirmed", "applied"):
        raise ConfirmationRequiredError(
            f"版本 {version_id} 尚未确认（当前状态：{version.status}），请先确认版本后再应用",
            hint="请在版本历史中点击「确认该版本」，确认后再执行应用",
            field="status",
        )
    try:
        updated = flows.apply_version(svc, version_id)
    except RiaValidationError as exc:
        raise ConfirmationRequiredError(str(exc), hint="请先确认版本后再应用") from exc
    return api_plain({"version": updated})


@router.post("/versions/{version_id}/rollback")
def rollback_version(
    version_id: str, req: Optional[RollbackRequest] = None
) -> dict[str, Any]:
    """回退到历史版本：复制内容生成新版本（``parent_version_id`` 指向来源），历史全保留。

    ``label`` 作为回退原因写入新版本备注（新版本标签由服务层生成为「源版本（回退）」）。
    """
    svc = deps.get_plan_service()
    version = _require_version(svc, version_id)
    reason = str((req.label if req is not None else None) or "").strip() or "界面回退"
    new_version = flows.rollback_version(svc, version.plan_id, version_id, reason=reason)
    return api_plain({"version": new_version})


@router.post("/versions/compare")
def compare_versions(req: CompareVersionsRequest) -> dict[str, Any]:
    """对比 2–3 个已保存版本：返回 ComparisonResult（含 highlights/warnings）+ 并排表。"""
    svc = deps.get_plan_service()
    result = flows.compare_versions(svc, list(req.version_ids or []))
    headers, rows = display.comparison_table(result)
    return api_plain(
        {
            "comparison": result,
            "table": {"headers": headers, "rows": rows},
        }
    )


# ---------------------------------------------------------------------------
# P2-3 投后实绩
# ---------------------------------------------------------------------------


@router.get("/versions/{version_id}/actuals")
def list_actuals(version_id: str, confirmed_empirical: bool = False) -> dict[str, Any]:
    """列出该版本的投后实绩与复盘（默认经验贝叶斯 ``confirmed_empirical=False``）。"""
    svc = deps.get_plan_service()
    version = _require_version(svc, version_id)
    actuals, review = _actuals_and_review(
        svc, version, confirmed_empirical=bool(confirmed_empirical)
    )
    return api_plain({"actuals": actuals, "review": review})


@router.post("/versions/{version_id}/actuals")
def record_actual(version_id: str, req: RecordActualRequest) -> dict[str, Any]:
    """录入月度实绩；同月已存在且 ``replace=False`` → ``409 DUPLICATE_RECORD``。"""
    svc = deps.get_plan_service()
    version = _require_version(svc, version_id)
    month_key = str(req.month or "").strip()
    if not req.replace:
        existing = svc.list_actuals(version_id=version_id)
        duplicate = next(
            (r for r in existing if str(r.get("month")) == month_key), None
        )
        if duplicate is not None:
            raise DuplicateRecordError(
                f"该版本 {version_id} 在 {month_key} 已录入实绩（actual_id={duplicate.get('actual_id')}）；"
                "如需修改请先删除或显式传 replace=True 受控更新",
                hint="勾选「同月已有记录时覆盖更新（replace=True）」后再提交",
                field="month",
            )
    input_values = {
        "month": month_key,
        "operating_days": req.operating_days,
        "actual_daily_customers": req.actual_daily_customers,
        "actual_aov": req.actual_aov,
        "actual_monthly_revenue": req.actual_monthly_revenue,
        "actual_monthly_total_cost": req.actual_monthly_total_cost,
        "actual_monthly_net_profit": req.actual_monthly_net_profit,
        "actual_fixed_cost": req.actual_fixed_cost,
        "actual_material_cost": req.actual_material_cost,
        "actual_delivery_share": req.actual_delivery_share,
        "notes": str(req.notes or ""),
    }
    try:
        actual = flows.record_actual_for_version(
            svc,
            plan_id=version.plan_id,
            version_id=version_id,
            input_values=input_values,
            replace=bool(req.replace),
        )
    except RiaValidationError as exc:
        if "已录入实绩" in str(exc):
            raise DuplicateRecordError(
                str(exc), hint="如需覆盖同月实绩，请显式传 replace=True", field="month"
            ) from exc
        raise
    actuals = svc.list_actuals(version_id=version_id)
    review = flows.actuals_review_for(version, actuals, confirmed_empirical=False)
    return api_plain({"actual": actual, "actuals": actuals, "review": review})


@router.delete("/versions/{version_id}/actuals/{actual_id}")
def delete_actual(version_id: str, actual_id: str) -> dict[str, Any]:
    """删除该版本下的一条实绩记录。"""
    svc = deps.get_plan_service()
    version = _require_version(svc, version_id)
    existing = svc.list_actuals(version_id=version_id)
    if not any(str(r.get("actual_id")) == actual_id for r in existing):
        raise RiaNotFoundError(f"实绩记录不存在：{actual_id}")
    svc.delete_actual(actual_id)
    actuals, review = _actuals_and_review(svc, version, confirmed_empirical=False)
    return api_plain({"deleted": True, "actuals": actuals, "review": review})


@router.post("/versions/{version_id}/actuals/to-reference-store")
def actuals_to_reference_store(version_id: str) -> dict[str, Any]:
    """把该版本已录入实绩转为最高优先级参考店（ReferenceStore）。"""
    svc = deps.get_plan_service()
    version = _require_version(svc, version_id)
    actuals = svc.list_actuals(version_id=version_id)
    if not actuals:
        raise RiaValidationError(
            "该版本尚未录入投后实绩：请先录入至少一条月度实绩后再转为参考店"
        )
    review = flows.actuals_review_for(version, actuals, confirmed_empirical=False)
    reference_store = review.get("reference_store") if isinstance(review, dict) else None
    if not isinstance(reference_store, dict):
        raise RiaValidationError("无法生成参考店（需版本包含点位快照/有效客流指数与实绩）")
    return api_plain({"reference_store": reference_store})


__all__ = ["router"]
