"""ria.location — 位置数据层（T2 负责）。

对外入口（签名冻结）::

    from ria.location import get_provider, LocationProvider
    provider = get_provider()                      # 依据 LOCATION_PROVIDER 环境变量（默认 mock）
    sites = provider.resolve_sites("成都春熙路", city="成都")   # -> list[SiteSpec]
    snapshot = provider.fetch_snapshot(sites[0], month="202609")  # -> SiteSnapshot

其余常用入口（可选）::

    from ria.location import (
        MockLocationProvider, McpLocationProvider, CachingLocationProvider,
        invalidate_cache, cache_quota_status,
        resolve_categories, validate_month, validate_radius_km,
    )

模块划分（详见 docs/notes/T2.md）：
    provider.py    两个 Provider + 3 组能力方法 + fetch_snapshot 编排 + get_provider
    validation.py  参数前置校验（半径 / 面积 / 月份 / 代码 / 时段 / 网格 / 200 条上限）
    codes.py       分类与品牌代码字典（config/location_codes.yaml）
    normalize.py   云睿 MCP 原始返回 → SiteSnapshot 规范键
    cache.py       缓存（(provider, tool, 规范化参数, month)）+ 调用计数 + 额度保护
    mcp_client.py  云睿 MCP JSON-RPC 客户端（Streamable HTTP）
    mcp_probe.py   只读探测脚本（仅 RIA_REAL_MCP=1 时执行）
    registry.py    能力 ↔ 工具映射；tool_registry.json
    fixtures/      内置示例夹具（商场 / 社区，全部为示例数据）
"""
from __future__ import annotations

from ria.location.cache import CachingLocationProvider, LocationStore
from ria.location.codes import (
    available_names,
    code_summary,
    describe_code,
    list_brands,
    list_categories,
    load_code_dictionary,
    resolve_code,
    resolve_codes,
)
from ria.location.provider import (
    BaseLocationProvider,
    LocationProvider,
    McpLocationProvider,
    MockLocationProvider,
    cache_quota_status,
    get_provider,
    invalidate_cache,
    site_geometry,
)
from ria.location.validation import (
    validate_codes,
    validate_day_type,
    validate_hours,
    validate_month,
    validate_profiles,
    validate_radius_km,
    validate_radius_m,
    validate_stats_type,
    validate_walk_minutes,
    validate_wkt,
)

#: 中文别名：把中文品类名解析为行业分类代码（读 config/location_codes.yaml）
resolve_categories = resolve_codes

__all__ = [
    # 冻结入口
    "LocationProvider",
    "MockLocationProvider",
    "McpLocationProvider",
    "get_provider",
    # 缓存 / 额度
    "CachingLocationProvider",
    "LocationStore",
    "invalidate_cache",
    "cache_quota_status",
    # 输入解析
    "resolve_code",
    "resolve_codes",
    "resolve_categories",
    "code_summary",
    "describe_code",
    "list_categories",
    "list_brands",
    "available_names",
    "load_code_dictionary",
    # 校验
    "validate_month",
    "validate_radius_km",
    "validate_radius_m",
    "validate_wkt",
    "validate_codes",
    "validate_hours",
    "validate_day_type",
    "validate_stats_type",
    "validate_profiles",
    "validate_walk_minutes",
    "site_geometry",
    "BaseLocationProvider",
]
