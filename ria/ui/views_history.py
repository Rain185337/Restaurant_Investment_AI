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
from ria.ui import display, flows, sections, widgets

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
