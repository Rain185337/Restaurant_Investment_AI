"""视图 4：报告（中文报告渲染、关键指标、风险清单、来源/假设附录、Markdown 下载）。"""
from __future__ import annotations

from typing import Any

import streamlit as st

from ria.contracts import (
    SOURCE_KIND_LABELS,
    CalcResult,
    PlanVersion,
    ReportData,
    RiaValidationError,
)
from ria.report.builder import to_markdown
from ria.ui import charts, display, flows, widgets

_VIEW = flows.VIEW_NAMES[3]
_CURRENT = "__current__"


# ---------------------------------------------------------------------------
# 回调
# ---------------------------------------------------------------------------


def _cb_build_report() -> None:
    choice = str(st.session_state.get("report_source_select") or _CURRENT)
    include_compare = bool(st.session_state.get("report_include_compare"))
    comparisons = st.session_state.get("ria_compare_result") if include_compare else None
    svc = flows.plan_service()
    try:
        if choice == _CURRENT:
            calc = st.session_state.get("ria_calc")
            if not isinstance(calc, CalcResult):
                widgets.push_flash(
                    "error",
                    "当前没有测算结果：请先在「测算与方案对比」完成测算，或选择已保存版本。",
                )
                return
            version = flows.build_current_version(
                profile=st.session_state.get("ria_profile"),
                params=st.session_state.get("ria_params"),
                site=st.session_state.get("ria_site"),
                candidate_sites=list(st.session_state.get("ria_saved_sites") or []),
                snapshot=st.session_state.get("ria_snapshot"),
                revenue=st.session_state.get("ria_revenue"),
                calc=calc,
                assumptions=(st.session_state.get("ria_assumptions") or [])
                + (st.session_state.get("ria_template_assumptions") or []),
                confirmations=st.session_state.get("ria_confirmations") or [],
                pending_fields=st.session_state.get("ria_pending_fields") or [],
                plan_id=st.session_state.get("ria_plan_id"),
                label="当前测算（未保存）",
            )
        else:
            version = svc.get_version(choice)
            if version is None:
                widgets.push_flash("error", f"版本不存在：{choice}")
                return
        site_ranking = st.session_state.get("ria_site_ranking")
        actuals_review = None
        try:
            if choice != _CURRENT and version is not None:
                actuals = flows.plan_service().list_actuals(version_id=version.version_id)
                if actuals:
                    actuals_review = flows.actuals_review_for(
                        version,
                        actuals,
                        confirmed_empirical=bool(st.session_state.get("hist_empirical_confirm")),
                    )
        except Exception:
            actuals_review = None
        report = flows.build_report_for_version(
            version,
            comparisons=comparisons,
            site_ranking=site_ranking,
            actuals_review=actuals_review,
        )
    except RiaValidationError as exc:
        widgets.push_flash("error", f"生成报告失败：{exc}")
        return
    except Exception as exc:
        widgets.push_flash("error", f"生成报告失败：{exc}")
        return

    site_name = version.site.name if version.site is not None else None
    filename, markdown = display.report_download_payload(report, site_name=site_name)
    st.session_state["ria_report"] = report
    st.session_state["ria_report_source_label"] = (
        version.label or version.display_name or "当前测算"
    )
    st.session_state["ria_report_calibration"] = (
        version.revenue.calibration if version.revenue is not None else ""
    )
    st.session_state["ria_report_defaults_used"] = display.defaults_used_flag(
        version.params, version.calc
    )
    st.session_state["ria_download_filename"] = filename
    st.session_state["ria_download_markdown"] = markdown
    widgets.push_flash(
        "success",
        f"已生成中文投资分析报告（{filename}）；报告保留 mock / 未校准 / 指数口径提示。",
    )


# ---------------------------------------------------------------------------
# 报告渲染
# ---------------------------------------------------------------------------


def _render_report(report: ReportData) -> None:
    meta = report.meta or {}
    calib = str(st.session_state.get("ria_report_calibration") or "")
    badges: list[str] = [display.mock_badge(bool(meta.get("is_mock")))]
    if calib == "uncalibrated":
        badges.append("未校准（缺少参考店与同口径基准）")
    elif calib:
        badges.append(display.calibration_label(calib))
    defaults_used = st.session_state.get("ria_report_defaults_used")
    if defaults_used is True:
        badges.append("示例默认值（成本参数未核对）")
    elif defaults_used is False:
        badges.append("成本参数已核对")

    st.subheader("报告预览")
    st.markdown(f"### {report.title or '开店投资分析报告'}")
    if report.subtitle:
        st.markdown(report.subtitle)
    st.markdown(
        f"**生成时间**：{report.generated_at or '—'} ｜ **数据性质**：{badges[0]}"
        + "".join(f" ｜ **标注**：{badge}" for badge in badges[1:])
    )
    st.warning("重要提示：" + display.DISCLAIMER_BANNER)
    st.info(display.INDEX_NOTE)
    if meta.get("is_mock"):
        st.warning(
            "本报告基于示例数据（mock，非实时）生成：mock / 未校准 / 指数不是人数 等提示已保留在正文与来源附录中。"
        )
    if defaults_used is True:
        st.warning(
            "示例默认值：本报告的成本参数来自示例默认值（defaults_used=True），尚未按实际加盟/租金/装修/人工报价核对，请核实后再作决策。"
        )

    filename = str(st.session_state.get("ria_download_filename") or "")
    markdown = str(st.session_state.get("ria_download_markdown") or "") or to_markdown(report)
    if not filename:
        filename, markdown = display.report_download_payload(report)
    st.download_button(
        label="下载 Markdown 报告",
        data=markdown,
        file_name=filename,
        mime="text/markdown",
        key="report_download_btn",
    )
    st.caption(f"下载文件名：{filename}（中文文件名；内容为完整 Markdown 报告，含免责声明与来源附录）。")

    # ---- 关键指标 ----
    st.subheader("关键指标")
    metric_rows = display.key_metrics_rows(report)
    if metric_rows:
        st.markdown(display.markdown_table(["指标", "数值", "单位", "来源"], metric_rows))
    else:
        st.caption("报告未提供关键指标。")

    # ---- 风险清单 ----
    st.subheader("风险清单")
    if report.risks:
        risk_rows = [
            [
                display.severity_label(risk.severity),
                f"{risk.title or risk.code}（{risk.code}）",
                risk.message or "—",
                risk.evidence or "—",
                risk.suggestion or "—",
            ]
            for risk in report.risks
        ]
        st.markdown(
            display.markdown_table(["严重级", "风险", "说明", "证据", "核实建议"], risk_rows)
        )
        high_count = sum(1 for r in report.risks if r.severity == "high")
        st.caption(f"共 {len(report.risks)} 条风险，其中高严重级 {high_count} 条。")
    else:
        st.caption("报告未识别到风险项。")

    # ---- P0-4 三层决策门禁 / 逆向底线 / 招商口径核验 ----
    gate = meta.get("decision_gate")
    if isinstance(gate, dict) and gate:
        st.subheader("决策门禁（三层）")
        st.markdown(f"**{gate.get('gate_label')}** — {gate.get('gate_text')}")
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
    rs = meta.get("reverse_stress")
    if isinstance(rs, dict) and rs:
        st.subheader("逆向底线与安全边际")
        rent = rs.get("rent") or {}
        runway = rs.get("cash_runway") or {}
        stress_ratio = float(runway.get("stress_revenue_ratio") or 0.60)
        rs_rows = [
            [
                "目标回本（按风险偏好）",
                f"{float(rs.get('target_payback_months') or 0):.0f} 个月",
                "config/profile_rules.yaml::risks.payback_threshold_months",
            ],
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
                display.fmt_people(rs.get("required_daily_customers")),
                "目标回本所需日客流公式",
            ],
            [
                "客流安全边际",
                (
                    f"{float(rs.get('safety_margin_pct')) * 100:+.1f}%"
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
                    else "该压力情景下无月度现金净流出"
                ),
                "现金存活月数公式",
            ],
        ]
        st.markdown(display.markdown_table(["指标", "数值", "口径 / 说明"], rs_rows))

    claim = meta.get("franchise_claim")
    if isinstance(claim, dict) and claim.get("provided"):
        st.subheader("招商口径核验")
        claim_rows = [
            ["宣称月营收", f"{display.fmt_money(claim.get('claimed_monthly_revenue'))} 元/月"],
            [
                "相对模型中位 / 高档",
                f"{claim.get('ratio_vs_base')} 倍 / {claim.get('ratio_vs_high')} 倍",
            ],
            ["隐含月坪效", f"{display.fmt_money(claim.get('implied_sales_per_sqm'))} 元/㎡·月"],
            [
                "核验结论",
                "明显偏乐观（触发 CLAIM_OVER_OPTIMISTIC）"
                if claim.get("over_optimistic")
                else "未明显偏离模型区间（仍需实地核实）",
            ],
            ["尽调要求", str(claim.get("due_diligence") or "")],
        ]
        st.markdown(display.markdown_table(["项目", "数值 / 说明"], claim_rows))

    # ---- P1 概率压力测试 / 双渠道 / 淡旺季 / 实地踩点 ----
    mc = meta.get("monte_carlo")
    if isinstance(mc, dict) and mc.get("n_trials"):
        st.subheader("概率压力测试（蒙特卡洛）")
        rec_prob = mc.get("recoverable_prob")
        if rec_prob is None:
            rec_prob = max(0.0, 1.0 - float(mc.get("unrecoverable_prob") or 0.0))
        ov_p50 = mc.get("payback_overall_p50")
        ov_p90 = mc.get("payback_overall_p90")
        st.markdown(
            f"{mc.get('n_trials')} 次模拟（seed={mc.get('seed')}）：首年累计经营亏损概率 "
            f"**{float(mc.get('first_year_loss_prob') or 0):.1%}**；首年流动资金击穿概率 "
            f"**{float(mc.get('cash_crunch_prob') or 0):.1%}**；全样本回本周期 P50/P90 = "
            f"{ov_p50 if ov_p50 is not None else '不可回本'} / "
            f"{ov_p90 if ov_p90 is not None else '不可回本'}"
            f"（仅可回本样本占比 {float(rec_prob):.1%}："
            f"{mc.get('payback_p50') if mc.get('payback_p50') is not None else '—'} / "
            f"{mc.get('payback_p90') if mc.get('payback_p90') is not None else '—'} 个月）。"
        )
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
                f"{float(mc.get('unrecoverable_prob') or 0):.1%} / {float(mc.get('payback_within_threshold_prob') or 0):.1%}"
                f"（阈值 {float(mc.get('threshold_months') or 0):.0f} 个月）",
            ],
            ["首年流动资金击穿概率", f"{float(mc.get('cash_crunch_prob') or 0):.1%}"],
        ]
        st.markdown(display.markdown_table(["概率指标", "结果"], mc_rows))
        st.caption("模拟概率基于所设输入分布假设，不是真实发生概率，也不构成投资建议。")

    channel = meta.get("channel_summary")
    if isinstance(channel, dict) and channel.get("enabled"):
        st.subheader("双渠道营收与成本联动（P1-1）")
        base_lv = (channel.get("levels") or {}).get("base") or {}
        ch_rows = [
            ["外卖订单占比", f"{float(channel.get('delivery_share') or 0):.0%}（{channel.get('delivery_share_source')}）"],
            ["外卖客单价系数", f"×{float(channel.get('delivery_aov_multiplier') or 1):.2f}"],
            [
                "骑行可达圈（10 分钟）",
                f"{channel.get('bike_area_km2')} km² → 外卖可达修正 ×{float(channel.get('bike_reach_factor') or 1):.3f}",
            ],
            [
                "日单量（堂食 / 外卖）",
                f"{float(base_lv.get('dine_in_daily_orders') or 0):,.1f} / {float(base_lv.get('delivery_daily_orders') or 0):,.1f} 单/日",
            ],
            [
                "月营收（堂食 / 外卖）",
                f"{display.fmt_money(base_lv.get('dine_in_monthly_revenue'))} / {display.fmt_money(base_lv.get('delivery_monthly_revenue'))}",
            ],
            [
                "外卖平台佣金率（仅外卖营收）",
                f"{float(channel.get('delivery_commission_rate') or 0):.1%} × 外卖月营收 {display.fmt_money(channel.get('monthly_delivery_revenue'))}",
            ],
            [
                "外卖包材",
                f"外卖月单量 {float(channel.get('monthly_delivery_orders') or 0):,.0f} 单 × {float(channel.get('packaging_cost_per_order') or 0):.2f} 元/单",
            ],
        ]
        st.markdown(display.markdown_table(["项目", "数值 / 口径"], ch_rows))

    fa = meta.get("field_audit")
    if isinstance(fa, dict) and fa.get("provided"):
        st.subheader("实地踩点回填（P1-3）")
        fa_rows: list[list[str]] = []
        prop = fa.get("property") if isinstance(fa.get("property"), dict) else {}
        if prop.get("provided"):
            if prop.get("blocked"):
                viol = "、".join(str(v.get("label") or v.get("key")) for v in prop.get("violations") or [])
                fa_rows.append(["物业硬件核查", f"不可整改硬伤（一票否决）：{viol}（PROPERTY_COMPLIANCE_BLOCK）"])
            else:
                tail = ""
                if prop.get("remediable"):
                    tail += "；可整改：" + "、".join(str(v.get("label") or v.get("key")) for v in prop.get("remediable") or [])
                if prop.get("key_risks"):
                    tail += "；关键风险：" + "、".join(str(v.get("label") or v.get("key")) for v in prop.get("key_risks") or [])
                fa_rows.append(["物业硬件核查", "未触发一票否决" + tail])
        micro = fa.get("micro_exposure") if isinstance(fa.get("micro_exposure"), dict) else {}
        if micro.get("provided"):
            fa_rows.append(["微观曝光评分", f"得分 {micro.get('score')} → 修正系数 {micro.get('factor')}"])
        dr = fa.get("daily_range")
        dm = fa.get("daily_meta") if isinstance(fa.get("daily_meta"), dict) else {}
        if isinstance(dr, dict):
            fa_rows.append(["实地客流校准（field_audit）", f"{dr.get('low')} / {dr.get('base')} / {dr.get('high')} 人/日（{dm.get('mode')}）"])
        if fa_rows:
            st.markdown(display.markdown_table(["项目", "结果"], fa_rows))

    tl = meta.get("cashflow_timeline")
    if isinstance(tl, dict) and tl:
        st.subheader("淡旺季与爬坡期现金流（P1-1）")
        pb = tl.get("seasonal_payback_month")
        tl_rows = [
            ["开业月份", f"{int(tl.get('opening_month') or 1)} 月"],
            ["季节系数来源", str(tl.get("seasonality_source") or "")],
            ["含爬坡 + 淡旺季累计回本", f"{float(pb):.2f} 个月" if pb is not None else "600 个月内未转正"],
            ["最大累计经营现金缺口", display.fmt_money(tl.get("peak_operating_deficit"))],
            [
                "现金流谷底",
                (
                    f"第 {tl.get('trough_month')} 个经营月（{tl.get('trough_calendar_month')} 月）"
                    if tl.get("trough_month") is not None
                    else "未出现累计经营现金缺口"
                ),
            ],
            [
                "流动资金 / 是否击穿",
                f"{display.fmt_money(tl.get('working_capital'))} / "
                + ("已击穿（SEASONAL_CASH_CRUNCH）" if tl.get("working_capital_breached") else "未击穿"),
            ],
        ]
        st.markdown(display.markdown_table(["项目", "结果"], tl_rows))

    # ---- P2-2 租约与加盟合同生命周期 ----
    lc = meta.get("lifecycle_cashflow")
    if isinstance(lc, dict) and lc.get("enabled"):
        st.subheader("租约与加盟合同生命周期（P2-2）")
        pb_m = lc.get("lifecycle_payback_month")
        ratio = lc.get("lease_coverage_ratio")
        irr = lc.get("irr_annual")
        lc_rows = [
            [
                "租期 / 装修期 / 免租期（月）",
                f"{lc.get('lease_term_months')} / {float(lc.get('pre_open_decoration_months') or 0):g} / {float(lc.get('rent_free_months') or 0):g}",
            ],
            ["开业前空烧（元）", display.fmt_money(lc.get("pre_open_cash_burn"))],
            [
                "生命周期真实回本 / 租期覆盖比",
                (f"{float(pb_m):.2f} 个月" if pb_m is not None else "租期内不可回本")
                + " / " + (f"{float(ratio):.2f}" if ratio is not None else "—"),
            ],
            ["回本后剩余盈利窗口（月）", f"{float(lc.get('post_payback_profit_months') or 0):.2f}"],
            [
                "租期累计净收益（不含 / 含退押金）",
                f"{display.fmt_money(lc.get('lease_term_net_profit'))} / {display.fmt_money(lc.get('lease_term_net_profit_with_deposit'))}",
            ],
            [
                "NPV / 年化 IRR",
                f"{display.fmt_money(lc.get('npv'))} / " + (f"{float(irr):.1%}" if irr is not None else "—"),
            ],
            ["峰值总资金需求（元）", display.fmt_money(lc.get("peak_total_cash_need"))],
        ]
        st.markdown(display.markdown_table(["项目", "结果"], lc_rows))
        st.caption("合同条款与生命周期现金流为回填假设下的确定性推算，不构成承诺，需按真实合同文本核实。")

    # ---- P2-1 多候选点位综合排序 ----
    ranking = meta.get("site_ranking")
    if isinstance(ranking, dict) and isinstance(ranking.get("ranking"), list) and ranking["ranking"]:
        st.subheader("多候选点位综合筛选与帕累托前沿（P2-1）")
        rk_rows = []
        for cand in ranking["ranking"]:
            if not isinstance(cand, dict):
                continue
            dims = cand.get("dimensions") if isinstance(cand.get("dimensions"), dict) else {}
            rk_rows.append([
                f"#{cand.get('rank')}",
                cand.get("label") or cand.get("candidate_id"),
                cand.get("gate_label") or cand.get("gate_status"),
                f"{float(cand.get('score') or 0):.1f}",
                f"{float(dims.get('payback_speed') or 0):.0f} / {float(dims.get('downside_safety') or 0):.0f} / "
                f"{float(dims.get('location_fit') or 0):.0f} / {float(dims.get('capital_efficiency') or 0):.0f}",
                display.fmt_money(cand.get("monthly_net_profit")),
                f"{float(cand.get('first_year_loss_prob') or 0):.1%}",
                "★" if cand.get("is_pareto_optimal") or cand.get("pareto_optimal") else "—",
            ])
        st.markdown(
            display.markdown_table(
                ["排名", "候选点位", "门禁", "综合分", "四维分", "月净利", "首年亏损概率", "帕累托前沿"],
                rk_rows,
            )
        )
        fig_p = charts.ranking_pareto_figure(ranking)
        if fig_p is not None:
            st.plotly_chart(fig_p, width="stretch", config={"displayModeBar": False}, key="report_chart_ranking_pareto")
        fig_r = charts.ranking_radar_figure(ranking)
        if fig_r is not None:
            st.plotly_chart(fig_r, width="stretch", config={"displayModeBar": False}, key="report_chart_ranking_radar")
        st.caption(str(ranking.get("disclaimer") or ""))

    # ---- P2-3 投后实绩复盘 ----
    ar = meta.get("actuals_review")
    if isinstance(ar, dict) and ar:
        latest = ar.get("latest") if isinstance(ar.get("latest"), dict) else ar
        if isinstance(latest, dict) and "delta_total" in latest:
            st.subheader("投后实绩复盘与四维偏差归因（P2-3）")
            st.markdown(
                display.markdown_table(
                    ["指标", "预测 / 实绩 / 偏差"],
                    [
                        [
                            "月净利",
                            f"{display.fmt_money(latest.get('predicted_profit'))} / "
                            f"{display.fmt_money(latest.get('actual_profit'))} / "
                            f"{display.fmt_money(latest.get('profit_error'))}",
                        ],
                        ["主因", f"{latest.get('dominant_factor_label') or '—'}（{display.fmt_money(latest.get('dominant_contribution'))}）"],
                        ["恒等式残差", f"{float(latest.get('identity_residual') or 0):.6f} 元"],
                    ],
                )
            )
            st.info(str(latest.get("diagnosis") or ""))
            fig_wf = charts.profit_variance_waterfall_figure(latest)
            if fig_wf is not None:
                st.plotly_chart(fig_wf, width="stretch", config={"displayModeBar": False}, key="report_chart_actuals_waterfall")
            emp = ar.get("empirical")
            if isinstance(emp, dict) and emp:
                st.caption(
                    f"经验贝叶斯建议系数 {float(emp.get('suggested_factor') or 1):.4f}"
                    f"（n={emp.get('n')}；"
                    + ("已按用户确认生效" if emp.get("applied") else "默认未生效，需用户显式确认")
                    + "）。"
                )

    # ---- 待核实三项 ----
    st.subheader("最值得先核实的三件事")
    if report.verification_checklist:
        st.markdown("\n".join(f"{i}. {item}" for i, item in enumerate(report.verification_checklist, start=1)))
    else:
        st.caption("报告未提供核实清单。")

    # ---- 来源附录 ----
    st.subheader("数据来源附录")
    if report.sources:
        source_rows = []
        for index, source in enumerate(report.sources, start=1):
            source_rows.append(
                [
                    f"S{index}",
                    SOURCE_KIND_LABELS.get(source.kind, source.kind),
                    source.label or "—",
                    source.tool or "—",
                    source.month or "—",
                    display.mock_badge(source.is_mock),
                    source.note or "—",
                ]
            )
        st.markdown(
            display.markdown_table(
                ["编号", "来源类型", "标签", "工具", "统计月份", "数据性质", "备注"], source_rows
            )
        )
    else:
        st.caption("报告未附带来源记录。")

    # ---- 假设附录 ----
    st.subheader("假设清单")
    if report.assumptions:
        st.markdown(
            "\n".join(
                f"- {item.text}（来源：{display.source_label(item.source)}"
                + (f"；字段：{item.field}" if item.field else "")
                + "）"
                for item in report.assumptions
            )
        )
    else:
        st.caption("报告未附带额外假设。")

    # ---- 画像规则 ----
    if report.applied_rules:
        st.subheader("画像规则适配记录")
        st.markdown(
            display.markdown_table(
                ["规则", "名称", "字段", "调整前", "调整后", "理由", "严重级", "来源"],
                display.applied_rule_rows(report.applied_rules),
            )
        )

    # ---- 全文 Markdown ----
    st.subheader("报告全文（Markdown）")
    st.markdown(report.markdown or markdown)

    # ---- 免责声明 ----
    st.subheader("免责声明")
    st.warning(report.disclaimer or display.DISCLAIMER_BANNER)

    st.button(
        "下一步：前往版本历史",
        key="report_goto_history",
        on_click=widgets.goto_view,
        args=(flows.VIEW_NAMES[4],),
    )


def _version_label_map(all_versions: list[tuple[dict[str, Any], PlanVersion]]) -> dict[str, str]:
    return {
        version.version_id: flows.version_option_label(str(plan.get("name") or ""), version)
        for plan, version in all_versions
    }


# ---------------------------------------------------------------------------
# 视图
# ---------------------------------------------------------------------------


def render() -> None:
    st.header("报告")
    st.markdown(
        "生成**中文投资分析报告**：关键指标、位置依据、成本拆分、回本与保本、三情景、敏感性、"
        "画像规则、风险清单、待核实三项、来源/假设附录与免责声明。**报告不构成投资建议**。"
    )

    svc = flows.plan_service()
    try:
        all_versions = flows.list_all_versions(svc)
    except Exception as exc:
        all_versions = []
        st.warning(f"读取已保存版本失败：{exc}")

    label_map = {"__current__": "当前测算（未保存）"}
    label_map.update(_version_label_map(all_versions))
    options = [_CURRENT] + [version.version_id for _, version in all_versions]
    if "report_source_select" not in st.session_state or st.session_state.get(
        "report_source_select"
    ) not in options:
        last_version_id = st.session_state.get("ria_last_version_id")
        st.session_state["report_source_select"] = (
            last_version_id if last_version_id in options else _CURRENT
        )
    widgets.selectbox(
        "选择报告来源",
        "report_source_select",
        options,
        default=_CURRENT,
        format_func=lambda value: label_map.get(value, value),
    )
    widgets.checkbox("在报告中包含方案对比（若已有对比结果）", "report_include_compare", True)
    st.button("生成报告", key="report_build_btn", on_click=_cb_build_report, type="primary")

    has_calc = isinstance(st.session_state.get("ria_calc"), CalcResult)
    if not has_calc and not all_versions:
        st.info(
            "暂无测算结果或已保存版本：请先在「测算与方案对比」完成测算（并可保存版本），再回来生成报告。"
        )
        st.button(
            "前往测算与方案对比",
            key="report_goto_calc_btn",
            on_click=widgets.goto_view,
            args=(flows.VIEW_NAMES[2],),
        )
        return

    report = st.session_state.get("ria_report")
    if not isinstance(report, ReportData):
        st.info("点击「生成报告」后在此预览并下载中文 Markdown 报告（含免责声明与来源附录）。")
        st.button(
            "前往测算与方案对比",
            key="report_goto_calc_btn",
            on_click=widgets.goto_view,
            args=(flows.VIEW_NAMES[2],),
        )
        return

    _render_report(report)


__all__ = ["render"]
