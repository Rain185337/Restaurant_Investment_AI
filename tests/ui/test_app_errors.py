"""AppTest：错误路径与中文提示（非法参数、非法月份、MCP 不可用切换示例、未确认应用被拒）。"""
from __future__ import annotations

from ria.plans.service import PlanService
from ria.ui import flows
from tests.ui.helpers import (
    assert_clean,
    fill_manual_traffic,
    goto_view,
    new_app,
    run_location_mock_mall,
    texts,
)


def test_calc_invalid_area_shows_chinese_error_and_recovers():
    at = new_app().run()
    goto_view(at, "测算与方案对比")
    at.button(key="calc_load_sample_btn").click().run()
    assert_clean(at, "载入示例方案")
    # R3：默认日客流/客单价为 0，未接入快照时需手动填写后才可测算
    assert at.session_state["ria_calc"] is None
    assert any("客单价必须大于 0" in e.value for e in at.error)
    fill_manual_traffic(at)
    assert at.session_state["ria_calc"] is not None

    at.number_input(key="param_store_area").set_value(0.0).run()
    assert_clean(at, "设置非法面积")
    assert any("参数校验失败" in e.value and "面积必须大于 0" in e.value for e in at.error)
    assert at.session_state["ria_calc"] is None

    at.number_input(key="param_store_area").set_value(40.0).run()
    assert_clean(at, "修正面积")
    assert not at.error
    assert at.session_state["ria_calc"] is not None


def test_calc_invalid_aov_and_material_ratio_show_chinese_errors():
    at = new_app().run()
    goto_view(at, "测算与方案对比")
    at.button(key="calc_load_sample_btn").click().run()
    assert_clean(at, "载入示例方案")

    # 无快照且默认客单价为 0 → 中文校验错误（R3：不再用示例 18 元冒充锚点）
    assert any("客单价必须大于 0" in e.value for e in at.error)
    assert at.session_state["ria_calc"] is None
    assert "未手工填写日客流 / 客单价" in texts(at)

    fill_manual_traffic(at)
    assert at.session_state["ria_calc"] is not None

    # 手动把客单价改回 0 → 中文校验错误
    at.number_input(key="param_average_order_value").set_value(0.0).run()
    assert_clean(at, "客单价 0")
    assert any("客单价必须大于 0" in e.value for e in at.error)
    assert at.session_state["ria_calc"] is None

    at.number_input(key="param_average_order_value").set_value(18.0).run()
    assert_clean(at, "恢复客单价")
    assert at.session_state["ria_calc"] is not None

    # 食材成本率 0 → 中文校验错误
    at.number_input(key="param_material_cost_ratio").set_value(0.0).run()
    assert_clean(at, "食材率 0")
    assert any("食材成本率必须在 (0, 1] 区间内" in e.value for e in at.error)
    assert at.session_state["ria_calc"] is None


def test_location_invalid_month_shows_chinese_error_then_recover():
    at = new_app().run()
    goto_view(at, "点位与位置数据")
    at.button(key="loc_load_samples_btn").click().run()
    assert_clean(at, "载入示例候选点")

    at.text_input(key="loc_month").set_value("202613").run()
    at.button(key="loc_fetch_btn").click().run()
    assert_clean(at, "非法月份查询")
    assert any("统计月份" in e.value and "YYYYMM" in e.value for e in at.error)
    assert at.session_state.get("ria_snapshot") is None
    # 出现中文重试 / 切换示例数据路径
    labels = {b.key: b.label for b in at.button}
    assert labels.get("loc_retry_btn") == "重试"
    assert "切换为示例数据（mock）并重试" == labels.get("loc_switch_mock_btn")

    at.text_input(key="loc_month").set_value("202609").run()
    at.button(key="loc_fetch_btn").click().run()
    assert_clean(at, "修正月份后查询")
    assert not at.error
    assert at.session_state["ria_snapshot"] is not None


def test_location_mcp_failure_shows_chinese_error_and_switches_to_mock():
    at = new_app().run()
    goto_view(at, "点位与位置数据")
    at.button(key="loc_load_samples_btn").click().run()
    assert_clean(at, "载入示例候选点")

    at.selectbox(key="loc_mode_select").set_value(flows.MCP_MODE_LABEL).run()
    at.button(key="loc_fetch_btn").click().run()
    assert_clean(at, "MCP 不可用查询")
    assert at.error, "MCP 不可用应显示中文错误提示"
    error_text = "\n".join(e.value for e in at.error)
    assert "位置数据查询失败" in error_text
    assert "MCP" in error_text
    assert at.session_state.get("ria_snapshot") is None

    at.button(key="loc_switch_mock_btn").click().run()
    assert_clean(at, "切换示例数据并重试")
    assert at.selectbox(key="loc_mode_select").value == flows.MOCK_MODE_LABEL
    assert not at.error
    assert at.session_state["ria_snapshot"] is not None
    assert at.session_state["ria_snapshot"].is_mock is True
    assert "已切换为示例数据（mock，离线）并重试成功" in texts(at)


def test_unconfirmed_version_apply_rejected_with_chinese_message():
    at = new_app().run()
    goto_view(at, "测算与方案对比")
    at.button(key="calc_load_sample_btn").click().run()
    assert_clean(at, "载入示例方案")
    fill_manual_traffic(at)
    assert at.session_state["ria_calc"] is not None
    # 默认不勾选「保存时即确认」→ 草稿版本
    at.button(key="calc_save_btn").click().run()
    assert_clean(at, "保存草稿版本")
    assert not at.error

    goto_view(at, "版本历史")
    labels = {b.key: b.label for b in at.button}
    assert labels.get("hist_apply_btn") == "确认后应用该版本"
    at.button(key="hist_apply_btn").click().run()
    assert_clean(at, "应用草稿版本被拒")
    assert any(
        "应用被拒绝" in e.value and "尚未确认" in e.value and "请先确认版本后再应用" in e.value
        for e in at.error
    )
    svc = PlanService()
    plans = svc.list_plans()
    assert len(plans) == 1
    versions = svc.list_versions(plans[0]["plan_id"])
    assert len(versions) == 1 and versions[0].status == "draft"


def test_compare_with_one_version_shows_chinese_error():
    at = new_app().run()
    goto_view(at, "测算与方案对比")
    at.button(key="calc_load_sample_btn").click().run()
    assert_clean(at, "载入示例方案")
    fill_manual_traffic(at)
    assert at.session_state["ria_calc"] is not None
    at.button(key="calc_save_btn").click().run()
    assert_clean(at, "保存 1 个版本")
    assert not at.error

    at.button(key="calc_compare_btn").click().run()
    assert_clean(at, "单版本对比")
    assert any("请选择 2–3 个版本进行对比" in e.value for e in at.error)
    assert at.session_state.get("ria_compare_result") is None


def test_calc_view_template_without_snapshot_still_computes():
    # 无位置快照时：用户已手工填写的日客流/客单价在套用模板后保留，不因模板 0 值卡死
    at = new_app().run()
    goto_view(at, "测算与方案对比")
    at.button(key="calc_load_sample_btn").click().run()
    assert_clean(at, "载入示例方案")
    fill_manual_traffic(at)
    assert at.session_state["ria_calc"] is not None
    at.selectbox(key="calc_template_select").set_value("社区店").run()
    at.button(key="calc_apply_template_btn").click().run()
    assert_clean(at, "无快照套用模板")
    assert not at.error
    params = at.session_state["ria_params"]
    assert params.daily_customers == 150.0 and params.average_order_value == 18.0
    calc = at.session_state["ria_calc"]
    assert calc is not None and calc.total_initial_investment > 0
    page = texts(at)
    assert "已套用「社区店」模板参数" in page
    assert "尚未查询点位快照" in page
    # 套用模板后回到示例默认值（未核对）
    assert params.extras["defaults_used"] is True
    assert at.session_state["calc_defaults_confirmed"] is False
