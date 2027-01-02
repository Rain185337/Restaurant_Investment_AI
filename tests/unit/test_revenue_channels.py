"""P1-1 双渠道营收拆分与产能上限单测（P1-AC-1 / P1-AC-2）。

覆盖：
- 品类配置：7 个品类的 channel_defaults / capacity / seasonality_curve 均存在；
- 双渠道拆分：堂食 + 外卖单量/营收、外卖客单价系数、骑行可达修正（含缺失回落 1.0 + 警告）；
- 产能上限：Q_max = min(面积 × c_sqm, 员工 × c_emp)、仅诊断 vs cap_at_capacity 封顶；
- 兼容性：channel_model 未开启时 estimate() 数值与 P0 逐位一致。
"""
from __future__ import annotations

import copy

import pytest

from ria.contracts import CostParams, RangeValue, SiteSnapshot, SiteSpec, UserProfile
from ria.location import MockLocationProvider
from ria.revenue import channels, estimate
from ria.scenarios import build_plan_draft

MONTH = "202609"


@pytest.fixture(scope="module")
def snapshots():
    provider = MockLocationProvider()
    sites = provider.resolve_sites("成都春熙路", city="成都")
    by_type = {s.type: s for s in sites}
    return {
        "mall": provider.fetch_snapshot(by_type["mall"], MONTH),
        "community": provider.fetch_snapshot(by_type["community"], MONTH),
    }


def _profile(store_type="mall", **overrides):
    values = dict(
        budget=300000.0, city="成都", business_district="春熙路", category="奶茶",
        brand="示例奶茶", store_type=store_type, experience="first_time",
        involvement="full_time", risk_preference="conservative",
    )
    values.update(overrides)
    return UserProfile(**values)


def _params(store_type="mall", profile=None):
    profile = profile or _profile(store_type)
    params = build_plan_draft(store_type, profile).params
    params = copy.deepcopy(params)
    params.extras = {**dict(params.extras or {}), "defaults_used": True}
    return params


# ---------------------------------------------------------------------------
# 配置与规范化
# ---------------------------------------------------------------------------


def test_category_p1_config_all_categories_complete():
    keys = ["milk_tea", "coffee", "fast_food", "hotpot", "breakfast", "bakery", "generic"]
    for key in keys:
        cfg = channels.resolve_category_p1_config(key)
        channel = cfg["channel_defaults"]
        cap = cfg["capacity"]
        assert channel["delivery_aov_multiplier"] > 0
        assert 0 <= channel["delivery_commission_rate_default"] <= 1
        assert channel["packaging_cost_per_order"] >= 0
        assert channel["bike_area_reference_km2"] > 0
        assert isinstance(channel["default_delivery_share"], dict)
        assert cap["max_orders_per_sqm_day"] > 0
        assert cap["max_orders_per_employee_day"] > 0
        curve = cfg["seasonality_curve"]
        assert len(curve) == 12 and abs(sum(curve) / 12 - 1.0) < 1e-4


def test_resolve_category_key_and_fallback():
    assert channels.resolve_category_key("奶茶") == "milk_tea"
    assert channels.resolve_category_key("milk_tea") == "milk_tea"
    assert channels.resolve_category_key("火锅") == "hotpot"
    assert channels.resolve_category_key("") == "generic"
    assert channels.resolve_category_key("不存在品类") == "generic"
    assert channels.resolve_category_key(None) == "generic"


def test_resolve_delivery_share_store_type_and_override():
    defaults = channels.resolve_category_p1_config("milk_tea")["channel_defaults"]
    share, src = channels.resolve_delivery_share(defaults, "mall")
    assert share == pytest.approx(0.25) and src == "category_default:mall"
    share_c, src_c = channels.resolve_delivery_share(defaults, "community")
    assert share_c == pytest.approx(0.40) and src_c == "category_default:community"
    share_o, src_o = channels.resolve_delivery_share(defaults, "mall", 0.5)
    assert share_o == pytest.approx(0.5) and src_o == "override"
    share_clamped, _ = channels.resolve_delivery_share(defaults, "mall", 1.8)
    assert share_clamped == pytest.approx(1.0)
    share_neg, _ = channels.resolve_delivery_share(defaults, "mall", -0.3)
    assert share_neg == pytest.approx(0.0)
    share_unknown, src_unknown = channels.resolve_delivery_share(defaults, "boat")
    assert share_unknown == pytest.approx(0.30) and src_unknown == "category_default:default"
    # 非映射/非数值配置回落模块默认
    share_fb, _ = channels.resolve_delivery_share({}, None)
    assert 0 <= share_fb <= 1


def test_normalize_channel_model_overrides_defaults_and_invalid():
    cfg = channels.normalize_channel_model_overrides(
        {"enabled": "是", "delivery_share": "0.35"}, store_type="community", category_key="奶茶"
    )
    assert cfg["enabled"] is True
    assert cfg["delivery_share"] == pytest.approx(0.35)
    assert cfg["delivery_aov_multiplier"] > 0
    assert cfg["delivery_commission_rate"] == pytest.approx(0.20)
    assert cfg["packaging_cost_per_order"] == pytest.approx(1.2)
    assert cfg["cap_at_capacity"] is False
    # 非法值回落默认；bike_minutes 非正回落默认 10
    bad = channels.normalize_channel_model_overrides(
        {
            "enabled": True,
            "delivery_aov_multiplier": "abc",
            "delivery_commission_rate": 5,
            "packaging_cost_per_order": -3,
            "bike_minutes": 0,
            "bike_area_reference_km2": None,
        },
        store_type="mall",
        category_key="milk_tea",
    )
    assert bad["delivery_commission_rate"] == pytest.approx(1.0)
    assert bad["packaging_cost_per_order"] == 0.0
    assert bad["bike_minutes"] == 10.0
    assert bad["bike_area_reference_km2"] == pytest.approx(5.0)
    # 非映射输入 → 未开启
    assert channels.normalize_channel_model_overrides(None, store_type="mall", category_key="milk_tea")["enabled"] is False
    assert channels.normalize_channel_model_overrides("oops", store_type="mall", category_key="milk_tea")["enabled"] is False


# ---------------------------------------------------------------------------
# 骑行可达修正
# ---------------------------------------------------------------------------


def test_bike_reach_factor_monotonic_and_clamped():
    def snap_with_bike(area):
        return SiteSnapshot(
            site=SiteSpec(id="b", name="b", type="community", radius_m=1000.0, month=MONTH, is_mock=True),
            reach={"bike": {"10": area}} if area is not None else {"walk": {"10": 0.6}},
            month=MONTH, is_mock=True,
        )

    factors = []
    for area in (1.0, 2.5, 5.0, 10.0, 100.0):
        out = channels.compute_bike_reach_factor(snap_with_bike(area), reference_km2=5.0)
        factors.append(out["factor"])
        assert 0.85 <= out["factor"] <= 1.15
        assert out["available"] is True
    # 单调不减（AC-2 ①）
    assert all(b >= a - 1e-9 for a, b in zip(factors, factors[1:]))
    assert factors[2] == pytest.approx(1.0, abs=1e-6)  # 参考面积 → 1.0
    assert factors[4] == pytest.approx(1.15)  # 上限夹紧
    assert factors[0] == pytest.approx(0.85)  # 下限夹紧
    # 缺失 → 1.0 + 警告
    missing = channels.compute_bike_reach_factor(snap_with_bike(None))
    assert missing["factor"] == 1.0 and missing["available"] is False
    assert "缺少骑行可达圈" in missing["warning"]
    # 夹紧时给出提示
    clamped = channels.compute_bike_reach_factor(snap_with_bike(100.0), reference_km2=5.0)
    assert "夹紧" in clamped["warning"]


def test_bike_reach_factor_uses_snapshot_reach_helper_and_minutes_fallback():
    snap = SiteSnapshot(
        site=SiteSpec(id="b", name="b", type="community", radius_m=1000.0, month=MONTH, is_mock=True),
        reach={"bike": {"10": 3.0, "15": 6.0}},
        month=MONTH, is_mock=True,
    )
    out10 = channels.compute_bike_reach_factor(snap, minutes=10)
    out15 = channels.compute_bike_reach_factor(snap, minutes=15)
    assert out15["bike_area_km2"] == pytest.approx(6.0)
    assert out15["factor"] > out10["factor"]
    # 超过最大分钟档 → 取最大档位
    out30 = channels.compute_bike_reach_factor(snap, minutes=30)
    assert out30["bike_area_km2"] == pytest.approx(6.0)
    # 非 SiteSnapshot → 视为缺失
    none_snap = channels.compute_bike_reach_factor(None)
    assert none_snap["factor"] == 1.0 and none_snap["available"] is False


# ---------------------------------------------------------------------------
# 产能上限
# ---------------------------------------------------------------------------


def test_capacity_limit_area_and_employee():
    only_area = channels.compute_capacity_limit(30.0, 0, category_key="milk_tea")
    assert only_area["max_daily_orders"] == pytest.approx(30 * 14.0)
    assert only_area["limiting_factor"] == "area"
    assert only_area["employee_capacity"] is None

    only_emp = channels.compute_capacity_limit(0, 2, category_key="milk_tea")
    assert only_emp["max_daily_orders"] == pytest.approx(2 * 120.0)
    assert only_emp["limiting_factor"] == "employee"

    both = channels.compute_capacity_limit(30.0, 1, category_key="milk_tea")
    assert both["max_daily_orders"] == pytest.approx(120.0)
    assert both["limiting_factor"] == "employee"
    assert both["area_capacity"] == pytest.approx(420.0)

    tie = channels.compute_capacity_limit(30.0, 3.5, category_key="milk_tea")
    assert tie["limiting_factor"] == "area_and_employee"

    # 覆盖参数
    overridden = channels.compute_capacity_limit(
        30.0, 0, category_key="milk_tea", overrides={"max_orders_per_sqm_day": 10.0}
    )
    assert overridden["max_daily_orders"] == pytest.approx(300.0)

    # 面积/员工都为 0 → 不可用
    empty = channels.compute_capacity_limit(0, 0, category_key="milk_tea")
    assert empty["max_daily_orders"] is None
    info = channels.evaluate_capacity(RangeValue(10, 20, 30), empty)
    assert info["available"] is False and info["exceeded"] == "none"
    assert "未计算产能上限" in info["note"]


def test_capacity_exceeded_and_cap_at_capacity():
    limit = channels.compute_capacity_limit(30.0, 1, category_key="milk_tea")  # Qmax = 120
    rv = RangeValue(80, 150, 200, unit="人/日")
    diag = channels.evaluate_capacity(rv, limit, cap_at_capacity=False)
    assert diag["exceeded"] == "base" and diag["exceeded_level"] == "high"
    assert diag["utilization_ratio"] == pytest.approx(150 / 120, abs=1e-4)
    assert diag["capped"] is False and any("超过门店产能上限" in w for w in diag["warnings"])

    capped = channels.evaluate_capacity(rv, limit, cap_at_capacity=True)
    assert capped["capped"] is True
    assert capped["capped_daily_range"] == {"low": 80.0, "base": 120.0, "high": 120.0}
    assert any("封顶" in w for w in capped["warnings"])
    clipped = channels.cap_daily_range(rv, 120.0, note="原说明")
    assert (clipped.low, clipped.base, clipped.high) == (80.0, 120.0, 120.0)
    assert "Q_max=120.00" in clipped.note and "原说明" in clipped.note

    # 仅高档超载 → medium（high_only）
    rv_high = RangeValue(60, 100, 200, unit="人/日")
    high_only = channels.evaluate_capacity(rv_high, limit)
    assert high_only["exceeded"] == "high_only"
    assert high_only["exceeded_level"] == "medium"

    # 未超载
    ok = channels.evaluate_capacity(RangeValue(40, 80, 120), limit)
    assert ok["exceeded"] == "none" and ok["warnings"] == []


def test_cap_daily_range_no_change_when_below():
    rv = RangeValue(10, 20, 30, unit="人/日", note="n")
    out = channels.cap_daily_range(rv, 100.0)
    assert (out.low, out.base, out.high) == (10.0, 20.0, 30.0)
    assert "封顶" not in out.note


# ---------------------------------------------------------------------------
# 双渠道拆分 & estimate 集成
# ---------------------------------------------------------------------------


def test_evaluate_channels_disabled_keeps_defaults():
    out = channels.evaluate_channels(
        snapshot=None,
        category_key="milk_tea",
        store_type="mall",
        days=30.0,
        daily_range=RangeValue(100, 150, 200, unit="人/日"),
        aov_range=RangeValue(12, 16, 22, unit="元/人"),
        channel_model=None,
    )
    assert out["enabled"] is False
    assert out["delivery_share"] == pytest.approx(0.25)
    assert "双渠道未开启" in out["note"]
    # 各档总营收 = 堂食 + 外卖
    for level in ("low", "base", "high"):
        lv = out["levels"][level]
        assert lv["monthly_revenue"] == pytest.approx(
            lv["dine_in_monthly_revenue"] + lv["delivery_monthly_revenue"], abs=0.02
        )


def test_estimate_channels_enabled_split_and_bike_effect(snapshots):
    profile = _profile("mall")
    params = _params("mall", profile)
    base = estimate(snapshots["mall"], profile, params)
    # 未开启时 extra 不含 channels，且月度营收与 P0 公式一致
    assert "channels" not in base.extra
    assert base.monthly_revenue.base == pytest.approx(
        base.daily_customers.base * base.average_order_value.base * 30.0, abs=0.02
    )

    params_on = copy.deepcopy(params)
    params_on.extras["channel_model"] = {
        "enabled": True,
        "delivery_share": 0.40,
        "delivery_aov_multiplier": 1.10,
        "delivery_commission_rate": 0.20,
        "packaging_cost_per_order": 1.5,
    }
    est = estimate(snapshots["mall"], profile, params_on)
    ch = est.extra["channels"]
    assert ch["enabled"] is True
    assert ch["delivery_share"] == pytest.approx(0.40)
    assert ch["delivery_aov_multiplier"] == pytest.approx(1.10)
    assert ch["bike_area_km2"] == pytest.approx(6.74)
    expected_bike = (6.74 / 5.0) ** 0.20
    assert ch["bike_reach_factor"] == pytest.approx(expected_bike, abs=1e-3)
    for level in ("low", "base", "high"):
        lv = ch["levels"][level]
        assert lv["monthly_revenue"] == pytest.approx(
            lv["dine_in_monthly_revenue"] + lv["delivery_monthly_revenue"], abs=0.02
        )
        assert lv["delivery_monthly_revenue"] > lv["dine_in_monthly_revenue"] * 0.3
    # estimate 月营收区间 = 双渠道各档
    assert est.monthly_revenue.base == pytest.approx(ch["monthly_revenue_levels"]["base"], abs=0.02)
    assert any(a.field == "channels" for a in est.assumptions)
    assert est.monthly_revenue.source is not None

    # 骑行可达面积越大 → 外卖营收越高（单调）
    small = copy.deepcopy(params)
    small.extras["channel_model"] = {"enabled": True, "delivery_share": 0.4}
    snap_small = copy.deepcopy(snapshots["mall"])
    snap_small.reach["bike"] = {"10": 1.0}
    snap_large = copy.deepcopy(snapshots["mall"])
    snap_large.reach["bike"] = {"10": 20.0}
    est_small = estimate(snap_small, profile, small)
    est_large = estimate(snap_large, profile, small)
    assert (
        est_large.extra["channels"]["monthly_delivery_revenue"]
        > est_small.extra["channels"]["monthly_delivery_revenue"]
    )

    # 缺失骑行圈 → 修正 1.0 + 警告
    snap_nobike = copy.deepcopy(snapshots["mall"])
    snap_nobike.reach.pop("bike", None)
    est_nobike = estimate(snap_nobike, profile, params_on)
    assert est_nobike.extra["channels"]["bike_reach_factor"] == 1.0
    assert any("缺少骑行可达圈" in w for w in est_nobike.warnings)


def test_estimate_channels_disabled_explicit_equals_p0(snapshots):
    profile = _profile("mall")
    params = _params("mall", profile)
    est_p0 = estimate(snapshots["mall"], profile, params)
    params_off = copy.deepcopy(params)
    params_off.extras["channel_model"] = {"enabled": False, "delivery_share": 0.9}
    est_off = estimate(snapshots["mall"], profile, params_off)
    assert est_off.monthly_revenue.base == pytest.approx(est_p0.monthly_revenue.base, abs=1e-9)
    assert est_off.daily_customers.base == pytest.approx(est_p0.daily_customers.base, abs=1e-9)
    assert "channels" not in est_off.extra


def test_estimate_capacity_diagnostic_always_present(snapshots):
    profile = _profile("mall")
    params = _params("mall", profile)
    est = estimate(snapshots["mall"], profile, params)
    cap = est.extra["capacity"]
    assert cap["available"] is True
    assert cap["max_daily_orders"] > 0
    assert cap["exceeded"] == "none"
    assert cap["cap_at_capacity"] is False
    assert any(a.field == "capacity" for a in est.assumptions)

    # 强行让日客流超过 Qmax：给一个显式锚点抬高相对热度 + 小面积/1 员工
    params_small = copy.deepcopy(params)
    params_small.store_area = 10.0
    params_small.employees = 1
    params_small.extras["anchor_traffic_index"] = 1.0  # 显式锚点放大小尺度指数比值
    est_ex = estimate(snapshots["mall"], profile, params_small)
    cap_ex = est_ex.extra["capacity"]
    assert cap_ex["exceeded"] in ("base", "high_only")
    assert any("超过门店产能上限" in w for w in est_ex.warnings)

    # 开启 cap_at_capacity → 日客流被严格封顶在 Q_max，并写入警告/假设说明
    params_cap = copy.deepcopy(params_small)
    params_cap.extras["channel_model"] = {"enabled": False, "cap_at_capacity": True}
    est_cap = estimate(snapshots["mall"], profile, params_cap)
    qmax = est_cap.extra["capacity"]["max_daily_orders"]
    assert est_cap.daily_customers.base == pytest.approx(qmax)
    assert est_cap.daily_customers.high == pytest.approx(qmax)
    assert any("封顶" in w for w in est_cap.warnings)


def test_estimate_capacity_via_extras_overrides(snapshots):
    profile = _profile("community")
    params = _params("community", profile)
    params.extras["capacity"] = {
        "max_orders_per_sqm_day": 1.0,
        "max_orders_per_employee_day": 1.0,
    }
    est = estimate(snapshots["community"], profile, params)
    cap = est.extra["capacity"]
    # 很小上限 → 必定触发超载
    assert cap["max_daily_orders"] == pytest.approx(min(params.store_area, params.employees))
    assert cap["exceeded"] in ("base", "high_only")


def test_channel_calc_payload_roundtrip(snapshots):
    profile = _profile("mall")
    params = _params("mall", profile)
    params.extras["channel_model"] = {"enabled": True}
    est = estimate(snapshots["mall"], profile, params)
    payload = channels.channel_calc_payload(est.extra["channels"])
    assert payload["enabled"] is True
    assert payload["delivery_share"] == pytest.approx(0.25)
    assert payload["bike_reach_factor"] == pytest.approx(est.extra["channels"]["bike_reach_factor"])
    assert payload["monthly_delivery_revenue"] == pytest.approx(
        est.extra["channels"]["monthly_delivery_revenue"], abs=0.02
    )
    assert payload["delivery_commission_rate"] == pytest.approx(0.20)
    assert payload["packaging_cost_per_order"] == pytest.approx(1.2)


def test_channels_helper_edges_and_config_fallbacks(monkeypatch):
    # 私有辅助边界
    assert channels._as_float(object()) is None
    assert channels._as_float("bad") is None
    assert channels._as_float("3.5") == 3.5
    assert channels._as_bool("true") is True
    assert channels._as_bool(0) is False
    assert channels._clamp(5.0, 10.0, 1.0) == 5.0
    # 品类配置缺失 channel/capacity/无效 seasonality → 兜底默认
    import ria.revenue.fit as fit_mod

    monkeypatch.setattr(
        fit_mod,
        "resolve_category_profile",
        lambda key: {"label": "x", "seasonality_curve": [1.0] * 11},
    )
    cfg = channels.resolve_category_p1_config("milk_tea")
    assert cfg["channel_defaults"]["delivery_aov_multiplier"] == pytest.approx(1.10)
    assert cfg["capacity"]["max_orders_per_sqm_day"] == pytest.approx(8.0)
    assert cfg["seasonality_curve"] == [1.0] * 12
    monkeypatch.setattr(
        fit_mod,
        "resolve_category_profile",
        lambda key: {"label": "x", "seasonality_curve": ["bad"] * 12},
    )
    assert channels.resolve_category_p1_config("coffee")["seasonality_curve"] == [1.0] * 12


def test_resolve_delivery_share_fallback_branches():
    # 映射里该店型为 None → 落到 default；映射无 default → 落到 raw 数值；全无 → 模块默认
    defaults = {"default_delivery_share": {"mall": None, "default": None, "community": 0.45}}
    share, src = channels.resolve_delivery_share(defaults, "community")
    assert share == pytest.approx(0.45) and src == "category_default:community"
    share2, src2 = channels.resolve_delivery_share({"default_delivery_share": 0.33}, "mall")
    assert share2 == pytest.approx(0.33) and src2 == "category_default"
    share3, src3 = channels.resolve_delivery_share(
        {"default_delivery_share": {"mall": None}}, "mall"
    )
    assert share3 == pytest.approx(0.30) and src3 == "module_default"
    # 非映射且非法 → 模块默认
    share4, src4 = channels.resolve_delivery_share({"default_delivery_share": "bad"}, "mall")
    assert share4 == pytest.approx(0.30) and src4 == "module_default"


def test_normalize_channel_overrides_defaults_paths():
    cfg = channels.normalize_channel_model_overrides(
        {
            "enabled": 1,
            "delivery_share": 0.2,
            "packaging_cost_per_order": None,
            "bike_area_reference_km2": 0,
            "delivery_aov_multiplier": None,
            "delivery_commission_rate": None,
            "cap_at_capacity": "yes",
        },
        store_type="mall",
        category_key="milk_tea",
    )
    assert cfg["enabled"] is True and cfg["cap_at_capacity"] is True
    assert cfg["packaging_cost_per_order"] == pytest.approx(1.2)
    assert cfg["bike_area_reference_km2"] == pytest.approx(5.0)
    assert cfg["delivery_aov_multiplier"] == pytest.approx(1.1)
    assert cfg["delivery_commission_rate"] == pytest.approx(0.2)
    # enabled 为非字符串/非数值类型 → False
    assert channels.normalize_channel_model_overrides(
        {"enabled": []}, store_type="mall", category_key="milk_tea"
    )["enabled"] is False


def test_capacity_limit_with_capacity_cfg_and_overrides():
    out = channels.compute_capacity_limit(
        30.0,
        0,
        category_key="milk_tea",
        capacity_cfg={"max_orders_per_sqm_day": 5.0, "max_orders_per_employee_day": "bad"},
        overrides={"max_orders_per_sqm_day": 4.0},
    )
    assert out["max_daily_orders"] == pytest.approx(120.0)
    assert out["max_orders_per_sqm_day"] == pytest.approx(4.0)
    # 低于上限但开启封顶 → capped=True 且无封顶警告
    limit = channels.compute_capacity_limit(30.0, 2, category_key="milk_tea")
    low = channels.evaluate_capacity(RangeValue(10, 20, 30), limit, cap_at_capacity=True)
    assert low["capped"] is True and low["warnings"] == []
