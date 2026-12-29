"""验收（凭证与密钥安全）：清单 30。

- `.env` 被 git 忽略且未入库（`git ls-files` 无 `.env` / `data/`）；
- 本地 `.env` 的真实值不出现在仓库其他任何文件中（只做内存比对，不打印值）；
- `.env.example` 不含任何真实值（敏感变量全为空）；
- MCP 异常消息脱敏（token → `***`）；报告/演示输出不包含凭证或 `Bearer`；
- mock 数据在快照/来源/报告中显著标识；`docs/SECURITY.md` 含密钥扫描与轮换说明。
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

from ria.contracts import RiaUnavailableError
from ria.location.mcp_client import McpClient
from ria.report.builder import build_report
from tests.acceptance.helpers import chain

ROOT = Path(__file__).resolve().parents[2]
SKIP_DIRS = {".git", ".venv", "__pycache__", ".pytest_cache", "data", ".pi", "htmlcov", ".ruff_cache"}
SKIP_FILES = {".env", ".coverage"}


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=str(ROOT), capture_output=True, text=True, timeout=60
    )


def _local_env_secrets() -> list[str]:
    env_path = ROOT / ".env"
    if not env_path.is_file():
        return []
    values: list[str] = []
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        value = value.strip().strip('"').strip("'")
        if value and any(token in key.upper() for token in ("TOKEN", "KEY", "URL")):
            values.append(value)
    return values


def test_item30_git_ignores_env_and_has_no_staged_or_data_files():
    if not (ROOT / ".git").exists():
        pytest.skip("非 git 工作目录，跳过 git 检查")
    ignored = _git("check-ignore", "-v", ".env")
    assert ignored.returncode == 0, f".env 未被忽略：{ignored.stdout} {ignored.stderr}"
    assert ".env" in ignored.stdout

    tracked = _git("ls-files").stdout.splitlines()
    assert ".env" not in tracked, ".env 不得入库"
    assert not any(name.startswith("data/") for name in tracked), "data/ 运行数据不得入库"
    assert not any(name.endswith((".db", ".sqlite", ".sqlite3")) for name in tracked)

    history = _git("log", "--all", "--oneline", "--", ".env").stdout.strip()
    assert history == "", ".env 在历史中也不应出现"

    staged = _git("diff", "--cached", "--name-only").stdout.strip()
    assert staged == "", f"暂存区应为空（不得有未提交暂存）：{staged}"


def test_item30_local_env_values_never_appear_in_repository_files():
    secrets = _local_env_secrets()
    if not secrets:
        pytest.skip("本地无 .env 或未配置敏感变量，跳过真实值比对（.env.example 检查仍执行）")

    hits: list[str] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(ROOT).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        if path.name in SKIP_FILES or path.suffix in {".pyc", ".pyo"}:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for secret in secrets:
            if secret in text:
                hits.append(str(path.relative_to(ROOT)))
                break
    assert hits == [], f"发现本地 .env 真实值出现在仓库文件（仅列路径）：{hits}"


def test_item30_env_example_has_no_real_values_and_lists_all_variables():
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assignments: dict[str, str] = {}
    for line in example.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        assignments[key.strip()] = value.strip().strip('"').strip("'")

    for key in (
        "AMAP_MCP_URL",
        "AMAP_MCP_TOKEN",
        "AMAP_API_KEY",
        "LLM_API_KEY",
        "LLM_BASE_URL",
        "LLM_MODEL",
        "LOCATION_PROVIDER",
        "RIA_LLM_PROVIDER",
        "RIA_DB_PATH",
        "RIA_DATA_MONTH",
        "RIA_REAL_MCP",
    ):
        assert key in example, f".env.example 缺少变量说明：{key}"

    for sensitive in ("AMAP_MCP_URL", "AMAP_MCP_TOKEN", "AMAP_API_KEY", "LLM_API_KEY"):
        assert assignments.get(sensitive, "") == "", f".env.example 的 {sensitive} 必须留空"
    assert assignments.get("LOCATION_PROVIDER") == "mock"
    assert assignments.get("RIA_LLM_PROVIDER") == "none"
    assert "http" not in example.split("----- 运行模式 -----")[0], "凭证区块不应包含真实地址"

    # 本地真实值（若存在）不得出现在 .env.example
    for secret in _local_env_secrets():
        assert secret not in example, ".env.example 不得包含本地 .env 的真实值"

    security_doc = (ROOT / "docs" / "SECURITY.md").read_text(encoding="utf-8")
    assert "轮换" in security_doc and "吊销" in security_doc
    assert "git check-ignore" in security_doc


def test_item30_mcp_errors_redact_token_and_outputs_have_no_credentials(mock_data):
    fake_token = "unit-test-redact-token-9f3a"
    fake_url = "https://example.invalid/mcp-endpoint"

    def fake_transport(payload):  # 离线：不访问网络
        return {
            "jsonrpc": "2.0",
            "id": payload.get("id", 1),
            "error": {"code": -32000, "message": f"认证失败 token={fake_token} url={fake_url}"},
        }

    client = McpClient(url=fake_url, token=fake_token, transport=fake_transport, handshake=False)
    with pytest.raises(RiaUnavailableError) as exc_info:
        client.call_tool("amap_v3_place_text", {"keywords": "春熙路"})
    message = str(exc_info.value)
    assert fake_token not in message, "异常消息不得包含 token"
    assert "***" in message, "异常消息应把 token 替换为 ***"
    assert "云睿 MCP" in message

    # 报告与演示链路不输出凭证 / Bearer 头
    _, snapshot, _, est, _, calc = chain("community", mock_data)
    report = build_report(None, calc, revenue=est)
    for text in (report.markdown, report.summary, report.disclaimer):
        assert "Bearer" not in text
        assert "AMAP_MCP_TOKEN" not in text and "AMAP_MCP_URL" not in text
        for secret in _local_env_secrets():
            assert secret not in text, "报告不得包含本地 .env 的真实值"

    # mock 数据标识贯穿：快照 / 来源 / 报告 / 警告
    assert snapshot.is_mock is True
    assert snapshot.sources and all(src.is_mock for src in snapshot.sources)
    assert est.is_mock is True and any(src.is_mock for src in est.sources)
    assert "示例数据" in report.markdown
    assert "指数不是人数" in report.markdown
    assert "非实时" in report.markdown
    assert report.meta.get("is_mock") is True
