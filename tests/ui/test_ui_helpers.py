"""T7 纯函数/流程辅助测试（不依赖 Streamlit 运行时）。"""
from __future__ import annotations

import os
import re

import pytest

from ria.agent.dialogue import confirm_fields
from ria.contracts import (
    CostParams,
    RangeValue,
    RiaValidationError,
    TornadoItem,
    UserProfile,
)
from ria.ui import charts, display, flows


# ---------------------------------------------------------------------------
# 标签 / 徽标 / 口径文案
# ---------------------------------------------------------------------------


def test_badges_labels_and_chinese_copy():
    assert display.mock_badge(True) == "示例数据（mock，非实时）"
    assert display.mock_badge(False) == "实时 MCP 数据"
    assert "指数不是人数" in display.INDEX_NOTE
    assert "月均非实时" in display.INDEX_NOTE
    assert "不构成投资建议" in display.DISCLAIMER_BANNER
    assert display.calibration_label("uncalibrated").startswith("未校准")
    assert display.calibration_label("reference_store") == "参考店校准"
    assert display.version_status_label("draft") == "草稿"
    assert display.version_status_label("confirmed") == "已确认"
    assert display.version_status_label("applied") == "已应用"
    assert display.severity_label("high") == "高"
    assert display.severity_label("info") == "信息"
    assert display.confirm_action_label("edit") == "编辑确认"
    assert display.store_type_label("mall") == "商场店"


def test_source_label_contains_mock_and_month():
    src = display.SourceRef.mcp(
        "amap_gapi_month_wkt_pmnt_insight", month="202609", label="示例客流", is_mock=True
    )
    text = display.source_label(src)
    assert "位置数据（MCP）" in text or "示例客流" in text
    assert "示例数据（mock，非实时）" in text
    assert "202609" in text
    assert "示例数据" in display.source_kind_tag(src)
    assert display.source_month_text(src) == "202609"
    assert display.source_label(None) == "未标注来源"


# ---------------------------------------------------------------------------
# 槽位分组 / 编辑解析 / 确认门禁
# ---------------------------------------------------------------------------


def _demo_state():
    state = flows.create_conversation_state()
    state, turn = flows.send_message(state, flows.DEMO_SENTENCE)
    return state, turn


def test_demo_sentence_extraction_and_slot_groups():
    state, turn = _demo_state()
    assert "规则抽取模式" == flows.llm_mode_text(turn, state)
    assert turn.llm_used is False
    assert state.slots["city"].value == "成都"
    assert state.slots["business_district"].value == "春熙路"
    assert state.slots["category"].value == "奶茶"
    assert state.slots["area_sqm"].value == 40.0
    assert state.slots["budget"].value == 300000.0
    assert state.slots["experience"].value == "first_time"
    assert state.slots["involvement"].value == "full_time"
    assert state.slots["risk_preference"].value == "conservative"
    assert "store_type" in state.pending_confirmations()

    groups = display.slot_groups(state)
    confirmed_ids = {slot.field_id for slot in groups["confirmed"]}
    pending_ids = {slot.field_id for slot in groups["pending"]}
    missing_ids = {slot.field_id for slot in groups["missing"]}
    assert {"city", "business_district", "category", "area_sqm", "budget"} <= confirmed_ids
    assert "store_type" in pending_ids
    assert "brand" in missing_ids
    # 三组互斥且覆盖全部槽位
    assert not (confirmed_ids & pending_ids)
    assert not (pending_ids & missing_ids)
    assert len(confirmed_ids) + len(pending_ids) + len(missing_ids) == len(state.slots)


def test_slot_value_text_uses_yuan_and_format_value():
    text = display.slot_value_text("budget", 300000.0)
    assert "30 万元" in text
    assert "¥300,000" in text
    assert "商场店" in display.slot_value_text("store_type", "mall")
    assert "40 ㎡" in display.slot_value_text("area_sqm", 40.0)
    assert display.slot_value_text("city", None) == "—"


def test_parse_slot_edit_value_chinese_units_and_errors():
    assert display.parse_slot_edit_value("store_type", "商场店") == "mall"
    assert display.parse_slot_edit_value("budget", "35 万") == 350000.0
    assert display.parse_slot_edit_value("area_sqm", "45 ㎡") == 45.0
    assert display.parse_slot_edit_value("city", "重庆") == "重庆"
    with pytest.raises(RiaValidationError):
        display.parse_slot_edit_value("store_type", "不存在的店型")
    with pytest.raises(RiaValidationError):
        display.parse_slot_edit_value("budget", "很多钱")
    with pytest.raises(RiaValidationError):
        display.parse_slot_edit_value("city", "   ")


def test_generate_plan_payload_confirmation_gate():
    state, _ = _demo_state()
    plan = flows.generate_plan_payload(state)
    # 待确认的店型（规则推断 community）不得进入方案/参数
    assert "store_type" in plan["pending_fields"]
    assert plan["profile"].store_type is None
    assert plan["params"].store_type == ""
    # 用户明确填写的信息进入方案
    assert plan["profile"].city == "成都"
    assert plan["profile"].area_sqm == 40.0
    assert plan["params"].store_area == 40.0
    assert plan["params"].budget == 300000.0
    assert plan["params"].brand_name == ""
    # R3：日客流/客单价默认 0（不把示例基线当用户锚点）+ defaults_used 标记
    assert plan["params"].daily_customers == 0.0
    assert plan["params"].average_order_value == 0.0
    assert plan["params"].extras["defaults_used"] is True
    assert plan["plan_name"].startswith("成都春熙路")
    assert isinstance(plan["payload"]["assumptions"], list)
    assert isinstance(plan["payload"]["confirmations"], list)

    confirm_fields(state, ["store_type"])
    plan2 = flows.generate_plan_payload(state)
    assert plan2["pending_fields"] == []
    assert plan2["profile"].store_type == "community"
    assert plan2["params"].store_type == "community"


def test_quick_default_plan_and_template_switch():
    quick = flows.quick_default_plan()
    assert isinstance(quick["profile"], UserProfile)
    assert isinstance(quick["params"], CostParams)
    assert quick["params"].daily_customers == 0.0
    assert quick["params"].average_order_value == 0.0
    assert quick["params"].extras["defaults_used"] is True

    options = flows.template_options()
    assert options.get("商场店") == "mall"
    assert options.get("社区店") == "community"

    params, assumptions, detail = flows.apply_template_params("community", quick["profile"])
    assert params.store_type == "community"
    assert params.monthly_rent == 5500.0
    assert params.daily_customers == 0.0 and params.average_order_value == 0.0
    assert params.extras["defaults_used"] is True
    assert assumptions and detail.get("label") == "社区店"
    assert detail.get("store_type") == "community"

    with pytest.raises(RiaValidationError):
        flows.apply_template_params("street", quick["profile"])


# ---------------------------------------------------------------------------
# 营收 / 规则 / 测算流程（T3/T1/T6 服务层编排）
# ---------------------------------------------------------------------------


def test_reference_store_and_estimate_and_compute(
    sample_snapshot_mall_fixture,
    sample_profile,
    sample_params,
):
    snapshot = sample_snapshot_mall_fixture
    profile = UserProfile(
        budget=300000.0,
        city="成都",
        business_district="春熙路",
        category="奶茶",
        store_type="mall",
        area_sqm=40.0,
        experience="first_time",
        involvement="full_time",
        risk_preference="conservative",
    )
    assert flows.make_reference_store(0, 100) is None
    assert flows.make_reference_store(150, 0) is None
    ref = flows.make_reference_store(150, 1160.67, 0.0, store_name="测试参考店")
    assert ref is not None and ref.daily_customers == 150.0 and ref.traffic_index == 1160.67
    assert ref.average_order_value is None

    # R3：UI 参数不再把示例基线客单价当用户锚点（aov=0），AOV 锚点来自品类基准
    zero_data = sample_params.to_dict()
    zero_data["daily_customers"] = 0.0
    zero_data["average_order_value"] = 0.0
    zero_data["extras"] = {"defaults_used": True}
    ui_params = CostParams.from_dict(zero_data)

    est = flows.estimate_revenue(snapshot, profile, ui_params, ref)
    assert est.calibration == "reference_store"
    assert est.monthly_revenue.low <= est.monthly_revenue.base <= est.monthly_revenue.high
    assert any("指数不是人数" in w or "相对指数" in w for w in est.warnings)
    assert est.average_order_value.source is not None
    assert est.average_order_value.source.kind == "benchmark"
    # 品类基准奶茶 12/16/22 × 消费画像 1.048 → 12.58 / 16.77 / 23.06
    assert est.average_order_value.low == pytest.approx(12.58, abs=0.02)
    assert est.average_order_value.base == pytest.approx(16.77, abs=0.02)
    assert est.average_order_value.high == pytest.approx(23.06, abs=0.02)

    # 未校准（无参考店）时必须有「未校准」提示且相对热度为 1.0；AOV 仍来自品类基准
    est_uncal = flows.estimate_revenue(snapshot, profile, ui_params, None)
    assert est_uncal.calibration == "uncalibrated"
    assert any("未校准" in w for w in est_uncal.warnings)
    assert est_uncal.relative_heat is not None and est_uncal.relative_heat.base == 1.0
    assert est_uncal.average_order_value.source.kind == "benchmark"
    assert est_uncal.average_order_value.base == pytest.approx(16.77, abs=0.02)

    outcome, calc = flows.compute_with_rules(profile, ui_params, est)
    assert outcome.rules, "首次开店/全职/保守画像应触发生成规则的记录"
    assert {rule.field for rule in outcome.rules}
    assert calc.total_initial_investment > 0
    assert calc.monthly_revenue_range is not None
    assert calc.monthly_net_profit_range is not None
    assert calc.scenarios, "应返回三情景"
    assert calc.sensitivity and calc.tornado
    assert display.applied_rule_rows(outcome.rules)


def test_validate_cost_params_chinese_error():
    bad = CostParams(store_area=0.0, average_order_value=18.0, material_cost_ratio=0.35)
    validated, error = flows.validate_cost_params(bad)
    assert validated is None
    assert error is not None and "面积必须大于 0" in error
    good = CostParams(store_area=40.0, average_order_value=18.0, material_cost_ratio=0.35)
    validated, error = flows.validate_cost_params(good)
    assert error is None and isinstance(validated, CostParams)


# ---------------------------------------------------------------------------
# 对比表 / 报告下载 / 图表
# ---------------------------------------------------------------------------


def test_comparison_table_renders_ranges_and_deltas(sample_comparison):
    headers, rows = display.comparison_table(sample_comparison)
    assert headers[0] == "指标"
    assert "（基准）" in headers[1]
    assert len(headers) == 3
    flat = "\n".join(" | ".join(row) for row in rows)
    assert "初始投入（元）" in flat
    assert "¥305,000" in flat
    assert "月营收区间（元/月）" in flat
    assert "¥57,600 ~ ¥108,000（中位 ¥81,000）" in flat
    assert "较基准差值" in flat
    assert "-¥69,000" in flat
    assert "关键风险" in flat
    assert "示例：预算超支 5,000 元" in flat
    assert sample_comparison.highlights


def test_report_download_payload_chinese_filename(sample_report, sample_calc, sample_version):
    from ria.report.builder import build_report

    report = build_report(sample_version, sample_calc)
    filename, markdown = display.report_download_payload(
        report, site_name="春熙路/商场 店", date_str="2026-12-29"
    )
    assert filename == "开店投资分析报告_春熙路_商场_店_2026-12-29.md"
    assert re.match(r"^开店投资分析报告_.+_\d{4}-\d{2}-\d{2}\.md$", filename)
    assert "不构成投资建议" in markdown
    assert "免责声明" in markdown or "不构成投资建议" in markdown

    fallback_name, fallback_md = display.report_download_payload(sample_report)
    assert fallback_name.startswith("开店投资分析报告_")
    assert "不构成投资建议" in fallback_md
    assert display.sanitize_filename_part("  ", default="未命名点位") == "未命名点位"


def test_charts_use_chinese_axis_labels_and_split_tornado_units(
    sample_snapshot, sample_calc, sample_params
):
    hourly = charts.hourly_traffic_figure(sample_snapshot)
    assert hourly is not None
    assert hourly.layout.xaxis.title.text == "小时（时）"
    assert "相对指数" in hourly.layout.yaxis.title.text
    assert "非人数" in hourly.layout.title.text

    daily = charts.daily_traffic_figure(sample_snapshot)
    assert daily is not None
    assert daily.layout.xaxis.title.text == "日型"
    assert "非人数" in daily.layout.title.text

    age_items = display.distribution_items(display.age_distribution(sample_snapshot))
    dist_fig = charts.distribution_figure(age_items, "年龄分布")
    assert dist_fig is not None
    assert dist_fig.layout.yaxis.title.text == "占比（%）"

    scenario_fig = charts.scenario_profit_figure(sample_calc)
    assert scenario_fig is not None
    assert scenario_fig.layout.yaxis.title.text == "月净利（元/月）"

    tornado_items = list(sample_calc.tornado) + [
        TornadoItem(
            factor="initial_investment",
            factor_label="初始投入",
            low_value=244000.0,
            high_value=366000.0,
            base_value=305000.0,
            target_metric="payback_months",
            low_target=14.2,
            high_target=21.3,
            base_target=17.8,
            swing=7.1,
        )
    ]
    figures = charts.tornado_figures(tornado_items)
    titles = [title for title, _ in figures]
    assert len(figures) == 2, "月净利（元/月）与回本周期（月）应分图展示"
    assert any("月净利（元/月）" in t for t in titles)
    assert any("回本周期（月）" in t for t in titles)


def test_defaults_used_badge_and_zero_aov_validation(
    sample_snapshot_mall_fixture, sample_params
):
    defaulted = CostParams(extras={"defaults_used": True})
    checked = CostParams(extras={"defaults_used": False})
    assert display.defaults_used_flag(defaulted) is True
    assert display.defaults_used_flag(checked) is False
    assert display.defaults_used_flag(CostParams()) is None
    assert display.defaults_badge(defaulted) == "示例默认值（成本参数未核对）"
    assert display.defaults_badge(checked) == "成本参数已核对"
    assert display.defaults_badge(CostParams()) == ""

    data = sample_params.to_dict()
    data["daily_customers"] = 0.0
    data["average_order_value"] = 0.0
    data["extras"] = {"defaults_used": True}
    zero_params = CostParams.from_dict(data)

    # 无有效营收区间：客单价 0 仍被中文拒绝
    validated, error = flows.validate_cost_params(zero_params)
    assert validated is None and error and "客单价必须大于 0" in error

    # 有效营收区间（三档客单价 > 0）：T1 D3 允许 params 客单价为 0
    snapshot = sample_snapshot_mall_fixture
    profile = UserProfile(category="奶茶", store_type="mall")
    est = flows.estimate_revenue(snapshot, profile, zero_params, None)
    inputs = est.to_financial_inputs()
    validated, error = flows.validate_cost_params(zero_params, revenue_inputs=inputs)
    assert error is None and isinstance(validated, CostParams)
    assert validated.average_order_value == 0.0
    assert validated.extras["defaults_used"] is True
    outcome, calc = flows.compute_with_rules(profile, validated, est)
    assert calc.monthly_revenue_range is not None
    assert calc.total_initial_investment > 0


def test_save_version_persists_defaults_used_flag(
    sample_snapshot, sample_profile, sample_params, sample_revenue, sample_calc
):
    data = sample_params.to_dict()
    data["extras"] = {"defaults_used": True}
    params = CostParams.from_dict(data)
    svc = flows.plan_service()
    plan_id, version = flows.save_version_from_state(
        svc,
        plan_id=None,
        plan_name="defaults_used 落库测试",
        label="v1",
        profile=sample_profile,
        params=params,
        site=sample_snapshot.site,
        snapshot=sample_snapshot,
        revenue=sample_revenue,
        calc=sample_calc,
    )
    assert version.params is not None
    assert version.params.extras.get("defaults_used") is True
    assert version.extra.get("defaults_used") is True
    reloaded = svc.get_version(version.version_id)
    assert reloaded.params.extras.get("defaults_used") is True

    data = sample_params.to_dict()
    data["extras"] = {"defaults_used": False}
    params2 = CostParams.from_dict(data)
    _, version2 = flows.save_version_from_state(
        svc,
        plan_id=plan_id,
        label="v2",
        profile=sample_profile,
        params=params2,
        site=sample_snapshot.site,
        snapshot=sample_snapshot,
        revenue=sample_revenue,
        calc=sample_calc,
    )
    assert version2.params.extras.get("defaults_used") is False
    assert version2.extra.get("defaults_used") is False

    # T6 联动：报告据此声明示例默认值风险（True 有 COST_DEFAULTS_USED；False 无）
    report_default = flows.build_report_for_version(svc.get_version(version.version_id))
    assert report_default.meta.get("defaults_used") is True
    assert "COST_DEFAULTS_USED" in [r.code for r in report_default.risks]
    assert "COST_DEFAULTS_USED" in report_default.markdown

    report_verified = flows.build_report_for_version(svc.get_version(version2.version_id))
    assert report_verified.meta.get("defaults_used") is False
    assert "COST_DEFAULTS_USED" not in [r.code for r in report_verified.risks]


def test_comparison_requires_two_to_three_versions(sample_snapshot, sample_profile, sample_params):
    svc = flows.plan_service()
    plan_id, v1 = flows.save_version_from_state(
        svc,
        plan_id=None,
        plan_name="对比校验方案",
        label="v1",
        profile=sample_profile,
        params=sample_params,
        site=sample_snapshot.site,
        snapshot=sample_snapshot,
    )
    with pytest.raises(RiaValidationError) as excinfo:
        flows.compare_versions(svc, [v1.version_id])
    assert "2–3" in str(excinfo.value)
    with pytest.raises(RiaValidationError) as excinfo2:
        flows.compare_versions(svc, ["a", "b", "c", "d"])
    assert "2–3" in str(excinfo2.value)


def test_save_confirm_apply_rollback_compare_and_audit_roundtrip(
    sample_snapshot, sample_profile, sample_params, sample_revenue, sample_calc
):
    svc = flows.plan_service()
    assert str(svc.db_path) == os.environ["RIA_DB_PATH"]
    assert os.environ["RIA_DB_PATH"].endswith("ria.db")

    plan_id, v1 = flows.save_version_from_state(
        svc,
        plan_id=None,
        plan_name="全流程测试方案",
        label="v1 初稿",
        profile=sample_profile,
        params=sample_params,
        site=sample_snapshot.site,
        candidate_sites=[sample_snapshot.site],
        snapshot=sample_snapshot,
        revenue=sample_revenue,
        calc=sample_calc,
        pending_fields=["store_type"],
    )
    assert v1.version_no == 1 and v1.status == "draft"
    assert v1.extra["unconfirmed_fields"] == ["store_type"]

    confirmed = flows.confirm_version(svc, v1.version_id)
    assert confirmed.status == "confirmed"
    applied = flows.apply_version(svc, v1.version_id)
    assert applied.status == "applied" and applied.applied_at

    rolled = flows.rollback_version(svc, plan_id, v1.version_id, reason="测试回退")
    assert rolled.version_no == 2
    assert rolled.status == "draft"
    assert rolled.parent_version_id == v1.version_id
    assert rolled.calc is not None

    with pytest.raises(RiaValidationError) as excinfo:
        flows.apply_version(svc, rolled.version_id)
    assert "尚未确认" in str(excinfo.value) and "请先确认版本后再应用" in str(excinfo.value)

    flows.confirm_version(svc, rolled.version_id)
    applied2 = flows.apply_version(svc, rolled.version_id)
    assert applied2.status == "applied"

    result = flows.compare_versions(svc, [v1.version_id, rolled.version_id])
    assert len(result.columns) == 2
    assert result.baseline_index == 0
    assert any(row.key == "initial_investment" for row in result.rows)
    assert result.highlights

    chain = flows.parent_chain(svc, rolled)
    assert [v.version_id for v in chain] == [v1.version_id, rolled.version_id]

    audits = svc.list_confirmations(v1.version_id)
    actions = {item.action for item in audits}
    assert {"confirm", "apply"} <= actions
    assert [v.version_id for _, v in flows.list_all_versions(svc)] == [
        v1.version_id,
        rolled.version_id,
    ]


def test_llm_mode_text_mapping():
    class _Turn:
        llm_used = True

    class _State:
        llm_mode = "rule"

    assert flows.llm_mode_text(None, _State()) == "规则抽取模式"

    class _StateLLM:
        llm_mode = "llm"

    assert flows.llm_mode_text(None, _StateLLM()) == "LLM 增强模式"
    assert flows.llm_mode_text(_Turn(), _State()) == "LLM 增强模式"
