"""契约测试（二）：冻结服务入口签名、返回契约类型与旧 API 兼容基线。

覆盖：清单 7/8（calc 引擎）、22（营收预估入口）、10/11（对话五入口）、12/13/23/29（报告/画像规则/风险）、
14/15（PlanService 方法）、1–6/9（旧 API 基线回归）。
"""
from __future__ import annotations

import inspect
import subprocess
import sys
from pathlib import Path

import pytest

from investment_calculator import (
    InvestmentParameters,
    assess_budget,
    calculate_break_even,
    calculate_initial_investment,
    calculate_investment,
    calculate_monthly_performance,
    calculate_payback_period,
    calculate_roi,
    calculate_scenarios,
    calculate_sensitivity,
    to_cost_params,
    validate_parameters,
)
from ria.agent.dialogue import (
    confirm_fields,
    handle_message,
    new_state,
    next_question,
    reject_fields,
)
from ria.agent.state import AgentTurn, ConversationState
from ria.calc.engine import compute
from ria.calc.defaults import make_legacy_params
from ria.contracts import (
    AppliedRule,
    Assumption,
    CalcResult,
    ComparisonResult,
    CostParams,
    PlanVersion,
    ProfileRuleOutcome,
    ReportData,
    RevenueEstimate,
    RiaNotFoundError,
    RiaValidationError,
    RiskItem,
    ScenarioResult,
    SensitivityPoint,
    SourceRef,
    TornadoItem,
)
from ria.plans.service import PlanService
from ria.report.builder import build_report, to_markdown
from ria.report.risks import evaluate_risks
from ria.report.rules import apply_profile_rules
from ria.revenue import estimate

ROOT = Path(__file__).resolve().parents[2]
TOL = 1e-6

LEGACY_VALUES = dict(
    brand_name="Example Milk Tea Brand",
    store_area=40,
    employees=4,
    franchise_fee=80000,
    monthly_rent=10000,
    deposit_months=3,
    decoration_cost_per_sqm=1500,
    equipment_cost=100000,
    initial_material_cost=15000,
    other_initial_cost=20000,
    average_salary=5000,
    daily_customers=150,
    average_order_value=18,
    material_cost_ratio=0.35,
    monthly_utilities=2500,
    monthly_other_cost=3000,
)


# ---------------------------------------------------------------------------
# 计算引擎 / 营收 / 对话 / 报告 / 方案库冻结入口
# ---------------------------------------------------------------------------


def test_calc_compute_frozen_signature_and_result_types():
    sig = inspect.signature(compute)
    params = sig.parameters
    assert list(params)[:2] == ["params", "profile"]
    assert params["profile"].default is None
    assert params["revenue_inputs"].kind is inspect.Parameter.KEYWORD_ONLY
    assert params["revenue_inputs"].default is None
    assert params["level"].kind is inspect.Parameter.KEYWORD_ONLY
    assert params["level"].default == "base"

    calc = compute(make_legacy_params())
    assert isinstance(calc, CalcResult)
    assert set(calc.scenarios) == {"optimistic", "neutral", "pessimistic"}
    assert all(isinstance(s, ScenarioResult) for s in calc.scenarios.values())
    assert calc.sensitivity and all(isinstance(p, SensitivityPoint) for p in calc.sensitivity)
    assert any(p.is_base for p in calc.sensitivity)
    assert calc.tornado and all(isinstance(t, TornadoItem) for t in calc.tornado)
    swings = [t.swing for t in calc.tornado]
    assert swings == sorted(swings, reverse=True)
    assert calc.budget_status in {"within", "over"}
    assert isinstance(calc.params_snapshot, dict) and calc.params_snapshot


def test_revenue_estimate_frozen_signature_and_contract(sample_snapshot, sample_profile):
    sig = inspect.signature(estimate)
    params = sig.parameters
    assert list(params) == ["snapshot", "profile", "params", "reference_store"]
    assert params["params"].default is None
    assert params["reference_store"].default is None

    est = estimate(sample_snapshot, sample_profile)
    assert isinstance(est, RevenueEstimate)
    for field_name in ("daily_customers", "average_order_value", "monthly_revenue"):
        rv = getattr(est, field_name)
        assert rv.low <= rv.base <= rv.high
        assert rv.source is not None
    assert est.calibration in {"reference_store", "category_benchmark", "uncalibrated"}
    inputs = est.to_financial_inputs()
    assert set(inputs) == {"daily_customers", "average_order_value", "monthly_revenue"}
    for levels in inputs.values():
        assert set(levels) == {"low", "base", "high"}


def test_dialogue_five_entrypoints_signature_and_contract():
    assert list(inspect.signature(new_state).parameters) == ["profile_hint"]
    assert list(inspect.signature(handle_message).parameters) == ["state", "text", "llm"]
    assert list(inspect.signature(next_question).parameters) == ["state"]
    assert list(inspect.signature(confirm_fields).parameters) == ["state", "field_ids", "edits"]
    assert list(inspect.signature(reject_fields).parameters) == ["state", "field_ids"]

    state = new_state()
    assert isinstance(state, ConversationState)
    assert isinstance(state.slots, dict) and "budget" in state.slots
    assert hasattr(state, "profile") and hasattr(state, "draft")

    question = next_question(state)
    assert set(question) >= {"field_id", "label", "question"}

    turn = handle_message(state, "预算 30 万")
    assert isinstance(turn, AgentTurn)
    assert isinstance(turn.reply or turn.assistant_message, str)
    assert turn.state is state
    assert isinstance(turn.pending_confirmations, list)

    payload = state.confirmed_payload()
    assert set(payload) == {
        "fields",
        "profile",
        "cost_params",
        "assumptions",
        "sites",
        "confirmations",
    }
    assert payload["fields"]["budget"] == 300000.0

    # 推断项（待确认）经 confirm / reject 门禁
    infer_state = new_state()
    handle_message(infer_state, "我想在成都春熙路开一家奶茶店，预算25万")
    assert "store_type" in infer_state.pending_confirmations()
    assert "store_type" not in infer_state.confirmed_payload()["fields"]
    assert confirm_fields(infer_state, ["store_type"]) is infer_state
    assert "store_type" in infer_state.confirmed_payload()["fields"]
    assert reject_fields(infer_state, ["store_type"]) is infer_state
    assert "store_type" not in infer_state.confirmed_payload()["fields"]


def test_report_entrypoints_signature_and_contract(
    sample_profile, sample_params, sample_calc, sample_revenue, sample_snapshot,
    sample_version, sample_comparison,
):
    assert list(inspect.signature(apply_profile_rules).parameters)[:2] == ["profile", "params"]
    assert list(inspect.signature(evaluate_risks).parameters)[:5] == [
        "profile",
        "calc",
        "revenue",
        "snapshot",
        "params",
    ]
    assert list(inspect.signature(build_report).parameters) == [
        "version",
        "calc",
        "revenue",
        "comparisons",
    ]

    outcome = apply_profile_rules(sample_profile, sample_params)
    assert isinstance(outcome, ProfileRuleOutcome)
    assert isinstance(outcome.params, CostParams)
    assert all(isinstance(rule, AppliedRule) for rule in outcome.rules)
    assert isinstance(outcome.warnings, list)

    risks = evaluate_risks(
        sample_profile,
        sample_calc,
        revenue=sample_revenue,
        snapshot=sample_snapshot,
        params=sample_params,
    )
    assert risks and all(isinstance(item, RiskItem) for item in risks)
    for item in risks:
        assert item.severity in {"high", "medium", "low"}
        assert item.evidence and item.message and item.suggestion

    report = build_report(sample_version, sample_calc, sample_revenue, sample_comparison)
    assert isinstance(report, ReportData)
    for attr in (
        "title", "summary", "key_metrics", "sections", "risks", "verification_checklist",
        "sources", "assumptions", "applied_rules", "disclaimer", "markdown",
    ):
        assert getattr(report, attr), f"ReportData.{attr} 不应为空"
    assert to_markdown(report) == report.markdown


def test_plan_service_methods_and_contract_types(
    tmp_path, sample_profile, sample_params, sample_calc, sample_revenue, sample_snapshot
):
    svc = PlanService(db_path=tmp_path / "contracts.db")
    for method in (
        "create_plan",
        "list_plans",
        "get_plan",
        "save_version",
        "list_versions",
        "get_version",
        "confirm_version",
        "compare",
        "rollback",
        "apply_version",
        "list_confirmations",
    ):
        assert callable(getattr(svc, method)), f"PlanService 缺少方法：{method}"

    plan_id = svc.create_plan("契约测试方案", category="奶茶", brand="示例品牌")
    assert isinstance(plan_id, str) and plan_id
    assert isinstance(svc.list_plans(), list)
    assert svc.get_plan(plan_id)["plan_id"] == plan_id

    v1 = svc.save_version(
        plan_id,
        label="v1",
        profile=sample_profile,
        site=sample_snapshot.site,
        candidate_sites=[sample_snapshot.site],
        snapshot=sample_snapshot,
        params=sample_params,
        assumptions=[Assumption(text="契约测试假设", source=SourceRef.assumption("契约测试"))],
        revenue=sample_revenue,
        calc=sample_calc,
        confirmed=True,
    )
    assert isinstance(v1, PlanVersion)
    assert v1.version_no == 1 and v1.status == "confirmed"

    v2 = svc.save_version(plan_id, label="v2", calc=sample_calc, params=sample_params)
    assert isinstance(v2, PlanVersion)
    assert v2.version_no == 2 and v2.status == "draft"

    versions = svc.list_versions(plan_id)
    assert [v.version_no for v in versions] == [1, 2]
    assert all(isinstance(v, PlanVersion) for v in versions)
    assert svc.get_version(v1.version_id).version_id == v1.version_id

    confirmed = svc.confirm_version(v2.version_id)
    assert confirmed.status == "confirmed"

    comparison = svc.compare([v1.version_id, v2.version_id])
    assert isinstance(comparison, ComparisonResult)
    assert len(comparison.columns) == 2

    rolled = svc.rollback(plan_id, v1.version_id, reason="契约回退", confirmed=True)
    assert isinstance(rolled, PlanVersion)
    assert rolled.version_no == 3
    assert rolled.parent_version_id == v1.version_id

    applied = svc.apply_version(v2.version_id)
    assert applied.status == "applied" and applied.applied_at
    confirmations = svc.list_confirmations(v2.version_id)
    assert isinstance(confirmations, list)
    assert any(item.action == "apply" for item in confirmations)

    # 缺失 / 非法操作的中文错误
    with pytest.raises(RiaNotFoundError):
        svc.save_version("plan-missing", label="x")
    with pytest.raises(RiaNotFoundError):
        svc.compare([v1.version_id, "missing-version"])
    with pytest.raises(RiaValidationError):
        svc.compare([v1.version_id])
    draft_version = svc.save_version(plan_id, label="draft", calc=sample_calc)
    with pytest.raises(RiaValidationError):
        svc.apply_version(draft_version.version_id)
    assert svc.get_version(draft_version.version_id).status == "draft"


# ---------------------------------------------------------------------------
# 旧 API（investment_calculator）兼容 + main.py 基线
# ---------------------------------------------------------------------------


def _legacy_params(**overrides) -> InvestmentParameters:
    values = dict(LEGACY_VALUES)
    values.update(overrides)
    return InvestmentParameters(**values)


def test_legacy_investment_calculator_exports_and_baseline():
    for fn in (
        calculate_initial_investment,
        calculate_monthly_performance,
        calculate_payback_period,
        calculate_investment,
        calculate_scenarios,
        validate_parameters,
        calculate_break_even,
        assess_budget,
        calculate_sensitivity,
        calculate_roi,
        to_cost_params,
    ):
        assert callable(fn)

    params = _legacy_params()
    assert validate_parameters(params) is True
    assert isinstance(to_cost_params(params), CostParams)

    initial = calculate_initial_investment(params)
    assert initial["total_initial_investment"] == pytest.approx(305000, abs=TOL)
    assert initial["franchise_fee"] == pytest.approx(80000, abs=TOL)

    monthly = calculate_monthly_performance(params)
    assert monthly["monthly_revenue"] == pytest.approx(81000, abs=TOL)
    assert monthly["total_monthly_cost"] == pytest.approx(63850, abs=TOL)
    assert monthly["monthly_profit"] == pytest.approx(17150, abs=TOL)
    assert monthly["profit_margin"] == pytest.approx(0.2117283951, abs=TOL)

    payback = calculate_payback_period(
        initial["total_initial_investment"], monthly["monthly_profit"]
    )
    assert payback == pytest.approx(17.7842565598, abs=TOL)

    investment = calculate_investment(params)
    assert investment["initial_investment"]["total_initial_investment"] == pytest.approx(
        305000, abs=TOL
    )
    assert investment["monthly_performance"]["monthly_profit"] == pytest.approx(17150, abs=TOL)
    assert investment["payback_months"] == pytest.approx(17.7842565598, abs=TOL)

    scenarios = calculate_scenarios(params)
    assert set(scenarios) == {"Optimistic", "Neutral", "Pessimistic"}
    assert scenarios["Optimistic"]["monthly_profit"] == pytest.approx(29624, abs=TOL)
    assert scenarios["Neutral"]["monthly_profit"] == pytest.approx(17150, abs=TOL)
    assert scenarios["Pessimistic"]["monthly_profit"] == pytest.approx(5324, abs=TOL)
    assert scenarios["Optimistic"]["payback_months"] == pytest.approx(10.2957061842, abs=TOL)
    assert scenarios["Neutral"]["payback_months"] == pytest.approx(17.7842565598, abs=TOL)
    assert scenarios["Pessimistic"]["payback_months"] == pytest.approx(57.2877535687, abs=TOL)

    break_even = calculate_break_even(params)
    assert break_even["break_even_daily_customers"] == pytest.approx(101.1396011396, abs=1e-6)
    assert break_even["break_even_daily_customers_rounded"] == 102
    assert break_even["break_even_monthly_revenue"] == pytest.approx(54615.3846153846, abs=1e-6)
    assert break_even["fixed_monthly_costs"] == pytest.approx(35500, abs=TOL)

    budget = assess_budget(initial["total_initial_investment"], 300000)
    assert budget["status"] == "Over Budget"
    assert budget["exceeded_amount"] == pytest.approx(5000, abs=TOL)

    roi = calculate_roi(initial["total_initial_investment"], monthly["monthly_profit"])
    assert roi["monthly_roi"] == pytest.approx(0.0562295082, abs=TOL)
    assert roi["annual_roi"] == pytest.approx(0.6747540984, abs=TOL)

    # 清单 7 修复后的自适应敏感性档位（基准 150 → ×0.6~1.4）
    sensitivity = calculate_sensitivity(params)
    assert [item["daily_customers"] for item in sensitivity] == [
        pytest.approx(90),
        pytest.approx(120),
        pytest.approx(150),
        pytest.approx(180),
        pytest.approx(210),
    ]


def test_main_py_runs_with_legacy_baseline():
    result = subprocess.run(
        [sys.executable, "main.py"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    stdout = result.stdout
    for token in (
        "305000",
        "81000",
        "63850",
        "17150",
        "17.784256",
        "101.14",
        "102",
        "54615.38",
        "5000",
        "29624.0",
        "5324.0",
    ):
        assert token in stdout, f"main.py 基线输出缺少 {token!r}"
