"""P0 决策链路 UI 透出（AppTest）：位置特征诊断 / 多点位相对校准 / 三层门禁 / 逆向底线 / 招商口径核验。"""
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


def test_p0_ui_peer_calibration_claim_gate_and_report():
    at = new_app().run()
    assert_clean(at, "启动")

    run_dialogue_to_plan(at)
    run_location_mock_mall(at)
    goto_view(at, "测算与方案对比")
    assert_clean(at, "进入测算视图")

    calc_page = texts(at)
    # P0-2/P0-3 位置特征诊断
    assert "位置特征诊断（P0 决策链路）" in calc_page
    assert "客群-品类匹配度" in calc_page
    assert "餐饮价格带匹配" in calc_page
    assert "竞争供需与集聚阶段" in calc_page
    # P0-4 门禁 + 逆向底线
    assert "决策门禁与逆向底线（P0-4）" in calc_page
    assert "三层决策门禁" in calc_page
    assert "逆向底线与安全边际" in calc_page
    assert "最高可承受月租金" in calc_page
    assert "目标回本所需最低日客流" in calc_page
    assert "低谷期现金存活月数" in calc_page

    # 默认单点仍是未校准（D1/AC-3 防呆底线不变）
    est0 = at.session_state["ria_revenue"]
    assert est0 is not None and est0.calibration == "uncalibrated"

    # P0-1：启用多点位横向相对校准（estimate_batch → peer_relative）
    at.checkbox(key="calc_use_peer").set_value(True).run()
    assert_clean(at, "启用多点位横向相对校准")
    est1 = at.session_state["ria_revenue"]
    assert est1 is not None and est1.calibration == "peer_relative"
    page_peer = texts(at)
    assert "多点位横向对比" in page_peer
    assert "peer_relative" in page_peer
    for keyword in ("相对热度", "日客流区间", "月营收区间"):
        assert keyword in page_peer

    # P0-4：招商宣称核验输入（月营收 15 万 / 回本 6 个月 → 明显偏乐观）
    at.number_input(key="calc_claim_monthly").set_value(150000.0).run()
    at.number_input(key="calc_claim_payback").set_value(6.0).run()
    assert_clean(at, "填写招商宣称口径")
    params = at.session_state["ria_params"]
    assert params.extras.get("franchise_claim") == {
        "monthly_revenue": 150000.0,
        "payback_months": 6.0,
        "source_note": "界面输入（品牌方招商宣称口径）",
    }
    page_claim = texts(at)
    assert "招商口径核验（照妖镜）" in page_claim
    assert "明显偏乐观" in page_claim

    # 保存并确认版本 → 报告
    at.text_input(key="calc_save_label").set_value("P0 决策升级方案").run()
    at.checkbox(key="calc_save_confirmed").set_value(True).run()
    at.button(key="calc_save_btn").click().run()
    assert_clean(at, "保存 P0 方案")
    plan_id = at.session_state["ria_plan_id"]
    versions = PlanService().list_versions(plan_id)
    assert versions and versions[-1].params is not None
    assert versions[-1].params.extras.get("franchise_claim", {}).get("monthly_revenue") == 150000.0

    goto_view(at, "报告")
    at.selectbox(key="report_source_select").set_value(versions[-1].version_id).run()
    at.button(key="report_build_btn").click().run()
    assert_clean(at, "生成 P0 报告")
    report = at.session_state["ria_report"]
    assert report is not None
    gate = report.meta.get("decision_gate") or {}
    assert gate.get("gate_status") in {
        "red_blocked", "amber_negotiate", "blue_verify_first", "green_conditional"
    }
    assert gate.get("counts", {}).get("unmapped") == 0
    rs = report.meta.get("reverse_stress") or {}
    assert rs.get("target_payback_months") == 24.0  # 保守画像阈值
    assert "required_daily_customers" in rs and "max_affordable_rent" in rs
    claim = report.meta.get("franchise_claim") or {}
    assert claim.get("provided") is True and claim.get("over_optimistic") is True

    md = report.markdown
    for keyword in (
        "决策门禁（三层）",
        "逆向底线与安全边际",
        "最高可承受月租金",
        "目标回本所需最低日客流",
        "低谷期现金存活月数",
        "招商口径核验",
        "CLAIM_OVER_OPTIMISTIC",
    ):
        assert keyword in md, f"报告 Markdown 缺少：{keyword}"

    report_page = texts(at) + "\n" + markdown_text(at)
    for keyword in ("决策门禁（三层）", "逆向底线与安全边际", "招商口径核验"):
        assert keyword in report_page, f"报告页缺少：{keyword}"
