"""T3 营收模型基础单测：两站点差异、区间有序、输出字段、mock 警示、兼容性与配置覆盖。"""
from __future__ import annotations

import copy
import json

import pytest

from ria.contracts import (
    Assumption,
    CostParams,
    RangeValue,
    ReferenceStore,
    RevenueEstimate,
    RiaValidationError,
    SiteSnapshot,
    SiteSpec,
    SourceRef,
    UserProfile,
)
from ria.revenue import estimate
from tests.fixtures.samples import (
    sample_snapshot_community,
    sample_snapshot_mall,
    sample_user_profile,
)


def _clean_snapshot(index: float = 1000.0, **overrides):
    """去掉竞争/可达数据的干净快照（用于验证纯校准/公式数值）。"""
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


def _strip_consumption(snap):
    for key in ("dining_consumption_level", "consumption_level"):
        snap.demographics.pop(key, None)
        snap.visitor_profile.pop(key, None)
    return snap


def _assert_ordered(rv: RangeValue):
    assert isinstance(rv, RangeValue)
    assert rv.low <= rv.base <= rv.high


def test_mall_and_community_estimates_differ_and_are_ordered():
    mall = estimate(
        sample_snapshot_mall(),
        UserProfile(category="奶茶", store_type="mall", extra={"anchor_traffic_index": 800.0}),
    )
    community = estimate(
        sample_snapshot_community(),
        UserProfile(category="奶茶", store_type="community", extra={"anchor_traffic_index": 800.0}),
    )
    for est in (mall, community):
        for field in (
            "daily_customers",
            "average_order_value",
            "monthly_revenue",
            "capture_rate",
            "competition_adjustment",
            "reach_adjustment",
            "relative_heat",
        ):
            _assert_ordered(getattr(est, field))
        assert est.calibration in ("reference_store", "category_benchmark", "uncalibrated")
        assert est.calibration_note
    # 商场点：高指数、强竞争；社区点：低指数、弱竞争
    assert mall.relative_heat.base > community.relative_heat.base
    assert mall.competition_adjustment.base < community.competition_adjustment.base
    assert mall.daily_customers.base > community.daily_customers.base
    assert mall.monthly_revenue.base > community.monthly_revenue.base
    assert mall.daily_customers.base > community.daily_customers.base * 1.25
    # 输出字段齐全
    assert mall.site_id == "mock-mall-chunxi"
    assert mall.site_name == "示例·春熙路商圈商场店"
    assert mall.month == "202609"
    assert mall.is_mock is True
    assert community.site_id == "mock-community-jianshe"
    assert community.month == "202609"
    # 指数不是人数：日客流区间是人数单位，但 relative_heat/capture_rate 带指数口径说明
    assert mall.daily_customers.unit == "人/日"
    assert mall.average_order_value.unit == "元/人"
    assert mall.monthly_revenue.unit == "元/月"
    assert mall.capture_rate.unit == "人/指数单位"


def test_mock_snapshot_flags_mock_and_index_disclaimers():
    est = estimate(sample_snapshot_mall(), UserProfile(category="奶茶", store_type="mall"))
    assert est.is_mock is True
    joined = "\n".join(est.warnings)
    assert "mock" in joined.lower() or "示例数据" in joined
    assert "不是人数" in joined
    assert "非实时" in joined
    assert "区间" in joined
    # assumptions 每条带 SourceRef；sources 汇总非空
    assert est.assumptions
    for assumption in est.assumptions:
        assert isinstance(assumption, Assumption)
        assert isinstance(assumption.source, SourceRef)
        assert assumption.source.label
    assert est.sources
    for source in est.sources:
        assert isinstance(source, SourceRef)
    # mock 快照自带的 MCP 来源全部保持 is_mock=True
    snapshot_source_labels = {s.label for s in est.sources if s.is_mock}
    assert any("示例" in label or "mock" in label.lower() for label in snapshot_source_labels)


def test_non_mock_snapshot_does_not_emit_mock_warning():
    snap = SiteSnapshot(
        site=SiteSpec(id="real-1", name="真实点位", type="community", month="202609"),
        demographics={
            "uv_index": 300.0,
            "dining_consumption_level": {"high": 0.3, "mid": 0.5, "low": 0.2},
        },
        daily_traffic={"workday": 700.0, "weekend": 900.0, "holiday": 950.0},
        competition={"count": 5, "radius_m": 800.0, "density_per_km2": 2.49},
        reach={"walk": {"15": 1.9}},
        sources=[],
        is_mock=False,
        month="202609",
    )
    est = estimate(snap, UserProfile(category="奶茶", store_type="community"))
    assert est.is_mock is False
    assert not any("示例数据（mock）" in w for w in est.warnings)
    assert any("不是人数" in w for w in est.warnings)
    assert est.site_id == "real-1"


def test_monthly_revenue_equals_daily_times_aov_times_days():
    est = estimate(
        sample_snapshot_mall(),
        UserProfile(category="奶茶", store_type="mall"),
        params=CostParams(operating_days_per_month=30.0),
    )
    for level in ("low", "base", "high"):
        daily = est.daily_customers.pick(level)
        aov = est.average_order_value.pick(level)
        monthly = est.monthly_revenue.pick(level)
        assert monthly == pytest.approx(daily * aov * 30.0, abs=0.05)

    est28 = estimate(
        sample_snapshot_mall(),
        UserProfile(category="奶茶", store_type="mall"),
        params={"operating_days_per_month": 28.0},
    )
    assert est28.monthly_revenue.base == pytest.approx(
        est.daily_customers.base * est.average_order_value.base * 28.0, abs=0.05
    )
    assert est28.monthly_revenue.base < est.monthly_revenue.base
    assert est28.extra["operating_days_per_month"] == 28.0


def test_invalid_operating_days_falls_back_to_30_with_warning():
    est = estimate(
        sample_snapshot_mall(),
        UserProfile(category="奶茶", store_type="mall"),
        params=CostParams(operating_days_per_month=0.0),
    )
    assert est.extra["operating_days_per_month"] == 30.0
    assert any("营业天数" in w for w in est.warnings)


def test_to_financial_inputs_and_round_trip():
    est = estimate(sample_snapshot_mall(), sample_user_profile())
    inputs = est.to_financial_inputs()
    assert set(inputs) == {"daily_customers", "average_order_value", "monthly_revenue"}
    for key, levels in inputs.items():
        assert set(levels) == {"low", "base", "high"}
        assert levels["low"] <= levels["base"] <= levels["high"]
    payload = est.to_dict()
    json.dumps(payload, ensure_ascii=False)
    again = RevenueEstimate.from_dict(payload)
    assert again.to_dict() == payload
    assert again.calibration == est.calibration
    assert again.site_id == est.site_id


def test_mapping_inputs_are_supported():
    snap = _clean_snapshot(1000.0)
    est = estimate(
        snap,
        {"category": "奶茶", "store_type": "mall"},
        params={"operating_days_per_month": 30},
        reference_store={"daily_customers": 100.0, "traffic_index": 1000.0},
    )
    assert est.calibration == "reference_store"
    assert est.daily_customers.base == pytest.approx(100.0, abs=0.01)


def test_snapshot_mapping_is_supported():
    snap = _clean_snapshot(800.0)
    est = estimate(
        snap.to_dict(),
        {
            "category": "奶茶",
            "store_type": "mall",
            "extra": {"anchor_traffic_index": 800.0},
        },
    )
    assert est.site_id == "mock-mall-chunxi"
    assert est.calibration == "category_benchmark"
    assert est.daily_customers.base == pytest.approx(145.0, abs=0.01)


@pytest.mark.parametrize(
    "bad_profile", [123, "invalid", ["not", "profile"]]
)
def test_invalid_profile_type_raises_chinese_validation_error(bad_profile):
    with pytest.raises(RiaValidationError) as exc:
        estimate(sample_snapshot_mall(), bad_profile)
    assert "profile" in str(exc.value)


def test_invalid_snapshot_params_reference_types_raise():
    snap = sample_snapshot_mall()
    profile = UserProfile(category="奶茶")
    with pytest.raises(RiaValidationError):
        estimate(object(), profile)
    with pytest.raises(RiaValidationError):
        estimate(snap, profile, params="bad-params")
    with pytest.raises(RiaValidationError):
        estimate(snap, profile, reference_store=42)


def test_unknown_category_uses_generic_benchmark_and_warns_uncalibrated():
    snap = _clean_snapshot(800.0)
    est = estimate(snap, UserProfile(category="异国料理ZZZ", store_type="mall"))
    assert est.extra["category_fallback"] is True
    assert est.extra["category_key"] == "generic"
    assert est.calibration == "uncalibrated"
    assert est.capture_rate is None
    assert est.relative_heat.low == est.relative_heat.base == est.relative_heat.high == 1.0
    assert any("未校准" in w for w in est.warnings)
    assert any("未识别品类" in w for w in est.warnings)
    # 通用餐饮基准日客流 70/120/190，无竞争/可达修正
    assert est.daily_customers.low == pytest.approx(70.0, abs=0.01)
    assert est.daily_customers.base == pytest.approx(120.0, abs=0.01)
    assert est.daily_customers.high == pytest.approx(190.0, abs=0.01)


def test_missing_index_returns_uncalibrated_with_warning():
    snap = _strip_consumption(_clean_snapshot(800.0))
    snap.daily_traffic = {}
    snap.demographics.pop("uv_index", None)
    snap.visitor_profile.pop("uv_index", None)
    est = estimate(snap, UserProfile(category="奶茶", store_type="mall"))
    assert est.calibration == "uncalibrated"
    assert est.capture_rate is None
    assert est.extra["site_index"] is None
    assert any("未校准" in w for w in est.warnings)
    assert any("缺少客流指数" in w for w in est.warnings)
    # 品类基准 100/145/200（无竞争/可达修正）
    assert est.daily_customers.base == pytest.approx(145.0, abs=0.01)


def test_missing_daily_traffic_falls_back_to_uv_index_with_warning():
    snap = _clean_snapshot(800.0)
    snap.daily_traffic = {}
    snap.demographics["uv_index"] = 400.0
    snap.visitor_profile.pop("uv_index", None)
    est = estimate(
        snap,
        UserProfile(category="奶茶", store_type="mall"),
        params=CostParams(extras={"anchor_traffic_index": 800.0}),
    )
    assert est.calibration == "category_benchmark"
    assert est.extra["site_index_source_kind"] == "uv_index"
    assert est.extra["site_index"] == pytest.approx(400.0)
    assert any("uv_index" in w for w in est.warnings)
    # 相对热度 = (400 / 800)^0.8
    expected_heat = (400.0 / 800.0) ** 0.8
    assert est.relative_heat.base == pytest.approx(expected_heat, abs=0.002)


def test_category_benchmark_override_via_extras():
    snap = _strip_consumption(_clean_snapshot(800.0))
    params = CostParams(
        extras={
            "category_benchmark": {
                "label": "自定义测试品类",
                "daily_customers": {"low": 10, "base": 20, "high": 30},
                "average_order_value": {"low": 5, "base": 8, "high": 10},
                "anchor_traffic_index": 800.0,
            }
        }
    )
    est = estimate(snap, UserProfile(category="奶茶", store_type="mall"), params=params)
    assert est.extra["category_override"] is True
    assert est.extra["category_label"] == "自定义测试品类"
    assert est.calibration == "category_benchmark"
    # 相对热度 = 800/800 = 1.0，区间 ±15% → 日客流 low=10×0.85, base=20×1.0, high=30×1.15
    assert est.daily_customers.low == pytest.approx(10.0 * 0.85, abs=0.01)
    assert est.daily_customers.base == pytest.approx(20.0, abs=0.01)
    assert est.daily_customers.high == pytest.approx(30.0 * 1.15, abs=0.01)
    assert est.average_order_value.base == pytest.approx(8.0, abs=0.01)
    # 覆盖基准属于用户/上层输入来源
    assert any(s.kind == "user" and "自定义品类基准" in s.label for s in est.sources)


def test_invalid_category_benchmark_override_raises_chinese_error():
    params = CostParams(
        extras={
            "category_benchmark": {
                "daily_customers": {"low": 100, "base": 50, "high": 20},
                "average_order_value": {"low": 10, "base": 15, "high": 20},
            }
        }
    )
    with pytest.raises(RiaValidationError) as exc:
        estimate(sample_snapshot_mall(), UserProfile(category="奶茶"), params=params)
    assert "low ≤ base ≤ high" in str(exc.value)


def test_missing_competition_and_reach_yield_neutral_adjustments_with_warnings():
    snap = _clean_snapshot(800.0)
    est = estimate(
        snap,
        UserProfile(category="奶茶", store_type="mall"),
        params=CostParams(extras={"anchor_traffic_index": 800.0}),
    )
    assert est.competition_adjustment.low == est.competition_adjustment.base == 1.0
    assert est.competition_adjustment.high == 1.0
    assert est.reach_adjustment.low == est.reach_adjustment.base == 1.0
    assert est.reach_adjustment.high == 1.0
    assert any("缺少竞争数据" in w for w in est.warnings)
    assert any("缺少步行可达圈" in w for w in est.warnings)
    # 基准锚点=800，站点指数=800 → 相对热度=1，日客流=145
    assert est.relative_heat.base == pytest.approx(1.0, abs=0.001)
    assert est.daily_customers.base == pytest.approx(145.0, abs=0.01)
    assert est.capture_rate.base == pytest.approx(145.0 / 800.0, abs=0.0005)


def test_assumptions_each_have_nonempty_source_ref():
    est = estimate(sample_snapshot_mall(), UserProfile(category="奶茶", store_type="mall"))
    assert len(est.assumptions) >= 8
    for assumption in est.assumptions:
        assert assumption.text
        assert isinstance(assumption.source, SourceRef)
        assert assumption.source.kind in ("user", "public", "mcp", "benchmark", "assumption")
        assert assumption.source.label
