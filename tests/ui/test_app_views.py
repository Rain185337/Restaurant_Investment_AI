"""AppTest：应用启动、中文导航与 5 视图关键文案。"""
from __future__ import annotations

from ria.ui import flows
from tests.ui.helpers import (
    assert_clean,
    button_labels,
    goto_view,
    new_app,
    run_location_mock_mall,
    texts,
)


def test_app_starts_with_chinese_navigation_and_key_copy():
    at = new_app().run()
    assert_clean(at, "首次启动")

    assert at.title and "餐饮开店选址与投资测算" in at.title[0].value
    assert at.sidebar.radio(key="nav_view").options == list(flows.VIEW_NAMES)
    assert at.sidebar.radio(key="nav_view").value == "对话开户"

    page = texts(at)
    for keyword in (
        "对话开户",
        "点位与位置数据",
        "测算与方案对比",
        "报告",
        "版本历史",
        "不构成投资建议",
        "示例数据",
        "指数不是人数",
        "规则抽取模式",
    ):
        assert keyword in page, f"首屏缺少中文关键文案：{keyword}"

    labels = button_labels(at)
    assert labels["dialogue_send"] == "发送"
    assert labels["dialogue_generate_plan"] == "生成方案"


def test_all_five_views_render_without_exception_and_chinese_headers():
    at = new_app().run()
    assert_clean(at, "启动")

    # 点位与位置数据
    goto_view(at, "点位与位置数据")
    page = texts(at)
    assert "点位与位置数据" in page
    assert "示例数据（mock" in page
    assert "指数不是人数" in page
    assert "解析候选点位" in page
    assert "查询位置数据" in page
    assert "loc_resolve_btn" in button_labels(at)

    # 测算与方案对比（未生成方案 → 引导）
    goto_view(at, "测算与方案对比")
    page = texts(at)
    assert "测算与方案对比" in page
    assert "请先在「对话开户」完成信息确认" in page
    labels = button_labels(at)
    assert "calc_load_sample_btn" in labels
    assert "calc_goto_dialogue_btn" in labels

    # 报告（无测算/版本 → 引导）
    goto_view(at, "报告")
    page = texts(at)
    assert "报告" in page
    assert "不构成投资建议" in page
    assert "report_build_btn" in button_labels(at)

    # 版本历史（无方案 → 引导）
    goto_view(at, "版本历史")
    page = texts(at)
    assert "版本历史" in page
    assert "暂无已保存方案" in page
    assert "hist_save_btn" in button_labels(at)


def test_location_view_mock_snapshot_renders_customer_traffic_competition_reach():
    at = new_app().run()
    assert_clean(at, "启动")
    run_location_mock_mall(at)

    snapshot = at.session_state["ria_snapshot"]
    assert snapshot.is_mock is True
    assert snapshot.month == "202609"

    page = texts(at)
    for keyword in (
        "示例数据（mock，非实时）",
        "指数不是人数",
        "月均非实时",
        "统计月份",
        "202609",
        "客群画像",
        "年龄分布",
        "性别分布",
        "消费水平",
        "餐饮消费水平",
        "餐饮偏好",
        "TGI",
        "日型客流",
        "小时客流",
        "竞争供给",
        "可达圈覆盖",
        "数据来源",
        "工作日",
        "周末",
        "节假日",
        "步行",
        "点位数量可能包含同一商场分区",
    ):
        assert keyword in page, f"位置数据视图缺少中文文案：{keyword}"

    # 图表：客群分布 + 日型 + 小时
    assert len(at.get("plotly_chart")) >= 3
    assert at.session_state["ria_loc_error"] == ""
    assert not at.error


def test_calc_view_placeholder_quick_default_renders_all_sections():
    at = new_app().run()
    goto_view(at, "测算与方案对比")
    at.button(key="calc_load_sample_btn").click().run()
    assert_clean(at, "快速默认方案")
    # R3：快速默认方案的日客流/客单价默认为 0（不冒充用户锚点）；填写后再测算
    assert at.session_state["ria_params"].average_order_value == 0.0
    assert at.session_state["ria_params"].daily_customers == 0.0
    assert at.session_state["ria_calc"] is None
    at.number_input(key="param_daily_customers").set_value(150.0).run()
    at.number_input(key="param_average_order_value").set_value(18.0).run()
    assert_clean(at, "手动填写日客流/客单价")

    calc = at.session_state["ria_calc"]
    assert calc is not None
    assert calc.total_initial_investment > 0

    page = texts(at)
    assert "成本参数来源核对" in page
    assert "成本参数初始为示例默认值" in page
    assert at.session_state["ria_params"].extras["defaults_used"] is True
    for keyword in (
        "场景模板（商场店 / 社区店）",
        "参数表单（分组）",
        "基础信息",
        "一次性投入",
        "月度经营",
        "经营节奏",
        "情景参数",
        "画像规则适配",
        "测算结果",
        "关键指标",
        "初始投入明细",
        "月度损益",
        "三情景",
        "多因素敏感性",
        "龙卷风图",
        "静态回本",
        "累计回本",
        "保本日客流",
        "预算评估",
        "来源标记",
        "保存为新版本",
        "多方案对比",
    ):
        assert keyword in page, f"测算视图缺少中文文案：{keyword}"

    # 参数控件中文标签
    labels = {w.label for w in at.number_input}
    assert any("面积（㎡）" in label for label in labels)
    assert any("月租金（元/月）" in label for label in labels)
    assert len(at.get("plotly_chart")) >= 2, "应有三情景与龙卷风图"
