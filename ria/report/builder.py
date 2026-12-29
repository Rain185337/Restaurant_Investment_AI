"""T6 报告构建接口桩（由 T6 实现，签名冻结）。"""
from __future__ import annotations

from typing import Any, Optional

from ria.contracts import (
    CalcResult,
    ComparisonResult,
    PlanVersion,
    ReportData,
    RevenueEstimate,
)


def build_report(
    version: Optional[PlanVersion | Any],
    calc: CalcResult,
    revenue: Optional[RevenueEstimate] = None,
    comparisons: Optional[ComparisonResult | Any] = None,
) -> ReportData:
    """生成完整中文报告（含来源/假设附录、风险清单、免责声明、markdown 全文）。"""
    raise NotImplementedError("ria.report.builder.build_report 由 T6 实现")


def to_markdown(report: ReportData) -> str:
    """把 ReportData 渲染为中文 Markdown 文本（build_report 应已填 report.markdown）。"""
    raise NotImplementedError("ria.report.builder.to_markdown 由 T6 实现")
