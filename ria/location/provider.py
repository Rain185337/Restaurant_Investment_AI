"""T2 位置 Provider 接口桩（由 T2 实现，签名冻结）。"""
from __future__ import annotations

import os
from typing import Optional, Protocol, runtime_checkable

from ria.contracts import SiteSnapshot, SiteSpec


@runtime_checkable
class LocationProvider(Protocol):
    """位置数据提供方统一协议：页面与上层只依赖本协议。"""

    name: str
    is_mock: bool

    def resolve_sites(self, query: str, city: Optional[str] = None) -> list[SiteSpec]:
        """把地址/商圈/候选点描述解析为候选点位列表。"""
        ...

    def fetch_snapshot(self, site: SiteSpec, month: str) -> SiteSnapshot:
        """取点位月级快照（客群/日型客流/小时客流/竞争/可达圈）。"""
        ...


class MockLocationProvider:
    """离线样例数据 Provider（默认，不访问网络）。由 T2 实现。"""

    name = "mock"
    is_mock = True

    def __init__(self, *args, **kwargs) -> None:  # pragma: no cover - 桩
        pass

    def resolve_sites(self, query: str, city: Optional[str] = None) -> list[SiteSpec]:
        raise NotImplementedError("MockLocationProvider.resolve_sites 由 T2 实现")

    def fetch_snapshot(self, site: SiteSpec, month: str) -> SiteSnapshot:
        raise NotImplementedError("MockLocationProvider.fetch_snapshot 由 T2 实现")


class McpLocationProvider:
    """真实云睿 MCP Provider。由 T2 实现。"""

    name = "mcp"
    is_mock = False

    def __init__(self, *args, **kwargs) -> None:  # pragma: no cover - 桩
        pass

    def resolve_sites(self, query: str, city: Optional[str] = None) -> list[SiteSpec]:
        raise NotImplementedError("McpLocationProvider.resolve_sites 由 T2 实现")

    def fetch_snapshot(self, site: SiteSpec, month: str) -> SiteSnapshot:
        raise NotImplementedError("McpLocationProvider.fetch_snapshot 由 T2 实现")


def get_provider(mode: Optional[str] = None) -> LocationProvider:
    """按 mode 或环境变量 LOCATION_PROVIDER 返回 Provider（mock 为默认）。"""
    resolved = (mode or os.getenv("LOCATION_PROVIDER") or "mock").strip().lower()
    if resolved in ("mock", "sample", "样例"):
        return MockLocationProvider()
    if resolved in ("mcp", "real", "live"):
        return McpLocationProvider()
    raise ValueError(f"未知的位置数据模式：{resolved!r}（可选 mock / mcp）")
