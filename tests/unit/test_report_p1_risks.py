"""P1 新增 5 类风险码与报告集成单测（P1-AC-4⑤ / P1-AC-5 / P1-AC-7）。

覆盖：
- RISK_CODES 26 类、门禁映射 0 遗漏，5 个新码的 severity 分流；
- CAPACITY_EXCEEDED（base→high 红线 / high_only→medium 可谈判）；
- SEASONAL_CASH_CRUNCH（淡旺季+爬坡缺口 > 流动资金触发，充足流动资金不触发，关闭不触发）；
- PROPERTY_COMPLIANCE_BLOCK（一票否决，已在 P1-3 单测覆盖，此处复核门禁）；
- HIGH_LOSS_PROBABILITY / CASH_CRUNCH_PROB_HIGH（阈值 25%/40%、30%/50%，自动模拟与显式传入）；
- build_report 的蒙特卡洛表、淡旺季现金流表、双渠道表、meta 写入、禁用词 0 命中。
"""
from __future__ import annotations

import copy

import pytest

from ria.calc.engine import compute
from ria.calc.montecarlo import run_monte_carlo
from ria.contracts import PlanVersion, RiskItem, UserProfile
from ria.location import MockLocationProvider
from ria.report.advice import FORBIDDEN_ABSOLUTE_WORDS
from ria.report.builder import build_report
from ria.report.config import load_profile_rules_config
from ria.report.risks import RISK_CODES, classify_risk_tiers, evaluate_risks
from ria.report.rules import apply_profile_rules
from ria.revenue import estimate
from ria.revenue import field_audit as fa
from ria.scenarios import build_plan_draft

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
    outcome = apply_profile_rules(profile, params)
    calc = compute(outcome.params, profile, revenue_inputs=est.to_financial_inputs())
    return est, outcome, calc


def _risk(code, severity="medium"):
    return RiskItem(code=code, title=code, severity=severity, evidence="e", message="m", suggestion="s")


# ---------------------------------------------------------------------------
# 映射与门禁分流
# ---------------------------------------------------------------------------


def test_p1_all_26_codes_mapped_and_new_severity_tiers():
    assert len(RISK_CODES) == 26
    cfg = load_profile_rules_config()
    tiers = cfg["risk_tiers"]
    mapped: set[str] = set()
    for tier in ("hard_kill", "negotiable", "verify_required"):
        spec = tiers[tier]
        mapped |= set(spec.get("codes") or [])
        mapped |= set((spec.get("severity_codes") or {}).keys())
    assert mapped == set(RISK_CODES)
    # 新码默认严重级
    sev = cfg["risks"]["severities"]
    assert sev["property_compliance_block"] == "high"
    assert sev["capacity_exceeded"] == "high"
    assert sev["seasonal_cash_crunch"] == "high"
    assert sev["high_loss_probability"] == "medium"
    assert sev["cash_crunch_prob_high"] == "medium"
    # 物业无条件红线；其余按 high/medium 分流
    gate_red = classify_risk_tiers([_risk("PROPERTY_COMPLIANCE_BLOCK", "high")])
    assert gate_red["gate_status"] == "red_blocked"
    for code in (
        "CAPACITY_EXCEEDED",
        "SEASONAL_CASH_CRUNCH",
        "HIGH_LOSS_PROBABILITY",
        "CASH_CRUNCH_PROB_HIGH",
    ):
        high_gate = classify_risk_tiers([_risk(code, "high")])
        med_gate = classify_risk_tiers([_risk(code, "medium")])
        assert high_gate["gate_status"] == "red_blocked", code
        assert med_gate["gate_status"] == "amber_negotiate", code
        low_gate = classify_risk_tiers([_risk(code, "low")])
        assert low_gate["counts"]["unmapped"] == 1, code


# ---------------------------------------------------------------------------
# CAPACITY_EXCEEDED
# ---------------------------------------------------------------------------


def test_capacity_exceeded_risk_high_and_medium(mock_data):
    snap = mock_data["snapshots"]["community"]
    profile = _profile("community")
    params = _params("community", profile)
    est, outcome, calc = _chain(snap, profile, params)
    # 人工注入 base 超载 → high
    est_high = copy.deepcopy(est)
    est_high.extra["capacity"] = {
        **est.extra["capacity"],
        "exceeded": "base",
        "exceeded_level": "high",
        "max_daily_orders": 100.0,
        "daily_customers_base": 150.0,
        "daily_customers_high": 200.0,
        "utilization_ratio": 1.5,
        "limiting_factor": "employee",
        "capped": False,
    }
    risks = evaluate_risks(profile, calc, revenue=est_high, snapshot=snap, params=outcome.params, monte_carlo={})
    item = next(r for r in risks if r.code == "CAPACITY_EXCEEDED")
    assert item.severity == "high"
    assert "Q_max=100.00" in item.evidence and "员工" in item.evidence
    assert "员工" in item.suggestion
    assert classify_risk_tiers(risks)["gate_status"] == "red_blocked"
    # 仅高档超载 → medium（可谈判）；开启封顶时证据注明
    est_med = copy.deepcopy(est)
    est_med.extra["capacity"] = {
        **est.extra["capacity"],
        "exceeded": "high_only",
        "exceeded_level": "medium",
        "max_daily_orders": 180.0,
        "daily_customers_base": 150.0,
        "daily_customers_high": 220.0,
        "utilization_ratio": 0.83,
        "limiting_factor": "area",
        "capped": True,
    }
    risks_med = evaluate_risks(profile, calc, revenue=est_med, snapshot=snap, params=outcome.params, monte_carlo={})
    med = next(r for r in risks_med if r.code == "CAPACITY_EXCEEDED")
    assert med.severity == "medium"
    assert "已按产能上限封顶" in med.evidence
    # 未超载 → 不触发；缺 extra → 不触发
    est_ok = copy.deepcopy(est)
    est_ok.extra["capacity"] = {**est.extra["capacity"], "exceeded": "none"}
    assert "CAPACITY_EXCEEDED" not in {
        r.code for r in evaluate_risks(profile, calc, revenue=est_ok, snapshot=snap, params=outcome.params, monte_carlo={})
    }
    est_none = copy.deepcopy(est)
    est_none.extra.pop("capacity", None)
    assert "CAPACITY_EXCEEDED" not in {
        r.code for r in evaluate_risks(profile, calc, revenue=est_none, snapshot=snap, params=outcome.params, monte_carlo={})
    }


def test_capacity_exceeded_via_real_estimate_and_cap(mock_data):
    snap = mock_data["snapshots"]["community"]
    profile = _profile("community")
    params = _params("community", profile)
    params.extras["capacity"] = {"max_orders_per_sqm_day": 1.0, "max_orders_per_employee_day": 1.0}
    est, outcome, calc = _chain(snap, profile, params)
    assert est.extra["capacity"]["exceeded"] in ("base", "high_only")
    risks = evaluate_risks(profile, calc, revenue=est, snapshot=snap, params=outcome.params, monte_carlo={})
    assert "CAPACITY_EXCEEDED" in {r.code for r in risks}


# ---------------------------------------------------------------------------
# SEASONAL_CASH_CRUNCH
# ---------------------------------------------------------------------------


def test_seasonal_cash_crunch_trigger_and_suppression(mock_data):
    snap = mock_data["snapshots"]["community"]
    profile = _profile("community")
    params = _params("community", profile)
    # 启用淡旺季（11 月开业偏淡季）+ 3 个月爬坡；流动资金为 0 → 缺口 > 0 → 触发
    params.ramp_months = 3
    params.ramp_start_ratio = 0.5
    params.working_capital = 0.0
    params.extras["seasonality"] = {"enabled": True, "opening_month": 11}
    est, outcome, calc = _chain(snap, profile, params)
    risks = evaluate_risks(profile, calc, revenue=est, snapshot=snap, params=outcome.params, monte_carlo={})
    item = next((r for r in risks if r.code == "SEASONAL_CASH_CRUNCH"), None)
    assert item is not None, "应触发 SEASONAL_CASH_CRUNCH"
    assert item.severity == "high"
    assert "最大累计经营现金缺口" in item.evidence
    assert "流动资金" in item.evidence
    assert item.source is not None and "seasonality_curve" in (item.source.label or "")
    assert classify_risk_tiers(risks)["gate_status"] == "red_blocked"
    # 充足流动资金 → 不触发
    params_rich = copy.deepcopy(params)
    params_rich.working_capital = 500000.0
    est_r, outcome_r, calc_r = _chain(snap, profile, params_rich)
    risks_r = evaluate_risks(profile, calc_r, revenue=est_r, snapshot=snap, params=outcome_r.params, monte_carlo={})
    assert "SEASONAL_CASH_CRUNCH" not in {r.code for r in risks_r}
    # 未启用 seasonality → 不触发
    params_off = copy.deepcopy(params)
    params_off.extras.pop("seasonality", None)
    est_o, outcome_o, calc_o = _chain(snap, profile, params_off)
    risks_o = evaluate_risks(profile, calc_o, revenue=est_o, snapshot=snap, params=outcome_o.params, monte_carlo={})
    assert "SEASONAL_CASH_CRUNCH" not in {r.code for r in risks_o}
    # seasonality 配置非法（曲线均值不为 1）→ 安全跳过不抛错
    params_bad = copy.deepcopy(params)
    params_bad.extras["seasonality"] = {"enabled": True, "opening_month": 11, "curve": [1.5] * 12}
    est_b, outcome_b, calc_b = _chain(snap, profile, params_bad)
    risks_b = evaluate_risks(profile, calc_b, revenue=est_b, snapshot=snap, params=outcome_b.params, monte_carlo={})
    assert "SEASONAL_CASH_CRUNCH" not in {r.code for r in risks_b}


def test_seasonal_risk_without_revenue_uses_profile_category(mock_data):
    snap = mock_data["snapshots"]["community"]
    profile = _profile("community", category="火锅")
    params = _params("community", profile)
    params.monthly_rent = 50000.0  # 稳态亏损，峰值缺口明显
    params.average_order_value = 15.0
    params.daily_customers = 100.0
    params.extras["seasonality"] = {"enabled": True, "opening_month": 1}
    calc = compute(params, profile)
    risks = evaluate_risks(profile, calc, revenue=None, snapshot=snap, params=params, monte_carlo={})
    item = next((r for r in risks if r.code == "SEASONAL_CASH_CRUNCH"), None)
    assert item is not None
    assert item.severity == "high"


# ---------------------------------------------------------------------------
# 蒙特卡洛风险（HIGH_LOSS_PROBABILITY / CASH_CRUNCH_PROB_HIGH）
# ---------------------------------------------------------------------------


def _mc_payload(loss_prob, cash_prob):
    return {
        "n_trials": 2000,
        "seed": 20270102,
        "first_year_loss_prob": loss_prob,
        "cash_crunch_prob": cash_prob,
        "profit_p10": -30000.0,
        "profit_p50": -10000.0,
        "profit_p90": 5000.0,
        "first_year_profit_p10": -350000.0,
        "first_year_profit_p50": -120000.0,
        "first_year_profit_p90": 20000.0,
        "working_capital": 20000.0,
    }


def test_high_loss_probability_thresholds(mock_data):
    snap, profile = mock_data["snapshots"]["community"], _profile("community")
    params = _params("community", profile)
    est, outcome, calc = _chain(snap, profile, params)
    base_kwargs = dict(revenue=est, snapshot=snap, params=outcome.params)
    # 低于 25% → 不触发
    r0 = evaluate_risks(profile, calc, monte_carlo=_mc_payload(0.249, 0.0), **base_kwargs)
    assert "HIGH_LOSS_PROBABILITY" not in {r.code for r in r0}
    # 25% → medium
    r1 = evaluate_risks(profile, calc, monte_carlo=_mc_payload(0.25, 0.0), **base_kwargs)
    item = next(r for r in r1 if r.code == "HIGH_LOSS_PROBABILITY")
    assert item.severity == "medium" and item.value == 0.25
    assert "25%" in item.evidence or "0.25" in item.evidence or "25.0%" in item.evidence
    assert classify_risk_tiers(r1)["gate_status"] == "amber_negotiate"
    # 39.9% → medium；40% → high（红线）
    r2 = evaluate_risks(profile, calc, monte_carlo=_mc_payload(0.399, 0.0), **base_kwargs)
    assert next(r for r in r2 if r.code == "HIGH_LOSS_PROBABILITY").severity == "medium"
    r3 = evaluate_risks(profile, calc, monte_carlo=_mc_payload(0.40, 0.0), **base_kwargs)
    high_item = next(r for r in r3 if r.code == "HIGH_LOSS_PROBABILITY")
    assert high_item.severity == "high"
    assert "模拟概率基于输入假设分布" in (high_item.source.note or "")
    assert classify_risk_tiers(r3)["gate_status"] == "red_blocked"


def test_cash_crunch_prob_thresholds(mock_data):
    snap, profile = mock_data["snapshots"]["community"], _profile("community")
    params = _params("community", profile)
    est, outcome, calc = _chain(snap, profile, params)
    kwargs = dict(revenue=est, snapshot=snap, params=outcome.params)
    r0 = evaluate_risks(profile, calc, monte_carlo=_mc_payload(0.0, 0.299), **kwargs)
    assert "CASH_CRUNCH_PROB_HIGH" not in {r.code for r in r0}
    r1 = evaluate_risks(profile, calc, monte_carlo=_mc_payload(0.0, 0.30), **kwargs)
    item = next(r for r in r1 if r.code == "CASH_CRUNCH_PROB_HIGH")
    assert item.severity == "medium"
    assert "击穿" in item.evidence or "流动资金" in item.evidence
    r2 = evaluate_risks(profile, calc, monte_carlo=_mc_payload(0.0, 0.499), **kwargs)
    assert next(r for r in r2 if r.code == "CASH_CRUNCH_PROB_HIGH").severity == "medium"
    r3 = evaluate_risks(profile, calc, monte_carlo=_mc_payload(0.0, 0.50), **kwargs)
    assert next(r for r in r3 if r.code == "CASH_CRUNCH_PROB_HIGH").severity == "high"
    assert classify_risk_tiers(r3)["gate_status"] == "red_blocked"


def test_monte_carlo_risk_auto_compute_and_disable(mock_data):
    snap = mock_data["snapshots"]["mall"]
    profile = _profile("mall", business_district="春熙路")
    params = _params("mall", profile)
    est, outcome, calc = _chain(snap, profile, params)
    # 低层默认不隐式跑模拟（保持旧演示/既有口径）→ 不传 monte_carlo 且未显式开启时不出现概率风险
    risks_default = evaluate_risks(profile, calc, revenue=est, snapshot=snap, params=outcome.params)
    assert not {"HIGH_LOSS_PROBABILITY", "CASH_CRUNCH_PROB_HIGH"} & {r.code for r in risks_default}
    # 显式 params.extras["monte_carlo"]["enabled"]=True → 自动运行并触发两类概率风险（亏损商场店）
    params_on = copy.deepcopy(params)
    params_on.extras["monte_carlo"] = {"enabled": True}
    est_on, outcome_on, calc_on = _chain(snap, profile, params_on)
    risks = evaluate_risks(profile, calc_on, revenue=est_on, snapshot=snap, params=outcome_on.params)
    codes = {r.code for r in risks}
    assert "HIGH_LOSS_PROBABILITY" in codes
    assert "CASH_CRUNCH_PROB_HIGH" in codes
    loss_item = next(r for r in risks if r.code == "HIGH_LOSS_PROBABILITY")
    assert loss_item.severity == "high"
    # 通过 params 关闭 → 不触发
    params_off = copy.deepcopy(params)
    params_off.extras["monte_carlo"] = {"enabled": False}
    est_o, outcome_o, calc_o = _chain(snap, profile, params_off)
    risks_off = evaluate_risks(profile, calc_o, revenue=est_o, snapshot=snap, params=outcome_o.params)
    assert not {"HIGH_LOSS_PROBABILITY", "CASH_CRUNCH_PROB_HIGH"} & {r.code for r in risks_off}
    # 显式传空映射 → 视为禁用
    risks_empty = evaluate_risks(
        profile, calc, revenue=est, snapshot=snap, params=outcome.params, monte_carlo={}
    )
    assert not {"HIGH_LOSS_PROBABILITY", "CASH_CRUNCH_PROB_HIGH"} & {r.code for r in risks_empty}


# ---------------------------------------------------------------------------
# 报告集成（表格 / meta / 禁用词）
# ---------------------------------------------------------------------------


def _version(snap, profile, params, est, calc, vid="v-p1"):
    return PlanVersion(
        version_id=vid, plan_id="p-p1", version_no=1, status="confirmed",
        profile=profile, site=snap.site, snapshot=snap, params=params,
        assumptions=est.assumptions, revenue=est, calc=calc,
        created_at="2027-01-02T10:00:00+08:00",
    )


def test_report_includes_monte_carlo_table_meta_and_disclaimer(mock_data):
    snap = mock_data["snapshots"]["mall"]
    profile = _profile("mall", business_district="春熙路")
    params = _params("mall", profile)
    est, outcome, calc = _chain(snap, profile, params)
    report = build_report(_version(snap, profile, params, est, calc), calc, est)
    mc = report.meta["monte_carlo"]
    assert mc is not None and mc["n_trials"] == 2000 and mc["seed"] == 20270102
    assert "HIGH_LOSS_PROBABILITY" in report.meta["risk_codes"]
    assert {"profit_p10", "profit_p50", "profit_p90", "first_year_loss_prob", "cash_crunch_prob"} <= set(mc)
    md = report.markdown
    assert "概率压力测试（蒙特卡洛 2,000 次模拟）" in md
    assert "首年累计经营亏损概率" in md
    assert "首年流动资金击穿概率" in md
    assert "不是真实发生概率" in md
    assert "不构成投资建议" in md
    assert "概率压力测试（蒙特卡洛 2,000 次模拟）" in report.summary or "概率压力测试" in report.summary
    haystack = "\n".join(
        [md, report.summary, report.disclaimer]
        + [r.evidence + r.message + r.suggestion for r in report.risks]
        + [a.text for a in report.assumptions]
    )
    assert [w for w in FORBIDDEN_ABSOLUTE_WORDS if w in haystack] == []


def test_report_monte_carlo_can_be_disabled(mock_data):
    snap = mock_data["snapshots"]["community"]
    profile = _profile("community")
    params = _params("community", profile)
    params.extras["monte_carlo"] = {"enabled": False}
    est, outcome, calc = _chain(snap, profile, params)
    report = build_report(_version(snap, profile, params, est, calc), calc, est)
    assert report.meta["monte_carlo"] is None
    assert "概率压力测试（蒙特卡洛" not in report.markdown
    assert "HIGH_LOSS_PROBABILITY" not in report.meta["risk_codes"]


def test_report_includes_channel_and_seasonal_tables_with_risks(mock_data):
    snap = mock_data["snapshots"]["community"]
    profile = _profile("community")
    params = _params("community", profile)
    params.ramp_months = 3
    params.ramp_start_ratio = 0.5
    params.working_capital = 0.0
    params.extras["channel_model"] = {
        "enabled": True,
        "delivery_share": 0.40,
        "delivery_aov_multiplier": 1.10,
        "bike_reach_factor": 1.0,
        "delivery_commission_rate": 0.20,
        "packaging_cost_per_order": 1.5,
    }
    params.extras["seasonality"] = {"enabled": True, "opening_month": 11}
    est, outcome, calc = _chain(snap, profile, params)
    assert est.extra["channels"]["enabled"] is True
    report = build_report(_version(snap, profile, params, est, calc), calc, est)
    ch = report.meta["channel_summary"]
    assert ch is not None and ch["enabled"] is True
    tl = report.meta["cashflow_timeline"]
    assert tl is not None and tl["opening_month"] == 11
    md = report.markdown
    for keyword in (
        "双渠道营收与成本联动（P1-1）",
        "淡旺季与爬坡期现金流（P1-1）",
        "外卖平台佣金率（仅外卖营收计提）",
        "最大累计经营现金缺口",
        "SEASONAL_CASH_CRUNCH",
        "平台佣金",
    ):
        assert keyword in md, f"报告 Markdown 缺少：{keyword}"
    assert "淡旺季" in report.summary
    assert any(a.field == "seasonality_cashflow" for a in report.assumptions)
    # 禁用词 0 命中
    haystack = "\n".join(
        [md, report.summary] + [r.evidence + r.message + r.suggestion for r in report.risks]
    )
    assert [w for w in FORBIDDEN_ABSOLUTE_WORDS if w in haystack] == []


def test_report_with_field_audit_and_property_block_in_metadata(mock_data):
    snap = mock_data["snapshots"]["community"]
    profile = _profile("community")
    params = _params("community", profile)
    params.extras["field_audit"] = {
        "property_checks": {"fire_safety": False, "power_capacity": True, "water_drainage": True},
        "micro_exposure": {
            "visibility_cone": 4, "main_flow_side": 4,
            "storefront_width_access": 4, "sun_shade_side": 4,
        },
        "daily_effective_footfall": 3600.0,
    }
    est, outcome, calc = _chain(snap, profile, params)
    report = build_report(_version(snap, profile, params, est, calc), calc, est)
    fa_meta = report.meta["field_audit"]
    assert fa_meta["provided"] is True and fa_meta["property"]["blocked"] is True
    assert "PROPERTY_COMPLIANCE_BLOCK" in report.meta["risk_codes"]
    assert report.meta["decision_gate"]["gate_status"] == "red_blocked"
    md = report.markdown
    assert "实地踩点回填（P1-3）" in md
    assert "field_audit" in md
    assert "PROPERTY_COMPLIANCE_BLOCK" in md
    haystack = "\n".join(
        [md, report.summary] + [r.evidence + r.message + r.suggestion for r in report.risks]
    )
    assert [w for w in FORBIDDEN_ABSOLUTE_WORDS if w in haystack] == []
