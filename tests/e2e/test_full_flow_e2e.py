"""端到端（Streamlit AppTest）：对话 → 确认 → 两候选点查询 → 套用模板/调参 → 测算
→ 保存版本 → 对比 → 回退/确认/应用 → 生成报告。

断言：
- 中文关键文案（「不构成投资建议」「示例数据」「指数不是人数」「非实时」等）；
- 两个候选点位均能查询到 mock 快照且 is_mock=True；
- 调整参数（月租金）后打开重新计算，净利随之变化；
- 版本保存 / 对比 / 回退生成新版本（历史保留）/ 确认后应用；
- 报告 Markdown、下载文件名与中文文案；
- 全程无未捕获异常。

边界：`st.download_button` 在 AppTest 中无法读取真实下载文件内容，这里断言 session_state
中写入的下载内容与报告 markdown 一致（T7 另有 `tests/ui` 覆盖下载载荷纯函数）。
"""
from __future__ import annotations

import re

import pytest

from ria.plans.service import PlanService
from ria.ui import flows
from tests.e2e.helpers import assert_clean, new_app, texts


def test_e2e_demo_flow_two_candidates_adjust_compare_rollback_report():
    at = new_app().run()
    assert_clean(at, "启动")
    first_screen = texts(at)
    for keyword in ("对话开户", "不构成投资建议", "示例数据", "指数不是人数", "规则抽取模式"):
        assert keyword in first_screen, f"首屏缺少中文文案：{keyword}"

    # ------------------------------------------------------------------
    # 1) 对话：演示原句 → 待确认项（店型）→ 确认 → 补品牌 → 生成方案
    # ------------------------------------------------------------------
    at.text_input(key="dialogue_input").set_value(flows.DEMO_SENTENCE).run()
    assert_clean(at, "填入演示原句")
    at.button(key="dialogue_send").click().run()
    assert_clean(at, "发送演示原句")

    state = at.session_state["ria_state"]
    assert "store_type" in state.pending_confirmations()
    assert "store_type" not in state.confirmed_payload()["fields"]

    at.button(key="confirm_store_type").click().run()
    assert_clean(at, "确认待确认项（店型）")
    assert at.session_state["ria_state"].confirmed_payload()["fields"]["store_type"] == "community"

    at.text_input(key="dialogue_input").set_value("还没想好品牌").run()
    at.button(key="dialogue_send").click().run()
    assert_clean(at, "回答品牌")
    at.button(key="dialogue_generate_plan").click().run()
    assert_clean(at, "生成方案")
    assert at.session_state["ria_generated"] is True
    plan_id = at.session_state["ria_plan_id"]
    assert plan_id

    # ------------------------------------------------------------------
    # 2) 点位与位置数据：载入两候选点 → 分别查询社区店 / 商场店 mock 快照
    # ------------------------------------------------------------------
    at.sidebar.radio(key="nav_view").set_value("点位与位置数据").run()
    assert_clean(at, "切到点位与位置数据")
    at.button(key="loc_load_samples_btn").click().run()
    assert_clean(at, "载入内置示例候选点")

    candidates = list(at.session_state["ria_candidates"])
    assert len(candidates) == 2
    assert {site.id for site in candidates} == {"mock-mall-chunxi", "mock-community-jianshe"}
    assert all(site.is_mock for site in candidates)
    assert "候选点位（2 个）" in texts(at)

    at.selectbox(key="loc_candidate_select").set_value("mock-community-jianshe").run()
    at.button(key="loc_select_btn").click().run()
    at.button(key="loc_fetch_btn").click().run()
    assert_clean(at, "查询社区店快照")
    community_snapshot = at.session_state["ria_snapshot"]
    assert community_snapshot.site.id == "mock-community-jianshe"
    assert community_snapshot.is_mock is True
    location_page = texts(at)
    for keyword in ("示例数据（mock，非实时）", "指数不是人数", "月均非实时", "客群画像", "日型客流", "竞争供给", "可达圈覆盖"):
        assert keyword in location_page, f"位置页缺少文案：{keyword}"

    at.selectbox(key="loc_candidate_select").set_value("mock-mall-chunxi").run()
    assert_clean(at, "选择商场店候选点")
    at.button(key="loc_select_btn").click().run()
    at.button(key="loc_fetch_btn").click().run()
    assert_clean(at, "查询商场店快照")
    mall_snapshot = at.session_state["ria_snapshot"]
    assert mall_snapshot.site.id == "mock-mall-chunxi"
    assert mall_snapshot.is_mock is True
    assert mall_snapshot.daily_traffic != community_snapshot.daily_traffic

    # 回到社区店候选点（v1 用社区店模板；mock 数据下可见正回本）
    at.selectbox(key="loc_candidate_select").set_value("mock-community-jianshe").run()
    at.button(key="loc_select_btn").click().run()
    at.button(key="loc_fetch_btn").click().run()
    assert_clean(at, "切回社区店快照")
    assert at.session_state["ria_snapshot"].site.id == "mock-community-jianshe"

    # ------------------------------------------------------------------
    # 3) 测算：套用社区店模板 → 调整月租金 → 自动重算
    # ------------------------------------------------------------------
    at.sidebar.radio(key="nav_view").set_value("测算与方案对比").run()
    assert_clean(at, "切到测算与方案对比")
    at.selectbox(key="calc_template_select").set_value("社区店").run()
    at.button(key="calc_apply_template_btn").click().run()
    assert_clean(at, "套用社区店模板")
    assert at.session_state["ria_params"].store_type == "community"
    assert at.session_state["ria_params"].monthly_rent == 5500.0
    est = at.session_state["ria_revenue"]
    assert est is not None and est.calibration == "uncalibrated"
    assert any("未校准" in w for w in est.warnings)
    calc_before = at.session_state["ria_calc"]
    assert calc_before is not None and calc_before.monthly_net_profit > 0

    # 调整参数（月租金 5500 → 5200）→ 重新计算后净利上升 300 元/月
    at.number_input(key="param_monthly_rent").set_value(5200.0).run()
    assert_clean(at, "调整月租金")
    assert at.session_state["ria_params"].monthly_rent == 5200.0
    calc_after = at.session_state["ria_calc"]
    assert calc_after is not None
    assert calc_after.monthly_net_profit == pytest.approx(
        calc_before.monthly_net_profit + 300.0, abs=0.02
    )

    calc_page = texts(at)
    for keyword in (
        "未校准",
        "示例数据（mock",
        "指数不是人数",
        "相对热度",
        "竞争修正",
        "可达修正",
        "画像规则适配",
        "三情景",
        "多因素敏感性",
        "龙卷风图",
        "静态回本",
        "累计回本",
        "保本日客流",
        "来源标记",
    ):
        assert keyword in calc_page, f"测算页缺少文案：{keyword}"

    # 保存 v1（社区店，保存时确认）
    at.text_input(key="calc_save_label").set_value("社区店方案（调租金）").run()
    at.checkbox(key="calc_save_confirmed").set_value(True).run()
    at.button(key="calc_save_btn").click().run()
    assert_clean(at, "保存 v1")

    svc = PlanService()
    versions = svc.list_versions(plan_id)
    assert len(versions) == 1
    v1 = versions[0]
    assert v1.version_no == 1 and v1.status == "confirmed"
    assert v1.params.monthly_rent == 5200.0
    assert v1.params.extras.get("defaults_used") is True  # R3：未勾选核对 → 默认值标记随版本落库
    assert v1.calc is not None and v1.snapshot is not None and v1.revenue is not None
    assert v1.extra["unconfirmed_fields"] == []
    assert any(c.field_id == "store_type" and c.action == "confirm" for c in v1.confirmations)

    # ------------------------------------------------------------------
    # 4) 切到商场店候选点 + 商场店模板 → 保存 v2（草稿）→ 对比
    # ------------------------------------------------------------------
    at.sidebar.radio(key="nav_view").set_value("点位与位置数据").run()
    at.selectbox(key="loc_candidate_select").set_value("mock-mall-chunxi").run()
    at.button(key="loc_select_btn").click().run()
    at.button(key="loc_fetch_btn").click().run()
    assert_clean(at, "切到商场店快照")

    at.sidebar.radio(key="nav_view").set_value("测算与方案对比").run()
    at.selectbox(key="calc_template_select").set_value("商场店").run()
    at.button(key="calc_apply_template_btn").click().run()
    assert_clean(at, "套用商场店模板")
    assert at.session_state["ria_params"].store_type == "mall"
    assert at.session_state["ria_params"].monthly_rent == 12000.0
    assert at.session_state["ria_snapshot"].site.id == "mock-mall-chunxi"
    # R4：商场店模板初始投入 315,000 > 预算 300,000 → 界面规则表含 budget_over
    mall_rules = at.session_state["ria_profile_rules"]
    assert mall_rules is not None
    assert "budget_over" in {rule.rule for rule in mall_rules.rules}

    at.text_input(key="calc_save_label").set_value("商场店方案").run()
    at.checkbox(key="calc_save_confirmed").set_value(False).run()
    at.button(key="calc_save_btn").click().run()
    assert_clean(at, "保存 v2")
    versions = svc.list_versions(plan_id)
    assert len(versions) == 2
    v2 = versions[1]
    assert v2.status == "draft" and v2.params.store_type == "mall"

    selected = list(at.multiselect(key="calc_compare_select").value)
    if len(selected) != 2:
        at.multiselect(key="calc_compare_select").set_value(
            [v1.version_id, v2.version_id]
        ).run()
    at.button(key="calc_compare_btn").click().run()
    assert_clean(at, "生成对比")
    comparison = at.session_state["ria_compare_result"]
    assert comparison is not None and len(comparison.columns) == 2
    compare_text = texts(at)
    for keyword in ("对比结果", "（基准）", "初始投入", "月营收区间", "回本周期", "关键风险", "较基准差值", "不构成投资建议"):
        assert keyword in compare_text, f"对比区缺少文案：{keyword}"

    # ------------------------------------------------------------------
    # 5) 版本历史：回退到 v1 生成 v3（历史保留）→ 确认 → 应用
    # ------------------------------------------------------------------
    at.sidebar.radio(key="nav_view").set_value("版本历史").run()
    assert_clean(at, "切到版本历史")
    at.selectbox(key="hist_version_select").set_value(v1.version_id).run()
    at.button(key="hist_rollback_btn").click().run()
    assert_clean(at, "回退到 v1")
    versions = svc.list_versions(plan_id)
    assert len(versions) == 3
    v3 = versions[2]
    assert v3.version_no == 3
    assert v3.parent_version_id == v1.version_id
    assert v3.status == "draft"
    assert v3.calc is not None and v3.revenue is not None
    assert v3.calc.to_dict() == v1.calc.to_dict()
    # 历史版本保持不变
    assert svc.get_version(v1.version_id).status == "confirmed"
    assert svc.get_version(v2.version_id).status == "draft"
    history_page = texts(at)
    assert "历史版本全部保留" in history_page
    assert "父子链" in history_page
    assert "确认审计" in history_page

    # v3 仍为草稿：应用被中文拒绝 → 确认 → 应用成功
    at.button(key="hist_apply_btn").click().run()
    assert_clean(at, "草稿版本应用被拒")
    assert any("尚未确认" in e.value and "请先确认版本后再应用" in e.value for e in at.error)
    assert svc.get_version(v3.version_id).status == "draft"

    at.button(key="hist_confirm_btn").click().run()
    assert_clean(at, "确认 v3")
    assert svc.get_version(v3.version_id).status == "confirmed"
    at.button(key="hist_apply_btn").click().run()
    assert_clean(at, "应用 v3")
    applied = svc.get_version(v3.version_id)
    assert applied.status == "applied" and applied.applied_at
    actions = [item.action for item in svc.list_confirmations(v3.version_id)]
    assert "confirm" in actions and "apply" in actions

    # ------------------------------------------------------------------
    # 6) 报告：基于 v3 生成 → 中文关键文案 / 下载文件名 / 无未捕获异常
    # ------------------------------------------------------------------
    at.sidebar.radio(key="nav_view").set_value("报告").run()
    assert_clean(at, "切到报告")
    at.selectbox(key="report_source_select").set_value(v3.version_id).run()
    at.button(key="report_build_btn").click().run()
    assert_clean(at, "生成报告")
    assert not at.error

    report = at.session_state["ria_report"]
    assert report is not None and report.markdown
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
        "COST_DEFAULTS_USED",
    ):
        assert keyword in report.markdown, f"报告 Markdown 缺少文案：{keyword}"
    assert report.meta.get("is_mock") is True
    assert report.meta.get("defaults_used") is True  # R3：v3 回退自未核对的 v1
    assert "COST_DEFAULTS_USED" in [item.code for item in report.risks]
    assert report.risks and all(r.severity in ("high", "medium", "low") for r in report.risks)
    assert report.verification_checklist and report.sources and report.assumptions

    filename = at.session_state["ria_download_filename"]
    assert re.match(r"^开店投资分析报告_.+_\d{4}-\d{2}-\d{2}\.md$", filename), filename
    download_markdown = at.session_state["ria_download_markdown"]
    assert download_markdown == report.markdown
    assert "不构成投资建议" in download_markdown

    report_page = texts(at)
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

    download_buttons = at.get("download_button")
    assert len(download_buttons) == 1
    assert download_buttons[0].label == "下载 Markdown 报告"
    assert_clean(at, "端到端流程结束")
