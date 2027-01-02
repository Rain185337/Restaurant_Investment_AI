"""P0 决策链路升级验收（docs/plans/P0_DECISION_UPGRADE_PLAN.md：AC-1 ~ AC-10）。

AC-11（离线/零凭证）、AC-12~AC-14（全量/覆盖率/smoke/文档）由 scripts/smoke.sh 与
docs/ACCEPTANCE.md 的「P0 补充验收」章节记录实测命令与结果。
"""
from __future__ import annotations

import copy

import pytest

from ria.calc.defaults import make_legacy_params
from ria.calc.engine import compute
from ria.contracts import CostParams, SiteSnapshot, SiteSpec, SourceRef, UserProfile
from ria.location import MockLocationProvider
from ria.report.advice import FORBIDDEN_ABSOLUTE_WORDS
from ria.report.builder import build_report
from ria.report.reverse_stress import evaluate_reverse_stress, max_affordable_rent
from ria.report.risks import RISK_CODES, classify_risk_tiers, evaluate_risks
from ria.report.rules import apply_profile_rules
from ria.revenue import estimate, estimate_batch
from ria.scenarios import build_plan_draft

MONTH = "202609"


@pytest.fixture(scope="module")
def mock_data():
    provider = MockLocationProvider()
    sites = provider.resolve_sites("成都春熙路", city="成都")
    by_type = {s.type: s for s in sites}
    return {
        "sites": sites,
        "snapshots": {
            "mall": provider.fetch_snapshot(by_type["mall"], MONTH),
            "community": provider.fetch_snapshot(by_type["community"], MONTH),
        },
    }


def _profile(store_type="mall", **overrides) -> UserProfile:
    values = dict(
        budget=300000.0, city="成都", business_district="春熙路", category="奶茶",
        brand="示例奶茶", store_type=store_type, area_sqm=40.0,
        experience="first_time", involvement="full_time", risk_preference="conservative",
    )
    values.update(overrides)
    return UserProfile(**values)


def test_ac1_ac2_peer_relative_ordering_and_area_normalization(mock_data):
    mall, comm = mock_data["snapshots"]["mall"], mock_data["snapshots"]["community"]
    profile = _profile("community")
    ests = estimate_batch([mall, comm], profile)
    assert [e.calibration for e in ests] == ["peer_relative", "peer_relative"]
    assert ests[0].relative_heat.base > ests[1].relative_heat.base
    assert ests[0].daily_customers.base > ests[1].daily_customers.base
    for e in ests:
        assert 0.55 <= e.relative_heat.base <= 1.85
        assert e.capture_rate is None
        assert any("多候选点相对热度校准" in w for w in e.warnings)

    # AC-2：等密度、半径 1000m 与 500m（原始指数差 4 倍）→ 相对热度误差 < 1%
    def circle(radius, index, sid):
        return SiteSnapshot(
            site=SiteSpec(id=sid, name=sid, type="community", radius_m=radius, month=MONTH, is_mock=True),
            daily_traffic={"workday": index, "weekend": index, "holiday": index},
            month=MONTH, is_mock=True,
        )

    big = circle(1000.0, 4000.0, "big")
    small = circle(500.0, 1000.0, "small")
    e_big, e_small = estimate_batch([big, small], _profile("community"))
    err = abs(e_big.relative_heat.base - e_small.relative_heat.base) / e_big.relative_heat.base
    assert err < 0.01


def test_ac3_single_point_uncalibrated_guard(mock_data):
    for store_type, snap in mock_data["snapshots"].items():
        est = estimate(snap, _profile(store_type))
        assert est.calibration == "uncalibrated"
        assert est.relative_heat.base == pytest.approx(1.0, abs=1e-9)
        assert any("未校准" in w and "相对热度按 1.0" in w for w in est.warnings)


def test_ac4_price_buckets_and_tier_mismatch_risk(mock_data):
    snap = mock_data["snapshots"]["mall"]
    est = estimate(snap, _profile("mall"))
    assert est.extra["consumption_profile_key"] == "dining_consumption_level"
    assert est.extra["price_tier_fit"]["expected_dining_spend"] > 0

    low = copy.deepcopy(snap)
    low.demographics["dining_consumption_level"] = {"0-49": 0.80, "50-99": 0.15, "100-199": 0.05}
    prof = _profile("mall", category="火锅", brand="示例火锅")
    est_hotpot = estimate(low, prof, build_plan_draft("mall", prof).params)
    assert est_hotpot.extra["price_tier_fit"]["mismatch"] is True
    params = build_plan_draft("mall", prof).params
    calc = compute(params, prof, revenue_inputs=est_hotpot.to_financial_inputs())
    risks = evaluate_risks(prof, calc, revenue=est_hotpot, snapshot=low, params=params)
    assert "PRICE_TIER_MISMATCH" in {r.code for r in risks}


def test_ac5_audience_and_time_slot_with_guard(mock_data):
    # AC-5③：既有夹具仅 3 个小时 → insufficient_hours，不误报
    msnap = mock_data["snapshots"]["mall"]
    est_fix = estimate(msnap, _profile("mall"))
    assert est_fix.extra["time_slot_fit"]["status"] == "insufficient_hours"
    assert est_fix.extra["time_slot_fit"]["mismatch_level"] == "none"

    # AC-5①：低匹配客群 → AUDIENCE_MISMATCH(high)
    bad = copy.deepcopy(msnap)
    bad.demographics["age_distribution"] = {"45-49": 0.4, "50-54": 0.4, "55-59": 0.2}
    bad.demographics["dining_preference"] = {"火锅": 0.5, "家常菜": 0.5}
    bad.demographics["tgi"] = {"age:19-24": 0.4}
    bad.visitor_profile.pop("dining_preference", None)
    prof = _profile("mall")
    est_bad = estimate(bad, prof, build_plan_draft("mall", prof).params)
    params = build_plan_draft("mall", prof).params
    calc_bad = compute(params, prof, revenue_inputs=est_bad.to_financial_inputs())
    risks = evaluate_risks(prof, calc_bad, revenue=est_bad, snapshot=bad, params=params)
    aud = next((r for r in risks if r.code == "AUDIENCE_MISMATCH"), None)
    assert aud is not None and aud.severity == "high"

    # AC-5②：早餐店 × 夜间高峰 → TIME_SLOT_MISMATCH
    late = copy.deepcopy(msnap)
    late.hourly_traffic = {
        "8": 10.0, "9": 10.0, "10": 10.0, "12": 100.0, "18": 150.0,
        "19": 180.0, "20": 300.0, "21": 320.0, "22": 280.0, "23": 240.0,
    }
    prof_b = _profile("mall", category="早餐", brand="示例早餐")
    est_b = estimate(late, prof_b, build_plan_draft("mall", prof_b).params)
    assert est_b.extra["time_slot_fit"]["status"] == "ok"
    params_b = build_plan_draft("mall", prof_b).params
    calc_b = compute(params_b, prof_b, revenue_inputs=est_b.to_financial_inputs())
    risks_b = evaluate_risks(prof_b, calc_b, revenue=est_b, snapshot=late, params=params_b)
    assert "TIME_SLOT_MISMATCH" in {r.code for r in risks_b}


def test_ac6_competition_demand_supply_and_self_cannibalization(mock_data):
    def snap_with(density, index, items=None):
        comp = {"density_per_km2": density, "radius_m": 1000.0, "count": int(density * 3)}
        if items:
            comp["items"] = items
        return SiteSnapshot(
            site=SiteSpec(id="t", name="t", type="mall", radius_m=1000.0, month=MONTH, is_mock=True),
            daily_traffic={"workday": index, "weekend": index, "holiday": index},
            competition=comp, month=MONTH, is_mock=True,
        )

    # ① 固定客流，密度递增 → 竞争系数单调不增且 ≤ 1.0
    prev = None
    for density in (2.0, 6.0, 12.0, 30.0, 60.0):
        c = estimate(snap_with(density, 1000.0), _profile("mall")).competition_adjustment.base
        assert c <= 1.0
        if prev is not None:
            assert c <= prev + 1e-9
        prev = c
    # ② 高客流 + 同密度 → 竞争惩罚更轻（供需分母）
    anchor = CostParams(extras={"anchor_traffic_index": 1000.0})
    low = estimate(snap_with(24.0, 500.0), _profile("mall"), anchor)
    high = estimate(snap_with(24.0, 3000.0), _profile("mall"), anchor)
    assert high.competition_adjustment.base > low.competition_adjustment.base
    # ③ 同品牌 500m 内 → SELF_CANNIBALIZATION(high)；品牌「待定」不误报
    items = [{"name": "示例奶茶·春熙店", "brand": "示例奶茶", "distance_m": 280.0}]
    est_sc = estimate(snap_with(10.0, 1000.0, items), _profile("mall", brand="示例奶茶"))
    prof_sc = _profile("mall", brand="示例奶茶")
    params = build_plan_draft("mall", prof_sc).params
    calc_sc = compute(params, prof_sc, revenue_inputs=est_sc.to_financial_inputs())
    risks = evaluate_risks(prof_sc, calc_sc, revenue=est_sc, snapshot=snap_with(10.0, 1000.0, items), params=params)
    item = next((r for r in risks if r.code == "SELF_CANNIBALIZATION"), None)
    assert item is not None and item.severity == "high"
    est_placeholder = estimate(snap_with(10.0, 1000.0, items), _profile("mall", brand="待定"))
    assert est_placeholder.extra["self_cannibalization"]["status"] == "no_brand"


def test_ac7_reverse_stress_resubstitution():
    params = make_legacy_params()
    params.deposit_months = 3
    calc = compute(params)
    out = max_affordable_rent(calc, params, target_payback_months=24.0, profile=_profile("mall"))
    assert out["max_affordable_rent"] is not None
    sub = copy.deepcopy(params)
    sub.monthly_rent = out["max_affordable_rent"]
    assert compute(sub).payback_months == pytest.approx(24.0, abs=0.01)
    # 免租仍不可回本 → None + 中文说明
    impossible = max_affordable_rent(calc, params, target_payback_months=1.0)
    assert impossible["max_affordable_rent"] is None and "即使免租" in impossible["note"]
    # 60% 营收压力下现金存活月数与手工核算一致
    p2 = copy.deepcopy(params)
    p2.working_capital = 30000.0
    calc2 = compute(p2)
    agg = evaluate_reverse_stress(calc2, p2, profile=_profile("mall"))
    cf = 81000.0 * 0.6 * 0.65 - 35500.0
    assert agg["stress_monthly_net_cashflow"] == pytest.approx(cf, abs=0.02)
    assert agg["working_capital_runway_months"] == pytest.approx(30000.0 / (-cf), abs=0.02)


def test_ac8_all_risk_codes_mapped_and_report_contains_gate_reverse_claim(mock_data):
    assert len(RISK_CODES) == 30  # P2 后 26 → 30；P2-AC-4 复验 30 类全覆盖
    cfg_gate = classify_risk_tiers([], config=None)
    assert cfg_gate["gate_status"] == "green_conditional"

    snap = mock_data["snapshots"]["community"]
    profile = _profile("community")
    params = build_plan_draft("community", profile).params
    params = copy.deepcopy(params)
    params.extras = {
        **dict(params.extras or {}),
        "defaults_used": True,
        "franchise_claim": {"monthly_revenue": 200000.0, "payback_months": 5.0},
    }
    est = estimate(snap, profile, params)
    outcome = apply_profile_rules(profile, params)
    calc = compute(outcome.params, profile, revenue_inputs=est.to_financial_inputs())

    from ria.contracts import PlanVersion

    version = PlanVersion(
        version_id="v-ac8", plan_id="p-ac8", version_no=1, status="confirmed",
        profile=profile, site=snap.site, snapshot=snap, params=params,
        assumptions=est.assumptions, revenue=est, calc=calc,
        created_at="2027-01-02T10:00:00+08:00",
    )
    report = build_report(version, calc, est)
    gate = report.meta["decision_gate"]
    assert gate["gate_status"] in {"red_blocked", "amber_negotiate", "blue_verify_first", "green_conditional"}
    assert gate["counts"]["unmapped"] == 0
    assert report.meta["franchise_claim"]["provided"] is True
    assert report.meta["franchise_claim"]["over_optimistic"] is True
    assert "CLAIM_OVER_OPTIMISTIC" in report.meta["risk_codes"]
    md = report.markdown
    for keyword in (
        "决策门禁（三层）",
        "逆向底线与安全边际",
        "最高可承受月租金",
        "目标回本所需最低日客流",
        "低谷期现金存活月数",
        "招商口径核验",
    ):
        assert keyword in md
    # AC-9：禁用词零命中
    haystack = "\n".join(
        [md, report.summary, report.disclaimer]
        + [r.evidence + r.message + r.suggestion for r in report.risks]
    )
    assert [w for w in FORBIDDEN_ABSOLUTE_WORDS if w in haystack] == []


def test_ac10_new_assumptions_have_sources(mock_data):
    snap = mock_data["snapshots"]["mall"]
    profile = _profile("mall")
    params = build_plan_draft("mall", profile).params
    est = estimate(snap, profile, params)
    assert all(a.source is not None for a in est.assumptions)
    fields = {a.field for a in est.assumptions}
    assert {"audience_fit", "time_slot_fit", "price_tier_fit"} <= fields
    assert est.sources and all(isinstance(s, SourceRef) for s in est.sources)
