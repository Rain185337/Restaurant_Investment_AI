"""Streamlit 应用装配：全局配置、侧边导航、一次性提示与 5 视图分发。"""
from __future__ import annotations

import streamlit as st

from ria.ui import flows, widgets
from ria.ui import (
    views_calc,
    views_dialogue,
    views_history,
    views_location,
    views_report,
)

_VIEW_RENDERERS = {
    flows.VIEW_NAMES[0]: views_dialogue.render,
    flows.VIEW_NAMES[1]: views_location.render,
    flows.VIEW_NAMES[2]: views_calc.render,
    flows.VIEW_NAMES[3]: views_report.render,
    flows.VIEW_NAMES[4]: views_history.render,
}


def _render_sidebar() -> str:
    st.sidebar.header("功能导航")
    if st.session_state.get("nav_view") not in flows.VIEW_NAMES:
        st.session_state["nav_view"] = flows.VIEW_NAMES[0]
    view = st.sidebar.radio("选择视图", list(flows.VIEW_NAMES), key="nav_view")
    st.sidebar.divider()
    st.sidebar.markdown("**当前状态**")
    st.sidebar.caption(
        f"位置数据模式：{flows.mode_to_label(flows.default_provider_mode())}"
    )
    st.session_state.get("ria_state")
    st.sidebar.caption(
        "抽取模式："
        + flows.llm_mode_text(st.session_state.get("ria_last_turn"), st.session_state.get("ria_state"))
    )
    st.sidebar.caption(f"当前方案：{st.session_state.get('ria_plan_name') or '未生成方案'}")
    st.sidebar.divider()
    st.sidebar.warning(
        "默认离线：示例数据（mock，非实时）；指数不是人数 / 月均非实时；本工具不构成投资建议。"
    )
    return view


def run_app() -> None:
    """应用入口（app.py 直接调用）：中文 5 视图，只编排 ria.* 服务层。"""
    st.set_page_config(
        page_title="餐饮开店选址与投资测算 Agent",
        page_icon="🍜",
        layout="wide",
    )
    widgets.init_session_state()
    st.title("🍜 餐饮开店选址与投资测算 Agent")
    st.caption(
        "对话开户 → 点位与位置数据 → 测算与方案对比 → 报告 → 版本历史 ｜ "
        "全中文界面 ｜ 示例数据（mock）默认离线 ｜ 不构成投资建议"
    )
    view = _render_sidebar()
    widgets.render_flashes()
    renderer = _VIEW_RENDERERS.get(view, views_dialogue.render)
    renderer()


__all__ = ["run_app"]
