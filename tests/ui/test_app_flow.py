"""AppTest：mock 全流程（对话 → 位置 → 测算 → 保存 → 对比 → 回退 → 报告 → 下载）。"""
from __future__ import annotations

import re

import pytest

from ria.plans.service import PlanService
from ria.ui import flows
from tests.ui.helpers import (
    assert_clean,
    fill_manual_traffic,
    goto_view,
    markdown_text,
    new_app,
    run_dialogue_to_plan,
    run_location_mock_mall,
    texts,
)


def test_mock_full_flow_end_to_end():
    at = new_app().run()
    assert_clean(at, "启动")

    # 1) 对话开户（演示原句 → 确认店型 → 品牌 → 生成方案）
    run_dialogue_to_plan(at)
    assert at.session_state["ria_profile"].city == "成都"
    assert at.session_state["ria_profile"].store_type == "community"
    assert at.session_state["ria_pending_fields"] == []
    plan_id = at.session_state["ria_plan_id"]
    assert plan_id

    # 2) 点位与位置数据（mock 商场店快照）
    run_location_mock_mall(at)
    snapshot = at.session_state["ria_snapshot"]
    assert snapshot.site.id == "mock-mall-chunxi"
    assert snapshot.is_mock is True
    location_page = texts(at)
    assert "示例数据（mock，非实时）" in location_page
    assert "指数不是人数" in location_page
    assert "月均非实时" in location_page

    # 3) 测算与方案对比：自动接入位置营收区间 + 画像规则 + 计算
    goto_view(at, "测算与方案对比")
    assert not at.error
    est = at.session_state["ria_revenue"]
    calc = at.session_state["ria_calc"]
    assert est is not None and calc is not None
    assert est.calibration == "uncalibrated"
    assert any("未校准" in w for w in est.warnings)
    # R3：日客流/客单价默认 0，不把示例基线当用户锚点；AOV 锚点来自品类基准
    ui_params = at.session_state["ria_params"]
    assert ui_params.daily_customers == 0.0
    assert ui_params.average_order_value == 0.0
    assert ui_params.extras["defaults_used"] is True
    assert est.average_order_value.source is not None
    assert est.average_order_value.source.kind == "benchmark"
    assert calc.total_initial_investment > 0
    assert calc.scenarios and calc.sensitivity and calc.tornado
    # T1 联动：defaults_used=True 时成本明细/来源标为「示例默认值」assumption，而非「用户输入」
    assert calc.initial_investment_items
    assert all(item.source.kind == "assumption" for item in calc.initial_investment_items)
    assert all(item.source.kind == "assumption" for item in calc.monthly_cost_items)
    assert not any(src.kind == "user" for src in calc.sources)
    assert calc.params_snapshot["extras"]["defaults_used"] is True

    calc_page = texts(at)
    assert "成本参数来源核对" in calc_page
    assert "成本参数初始为示例默认值" in calc_page
    assert "参数表单值（初始为示例默认值，需按实际核实）" in calc_page
    for keyword in (
        "校准方式",
        "未校准",
        "示例数据（mock",
        "指数不是人数",
        "相对热度",
        "竞争修正",
        "可达修正",
        "画像规则适配",
        "初始投入明细",
        "月度损益",
        "三情景",
        "多因素敏感性",
        "龙卷风图",
        "静态回本",
        "累计回本",
        "保本日客流",
        "保本日客流",
        "预算评估",
        "来源标记",
    ):
        assert keyword in calc_page, f"测算页缺少文案：{keyword}"

    # 保存 v1（保存时即确认版本）
    at.text_input(key="calc_save_label").set_value("商场店方案").run()
    at.checkbox(key="calc_save_confirmed").set_value(True).run()
    at.button(key="calc_save_btn").click().run()
    assert_clean(at, "保存 v1")
    assert not at.error
    svc = PlanService()
    versions = svc.list_versions(plan_id)
    assert len(versions) == 1
    v1 = versions[0]
    assert v1.version_no == 1 and v1.status == "confirmed"
    assert v1.calc is not None and v1.snapshot is not None
    assert v1.extra["unconfirmed_fields"] == []
    # R3：未勾选核对 → defaults_used=True 随 params/extras 落库
    assert v1.params is not None
    assert v1.params.daily_customers == 0.0 and v1.params.average_order_value == 0.0
    assert v1.params.extras.get("defaults_used") is True
    assert v1.extra.get("defaults_used") is True
    # 保存版本携带对话确认审计（state.confirmations）
    assert any(
        c.field_id == "store_type" and c.action == "confirm" for c in v1.confirmations
    )

    # 切换社区店模板 → 保存 v2（草稿）
    at.selectbox(key="calc_template_select").set_value("社区店").run()
    at.button(key="calc_apply_template_btn").click().run()
    assert_clean(at, "套用社区店模板")
    assert at.session_state["ria_params"].store_type == "community"
    assert at.session_state["ria_params"].monthly_rent == 5500.0
    assert at.session_state["ria_calc"] is not None
    assert "已套用「社区店」模板参数" in texts(at)
    # 套用模板后回到示例默认值（未核对）
    assert at.session_state["calc_defaults_confirmed"] is False
    assert at.session_state["ria_params"].extras["defaults_used"] is True

    # R3：勾选「已按实际报价核对」→ defaults_used=False，徽标切换
    at.checkbox(key="calc_defaults_confirmed").set_value(True).run()
    assert_clean(at, "勾选成本参数已核对")
    assert not at.error
    assert at.session_state["ria_params"].extras["defaults_used"] is False
    calc_after_verify = texts(at)
    assert "成本参数已核对" in calc_after_verify
    assert "成本参数初始为示例默认值" not in calc_after_verify
    # T1 联动：核对后默认值标记关闭 → 明细来源回到「用户输入 / 口径」
    calc2_state = at.session_state["ria_calc"]
    assert calc2_state.initial_investment_items[0].source.kind == "user"
    assert calc2_state.params_snapshot["extras"]["defaults_used"] is False

    at.text_input(key="calc_save_label").set_value("社区店方案").run()
    at.checkbox(key="calc_save_confirmed").set_value(False).run()
    at.button(key="calc_save_btn").click().run()
    assert_clean(at, "保存 v2")
    versions = svc.list_versions(plan_id)
    assert len(versions) == 2
    v1, v2 = versions
    assert v2.status == "draft"
    assert v2.label == "社区店方案"
    assert v2.calc is not None and v2.params is not None
    assert v2.params.store_type == "community"
    assert v2.params.daily_customers == 0.0 and v2.params.average_order_value == 0.0
    assert v2.params.extras.get("defaults_used") is False
    assert v2.extra.get("defaults_used") is False

    # 对比 v1 vs v2
    selected = at.multiselect(key="calc_compare_select").value
    assert len(selected) == 2
    at.button(key="calc_compare_btn").click().run()
    assert_clean(at, "生成对比")
    assert not at.error
    result = at.session_state["ria_compare_result"]
    assert result is not None and len(result.columns) == 2
    assert any(row.key == "key_risks" for row in result.rows)
    compare_page = texts(at) + "\n" + markdown_text(at)
    for keyword in (
        "对比结果",
        "（基准）",
        "初始投入",
        "月营收区间",
        "月净利区间",
        "回本周期",
        "保本日客流",
        "关键风险",
        "较基准差值",
        "差异小结",
    ):
        assert keyword in compare_page, f"对比结果缺少文案：{keyword}"
    assert any(h in compare_page for h in result.highlights)
    assert any("不构成投资建议" in w.value for w in at.warning)

    # 4) 版本历史：未确认应用被拒 → 确认 → 应用 → 回退 → 父子链与审计
    goto_view(at, "版本历史")
    history_page = texts(at)
    for keyword in (
        "版本历史",
        "版本列表",
        "商场店方案",
        "社区店方案",
        "已确认",
        "草稿",
        "示例默认值",
    ):
        assert keyword in history_page, f"版本历史缺少文案：{keyword}"
    # 默认选中最近保存的 v2（草稿）
    assert at.selectbox(key="hist_version_select").value == v2.version_id

    at.button(key="hist_apply_btn").click().run()
    assert_clean(at, "未确认版本应用")
    assert any("尚未确认" in e.value and "请先确认版本后再应用" in e.value for e in at.error)
    assert svc.get_version(v2.version_id).status == "draft"

    at.button(key="hist_confirm_btn").click().run()
    assert_clean(at, "确认 v2")
    assert svc.get_version(v2.version_id).status == "confirmed"
    assert "已确认版本 v2" in texts(at)

    at.button(key="hist_apply_btn").click().run()
    assert_clean(at, "应用 v2")
    applied = svc.get_version(v2.version_id)
    assert applied.status == "applied" and applied.applied_at
    assert "已应用版本 v2" in texts(at)
    assert any(c.action == "apply" for c in svc.list_confirmations(v2.version_id))
    assert any(c.action == "confirm" for c in svc.list_confirmations(v2.version_id))
    assert "确认审计" in texts(at)

    # 回退到 v1 → 生成新版本 v3（历史保留）
    at.selectbox(key="hist_version_select").set_value(v1.version_id).run()
    assert_clean(at, "选择 v1")
    at.button(key="hist_rollback_btn").click().run()
    assert_clean(at, "回退到 v1")
    versions = svc.list_versions(plan_id)
    assert len(versions) == 3
    v3 = versions[2]
    assert v3.version_no == 3
    assert v3.status == "draft"
    assert v3.parent_version_id == v1.version_id
    assert v3.calc is not None
    # 旧版本保持不变（不删除、不改写）
    assert svc.get_version(v1.version_id).status == "confirmed"
    assert svc.get_version(v2.version_id).status == "applied"
    rollback_page = texts(at)
    assert "历史版本全部保留" in rollback_page
    assert "父子链" in rollback_page
    assert "确认审计" in rollback_page
    # 新版本 v3（草稿）再次应用应被拒
    at.button(key="hist_apply_btn").click().run()
    assert_clean(at, "回退版本应用")
    assert any("尚未确认" in e.value for e in at.error)

    # 历史页版本对比
    at.multiselect(key="hist_compare_select").set_value([v1.version_id, v2.version_id]).run()
    at.button(key="hist_compare_btn").click().run()
    assert_clean(at, "历史页对比")
    assert at.session_state["ria_compare_result"] is not None

    # 5) 报告：生成 → 关键指标 / 风险 / 核实三项 / 来源假设 / 免责声明 → 下载
    goto_view(at, "报告")
    assert "报告" in texts(at)
    # 选择已回退生成的 v3 版本
    at.selectbox(key="report_source_select").set_value(v3.version_id).run()
    at.button(key="report_build_btn").click().run()
    assert_clean(at, "生成报告")
    assert not at.error
    report = at.session_state["ria_report"]
    assert report is not None
    assert report.markdown
    assert "不构成投资建议" in report.markdown
    assert "免责声明" in report.markdown
    assert "最值得先核实的三件事" in report.markdown
    assert "指数不是人数" in report.markdown
    assert "mock" in report.markdown
    assert "未校准" in report.markdown
    assert report.meta.get("has_comparison") is True
    assert report.meta.get("is_mock") is True
    # v3 回退自 v1（未核对成本参数）→ 报告页保留「示例默认值」徽标
    assert at.session_state.get("ria_report_defaults_used") is True
    # T6 联动：defaults_used=True → COST_DEFAULTS_USED 风险 + 声明
    assert report.meta.get("defaults_used") is True
    assert "COST_DEFAULTS_USED" in [r.code for r in report.risks]
    assert "COST_DEFAULTS_USED" in report.markdown
    assert report.risks, "报告应包含风险清单"
    assert all(r.severity in ("high", "medium", "low") for r in report.risks)
    assert report.verification_checklist
    assert report.sources and report.assumptions

    filename = at.session_state["ria_download_filename"]
    assert re.match(r"^开店投资分析报告_.+_\d{4}-\d{2}-\d{2}\.md$", filename)
    download_md = at.session_state["ria_download_markdown"]
    assert "不构成投资建议" in download_md
    assert download_md == report.markdown

    download_buttons = at.get("download_button")
    assert len(download_buttons) == 1
    assert download_buttons[0].label == "下载 Markdown 报告"

    report_page = texts(at) + "\n" + markdown_text(at)
    for keyword in (
        "关键指标",
        "风险清单",
        "最值得先核实的三件事",
        "数据来源附录",
        "假设清单",
        "报告全文（Markdown）",
        "免责声明",
        "不构成投资建议",
        "示例数据（mock，非实时）",
        "示例默认值（成本参数未核对）",
    ):
        assert keyword in report_page, f"报告页缺少文案：{keyword}"
    assert any(sev in report_page for sev in ("| 高 |", "| 中 |", "| 低 |"))
    assert filename in report_page


def test_reference_store_calibration_via_ui():
    from ria.contracts import snapshot_traffic_index

    at = new_app().run()
    goto_view(at, "测算与方案对比")
    at.button(key="calc_load_sample_btn").click().run()
    assert_clean(at, "载入示例方案")

    goto_view(at, "点位与位置数据")
    at.button(key="loc_load_samples_btn").click().run()
    assert_clean(at, "载入示例候选点")
    at.selectbox(key="loc_candidate_select").set_value("mock-mall-chunxi").run()
    at.button(key="loc_select_btn").click().run()
    assert_clean(at, "选择商场店")
    at.button(key="loc_fetch_btn").click().run()
    assert_clean(at, "查询快照")
    snapshot = at.session_state["ria_snapshot"]
    index_value = snapshot_traffic_index(snapshot)
    assert index_value and index_value > 0

    goto_view(at, "测算与方案对比")
    assert not at.error
    est = at.session_state["ria_revenue"]
    assert est is not None and est.calibration == "uncalibrated"
    assert any("未校准" in w for w in est.warnings)
    assert at.session_state["ria_params"].average_order_value == 0.0
    assert est.average_order_value.source.kind == "benchmark"

    # 输入同口径参考店（日客流 + 候选点日均指数）并启用参考店校准
    at.number_input(key="calc_ref_customers").set_value(150.0).run()
    at.number_input(key="calc_ref_index").set_value(float(index_value)).run()
    at.checkbox(key="calc_use_ref").set_value(True).run()
    assert_clean(at, "启用参考店校准")
    assert not at.error
    est2 = at.session_state["ria_revenue"]
    assert est2 is not None
    assert est2.calibration == "reference_store"
    assert not any("未校准" in w for w in est2.warnings)
    assert "参考店校准" in texts(at)
    # 参考店未填客单价 → AOV 锚点仍来自品类基准（不是示例 18 元锚点）
    assert est2.average_order_value.source.kind == "benchmark"
    assert est2.average_order_value.base == pytest.approx(
        est.average_order_value.base, abs=0.05
    )
    # 同口径参考店应把日客流带回合理量级（不是 0、不是荒诞大值）
    assert 50.0 <= est2.daily_customers.base <= 400.0


def test_profile_rules_include_budget_over_and_match_report():
    """R4：界面规则表带 calc（含 budget_over），与报告 AppliedRule 一致。"""
    at = new_app().run()
    goto_view(at, "测算与方案对比")
    at.button(key="calc_load_sample_btn").click().run()
    assert_clean(at, "载入示例方案")
    fill_manual_traffic(at)
    assert at.session_state["ria_calc"] is not None
    assert not at.error

    outcome = at.session_state["ria_profile_rules"]
    assert outcome is not None
    ui_rules = {rule.rule for rule in outcome.rules}
    assert "budget_over" in ui_rules, "预算超支（305,000 > 300,000）应出现 budget_over 规则"
    assert "budget_over" in texts(at)
    assert "超预算" in texts(at)

    goto_view(at, "报告")
    at.selectbox(key="report_source_select").set_value("__current__").run()
    at.button(key="report_build_btn").click().run()
    assert_clean(at, "生成当前测算报告")
    report = at.session_state["ria_report"]
    assert report is not None
    report_rules = {rule.rule for rule in report.applied_rules}
    assert "budget_over" in report_rules
    assert ui_rules == report_rules, f"界面规则 {ui_rules} 应与报告规则 {report_rules} 一致"
