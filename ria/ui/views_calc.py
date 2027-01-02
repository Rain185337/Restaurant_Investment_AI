"""视图 3：测算与方案对比（分组参数表单 → 位置营收 → 画像规则 → 测算 → 保存 → 对比）。"""
from __future__ import annotations

from typing import Any, Optional

import streamlit as st

from ria.calc import compute, cost_item_spec, make_legacy_params
from ria.contracts import (
    COST_PARAM_GROUPS,
    COST_PARAM_LABELS,
    CostParams,
    CalcResult,
    ProfileRuleOutcome,
    RevenueEstimate,
    RiaValidationError,
    SiteSnapshot,
    SiteSpec,
    UserProfile,
    snapshot_traffic_index,
)
from ria.ui import charts, display, flows, sections, widgets

_VIEW = flows.VIEW_NAMES[2]


# ---------------------------------------------------------------------------
# 回调
# ---------------------------------------------------------------------------

def _current_confirmations() -> list[Any]:
    """保存版本时取对话状态当前确认审计（state.confirmations）。"""
    state = st.session_state.get("ria_state")
    confirmations = list(getattr(state, "confirmations", None) or [])
    if confirmations:
        return confirmations
    return list(st.session_state.get("ria_confirmations") or [])




def _cb_load_sample() -> None:
    plan = flows.quick_default_plan()
    st.session_state["ria_profile"] = plan["profile"]
    st.session_state["ria_params"] = plan["params"]
    st.session_state["ria_assumptions"] = plan["assumptions"]
    st.session_state["ria_sites_confirmed"] = plan["sites"]
    st.session_state["ria_confirmations"] = plan["confirmations"]
    st.session_state["ria_pending_fields"] = plan["pending_fields"]
    st.session_state["ria_plan_name"] = plan["plan_name"]
    st.session_state["ria_plan_id"] = None
    st.session_state["ria_generated"] = True
    st.session_state["ria_template_label"] = ""
    st.session_state["ria_template_detail"] = None
    st.session_state["ria_template_assumptions"] = []
    st.session_state["calc_defaults_confirmed"] = False
    widgets.init_param_widgets(plan["params"], overwrite=True)
    widgets.init_reference_widgets(plan["profile"])
    for key in ("ria_revenue", "ria_calc", "ria_profile_rules", "ria_report", "ria_compare_result"):
        st.session_state[key] = None
    widgets.push_flash("info", "已载入示例默认方案（商场店基线参数，可在下方继续编辑）。")


def _cb_apply_template() -> None:
    options = flows.template_options()
    label = str(st.session_state.get("calc_template_select") or "")
    store_type = options.get(label)
    if not store_type:
        widgets.push_flash("error", f"未知的场景模板：{label!r}")
        return
    profile = st.session_state.get("ria_profile") or UserProfile()
    previous = st.session_state.get("ria_params")
    try:
        params, assumptions, detail = flows.apply_template_params(store_type, profile)
    except RiaValidationError as exc:
        widgets.push_flash("error", f"套用模板失败：{exc}")
        return
    # 模板不提供日客流/客单价（留给位置营收或用户）；若当前已有值则沿用，避免被清零
    if isinstance(previous, CostParams):
        if float(params.daily_customers or 0.0) <= 0 and float(previous.daily_customers or 0.0) > 0:
            params.daily_customers = float(previous.daily_customers)
        if float(params.average_order_value or 0.0) <= 0 and float(previous.average_order_value or 0.0) > 0:
            params.average_order_value = float(previous.average_order_value)
    st.session_state["ria_params"] = params
    st.session_state["ria_template_label"] = label
    st.session_state["ria_template_detail"] = detail
    st.session_state["ria_template_assumptions"] = assumptions
    st.session_state["calc_defaults_confirmed"] = False
    widgets.init_param_widgets(params, overwrite=True)
    for key in ("ria_revenue", "ria_calc", "ria_profile_rules", "ria_report"):
        st.session_state[key] = None
    widgets.push_flash(
        "success",
        f"已套用「{label}」模板参数（来自 config/scenarios.yaml，示例假设，可继续编辑）。",
    )


def _dedupe_sites(sites: list[SiteSpec]) -> list[SiteSpec]:
    out: list[SiteSpec] = []
    seen: set[str] = set()
    for site in sites:
        if not isinstance(site, SiteSpec) or site.id in seen:
            continue
        seen.add(site.id)
        out.append(site)
    return out


def _cb_save_version() -> None:
    calc = st.session_state.get("ria_calc")
    if not isinstance(calc, CalcResult):
        widgets.push_flash("error", "当前没有可保存的测算结果：请先解决参数校验错误并完成测算。")
        return
    profile = st.session_state.get("ria_profile")
    params = st.session_state.get("ria_params")
    site = st.session_state.get("ria_site")
    candidates = _dedupe_sites(
        list(st.session_state.get("ria_saved_sites") or [])
        + list(st.session_state.get("ria_candidates") or [])
        + list(st.session_state.get("ria_sites_confirmed") or [])
    )
    label = str(st.session_state.get("calc_save_label") or "").strip()
    if not label:
        site_name = site.name if isinstance(site, SiteSpec) else "未选点"
        label = f"{site_name}·新版本"
    confirmed = bool(st.session_state.get("calc_save_confirmed"))
    try:
        svc = flows.plan_service()
        plan_id, version = flows.save_version_from_state(
            svc,
            plan_id=st.session_state.get("ria_plan_id"),
            plan_name=st.session_state.get("ria_plan_name") or "未命名开店方案",
            label=label,
            profile=profile,
            params=params,
            site=site,
            candidate_sites=candidates,
            snapshot=st.session_state.get("ria_snapshot"),
            revenue=st.session_state.get("ria_revenue"),
            calc=calc,
            assumptions=(st.session_state.get("ria_assumptions") or [])
            + (st.session_state.get("ria_template_assumptions") or []),
            confirmations=_current_confirmations(),
            confirmed=confirmed,
            pending_fields=st.session_state.get("ria_pending_fields") or [],
            notes="由「测算与方案对比」保存",
        )
    except Exception as exc:
        widgets.push_flash("error", f"保存版本失败：{exc}")
        return
    st.session_state["ria_plan_id"] = plan_id
    st.session_state["ria_last_version_id"] = version.version_id
    st.session_state["ria_hist_plan_id"] = plan_id
    next_no = max(1, version.version_no + 1)
    site_name = site.name if isinstance(site, SiteSpec) else "未选点"
    st.session_state["calc_save_label"] = f"{site_name}·第{next_no}版"
    try:
        recent = [v.version_id for v in svc.list_versions(plan_id)][-3:]
        if recent:
            st.session_state["calc_compare_select"] = recent
    except Exception:
        pass
    widgets.push_flash(
        "success",
        f"已保存版本 v{version.version_no}（{version.display_name}，状态："
        f"{display.version_status_label(version.status)}）；可在「版本历史」中确认 / 应用 / 回退 / 对比。",
    )


def _cb_compare() -> None:
    selected = list(st.session_state.get("calc_compare_select") or [])
    try:
        svc = flows.plan_service()
        result = flows.compare_versions(svc, selected)
    except RiaValidationError as exc:
        widgets.push_flash("error", f"对比失败：{exc}")
        return
    except Exception as exc:
        widgets.push_flash("error", f"对比失败：{exc}")
        return
    st.session_state["ria_compare_result"] = result
    widgets.push_flash("success", f"已生成对比结果（{len(result.columns)} 个版本）。")


# ---------------------------------------------------------------------------
# 参数表单
# ---------------------------------------------------------------------------


def _field_help(field: str) -> Optional[str]:
    spec = cost_item_spec(field) or {}
    note = str(spec.get("note") or "").strip()
    parts: list[str] = []
    rng = spec.get("range")
    if isinstance(rng, dict) and "low" in rng and "high" in rng:
        parts.append(
            f"参考区间：{rng.get('low')} ~ {rng.get('high')}（行业经验示例，需按当地实际报价核实）"
        )
    if note:
        parts.append(note)
    return "；".join(parts) or None


def _render_field(field: str) -> None:
    key = f"param_{field}"
    label = COST_PARAM_LABELS.get(field, field)
    help_text = _field_help(field)
    kwargs: dict[str, Any] = {}
    if help_text:
        kwargs["help"] = help_text
    if field == "brand_name":
        widgets.text_input(label, key, default="", **kwargs)
    elif field == "store_type":
        widgets.selectbox(label, key, widgets.STORE_TYPE_OPTIONS, default="未指定", **kwargs)
    elif field == "ramp_curve":
        widgets.text_input(label + "（逗号分隔，可留空）", key, default="", **kwargs)
    elif field == "depreciable_asset_keys":
        widgets.multiselect(
            label,
            key,
            widgets.DEPRECIABLE_KEY_OPTIONS,
            default=[],
            format_func=lambda k: widgets.DEPRECIABLE_KEY_LABELS.get(k, k),
            **kwargs,
        )
    elif field in widgets.INT_PARAM_FIELDS:
        widgets.number_input(label, key, default=0, min_value=0, step=1, format="%d", **kwargs)
    elif field in widgets.RATIO_PARAM_FIELDS:
        widgets.number_input(
            label, key, default=0.0, min_value=0.0, max_value=1.0, step=0.01, format="%.4f", **kwargs
        )
    elif field in widgets.DELTA_PARAM_FIELDS:
        widgets.number_input(
            label, key, default=0.0, min_value=-1.0, max_value=1.0, step=0.01, format="%.4f", **kwargs
        )
    elif field in widgets.MULTIPLIER_PARAM_FIELDS:
        widgets.number_input(
            label, key, default=1.0, min_value=0.0, step=0.05, format="%.2f", **kwargs
        )
    elif field == "budget":
        widgets.number_input(
            label, key, default=0.0, min_value=0.0, step=1000.0, format="%.0f", **kwargs
        )
        st.caption("预算填 0 表示未设置预算。")
    elif field == "operating_days_per_month":
        widgets.number_input(
            label, key, default=30.0, min_value=0.0, max_value=31.0, step=1.0, format="%.1f", **kwargs
        )
    elif field in ("store_area", "daily_customers"):
        widgets.number_input(
            label, key, default=0.0, min_value=0.0, step=1.0, format="%.2f", **kwargs
        )
        if field in ("daily_customers",):
            st.caption("接入位置营收区间后，以营收区间的中位为准。")
    elif field == "average_order_value":
        widgets.number_input(
            label, key, default=0.0, min_value=0.0, step=0.5, format="%.2f", **kwargs
        )
    else:
        widgets.number_input(
            label, key, default=0.0, min_value=0.0, step=100.0, format="%.2f", **kwargs
        )


def _render_param_form(base_params: CostParams) -> None:
    st.subheader("参数表单（分组）")
    st.caption(
        "默认值来自 ria.calc.param_defaults() / make_legacy_params()；参考区间来自 config/cost_defaults.yaml"
        "（行业经验示例，非权威统计，需按当地实际报价核实）。"
    )
    widgets.init_param_widgets(base_params, overwrite=False)
    for group, fields in COST_PARAM_GROUPS.items():
        if group == "扩展":
            continue
        with st.expander(f"{group}（{len(fields)} 项）", expanded=(group == "基础信息")):
            cols = st.columns(3)
            idx = 0
            for field in fields:
                if field == "extras":
                    continue
                with cols[idx % 3]:
                    _render_field(field)
                idx += 1


# ---------------------------------------------------------------------------
# 营收 / 测算结果渲染
# ---------------------------------------------------------------------------


def _render_revenue(est: RevenueEstimate) -> None:
    st.markdown(
        f"**校准方式**：{display.calibration_label(est.calibration)} ｜ "
        f"**数据性质**：{display.mock_badge(est.is_mock)}"
    )
    if est.calibration_note:
        st.caption(est.calibration_note)
    rows = [
        (
            "日客流区间",
            display.range_text(est.daily_customers, "people"),
            display.source_label(est.daily_customers.source),
        ),
        (
            "客单价区间",
            display.range_text(est.average_order_value, "money"),
            display.source_label(est.average_order_value.source),
        ),
        (
            "月营收区间",
            display.range_text(est.monthly_revenue, "money"),
            display.source_label(est.monthly_revenue.source),
        ),
    ]
    st.markdown(display.markdown_table(["营收指标", "区间", "来源"], rows))

    adj_rows: list[list[str]] = []
    for label, rv in (
        ("相对热度（relative_heat）", est.relative_heat),
        ("竞争修正", est.competition_adjustment),
        ("可达修正", est.reach_adjustment),
        ("捕获率（每单位指数对应进店客流）", est.capture_rate),
    ):
        if rv is None:
            adj_rows.append([label, "—", "—"])
        else:
            adj_rows.append(
                [label, display.range_text(rv, "number"), display.source_label(rv.source)]
            )
    st.markdown("**修正系数**")
    st.markdown(display.markdown_table(["修正项", "区间", "来源"], adj_rows))

    # P0 位置特征诊断（客群匹配 / 时段对齐 / 价格带 / 竞争供需 / 同品牌蚕食）
    extra = est.extra if isinstance(est.extra, dict) else {}
    diag_rows: list[list[str]] = []
    af = extra.get("audience_fit")
    if isinstance(af, dict) and af.get("status") == "ok":
        diag_rows.append([
            "客群-品类匹配度",
            f"得分 {af.get('score')} ｜ 温和系数 {af.get('factor')} ｜ "
            + ("已计入日客流" if af.get("applied") else "仅诊断提示（未乘入日客流）"),
            "客群匹配模型假设（config/category_profiles.yaml）",
        ])
    ts = extra.get("time_slot_fit")
    if isinstance(ts, dict):
        if ts.get("status") == "ok":
            diag_rows.append([
                "时段-业态对齐",
                f"对齐率 {ts.get('alignment_ratio')}（覆盖率 {float(ts.get('coverage') or 0):.0%}；等级 {ts.get('mismatch_level')}）",
                "时段对齐模型假设（config/category_profiles.yaml）",
            ])
        elif ts.get("status") == "insufficient_hours":
            diag_rows.append([
                "时段-业态对齐",
                "小时采样不足（不误报时段错配；建议补充早/午/晚代表时段采样）",
                "时段对齐模型假设（config/category_profiles.yaml）",
            ])
    pf = extra.get("price_tier_fit")
    if isinstance(pf, dict) and pf.get("expected_dining_spend") is not None:
        diag_rows.append([
            "餐饮价格带匹配",
            f"商圈餐饮期望消费 {pf.get('expected_dining_spend')} 元 ｜ 客单价锚点 {pf.get('anchor_aov')} 元 ｜ "
            f"80% 累积上限约 {pf.get('p80_upper_bound')} 元 ｜ "
            + ("存在错配嫌疑" if pf.get("mismatch") else "未见明显错配"),
            "价格带错配诊断（dining_consumption_level 价格区间桶）",
        ])
    ca = extra.get("competition_analysis")
    if isinstance(ca, dict) and ca.get("effective_load") is not None:
        diag_rows.append([
            "竞争供需与集聚阶段",
            f"供需分母 demand_support={ca.get('demand_support')} ｜ 有效竞争负荷 {ca.get('effective_load')} ｜ "
            f"集聚阶段 {ca.get('agglomeration_stage')}（{ca.get('agglomeration_label') or ''}）",
            "供需分母竞争模型假设（P0-3）",
        ])
    sc = extra.get("self_cannibalization")
    if isinstance(sc, dict) and sc.get("status") == "checked" and (
        int(sc.get("count_500") or 0) > 0 or int(sc.get("count_1000") or 0) > 0
    ):
        diag_rows.append([
            "同品牌近距蚕食",
            f"500 米内 {int(sc.get('count_500') or 0)} 家 ｜ 1000 米内 {int(sc.get('count_1000') or 0)} 家同品牌门店",
            "同品牌蚕食扫描（competition.items 品牌匹配）",
        ])
    if diag_rows:
        st.markdown("**位置特征诊断（P0 决策链路）**")
        st.markdown(display.markdown_table(["诊断项", "结果", "来源"], diag_rows))
        st.caption("诊断结果为模型假设（指数/分布为相对画像、非实时、不是人数），需实地核实。")

    if est.warnings:
        st.markdown("**营收预估提示（warnings）**")
        st.markdown("\n".join(f"- {warning}" for warning in est.warnings))
    if est.assumptions:
        st.markdown("**营收预估假设（assumptions）**")
        st.markdown(
            "\n".join(
                f"- {item.text}（来源：{display.source_label(item.source)}）"
                for item in est.assumptions
            )
        )
    if est.sources:
        with st.expander("营收预估数据来源", expanded=False):
            st.markdown("\n".join(f"- {display.source_label(src)}" for src in est.sources))


def _budget_text(calc: CalcResult) -> str:
    if calc.budget_status == "within":
        return f"预算内（预算 {display.fmt_money(calc.budget)}，剩余 {display.fmt_money(calc.budget_remaining)}）"
    if calc.budget_status == "over":
        return f"超出预算 {display.fmt_money(calc.budget_exceeded)}（预算 {display.fmt_money(calc.budget)}）"
    return "未设置预算"


def _render_calc(calc: CalcResult, est: Optional[RevenueEstimate]) -> None:
    st.subheader("测算结果（每次参数变动自动重算）")

    range_lines: list[str] = []
    if calc.monthly_revenue_range is not None:
        range_lines.append(
            f"- 月营收区间：{display.range_with_source(calc.monthly_revenue_range)}"
        )
    if calc.monthly_net_profit_range is not None:
        range_lines.append(
            f"- 月净利区间：{display.range_with_source(calc.monthly_net_profit_range)}"
        )
    if calc.payback_months_range is not None:
        range_lines.append(
            f"- 回本周期区间：{display.range_with_source(calc.payback_months_range)}"
        )
    if range_lines:
        st.markdown("**区间结果（低 / 中 / 高）**\n" + "\n".join(range_lines))

    revenue_src = (
        display.source_kind_tag(est.monthly_revenue.source)
        if est is not None and est.monthly_revenue.source is not None
        else "用户输入（日客流 × 客单价）"
    )
    be_text = "—"
    if calc.break_even_daily_customers is not None:
        be_text = display.fmt_people(calc.break_even_daily_customers)
        if calc.break_even_daily_customers_rounded is not None:
            be_text += f"（约 {calc.break_even_daily_customers_rounded} 人/日）"
    metric_rows = [
        ["初始投入", display.fmt_money(calc.total_initial_investment), "用户输入（表单参数）+ 模型假设（口径）"],
        ["月营收（中性，稳态）", display.fmt_money(calc.monthly_revenue), revenue_src],
        ["月总成本（中性）", display.fmt_money(calc.monthly_total_cost), "模型假设（确定性测算口径）"],
        ["月净利（中性）", display.fmt_money(calc.monthly_net_profit), "模型假设（确定性测算口径）"],
        ["净利率", display.fmt_percent(calc.profit_margin), "模型假设（确定性测算口径）"],
        ["静态回本", display.fmt_months(calc.payback_months), "模型假设（确定性测算口径）"],
        ["累计回本（含爬坡）", display.fmt_months(calc.cumulative_payback_month), "模型假设（确定性测算口径）"],
        ["保本日客流", be_text, "模型假设（完整固定成本口径）"],
        ["保本月营收", display.fmt_money(calc.break_even_monthly_revenue), "模型假设（完整固定成本口径）"],
        ["预算评估", _budget_text(calc), "用户输入（预算）"],
        [
            "月 ROI / 年化 ROI",
            f"{display.fmt_percent(calc.monthly_roi)} / {display.fmt_percent(calc.annual_roi)}",
            "模型假设（确定性测算口径）",
        ],
    ]
    st.markdown("**关键指标（附来源标记）**")
    st.markdown(display.markdown_table(["关键指标", "数值", "来源标记"], metric_rows))

    st.markdown("**回本口径（静态 vs 累计）**")
    if calc.payback_note:
        st.info(calc.payback_note)
    st.markdown(
        "静态回本 = 初始投入 ÷ 稳态月净利（旧口径，不计爬坡期与时间价值）；"
        "累计回本 = 计入爬坡期后累计净现金流首次转正的月份（未启用爬坡时二者相同）。"
    )
    if calc.ramp:
        st.caption("已启用爬坡期系数：" + "、".join(f"{x:g}" for x in calc.ramp))

    if calc.budget_status == "within":
        st.success(f"预算评估：{_budget_text(calc)}")
    elif calc.budget_status == "over":
        st.warning(f"预算评估：{_budget_text(calc)}")
    else:
        st.caption("预算评估：未设置预算。")

    # ---- 初始投入明细 ----
    st.markdown("**初始投入明细**")
    initial_rows = display.cost_item_rows(calc.initial_investment_items)
    initial_rows.append(
        ["初始投入合计", display.fmt_money(calc.total_initial_investment), "一次性投入合计", "—"]
    )
    st.markdown(display.markdown_table(["项目", "金额", "说明", "来源"], initial_rows))

    # ---- 月度 P&L ----
    st.markdown("**月度损益表（稳态月，P&L）**")
    monthly_rows = display.cost_item_rows(calc.monthly_cost_items)
    monthly_rows.append(["月总成本（合计）", display.fmt_money(calc.monthly_total_cost), "稳态月口径（由计算引擎给出）", "—"])
    monthly_rows.append(["月净利", display.fmt_money(calc.monthly_net_profit), "稳态月口径（由计算引擎给出）", "—"])
    st.markdown(display.markdown_table(["项目", "金额", "说明", "来源"], monthly_rows))

    # ---- 三情景 ----
    st.markdown("**三情景（乐观 / 中性 / 悲观）**")
    headers, rows = display.scenario_table(calc)
    if rows:
        st.markdown(display.markdown_table(headers, rows))
        fig = charts.scenario_profit_figure(calc)
        if fig is not None:
            st.plotly_chart(
                fig, width="stretch", config={"displayModeBar": False}, key="calc_chart_scenario"
            )
        st.caption("情景由客流系数与食材率变动驱动；保守风险偏好会采用更保守的悲观情景参数（见画像规则）。")
    else:
        st.caption("无三情景结果。")

    # ---- 敏感性 ----
    st.markdown("**多因素敏感性（单因素表 + 龙卷风图）**")
    sens_headers, sens_rows = display.sensitivity_table(calc)
    if sens_rows:
        st.markdown(display.markdown_table(sens_headers, sens_rows))
        st.caption("档位围绕基准自适应；基准档以「基准档=是」标注。")
    else:
        st.caption("无敏感性结果。")

    st.markdown("**龙卷风图（按 target_metric 分图，单位不混用）**")
    figs = charts.tornado_figures(calc.tornado)
    if figs:
        for idx, (title, fig) in enumerate(figs):
            st.markdown(f"**{title}**")
            st.plotly_chart(
                fig,
                width="stretch",
                config={"displayModeBar": False},
                key=f"calc_chart_tornado_{idx}",
            )
    else:
        st.caption("无龙卷风图数据（目标指标缺失或为空）。")
    if calc.tornado:
        t_headers, t_rows = display.tornado_table(calc)
        st.markdown(display.markdown_table(t_headers, t_rows))
        st.caption("龙卷风按摆幅降序；月净利（元/月）与回本周期（月）分图展示，避免单位混用。")

    if calc.warnings:
        st.markdown("**测算提示（warnings）**")
        st.markdown("\n".join(f"- {warning}" for warning in calc.warnings))
    if calc.sources:
        with st.expander("测算来源（CalcResult.sources）", expanded=False):
            st.markdown("\n".join(f"- {display.source_label(src)}" for src in calc.sources))


def _template_summary_rows(detail: Any) -> list[list[str]]:
    if not isinstance(detail, dict):
        return []
    rows: list[list[str]] = []
    if detail.get("description"):
        rows.append(["说明", str(detail.get("description"))])
    labels = {
        "location_scope": "位置范围",
        "business_hours": "营业时段",
        "traffic_pattern": "客流规律",
        "competition": "竞争",
        "delivery": "外卖",
        "customer_profile": "客群",
    }
    sub_labels = {
        "label": "类型",
        "level": "等级",
        "open": "开门",
        "close": "关门",
        "peak_periods": "高峰时段",
        "note": "说明",
    }
    for key, cn in labels.items():
        block = detail.get(key)
        if isinstance(block, dict):
            parts: list[str] = []
            for sub, sub_cn in sub_labels.items():
                value = block.get(sub)
                if value:
                    if isinstance(value, list):
                        value = "、".join(str(x) for x in value)
                    parts.append(f"{sub_cn}：{value}")
            rows.append([cn, "；".join(parts) or "—"])
        elif block:
            rows.append([cn, str(block)])
    return rows


# ---------------------------------------------------------------------------
# 视图
# ---------------------------------------------------------------------------


def render() -> None:
    st.header("测算与方案对比")

    if not st.session_state.get("ria_generated") or st.session_state.get("ria_params") is None:
        st.info(
            "请先在「对话开户」完成信息确认并点击「生成方案」，或使用示例默认方案快速体验（不依赖对话）。"
        )
        cols = st.columns(2)
        with cols[0]:
            st.button(
                "前往对话开户",
                key="calc_goto_dialogue_btn",
                on_click=widgets.goto_view,
                args=(flows.VIEW_NAMES[0],),
            )
        with cols[1]:
            st.button(
                "使用示例默认方案（快速体验）",
                key="calc_load_sample_btn",
                on_click=_cb_load_sample,
                type="primary",
            )
        return

    profile = st.session_state.get("ria_profile") or UserProfile()
    base_params = st.session_state.get("ria_params") or make_legacy_params()

    # ---- 场景模板 ----
    st.subheader("场景模板（商场店 / 社区店）")
    tpl_options = flows.template_options()
    tpl_labels = list(tpl_options)
    if tpl_labels:
        tpl_desc = flows.template_descriptions()
        default_label = st.session_state.get("ria_template_label") or tpl_labels[0]
        widgets.selectbox(
            "选择场景模板", "calc_template_select", tpl_labels, default=default_label
        )
        selected_label = st.session_state.get("calc_template_select")
        if tpl_desc.get(selected_label):
            st.caption(tpl_desc[selected_label])
        st.button(
            "套用模板参数（可继续编辑）",
            key="calc_apply_template_btn",
            on_click=_cb_apply_template,
        )
    if st.session_state.get("ria_template_label"):
        with st.expander(
            f"已套用模板：{st.session_state['ria_template_label']}（查看模板要点）", expanded=False
        ):
            detail_rows = _template_summary_rows(st.session_state.get("ria_template_detail"))
            if detail_rows:
                st.markdown(display.markdown_table(["要点", "内容"], detail_rows))
            st.caption("模板参数为可编辑的模型假设（示例参考区间），需按实际报价核实；不会改写已确认的用户画像。")

    # ---- 成本参数来源核对（R3：示例默认值 → 用户核对） ----
    st.subheader("成本参数来源核对")
    defaults_confirmed = widgets.checkbox(
        "我已按实际加盟 / 租金 / 装修 / 人工报价核对成本参数（勾选后不再标注为示例默认值）",
        "calc_defaults_confirmed",
        False,
    )
    if defaults_confirmed:
        st.success(
            "成本参数已核对：来源按「用户输入 / 已核对」标注（defaults_used=False）。"
        )
    else:
        st.warning(
            "示例默认值：成本参数初始为示例默认值，需按实际加盟 / 租金 / 装修 / 人工报价核实"
            "（defaults_used=True；核对后请勾选上方确认项）。"
        )

    # ---- 分组参数表单 ----
    _render_param_form(base_params)
    params = widgets.collect_params_from_widgets(base_params)
    params.extras = {
        **dict(params.extras or {}),
        "defaults_used": not bool(defaults_confirmed),
    }

    # ---- 招商宣称核验（P0-4，可选）：仅作对照，不进入确定性测算 ----
    with st.expander(
        "招商口径核验（可选：填写品牌方招商宣称的日客流/月营收/回本，进行客观对照）", expanded=False
    ):
        claim_daily = widgets.number_input(
            "招商宣称日客流（人/日，可选）", "calc_claim_daily", 0.0,
            min_value=0.0, step=10.0, format="%.1f",
        )
        claim_monthly = widgets.number_input(
            "招商宣称月营收（元/月，可选）", "calc_claim_monthly", 0.0,
            min_value=0.0, step=1000.0, format="%.0f",
        )
        claim_payback = widgets.number_input(
            "招商宣称回本周期（月，可选）", "calc_claim_payback", 0.0,
            min_value=0.0, step=1.0, format="%.1f",
        )
        st.caption("招商宣称口径仅作对照（不进入确定性测算）；三项均留 0 表示不做核验。")
    claim = flows.franchise_claim_from_inputs(
        claim_daily, claim_monthly, claim_payback,
        source_note="界面输入（品牌方招商宣称口径）",
    )
    params = flows.apply_franchise_claim(params, claim)

    # ---- 位置驱动营收：先估算（营收区间可提供日客流/客单价；模板参数可为 0） ----
    snapshot = st.session_state.get("ria_snapshot")
    est: Optional[RevenueEstimate] = None
    est_error: Optional[str] = None
    widgets.ensure_reference_widgets(profile)
    if isinstance(snapshot, SiteSnapshot):
        st.subheader("位置驱动营收区间")
        st.markdown(
            f"**点位**：{snapshot.site.name} ｜ **统计月份**：{snapshot.month or '—'} ｜ "
            f"**数据性质**：{display.mock_badge(snapshot.is_mock)}"
        )
        with st.expander("参考店校准（可选）", expanded=False):
            ref_customers = widgets.number_input(
                "参考店日客流（人/日）",
                "calc_ref_customers",
                0.0,
                min_value=0.0,
                step=10.0,
                format="%.1f",
            )
            ref_index = widgets.number_input(
                "参考店同口径客流指数（日均）",
                "calc_ref_index",
                0.0,
                min_value=0.0,
                step=100.0,
                format="%.2f",
            )
            ref_aov = widgets.number_input(
                "参考店客单价（元/人，可选）",
                "calc_ref_aov",
                0.0,
                min_value=0.0,
                step=1.0,
                format="%.2f",
            )
            use_ref = widgets.checkbox(
                "使用参考店校准（日客流 + 同口径指数）", "calc_use_ref", False
            )
            site_index = snapshot_traffic_index(snapshot)
            st.caption(
                "参考店指数必须与候选点同口径/同尺度：当前候选点日均客流指数约 "
                f"{display.fmt_index(site_index)}（示例 mock 夹具通常在 10^5~10^6 量级）；"
                "口径不一致会把客流放大或缩小。"
            )
        reference_store = (
            flows.make_reference_store(ref_customers, ref_index, ref_aov) if use_ref else None
        )
        use_peer = widgets.checkbox(
            "启用多点位横向相对校准（estimate_batch，P0-1；示例数据下自动对照另一示例点位；半校准）",
            "calc_use_peer",
            False,
        )
        peer_pairs: list[tuple[SiteSnapshot, RevenueEstimate]] = []
        try:
            if use_peer:
                est, peer_pairs = flows.peer_batch_estimates(
                    snapshot, profile, params, reference_store
                )
                if est is None:
                    est = flows.estimate_revenue(snapshot, profile, params, reference_store)
            else:
                est = flows.estimate_revenue(snapshot, profile, params, reference_store)
        except RiaValidationError as exc:
            est_error = f"营收预估失败：{exc}"
            est = None
        except Exception as exc:
            est_error = f"营收预估失败：{exc}"
            est = None
        if peer_pairs and est is not None:
            st.markdown("**多点位横向对比（estimate_batch → peer_relative 半校准）**")
            peer_rows = []
            for snap_i, est_i in peer_pairs:
                peer_rows.append([
                    snap_i.site.name,
                    display.calibration_label(est_i.calibration),
                    display.range_text(est_i.relative_heat, "number"),
                    display.range_text(est_i.daily_customers, "people"),
                    display.range_text(est_i.monthly_revenue, "money"),
                ])
            st.markdown(
                display.markdown_table(
                    ["点位", "校准方式", "相对热度", "日客流区间", "月营收区间"], peer_rows
                )
            )
            st.caption(
                "peer_relative 为半校准（未绑定真实参考店），适用于点位横向对比排序；"
                "单点绝对客流仍需参考店或实地计数核实。指数为相对指数、非人数、非实时。"
            )
    else:
        st.info(
            "尚未查询点位快照：可在「点位与位置数据」查询后再估算位置驱动营收；"
            "当前可直接使用手动日客流/客单价参数测算。"
        )

    # T1 D3：已接入有效营收区间时允许 params.average_order_value == 0（不把 est 中位回填进参数，
    # 避免估算值被 T3 再当成「用户输入锚点」，也保持 defaults_used 语义）
    revenue_inputs = est.to_financial_inputs() if est is not None else None
    validated, error = flows.validate_cost_params(params, revenue_inputs=revenue_inputs)
    if error is not None:
        st.error(f"参数校验失败：{error}")
        if snapshot is None and float(params.average_order_value or 0.0) <= 0:
            st.info(
                "尚未接入位置营收区间，且未手工填写日客流 / 客单价：请先在「点位与位置数据」查询点位快照，"
                "或在「月度经营」中填写「日客流（人/日）」「客单价（元/人）」。"
            )
        st.info("请修正上方参数；每次参数变动会自动重算。")
        st.session_state["ria_params"] = params
        st.session_state["ria_calc"] = None
        st.session_state["ria_revenue"] = est
        st.session_state["ria_profile_rules"] = None
        return

    params = validated if validated is not None else params
    # 校验可能返回新对象：确保 defaults_used 标记保留在会话参数上
    params.extras = {
        **dict(params.extras or {}),
        "defaults_used": not bool(defaults_confirmed),
    }
    st.session_state["ria_params"] = params
    st.session_state["ria_revenue"] = est

    hints = flows.param_hints(params)
    if hints:
        st.info("参数提示（不阻断）：\n" + "\n".join(f"- {hint}" for hint in hints))

    if est_error:
        st.error(est_error)
    if est is not None:
        st.caption("已接入位置营收区间：日客流 / 客单价中位已用于校验与测算（以低/中/高区间为准）。")
        _render_revenue(est)

    # ---- 画像规则 + 计算（R4：计算用不带 calc 的规则；展示/记录用带 calc 的规则，与报告一致） ----
    st.subheader("画像规则适配（按画像调整参数）")
    compute_outcome: Optional[ProfileRuleOutcome] = None
    try:
        compute_outcome = flows.apply_rules(profile, params)
    except RiaValidationError as exc:
        st.error(f"画像规则应用失败：{exc}")

    calc: Optional[CalcResult] = None
    effective_params = compute_outcome.params if compute_outcome is not None else params
    try:
        calc = compute(
            effective_params,
            profile,
            revenue_inputs=revenue_inputs,
            level="base",
        )
    except RiaValidationError as exc:
        st.error(f"测算失败：{exc}")
    except Exception as exc:
        st.error(f"测算失败：{exc}")

    display_outcome: Optional[ProfileRuleOutcome] = compute_outcome
    if calc is not None:
        try:
            display_outcome = flows.apply_rules_with_calc(profile, params, calc)
        except RiaValidationError as exc:
            st.error(f"画像规则展示失败：{exc}")
    st.session_state["ria_profile_rules"] = display_outcome
    sections.render_profile_rules(display_outcome)

    st.session_state["ria_calc"] = calc
    if calc is not None:
        _render_calc(calc, est)
        # ---- P0-4 三层决策门禁 / 逆向底线 / 招商口径核验 ----
        st.subheader("决策门禁与逆向底线（P0-4）")
        try:
            support = flows.decision_support_for(
                profile,
                calc,
                est,
                snapshot if isinstance(snapshot, SiteSnapshot) else None,
                effective_params,
                unconfirmed_fields=st.session_state.get("ria_pending_fields") or [],
            )
            gate = support["decision_gate"]
            st.markdown(
                f"**三层决策门禁**：{gate.get('gate_label')} — {gate.get('gate_text')}"
                f"（红线拦截 {gate['counts'].get('hard_kill', 0)} / "
                f"可谈判优化 {gate['counts'].get('negotiable', 0)} / "
                f"前置核实 {gate['counts'].get('verify_required', 0)}）"
            )
            gate_rows = []
            for tier_key, tier_label in (
                ("hard_kill", "红线拦截"),
                ("negotiable", "可谈判优化"),
                ("verify_required", "前置核实"),
            ):
                items = gate.get(tier_key) or []
                gate_rows.append([
                    (gate.get("tier_labels") or {}).get(tier_key, tier_label),
                    "、".join(
                        f"{it.get('title') or it.get('code')}（{it.get('code')}·{it.get('severity')}）"
                        for it in items
                    ) or "—",
                    str(len(items)),
                ])
            st.markdown(display.markdown_table(["门禁层级", "风险（标题 / 代码 / 严重级）", "数量"], gate_rows))

            rs = support["reverse_stress"]
            rent = rs.get("rent") or {}
            cust = rs.get("customers") or {}
            runway = rs.get("cash_runway") or {}
            stress_ratio = float(runway.get("stress_revenue_ratio") or 0.60)
            rs_rows = [
                ["目标回本（按风险偏好）", f"{float(rs.get('target_payback_months') or 0):.0f} 个月", "config/profile_rules.yaml::risks.payback_threshold_months"],
                [
                    "最高可承受月租金（含押金联动）",
                    (
                        f"{display.fmt_money(rs.get('max_affordable_rent'))} 元/月"
                        if rs.get("max_affordable_rent") is not None
                        else "即使免租也无法在目标回本内收回投入"
                    ),
                    str(rent.get("note") or ""),
                ],
                [
                    "需降租金额 / 比例",
                    (
                        f"{display.fmt_money(rs.get('rent_gap'))} 元/月（约 {float(rs.get('rent_cut_pct') or 0):.0%}）"
                        if float(rs.get("rent_gap") or 0) > 0
                        else "当前租金在目标回本上限内，无需降租"
                    ),
                    "逆向保本闭式解",
                ],
                [
                    "目标回本所需最低日客流",
                    f"{display.fmt_people(rs.get('required_daily_customers'))}（当前预估中位 {display.fmt_people(cust.get('current_daily_customers'))}）",
                    "目标回本所需日客流公式",
                ],
                [
                    "客流安全边际",
                    (
                        f"{float(rs.get('safety_margin_pct')) * 100:+.1f}%"
                        + ("（预估中位低于保本线）" if float(rs.get("safety_margin_pct")) < 0 else "")
                        if rs.get("safety_margin_pct") is not None
                        else "—"
                    ),
                    "（预估中位日客流 - 保本日客流）÷ 预估中位日客流",
                ],
                [
                    f"营收压力情景（{stress_ratio:.0%}）月净现金流",
                    f"{display.fmt_money(rs.get('stress_monthly_net_cashflow'))} 元/月",
                    f"reverse_stress.stress_revenue_ratio（当前 {stress_ratio:.2f}）",
                ],
                [
                    "低谷期现金存活月数（流动资金 / 含预算缓冲）",
                    (
                        f"{float(rs.get('working_capital_runway_months')):.1f} 个月"
                        + (
                            f" / {float(rs.get('budget_buffer_runway_months')):.1f} 个月"
                            if rs.get("budget_buffer_runway_months") is not None
                            else ""
                        )
                        if rs.get("working_capital_runway_months") is not None
                        else "该压力情景下无月度现金净流出，无需按缺口推算"
                    ),
                    str(runway.get("note") or ""),
                ],
            ]
            st.markdown("**逆向底线与安全边际**")
            st.markdown(display.markdown_table(["指标", "数值", "口径 / 说明"], rs_rows))

            claim_info = support["franchise_claim"]
            if isinstance(claim_info, dict) and claim_info.get("provided"):
                st.markdown("**招商口径核验（照妖镜）**")
                claim_rows = [
                    ["宣称月营收", f"{display.fmt_money(claim_info.get('claimed_monthly_revenue'))} 元/月"],
                    [
                        "相对模型中位 / 高档",
                        f"{claim_info.get('ratio_vs_base')} 倍 / {claim_info.get('ratio_vs_high')} 倍",
                    ],
                    ["隐含月坪效", f"{display.fmt_money(claim_info.get('implied_sales_per_sqm'))} 元/㎡·月"],
                    [
                        "核验结论",
                        "明显偏乐观（触发 CLAIM_OVER_OPTIMISTIC）"
                        if claim_info.get("over_optimistic")
                        else "未明显偏离模型区间（仍需实地核实）",
                    ],
                    ["尽调要求", str(claim_info.get("due_diligence") or "")],
                ]
                st.markdown(display.markdown_table(["项目", "数值 / 说明"], claim_rows))
        except Exception as exc:  # 诊断展示失败不阻断测算主流程
            st.warning(f"决策门禁/逆向底线展示失败（不影响上方测算结果）：{exc}")

    # ---- 保存为新版本 ----
    st.subheader("保存为新版本")
    svc = flows.plan_service()
    plan_id = st.session_state.get("ria_plan_id")
    plan_name = st.session_state.get("ria_plan_name") or "未命名开店方案"
    next_no = 1
    if plan_id:
        try:
            next_no = len(svc.list_versions(plan_id)) + 1
        except Exception:
            next_no = 1
    current_site = st.session_state.get("ria_site")
    site_name = current_site.name if isinstance(current_site, SiteSpec) else "未选点"
    widgets.text_input(
        "版本标签（可编辑）",
        "calc_save_label",
        default=f"{site_name}·第{next_no}版",
    )
    widgets.checkbox(
        "保存时即确认版本（confirmed，之后可直接应用）", "calc_save_confirmed", False
    )
    st.caption(f"所属方案：{plan_name} ｜ 方案编号：`{plan_id or '保存时自动创建'}`")
    st.button("保存为新版本", key="calc_save_btn", on_click=_cb_save_version, type="primary")

    # ---- 多方案对比 ----
    st.subheader("多方案对比（2–3 个已保存版本）")
    try:
        all_versions = flows.list_all_versions(svc)
    except Exception as exc:
        all_versions = []
        st.warning(f"读取已保存版本失败：{exc}")
    if not all_versions:
        st.info("暂无已保存版本：先在上方「保存为新版本」保存至少 2 个版本，再回来对比。")
    else:
        version_ids = [version.version_id for _, version in all_versions]
        label_map = {
            version.version_id: flows.version_option_label(str(plan.get("name") or ""), version)
            for plan, version in all_versions
        }
        widgets.multiselect(
            "选择 2–3 个已保存版本进行对比",
            "calc_compare_select",
            version_ids,
            default=version_ids[-2:] if len(version_ids) >= 2 else version_ids,
            format_func=lambda vid: label_map.get(vid, vid),
            max_selections=3,
        )
        st.button("生成对比", key="calc_compare_btn", on_click=_cb_compare, type="primary")
        saved_list_rows = []
        for plan, version in all_versions:
            calc_v = version.calc
            summary = (
                f"投入 {display.fmt_money(calc_v.total_initial_investment)} / "
                f"月净利 {display.fmt_money(calc_v.monthly_net_profit)} / "
                f"回本 {display.fmt_months(calc_v.payback_months)}"
                if calc_v is not None
                else "缺少测算结果"
            )
            badge = display.defaults_badge(version.params, version.calc)
            if badge:
                summary = f"{summary} ｜ {badge}"
            saved_list_rows.append(
                [
                    str(plan.get("name") or "—"),
                    f"v{version.version_no}",
                    version.label or version.display_name,
                    display.version_status_label(version.status),
                    version.created_at or "—",
                    summary,
                ]
            )
        st.markdown(
            display.markdown_table(
                ["方案", "版本", "标签", "状态", "创建时间", "关键摘要"], saved_list_rows
            )
        )

    sections.render_comparison(st.session_state.get("ria_compare_result"), title="对比结果")

    st.button(
        "下一步：前往报告",
        key="calc_goto_report",
        on_click=widgets.goto_view,
        args=(flows.VIEW_NAMES[3],),
    )


__all__ = ["render"]
