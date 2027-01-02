"""P0-2 沉睡位置特征激活单测（AC-4 / AC-5 的模型与诊断部分）。

覆盖：
- 餐饮消费价格区间桶解析（0-49 / 50-99 / 100-199 / 500- / ≤30 / ≥200）与期望消费、tilt；
- 真实 MCP 形态夹具（mall.json / community.json）的 dining_consumption_level 生效；
- 客群-品类匹配度（年龄 / 偏好 / TGI，缺维度重归一化、全缺失返回 score=None、温和系数区间）；
- 时段-业态对齐（主营时段覆盖率、防误判 insufficient_hours 守卫、alignment 判定）；
- estimate() 的 extra 字段：consumption_profile_key / price_tier_fit / audience_fit / time_slot_fit；
- 既有 high/low 标签分支行为不变。
"""
from __future__ import annotations

import copy

import pytest

from ria.contracts import SiteSnapshot, SiteSpec, UserProfile
from ria.location import MockLocationProvider
from ria.revenue import estimate
from ria.revenue import fit as fit_mod
from ria.revenue.benchmarks import CATEGORY_BENCHMARKS
from tests.fixtures.samples import sample_snapshot_mall

MONTH = "202609"


@pytest.fixture(scope="module")
def t2_snapshots():
    provider = MockLocationProvider()
    sites = provider.resolve_sites("成都春熙路", city="成都")
    by_type = {s.type: s for s in sites}
    return {
        "mall": provider.fetch_snapshot(by_type["mall"], MONTH),
        "community": provider.fetch_snapshot(by_type["community"], MONTH),
    }


def _profile(category: str = "奶茶", store_type: str = "mall", **extra) -> UserProfile:
    return UserProfile(
        budget=300000.0, city="成都", category=category, store_type=store_type,
        area_sqm=40.0, extra=dict(extra),
    )


# ---------------------------------------------------------------------------
# 价格区间桶解析
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("label", "low", "high", "mid"),
    [
        ("0-49", 0.0, 49.0, 24.5),
        ("50-99", 50.0, 99.0, 74.5),
        ("100-199", 100.0, 199.0, 149.5),
        ("≤30", 0.0, 30.0, 15.0),
        ("30元以下", 0.0, 30.0, 15.0),
        ("≥200", 200.0, None, 250.0),
        ("500-", 500.0, None, 625.0),
    ],
)
def test_parse_price_bucket_label_variants(label, low, high, mid):
    buckets = fit_mod.parse_price_buckets({label: 1.0})
    assert len(buckets) == 1
    b = buckets[0]
    assert b["lower"] == pytest.approx(low)
    assert (b["upper"] is None and high is None) or b["upper"] == pytest.approx(high)
    assert b["mid"] == pytest.approx(mid)


def test_price_bucket_profile_expected_spend_tilt_and_p80():
    raw = {"0-49": 0.6, "50-99": 0.3, "100-199": 0.1}
    profile = fit_mod.compute_price_bucket_profile(raw)
    assert profile is not None
    expected = 0.6 * 24.5 + 0.3 * 74.5 + 0.1 * 149.5  # 52.0
    assert profile["expected_dining_spend"] == pytest.approx(expected, abs=0.01)
    assert profile["low_consumption_share"] == pytest.approx(0.6, abs=1e-4)
    assert profile["high_consumption_share"] == pytest.approx(0.1, abs=1e-4)
    assert profile["tilt"] == pytest.approx(-0.5, abs=1e-4)
    # 累计 0.6 + 0.3 = 0.9 ≥ 0.8，首次达到在 50-99 桶 → 上限 99
    assert profile["p80_upper_bound"] == pytest.approx(99.0)
    # 归一化：份额和不为 1 时按比例归一
    profile2 = fit_mod.compute_price_bucket_profile({"0-49": 6.0, "50-99": 3.0, "100-199": 1.0})
    assert profile2["expected_dining_spend"] == pytest.approx(expected, abs=0.01)
    # 不可解析 / 空 → None
    assert fit_mod.compute_price_bucket_profile({"unknown": 1.0}) is None
    assert fit_mod.compute_price_bucket_profile({}) is None
    assert fit_mod.compute_price_bucket_profile({"0-49": 0.0}) is None


def test_is_price_bucket_mapping_distinguishes_legacy_labels():
    assert fit_mod.is_price_bucket_mapping({"0-49": 0.5, "50-99": 0.5}) is True
    assert fit_mod.is_price_bucket_mapping({"≤30": 0.4, "≥200": 0.1}) is True
    assert fit_mod.is_price_bucket_mapping({"high": 0.3, "mid": 0.5, "low": 0.2}) is False
    assert fit_mod.is_price_bucket_mapping({"mid_high": 0.2, "low": 0.2}) is False
    assert fit_mod.is_price_bucket_mapping({}) is False
    assert fit_mod.is_price_bucket_mapping(None) is False


def test_price_tier_fit_detects_mismatch():
    profile = {"expected_dining_spend": 40.0, "p80_upper_bound": 99.0}
    ok = fit_mod.evaluate_price_tier_fit(profile, 30.0)
    assert ok["mismatch"] is False and ok["reasons"] == []
    # 超过期望 × 1.6 → mismatch
    high = fit_mod.evaluate_price_tier_fit(profile, 70.0, mismatch_ratio=1.6)
    assert high["mismatch"] is True and high["ratio_anchor_to_expected"] == pytest.approx(1.75, abs=0.01)
    # 超过 80% 累积上限 → mismatch
    over_p80 = fit_mod.evaluate_price_tier_fit(profile, 110.0)
    assert over_p80["mismatch"] is True
    assert any("80%" in r for r in over_p80["reasons"])


# ---------------------------------------------------------------------------
# AC-4：真实夹具 dining_consumption_level 生效 + 火锅错配
# ---------------------------------------------------------------------------


def test_ac4_t2_fixtures_use_dining_price_buckets(t2_snapshots):
    for store_type, snap in t2_snapshots.items():
        est = estimate(snap, _profile("奶茶", store_type))
        assert est.extra["consumption_profile_key"] == "dining_consumption_level"
        price_fit = est.extra["price_tier_fit"]
        assert price_fit["basis"] == "price_buckets"
        expected = price_fit["expected_dining_spend"]
        assert expected is not None and 30.0 <= expected <= 80.0
        # 奶茶客单价锚点远低于低消费商圈期望 → 不触发价格带错配
        assert price_fit["mismatch"] is False
        assert est.extra["consumption_tilt"] is not None
        assert est.extra["consumption_adjustment_factor"] < 1.0  # 低消费商圈 → 客单价下调
        assert any("价格区间桶" in a.text for a in est.assumptions if a.field == "average_order_value")


def test_ac4_hotpot_high_price_vs_low_consumption_bucket_mismatch(t2_snapshots):
    snap = copy.deepcopy(t2_snapshots["mall"])
    # 低消费快照：0-49 占比 ≥ 75%
    snap.demographics["dining_consumption_level"] = {
        "0-49": 0.80, "50-99": 0.15, "100-199": 0.05,
    }
    est = estimate(snap, _profile("火锅", "mall"))
    price_fit = est.extra["price_tier_fit"]
    assert price_fit["mismatch"] is True
    assert price_fit["anchor_aov"] == pytest.approx(80.0, abs=1.0)  # 火锅基准中值 ~80 元
    assert price_fit["low_consumption_share"] == pytest.approx(0.80, abs=1e-4)
    assert price_fit["expected_dining_spend"] < 50.0
    assert any("80%" in r or "×" in r for r in price_fit["reasons"])
    # 相同低消费商圈下奶茶（16 元）不构成错配
    milk_est = estimate(snap, _profile("奶茶", "mall"))
    assert milk_est.extra["price_tier_fit"]["mismatch"] is False


def test_legacy_high_low_labels_still_used_when_no_buckets():
    snap = copy.deepcopy(sample_snapshot_mall())
    snap.competition = {}
    snap.reach = {}
    est = estimate(snap, _profile("奶茶", "mall"))
    # T0 样例 dining_consumption_level 为 high/mid/low 标签 → 走既有 high-low 分支
    assert est.extra["consumption_profile_key"] == "dining_consumption_level"
    assert est.extra["consumption_tilt"] == pytest.approx(0.16, abs=1e-4)
    assert est.extra["consumption_adjustment_factor"] == pytest.approx(1.048, abs=1e-4)
    assert est.extra["price_tier_fit"]["basis"] == "high_low_labels"
    assert est.extra["price_tier_fit"]["expected_dining_spend"] is None
    assert est.extra["price_tier_fit"]["mismatch"] is False


# ---------------------------------------------------------------------------
# 客群-品类匹配度
# ---------------------------------------------------------------------------


def test_category_profiles_config_all_categories():
    cfg = fit_mod.load_category_profiles_config()
    cats = cfg["categories"]
    for key in ("milk_tea", "coffee", "fast_food", "hotpot", "breakfast", "bakery", "generic"):
        assert key in cats, f"缺少品类画像：{key}"
        entry = cats[key]
        assert entry["label"]
        assert entry["target_age_buckets"] and entry["target_age_benchmark_share"] > 0
        assert entry["preference_keys"] and entry["preference_benchmark_share"] > 0
        assert entry["primary_hours"] and all(0 <= int(h) <= 23 for h in entry["primary_hours"])
        assert entry["crowd_bias"]
    # 未知品类回落 generic
    prof = fit_mod.resolve_category_profile("unknown_category_xyz")
    assert prof["label"] == "通用餐饮"


def test_audience_fit_scores_and_renormalizes_missing_dimensions():
    # 高匹配：年轻客群 + 奶茶偏好 + 高 TGI
    good = copy.deepcopy(sample_snapshot_mall())
    good.demographics["age_distribution"] = {"19-24": 0.20, "25-29": 0.20, "30-34": 0.20, "50-54": 0.4}
    good.demographics["dining_preference"] = {"奶茶/茶饮": 0.25, "快餐": 0.3}
    good.demographics["tgi"] = {"age:19-24": 1.6, "age:25-29": 1.5}
    fit_good = fit_mod.evaluate_audience_fit(good, "milk_tea")
    assert fit_good["status"] == "ok"
    assert 0.8 <= fit_good["score"] <= 1.0
    assert fit_good["factor"] > 1.05 and fit_good["factor"] <= 1.10

    # 低匹配：中老年为主 + 无奶茶偏好 + 低 TGI
    bad = copy.deepcopy(sample_snapshot_mall())
    bad.demographics["age_distribution"] = {"45-49": 0.4, "50-54": 0.4, "55-59": 0.2}
    bad.demographics["dining_preference"] = {"火锅": 0.5, "家常菜": 0.5}
    bad.demographics["tgi"] = {"age:19-24": 0.4, "age:25-29": 0.5}
    fit_bad = fit_mod.evaluate_audience_fit(bad, "milk_tea")
    assert fit_bad["score"] == pytest.approx(0.0, abs=1e-6)
    assert fit_bad["factor"] == pytest.approx(0.90, abs=1e-6)

    # 缺失子维度重归一化：只有年龄分布
    age_only = copy.deepcopy(sample_snapshot_mall())
    age_only.demographics.pop("dining_preference", None)
    age_only.demographics.pop("tgi", None)
    age_only.visitor_profile.pop("dining_preference", None)
    age_only.visitor_profile.pop("tgi", None)
    fit_age = fit_mod.evaluate_audience_fit(age_only, "milk_tea")
    assert fit_age["status"] == "ok"
    assert set(fit_age["weights_used"]) == {"age"}
    assert fit_age["weights_used"]["age"] == pytest.approx(1.0)

    # 全部缺失 → score=None / factor=1.0 / insufficient_data
    empty = SiteSnapshot(site=SiteSpec(id="e", name="e"), month=MONTH)
    fit_none = fit_mod.evaluate_audience_fit(empty, "milk_tea")
    assert fit_none["status"] == "insufficient_data"
    assert fit_none["score"] is None
    assert fit_none["factor"] == 1.0


def test_audience_fit_in_estimate_is_diagnostic_by_default_and_opt_in_applies():
    snap = copy.deepcopy(sample_snapshot_mall())
    snap.competition = {}
    snap.reach = {}
    snap.daily_traffic = {"workday": 1000.0, "weekend": 1000.0, "holiday": 1000.0}
    base = estimate(snap, _profile("奶茶", "mall"))
    af = base.extra["audience_fit"]
    assert af["status"] == "ok" and 0.0 <= af["score"] <= 1.0
    assert 0.90 <= af["factor"] <= 1.10
    assert af["applied"] is False  # 默认仅诊断提示（保守默认）
    base_daily = base.daily_customers.base

    from ria.contracts import CostParams

    params_on = CostParams(extras={"revenue_model": {"enable_audience_adjustment": True}})
    opt_in = estimate(snap, _profile("奶茶", "mall"), params_on)
    af_on = opt_in.extra["audience_fit"]
    assert af_on["applied"] is True
    assert opt_in.daily_customers.base == pytest.approx(base_daily * af_on["factor"], rel=1e-3)
    # 修正幅度有界（±10%）
    assert 0.90 * base_daily - 0.01 <= opt_in.daily_customers.base <= 1.10 * base_daily + 0.01


# ---------------------------------------------------------------------------
# 时段-业态对齐
# ---------------------------------------------------------------------------


def test_time_slot_insufficient_hours_guard_for_existing_fixtures(t2_snapshots):
    # 既有夹具只有 17/18/19 三个小时 → 必须返回 insufficient_hours，绝不误报
    for store_type, snap in t2_snapshots.items():
        fit = fit_mod.evaluate_time_slot_fit(snap, "milk_tea")
        assert fit["status"] == "insufficient_hours"
        assert fit["alignment_ratio"] is None
        assert fit["mismatch_level"] == "none"
        assert "采样不足" in fit["note"]
        est = estimate(snap, _profile("奶茶", store_type))
        assert est.extra["time_slot_fit"]["status"] == "insufficient_hours"
        assert est.extra["time_slot_fit"]["mismatch_level"] == "none"
        assert any(a.note and "insufficient_hours" in a.note for a in est.assumptions if a.field == "time_slot_fit")


def test_time_slot_alignment_ratio_levels_and_breakfast_mismatch():
    snap = SiteSnapshot(site=SiteSpec(id="t", name="t", type="mall"), month=MONTH)

    def hourly(values: dict[int, float]):
        snap.hourly_traffic = {str(k): float(v) for k, v in values.items()}
        return snap

    # 早餐店（主营 6-10）在 20-23 点高客流：8/9/10 极低 → 高等级错配
    hourly({8: 10, 9: 10, 10: 10, 12: 100, 18: 150, 19: 180, 20: 300, 21: 320, 22: 280, 23: 240})
    fit = fit_mod.evaluate_time_slot_fit(snap, "breakfast")
    assert fit["status"] == "ok"
    assert fit["alignment_ratio"] < 0.55
    assert fit["mismatch_level"] == "high"
    assert fit["coverage"] == pytest.approx(3 / 5, abs=1e-4)

    # 对齐良好（主营时段指数高于全店均值）→ none
    hourly({8: 300, 9: 320, 10: 280, 12: 100, 18: 100, 19: 100, 20: 100})
    fit_ok = fit_mod.evaluate_time_slot_fit(snap, "breakfast")
    assert fit_ok["status"] == "ok"
    assert fit_ok["alignment_ratio"] > 1.0
    assert fit_ok["mismatch_level"] == "none"

    # 中等错配：alignment 位于 [0.55, 0.75)
    hourly({8: 60, 9: 60, 10: 60, 12: 100, 18: 100, 19: 100, 20: 100})  # mean primary 60 / mean all ~82.9 = 0.724
    fit_mid = fit_mod.evaluate_time_slot_fit(snap, "breakfast")
    assert fit_mid["status"] == "ok"
    assert 0.55 <= fit_mid["alignment_ratio"] < 0.75
    assert fit_mid["mismatch_level"] == "medium"


def test_time_slot_insufficient_coverage_and_missing_hours():
    snap = SiteSnapshot(site=SiteSpec(id="t", name="t"), month=MONTH)
    assert fit_mod.evaluate_time_slot_fit(snap, "milk_tea")["status"] == "insufficient_hours"
    # 采样 >=4 小时但主营时段（奶茶 11-21）覆盖率 <30%：只有 6/7/8/9 点
    snap.hourly_traffic = {"6": 10.0, "7": 10.0, "8": 10.0, "9": 10.0}
    fit = fit_mod.evaluate_time_slot_fit(snap, "milk_tea")
    assert fit["status"] == "insufficient_hours"
    assert fit["coverage"] < 0.30
    # 非数字/非法小时键被忽略
    snap.hourly_traffic = {"6": "x", "99": 100.0}
    assert fit_mod.evaluate_time_slot_fit(snap, "milk_tea")["status"] == "insufficient_hours"


def test_estimate_extra_exposes_fit_diagnostics(t2_snapshots):
    snap = t2_snapshots["mall"]
    est = estimate(snap, _profile("奶茶", "mall"))
    for key in ("audience_fit", "time_slot_fit", "price_tier_fit", "competition_analysis"):
        assert isinstance(est.extra[key], dict), key
    assert est.extra["audience_fit"]["status"] == "ok"
    assert est.extra["audience_fit"]["category_key"] == "milk_tea"
    assert est.extra["competition_analysis"]["agglomeration_stage"] in {
        "sparse_unproven", "healthy_cluster", "crowded", "oversaturated"
    }


# ---------------------------------------------------------------------------
# 边界与覆盖率补充（配置回退 / 非法输入 / 极端分布）
# ---------------------------------------------------------------------------


def test_config_loading_fallbacks(tmp_path, monkeypatch):
    # 不存在的路径 → 兜底 generic
    cfg = fit_mod.load_category_profiles_config(tmp_path / "no-such.yaml")
    assert "generic" in cfg["categories"]
    # 非法 YAML → 兜底
    bad = tmp_path / "bad.yaml"
    bad.write_text(":::: not: [valid", encoding="utf-8")
    cfg_bad = fit_mod.load_category_profiles_config(bad)
    assert "generic" in cfg_bad["categories"]
    # YAML 非映射（列表）→ 兜底
    lst = tmp_path / "list.yaml"
    lst.write_text("- a\n- b\n", encoding="utf-8")
    cfg_lst = fit_mod.load_category_profiles_config(lst)
    assert "generic" in cfg_lst["categories"]
    # 缺少 categories 键 → 兜底
    empty = tmp_path / "empty.yaml"
    empty.write_text("version: 2\n", encoding="utf-8")
    cfg_empty = fit_mod.load_category_profiles_config(empty)
    assert "generic" in cfg_empty["categories"]
    # categories 存在但无 generic → resolve 回落内置 _FALLBACK_PROFILE
    only = tmp_path / "only.yaml"
    only.write_text("categories:\n  other:\n    label: x\n", encoding="utf-8")
    cfg_only = fit_mod.load_category_profiles_config(only)
    prof = fit_mod.resolve_category_profile("missing", cfg_only)
    assert prof["label"] == "通用餐饮"
    assert prof["target_age_buckets"]


def test_evaluate_audience_fit_edge_inputs():
    snap = SiteSnapshot(site=SiteSpec(id="e", name="e"), month=MONTH)
    snap.demographics["age_distribution"] = {"19-24": "bad", "25-29": True}
    snap.demographics["dining_preference"] = {"x": -1.0}
    snap.demographics["tgi"] = {"age:19-24": 0.0}
    out = fit_mod.evaluate_audience_fit(snap, "milk_tea")
    assert out["status"] == "insufficient_data"
    assert out["score"] is None and out["factor"] == 1.0

    # 权重全 0 → 等权重回退
    snap2 = copy.deepcopy(sample_snapshot_mall())
    snap2.demographics["tgi"] = {"age:19-24": 1.5}
    out2 = fit_mod.evaluate_audience_fit(
        snap2, "milk_tea", weights={"age": 0.0, "preference": 0.0, "tgi": 0.0}
    )
    assert out2["status"] == "ok"
    assert sum(out2["weights_used"].values()) == pytest.approx(1.0, abs=0.01)
    # 偏好映射非数值/负值被忽略；键大小写/空白容错
    snap2.demographics["dining_preference"] = {" 奶茶/茶饮 ": 0.2, "坏值": "x", "负数": -0.5}
    out3 = fit_mod.evaluate_audience_fit(snap2, "milk_tea")
    assert out3["components"]["preference"] is not None
    # factor 上下限反向时退化为 1.0
    out4 = fit_mod.evaluate_audience_fit(snap2, "milk_tea", factor_min=1.2, factor_max=0.9)
    assert out4["status"] == "ok"


def test_time_slot_all_zero_hours_and_no_primary():
    snap = SiteSnapshot(site=SiteSpec(id="t", name="t"), month=MONTH)
    snap.hourly_traffic = {"8": 0.0, "9": 0.0, "10": 0.0, "12": 0.0, "18": 0.0}
    fit = fit_mod.evaluate_time_slot_fit(snap, "breakfast")
    assert fit["status"] == "ok"
    assert fit["alignment_ratio"] == 0.0
    assert fit["mismatch_level"] == "high"
    # 品类无主营时段配置 → insufficient_hours
    fit2 = fit_mod.evaluate_time_slot_fit(snap, "breakfast", profile_cfg={"label": "x", "primary_hours": []})
    assert fit2["status"] == "insufficient_hours"


def test_price_bucket_parsing_edge_cases():
    # 反转区间、非数值/负数/布尔值、非映射输入
    profile = fit_mod.compute_price_bucket_profile(
        {"100-199": "bad", "0-49": -1, "50-99": None, "≤30": True}
    )
    assert profile is None  # 没有有效数值
    profile2 = fit_mod.compute_price_bucket_profile({"99-50": 1.0})
    assert profile2 is not None
    assert profile2["buckets"][0]["lower"] == 50.0 and profile2["buckets"][0]["upper"] == 99.0
    assert fit_mod.parse_price_buckets(None) == []
    # p80 永远达不到（p80_share > 1）→ 取最后桶的 upper / mid
    profile3 = fit_mod.compute_price_bucket_profile({"0-49": 0.5, "500-": 0.5}, p80_share=1.5)
    assert profile3["p80_upper_bound"] == pytest.approx(625.0)
    profile4 = fit_mod.compute_price_bucket_profile({"0-49": 1.0}, p80_share=1.5)
    assert profile4["p80_upper_bound"] == pytest.approx(49.0)
    # evaluate_price_tier_fit：expected 缺失/为 0 时不做倍数判断
    fit_none = fit_mod.evaluate_price_tier_fit({"p80_upper_bound": 10.0}, 50.0)
    assert fit_none["mismatch"] is True and fit_none["ratio_anchor_to_expected"] is None
    fit_zero = fit_mod.evaluate_price_tier_fit({"expected_dining_spend": 0.0, "p80_upper_bound": 100.0}, 50.0)
    assert fit_zero["mismatch"] is False
    # 裸数字不是开放上限桶；带 +/以上/起 的才解析为开放上限桶
    assert fit_mod.parse_price_buckets({"50": 1.0}) == []
    assert fit_mod.is_price_bucket_mapping({"50": 1.0}) is False
    for lbl, expected_mid in (("500+", 625.0), ("500以上", 625.0), ("500元起", 625.0), ("500及以上", 625.0)):
        parsed = fit_mod.parse_price_buckets({lbl: 1.0})
        assert len(parsed) == 1 and parsed[0]["open_upper"] is True
        assert parsed[0]["mid"] == pytest.approx(expected_mid)
