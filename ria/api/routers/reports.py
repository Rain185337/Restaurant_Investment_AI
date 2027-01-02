"""/api/v1/reports：中文投资分析报告构建与 Markdown 下载。

报告数字全部取自版本/当前测算快照（``flows.build_report_for_version`` → ``ria.report.builder``），
不重新计算财务公式；保留 mock / 校准 / 示例默认值标注与免责声明。
下载响应使用 RFC 5987 中文文件名（``Content-Disposition: attachment; filename*=UTF-8''...``）。
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Mapping, Optional
from urllib.parse import quote

from fastapi import APIRouter, Response

from ria.api import deps
from ria.api.schemas import ReportBuildRequest, ReportDownloadRequest, api_plain
from ria.contracts import (
    Assumption,
    CalcResult,
    ComparisonResult,
    CostParams,
    RevenueEstimate,
    RiaNotFoundError,
    RiaValidationError,
    SiteSnapshot,
    SiteSpec,
    UserProfile,
)
from ria.ui import display, flows

router = APIRouter(tags=["reports"])


def _report_payload(req: ReportBuildRequest | ReportDownloadRequest) -> dict[str, Any]:
    """按 ``version_id`` 或 ``current_payload`` 生成报告与下载元数据。"""
    svc = deps.get_plan_service()
    comparisons: Optional[ComparisonResult] = None
    if req.include_compare and req.comparison:
        comparisons = ComparisonResult.from_dict(req.comparison)

    site_ranking: Optional[Mapping[str, Any]] = None
    actuals_review: Optional[Mapping[str, Any]] = None

    if req.version_id:
        version = svc.get_version(req.version_id)
        if version is None:
            raise RiaNotFoundError(f"版本不存在：{req.version_id}")
        actuals = svc.list_actuals(version_id=req.version_id)
        if actuals:
            actuals_review = flows.actuals_review_for(
                version, actuals, confirmed_empirical=bool(req.confirmed_empirical)
            )
        site_ranking = req.site_ranking
    else:
        payload = dict(req.current_payload or {})
        calc = CalcResult.from_dict(payload["calc"]) if payload.get("calc") else None
        if calc is None:
            raise RiaValidationError(
                "当前没有可生成报告的测算结果：请先在「测算与方案对比」完成测算，或选择已保存版本"
            )
        raw_review = payload.get("actuals_review")
        payload_review = raw_review if isinstance(raw_review, Mapping) else None
        raw_ranking = payload.get("site_ranking")
        payload_ranking = raw_ranking if isinstance(raw_ranking, Mapping) else None
        version = flows.build_current_version(
            profile=(
                UserProfile.from_dict(payload["profile"])
                if payload.get("profile")
                else None
            ),
            params=(
                CostParams.from_dict(payload["params"]) if payload.get("params") else None
            ),
            site=SiteSpec.from_dict(payload["site"]) if payload.get("site") else None,
            candidate_sites=[
                s if isinstance(s, SiteSpec) else SiteSpec.from_dict(s)
                for s in (payload.get("candidate_sites") or [])
            ],
            snapshot=(
                SiteSnapshot.from_dict(payload["snapshot"])
                if payload.get("snapshot")
                else None
            ),
            revenue=(
                RevenueEstimate.from_dict(payload["revenue"])
                if payload.get("revenue")
                else None
            ),
            calc=calc,
            assumptions=[
                a if isinstance(a, Assumption) else Assumption.from_dict(a)
                for a in (payload.get("assumptions") or [])
            ],
            confirmations=list(payload.get("confirmations") or []),
            pending_fields=list(payload.get("pending_fields") or []),
            plan_id=payload.get("plan_id") or None,
            label=str(payload.get("label") or "当前测算（未保存）"),
            site_ranking=payload_ranking,
            actuals_review=payload_review,
        )
        actuals_review = payload_review
        site_ranking = req.site_ranking or payload_ranking

    report = flows.build_report_for_version(
        version,
        comparisons=comparisons,
        site_ranking=site_ranking,
        actuals_review=actuals_review,
    )
    site_name = version.site.name if version.site is not None else None
    filename, markdown = display.report_download_payload(report, site_name=site_name)
    return {
        "report": report,
        "filename": filename,
        "markdown": markdown,
        "source_label": version.label or version.display_name or "当前测算",
        "calibration": (
            version.revenue.calibration if version.revenue is not None else ""
        ),
        "defaults_used": display.defaults_used_flag(version.params, version.calc),
        "key_metrics_rows": display.key_metrics_rows(report),
    }


def _content_disposition(filename: str) -> str:
    """RFC 5987：中文文件名用 ``filename*=UTF-8''<percent-encoded>``（附 ASCII 兜底）。"""
    safe = re.sub(r'[\r\n"\\]+', "", str(filename or "")).strip() or "report.md"
    encoded = quote(safe, safe="")
    return f"attachment; filename=\"report.md\"; filename*=UTF-8''{encoded}"


@router.post("/reports/build")
def build_report(req: ReportBuildRequest) -> dict[str, Any]:
    """构建中文投资分析报告（支持已保存版本或当前未保存测算）。"""
    return api_plain(_report_payload(req))


@router.post("/reports/download")
def download_report(req: ReportDownloadRequest) -> Response:
    """下载 Markdown 报告（``text/markdown; charset=utf-8`` + RFC 5987 中文文件名）。

    请求可直接传 ``{ filename, markdown }``，也可与 ``/reports/build`` 同参数由后端重新生成。
    """
    if req.markdown:
        markdown = str(req.markdown)
        filename = str(req.filename or "").strip() or (
            f"开店投资分析报告_{date.today().isoformat()}.md"
        )
    else:
        payload = _report_payload(req)
        markdown = str(payload["markdown"])
        filename = str(req.filename or "").strip() or str(payload["filename"])
    return Response(
        content=markdown,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": _content_disposition(filename)},
    )


__all__ = ["router"]
