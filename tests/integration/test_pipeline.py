"""集成测试：mock 位置快照 → 营收预估 → 画像规则 → 测算 → 风险 → 报告 → 方案库往返。

覆盖清单 13 / 14 / 15 / 18–23 的跨模块链路；全部离线（mock provider + pytest tmp_path 数据库）。
"""
from __future__ import annotations

import pytest

from ria.agent.dialogue import confirm_fields, handle_message, new_state
from ria.calc import compute
from ria.contracts import (
    CalcResult,
    ComparisonResult,
    CostParams,
    ProfileRuleOutcome,
    ReferenceStore,
    ReportData,
    RevenueEstimate,
    RiaValidationError,
    SourceRef,
    UserProfile,
    snapshot_traffic_index,
)
from ria.location import get_provider
from ria.plans.service import PlanService
from ria.report.advice import FORBIDDEN_ABSOLUTE_WORDS
from ria.report.builder import build_report, to_markdown
from ria.report.risks import evaluate_risks
from ria.report.rules import apply_profile_rules
from ria.revenue import estimate
from ria.revenue.benchmarks import CATEGORY_BENCHMARKS
from ria.scenarios import build_plan_draft

MONTH = "202609"
DEMO_SENTENCE = (
    "我想在成都春熙路开一家 40㎡ 的奶茶加盟店，预算 30 万，"
    "第一次开店，我自己看店，不想冒太大风险"
)
_BENCH_DAILY = CATEGORY_BENCHMARKS["milk_tea"]["daily_customers"]["base"]  # 145 人/日


@pytest.fixture(scope="module")
def mock_data():
    provider = get_provider("mock", use_cache=False)
    sites = provider.resolve_sites("成都春熙路", city="成都")
    by_type = {site.type: site for site in sites}
    snapshots = {
        store_type: provider.fetch_snapshot(site, MONTH) for store_type, site in by_type.items()
    }
    return {"provider": provider, "sites": sites, "sites_by_type": by_type, "snapshots": snapshots}


def _profile(store_type: str = "community", **overrides) -> UserProfile:
    values = dict(
        budget=300000.0,
        city="成都",
        business_district="春熙路" if store_type == "mall" else "建设路",
        category="奶茶",
        brand="示例奶茶",
        store_type=store_type,
        area_sqm=40.0,
        experience="first_time",
        involvement="full_time",
        risk_preference="conservative",
    )
    values.update(overrides)
    return UserProfile(**values)


def _stats(store_type: str, mock_data):
    profile = _profile(store_type)
    snapshot = mock_data["snapshots"][store_type]
    params = build_plan_draft(store_type, profile).params
    est = estimate(snapshot, profile, params)
    outcome = apply_profile_rules(profile, params)
    calc = compute(outcome.params, profile, revenue_inputs=est.to_financial_inputs())
    return profile, snapshot, params, est, outcome, calc


def test_full_pipeline_dialogue_to_plan_roundtrip(tmp_path, mock_data):
    # 1) 对话：演示原句 → 待确认门禁 → 确认 → 补品牌
    state = new_state()
    handle_message(state, DEMO_SENTENCE)
    assert "store_type" in state.pending_confirmations()
    assert "store_type" not in state.confirmed_payload()["fields"]
    confirm_fields(state, ["store_type"])
    handle_message(state, "还没想好品牌")
    payload = state.confirmed_payload()
    profile = payload["profile"]
    assert profile.store_type == "community"
    assert profile.brand == "待定"
    assert profile.budget == 300000.0 and profile.area_sqm == 40.0
    assert payload["confirmations"]

    # 2) 场景模板草稿参数（daily_customers / average_order_value = 0，由位置营收提供）
    snapshot = mock_data["snapshots"]["community"]
    draft = build_plan_draft("community", profile)
    params = draft.params
    assert isinstance(params, CostParams)
    assert draft.snapshot is None and draft.revenue is None and draft.calc is None
    assert params.daily_customers == 0.0 and params.average_order_value == 0.0

    # 3) 位置快照 → 营收区间（默认未校准）
    est = estimate(snapshot, profile, params)
    assert isinstance(est, RevenueEstimate)
    assert est.is_mock is True
    assert est.calibration == "uncalibrated"
    assert est.relative_heat is not None and est.relative_heat.base == pytest.approx(1.0)
    assert est.daily_customers.low <= est.daily_customers.base <= est.daily_customers.high
    joined_warnings = "\n".join(est.warnings)
    assert "未校准" in joined_warnings
    assert "示例数据（mock）" in joined_warnings
    assert "不是人数" in joined_warnings

    # 4) 画像规则 → 参数变化 → 测算（D3 修复后的直接链路，无需预填客单价）
    outcome = apply_profile_rules(profile, params)
    assert isinstance(outcome, ProfileRuleOutcome)
    assert any(rule.rule == "first_time_ramp_months" for rule in outcome.rules)
    assert outcome.params.ramp_months == 3

    calc = compute(outcome.params, profile, revenue_inputs=est.to_financial_inputs())
    assert isinstance(calc, CalcResult)
    assert calc.total_initial_investment > 0
    assert calc.monthly_revenue == pytest.approx(est.monthly_revenue.base, abs=0.02)
    assert calc.monthly_revenue_range is not None
    assert calc.monthly_revenue_range.low == pytest.approx(est.monthly_revenue.low, abs=0.02)
    assert calc.monthly_revenue_range.base == pytest.approx(est.monthly_revenue.base, abs=0.02)
    assert calc.monthly_revenue_range.high == pytest.approx(est.monthly_revenue.high, abs=0.02)
    assert calc.payback_months is not None and calc.payback_months > 0
    assert calc.cumulative_payback_month is not None
    assert calc.cumulative_payback_month > calc.payback_months  # 新手爬坡期使累计回本晚于静态回本
    assert set(calc.scenarios) == {"optimistic", "neutral", "pessimistic"}
    assert calc.sensitivity and calc.tornado
    assert calc.budget_status == "within"

    # 5) 风险规则
    risks = evaluate_risks(
        profile, calc, revenue=est, snapshot=snapshot, params=outcome.params, unconfirmed_fields=[]
    )
    codes = {item.code for item in risks}
    assert {"LOCATION_UNCALIBRATED", "MOCK_DATA"} <= codes
    for item in risks:
        assert item.severity in {"high", "medium", "low"}
        assert item.evidence and item.message and item.suggestion
    severities = [item.severity for item in risks]
    order = {"high": 0, "medium": 1, "low": 2}
    assert [order[s] for s in severities] == sorted(order[s] for s in severities)

    # 6) 方案库：保存 v1（已确认）→ 对比 v2 → 未确认拒绝 → 确认/应用 → 回退 → 再读回一致
    svc = PlanService(db_path=tmp_path / "pipeline.db")
    plan_id = svc.create_plan("全链路示例方案", category="奶茶", brand="示例奶茶")
    v1 = svc.save_version(
        plan_id,
        label="社区店 v1",
        profile=profile,
        site=snapshot.site,
        candidate_sites=mock_data["sites"],
        snapshot=snapshot,
        params=outcome.params,
        assumptions=est.assumptions,
        revenue=est,
        calc=calc,
        confirmed=True,
        confirmations=payload["confirmations"],
        notes="全链路集成：社区店",
    )
    assert v1.version_no == 1 and v1.status == "confirmed"
    assert any(c.field_id == "store_type" and c.action == "confirm" for c in v1.confirmations)

    # 第二方案：商场店模板（未校准）用于对比
    mall_profile, mall_snapshot, _, mall_est, mall_outcome, mall_calc = _stats("mall", mock_data)
    v2 = svc.save_version(
        plan_id,
        label="商场店 v2",
        profile=mall_profile,
        site=mall_snapshot.site,
        snapshot=mall_snapshot,
        params=mall_outcome.params,
        assumptions=mall_est.assumptions,
        revenue=mall_est,
        calc=mall_calc,
        notes="全链路集成：商场店",
    )
    assert v2.version_no == 2 and v2.status == "draft"

    # 保存 → 读回逐项一致
    loaded = svc.get_version(v1.version_id)
    assert loaded is not None
    assert loaded.to_dict() == v1.to_dict()
    assert loaded.calc.to_dict() == calc.to_dict()
    assert loaded.revenue.to_dict() == est.to_dict()
    assert loaded.snapshot.to_dict() == snapshot.to_dict()
    assert loaded.params.to_dict() == outcome.params.to_dict()

    comparison = svc.compare([v1.version_id, v2.version_id])
    assert isinstance(comparison, ComparisonResult)
    assert len(comparison.columns) == 2
    row_keys = {row.key for row in comparison.rows}
    assert row_keys == {
        "initial_investment",
        "monthly_revenue_range",
        "monthly_net_profit_range",
        "payback_months",
        "break_even_daily_customers",
        "key_risks",
    }
    assert all(len(row.values) == 2 for row in comparison.rows)
    assert comparison.warnings and "不构成投资建议" in comparison.warnings[-1]
    initial_row = next(row for row in comparison.rows if row.key == "initial_investment")
    assert initial_row.values[0] != initial_row.values[1]
    assert initial_row.delta_vs_baseline[0] == 0.0

    with pytest.raises(RiaValidationError) as exc_info:
        svc.apply_version(v2.version_id)
    assert "尚未确认" in str(exc_info.value) and "请先确认版本后再应用" in str(exc_info.value)
    assert svc.get_version(v2.version_id).status == "draft"

    confirmed_v2 = svc.confirm_version(v2.version_id)
    assert confirmed_v2.status == "confirmed"
    applied_v2 = svc.apply_version(v2.version_id)
    assert applied_v2.status == "applied" and applied_v2.applied_at
    actions = [item.action for item in svc.list_confirmations(v2.version_id)]
    assert "confirm" in actions and "apply" in actions

    rolled = svc.rollback(plan_id, v1.version_id, reason="回退到社区店 v1", confirmed=True)
    assert rolled.version_no == 3
    assert rolled.parent_version_id == v1.version_id
    assert rolled.status == "confirmed"
    assert "回退" in rolled.label
    assert rolled.calc.to_dict() == calc.to_dict()
    # 旧版本不被删除/改写
    assert svc.get_version(v1.version_id).status == "confirmed"
    assert svc.get_version(v2.version_id).status == "applied"
    assert [v.version_no for v in svc.list_versions(plan_id)] == [1, 2, 3]

    # 7) 报告：使用读回一致后的版本 + 对比
    report = build_report(loaded, loaded.calc, revenue=loaded.revenue, comparisons=comparison)
    assert isinstance(report, ReportData)
    assert "开店投资分析报告" in report.title
    assert "待定" not in report.title
    assert report.markdown and to_markdown(report) == report.markdown
    assert report.disclaimer and "不构成投资建议" in report.disclaimer
    for keyword in (
        "不构成投资建议",
        "免责声明",
        "示例数据",
        "指数不是人数",
        "非实时",
        "未校准",
        "最值得先核实的三件事",
        "数据来源",
        "假设",
        "[S1]",
        "风险",
        "方案对比",
    ):
        assert keyword in report.markdown, f"报告 Markdown 缺少关键内容：{keyword}"
    assert report.meta.get("is_mock") is True
    assert report.meta.get("has_comparison") is True
    assert report.meta.get("risk_codes")
    assert report.risks
    assert report.section("comparison") is not None
    assert report.meta.get("has_comparison") is True
    assert report.sources and any(src.is_mock for src in report.sources)
    assert report.assumptions and all(a.source is not None for a in report.assumptions)
    assert report.verification_checklist and len(report.verification_checklist) >= 3
    assert report.sections and {s.key for s in report.sections} >= {
        "executive_summary",
        "key_metrics",
        "location_basis",
        "cost_breakdown",
        "payback_breakeven",
        "scenarios",
        "sensitivity",
        "profile_adaptation",
        "comparison",
        "risks_checklist",
        "sources_assumptions",
        "disclaimer",
    }
    # 绝对化措辞零命中（不含方案对比的报告全文 / 摘要 / 免责 / 风险 / 规则）
    report_no_cmp = build_report(loaded, loaded.calc, revenue=loaded.revenue)
    haystack = "\n".join(
        [report_no_cmp.markdown, report_no_cmp.summary, report_no_cmp.disclaimer]
        + [item.message + item.suggestion + item.evidence for item in report_no_cmp.risks]
        + [rule.reason for rule in report_no_cmp.applied_rules]
    )
    for word in FORBIDDEN_ABSOLUTE_WORDS:
        assert word not in haystack, f"报告出现绝对化措辞：{word}"

    # 再读回一次：版本内容仍一致（独立读取，不串扰）
    reloaded = svc.get_version(v1.version_id)
    assert reloaded.to_dict() == loaded.to_dict()


def test_uncalibrated_without_anchor_has_no_scale_distortion(mock_data):
    for store_type in ("mall", "community"):
        profile = _profile(store_type)
        snapshot = mock_data["snapshots"][store_type]
        params = build_plan_draft(store_type, profile).params

        est = estimate(snapshot, profile, params)
        assert est.calibration == "uncalibrated"
        assert est.relative_heat is not None
        assert est.relative_heat.low == pytest.approx(1.0, abs=1e-6)
        assert est.relative_heat.base == pytest.approx(1.0, abs=1e-6)
        assert est.relative_heat.high == pytest.approx(1.0, abs=1e-6)
        assert est.capture_rate is None
        assert est.extra["anchor_index"] is None

        warnings = "\n".join(est.warnings)
        assert "未校准" in warnings
        assert "相对热度按 1.0" in warnings
        assert "同口径基准" in warnings
        assert "参考店" in warnings
        assert "示例数据（mock）" in warnings
        assert "不是人数" in warnings and "非实时" in warnings

        # 不发生数量级失真：日客流落在品类基准合理范围、月营收不膨胀
        assert 0.5 * _BENCH_DAILY <= est.daily_customers.base <= 1.5 * _BENCH_DAILY
        assert 0 < est.monthly_revenue.base <= 200000.0
        assert est.monthly_revenue.base == pytest.approx(
            est.daily_customers.base * est.average_order_value.base * 30.0, abs=1.0
        )

        # 三档区间有序
        for rv in (est.daily_customers, est.average_order_value, est.monthly_revenue):
            assert rv.low <= rv.base <= rv.high

        # 进入计算引擎：区间结果与营收区间一致，不放大
        calc = compute(params, profile, revenue_inputs=est.to_financial_inputs())
        assert calc.monthly_revenue_range is not None
        assert calc.monthly_revenue_range.base == pytest.approx(est.monthly_revenue.base, abs=0.02)
        assert calc.monthly_revenue_range.high <= est.monthly_revenue.high + 0.02


def test_reference_store_same_scale_calibration(mock_data):
    for store_type in ("mall", "community"):
        profile = _profile(store_type)
        snapshot = mock_data["snapshots"][store_type]
        params = build_plan_draft(store_type, profile).params
        site_index = snapshot_traffic_index(snapshot)
        assert site_index and site_index > 10000

        reference = ReferenceStore(
            daily_customers=150.0,
            traffic_index=float(site_index),  # 与候选点同口径（日均指数）
            average_order_value=18.0,
            store_name="同口径示例参考店",
            city="成都",
            month=MONTH,
            source=SourceRef.user("参考店校准（同口径示例）"),
        )
        est = estimate(snapshot, profile, params, reference_store=reference)
        assert est.calibration == "reference_store"
        assert not any("未校准" in warning for warning in est.warnings)
        assert est.relative_heat is not None
        assert est.relative_heat.base == pytest.approx(1.0, abs=1e-3)
        assert est.extra["reference_ratio"] == pytest.approx(1.0, abs=1e-6)
        assert est.extra["reference_per_index"] > 0

        # 同尺度参考店：日客流回到 150 人量级（再乘竞争/可达修正），不是 0，也不是荒诞大值
        assert 30.0 <= est.daily_customers.base <= 300.0
        assert 0.4 <= est.daily_customers.base / 150.0 <= 1.2
        assert est.daily_customers.low <= est.daily_customers.base <= est.daily_customers.high

        # 客单价锚定参考店 18 元（±10% 再叠加有限的消费画像修正）
        assert 14.0 <= est.average_order_value.base <= 22.0
        joined = "\n".join(est.warnings + [est.calibration_note] + [a.text for a in est.assumptions])
        assert "参考店" in joined
        assert any(src.kind == "user" for src in est.sources)
        assert any("参考店" in a.text for a in est.assumptions)

        # 进入计算：月营收区间与参考店校准结果一致
        calc = compute(params, profile, revenue_inputs=est.to_financial_inputs())
        assert calc.monthly_revenue == pytest.approx(est.monthly_revenue.base, abs=0.02)
        assert calc.monthly_revenue_range.low == pytest.approx(est.monthly_revenue.low, abs=0.02)


def test_template_draft_direct_chain_without_prefilled_order_value(mock_data):
    """D3 修复后的直接链路：build_plan_draft → estimate → compute(revenue_inputs=...)。"""
    expected_net_positive = {"community": True, "mall": False}
    for store_type in ("mall", "community"):
        profile = _profile(store_type)
        snapshot = mock_data["snapshots"][store_type]
        draft = build_plan_draft(store_type, profile)
        assert draft.params.daily_customers == 0.0
        assert draft.params.average_order_value == 0.0
        assert draft.snapshot is None and draft.revenue is None and draft.calc is None
        assert draft.sites and draft.sites[0].is_mock is True

        est = estimate(snapshot, profile, draft.params)
        calc = compute(draft.params, profile, revenue_inputs=est.to_financial_inputs())
        assert calc.total_initial_investment > 0
        assert calc.monthly_revenue_range.low == pytest.approx(est.monthly_revenue.low, abs=0.02)
        assert calc.monthly_revenue_range.base == pytest.approx(est.monthly_revenue.base, abs=0.02)
        assert calc.monthly_revenue_range.high == pytest.approx(est.monthly_revenue.high, abs=0.02)
        assert calc.params_snapshot["daily_customers"] == pytest.approx(
            est.daily_customers.base, abs=0.01
        )
        assert calc.params_snapshot["average_order_value"] == pytest.approx(
            est.average_order_value.base, abs=0.01
        )
        assert (calc.monthly_net_profit > 0) is expected_net_positive[store_type]

        # 与「预填中位客单价/日客流」的旧绕过路径逐项一致（口径不变）
        prefilled = CostParams.from_dict(draft.params.to_dict())
        prefilled.daily_customers = est.daily_customers.base
        prefilled.average_order_value = est.average_order_value.base
        calc_prefilled = compute(
            prefilled, profile, revenue_inputs=est.to_financial_inputs()
        )
        assert calc_prefilled.to_dict() == calc.to_dict()


def test_profile_rules_change_compute_results(mock_data):
    """画像规则（新手/老手、全职/托管、保守/进取）确实改变测算结果。"""
    profile = _profile("community")
    snapshot = mock_data["snapshots"]["community"]
    params = build_plan_draft("community", profile).params
    est = estimate(snapshot, profile, params)
    revenue_inputs = est.to_financial_inputs()

    def run(variant: UserProfile):
        outcome = apply_profile_rules(variant, params)
        calc = compute(outcome.params, variant, revenue_inputs=revenue_inputs)
        return outcome, calc

    # 新手 vs 老手：新手延长爬坡期（3 个月），累计回本晚于静态回本；老手不启用爬坡
    outcome_new, calc_new = run(profile)
    profile_exp = _profile("community", experience="experienced")
    outcome_exp, calc_exp = run(profile_exp)
    assert outcome_new.params.ramp_months == 3
    assert outcome_exp.params.ramp_months == 0
    assert any(rule.rule == "first_time_ramp_months" for rule in outcome_new.rules)
    assert calc_new.cumulative_payback_month > calc_new.payback_months
    assert calc_exp.cumulative_payback_month == pytest.approx(calc_exp.payback_months, abs=0.02)

    # 全职 vs 兼职 vs 托管：店长/托管费 0 / 3600 / 6000，净利逐级下降
    assert outcome_new.params.monthly_manager_cost == 0.0
    profile_part = _profile("community", involvement="part_time")
    outcome_part, calc_part = run(profile_part)
    assert outcome_part.params.monthly_manager_cost == pytest.approx(3600.0)
    profile_managed = _profile("community", involvement="managed")
    outcome_managed, calc_managed = run(profile_managed)
    assert outcome_managed.params.monthly_manager_cost == pytest.approx(6000.0)
    assert calc_new.monthly_net_profit > calc_part.monthly_net_profit > calc_managed.monthly_net_profit
    assert calc_part.monthly_net_profit == pytest.approx(
        calc_new.monthly_net_profit - 3600.0, abs=0.02
    )
    assert calc_managed.monthly_net_profit == pytest.approx(
        calc_new.monthly_net_profit - 6000.0, abs=0.02
    )

    # 保守 vs 进取：保守下调悲观情景客流（0.8→0.75）/食材率（+2pp→+3pp）
    profile_agg = _profile("community", risk_preference="aggressive")
    outcome_agg, calc_agg = run(profile_agg)
    assert outcome_new.params.pessimistic_traffic_multiplier == pytest.approx(0.75)
    assert outcome_new.params.pessimistic_material_delta == pytest.approx(0.03)
    assert outcome_agg.params.pessimistic_traffic_multiplier == pytest.approx(0.8)
    assert calc_new.scenarios["pessimistic"].monthly_net_profit < (
        calc_agg.scenarios["pessimistic"].monthly_net_profit
    )
    assert any(rule.rule == "conservative_pessimistic_traffic" for rule in outcome_new.rules)
    assert any(rule.rule == "aggressive_pessimistic_display" for rule in outcome_agg.rules)
    assert not any(rule.rule.startswith("conservative_") for rule in outcome_agg.rules)


def test_report_disclaimer_sources_and_no_absolute_words(mock_data):
    profile, snapshot, params, est, outcome, calc = _stats("community", mock_data)
    report = build_report(None, calc, revenue=est)

    assert report.disclaimer and "不构成投资建议" in report.disclaimer
    assert "不构成投资建议" in report.markdown
    assert "指数不是人数" in report.markdown
    assert "非实时" in report.markdown
    assert "示例数据" in report.markdown
    assert "数据来源" in report.markdown and "假设" in report.markdown
    assert "[S1]" in report.markdown
    assert report.sources and all(a.source is not None for a in report.assumptions)
    mock_sources = [src for src in report.sources if src.is_mock]
    assert mock_sources
    assert any(
        "示例" in (src.label or "") or "mock" in (src.label or "").lower()
        for src in mock_sources
    ), "mock 来源应带示例数据标识"

    haystack = "\n".join(
        [report.markdown, report.summary, report.disclaimer]
        + [item.message + item.suggestion for item in report.risks]
    )
    for word in FORBIDDEN_ABSOLUTE_WORDS:
        assert word not in haystack, f"报告出现绝对化措辞：{word}"


def test_report_with_comparison_softens_absolute_words_d6(tmp_path, mock_data):
    """D6 回归（已修复）：报告含方案对比时，对比表「关键风险」行也必须软化禁用词。

    D6 曾因 `_build_comparison_section` 只软化 highlights / warnings、未软化行单元格
    （compare() 的 key_risks 携带 T3 警告「不是保证值」）而复现；T6 修复后本用例为常规回归。
    """
    svc = PlanService(db_path=tmp_path / "d6.db")
    plan_id = svc.create_plan("D6 复现方案")
    version_ids = []
    for store_type in ("community", "mall"):
        profile, snapshot, _, est, outcome, calc = _stats(store_type, mock_data)
        version = svc.save_version(
            plan_id,
            label=f"{store_type} 版本",
            profile=profile,
            site=snapshot.site,
            snapshot=snapshot,
            params=outcome.params,
            assumptions=est.assumptions,
            revenue=est,
            calc=calc,
            confirmed=True,
        )
        version_ids.append(version.version_id)
    comparison = svc.compare(version_ids)
    loaded = svc.get_version(version_ids[0])
    report = build_report(loaded, loaded.calc, revenue=loaded.revenue, comparisons=comparison)
    hits = [word for word in FORBIDDEN_ABSOLUTE_WORDS if word in report.markdown]
    assert hits == [], f"报告含对比时仍出现绝对化措辞 {hits}"
