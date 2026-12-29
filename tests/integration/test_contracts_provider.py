"""契约测试（一）：LocationProvider 协议与 SiteSnapshot / SiteSpec 规范结构。

覆盖：清单 16（MCP 接入契约）、17（候选点位）、18–21（客群/日型/竞争/可达数据契约）、23（来源与 mock 标识）。
全部离线：只使用 ``get_provider("mock", use_cache=False)``，不访问网络、不写 data/。
"""
from __future__ import annotations

import re

import pytest

from ria.contracts import (
    COMPETITION_KEYS,
    DEMOGRAPHIC_KEYS,
    STORE_TYPES,
    SiteSnapshot,
    SiteSpec,
    SourceRef,
    snapshot_competition_count,
    snapshot_competition_density,
    snapshot_day_traffic,
    snapshot_traffic_index,
    snapshot_walk_area_km2,
)
from ria.location import LocationProvider, get_provider

MONTH = "202609"
MONTH_RE = re.compile(r"^\d{6}$")
HOUR_RE = re.compile(r"^([0-9]|1[0-9]|2[0-3])$")


@pytest.fixture(scope="module")
def mock_provider():
    return get_provider("mock", use_cache=False)


@pytest.fixture(scope="module")
def mock_bundle(mock_provider):
    sites = mock_provider.resolve_sites("成都春熙路", city="成都")
    snapshots = [mock_provider.fetch_snapshot(site, MONTH) for site in sites]
    return {"sites": sites, "snapshots": snapshots}


def test_mock_provider_satisfies_location_provider_protocol(mock_provider):
    assert isinstance(mock_provider, LocationProvider)
    assert mock_provider.name == "mock"
    assert mock_provider.is_mock is True


def test_get_provider_mock_with_cache_wrapper_is_protocol_instance(tmp_path):
    provider = get_provider("mock", cache_path=tmp_path / "cache.json")
    assert isinstance(provider, LocationProvider)
    assert provider.is_mock is True


def test_resolve_sites_returns_site_specs(mock_bundle):
    sites = mock_bundle["sites"]
    assert len(sites) >= 2
    assert {site.id for site in sites} >= {"mock-mall-chunxi", "mock-community-jianshe"}
    assert {site.type for site in sites} == {"mall", "community"}

    for site in sites:
        assert isinstance(site, SiteSpec)
        assert site.is_mock is True
        assert site.name
        assert site.address
        assert site.city == "成都"
        assert site.type in STORE_TYPES
        assert site.month == MONTH and MONTH_RE.match(site.month)
        assert isinstance(site.source, SourceRef)
        assert site.source.is_mock is True
        assert site.lon_lat is not None
        assert 100 <= site.longitude <= 105 and 29 <= site.latitude <= 32


@pytest.mark.parametrize("snapshot_index", [0, 1])
def test_fetch_snapshot_returns_contract_snapshot(mock_bundle, snapshot_index):
    snapshot = mock_bundle["snapshots"][snapshot_index]
    assert isinstance(snapshot, SiteSnapshot)

    # ---- 月份 / mock 标识 ----
    assert snapshot.is_mock is True
    assert snapshot.site.is_mock is True
    assert snapshot.month == MONTH and MONTH_RE.match(snapshot.month)

    # ---- 客群画像规范键（全部 DEMOGRAPHIC_KEYS 齐全）----
    missing_demo = [key for key in DEMOGRAPHIC_KEYS if key not in snapshot.demographics]
    missing_visitor = [key for key in DEMOGRAPHIC_KEYS if key not in snapshot.visitor_profile]
    assert missing_demo == []
    assert missing_visitor == []

    # ---- 日型客流：工作日 / 周末 / 节假日三档均 > 0 ----
    for day_type in ("workday", "weekend", "holiday"):
        assert set(snapshot.daily_traffic) >= {"workday", "weekend", "holiday"}
        value = snapshot_day_traffic(snapshot, day_type)
        assert value is not None and value > 0

    # ---- 小时客流：键为 0–23 小时字符串，值 > 0 ----
    assert snapshot.hourly_traffic
    for key, value in snapshot.hourly_traffic.items():
        assert HOUR_RE.match(str(key)), f"小时键非法：{key!r}"
        assert isinstance(value, float) and value > 0

    # ---- 竞争供给：键必须是 COMPETITION_KEYS 的子集，且必需项齐全 ----
    assert set(snapshot.competition) <= set(COMPETITION_KEYS)
    assert {"radius_m", "count", "density_per_km2", "items", "items_truncated"} <= set(
        snapshot.competition
    )
    count = snapshot_competition_count(snapshot)
    density = snapshot_competition_density(snapshot)
    assert isinstance(count, int) and count >= 0
    assert density is not None and density > 0
    assert isinstance(snapshot.competition["items"], list)

    # ---- 可达圈：通过契约访问器可读取 ----
    walk_area = snapshot_walk_area_km2(snapshot, 15)
    assert walk_area is not None and walk_area > 0
    assert "walk" in snapshot.reach

    # ---- 来源：每条 SourceRef 均带 is_mock 且与快照一致 ----
    assert snapshot.sources
    for source in snapshot.sources:
        assert isinstance(source, SourceRef)
        assert source.is_mock is True
        assert source.kind == "mcp"
        if source.month is not None:
            assert MONTH_RE.match(source.month)

    # ---- 警告：mock 示例数据 + 指数不是人数/非实时口径 ----
    joined = "\n".join(snapshot.warnings)
    assert "示例数据（mock）" in joined
    assert "不是人数" in joined and "非实时" in joined

    # ---- 契约访问器可用且指数处于 T2 夹具真实量级（10^4 以上）----
    index = snapshot_traffic_index(snapshot)
    assert index is not None and index > 10000


def test_mock_snapshots_differ_between_mall_and_community(mock_bundle):
    by_type = {snap.site.type: snap for snap in mock_bundle["snapshots"]}
    assert set(by_type) == {"mall", "community"}
    mall, community = by_type["mall"], by_type["community"]

    assert mall.daily_traffic != community.daily_traffic
    assert snapshot_competition_count(mall) != snapshot_competition_count(community)
    assert snapshot_walk_area_km2(mall, 15) != snapshot_walk_area_km2(community, 15)
    assert mall.demographics["uv_index"] != community.demographics["uv_index"]
