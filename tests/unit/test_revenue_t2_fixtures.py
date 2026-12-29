"""G1 D1 回归：用 T2 真实 MCP 尺度 mock 夹具验证默认未校准、显式锚点与参考店校准。

背景：T2 夹具的月均天级客流指数为 10^5~10^6 量级，而品类内置锚点（如 800）来自 T0
小尺度示例。D1 修复后，品类内置锚点默认不生效；无参考店/显式锚点时校准为
``uncalibrated`` 且 relative_heat=1.0，避免指数尺度错配导致 3.6 倍膨胀。
"""
from __future__ import annotations

import copy

import pytest

from ria.calc.defaults import make_legacy_params
from ria.contracts import ReferenceStore, SourceRef, UserProfile
from ria.location import get_provider
from ria.revenue import estimate
from ria.revenue.benchmarks import CATEGORY_BENCHMARKS

_BENCH_DAILY = CATEGORY_BENCHMARKS["milk_tea"]["daily_customers"]["base"]  # 145 人/日


@pytest.fixture(scope="module")
def t2_snapshots():
    provider = get_provider("mock")
    sites = provider.resolve_sites("成都春熙路", city="成都")
    mall_site = next((s for s in sites if s.type == "mall"), sites[0])
    community_site = next((s for s in sites if s.type == "community"), None)
    if community_site is None:
        sites = provider.resolve_sites("成都建设路", city="成都")
        community_site = next(s for s in sites if s.type == "community")
    return {
        "mall": provider.fetch_snapshot(mall_site, "202609"),
        "community": provider.fetch_snapshot(community_site, "202609"),
    }


def _profile(store_type: str, **extra) -> UserProfile:
    return UserProfile(
        budget=300000.0,
        city="成都",
        business_district="春熙路",
        category="奶茶",
        store_type=store_type,
        area_sqm=40.0,
        experience="first_time",
        involvement="full_time",
        risk_preference="conservative",
        extra=dict(extra),
    )


def _params_with(**overrides):
    """复制 legacy 参数并把覆盖项放进 params.extras['revenue_model']。"""
    params = copy.deepcopy(make_legacy_params())
    params.extras = dict(params.extras or {})
    nested = dict(params.extras.get("revenue_model") or {})
    nested.update(overrides)
    params.extras["revenue_model"] = nested
    return params


def test_t2_fixtures_default_uncalibrated_no_scale_inflation(t2_snapshots):
    for store_type, snap in t2_snapshots.items():
        profile = _profile(store_type)
        est = estimate(snap, profile, make_legacy_params())
        # 1) 无参考店/显式锚点 → 未校准，相对热度=1.0
        assert est.calibration == "uncalibrated"
        assert est.relative_heat.low <= est.relative_heat.base <= est.relative_heat.high
        assert est.relative_heat.base == pytest.approx(1.0, abs=1e-6)
        assert est.capture_rate is None
        assert est.extra["anchor_index"] is None
        assert est.extra["anchor_origin"] is None
        # 夹具确实是大尺度指数（10^4 以上），但不得触发隐式锚点
        assert est.extra["site_index"] > 10000.0
        # 2) 明确未校准警告（含口径要求的关键词）
        joined = "\n".join(est.warnings)
        assert "未校准" in joined
        assert "相对热度按 1.0" in joined
        assert "同口径基准" in joined
        assert "参考店" in joined and ("同城均值" in joined or "显式锚点" in joined)
        assert est.is_mock is True
        assert any("示例数据（mock）" in w for w in est.warnings)
        assert any("不是人数" in w and "非实时" in w for w in est.warnings)
        # 3) 日客流落在品类基准合理范围（不再 3–5 倍膨胀）
        assert 0.5 * _BENCH_DAILY <= est.daily_customers.base <= 1.5 * _BENCH_DAILY
        assert est.daily_customers.low <= est.daily_customers.base <= est.daily_customers.high
        assert est.monthly_revenue.base <= 200000.0
        assert est.monthly_revenue.base > 0.0
        # 月营收仍满足 日客流 × 客单价 × 30 天
        assert est.monthly_revenue.base == pytest.approx(
            est.daily_customers.base * est.average_order_value.base * 30.0, abs=1.0
        )


def test_t2_fixtures_explicit_anchor_heat_is_monotonic(t2_snapshots):
    for store_type, snap in t2_snapshots.items():
        profile = _profile(store_type)
        base_est = estimate(snap, profile, make_legacy_params())
        site_index = base_est.extra["site_index"]
        assert site_index and site_index > 10000.0
        base_daily = base_est.daily_customers.base

        # anchor = 站点综合指数 → heat = 1.0，相对热度恢复有区分度
        est_same = estimate(
            snap, profile, _params_with(anchor_traffic_index=site_index)
        )
        assert est_same.calibration == "category_benchmark"
        assert est_same.extra["anchor_origin"] == "override"
        assert est_same.extra["anchor_index"] == pytest.approx(site_index, rel=1e-6)
        assert est_same.relative_heat.low == pytest.approx(0.85, abs=0.002)
        assert est_same.relative_heat.base == pytest.approx(1.0, abs=0.002)
        assert est_same.relative_heat.high == pytest.approx(1.15, abs=0.002)
        assert est_same.daily_customers.base == pytest.approx(base_daily, abs=0.05)

        # anchor = 2×综合指数 → heat < 1；anchor = 0.5×综合指数 → heat > 1
        est_double = estimate(
            snap, profile, _params_with(anchor_traffic_index=2.0 * site_index)
        )
        est_half = estimate(
            snap, profile, _params_with(anchor_traffic_index=0.5 * site_index)
        )
        assert est_double.calibration == "category_benchmark"
        assert est_half.calibration == "category_benchmark"
        assert est_double.relative_heat.base == pytest.approx(0.5 ** 0.8, abs=0.003)
        assert est_half.relative_heat.base == pytest.approx(2.0 ** 0.8, abs=0.003)
        assert 0.0 < est_double.relative_heat.base < 1.0 < est_half.relative_heat.base
        assert (
            est_half.relative_heat.base
            > est_same.relative_heat.base
            > est_double.relative_heat.base
        )
        # 日客流与相对热度同向变化
        assert est_double.daily_customers.base < est_same.daily_customers.base
        assert est_half.daily_customers.base > est_same.daily_customers.base
        assert est_double.monthly_revenue.base < est_same.monthly_revenue.base
        assert est_half.monthly_revenue.base > est_same.monthly_revenue.base


def test_t2_fixtures_anchor_sources_and_priority(t2_snapshots):
    snap = t2_snapshots["mall"]
    profile = _profile("mall")
    site_index = estimate(snap, profile, make_legacy_params()).extra["site_index"]

    # snapshot.extra 显式锚点（数据层提供同尺度基准）
    snap_src = copy.deepcopy(snap)
    snap_src.extra = dict(snap_src.extra or {})
    snap_src.extra["anchor_traffic_index"] = 0.5 * site_index  # heat = 2^0.8
    est_snap = estimate(snap_src, profile, make_legacy_params())
    assert est_snap.calibration == "category_benchmark"
    assert est_snap.extra["anchor_origin"] == "override"
    assert est_snap.relative_heat.base == pytest.approx(2.0 ** 0.8, abs=0.003)

    # profile.extra 覆盖 snapshot.extra
    profile_override = _profile("mall", anchor_traffic_index=2.0 * site_index)
    est_profile = estimate(snap_src, profile_override, make_legacy_params())
    assert est_profile.extra["anchor_origin"] == "override"
    assert est_profile.extra["anchor_index"] == pytest.approx(2.0 * site_index, rel=1e-6)
    assert est_profile.relative_heat.base == pytest.approx(0.5 ** 0.8, abs=0.003)

    # params.extras.revenue_model 覆盖 profile/snapshot
    est_params = estimate(
        snap_src,
        profile_override,
        _params_with(anchor_traffic_index=site_index),
    )
    assert est_params.extra["anchor_origin"] == "override"
    assert est_params.extra["anchor_index"] == pytest.approx(site_index, rel=1e-6)
    assert est_params.relative_heat.base == pytest.approx(1.0, abs=0.002)

    # 其它锚点别名：snapshot.extra.anchor_index / profile.extra.city_average_traffic_index
    snap_alias = copy.deepcopy(snap)
    snap_alias.extra = dict(snap_alias.extra or {})
    snap_alias.extra["anchor_index"] = 2.0 * site_index
    est_alias = estimate(snap_alias, profile, make_legacy_params())
    assert est_alias.extra["anchor_origin"] == "override"
    assert est_alias.relative_heat.base < 1.0

    profile_city = _profile("mall", city_average_traffic_index=0.5 * site_index)
    est_city = estimate(snap, profile_city, make_legacy_params())
    assert est_city.extra["anchor_origin"] == "override"
    assert est_city.relative_heat.base > 1.0


def test_t2_fixtures_reference_store_same_scale_ratio(t2_snapshots):
    for store_type, snap in t2_snapshots.items():
        profile = _profile(store_type)
        base_est = estimate(snap, profile, make_legacy_params())
        daily_mean = base_est.extra["simple_daily_index"]
        assert daily_mean and daily_mean > 10000.0

        # 参考店指数取夹具日均指数的 1/2，参考店日客流 150 → 未修正候选日客流 300
        ref_index = daily_mean / 2.0
        ref = ReferenceStore(
            daily_customers=150.0,
            traffic_index=ref_index,
            store_name="夹具同尺度参考店",
            source=SourceRef.user("测试：同尺度参考店日客流与指数"),
        )
        est_ref = estimate(snap, profile, make_legacy_params(), reference_store=ref)
        assert est_ref.calibration == "reference_store"
        assert est_ref.extra["reference_site_index"] == pytest.approx(daily_mean, rel=1e-5)
        assert est_ref.extra["reference_ratio"] == pytest.approx(2.0, abs=0.002)
        assert est_ref.relative_heat.base == pytest.approx(2.0, abs=0.01)
        assert est_ref.extra["reference_per_index"] == pytest.approx(
            150.0 / ref_index, abs=1e-6
        )
        assert est_ref.extra["reference_uncorrected_daily_customers"] == pytest.approx(
            300.0, abs=0.2
        )
        # 竞争/可达修正仍生效；基准 = 300 × comp × reach
        expected_base = (
            300.0
            * est_ref.competition_adjustment.base
            * est_ref.reach_adjustment.base
        )
        assert est_ref.daily_customers.base == pytest.approx(expected_base, abs=0.1)
        assert est_ref.capture_rate is not None
        assert est_ref.capture_rate.base == pytest.approx(
            est_ref.daily_customers.base / daily_mean, abs=0.001
        )
        # 参考店校准后不再出现未校准警告，但仍保留 mock 与指数口径警示
        assert not any("未校准" in w for w in est_ref.warnings)
        assert any("示例数据（mock）" in w for w in est_ref.warnings)
        assert any("不是人数" in w for w in est_ref.warnings)


def test_t2_fixtures_category_anchor_requires_explicit_opt_in(t2_snapshots):
    snap = t2_snapshots["mall"]
    profile = _profile("mall")
    # 默认：配置锚点不生效
    default_est = estimate(snap, profile, make_legacy_params())
    assert default_est.calibration == "uncalibrated"
    assert default_est.relative_heat.base == pytest.approx(1.0, abs=1e-6)

    # 显式 opt-in（params.extras.revenue_model.use_category_anchor=True）才使用配置锚点 800
    est_opt = estimate(snap, profile, _params_with(use_category_anchor=True))
    assert est_opt.calibration == "category_benchmark"
    assert est_opt.extra["anchor_index"] == 800.0
    assert est_opt.extra["anchor_origin"] == "config_opt_in"
    assert est_opt.relative_heat.base > 3.0
    assert any("opt-in" in w and "配置锚点" in w for w in est_opt.warnings)
