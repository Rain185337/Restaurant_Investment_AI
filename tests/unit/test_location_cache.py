"""缓存与额度保护单测（全部离线；用计数 Fake Provider 验证「缓存命中不再调用底层」）。"""
from __future__ import annotations

from collections import Counter
from typing import Any, Optional

import pytest

from ria.contracts import RiaUnavailableError, SiteSnapshot, SiteSpec, SourceRef
from ria.location import MockLocationProvider
from ria.location.cache import (
    CachingLocationProvider,
    LocationStore,
    cache_key,
    canonical_params,
    site_cache_params,
)
from ria.location.results import CapabilityResult
from tests.fixtures.samples import sample_site_spec_mall


class CountingProvider:
    """计数 Fake Provider：所有能力都只做最小返回，用于观察底层被调用次数。"""

    name = "fake"
    is_mock = False

    def __init__(self) -> None:
        self.calls: Counter[str] = Counter()
        self.last_charge_cnt: Optional[float] = 1.5

    def resolve_sites(self, query: str, city: Optional[str] = None) -> list[SiteSpec]:
        self.calls["resolve_sites"] += 1
        spec = sample_site_spec_mall()
        spec.is_mock = False
        spec.name = f"{query or 'q'}-候选点"
        return [spec]

    def fetch_snapshot(self, site: SiteSpec, month: str) -> SiteSnapshot:
        self.calls["fetch_snapshot"] += 1
        return SiteSnapshot(
            site=site,
            demographics={"uv_index": 100.0 + self.calls["fetch_snapshot"], "stats_type": "home"},
            daily_traffic={"workday": 10.0, "weekend": 20.0, "holiday": 30.0},
            hourly_traffic={"18": 50.0},
            competition={"count": 7, "radius_m": 1000.0, "density_per_km2": 2.23},
            reach={"walk": {"10": 0.8}, "summary": {"walk_area_km2": 0.8, "walk_minutes": 10}},
            sources=[SourceRef.mcp("fake.fetch_snapshot", month=month, params={"site": site.id})],
            raw={"call": self.calls["fetch_snapshot"]},
            is_mock=False,
            month=month,
            warnings=["假数据"],
        )

    def demographics_profile(self, site: SiteSpec, month: str, **kwargs: Any) -> CapabilityResult:
        self.calls["demographics_profile"] += 1
        return CapabilityResult(
            value={"uv_index": 1.0, "stats_type": kwargs.get("stats_type", "home")},
            sources=[SourceRef.mcp("fake.demographics", month=month)],
            raw={"call": self.calls["demographics_profile"]},
            warnings=[],
            charge_cnt=1.25,
        )

    def traffic_daily(self, site: SiteSpec, month: str, **kwargs: Any) -> CapabilityResult:
        self.calls["traffic_daily"] += 1
        return CapabilityResult(value={"uv_index": 5.0}, sources=[], raw={}, charge_cnt=0.5)

    def traffic_hourly(self, site: SiteSpec, month: str, **kwargs: Any) -> CapabilityResult:
        self.calls["traffic_hourly"] += 1
        return CapabilityResult(value={"17": 1.0, "18": 2.0}, sources=[], raw={}, charge_cnt=0.5)

    def competition(self, site: SiteSpec, month: str, **kwargs: Any) -> CapabilityResult:
        self.calls["competition"] += 1
        return CapabilityResult(value={"count": 1}, sources=[], raw={}, charge_cnt=0.5)

    def reach(self, site: SiteSpec, **kwargs: Any) -> CapabilityResult:
        self.calls["reach"] += 1
        return CapabilityResult(value={"minutes": 10, "area_km2": 1.0}, sources=[], raw={}, charge_cnt=0.5)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    import requests

    def _blocked(*args, **kwargs):  # pragma: no cover - 触发即失败
        raise AssertionError("单元测试禁止访问真实网络")

    monkeypatch.setattr(requests, "get", _blocked)
    monkeypatch.setattr(requests, "post", _blocked)


@pytest.fixture
def site() -> SiteSpec:
    return sample_site_spec_mall()


# ---------------------------------------------------------------------------
# 键规范化
# ---------------------------------------------------------------------------


def test_canonical_params_normalizes_numbers_and_drops_empty():
    params = canonical_params({"radius_m": 1000.0, "lon": 104.081712345, "empty": None, "blank": "", "flag": False})
    assert params == {"flag": False, "lon": 104.081712, "radius_m": 1000}


def test_cache_key_depends_on_provider_tool_params_month():
    base = cache_key("mock", "fetch_snapshot", {"site_id": "a", "radius_m": 1000.0}, "202609")
    assert base == cache_key("mock", "fetch_snapshot", {"radius_m": 1000, "site_id": "a"}, "202609")
    assert base != cache_key("mcp", "fetch_snapshot", {"site_id": "a", "radius_m": 1000}, "202609")
    assert base != cache_key("mock", "demographics_profile", {"site_id": "a", "radius_m": 1000}, "202609")
    assert base != cache_key("mock", "fetch_snapshot", {"site_id": "a", "radius_m": 1000}, "202608")
    assert base != cache_key("mock", "fetch_snapshot", {"site_id": "a", "radius_m": 800}, "202609")


def test_site_cache_params_reflects_geometry(site):
    params = site_cache_params(site)
    assert params["site_id"] == "mock-mall-chunxi"
    assert params["radius_m"] == 1000
    bigger = SiteSpec.from_dict(site.to_dict())
    bigger.radius_m = 1500.0
    assert site_cache_params(bigger)["radius_m"] == 1500


# ---------------------------------------------------------------------------
# Store：读写 / TTL / 手动失效 / 持久化
# ---------------------------------------------------------------------------


def test_store_set_get_and_persist(tmp_path):
    path = tmp_path / "cache.json"
    store = LocationStore(path=path)
    params = {"site_id": "s1", "radius_m": 1000}
    assert store.get("fake", "fetch_snapshot", params, "202609") is None
    store.set("fake", "fetch_snapshot", params, "202609", {"value": 1})
    store.save()

    hit = store.get("fake", "fetch_snapshot", params, "202609")
    assert hit is not None and hit["data"] == {"value": 1}
    assert path.exists()

    reloaded = LocationStore(path=path)
    assert reloaded.get("fake", "fetch_snapshot", params, "202609")["data"] == {"value": 1}


def test_store_ttl_expiry_with_injected_clock(tmp_path):
    now = {"value": 1000.0}
    store = LocationStore(path=tmp_path / "cache.json", ttl_hours=1, clock=lambda: now["value"])
    params = {"site_id": "s1"}
    store.set("fake", "fetch_snapshot", params, "202609", {"value": 1})
    assert store.get("fake", "fetch_snapshot", params, "202609") is not None
    now["value"] += 3600 + 1  # 超过 1 小时 TTL
    assert store.get("fake", "fetch_snapshot", params, "202609") is None
    assert store.quota_status()["cache"]["invalidated"] >= 1


def test_store_manual_invalidate_by_provider_tool_month(tmp_path):
    store = LocationStore(path=tmp_path / "cache.json")
    store.set("fake", "fetch_snapshot", {"site_id": "s1"}, "202609", {"v": 1})
    store.set("fake", "fetch_snapshot", {"site_id": "s1"}, "202608", {"v": 2})
    store.set("mock", "fetch_snapshot", {"site_id": "s2"}, "202609", {"v": 3})
    assert store.invalidate(provider="fake", month="202608") == 1
    assert store.invalidate(tool="fetch_snapshot") == 2
    assert store.invalidate() == 0
    store.set("fake", "fetch_snapshot", {"site_id": "s3"}, "202609", {"v": 4})
    assert store.invalidate() == 1
    assert store.entries == {}


# ---------------------------------------------------------------------------
# 额度保护
# ---------------------------------------------------------------------------


def test_quota_guard_raises_chinese_error_on_max_calls(tmp_path):
    store = LocationStore(path=tmp_path / "cache.json", max_calls=2, max_credits=1000)
    store.check_quota("t1")
    store.record_call("fake", "t1", credits=0.5)
    store.check_quota("t2")
    store.record_call("fake", "t2", credits=0.5)
    with pytest.raises(RiaUnavailableError) as exc_info:
        store.check_quota("t3")
    message = str(exc_info.value)
    assert any("\u4e00" <= ch <= "\u9fff" for ch in message)
    assert "额度保护" in message and "最大调用次数" in message and "mock" in message
    status = store.quota_status()
    assert status["used_calls"] == 2 and status["remaining_calls"] == 0
    assert status["used_credits"] == 1.0
    assert status["by_provider"]["fake"]["calls"] == 2
    assert status["by_tool"]["t1"]["calls"] == 1


def test_quota_guard_raises_on_credit_limit(tmp_path):
    store = LocationStore(path=tmp_path / "cache.json", max_calls=100, max_credits=3.0, credit_estimate=2.5)
    store.record_call("fake", "t1", credits=2.5)  # 余 0.5 < 2.5
    with pytest.raises(RiaUnavailableError) as exc_info:
        store.check_quota("t2")
    message = str(exc_info.value)
    assert "积分额度保护" in message
    assert "RIA_LOCATION_MAX_CREDITS" in message


def test_quota_status_reports_estimates(tmp_path):
    store = LocationStore(path=tmp_path / "cache.json", max_calls=10, max_credits=20.0, credit_estimate=2.5)
    status = store.quota_status()
    assert status["estimated_remaining_calls"] == 8  # min(10, 20 // 2.5)
    store.record_call("fake", "t1", credits=None)  # 用估算值 2.5
    assert store.quota_status()["used_credits"] == 2.5


def test_quota_persists_across_store_instances(tmp_path):
    path = tmp_path / "cache.json"
    store = LocationStore(path=path, max_calls=1)
    store.record_call("fake", "t1", credits=1.0)
    store.save()
    again = LocationStore(path=path, max_calls=1)
    with pytest.raises(RiaUnavailableError):
        again.check_quota("t2")


# ---------------------------------------------------------------------------
# CachingLocationProvider
# ---------------------------------------------------------------------------


def test_fetch_snapshot_cache_hit_does_not_call_inner_again(tmp_path, site):
    inner = CountingProvider()
    store = LocationStore(path=tmp_path / "cache.json")
    provider = CachingLocationProvider(inner, store)

    first = provider.fetch_snapshot(site, "202609")
    second = provider.fetch_snapshot(site, "202609")

    assert inner.calls["fetch_snapshot"] == 1
    assert first.to_dict() == second.to_dict()
    assert second.demographics["uv_index"] == 101.0  # 来自首次返回
    assert second.is_mock is False
    assert second.sources[0].tool == "fake.fetch_snapshot"
    assert store.quota_status()["used_calls"] == 1
    assert store.quota_status()["cache"]["hits"] == 1


def test_fetch_snapshot_different_month_or_radius_refetches(tmp_path, site):
    inner = CountingProvider()
    provider = CachingLocationProvider(inner, LocationStore(path=tmp_path / "cache.json"))

    provider.fetch_snapshot(site, "202609")
    provider.fetch_snapshot(site, "202608")  # 不同月份
    wider = SiteSpec.from_dict(site.to_dict())
    wider.radius_m = 1500.0
    provider.fetch_snapshot(wider, "202609")  # 不同半径
    assert inner.calls["fetch_snapshot"] == 3
    assert provider.store.quota_status()["used_calls"] == 3


def test_cache_survives_new_provider_instance(tmp_path, site):
    path = tmp_path / "cache.json"
    inner = CountingProvider()
    CachingLocationProvider(inner, LocationStore(path=path)).fetch_snapshot(site, "202609")

    inner2 = CountingProvider()
    provider2 = CachingLocationProvider(inner2, LocationStore(path=path))
    snapshot = provider2.fetch_snapshot(site, "202609")
    assert inner2.calls["fetch_snapshot"] == 0
    assert snapshot.month == "202609"


def test_resolve_sites_and_capability_results_are_cached(tmp_path, site):
    inner = CountingProvider()
    provider = CachingLocationProvider(inner, LocationStore(path=tmp_path / "cache.json"))

    sites_a = provider.resolve_sites("春熙路", "成都")
    sites_b = provider.resolve_sites("春熙路", "成都")
    assert inner.calls["resolve_sites"] == 1  # 第二次命中缓存
    assert [s.id for s in sites_a] == [s.id for s in sites_b] == ["mock-mall-chunxi"]

    demo_a = provider.demographics_profile(site, "202609", stats_type="home")
    demo_b = provider.demographics_profile(site, "202609", stats_type="home")
    assert inner.calls["demographics_profile"] == 1
    assert demo_a.value == demo_b.value
    assert demo_b.to_dict() == demo_a.to_dict()
    # 参数不同 → 重新调用底层
    provider.demographics_profile(site, "202609", stats_type="work")
    assert inner.calls["demographics_profile"] == 2


def test_capability_cache_uses_charge_cnt(tmp_path, site):
    inner = CountingProvider()
    provider = CachingLocationProvider(inner, LocationStore(path=tmp_path / "cache.json"))
    provider.demographics_profile(site, "202609")
    status = provider.store.quota_status()
    assert status["used_calls"] == 1
    assert status["used_credits"] == 1.25  # 取 CapabilityResult.charge_cnt


def test_quota_protection_triggers_through_wrapper(tmp_path, site):
    inner = CountingProvider()
    store = LocationStore(path=tmp_path / "cache.json", max_calls=1, max_credits=1000)
    provider = CachingLocationProvider(inner, store)

    provider.fetch_snapshot(site, "202609")  # 第 1 次真实调用
    # 缓存命中不受额度影响
    assert provider.fetch_snapshot(site, "202609").month == "202609"
    # 新参数需要新调用 → 触发额度保护
    with pytest.raises(RiaUnavailableError) as exc_info:
        provider.fetch_snapshot(site, "202608")
    message = str(exc_info.value)
    assert "额度保护" in message and any("\u4e00" <= ch <= "\u9fff" for ch in message)
    assert inner.calls["fetch_snapshot"] == 1
    with pytest.raises(RiaUnavailableError):
        provider.demographics_profile(site, "202609")


def test_manual_invalidation_forces_refetch(tmp_path, site):
    inner = CountingProvider()
    store = LocationStore(path=tmp_path / "cache.json")
    provider = CachingLocationProvider(inner, store)
    provider.fetch_snapshot(site, "202609")
    assert store.invalidate(provider="fake", tool="fetch_snapshot", month="202609") == 1
    provider.fetch_snapshot(site, "202609")
    assert inner.calls["fetch_snapshot"] == 2


def test_mock_provider_does_not_consume_quota(tmp_path, site):
    store = LocationStore(path=tmp_path / "cache.json", max_calls=0, max_credits=0)
    provider = CachingLocationProvider(MockLocationProvider(), store)
    snapshot = provider.fetch_snapshot(site, "202609")
    assert snapshot.is_mock is True
    status = store.quota_status()
    assert status["used_calls"] == 0
    assert status["used_credits"] == 0.0
    # 第二次为缓存命中
    again = provider.fetch_snapshot(site, "202609")
    assert again.to_dict() == snapshot.to_dict()
    assert status["entries"] >= 1


def test_cache_disabled_still_checks_quota(tmp_path, site):
    inner = CountingProvider()
    store = LocationStore(path=tmp_path / "cache.json", max_calls=10)
    provider = CachingLocationProvider(inner, store, cache_enabled=False)
    provider.fetch_snapshot(site, "202609")
    provider.fetch_snapshot(site, "202609")
    assert inner.calls["fetch_snapshot"] == 2
    assert store.entries == {}


def test_failed_call_still_counts_toward_quota(tmp_path, site):
    class FailingProvider(CountingProvider):
        def fetch_snapshot(self, site: SiteSpec, month: str) -> SiteSnapshot:
            self.calls["fetch_snapshot"] += 1
            raise RiaUnavailableError("云睿 MCP 网络不可用：ConnectionError")

    inner = FailingProvider()
    store = LocationStore(path=tmp_path / "cache.json", max_calls=10)
    provider = CachingLocationProvider(inner, store)
    with pytest.raises(RiaUnavailableError):
        provider.fetch_snapshot(site, "202609")
    assert store.quota_status()["used_calls"] == 1
    assert store.entries == {}
