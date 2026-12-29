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
from ria.ui import display, flows, widgets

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
        report = flows.build_report_for_version(version, comparisons=comparisons)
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
