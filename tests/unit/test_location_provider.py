"""Provider 契约单测（mock 全离线）：结构完整、数值不同、参数校验、offline 降级。"""
from __future__ import annotations

import pytest

from ria.contracts import (
    COMPETITION_KEYS,
    DEMOGRAPHIC_KEYS,
    RiaUnavailableError,
    RiaValidationError,
    SiteSnapshot,
    SiteSpec,
    snapshot_competition_count,
    snapshot_competition_density,
    snapshot_day_traffic,
    snapshot_demographic,
    snapshot_traffic_index,
    snapshot_walk_area_km2,
)
from ria.location import (
    LocationProvider,
    McpLocationProvider,
    MockLocationProvider,
    cache_quota_status,
    get_provider,
    invalidate_cache,
)
from ria.location.cache import CachingLocationProvider, LocationStore
from ria.location.mcp_client import McpClient


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    import requests

    def _blocked(*args, **kwargs):  # pragma: no cover - 触发即失败
        raise AssertionError("单元测试禁止访问真实网络")

    monkeypatch.setattr(requests, "get", _blocked)
    monkeypatch.setattr(requests, "post", _blocked)


@pytest.fixture
def mock_provider() -> MockLocationProvider:
    return MockLocationProvider()


@pytest.fixture
def mall_site(mock_provider) -> SiteSpec:
    return mock_provider.resolve_sites("春熙路")[0]


@pytest.fixture
def community_site(mock_provider) -> SiteSpec:
    return mock_provider.resolve_sites("社区")[0]


# ---------------------------------------------------------------------------
# get_provider / 协议
# ---------------------------------------------------------------------------


def test_get_provider_defaults_to_mock(tmp_path, monkeypatch):
    monkeypatch.setenv("RIA_LOCATION_CACHE_PATH", str(tmp_path / "cache.json"))
    monkeypatch.delenv("LOCATION_PROVIDER", raising=False)
    provider = get_provider()
    assert provider.name == "mock"
    assert provider.is_mock is True
    assert isinstance(provider, LocationProvider)
    assert isinstance(provider.inner, MockLocationProvider)


def test_get_provider_respects_env(tmp_path, monkeypatch):
    monkeypatch.setenv("RIA_LOCATION_CACHE_PATH", str(tmp_path / "cache.json"))
    monkeypatch.setenv("LOCATION_PROVIDER", "mcp")
    provider = get_provider()
    assert provider.name == "mcp" and provider.is_mock is False
    assert isinstance(provider.inner, McpLocationProvider)


def test_get_provider_explicit_mode_and_unknown_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("RIA_LOCATION_CACHE_PATH", str(tmp_path / "cache.json"))
    assert get_provider("mock").is_mock is True
    assert get_provider("mcp").name == "mcp"
    with pytest.raises(RiaValidationError) as exc_info:
        get_provider("satellite")
    message = str(exc_info.value)
    assert "未知的位置数据模式" in message and "mock" in message


def test_get_provider_without_cache_returns_inner(tmp_path, monkeypatch):
    monkeypatch.setenv("RIA_LOCATION_CACHE_PATH", str(tmp_path / "cache.json"))
    provider = get_provider("mock", use_cache=False)
    assert isinstance(provider, MockLocationProvider)
    assert not isinstance(provider, CachingLocationProvider)


def test_cache_env_can_disable_wrapping(tmp_path, monkeypatch):
    monkeypatch.setenv("RIA_LOCATION_CACHE_PATH", str(tmp_path / "cache.json"))
    monkeypatch.setenv("RIA_LOCATION_CACHE", "0")
    provider = get_provider("mock")
    assert isinstance(provider, MockLocationProvider)


def test_mock_provider_is_protocol_instance(mock_provider):
    assert isinstance(mock_provider, LocationProvider)
    assert mock_provider.name == "mock" and mock_provider.is_mock is True


# ---------------------------------------------------------------------------
# resolve_sites（候选点）
# ---------------------------------------------------------------------------


def test_mock_resolve_sites_returns_builtin_candidates(mock_provider):
    sites = mock_provider.resolve_sites("")
    assert len(sites) == 2
    assert {s.type for s in sites} == {"mall", "community"}
    for spec in sites:
        assert isinstance(spec, SiteSpec)
        assert spec.is_mock is True
        assert spec.source is not None and spec.source.is_mock is True
        assert spec.longitude is not None and spec.latitude is not None
        assert spec.month == "202609"


def test_mock_resolve_sites_ranks_by_keyword(mock_provider):
    assert mock_provider.resolve_sites("成都商场")[0].type == "mall"
    assert mock_provider.resolve_sites("社区店", city="成都")[0].type == "community"
    assert mock_provider.resolve_sites("春熙路")[0].id == "mock-mall-chunxi"
    fallback = mock_provider.resolve_sites("北京")
    assert len(fallback) == 2
    assert all(s.extra.get("match") == "fallback" for s in fallback)


def test_site_spec_roundtrip(mall_site):
    data = mall_site.to_dict()
    again = SiteSpec.from_dict(data)
    assert again.to_dict() == data
    assert again.lon_lat == (104.0817, 30.657)


# ---------------------------------------------------------------------------
# fetch_snapshot（mock）
# ---------------------------------------------------------------------------


def test_mock_snapshot_structure_complete(mock_provider, mall_site, community_site):
    for site in (mall_site, community_site):
        snapshot = mock_provider.fetch_snapshot(site, "202609")
        assert isinstance(snapshot, SiteSnapshot)
        assert snapshot.is_mock is True
        assert snapshot.site.is_mock is True
        assert snapshot.month == "202609"

        for key in DEMOGRAPHIC_KEYS:
            assert key in snapshot.demographics, f"demographics 缺少 {key}"
            assert key in snapshot.visitor_profile, f"visitor_profile 缺少 {key}"
        for key in COMPETITION_KEYS:
            assert key in snapshot.competition, f"competition 缺少 {key}"

        assert set(snapshot.daily_traffic) == {"workday", "weekend", "holiday"}
        assert snapshot.hourly_traffic, "小时客流不能为空"
        assert all(str(int(h)) == h for h in snapshot.hourly_traffic)
        assert snapshot.reach["walk"], "步行可达圈不能为空"
        assert snapshot.reach["summary"]["walk_area_km2"] > 0

        assert len(snapshot.sources) >= 5
        for source in snapshot.sources:
            assert source.kind == "mcp"
            assert source.tool
            assert source.month in ("202609", None)
            assert source.is_mock is True
            assert source.retrieved_at
            assert isinstance(source.params, dict) and source.params

        assert snapshot.raw, "raw 必须保留原始响应（示例夹具）"
        joined = " ".join(snapshot.warnings)
        assert "不是人数" in joined
        assert "非实时" in joined
        assert "示例数据" in joined


def test_mock_snapshots_differ_between_mall_and_community(mock_provider, mall_site, community_site):
    mall = mock_provider.fetch_snapshot(mall_site, "202609")
    community = mock_provider.fetch_snapshot(community_site, "202609")

    assert mall.demographics["uv_index"] != community.demographics["uv_index"]
    assert mall.daily_traffic["weekend"] != community.daily_traffic["weekend"]
    assert mall.hourly_traffic["18"] != community.hourly_traffic["18"]
    assert mall.competition["count"] != community.competition["count"]
    assert mall.reach["walk"]["10"] != community.reach["walk"]["10"]
    assert mall.visitor_profile["uv_index"] != community.visitor_profile["uv_index"]
    # 商场店：指数更高、竞争更密集；社区店：可达面积更小
    assert mall.demographics["uv_index"] > community.demographics["uv_index"]
    assert mall.competition["density_per_km2"] > community.competition["density_per_km2"]
    assert mall.reach["walk"]["10"] > community.reach["walk"]["10"]


def test_mock_snapshot_works_with_contract_accessors(mock_provider, mall_site):
    snapshot = mock_provider.fetch_snapshot(mall_site, "202609")
    assert snapshot_traffic_index(snapshot) == pytest.approx(1301076.6667, rel=1e-6)  # (889707+1435011+1578512)/3
    assert snapshot_day_traffic(snapshot, "weekend") == 1435011.0
    assert snapshot_day_traffic(snapshot, "workday") == 889707.0
    assert snapshot_walk_area_km2(snapshot, 10) == pytest.approx(0.8185)
    assert snapshot_competition_count(snapshot) == 155
    assert snapshot_competition_density(snapshot) == pytest.approx(49.34)
    assert snapshot_demographic(snapshot, "stats_type") == "home"
    assert snapshot_demographic(snapshot, "uv_index") == 95757.0


def test_mock_snapshot_roundtrip(mock_provider, mall_site):
    snapshot = mock_provider.fetch_snapshot(mall_site, "202609")
    data = snapshot.to_dict()
    again = SiteSnapshot.from_dict(data)
    assert again.to_dict() == data
    assert again.month == "202609" and again.is_mock is True
    assert again.sources[0].tool == snapshot.sources[0].tool


def test_mock_snapshot_month_mismatch_adds_warning(mock_provider, mall_site):
    snapshot = mock_provider.fetch_snapshot(mall_site, "202608")
    assert snapshot.month == "202608"
    joined = " ".join(snapshot.warnings)
    assert "202609" in joined and "202608" in joined
    # 月度类来源带请求月份；可达圈不按月份统计，month 为 None
    assert all(s.month in ("202608", None) for s in snapshot.sources)
    assert any(s.month == "202608" for s in snapshot.sources)
    assert any(s.month is None for s in snapshot.sources)


def test_mock_snapshot_rejects_invalid_month(mock_provider, mall_site):
    with pytest.raises(RiaValidationError) as exc_info:
        mock_provider.fetch_snapshot(mall_site, "2026-09")
    assert "统计月份" in str(exc_info.value)


def test_mock_snapshot_accepts_site_without_fixture_id(mock_provider):
    custom = SiteSpec(id="user-site-1", name="用户手填点位", type="community", longitude=104.1, latitude=30.66, radius_m=800.0)
    snapshot = mock_provider.fetch_snapshot(custom, "202609")
    assert snapshot.is_mock is True
    assert snapshot.site.id == "user-site-1"
    assert snapshot.demographics["uv_index"] == 6343.0  # 按 type 回落社区夹具


def test_mock_snapshot_requires_geometry(mock_provider):
    incomplete = SiteSpec(id="no-geo", name="没坐标的点位", type="mall")
    with pytest.raises(RiaValidationError) as exc_info:
        mock_provider.fetch_snapshot(incomplete, "202609")
    message = str(exc_info.value)
    assert "经纬度" in message or "几何" in message


# ---------------------------------------------------------------------------
# 3 组能力（mock）
# ---------------------------------------------------------------------------


def test_mock_demographics_profile_respects_tgi_switch(mock_provider, mall_site):
    without_tgi = mock_provider.demographics_profile(mall_site, "202609", tgi=False)
    with_tgi = mock_provider.demographics_profile(mall_site, "202609", tgi=True)
    assert without_tgi.value["tgi"] == {}
    assert with_tgi.value["tgi"] == {"age:19-24": 1.1695, "age:40-44": 1.1203}
    assert with_tgi.sources[0].is_mock is True
    assert with_tgi.sources[0].params["tgi"] == "true"
    with pytest.raises(RiaValidationError):
        mock_provider.demographics_profile(mall_site, "202609", stats_type="alien")
    with pytest.raises(RiaValidationError):
        mock_provider.demographics_profile(mall_site, "202609", profiles=[])


def test_mock_traffic_daily_day_types(mock_provider, mall_site):
    weekend = mock_provider.traffic_daily(mall_site, "202609", day_type="weekend")
    weekday = mock_provider.traffic_daily(mall_site, "202609", day_type="weekday")
    allday = mock_provider.traffic_daily(mall_site, "202609", day_type="allday")
    assert weekend.value["uv_index"] == 1435011.0
    assert weekday.value["uv_index"] == 889707.0
    assert allday.value["uv_index"] == pytest.approx(1301076.67, rel=1e-4)
    assert weekend.value["age_distribution"], "周末口径应带年龄画像"
    assert weekday.value["age_distribution"] == {}
    assert weekend.value["stats_type"] == "visit"
    with pytest.raises(RiaValidationError) as exc_info:
        mock_provider.traffic_daily(mall_site, "202609", day_type="workday")
    assert "日期类型" in str(exc_info.value)


def test_mock_traffic_hourly_filters_requested_hours(mock_provider, mall_site):
    result = mock_provider.traffic_hourly(mall_site, "202609", hours=[17, 18])
    assert result.value == {"17": 161880.0, "18": 156965.0}
    partial = mock_provider.traffic_hourly(mall_site, "202609", hours=[17, 20])
    assert partial.value == {"17": 161880.0}
    assert any("缺少小时" in w and "20" in w for w in partial.warnings)
    with pytest.raises(RiaValidationError) as exc_info:
        mock_provider.traffic_hourly(mall_site, "202609", hours=[25])
    assert "查询时段" in str(exc_info.value)
    with pytest.raises(RiaValidationError):
        mock_provider.traffic_hourly(mall_site, "202609", hours=[])


def test_mock_competition_detail_switch_and_code_validation(mock_provider, mall_site):
    count_only = mock_provider.competition(mall_site, "202609", code="050300")
    assert count_only.value["items"] == []
    assert count_only.value["items_truncated"] is False
    assert count_only.value["count"] == 155
    assert any("poiDetail=false" in w for w in count_only.warnings)

    with_detail = mock_provider.competition(mall_site, "202609", code="050300", with_detail=True)
    assert len(with_detail.value["items"]) == 3
    assert with_detail.value["items_truncated"] is True
    assert len(with_detail.sources) == 2

    other_code = mock_provider.competition(mall_site, "202609", code="050100")
    assert other_code.value["category_code"] == "050100"
    assert any("050100" in w for w in other_code.warnings)

    with pytest.raises(RiaValidationError):
        mock_provider.competition(mall_site, "202609", code="abc")
    with pytest.raises(RiaValidationError):
        mock_provider.competition(mall_site, "202609", code="")
    with pytest.raises(RiaValidationError):
        mock_provider.competition(mall_site, "202609", radius_m=5000)


def test_mock_reach_walk_and_fallback(mock_provider, mall_site, community_site):
    mall = mock_provider.reach(mall_site, minutes=10, mode="walk")
    assert mall.value["area_km2"] == pytest.approx(0.8185)
    fallback = mock_provider.reach(mall_site, minutes=15, mode="walk")
    assert fallback.value["area_km2"] == pytest.approx(0.8185)
    assert fallback.value["minutes"] == 10
    assert any("档位" in w for w in fallback.warnings)

    community_15 = mock_provider.reach(community_site, minutes=15, mode="walk")
    assert community_15.value["area_km2"] == pytest.approx(1.35)
    bike = mock_provider.reach(mall_site, minutes=10, mode="bike")
    assert bike.value["area_km2"] == pytest.approx(6.74)
    assert bike.sources[0].tool == "amap_gapi_site_reachable_drive_ride"

    with pytest.raises(RiaValidationError):
        mock_provider.reach(mall_site, minutes=45, mode="walk")
    with pytest.raises(RiaValidationError):
        mock_provider.reach(mall_site, minutes=10, mode="rocket")


# ---------------------------------------------------------------------------
# 入口辅助：缓存失效 / 额度查询
# ---------------------------------------------------------------------------


def test_invalidate_cache_and_quota_status_helpers(tmp_path, monkeypatch):
    monkeypatch.setenv("RIA_LOCATION_CACHE_PATH", str(tmp_path / "cache.json"))
    provider = get_provider("mock")
    site = provider.resolve_sites("春熙路")[0]
    provider.fetch_snapshot(site, "202609")
    status = cache_quota_status()
    assert status["entries"] >= 1
    assert status["used_calls"] == 0  # mock 不消耗额度
    removed = invalidate_cache(provider="mock", tool="fetch_snapshot", month="202609")
    assert removed == 1
    assert cache_quota_status()["entries"] < status["entries"]


# ---------------------------------------------------------------------------
# McpLocationProvider 离线降级（不联网）
# ---------------------------------------------------------------------------


def test_mcp_provider_without_credentials_raises_chinese_error(monkeypatch):
    monkeypatch.delenv("RIA_REAL_MCP", raising=False)
    client = McpClient(url="", token="")
    provider = McpLocationProvider(client=client)
    assert client.is_configured is False
    site = MockLocationProvider().resolve_sites("春熙路")[0]
    with pytest.raises(RiaUnavailableError) as exc_info:
        provider.fetch_snapshot(site, "202609")
    message = str(exc_info.value)
    assert "AMAP_MCP_URL" in message and "mock" in message
    with pytest.raises(RiaUnavailableError):
        provider.resolve_sites("春熙路")


def test_mcp_provider_blocked_by_real_mcp_switch(monkeypatch):
    monkeypatch.setenv("RIA_REAL_MCP", "0")
    client = McpClient(url="https://mcp.example.invalid/mcp", token="dummy", transport=lambda payload: {})
    provider = McpLocationProvider(client=client)
    site = MockLocationProvider().resolve_sites("春熙路")[0]
    with pytest.raises(RiaUnavailableError) as exc_info:
        provider.fetch_snapshot(site, "202609")
    message = str(exc_info.value)
    assert "RIA_REAL_MCP" in message and "关闭" in message
    # 确认被开关拦截时没有发出任何请求
    assert client.call_count == 0


def test_mcp_provider_empty_query_rejected_before_network(monkeypatch):
    monkeypatch.delenv("RIA_REAL_MCP", raising=False)
    client = McpClient(url="https://mcp.example.invalid/mcp", token="dummy", transport=lambda payload: {})
    provider = McpLocationProvider(client=client)
    with pytest.raises(RiaValidationError) as exc_info:
        provider.resolve_sites("   ")
    assert "地标" in str(exc_info.value) or "商圈" in str(exc_info.value)
    assert client.call_count == 0


def test_mcp_provider_blocked_in_pytest_without_explicit_switch(monkeypatch):
    monkeypatch.delenv("RIA_REAL_MCP", raising=False)
    client = McpClient(url="https://mcp.example.invalid/mcp", token="dummy")  # 未注入离线 transport
    provider = McpLocationProvider(client=client)
    site = MockLocationProvider().resolve_sites("春熙路")[0]
    with pytest.raises(RiaUnavailableError) as exc_info:
        provider.fetch_snapshot(site, "202609")
    message = str(exc_info.value)
    assert "pytest" in message and "RIA_REAL_MCP" in message
    assert client.call_count == 0  # 兜底拦截：一次请求都没发


def test_store_used_by_caching_provider_is_injectable(tmp_path):
    store = LocationStore(path=tmp_path / "cache.json")
    provider = CachingLocationProvider(MockLocationProvider(), store)
    snapshot = provider.fetch_snapshot(provider.resolve_sites("商场")[0], "202609")
    assert snapshot.is_mock is True
    assert store.quota_status()["entries"] >= 1
