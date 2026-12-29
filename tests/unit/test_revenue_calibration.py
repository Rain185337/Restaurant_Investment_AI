"""T3 营收模型校准单测：参考店校准、日型权重、周末变化、锚点与未校准。"""
from __future__ import annotations

import copy

import pytest

from ria.contracts import (
    CostParams,
    ReferenceStore,
    RiaValidationError,
    SourceRef,
    UserProfile,
)
from ria.revenue import estimate
from tests.fixtures.samples import sample_snapshot_mall


def _flat_snapshot(index: float = 1000.0, **overrides):
    snap = copy.deepcopy(sample_snapshot_mall())
    snap.competition = {}
    snap.reach = {}
    snap.daily_traffic = {
        "workday": float(index),
        "weekend": float(index),
        "holiday": float(index),
    }
    for key, value in overrides.items():
        setattr(snap, key, value)
    return snap


def test_reference_store_calibration_numeric_ratio_is_verifiable():
    snap = _flat_snapshot(1000.0)
    ref = ReferenceStore(
        daily_customers=100.0,
        traffic_index=1000.0,
        store_name="参考店A",
        source=SourceRef.user("用户提供参考店日客流与指数"),
    )
    est = estimate(snap, UserProfile(category="奶茶", store_type="mall"), reference_store=ref)
    assert est.calibration == "reference_store"
    assert est.competition_adjustment.base == 1.0
    assert est.reach_adjustment.base == 1.0
    assert est.relative_heat.low == pytest.approx(850.0 / 1000.0, abs=0.002)
    assert est.relative_heat.base == pytest.approx(1.0, abs=0.001)
    assert est.relative_heat.high == pytest.approx(1150.0 / 1000.0, abs=0.002)
    # 参考店 100 人 / 1000 指数 = 0.1 人/指数单位；候选点 1000 指数 → 100 人；区间 ±15%
    assert est.daily_customers.low == pytest.approx(85.0, abs=0.01)
    assert est.daily_customers.base == pytest.approx(100.0, abs=0.01)
    assert est.daily_customers.high == pytest.approx(115.0, abs=0.01)
    assert est.capture_rate.low == pytest.approx(0.085, abs=0.0002)
    assert est.capture_rate.base == pytest.approx(0.1, abs=0.0002)
    assert est.capture_rate.high == pytest.approx(0.115, abs=0.0002)
    assert "100.00" in est.calibration_note and "1000.00" in est.calibration_note
    assert "0.1000 人/指数单位" in est.calibration_note
    assert any("参考店" in a.text for a in est.assumptions)
    assert any(s.kind == "user" and "参考店" in s.label for s in est.sources)


def test_reference_store_scales_linearly_with_candidate_index():
    ref = ReferenceStore(
        daily_customers=120.0,
        traffic_index=800.0,
        source=SourceRef.user("参考店数据"),
    )
    est_low = estimate(
        _flat_snapshot(800.0), UserProfile(category="奶茶"), reference_store=ref
    )
    est_high = estimate(
        _flat_snapshot(1600.0), UserProfile(category="奶茶"), reference_store=ref
    )
    assert est_low.daily_customers.base == pytest.approx(120.0, abs=0.01)
    assert est_high.daily_customers.base == pytest.approx(240.0, abs=0.01)
    # 捕获率（每单位指数对应客流）不随候选点指数变化
    assert est_high.capture_rate.base == pytest.approx(est_low.capture_rate.base, abs=0.0005)


def test_reference_store_from_profile_and_argument_precedence():
    snap = _flat_snapshot(1000.0)
    profile_ref = ReferenceStore(
        daily_customers=100.0,
        traffic_index=1000.0,
        source=SourceRef.user("画像中的参考店"),
    )
    profile = UserProfile(category="奶茶", store_type="mall", reference_store=profile_ref)
    est_from_profile = estimate(snap, profile)
    assert est_from_profile.calibration == "reference_store"
    assert est_from_profile.daily_customers.base == pytest.approx(100.0, abs=0.01)

    arg_ref = ReferenceStore(
        daily_customers=300.0,
        traffic_index=1000.0,
        source=SourceRef.user("显式传入的参考店"),
    )
    est_with_arg = estimate(snap, profile, reference_store=arg_ref)
    assert est_with_arg.calibration == "reference_store"
    assert est_with_arg.daily_customers.base == pytest.approx(300.0, abs=0.01)
    assert any("显式传入" in s.label for s in est_with_arg.sources)


def test_reference_store_mapping_is_accepted():
    snap = _flat_snapshot(1000.0)
    est = estimate(
        snap,
        UserProfile(category="奶茶"),
        reference_store={"daily_customers": 80.0, "traffic_index": 800.0},
    )
    assert est.calibration == "reference_store"
    assert est.daily_customers.base == pytest.approx(100.0, abs=0.01)


def test_day_type_weights_enter_model_and_are_configurable():
    snap = _flat_snapshot(1000.0)
    snap.daily_traffic = {"workday": 500.0, "weekend": 1000.0, "holiday": 1000.0}
    profile = UserProfile(category="奶茶", store_type="mall")
    # 显式锚点 800（不使用默认不生效的品类配置锚点）
    est = estimate(snap, profile, params=CostParams(extras={"anchor_traffic_index": 800.0}))
    # 默认权重 0.70/0.25/0.05 → 综合指数 650；相对热度 = (650/800)^0.8
    expected_index = 0.70 * 500.0 + 0.25 * 1000.0 + 0.05 * 1000.0
    expected_heat = (expected_index / 800.0) ** 0.8
    assert est.extra["site_index"] == pytest.approx(expected_index, abs=0.01)
    assert est.relative_heat.base == pytest.approx(expected_heat, abs=0.002)
    assert est.daily_customers.base == pytest.approx(145.0 * expected_heat, abs=0.05)
    assert est.extra["day_type_weights_used"] == pytest.approx(
        {"workday": 0.70, "weekend": 0.25, "holiday": 0.05}
    )

    # 等权覆盖 → 综合指数 833.33，热度更高
    params = CostParams(
        extras={
            "anchor_traffic_index": 800.0,
            "day_type_weights": {"workday": 1, "weekend": 1, "holiday": 1},
        }
    )
    est_equal = estimate(snap, profile, params=params)
    expected_equal = (500.0 + 1000.0 + 1000.0) / 3.0
    expected_heat_equal = (expected_equal / 800.0) ** 0.8
    assert est_equal.extra["site_index"] == pytest.approx(expected_equal, abs=0.01)
    assert est_equal.relative_heat.base == pytest.approx(expected_heat_equal, abs=0.002)
    assert est_equal.daily_customers.base == pytest.approx(
        145.0 * expected_heat_equal, abs=0.05
    )
    assert est_equal.daily_customers.base > est.daily_customers.base


def test_reference_calibration_uses_daily_mean_index_not_day_weighted():
    snap = _flat_snapshot(1000.0)
    snap.daily_traffic = {"workday": 500.0, "weekend": 1000.0, "holiday": 1000.0}
    ref = ReferenceStore(
        daily_customers=100.0,
        traffic_index=1000.0,
        source=SourceRef.user("参考店数据"),
    )
    est = estimate(snap, UserProfile(category="奶茶"), reference_store=ref)
    # 参考店指数与 ria.contracts.snapshot_traffic_index 同口径（各日型均值 833.33）
    mean_index = (500.0 + 1000.0 + 1000.0) / 3.0
    assert est.extra["reference_site_index"] == pytest.approx(mean_index, abs=0.01)
    assert est.relative_heat.base == pytest.approx(mean_index / 1000.0, abs=0.002)
    assert est.daily_customers.base == pytest.approx(100.0 * mean_index / 1000.0, abs=0.02)
    # 同时 extra["site_index"] 仍保留营业日历加权后的综合指数（供相对热度参考）
    assert est.extra["site_index"] == pytest.approx(650.0, abs=0.01)


def test_weekend_index_change_affects_result():
    base = _flat_snapshot(800.0)  # 三日相同 800 → 相对热度 1.0
    changed = _flat_snapshot(800.0)
    changed.daily_traffic = {"workday": 800.0, "weekend": 1600.0, "holiday": 800.0}
    profile = UserProfile(
        category="奶茶", store_type="mall", extra={"anchor_traffic_index": 800.0}
    )

    est_base = estimate(base, profile)
    est_changed = estimate(changed, profile)
    assert est_base.calibration == "category_benchmark"
    assert est_base.daily_customers.base == pytest.approx(145.0, abs=0.01)
    assert est_base.relative_heat.base == pytest.approx(1.0, abs=0.001)

    expected_index = 0.70 * 800.0 + 0.25 * 1600.0 + 0.05 * 800.0  # 1000
    expected_heat = (expected_index / 800.0) ** 0.8
    assert est_changed.extra["site_index"] == pytest.approx(expected_index, abs=0.01)
    assert est_changed.relative_heat.base == pytest.approx(expected_heat, abs=0.002)
    assert est_changed.daily_customers.base == pytest.approx(145.0 * expected_heat, abs=0.05)
    assert est_changed.daily_customers.base > est_base.daily_customers.base
    assert est_changed.monthly_revenue.base > est_base.monthly_revenue.base


def test_hourly_peak_hours_identified_and_recorded():
    snap = copy.deepcopy(sample_snapshot_mall())
    profile = UserProfile(category="奶茶", store_type="mall")
    est = estimate(snap, profile)
    assert est.extra["hourly_peak_hours"] == [12, 18, 19, 20]
    assert est.extra["peak_hour_share"] is not None
    hourly_assumptions = [a for a in est.assumptions if a.field == "hourly_traffic"]
    assert hourly_assumptions
    assert "高峰时段" in hourly_assumptions[0].text
    assert "19点" in hourly_assumptions[0].text
    assert isinstance(hourly_assumptions[0].source, SourceRef)

    # 改变小时分布 → 高峰识别结果随之变化
    snap2 = copy.deepcopy(snap)
    snap2.hourly_traffic = dict(snap2.hourly_traffic)
    snap2.hourly_traffic["23"] = 99999.0
    est2 = estimate(snap2, profile)
    assert est2.extra["hourly_peak_hours"] == [23]
    assert any("23点" in a.text for a in est2.assumptions if a.field == "hourly_traffic")

    # 没有小时数据 → 给假设说明而非报错
    snap3 = copy.deepcopy(snap)
    snap3.hourly_traffic = {}
    est3 = estimate(snap3, profile)
    assert est3.extra["hourly_peak_hours"] is None
    assert any("未提供小时级客流" in a.text for a in est3.assumptions)


def test_category_default_anchor_is_inactive_without_opt_in():
    snap = _flat_snapshot(800.0)  # 恰好等于奶茶示例配置锚点 800，但默认不得生效
    est = estimate(snap, UserProfile(category="奶茶", store_type="mall"))
    assert est.calibration == "uncalibrated"
    assert est.extra["anchor_index"] is None
    assert est.extra["anchor_origin"] is None
    assert est.relative_heat.low == est.relative_heat.base == est.relative_heat.high == 1.0
    assert est.capture_rate is None
    assert any("未校准" in w for w in est.warnings)
    assert any("相对热度按 1.0" in w for w in est.warnings)
    # 未校准：品类基准 100/145/200（无竞争/可达修正）
    assert est.daily_customers.base == pytest.approx(145.0, abs=0.01)


def test_category_anchor_opt_in_ratio_numeric_and_warning():
    snap = _flat_snapshot(800.0)  # 奶茶配置锚点 = 800，需显式 opt-in
    profile = UserProfile(
        category="奶茶", store_type="mall", extra={"use_category_anchor": True}
    )
    est = estimate(snap, profile)
    assert est.calibration == "category_benchmark"
    assert est.extra["anchor_index"] == 800.0
    assert est.extra["anchor_origin"] == "config_opt_in"
    assert est.relative_heat.base == pytest.approx(1.0, abs=0.001)
    assert est.daily_customers.base == pytest.approx(145.0, abs=0.01)
    assert est.capture_rate.base == pytest.approx(145.0 / 800.0, abs=0.0005)
    assert any("配置锚点" in w and "opt-in" in w for w in est.warnings)

    # 指数翻倍 → 相对热度 = 2^0.8
    snap2 = _flat_snapshot(1600.0)
    est2 = estimate(snap2, profile)
    expected_heat = 2.0 ** 0.8
    assert est2.relative_heat.base == pytest.approx(expected_heat, abs=0.002)
    assert est2.relative_heat.low == pytest.approx(expected_heat * 0.85, abs=0.003)
    assert est2.relative_heat.high == pytest.approx(expected_heat * 1.15, abs=0.003)
    assert est2.daily_customers.base == pytest.approx(145.0 * expected_heat, abs=0.05)

    # params.extras["revenue_model"]["use_category_anchor"] 也可开启
    est3 = estimate(
        snap,
        UserProfile(category="奶茶", store_type="mall"),
        params=CostParams(extras={"revenue_model": {"use_category_anchor": True}}),
    )
    assert est3.calibration == "category_benchmark"
    assert est3.extra["anchor_origin"] == "config_opt_in"
    assert est3.extra["anchor_index"] == 800.0


def test_explicit_anchor_override_from_params_and_profile():
    snap = _flat_snapshot(800.0)
    profile = UserProfile(category="奶茶", store_type="mall")
    params = CostParams(extras={"anchor_traffic_index": 400.0})
    est = estimate(snap, profile, params=params)
    assert est.extra["anchor_origin"] == "override"
    assert est.extra["anchor_index"] == 400.0
    expected_heat = (800.0 / 400.0) ** 0.8
    assert est.relative_heat.base == pytest.approx(expected_heat, abs=0.002)
    assert est.daily_customers.base == pytest.approx(145.0 * expected_heat, abs=0.05)
    assert not any("配置锚点" in w for w in est.warnings)

    # profile.extra 提供锚点；params.extras 优先
    profile2 = UserProfile(
        category="奶茶", store_type="mall", extra={"anchor_traffic_index": 400.0}
    )
    est_profile = estimate(snap, profile2)
    assert est_profile.extra["anchor_origin"] == "override"
    assert est_profile.extra["anchor_index"] == 400.0

    params_win = CostParams(
        extras={"revenue_model": {"anchor_traffic_index": 200.0}}
    )
    est_both = estimate(snap, profile2, params=params_win)
    assert est_both.extra["anchor_index"] == 200.0
    assert est_both.relative_heat.base == pytest.approx(4.0 ** 0.8, abs=0.003)


def test_invalid_anchor_override_is_ignored_with_warning():
    snap = _flat_snapshot(800.0)
    profile = UserProfile(category="奶茶", store_type="mall")
    est = estimate(snap, profile, params=CostParams(extras={"anchor_traffic_index": -10}))
    # 默认无有效锚点 → 未校准（配置锚点不得隐式生效）
    assert est.calibration == "uncalibrated"
    assert est.extra["anchor_origin"] is None
    assert est.relative_heat.base == 1.0
    assert any("基准指数参数" in w for w in est.warnings)
    assert any("未校准" in w for w in est.warnings)

    # 显式 opt-in 时，非法显式锚点被忽略后可回落到配置锚点
    est_optin = estimate(
        snap,
        profile,
        params=CostParams(extras={"anchor_traffic_index": -10, "use_category_anchor": True}),
    )
    assert est_optin.calibration == "category_benchmark"
    assert est_optin.extra["anchor_origin"] == "config_opt_in"
    assert est_optin.extra["anchor_index"] == 800.0
    assert any("基准指数参数" in w for w in est_optin.warnings)


def test_invalid_reference_store_falls_back_to_category_benchmark_with_warning():
    snap = _flat_snapshot(800.0)
    profile = UserProfile(category="奶茶", store_type="mall")
    bad_ref = ReferenceStore(daily_customers=100.0, traffic_index=None)
    # 无显式锚点：参考店失败 → 未校准（不得隐式用配置锚点）
    est_no_anchor = estimate(snap, profile, reference_store=bad_ref)
    assert est_no_anchor.calibration == "uncalibrated"
    assert est_no_anchor.relative_heat.base == 1.0
    assert any("参考店校准失败" in w for w in est_no_anchor.warnings)
    assert any("未校准" in w for w in est_no_anchor.warnings)

    # 提供显式锚点 800 → 回退到品类基准 × 相对热度，日客流 145
    params = CostParams(extras={"anchor_traffic_index": 800.0})
    est = estimate(snap, profile, params=params, reference_store=bad_ref)
    assert est.calibration == "category_benchmark"
    assert any("参考店校准失败" in w for w in est.warnings)
    assert any("traffic_index" in w for w in est.warnings)
    assert est.daily_customers.base == pytest.approx(145.0, abs=0.01)

    bad_daily = ReferenceStore(daily_customers=0.0, traffic_index=1000.0)
    est2 = estimate(snap, profile, params=params, reference_store=bad_daily)
    assert est2.calibration == "category_benchmark"
    assert any("daily_customers" in w for w in est2.warnings)


def test_reference_store_with_missing_candidate_index_is_uncalibrated_when_no_anchor():
    snap = _flat_snapshot(1000.0)
    snap.daily_traffic = {}
    snap.demographics.pop("uv_index", None)
    snap.visitor_profile.pop("uv_index", None)
    ref = ReferenceStore(daily_customers=100.0, traffic_index=1000.0)
    est = estimate(
        snap, UserProfile(category="未知品类Z"), reference_store=ref
    )
    assert est.calibration == "uncalibrated"
    assert est.capture_rate is None
    assert any("未校准" in w for w in est.warnings)
    assert any("参考店校准失败" in w for w in est.warnings)


def test_uncalibrated_has_explicit_warning_and_factor_one():
    snap = _flat_snapshot(800.0)
    est = estimate(snap, UserProfile(category="不存在的品类", store_type="mall"))
    assert est.calibration == "uncalibrated"
    assert est.relative_heat.low == est.relative_heat.base == est.relative_heat.high == 1.0
    uncal_warnings = [w for w in est.warnings if "未校准" in w]
    assert uncal_warnings
    assert "未校准" in est.calibration_note
    assert any(a.field == "daily_customers" and "未校准" in a.text for a in est.assumptions)


def test_calibration_field_only_uses_allowed_values():
    cases = [
        (UserProfile(category="奶茶"), None),
        (UserProfile(category="未知品类Z"), None),
        (
            UserProfile(category="奶茶"),
            ReferenceStore(daily_customers=100.0, traffic_index=1000.0),
        ),
    ]
    allowed = {"reference_store", "category_benchmark", "uncalibrated"}
    for profile, ref in cases:
        est = estimate(_flat_snapshot(800.0), profile, reference_store=ref)
        assert est.calibration in allowed
