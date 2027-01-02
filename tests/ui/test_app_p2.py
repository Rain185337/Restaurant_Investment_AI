"""P2 决策链路 UI 端到端（AppTest，P2-AC-8）。

覆盖：
- 测算页 P2-2 租约/加盟合同生命周期面板（免租/递增/抽成/续约/翻新 → NPV/IRR + 合同风险码）；
- 测算页 P2-1 多候选点位一键批量筛选（2–10 点 → 门禁优先排序 + 帕累托图 + 谈判筹码）；
- 版本保存与报告页 P2 透出（lifecycle_cashflow / site_ranking）；
- 版本历史页 P2-3 投后实绩回填 → 四维偏差归因/瀑布图 → 3 条后经验贝叶斯确认 → 一键转参考店写回 calc_ref_*。
"""
from __future__ import annotations

import pytest

from ria.plans.service import PlanService
from tests.ui.helpers import (
    assert_clean,
    goto_view,
    markdown_text,
    new_app,
    run_dialogue_to_plan,
    run_location_mock_mall,
    texts,
)


def test_p2_contracts_batch_ranking_and_report_ui():
    at = new_app().run()
    assert_clean(at, "启动")
    run_dialogue_to_plan(at)
    run_location_mock_mall(at)
    goto_view(at, "测算与方案对比")
    assert_clean(at, "进入测算视图")

    # 套用社区店模板（可行成本结构，演示门禁排序与谈判筹码）
    at.selectbox(key="calc_template_select").set_value("社区店").run()
    at.button(key="calc_apply_template_btn").click().run()
    assert_clean(at, "套用社区店模板")

    page0 = texts(at)
    assert "租约与加盟合同生命周期（P2-2" in page0
    assert "多候选点位一键批量筛选（P2-1" in page0 or "多候选点位一键批量筛选（P2-1；" in page0

    # ---- P2-2：启用租约 + 加盟合同（使用预填默认 36 个月/1 月免租/5% 递增）----
    at.checkbox(key="calc_lease_enabled").set_value(True).run()
    assert_clean(at, "启用租约生命周期")
    at.checkbox(key="calc_fr_enabled").set_value(True).run()
    assert_clean(at, "启用加盟合同体检")
    at.number_input(key="calc_lease_term").set_value(24.0).run()
    at.number_input(key="calc_lease_escalation_pct").set_value(6.0).run()
    at.number_input(key="calc_fr_auth_months").set_value(12.0).run()
    at.number_input(key="calc_fr_radius").set_value(200.0).run()
    assert_clean(at, "填写合同条款")

    params = at.session_state["ria_params"]
    assert params.extras["lease_contract"]["enabled"] is True
    assert params.extras["lease_contract"]["lease_term_months"] == 24
    assert params.extras["lease_contract"]["annual_escalation_rate"] == pytest.approx(0.06)
    assert params.extras["franchise_contract"]["enabled"] is True
    assert params.extras["franchise_contract"]["authorization_months"] == 12
    lc = at.session_state.get("ria_lifecycle")
    assert isinstance(lc, dict) and lc.get("enabled") is True
    assert lc["lease_term_months"] == 24
    assert "npv" in lc and "irr_annual" in lc and "lease_coverage_ratio" in lc
    page_lc = texts(at)
    assert "租约与加盟合同生命周期（P2-2）" in page_lc
    assert "生命周期真实回本 / 租期覆盖比" in page_lc
    assert "NPV / 年化 IRR" in page_lc

    # ---- P2-1：多候选点位一键批量筛选（默认勾选示例候选点）----
    batch_select = at.multiselect(key="calc_batch_select")
    assert len(batch_select.value) >= 2
    at.button(key="calc_batch_run_btn").click().run()
    assert_clean(at, "运行多候选点位批量筛选")
    ranking = at.session_state.get("ria_site_ranking")
    assert isinstance(ranking, dict) and len(ranking["ranking"]) >= 2
    assert ranking["counts"]["total"] == len(ranking["ranking"])
    assert "pareto_frontier" in ranking and "field_audit_priority" in ranking
    page_rank = texts(at)
    assert "候选点综合筛选排名（门禁优先字典序）" in page_rank
    assert "实地踩点优先级清单" in page_rank
    # 门禁优先：任何红线点位都不能排在无红线点位之前
    statuses = {c["gate_status"] for c in ranking["ranking"]}
    if "red_blocked" in statuses and len(statuses) > 1:
        first_red = min(i for i, c in enumerate(ranking["ranking"]) if c["gate_status"] == "red_blocked")
        assert all(c["gate_status"] == "red_blocked" for c in ranking["ranking"][first_red:])

    # ---- 保存并报告：P2 内容透出 ----
    at.text_input(key="calc_save_label").set_value("P2 决策升级方案").run()
    at.checkbox(key="calc_save_confirmed").set_value(True).run()
    at.button(key="calc_save_btn").click().run()
    assert_clean(at, "保存 P2 方案")
    plan_id = at.session_state["ria_plan_id"]
    versions = PlanService().list_versions(plan_id)
    assert versions
    saved = versions[-1]
    assert saved.params.extras["lease_contract"]["enabled"] is True
    assert saved.extra.get("site_ranking") is not None

    goto_view(at, "报告")
    at.selectbox(key="report_source_select").set_value(saved.version_id).run()
    at.button(key="report_build_btn").click().run()
    assert_clean(at, "生成 P2 报告")
    report = at.session_state["ria_report"]
    assert report is not None
    assert report.meta["lifecycle_cashflow"]["enabled"] is True
    assert report.meta["site_ranking"] is not None
    md = report.markdown
    for keyword in (
        "租约与加盟合同生命周期（P2-2）",
        "多候选点位综合筛选与帕累托前沿（P2-1）",
        "帕累托有效前沿",
        "实地踩点优先级与核实清单",
        "不构成投资建议",
    ):
        assert keyword in md, f"报告 Markdown 缺少：{keyword}"
    report_page = texts(at) + "\n" + markdown_text(at)
    for keyword in (
        "租约与加盟合同生命周期（P2-2）",
        "多候选点位综合筛选与帕累托前沿（P2-1）",
    ):
        assert keyword in report_page, f"报告页缺少：{keyword}"


def test_p2_history_actuals_feedback_empirical_and_reference_store_ui():
    at = new_app().run()
    assert_clean(at, "启动")
    run_dialogue_to_plan(at)
    run_location_mock_mall(at)
    goto_view(at, "测算与方案对比")
    assert_clean(at, "进入测算视图")
    calc = at.session_state["ria_calc"]
    assert calc is not None
    at.text_input(key="calc_save_label").set_value("实绩回填基线").run()
    at.checkbox(key="calc_save_confirmed").set_value(True).run()
    at.button(key="calc_save_btn").click().run()
    assert_clean(at, "保存基线版本")
    plan_id = at.session_state["ria_plan_id"]
    version = PlanService().list_versions(plan_id)[-1]

    goto_view(at, "版本历史")
    assert_clean(at, "进入版本历史")
    hist_page = texts(at)
    assert "投后实绩回填与预测复盘（P2-3）" in hist_page
    assert "录入月度实绩（P2-3）" in hist_page

    base_customers = float(version.revenue.daily_customers.base) if version.revenue else 150.0
    base_aov = float(version.revenue.average_order_value.base) if version.revenue else 18.0
    base_rev = float(calc.monthly_revenue)
    base_cost = float(calc.monthly_total_cost)
    base_profit = float(calc.monthly_net_profit)
    for idx, month_key in enumerate(("202610", "202611", "202612")):
        at.text_input(key="hist_actual_month").set_value(month_key).run()
        at.number_input(key="hist_actual_customers").set_value(round(base_customers * (0.90 + idx * 0.03), 1)).run()
        at.number_input(key="hist_actual_aov").set_value(round(base_aov * 1.01, 2)).run()
        at.number_input(key="hist_actual_revenue").set_value(round(base_rev * (0.92 + idx * 0.03), 0)).run()
        at.number_input(key="hist_actual_cost").set_value(round(base_cost * (0.97 + idx * 0.01), 0)).run()
        at.number_input(key="hist_actual_profit").set_value(round(base_profit * (0.80 + idx * 0.06), 0)).run()
        at.number_input(key="hist_actual_fixed_cost").set_value(round(float(calc.fixed_monthly_costs), 0)).run()
        at.button(key="hist_actual_record_btn").click().run()
        assert_clean(at, f"录入 {month_key} 实绩")

    svc = PlanService()
    actuals = svc.list_actuals(version_id=version.version_id)
    assert [a["month"] for a in actuals] == ["202610", "202611", "202612"]
    # 重复录入同月被拒绝（中文错误 flash）
    at.text_input(key="hist_actual_month").set_value("202612").run()
    at.button(key="hist_actual_record_btn").click().run()
    assert_clean(at, "重复录入同月实绩")
    assert len(PlanService().list_actuals(version_id=version.version_id)) == 3

    page_after = texts(at)
    assert "预测 vs 实绩与四维利润偏差归因" in page_after
    assert "已录入实绩（按月份升序）" in page_after
    assert "经验贝叶斯自校准建议（P2-3）" in page_after
    # 达到 3 条门槛 → 展示显式确认勾选框并应用
    confirm = at.checkbox(key="hist_empirical_confirm")
    assert confirm is not None
    confirm.set_value(True).run()
    assert_clean(at, "确认经验贝叶斯建议系数")
    page_confirmed = texts(at)
    assert "已按用户显式确认应用建议系数" in page_confirmed
    review_cache = at.session_state["ria_actuals_review_cache"]
    assert review_cache["latest"]["closed"] is True
    assert review_cache["empirical"]["applied"] is True

    # 一键转为真实参考店写回 calc_ref_* 控件
    at.button(key="hist_apply_ref_btn").click().run()
    assert_clean(at, "一键设为真实参考店")
    assert at.session_state.get("calc_use_ref") is True
    assert float(at.session_state.get("calc_ref_customers") or 0) > 0
    assert float(at.session_state.get("calc_ref_index") or 0) > 0
    assert at.session_state.get("ria_feedback_reference_store") is not None

    # 删除一条实绩（UI 闭环）
    at.button(key="hist_actual_delete_btn").click().run()
    assert_clean(at, "删除实绩")
    assert len(PlanService().list_actuals(version_id=version.version_id)) == 2


def test_p2_batch_screening_isolates_field_audit_per_site():
    """回归（P2 复核 Bug 6）：点位 A 录入的实地踩点消防硬伤不得污染批量筛选中的点位 B。"""
    at = new_app().run()
    assert_clean(at, "启动")
    run_dialogue_to_plan(at)
    run_location_mock_mall(at)

    # 在当前点位（商场店）录入消防不可整改硬伤 + 过路客流 5000
    site_a_id = at.session_state["ria_site"].id
    at.selectbox(key="loc_fa_prop_fire_safety").set_value("fail_blocking").run()
    at.number_input(key="loc_fa_footfall").set_value(5000.0).run()
    at.button(key="loc_fa_save_btn").click().run()
    assert_clean(at, "保存商场店实地踩点")

    # 前往测算页运行多候选点位一键批量筛选（商场店 + 社区店）
    goto_view(at, "测算与方案对比")
    assert_clean(at, "进入测算视图")
    at.button(key="calc_batch_run_btn").click().run()
    assert_clean(at, "运行批量筛选")

    screened = at.session_state.get("ria_screen_candidates") or []
    assert len(screened) >= 2
    by_id = {c["candidate_id"]: c for c in screened}
    assert site_a_id in by_id
    # 点位 A 保留其自身 snapshot.extra["field_audit"]（触发红线）
    assert "PROPERTY_COMPLIANCE_BLOCK" in [r.code for r in by_id[site_a_id]["risks"]]
    # 其他候选点（如社区店）不得被点位 A 的 field_audit 污染
    others = [c for cid, c in by_id.items() if cid != site_a_id]
    assert others
    for other in others:
        assert other["revenue"].calibration != "field_audit"
        assert "PROPERTY_COMPLIANCE_BLOCK" not in [r.code for r in other["risks"]]

