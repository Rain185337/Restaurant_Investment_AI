"""ria.revenue — 位置数据 → 经营假设（T3 负责）。

对外入口::

    from ria.revenue import estimate
    est = estimate(snapshot, profile, params, reference_store=None)  # -> RevenueEstimate
"""
from __future__ import annotations

from ria.revenue.model import estimate

__all__ = ["estimate"]
