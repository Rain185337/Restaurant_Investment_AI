"""P0-3 供需分母竞争与同品牌蚕食单测（AC-6）。

覆盖：
- 竞争修正严格单调不增且 ≤ 1.0；relative_heat=1.0 时与原公式逐位一致；
- 高客流 + 高密度点位的竞争系数严格高于低客流 + 同密度点位（供需分母 demand_support）；
- 四档集聚状态标签（sparse_unproven / healthy_cluster / crowded / oversaturated）；
- 同品牌蚕食检测：500m 内 ≥1 家 → SELF_CANNIBALIZATION(high)；仅 1000m 内 ≥2 家 → medium；
  品牌占位词（待定）不误报；无明细不误报。
"""
from __future__ import annotations

import copy

import pytest

from ria.contracts import CostParams, SiteSnapshot, SiteSpec, UserProfile
from ria.calc.engine import compute
from ria.report.risks import evaluate_risks
from ria.revenue import estimate
from ria.revenue import model as rmodel

MONTH = "202609"


def _snap(
    *,
    density: float | None = None,
    count: int | None = None,
    index: float = 1000.0,
    store_type: str = "mall",
    items: list[dict] | None = None,
    radius_m: float | None = 1000.0,
) -> SiteSnapshot:
    site = SiteSpec(id="t", name="测试点位", type=store_type, radius_m=radius_m, month=MONTH, is_mock=True)
    competition: dict = {}
    if density is not None:
        competition["density_per_km2"] = float(density)
        if radius_m:
            competition["radius_m"] = float(radius_m)
    if count is not None:
        competition["count"] = int(count)
    if items is not None:
        competition["items"] = list(items)
        competition["items_truncated"] = False
    return SiteSnapshot(
        site=site,
        daily_traffic={"workday": float(index), "weekend": float(index), "holiday": float(index)},
        competition=competition,
        month=MONTH,
        is_mock=True,
    )


def _profile(store_type: str = "mall", *, brand: str | None = None, category: str = "奶茶") -> UserProfile:
    return UserProfile(
        category=category, store_type=store_type, area_sqm=40.0,
        brand=brand, city="成都", budget=300000.0,
    )


# ---------------------------------------------------------------------------
# 供需分母竞争模型
# ---------------------------------------------------------------------------


def test_competition_monotonic_non_increasing_with_analysis_fields():
    densities = [0.0, 2.0, 6.0, 12.0, 25.0, 50.0, 90.0]
    prev = None
    for density in densities:
        est = estimate(_snap(density=density, count=int(density * 3)), _profile())
        comp = est.competition_adjustment
        assert comp.base <= 1.0
        assert comp.low <= comp.base <= comp.high
        assert comp.base >= 0.70 - 1e-9
        ca = est.extra["competition_analysis"]
        assert ca["demand_support"] == pytest.approx(1.0)  # 未校准 heat=1.0 → 供需分母为 1
        assert ca["effective_load"] == pytest.approx(ca["raw_load"])
        if prev is not None:
            assert comp.base <= prev + 1e-9
            assert est.monthly_revenue.base <= prev_rev + 1e-9
        prev = comp.base
        prev_rev = est.monthly_revenue.base


def test_competition_equivalent_to_legacy_formula_at_heat_one():
    # 与原公式逐位一致：base = clamp(1/(1+0.12*max(0, load-1)), 0.70, 1.0)
    for density in (3.0, 6.0, 12.0, 30.0, 100.0):
        est = estimate(_snap(density=density), _profile())
        load = density / 6.0
        expected = max(0.70, min(1.0, 1.0 / (1.0 + 0.12 * max(0.0, load - 1.0))))
        assert est.competition_adjustment.base == pytest.approx(expected, abs=1e-4)


def test_high_traffic_cluster_is_penalized_less_than_low_traffic_same_density():
    anchor = 1000.0
    # 相同密度（24 个/km² → raw_load=4），只改变客流指数（显式锚点 → 相对热度不同）
    low = estimate(
        _snap(density=24.0, index=500.0), _profile(),
        CostParams(extras={"anchor_traffic_index": anchor}),
    )
    high = estimate(
        _snap(density=24.0, index=3000.0), _profile(),
        CostParams(extras={"anchor_traffic_index": anchor}),
    )
    low_ca = low.extra["competition_analysis"]
    high_ca = high.extra["competition_analysis"]
    # 热度高 → demand_support 更大 → effective_load 更小 → 竞争惩罚更轻
    assert high.relative_heat.base > low.relative_heat.base
    assert high_ca["demand_support"] > low_ca["demand_support"]
    assert high_ca["effective_load"] < low_ca["effective_load"]
    assert high.competition_adjustment.base > low.competition_adjustment.base
    assert high.competition_adjustment.base <= 1.0
    assert low.competition_adjustment.base >= 0.70 - 1e-9
    # 证据说明包含供需分母与集聚阶段
    assert "demand_support" in high.competition_adjustment.note
    assert "effective_load" in high.competition_adjustment.note


@pytest.mark.parametrize(
    ("density", "index", "expected_stage"),
    [
        (0.5, 1000.0, "sparse_unproven"),
        (6.0, 1000.0, "healthy_cluster"),       # raw_load = 1.0 ≤ 1.5
        (12.0, 1000.0, "crowded"),              # raw_load = 2.0 ∈ (1.5, 3.0]
        (50.0, 1000.0, "oversaturated"),        # raw_load = 8.33 > 3.0
    ],
)
def test_agglomeration_stages(density, index, expected_stage):
    est = estimate(_snap(density=density, index=index), _profile())
    ca = est.extra["competition_analysis"]
    assert ca["agglomeration_stage"] == expected_stage
    assert ca["agglomeration_label"]


def test_competition_missing_still_neutral_without_analysis_numbers():
    est = estimate(_snap(density=None, count=None), _profile())
    assert est.competition_adjustment.base == 1.0
    ca = est.extra["competition_analysis"]
    assert ca["effective_load"] is None
    assert ca["agglomeration_stage"] is None


# ---------------------------------------------------------------------------
# 同品牌蚕食预警
# ---------------------------------------------------------------------------


def _items_with_brand(brand: str, *, distances=(300.0, 600.0, 1200.0), names=None) -> list[dict]:
    out = []
    for i, dist in enumerate(distances):
        out.append(
            {
                "name": (names[i] if names else f"{brand}春熙店{i + 1}"),
                "brand": brand,
                "address": "示例地址",
                "distance_m": dist,
            }
        )
    return out


def test_self_cannibalization_detected_within_500m_high():
    snap = _snap(density=10.0, items=_items_with_brand("示例奶茶品牌", distances=(300.0, 600.0, 1200.0)))
    snap.competition["radius_m"] = 1000.0
    est = estimate(snap, _profile(brand="示例奶茶品牌"))
    sc = est.extra["self_cannibalization"]
    assert sc["status"] == "checked"
    assert sc["count_500"] == 1 and sc["count_1000"] == 2
    assert sc["matches"] and any(m["distance_m"] == 300.0 for m in sc["matches"])

    calc = compute(CostParams(brand_name="示例奶茶品牌", store_area=40, average_order_value=18, daily_customers=150, material_cost_ratio=0.35), _profile(brand="示例奶茶品牌"))
    risks = evaluate_risks(_profile(brand="示例奶茶品牌"), calc, revenue=est, snapshot=snap)
    item = next((r for r in risks if r.code == "SELF_CANNIBALIZATION"), None)
    assert item is not None and item.severity == "high"
    assert "500 米内" in item.evidence and "区域保护" in item.suggestion


def test_self_cannibalization_outer_ring_medium():
    snap = _snap(density=10.0, items=_items_with_brand("示例奶茶品牌", distances=(600.0, 800.0)))
    snap.competition["radius_m"] = 1000.0
    est = estimate(snap, _profile(brand="示例奶茶品牌"))
    sc = est.extra["self_cannibalization"]
    assert sc["count_500"] == 0 and sc["count_1000"] == 2
    calc = compute(CostParams(store_area=40, average_order_value=18, daily_customers=150, material_cost_ratio=0.35), _profile(brand="示例奶茶品牌"))
    risks = evaluate_risks(_profile(brand="示例奶茶品牌"), calc, revenue=est, snapshot=snap)
    item = next((r for r in risks if r.code == "SELF_CANNIBALIZATION"), None)
    assert item is not None and item.severity == "medium"


def test_self_cannibalization_placeholder_brand_and_no_items_no_risk():
    snap = _snap(density=10.0, items=_items_with_brand("示例奶茶品牌", distances=(300.0, 600.0)))
    # 品牌为占位词「待定」→ 不扫描、不误报
    est = estimate(snap, _profile(brand="待定"))
    assert est.extra["self_cannibalization"]["status"] == "no_brand"
    assert est.extra["self_cannibalization"]["count_500"] == 0
    calc = compute(CostParams(store_area=40, average_order_value=18, daily_customers=150, material_cost_ratio=0.35), _profile())
    risks = evaluate_risks(_profile(brand="待定"), calc, revenue=est, snapshot=snap)
    assert "SELF_CANNIBALIZATION" not in {r.code for r in risks}

    # 无明细 → 不误报
    snap2 = _snap(density=10.0, items=[])
    est2 = estimate(snap2, _profile(brand="示例奶茶品牌"))
    assert est2.extra["self_cannibalization"]["status"] == "no_items"
    risks2 = evaluate_risks(_profile(brand="示例奶茶品牌"), calc, revenue=est2, snapshot=snap2)
    assert "SELF_CANNIBALIZATION" not in {r.code for r in risks2}


def test_self_cannibalization_matches_by_store_name_and_missing_distance():
    items = [
        {"name": "示例奶茶品牌（春熙路旗舰店）", "brand": "其他品牌", "address": "x", "distance_m": 150.0},
        {"name": "某奶茶店", "brand": "示例奶茶品牌", "address": "y", "distance_m": None},
    ]
    snap = _snap(density=10.0, items=items)
    snap.competition["radius_m"] = 800.0  # ≤1000m → 缺失距离计入 1000m 桶
    est = estimate(snap, _profile(brand="示例奶茶品牌"))
    sc = est.extra["self_cannibalization"]
    assert sc["count_500"] == 1
    assert sc["count_1000"] == 2
