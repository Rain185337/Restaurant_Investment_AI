"""T3 营收模型修正项单测：竞争（不抬高营收）、可达（社区权重）、客单价消费画像有限调整。"""
from __future__ import annotations

import copy

import pytest

from ria.contracts import CostParams, ReferenceStore, UserProfile
from ria.revenue import estimate
from tests.fixtures.samples import sample_snapshot_mall


def _base_snapshot(index: float = 800.0):
    snap = copy.deepcopy(sample_snapshot_mall())
    snap.competition = {}
    snap.reach = {}
    snap.daily_traffic = {
        "workday": float(index),
        "weekend": float(index),
        "holiday": float(index),
    }
    return snap


def _strip_consumption(snap):
    snap.demographics.pop("dining_consumption_level", None)
    snap.demographics.pop("consumption_level", None)
    snap.visitor_profile.pop("consumption_level", None)
    snap.visitor_profile.pop("dining_consumption_level", None)
    return snap


def _mall_profile(category: str = "奶茶"):
    return UserProfile(category=category, store_type="mall")


def test_competition_increase_never_raises_revenue():
    densities = [2.0, 6.0, 10.0, 20.0, 50.0]
    results = []
    for density in densities:
        snap = _base_snapshot(800.0)
        snap.competition = {
            "count": int(density),
            "radius_m": 1000.0,
            "density_per_km2": density,
        }
        est = estimate(snap, _mall_profile())
        results.append(est)

    for prev, curr in zip(results, results[1:]):
        # 每个档位的竞争修正、日客流、月营收都不高于竞争更弱时
        assert curr.competition_adjustment.low <= prev.competition_adjustment.low + 1e-9
        assert curr.competition_adjustment.base <= prev.competition_adjustment.base + 1e-9
        assert curr.competition_adjustment.high <= prev.competition_adjustment.high + 1e-9
        assert curr.daily_customers.low <= prev.daily_customers.low + 1e-9
        assert curr.daily_customers.base <= prev.daily_customers.base + 1e-9
        assert curr.daily_customers.high <= prev.daily_customers.high + 1e-9
        assert curr.monthly_revenue.low <= prev.monthly_revenue.low + 1e-9
        assert curr.monthly_revenue.base <= prev.monthly_revenue.base + 1e-9
        assert curr.monthly_revenue.high <= prev.monthly_revenue.high + 1e-9

    # 竞争从低于参考密度升到高位，营收明显下降但仍有下限
    assert results[0].competition_adjustment.base == pytest.approx(1.0, abs=1e-6)
    assert results[-1].competition_adjustment.base >= 0.70
    assert results[-1].daily_customers.base < results[0].daily_customers.base
    assert results[-1].monthly_revenue.base < results[0].monthly_revenue.base


def test_competition_count_only_fallback_is_monotonic_non_increasing():
    results = []
    for count in (5, 20, 60):
        snap = _base_snapshot(800.0)
        snap.competition = {"count": count, "radius_m": 1000.0}  # 无 density_per_km2
        est = estimate(snap, _mall_profile())
        results.append(est)
    for prev, curr in zip(results, results[1:]):
        assert curr.competition_adjustment.base <= prev.competition_adjustment.base + 1e-9
        assert curr.monthly_revenue.base <= prev.monthly_revenue.base + 1e-9
    assert "数量" in results[0].competition_adjustment.note


def test_competition_and_reach_notes_contain_explanations_and_sources():
    snap = copy.deepcopy(sample_snapshot_mall())
    est = estimate(snap, _mall_profile())
    comp_assumptions = [a for a in est.assumptions if a.field == "competition_adjustment"]
    reach_assumptions = [a for a in est.assumptions if a.field == "reach_adjustment"]
    assert comp_assumptions and reach_assumptions
    comp_text = comp_assumptions[0].text
    assert "密度" in comp_text or "数量" in comp_text
    assert "不会升高" in comp_text or "不抬高" in comp_text
    assert "独立门店" in comp_text
    reach_text = reach_assumptions[0].text
    assert "步行 15 分钟可达面积" in reach_text
    assert "km²" in reach_text
    assert comp_assumptions[0].source is not None
    assert reach_assumptions[0].source is not None


def test_reach_area_is_monotonic_and_community_weight_exceeds_mall():
    areas = [1.0, 1.5, 2.5]
    community_results = []
    for area in areas:
        snap = _base_snapshot(800.0)
        snap.reach = {"walk": {"15": area}}
        est = estimate(snap, UserProfile(category="奶茶", store_type="community"))
        community_results.append(est.reach_adjustment)
    for prev, curr in zip(community_results, community_results[1:]):
        assert curr.low >= prev.low - 1e-9
        assert curr.base >= prev.base - 1e-9
        assert curr.high >= prev.high - 1e-9
    assert community_results[1].base == pytest.approx(1.0, abs=1e-3)  # 1.5 km² 为参考面积
    assert community_results[2].base > community_results[1].base

    snap = _base_snapshot(800.0)
    snap.reach = {"walk": {"15": 2.5}}
    mall = estimate(snap, UserProfile(category="奶茶", store_type="mall"))
    community = estimate(snap, UserProfile(category="奶茶", store_type="community"))
    assert mall.reach_adjustment.base > 1.0
    assert community.reach_adjustment.base > mall.reach_adjustment.base


def test_missing_or_zero_reach_area_is_neutral_with_warning():
    for reach in ({}, {"walk": {"15": 0.0}}, {"walk": {"15": "not-a-number"}}):
        snap = _base_snapshot(800.0)
        snap.reach = reach
        est = estimate(snap, _mall_profile())
        assert est.reach_adjustment.low == est.reach_adjustment.base == 1.0
        assert est.reach_adjustment.high == 1.0
        assert any("可达" in w for w in est.warnings)


def test_aov_consumption_profile_adjustment_is_limited_and_signed():
    # 奶茶基准客单价：12/16/22
    high_snap = _base_snapshot(800.0)
    high_snap.demographics["dining_consumption_level"] = {
        "high": 0.50,
        "mid": 0.25,
        "low": 0.25,
    }
    high_snap.visitor_profile.pop("consumption_level", None)
    high_est = estimate(high_snap, _mall_profile())
    # tilt = 0.25 → factor = 1 + 0.30 * 0.25 = 1.075
    assert high_est.extra["consumption_tilt"] == pytest.approx(0.25, abs=1e-4)
    assert high_est.extra["consumption_adjustment_factor"] == pytest.approx(1.075, abs=1e-4)
    assert high_est.average_order_value.base == pytest.approx(16.0 * 1.075, abs=0.02)
    assert high_est.average_order_value.low == pytest.approx(12.0 * 1.075, abs=0.02)
    assert high_est.average_order_value.high == pytest.approx(22.0 * 1.075, abs=0.02)

    low_snap = _base_snapshot(800.0)
    low_snap.demographics["dining_consumption_level"] = {
        "high": 0.25,
        "mid": 0.25,
        "low": 0.50,
    }
    low_snap.visitor_profile.pop("consumption_level", None)
    low_est = estimate(low_snap, _mall_profile())
    assert low_est.extra["consumption_adjustment_factor"] == pytest.approx(0.925, abs=1e-4)
    assert low_est.average_order_value.base == pytest.approx(16.0 * 0.925, abs=0.02)
    assert high_est.average_order_value.base > low_est.average_order_value.base

    # 极端分布被上限 ±18% 封顶
    extreme = _base_snapshot(800.0)
    extreme.demographics["dining_consumption_level"] = {"high": 1.0, "mid": 0.0, "low": 0.0}
    extreme.visitor_profile.pop("consumption_level", None)
    extreme_est = estimate(extreme, _mall_profile())
    assert extreme_est.extra["consumption_adjustment_factor"] == pytest.approx(1.18, abs=1e-4)
    assert extreme_est.average_order_value.base == pytest.approx(16.0 * 1.18, abs=0.02)
    assert extreme_est.average_order_value.base <= 16.0 * 1.18 + 0.02
    assert any("上限" in a.text for a in extreme_est.assumptions if a.field == "average_order_value")


def test_aov_uses_consumption_level_when_dining_missing():
    snap = _base_snapshot(800.0)
    snap.demographics.pop("dining_consumption_level", None)
    snap.demographics["consumption_level"] = {"high": 0.50, "mid": 0.25, "low": 0.25}
    snap.visitor_profile.pop("consumption_level", None)
    est = estimate(snap, _mall_profile())
    assert est.extra["consumption_profile_key"] == "consumption_level"
    assert est.average_order_value.base == pytest.approx(16.0 * 1.075, abs=0.02)


def test_aov_no_consumption_profile_is_benchmark_with_warning():
    snap = _strip_consumption(_base_snapshot(800.0))
    est = estimate(snap, _mall_profile())
    assert est.extra["consumption_adjustment_factor"] == 1.0
    assert est.average_order_value.low == pytest.approx(12.0, abs=0.01)
    assert est.average_order_value.base == pytest.approx(16.0, abs=0.01)
    assert est.average_order_value.high == pytest.approx(22.0, abs=0.01)
    assert any("缺少消费水平画像" in w for w in est.warnings)


def test_aov_anchor_precedence_reference_then_params_then_benchmark():
    snap = _strip_consumption(_base_snapshot(800.0))
    profile = _mall_profile()
    # 1) 无锚点 → 品类基准
    est_bench = estimate(snap, profile)
    assert est_bench.extra["aov_anchor_kind"] == "category_benchmark"
    assert est_bench.average_order_value.base == pytest.approx(16.0, abs=0.01)
    # 2) params.average_order_value → 用户锚点 ±10%
    est_user = estimate(snap, profile, params=CostParams(average_order_value=20.0))
    assert est_user.extra["aov_anchor_kind"] == "user"
    assert est_user.average_order_value.low == pytest.approx(18.0, abs=0.02)
    assert est_user.average_order_value.base == pytest.approx(20.0, abs=0.02)
    assert est_user.average_order_value.high == pytest.approx(22.0, abs=0.02)
    # 3) 参考店客单价优先于 params
    ref = ReferenceStore(
        daily_customers=100.0,
        traffic_index=800.0,
        average_order_value=30.0,
    )
    est_ref = estimate(
        snap, profile, params=CostParams(average_order_value=20.0), reference_store=ref
    )
    assert est_ref.extra["aov_anchor_kind"] == "reference_store"
    assert est_ref.average_order_value.low == pytest.approx(27.0, abs=0.02)
    assert est_ref.average_order_value.base == pytest.approx(30.0, abs=0.02)
    assert est_ref.average_order_value.high == pytest.approx(33.0, abs=0.02)
    # 参考店校准 + 消费画像调整同时生效（无消费画像 → factor=1）
    assert est_ref.calibration == "reference_store"


def test_competition_density_takes_priority_over_count():
    snap = _base_snapshot(800.0)
    snap.competition = {
        "count": 999,
        "radius_m": 1000.0,
        "density_per_km2": 2.0,
    }
    est = estimate(snap, _mall_profile())
    # 密度 2.0 < 参考 6.0 → 不惩罚
    assert est.competition_adjustment.base == pytest.approx(1.0, abs=1e-6)
    assert est.extra["competition_density_per_km2"] == pytest.approx(2.0)
    assert est.extra["competition_count"] == 999
