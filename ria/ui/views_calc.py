"""视图 3：测算与方案对比（分组参数表单 → 位置营收 → 画像规则 → 测算 → 保存 → 对比）。"""
from __future__ import annotations

import copy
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
    for key in (
        "ria_revenue", "ria_calc", "ria_profile_rules", "ria_report", "ria_compare_result",
        "ria_site_ranking", "ria_screen_candidates", "ria_lifecycle",
    ):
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
    for key in ("ria_revenue", "ria_calc", "ria_profile_rules", "ria_report", "ria_site_ranking", "ria_screen_candidates", "ria_lifecycle"):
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
            site_ranking=st.session_state.get("ria_site_ranking"),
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


def _cb_run_screening() -> None:
    """P2-1 多候选点位一键批量筛选回调（复用缓存/示例快照，不直接联网）。"""
    selected = [str(x) for x in (st.session_state.get("calc_batch_select") or [])]
    if len(selected) < 2:
        widgets.push_flash("error", "请至少选择 2 个候选点位再进行批量筛选。")
        return
    site_map = st.session_state.get("ria_screen_options") or {}
    profile = st.session_state.get("ria_profile") or UserProfile()
    base_params = st.session_state.get("ria_params")
    if not isinstance(base_params, CostParams):
        widgets.push_flash("error", "当前没有可用的测算参数，请先完成参数表单。")
        return
    current_snap = st.session_state.get("ria_snapshot")
    cache = dict(st.session_state.get("ria_snapshot_cache") or {})
    if isinstance(current_snap, SiteSnapshot):
        cache[current_snap.site.id] = current_snap
    month = str(
        st.session_state.get("ria_snapshot_month")
        or st.session_state.get("loc_month")
        or flows.default_month()
    )
    candidate_items: list[tuple[SiteSnapshot, CostParams]] = []
    try:
        for sid in selected:
            site = site_map.get(sid)
            if not isinstance(site, SiteSpec):
                widgets.push_flash("error", f"候选点位不存在：{sid}")
                return
            snap = cache.get(sid)
            if not isinstance(snap, SiteSnapshot):
                # 仅 mock 模式允许离线补取示例快照；真实 MCP 必须已有缓存，避免批量消耗积分
                if flows.default_provider_mode() == "mock" or (
                    isinstance(current_snap, SiteSnapshot) and current_snap.is_mock
                ):
                    try:
                        snap = flows.fetch_location_snapshot("mock", site, month)
                        cache[sid] = snap
                    except Exception as exc:
                        widgets.push_flash("error", f"获取示例快照失败（{site.name}）：{exc}")
                        return
                else:
                    widgets.push_flash(
                        "error",
                        f"候选点「{site.name}」尚无缓存快照：真实 MCP 模式下请先在「点位与位置数据」查询并缓存，"
                        "避免批量筛选重复消耗调用积分。",
                    )
                    return
            # 剥离单点专属的 field_audit（当前点位的踩点数据保留在其自身 snapshot.extra["field_audit"] 中），
            # 防止点位 A 的实地踩点硬伤/实测客流通过 base_params 污染点位 B/C。
            par = flows.apply_field_audit_to_params(copy.deepcopy(base_params), None)
            if site.type:
                par.store_type = site.type
            candidate_items.append((snap, par))
        ref_store = None
        if st.session_state.get("calc_use_ref"):
            ref_store = flows.make_reference_store(
                st.session_state.get("calc_ref_customers", 0.0),
                st.session_state.get("calc_ref_index", 0.0),
                st.session_state.get("calc_ref_aov", 0.0),
            )
        result = flows.screen_sites(candidate_items, profile, reference_store=ref_store)
    except RiaValidationError as exc:
        widgets.push_flash("error", f"多候选点位批量筛选失败：{exc}")
        return
    except Exception as exc:
        widgets.push_flash("error", f"多候选点位批量筛选失败：{exc}")
        return
    st.session_state["ria_snapshot_cache"] = cache
    st.session_state["ria_site_ranking"] = result["site_ranking"]
    st.session_state["ria_screen_candidates"] = result["candidates"]
    widgets.push_flash(
        "success",
        f"已完成 {len(candidate_items)} 个候选点位批量筛选（门禁优先排序 + 帕累托前沿；结果可在下方查看并带入报告）。",
    )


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

    # ---- P1 诊断：实地踩点回填 / 产能上限 / 双渠道拆分 ----
    p1_rows: list[list[str]] = []
    fa = extra.get("field_audit")
    if isinstance(fa, dict) and fa.get("provided"):
        prop = fa.get("property") if isinstance(fa.get("property"), dict) else {}
        if prop.get("provided"):
            if prop.get("blocked"):
                viol = "、".join(
                    str(v.get("label") or v.get("key")) for v in prop.get("violations") or []
                )
                p1_rows.append(["物业硬件核查", f"不可整改硬伤（一票否决）：{viol}", "PROPERTY_COMPLIANCE_BLOCK → 🔴 红线拦截"])
            else:
                tail = ""
                if prop.get("remediable"):
                    tail += "；可整改：" + "、".join(str(v.get("label") or v.get("key")) for v in prop.get("remediable") or [])
                if prop.get("key_risks"):
                    tail += "；关键风险：" + "、".join(str(v.get("label") or v.get("key")) for v in prop.get("key_risks") or [])
                if prop.get("missing_required"):
                    tail += "；未核实必检项：" + "、".join(str(x) for x in prop.get("missing_required") or [])
                p1_rows.append(["物业硬件核查", "未触发一票否决" + tail, "实地踩点回填（P1-3）"])
        micro = fa.get("micro_exposure") if isinstance(fa.get("micro_exposure"), dict) else {}
        if micro.get("provided"):
            p1_rows.append([
                "微观曝光评分",
                f"得分 {micro.get('score')} → 修正系数 {micro.get('factor')}"
                + ("（已温和修正日客流）" if fa.get("exposure_will_apply") else ""),
                "实地踩点回填（P1-3）",
            ])
        dr = fa.get("daily_range")
        dm = fa.get("daily_meta") if isinstance(fa.get("daily_meta"), dict) else {}
        if isinstance(dr, dict):
            p1_rows.append([
                "实地客流校准（field_audit）",
                f"{dr.get('low')} / {dr.get('base')} / {dr.get('high')} 人/日（{dm.get('mode')}）",
                "实地踩点回填（P1-3；不重复乘竞争/可达修正）",
            ])
    cap = extra.get("capacity")
    if isinstance(cap, dict) and cap.get("available"):
        limiting = {"area": "面积", "employee": "员工数", "area_and_employee": "面积与员工数"}.get(
            str(cap.get("limiting_factor") or ""), "面积/员工"
        )
        p1_rows.append([
            "门店日产能上限（Q_max）",
            f"{cap.get('max_daily_orders')} 单/日（限制因素：{limiting}）｜ 中位利用率 {float(cap.get('utilization_ratio') or 0):.0%}"
            f" ｜ 中位 {cap.get('daily_customers_base')} / 高档 {cap.get('daily_customers_high')} 人/日"
            f" ｜ 状态：{cap.get('exceeded')}"
            + ("（已按上限封顶）" if cap.get("capped") else "（仅诊断预警）"),
            "门店产能上限模型假设（config/category_profiles.yaml::capacity）",
        ])
    else:
        p1_rows.append([
            "门店日产能上限（Q_max）",
            "未计算（需补充门店面积或员工数）",
            "config/category_profiles.yaml::capacity",
        ])
    ch = extra.get("channels")
    if isinstance(ch, dict) and ch.get("enabled"):
        p1_rows.append([
            "双渠道拆分（堂食 + 外卖）",
            f"外卖占比 {float(ch.get('delivery_share') or 0):.0%} ｜ 外卖客单价系数 ×{float(ch.get('delivery_aov_multiplier') or 1):.2f}"
            f" ｜ 骑行可达修正 ×{float(ch.get('bike_reach_factor') or 1):.3f}"
            f"（骑行面积 {ch.get('bike_area_km2')} km²）",
            "双渠道渠道参数（config/category_profiles.yaml::channel_defaults）",
        ])
        p1_rows.append([
            "双渠道营收 / 履约成本口径",
            f"日单量 堂食 {ch.get('dine_in_daily_orders'):.1f} / 外卖 {ch.get('delivery_daily_orders'):.1f} 单 ｜ "
            f"外卖月营收 {display.fmt_money(ch.get('monthly_delivery_revenue'))}"
            f"（占 {float(ch.get('delivery_revenue_share') or 0):.0%}）｜ 外卖佣金率 {float(ch.get('delivery_commission_rate') or 0):.1%}"
            f"（仅外卖计提）｜ 单均包材 {float(ch.get('packaging_cost_per_order') or 0):.2f} 元/单",
            "双渠道模型口径（P1-1）",
        ])
    if p1_rows:
        st.markdown("**产能与双渠道 / 实地踩点诊断（P1）**")
        st.markdown(display.markdown_table(["项目", "结果", "口径 / 来源"], p1_rows))
        st.caption("产能上限仅诊断预警（勾选「产能封顶」后才截断日客流）；双渠道与实地踩点均为模型/实测假设，需实地核实。")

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

    # ---- P1 双渠道 / 产能上限 / 淡旺季季节系数（默认关闭，不影响 P0 基线数字） ----
    profile_store_type = (
        getattr(profile, "store_type", None)
        or getattr(params, "store_type", None)
        or ""
    )
    try:
        ch_defaults = flows.channel_defaults_for(profile, profile_store_type)
    except Exception:
        ch_defaults = {
            "category_key": "generic",
            "default_delivery_share": 0.30,
            "delivery_aov_multiplier": 1.10,
            "delivery_commission_rate_default": 0.19,
            "packaging_cost_per_order": 1.80,
            "max_orders_per_sqm_day": 8.0,
            "max_orders_per_employee_day": 90.0,
        }
    with st.expander("双渠道 / 产能上限 / 淡旺季（P1；默认关闭，不改动 P0 基线数字）", expanded=False):
        channel_enabled = widgets.checkbox(
            "启用双渠道营收与成本联动（堂食 + 外卖；平台佣金仅对外卖营收计提、包材按外卖单量计）",
            "calc_channel_enabled",
            False,
        )
        ccols1 = st.columns(2)
        with ccols1[0]:
            channel_share_pct = widgets.number_input(
                "外卖订单占比（%）",
                "calc_channel_share_pct",
                round(float(ch_defaults["default_delivery_share"]) * 100.0, 1),
                min_value=0.0,
                max_value=100.0,
                step=5.0,
                format="%.1f",
            )
        with ccols1[1]:
            channel_aov_mult = widgets.number_input(
                "外卖客单价系数（相对堂食）",
                "calc_channel_aov_mult",
                float(ch_defaults["delivery_aov_multiplier"]),
                min_value=0.5,
                max_value=3.0,
                step=0.05,
                format="%.2f",
            )
        ccols2 = st.columns(2)
        with ccols2[0]:
            channel_commission_pct = widgets.number_input(
                "外卖平台有效扣点（%，仅外卖营收）",
                "calc_channel_commission_pct",
                round(float(ch_defaults["delivery_commission_rate_default"]) * 100.0, 1),
                min_value=0.0,
                max_value=100.0,
                step=1.0,
                format="%.1f",
            )
        with ccols2[1]:
            channel_packaging = widgets.number_input(
                "单均外卖包材费（元/单）",
                "calc_channel_packaging",
                float(ch_defaults["packaging_cost_per_order"]),
                min_value=0.0,
                max_value=50.0,
                step=0.1,
                format="%.2f",
            )
        cap_at_capacity = widgets.checkbox(
            "启用产能上限封顶（日客流超过 Q_max 时截断；默认仅诊断预警并触发 CAPACITY_EXCEEDED）",
            "calc_cap_at_capacity",
            False,
        )
        st.caption(
            f"品类渠道默认：{ch_defaults.get('category_key')}（外卖占比 "
            f"{float(ch_defaults['default_delivery_share']) * 100:.0f}%；产能参考 面积×"
            f"{float(ch_defaults['max_orders_per_sqm_day']):g} 单/㎡·日、员工×"
            f"{float(ch_defaults['max_orders_per_employee_day']):g} 单/人·日；"
            "骑行可达圈来自位置快照 reach.bike，修正范围 [0.85, 1.15]）。"
        )
        season_enabled = widgets.checkbox(
            "启用淡旺季 12 个月季节系数与爬坡期逐月现金流时间轴（SEASONAL_CASH_CRUNCH）",
            "calc_season_enabled",
            False,
        )
        opening_month = widgets.number_input(
            "开业月份（1~12 月；用于对齐 12 个月季节系数）",
            "calc_opening_month",
            4.0,
            min_value=1.0,
            max_value=12.0,
            step=1.0,
            format="%.0f",
        )
        st.caption(
            "季节系数来自 config/category_profiles.yaml（12 个月算术均值 = 1.0）；"
            "淡旺季与爬坡叠加后最大累计经营现金缺口超过流动资金时触发 SEASONAL_CASH_CRUNCH。"
        )
    channel_model = flows.channel_model_from_inputs(
        profile,
        profile_store_type,
        enabled=channel_enabled,
        delivery_share_pct=channel_share_pct,
        delivery_aov_multiplier=channel_aov_mult,
        delivery_commission_rate_pct=channel_commission_pct,
        packaging_cost_per_order=channel_packaging,
        cap_at_capacity=cap_at_capacity,
    )
    params = flows.apply_channel_model(params, channel_model)
    season_cfg = flows.seasonality_from_inputs(season_enabled, opening_month)
    params = flows.apply_seasonality(params, season_cfg)

    # ---- P2-2 租约与加盟合同生命周期（默认关闭；预填行业常见参考 36 个月/1 个月免租/5% 递增）----
    contract_defaults = flows.contract_defaults()
    lc_defaults = contract_defaults.get("lease") or {}
    fr_defaults = contract_defaults.get("franchise") or {}
    with st.expander(
        "租约与加盟合同生命周期（P2-2；默认关闭，启用后测算免租期/递增/抽成取高/NPV/IRR 与合同风险）",
        expanded=False,
    ):
        st.caption(
            "以下预填值为行业常见参考（示例假设，非官方统计）：租期 36 个月、装修期 2 个月、免租 1 个月、"
            "年递增 5%；启用后才进入生命周期现金流与合同风险规则，不启用时与 P0/P1 结果逐位一致。"
        )
        lcols = st.columns(3)
        with lcols[0]:
            lease_enabled = widgets.checkbox(
                "启用租约生命周期（lease_contract）", "calc_lease_enabled", False
            )
        with lcols[1]:
            franchise_enabled = widgets.checkbox(
                "启用加盟合同体检（franchise_contract）", "calc_fr_enabled", False
            )
        with lcols[2]:
            discount_pct = widgets.number_input(
                "年化折现率（%，用于 NPV）",
                "calc_lease_discount_pct",
                float(contract_defaults.get("discount_rate_annual", 0.08)) * 100.0,
                min_value=0.0,
                max_value=50.0,
                step=0.5,
                format="%.2f",
            )
        lrow1 = st.columns(4)
        with lrow1[0]:
            lease_term = widgets.number_input(
                "租期（月）", "calc_lease_term", int(lc_defaults.get("lease_term_months", 36)),
                min_value=1.0, max_value=120.0, step=1.0, format="%.0f",
            )
        with lrow1[1]:
            lease_dec = widgets.number_input(
                "装修期（月）", "calc_lease_dec", float(lc_defaults.get("pre_open_decoration_months", 2)),
                min_value=0.0, max_value=24.0, step=0.5, format="%.1f",
            )
        with lrow1[2]:
            lease_free = widgets.number_input(
                "免租期（月）", "calc_lease_free", float(lc_defaults.get("rent_free_months", 1)),
                min_value=0.0, max_value=24.0, step=0.5, format="%.1f",
            )
        with lrow1[3]:
            lease_esc_pct = widgets.number_input(
                "年租金递增（%）", "calc_lease_escalation_pct",
                float(lc_defaults.get("annual_escalation_rate", 0.05)) * 100.0,
                min_value=0.0, max_value=50.0, step=0.5, format="%.2f",
            )
        lrow2 = st.columns(4)
        with lrow2[0]:
            lease_pct_rent_pct = widgets.number_input(
                "商场抽成率（%，与保底取高）", "calc_lease_pct_rent",
                float(lc_defaults.get("percentage_rent_rate", 0.0)) * 100.0,
                min_value=0.0, max_value=50.0, step=0.5, format="%.2f",
            )
        with lrow2[1]:
            lease_property_fee = widgets.number_input(
                "独立物业费（元/月）", "calc_lease_property_fee",
                float(lc_defaults.get("property_fee_per_month", 0.0)),
                min_value=0.0, step=100.0, format="%.0f",
            )
        with lrow2[2]:
            lease_renewal_fee = widgets.number_input(
                "年度续约/管理费（元/年）", "calc_lease_renewal_fee",
                float(lc_defaults.get("annual_renewal_fee", 0.0)),
                min_value=0.0, step=500.0, format="%.0f",
            )
        with lrow2[3]:
            lease_renov_cost = widgets.number_input(
                "强制翻新成本（元）", "calc_lease_renov_cost",
                float(lc_defaults.get("renovation_cost", 0.0)),
                min_value=0.0, step=1000.0, format="%.0f",
            )
        lrow3 = st.columns(3)
        with lrow3[0]:
            lease_renov_cycle = widgets.number_input(
                "强制翻新周期（月，0=不翻新）", "calc_lease_renov_cycle",
                float(lc_defaults.get("mandatory_renovation_cycle_months", 0)),
                min_value=0.0, max_value=120.0, step=1.0, format="%.0f",
            )
        with lrow3[1]:
            lease_deposit_refundable = widgets.checkbox(
                "租期末退还租金押金", "calc_lease_deposit_refundable",
                bool(lc_defaults.get("deposit_refundable_at_end", True)),
            )
        with lrow3[2]:
            lease_free_covers_property = widgets.checkbox(
                "免租期同时免物业费", "calc_lease_free_covers_property",
                bool(lc_defaults.get("rent_free_covers_property", True)),
            )
        frow = st.columns(4)
        with frow[0]:
            fr_auth = widgets.number_input(
                "加盟授权期（月）", "calc_fr_auth_months",
                int(fr_defaults.get("authorization_months", 36)),
                min_value=1.0, max_value=120.0, step=1.0, format="%.0f",
            )
        with frow[1]:
            fr_radius = widgets.number_input(
                "区域保护半径（米，0=无保护）", "calc_fr_radius",
                float(fr_defaults.get("protection_radius_m", 500)),
                min_value=0.0, max_value=5000.0, step=50.0, format="%.0f",
            )
        with frow[2]:
            fr_markup_pp = widgets.number_input(
                "强制供应链加价（百分点，如 4 = +4pp）", "calc_fr_markup_pp",
                float(fr_defaults.get("supply_chain_markup_pp", 0.0)) * 100.0,
                min_value=0.0, max_value=50.0, step=0.5, format="%.2f",
            )
        with frow[3]:
            fr_renewal = widgets.number_input(
                "加盟年度管理/续约费（元/年，与租约择一）", "calc_fr_renewal_fee",
                float(fr_defaults.get("annual_renewal_fee", 0.0)),
                min_value=0.0, step=500.0, format="%.0f",
            )
        frow2 = st.columns(4)
        with frow2[0]:
            fr_renov_cost = widgets.number_input(
                "加盟强制翻新成本（元）", "calc_fr_renov_cost",
                float(fr_defaults.get("renovation_cost", 0.0)),
                min_value=0.0, step=1000.0, format="%.0f",
            )
        with frow2[1]:
            fr_renov_cycle = widgets.number_input(
                "加盟强制翻新周期（月）", "calc_fr_renov_cycle",
                float(fr_defaults.get("mandatory_renovation_cycle_months", 0)),
                min_value=0.0, max_value=120.0, step=1.0, format="%.0f",
            )
        with frow2[2]:
            fr_deposit = widgets.number_input(
                "品牌履约押金（元）", "calc_fr_deposit",
                float(fr_defaults.get("franchise_deposit", 0.0)),
                min_value=0.0, step=1000.0, format="%.0f",
            )
        with frow2[3]:
            fr_deposit_nonrefund = widgets.checkbox(
                "品牌履约押金不可退还", "calc_fr_deposit_nonrefund",
                bool(fr_defaults.get("deposit_non_refundable", False)),
            )
    lease_contract = flows.lease_contract_from_inputs(
        bool(lease_enabled),
        {
            "lease_term_months": lease_term,
            "pre_open_decoration_months": lease_dec,
            "rent_free_months": lease_free,
            "annual_escalation_rate": float(lease_esc_pct) / 100.0,
            "percentage_rent_rate": float(lease_pct_rent_pct) / 100.0,
            "property_fee_per_month": lease_property_fee,
            "annual_renewal_fee": lease_renewal_fee,
            "mandatory_renovation_cycle_months": lease_renov_cycle,
            "renovation_cost": lease_renov_cost,
            "deposit_refundable_at_end": bool(lease_deposit_refundable),
            "rent_free_covers_property": bool(lease_free_covers_property),
            "discount_rate_annual": float(discount_pct) / 100.0,
        },
    )
    franchise_contract = flows.franchise_contract_from_inputs(
        bool(franchise_enabled),
        {
            "authorization_months": fr_auth,
            "protection_radius_m": fr_radius,
            "supply_chain_markup_pp": float(fr_markup_pp) / 100.0,
            "mandatory_renovation_cycle_months": fr_renov_cycle,
            "renovation_cost": fr_renov_cost,
            "annual_renewal_fee": fr_renewal,
            "deposit_non_refundable": bool(fr_deposit_nonrefund),
            "franchise_deposit": fr_deposit,
        },
    )
    params = flows.apply_contracts(params, lease_contract, franchise_contract)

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
                "单点客流仍需参考店或实地计数核实。指数为相对指数、非人数、非实时。"
            )
    else:
        st.info(
            "尚未查询点位快照：可在「点位与位置数据」查询后再估算位置驱动营收；"
            "当前可直接使用手动日客流/客单价参数测算。"
        )

    # P1-1：把 estimate 解析出的双渠道参数（含骑行可达修正）同步给计算引擎，保证佣金/包材口径一致
    if est is not None:
        params = flows.sync_channel_model(params, est)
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
        # ---- P0-4 三层决策门禁 / 逆向底线 / 招商口径核验（P1：传入蒙特卡洛结果与报告口径一致） ----
        st.subheader("决策门禁与逆向底线（P0-4）")
        try:
            try:
                mc_for_gate = flows.monte_carlo_for(profile, effective_params, calc, est)
            except Exception:
                mc_for_gate = None
            st.session_state["ria_monte_carlo"] = mc_for_gate
            try:
                lifecycle_for_gate = flows.lifecycle_for(effective_params, calc, est, profile)
            except Exception as exc:
                lifecycle_for_gate = None
                st.warning(f"租约/加盟合同生命周期模拟失败（不影响确定性测算）：{exc}")
            st.session_state["ria_lifecycle"] = lifecycle_for_gate
            support = flows.decision_support_for(
                profile,
                calc,
                est,
                snapshot if isinstance(snapshot, SiteSnapshot) else None,
                effective_params,
                unconfirmed_fields=st.session_state.get("ria_pending_fields") or [],
                monte_carlo=mc_for_gate,
                lifecycle=(
                    lifecycle_for_gate
                    if isinstance(lifecycle_for_gate, dict) and lifecycle_for_gate.get("enabled")
                    else None
                ),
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

    # ---- P2-2 租约与加盟合同生命周期结果（仅启用时展示） ----
    lifecycle_state = st.session_state.get("ria_lifecycle")
    if isinstance(lifecycle_state, dict) and lifecycle_state.get("enabled"):
        st.subheader("租约与加盟合同生命周期（P2-2）")
        lc = lifecycle_state
        pb_m = lc.get("lifecycle_payback_month")
        ratio = lc.get("lease_coverage_ratio")
        irr = lc.get("irr_annual")
        lc_rows = [
            [
                "租期 / 装修期 / 免租期（月）",
                f"{lc.get('lease_term_months')} / {float(lc.get('pre_open_decoration_months') or 0):g} / "
                f"{float(lc.get('rent_free_months') or 0):g}",
                "config/contract_rules.yaml + 回填条款",
            ],
            [
                "开业前空烧（元）",
                f"{display.fmt_money(lc.get('pre_open_cash_burn'))}（租金 {display.fmt_money(lc.get('pre_open_rent_burn'))}）",
                "装修期超免租期租金 + 独立物业费",
            ],
            [
                "生命周期真实回本 / 租期覆盖比",
                (
                    (f"{float(pb_m):.2f} 个月" if pb_m is not None else "租期内不可回本")
                    + " / "
                    + (f"{float(ratio):.2f}" if ratio is not None else "—")
                ),
                "租期 ÷ 真实回本月数（<1 表示租期内未回本）",
            ],
            [
                "回本后剩余盈利窗口",
                f"{float(lc.get('post_payback_profit_months') or 0):.2f} 个月"
                + ("" if lc.get("payback_within_lease") else "（租期内尚未回本）"),
                f"门槛 {flows.contract_rules_config().get('lease_risks', {}).get('min_post_payback_profit_months', 6)} 个月",
            ],
            [
                "租期累计净收益（不含 / 含退押金）",
                f"{display.fmt_money(lc.get('lease_term_net_profit'))} / "
                f"{display.fmt_money(lc.get('lease_term_net_profit_with_deposit'))}",
                "经营期累计现金流（未扣初始投入）",
            ],
            [
                "NPV / 年化 IRR",
                f"{display.fmt_money(lc.get('npv'))} / "
                + (f"{float(irr):.1%}" if irr is not None else "—（无有效实根）"),
                f"年化折现率 {float(lc.get('discount_rate_annual') or 0):.1%}；纯标准库二分法",
            ],
            [
                "峰值总资金需求（元）",
                f"{display.fmt_money(lc.get('peak_total_cash_need'))}（经营谷底缺口 {display.fmt_money(lc.get('peak_operating_deficit'))}）",
                "初始投入 + 开业前空烧 + 经营累计谷底",
            ],
        ]
        st.markdown(display.markdown_table(["项目", "结果", "口径"], lc_rows))
        if lc.get("warnings"):
            for warning in lc.get("warnings") or []:
                st.caption(f"- {warning}")
        st.caption("合同生命周期为逐月确定性推算（含淡旺季/爬坡/递增/抽成/续约/翻新），合同条款为回填假设，不构成承诺，需按真实文本核实。")

    # ---- P1 概率压力测试（蒙特卡洛）与淡旺季现金流（P1-2 / P1-1） ----
    if calc is not None:
        st.subheader("概率压力测试与淡旺季现金流（P1）")
        mc = st.session_state.get("ria_monte_carlo")
        if not isinstance(mc, dict):
            try:
                mc = flows.monte_carlo_for(profile, effective_params, calc, est)
            except Exception as exc:  # 展示失败不阻断主流程
                mc = None
                st.warning(f"蒙特卡洛模拟失败（不影响上方确定性测算）：{exc}")
            st.session_state["ria_monte_carlo"] = mc
        if isinstance(mc, dict):
            st.markdown(
                f"**蒙特卡洛模拟（{mc.get('n_trials')} 次，seed={mc.get('seed')}）**："
                f"首年累计经营亏损概率 **{float(mc.get('first_year_loss_prob') or 0):.1%}**"
                f"（警戒线 25% / 40%）；首年流动资金击穿概率 **{float(mc.get('cash_crunch_prob') or 0):.1%}**"
                f"（警戒线 30% / 50%）。"
            )
            rec_prob = mc.get("recoverable_prob")
            if rec_prob is None:
                rec_prob = max(0.0, 1.0 - float(mc.get("unrecoverable_prob") or 0.0))
            ov_p50 = mc.get("payback_overall_p50")
            ov_p90 = mc.get("payback_overall_p90")
            mc_rows = [
                [
                    "稳态月净利 P10 / P50 / P90",
                    f"{display.fmt_money(mc.get('profit_p10'))} / {display.fmt_money(mc.get('profit_p50'))} / {display.fmt_money(mc.get('profit_p90'))}",
                ],
                ["稳态月亏损概率", f"{float(mc.get('monthly_loss_prob') or 0):.1%}"],
                [
                    "首年累计经营利润 P10 / P50 / P90",
                    f"{display.fmt_money(mc.get('first_year_profit_p10'))} / {display.fmt_money(mc.get('first_year_profit_p50'))} / {display.fmt_money(mc.get('first_year_profit_p90'))}",
                ],
                ["首年累计经营亏损概率", f"{float(mc.get('first_year_loss_prob') or 0):.1%}"],
                [
                    "回本周期 P50 / P90（全样本，月）",
                    f"{ov_p50 if ov_p50 is not None else '不可回本'} / "
                    f"{ov_p90 if ov_p90 is not None else '不可回本'}",
                ],
                [
                    f"回本周期 P50 / P90（仅可回本样本，占比 {float(rec_prob):.1%}，月）",
                    f"{mc.get('payback_p50') if mc.get('payback_p50') is not None else '—'} / "
                    f"{mc.get('payback_p90') if mc.get('payback_p90') is not None else '—'}",
                ],
                [
                    "不可回本概率 / 阈值内回本概率",
                    f"{float(mc.get('unrecoverable_prob') or 0):.1%} / "
                    f"{float(mc.get('payback_within_threshold_prob') or 0):.1%}"
                    f"（阈值 {float(mc.get('threshold_months') or 0):.0f} 个月）",
                ],
                ["首年流动资金击穿概率", f"{float(mc.get('cash_crunch_prob') or 0):.1%}"],
            ]
            st.markdown(display.markdown_table(["概率指标", "结果"], mc_rows))
            for idx, (kind, title) in enumerate(
                (
                    ("steady_profit", "稳态月净利分布"),
                    ("first_year_profit", "首年累计经营利润分布"),
                    ("payback", "回本周期分布（可回本样本）"),
                )
            ):
                fig = charts.monte_carlo_figure(mc, kind)
                if fig is not None:
                    st.markdown(f"**{title}**")
                    st.plotly_chart(
                        fig,
                        width="stretch",
                        config={"displayModeBar": False},
                        key=f"calc_chart_mc_{idx}",
                    )
            st.caption(
                "模拟概率基于所设输入分布假设（日客流/客单价/食材成本率/初始投入超支/外卖占比联合抽样，固定种子可复现），"
                "不是真实发生概率，也不构成投资建议。"
            )

        if season_cfg:
            try:
                timeline = flows.cashflow_timeline_for(
                    effective_params, calc, est, profile=profile
                )
            except Exception as exc:
                timeline = None
                st.warning(f"淡旺季现金流模拟失败（不影响上方确定性测算）：{exc}")
            st.session_state["ria_cashflow_timeline"] = timeline
            if isinstance(timeline, dict):
                pb = timeline.get("seasonal_payback_month")
                st.markdown(
                    f"**淡旺季 + 爬坡期现金流**（开业月份 {timeline.get('opening_month')} 月；季节系数来源："
                    f"{timeline.get('seasonality_source')}）：含淡旺季累计回本 "
                    + (f"{float(pb):.2f} 个月" if pb is not None else "600 个月内未转正")
                    + f"；最大累计经营现金缺口 {display.fmt_money(timeline.get('peak_operating_deficit'))}"
                    + ("（已超过流动资金）" if timeline.get("working_capital_breached") else "（在流动资金可覆盖范围内）")
                )
                cyc_rows = [
                    ["开业月份", f"{int(timeline.get('opening_month') or 1)} 月"],
                    [
                        "12 个月季节系数",
                        "[" + ", ".join(f"{x:g}" for x in (timeline.get("seasonality_curve") or [])) + "]",
                    ],
                    [
                        "含爬坡 + 淡旺季累计回本",
                        f"{float(pb):.2f} 个月" if pb is not None else "600 个月内未转正",
                    ],
                    ["最大累计经营现金缺口", display.fmt_money(timeline.get("peak_operating_deficit"))],
                    [
                        "现金流谷底",
                        (
                            f"第 {timeline.get('trough_month')} 个经营月（{timeline.get('trough_calendar_month')} 月）"
                            if timeline.get("trough_month") is not None
                            else "未出现累计经营现金缺口"
                        ),
                    ],
                    [
                        "流动资金 / 是否击穿",
                        f"{display.fmt_money(timeline.get('working_capital'))} / "
                        + ("已击穿（SEASONAL_CASH_CRUNCH）" if timeline.get("working_capital_breached") else "未击穿"),
                    ],
                ]
                st.markdown(display.markdown_table(["项目", "结果"], cyc_rows))
                fig = charts.cashflow_timeline_figure(timeline)
                if fig is not None:
                    st.plotly_chart(
                        fig,
                        width="stretch",
                        config={"displayModeBar": False},
                        key="calc_chart_cashflow",
                    )
                st.caption("逐月现金流口径与确定性测算一致（变动成本率 =（月总成本 − 固定成本）÷ 月营收），为模型假设不构成承诺。")
        else:
            st.session_state["ria_cashflow_timeline"] = None
            st.caption("淡旺季现金流时间轴未启用：可在上方「双渠道 / 产能上限 / 淡旺季（P1）」勾选启用。")

    # ---- P2-1 多候选点位一键批量筛选（2–10 个候选点） ----
    with st.expander(
        "多候选点位一键批量筛选（P2-1；门禁优先排序 + 风险偏好加权分 + 帕累托前沿）",
        expanded=False,
    ):
        st.caption(
            "勾选 2–10 个候选点位（默认复用已缓存/示例快照，不追加网络请求；真实 MCP 需先在点位页查询缓存），"
            "批量跑估值→规则→测算→蒙特卡洛→合同生命周期→风险→门禁→帕累托排序。"
        )
        all_sites: list[SiteSpec] = []
        seen_ids: set[str] = set()
        snap_now = st.session_state.get("ria_snapshot")
        cache_now = dict(st.session_state.get("ria_snapshot_cache") or {})
        if isinstance(snap_now, SiteSnapshot):
            cache_now[snap_now.site.id] = snap_now
        mock_ids: set[str] = set()
        if (isinstance(snap_now, SiteSnapshot) and snap_now.is_mock) or flows.default_provider_mode() == "mock":
            try:
                for site_i in flows.load_sample_candidates():
                    mock_ids.add(site_i.id)
                    if site_i.id not in seen_ids:
                        seen_ids.add(site_i.id)
                        all_sites.append(site_i)
            except Exception:
                pass
        for bucket in (
            st.session_state.get("ria_saved_sites") or [],
            st.session_state.get("ria_candidates") or [],
            st.session_state.get("ria_sites_confirmed") or [],
            [st.session_state.get("ria_site")],
        ):
            for site_i in bucket:
                if not isinstance(site_i, SiteSpec) or site_i.id in seen_ids:
                    continue
                # 仅保留可离线取数/已有缓存的候选点，过滤掉缺少几何信息的占位点位
                has_geometry = bool(
                    site_i.longitude is not None
                    or site_i.latitude is not None
                    or site_i.wkt
                    or site_i.aoi_id
                    or site_i.adcode
                )
                if site_i.id in mock_ids or site_i.id in cache_now or has_geometry:
                    seen_ids.add(site_i.id)
                    all_sites.append(site_i)
        option_ids = [s.id for s in all_sites]
        site_option_map = {s.id: s for s in all_sites}
        st.session_state["ria_screen_options"] = site_option_map
        if len(option_ids) >= 2:
            def _fmt_screen_site(sid: str) -> str:
                site_i = site_option_map.get(sid)
                if site_i is None:
                    return sid
                return f"{site_i.name or site_i.id}（{display.store_type_label(site_i.type)}）"

            default_ids = option_ids[:3]
            selected_batch = widgets.multiselect(
                "选择 2–10 个候选点位进行批量筛选",
                "calc_batch_select",
                option_ids,
                default=default_ids,
                format_func=_fmt_screen_site,
                max_selections=10,
            )
            st.button(
                "运行多候选点位批量筛选",
                key="calc_batch_run_btn",
                on_click=_cb_run_screening,
                type="primary",
            )
            if len(selected_batch) < 2:
                st.caption("请至少选择 2 个候选点位。")
        else:
            st.info("当前可用候选点位不足 2 个：请先在「点位与位置数据」解析/载入示例候选点位。")

        ranking_state = st.session_state.get("ria_site_ranking")
        if isinstance(ranking_state, dict) and isinstance(ranking_state.get("ranking"), list) and ranking_state["ranking"]:
            st.markdown("**候选点综合筛选排名（门禁优先字典序）**")
            rank_rows = []
            for cand in ranking_state["ranking"]:
                dims = cand.get("dimensions") if isinstance(cand.get("dimensions"), dict) else {}
                rank_rows.append([
                    f"#{cand.get('rank')}",
                    cand.get("label") or cand.get("candidate_id"),
                    cand.get("gate_label") or cand.get("gate_status"),
                    f"{float(cand.get('score') or 0):.1f}",
                    f"{float(dims.get('payback_speed') or 0):.0f} / {float(dims.get('downside_safety') or 0):.0f} / "
                    f"{float(dims.get('location_fit') or 0):.0f} / {float(dims.get('capital_efficiency') or 0):.0f}",
                    display.fmt_money(cand.get("initial_investment")),
                    display.fmt_money(cand.get("monthly_net_profit")),
                    f"{float(cand.get('first_year_loss_prob') or 0):.1%}",
                    "★ 帕累托前沿" if cand.get("is_pareto_optimal") else "—",
                ])
            st.markdown(
                display.markdown_table(
                    ["排名", "候选点位", "门禁", "综合分", "回本/下行/位置/资金", "初始投入", "月净利", "首年亏损概率", "帕累托"],
                    rank_rows,
                )
            )
            st.caption(str(ranking_state.get("disclaimer") or ""))
            fig_p = charts.ranking_pareto_figure(ranking_state)
            if fig_p is not None:
                st.plotly_chart(
                    fig_p,
                    width="stretch",
                    config={"displayModeBar": False},
                    key="calc_chart_ranking_pareto",
                )
            fig_r = charts.ranking_radar_figure(ranking_state)
            if fig_r is not None:
                st.plotly_chart(
                    fig_r,
                    width="stretch",
                    config={"displayModeBar": False},
                    key="calc_chart_ranking_radar",
                )
            priority = ranking_state.get("field_audit_priority") or []
            st.markdown("**实地踩点优先级清单**")
            if priority:
                st.markdown(
                    display.markdown_table(
                        ["优先级", "候选点位", "综合排名", "校准方式", "需实地踩点", "说明"],
                        [
                            [
                                str(p.get("priority") or idx + 1),
                                str(p.get("label") or p.get("candidate_id") or "—"),
                                str(p.get("rank") or "—"),
                                str(p.get("calibration") or "—"),
                                "是" if p.get("needs_field_audit") else "否",
                                str(p.get("reason") or ""),
                            ]
                            for idx, p in enumerate(priority)
                            if isinstance(p, dict)
                        ],
                    )
                )
            else:
                st.caption("当前所有候选点均触发红线拦截，不生成实地踩点优先级清单；请先消除红线项或调整参数后重新筛选。")
            for entry in ranking_state.get("negotiation_points") or []:
                if isinstance(entry, dict) and entry.get("talking_points"):
                    st.markdown(f"**{entry.get('label') or entry.get('candidate_id')} · 谈判筹码**")
                    st.markdown("\n".join(f"- {point}" for point in entry["talking_points"]))
            st.caption("排序为条件式优先级参考，不构成投资建议，也不替用户作出决策；完整结果会随当前报告一并展示。")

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
