"""T6 风险规则接口桩（由 T6 实现，签名冻结）。"""
from __future__ import annotations

from typing import Any, Mapping, Optional

from ria.contracts import (
    CalcResult,
    CostParams,
    RiskItem,
    SiteSnapshot,
    UserProfile,
)


def evaluate_risks(
    profile: UserProfile,
    calc: CalcResult,
    revenue: Optional[Any] = None,
    snapshot: Optional[SiteSnapshot] = None,
    params: Optional[CostParams | Mapping[str, Any]] = None,
    *,
    unconfirmed_fields: Optional[list[str]] = None,
) -> list[RiskItem]:
    """按风险规则库评估风险，返回 RiskItem 列表（code/severity/evidence/message/suggestion）。"""
    raise NotImplementedError("ria.report.risks.evaluate_risks 由 T6 实现")
