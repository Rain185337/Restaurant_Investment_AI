"""视图 2：点位与位置数据（候选点位解析 → 快照查询 → 客群/客流/竞争/可达展示）。"""
from __future__ import annotations

from typing import Any, Optional

import streamlit as st

from ria.contracts import (
    SOURCE_KIND_LABELS,
    CostParams,
    RiaValidationError,
    SiteSnapshot,
    SiteSpec,
    UserProfile,
    snapshot_demographic,
)
from ria.ui import charts, display, flows, widgets

_VIEW = flows.VIEW_NAMES[1]


# ---------------------------------------------------------------------------
# 状态辅助
# ---------------------------------------------------------------------------


def _all_known_sites() -> list[SiteSpec]:
    out: list[SiteSpec] = []
    seen: set[str] = set()
    for key in ("ria_candidates", "ria_saved_sites", "ria_sites_confirmed"):
        for site in st.session_state.get(key) or []:
            if not isinstance(site, SiteSpec):
                continue
            if site.id in seen:
                continue
            seen.add(site.id)
            out.append(site)
    current = st.session_state.get("ria_site")
    if isinstance(current, SiteSpec) and current.id not in seen:
        out.append(current)
    return out


def _candidate_by_id(site_id: Any) -> Optional[SiteSpec]:
    if not site_id:
        return None
    for site in _all_known_sites():
        if site.id == site_id:
            return site
    return None


def _remember_candidate(site: SiteSpec) -> bool:
    saved = list(st.session_state.get("ria_saved_sites") or [])
    if any(existing.id == site.id for existing in saved):
        return False
    saved.append(site)
    st.session_state["ria_saved_sites"] = saved
    return True


def _invalidate_snapshot_dependents() -> None:
    for key in (
        "ria_revenue",
        "ria_calc",
        "ria_profile_rules",
        "ria_report",
        "ria_compare_result",
        "ria_monte_carlo",
        "ria_cashflow_timeline",
    ):
        st.session_state[key] = None


# ---------------------------------------------------------------------------
# 动作（供回调与重试复用）
# ---------------------------------------------------------------------------


def _do_resolve(mode: str, query: str, city: str, type_filter: str) -> bool:
    action = {
        "type": "resolve",
        "mode": mode,
        "query": query,
        "city": city,
        "type_filter": type_filter,
    }
    st.session_state["ria_loc_last_action"] = action
    try:
        candidates = flows.resolve_candidates(
            mode, query, city, "" if type_filter == "不限" else type_filter
        )
    except RiaValidationError as exc:
        st.session_state["ria_loc_error"] = f"位置数据查询失败（参数校验）：{exc}"
        return False
    except Exception as exc:  # RiaUnavailableError 等 → 中文提示，不崩溃
        message = str(exc) or "位置数据服务暂时不可用"
        st.session_state["ria_loc_error"] = f"位置数据查询失败：{message}"
        return False
    st.session_state["ria_candidates"] = candidates
    st.session_state["ria_loc_error"] = ""
    if candidates:
        st.session_state["loc_candidate_select"] = candidates[0].id
        if st.session_state.get("ria_site") is None:
            st.session_state["ria_site"] = candidates[0]
    widgets.push_flash(
        "success",
        f"解析到 {len(candidates)} 个候选点位（来源模式：{flows.mode_to_label(mode)}）。",
    )
    return True


def _do_fetch(mode: str, month: str) -> bool:
    site = st.session_state.get("ria_site")
    st.session_state["ria_loc_last_action"] = {
        "type": "fetch",
        "mode": mode,
        "month": month,
        "site_id": site.id if isinstance(site, SiteSpec) else None,
    }
    if not isinstance(site, SiteSpec):
        st.session_state["ria_loc_error"] = (
            "尚未选择当前点位：请先解析候选点位，并在候选列表中点击「设为当前点位」。"
        )
        return False
    try:
        snapshot = flows.fetch_location_snapshot(mode, site, month)
    except RiaValidationError as exc:
        st.session_state["ria_loc_error"] = f"位置数据查询失败（参数校验）：{exc}"
        st.session_state["ria_snapshot"] = None
        return False
    except Exception as exc:
        message = str(exc) or "位置数据服务暂时不可用"
        st.session_state["ria_loc_error"] = f"位置数据查询失败：{message}"
        st.session_state["ria_snapshot"] = None
        return False
    st.session_state["ria_snapshot"] = snapshot
    cache = dict(st.session_state.get("ria_snapshot_cache") or {})
    cache[site.id] = snapshot
    st.session_state["ria_snapshot_cache"] = cache
    st.session_state["ria_snapshot_month"] = snapshot.month or str(month)
    st.session_state["ria_loc_error"] = ""
    # 新查询的快照是新的点位/月份：清空上一轮实地踩点回填，避免把旧点位数据套到新快照上
    _clear_field_audit_state()
    _invalidate_snapshot_dependents()
    widgets.push_flash(
        "success",
        f"已查询位置数据：{site.name}（统计月份 {st.session_state['ria_snapshot_month']}，"
        f"{display.mock_badge(snapshot.is_mock)}）。",
    )
    return True


# ---------------------------------------------------------------------------
# 回调
# ---------------------------------------------------------------------------


def _cb_resolve() -> None:
    mode = flows.label_to_mode(st.session_state.get("loc_mode_select"))
    _do_resolve(
        mode,
        str(st.session_state.get("loc_query") or ""),
        str(st.session_state.get("loc_city") or ""),
        str(st.session_state.get("loc_type") or "不限"),
    )


def _cb_load_samples() -> None:
    st.session_state["loc_mode_select"] = flows.MOCK_MODE_LABEL
    st.session_state["loc_query"] = ""
    st.session_state["loc_city"] = ""
    st.session_state["loc_type"] = "不限"
    if _do_resolve("mock", "", "", "不限"):
        widgets.push_flash("info", "已载入内置示例候选点（mock，离线示例数据，非实时）。")


def _cb_select_candidate() -> None:
    site = _candidate_by_id(st.session_state.get("loc_candidate_select"))
    if site is None:
        widgets.push_flash("warning", "请先在候选列表中选择一个点位。")
        return
    previous = st.session_state.get("ria_site")
    st.session_state["ria_site"] = site
    _remember_candidate(site)
    if not isinstance(previous, SiteSpec) or previous.id != site.id:
        st.session_state["ria_snapshot"] = None
        _clear_field_audit_state()
        _invalidate_snapshot_dependents()
    st.session_state["ria_loc_error"] = ""
    widgets.push_flash("success", f"已选择当前点位：{site.name}（{display.mock_badge(site.is_mock)}）。")


def _cb_add_candidate() -> None:
    site = _candidate_by_id(st.session_state.get("loc_candidate_select"))
    if site is None:
        widgets.push_flash("warning", "请先在候选列表中选择一个点位。")
        return
    if _remember_candidate(site):
        widgets.push_flash("success", f"已加入候选列表：{site.name}。")
    else:
        widgets.push_flash("info", f"「{site.name}」已在候选列表中。")


def _cb_fetch() -> None:
    mode = flows.label_to_mode(st.session_state.get("loc_mode_select"))
    _do_fetch(mode, str(st.session_state.get("loc_month") or "").strip())


def _cb_retry() -> None:
    last = st.session_state.get("ria_loc_last_action") or {}
    mode = flows.label_to_mode(st.session_state.get("loc_mode_select"))
    if last.get("type") == "fetch":
        month = str(st.session_state.get("loc_month") or last.get("month") or "").strip()
        _do_fetch(mode, month)
    else:
        _do_resolve(
            mode,
            str(st.session_state.get("loc_query") or last.get("query") or ""),
            str(st.session_state.get("loc_city") or last.get("city") or ""),
            str(st.session_state.get("loc_type") or last.get("type_filter") or "不限"),
        )


def _cb_switch_mock() -> None:
    st.session_state["loc_mode_select"] = flows.MOCK_MODE_LABEL
    last = st.session_state.get("ria_loc_last_action") or {}
    if last.get("type") == "fetch" and isinstance(st.session_state.get("ria_site"), SiteSpec):
        month = str(st.session_state.get("loc_month") or last.get("month") or "").strip()
        ok = _do_fetch("mock", month)
    else:
        ok = _do_resolve(
            "mock",
            str(st.session_state.get("loc_query") or last.get("query") or ""),
            str(st.session_state.get("loc_city") or last.get("city") or ""),
            str(st.session_state.get("loc_type") or last.get("type_filter") or "不限"),
        )
    if ok:
        widgets.push_flash("info", "已切换为示例数据（mock，离线）并重试成功。")


# ---------------------------------------------------------------------------
# 快照渲染
# ---------------------------------------------------------------------------


_MATCH_LABELS = {
    "keyword": "关键词匹配",
    "fallback": "无命中（回落全部示例点）",
    "all": "全部示例点",
}


def _match_label(value: Any) -> str:
    if not value:
        return "—"
    return _MATCH_LABELS.get(str(value), str(value))


def _draw_chart(fig: Any, key: str) -> None:
    if fig is None:
        return
    st.plotly_chart(
        fig,
        width="stretch",
        config={"displayModeBar": False},
        key=key,
    )


def _render_distribution(
    title: str, items: list[tuple[str, float]], chart_key: str, *, percent: bool = True
) -> None:
    st.markdown(f"**{title}**")
    if not items:
        st.caption("未提供该项数据。")
        return
    rows = [(name, display.fmt_percent(value) if percent else display.fmt_number(value, 2)) for name, value in items]
    st.markdown(display.markdown_table(["档位", "占比" if percent else "取值"], rows))
    _draw_chart(
        charts.distribution_figure(items, title, percent=percent), chart_key
    )


def _render_snapshot(snapshot: SiteSnapshot) -> None:
    site = snapshot.site
    month = snapshot.month or site.month or st.session_state.get("ria_snapshot_month") or "—"
    st.subheader("位置数据快照")
    st.markdown(
        f"**点位**：{site.name}（{display.store_type_label(site.type)}） ｜ "
        f"**统计月份**：{month} ｜ **数据性质**：{display.mock_badge(snapshot.is_mock)}"
    )
    if snapshot.is_mock:
        st.warning(
            "当前为示例数据（mock，非实时）：不是真实 MCP 返回，仅用于离线演示与验证。"
        )
    else:
        st.success("当前为实时 MCP 数据（按统计月份口径）。")
    st.info(display.INDEX_NOTE)

    st.markdown("**点位信息**")
    st.markdown(display.markdown_table(["字段", "值"], display.site_summary_rows(site)))

    if snapshot.warnings:
        st.markdown("**数据提示（快照）**")
        st.markdown("\n".join(f"- {w}" for w in snapshot.warnings))

    # ---- 客群画像 ----
    st.subheader("客群画像")
    demographics = snapshot.demographics or {}
    visitor = snapshot.visitor_profile or {}
    uv_home = snapshot_demographic(snapshot, "uv_index")
    stats_type_raw = snapshot_demographic(snapshot, "stats_type")
    stats_type = display.STATS_TYPE_LABELS.get(str(stats_type_raw or ""), str(stats_type_raw or "—"))
    uv_visit = visitor.get("uv_index") if isinstance(visitor, dict) else None
    metric_rows = [
        ("常驻客群规模指数（uv_index）", f"{display.fmt_index(uv_home)}（相对指数，不是人数）"),
        ("统计口径（stats_type）", stats_type),
        ("到访客流指数", f"{display.fmt_index(uv_visit)}（相对指数，不是人数）"),
    ]
    for key, label in (("resident_ratio", "居住人口占比"), ("work_ratio", "工作人口占比")):
        val = snapshot_demographic(snapshot, key)
        if val is not None:
            try:
                metric_rows.append((label, display.fmt_percent(float(val))))
            except (TypeError, ValueError):
                metric_rows.append((label, str(val)))
    st.markdown(display.markdown_table(["指标", "取值"], metric_rows))

    age_items = display.distribution_items(display.age_distribution(snapshot, visitor=False))
    _render_distribution("年龄分布（常驻客群）", age_items, "loc_chart_age_home")
    gender_items = display.distribution_items(
        display.gender_distribution(snapshot, visitor=False), display.GENDER_LABELS
    )
    _render_distribution("性别分布（常驻客群）", gender_items, "loc_chart_gender_home")
    cons_items = display.distribution_items(
        (demographics or {}).get("consumption_level"), display.CONSUMPTION_LABELS
    )
    _render_distribution("消费水平（常驻客群）", cons_items, "loc_chart_cons")
    dining_cons_items = display.dining_consumption_items(snapshot)
    _render_distribution("餐饮消费水平（常驻客群）", dining_cons_items, "loc_chart_dining_cons")
    pref_items = display.dining_preference_items(snapshot)
    _render_distribution("餐饮偏好（品类占比）", pref_items, "loc_chart_dining_pref")

    tgi_items = display.tgi_items(snapshot)
    st.markdown("**TGI 目标群体指数（1.0 = 城市基准，非百分比）**")
    if tgi_items:
        st.markdown(
            display.markdown_table(
                ["指标", "TGI"], [(name, display.fmt_number(value, 2)) for name, value in tgi_items]
            )
        )
        _draw_chart(charts.tgi_figure(tgi_items), "loc_chart_tgi")
    else:
        st.caption("未返回 TGI（当前夹具/接口未开启该维度）。")

    # 到访客群（若与常驻不同）
    visit_age = display.distribution_items(display.age_distribution(snapshot, visitor=True))
    visit_gender = display.distribution_items(
        display.gender_distribution(snapshot, visitor=True), display.GENDER_LABELS
    )
    visit_age_home = display.distribution_items(display.age_distribution(snapshot, visitor=False))
    visit_gender_home = display.distribution_items(
        display.gender_distribution(snapshot, visitor=False), display.GENDER_LABELS
    )
    if visitor and (visit_age != visit_age_home or visit_gender != visit_gender_home):
        st.markdown("**到访客群画像（visitor_profile）**")
        if visit_age:
            _render_distribution("年龄分布（到访客群）", visit_age, "loc_chart_age_visit")
        if visit_gender:
            _render_distribution("性别分布（到访客群）", visit_gender, "loc_chart_gender_visit")

    # ---- 日型客流 ----
    st.subheader("日型客流（月均天级指数）")
    daily_rows = display.daily_traffic_rows(snapshot)
    if daily_rows:
        st.markdown(display.markdown_table(["日型", "客流指数（非人数）"], daily_rows))
        _draw_chart(charts.daily_traffic_figure(snapshot), "loc_chart_daily")
        st.caption("指数仅代表相对热度，不是人数；月均天级数据非实时。")
    else:
        st.caption("快照未提供日型客流指数。")

    # ---- 小时客流 ----
    st.subheader("小时客流（月均小时级指数）")
    hourly_items = display.hourly_traffic_items(snapshot)
    if hourly_items:
        st.markdown(
            display.markdown_table(
                ["小时", "客流指数（非人数）"],
                [(f"{hour} 时", display.fmt_index(value)) for hour, value in hourly_items],
            )
        )
        _draw_chart(charts.hourly_traffic_figure(snapshot), "loc_chart_hourly")
        st.caption("指数仅代表相对热度，不是人数；缺失小时不臆造（见快照数据提示）。")
    else:
        st.caption("快照未提供小时客流指数。")

    # ---- 竞争供给 ----
    st.subheader("竞争供给")
    comp = snapshot.competition or {}
    comp_rows = [
        ("分类", str(comp.get("category_name") or comp.get("category_code") or "—")),
        ("统计半径（米）", f"{float(comp.get('radius_m')):,.0f}" if comp.get("radius_m") else "—"),
        ("同类点位数量", str(comp.get("count") if comp.get("count") is not None else "—")),
        (
            "同类点位密度（个/km²）",
            f"{float(comp.get('density_per_km2')):,.2f}" if comp.get("density_per_km2") is not None else "—",
        ),
        ("底层查询数量", str(comp.get("queried_count") if comp.get("queried_count") is not None else "—")),
        ("明细是否截断", "是（底层上限 200 条）" if comp.get("items_truncated") else "否"),
    ]
    st.markdown(display.markdown_table(["指标", "取值"], comp_rows))
    st.caption(
        "点位数量可能包含同一商场分区，不等于独立门店数；竞争强弱仅作温和修正。"
        "点位明细由 poiDetail 控制（默认关闭以节省额度；底层最多 200 条，超出会截断）。"
    )
    items = comp.get("items") or []
    if comp.get("items_truncated"):
        st.warning("点位明细已截断（底层最多返回 200 条）；聚合数量/密度仍可用。")
    if items:
        item_rows = [
            [
                str(item.get("name") or "—"),
                str(item.get("brand") or "—"),
                str(item.get("address") or "—"),
                f"{float(item.get('distance_m')):,.0f}" if item.get("distance_m") is not None else "—",
            ]
            for item in items
            if isinstance(item, dict)
        ]
        st.markdown(display.markdown_table(["名称", "品牌", "地址", "距离（米）"], item_rows))
    else:
        st.caption("未返回点位明细（poiDetail 未开启或夹具未包含）。")

    # ---- 可达圈 ----
    st.subheader("可达圈覆盖")
    reach_data = display.reach_rows(snapshot)
    if reach_data:
        for mode_name, entries in reach_data:
            st.markdown(
                f"- **{mode_name}**：" + "、".join(f"{minutes} {area}" for minutes, area in entries)
            )
        st.caption("可达圈为覆盖面积估算（km²），非人数；不同出行方式分别展示。")
    else:
        st.caption("快照未提供可达圈数据。")

    # ---- 数据来源 ----
    st.subheader("数据来源")
    if snapshot.sources:
        source_rows = []
        for index, source in enumerate(snapshot.sources, start=1):
            source_rows.append(
                [
                    f"S{index}",
                    SOURCE_KIND_LABELS.get(source.kind, source.kind),
                    source.label or "—",
                    source.tool or "—",
                    source.month or "—",
                    display.mock_badge(source.is_mock),
                ]
            )
        st.markdown(
            display.markdown_table(
                ["编号", "来源类型", "标签", "工具", "统计月份", "数据性质"], source_rows
            )
        )
    else:
        st.caption("快照未附带来源记录。")


# ---------------------------------------------------------------------------
# P1-3 实地踩点回填（物业红线 / 微观曝光 / 实测客流）
# ---------------------------------------------------------------------------

_FA_STATUS_OPTIONS = ["unknown", "pass", "fail_blocking", "fail_remediable"]
_FA_STATUS_LABELS = {
    "unknown": "未核实",
    "pass": "通过",
    "fail_blocking": "不可整改硬伤",
    "fail_remediable": "可整改",
}
_FA_MODE_OPTIONS = ["auto", "footfall_funnel", "competitor_ticket"]
_FA_MODE_LABELS = {
    "auto": "自动判断",
    "footfall_funnel": "过路客流漏斗法",
    "competitor_ticket": "竞品小票对标法",
}
_FA_REL_OPTIONS = ["low", "base", "high"]
_FA_REL_LABELS = {"low": "0.70（保守）", "base": "0.85（默认）", "high": "1.00（不折算）"}


def _field_audit_widget_keys() -> list[str]:
    rules = flows.field_audit_rules()
    keys: list[str] = []
    for key in (rules.get("property_checks") or {}):
        keys.append(f"loc_fa_prop_{key}")
    micro = rules.get("micro_exposure") or {}
    for key in (micro.get("weights") or {}):
        keys.append(f"loc_fa_micro_{key}")
    keys.extend(["loc_fa_mode", "loc_fa_footfall", "loc_fa_competitor", "loc_fa_rel_level"])
    return keys


def _clear_field_audit_state() -> None:
    st.session_state["ria_field_audit"] = None
    params = st.session_state.get("ria_params")
    if isinstance(params, CostParams):
        st.session_state["ria_params"] = flows.apply_field_audit_to_params(params, None)
    for key in _field_audit_widget_keys():
        st.session_state.pop(key, None)


def _cb_save_field_audit() -> None:
    rules = flows.field_audit_rules()
    prop_specs = rules.get("property_checks") or {}
    micro_cfg = rules.get("micro_exposure") or {}
    weights = micro_cfg.get("weights") or {}
    props = {
        key: str(st.session_state.get(f"loc_fa_prop_{key}", "unknown"))
        for key in prop_specs
    }
    micro = {
        key: float(st.session_state.get(f"loc_fa_micro_{key}", 0.0) or 0.0)
        for key in weights
    }
    mode_raw = str(st.session_state.get("loc_fa_mode", "auto") or "auto")
    raw = flows.build_field_audit_raw(
        props,
        micro,
        mode=None if mode_raw == "auto" else mode_raw,
        daily_effective_footfall=st.session_state.get("loc_fa_footfall", 0.0),
        competitor_daily_orders=st.session_state.get("loc_fa_competitor", 0.0),
        relative_factor_level=str(st.session_state.get("loc_fa_rel_level", "base") or "base"),
    )
    st.session_state["ria_field_audit"] = raw
    snapshot = st.session_state.get("ria_snapshot")
    if isinstance(snapshot, SiteSnapshot):
        st.session_state["ria_snapshot"] = flows.apply_field_audit_to_snapshot(snapshot, raw)
    params = st.session_state.get("ria_params")
    if isinstance(params, CostParams):
        st.session_state["ria_params"] = flows.apply_field_audit_to_params(params, raw)
    _invalidate_snapshot_dependents()
    if raw is None:
        widgets.push_flash("info", "实地踩点回填为空（未填写物业/曝光/客流计数），已忽略。")
        return
    preview = flows.field_audit_preview(
        raw,
        st.session_state.get("ria_profile") or UserProfile(),
        st.session_state.get("ria_snapshot"),
        store_type=(snapshot.site.type if isinstance(snapshot, SiteSnapshot) else None),
        params=st.session_state.get("ria_params"),
    )
    blocked = bool(((preview or {}).get("property") or {}).get("blocked"))
    if blocked:
        widgets.push_flash(
            "error",
            "已保存实地踩点回填：存在不可整改物业硬伤（一票否决），重新测算后将触发 🔴 红线拦截 PROPERTY_COMPLIANCE_BLOCK。",
        )
    else:
        widgets.push_flash(
            "success",
            "已保存实地踩点回填并写入当前快照，重新测算后生效（field_audit 校准优先级低于参考店、高于品类基准）。",
        )


def _cb_clear_field_audit() -> None:
    raw = None
    st.session_state["ria_field_audit"] = None
    snapshot = st.session_state.get("ria_snapshot")
    if isinstance(snapshot, SiteSnapshot):
        st.session_state["ria_snapshot"] = flows.apply_field_audit_to_snapshot(snapshot, raw)
    params = st.session_state.get("ria_params")
    if isinstance(params, CostParams):
        st.session_state["ria_params"] = flows.apply_field_audit_to_params(params, raw)
    for key in _field_audit_widget_keys():
        st.session_state.pop(key, None)
    _invalidate_snapshot_dependents()
    widgets.push_flash("info", "已清空实地踩点回填（快照与参数中的 field_audit 已移除）。")


def _render_field_audit_form(snapshot: SiteSnapshot) -> None:
    rules = flows.field_audit_rules()
    prop_specs = rules.get("property_checks") or {}
    micro_cfg = rules.get("micro_exposure") or {}
    weights = micro_cfg.get("weights") or {}
    micro_items = micro_cfg.get("items") or {}
    existing = st.session_state.get("ria_field_audit") or {}
    existing_props = existing.get("property_checks") if isinstance(existing.get("property_checks"), dict) else {}
    existing_micro = existing.get("micro_exposure") if isinstance(existing.get("micro_exposure"), dict) else {}

    with st.expander("实地踩点回填（可选：物业红线 / 微观曝光 / 实测客流）", expanded=False):
        st.caption(
            "P1-3 线下踩点闭环：物业硬伤一票否决（不可整改 → 🔴 红线拦截，不因租金低/营收高绕过）；"
            "微观曝光 4 项 1~5 分（3 分 = 中性 1.00）；实测客流可用过路漏斗或竞品小票法；"
            "转化率与权重来自 config/field_audit_rules.yaml（示例假设）。"
        )
        st.markdown("**1) 物业硬件核查（不可整改硬伤一票否决）**")
        pcols = st.columns(2)
        for idx, (key, spec) in enumerate(prop_specs.items()):
            if not isinstance(spec, dict):
                continue
            label = str(spec.get("label") or key) + (
                "（必检）" if spec.get("blocking") else "（关键风险项）"
            )
            default_status = str(existing_props.get(key, "unknown"))
            if default_status not in _FA_STATUS_OPTIONS:
                default_status = "unknown"
            with pcols[idx % 2]:
                widgets.selectbox(
                    label,
                    f"loc_fa_prop_{key}",
                    _FA_STATUS_OPTIONS,
                    default=default_status,
                    format_func=lambda v: _FA_STATUS_LABELS.get(v, v),
                )

        st.markdown("**2) 微观曝光与动线评分（1~5 分，0 = 未评分）**")
        mcols = st.columns(2)
        for idx, key in enumerate(weights):
            item_cfg = micro_items.get(key) if isinstance(micro_items.get(key), dict) else {}
            label = str(item_cfg.get("label") or key) + f"（权重 {float(weights.get(key) or 0):.0%}）"
            default_score = float(existing_micro.get(key, 0.0) or 0.0)
            with mcols[idx % 2]:
                widgets.number_input(
                    label,
                    f"loc_fa_micro_{key}",
                    default_score,
                    min_value=0.0,
                    max_value=5.0,
                    step=1.0,
                    format="%.0f",
                )
        st.caption("提示：4 项都不填（0）时不启用曝光系数；只填部分维度会按已填维度重归一化权重。")

        st.markdown("**3) 实测客流计数（可选，二选一；不填则仅做物业/曝光诊断）**")
        rel_existing = existing.get("relative_factor")
        widgets.selectbox(
            "实地校准模式",
            "loc_fa_mode",
            _FA_MODE_OPTIONS,
            default=str(existing.get("mode") or "auto"),
            format_func=lambda v: _FA_MODE_LABELS.get(v, v),
        )
        widgets.number_input(
            "日均有效过路客流（人/日，过路客流漏斗法）",
            "loc_fa_footfall",
            float(existing.get("daily_effective_footfall") or 0.0),
            min_value=0.0,
            step=100.0,
            format="%.0f",
        )
        widgets.number_input(
            "同商圈竞品门店日单量（单/日，竞品小票对标法）",
            "loc_fa_competitor",
            float(existing.get("competitor_daily_orders") or 0.0),
            min_value=0.0,
            step=10.0,
            format="%.0f",
        )
        widgets.selectbox(
            "竞品相对折算系数（避免新手照抄成熟老店峰值）",
            "loc_fa_rel_level",
            _FA_REL_OPTIONS,
            default=rel_existing if rel_existing in _FA_REL_OPTIONS else "base",
            format_func=lambda v: _FA_REL_LABELS.get(v, v),
        )
        st.caption(
            "过路客流漏斗：日客流 = 日均有效过路客流 ×（昭示捕捉率 × 微观曝光系数）× 进店转化率；"
            "竞品对标：日客流 = 竞品日单量 × 相对折算系数 × 微观曝光系数（区间 ±10%）。"
        )
        bcols = st.columns(2)
        with bcols[0]:
            st.button(
                "保存实地踩点回填并应用到当前快照",
                key="loc_fa_save_btn",
                on_click=_cb_save_field_audit,
            )
        with bcols[1]:
            st.button(
                "清空实地踩点回填",
                key="loc_fa_clear_btn",
                on_click=_cb_clear_field_audit,
            )

        if existing:
            profile = st.session_state.get("ria_profile") or UserProfile()
            preview = flows.field_audit_preview(
                existing,
                profile,
                snapshot,
                store_type=snapshot.site.type,
                params=st.session_state.get("ria_params"),
            )
            if preview:
                rows: list[list[str]] = []
                prop = preview.get("property") or {}
                if prop.get("provided"):
                    if prop.get("blocked"):
                        viol = "、".join(
                            str(v.get("label") or v.get("key")) for v in prop.get("violations") or []
                        )
                        rows.append(["物业硬件核查", f"不可整改硬伤（一票否决）：{viol}", "PROPERTY_COMPLIANCE_BLOCK → 🔴 红线拦截"])
                    else:
                        rows.append(["物业硬件核查", "未发现不可整改硬伤", "必检项通过"])
                micro = preview.get("micro_exposure") or {}
                if micro.get("provided"):
                    rows.append([
                        "微观曝光评分",
                        f"得分 {micro.get('score')}（1~5）→ 系数 {micro.get('factor')}",
                        "3.0 分 = 中性 1.00；范围 [0.75, 1.15]",
                    ])
                dr = preview.get("daily_range")
                dm = preview.get("daily_meta") or {}
                if isinstance(dr, dict):
                    rows.append([
                        "实地客流校准（field_audit）",
                        f"{dr.get('low')} / {dr.get('base')} / {dr.get('high')} 人/日（{dm.get('mode')}）",
                        "保存后重新测算生效；优先级：参考店 > 实地踩点 > 品类基准 > peer > district > 未校准",
                    ])
                if rows:
                    st.markdown(display.markdown_table(["项目", "预览结果", "说明"], rows))
                for warning in preview.get("warnings") or []:
                    st.warning(warning)

# ---------------------------------------------------------------------------
# 视图
# ---------------------------------------------------------------------------


def render() -> None:
    st.header("点位与位置数据")

    mode_label = widgets.selectbox(
        "位置数据来源模式",
        "loc_mode_select",
        [flows.MOCK_MODE_LABEL, flows.MCP_MODE_LABEL],
        default=flows.mode_to_label(flows.default_provider_mode()),
    )
    mode = flows.label_to_mode(mode_label)
    if mode == "mock":
        st.caption(
            "当前模式：示例数据（mock，离线，非实时）——使用内置示例夹具，不访问网络；"
            "指数不是人数。"
        )
    else:
        st.caption(
            "当前模式：实时 MCP（需在 .env 配置 AMAP_MCP_URL / AMAP_MCP_TOKEN；会消耗调用积分）。"
            + display.INDEX_NOTE
        )

    # ---- 解析候选点位 ----
    st.subheader("解析候选点位")
    qcols = st.columns([2, 1, 1])
    with qcols[0]:
        widgets.text_input("地址 / 商圈 / 关键词", "loc_query", default="", placeholder="例如：成都春熙路")
    with qcols[1]:
        widgets.text_input("城市", "loc_city", default="", placeholder="例如：成都")
    with qcols[2]:
        widgets.selectbox(
            "候选点类型筛选（可选）", "loc_type", ["不限", "商场店", "社区店", "街边店"], default="不限"
        )
    rcols = st.columns(2)
    with rcols[0]:
        st.button("解析候选点位", key="loc_resolve_btn", on_click=_cb_resolve, type="primary")
    with rcols[1]:
        st.button("载入内置示例候选点", key="loc_load_samples_btn", on_click=_cb_load_samples)

    # ---- 错误与重试路径 ----
    loc_error = str(st.session_state.get("ria_loc_error") or "")
    if loc_error:
        st.error(loc_error)
        st.caption(
            "可修改参数后点「重试」，或切换到示例数据（mock，离线）；任何情况下演示不会卡死。"
        )
        ecols = st.columns(2)
        with ecols[0]:
            st.button("重试", key="loc_retry_btn", on_click=_cb_retry)
        with ecols[1]:
            st.button(
                "切换为示例数据（mock）并重试",
                key="loc_switch_mock_btn",
                on_click=_cb_switch_mock,
            )

    # ---- 候选点位列表 ----
    candidates = list(st.session_state.get("ria_candidates") or [])
    if candidates:
        st.subheader(f"候选点位（{len(candidates)} 个）")
        by_id = {c.id: c for c in candidates}
        option_ids = [c.id for c in candidates]

        def _fmt_candidate(cid: str) -> str:
            site = by_id.get(cid)
            return display.candidate_label(site) if site is not None else str(cid)

        widgets.selectbox(
            "选择候选点位",
            "loc_candidate_select",
            option_ids,
            default=option_ids[0],
            format_func=_fmt_candidate,
        )
        ccols = st.columns(2)
        with ccols[0]:
            st.button("设为当前点位", key="loc_select_btn", on_click=_cb_select_candidate, type="primary")
        with ccols[1]:
            st.button("加入候选列表", key="loc_add_candidate_btn", on_click=_cb_add_candidate)

        cand_rows = []
        for site in candidates:
            cand_rows.append(
                [
                    site.name or site.id,
                    display.store_type_label(site.type),
                    " / ".join(p for p in (site.city or "", site.business_district or "") if p) or "—",
                    site.address or "—",
                    site.month or "—",
                    display.mock_badge(site.is_mock),
                    _match_label((site.extra or {}).get("match")),
                ]
            )
        st.markdown(
            display.markdown_table(
                ["点位名称", "店型", "城市 / 商圈", "地址", "统计月份", "数据性质", "匹配方式"],
                cand_rows,
            )
        )

    saved_sites = list(st.session_state.get("ria_saved_sites") or [])
    if saved_sites:
        st.markdown("**我的候选列表**")
        st.markdown(
            "\n".join(
                f"- {site.name}（{display.store_type_label(site.type)}，{display.mock_badge(site.is_mock)}）"
                for site in saved_sites
            )
        )

    # ---- 当前点位 ----
    current_site = st.session_state.get("ria_site")
    if isinstance(current_site, SiteSpec):
        st.subheader("当前点位")
        st.markdown(
            display.markdown_table(["字段", "值"], display.site_summary_rows(current_site))
        )

    # ---- 查询位置数据 ----
    st.subheader("查询位置数据")
    widgets.text_input(
        "统计月份（YYYYMM）", "loc_month", default=flows.default_month(), placeholder="例如：202609"
    )
    st.button("查询位置数据", key="loc_fetch_btn", on_click=_cb_fetch, type="primary")
    st.caption("统计月份格式 YYYYMM；参数越界或服务不可用会给出中文提示，可重试或切换示例数据。")

    snapshot = st.session_state.get("ria_snapshot")
    if isinstance(snapshot, SiteSnapshot):
        _render_snapshot(snapshot)
        _render_field_audit_form(snapshot)
    else:
        st.info("尚未查询位置数据：请选择当前点位后点击「查询位置数据」。")

    st.button(
        "下一步：前往测算与方案对比",
        key="location_goto_calc",
        on_click=widgets.goto_view,
        args=(flows.VIEW_NAMES[2],),
    )


__all__ = ["render"]
