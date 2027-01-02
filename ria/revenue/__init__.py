"""ria.revenue — 位置数据 → 经营假设（T3 负责；P0 决策链路升级）。

对外入口::

    from ria.revenue import estimate, estimate_batch
    est = estimate(snapshot, profile, params, reference_store=None)              # -> RevenueEstimate
    ests = estimate_batch([snap_mall, snap_community], profile, params)         # -> list[RevenueEstimate]
        # 多候选点同口径相对校准（peer_relative）；单点仍保持 uncalibrated 防呆底线

校准优先级（P0-1 / P1-3 六级）：reference_store > field_audit（实地踩点）>
category_benchmark > peer_relative > district_relative > uncalibrated。

P1 新增模块：``ria.revenue.channels``（双渠道 / 产能上限 / 季节系数）与
``ria.revenue.field_audit``（物业红线 / 微观曝光 / 客流漏斗与竞品对标校准）。
"""
from __future__ import annotations

from ria.revenue.model import estimate, estimate_batch

__all__ = ["estimate", "estimate_batch"]
