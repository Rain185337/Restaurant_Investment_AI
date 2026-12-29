"""ria.location — 位置数据层（T2 负责）。

对外入口（签名冻结，实现由 T2 完成）::

    from ria.location import get_provider, LocationProvider
    provider = get_provider()                      # 依据 LOCATION_PROVIDER 环境变量（默认 mock）
    sites = provider.resolve_sites("成都春熙路", city="成都")   # -> list[SiteSpec]
    snapshot = provider.fetch_snapshot(sites[0], month="202609")  # -> SiteSnapshot
"""
from __future__ import annotations

from ria.location.provider import (
    LocationProvider,
    McpLocationProvider,
    MockLocationProvider,
    get_provider,
)

__all__ = [
    "LocationProvider",
    "MockLocationProvider",
    "McpLocationProvider",
    "get_provider",
]
