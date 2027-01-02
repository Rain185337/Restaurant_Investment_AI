"""P2-2 合同生命周期 4 类风险码、30 类门禁映射与报告集成单测。"""
from __future__ import annotations

import copy

import pytest

from ria.calc.defaults import make_legacy_params
from ria.calc.engine import compute
from ria.calc.lifecycle import simulate_lifecycle_cashflow
from ria.contracts import CostParams, PlanVersion, RiskItem, UserProfile
from ria.report.advice import FORBIDDEN_ABSOLUTE_WORDS
from ria.report.builder import build_report
from ria.report.config import load_profile_rules_config
from ria.report.risks import RISK_CODES, classify_risk_tiers, evaluate_risks
from ria.revenue.calibration_feedback import attribute_profit_variance
from tests.fixtures.samples import sample_calc_result, sample_revenue_estimate


def _risk(code, severity="medium"):
    return RiskItem(code=code, title=code, severity=severity, evidence="e", message="m", suggestion="s")


def _params(**overrides):
    p = make_legacy_params()
    p.budget = 300000.0
    for k, v in overrides.items():
        setattr(p, k, v)
    return p


def _profile(**overrides):
    values = dict(budget=300000.0, city="成都", category="奶茶", risk_preference="balanced")
    values.update(overrides)
    return UserProfile(**values)


def test_p2_all_30_codes_mapped_and_new_severities():
    assert len(RISK_CODES) == 30
    for code in (
        "LEASE_SHORTER_THAN_PAYBACK",
        "RENT_ESCALATION_SQUEEZE",
        "PRE_OPEN_CASH_BURN_HIGH",
        "FRANCHISE_CONTRACT_TRAP",
    ):
        assert code in RISK_CODES
    cfg = load_profile_rules_config()
    mapped: set[str] = set()
    for tier in ("hard_kill", "negotiable", "verify_required"):
        spec = cfg["risk_tiers"][tier]
        mapped |= set(spec.get("codes") or [])
        mapped |= set((spec.get("severity_codes") or {}).keys())
    assert mapped == set(RISK_CODES)
    sev = cfg["risks"]["severities"]
    assert sev["lease_shorter_than_payback"] == "high"
    assert sev["rent_escalation_squeeze"] == "medium"
    assert sev["pre_open_cash_burn_high"] == "medium"
    assert sev["franchise_contract_trap"] == "medium"
    for code in (
        "LEASE_SHORTER_THAN_PAYBACK",
        "RENT_ESCALATION_SQUEEZE",
        "PRE_OPEN_CASH_BURN_HIGH",
        "FRANCHISE_CONTRACT_TRAP",
    ):
        assert classify_risk_tiers([_risk(code, "high")])["gate_status"] == "red_blocked"
        assert classify_risk_tiers([_risk(code, "medium")])["gate_status"] == "amber_negotiate"
        assert classify_risk_tiers([_risk(code, "low")])["counts"]["unmapped"] == 1


def test_lease_shorter_than_payback_high_and_medium_and_clear():
    # 24 个月租期 + 高初始投入 → 真实回本 > 24 → high
    params = _params(other_initial_cost=180000.0, monthly_rent=8000.0)
    params.extras = {
        "lease_contract": {
            "enabled": True,
            "lease_term_months": 24,
            "pre_open_decoration_months": 2,
            "rent_free_months": 1,
            "annual_escalation_rate": 0.05,
        }
    }
    calc = compute(params)
    risks = evaluate_risks(_profile(), calc, params=params)
    found = [r for r in risks if r.code == "LEASE_SHORTER_THAN_PAYBACK"]
    assert len(found) == 1 and found[0].severity == "high"
    gate = classify_risk_tiers(found)
    assert gate["gate_status"] == "red_blocked"
    assert "租期覆盖比" in found[0].evidence

    # 租期内回本但回本后剩余 < 6 个月 → medium
    params2 = _params(monthly_rent=10000.0)
    params2.extras = {
        "lease_contract": {
            "enabled": True,
            "lease_term_months": 24,
            "pre_open_decoration_months": 2,
            "rent_free_months": 1,
            "annual_escalation_rate": 0.06,
        }
    }
    calc2 = compute(params2)
    life2 = simulate_lifecycle_cashflow(calc2, params2)
    assert life2["payback_within_lease"] is True
    assert life2["post_payback_profit_months"] < 6
    risks2 = evaluate_risks(_profile(), calc2, params=params2, lifecycle=life2)
    found2 = [r for r in risks2 if r.code == "LEASE_SHORTER_THAN_PAYBACK"]
    assert len(found2) == 1 and found2[0].severity == "medium"
    assert classify_risk_tiers(found2)["gate_status"] == "amber_negotiate"

    # 长租期无递增 → 不触发
    params3 = _params(monthly_rent=10000.0)
    params3.extras = {"lease_contract": {"enabled": True, "lease_term_months": 60}}
    calc3 = compute(params3)
    risks3 = evaluate_risks(_profile(), calc3, params=params3)
    assert "LEASE_SHORTER_THAN_PAYBACK" not in {r.code for r in risks3}


def test_rent_escalation_squeeze_high_when_negative_and_medium_and_clear():
    # 高递增 + 高租金使末年转亏 → high
    params = _params(monthly_rent=28000.0)
    params.extras = {
        "lease_contract": {"enabled": True, "lease_term_months": 60, "annual_escalation_rate": 0.15}
    }
    calc = compute(params)
    risks = evaluate_risks(_profile(), calc, params=params)
    found = [r for r in risks if r.code == "RENT_ESCALATION_SQUEEZE"]
    assert found and found[0].severity == "high"
    assert "末年" in found[0].evidence

    # 商场抽成取高但末年仍盈利 → medium
    params2 = _params(monthly_rent=5000.0)
    params2.extras = {
        "lease_contract": {
            "enabled": True,
            "lease_term_months": 24,
            "annual_escalation_rate": 0.0,
            "percentage_rent_rate": 0.20,
        }
    }
    calc2 = compute(params2)
    risks2 = evaluate_risks(_profile(), calc2, params=params2)
    found2 = [r for r in risks2 if r.code == "RENT_ESCALATION_SQUEEZE"]
    assert found2 and found2[0].severity == "medium"
    assert "抽成" in found2[0].evidence

    # 无递增、无抽成、无续约费 → 不触发
    params3 = _params(monthly_rent=10000.0)
    params3.extras = {"lease_contract": {"enabled": True, "lease_term_months": 24}}
    calc3 = compute(params3)
    risks3 = evaluate_risks(_profile(), calc3, params=params3)
    assert "RENT_ESCALATION_SQUEEZE" not in {r.code for r in risks3}


def test_pre_open_cash_burn_medium_and_high_and_none():
    # 空烧 10000，流动资金 20000（50% >= 30%）且经营谷底 0，总缺口 10000 <= 20000 → medium
    params = _params(monthly_rent=10000.0, working_capital=20000.0)
    params.extras = {
        "lease_contract": {
            "enabled": True,
            "lease_term_months": 24,
            "pre_open_decoration_months": 2,
            "rent_free_months": 1,
        }
    }
    calc = compute(params)
    risks = evaluate_risks(_profile(), calc, params=params)
    found = [r for r in risks if r.code == "PRE_OPEN_CASH_BURN_HIGH"]
    assert found and found[0].severity == "medium"
    assert "50%" in found[0].evidence

    # 流动资金 5000 < 空烧 10000 → high（击穿）
    params2 = _params(monthly_rent=10000.0, working_capital=5000.0)
    params2.extras = copy.deepcopy(params.extras)
    calc2 = compute(params2)
    risks2 = evaluate_risks(_profile(), calc2, params=params2)
    found2 = [r for r in risks2 if r.code == "PRE_OPEN_CASH_BURN_HIGH"]
    assert found2 and found2[0].severity == "high"

    # 免租期 >= 装修期 → 空烧 0 → 不触发
    params3 = _params(monthly_rent=10000.0, working_capital=0.0)
    params3.extras = {
        "lease_contract": {
            "enabled": True,
            "lease_term_months": 24,
            "pre_open_decoration_months": 1,
            "rent_free_months": 2,
        }
    }
    calc3 = compute(params3)
    risks3 = evaluate_risks(_profile(), calc3, params=params3)
    assert "PRE_OPEN_CASH_BURN_HIGH" not in {r.code for r in risks3}


def test_franchise_contract_trap_auth_short_high():
    params = _params()
    params.extras = {
        "franchise_contract": {
            "enabled": True,
            "authorization_months": 6,
            "protection_radius_m": 1000.0,
        }
    }
    calc = compute(params)
    risks = evaluate_risks(_profile(), calc, params=params)
    found = [r for r in risks if r.code == "FRANCHISE_CONTRACT_TRAP"]
    assert found and found[0].severity == "high"
    assert "授权期" in found[0].evidence
    assert classify_risk_tiers(found)["gate_status"] == "red_blocked"


def test_franchise_contract_trap_multi_issues_high_and_single_medium_and_clear():
    # 多个中等硬伤（无保护 + 供应链加价 + 翻新 + 不可退押金）→ high
    params = _params(monthly_rent=10000.0)
    params.franchise_deposit = 50000.0
    params.extras = {
        "franchise_contract": {
            "enabled": True,
            "authorization_months": 120,
            "protection_radius_m": 0,
            "supply_chain_markup_pp": 0.06,
            "renovation_cost": 200000.0,
            "deposit_non_refundable": True,
            "franchise_deposit": 50000.0,
        }
    }
    calc = compute(params)
    risks = evaluate_risks(_profile(), calc, params=params)
    found = [r for r in risks if r.code == "FRANCHISE_CONTRACT_TRAP"]
    assert found and found[0].severity == "high"
    ev = found[0].evidence
    assert "区域保护" in ev and "供应链加价" in ev and "翻新" in ev and "品牌押金" in ev
    assert "保证" not in ev

    # 单一保护半径不足 → medium
    params2 = _params()
    params2.extras = {
        "franchise_contract": {
            "enabled": True,
            "authorization_months": 120,
            "protection_radius_m": 200,
        }
    }
    calc2 = compute(params2)
    risks2 = evaluate_risks(_profile(), calc2, params=params2)
    found2 = [r for r in risks2 if r.code == "FRANCHISE_CONTRACT_TRAP"]
    assert found2 and found2[0].severity == "medium"
    assert "200m" in found2[0].evidence

    # 条款全部正常 → 不触发
    params3 = _params()
    params3.extras = {
        "franchise_contract": {
            "enabled": True,
            "authorization_months": 120,
            "protection_radius_m": 1000,
            "supply_chain_markup_pp": 0.0,
            "renovation_cost": 0.0,
            "deposit_non_refundable": False,
        }
    }
    calc3 = compute(params3)
    risks3 = evaluate_risks(_profile(), calc3, params=params3)
    assert "FRANCHISE_CONTRACT_TRAP" not in {r.code for r in risks3}


def test_franchise_trap_deposit_and_renovation_branches():
    params = _params(monthly_rent=10000.0)
    params.extras = {
        "franchise_contract": {
            "enabled": True,
            "authorization_months": 120,
            "protection_radius_m": 800,
            "renovation_cost": 100000.0,
            "deposit_non_refundable": True,
            "franchise_deposit": 30000.0,
        }
    }
    calc = compute(params)
    risks = evaluate_risks(_profile(), calc, params=params)
    found = [r for r in risks if r.code == "FRANCHISE_CONTRACT_TRAP"]
    assert found and found[0].severity == "high"  # 翻新 + 押金两个硬伤
    # 折旧/亏损场景：monthly_net <= 0 时翻新 >0 直接记问题
    params2 = _params(monthly_rent=100000.0)
    params2.extras = copy.deepcopy(params.extras)
    calc2 = compute(params2)
    risks2 = evaluate_risks(_profile(), calc2, params=params2)
    found2 = [r for r in risks2 if r.code == "FRANCHISE_CONTRACT_TRAP"]
    assert found2


def test_lifecycle_disabled_explicit_passed_does_not_fallback():
    params = _params()
    params.extras = {"lease_contract": {"enabled": True, "lease_term_months": 6}}
    calc = compute(params)
    risks = evaluate_risks(_profile(), calc, params=params, lifecycle={"enabled": False})
    assert "LEASE_SHORTER_THAN_PAYBACK" not in {r.code for r in risks}


def test_report_builder_lifecycle_section_meta_and_forbidden_words():
    params = _params(monthly_rent=10000.0, working_capital=20000.0)
    params.extras = {
        "lease_contract": {
            "enabled": True,
            "lease_term_months": 36,
            "pre_open_decoration_months": 2,
            "rent_free_months": 1,
            "annual_escalation_rate": 0.06,
            "percentage_rent_rate": 0.04,
            "annual_renewal_fee": 2000.0,
            "mandatory_renovation_cycle_months": 24,
            "renovation_cost": 15000.0,
        },
        "franchise_contract": {
            "enabled": True,
            "authorization_months": 36,
            "protection_radius_m": 500.0,
            "supply_chain_markup_pp": 0.02,
        },
    }
    calc = compute(params)
    profile = _profile()
    version = PlanVersion(
        version_id="v-life", plan_id="p", version_no=1, label="合同示例",
        profile=profile, params=params, calc=calc,
    )
    report = build_report(version, calc)
    lc = report.meta["lifecycle_cashflow"]
    assert lc and lc["enabled"] is True
    assert lc["pre_open_rent_burn"] == pytest.approx(10000.0, abs=0.01)
    sec = report.section("lifecycle_cashflow")
    assert sec is not None and "租约与加盟合同生命周期" in report.markdown
    assert "租约生命周期年度汇总" in report.markdown
    assert any(a.field == "lifecycle_cashflow" for a in report.assumptions)
    assert not [w for w in FORBIDDEN_ABSOLUTE_WORDS if w in report.markdown]


def test_report_builder_legacy_no_lifecycle_section_or_meta():
    p = make_legacy_params()
    calc = compute(p)
    report = build_report(None, calc)
    assert report.meta["lifecycle_cashflow"] is None
    assert report.section("lifecycle_cashflow") is None
    assert "租约与加盟合同生命周期" not in report.markdown


def test_report_builder_actuals_review_section():
    calc = sample_calc_result()
    rev = sample_revenue_estimate()
    actual = {
        "month": "202610",
        "operating_days": 30,
        "actual_daily_customers": 180,
        "actual_aov": 19,
        "actual_monthly_revenue": 102600,
        "actual_fixed_cost": 34000,
        "actual_monthly_total_cost": 70000,
        "actual_monthly_net_profit": 32600,
    }
    attributed = attribute_profit_variance(calc, rev, actual)
    review = {
        "latest": attributed,
        "records": [actual],
        "empirical": {
            "n": 3,
            "median_ratio": 1.05,
            "suggested_factor": 1.04,
            "applied": False,
            "note": "经用户确认方可生效",
        },
        "reference_store": {
            "store_name": "示例店（投后实绩参考店）",
            "daily_customers": 180.0,
            "average_order_value": 19.0,
            "monthly_revenue": 102600.0,
            "traffic_index": 12345.0,
            "note": "由实绩均值生成",
        },
    }
    version = PlanVersion(
        version_id="v-act", plan_id="p", version_no=1, label="实绩复盘",
        profile=UserProfile(category="奶茶"), calc=calc, revenue=rev,
        extra={"actuals_review": review},
    )
    report = build_report(version, calc, revenue=rev)
    assert report.meta["actuals_review"] is not None
    assert report.section("actuals_review") is not None
    assert "投后实绩复盘与四维偏差归因" in report.markdown
    assert "经验贝叶斯自校准建议" in report.markdown
    assert "已开业门店转参考店候选" in report.markdown
    assert not [w for w in FORBIDDEN_ABSOLUTE_WORDS if w in report.markdown]
    # version.extra 里携带 site_ranking / actuals_review 也能被 build_report 读取
    version2 = PlanVersion(
        version_id="v-act2", plan_id="p", version_no=2, label="实绩复盘",
        profile=UserProfile(category="奶茶"), calc=calc, revenue=rev,
        extra={"actuals_review": review},
    )
    report2 = build_report(version2, calc, revenue=rev)
    assert report2.section("actuals_review") is not None
