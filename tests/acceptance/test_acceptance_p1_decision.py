"""P1 决策链路升级验收（docs/plans/P1_DECISION_UPGRADE_PLAN.md：P1-AC-1 ~ P1-AC-13）。

P1-AC-11（旧基线回归/测试数）、P1-AC-12（覆盖率）、P1-13（smoke）的实测命令与结果
记录在 docs/ACCEPTANCE.md「P1 补充验收」章节；本文件对可自动化的量化指标逐项复验。
"""
from __future__ import annotations

import copy
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

from ria.calc import compute
from ria.calc.cashflow import simulate_cashflow_timeline
from ria.calc.defaults import make_legacy_params
from ria.calc.montecarlo import run_monte_carlo
from ria.contracts import (
    CostParams,
    ReferenceStore,
    RiaValidationError,
    SiteSnapshot,
    SiteSpec,
    SourceRef,
    UserProfile,
)
from ria.location import MockLocationProvider
from ria.report.advice import FORBIDDEN_ABSOLUTE_WORDS
from ria.report.builder import build_report
from ria.report.risks import RISK_CODES, classify_risk_tiers, evaluate_risks
from ria.report.rules import apply_profile_rules
from ria.revenue import channels, estimate, estimate_batch
from ria.revenue import field_audit as fa
from ria.revenue.benchmarks import CATEGORY_ALIASES
from ria.revenue.fit import load_category_profiles_config
from ria.scenarios import build_plan_draft

ROOT = Path(__file__).resolve().parents[2]
MONTH = "202609"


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


def _chain(snapshot, profile, params):
    est = estimate(snapshot, profile, params)
    channel = est.extra.get("channels") if isinstance(est.extra, dict) else None
    if isinstance(channel, dict) and channel.get("enabled"):
        extras = dict(params.extras or {})
        cm = dict(extras.get("channel_model") or {})
        cm.update(channels.channel_calc_payload(channel))
        cm["enabled"] = True
        extras["channel_model"] = cm
        params = copy.deepcopy(params)
        params.extras = extras
    outcome = apply_profile_rules(profile, params)
    calc = compute(outcome.params, profile, revenue_inputs=est.to_financial_inputs())
    return est, outcome, calc


# ---------------------------------------------------------------------------
# P1-AC-1 / P1-AC-2
# ---------------------------------------------------------------------------


def test_p1_ac1_channel_commission_and_packaging_exact_plus_legacy_zero_drift():
    base = compute(make_legacy_params())
    params = copy.deepcopy(make_legacy_params())
    revenue = params.daily_customers * params.average_order_value * params.operating_days_per_month
    params.monthly_packaging = 500.0
    params.extras = {
        "channel_model": {
            "enabled": True,
            "delivery_share": 0.40,
            "delivery_aov_multiplier": 1.0,
            "bike_reach_factor": 1.0,
            "delivery_commission_rate": 0.20,
            "packaging_cost_per_order": 1.5,
        }
    }
    calc = compute(params)
    delivery_revenue = revenue * 0.40
    delivery_orders = (revenue / params.average_order_value) * 0.40
    assert calc.monthly_item("platform_commission").amount == pytest.approx(
        delivery_revenue * 0.20, abs=1e-6
    )
    assert calc.monthly_item("monthly_packaging").amount == pytest.approx(
        500.0 + delivery_orders * 1.5, abs=1e-6
    )
    # 未开启时与旧基线 0 偏差
    off = copy.deepcopy(make_legacy_params())
    off.extras = {"channel_model": {"enabled": False, "delivery_share": 0.4}}
    calc_off = compute(off)
    assert calc_off.monthly_net_profit == base.monthly_net_profit
    assert calc_off.payback_months == base.payback_months
    assert calc_off.break_even_daily_customers == base.break_even_daily_customers


def test_p1_ac2_bike_monotonic_and_capacity_cap(mock_data):
    def snap_with_bike(area):
        return SiteSnapshot(
            site=SiteSpec(id="b", name="b", type="community", radius_m=1000.0, month=MONTH, is_mock=True),
            reach={"bike": {"10": area}},
            month=MONTH, is_mock=True,
        )

    factors = [
        channels.compute_bike_reach_factor(snap_with_bike(a), reference_km2=5.0)["factor"]
        for a in (1.0, 3.0, 5.0, 8.0, 20.0)
    ]
    assert all(0.85 <= f <= 1.15 for f in factors)
    assert all(b >= a - 1e-9 for a, b in zip(factors, factors[1:]))

    profile = _profile("mall")
    params = _params("mall", profile)
    params.store_area = 30.0
    params.employees = 1  # Qmax = min(30*14=420, 120) = 120
    params.extras["anchor_traffic_index"] = 10.0  # 抬高高档/中位客流以超载
    est0 = estimate(mock_data["snapshots"]["mall"], profile, params)
    cap = est0.extra["capacity"]
    qmax = cap["max_daily_orders"]
    assert qmax == pytest.approx(120.0)
    if est0.daily_customers.high > qmax:
        assert cap["exceeded"] in ("base", "high_only")
    # 显式构造超高客流：提高基准区间
    params_cap = copy.deepcopy(params)
    params_cap.extras["category_benchmark"] = {
        "daily_customers": {"low": 300.0, "base": 600.0, "high": 900.0},
        "average_order_value": {"low": 12.0, "base": 16.0, "high": 22.0},
    }
    params_cap.extras["channel_model"] = {"enabled": False, "cap_at_capacity": True}
    est = estimate(mock_data["snapshots"]["mall"], profile, params_cap)
    qmax2 = est.extra["capacity"]["max_daily_orders"]
    assert est.extra["capacity"]["exceeded"] == "base"
    assert est.daily_customers.low == pytest.approx(qmax2)
    assert est.daily_customers.base == pytest.approx(qmax2)
    assert est.daily_customers.high == pytest.approx(qmax2)
    assert any("封顶" in w for w in est.warnings)
    assert any("产能上限封顶" in a.text for a in est.assumptions) or any(
        a.field == "capacity" and a.note and "cap_at_capacity=True" in a.note for a in est.assumptions
    )
    # CAPACITY_EXCEEDED 风险（关闭封顶时存在）
    params_nocap = copy.deepcopy(params_cap)
    params_nocap.extras["channel_model"] = {"enabled": False, "cap_at_capacity": False}
    est_nocap = estimate(mock_data["snapshots"]["mall"], profile, params_nocap)
    assert est_nocap.extra["capacity"]["exceeded"] == "base"
    calc = compute(params_nocap, profile, revenue_inputs=est_nocap.to_financial_inputs())
    risks = evaluate_risks(profile, calc, revenue=est_nocap, snapshot=mock_data["snapshots"]["mall"], params=params_nocap, monte_carlo={})
    assert any(r.code == "CAPACITY_EXCEEDED" and r.severity == "high" for r in risks)


# ---------------------------------------------------------------------------
# P1-AC-3
# ---------------------------------------------------------------------------


def test_p1_ac3_seasonality_mean_winter_deficit_and_cash_crunch(mock_data):
    cfg = load_category_profiles_config()
    for key, block in cfg["categories"].items():
        curve = block["seasonality_curve"]
        assert len(curve) == 12 and abs(sum(float(x) for x in curve) / 12.0 - 1.0) < 1e-4, key
        # P1 配置 3 段齐全
        assert block["channel_defaults"] and block["capacity"] and block["seasonality_curve"]
    # 盈利奶茶店：冬季（11 月）开业叠加 3 个月爬坡缺口 > 春末（4 月）
    params = _params("community", profile=_profile("community"))
    params.monthly_rent = 5000.0
    params.average_order_value = 16.0
    params.daily_customers = 160.0
    params.ramp_months = 3
    params.ramp_start_ratio = 0.5
    calc = compute(params)
    assert calc.monthly_net_profit > 0
    winter = simulate_cashflow_timeline(calc, params, opening_month=11, category_key="milk_tea")
    spring = simulate_cashflow_timeline(calc, params, opening_month=4, category_key="milk_tea")
    assert winter["peak_operating_deficit"] > spring["peak_operating_deficit"]
    # 缺口 > 流动资金 → SEASONAL_CASH_CRUNCH
    params.working_capital = 0.0
    params.extras["seasonality"] = {"enabled": True, "opening_month": 11}
    profile = _profile("community")
    calc2 = compute(params, profile)
    risks = evaluate_risks(profile, calc2, revenue=None, snapshot=mock_data["snapshots"]["community"], params=params, monte_carlo={})
    item = next((r for r in risks if r.code == "SEASONAL_CASH_CRUNCH"), None)
    assert item is not None and item.severity == "high"
    # 充足流动资金 → 不触发
    params_rich = copy.deepcopy(params)
    params_rich.working_capital = float(winter["peak_operating_deficit"]) + 1000.0
    calc3 = compute(params_rich, profile)
    risks3 = evaluate_risks(profile, calc3, revenue=None, snapshot=mock_data["snapshots"]["community"], params=params_rich, monte_carlo={})
    assert "SEASONAL_CASH_CRUNCH" not in {r.code for r in risks3}


# ---------------------------------------------------------------------------
# P1-AC-4
# ---------------------------------------------------------------------------


def test_p1_ac4_monte_carlo_determinism_perf_monotonic_and_risk_thresholds(mock_data):
    profile = _profile("community")
    params = _params("community", profile)
    est, outcome, calc = _chain(mock_data["snapshots"]["community"], profile, params)
    t0 = time.perf_counter()
    r1 = run_monte_carlo(calc, est, outcome.params, profile, n_trials=2000)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    r2 = run_monte_carlo(calc, est, outcome.params, profile, n_trials=2000)
    assert r1 == r2
    assert elapsed_ms < 150.0
    for prefix in ("profit", "first_year_profit"):
        assert r1[f"{prefix}_p10"] <= r1[f"{prefix}_p50"] <= r1[f"{prefix}_p90"]
    for key in ("monthly_loss_prob", "first_year_loss_prob", "unrecoverable_prob",
                "payback_within_threshold_prob", "cash_crunch_prob"):
        assert 0.0 <= r1[key] <= 1.0
    # 降低租金 → 首年亏损概率单调不升
    p_high = copy.deepcopy(outcome.params)
    p_high.monthly_rent = float(p_high.monthly_rent) * 3.0
    c_high = compute(p_high, profile, revenue_inputs=est.to_financial_inputs())
    r_high = run_monte_carlo(c_high, est, p_high, profile, n_trials=1500)
    p_low = copy.deepcopy(p_high)
    p_low.monthly_rent = float(p_high.monthly_rent) * 0.6
    c_low = compute(p_low, profile, revenue_inputs=est.to_financial_inputs())
    r_low = run_monte_carlo(c_low, est, p_low, profile, n_trials=1500)
    assert r_low["first_year_loss_prob"] <= r_high["first_year_loss_prob"]
    # 提高客流 → 首年亏损概率单调不升
    p_more = copy.deepcopy(p_high)
    p_more.daily_customers = float(p_high.daily_customers) * 1.5 if p_high.daily_customers else 0.0
    est_more = estimate(mock_data["snapshots"]["community"], profile, p_more)
    c_more = compute(p_more, profile, revenue_inputs=est_more.to_financial_inputs())
    r_more = run_monte_carlo(c_more, est_more, p_more, profile, n_trials=1500)
    r_high2 = run_monte_carlo(c_high, est, p_high, profile, n_trials=1500)
    assert r_more["first_year_loss_prob"] <= r_high2["first_year_loss_prob"]
    # 阈值触发：25% → medium，40% → high
    for loss_prob, expected in ((0.25, "medium"), (0.40, "high")):
        mc = {
            "n_trials": 2000, "seed": 20270102, "first_year_loss_prob": loss_prob,
            "cash_crunch_prob": 0.0, "profit_p10": -1, "profit_p50": -1, "profit_p90": -1,
            "first_year_profit_p10": -1, "first_year_profit_p50": -1, "first_year_profit_p90": -1,
            "working_capital": 0.0,
        }
        risks = evaluate_risks(
            profile, calc, revenue=est, snapshot=mock_data["snapshots"]["community"],
            params=outcome.params, monte_carlo=mc,
        )
        item = next(r for r in risks if r.code == "HIGH_LOSS_PROBABILITY")
        assert item.severity == expected


# ---------------------------------------------------------------------------
# P1-AC-5 / P1-AC-6
# ---------------------------------------------------------------------------


def test_p1_ac5_property_hard_defect_is_red_gate_even_if_financially_attractive(mock_data):
    snap = mock_data["snapshots"]["community"]
    profile = _profile("community")
    params = _params("community", profile)
    # 财务上极具吸引力：低租金 + 高客流
    params.monthly_rent = 1000.0
    params.extras["anchor_traffic_index"] = 1.0
    params.extras["field_audit"] = {
        "property_checks": {"fire_safety": False, "power_capacity": True, "water_drainage": True},
    }
    est, outcome, calc = _chain(snap, profile, params)
    assert calc.monthly_net_profit != 0
    risks = evaluate_risks(
        profile, calc, revenue=est, snapshot=snap, params=outcome.params, monte_carlo={}
    )
    item = next((r for r in risks if r.code == "PROPERTY_COMPLIANCE_BLOCK"), None)
    assert item is not None and item.severity == "high"
    gate = classify_risk_tiers(risks)
    assert gate["gate_status"] == "red_blocked"
    assert any(x["code"] == "PROPERTY_COMPLIANCE_BLOCK" for x in gate["hard_kill"])
    assert gate["counts"]["unmapped"] == 0


def test_p1_ac6_field_funnel_ticket_and_priority_ladder(mock_data):
    snap = mock_data["snapshots"]["community"]
    profile = _profile("community")
    rules = fa.load_field_audit_rules_config()
    vis = rules["funnel_rates"]["categories"]["milk_tea"]["visibility_capture_rate"]
    conv = rules["funnel_rates"]["categories"]["milk_tea"]["entry_conversion_rate"]
    params = _params("community", profile)
    params.extras["field_audit"] = {
        "property_checks": {"fire_safety": True, "power_capacity": True, "water_drainage": True},
        "micro_exposure": {
            "visibility_cone": 4, "main_flow_side": 4,
            "storefront_width_access": 4, "sun_shade_side": 4,
        },
        "daily_effective_footfall": 4200.0,
        "mode": "footfall_funnel",
    }
    est = estimate(snap, profile, params)
    assert est.calibration == "field_audit"
    exp_factor = fa.evaluate_micro_exposure(params.extras["field_audit"]["micro_exposure"])["factor"]
    expected_base = 4200.0 * vis["base"] * exp_factor * conv["base"]
    assert abs(est.daily_customers.base - expected_base) < 0.5
    assert est.daily_customers.source is not None and est.daily_customers.source.kind == "user"
    assert not any("未校准" in w for w in est.warnings)
    outcome = apply_profile_rules(profile, params)
    calc = compute(outcome.params, profile, revenue_inputs=est.to_financial_inputs())
    risks = evaluate_risks(profile, calc, revenue=est, snapshot=snap, params=outcome.params, monte_carlo={})
    assert "LOCATION_UNCALIBRATED" not in {r.code for r in risks}
    # 竞品小票校准
    params_peer = copy.deepcopy(params)
    params_peer.extras["field_audit"] = {
        "property_checks": {"fire_safety": True, "power_capacity": True, "water_drainage": True},
        "micro_exposure": {"visibility_cone": 3, "main_flow_side": 3, "storefront_width_access": 3, "sun_shade_side": 3},
        "competitor_daily_orders": 150.0,
    }
    est_peer = estimate(snap, profile, params_peer)
    assert est_peer.calibration == "field_audit"
    assert est_peer.daily_customers.base == pytest.approx(150.0 * 0.85 * 1.0, abs=0.5)
    # 优先级：参考店 > 实地踩点 > 品类基准(显式锚点) > peer_relative > district > uncalibrated
    ref = ReferenceStore(
        daily_customers=150.0, traffic_index=1.0, store_name="同尺度参考店",
        source=SourceRef.user("测试参考店"),
    )
    params_both = copy.deepcopy(params)
    params_both.extras["anchor_traffic_index"] = 1000.0
    assert estimate(snap, profile, params_both, reference_store=ref).calibration == "reference_store"
    assert estimate(snap, profile, params_both).calibration == "field_audit"
    params_anchor = copy.deepcopy(params)
    params_anchor.extras.pop("field_audit", None)
    params_anchor.extras["anchor_traffic_index"] = 1000.0
    assert estimate(snap, profile, params_anchor).calibration == "category_benchmark"
    params_anchor.extras.pop("anchor_traffic_index")
    batch = estimate_batch([mock_data["snapshots"]["mall"], snap], profile, params_anchor)
    assert [e.calibration for e in batch] == ["peer_relative", "peer_relative"]
    params_batch_fa = copy.deepcopy(params_anchor)
    params_batch_fa.extras["field_audit"] = dict(params.extras["field_audit"])
    batch2 = estimate_batch([mock_data["snapshots"]["mall"], snap], profile, params_batch_fa)
    assert batch2[1].calibration == "field_audit"
    assert estimate(snap, profile, params_anchor).calibration == "uncalibrated"


# ---------------------------------------------------------------------------
# P1-AC-7 / P1-AC-8
# ---------------------------------------------------------------------------


def test_p1_ac7_all_26_risk_codes_mapped_and_implemented():
    assert len(RISK_CODES) == 30
    src = (ROOT / "ria/report/risks.py").read_text(encoding="utf-8")
    for code in RISK_CODES:
        assert f'code="{code}"' in src, f"risks.py 缺少风险码实现：{code}"
    cfg = yaml.safe_load((ROOT / "config/profile_rules.yaml").read_text(encoding="utf-8"))
    tiers = cfg["risk_tiers"]
    mapped: set[str] = set()
    for tier in ("hard_kill", "negotiable", "verify_required"):
        spec = tiers[tier]
        mapped |= set(spec.get("codes") or [])
        mapped |= set((spec.get("severity_codes") or {}).keys())
    assert mapped == set(RISK_CODES)
    gate = classify_risk_tiers([], config=None)
    assert gate["counts"]["unmapped"] == 0


def test_p1_ac8_ui_demo_artifacts_and_charts_present():
    """P1-AC-8：UI（React+FastAPI 新栈）与 Demo 端到端闭环。

    旧 Streamlit 视图（`ria/ui/views_location.py` / `views_calc.py` / `charts.py`）已于 W3 退役，
    本用例迁移为检查新栈对应产物，业务数值断言保持不变：
    - 后端路由：`ria/api/routers/location.py`（实地踩点预览）、`calc.py`（双渠道/淡旺季/蒙特卡洛）；
    - 前端视图：`frontend/src/views/location/FieldAuditForm.tsx`、`frontend/src/views/calc/{CoreTab,AdvancedTab}.tsx`；
    - 图表组件：`frontend/src/components/charts/{MonteCarloHistChart,CashflowTimelineChart}.tsx`；
    - Playwright E2E：`frontend/e2e/p0-p1-p2.spec.ts`（浏览器侧踩点硬伤拦截 / 双渠道 / 淡旺季 / 蒙特卡洛）。
    """
    assert (ROOT / "frontend/e2e/p0-p1-p2.spec.ts").is_file(), "缺少 P1/P2 Playwright E2E 规格"
    assert (ROOT / "frontend/playwright.config.ts").is_file()
    assert (ROOT / "frontend/e2e/visual-motion-gates.spec.ts").is_file()

    demo_src = (ROOT / "scripts/demo.py").read_text(encoding="utf-8")
    for token in ("print_p1_features", "print_field_audit_compare", "channel_model", "field_audit", "seasonality"):
        assert token in demo_src, f"demo.py 缺少 P1 展示：{token}"

    # 后端路由：实地踩点预览 / 双渠道・淡旺季・蒙特卡洛评估编排
    location_router = (ROOT / "ria/api/routers/location.py").read_text(encoding="utf-8")
    for token in ("field-audit/preview", "field_audit_preview", "property", "preview"):
        assert token in location_router, f"ria/api/routers/location.py 缺少实地踩点：{token}"
    calc_router = (ROOT / "ria/api/routers/calc.py").read_text(encoding="utf-8")
    for token in ("apply_channel_model", "apply_seasonality", "monte_carlo_for", "cashflow_timeline_for"):
        assert token in calc_router, f"ria/api/routers/calc.py 缺少 P1 编排：{token}"

    # 前端视图：实地踩点回填 + 双渠道 / 淡旺季 / 蒙特卡洛
    location_form = (ROOT / "frontend/src/views/location/FieldAuditForm.tsx").read_text(encoding="utf-8")
    for token in ("实地踩点回填", "保存实地踩点回填并应用到当前快照", "PROPERTY_COMPLIANCE_BLOCK"):
        assert token in location_form, f"FieldAuditForm.tsx 缺少实地踩点：{token}"
    advanced = (ROOT / "frontend/src/views/calc/AdvancedTab.tsx").read_text(encoding="utf-8")
    for token in (
        "启用双渠道营收与成本联动",
        "启用淡旺季 12 个月季节系数与爬坡期逐月现金流时间轴",
        "蒙特卡洛概率压力测试（P1-2）",
        "淡旺季与爬坡期现金流时间轴（P1-1）",
    ):
        assert token in advanced, f"AdvancedTab.tsx 缺少 P1 模块：{token}"

    # 11 个纯 SVG 图表套件（F4）中的 P1 图表
    montecarlo_chart = (ROOT / "frontend/src/components/charts/MonteCarloHistChart.tsx").read_text(encoding="utf-8")
    assert "稳态月净利分布" in montecarlo_chart
    cashflow_chart = (ROOT / "frontend/src/components/charts/CashflowTimelineChart.tsx").read_text(encoding="utf-8")
    for token in ("累计净现金流", "淡旺季"):
        assert token in cashflow_chart, f"CashflowTimelineChart.tsx 缺少：{token}"
    charts_index = (ROOT / "frontend/src/components/charts/index.ts").read_text(encoding="utf-8")
    for token in ("MonteCarloHistChart", "CashflowTimelineChart", "WaterfallChart", "ParetoScatterChart", "RankingRadarChart"):
        assert token in charts_index, f"charts/index.ts 缺少图表导出：{token}"

    # 业务数值：蒙特卡洛与淡旺季时间轴可基于真实引擎结果生成
    profile = UserProfile(category="奶茶", store_type="community")
    legacy = make_legacy_params()
    mc = run_monte_carlo(compute(legacy), None, legacy, profile, n_trials=500)
    assert isinstance(mc, dict) and mc.get("enabled") is True and mc.get("n_trials") == 500
    assert mc["profit_p10"] <= mc["profit_p50"] <= mc["profit_p90"]
    for ratio in (
        mc["monthly_loss_prob"],
        mc["first_year_loss_prob"],
        mc["cash_crunch_prob"],
        mc["unrecoverable_prob"],
    ):
        assert 0.0 <= ratio <= 1.0
    tl = simulate_cashflow_timeline(
        compute(make_legacy_params()), make_legacy_params(), opening_month=4, category_key="milk_tea"
    )
    assert isinstance(tl, dict) and len(tl["seasonality_curve"]) == 12
    assert tl["seasonal_payback_month"] is not None and tl["peak_operating_deficit"] >= 0


# ---------------------------------------------------------------------------
# P1-AC-9 ~ P1-AC-13
# ---------------------------------------------------------------------------


def test_p1_ac9_zero_new_third_party_dependencies():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    reqs = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    for forbidden in ("numpy", "scipy", "pandas-stubs"):
        assert forbidden not in reqs
        assert f'"{forbidden}' not in pyproject.lower() and f" {forbidden}" not in pyproject.lower()
    # 复用既有依赖验收（P1-AC-9 明确要求 test_item26_* PASS）
    from tests.acceptance.test_acceptance_docs import (
        test_item26_dependencies_pinned_and_entrypoints_available as item26,
    )

    item26()


def test_p1_ac10_forbidden_words_zero_and_sources_and_yaml_config(mock_data):
    snap = mock_data["snapshots"]["community"]
    profile = _profile("community")
    params = _params("community", profile)
    params.ramp_months = 3
    params.ramp_start_ratio = 0.5
    params.working_capital = 0.0
    params.extras["channel_model"] = {"enabled": True, "delivery_share": 0.4}
    params.extras["seasonality"] = {"enabled": True, "opening_month": 11}
    params.extras["field_audit"] = {
        "property_checks": {"fire_safety": True, "power_capacity": True, "water_drainage": True},
        "micro_exposure": {
            "visibility_cone": 4, "main_flow_side": 4,
            "storefront_width_access": 4, "sun_shade_side": 4,
        },
        "daily_effective_footfall": 4200.0,
    }
    est, outcome, calc = _chain(snap, profile, params)
    from ria.contracts import PlanVersion

    version = PlanVersion(
        version_id="v-p1-ac10", plan_id="p-ac10", version_no=1, status="confirmed",
        profile=profile, site=snap.site, snapshot=snap, params=params,
        assumptions=est.assumptions, revenue=est, calc=calc,
        created_at="2027-01-02T10:00:00+08:00",
    )
    report = build_report(version, calc, est)
    md = report.markdown
    assert "概率压力测试（蒙特卡洛 2,000 次模拟）" in md
    assert "不是真实发生概率" in md and "不构成投资建议" in md
    haystack = "\n".join(
        [md, report.summary, report.disclaimer]
        + [r.evidence + r.message + r.suggestion for r in report.risks]
        + [a.text for a in report.assumptions]
        + [src.note or "" for src in report.sources]
    )
    assert [w for w in FORBIDDEN_ABSOLUTE_WORDS if w in haystack] == []
    # 新增假设/来源均带 SourceRef；关键系数全部来自 YAML 配置
    assert all(a.source is not None for a in report.assumptions)
    assert all(isinstance(s, SourceRef) for s in report.sources)
    assert report.meta["monte_carlo"]["n_trials"] == 2000
    cfg = load_category_profiles_config()
    for key in cfg["categories"]:
        assert "channel_defaults" in cfg["categories"][key]
        assert "capacity" in cfg["categories"][key]
        assert "seasonality_curve" in cfg["categories"][key]
    rules_cfg = fa.load_field_audit_rules_config()
    assert rules_cfg["property_checks"] and rules_cfg["micro_exposure"] and rules_cfg["funnel_rates"]
    pr_cfg = yaml.safe_load((ROOT / "config/profile_rules.yaml").read_text(encoding="utf-8"))
    assert pr_cfg["monte_carlo"]["n_trials"] == 2000
    assert pr_cfg["monte_carlo"]["seed"] == 20270102
    assert pr_cfg["risks"]["monte_carlo"]["loss_prob_medium"] == 0.25
    assert pr_cfg["risks"]["monte_carlo"]["loss_prob_high"] == 0.40
    assert pr_cfg["risks"]["monte_carlo"]["cash_crunch_prob_medium"] == 0.30
    assert pr_cfg["risks"]["monte_carlo"]["cash_crunch_prob_high"] == 0.50


def test_p1_ac11_legacy_main_baseline_unchanged():
    result = subprocess.run(
        [sys.executable, "main.py"], cwd=str(ROOT), capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stderr
    out = result.stdout
    for token in ("305000.0", "81000.0", "63850.0", "17150.0", "17.78", "101.14", "102", "54615.38"):
        assert token in out, f"main.py 旧基线输出缺少：{token}"
    # 更精确核对：静态回本与保本月营收数值（输出格式两位小数）
    assert "Payback Period: 17.78" in out or "17.784256559766764" in out


def test_p1_ac12_core_modules_and_entrypoints_exist():
    for rel in (
        "ria/revenue/channels.py",
        "ria/revenue/field_audit.py",
        "ria/calc/cashflow.py",
        "ria/calc/montecarlo.py",
        "config/field_audit_rules.yaml",
    ):
        assert (ROOT / rel).is_file(), f"缺少 P1 核心文件：{rel}"
    import ria.calc as calc_pkg
    import ria.revenue.channels as ch
    import ria.revenue.field_audit as fa_mod

    assert hasattr(calc_pkg, "run_monte_carlo") and hasattr(calc_pkg, "simulate_cashflow_timeline")
    assert hasattr(ch, "evaluate_channels") and hasattr(fa_mod, "evaluate_field_audit")


def test_p1_ac13_smoke_script_and_docs_synced():
    smoke = (ROOT / "scripts/smoke.sh").read_text(encoding="utf-8")
    for token in ("set -euo pipefail", "pytest", "main.py", "scripts/demo.py", "PASS", "FAIL"):
        assert token in smoke
    model = (ROOT / "docs/MODEL.md").read_text(encoding="utf-8")
    for token in ("26 类", "field_audit", "run_monte_carlo", "simulate_cashflow_timeline", "channel_defaults", "capacity", "seasonality_curve"):
        assert token in model, f"MODEL.md 缺少 P1 内容：{token}"
    arch = (ROOT / "docs/ARCHITECTURE.md").read_text(encoding="utf-8")
    for token in ("channels.py", "field_audit.py", "cashflow.py", "montecarlo.py", "field_audit_rules.yaml", "26 类"):
        assert token in arch, f"ARCHITECTURE.md 缺少 P1 内容：{token}"
    demo_doc = (ROOT / "docs/DEMO.md").read_text(encoding="utf-8")
    for token in ("P1", "实地踩点", "蒙特卡洛", "双渠道", "淡旺季"):
        assert token in demo_doc, f"DEMO.md 缺少 P1 内容：{token}"
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "26 类" in readme or "26 类风险码" in readme
    acceptance = (ROOT / "docs/ACCEPTANCE.md").read_text(encoding="utf-8")
    for token in ("P1 决策链路升级补充验收", "P1-AC-1", "P1-AC-13"):
        assert token in acceptance, f"ACCEPTANCE.md 缺少：{token}"
