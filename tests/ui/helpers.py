"""tests/ui 共享辅助：AppTest 启动与演示流程快捷操作。

- 全部测试离线：LOCATION_PROVIDER=mock、RIA_LLM_PROVIDER=none、RIA_REAL_MCP=0；
- 数据库与位置缓存写入 ``tmp_path``（由 ``tests/ui/conftest.py`` 设置）；
- ``AppTest`` 默认超时 60s（报告 Markdown 较长）。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ria.ui import flows

ROOT = Path(__file__).resolve().parents[2]
APP_PATH = ROOT / "app.py"


def new_app():
    """创建 AppTest（不自动 run）。"""
    from streamlit.testing.v1 import AppTest

    return AppTest.from_file(str(APP_PATH), default_timeout=60)


def assert_clean(at: Any, stage: str = "") -> None:
    """断言没有未捕获异常。"""
    assert not at.exception, (
        f"{stage or '运行'} 出现未捕获异常："
        + " | ".join(str(exc.value) for exc in at.exception)
    )


def texts(at: Any) -> str:
    """汇总主要文本元素（标题/正文/提示/错误/成功/图注）便于中文文案断言。"""
    parts: list[str] = []
    for attr in (
        "title",
        "header",
        "subheader",
        "markdown",
        "caption",
        "info",
        "warning",
        "error",
        "success",
        "text",
        "expander",
    ):
        try:
            elements = getattr(at, attr)
        except Exception:
            continue
        for element in elements:
            value = getattr(element, "value", getattr(element, "label", None))
            if value:
                parts.append(str(value))
    return "\n".join(parts)


def markdown_text(at: Any) -> str:
    return "\n".join(str(m.value) for m in at.markdown)


def button_labels(at: Any) -> dict[str, str]:
    return {str(b.key): str(b.label) for b in at.button}


def run_dialogue_demo_sentence(at: Any) -> None:
    """发送演示原句并等待助手回复。"""
    at.text_input(key="dialogue_input").set_value(flows.DEMO_SENTENCE).run()
    assert_clean(at, "填入演示原句")
    at.button(key="dialogue_send").click().run()
    assert_clean(at, "发送演示原句")


def run_dialogue_to_plan(at: Any) -> None:
    """演示原句 → 确认待确认项（店型）→ 回答品牌 → 生成方案。"""
    run_dialogue_demo_sentence(at)
    assert "store_type" in at.session_state["ria_state"].pending_confirmations()
    at.button(key="confirm_store_type").click().run()
    assert_clean(at, "确认店型")
    at.text_input(key="dialogue_input").set_value("还没想好品牌").run()
    at.button(key="dialogue_send").click().run()
    assert_clean(at, "回答品牌")
    at.button(key="dialogue_generate_plan").click().run()
    assert_clean(at, "生成方案")
    assert at.session_state["ria_generated"] is True
    assert at.session_state["ria_plan_id"]


def fill_manual_traffic(at: Any, daily: float = 150.0, aov: float = 18.0) -> None:
    """无位置快照时手动填写日客流/客单价（R3 后默认 0，不冒充用户锚点）。"""
    at.number_input(key="param_daily_customers").set_value(float(daily)).run()
    assert_clean(at, "填写日客流")
    at.number_input(key="param_average_order_value").set_value(float(aov)).run()
    assert_clean(at, "填写客单价")


def goto_view(at: Any, view_name: str) -> None:
    at.sidebar.radio(key="nav_view").set_value(view_name).run()
    assert_clean(at, f"切换到视图 {view_name}")


def run_location_mock_mall(at: Any) -> None:
    """载入内置示例候选点并查询商场店（mock）快照。"""
    goto_view(at, flows.VIEW_NAMES[1])
    at.button(key="loc_load_samples_btn").click().run()
    assert_clean(at, "载入示例候选点")
    at.selectbox(key="loc_candidate_select").set_value("mock-mall-chunxi").run()
    assert_clean(at, "选择商场店候选点")
    at.button(key="loc_select_btn").click().run()
    assert_clean(at, "设为当前点位")
    at.button(key="loc_fetch_btn").click().run()
    assert_clean(at, "查询位置数据")
    snapshot = at.session_state.get("ria_snapshot")
    assert snapshot is not None
    assert snapshot.site.id == "mock-mall-chunxi"
    assert snapshot.is_mock is True


__all__ = [
    "APP_PATH",
    "new_app",
    "assert_clean",
    "texts",
    "markdown_text",
    "button_labels",
    "run_dialogue_demo_sentence",
    "run_dialogue_to_plan",
    "goto_view",
    "fill_manual_traffic",
    "run_location_mock_mall",
]
