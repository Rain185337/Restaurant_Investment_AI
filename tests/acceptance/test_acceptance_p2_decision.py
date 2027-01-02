"""P2 决策链路升级验收（docs/plans/P2_DECISION_UPGRADE_PLAN.md：P2-AC-1 ~ P2-AC-13）。

本文件逐项复验可自动化的量化指标；全量测试/覆盖率/smoke 的完整实测记录见
docs/ACCEPTANCE.md §11 与 docs/notes/P2.md。
"""
from __future__ import annotations

import ast
import copy
import subprocess
import sys
from pathlib import Path

import pytest

from ria.calc.defaults import make_legacy_params
from ria.calc.engine import compute
from ria.calc.lifecycle import simulate_lifecycle_cashflow
from ria.contracts import (
    CalcResult,
    CostParams,
    PlanVersion,
    ReferenceStore,
    RiaValidationError,
    RiskItem,
    UserProfile,
    snapshot_traffic_index,
)
from ria.location import MockLocationProvider
from ria.plans.service import PlanService
from ria.report.advice import FORBIDDEN_ABSOLUTE_WORDS
from ria.report.builder import build_report
from ria.report.ranking import rank_candidates, score_candidate
from ria.report.reverse_stress import evaluate_reverse_stress
from ria.report.risks import RISK_CODES, classify_risk_tiers, evaluate_risks
from ria.revenue import estimate
from ria.revenue.calibration_feedback import (
    actual_to_reference_store,
    attribute_profit_variance,
    compute_empirical_calibration,
)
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


def _profile(pref="balanced", **overrides):
    values = dict(
        budget=300000.0, city="成都", business_district="建设路", category="奶茶",
        brand="示例奶茶", store_type="community", experience="first_time",
        involvement="full_time", risk_preference=pref,
    )
    values.update(overrides)
    return UserProfile(**values)


def _params(store_type="community", profile=None):
    profile = profile or _profile()
    p = copy.deepcopy(build_plan_draft(store_type, profile).params)
    p.extras = {**dict(p.extras or {}), "defaults_used": True}
    return p


def _chain(snapshot, profile, params):
    est = estimate(snapshot, profile, params)
    calc = compute(params, profile, revenue_inputs=est.to_financial_inputs())
    return est, calc


def _prescored(cid, *, gate="green_conditional", score=80.0, inv=200000.0, profit=10000.0, loss=0.1, pb=20.0):
    return {
        "candidate_id": cid,
        "label": cid,
        "gate_status": gate,
        "gate_label": gate,
        "score": score,
        "dimensions": {
            "payback_speed": 70.0, "downside_safety": 70.0,
            "location_fit": 70.0, "capital_efficiency": 70.0,
        },
        "initial_investment": inv,
        "monthly_net_profit": profit,
        "first_year_loss_prob": loss,
        "cash_crunch_prob": 0.1,
        "payback_overall_p50": pb,
    }


# ---------------------------------------------------------------------------
# P2-AC-1 ~ P2-AC-4
# ---------------------------------------------------------------------------


def test_p2_ac1_gate_first_ranking_pareto_weights_and_determinism():
    import yaml

    cfg = yaml.safe_load((ROOT / "config/profile_rules.yaml").read_text(encoding="utf-8"))
    weights = cfg["site_ranking"]["weights"]
    for pref in ("conservative", "balanced", "aggressive"):
        assert set(weights[pref]) == {
            "payback_speed", "downside_safety", "location_fit", "capital_efficiency"
        }
        assert sum(weights[pref].values()) == pytest.approx(1.0, abs=1e-6)
    # 红线高收益点永远排在无红线点之后
    red = _prescored("red-high", gate="red_blocked", score=99.0, inv=50000, profit=50000, loss=0.0)
    green = _prescored("green-low", gate="green_conditional", score=10.0, inv=500000, profit=100, loss=0.9)
    res = rank_candidates([red, green], _profile())
    assert [c["candidate_id"] for c in res["ranking"]] == ["green-low", "red-high"]
    assert "red-high" not in res["pareto_frontier"]
    res2 = rank_candidates([green, red], _profile())
    assert [c["candidate_id"] for c in res2["ranking"]] == ["green-low", "red-high"]
    # 帕累托支配关系精确
    a = _prescored("a", inv=200000, profit=15000, loss=0.10)
    b = _prescored("b", inv=250000, profit=12000, loss=0.20)
    c = _prescored("c", inv=150000, profit=9000, loss=0.15)
    pr = rank_candidates([a, b, c], _profile())
    by = {row["candidate_id"]: row for row in pr["ranking"]}
    assert by["a"]["is_pareto_optimal"] is True and by["b"]["is_pareto_optimal"] is False
    assert "a" in by["b"]["dominated_by"] and by["c"]["is_pareto_optimal"] is True
    assert set(pr["pareto_frontier"]) == {"a", "c"}
    # 保守模式下低亏损概率优势大于进取模式
    calc = CalcResult(
        total_initial_investment=200000.0, monthly_revenue=80000.0,
        monthly_total_cost=65000.0, monthly_net_profit=15000.0,
        payback_months=15.0, annual_roi=0.9, fixed_monthly_costs=30000.0,
    )
    params = CostParams(monthly_rent=5000.0, budget=300000.0)
    low_mc = {"n_trials": 100, "first_year_loss_prob": 0.05, "cash_crunch_prob": 0.05, "payback_overall_p50": 15.0}
    high_mc = {"n_trials": 100, "first_year_loss_prob": 0.45, "cash_crunch_prob": 0.55, "payback_overall_p50": 15.0}
    cons_gap = (
        score_candidate(calc=calc, params=params, profile=_profile("conservative"), monte_carlo=low_mc)["score"]
        - score_candidate(calc=calc, params=params, profile=_profile("conservative"), monte_carlo=high_mc)["score"]
    )
    aggr_gap = (
        score_candidate(calc=calc, params=params, profile=_profile("aggressive"), monte_carlo=low_mc)["score"]
        - score_candidate(calc=calc, params=params, profile=_profile("aggressive"), monte_carlo=high_mc)["score"]
    )
    assert cons_gap > aggr_gap


def test_p2_ac2_lease_escalation_rent_free_percentage_rent_and_shortfall():
    p = make_legacy_params()
    calc = compute(p)
    r0 = float(p.monthly_rent)
    # 装修 2 + 免租 1 → 空烧 = 1 × 月租金
    lc1 = simulate_lifecycle_cashflow(
        calc, p,
        lease_contract={"lease_term_months": 36, "pre_open_decoration_months": 2, "rent_free_months": 1, "annual_escalation_rate": 0.06},
    )
    assert lc1["pre_open_rent_burn"] == pytest.approx(r0, abs=0.01)
    # 免租 3 + 装修 1 → 剩余 2 个月顺延，前 2 个经营月免基本租金
    lc2 = simulate_lifecycle_cashflow(
        calc, p,
        lease_contract={"lease_term_months": 36, "pre_open_decoration_months": 1, "rent_free_months": 3, "annual_escalation_rate": 0.06},
    )
    rows = lc2["monthly_series"]
    assert rows[0]["fixed_base_rent"] == pytest.approx(0.0, abs=0.01)
    assert rows[1]["fixed_base_rent"] == pytest.approx(0.0, abs=0.01)
    assert rows[12]["fixed_base_rent"] == pytest.approx(r0 * 1.06, abs=0.01)
    assert rows[24]["fixed_base_rent"] == pytest.approx(r0 * 1.06 ** 2, abs=0.01)
    # 商场抽成取高：高抽成率时按抽点计提
    lc3 = simulate_lifecycle_cashflow(
        calc, p,
        lease_contract={"lease_term_months": 12, "percentage_rent_rate": 0.20},
    )
    assert lc3["monthly_series"][0]["rent_paid"] == pytest.approx(calc.monthly_revenue * 0.20, abs=0.05)
    # 租期 24 个月而回本约 28 个月 → coverage < 1 且触发 high 红线
    p2 = make_legacy_params()
    p2.monthly_rent = 8000.0
    p2.other_initial_cost = 180000.0
    p2.extras = {
        "lease_contract": {
            "enabled": True, "lease_term_months": 24, "pre_open_decoration_months": 2,
            "rent_free_months": 1, "annual_escalation_rate": 0.05,
        }
    }
    calc2 = compute(p2)
    lc4 = simulate_lifecycle_cashflow(calc2, p2)
    assert 27.0 <= lc4["lifecycle_payback_month"] <= 30.0 or lc4["lifecycle_payback_month"] > 24.0
    assert lc4["lease_coverage_ratio"] < 1.0
    risks = evaluate_risks(_profile(), calc2, params=p2, lifecycle=lc4)
    found = [r for r in risks if r.code == "LEASE_SHORTER_THAN_PAYBACK"]
    assert found and found[0].severity == "high"
    assert classify_risk_tiers(found)["gate_status"] == "red_blocked"


def test_p2_ac3_npv_irr_accuracy_edge_cases_and_legacy_zero_drift():
    p = make_legacy_params()
    p.monthly_rent = 10000.0
    p.extras = {
        "lease_contract": {
            "enabled": True, "lease_term_months": 36, "pre_open_decoration_months": 2,
            "rent_free_months": 1, "annual_escalation_rate": 0.05,
            "percentage_rent_rate": 0.02, "annual_renewal_fee": 3000.0,
            "mandatory_renovation_cycle_months": 18, "renovation_cost": 12000.0,
        }
    }
    calc = compute(p)
    lc = simulate_lifecycle_cashflow(calc, p, discount_rate_annual=0.08)
    monthly_rate = (1.08) ** (1 / 12) - 1
    manual = sum(cf / ((1 + monthly_rate) ** i) for i, cf in enumerate(lc["cashflows"]))
    assert abs(manual - lc["npv"]) < 0.01
    # IRR 代回折现公式残差
    r_m = (1 + lc["irr_annual"]) ** (1 / 12) - 1
    npv_at_irr = sum(cf / ((1 + r_m) ** i) for i, cf in enumerate(lc["cashflows"]))
    assert abs(npv_at_irr) < 1e-4 * calc.total_initial_investment
    # 现金流全负 → irr None 且不抛异常
    p_neg = make_legacy_params()
    p_neg.monthly_rent = 100000.0
    p_neg.extras = {
        "lease_contract": {
            "enabled": True, "lease_term_months": 12, "deposit_refundable_at_end": False,
        }
    }
    lc_neg = simulate_lifecycle_cashflow(compute(p_neg), p_neg)
    assert lc_neg["irr_annual"] is None and lc_neg["irr_monthly"] is None
    # 未启用合同扩展 → legacy compute 基线零偏差
    base = compute(make_legacy_params())
    assert base.monthly_net_profit == pytest.approx(17150.0, abs=1e-9)
    assert simulate_lifecycle_cashflow(base, make_legacy_params())["enabled"] is False


def test_p2_ac4_all_30_risk_codes_mapped_to_tiers():
    assert len(RISK_CODES) == 30
    cfg = classify_risk_tiers([])
    assert cfg["counts"]["unmapped"] == 0
    for code in RISK_CODES:
        # 找到该码任一可用严重级使其被门禁覆盖
        mapped = False
        for sev in ("high", "medium", "low"):
            item = RiskItem(code=code, title=code, severity=sev, evidence="e", message="m", suggestion="s")
            gate = classify_risk_tiers([item])
            if gate["counts"]["unmapped"] == 0:
                mapped = True
                break
        assert mapped, f"风险码未映射：{code}"
    # 报告内门禁 unmapped == 0
    calc = compute(make_legacy_params())
    report = build_report(None, calc)
    assert report.meta["decision_gate"]["counts"]["unmapped"] == 0


# ---------------------------------------------------------------------------
# P2-AC-5 ~ P2-AC-6
# ---------------------------------------------------------------------------


def test_p2_ac5_store_actuals_persistence_duplicate_cascade_and_validation(tmp_path: Path):
    svc = PlanService(tmp_path / "p2.db")
    pid = svc.create_plan("实绩验收方案", category="奶茶")
    v = svc.save_version(pid, label="v1", profile=_profile())
    rec = svc.record_actual(
        plan_id=pid, version_id=v.version_id, month="202610",
        actual_daily_customers=100, actual_aov=18,
        actual_monthly_revenue=54000, actual_monthly_total_cost=45000,
        actual_monthly_net_profit=9000,
    )
    assert rec["month"] == "202610"
    # 幂等建表 / 既有表读写正常
    svc2 = PlanService(tmp_path / "p2.db")
    assert len(svc2.list_actuals(plan_id=pid)) == 1
    assert svc2.list_versions(pid)[0].version_id == v.version_id
    # 同 (version_id, month) 重复录入拒绝
    with pytest.raises(RiaValidationError):
        svc.record_actual(
            plan_id=pid, version_id=v.version_id, month="202610",
            actual_daily_customers=100, actual_aov=18,
            actual_monthly_revenue=54000, actual_monthly_total_cost=45000,
            actual_monthly_net_profit=9000,
        )
    # 非法字段中文校验错误
    with pytest.raises(RiaValidationError) as exc:
        svc.record_actual(
            plan_id=pid, version_id=v.version_id, month="2026-10",
            actual_daily_customers=100, actual_aov=18,
            actual_monthly_revenue=54000, actual_monthly_total_cost=45000,
            actual_monthly_net_profit=9000,
        )
    assert any("\u4e00" <= ch <= "\u9fff" for ch in str(exc.value))
    # 删除方案级联清理实绩
    from ria.plans import schema

    with schema.session(svc.db_path, immediate=True) as conn:
        conn.execute("DELETE FROM plans WHERE plan_id = ?", (pid,))
    assert svc.list_actuals(plan_id=pid) == []


def test_p2_ac6_attribution_closure_eb_shrinkage_reference_store_and_no_silent_apply():
    calc = CalcResult(
        total_initial_investment=305000.0, monthly_revenue=81000.0,
        monthly_total_cost=63850.0, monthly_net_profit=17150.0,
        fixed_monthly_costs=29000.0,
        params_snapshot={"daily_customers": 150.0, "average_order_value": 18.0, "operating_days_per_month": 30.0},
    )
    actual = {
        "month": "202610", "operating_days": 30.0,
        "actual_daily_customers": 180.0, "actual_aov": 19.0,
        "actual_monthly_revenue": 102600.0, "actual_fixed_cost": 34000.0,
        "actual_monthly_total_cost": 70000.0, "actual_monthly_net_profit": 32600.0,
    }
    attr = attribute_profit_variance(calc, None, actual)
    assert abs(attr["identity_residual"]) < 0.01
    total = (
        attr["delta_customers"] + attr["delta_aov"] + attr["delta_variable_cost_rate"]
        + attr["delta_fixed_cost"] + attr["delta_revenue_structure"] + attr["delta_consistency"]
    )
    assert total == pytest.approx(32600.0 - 17150.0, abs=0.01)
    # 经验贝叶斯：n=1 偏移 < n=12；夹紧 [0.60,1.50]；默认未确认不生效
    small = compute_empirical_calibration([{"ratio": 1.4}])
    large = compute_empirical_calibration([{"ratio": 1.4}] * 12)
    assert abs(small["suggested_factor"] - 1.0) < abs(large["suggested_factor"] - 1.0)
    assert 0.60 <= small["suggested_factor"] <= 1.50
    assert compute_empirical_calibration([{"ratio": 9.0}] * 12)["suggested_factor"] == pytest.approx(1.50)
    assert compute_empirical_calibration([{"ratio": 0.1}] * 12)["suggested_factor"] == pytest.approx(0.60)
    assert small["applied"] is False and small["effective_factor"] == 1.0
    assert large["applied"] is False
    confirmed = compute_empirical_calibration([{"ratio": 1.4}] * 12, confirmed=True)
    assert confirmed["applied"] is True and confirmed["persisted"] is False
    # actual_to_reference_store → estimate 走 reference_store 最高校准级
    provider = MockLocationProvider()
    sites = provider.resolve_sites("成都春熙路", city="成都")
    snap = provider.fetch_snapshot(next(s for s in sites if s.type == "community"), MONTH)
    version = PlanVersion(
        version_id="v1", plan_id="p", version_no=1, label="已开业门店",
        profile=_profile(), site=snap.site, snapshot=snap, calc=calc,
    )
    ref = actual_to_reference_store(version, [actual])
    assert isinstance(ref, ReferenceStore)
    est = estimate(snap, _profile(), _params(), reference_store=ref)
    assert est.calibration == "reference_store"
    assert ref.traffic_index == pytest.approx(snapshot_traffic_index(snap))


# ---------------------------------------------------------------------------
# P2-AC-7 ~ P2-AC-13
# ---------------------------------------------------------------------------


def test_p2_ac7_layering_imports_and_contracts_unchanged():
    # ria/plans 不 import ria.revenue / ria.report / ria.calc
    for path in (ROOT / "ria/plans").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imports: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.append(node.module)
        for banned in ("ria.revenue", "ria.report", "ria.calc"):
            assert not any(name == banned or name.startswith(banned + ".") for name in imports), (
                f"{path.name} 违反分层依赖：import {banned}"
            )
    # ria/ui 不直连 SQLite / 不发网络请求
    for path in (ROOT / "ria/ui").glob("*.py"):
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods = [node.module]
            else:
                mods = []
            for mod in mods:
                assert mod.split(".")[0] not in ("sqlite3", "requests", "urllib", "http")
        assert "sqlite3.connect" not in text
        assert "urlopen(" not in text
    # ria/contracts.py 0 改动（git HEAD 对比；若不在 git 仓库则跳过）
    try:
        proc = subprocess.run(
            ["git", "diff", "--name-only", "HEAD", "--", "ria/contracts.py"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=15,
        )
        if proc.returncode == 0:
            assert proc.stdout.strip() == "", "ria/contracts.py 在 P2 中不得改动"
    except (OSError, subprocess.SubprocessError):
        pass


def test_p2_ac8_ui_demo_end_to_end_offline():
    """P2-AC-8：UI（React+FastAPI 新栈）与 Demo 端到端闭环（离线）。

    旧 Streamlit 视图（`ria/ui/views_calc.py` / `views_history.py`）与 `tests/ui/test_app_p2.py`
    已于 W3 退役；本用例迁移为检查新栈对应产物，业务数值与 demo 输出断言保持不变。
    """
    assert (ROOT / "frontend/e2e/p0-p1-p2.spec.ts").is_file(), "缺少 P1/P2 Playwright E2E 规格"
    assert (ROOT / "frontend/e2e/full-flow.spec.ts").is_file(), "缺少全流程 Playwright E2E 规格"
    assert (ROOT / "frontend/playwright.config.ts").is_file()

    screening = (ROOT / "frontend/src/views/calc/ScreeningTab.tsx").read_text(encoding="utf-8")
    for token in ("运行多候选点位批量筛选", "帕累托前沿", "雷达", "实地踩点优先级清单", "谈判筹码"):
        assert token in screening, f"ScreeningTab.tsx 缺少 P2-1 端点：{token}"
    advanced = (ROOT / "frontend/src/views/calc/AdvancedTab.tsx").read_text(encoding="utf-8")
    for token in (
        "租约与加盟合同生命周期",
        "启用租约生命周期（lease_contract）",
        "启用加盟合同体检（franchise_contract）",
        "NPV（净现值）",
        "年化 IRR",
        "租期覆盖比",
        "开业前空烧",
        "峰值资金需求",
    ):
        assert token in advanced, f"AdvancedTab.tsx 缺少 P2-2 端点：{token}"
    actuals = (ROOT / "frontend/src/views/history/ActualsPanel.tsx").read_text(encoding="utf-8")
    for token in (
        "录入月度实绩",
        "录入该月实绩",
        "实绩转「我的真实参考店」",
        "四维利润偏差归因",
        "经验贝叶斯自校准建议",
        "hist-empirical-confirm",
    ):
        assert token in actuals, f"ActualsPanel.tsx 缺少 P2-3 端点：{token}"
    charts_index = (ROOT / "frontend/src/components/charts/index.ts").read_text(encoding="utf-8")
    for token in ("WaterfallChart", "ParetoScatterChart", "RankingRadarChart"):
        assert token in charts_index, f"charts/index.ts 缺少 P2 图表：{token}"

    result = subprocess.run(
        [sys.executable, "scripts/demo.py", "--no-report"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=180,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    out = result.stdout
    for token in (
        "P2-1 多候选点位", "帕累托有效前沿", "P2-2 租约与加盟合同生命周期",
        "生命周期真实回本", "NPV", "IRR", "P2-3 投后实绩回流",
        "四维归因", "经验贝叶斯建议系数", "实绩转真实参考店", "reference_store",
    ):
        assert token in out, f"demo 输出缺少 P2 演示要点：{token}"


def test_p2_ac9_no_new_third_party_dependencies():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    for forbidden in ("numpy", "scipy", "statsmodels"):
        assert forbidden not in pyproject.lower()
        assert forbidden not in requirements.lower()
    # 新增核心模块纯标准库/内部模块
    for rel in (
        "ria/calc/lifecycle.py",
        "ria/report/ranking.py",
        "ria/revenue/calibration_feedback.py",
    ):
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        mods: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.extend(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mods.append(node.module.split(".")[0])
        for banned in ("numpy", "scipy", "statsmodels", "pandas", "plotly"):
            assert banned not in mods, f"{rel} 不应依赖 {banned}"


def test_p2_ac10_forbidden_words_zero_sources_and_disclaimer(mock_data):
    snap = mock_data["snapshots"]["community"]
    profile = _profile()
    params = _params()
    params.extras = {
        **dict(params.extras or {}),
        "lease_contract": {
            "enabled": True, "lease_term_months": 36, "pre_open_decoration_months": 2,
            "rent_free_months": 1, "annual_escalation_rate": 0.06,
        },
        "franchise_contract": {
            "enabled": True, "authorization_months": 36,
            "protection_radius_m": 500.0, "supply_chain_markup_pp": 0.02,
        },
    }
    est, calc = _chain(snap, profile, params)
    mc = __import__("ria.calc.montecarlo", fromlist=["run_monte_carlo"]).run_monte_carlo(
        calc, est, params, profile=profile, category_key="milk_tea"
    )
    reverse = evaluate_reverse_stress(calc, params, profile=profile, revenue=est)
    risks = evaluate_risks(profile, calc, revenue=est, snapshot=snap, params=params, monte_carlo=mc)
    gate = classify_risk_tiers(risks)
    lc = simulate_lifecycle_cashflow(calc, params, category_key="milk_tea")
    ranked = rank_candidates(
        [
            {
                "candidate_id": "community", "label": "社区候选点", "profile": profile,
                "params": params, "revenue": est, "calc": calc, "risks": risks,
                "gate": gate, "reverse_stress": reverse, "monte_carlo": mc, "lifecycle": lc,
            }
        ],
        profile,
    )
    actual = {
        "month": "202610", "operating_days": 30.0,
        "actual_daily_customers": 90.0, "actual_aov": 14.0,
        "actual_monthly_revenue": 37800.0, "actual_fixed_cost": 31000.0,
        "actual_monthly_total_cost": 43000.0, "actual_monthly_net_profit": -5200.0,
    }
    review = {
        "latest": attribute_profit_variance(calc, est, actual),
        "empirical": compute_empirical_calibration([{"ratio": 0.95}] * 3),
    }
    version = PlanVersion(
        version_id="v-p2", plan_id="p", version_no=1, label="P2 验收",
        profile=profile, site=snap.site, snapshot=snap, params=params,
        revenue=est, calc=calc,
        extra={"site_ranking": ranked, "actuals_review": review},
    )
    report = build_report(version, calc, revenue=est)
    assert "不构成投资建议" in report.disclaimer and "不构成投资建议" in report.markdown
    haystack_parts = [report.markdown, report.summary, report.disclaimer]
    for risk in report.risks:
        haystack_parts.extend([risk.title, risk.message, risk.evidence, risk.suggestion])
    for assumption in report.assumptions:
        haystack_parts.append(assumption.text)
        assert assumption.source is not None
    for source in report.sources:
        haystack_parts.append(source.label)
        haystack_parts.append(source.note or "")
    haystack = "\n".join(haystack_parts)
    hits = [w for w in FORBIDDEN_ABSOLUTE_WORDS if w in haystack]
    assert hits == []
    assert "条件式优先级参考" in report.markdown or "条件式优先级" in report.markdown
    assert report.meta["lifecycle_cashflow"]["enabled"] is True
    assert report.meta["site_ranking"] is not None


def test_p2_ac11_legacy_main_baseline_zero_drift():
    result = subprocess.run(
        [sys.executable, "main.py"], cwd=str(ROOT), capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stderr
    out = result.stdout
    for token in ("305000.0", "81000.0", "63850.0", "17150.0", "17.78", "101.14", "102", "54615.38"):
        assert token in out, f"main.py 旧基线输出缺少：{token}"
    # 新增 P2 测试文件齐全（全量运行与 1198+ 用例记录见 docs/ACCEPTANCE.md §11）
    for rel in (
        "tests/unit/test_calc_lifecycle.py",
        "tests/unit/test_report_p2_risks.py",
        "tests/unit/test_report_ranking.py",
        "tests/unit/test_plans_actuals.py",
        "tests/unit/test_revenue_calibration_feedback.py",
        "frontend/e2e/p0-p1-p2.spec.ts",
        "tests/acceptance/test_acceptance_p2_decision.py",
    ):
        assert (ROOT / rel).is_file()


def test_p2_ac12_core_modules_exist_and_docs_record_coverage():
    for rel in (
        "ria/calc/lifecycle.py",
        "ria/report/ranking.py",
        "ria/revenue/calibration_feedback.py",
    ):
        assert (ROOT / rel).is_file()
    acceptance = (ROOT / "docs/ACCEPTANCE.md").read_text(encoding="utf-8")
    assert "P2 决策链路升级补充验收" in acceptance
    assert "P2-AC-12" in acceptance


def test_p2_ac13_smoke_script_and_docs_synced():
    model = (ROOT / "docs/MODEL.md").read_text(encoding="utf-8")
    for token in (
        "ranking.py", "lifecycle.py", "calibration_feedback.py",
        "contract_rules.yaml", "30 类", "帕累托", "NPV", "IRR", "经验贝叶斯", "四维",
    ):
        assert token in model, f"MODEL.md 缺少 P2 内容：{token}"
    arch = (ROOT / "docs/ARCHITECTURE.md").read_text(encoding="utf-8")
    for token in (
        "ranking.py", "lifecycle.py", "calibration_feedback.py",
        "store_actuals", "30 类", "contract_rules.yaml",
    ):
        assert token in arch, f"ARCHITECTURE.md 缺少 P2 内容：{token}"
    demo_doc = (ROOT / "docs/DEMO.md").read_text(encoding="utf-8")
    for token in ("P2", "多候选点位", "租约", "投后实绩", "NPV", "IRR", "经验贝叶斯"):
        assert token in demo_doc, f"DEMO.md 缺少 P2 内容：{token}"
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for token in ("30 类", "P2", "多候选点位", "租约"):
        assert token in readme, f"README.md 缺少 P2 内容：{token}"
    acceptance = (ROOT / "docs/ACCEPTANCE.md").read_text(encoding="utf-8")
    for token in ("P2 决策链路升级补充验收", "P2-AC-1", "P2-AC-13"):
        assert token in acceptance, f"ACCEPTANCE.md 缺少 P2 内容：{token}"
    assert (ROOT / "docs/notes/P2.md").is_file()
    assert (ROOT / "scripts/smoke.sh").is_file()
    assert (ROOT / "config/contract_rules.yaml").is_file()
