"""P1 决策链路 UI 端到端（AppTest，P1-AC-8）。

覆盖：
- views_location 实地踩点回填表单（物业/曝光/过路客流）→ 保存到快照 → 测算使用 field_audit 校准；
- views_calc 双渠道开关（平台佣金仅外卖营收）/ 产能封顶 / 淡旺季季节系数 → 展示概率分布图与关键分位；
- 版本保存与报告页透出（蒙特卡洛 / 双渠道 / 实地踩点 / 淡旺季现金流）。
"""
from __future__ import annotations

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


def test_p1_field_audit_channels_seasonality_mc_ui_and_report():
    at = new_app().run()
    assert_clean(at, "启动")

    run_dialogue_to_plan(at)
    run_location_mock_mall(at)
    assert_clean(at, "查询示例点位")

    # ---- P1-3：实地踩点回填（物业通过 + 微观曝光 4 分 + 过路客流 4200 人/日） ----
    loc_page = texts(at)
    assert "实地踩点回填（可选：物业红线 / 微观曝光 / 实测客流）" in loc_page
    assert "物业硬件核查" in loc_page
    for key in ("fire_safety", "exhaust_and_env", "power_capacity", "water_drainage"):
        at.selectbox(key=f"loc_fa_prop_{key}").set_value("pass").run()
        assert_clean(at, f"设置物业项 {key}")
    for key in ("visibility_cone", "main_flow_side", "storefront_width_access", "sun_shade_side"):
        at.number_input(key=f"loc_fa_micro_{key}").set_value(4.0).run()
        assert_clean(at, f"设置微观曝光 {key}")
    at.selectbox(key="loc_fa_mode").set_value("footfall_funnel").run()
    at.number_input(key="loc_fa_footfall").set_value(4200.0).run()
    assert_clean(at, "填写过路客流")
    at.button(key="loc_fa_save_btn").click().run()
    assert_clean(at, "保存实地踩点回填")

    raw = at.session_state["ria_field_audit"]
    assert raw is not None and raw["daily_effective_footfall"] == 4200.0
    assert raw["property_checks"]["fire_safety"] == "pass"
    assert raw["micro_exposure"]["visibility_cone"] == 4.0
    snapshot = at.session_state["ria_snapshot"]
    assert snapshot.extra["field_audit"]["daily_effective_footfall"] == 4200.0
    preview_page = texts(at)
    assert "实地客流校准（field_audit）" in preview_page
    assert "微观曝光评分" in preview_page

    # 物业硬伤一票否决预览：切到不可整改 → 保存 → 预览提示红线
    at.selectbox(key="loc_fa_prop_fire_safety").set_value("fail_blocking").run()
    at.button(key="loc_fa_save_btn").click().run()
    assert_clean(at, "保存物业硬伤")
    blocked_page = texts(at)
    assert "不可整改硬伤（一票否决）" in blocked_page or "PROPERTY_COMPLIANCE_BLOCK" in blocked_page
    # 改回通过并保存，继续后续测算
    at.selectbox(key="loc_fa_prop_fire_safety").set_value("pass").run()
    at.button(key="loc_fa_save_btn").click().run()
    assert_clean(at, "恢复物业通过")

    # ---- 测算页：field_audit 校准生效 ----
    goto_view(at, "测算与方案对比")
    assert_clean(at, "进入测算视图")
    est0 = at.session_state["ria_revenue"]
    assert est0 is not None
    assert est0.calibration == "field_audit"
    assert est0.extra["field_audit"]["provided"] is True
    calc_page = texts(at)
    assert "产能与双渠道 / 实地踩点诊断（P1）" in calc_page
    assert "实地客流校准（field_audit）" in calc_page
    assert "门店日产能上限（Q_max）" in calc_page

    # ---- P1-1：启用双渠道（外卖占比 40%）+ 淡旺季（11 月开业） ----
    at.checkbox(key="calc_channel_enabled").set_value(True).run()
    assert_clean(at, "启用双渠道")
    est_ch = at.session_state["ria_revenue"]
    assert est_ch.extra["channels"]["enabled"] is True
    params = at.session_state["ria_params"]
    assert params.extras["channel_model"]["enabled"] is True
    assert params.extras["channel_model"]["bike_reach_factor"] > 0
    page_ch = texts(at)
    assert "双渠道拆分（堂食 + 外卖）" in page_ch
    assert "双渠道营收 / 履约成本口径" in page_ch
    calc = at.session_state["ria_calc"]
    assert calc is not None
    comm = calc.monthly_item("platform_commission")
    assert comm is not None and comm.amount > 0
    assert "仅外卖渠道" in comm.note
    pkg = calc.monthly_item("monthly_packaging")
    assert pkg is not None and "外卖" in pkg.note

    at.checkbox(key="calc_season_enabled").set_value(True).run()
    at.number_input(key="calc_opening_month").set_value(11.0).run()
    assert_clean(at, "启用淡旺季")
    params2 = at.session_state["ria_params"]
    assert params2.extras["seasonality"] == {"enabled": True, "opening_month": 11}
    page_p1 = texts(at)
    assert "概率压力测试与淡旺季现金流（P1）" in page_p1
    assert "蒙特卡洛模拟（2000 次" in page_p1
    assert "淡旺季 + 爬坡期现金流" in page_p1
    assert "现金流谷底" in page_p1
    mc = at.session_state.get("ria_monte_carlo")
    assert isinstance(mc, dict) and mc["n_trials"] == 2000
    for key in ("profit_p10", "profit_p50", "profit_p90", "first_year_loss_prob", "cash_crunch_prob"):
        assert key in mc
    tl = at.session_state.get("ria_cashflow_timeline")
    assert isinstance(tl, dict) and tl["opening_month"] == 11
    assert "seasonal_payback_month" in tl

    # ---- 保存并确认版本 → 报告页透出 P1 内容 ----
    at.text_input(key="calc_save_label").set_value("P1 决策升级方案").run()
    at.checkbox(key="calc_save_confirmed").set_value(True).run()
    at.button(key="calc_save_btn").click().run()
    assert_clean(at, "保存 P1 方案")
    plan_id = at.session_state["ria_plan_id"]
    versions = PlanService().list_versions(plan_id)
    assert versions and versions[-1].params is not None
    saved_params = versions[-1].params
    assert saved_params.extras["channel_model"]["enabled"] is True
    assert saved_params.extras["field_audit"]["daily_effective_footfall"] == 4200.0
    assert saved_params.extras["seasonality"]["opening_month"] == 11
    assert versions[-1].snapshot is not None
    assert versions[-1].snapshot.extra["field_audit"]["daily_effective_footfall"] == 4200.0

    goto_view(at, "报告")
    at.selectbox(key="report_source_select").set_value(versions[-1].version_id).run()
    at.button(key="report_build_btn").click().run()
    assert_clean(at, "生成 P1 报告")
    report = at.session_state["ria_report"]
    assert report is not None
    assert report.meta["monte_carlo"]["n_trials"] == 2000
    assert report.meta["channel_summary"]["enabled"] is True
    assert report.meta["field_audit"]["provided"] is True
    assert report.meta["cashflow_timeline"]["opening_month"] == 11
    assert report.meta["decision_gate"]["counts"]["unmapped"] == 0
    md = report.markdown
    for keyword in (
        "概率压力测试（蒙特卡洛 2,000 次模拟）",
        "双渠道营收与成本联动（P1-1）",
        "实地踩点回填（P1-3）",
        "淡旺季与爬坡期现金流（P1-1）",
        "不是真实发生概率",
        "不构成投资建议",
    ):
        assert keyword in md, f"报告 Markdown 缺少：{keyword}"
    report_page = texts(at) + "\n" + markdown_text(at)
    for keyword in (
        "概率压力测试（蒙特卡洛）",
        "双渠道营收与成本联动（P1-1）",
        "实地踩点回填（P1-3）",
        "淡旺季与爬坡期现金流（P1-1）",
    ):
        assert keyword in report_page, f"报告页缺少：{keyword}"


def test_p1_switching_site_clears_field_audit_from_params():
    """回归（P1 复核 Bug 3）：A 点保存的实地踩点一票否决不得通过 ria_params 污染 B 点。"""
    at = new_app().run()
    assert_clean(at, "启动")
    run_dialogue_to_plan(at)
    run_location_mock_mall(at)

    # 在点位 A（商场店）录入不可整改消防硬伤 + 过路客流 5000
    at.selectbox(key="loc_fa_prop_fire_safety").set_value("fail_blocking").run()
    at.number_input(key="loc_fa_footfall").set_value(5000.0).run()
    at.button(key="loc_fa_save_btn").click().run()
    assert_clean(at, "保存 A 点实地踩点")
    assert at.session_state["ria_params"].extras.get("field_audit") is not None

    # 切换到点位 B（社区店）并重新查询快照
    cands = at.session_state["ria_candidates"]
    site_b = [s for s in cands if s.id != at.session_state["ria_site"].id][0]
    at.selectbox(key="loc_candidate_select").set_value(site_b.id).run()
    at.button(key="loc_select_btn").click().run()
    assert_clean(at, "切换到 B 点")
    # 切换候选点即应清除 ria_field_audit 与 ria_params.extras["field_audit"]
    assert at.session_state.get("ria_field_audit") is None
    assert "field_audit" not in (at.session_state["ria_params"].extras or {})

    at.button(key="loc_fetch_btn").click().run()
    assert_clean(at, "查询 B 点快照")
    assert "field_audit" not in (at.session_state["ria_snapshot"].extra or {})
    assert "field_audit" not in (at.session_state["ria_params"].extras or {})

    # 进入测算页验证 B 点未被 A 点污染
    goto_view(at, "测算与方案对比")
    assert_clean(at, "进入 B 点测算页")
    est_b = at.session_state["ria_revenue"]
    assert est_b is not None
    assert est_b.calibration != "field_audit"
    assert "PROPERTY_COMPLIANCE_BLOCK" not in texts(at)
