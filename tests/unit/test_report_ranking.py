"""P2-1 多点位批量排序 / 门禁优先 / 帕累托前沿 / 报告集成单测（P2-AC-1 等）。"""
from __future__ import annotations

import copy

import pytest

from ria.calc.defaults import make_legacy_params
from ria.calc.engine import compute
from ria.calc.montecarlo import run_monte_carlo
from ria.contracts import (
    CalcResult,
    ComparisonColumn,
    ComparisonResult,
    ComparisonRow,
    CostParams,
    PlanVersion,
    RangeValue,
    RevenueEstimate,
    RiaValidationError,
    RiskItem,
    SiteSnapshot,
    SiteSpec,
    SourceRef,
    UserProfile,
)
from ria.location import MockLocationProvider
from ria.report.advice import FORBIDDEN_ABSOLUTE_WORDS
from ria.report.builder import build_report
from ria.report.ranking import (
    DEFAULT_SITE_RANKING_CONFIG,
    GATE_ORDER_PRIORITY,
    rank_candidates,
    score_candidate,
)
from ria.report.risks import classify_risk_tiers, evaluate_risks
from ria.revenue import estimate
from ria.scenarios import build_plan_draft
from tests.fixtures.samples import sample_revenue_estimate

MONTH = "202609"


def _profile(pref="balanced", **overrides):
    values = dict(
        budget=300000.0, city="成都", business_district="建设路", category="奶茶",
        brand="示例奶茶", store_type="community", experience="first_time",
        involvement="full_time", risk_preference=pref,
    )
    values.update(overrides)
    return UserProfile(**values)


@pytest.fixture(scope="module")
def mock_data():
    provider = MockLocationProvider()
    sites = provider.resolve_sites("成都春熙路", city="成都")
    by_type = {s.type: s for s in sites}
    return {
        "snapshots": {
            "mall": provider.fetch_snapshot(by_type["mall"], MONTH),
            "community": provider.fetch_snapshot(by_type["community"], MONTH),
        }
    }


def _candidate_case(snapshot, profile, **param_overrides):
    params = copy.deepcopy(build_plan_draft("community", profile).params)
    params.extras = {**dict(params.extras or {}), "defaults_used": True}
    for key, value in param_overrides.items():
        setattr(params, key, value)
    est = estimate(snapshot, profile, params)
    calc = compute(params, profile, revenue_inputs=est.to_financial_inputs())
    return params, est, calc


def _prescored(cid, *, gate="green_conditional", score=80.0, inv=200000.0, profit=10000.0, loss=0.1, pb=20.0):
    return {
        "candidate_id": cid,
        "label": cid,
        "gate_status": gate,
        "gate_label": gate,
        "score": score,
        "dimensions": {
            "payback_speed": 70.0,
            "downside_safety": 70.0,
            "location_fit": 70.0,
            "capital_efficiency": 70.0,
        },
        "initial_investment": inv,
        "monthly_net_profit": profit,
        "first_year_loss_prob": loss,
        "cash_crunch_prob": 0.1,
        "payback_overall_p50": pb,
    }


def test_score_candidate_full_metrics_and_talking_points(mock_data):
    snap = mock_data["snapshots"]["community"]
    profile = _profile()
    params, est, calc = _candidate_case(snap, profile, monthly_rent=18000.0)
    mc = run_monte_carlo(calc, est, params, profile=profile, category_key="milk_tea")
    risks = evaluate_risks(profile, calc, revenue=est, snapshot=snap, params=params, monte_carlo=mc)
    gate = classify_risk_tiers(risks)
    scored = score_candidate(
        site=snap.site,
        label="社区候选",
        profile=profile,
        params=params,
        revenue=est,
        calc=calc,
        risks=risks,
        gate=gate,
        monte_carlo=mc,
    )
    assert scored["candidate_id"] == snap.site.id
    assert scored["label"] == "社区候选"
    assert 0.0 <= scored["score"] <= 100.0
    assert set(scored["dimensions"]) == {"payback_speed", "downside_safety", "location_fit", "capital_efficiency"}
    assert scored["weights"]["downside_safety"] == pytest.approx(0.30)
    assert scored["initial_investment"] > 0
    assert scored["first_year_loss_prob"] == pytest.approx(mc["first_year_loss_prob"])
    assert scored["risk_codes"] == [r.code for r in risks]
    assert scored["gate_status"] == gate["gate_status"]
    assert scored["is_red_blocked"] == (gate["gate_status"] == "red_blocked")
    assert isinstance(scored["deductions"], list)
    assert isinstance(scored["talking_points"], list)


def test_score_candidate_preference_weights_and_validation(mock_data):
    snap = mock_data["snapshots"]["community"]
    params, est, calc = _candidate_case(snap, _profile())
    mc = {"n_trials": 100, "first_year_loss_prob": 0.05, "cash_crunch_prob": 0.1, "payback_overall_p50": 20.0}
    reverse = {"max_affordable_rent": 15000.0, "rent_gap": 0.0, "rent_cut_pct": 0.0, "safety_margin_pct": 0.25, "required_daily_customers": 80.0, "stress_monthly_net_cashflow": -100.0}
    cons = score_candidate(calc=calc, revenue=est, params=params, profile=_profile("conservative"), monte_carlo=mc, reverse_stress=reverse)
    aggr = score_candidate(calc=calc, revenue=est, params=params, profile=_profile("aggressive"), monte_carlo=mc, reverse_stress=reverse)
    assert cons["weights"]["downside_safety"] == pytest.approx(0.45)
    assert aggr["weights"]["downside_safety"] == pytest.approx(0.20)
    assert cons["weights"]["payback_speed"] == pytest.approx(0.20)
    assert aggr["weights"]["payback_speed"] == pytest.approx(0.35)
    # 配置之和必须 = 1.0 ± 1e-6
    bad = {"site_ranking": {"weights": {"balanced": {"payback_speed": 0.5, "downside_safety": 0.5, "location_fit": 0.5, "capital_efficiency": 0.1}}}}
    with pytest.raises(RiaValidationError) as exc:
        score_candidate(calc=calc, revenue=est, params=params, profile=_profile("balanced"), config=bad)
    assert "1.0" in str(exc.value)
    missing = {"site_ranking": {"weights": {"balanced": {"payback_speed": 1.0}}}}
    with pytest.raises(RiaValidationError):
        score_candidate(calc=calc, revenue=est, params=params, profile=_profile("balanced"), config=missing)
    neg = {"site_ranking": {"weights": {"balanced": {"payback_speed": -0.1, "downside_safety": 0.5, "location_fit": 0.3, "capital_efficiency": 0.3}}}}
    with pytest.raises(RiaValidationError):
        rank_candidates([_prescored("a")], _profile("balanced"), config=neg)
    bad_type = {"site_ranking": {"weights": {"balanced": []}}}
    with pytest.raises(RiaValidationError):
        score_candidate(calc=calc, revenue=est, params=params, profile=_profile(), config=bad_type)


def test_downside_weight_conservative_advantage_over_aggressive():
    # 同一低亏损概率 vs 高亏损概率候选，保守模式给安全垫更高权重 → 低亏损概率优势更明显
    base_calc = CalcResult(
        total_initial_investment=200000.0,
        monthly_revenue=80000.0,
        monthly_total_cost=65000.0,
        monthly_net_profit=15000.0,
        payback_months=15.0,
        annual_roi=0.9,
        fixed_monthly_costs=30000.0,
    )
    mc_low = {"n_trials": 100, "first_year_loss_prob": 0.05, "cash_crunch_prob": 0.05, "payback_overall_p50": 15.0}
    mc_high = {"n_trials": 100, "first_year_loss_prob": 0.45, "cash_crunch_prob": 0.55, "payback_overall_p50": 15.0}
    params = make_legacy_params()
    params.budget = 300000.0
    rev = {
        "daily_customers": {"low": 100, "base": 150, "high": 200},
        "average_order_value": {"low": 15, "base": 18, "high": 22},
        "monthly_revenue": {"low": 45000, "base": 81000, "high": 120000},
        "calibration": "uncalibrated",
    }
    rev_obj = RevenueEstimate.from_dict(rev)
    low_cons = score_candidate(calc=base_calc, revenue=rev_obj, params=params, profile=_profile("conservative"), monte_carlo=mc_low)
    high_cons = score_candidate(calc=base_calc, revenue=rev_obj, params=params, profile=_profile("conservative"), monte_carlo=mc_high)
    low_aggr = score_candidate(calc=base_calc, revenue=rev_obj, params=params, profile=_profile("aggressive"), monte_carlo=mc_low)
    high_aggr = score_candidate(calc=base_calc, revenue=rev_obj, params=params, profile=_profile("aggressive"), monte_carlo=mc_high)
    assert (low_cons["score"] - high_cons["score"]) > (low_aggr["score"] - high_aggr["score"])


def test_gate_first_ordering_red_never_before_non_red():
    high_red = _prescored("red-high", gate="red_blocked", score=99.0, inv=100000, profit=99999, loss=0.0)
    green = _prescored("green-low", gate="green_conditional", score=10.0, inv=500000, profit=100, loss=0.9)
    blue = _prescored("blue-mid", gate="blue_verify_first", score=50.0, inv=300000, profit=5000, loss=0.4)
    amber = _prescored("amber-mid", gate="amber_negotiate", score=70.0, inv=200000, profit=10000, loss=0.2)
    res = rank_candidates([high_red, green, amber, blue], _profile())
    ids = [c["candidate_id"] for c in res["ranking"]]
    assert ids == ["green-low", "blue-mid", "amber-mid", "red-high"]
    assert res["ranking"][-1]["is_red_blocked"] is True
    assert res["counts"]["red_blocked"] == 1
    assert res["counts"]["total"] == 4
    # 红线点位永远不能进入帕累托前沿
    assert "red-high" not in res["pareto_frontier"]


def test_tie_break_deterministic_and_source_order_independent():
    a = _prescored("b-cand", score=80.0, loss=0.1, pb=20.0)
    b = _prescored("a-cand", score=80.0, loss=0.1, pb=20.0)
    c = _prescored("c-cand", score=80.0, loss=0.05, pb=25.0)
    res1 = rank_candidates([a, b, c], _profile())
    res2 = rank_candidates([c, b, a], _profile())
    assert [x["candidate_id"] for x in res1["ranking"]] == [x["candidate_id"] for x in res2["ranking"]]
    # 同分先按 first_year_loss_prob 升序，再按 payback，再 candidate_id
    ids = [x["candidate_id"] for x in res1["ranking"]]
    assert ids[0] == "c-cand"
    assert ids[1:] == ["a-cand", "b-cand"]


def test_pareto_frontier_dominance_exact():
    # a 支配 b；c 与 a 互不支配；d 与 a 完全相同；red 被排除
    a = _prescored("a", score=85, inv=200000, profit=15000, loss=0.10)
    b = _prescored("b", score=80, inv=250000, profit=12000, loss=0.20)  # 三项均劣于 a
    c = _prescored("c", score=75, inv=150000, profit=9000, loss=0.15)   # 投入更低但利润/亏损更差
    d = _prescored("d", score=85, inv=200000, profit=15000, loss=0.10)  # 与 a 相同（不严格支配）
    red = _prescored("red", gate="red_blocked", score=99, inv=50000, profit=50000, loss=0.0)
    res = rank_candidates([a, b, c, d, red], _profile())
    by_id = {row["candidate_id"]: row for row in res["ranking"]}
    assert by_id["b"]["is_pareto_optimal"] is False
    assert "a" in by_id["b"]["dominated_by"]
    assert by_id["a"]["is_pareto_optimal"] is True
    assert by_id["c"]["is_pareto_optimal"] is True
    assert by_id["d"]["is_pareto_optimal"] is True
    assert by_id["red"]["is_pareto_optimal"] is False
    assert set(res["pareto_frontier"]) == {"a", "c", "d"}
    assert all(cid not in res["pareto_frontier"] for cid in ("b", "red"))


def test_rank_candidates_input_errors():
    with pytest.raises(RiaValidationError):
        rank_candidates([], _profile()) if False else rank_candidates("bad", _profile())  # type: ignore[arg-type]
    with pytest.raises(RiaValidationError):
        rank_candidates(["not-mapping"], _profile())  # type: ignore[list-item]
    with pytest.raises(RiaValidationError):
        rank_candidates([_prescored("dup"), _prescored("dup")], _profile())
    with pytest.raises(RiaValidationError):
        rank_candidates([{"candidate_id": "x"}], _profile())  # 无 calc 触发 score_candidate 校验


def test_rank_candidates_empty_and_pref_fallback():
    res = rank_candidates([], _profile("weird"))
    assert res["ranking"] == [] and res["pareto_frontier"] == []
    assert res["risk_preference"] == "balanced"
    assert res["counts"]["total"] == 0
    assert "不构成投资建议" in res["disclaimer"]


def test_score_candidate_fallbacks_without_mc_revenue_reverse_and_calcs():
    calc = CalcResult(
        total_initial_investment=300000.0,
        monthly_revenue=60000.0,
        monthly_total_cost=60000.0,
        monthly_net_profit=0.0,
        payback_months=None,
        annual_roi=-0.1,
        fixed_monthly_costs=20000.0,
        params_snapshot={"monthly_rent": 5000.0, "operating_days_per_month": 30.0},
    )
    profile = _profile("conservative", budget=200000.0)
    params = CostParams(monthly_rent=5000.0, budget=200000.0)
    scored = score_candidate(
        calc=calc,
        params=params,
        profile=profile,
        gate={"gate_status": "amber_negotiate"},
    )
    assert scored["gate_status"] == "amber_negotiate"
    # 无 revenue：用 uncalibrated，无 mc 时用净利润正负兜底
    assert scored["calibration"] == "uncalibrated"
    assert scored["first_year_loss_prob"] == 1.0
    assert scored["payback_overall_p50"] is None
    assert scored["dimensions"]["payback_speed"] == 0.0
    assert any("未校准" in item or "校准" in item for item in scored["deductions"])
    assert any("超预算" in item for item in scored["deductions"])
    assert any("ROI 为负" in item for item in scored["deductions"])
    # 不传 reverse 时自动调用 evaluate_reverse_stress

    # 分析 risks 映射自动分类（不传 gate）
    risks = [RiskItem(code="BUDGET_OVER", title="预算", severity="medium")]
    scored2 = score_candidate(calc=calc, params=params, profile=profile, risks=risks)
    assert scored2["gate_status"] == "amber_negotiate"


def test_score_candidate_price_mismatch_time_slot_mismatch_and_talking_points(mock_data):
    snap = mock_data["snapshots"]["community"]
    profile = _profile()
    params, est, calc = _candidate_case(snap, profile, monthly_rent=9000.0)
    est2 = copy.deepcopy(est)
    est2.calibration = "peer_relative"
    est2.extra = {
        **dict(est.extra),
        "audience_fit": {"score": 0.35},
        "time_slot_fit": {"status": "ok", "alignment_ratio": 0.40, "mismatch_level": "high"},
        "competition_analysis": {"agglomeration_stage": "oversaturated"},
        "price_tier_fit": {"mismatch": True},
    }
    mc = {"n_trials": 100, "first_year_loss_prob": 0.50, "cash_crunch_prob": 0.60, "payback_overall_p50": 60.0}
    reverse = {
        "max_affordable_rent": 6000.0,
        "rent_gap": 3000.0,
        "rent_cut_pct": 0.3333,
        "safety_margin_pct": -0.25,
        "required_daily_customers": 200.0,
        "stress_monthly_net_cashflow": -5000.0,
    }
    scored = score_candidate(
        calc=calc, revenue=est2, params=params, profile=profile, monte_carlo=mc,
        reverse_stress=reverse, lifecycle={"enabled": True, "lease_coverage_ratio": 0.8, "lease_term_months": 24},
    )
    assert scored["dimensions"]["location_fit"] < 50
    assert any("价格带" in d for d in scored["deductions"])
    assert any("租金谈判" in t for t in scored["talking_points"])
    assert any("客流目标" in t for t in scored["talking_points"])
    assert any("概率风险" in t for t in scored["talking_points"])
    assert any("租约谈判" in t for t in scored["talking_points"])
    # time_slot medium mismatch 分支
    est3 = copy.deepcopy(est2)
    est3.extra["time_slot_fit"] = {"status": "ok", "alignment_ratio": 0.90, "mismatch_level": "medium"}
    scored3 = score_candidate(calc=calc, revenue=est3, params=params, profile=profile)
    assert scored3["components"]["location_fit"]["time_slot"] <= 0.60


def test_screen_sites_end_to_end_and_batch_limits(mock_data):
    from ria.ui import flows

    snap_mall = mock_data["snapshots"]["mall"]
    snap_comm = mock_data["snapshots"]["community"]
    profile = _profile("balanced")
    params_mall = copy.deepcopy(build_plan_draft("mall", profile).params)
    params_comm = copy.deepcopy(build_plan_draft("community", profile).params)
    params_mall.extras = {**dict(params_mall.extras or {}), "defaults_used": True}
    params_comm.extras = {**dict(params_comm.extras or {}), "defaults_used": True}
    result = flows.screen_sites(
        [
            {"snapshot": snap_mall, "params": params_mall, "label": "商场点"},
            (snap_comm, params_comm),
        ],
        profile,
    )
    assert result["count"] == 2
    ranking = result["site_ranking"]
    assert len(ranking["ranking"]) == 2
    assert {c["candidate_id"] for c in ranking["ranking"]} == {snap_mall.site.id, snap_comm.site.id}
    # 批量至少 2 个 / 最多 10 个
    with pytest.raises(RiaValidationError):
        flows.screen_sites([(snap_comm, params_comm)], profile)
    with pytest.raises(RiaValidationError):
        flows.screen_sites([(snap_comm, params_comm)] * 11, profile)
    with pytest.raises(RiaValidationError):
        flows.screen_sites(["bad", "bad2"], profile)  # type: ignore[list-item]
    with pytest.raises(RiaValidationError):
        flows.screen_sites([(None, params_comm), (snap_comm, params_comm)], profile)  # type: ignore[list-item]
    with pytest.raises(RiaValidationError):
        flows.screen_sites([(snap_comm, None), (snap_comm, params_comm)], profile)  # type: ignore[list-item]


def test_report_ranking_section_and_comparison_fallback(mock_data):
    snap_mall = mock_data["snapshots"]["mall"]
    snap_comm = mock_data["snapshots"]["community"]
    profile = _profile("balanced")
    params_mall, est_mall, calc_mall = _candidate_case(snap_mall, profile)
    params_comm, est_comm, calc_comm = _candidate_case(snap_comm, profile)
    ranked = rank_candidates(
        [
            {"candidate_id": "mall", "label": "商场点", "calc": calc_mall, "revenue": est_mall, "params": params_mall, "profile": profile, "gate": {"gate_status": "red_blocked"}},
            {"candidate_id": "community", "label": "社区点", "calc": calc_comm, "revenue": est_comm, "params": params_comm, "profile": profile, "gate": {"gate_status": "amber_negotiate"}},
            {"candidate_id": "comm2", "label": "社区点2", "calc": calc_comm, "revenue": est_comm, "params": params_comm, "profile": profile, "gate": {"gate_status": "green_conditional"}},
        ],
        profile,
    )
    version = PlanVersion(
        version_id="v1", plan_id="p1", version_no=1, label="社区点", status="draft",
        profile=profile, snapshot=snap_comm, params=params_comm, revenue=est_comm, calc=calc_comm,
    )
    version.extra = {**dict(version.extra or {}), "site_ranking": ranked}
    report = build_report(version, calc_comm, revenue=est_comm)
    assert report.meta["site_ranking"] is not None
    sec = report.section("site_ranking")
    assert sec is not None
    assert "多候选点位综合筛选与帕累托前沿" in report.markdown
    assert "实地踩点优先级" in report.markdown
    assert "候选点位核心谈判筹码" in report.markdown or not ranked.get("negotiation_points")
    assert not [w for w in FORBIDDEN_ABSOLUTE_WORDS if w in report.markdown]

    # 通过对比（>=2 列）自动生成简化排序章节
    comp = ComparisonResult(
        columns=[
            ComparisonColumn(id="c1", label="点位A", plan_name="方案A", meta={"site_name": "点位A"}),
            ComparisonColumn(id="c2", label="点位B", plan_name="方案B", meta={"site_name": "点位B"}),
        ],
        rows=[
            ComparisonRow(key="initial_investment", label="初始投入", values=[300000.0, 200000.0], unit="元"),
            ComparisonRow(
                key="monthly_net_profit_range", label="月净利", kind="range",
                values=[RangeValue(-1000, 5000, 12000), RangeValue(3000, 9000, 18000)], unit="元/月",
            ),
            ComparisonRow(key="payback_months", label="回本周期", values=[None, 22.0], unit="月"),
        ],
    )
    version_plain = PlanVersion(
        version_id="v2", plan_id="p1", version_no=2, label="社区点", status="draft",
        profile=profile, snapshot=snap_comm, params=params_comm, revenue=est_comm, calc=calc_comm,
    )
    report2 = build_report(version_plain, calc_comm, revenue=est_comm, comparisons=comp)
    assert report2.section("site_ranking") is not None
    assert "简化提取" in report2.markdown
    assert report2.meta["site_ranking"]["derived_from_comparison"] is True
    # 单列对比不生成 ranking
    comp1 = copy.deepcopy(comp)
    comp1.columns = [comp.columns[0]]
    report3 = build_report(version_plain, calc_comm, revenue=est_comm, comparisons=comp1)
    assert report3.section("site_ranking") is None


def test_rank_candidates_gate_given_vs_risks_classification(mock_data):
    snap = mock_data["snapshots"]["community"]
    profile = _profile()
    params, est, calc = _candidate_case(snap, profile)
    risks = evaluate_risks(profile, calc, revenue=est, snapshot=snap, params=params)
    res = rank_candidates(
        [
            {"candidate_id": "x", "label": "X", "calc": calc, "revenue": est, "params": params, "risks": risks, "profile": profile},
        ],
        profile,
    )
    assert len(res["ranking"]) == 1
    assert res["ranking"][0]["gate_status"] == classify_risk_tiers(risks)["gate_status"]
    # 默认配置结构完整、权重和 = 1
    for pref, w in DEFAULT_SITE_RANKING_CONFIG["weights"].items():
        assert sum(w.values()) == pytest.approx(1.0)
    assert GATE_ORDER_PRIORITY["green_conditional"] < GATE_ORDER_PRIORITY["red_blocked"]


def test_score_candidate_mapping_inputs_and_config_variants():
    # 传入 dict 形态的 profile/calc/params/revenue/site，以及仅有 weights 的配置
    calc_dict = {
        "total_initial_investment": 200000.0,
        "monthly_revenue": 80000.0,
        "monthly_total_cost": 65000.0,
        "monthly_net_profit": 15000.0,
        "payback_months": 13.33,
        "fixed_monthly_costs": 30000.0,
        "monthly_roi": 0.05,
        "monthly_total_cost": 65000.0,
    }
    params_dict = {"monthly_rent": 5000.0, "budget": 300000.0, "operating_days_per_month": 30.0}
    revenue_dict = {
        "daily_customers": {"low": 100, "base": 150, "high": 200},
        "average_order_value": {"low": 15, "base": 18, "high": 22},
        "monthly_revenue": {"low": 45000, "base": 81000, "high": 120000},
        "calibration": "peer_relative",
        "extra": {
            "audience_fit": {"score": 0.8},
            "time_slot_fit": {"status": "ok", "alignment_ratio": 0.9, "mismatch_level": "low"},
            "competition_analysis": {"agglomeration_stage": "healthy_cluster"},
            "price_tier_fit": {"mismatch": False},
        },
    }
    scored = score_candidate(
        site={"id": "sid", "name": "字典点位"},
        profile={"risk_preference": "balanced", "budget": 300000.0},
        calc=calc_dict, params=params_dict, revenue=revenue_dict,
        risks=[{"code": "BUDGET_OVER", "title": "预算", "severity": "medium"}],
        config={"weights": DEFAULT_SITE_RANKING_CONFIG["weights"]},
    )
    assert scored["candidate_id"] == "sid"
    assert scored["annual_roi"] == pytest.approx(0.6)
    assert scored["gate_status"] == "amber_negotiate"
    # 配置分段为空 / 非法 profile 字典回退
    scored2 = score_candidate(
        calc=CalcResult(total_initial_investment=100000, monthly_net_profit=1000, payback_months=10, monthly_revenue=1000, monthly_total_cost=0),
        profile={"risk_preference": "balanced", "bad": object()},
        config={},
    )
    assert scored2["candidate_id"] == "候选点位"
    # 畸形 profile 对象（非映射）回退空画像
    assert score_candidate(calc=CalcResult(total_initial_investment=1, monthly_net_profit=1), profile=123)["risk_preference"] == "balanced"
    # calc / revenue / params 解析异常容错
    with pytest.raises(RiaValidationError):
        score_candidate(calc={"total_initial_investment": "bad"}, profile={})
    scored3 = score_candidate(
        calc=CalcResult(
            total_initial_investment=100000, monthly_revenue=10000, monthly_total_cost=9000,
            monthly_net_profit=1000, fixed_monthly_costs=5000, payback_months=10,
            params_snapshot={"bad": object()},
        ),
        params={"bad_field": object()},
        revenue={"daily_customers": "bad"},
    )
    assert scored3["candidate_id"] == "候选点位"
    # 配置中 payback 阈值自定义；非法配置回退默认
    cfg_custom = {"site_ranking": {"weights": DEFAULT_SITE_RANKING_CONFIG["weights"]}, "risks": {"payback_threshold_months": {"balanced": 12, "default": 24}}}
    scored4 = score_candidate(
        calc=CalcResult(total_initial_investment=100000, monthly_net_profit=1000, payback_months=10, monthly_revenue=1000, monthly_total_cost=0),
        profile=_profile("balanced"), config=cfg_custom,
    )
    assert scored4["dimensions"]["payback_speed"] == 100.0
    cfg_bad = {"risks": {"payback_threshold_months": "bad"}, "site_ranking": {"weights": DEFAULT_SITE_RANKING_CONFIG["weights"]}}
    assert score_candidate(calc=CalcResult(total_initial_investment=1, monthly_net_profit=1, payback_months=20), config=cfg_bad)["risk_preference"] == "balanced"


def test_score_candidate_edge_branches_minimal_and_talking_points():
    # 无预算、无 revenue、无 reverse、无 mc；只有 calc；覆盖默认分支
    calc = CalcResult(
        total_initial_investment=100000.0, monthly_revenue=30000.0,
        monthly_total_cost=28000.0, monthly_net_profit=2000.0,
        payback_months=50.0, fixed_monthly_costs=20000.0, annual_roi=0.0,
    )
    scored = score_candidate(calc=calc, profile=UserProfile(risk_preference="balanced"))
    assert scored["calibration"] == "uncalibrated"
    assert scored["components"]["capital_efficiency"]["budget_fit"] == pytest.approx(0.70)
    # 高 calib + 低概率 + 正压力现金流 → 不追加概率/数据核实/现金缓冲条目
    reverse = {
        "max_affordable_rent": 12000.0, "rent_gap": 0.0, "rent_cut_pct": 0.0,
        "safety_margin_pct": 0.10, "required_daily_customers": 80.0,
        "stress_monthly_net_cashflow": 100.0,
    }
    mc = {"n_trials": 100, "first_year_loss_prob": 0.05, "cash_crunch_prob": 0.05, "payback_overall_p50": 18.0}
    rev = RevenueEstimate.from_dict({
        "daily_customers": {"low": 100, "base": 150, "high": 200},
        "average_order_value": {"low": 15, "base": 18, "high": 22},
        "monthly_revenue": {"low": 45000, "base": 81000, "high": 120000},
        "calibration": "reference_store",
        "extra": {
            "time_slot_fit": {"status": "ok", "alignment_ratio": 0.95, "mismatch_level": "none"},
            "competition_analysis": {"agglomeration_stage": "healthy_cluster"},
            "price_tier_fit": {"mismatch": False},
        },
    })
    scored2 = score_candidate(
        calc=calc, revenue=rev, params=CostParams(monthly_rent=5000.0, budget=300000.0),
        profile=_profile(), reverse_stress=reverse, monte_carlo=mc,
    )
    assert not any("概率风险" in t for t in scored2["talking_points"])
    assert not any("数据核实" in t for t in scored2["talking_points"])
    # 无 max_affordable_rent 的 reverse 分支；无 rev_info 时 talking_points 不走
    scored3 = score_candidate(calc=calc, revenue=rev, params=CostParams(monthly_rent=0.0, budget=300000.0), reverse_stress={"safety_margin_pct": -0.3}, monte_carlo=mc)
    assert scored3["safety_margin_pct"] == pytest.approx(-0.3)
    # 无资金余量/无 required/正 stress 分支
    reverse_no_rent = {"safety_margin_pct": 0.1, "max_affordable_rent": None, "stress_monthly_net_cashflow": 100.0, "required_daily_customers": None}
    scored4 = score_candidate(calc=calc, revenue=rev, params=CostParams(budget=300000.0), reverse_stress=reverse_no_rent, monte_carlo=mc)
    assert isinstance(scored4["talking_points"], list)


def test_rank_candidates_edge_ids_gates_and_none_input():
    res_none = rank_candidates(None, _profile())  # type: ignore[arg-type]
    assert res_none["ranking"] == []
    # 预评分候选：未知门禁回退 blue；空 candidate_id 报错；缺 candidate_id 但 label 生成 id
    pre = _prescored("")
    with pytest.raises(RiaValidationError):
        rank_candidates([pre], _profile())
    pre_unknown = _prescored("x")
    pre_unknown["gate_status"] = "weird"
    res = rank_candidates([pre_unknown], _profile())
    assert res["ranking"][0]["gate_status"] == "blue_verify_first"
    # raw dict 只有 calc，无 candidate_id/label 时自动生成 cand-1
    calc = CalcResult(total_initial_investment=100000, monthly_net_profit=1000, monthly_revenue=1000, monthly_total_cost=0, payback_months=10)
    res2 = rank_candidates([{"calc": calc}], _profile())
    assert res2["ranking"][0]["candidate_id"].startswith("cand-")

    # _resolve_config 配置异常回退默认（构造会让 load_profile_rules_config 抛错的 config 类型）
    import ria.report.ranking as ranking_mod

    orig = ranking_mod.load_profile_rules_config

    def _boom():
        raise RuntimeError("boom")

    ranking_mod.load_profile_rules_config = _boom  # type: ignore[assignment]
    try:
        scored = score_candidate(calc=calc, profile=_profile())
        assert scored["weights"]["downside_safety"] == pytest.approx(0.30)
    finally:
        ranking_mod.load_profile_rules_config = orig  # type: ignore[assignment]
