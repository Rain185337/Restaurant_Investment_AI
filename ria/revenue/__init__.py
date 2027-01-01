"""ria.revenue — 位置数据 → 经营假设（T3 负责；P0 决策链路升级）。

对外入口::

    from ria.revenue import estimate, estimate_batch
    est = estimate(snapshot, profile, params, reference_store=None)              # -> RevenueEstimate
    ests = estimate_batch([snap_mall, snap_community], profile, params)         # -> list[RevenueEstimate]
        # 多候选点同口径相对校准（peer_relative）；单点仍保持 uncalibrated 防呆底线

校准优先级（P0-1）：reference_store > category_benchmark > peer_relative > district_relative > uncalibrated。
"""
from __future__ import annotations

from ria.revenue.model import estimate, estimate_batch

__all__ = ["estimate", "estimate_batch"]
