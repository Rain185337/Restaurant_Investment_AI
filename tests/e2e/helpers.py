"""tests/e2e 辅助：AppTest 启动、文本汇总与异常断言。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
APP_PATH = ROOT / "app.py"


def new_app():
    from streamlit.testing.v1 import AppTest

    return AppTest.from_file(str(APP_PATH), default_timeout=60)


def assert_clean(at: Any, stage: str = "") -> None:
    assert not at.exception, (
        f"{stage or '运行'} 出现未捕获异常："
        + " | ".join(str(exc.value) for exc in at.exception)
    )


def texts(at: Any) -> str:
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
