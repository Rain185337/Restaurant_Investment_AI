"""tests/e2e 辅助：真实 FastAPI（TestClient）请求封装与 E2E 断言（不再依赖 Streamlit）。

全部请求走 ``/api/v1/*``（与 Web 前端使用同一套 REST 契约），业务编排由
``ria.ui.flows`` / ``ria.ui.display`` / ``ria.*`` 完成；本文件只做请求封装与断言。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ria.contracts import to_plain
from ria.report.advice import FORBIDDEN_ABSOLUTE_WORDS

ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIST = ROOT / "frontend" / "dist"
E2E_DIR = ROOT / "frontend" / "e2e"

DEMO_SENTENCE = (
    "我想在成都春熙路开一家 40㎡ 的奶茶加盟店，预算 30 万，"
    "第一次开店，我自己看店，不想冒太大风险"
)
REPORT_FILENAME_RE = re.compile(r"^开店投资分析报告_.+_\d{4}-\d{2}-\d{2}\.md$")
MONTH = "202609"
COMMUNITY_SITE_ID = "mock-community-jianshe"
MALL_SITE_ID = "mock-mall-chunxi"


# ---------------------------------------------------------------------------
# 断言辅助
# ---------------------------------------------------------------------------


def assert_ok(response: Any, stage: str = "") -> Any:
    """断言 HTTP 2xx；失败时输出中文分节 + 响应体便于定位。"""
    assert 200 <= response.status_code < 300, (
        f"{stage or '请求'} 失败：HTTP {response.status_code} {response.text[:800]}"
    )
    return response


def assert_api_error(
    response: Any,
    *,
    status: int,
    code: str | None = None,
    contains: tuple[str, ...] = (),
    stage: str = "",
) -> dict[str, Any]:
    """断言统一错误体（中文 message + code），返回 ``error`` 字典。"""
    assert response.status_code == status, (
        f"{stage or '错误路径'} 期望 HTTP {status}，实际 {response.status_code}：{response.text[:800]}"
    )
    body = response.json()
    error = body.get("error")
    assert isinstance(error, dict), f"{stage} 缺少统一错误体 error：{body}"
    if code is not None:
        assert error.get("code") == code, f"{stage} 错误码不符：{error}"
    message = str(error.get("message") or "")
    assert re.search(r"[\u4e00-\u9fff]", message), f"{stage} 错误提示必须为中文：{error}"
    text = f"{message} {error.get('hint') or ''}"
    for token in contains:
        assert token in text, f"{stage} 错误提示缺少「{token}」：{error}"
    return error


def assert_report_markdown(markdown: str, filename: str) -> None:
    """报告契约：中文文件名 + 免责声明 + 固定口径 + FORBIDDEN_ABSOLUTE_WORDS 0 命中。"""
    assert REPORT_FILENAME_RE.match(filename), f"报告文件名不符：{filename}"
    for keyword in (
        "不构成投资建议",
        "免责声明",
        "示例数据",
        "指数不是人数",
        "非实时",
        "最值得先核实的三件事",
        "数据来源",
        "假设",
    ):
        assert keyword in markdown, f"报告 Markdown 缺少中文文案：{keyword}"
    hits = [word for word in FORBIDDEN_ABSOLUTE_WORDS if word in markdown]
    assert hits == [], f"报告出现绝对化禁词：{hits}"


def assert_no_streamlit_dependency() -> None:
    """E2E 层必须已脱离 Streamlit（源码不出现 import / AppTest）。"""
    lib = "stream" + "lit"  # 拆写避免本扫描器自匹配
    forbidden = (
        f"import {lib}",
        f"from {lib}",
        f"{lib}.testing",
        "App" + "Test(",
        "App" + "Test.from_file",
        f"{lib} run",
    )
    for rel in (
        "tests/e2e/conftest.py",
        "tests/e2e/helpers.py",
        "tests/e2e/test_full_flow_e2e.py",
    ):
        text = (ROOT / rel).read_text(encoding="utf-8")
        for pattern in forbidden:
            assert pattern not in text, f"{rel} 仍包含旧 Streamlit 依赖：{pattern}"


# ---------------------------------------------------------------------------
# API 调用封装（与 Web 前端一致的 REST 入口）
# ---------------------------------------------------------------------------


def get_meta(client: Any) -> dict[str, Any]:
    return assert_ok(client.get("/api/v1/meta"), "读取 /meta").json()


def load_sample_sites(client: Any) -> list[dict[str, Any]]:
    sites = assert_ok(client.get("/api/v1/location/samples"), "读取示例候选点").json()["sites"]
    assert len(sites) == 2, f"示例候选点应为 2 个：{[s.get('id') for s in sites]}"
    return sites


def site_by_id(sites: list[dict[str, Any]], site_id: str) -> dict[str, Any]:
    site = next((item for item in sites if item.get("id") == site_id), None)
    assert site is not None, f"缺少候选点：{site_id}"
    assert site.get("is_mock") is True, f"示例候选点必须标记 mock：{site}"
    return site


def fetch_snapshot(
    client: Any,
    site: dict[str, Any],
    *,
    month: str = MONTH,
    mode: str = "mock",
    stage: str = "查询位置快照",
) -> dict[str, Any]:
    body = assert_ok(
        client.post(
            "/api/v1/location/snapshot",
            json={"site": site, "month": month, "mode": mode},
        ),
        stage,
    ).json()
    assert body["snapshot"]["is_mock"] is True, "mock 模式快照必须标记 is_mock=True"
    return body


def create_session(client: Any) -> str:
    snapshot = assert_ok(client.post("/api/v1/sessions", json={}), "新建会话").json()
    return str(snapshot["session_id"])


def send_message(client: Any, session_id: str, text: str) -> dict[str, Any]:
    return assert_ok(
        client.post(f"/api/v1/sessions/{session_id}/messages", json={"text": text}),
        f"发送消息「{text[:12]}…」",
    ).json()


def confirm_slot(client: Any, session_id: str, field_id: str, new_value: Any = None) -> dict[str, Any]:
    payload = {} if new_value is None else {"new_value": new_value}
    return assert_ok(
        client.post(f"/api/v1/sessions/{session_id}/slots/{field_id}/confirm", json=payload),
        f"确认槽位 {field_id}",
    ).json()


def generate_plan(client: Any, session_id: str) -> dict[str, Any]:
    return assert_ok(
        client.post(f"/api/v1/sessions/{session_id}/generate-plan", json={}),
        "生成方案（确认门禁）",
    ).json()


def quick_default_plan(client: Any) -> dict[str, Any]:
    return assert_ok(client.post("/api/v1/sessions/quick-default", json={}), "快速示例方案").json()


def apply_template(
    client: Any,
    template_key: str,
    profile: dict[str, Any],
    base_params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"template_key": template_key, "profile": profile}
    if base_params is not None:
        body["base_params"] = base_params
    return assert_ok(client.post("/api/v1/calc/apply-template", json=body), f"套用模板 {template_key}").json()


def evaluate(client: Any, payload: dict[str, Any]) -> dict[str, Any]:
    return assert_ok(client.post("/api/v1/calc/evaluate", json=payload), "测算评估").json()


def params_with_defaults_flag(params: dict[str, Any], *, defaults_used: bool = True) -> dict[str, Any]:
    extras = dict(params.get("extras") or {})
    extras["defaults_used"] = defaults_used
    return {**params, "extras": extras}


def save_version(client: Any, **payload: Any) -> dict[str, Any]:
    return assert_ok(client.post("/api/v1/versions", json=payload), "保存版本").json()


def build_report(client: Any, **payload: Any) -> dict[str, Any]:
    return assert_ok(client.post("/api/v1/reports/build", json=payload), "生成报告").json()


def download_report(client: Any, filename: str, markdown: str) -> Any:
    return assert_ok(
        client.post("/api/v1/reports/download", json={"filename": filename, "markdown": markdown}),
        "下载报告",
    )


def plain(value: Any) -> Any:
    """把契约对象转纯结构（断言对比用）。"""
    return to_plain(value)
