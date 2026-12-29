"""T3 位置 → 经营假设模型接口桩（由 T3 实现，签名冻结）。"""
from __future__ import annotations

from typing import Any, Mapping, Optional

from ria.contracts import (
    CostParams,
    ReferenceStore,
    RevenueEstimate,
    SiteSnapshot,
    UserProfile,
)


def estimate(
    snapshot: SiteSnapshot,
    profile: UserProfile,
    params: Optional[CostParams | Mapping[str, Any]] = None,
    reference_store: Optional[ReferenceStore | Mapping[str, Any]] = None,
) -> RevenueEstimate:
    """把点位快照映射为可解释的营收区间（详见 T3 任务卡）。

    - 优先参考店校准；否则 品类基准日客流区间 × 相对热度 × 竞争修正 × 可达修正
    - 所有输出为 RangeValue(low, base, high)，带 SourceRef / Assumption / warnings
    - 指数不得直接当人数；无基准时必须给出未校准警告
    """
    raise NotImplementedError("ria.revenue.model.estimate 由 T3 实现")
