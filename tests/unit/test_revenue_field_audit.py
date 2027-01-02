"""P1-3 线下实地踩点回填与微观校准单测（P1-AC-5 / P1-AC-6）。

覆盖：
- 物业硬件一票否决（fire_safety / exhaust_and_env / power / drainage / rider_access 关键风险）；
- 微观曝光 4 项 1~5 分评分 → 修正系数 [0.75, 1.15]（3 分 = 1.00，缺维度重归一化）；
- 过路客流漏斗（日客流/高峰小时折算）× 曝光 × 进店转化 → field_audit 日客流公式误差 < 0.5 人/日；
- 竞品小票对标（相对折算系数 0.70/0.85/1.00 + 曝光）；
- 优先级 reference_store > field_audit > category_benchmark > peer_relative > district_relative > uncalibrated；
- 物业硬伤 → PROPERTY_COMPLIANCE_BLOCK(high) → 三层门禁强制 red_blocked；
- 实地来源 source.kind == "user"，不再触发 LOCATION_UNCALIBRATED。
"""
from __future__ import annotations

import copy
import json

import pytest

from ria.calc.engine import compute
from ria.contracts import RangeValue, ReferenceStore, SiteSnapshot, SiteSpec, SourceRef, UserProfile
from ria.location import MockLocationProvider
from ria.report.builder import build_report
from ria.report.reverse_stress import evaluate_reverse_stress  # noqa: F401
from ria.report.risks import classify_risk_tiers, evaluate_risks
from ria.report.rules import apply_profile_rules
from ria.revenue import estimate, estimate_batch
from ria.revenue import field_audit as fa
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


def _profile(store_type="community", **overrides):
    values = dict(
        budget=300000.0, city="成都", business_district="建设路", category="奶茶",
        brand="示例奶茶", store_type=store_type, experience="first_time",
        involvement="full_time", risk_preference="conservative",
    )
    values.update(overrides)
    return UserProfile(**values)


def _params(store_type="community", profile=None):
    profile = profile or _profile(store_type)
    params = copy.deepcopy(build_plan_draft(store_type, profile).params)
    params.extras = {**dict(params.extras or {}), "defaults_used": True}
    return params


# ---------------------------------------------------------------------------
# 物业硬件检查
# ---------------------------------------------------------------------------


def test_property_fire_safety_false_blocks():
    out = fa.evaluate_property_checks({"fire_safety": False}, category_key="milk_tea")
    assert out["provided"] is True
    assert out["blocked"] is True and out["blocking_count"] == 1
    assert out["violations"][0]["key"] == "fire_safety"
    assert "不可整改" in out["warnings"][-1]
    # 所有必检项缺失时给未核实提示（不阻塞）
    missing = fa.evaluate_property_checks({"fire_safety": True}, category_key="milk_tea")
    assert missing["blocked"] is False
    assert any("尚未核实" in w for w in missing["warnings"])
    # 未回填任何物业项 → 不产生提示
    empty = fa.evaluate_property_checks(None, category_key="milk_tea")
    assert empty["provided"] is False and empty["warnings"] == []


def test_property_string_statuses_and_remediable():
    out = fa.evaluate_property_checks(
        {
            "fire_safety": "通过",
            "exhaust_and_env": "可整改",
            "power_capacity": "不合格",
            "water_drainage": "pass",
        },
        category_key="fast_food",
    )
    assert out["blocked"] is True
    assert [v["key"] for v in out["violations"]] == ["power_capacity"]
    assert [v["key"] for v in out["remediable"]] == ["exhaust_and_env"]
    # 数值/None/未知
    statuses = fa.evaluate_property_checks(
        {"fire_safety": 1, "power_capacity": 0, "water_drainage": None, "exhaust_and_env": "???"},
        category_key="milk_tea",
    )
    assert statuses["checks"]["fire_safety"]["status"] == "pass"
    assert statuses["checks"]["power_capacity"]["status"] == "fail_blocking"
    assert statuses["checks"]["water_drainage"]["status"] == "unknown"
    assert statuses["checks"]["exhaust_and_env"]["status"] == "unknown"


def test_property_exhaust_required_by_category_only():
    # 奶茶：排烟为可选项，False 不阻塞（给提示）
    milk = fa.evaluate_property_checks(
        {"fire_safety": True, "exhaust_and_env": False, "power_capacity": True, "water_drainage": True},
        category_key="milk_tea",
    )
    assert milk["blocked"] is False
    assert milk["checks"]["exhaust_and_env"]["applicable"] is False
    assert any("非必检项" in w for w in milk["warnings"])
    # 火锅：排烟必检 → False 直接红线
    hotpot = fa.evaluate_property_checks(
        {"fire_safety": True, "exhaust_and_env": False, "power_capacity": True, "water_drainage": True},
        category_key="hotpot",
    )
    assert hotpot["blocked"] is True
    assert [v["key"] for v in hotpot["violations"]] == ["exhaust_and_env"]


def test_property_rider_access_key_risk_not_blocking():
    # 外卖占比 25% < 30% → 非关键风险，仅提示
    low = fa.evaluate_property_checks(
        {"fire_safety": True, "power_capacity": True, "water_drainage": True, "rider_access": False},
        category_key="milk_tea",
        delivery_share=0.25,
    )
    assert low["blocked"] is False
    assert low["checks"]["rider_access"]["applicable"] is False
    assert low["key_risks"] == []
    # 外卖占比 40% ≥ 30% → 关键风险（不触发一票否决）
    high = fa.evaluate_property_checks(
        {"fire_safety": True, "power_capacity": True, "water_drainage": True, "rider_access": False},
        category_key="milk_tea",
        delivery_share=0.40,
    )
    assert high["blocked"] is False
    assert [k["key"] for k in high["key_risks"]] == ["rider_access"]
    assert any("关键风险" in w for w in high["warnings"])


# ---------------------------------------------------------------------------
# 微观曝光评分
# ---------------------------------------------------------------------------


def test_micro_exposure_neutral_min_max():
    neutral = fa.evaluate_micro_exposure(
        {"visibility_cone": 3, "main_flow_side": 3, "storefront_width_access": 3, "sun_shade_side": 3}
    )
    assert neutral["provided"] is True
    assert neutral["score"] == pytest.approx(3.0)
    assert neutral["factor"] == pytest.approx(1.0) and neutral["neutral"] is True
    worst = fa.evaluate_micro_exposure({k: 1 for k in ("visibility_cone", "main_flow_side", "storefront_width_access", "sun_shade_side")})
    assert worst["factor"] == pytest.approx(0.75)
    best = fa.evaluate_micro_exposure({k: 5 for k in ("visibility_cone", "main_flow_side", "storefront_width_access", "sun_shade_side")})
    assert best["factor"] == pytest.approx(1.15)
    # 超出范围截断到 1~5
    clamp_low = fa.evaluate_micro_exposure({k: -10 for k in best["components"]})
    assert clamp_low["score"] == 1.0
    clamp_high = fa.evaluate_micro_exposure({k: 99 for k in best["components"]})
    assert clamp_high["score"] == 5.0


def test_micro_exposure_weighted_partial_missing_and_empty():
    # 权重 0.35/0.30/0.20/0.15：仅视觉 5 + 主动线 1 → (5*.35+1*.30)/.65 = 3.1538
    partial = fa.evaluate_micro_exposure({"visibility_cone": 5, "main_flow_side": 1})
    assert partial["provided"] is True
    expected = (5 * 0.35 + 1 * 0.30) / 0.65
    assert partial["score"] == pytest.approx(round(expected, 3), abs=1e-3)
    assert set(partial["missing"]) == {"storefront_width_access", "sun_shade_side"}
    assert any("部分维度" in w for w in partial["warnings"])
    assert partial["labels"]["visibility_cone"]
    # 空 / 非映射 → 1.0
    empty = fa.evaluate_micro_exposure({})
    assert empty["provided"] is False and empty["factor"] == 1.0 and empty["score"] is None
    assert fa.evaluate_micro_exposure("bad")["factor"] == 1.0
    # 权重全 0 → 等权
    cfg = copy.deepcopy(fa.load_field_audit_rules_config())
    for key in cfg["micro_exposure"]["weights"]:
        cfg["micro_exposure"]["weights"][key] = 0
    equal = fa.evaluate_micro_exposure({"visibility_cone": 5, "main_flow_side": 1}, rules=cfg)
    assert equal["score"] == pytest.approx(3.0)


def test_micro_exposure_factor_piecewise_increasing():
    scores = []
    for s in (1, 2, 3, 4, 5):
        info = fa.evaluate_micro_exposure({k: s for k in ("visibility_cone", "main_flow_side", "storefront_width_access", "sun_shade_side")})
        scores.append(info["factor"])
    assert scores == sorted(scores)
    assert scores[0] == pytest.approx(0.75) and scores[2] == pytest.approx(1.0) and scores[4] == pytest.approx(1.15)


# ---------------------------------------------------------------------------
# 漏斗转化率与配置加载
# ---------------------------------------------------------------------------


def test_funnel_rates_all_categories_and_fallback():
    for key in ("milk_tea", "coffee", "fast_food", "hotpot", "breakfast", "bakery", "generic"):
        rates = fa.resolve_funnel_rates(key)
        vis = rates["visibility_capture_rate"]
        conv = rates["entry_conversion_rate"]
        assert 0 < vis["low"] <= vis["base"] <= vis["high"] < 1
        assert 0 < conv["low"] <= conv["base"] <= conv["high"] < 1
        assert rates["peak_to_daily_effective_hours"] > 0
    # 未知品类回落 generic
    assert fa.resolve_funnel_rates("unknown") == fa.resolve_funnel_rates("generic")
    # 畸形配置回落默认
    cfg = {"funnel_rates": {"categories": {"generic": {"visibility_capture_rate": "bad"}}}}
    fallback = fa.resolve_funnel_rates("generic", rules=cfg)
    assert fallback["visibility_capture_rate"]["base"] == pytest.approx(0.08)
    assert fallback["entry_conversion_rate"]["base"] == pytest.approx(0.18)
    assert fallback["peak_to_daily_effective_hours"] == pytest.approx(8.0)


def test_load_rules_config_env_override_and_missing(tmp_path, monkeypatch):
    custom = tmp_path / "rules.yaml"
    custom.write_text(
        "version: 1\nproperty_checks: {fire_safety: {label: 'X', required_for: all, blocking: true}}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("RIA_FIELD_AUDIT_RULES_PATH", str(custom))
    loaded = fa.load_field_audit_rules_config()
    assert loaded["property_checks"]["fire_safety"]["label"] == "X"
    out = fa.evaluate_property_checks({"fire_safety": False}, category_key="generic", rules=loaded)
    assert out["blocked"] is True
    # 不存在的路径 → 内置默认规则
    monkeypatch.setenv("RIA_FIELD_AUDIT_RULES_PATH", str(tmp_path / "nope.yaml"))
    default = fa.load_field_audit_rules_config()
    assert "fire_safety" in default["property_checks"]
    # merge_field_audit_raw
    assert fa.merge_field_audit_raw(None, "bad") is None
    merged = fa.merge_field_audit_raw({"a": 1}, None, {"b": 2, "a": 3})
    assert merged == {"a": 3, "b": 2}


# ---------------------------------------------------------------------------
# 实地踩点评估（纯函数）
# ---------------------------------------------------------------------------


def test_evaluate_field_audit_footfall_formula_exact():
    rules = fa.load_field_audit_rules_config()
    vis = rules["funnel_rates"]["categories"]["milk_tea"]["visibility_capture_rate"]
    conv = rules["funnel_rates"]["categories"]["milk_tea"]["entry_conversion_rate"]
    raw = {
        "daily_effective_footfall": 5000.0,
        "micro_exposure": {k: 3 for k in rules["micro_exposure"]["weights"]},
        "mode": "footfall_funnel",
    }
    out = fa.evaluate_field_audit(raw, category_key="milk_tea")
    assert out["mode"] == "footfall_funnel"
    rv = out["daily_range"]
    assert rv is not None
    assert rv.base == pytest.approx(5000 * vis["base"] * 1.0 * conv["base"], abs=0.01)
    assert rv.low == pytest.approx(5000 * vis["low"] * 1.0 * conv["low"], abs=0.01)
    assert rv.high == pytest.approx(5000 * vis["high"] * 1.0 * conv["high"], abs=0.01)
    assert rv.source is not None and rv.source.kind == "user"
    assert any(a.field == "field_audit_daily_customers" for a in out["assumptions"])
    assert out["daily_meta"]["exposure_factor"] == pytest.approx(1.0)
    # 曝光系数进入漏斗公式
    raw2 = copy.deepcopy(raw)
    raw2["micro_exposure"] = {k: 5 for k in rules["micro_exposure"]["weights"]}
    out2 = fa.evaluate_field_audit(raw2, category_key="milk_tea")
    assert out2["daily_meta"]["exposure_factor"] == pytest.approx(1.15)
    assert out2["daily_range"].base == pytest.approx(rv.base * 1.15, abs=0.02)


def test_evaluate_field_audit_peak_hourly_and_per_hour():
    raw = {"peak_hourly": {"早上": 100, "中午": 200, "晚上": 300}, "effective_hours": 10}
    out = fa.evaluate_field_audit(raw, category_key="coffee")
    assert out["mode"] == "footfall_funnel"
    assert out["daily_meta"]["effective_footfall"] == pytest.approx(200 * 10)
    assert "peak_hourly" in out["daily_meta"]["footfall_basis"]
    # list 形式 + 默认 8h
    out2 = fa.evaluate_field_audit({"peak_hourly": [100, 300]}, category_key="coffee")
    assert out2["daily_meta"]["effective_footfall"] == pytest.approx(200 * 8)
    # footfall_per_hour
    out3 = fa.evaluate_field_audit({"footfall_per_hour": 50, "effective_hours": 6}, category_key="coffee")
    assert out3["daily_meta"]["effective_footfall"] == pytest.approx(300.0)
    assert "footfall_per_hour" in out3["daily_meta"]["footfall_basis"]
    # 无效计数 → 不校准但有提示
    none = fa.evaluate_field_audit({"daily_effective_footfall": -5, "mode": "footfall_funnel"}, category_key="coffee")
    assert none["mode"] == "none"
    assert none["daily_range"] is None
    assert any("未提供有效客流计数" in w for w in none["warnings"])


def test_evaluate_field_audit_competitor_ticket_defaults_and_levels():
    rules = fa.load_field_audit_rules_config()
    raw = {"competitor_daily_orders": 200.0}
    out = fa.evaluate_field_audit(raw, category_key="milk_tea")
    assert out["mode"] == "competitor_ticket"
    rv = out["daily_range"]
    assert out["daily_meta"]["relative_factor"] == pytest.approx(0.85)
    base = 200 * 0.85 * 1.0
    assert rv.base == pytest.approx(base, abs=0.01)
    assert rv.low == pytest.approx(base * 0.90, abs=0.01)
    assert rv.high == pytest.approx(base * 1.10, abs=0.01)
    assert rv.source.kind == "user"
    # level=low / explicit / 非正回落默认
    low = fa.evaluate_field_audit({"competitor_daily_orders": 200, "relative_factor": "low"}, category_key="milk_tea")
    assert low["daily_meta"]["relative_factor"] == pytest.approx(0.70)
    explicit = fa.evaluate_field_audit({"competitor_daily_orders": 200, "relative_factor": 0.9}, category_key="milk_tea")
    assert explicit["daily_meta"]["relative_factor"] == pytest.approx(0.9)
    level_field = fa.evaluate_field_audit(
        {"competitor_daily_orders": 200, "relative_factor_level": "high"}, category_key="milk_tea"
    )
    assert level_field["daily_meta"]["relative_factor"] == pytest.approx(1.0)
    # 曝光也作用
    with_exp = fa.evaluate_field_audit(
        {"competitor_daily_orders": 200, "micro_exposure": {k: 1 for k in rules["micro_exposure"]["weights"]}},
        category_key="milk_tea",
    )
    assert with_exp["daily_meta"]["relative_factor"] == pytest.approx(0.85)
    assert with_exp["daily_range"].base == pytest.approx(base * 0.75, abs=0.02)
    assert any("竞品对标法为单点反推" in w for w in with_exp["warnings"])


def test_evaluate_field_audit_both_modes_and_explicit_selection():
    raw = {"daily_effective_footfall": 4000.0, "competitor_daily_orders": 150.0}
    auto = fa.evaluate_field_audit(raw, category_key="milk_tea")
    assert auto["mode"] == "footfall_funnel"
    assert any("默认采用过路客流漏斗法" in w for w in auto["warnings"])
    forced = fa.evaluate_field_audit(
        {"daily_effective_footfall": 4000.0, "competitor_daily_orders": 150.0, "mode": "competitor_ticket"},
        category_key="milk_tea",
    )
    assert forced["mode"] == "competitor_ticket"
    assert forced["daily_range"].base == pytest.approx(150 * 0.85, abs=0.02)
    # 指定 mode 但缺对应计数 → 回退可用 mode 或 none
    partial = fa.evaluate_field_audit(
        {"competitor_daily_orders": -1, "mode": "competitor_ticket", "property_checks": {"fire_safety": True}},
        category_key="milk_tea",
    )
    assert partial["mode"] == "property_only"
    assert partial["daily_range"] is None


def test_evaluate_field_audit_property_only_and_exposure_correction_flag():
    rules = fa.load_field_audit_rules_config()
    raw = {
        "property_checks": {"fire_safety": False},
        "micro_exposure": {k: 1 for k in rules["micro_exposure"]["weights"]},
    }
    out = fa.evaluate_field_audit(raw, category_key="milk_tea")
    assert out["mode"] == "property_only"
    assert out["daily_range"] is None
    assert out["property_info"]["blocked"] is True
    assert out["exposure_will_apply"] is True
    assert out["exposure_factor"] == pytest.approx(0.75)
    # 中性曝光 3 分 → 不应用（factor == 1.0）
    neutral_raw = {
        "property_checks": {"fire_safety": True},
        "micro_exposure": {k: 3 for k in rules["micro_exposure"]["weights"]},
    }
    neutral = fa.evaluate_field_audit(neutral_raw, category_key="milk_tea")
    assert neutral["exposure_will_apply"] is False
    # 显式关闭
    off = fa.evaluate_field_audit({**raw, "apply_micro_exposure": False}, category_key="milk_tea")
    assert off["apply_micro_exposure"] is False and off["exposure_will_apply"] is False


def test_to_extra_is_json_serializable():
    rules = fa.load_field_audit_rules_config()
    raw = {
        "property_checks": {"fire_safety": False},
        "micro_exposure": {k: 2 for k in rules["micro_exposure"]["weights"]},
        "daily_effective_footfall": 3000.0,
    }
    out = fa.evaluate_field_audit(raw, category_key="milk_tea")
    extra = fa.to_extra(out)
    json.dumps(extra, ensure_ascii=False)
    assert extra["provided"] is True
    assert extra["mode"] == "footfall_funnel"
    assert extra["property"]["blocked"] is True
    assert extra["daily_range"]["base"] > 0


# ---------------------------------------------------------------------------
# 接入 estimate：6 级优先级 & AC-6
# ---------------------------------------------------------------------------


def test_ac6_field_audit_calibration_formula_and_no_uncalibrated(snapshots):
    profile = _profile("community")
    params = _params("community", profile)
    rules = fa.load_field_audit_rules_config()
    vis = rules["funnel_rates"]["categories"]["milk_tea"]["visibility_capture_rate"]
    conv = rules["funnel_rates"]["categories"]["milk_tea"]["entry_conversion_rate"]
    params.extras["field_audit"] = {
        "property_checks": {"fire_safety": True, "power_capacity": True, "water_drainage": True},
        "micro_exposure": {
            "visibility_cone": 4, "main_flow_side": 4,
            "storefront_width_access": 4, "sun_shade_side": 4,
        },
        "daily_effective_footfall": 4200.0,
        "mode": "footfall_funnel",
    }
    est = estimate(snapshots["community"], profile, params)
    assert est.calibration == "field_audit"
    assert not any("未校准" in w for w in est.warnings)
    exp_factor = fa.evaluate_micro_exposure(params.extras["field_audit"]["micro_exposure"])["factor"]
    expected_base = 4200.0 * vis["base"] * exp_factor * conv["base"]
    assert est.daily_customers.base == pytest.approx(expected_base, abs=0.5)
    assert est.daily_customers.source is not None and est.daily_customers.source.kind == "user"
    assert est.relative_heat is not None and est.relative_heat.base == pytest.approx(1.0)
    # 不再重复乘竞争/可达修正（实测口径）
    assert est.competition_adjustment is not None and est.daily_customers.base == pytest.approx(expected_base, abs=0.5)
    fe = est.extra["field_audit"]
    assert fe["provided"] is True and fe["mode"] == "footfall_funnel"
    assert fe["property"]["blocked"] is False
    assert fe["daily_meta"]["visibility_capture_rate"] == vis
    # sources 包含用户实地来源
    assert any(s.kind == "user" or "实地" in (s.label or "") for s in est.sources)
    fields = {a.field for a in est.assumptions}
    assert {"field_audit_daily_customers", "field_audit_micro_exposure", "field_audit_property"} <= fields

    # 不再触发 LOCATION_UNCALIBRATED 风险
    outcome = apply_profile_rules(profile, params)
    calc = compute(outcome.params, profile, revenue_inputs=est.to_financial_inputs())
    risks = evaluate_risks(profile, calc, revenue=est, snapshot=snapshots["community"], params=outcome.params)
    codes = {r.code for r in risks}
    assert "LOCATION_UNCALIBRATED" not in codes
    # 物业问题未阻断时无 PROPERTY_COMPLIANCE_BLOCK
    assert "PROPERTY_COMPLIANCE_BLOCK" not in codes


def test_calibration_priority_ladder_including_field_audit(snapshots):
    snap = snapshots["community"]
    profile = _profile("community")
    params = _params("community", profile)
    rules = fa.load_field_audit_rules_config()
    field_block = {
        "property_checks": {"fire_safety": True, "power_capacity": True, "water_drainage": True},
        "daily_effective_footfall": 3000.0,
    }
    # 1) 参考店最高：即使有 field_audit 仍为 reference_store
    ref = ReferenceStore(
        daily_customers=150.0, traffic_index=1.0, store_name="同尺度参考店",
        source=SourceRef.user("测试参考店"),
    )
    params_fa = copy.deepcopy(params)
    params_fa.extras["field_audit"] = dict(field_block)
    est_ref = estimate(snap, profile, params_fa, reference_store=ref)
    assert est_ref.calibration == "reference_store"

    # 2) field_audit 高于显式锚点（category_benchmark）
    params_fa_anchor = copy.deepcopy(params_fa)
    params_fa_anchor.extras["anchor_traffic_index"] = 1000.0
    est_fa = estimate(snap, profile, params_fa_anchor)
    assert est_fa.calibration == "field_audit"

    # 3) 无 field_audit 时显式锚点胜出
    params_anchor = copy.deepcopy(params)
    params_anchor.extras["anchor_traffic_index"] = 1000.0
    est_anchor = estimate(snap, profile, params_anchor)
    assert est_anchor.calibration == "category_benchmark"

    # 4) 无锚点/无 field → batch 下 peer_relative
    params_anchor.extras.pop("anchor_traffic_index")
    ests = estimate_batch([snapshots["mall"], snap], profile, params_anchor)
    assert [e.calibration for e in ests] == ["peer_relative", "peer_relative"]
    # field_audit 在 batch 中也优先于 peer_relative
    params_fa_batch = copy.deepcopy(params_anchor)
    params_fa_batch.extras["field_audit"] = dict(field_block)
    ests2 = estimate_batch([snapshots["mall"], snap], profile, params_fa_batch)
    assert ests2[1].calibration == "field_audit"
    # 5) 单点无基准 → uncalibrated（防呆底线）
    est_plain = estimate(snap, profile, params_anchor)
    assert est_plain.calibration == "uncalibrated" and est_plain.relative_heat.base == 1.0


def test_field_audit_merge_sources_params_over_snapshot(snapshots):
    snap = copy.deepcopy(snapshots["community"])
    profile = _profile("community")
    params = _params("community", profile)
    snap.extra["field_audit"] = {
        "property_checks": {"fire_safety": True, "power_capacity": True, "water_drainage": True},
        "daily_effective_footfall": 1000.0,
    }
    # 仅 snapshot 提供 → field_audit
    est1 = estimate(snap, profile, params)
    assert est1.calibration == "field_audit"
    assert est1.extra["field_audit"]["daily_meta"]["effective_footfall"] == pytest.approx(1000.0)
    # params 覆盖同名键（合并）
    params2 = copy.deepcopy(params)
    params2.extras["field_audit"] = {"daily_effective_footfall": 3000.0}
    est2 = estimate(snap, profile, params2)
    assert est2.extra["field_audit"]["daily_meta"]["effective_footfall"] == pytest.approx(3000.0)
    assert est2.daily_customers.base > est1.daily_customers.base


def test_field_audit_competitor_mode_in_estimate(snapshots):
    profile = _profile("community")
    params = _params("community", profile)
    params.extras["field_audit"] = {
        "property_checks": {"fire_safety": True, "power_capacity": True, "water_drainage": True},
        "competitor_daily_orders": 160.0,
        "micro_exposure": {
            "visibility_cone": 4, "main_flow_side": 4,
            "storefront_width_access": 4, "sun_shade_side": 4,
        },
    }
    est = estimate(snapshots["community"], profile, params)
    assert est.calibration == "field_audit"
    meta = est.extra["field_audit"]["daily_meta"]
    assert meta["mode"] == "competitor_ticket"
    expected_base = 160.0 * meta["relative_factor"] * meta["exposure_factor"]
    assert est.daily_customers.base == pytest.approx(expected_base, abs=0.5)


def test_field_audit_exposure_only_gentle_adjustment(snapshots):
    snap = snapshots["community"]
    profile = _profile("community")
    params = _params("community", profile)
    base = estimate(snap, profile, params)
    # 只填曝光评分（1 分 → 0.75 温和修正），未填客流计数
    params_exp = copy.deepcopy(params)
    params_exp.extras["field_audit"] = {
        "property_checks": {"fire_safety": True, "power_capacity": True, "water_drainage": True},
        "micro_exposure": {
            "visibility_cone": 1, "main_flow_side": 1,
            "storefront_width_access": 1, "sun_shade_side": 1,
        },
    }
    est = estimate(snap, profile, params_exp)
    # 没有客流计数 → 校准仍为 uncalibrated（但曝光系数已温和乘入）
    assert est.calibration == "uncalibrated"
    assert est.daily_customers.base == pytest.approx(base.daily_customers.base * 0.75, abs=0.05)
    fe = est.extra["field_audit"]
    assert fe["exposure_will_apply"] is True
    assert fe["daily_range"] is None
    # 关闭温和修正 → 与基准一致
    params_off = copy.deepcopy(params_exp)
    params_off.extras["field_audit"]["apply_micro_exposure"] = False
    est_off = estimate(snap, profile, params_off)
    assert est_off.daily_customers.base == pytest.approx(base.daily_customers.base, abs=1e-9)
    # 中性 3 分 → factor=1.0，与基准一致
    params_neutral = copy.deepcopy(params_exp)
    params_neutral.extras["field_audit"]["micro_exposure"] = {
        k: 3 for k in ("visibility_cone", "main_flow_side", "storefront_width_access", "sun_shade_side")
    }
    est_neutral = estimate(snap, profile, params_neutral)
    assert est_neutral.daily_customers.base == pytest.approx(base.daily_customers.base, abs=1e-9)


# ---------------------------------------------------------------------------
# AC-5：物业红线一票否决（风险 + 门禁）
# ---------------------------------------------------------------------------


def test_ac5_property_block_risk_high_and_red_gate(snapshots):
    snap = snapshots["community"]
    profile = _profile("community")
    params = _params("community", profile)
    # 让财务本身尽量健康（低租金/高营收）也不能绕过红线
    params.monthly_rent = 1000.0
    params.extras["field_audit"] = {
        "property_checks": {
            "fire_safety": False,  # 不可整改硬伤
            "power_capacity": True,
            "water_drainage": True,
        },
    }
    est = estimate(snap, profile, params)
    assert est.calibration == "uncalibrated"  # 仅物业回填不改变客流校准
    outcome = apply_profile_rules(profile, params)
    calc = compute(outcome.params, profile, revenue_inputs=est.to_financial_inputs())
    risks = evaluate_risks(
        profile, calc, revenue=est, snapshot=snap, params=outcome.params, monte_carlo={}
    )
    item = next((r for r in risks if r.code == "PROPERTY_COMPLIANCE_BLOCK"), None)
    assert item is not None
    assert item.severity == "high"
    assert "消防" in item.evidence
    assert "不可整改" in item.evidence
    gate = classify_risk_tiers(risks)
    assert gate["gate_status"] == "red_blocked"
    assert any(x["code"] == "PROPERTY_COMPLIANCE_BLOCK" for x in gate["hard_kill"])
    assert gate["counts"]["unmapped"] == 0


def test_property_block_via_snapshot_extra_without_estimate(snapshots):
    """即使不经过 estimate（revenue=None），风险层也能直接从 snapshot/params 回填触发红线。"""
    snap = copy.deepcopy(snapshots["community"])
    snap.extra["field_audit"] = {
        "property_checks": {"fire_safety": True, "exhaust_and_env": False},
    }
    profile = _profile("community", category="火锅", brand="示例火锅")
    from ria.calc.defaults import make_legacy_params

    params = make_legacy_params()
    calc = compute(params, profile)
    risks = evaluate_risks(profile, calc, revenue=None, snapshot=snap, params=params, monte_carlo={})
    item = next((r for r in risks if r.code == "PROPERTY_COMPLIANCE_BLOCK"), None)
    assert item is not None and item.severity == "high"
    assert "排烟" in item.evidence
    assert classify_risk_tiers(risks)["gate_status"] == "red_blocked"


def test_property_failure_non_applicable_does_not_block(snapshots):
    snap = snapshots["community"]
    profile = _profile("community", category="奶茶")
    params = _params("community", profile)
    params.extras["field_audit"] = {
        "property_checks": {"fire_safety": True, "exhaust_and_env": False, "power_capacity": True, "water_drainage": True},
    }
    est = estimate(snap, profile, params)
    outcome = apply_profile_rules(profile, params)
    calc = compute(outcome.params, profile, revenue_inputs=est.to_financial_inputs())
    risks = evaluate_risks(profile, calc, revenue=est, snapshot=snap, params=outcome.params, monte_carlo={})
    assert "PROPERTY_COMPLIANCE_BLOCK" not in {r.code for r in risks}


def test_field_audit_report_contains_property_and_calibration(snapshots):
    from ria.contracts import PlanVersion

    snap = copy.deepcopy(snapshots["community"])
    profile = _profile("community")
    params = _params("community", profile)
    params.extras["field_audit"] = {
        "property_checks": {"fire_safety": True, "power_capacity": True, "water_drainage": True},
        "micro_exposure": {
            "visibility_cone": 4, "main_flow_side": 4,
            "storefront_width_access": 4, "sun_shade_side": 4,
        },
        "daily_effective_footfall": 3500.0,
    }
    est = estimate(snap, profile, params)
    outcome = apply_profile_rules(profile, params)
    calc = compute(outcome.params, profile, revenue_inputs=est.to_financial_inputs())
    version = PlanVersion(
        version_id="v-p1-fa", plan_id="p-p1", version_no=1, status="confirmed",
        profile=profile, site=snap.site, snapshot=snap, params=params,
        assumptions=est.assumptions, revenue=est, calc=calc,
        created_at="2027-01-02T10:00:00+08:00",
    )
    report = build_report(version, calc, est)
    assert report.meta["field_audit"]["provided"] is True
    assert "field_audit" in report.markdown or "实地踩点" in report.markdown
    assert report.meta["decision_gate"]["counts"]["unmapped"] == 0


def test_field_audit_helper_and_config_error_branches(tmp_path, monkeypatch):
    # _as_float / _as_bool 边界
    assert fa._as_float(True) is None
    assert fa._as_float("1.5") == 1.5
    assert fa._as_float("bad") is None
    assert fa._as_float(object()) is None
    assert fa._as_bool(1) is True
    assert fa._as_bool("yes") is True
    assert fa._as_bool(None) is False
    # 状态字符串：1.0 / 0.0 与包含式关键词
    assert fa._match_status("1.0", {}) == "pass"
    assert fa._match_status("0.0", {}) == "fail_blocking"
    assert fa._match_status("已通过", {}) == "pass"
    assert fa._match_status("存在不可整改问题", {}) == "fail_blocking"
    assert fa._match_status("可整改项", {}) == "fail_remediable"
    # 损坏 YAML → 返回 {}；非映射 YAML → {}
    bad = tmp_path / "bad.yaml"
    bad.write_text("a: [unclosed", encoding="utf-8")
    monkeypatch.setenv("RIA_FIELD_AUDIT_RULES_PATH", str(bad))
    loaded = fa.load_field_audit_rules_config()
    assert isinstance(loaded, dict)
    nonmap = tmp_path / "list.yaml"
    nonmap.write_text("- 1\n- 2\n", encoding="utf-8")
    monkeypatch.setenv("RIA_FIELD_AUDIT_RULES_PATH", str(nonmap))
    assert fa.load_field_audit_rules_config() == {}
    # 缓存命中路径
    text_cfg = tmp_path / "ok.yaml"
    text_cfg.write_text("version: 2\n", encoding="utf-8")
    monkeypatch.setenv("RIA_FIELD_AUDIT_RULES_PATH", str(text_cfg))
    assert fa.load_field_audit_rules_config()["version"] == 2
    assert fa.load_field_audit_rules_config()["version"] == 2


def test_property_spec_malformed_and_nonlist_required_for():
    rules = {
        "property_checks": {
            "bad": "not-a-mapping",
            "weird": {"label": "W", "required_for": 123, "blocking": True},
            "fire_safety": {"label": "F", "required_for": "all", "blocking": True},
        },
        "status_keywords": {},
        "rider_key_risk_delivery_share": 0.3,
    }
    out = fa.evaluate_property_checks({"fire_safety": True, "weird": False}, category_key="x", rules=rules)
    assert out["blocked"] is False
    assert out["checks"]["weird"]["applicable"] is False


def test_micro_exposure_abnormal_factor_curves_and_weights():
    # 异常中性点配置
    cfg = copy.deepcopy(fa.load_field_audit_rules_config())
    cfg["micro_exposure"]["neutral_score"] = 1.0
    assert fa._factor_from_score(1.0, cfg["micro_exposure"]) == pytest.approx(1.0)
    # 5 分制两端与中性点映射
    base_cfg = fa.load_field_audit_rules_config()["micro_exposure"]
    assert fa._factor_from_score(1.0, base_cfg) == pytest.approx(0.75)
    assert fa._factor_from_score(3.0, base_cfg) == pytest.approx(1.0)
    assert fa._factor_from_score(5.0, base_cfg) == pytest.approx(1.15)
    # 权重非法（负数/None）→ 0，最后等权
    cfg3 = copy.deepcopy(fa.load_field_audit_rules_config())
    cfg3["micro_exposure"]["weights"] = {"visibility_cone": -1, "main_flow_side": None}
    res = fa.evaluate_micro_exposure({"visibility_cone": 5, "main_flow_side": 1}, rules=cfg3)
    assert res["score"] == pytest.approx(3.0)
    # 进度条参数：apply_micro_exposure_default 显式 True/False
    raw = {
        "property_checks": {"fire_safety": True, "power_capacity": True, "water_drainage": True},
        "micro_exposure": {"visibility_cone": 1, "main_flow_side": 1, "storefront_width_access": 1, "sun_shade_side": 1},
    }
    on = fa.evaluate_field_audit(raw, category_key="milk_tea", apply_micro_exposure_default=True)
    off = fa.evaluate_field_audit(raw, category_key="milk_tea", apply_micro_exposure_default=False)
    assert on["exposure_will_apply"] is True and off["exposure_will_apply"] is False


def test_field_audit_remediation_assumption_and_funnel_bad_shapes():
    rules = fa.load_field_audit_rules_config()
    raw = {
        "property_checks": {
            "fire_safety": True, "power_capacity": True, "water_drainage": True,
            "rider_access": False,
        },
        "micro_exposure": {"visibility_cone": 2, "main_flow_side": 2},
    }
    out = fa.evaluate_field_audit(raw, category_key="milk_tea", delivery_share=0.4)
    assert any(a.field == "field_audit_property" and "骑手" in a.text for a in out["assumptions"])
    # 漏斗率畸形（缺 base/high）→ 回落默认
    cfg = copy.deepcopy(rules)
    cfg["funnel_rates"]["categories"]["generic"] = {
        "visibility_capture_rate": {"low": 0.05},
        "entry_conversion_rate": "bad",
    }
    rates = fa.resolve_funnel_rates("generic", rules=cfg)
    assert rates["visibility_capture_rate"]["base"] == pytest.approx(0.08)
    assert rates["entry_conversion_rate"]["high"] == pytest.approx(0.25)
    # footfall_per_hour + 非法 effective_hours → 默认 8h
    out2 = fa.evaluate_field_audit(
        {"footfall_per_hour": 100, "effective_hours": "bad"}, category_key="milk_tea"
    )
    assert out2["daily_meta"]["effective_footfall"] == pytest.approx(800.0)
    # 竞品 level 未知 → 回落 base (0.85)
    out3 = fa.evaluate_field_audit(
        {"competitor_daily_orders": 100, "relative_factor_level": "unknown"}, category_key="milk_tea"
    )
    assert out3["daily_meta"]["relative_factor"] == pytest.approx(0.85)
    # 竞品缺 uncertainty_band → 默认 10%；bar 规则缺失 → 默认值
    cfg2 = copy.deepcopy(rules)
    cfg2.pop("competitor_ticket", None)
    out4 = fa.evaluate_field_audit(
        {"competitor_daily_orders": 100}, category_key="milk_tea", rules=cfg2
    )
    assert out4["daily_meta"]["uncertainty_band"] == pytest.approx(0.10)
