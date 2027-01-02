"""视图 5：版本历史（版本列表、详情、确认 / 应用 / 回退、父子链与确认审计、对比）。"""
from __future__ import annotations

from typing import Any

import streamlit as st

from ria.contracts import (
    CalcResult,
    PlanVersion,
    RiaValidationError,
    SiteSpec,
)
from ria.ui import charts, display, flows, sections, widgets

_VIEW = flows.VIEW_NAMES[4]


def _dedupe_sites(sites: list[Any]) -> list[SiteSpec]:
    out: list[SiteSpec] = []
    seen: set[str] = set()
    for site in sites:
        if not isinstance(site, SiteSpec) or site.id in seen:
            continue
        seen.add(site.id)
        out.append(site)
    return out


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




def _cb_hist_save() -> None:
    calc = st.session_state.get("ria_calc")
    if not isinstance(calc, CalcResult):
        widgets.push_flash(
            "error",
            "当前没有可保存的测算结果：请先在「测算与方案对比」完成测算，再保存新版本。",
        )
        return
    site = st.session_state.get("ria_site")
    site_name = site.name if isinstance(site, SiteSpec) else "未选点"
    label = str(st.session_state.get("hist_save_label") or "").strip() or f"{site_name}·新版本"
    confirmed = bool(st.session_state.get("hist_save_confirmed"))
    plan_id = st.session_state.get("ria_plan_id") or st.session_state.get("hist_plan_select")
    candidates = _dedupe_sites(
        list(st.session_state.get("ria_saved_sites") or [])
        + list(st.session_state.get("ria_candidates") or [])
        + list(st.session_state.get("ria_sites_confirmed") or [])
    )
    try:
        svc = flows.plan_service()
        plan_id, version = flows.save_version_from_state(
            svc,
            plan_id=plan_id,
            plan_name=st.session_state.get("ria_plan_name") or "未命名开店方案",
            label=label,
            profile=st.session_state.get("ria_profile"),
            params=st.session_state.get("ria_params"),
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
            notes="由「版本历史」保存",
        )
    except Exception as exc:
        widgets.push_flash("error", f"保存新版本失败：{exc}")
        return
    st.session_state["ria_plan_id"] = plan_id
    st.session_state["ria_last_version_id"] = version.version_id
    st.session_state["ria_hist_plan_id"] = plan_id
    st.session_state["hist_plan_select"] = plan_id
    st.session_state["hist_version_select"] = version.version_id
    st.session_state["hist_save_label"] = ""
    try:
        recent = [v.version_id for v in svc.list_versions(plan_id)][-3:]
        if recent:
            st.session_state["hist_compare_select"] = recent
    except Exception:
        pass
    widgets.push_flash(
        "success",
        f"已保存版本 v{version.version_no}（{version.display_name}，状态："
        f"{display.version_status_label(version.status)}）。",
    )


def _cb_confirm() -> None:
    vid = st.session_state.get("hist_version_select")
    if not vid:
        widgets.push_flash("warning", "请先选择要确认的版本。")
        return
    try:
        svc = flows.plan_service()
        version = flows.confirm_version(svc, str(vid))
    except RiaValidationError as exc:
        widgets.push_flash("error", f"确认失败：{exc}")
        return
    except Exception as exc:
        widgets.push_flash("error", f"确认失败：{exc}")
        return
    widgets.push_flash(
        "success",
        f"已确认版本 v{version.version_no}（状态：{display.version_status_label(version.status)}）。",
    )


def _cb_apply() -> None:
    vid = st.session_state.get("hist_version_select")
    if not vid:
        widgets.push_flash("warning", "请先选择要应用的版本。")
        return
    try:
        svc = flows.plan_service()
        version = flows.apply_version(svc, str(vid))
    except RiaValidationError as exc:
        widgets.push_flash("error", f"应用被拒绝：{exc}")
        return
    except Exception as exc:
        widgets.push_flash("error", f"应用失败：{exc}")
        return
    widgets.push_flash(
        "success",
        f"已应用版本 v{version.version_no}（状态：{display.version_status_label(version.status)}，"
        f"应用时间：{version.applied_at or '—'}）。",
    )


def _cb_rollback() -> None:
    vid = st.session_state.get("hist_version_select")
    plan_id = st.session_state.get("hist_plan_select") or st.session_state.get("ria_plan_id")
    if not vid or not plan_id:
        widgets.push_flash("warning", "请先选择方案与要回退到的版本。")
        return
    try:
        svc = flows.plan_service()
        new_version = flows.rollback_version(svc, str(plan_id), str(vid), reason="界面回退")
    except RiaValidationError as exc:
        widgets.push_flash("error", f"回退失败：{exc}")
        return
    except Exception as exc:
        widgets.push_flash("error", f"回退失败：{exc}")
        return
    st.session_state["ria_last_version_id"] = new_version.version_id
    st.session_state["hist_version_select"] = new_version.version_id
    widgets.push_flash(
        "success",
        f"已回退到该版本：生成新版本 v{new_version.version_no}（{new_version.version_id}，"
        f"parent={new_version.parent_version_id}）；历史版本全部保留，不删除、不改写。",
    )


def _cb_hist_compare() -> None:
    selected = list(st.session_state.get("hist_compare_select") or [])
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
# 渲染辅助
# ---------------------------------------------------------------------------


def _version_status_text(version: PlanVersion) -> str:
    return display.version_status_label(version.status)


def _version_summary(version: PlanVersion) -> str:
    site_name = version.site.name if version.site is not None else "未选点"
    badge = display.defaults_badge(version.params, version.calc)
    suffix = f" ｜ {badge}" if badge else ""
    calc = version.calc
    if calc is None:
        return f"{site_name} ｜ 缺少测算结果{suffix}"
    return (
        f"{site_name} ｜ 初始投入 {display.fmt_money(calc.total_initial_investment)} ｜ "
        f"月净利 {display.fmt_money(calc.monthly_net_profit)} ｜ "
        f"静态回本 {display.fmt_months(calc.payback_months)}{suffix}"
    )


def _cb_record_actual() -> None:
    """P2-3 录入投后实绩（仅编排 PlanService，不在 UI 写财务公式/SQL）。"""
    vid = str(st.session_state.get("hist_version_select") or "")
    if not vid:
        widgets.push_flash("error", "请先选择要录入实绩的版本。")
        return
    svc = flows.plan_service()
    version = svc.get_version(vid)
    if version is None:
        widgets.push_flash("error", f"版本不存在：{vid}")
        return
    values = {
        "month": str(st.session_state.get("hist_actual_month") or "").strip(),
        "operating_days": st.session_state.get("hist_actual_days", 30.0),
        "actual_daily_customers": st.session_state.get("hist_actual_customers", 0.0),
        "actual_aov": st.session_state.get("hist_actual_aov", 0.0),
        "actual_monthly_revenue": st.session_state.get("hist_actual_revenue", 0.0),
        "actual_monthly_total_cost": st.session_state.get("hist_actual_cost", 0.0),
        "actual_monthly_net_profit": st.session_state.get("hist_actual_profit", 0.0),
        "actual_fixed_cost": st.session_state.get("hist_actual_fixed_cost", 0.0) or None,
        "actual_material_cost": st.session_state.get("hist_actual_material_cost", 0.0) or None,
        "actual_delivery_share": (
            float(st.session_state.get("hist_actual_delivery_pct", 0.0) or 0.0) / 100.0
            if float(st.session_state.get("hist_actual_delivery_pct", 0.0) or 0.0) > 0
            else None
        ),
        "notes": str(st.session_state.get("hist_actual_notes") or ""),
    }
    try:
        flows.record_actual_for_version(
            svc,
            plan_id=version.plan_id,
            version_id=vid,
            input_values=values,
            replace=bool(st.session_state.get("hist_actual_replace")),
        )
    except RiaValidationError as exc:
        widgets.push_flash("error", f"录入实绩失败：{exc}")
        return
    except Exception as exc:
        widgets.push_flash("error", f"录入实绩失败：{exc}")
        return
    widgets.push_flash(
        "success",
        f"已录入 v{version.version_no} 的 {values['month']} 月度实绩；可在下方查看预测 vs 实绩与四维偏差归因。",
    )


def _cb_delete_actual() -> None:
    aid = str(st.session_state.get("hist_actual_delete_id") or "")
    if not aid:
        widgets.push_flash("warning", "请先选择要删除的实绩记录。")
        return
    try:
        flows.plan_service().delete_actual(aid)
    except Exception as exc:
        widgets.push_flash("error", f"删除实绩失败：{exc}")
        return
    widgets.push_flash("success", f"已删除实绩记录：{aid}。")


def _cb_apply_reference_store() -> None:
    """P2-3 一键把已开业门店实绩转为最高优先级参考店（写回 calc_ref_* 输入供新选址复用）。"""
    vid = str(st.session_state.get("hist_version_select") or "")
    svc = flows.plan_service()
    version = svc.get_version(vid) if vid else None
    if version is None:
        widgets.push_flash("error", "请先选择已保存版本并录入实绩。")
        return
    try:
        actuals = svc.list_actuals(version_id=vid)
        review = flows.actuals_review_for(version, actuals)
    except Exception as exc:
        widgets.push_flash("error", f"生成参考店失败：{exc}")
        return
    ref = review.get("reference_store")
    if not isinstance(ref, dict):
        widgets.push_flash("error", "无法生成参考店（需版本包含点位快照/有效客流指数与实绩）。")
        return
    st.session_state["calc_ref_customers"] = float(ref.get("daily_customers") or 0.0)
    st.session_state["calc_ref_index"] = float(ref.get("traffic_index") or 0.0)
    st.session_state["calc_ref_aov"] = float(ref.get("average_order_value") or 0.0)
    st.session_state["calc_use_ref"] = True
    st.session_state["ria_feedback_reference_store"] = ref
    widgets.push_flash(
        "success",
        f"已将「{ref.get('store_name')}」写入参考店校准输入（calc_ref_*，已勾选使用参考店）；"
        "前往「测算与方案对比」测算新候选点时将按参考店最高优先级校准。",
    )


def _render_version_detail(svc: Any, plan_id: str, version: PlanVersion) -> None:
    st.subheader(f"版本详情：v{version.version_no} · {version.display_name}")
    st.markdown(
        display.markdown_table(
            ["字段", "值"],
            [
                ["版本编号", version.version_id],
                ["所属方案", plan_id],
                ["版本号", f"v{version.version_no}"],
                ["标签", version.label or "—"],
                ["状态", _version_status_text(version)],
                ["创建时间", version.created_at or "—"],
                ["应用时间", version.applied_at or "—"],
                ["父版本", version.parent_version_id or "无（初始版本）"],
                ["备注", version.notes or "—"],
                ["保存来源", str((version.extra or {}).get("source") or "—")],
                [
                    "成本参数来源",
                    display.defaults_badge(version.params, version.calc) or "未标注",
                ],
            ],
        )
    )
    if display.defaults_used_flag(version.params, version.calc) is True:
        st.warning(
            "示例默认值：该版本的成本参数来自示例默认值（defaults_used=True），尚未按实际报价核对。"
        )

    # 父子链
    chain = flows.parent_chain(svc, version)
    if chain:
        chain_text = " → ".join(f"v{item.version_no}（{item.version_id}）" for item in chain)
        if len(chain) > 1:
            chain_text += "（当前）"
            st.markdown(f"**父子链**：{chain_text}")
        else:
            st.markdown(f"**父子链**：{chain_text}（无父版本，初始版本）")
    if version.parent_version_id and svc.get_version(version.parent_version_id) is None:
        st.caption(f"父版本 {version.parent_version_id} 已不存在（历史记录缺失）。")

    # 站点 / 画像 / 测算摘要
    if version.site is not None:
        st.markdown("**点位**")
        st.markdown(
            display.markdown_table(["字段", "值"], display.site_summary_rows(version.site))
        )
    profile_rows = widgets.profile_summary_rows(version.profile)
    if profile_rows:
        st.markdown("**画像**")
        st.markdown(display.markdown_table(["字段", "值"], profile_rows))

    calc = version.calc
    if calc is not None:
        st.markdown("**测算摘要**")
        st.markdown(
            display.markdown_table(
                ["指标", "数值", "来源标记"],
                [
                    ["初始投入", display.fmt_money(calc.total_initial_investment), "用户输入 + 模型假设"],
                    ["月营收（稳态）", display.fmt_money(calc.monthly_revenue), "模型假设（确定性测算）"],
                    ["月净利（稳态）", display.fmt_money(calc.monthly_net_profit), "模型假设（确定性测算）"],
                    ["静态回本", display.fmt_months(calc.payback_months), "模型假设（确定性测算）"],
                    ["累计回本", display.fmt_months(calc.cumulative_payback_month), "模型假设（确定性测算）"],
                    ["保本日客流", display.fmt_people(calc.break_even_daily_customers), "模型假设（完整固定成本口径）"],
                ],
            )
        )
    else:
        st.caption("该版本缺少测算结果（calc）。")

    revenue = version.revenue
    if revenue is not None:
        st.markdown(
            f"**营收预估**：校准方式 {display.calibration_label(revenue.calibration)} ｜ "
            f"数据性质 {display.mock_badge(revenue.is_mock)} ｜ "
            f"月营收区间 {display.range_text(revenue.monthly_revenue, 'money')}"
        )
        for warning in revenue.warnings:
            st.caption(f"- {warning}")

    # 确认审计
    st.markdown("**确认审计（list_confirmations）**")
    try:
        confirmations = svc.list_confirmations(version.version_id)
    except Exception as exc:
        confirmations = []
        st.caption(f"读取确认审计失败：{exc}")
    if confirmations:
        rows = []
        for item in confirmations:
            rows.append(
                [
                    item.timestamp or "—",
                    display.confirm_action_label(item.action),
                    item.field_id or "（版本状态）",
                    str(item.old_value) if item.old_value is not None else "—",
                    str(item.new_value) if item.new_value is not None else "—",
                    item.actor or "—",
                    item.note or "—",
                ]
            )
        st.markdown(
            display.markdown_table(["时间", "动作", "字段", "旧值", "新值", "操作人", "备注"], rows)
        )
    else:
        st.caption("暂无确认审计记录（版本保存/确认/应用后会在此显示）。")


# ---------------------------------------------------------------------------
# 视图
# ---------------------------------------------------------------------------


def render() -> None:
    st.header("版本历史")
    st.markdown(
        "查看已保存的方案版本（v1 / v2 …）、父子链与确认审计；支持**确认**、**确认后应用**、"
        "**回退到该版本（生成新版本，历史保留）**与**多版本对比**。"
    )

    # ---- 从当前测算保存为新版本 ----
    with st.expander("从当前测算保存为新版本", expanded=False):
        calc = st.session_state.get("ria_calc")
        if isinstance(calc, CalcResult):
            st.caption(
                f"当前测算：初始投入 {display.fmt_money(calc.total_initial_investment)} ｜ "
                f"月净利 {display.fmt_money(calc.monthly_net_profit)} ｜ "
                f"静态回本 {display.fmt_months(calc.payback_months)}"
            )
        else:
            st.warning("当前没有可保存的测算结果：请先在「测算与方案对比」完成测算。")
        widgets.text_input(
            "新版本标签（可选）", "hist_save_label", default="", placeholder="例如：社区店方案"
        )
        widgets.checkbox("保存时即确认版本（confirmed）", "hist_save_confirmed", False)
        st.button("保存为新版本", key="hist_save_btn", on_click=_cb_hist_save, type="primary")
        st.caption(
            "写入内容包含：画像、参数、点位与快照、营收预估、测算结果、假设与确认审计"
            "（`save_version(..., confirmed=已确认?, confirmations=state.confirmations)`）。"
        )

    svc = flows.plan_service()
    try:
        plans = svc.list_plans()
    except Exception as exc:
        st.error(f"读取方案库失败：{exc}")
        return
    if not plans:
        st.info(
            "暂无已保存方案：请先在「对话开户」生成方案，并在「测算与方案对比」或上方"
            "「从当前测算保存为新版本」保存版本。"
        )
        cols = st.columns(2)
        with cols[0]:
            st.button(
                "前往测算与方案对比",
                key="hist_goto_calc_btn",
                on_click=widgets.goto_view,
                args=(flows.VIEW_NAMES[2],),
            )
        with cols[1]:
            st.button(
                "前往对话开户",
                key="hist_goto_dialogue_btn",
                on_click=widgets.goto_view,
                args=(flows.VIEW_NAMES[0],),
            )
        return

    plan_ids = [str(p.get("plan_id") or "") for p in plans if p.get("plan_id")]
    plan_map = {str(p.get("plan_id")): p for p in plans}
    preferred = (
        st.session_state.get("ria_plan_id")
        or st.session_state.get("ria_hist_plan_id")
        or st.session_state.get("hist_plan_select")
        or plan_ids[-1]
    )
    if "hist_plan_select" not in st.session_state or st.session_state.get("hist_plan_select") not in plan_ids:
        st.session_state["hist_plan_select"] = preferred if preferred in plan_ids else plan_ids[-1]

    def _fmt_plan(plan_id: str) -> str:
        plan = plan_map.get(plan_id) or {}
        name = str(plan.get("name") or "未命名方案")
        count = plan.get("version_count")
        suffix = f"，{count} 个版本" if count is not None else ""
        return f"{name}（{plan_id}{suffix}）"

    widgets.selectbox(
        "选择方案", "hist_plan_select", plan_ids, default=plan_ids[-1], format_func=_fmt_plan
    )
    selected_plan_id = str(st.session_state.get("hist_plan_select") or plan_ids[-1])
    st.session_state["ria_hist_plan_id"] = selected_plan_id

    try:
        versions = svc.list_versions(selected_plan_id)
    except Exception as exc:
        st.error(f"读取版本列表失败：{exc}")
        return

    st.subheader("版本列表")
    if not versions:
        st.info("该方案还没有已保存版本：请先保存一个新版本。")
        return

    list_rows = [
        [
            f"v{version.version_no}",
            version.label or version.display_name,
            _version_status_text(version),
            version.created_at or "—",
            version.parent_version_id or "—",
            _version_summary(version),
        ]
        for version in versions
    ]
    st.markdown(
        display.markdown_table(
            ["版本", "标签", "状态", "创建时间", "父版本", "来源 / 关键摘要"], list_rows
        )
    )

    version_ids = [version.version_id for version in versions]
    version_map = {version.version_id: version for version in versions}
    preferred_vid = (
        st.session_state.get("ria_last_version_id")
        or st.session_state.get("hist_version_select")
        or version_ids[-1]
    )
    if (
        "hist_version_select" not in st.session_state
        or st.session_state.get("hist_version_select") not in version_ids
    ):
        st.session_state["hist_version_select"] = (
            preferred_vid if preferred_vid in version_ids else version_ids[-1]
        )

    def _fmt_version(version_id: str) -> str:
        version = version_map.get(version_id)
        if version is None:
            return str(version_id)
        return f"v{version.version_no} · {version.display_name}（{_version_status_text(version)}）"

    widgets.selectbox(
        "选择版本", "hist_version_select", version_ids, default=version_ids[-1], format_func=_fmt_version
    )
    selected_version_id = str(st.session_state.get("hist_version_select") or version_ids[-1])
    selected_version = version_map.get(selected_version_id) or version_map[version_ids[-1]]

    st.subheader("版本操作")
    acols = st.columns(3)
    with acols[0]:
        st.button("确认该版本", key="hist_confirm_btn", on_click=_cb_confirm, type="primary")
    with acols[1]:
        st.button("确认后应用该版本", key="hist_apply_btn", on_click=_cb_apply)
    with acols[2]:
        st.button("回退到该版本（生成新版本）", key="hist_rollback_btn", on_click=_cb_rollback)
    st.caption(
        "「应用」仅接受已确认（confirmed）或已应用（applied）版本；未确认版本会被中文拒绝提示拦截。"
        "「回退」= 复制旧版本内容生成新版本（parent_version_id 指向来源），不删除、不改写历史。"
    )

    _render_version_detail(svc, selected_plan_id, selected_version)

    # ---- P2-3 投后实绩回填与预测复盘 ----
    st.subheader("投后实绩回填与预测复盘（P2-3）")
    st.caption(
        "录入已开业门店的月度真实流水/单量/成本 → 自动做预测 vs 实绩四维利润偏差归因（客流/客单价/变动成本率/固定成本）"
        " → 积累 ≥3 条同品类实绩后展示经验贝叶斯校准建议（默认不自动生效，需显式确认）；"
        "可一键把实绩转为最高优先级参考店（reference_store）供新选址复用。"
    )
    pred_median_customers = 0.0
    pred_median_aov = 0.0
    if selected_version.revenue is not None:
        pred_median_customers = float(selected_version.revenue.daily_customers.base)
        pred_median_aov = float(selected_version.revenue.average_order_value.base)
    elif selected_version.calc is not None:
        pred_median_customers = float(selected_version.calc.params_snapshot.get("daily_customers") or 0.0)
        pred_median_aov = float(selected_version.calc.params_snapshot.get("average_order_value") or 0.0)
    pred_rev = float(selected_version.calc.monthly_revenue) if selected_version.calc is not None else 0.0
    pred_profit_default = float(selected_version.calc.monthly_net_profit) if selected_version.calc is not None else 0.0
    with st.expander("录入月度实绩（P2-3）", expanded=False):
        acols = st.columns(4)
        with acols[0]:
            widgets.text_input(
                "统计月份（YYYYMM）", "hist_actual_month",
                default=str(selected_version.snapshot.month if selected_version.snapshot is not None else "202610"),
                placeholder="例如：202610",
            )
        with acols[1]:
            widgets.number_input(
                "营业天数", "hist_actual_days", 30.0, min_value=1.0, max_value=31.0, step=0.5, format="%.1f"
            )
        with acols[2]:
            widgets.number_input(
                "实际日客流（人/日）", "hist_actual_customers",
                round(pred_median_customers, 1), min_value=0.0, step=1.0, format="%.1f",
            )
        with acols[3]:
            widgets.number_input(
                "实际客单价（元）", "hist_actual_aov",
                round(pred_median_aov, 2), min_value=0.0, step=0.5, format="%.2f",
            )
        bcols = st.columns(4)
        with bcols[0]:
            widgets.number_input(
                "实际月营收（元）", "hist_actual_revenue",
                round(pred_rev, 0), min_value=0.0, step=500.0, format="%.0f",
            )
        with bcols[1]:
            widgets.number_input(
                "实际月总成本（元）", "hist_actual_cost", 0.0, min_value=0.0, step=500.0, format="%.0f"
            )
        with bcols[2]:
            widgets.number_input(
                "实际月净利（元）", "hist_actual_profit",
                round(pred_profit_default, 0), step=100.0, format="%.0f",
            )
        with bcols[3]:
            widgets.number_input(
                "实际固定成本（元，可选）", "hist_actual_fixed_cost", 0.0, min_value=0.0, step=500.0, format="%.0f"
            )
        ccols = st.columns(4)
        with ccols[0]:
            widgets.number_input(
                "实际食材成本（元，可选）", "hist_actual_material_cost", 0.0, min_value=0.0, step=500.0, format="%.0f"
            )
        with ccols[1]:
            widgets.number_input(
                "实际外卖占比（%，可选）", "hist_actual_delivery_pct", 0.0, min_value=0.0, max_value=100.0, step=1.0, format="%.1f"
            )
        with ccols[2]:
            widgets.text_input("备注（可选）", "hist_actual_notes", default="", placeholder="例如：POS 导出/活动月")
        with ccols[3]:
            widgets.checkbox("同月已有记录时覆盖更新（replace=True）", "hist_actual_replace", False)
        st.button("录入该月实绩", key="hist_actual_record_btn", on_click=_cb_record_actual, type="primary")
        st.caption("实绩由用户回填，需按 POS/小票/账单核实；同版本同月份默认拒绝重复录入，勾选覆盖后受控更新。")

    try:
        version_actuals = svc.list_actuals(version_id=selected_version.version_id)
    except Exception as exc:
        version_actuals = []
        st.warning(f"读取实绩记录失败：{exc}")
    if version_actuals:
        st.markdown("**已录入实绩（按月份升序）**")
        st.markdown(
            display.markdown_table(
                ["月份", "营业天数", "日客流", "客单价", "月营收", "月总成本", "月净利", "固定成本", "备注"],
                [
                    [
                        str(r.get("month") or "—"),
                        f"{float(r.get('operating_days') or 0):.1f}",
                        f"{float(r.get('actual_daily_customers') or 0):.1f}",
                        f"{float(r.get('actual_aov') or 0):.2f}",
                        display.fmt_money(r.get("actual_monthly_revenue")),
                        display.fmt_money(r.get("actual_monthly_total_cost")),
                        display.fmt_money(r.get("actual_monthly_net_profit")),
                        (
                            display.fmt_money(r.get("actual_fixed_cost"))
                            if r.get("actual_fixed_cost") is not None
                            else "—（按预测固定成本假设）"
                        ),
                        str(r.get("notes") or ""),
                    ]
                    for r in version_actuals
                ],
            )
        )
        del_ids = [str(r.get("actual_id")) for r in version_actuals]
        dcols = st.columns([3, 1])
        with dcols[0]:
            widgets.selectbox("选择要删除的实绩记录", "hist_actual_delete_id", del_ids, default=del_ids[-1])
        with dcols[1]:
            st.button("删除选中实绩", key="hist_actual_delete_btn", on_click=_cb_delete_actual)

        try:
            review = flows.actuals_review_for(selected_version, version_actuals, confirmed_empirical=False)
            latest = review.get("latest") or {}
            emp = review.get("empirical") or {}
            st.markdown("**预测 vs 实绩与四维利润偏差归因**")
            st.markdown(
                display.markdown_table(
                    ["指标", "预测", "实绩", "偏差 / 说明"],
                    [
                        [
                            "月净利（元）",
                            display.fmt_money(latest.get("predicted_profit")),
                            display.fmt_money(latest.get("actual_profit")),
                            f"{display.fmt_money(latest.get('profit_error'))}（{latest.get('bias_direction')}）",
                        ],
                        [
                            "客流与营业天数贡献",
                            "—", "—", display.fmt_money(latest.get("delta_customers")),
                        ],
                        ["客单价贡献", "—", "—", display.fmt_money(latest.get("delta_aov"))],
                        ["变动成本率贡献", "—", "—", display.fmt_money(latest.get("delta_variable_cost_rate"))],
                        ["固定成本贡献", "—", "—", display.fmt_money(latest.get("delta_fixed_cost"))],
                        ["营收结构贡献", "—", "—", display.fmt_money(latest.get("delta_revenue_structure"))],
                        ["口径闭合调整项", "—", "—", display.fmt_money(latest.get("delta_consistency"))],
                        [
                            "恒等式残差 / 是否闭合",
                            "—", "—",
                            f"{float(latest.get('identity_residual') or 0):.6f} 元 / "
                            + ("闭合" if latest.get("closed") else "需检查"),
                        ],
                        [
                            "营收是否落在预测区间",
                            f"{display.fmt_money((latest.get('predicted_revenue_interval') or {}).get('low'))} ~ "
                            f"{display.fmt_money((latest.get('predicted_revenue_interval') or {}).get('high'))}",
                            display.fmt_money((latest.get("actual") or {}).get("monthly_revenue")),
                            "是" if latest.get("within_predicted_interval") else "否",
                        ],
                    ],
                )
            )
            st.info(str(latest.get("diagnosis") or ""))
            fig_wf = charts.profit_variance_waterfall_figure(latest)
            if fig_wf is not None:
                st.plotly_chart(
                    fig_wf,
                    width="stretch",
                    config={"displayModeBar": False},
                    key="hist_chart_actuals_waterfall",
                )
            st.caption(str(latest.get("note") or ""))

            if emp:
                st.markdown("**经验贝叶斯自校准建议（P2-3）**")
                st.markdown(
                    display.markdown_table(
                        ["指标", "结果"],
                        [
                            ["同品类样本数", f"{emp.get('n')} 条（有效比值）"],
                            ["实绩/预测比值中位数", f"{float(emp.get('median_ratio') or 0):.4f}" if emp.get("median_ratio") is not None else "—"],
                            ["收缩后建议系数", f"{float(emp.get('suggested_factor') or 1):.4f}（夹紧 [{emp.get('clamp_min')}, {emp.get('clamp_max')}]）"],
                            ["是否自动生效", "未生效（默认不自动生效）" if not emp.get("applied") else "已按用户显式确认生效（仅本次会话）"],
                        ],
                    )
                )
                st.caption(str(emp.get("note") or ""))
                if emp.get("sufficient_for_suggestion"):
                    confirm_emp = widgets.checkbox(
                        "我确认采用经验贝叶斯建议系数（显式确认；不改写全局 YAML 配置）",
                        "hist_empirical_confirm",
                        False,
                    )
                    if confirm_emp:
                        review = flows.actuals_review_for(
                            selected_version, version_actuals, confirmed_empirical=True
                        )
                        st.success(
                            "已按用户显式确认应用建议系数（effective_factor="
                            f"{float((review.get('empirical') or {}).get('effective_factor') or 1):.4f}，仅本次会话展示）。"
                        )
                else:
                    st.caption(
                        f"当前仅 {emp.get('n')} 条实绩（< 3 条门槛）：暂不展示全局建议按钮，继续积累实绩后再评估。"
                    )
            ref = review.get("reference_store")
            if isinstance(ref, dict):
                st.markdown("**实绩转「我的真实参考店」（reference_store 最高优先级）**")
                st.markdown(
                    display.markdown_table(
                        ["字段", "值"],
                        [
                            ["参考店名称", str(ref.get("store_name") or "—")],
                            ["日均客流（近稳态月均值）", f"{float(ref.get('daily_customers') or 0):.2f} 人/日"],
                            ["客单价", f"{float(ref.get('average_order_value') or 0):.2f} 元"],
                            ["月营收", display.fmt_money(ref.get("monthly_revenue"))],
                            ["同口径客流指数", f"{float(ref.get('traffic_index') or 0):.2f}"],
                            ["说明", str(ref.get("note") or "")],
                        ],
                    )
                )
                st.button(
                    "一键设为我的真实参考店（写回 calc_ref_*，供新选址复用）",
                    key="hist_apply_ref_btn",
                    on_click=_cb_apply_reference_store,
                    type="primary",
                )
            st.session_state["ria_actuals_review_cache"] = review
        except Exception as exc:
            st.warning(f"实绩复盘计算失败：{exc}")
    else:
        st.info("该版本尚未录入投后实绩：请展开上方「录入月度实绩」填写一个月度流水后查看归因与自校准。")

    # ---- 版本对比 ----
    st.subheader("版本对比（2–3 个版本）")
    compare_ids = [v.version_id for v in versions]
    if "hist_compare_select" not in st.session_state:
        st.session_state["hist_compare_select"] = (
            compare_ids[-2:] if len(compare_ids) >= 2 else compare_ids
        )
    widgets.multiselect(
        "选择 2–3 个版本进行对比",
        "hist_compare_select",
        compare_ids,
        default=compare_ids[-2:] if len(compare_ids) >= 2 else compare_ids,
        format_func=_fmt_version,
        max_selections=3,
    )
    st.button("生成对比", key="hist_compare_btn", on_click=_cb_hist_compare, type="primary")
    sections.render_comparison(st.session_state.get("ria_compare_result"), title="对比结果")

    st.button(
        "前往测算与方案对比",
        key="hist_goto_calc_bottom",
        on_click=widgets.goto_view,
        args=(flows.VIEW_NAMES[2],),
    )


__all__ = ["render"]
