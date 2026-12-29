"""跨视图复用的渲染片段（方案对比、画像规则表等）。"""
from __future__ import annotations

from typing import Optional

import streamlit as st

from ria.contracts import ComparisonResult, ProfileRuleOutcome
from ria.ui import display


def render_comparison(
    result: Optional[ComparisonResult],
    *,
    title: str = "多方案对比",
    subheader: bool = True,
) -> None:
    """渲染 ComparisonResult（并排表 + 较基准差值 + highlights + warnings）。"""
    if result is None:
        return
    if subheader:
        st.subheader(title)
    else:
        st.markdown(f"**{title}**")
    headers, rows = display.comparison_table(result)
    if rows:
        st.markdown(display.markdown_table(headers, rows))
    else:
        st.caption("对比结果暂无指标行。")

    notes = [f"{row.label or row.key}：{row.note}" for row in result.rows if row.note]
    if notes:
        st.markdown("**口径说明**")
        st.markdown("\n".join(f"- {note}" for note in notes))

    if result.highlights:
        st.markdown("**差异小结**")
        st.markdown("\n".join(f"- {item}" for item in result.highlights))

    if result.warnings:
        st.markdown("**对比提示**")
        for warning in result.warnings:
            st.warning(warning)
    st.caption("对比结果基于已保存的版本快照，不构成投资建议。")


def render_profile_rules(outcome: Optional[ProfileRuleOutcome]) -> None:
    """渲染画像规则（AppliedRule）：规则 / 字段 / 前后值 / 理由 / 严重级 / 来源。"""
    if outcome is None:
        return
    if outcome.rules:
        headers = ["规则", "名称", "字段", "调整前", "调整后", "理由", "严重级", "来源"]
        st.markdown(
            display.markdown_table(headers, display.applied_rule_rows(outcome.rules))
        )
    else:
        st.caption("当前画像未触发参数调整规则。")
    if outcome.warnings:
        st.markdown("\n".join(f"- 规则提示：{warning}" for warning in outcome.warnings))


__all__ = ["render_comparison", "render_profile_rules"]
