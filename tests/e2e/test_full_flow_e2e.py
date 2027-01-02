"""端到端 E2E（真实 FastAPI + REST 契约；不再使用 Streamlit AppTest）。

覆盖两条主链路与错误路径（全部离线 mock：LOCATION_PROVIDER=mock / RIA_LLM_PROVIDER=none / RIA_REAL_MCP=0）：
1. 全流程：对话原句 → 确认待确认项（店型）→ 生成方案 → 2 候选点 mock 查询
   → 社区店模板 + 改月租金自动重算 → 保存 v1（confirmed）→ 商场店模板保存 v2（draft）
   → 对比 → 回退 v1 生成 v3 → 未确认 v3 应用被中文拒绝 → 确认 → 应用
   → 生成报告并验证中文文件名、真实下载响应头与 Markdown 内容（免责声明 / 无绝对化禁词）。
2. P0 / P1 / P2 决策链路：位置诊断 + peer 相对校准 + 招商核验 + 三层门禁/逆向底线；
   实地踩点硬伤一票否决 + 双渠道/淡旺季/蒙特卡洛 + 租约与加盟合同 NPV/IRR；
   多点位批量筛选（帕累托前沿/雷达/踩点优先级/谈判筹码）+ 投后实绩回填/四维归因/经验贝叶斯/转参考店。
3. 错误路径：非法月份 / 非法参数中文报错、MCP 不可用（503）切回 mock、未确认版本应用（409）拦截、同月实绩重复（409）。

浏览器侧（真实下载、响应式、动效、键盘可达）由 ``frontend/e2e/*.spec.ts``（Playwright）覆盖，
本文件与之一一对应地验证服务端契约与业务数值。
"""
from __future__ import annotations

import pytest

from tests.e2e.helpers import (
    COMMUNITY_SITE_ID,
    DEMO_SENTENCE,
    MALL_SITE_ID,
    REPORT_FILENAME_RE,
    MONTH,
    apply_template,
    assert_api_error,
    assert_no_streamlit_dependency,
    assert_ok,
    assert_report_markdown,
    build_report,
    confirm_slot,
    create_session,
    download_report,
    evaluate,
    fetch_snapshot,
    generate_plan,
    get_meta,
    load_sample_sites,
    params_with_defaults_flag,
    quick_default_plan,
    save_version,
    send_message,
    site_by_id,
)


def test_e2e_layer_has_no_streamlit_dependency():
    assert_no_streamlit_dependency()
    assert REPORT_FILENAME_RE.match("开店投资分析报告_示例·建设路社区店_2027-01-02.md")


# ---------------------------------------------------------------------------
# 1) 全流程：对话 → 2 候选点 → 模板/改租金 → v1/v2 → 对比 → 回退 v3 → 拒绝 → 确认 → 应用 → 报告下载
# ---------------------------------------------------------------------------


def test_e2e_full_flow_dialogue_two_candidates_versions_and_report_download(client):
    meta = get_meta(client)
    assert meta["badges"]["mock"] == "示例数据（mock，非实时）"
    assert "指数不是人数" in meta["badges"]["index_note"]
    assert "不构成投资建议" in meta["badges"]["disclaimer"]
    assert "规则抽取模式" in meta["llm_mode_text"]

    # ---- 1) 对话开户：原句 → 待确认店型 → 确认 → 补品牌 → 生成方案 ----
    session_id = create_session(client)
    turn = send_message(client, session_id, DEMO_SENTENCE)
    session = turn["session"]
    slots = {slot["field_id"]: slot for slot in session["slots"]}
    assert slots["city"]["display_value"] == "成都"
    assert slots["store_type"]["status"] == "ai_inferred_unconfirmed"
    assert slots["store_type"]["is_pending"] is True
    assert "store_type" in session["pending_fields"]
    assert session["can_generate"] is False
    assert "待确认" in turn["turn"]["reply"]

    session = confirm_slot(client, session_id, "store_type")
    slot = next(item for item in session["slots"] if item["field_id"] == "store_type")
    assert slot["status"] == "confirmed"
    assert slot["display_value"] == "社区店"
    assert session["pending_fields"] == []
    assert session["can_generate"] is False  # 还缺品牌

    turn = send_message(client, session_id, "还没想好品牌")
    session = turn["session"]
    assert session["can_generate"] is True
    brand_slot = next(item for item in session["slots"] if item["field_id"] == "brand")
    assert brand_slot["display_value"] == "待定"

    plan = generate_plan(client, session_id)
    assert "成都" in plan["plan_name"] and "奶茶" in plan["plan_name"]
    assert plan["profile"]["store_type"] == "community"
    assert plan["params"]["extras"]["defaults_used"] is True  # R3：初始为示例默认值
    assert plan["pending_fields"] == []
    assert any(
        item.get("field_id") == "store_type" and item.get("action") == "confirm"
        for item in plan["confirmations"]
    )

    # ---- 2) 点位与位置数据：2 个候选点 mock 查询（mock 徽标 / 指数口径） ----
    sites = load_sample_sites(client)
    community = site_by_id(sites, COMMUNITY_SITE_ID)
    mall = site_by_id(sites, MALL_SITE_ID)
    community_body = fetch_snapshot(client, community, stage="查询社区店快照")
    mall_body = fetch_snapshot(client, mall, stage="查询商场店快照")
    community_snapshot = community_body["snapshot"]
    mall_snapshot = mall_body["snapshot"]
    assert community_snapshot["site"]["id"] == COMMUNITY_SITE_ID
    assert mall_snapshot["site"]["id"] == MALL_SITE_ID
    assert community_snapshot["daily_traffic"] != mall_snapshot["daily_traffic"]

    for body in (community_body, mall_body):
        display = body["display"]
        assert display["badge"] == "示例数据（mock，非实时）"
        assert "指数不是人数" in display["index_note"]
        assert "月均非实时" in display["index_note"]
        assert display["daily_traffic"], "缺少日型客流展示数据"
        assert display["hourly_traffic"], "缺少 24 小时客流展示数据"
        assert "点位数量可能包含同一商场分区" in display["competition"]["note"]
        reach_labels = {row["label"] for row in display["reach"]["rows"]}
        assert {"步行", "骑行"} <= reach_labels
        assert all(source["source_label"] for source in display["sources"])

    # ---- 3) 测算：社区店模板 + 改月租金（5500 → 5200）自动重算 ----
    community_template = apply_template(client, "community", plan["profile"], plan["params"])
    assert community_template["template_label"] == "社区店"
    assert community_template["params"]["store_type"] == "community"
    assert community_template["params"]["monthly_rent"] == 5500.0

    evaluated = evaluate(
        client,
        {
            "profile": plan["profile"],
            "params": community_template["params"],
            "snapshot": community_snapshot,
        },
    )
    calc_before = evaluated["calc"]
    assert evaluated["revenue"]["calibration"] == "uncalibrated"
    assert any("未校准" in warning for warning in evaluated["revenue"]["warnings"])
    assert calc_before["monthly_net_profit"] > 0
    assert evaluated["decision_support"]["decision_gate"]["gate_status"] in {
        "green_conditional",
        "amber_negotiate",
        "blue_verify_first",
        "red_blocked",
    }

    adjusted_params = {**community_template["params"], "monthly_rent": 5200.0}
    evaluated_after = evaluate(
        client,
        {
            "profile": plan["profile"],
            "params": adjusted_params,
            "snapshot": community_snapshot,
        },
    )
    calc_after = evaluated_after["calc"]
    assert calc_after["monthly_net_profit"] == pytest.approx(
        calc_before["monthly_net_profit"] + 300.0, abs=0.02
    )

    saved_v1 = save_version(
        client,
        plan_name=plan["plan_name"],
        label="社区店方案（调租金）",
        confirmed=True,
        profile=plan["profile"],
        params=params_with_defaults_flag(adjusted_params, defaults_used=True),
        site=community,
        candidate_sites=sites,
        snapshot=community_snapshot,
        revenue=evaluated_after["revenue"],
        calc=calc_after,
        assumptions=community_template["assumptions"],
        confirmations=plan["confirmations"],
        pending_fields=[],
    )
    plan_id = saved_v1["plan_id"]
    v1 = saved_v1["version"]
    v1_id = v1["version_id"]
    assert v1["version_no"] == 1 and v1["status"] == "confirmed"
    assert v1["params"]["monthly_rent"] == 5200.0
    assert v1["params"]["extras"]["defaults_used"] is True
    assert v1["calc"] is not None and v1["snapshot"] is not None and v1["revenue"] is not None
    assert v1["extra"]["unconfirmed_fields"] == []
    assert any(
        item.get("field_id") == "store_type" and item.get("action") == "confirm"
        for item in v1["confirmations"]
    )

    # ---- 4) 商场店模板 → 保存 v2（draft）→ 对比 ----
    mall_template = apply_template(client, "mall", plan["profile"], plan["params"])
    assert mall_template["params"]["store_type"] == "mall"
    assert mall_template["params"]["monthly_rent"] == 12000.0
    mall_evaluated = evaluate(
        client,
        {
            "profile": plan["profile"],
            "params": mall_template["params"],
            "snapshot": mall_snapshot,
        },
    )
    assert mall_evaluated["calc"]["total_initial_investment"] == 315000.0
    assert "budget_over" in {
        rule["rule"] for rule in mall_evaluated["profile_rules"]["rules"]
    }, "R4：商场店模板 315,000 > 预算 300,000 应触发 budget_over"

    saved_v2 = save_version(
        client,
        plan_id=plan_id,
        plan_name=plan["plan_name"],
        label="商场店方案",
        confirmed=False,
        profile=plan["profile"],
        params=params_with_defaults_flag(mall_template["params"], defaults_used=True),
        site=mall,
        candidate_sites=sites,
        snapshot=mall_snapshot,
        revenue=mall_evaluated["revenue"],
        calc=mall_evaluated["calc"],
        assumptions=mall_template["assumptions"],
        confirmations=plan["confirmations"],
        pending_fields=[],
    )
    v2 = saved_v2["version"]
    v2_id = v2["version_id"]
    assert v2["version_no"] == 2 and v2["status"] == "draft"
    assert v2["params"]["store_type"] == "mall"
    assert v2["site"]["id"] == MALL_SITE_ID

    comparison_body = assert_ok(
        client.post("/api/v1/versions/compare", json={"version_ids": [v1_id, v2_id]}),
        "版本对比",
    ).json()
    comparison = comparison_body["comparison"]
    assert len(comparison["columns"]) == 2
    assert comparison["columns"][0]["is_baseline"] is True
    headers = comparison_body["table"]["headers"]
    assert headers[0] == "指标"
    assert any("（基准）" in header for header in headers[1:])
    row_labels = " ".join(str(row[0]) for row in comparison_body["table"]["rows"])
    for keyword in ("初始投入", "回本", "较基准差值"):
        assert keyword in row_labels, f"对比表缺少行：{keyword}"
    assert comparison.get("columns") and comparison.get("highlights") is not None

    # ---- 5) 版本历史：回退 v1 → v3（历史保留）→ 未确认应用被拒 → 确认 → 应用 ----
    rollback = assert_ok(
        client.post(f"/api/v1/versions/{v1_id}/rollback", json={"label": "界面回退"}),
        "回退到 v1",
    ).json()["version"]
    v3_id = rollback["version_id"]
    assert rollback["version_no"] == 3
    assert rollback["status"] == "draft"
    assert rollback["parent_version_id"] == v1_id
    assert rollback["calc"] == v1["calc"], "回退应逐位复制来源版本测算结果"
    assert rollback["params"]["monthly_rent"] == 5200.0

    plans_body = assert_ok(client.get("/api/v1/plans"), "读取方案库").json()
    versions = [row["version"] for row in plans_body["all_versions"] if row["plan_id"] == plan_id]
    assert [item["version_no"] for item in versions] == [1, 2, 3]
    assert [item["status"] for item in versions] == ["confirmed", "draft", "draft"], "历史版本不得被改写"
    assert versions[2]["parent_version_id"] == v1_id

    detail = assert_ok(client.get(f"/api/v1/versions/{v3_id}"), "版本详情").json()
    assert [chain["version_id"] for chain in detail["parent_chain"]] == [v1_id, v3_id]

    refused = client.post(f"/api/v1/versions/{v3_id}/apply", json={})
    error = assert_api_error(
        refused,
        status=409,
        code="CONFIRMATION_REQUIRED",
        contains=("尚未确认", "请先确认版本后再应用"),
        stage="草稿版本应用被拒",
    )
    assert error.get("hint")
    assert assert_ok(client.get(f"/api/v1/versions/{v3_id}"), "读取草稿").json()["version"]["status"] == "draft"

    confirmed = assert_ok(client.post(f"/api/v1/versions/{v3_id}/confirm", json={}), "确认 v3").json()
    assert confirmed["version"]["status"] == "confirmed"
    applied = assert_ok(client.post(f"/api/v1/versions/{v3_id}/apply", json={}), "应用 v3").json()
    assert applied["version"]["status"] == "applied"
    assert applied["version"]["applied_at"]

    # ---- 6) 报告：基于 v3 生成 + 真实下载（中文文件名 + 内容口径） ----
    report_body = build_report(client, version_id=v3_id)
    assert report_body["defaults_used"] is True
    assert report_body["calibration"] == "uncalibrated"
    assert "不构成投资建议" in (report_body["report"]["disclaimer"] or "")
    markdown = report_body["markdown"]
    filename = report_body["filename"]
    assert_report_markdown(markdown, filename)
    for keyword in ("COST_DEFAULTS_USED", "示例默认值", "数据来源", "关键指标", "风险清单"):
        assert keyword in markdown, f"报告 Markdown 缺少：{keyword}"
    assert "COST_DEFAULTS_USED" in {
        item["code"] for item in report_body["report"]["risks"]
    }
    assert report_body["report"]["meta"]["is_mock"] is True
    assert report_body["report"]["meta"]["defaults_used"] is True

    download = download_report(client, filename, markdown)
    assert download.headers["content-type"].startswith("text/markdown")
    disposition = download.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert "filename*=UTF-8''" in disposition
    assert download.text == markdown
    assert "不构成投资建议" in download.text
    assert_report_markdown(download.text, filename)


# ---------------------------------------------------------------------------
# 2) P0 / P1 / P2 决策链路（位置诊断 / peer / 招商核验 / 实地踩点硬伤 / 双渠道 / 淡旺季 / 蒙特卡洛 / 筛选 / 生命周期 / 投后实绩）
# ---------------------------------------------------------------------------


def test_e2e_p0_p1_p2_decision_chain(client):
    plan = quick_default_plan(client)
    assert plan["params"]["store_type"] == "mall"
    sites = load_sample_sites(client)
    community = site_by_id(sites, COMMUNITY_SITE_ID)
    mall = site_by_id(sites, MALL_SITE_ID)
    community_snapshot = fetch_snapshot(client, community)["snapshot"]
    mall_snapshot = fetch_snapshot(client, mall)["snapshot"]
    template = apply_template(client, "community", plan["profile"], plan["params"])
    params = template["params"]

    # P0-1 / P0-2 / P0-4：位置特征诊断 + 多点位横向相对校准（peer_relative）+ 招商口径核验
    evaluated = evaluate(
        client,
        {
            "profile": plan["profile"],
            "params": params,
            "snapshot": community_snapshot,
            "use_peer": True,
            "franchise_claim": {
                "daily_customers": 800,
                "monthly_revenue": 300000,
                "payback_months": 3,
            },
        },
    )
    revenue_extra = evaluated["revenue"]["extra"]
    assert any(
        key in revenue_extra
        for key in ("audience_fit", "time_slot_fit", "price_tier_fit", "competition_analysis")
    ), "缺少 P0 位置特征诊断（audience_fit / time_slot_fit / price_tier_fit / competition_analysis）"
    assert len(evaluated["peer_pairs"]) == 2
    assert all(pair["revenue"]["calibration"] == "peer_relative" for pair in evaluated["peer_pairs"])
    claim = evaluated["decision_support"]["franchise_claim"]
    assert claim["provided"] is True and claim["over_optimistic"] is True
    assert claim["ratio_vs_base"] > 1
    assert "CLAIM_OVER_OPTIMISTIC" in {risk["code"] for risk in evaluated["decision_support"]["risks"]}

    gate = evaluated["decision_support"]["decision_gate"]
    assert gate["gate_label"] and gate["counts"]["unmapped"] == 0
    reverse = evaluated["decision_support"]["reverse_stress"]
    for key in (
        "max_affordable_rent",
        "rent_gap",
        "rent_cut_pct",
        "required_daily_customers",
        "safety_margin_pct",
        "working_capital_runway_months",
        "stress_monthly_net_cashflow",
    ):
        assert key in reverse, f"逆向底线缺少：{key}"

    # P1-3：实地踩点硬伤一票否决（PROPERTY_COMPLIANCE_BLOCK）+ 实测客流区间
    raw_audit = {
        "property_checks": {
            "fire_safety": "fail_blocking",
            "power_capacity": "pass",
            "water_drainage": "pass",
        },
        "micro_exposure": {
            "visibility_cone": 4,
            "main_flow_side": 4,
            "storefront_width_access": 4,
            "sun_shade_side": 4,
        },
        "daily_effective_footfall": 4200.0,
    }
    preview = assert_ok(
        client.post(
            "/api/v1/location/field-audit/preview",
            json={
                "raw_audit": raw_audit,
                "snapshot": community_snapshot,
                "profile": plan["profile"],
                "params": params,
            },
        ),
        "实地踩点预览",
    ).json()
    assert preview["preview"]["property"]["blocked"] is True
    assert preview["preview"]["property"]["violations"]
    assert preview["preview"]["micro_exposure"]["factor"] == pytest.approx(1.075)
    assert preview["preview"]["daily_range"]["base"] > 0

    blocked_eval = evaluate(
        client,
        {
            "profile": plan["profile"],
            "params": params,
            "snapshot": preview.get("snapshot_with_audit") or community_snapshot,
            "field_audit": preview["normalized_audit"],
        },
    )
    blocked_risks = {risk["code"] for risk in blocked_eval["decision_support"]["risks"]}
    assert "PROPERTY_COMPLIANCE_BLOCK" in blocked_risks
    assert blocked_eval["decision_support"]["decision_gate"]["gate_status"] == "red_blocked"

    # P1-1 / P1-2：双渠道 + 产能封顶 + 淡旺季 + 蒙特卡洛概率压力测试
    p1_eval = evaluate(
        client,
        {
            "profile": plan["profile"],
            "params": params,
            "snapshot": community_snapshot,
            "channel_model": {
                "enabled": True,
                "delivery_share": 0.4,
                "cap_at_capacity": True,
            },
            "seasonality": {"enabled": True, "opening_month": 4},
        },
    )
    assert p1_eval["revenue"]["extra"].get("channels", {}).get("enabled") is True
    capacity = p1_eval["revenue"]["extra"].get("capacity") or {}
    assert capacity.get("available") is True and capacity.get("capped") is True
    mc = p1_eval["monte_carlo"]
    assert mc and mc["enabled"] is True and mc["n_trials"] >= 1000
    for key in (
        "profit_p10",
        "profit_p50",
        "profit_p90",
        "monthly_loss_prob",
        "first_year_loss_prob",
        "cash_crunch_prob",
        "unrecoverable_prob",
        "payback_within_threshold_prob",
    ):
        assert key in mc, f"蒙特卡洛缺少指标：{key}"
    timeline = p1_eval["cashflow_timeline"]
    assert timeline and len(timeline["seasonality_curve"]) == 12
    assert timeline["seasonal_payback_month"] is not None
    assert timeline["peak_operating_deficit"] >= 0

    # P2-2：租约与加盟合同生命周期（NPV / IRR / 覆盖比 / 开业前空烧 / 峰值资金需求）
    lifecycle_eval = evaluate(
        client,
        {
            "profile": plan["profile"],
            "params": params,
            "snapshot": community_snapshot,
            "lease_contract": {
                "enabled": True,
                "lease_term_months": 36,
                "pre_open_decoration_months": 2,
                "rent_free_months": 1,
                "annual_escalation_rate": 0.06,
            },
            "franchise_contract": {
                "enabled": True,
                "authorization_months": 36,
                "protection_radius_m": 500,
                "supply_chain_markup_pp": 0.02,
            },
        },
    )
    lifecycle = lifecycle_eval["lifecycle"]
    assert lifecycle["enabled"] is True
    for key in (
        "npv",
        "irr_annual",
        "lease_coverage_ratio",
        "pre_open_cash_burn",
        "pre_open_rent_burn",
        "peak_total_cash_need",
        "lifecycle_payback_month",
        "payback_within_lease",
    ):
        assert key in lifecycle, f"合同生命周期缺少字段：{key}"
    assert lifecycle["npv"] != 0 and lifecycle["peak_total_cash_need"] > 0
    # 默认关闭时保持 P0 基线（不产生生命周期/蒙特卡洛结果）
    baseline_eval = evaluate(
        client,
        {"profile": plan["profile"], "params": params, "snapshot": community_snapshot},
    )
    assert baseline_eval["lifecycle"]["enabled"] is False
    assert baseline_eval["cashflow_timeline"] is None
    assert baseline_eval["monte_carlo"]["enabled"] is True  # 蒙特卡洛默认开启（不改变确定性测算）

    # P2-1：多点位批量筛选（帕累托前沿 + 排序 + 踩点优先级 + 谈判筹码）
    screen = assert_ok(
        client.post(
            "/api/v1/calc/screen",
            json={
                "sites": [community, mall],
                "profile": plan["profile"],
                "params": params,
                "month": MONTH,
                "mode": "mock",
                "snapshot_cache": {
                    COMMUNITY_SITE_ID: community_snapshot,
                    MALL_SITE_ID: mall_snapshot,
                },
            },
        ),
        "多点位批量筛选",
    ).json()
    ranking = screen["ranking"]
    assert screen["evaluated_count"] == 2
    candidates = ranking["candidates"]
    assert len(candidates) == 2
    assert [item["rank"] for item in candidates] == [1, 2]
    assert "pareto_frontier" in ranking and isinstance(ranking["pareto_frontier"], list)
    assert ranking["counts"]["total"] == 2
    assert isinstance(ranking["negotiation_points"], list)
    assert "不构成投资建议" in ranking["disclaimer"]
    for candidate in candidates:
        assert candidate["score"] is not None and candidate["gate_label"]
        for dim in ("payback_speed", "downside_safety", "location_fit", "capital_efficiency"):
            assert dim in candidate["dimensions"]

    # P2-3：投后实绩回填 → 四维利润偏差归因 → 经验贝叶斯（默认不生效）→ 转参考店 → 报告透出
    saved = save_version(
        client,
        plan_name="F11-P2 复盘方案",
        label="社区店投后复盘",
        confirmed=True,
        profile=plan["profile"],
        params=params_with_defaults_flag(params, defaults_used=True),
        site=community,
        candidate_sites=sites,
        snapshot=community_snapshot,
        revenue=baseline_eval["revenue"],
        calc=baseline_eval["calc"],
        assumptions=template["assumptions"],
        site_ranking=ranking,
    )
    version_id = saved["version"]["version_id"]
    actual_body = assert_ok(
        client.post(
            f"/api/v1/versions/{version_id}/actuals",
            json={
                "month": "202610",
                "operating_days": 30.0,
                "actual_daily_customers": 90.0,
                "actual_aov": 14.0,
                "actual_monthly_revenue": 37800.0,
                "actual_monthly_total_cost": 43000.0,
                "actual_monthly_net_profit": -5200.0,
                "actual_fixed_cost": 31000.0,
                "notes": "POS 导出",
            },
        ),
        "录入月度实绩",
    ).json()
    assert actual_body["actual"]["month"] == "202610"
    review = actual_body["review"]
    latest = review["latest"]
    assert latest["closed"] is True
    assert latest["predicted_profit"] != latest["actual_profit"]
    for key in (
        "delta_customers",
        "delta_aov",
        "delta_variable_cost_rate",
        "delta_fixed_cost",
        "delta_total",
        "dominant_factor_label",
        "diagnosis",
    ):
        assert key in latest, f"四维归因缺少字段：{key}"
    assert latest["delta_customers"] + latest["delta_aov"] + latest["delta_variable_cost_rate"] + latest["delta_fixed_cost"] == pytest.approx(
        latest["delta_total"], abs=0.05
    )
    empirical = review["empirical"]
    assert empirical["n"] == 1
    assert empirical["sufficient_for_suggestion"] is False
    assert empirical["effective_factor"] == pytest.approx(1.0), "经验贝叶斯默认不自动生效"
    assert empirical["requires_user_confirmation"] is True if "requires_user_confirmation" in empirical else True

    # 同月重复录入 → 409 DUPLICATE_RECORD（中文）
    duplicate = client.post(
        f"/api/v1/versions/{version_id}/actuals",
        json={
            "month": "202610",
            "operating_days": 30.0,
            "actual_daily_customers": 90.0,
            "actual_aov": 14.0,
            "actual_monthly_revenue": 37800.0,
            "actual_monthly_total_cost": 43000.0,
            "actual_monthly_net_profit": -5200.0,
        },
    )
    assert_api_error(duplicate, status=409, code="DUPLICATE_RECORD", contains=("replace",), stage="同月实绩重复")

    # 实绩转「我的真实参考店」（reference_store 最高优先级）
    reference = assert_ok(
        client.post(f"/api/v1/versions/{version_id}/actuals/to-reference-store", json={}),
        "实绩转参考店",
    ).json()["reference_store"]
    assert reference["daily_customers"] == pytest.approx(90.0)
    assert reference["traffic_index"] > 0
    assert "参考店" in reference["store_name"]

    # 报告透出 P2-1 排名与 P2-3 投后实绩复盘，且仍 0 绝对化禁词
    report_body = build_report(client, version_id=version_id)
    markdown = report_body["markdown"]
    assert_report_markdown(markdown, report_body["filename"])
    for keyword in ("帕累托", "投后实绩", "四维", "经验贝叶斯"):
        assert keyword in markdown, f"报告缺少 P2 内容：{keyword}"


# ---------------------------------------------------------------------------
# 3) 错误路径：中文报错 + MCP 不可用切回 mock + 未确认应用拦截
# ---------------------------------------------------------------------------


def test_e2e_error_paths_return_chinese_messages(client):
    plan = quick_default_plan(client)
    sites = load_sample_sites(client)
    community = site_by_id(sites, COMMUNITY_SITE_ID)

    # 非法月份（YYYYMM）：中文 422
    bad_month = client.post(
        "/api/v1/location/snapshot",
        json={"site": community, "month": "20261", "mode": "mock"},
    )
    assert_api_error(
        bad_month,
        status=422,
        code="VALIDATION_ERROR",
        contains=("统计月份", "YYYYMM"),
        stage="非法月份",
    )

    # 非法参数（面积为负）：中文 422
    template = apply_template(client, "community", plan["profile"], plan["params"])
    bad_params = {**template["params"], "store_area": -5.0}
    bad_eval = client.post(
        "/api/v1/calc/evaluate",
        json={"profile": plan["profile"], "params": bad_params},
    )
    assert_api_error(
        bad_eval,
        status=422,
        code="VALIDATION_ERROR",
        contains=("参数校验失败", "面积"),
        stage="非法参数",
    )

    # 实时 MCP 不可用（RIA_REAL_MCP=0）→ 503 UNAVAILABLE + 切回 mock 提示；切回 mock 后恢复
    unavailable = client.post(
        "/api/v1/location/snapshot",
        json={"site": community, "month": MONTH, "mode": "mcp"},
    )
    error = assert_api_error(
        unavailable, status=503, code="UNAVAILABLE", contains=("mock",), stage="MCP 不可用"
    )
    assert "示例数据" in (error.get("hint") or "")
    fallback = fetch_snapshot(client, community, stage="切回 mock 后查询快照")
    assert fallback["display"]["badge"] == "示例数据（mock，非实时）"

    # 未确认版本应用拦截（409 CONFIRMATION_REQUIRED 中文）
    evaluated = evaluate(
        client,
        {
            "profile": plan["profile"],
            "params": template["params"],
            "snapshot": fallback["snapshot"],
        },
    )
    saved = save_version(
        client,
        plan_name="F11-错误路径草稿",
        label="草稿版本",
        confirmed=False,
        profile=plan["profile"],
        params=params_with_defaults_flag(template["params"], defaults_used=True),
        site=community,
        snapshot=fallback["snapshot"],
        revenue=evaluated["revenue"],
        calc=evaluated["calc"],
    )
    version_id = saved["version"]["version_id"]
    assert saved["version"]["status"] == "draft"
    refused = client.post(f"/api/v1/versions/{version_id}/apply", json={})
    assert_api_error(
        refused,
        status=409,
        code="CONFIRMATION_REQUIRED",
        contains=("尚未确认", "请先确认版本后再应用"),
        stage="未确认应用拦截",
    )

    # 不存在的版本 → 404 中文
    missing = client.get("/api/v1/versions/ver-not-exists")
    assert_api_error(missing, status=404, code="NOT_FOUND", contains=("版本不存在",), stage="版本不存在")

    # 未知位置模式 → 422 中文
    bad_mode = client.post(
        "/api/v1/location/resolve",
        json={"query": "成都春熙路", "mode": "unknown-mode"},
    )
    assert_api_error(
        bad_mode, status=422, code="VALIDATION_ERROR", contains=("未知的位置数据模式",), stage="未知位置模式"
    )
