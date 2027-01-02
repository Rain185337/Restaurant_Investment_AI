"""tests/api 配置：离线环境 + tmp_path 隔离 + FastAPI TestClient。"""
from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolated_api_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """隔离方案库 SQLite、位置缓存与离线开关（绝不污染 data/ 或访问外网）。"""
    monkeypatch.setenv("RIA_DB_PATH", str(tmp_path / "ria.db"))
    monkeypatch.setenv("RIA_LOCATION_CACHE_PATH", str(tmp_path / "location_cache.json"))
    monkeypatch.setenv("LOCATION_PROVIDER", "mock")
    monkeypatch.setenv("RIA_LLM_PROVIDER", "none")
    monkeypatch.setenv("RIA_DATA_MONTH", "202609")
    monkeypatch.setenv("RIA_REAL_MCP", "0")
    monkeypatch.setenv("RIA_LOCATION_CACHE", "1")
    from ria.api.deps import reset_session_store

    reset_session_store()
    yield
    reset_session_store()


@pytest.fixture
def client(_isolated_api_env):
    """FastAPI TestClient（进程内 ASGI，不占用端口）。"""
    from fastapi.testclient import TestClient

    from ria.api.app import app

    with TestClient(app) as test_client:
        yield test_client
