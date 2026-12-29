"""验收（用户可见文案）：清单 28 中文界面与中文报告；并覆盖 23/29 的界面侧展示。

用 Streamlit AppTest 启动真实 `app.py`（离线 mock），断言：
- 5 个中文视图导航与首屏中文文案；
- 位置页的中文图表/表格文案、mock 徽标与「指数不是人数 / 月均非实时」；
- 测算页中文参数标签、龙卷风图与来源标记；
- 报告页中文关键文案、免责声明、中文下载文件名与报告内容一致；
- 报告全文无绝对化措辞；全程无未捕获异常。
"""
from __future__ import annotations

import re

from ria.report.advice import FORBIDDEN_ABSOLUTE_WORDS
from ria.ui import flows
from tests.e2e.helpers import assert_clean, new_app, texts


def test_item28_chinese_ui_and_chinese_report():
    at = new_app().run()
    assert_clean(at, "启动")

    # ---- 首屏 / 导航 ----
    assert at.title and "餐饮开店选址与投资测算" in at.title[0].value
    assert at.sidebar.radio(key="nav_view").options == list(flows.VIEW_NAMES)
    assert at.sidebar.radio(key="nav_view").value == "对话开户"
    first_page = texts(at)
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
        assert keyword in first_page, f"首屏缺少中文文案：{keyword}"

    # ---- 位置页：查询 mock 商场店快照 → 中文文案 + 图表 ----
    at.sidebar.radio(key="nav_view").set_value("点位与位置数据").run()
    assert_clean(at, "切到位置页")
    at.button(key="loc_load_samples_btn").click().run()
    at.selectbox(key="loc_candidate_select").set_value("mock-mall-chunxi").run()
    at.button(key="loc_select_btn").click().run()
    at.button(key="loc_fetch_btn").click().run()
    assert_clean(at, "查询位置数据")
    assert at.session_state["ria_snapshot"].is_mock is True
    location_page = texts(at)
    for keyword in (
        "示例数据（mock，非实时）",
        "指数不是人数",
        "月均非实时",
        "统计月份",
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
        assert keyword in location_page, f"位置页缺少中文文案：{keyword}"
    assert len(at.get("plotly_chart")) >= 3

    # ---- 测算页：中文参数表单 + 画像规则 + 三情景/敏感性/龙卷风 + 来源标记 ----
    at.sidebar.radio(key="nav_view").set_value("测算与方案对比").run()
    at.button(key="calc_load_sample_btn").click().run()
    assert_clean(at, "快速默认方案测算")
    calc = at.session_state["ria_calc"]
    assert calc is not None and calc.total_initial_investment > 0
    # R3：日客流/客单价默认 0（不冒充用户锚点）；成本参数默认标为示例默认值（defaults_used=True）
    ui_params = at.session_state["ria_params"]
    assert ui_params.daily_customers == 0.0 and ui_params.average_order_value == 0.0
    assert ui_params.extras.get("defaults_used") is True
    assert all(
        item.source is not None and item.source.kind == "assumption"
        for item in calc.initial_investment_items + calc.monthly_cost_items
    )
    assert not any(src.kind == "user" for src in calc.sources)
    # R4：界面规则表带 calc（含 budget_over：305,000 > 300,000）
    rules_outcome = at.session_state["ria_profile_rules"]
    assert rules_outcome is not None
    assert "budget_over" in {rule.rule for rule in rules_outcome.rules}

    calc_page = texts(at)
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
        "示例数据（mock",
        "指数不是人数",
        "成本参数来源核对",
        "成本参数初始为示例默认值",
        "参数表单值（初始为示例默认值，需按实际核实）",
        "budget_over",
        "超预算",
    ):
        assert keyword in calc_page, f"测算页缺少中文文案：{keyword}"
    labels = {widget.label for widget in at.number_input}
    assert any("面积（㎡）" in label for label in labels)
    assert any("月租金（元/月）" in label for label in labels)
    assert len(at.get("plotly_chart")) >= 2

    # ---- 报告页：中文关键文案 + 免责声明 + 中文文件名 + 下载内容一致 ----
    at.sidebar.radio(key="nav_view").set_value("报告").run()
    assert_clean(at, "切到报告页")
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
        "数据来源",
        "假设",
        "最值得先核实的三件事",
        "COST_DEFAULTS_USED",
    ):
        assert keyword in report.markdown, f"报告 Markdown 缺少中文文案：{keyword}"
    assert report.meta.get("defaults_used") is True
    assert "COST_DEFAULTS_USED" in [item.code for item in report.risks]
    for word in FORBIDDEN_ABSOLUTE_WORDS:
        assert word not in report.markdown, f"报告出现绝对化措辞：{word}"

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
    ):
        assert keyword in report_page, f"报告页缺少中文文案：{keyword}"
    download_buttons = at.get("download_button")
    assert len(download_buttons) == 1
    assert download_buttons[0].label == "下载 Markdown 报告"
    assert filename in report_page
    assert_clean(at, "验收界面流程结束")

    # R3：勾选「已按实际报价核对」后，成本参数来源转为用户确认（defaults_used=False）
    at.sidebar.radio(key="nav_view").set_value("测算与方案对比").run()
    assert_clean(at, "返回测算页")
    at.checkbox(key="calc_defaults_confirmed").set_value(True).run()
    assert_clean(at, "勾选成本参数已核对")
    assert at.session_state["ria_params"].extras.get("defaults_used") is False
    checked_page = texts(at)
    assert "成本参数已核对" in checked_page
    assert "成本参数初始为示例默认值" not in checked_page
    checked_calc = at.session_state["ria_calc"]
    assert checked_calc is not None
    assert all(
        item.source is not None and item.source.kind == "user"
        for item in checked_calc.initial_investment_items
        if item.key not in {"rent_deposit", "decoration_cost"}
    )
    assert_clean(at, "核对后重新测算完成")
